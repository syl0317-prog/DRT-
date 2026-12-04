"""메인 화면: 큰 지도 + 오른쪽 패널(지도에서 누른 곳 정보 / AI 에이전트)."""
import math
from datetime import time as dtime

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import agent_panel
import router
import webdata as w

DRT_COLORS = {"R01": "red", "R02": "orange", "R03": "green", "R04": "blue"}
TRAM = {"TRAM_WIRYE_MAIN": ("#7b2d8e", "위례선 본선 (가상 시간표)"), "TRAM_WIRYE_BRANCH": ("#c39bd3", "위례선 지선 (추정)")}
MAP_H = 700
CLICK_TOL_M = 35

try:
    rs = w.route_summary()
    dongs = w.load_dongs()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

wirye_routes = rs[rs["위례정류장"] > 0]
bus = wirye_routes[wirye_routes["수단"] == "시내·마을버스"].sort_values("위례정류장", ascending=False)
drt = router.drt_legs()


def dist_m(lat1, lon1, lat2, lon2):
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


# ------------------------------------------------------------------ 지도
left, right = st.columns([1.9, 1], gap="medium")
with left:
    with st.popover("지도 설정", icon=":material/layers:"):
        layers = st.pills("레이어", ["행정동", "트램", "DRT 정류장", "버스 정류장"], selection_mode="multi",
                          default=["행정동", "트램", "DRT 정류장", "버스 정류장"], key="net_layers")
        picked = st.multiselect("버스 노선 선 (위례 정류장이 많은 순)", bus["노선"].tolist(),
                                default=bus["노선"].head(3).tolist(), key="net_bus")
        rail = wirye_routes[wirye_routes["수단"] == "도시철도"]["노선"].unique().tolist()
        picked_rail = st.multiselect("지하철 선", rail, default=[], key="net_rail")

    points = []  # 클릭 대상: (lat, lon, 종류, id, 이름)
    m = folium.Map(location=[37.4745, 127.141], zoom_start=14, tiles="OpenStreetMap", control_scale=True)
    if "행정동" in layers:
        folium.GeoJson(dongs, style_function=lambda _: dict(color="#555", weight=1.5, fillColor="#999", fillOpacity=0.05),
                       tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["행정동"])).add_to(m)
    palette = ["#1f77b4", "#2ca02c", "#ff7f0e", "#17becf", "#bcbd22", "#8c564b", "#e377c2", "#7f7f7f"]
    for i, name in enumerate(picked):
        for rid in bus.loc[bus["노선"] == name, "route_id"]:
            folium.PolyLine(w.route_path(rid), color=palette[i % len(palette)], weight=3, opacity=0.7,
                            tooltip=f"버스 {name}").add_to(m)
    for name in picked_rail:
        for rid in wirye_routes.loc[wirye_routes["노선"] == name, "route_id"].head(1):
            folium.PolyLine(w.route_path(rid), color="#444", weight=4, opacity=0.6, dash_array="6", tooltip=name).add_to(m)
    if "버스 정류장" in layers:
        s = w.load_feed()["stops"]
        tram_ids = set(w.route_stops("TRAM_WIRYE_MAIN")["stop_id"]) | set(w.route_stops("TRAM_WIRYE_BRANCH")["stop_id"])
        for r in s[s["stop_id"].isin(w.wirye_stop_ids() - tram_ids)].itertuples():
            folium.CircleMarker([r.lat, r.lon], radius=4, color="#1f77b4", weight=1.5, fill=True, fill_color="white",
                                fill_opacity=1, tooltip=f"버스 정류장 · {r.stop_name}").add_to(m)
            points.append((r.lat, r.lon, "bus", r.stop_id, r.stop_name))
    if "트램" in layers:
        for rid, (color, label) in TRAM.items():
            folium.PolyLine(w.route_path(rid), color=color, weight=6, opacity=0.9, tooltip=label).add_to(m)
        for rid, (color, _) in TRAM.items():
            for r in w.route_stops(rid).itertuples():
                folium.CircleMarker([r.lat, r.lon], radius=7, color=color, weight=3, fill=True, fill_color="white",
                                    fill_opacity=1, tooltip=f"트램 · {r.stop_name}").add_to(m)
                points.append((r.lat, r.lon, "tram", r.stop_id, r.stop_name))
    if "DRT 정류장" in layers:
        for r in drt.itertuples():
            folium.Marker([r.latitude, r.longitude], tooltip=f"DRT {r.route_id} · {r.stop_name} → {r.destination_name}",
                          icon=folium.Icon(color=DRT_COLORS.get(r.route_id, "gray"), icon="bus", prefix="fa")).add_to(m)
            points.append((r.latitude, r.longitude, "drt", r.stop_id, r.stop_name))

    out = st_folium(m, height=MAP_H, use_container_width=True, returned_objects=["last_object_clicked"], key="net_map")
    st.caption("DRT 정류장: :red[R01]→위례별역 · :orange[R02]→위례역사공원역 · :green[R03]·:blue[R04]→복정역 · "
               "트램은 서울특별시 도시기반시설본부 문의 기반 가정 시간표, 지선은 추정")

# 지도에서 누른 곳 찾기
click = (out or {}).get("last_object_clicked")
if click and click != st.session_state.get("net_last_click"):
    st.session_state.net_last_click = click
    near = min(points, key=lambda p: dist_m(click["lat"], click["lng"], p[0], p[1]), default=None)
    if near and dist_m(click["lat"], click["lng"], near[0], near[1]) <= CLICK_TOL_M:
        st.session_state.net_selected = near
        st.session_state.side_view = "선택한 곳"   # 새로 누르면 정보 탭으로 전환


# ------------------------------------------------------------------ 오른쪽 패널
def upcoming(dep: pd.DataFrame, t0: int, minutes: int = 60) -> pd.DataFrame:
    return dep[(dep["dep"] >= t0) & (dep["dep"] < t0 + minutes * 60)]


def overview():
    with st.container(horizontal=True):
        st.metric("위례 경유 노선", f"{len(wirye_routes)}개", border=True)
        st.metric("위례 안 정류장", f"{len(w.wirye_stop_ids())}곳", border=True)
    with st.container(horizontal=True):
        st.metric("트램 하루 운행", f"{int(rs.loc[rs.route_id == 'TRAM_WIRYE_MAIN', '하루운행'].iat[0])}편", border=True)
        st.metric("DRT 노선·정류장", f"{drt['route_id'].nunique()}개 · {len(drt)}곳", border=True)
    st.info("지도에서 **트램역**, **DRT 정류장**, **버스 정류장**을 누르면 시간표와 연결 정보가 여기에 나옵니다.",
            icon=":material/touch_app:")


def show_tram(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    dep = dep[dep["route_id"].isin(TRAM)]
    st.subheader(f":material/tram: {name}", anchor=False)
    st.caption(f"트램 하루 출발 {len(dep)}회 (가정 시간표)")
    nxt = upcoming(dep, t0)
    for head, g in nxt.groupby("행선지"):
        st.markdown(f"**{head} 방면** · " + "  ".join(g["출발"].head(6)))
    if nxt.empty:
        st.caption("이후 60분 안에 출발하는 트램이 없습니다.")
    feeders = drt[drt["tram_stop"] == stop_id]
    if len(feeders):
        st.markdown("**이 역으로 환승하는 DRT**")
        st.dataframe(feeders[["route_id", "stop_name", "ride_min"]].rename(
            columns={"route_id": "노선", "stop_name": "승차 정류장", "ride_min": "차내(분, 모형)"}),
            hide_index=True, column_config={"차내(분, 모형)": st.column_config.NumberColumn(format="%.1f")})
    hourly = dep.assign(시=(dep["dep"] // 3600).astype(int)).groupby("시").size().rename("출발 수")
    st.bar_chart(hourly, height=160, x_label="시", y_label="출발 수")


def show_drt(stop_id, t0):
    r = drt[drt["stop_id"] == stop_id].iloc[0]
    st.subheader(f":material/airport_shuttle: {r.stop_name}", anchor=False)
    st.caption(f"DRT {r.route_id} · 환승역 {r.destination_name}")
    rows = []
    for label in router.SPEED_SCENARIOS:
        _, k_real, _ = router.speed_factor(r.route_id, t0, label)
        rows.append(dict(도로상황=label, 차내시간_분=round(r.ride_min * k_real, 1)))
    st.dataframe(pd.DataFrame(rows), hide_index=True,
                 column_config={"차내시간_분": st.column_config.NumberColumn("차내시간(분)", format="%.1f")})
    arrive = t0 + r.ride_min * 60
    trams = w.stop_departures(r.tram_stop)
    trams = trams[trams["route_id"].isin(TRAM) & (trams["dep"] >= arrive)].head(6)
    st.markdown(f"**지금 타면 {w.hhmm(arrive)} 도착 (모형 기준) → 탈 수 있는 트램**")
    st.dataframe(trams[["출발", "행선지"]], hide_index=True)
    st.caption("정류장 좌표는 캡스톤 노선 설계의 후보 위치(현장 확인 필요)입니다.")


def show_bus(stop_id, name, t0):
    dep = w.stop_departures(stop_id)
    st.subheader(f":material/directions_bus: {name}", anchor=False)
    routes = dep.groupby("노선").size().sort_values(ascending=False)
    st.caption(f"{len(routes)}개 노선 · 하루 출발 {len(dep)}회")
    st.markdown(" ".join(f"`{n}`" for n in routes.index))
    nxt = upcoming(dep, t0)
    st.markdown("**이후 60분 출발**")
    st.dataframe(nxt[["출발", "노선", "행선지"]], hide_index=True, height=300)


with right:
    st.session_state.setdefault("side_view", "선택한 곳")
    view = st.segmented_control("패널", ["선택한 곳", "AI 에이전트"], key="side_view",
                                label_visibility="collapsed", width="stretch")
    if view == "AI 에이전트":
        agent_panel.render(height=MAP_H)
    else:
        with st.container(height=MAP_H - 10, border=False):
            sel = st.session_state.get("net_selected")
            if not sel:
                overview()
            else:
                t = st.time_input("기준 시각", dtime(8, 0), step=600, key="net_time")
                t0 = t.hour * 3600 + t.minute * 60
                _, _, kind, sid, name = sel
                if kind == "tram":
                    show_tram(sid, name, t0)
                elif kind == "drt":
                    show_drt(sid, t0)
                else:
                    show_bus(sid, name, t0)
                if st.button("선택 해제", icon=":material/close:", type="tertiary"):
                    st.session_state.net_selected = None
                    st.rerun()
