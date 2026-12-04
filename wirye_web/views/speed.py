"""도로 속도 모드 (RQ3): 지도에 노선별 DRT 정류장, 패널에 시간대 차내시간·필요 여유."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import router
import webdata as w
from views.common import DRT_COLORS, scroll_panel


def run():
    try:
        sp = w.load_speed()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    f, cov, hourly = sp["factors"], sp["coverage"], sp["hourly"]
    peak = f[f["시각"].isin([7, 8, 17, 18])]
    routes = sorted(f["route_id"].unique())

    with scroll_panel():
        st.caption("DRT 노선을 실제 도로에 붙여 계산한 차내시간. 보통 날 = KTDB 2024 시간대 중앙값, "
                   "느린 날 = VIEW-T 2025-12 하위 15%. 캡스톤 OSRM 모형 대비 배수가 혼잡계수 k.")
        pick = st.segmented_control("노선", ["전체"] + routes, default="전체", key="sp_route") or "전체"
        show = routes if pick == "전체" else [pick]
        with st.container(horizontal=True):
            for rid in show:
                worst = peak[peak["route_id"] == rid]
                model = cov.loc[cov["route_id"] == rid, "모형소요_분"].iat[0]
                st.metric(f"{rid} 첨두 차내", f"{worst['보통날소요_분'].max():.1f}분",
                          delta=f"모형 {model:.1f}분 ×{worst['k_보통날'].max():.2f}", delta_color="off", border=True)

        st.markdown("**하루 동안 차내시간 (보통 날, 점선 = 모형)**")
        ff, cc = f[f["route_id"].isin(show)], cov[cov["route_id"].isin(show)]
        line = alt.Chart(ff, height=220).mark_line(point=True).encode(
            x=alt.X("시각:O", title="출발 시각(시)"), y=alt.Y("보통날소요_분:Q", title="차내시간(분)"),
            color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title=None)),
            tooltip=["route_id", "시각", "모형소요_분", "보통날소요_분", "k_보통날"])
        st.altair_chart(line + alt.Chart(cc).mark_rule(strokeDash=[4, 4]).encode(y="모형소요_분:Q", color="route_id:N"))

        st.markdown("**트램 놓치지 않으려면 필요한 추가 여유 (RQ3, 빨간선 = 기본 3분)**")
        pp = peak[peak["route_id"].isin(show)]
        bars = alt.Chart(pp.assign(시=pp["시각"].astype(str) + "시"), height=220).mark_bar().encode(
            x=alt.X("시:N", title=None, sort=None), xOffset="route_id:N",
            y=alt.Y("추가여유_85퍼센트_분:Q", title="추가 여유(분)"),
            color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title=None)),
            tooltip=["route_id", "시각", "보통날소요_분", "느린날소요_분", "추가여유_85퍼센트_분", "느린날근거"])
        rule = alt.Chart(pd.DataFrame({"y": [3]})).mark_rule(strokeDash=[4, 4], color="#d62728").encode(y="y:Q")
        st.altair_chart(bars + rule)

        with st.expander("위례동 시군도 속도 분포 (VIEW-T)"):
            band = hourly.assign(시=hourly["주요시간대"].astype(str) + "시")
            b = alt.Chart(band, height=200).encode(x=alt.X("시:N", title=None, sort=None))
            st.altair_chart(b.mark_rule(strokeWidth=2, color="#888").encode(y=alt.Y("v15:Q", title="km/h"), y2="v85:Q")
                            + b.mark_bar(size=22, opacity=0.5, color="#4c78a8").encode(y="v25:Q", y2="v75:Q")
                            + b.mark_tick(size=26, thickness=3, color="#1f3b73").encode(y="v50:Q"))
            st.caption("선 15~85%, 막대 25~75%, 굵은 눈금 중앙값")
        with st.expander("노선-도로 매칭과 방법"):
            st.dataframe(cov, hide_index=True)
            st.markdown(f"- {sp['summary']['method']}\n- VIEW-T 는 성남 위례동, 07·08·17·18시만. 그 밖의 시각은 느린 날 = 보통 날\n"
                        "- 정차시간 제외 (경로 비교에서는 중간 정차를 더함)")

    fg = folium.FeatureGroup(name="DRT 노선")
    drt = router.drt_legs()
    for x in drt[drt["route_id"].isin(show)].itertuples():
        folium.Marker([x.latitude, x.longitude], tooltip=f"DRT {x.route_id} · {x.stop_name} → {x.destination_name} "
                                                         f"(모형 차내 {x.ride_min:.1f}분)",
                      icon=folium.Icon(color=DRT_COLORS.get(x.route_id, "gray"), icon="bus", prefix="fa")).add_to(fg)
    return [fg]
