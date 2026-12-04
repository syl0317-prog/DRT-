"""교통망 모드: 버스·DRT 정류장 레이어, 지도에서 누른 곳의 시간표·연결 정보."""
from datetime import time as dtime

import folium
import pandas as pd
import streamlit as st

import router
import webdata as w
from views.common import DRT_COLORS, TRAM, dist_m, scroll_panel, tram_points

CLICK_TOL_M = 35
LAYERS = ["DRT 정류장", "버스 정류장", "버스 노선"]


def _bus_routes():
    rs = w.route_summary()
    wr = rs[rs["위례정류장"] > 0]
    return wr[wr["수단"] == "시내·마을버스"].sort_values("위례정류장", ascending=False)


def controls():
    st.session_state.setdefault("net_layers", LAYERS[:2])
    with st.popover("지도 설정", icon=":material/layers:"):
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
    if "DRT 정류장" in layers:
        for r in router.drt_legs().itertuples():
            folium.Marker([r.latitude, r.longitude], tooltip=f"DRT {r.route_id} · {r.stop_name} → {r.destination_name}",
                          icon=folium.Icon(color=DRT_COLORS.get(r.route_id, "gray"), icon="bus", prefix="fa")).add_to(fg)
            points.append((r.latitude, r.longitude, "drt", r.stop_id, r.stop_name))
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


@st.cache_data
def key_results() -> dict:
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
    st.markdown("##### 위례선 트램 + DRT 연계 분석")
    st.caption("트램역까지 걷기 먼 곳에 DRT를 붙이면 통행시간과 환승이 어떻게 달라지는지 보는 웹입니다. "
               "위쪽 버튼으로 주제를 바꾸면 지도와 이 패널이 함께 바뀝니다.")
    k = key_results()
    lines = []
    if "rq1" in k:
        lines.append(f":material/directions_walk: <b>트램 사각지대</b> · 하남 위례동 주민 <b>{k['rq1'][0]:.1%}</b>가 트램역 1km 밖 "
                     f"(위례 전체 {k['rq1'][1]:.1%}가 700m 밖)")
    if "rq3" in k:
        lines.append(f":material/speed: <b>환승 여유</b> · 막히는 날 DRT {k['rq3'][1]}개 노선 중 <b>{k['rq3'][0]}개</b>는 "
                     f"기본 여유 3분으로 부족 (최대 {k['rq3'][2]:.1f}분 더 필요)")
    if "rq2" in k:
        lines.append(f":material/route: <b>통행시간</b> · 복정역 출근, 출발지 {k['rq2'][1]}곳 중 <b>{k['rq2'][0]}곳</b>이 "
                     f"DRT로 빨라짐 (최대 {k['rq2'][2]:.1f}분)")
    if lines:
        with st.container(border=True):
            for line in lines:
                st.markdown(line, unsafe_allow_html=True)
    with st.container(horizontal=True):
        st.metric("위례 경유 노선", f"{int((rs['위례정류장'] > 0).sum())}개", border=True)
        st.metric("위례 안 정류장", f"{len(w.wirye_stop_ids())}곳", border=True)
    with st.container(horizontal=True):
        st.metric("트램 하루 운행", f"{int(rs.loc[rs.route_id == 'TRAM_WIRYE_MAIN', '하루운행'].iat[0])}편", border=True)
        st.metric("DRT 노선·정류장", f"{drt['route_id'].nunique()}개 · {len(drt)}곳", border=True)
    st.info("지도에서 **트램역**, **DRT 정류장**, **버스 정류장**을 누르면 시간표와 연결 정보가 여기에 나옵니다.",
            icon=":material/touch_app:")
    st.caption("DRT: :red[R01]→위례별역 · :orange[R02]→위례역사공원역 · :green[R03]·:blue[R04]→복정역")


def _tram(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    dep = dep[dep["route_id"].isin(TRAM)]
    st.subheader(f":material/tram: {name}", anchor=False)
    st.caption(f"트램 하루 출발 {len(dep)}회 (가정 시간표)")
    nxt = _upcoming(dep, t0)
    for head, g in nxt.groupby("행선지"):
        st.markdown(f"**{head} 방면** · " + "  ".join(g["출발"].head(6)))
    if nxt.empty:
        st.caption("이후 60분 안에 출발하는 트램이 없습니다.")
    feeders = router.drt_legs().query("tram_stop == @stop_id")
    if len(feeders):
        st.markdown("**이 역으로 환승하는 DRT**")
        st.dataframe(feeders[["route_id", "stop_name", "ride_min"]].rename(
            columns={"route_id": "노선", "stop_name": "승차 정류장", "ride_min": "차내(분, 모형)"}),
            hide_index=True, column_config={"차내(분, 모형)": st.column_config.NumberColumn(format="%.1f")})
    hourly = dep.assign(시=(dep["dep"] // 3600).astype(int)).groupby("시").size().rename("출발 수")
    st.bar_chart(hourly, height=160, x_label="시", y_label="출발 수")


def _drt(stop_id, t0):
    drt = router.drt_legs()
    r = drt[drt["stop_id"] == stop_id].iloc[0]
    st.subheader(f":material/airport_shuttle: {r.stop_name}", anchor=False)
    st.caption(f"DRT {r.route_id} · 환승역 {r.destination_name}")
    rides = {label: r.ride_min * router.speed_factor(r.route_id, t0, label)[1] for label in router.SPEED_SCENARIOS}
    st.dataframe(pd.DataFrame([dict(도로상황=k, 차내시간_분=round(v, 1)) for k, v in rides.items()]), hide_index=True,
                 column_config={"차내시간_분": st.column_config.NumberColumn("차내시간(분)", format="%.1f")})
    road = st.segmented_control("도로 상황", list(rides), default="보통 날 (중앙값)", key="net_drt_road") or "보통 날 (중앙값)"
    arrive = t0 + rides[road] * 60
    trams = w.stop_departures(r.tram_stop)
    # 환승역에서 실제로 탈 수 있는 차만: 그 역이 종점인 차(행선지 = 환승역)는 내리는 차라 뺌
    station = r.destination_name.removesuffix("역")
    trams = trams[trams["route_id"].isin(TRAM) & (trams["dep"] >= arrive)
                  & ~trams["행선지"].str.removesuffix("역").eq(station)].head(6)
    st.markdown(f"**{w.hhmm(t0)}에 타면 {r.destination_name} {w.hhmm(arrive)} 도착 → 탈 수 있는 트램**")
    trams = trams.assign(기다림=((trams["dep"] - arrive) / 60).round(1))
    st.dataframe(trams[["출발", "행선지", "기다림"]], hide_index=True,
                 column_config={"기다림": st.column_config.NumberColumn("기다림(분)", format="%.1f")})
    st.caption("정류장 좌표는 캡스톤 노선 설계의 후보 위치(현장 확인 필요)입니다.")


def _bus(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    st.subheader(f":material/directions_bus: {name}", anchor=False)
    routes = dep.groupby("노선").size().sort_values(ascending=False)
    st.caption(f"{len(routes)}개 노선 · 하루 출발 {len(dep)}회")
    st.markdown(" ".join(f"`{n}`" for n in routes.index))
    st.markdown("**이후 60분 출발**")
    st.dataframe(_upcoming(dep, t0)[["출발", "노선", "행선지"]], hide_index=True, height=300)


def run():
    fg, points = layer()
    handle_click(points)
    with scroll_panel():
        sel = st.session_state.get("net_selected")
        if not sel:
            _overview()
            return [fg]
        t = st.time_input("기준 시각", dtime(8, 0), step=600, key="net_time")
        t0 = t.hour * 3600 + t.minute * 60
        _, _, kind, sid, name = sel
        if kind == "tram":
            _tram(sid, name, t0)
        elif kind == "drt":
            _drt(sid, t0)
        else:
            _bus(sid, name, t0)
        if st.button("선택 해제", icon=":material/close:", type="tertiary", key="net_clear"):
            st.session_state.net_selected = None
            st.rerun()
    return [fg]
