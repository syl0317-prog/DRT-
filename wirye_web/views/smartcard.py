"""대중교통 이용 모드 (스마트카드, 버스·지하철): 지도에 정류장별 승하차, 패널에 수요·필요 차량.
이용 조건상 외부 공유 금지 자료라 원본이 있는 사람만 보입니다."""
import altair as alt
import folium
import streamlit as st

import webdata as w
from views.common import scroll_panel

DONG_COLORS = {"장지동": "#1f77b4", "거여동": "#2ca02c", "창곡동": "#d62728", "학암동": "#9467bd", "복정동": "#8c564b"}


def run():
    try:
        sc = w.load_smartcard()
    except w.MissingData as exc:
        st.info(str(exc), icon=":material/lock:")
        return []
    s, hourly, stops, drt, fleet = sc["summary"], sc["hourly"], sc["stops"], sc["drt"], sc["fleet"]

    with scroll_panel():
        has_subway = "subway_trip_share" in s
        st.caption("교통카드(TCD) 2024-05-20~24 평일 평균, 위례 4개 동 안 " + ("버스·지하철 통행(지하철역 거여·장지·복정·남위례 포함)" if has_subway else "버스 통행. 지하철 통행 없음")
                   + ". 위례 밖 통행 없음. 외부 공유 금지.")
        with st.container(horizontal=True):
            st.metric("평일 하루 통행", f"{s['trips_per_weekday']:,}건", border=True)
            if has_subway:
                st.metric("지하철 포함 통행", f"{s['subway_trip_share']:.0%}", border=True)
            st.metric("트램역 300m 도착", f"{s['tram_area_share']:.0%}", border=True)
        with st.container(horizontal=True):
            st.metric("출근 07~09시", f"{s['am_peak_share']:.0%}", border=True)
            st.metric("교통약자", f"{s['weak_user_share']:.0%}", border=True)

        st.markdown("**시간대별 평일 통행**")
        h = hourly[hourly["시"].between(4, 23)].melt("시", var_name="구분", value_name="통행 수")
        st.altair_chart(alt.Chart(h, height=200).mark_bar().encode(
            x=alt.X("시:O", title="첫 승차 시각"), y=alt.Y("통행 수:Q", title=None, stack=None),
            color=alt.Color("구분:N", legend=alt.Legend(orient="bottom", title=None)), opacity=alt.value(0.85)))

        st.markdown("**DRT 잠재 수요 (정류장 근처 → 트램역 근처 통행)**")
        st.altair_chart(alt.Chart(drt[drt["시"].between(5, 23)], height=200).mark_line(point=True).encode(
            x=alt.X("시:O", title="시"), y=alt.Y("트램역행_잠재수요:Q", title="시간당 통행"),
            color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title=None))))

        share = st.segmented_control("DRT 전환율", sorted(fleet["전환율"].unique()), default=0.3,
                                     format_func=lambda x: f"{x:.0%}", key="sc_share")
        st.dataframe(fleet[fleet["전환율"] == (share or 0.3)].drop(columns=["전환율"]), hide_index=True, column_config={
            "첨두1시간_잠재수요": st.column_config.NumberColumn("첨두 잠재", format="%.0f"),
            "DRT_수요": st.column_config.NumberColumn("DRT 수요/시", format="%.1f"),
            "왕복_분": st.column_config.NumberColumn("왕복(분)", format="%.1f"),
            "차량1대_시간당수송": st.column_config.NumberColumn("1대 수송/시", format="%.0f"),
            "필요차량": st.column_config.NumberColumn("필요 차량")})
        st.caption(f"정원 {s['assumptions']['capacity']}인승, 왕복 = 보통 날 차내 × 2 + 회차 {s['assumptions']['turnaround_min']:g}분. "
                   "지도 원 크기 = 승차+하차 (하루 5건 미만 정류장 제외)")

        if has_subway and s.get("subway_od_per_weekday"):
            with st.expander("위례 안 지하철 역간 이동 (평일 하루)", icon=":material/subway:"):
                od = sorted(((k, v) for k, v in s["subway_od_per_weekday"].items() if k.split("→")[0] != k.split("→")[1]),
                            key=lambda kv: -kv[1])
                st.dataframe([dict(구간=k, 통행=v) for k, v in od], hide_index=True,
                             column_config={"통행": st.column_config.NumberColumn(format="%.0f")})
                st.caption("장지↔거여는 직선 2~3km지만 지하철로는 약 5km를 돌아감 (경로우대 무료 이용이 많음)")

    fg = folium.FeatureGroup(name="승하차")
    for x in stops.itertuples():
        if getattr(x, "수단", "버스") == "지하철":
            folium.RegularPolygonMarker([x.lat, x.lon], number_of_sides=4, radius=6 + min(x.합계, 800) ** 0.5 / 2, color="#333",
                                        fill=True, fill_color="#555", fill_opacity=0.75, weight=1,
                                        tooltip=f"지하철 {x.정류장} ({x.동}) · 승차 {x.승차:.0f} · 하차 {x.하차:.0f}").add_to(fg)
            continue
        folium.CircleMarker([x.lat, x.lon], radius=3 + min(x.합계, 500) ** 0.5 / 2, color=DONG_COLORS.get(x.동, "#777"),
                            fill=True, fill_opacity=0.6, weight=0,
                            tooltip=f"{x.정류장} ({x.동}) · 승차 {x.승차:.0f} · 하차 {x.하차:.0f}").add_to(fg)
    return [fg]
