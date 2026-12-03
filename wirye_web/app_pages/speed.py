import altair as alt
import pandas as pd
import streamlit as st

import webdata as w

st.caption("DRT 노선을 실제 도로 링크에 붙여 시간대별 차내시간을 계산했습니다. 보통 날은 KTDB 2024 링크별 시간대 속도(중앙값), "
           "느린 날은 VIEW-T 2025-12 하위 15% 속도입니다. OSRM 모형 차내시간과 비교한 배수가 혼잡계수 k 입니다.")

try:
    sp = w.load_speed()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

f, cov, hourly = sp["factors"], sp["coverage"], sp["hourly"]
peak = f[f["시각"].isin([7, 8, 17, 18])]

with st.container(horizontal=True):
    for r in cov.itertuples():
        worst = peak[peak["route_id"] == r.route_id]
        st.metric(f"{r.route_id} 퇴근 첨두 차내", f"{worst['보통날소요_분'].max():.1f}분",
                  delta=f"모형 {r.모형소요_분:.1f}분 대비 ×{worst['k_보통날'].max():.2f}", delta_color="off", border=True)

st.subheader("하루 동안 노선별 차내시간 (보통 날)", anchor=False)
line = alt.Chart(f).mark_line(point=True).encode(
    x=alt.X("시각:O", title="출발 시각(시)"),
    y=alt.Y("보통날소요_분:Q", title="차내시간 (분)"),
    color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title="노선")),
    tooltip=["route_id", "시각", "시간대", "모형소요_분", "보통날소요_분", "k_보통날"],
)
model = alt.Chart(cov).mark_rule(strokeDash=[4, 4]).encode(y="모형소요_분:Q", color="route_id:N")
st.altair_chart(line + model, alt="노선별 시간대 차내시간과 OSRM 모형 차내시간")
st.caption("실선: 실제 도로 속도로 계산한 차내시간, 점선: 캡스톤 OSRM 모형 차내시간.")

left, right = st.columns(2)
with left, st.container(border=True):
    st.subheader("트램을 놓치지 않으려면 필요한 추가 여유 (RQ3)", anchor=False)
    chart = alt.Chart(peak.assign(시=peak["시각"].astype(str) + "시")).mark_bar().encode(
        x=alt.X("시:N", title=None, sort=None), xOffset="route_id:N",
        y=alt.Y("추가여유_85퍼센트_분:Q", title="보통 날 시간표 대비 추가 여유 (분)"),
        color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title="노선")),
        tooltip=["route_id", "시각", "보통날소요_분", "느린날소요_분", "추가여유_85퍼센트_분", "느린날근거"],
    )
    rule = alt.Chart(pd.DataFrame({"y": [3]})).mark_rule(strokeDash=[4, 4], color="#d62728").encode(y="y:Q")
    st.altair_chart(chart + rule, alt="노선·시간대별 85% 신뢰 추가 여유")
    st.caption("느린 날(하위 15%)에도 환승하려면 보통 날 차내시간에 더해야 하는 시간. 빨간 점선: 캡스톤 기본 여유 3분.")

with right, st.container(border=True):
    st.subheader("위례동 시군도 속도 분포 (VIEW-T)", anchor=False)
    band = hourly.assign(시=hourly["주요시간대"].astype(str) + "시")
    base = alt.Chart(band).encode(x=alt.X("시:N", title=None, sort=None))
    chart = (base.mark_rule(strokeWidth=2, color="#888").encode(y=alt.Y("v15:Q", title="주행속도 (km/h)"), y2="v85:Q")
             + base.mark_bar(size=22, opacity=0.5, color="#4c78a8").encode(y="v25:Q", y2="v75:Q")
             + base.mark_tick(size=26, thickness=3, color="#1f3b73").encode(y="v50:Q"))
    st.altair_chart(chart, alt="시간대별 주행속도 15·25·50·75·85 백분위")
    st.caption("선: 15~85%, 막대: 25~75%, 굵은 눈금: 중앙값. 성남 위례동 시군도 링크.")

st.subheader("노선-도로 매칭", anchor=False)
st.dataframe(cov, hide_index=True, alt="노선별 도로 매칭 비율",
             column_config={"도로매칭_비율": st.column_config.ProgressColumn("도로에 붙은 비율", min_value=0, max_value=1, format="percent"),
                            "KTDB관측_비율": st.column_config.ProgressColumn("KTDB 관측 속도 비율", min_value=0, max_value=1, format="percent")})
with st.expander("시간대별 전체 표"):
    st.dataframe(f, hide_index=True, alt="노선·시각별 혼잡계수")
with st.expander("방법과 한계", icon=":material/rule:"):
    st.markdown(
        f"- 방법: {sp['summary']['method']}\n"
        "- 도로에 붙지 않은 노선 조각은 붙은 조각의 평균 속도로 채웠습니다\n"
        "- KTDB 관측이 없는 링크는 원자료의 지역 보정값(phase_b)을 씁니다\n"
        "- 느린 날 비율은 노선 구간에 VIEW-T 가 20% 이상 붙으면 그 링크로, 아니면 위례동 시군도 지역 대표값으로 계산했습니다(표의 '느린날근거')\n"
        "- VIEW-T 는 성남 위례동, 07·08·17·18시만 있습니다. 그 밖의 시각은 느린 날 = 보통 날\n"
        "- 정류장 정차시간은 포함하지 않습니다(경로 비교에서는 캡스톤 모형의 중간 정차를 더함)"
    )
