"""교통망 모드: 버스·DRT 정류장 레이어, 지도에서 누른 곳의 시간표·연결 정보."""
from datetime import time as dtime
import math

import altair as alt
import folium
import pandas as pd
import streamlit as st

import router
import webdata as w
from views.common import DRT_COLORS, DRT_HEX, map_legend, route_geometry, TRAM, chart, drt_geometry, dist_m, header, legend, metrics, note, scroll_panel, section, table, tram_points

CLICK_TOL_M = 35
LAYERS = ["DRT 정류장", "버스 정류장", "버스 노선"]
R03_STOP_ID = "R03-S01"
COORDINATE_MAP = "net_coordinate_map"


def _picked_coordinates(event):
    point = (event or {}).get("last_clicked")
    if not isinstance(point, dict):
        return None
    lat, lon = point.get("lat"), point.get("lng")
    if not all(type(value) in (float, int) and math.isfinite(value) for value in (lat, lon)):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None


def coordinate_mode_active():
    return bool(st.session_state.get("net_coordinate_mode"))


def r03_picker_focus():
    stops = router.drt_legs()
    matches = stops[(stops["route_id"] == "R03") & (stops["stop_id"] == R03_STOP_ID)]
    if matches.empty:
        return None
    stop = matches.iloc[0]
    return float(stop.latitude), float(stop.longitude), 17


def _reset_coordinate_click():
    st.session_state.pop(COORDINATE_MAP, None)


def _coordinate_picker():
    focus = r03_picker_focus()
    candidate = _picked_coordinates(st.session_state.get(COORDINATE_MAP))
    header("좌표 확인 모드", "지도에서 확인할 지점을 클릭하세요.")
    group = folium.FeatureGroup(name="좌표 확인", control=False)
    if focus:
        current = focus[:2]
        st.caption(f"{R03_STOP_ID} 현재 위치 · {current[0]:.7f}, {current[1]:.7f}")
        folium.CircleMarker(current, radius=11, color="#17334C", weight=3, fill=False).add_to(group)
    if candidate:
        coordinates = f"{candidate[0]:.7f}, {candidate[1]:.7f}"
        st.caption("위도, 경도 · 우측 복사 버튼으로 좌표를 복사할 수 있습니다.")
        st.code(coordinates, language=None)
        if focus:
            st.caption(f"{R03_STOP_ID} 현재 위치와 직선거리 {dist_m(*current, *candidate):,.0f}m")
        folium.CircleMarker(candidate, radius=10, color="#B5453A", weight=3,
                            fill=True, fill_opacity=0.3).add_to(group)
    return group


def _bus_routes():
    rs = w.route_summary()
    wr = rs[rs["위례정류장"] > 0]
    return wr[wr["수단"] == "시내·마을버스"].sort_values("위례정류장", ascending=False)


def controls():
    st.session_state.setdefault("net_layers", LAYERS[:2])
    with st.popover("지도 설정", icon=":material/layers:"):
        st.toggle("좌표 확인 모드", key="net_coordinate_mode", on_change=_reset_coordinate_click)
        st.pills("레이어", LAYERS, selection_mode="multi", key="net_layers")
        bus = _bus_routes()
        st.session_state.setdefault("net_bus", bus["노선"].head(3).tolist())
        st.multiselect("버스 노선 (위례 정류장이 많은 순)", bus["노선"].tolist(), key="net_bus")


def layer():
    layers = st.session_state.get("net_layers", LAYERS[:2])
    fg = folium.FeatureGroup(name="교통망")
    points = tram_points()
    if "버스 노선" in layers:
        bus = _bus_routes()
        palette = ["#1f77b4", "#2ca02c", "#ff7f0e", "#17becf", "#bcbd22", "#8c564b", "#e377c2", "#7f7f7f"]
        for i, name in enumerate(st.session_state.get("net_bus", [])):
            for rid in bus.loc[bus["노선"] == name, "route_id"]:
                folium.PolyLine(w.route_path(rid), color=palette[i % len(palette)], weight=3, opacity=0.7,
                                tooltip=f"버스 {name}").add_to(fg)
    if "버스 정류장" in layers:
        s = w.load_feed()["stops"]
        tram_ids = {p[3] for p in points}
        for r in s[s["stop_id"].isin(w.wirye_stop_ids() - tram_ids)].itertuples():
            folium.CircleMarker([r.lat, r.lon], radius=4, color="#1f77b4", weight=1.5, fill=True, fill_color="white",
                                fill_opacity=1, tooltip=f"버스 정류장 · {r.stop_name}").add_to(fg)
            points.append((r.lat, r.lon, "bus", r.stop_id, r.stop_name))
    items = []
    if "DRT 정류장" in layers:
        dests = router.drt_legs().groupby("route_id")["destination_name"].first().to_dict()
        for rid, geometry in drt_geometry().items():
            folium.PolyLine(geometry["path"], color="#ffffff", weight=7, opacity=0.85, interactive=False).add_to(fg)
            folium.PolyLine(geometry["path"], color=DRT_HEX[rid], weight=4, opacity=0.9, interactive=False).add_to(fg)
        coordinate_mode = coordinate_mode_active()
        for r in router.drt_legs().itertuples():   # 정류장 = 노선 색 작은 원
            folium.CircleMarker([r.latitude, r.longitude], radius=6, color=DRT_HEX.get(r.route_id, "#777"), weight=3, fill=True,
                                fill_color="white", fill_opacity=1, bubbling_mouse_events=coordinate_mode,
                                tooltip=f"DRT {r.route_id} · {r.stop_name} → {r.destination_name}").add_to(fg)
            points.append((r.latitude, r.longitude, "drt", r.stop_id, r.stop_name))
        items += [("ln", c, f"DRT {rid} → {dests.get(rid, '')}") for rid, c in DRT_HEX.items()]
        items.append(("pt", "#555", "DRT 정류장 (노선 색)"))
    if "버스 정류장" in layers:
        items.append(("pt", "#1f77b4", "버스 정류장"))
    if "버스 노선" in layers and st.session_state.get("net_bus"):
        items.append(("ln", "#1f77b4", "버스 노선 (선택)"))
    map_legend(items)
    return fg, points


def handle_click(points):
    click = (st.session_state.get("main_map") or {}).get("last_object_clicked")
    if not click or click == st.session_state.get("net_last_click"):
        return
    st.session_state.net_last_click = click
    near = min(points, key=lambda p: dist_m(click["lat"], click["lng"], p[0], p[1]), default=None)
    if near and dist_m(click["lat"], click["lng"], near[0], near[1]) <= CLICK_TOL_M:
        st.session_state.net_selected = near


def _upcoming(dep, t0, minutes=60):
    return dep[(dep["dep"] >= t0) & (dep["dep"] < t0 + minutes * 60)]


def key_results() -> dict:
    return _key_results(w.file_version(w.PROC / "rq2_batch_summary.csv"),
                        w.file_version(w.PROC / "route_speed" / "route_factors.csv"))


@st.cache_data(max_entries=4)
def _key_results(rq2_version, speed_version) -> dict:
    """첫 화면 핵심 결과 3개 (결과 파일에서 계산)."""
    out = {}
    try:
        acc = w.load_access()["summary"]
        out["rq1"] = (acc["by_dong"]["하남시 위례동"]["tram_walk_over_1000m"], acc["population_share_tram_walk_over"]["m700"])
    except (w.MissingData, KeyError):
        pass
    try:
        f = w.load_speed()["factors"]
        peak = f[f["시각"].isin([7, 8, 17, 18])]
        need = peak.groupby("route_id")["추가여유_85퍼센트_분"].max()
        out["rq3"] = (int((need > 3).sum()), len(need), need.max())
    except (w.MissingData, KeyError):
        pass
    path = w.PROC / "rq2_batch_summary.csv"
    if path.exists():
        d = pd.read_csv(path, encoding="utf-8-sig")
        d = d[(d["목적지"] == "지하철 · 복정역") & (d["시나리오"] == "보통 날 (중앙값)") & (d["여유"] == 3.0)]
        if len(d):
            out["rq2"] = (int((d["단축"] > 0.05).sum()), len(d), d["단축"].max())
    return out


def _overview():
    rs = w.route_summary()
    drt = router.drt_legs()
    header("위례선 트램 + DRT 연계 분석",
           "트램역까지 걷기 먼 곳에 DRT를 붙이면 통행시간과 환승이 어떻게 달라지는지 분석합니다. 위쪽 버튼으로 주제를 바꾸면 지도와 이 패널이 함께 바뀝니다.")
    k = key_results()
    section("핵심 결과", "결과 파일에서 계산")
    rows = []
    if "rq1" in k:
        rows.append(("RQ1", f"트램 사각지대 · 하남 위례동 주민 <em>{k['rq1'][0]:.1%}</em>가 트램역 1km 밖 (위례 전체 {k['rq1'][1]:.1%}가 700m 밖)"))
    if "rq2" in k:
        rows.append(("RQ2", f"통행시간 · 복정역 출근, 출발지 {k['rq2'][1]}곳 중 <em>{k['rq2'][0]}곳</em>이 DRT로 빨라짐 (최대 {k['rq2'][2]:.1f}분)"))
    if "rq3" in k:
        rows.append(("RQ3", f"환승 여유 · 도로 혼잡 시 DRT {k['rq3'][1]}개 노선 중 <em>{k['rq3'][0]}개</em>는 기본 여유 3분으로 부족 (최대 {k['rq3'][2]:.1f}분 더 필요)"))
    if rows:
        st.html("".join(f'<div class="wy-rq"><b class="t">{t}</b><span>{x}</span></div>' for t, x in rows))
    section("교통망 현황")
    metrics([("위례 경유 노선", f"{int((rs['위례정류장'] > 0).sum())}개"), ("위례 안 정류장", f"{len(w.wirye_stop_ids())}곳"),
             ("트램 하루 운행", f"{int(rs.loc[rs.route_id == 'TRAM_WIRYE_MAIN', '하루운행'].iat[0])}편", "가정 시간표"),
             ("DRT 노선·정류장", f"{drt['route_id'].nunique()}개 · {len(drt)}곳", "후보 위치")])
    section("DRT 노선")
    dests = drt.groupby("route_id")["destination_name"].first()
    legend([(c, f"{rid} → {dests.get(rid, '')}") for rid, c in DRT_HEX.items()], shape="ln")
    note("지도에서 트램역 · DRT 정류장 · 버스 정류장을 누르면 시간표와 연결 정보가 이 패널에 나옵니다.")


def _clear_selection():
    st.session_state.net_selected = None
    st.session_state.map_focus = None
    st.session_state.search_box = None


def _back():
    st.button("개요로 돌아가기", icon=":material/arrow_back:", type="tertiary", key="net_clear", on_click=_clear_selection)


def _tram(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    dep = dep[dep["route_id"].isin(TRAM)]
    header(f"트램 · {name}", f"하루 출발 {len(dep)}회 (가정 시간표)")
    section("이후 60분 출발", f"기준 {w.hhmm(t0)}")
    nxt = _upcoming(dep, t0)
    if nxt.empty:
        st.caption("이후 60분 안에 출발하는 트램이 없습니다.")
    else:
        table(pd.DataFrame([dict(방면=f"{h} 방면", 출발="  ".join(g["출발"].head(6))) for h, g in nxt.groupby("행선지")]))
    feeders = router.drt_legs().query("tram_stop == @stop_id")
    if len(feeders):
        section("이 역으로 환승하는 DRT", "차내시간은 혼잡 미반영 값")
        table(feeders[["route_id", "stop_name", "ride_min"]].rename(columns={"route_id": "노선", "stop_name": "승차 정류장", "ride_min": "차내(분)"}),
              fmt={"차내(분)": ".1f"})
    section("시간대별 출발 수")
    hourly = dep.assign(시=(dep["dep"] // 3600).astype(int)).groupby("시").size().rename("출발").reset_index()
    chart(alt.Chart(hourly).mark_bar(color="#7b2d8e").encode(x=alt.X("시:O", title="시"), y=alt.Y("출발:Q", title=None)), height=130)


def _drt(stop_id, t0):
    drt = router.drt_legs()
    r = drt[drt["stop_id"] == stop_id].iloc[0]
    header(f"DRT {r.route_id} · {r.stop_name}", f"환승역 {r.destination_name}")
    rides = {label: r.ride_min * router.speed_factor(r.route_id, t0, label)[1] for label in router.SPEED_SCENARIOS}
    section("도로 상황별 차내시간", f"기준 {w.hhmm(t0)}")
    table(pd.DataFrame([dict(도로상황=router.speed_label(k), 차내시간=f"{v:.1f}분") for k, v in rides.items()]))
    road = st.segmented_control("도로 상황", list(rides), default="보통 날 (중앙값)", key="net_drt_road",
                                format_func=router.speed_label, help=router.SPEED_NOTE) or "보통 날 (중앙값)"
    arrive = t0 + rides[road] * 60
    trams = w.stop_departures(r.tram_stop)
    # 환승역에서 실제로 탈 수 있는 차만: 그 역이 종점인 차(행선지 = 환승역)는 내리는 차라 뺌
    station = r.destination_name.removesuffix("역")
    trams = trams[trams["route_id"].isin(TRAM) & (trams["dep"] >= arrive)
                  & ~trams["행선지"].str.removesuffix("역").eq(station)].head(6)
    section("탈 수 있는 트램", f"{w.hhmm(t0)} 승차 → {r.destination_name} {w.hhmm(arrive)} 도착")
    trams = trams.assign(기다림=((trams["dep"] - arrive) / 60).round(1))
    table(trams[["출발", "행선지", "기다림"]].rename(columns={"기다림": "기다림(분)"}), fmt={"기다림(분)": ".1f"})
    note("정류장 좌표는 캡스톤 노선 설계의 후보 위치(현장 확인 필요)입니다.")


def _bus(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    routes = dep.groupby("노선").size().sort_values(ascending=False)
    header(f"버스 정류장 · {name}", f"{len(routes)}개 노선 · 하루 출발 {len(dep)}회 (GTFS 2024)")
    st.html('<div class="wy-leg">' + "".join(f'<span style="border:1px solid #C9CED5;padding:0 5px">{n}</span>' for n in routes.index) + "</div>")
    section("이후 60분 출발", f"기준 {w.hhmm(t0)}")
    st.dataframe(_upcoming(dep, t0)[["출발", "노선", "행선지"]], hide_index=True, height=300)


def _apt(name):
    try:
        a = w.load_access()["apartments"]
    except w.MissingData:
        st.caption("접근성 자료가 없습니다.")
        return
    r = a[a["단지명"] == name].iloc[0]
    header(f"단지 · {name}", f"{int(r.세대수):,}세대" if pd.notna(r.세대수) else None)
    section("가장 가까운 정류장까지 걷는 거리", "OpenStreetMap 보행망")
    rows = [dict(구분=k, 정류장=r[f"{k}_가장가까운"], 거리=f"{r[f'{k}_보행m']:.0f} m", 시간=f"{r[f'{k}_보행분']:.1f}분")
            for k in ("트램역", "DRT정류장", "버스정류장") if f"{k}_보행m" in r and pd.notna(r[f"{k}_보행m"])]
    table(pd.DataFrame(rows))
    note("보행 1.2 m/s 가정. 단지 좌표는 OpenStreetMap 매칭값(일부 현장 검증 필요).")


def _route(rid, name):
    if rid in DRT_HEX:
        drt = router.drt_legs()
        g = drt[drt["route_id"] == rid]
        geo = drt_geometry().get(rid, {})
        header(f"DRT {rid}", f"환승역 {g['destination_name'].iat[0]} · 도로 {geo.get('path_m', [0])[-1]:,.0f} m · 정류장 {len(g)}곳")
        section("정류장 순서", "차내시간은 혼잡 미반영 값")
        table(g[["stop_name", "ride_min"]].rename(columns={"stop_name": "정류장", "ride_min": "환승역까지(분)"}),
              fmt={"환승역까지(분)": ".1f"})
        note("정류장 좌표는 캡스톤 노선 설계의 후보 위치(현장 확인 필요)입니다.")
        return
    rs = w.route_summary().set_index("route_id")
    r = rs.loc[rid]
    header(f"{r.수단} · {r.노선}", "트램 시간표는 가정값" if rid in TRAM else "GTFS 2024")
    metrics([("하루 운행", f"{int(r.하루운행)}회"), ("첫차 · 막차", f"{r.첫차} · {r.막차}"),
             ("출근 시간대 배차 간격", f"{r.출근첨두_배차분:.0f}분" if pd.notna(r.출근첨두_배차분) else "-"),
             ("위례 안 정류장", f"{int(r.위례정류장)}곳")])
    section("정류장 순서")
    stops = w.route_stops(rid)
    st.dataframe(stops[["stop_name"]].rename(columns={"stop_name": "정류장"}).assign(위례=stops["위례"].map({True: "위례", False: ""})),
                 hide_index=True, height=260)


def run():
    fg, points = layer()
    with scroll_panel():
        if coordinate_mode_active():
            return [fg, _coordinate_picker()]
        handle_click(points)
        sel = st.session_state.get("net_selected")
        if not sel:
            _overview()
            return [fg]
        c1, c2 = st.columns([1, 1], vertical_alignment="bottom")
        with c1:
            _back()
        t = c2.time_input("기준 시각", dtime(8, 0), step=600, key="net_time", label_visibility="collapsed")
        t0 = t.hour * 3600 + t.minute * 60
        _, _, kind, sid, name = sel
        if kind == "tram":
            _tram(sid, name, t0)
        elif kind == "drt":
            _drt(sid, t0)
        elif kind == "apt":
            _apt(sid)
        elif kind == "route":
            _route(sid, name)
        else:
            _bus(sid, name, t0)
    return [fg]
