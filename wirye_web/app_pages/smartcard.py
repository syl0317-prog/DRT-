import altair as alt
import folium
import streamlit as st
from streamlit_folium import st_folium

import webdata as w

st.caption("수도권 교통카드(TCD) 2024-05-20~24 평일 5일 평균, 위례 4개 동 안에서만 버스로 이동한 통행입니다. "
           "지하철 이용 통행과 위례 밖으로 나간 통행은 원자료에 없습니다. 이용 조건상 집계값만 보여 주며 외부 공유 금지입니다.")

try:
    sc = w.load_smartcard()
except w.MissingData as exc:
    st.info(str(exc), icon=":material/lock:")
    st.stop()

s, hourly, stops, drt, fleet = sc["summary"], sc["hourly"], sc["stops"], sc["drt"], sc["fleet"]

with st.container(horizontal=True):
    st.metric("평일 하루 버스 통행", f"{s['trips_per_weekday']:,}건", border=True)
    st.metric("트램역 주변(300m) 도착", f"{s['tram_area_share']:.0%}", delta=f"하루 {s['trips_to_tram_area_per_weekday']:,}건",
              delta_color="off", border=True)
    st.metric("출근(07~09시) 비중", f"{s['am_peak_share']:.0%}", border=True)
    st.metric("교통약자 (경로·장애인·어린이)", f"{s['weak_user_share']:.0%}", border=True)

left, right = st.columns([3, 2])
with left, st.container(border=True):
    st.subheader("시간대별 평일 통행", anchor=False)
    h = hourly[hourly["시"].between(4, 23)].melt("시", var_name="구분", value_name="통행 수")
    chart = alt.Chart(h).mark_bar().encode(
        x=alt.X("시:O", title="첫 승차 시각(시)"), y=alt.Y("통행 수:Q", title="평일 하루 평균 통행", stack=None),
        color=alt.Color("구분:N", legend=alt.Legend(orient="bottom", title=None)), opacity=alt.value(0.85),
        tooltip=["시", "구분", "통행 수"])
    st.altair_chart(chart, alt="시간대별 평일 버스 통행과 교통약자 통행")
with right, st.container(border=True):
    st.subheader("이용자 구분", anchor=False)
    us = [dict(구분=k, 비율=v) for k, v in s["user_share"].items()]
    st.dataframe(us, hide_index=True, alt="이용자 구분 비율",
                 column_config={"비율": st.column_config.ProgressColumn("비율", min_value=0, max_value=1, format="percent")})

with st.container(border=True):
    st.subheader("정류장별 평일 승하차", anchor=False)
    m = folium.Map(location=[37.478, 127.140], zoom_start=13, tiles="OpenStreetMap")
    folium.GeoJson(w.load_dongs(), style_function=lambda _: dict(color="#555", weight=1, fillOpacity=0)).add_to(m)
    colors = {"장지동": "#1f77b4", "거여동": "#2ca02c", "창곡동": "#d62728", "학암동": "#9467bd"}
    for r in stops.itertuples():
        folium.CircleMarker([r.lat, r.lon], radius=3 + min(r.합계, 500) ** 0.5 / 2, color=colors.get(r.동, "#777"),
                            fill=True, fill_opacity=0.6, weight=0,
                            tooltip=f"{r.정류장} ({r.동}) · 승차 {r.승차:.0f} · 하차 {r.하차:.0f}").add_to(m)
    st_folium(m, height=460, returned_objects=[], key="sc_map")
    st.caption("원 크기: 승차+하차. 색: 장지동 파랑 · 거여동 초록 · 창곡동 빨강 · 학암동(하남) 보라. 하루 5건 미만 정류장은 표시 안 함.")

st.subheader("DRT 잠재 수요와 필요 차량", anchor=False)
st.caption(f"DRT 승차 정류장 반경 {s['assumptions']['R_ACCESS_m']:.0f}m 안에서 출발해 트램 정거장 반경 {s['assumptions']['R_EGRESS_m']:.0f}m 안에 "
           "도착하는 지금의 버스 통행. 이 중 일부가 DRT+트램으로 옮겨 간다고 보고 차량 대수를 계산했습니다.")
left, right = st.columns(2)
with left, st.container(border=True):
    chart = alt.Chart(drt[drt["시"].between(5, 23)]).mark_line(point=True).encode(
        x=alt.X("시:O", title="출발 시각(시)"), y=alt.Y("트램역행_잠재수요:Q", title="평일 시간당 잠재 수요(통행)"),
        color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title="노선")),
        tooltip=["route_id", "시", "트램역행_잠재수요", "정류장근처_출발"])
    st.altair_chart(chart, alt="노선별 시간대 DRT 잠재 수요")
with right, st.container(border=True):
    share = st.segmented_control("DRT 전환율", sorted(fleet["전환율"].unique()), default=0.3,
                                 format_func=lambda x: f"{x:.0%}", key="sc_share")
    view = fleet[fleet["전환율"] == (share or 0.3)]
    st.dataframe(view.drop(columns=["전환율"]), hide_index=True, alt="노선별 필요 차량 대수",
                 column_config={"첨두1시간_잠재수요": st.column_config.NumberColumn("첨두 1시간 잠재 수요", format="%.0f"),
                                "DRT_수요": st.column_config.NumberColumn("DRT 수요(명/시)", format="%.1f"),
                                "왕복_분": st.column_config.NumberColumn("왕복(분)", format="%.1f"),
                                "차량1대_시간당수송": st.column_config.NumberColumn("1대 시간당 수송", format="%.0f"),
                                "필요차량": st.column_config.NumberColumn("필요 차량(대)")})
    st.caption(f"정원 {s['assumptions']['capacity']}인승, 왕복 = 보통 날 차내시간 × 2 + 회차 {s['assumptions']['turnaround_min']:g}분.")
