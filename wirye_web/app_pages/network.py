import folium
import streamlit as st
from streamlit_folium import st_folium

import webdata as w

st.caption("2024 전국 GTFS(국토교통부 TAGO 기반)에서 위례만 잘라낸 버스·지하철 노선과, 가상 시간표로 만든 위례선 트램입니다.")

try:
    rs = w.route_summary()
    dongs = w.load_dongs()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

wirye_routes = rs[rs["위례정류장"] > 0]
with st.container(horizontal=True):
    st.metric("위례 경유 노선", f"{len(wirye_routes)}개", border=True)
    st.metric("위례 안 정류장", f"{len(w.wirye_stop_ids())}곳", border=True)
    st.metric("트램 하루 운행 (본선 양방향)", f"{int(rs.loc[rs.route_id == 'TRAM_WIRYE_MAIN', '하루운행'].iat[0])}편", border=True)
    st.metric("시내·마을버스 노선", f"{int((wirye_routes['수단'] == '시내·마을버스').sum())}개", border=True)

with st.container(border=True):
    left, right = st.columns([1, 3])
    with left:
        layers = st.pills("레이어", ["행정동", "트램", "DRT 정류장", "위례 정류장"], selection_mode="multi",
                          default=["행정동", "트램", "DRT 정류장"], key="net_layers")
        bus = wirye_routes[wirye_routes["수단"] == "시내·마을버스"].sort_values("위례정류장", ascending=False)
        top = bus["노선"].head(5).tolist()
        picked = st.multiselect("버스 노선 (위례 정류장이 많은 순)", bus["노선"].tolist(), default=top, key="net_bus")
        rail = wirye_routes[wirye_routes["수단"] == "도시철도"]["노선"].unique().tolist()
        picked_rail = st.multiselect("지하철", rail, default=[], key="net_rail")
        st.caption("버스 선형은 GTFS shapes.txt, 트램은 정거장 순서를 이은 선입니다.")

    with right:
        m = folium.Map(location=[37.476, 127.143], zoom_start=13, tiles="OpenStreetMap", control_scale=True)
        if "행정동" in layers:
            folium.GeoJson(dongs, name="행정동",
                           style_function=lambda _: dict(color="#555", weight=1.5, fillColor="#999", fillOpacity=0.06),
                           tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["행정동"])).add_to(m)
        palette = ["#1f77b4", "#2ca02c", "#ff7f0e", "#17becf", "#bcbd22", "#8c564b", "#e377c2", "#7f7f7f"]
        for i, name in enumerate(picked):
            for rid in bus.loc[bus["노선"] == name, "route_id"]:
                folium.PolyLine(w.route_path(rid), color=palette[i % len(palette)], weight=3, opacity=0.8,
                                tooltip=f"버스 {name}").add_to(m)
        for name in picked_rail:
            for rid in wirye_routes.loc[wirye_routes["노선"] == name, "route_id"].head(1):
                folium.PolyLine(w.route_path(rid), color="#444", weight=4, opacity=0.6, dash_array="6",
                                tooltip=name).add_to(m)
        if "트램" in layers:
            for rid, color, label in (("TRAM_WIRYE_MAIN", "#7b2d8e", "위례선 본선 (가상 시간표)"),
                                      ("TRAM_WIRYE_BRANCH", "#c39bd3", "위례선 지선 (추정)")):
                folium.PolyLine(w.route_path(rid), color=color, weight=6, opacity=0.9, tooltip=label).add_to(m)
                for r in w.route_stops(rid).itertuples():
                    folium.CircleMarker([r.lat, r.lon], radius=5, color=color, fill=True, fill_color="white",
                                        fill_opacity=1, tooltip=r.stop_name).add_to(m)
        if "DRT 정류장" in layers:
            colors = {"DRT (R01)": "#d62728", "DRT (R02)": "#ff9896", "트램 환승거점": "#7b2d8e"}
            for r in w.drt_stops().itertuples():
                folium.Marker([r.lat, r.lon], tooltip=f"{r.kind} {r.name}",
                              icon=folium.Icon(color="red" if r.kind.startswith("DRT") else "purple",
                                               icon="bus" if r.kind.startswith("DRT") else "train", prefix="fa")).add_to(m)
        if "위례 정류장" in layers:
            s = w.load_feed()["stops"]
            for r in s[s["stop_id"].isin(w.wirye_stop_ids())].itertuples():
                folium.CircleMarker([r.lat, r.lon], radius=2, color="#1f77b4", fill=True, tooltip=r.stop_name).add_to(m)
        st_folium(m, height=620, returned_objects=[], key="net_map")
