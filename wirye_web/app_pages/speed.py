import altair as alt
import pandas as pd
import streamlit as st

import webdata as w

st.caption("VIEW-T(KTDB) 2025-12 평일 백분위 주행속도, 성남시 수정구 위례동 시군도 링크입니다. "
           "DRT 도로 모형(OSRM) 속도와 비교해 노선별 첨두 혼잡계수와 트램 환승에 필요한 여유를 계산했습니다.")

try:
    sp = w.load_speed()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

hourly, f, s = sp["hourly"], sp["factors"], sp["summary"]

with st.container(horizontal=True):
    st.metric("분석 링크", f"{s['links']}개", border=True)
    am = hourly[hourly["시간대"] == "출근"]["v50"].median()
    pm = hourly[hourly["시간대"] == "퇴근"]["v50"].median()
    st.metric("출근 첨두 보통 속도", f"{am:.1f} km/h", border=True)
    st.metric("퇴근 첨두 보통 속도", f"{pm:.1f} km/h", border=True)
    st.metric("느린 날(하위 15%) 최저", f"{hourly['v15'].min():.0f} km/h", border=True)

left, right = st.columns(2)
with left, st.container(border=True):
    st.subheader("시간대별 속도 분포", anchor=False)
    band = hourly.assign(시각=hourly["주요시간대"].astype(str) + "시")
    base = alt.Chart(band).encode(x=alt.X("시각:N", title=None, sort=None))
    chart = (base.mark_rule(strokeWidth=2, color="#888").encode(y=alt.Y("v15:Q", title="주행속도 (km/h)"), y2="v85:Q")
             + base.mark_bar(size=22, opacity=0.5, color="#4c78a8").encode(y="v25:Q", y2="v75:Q")
             + base.mark_tick(size=26, thickness=3, color="#1f3b73").encode(y="v50:Q"))
    st.altair_chart(chart, alt="시간대별 주행속도 15·25·50·75·85 백분위")
    st.caption("선: 15~85%, 막대: 25~75%, 굵은 눈금: 중앙값(보통 날). 링크별 값의 중앙값.")

with right, st.container(border=True):
    st.subheader("트램을 놓치지 않으려면 필요한 추가 여유 (RQ3)", anchor=False)
    chart = alt.Chart(f.assign(시각=f["시각"].astype(str) + "시")).mark_bar().encode(
        x=alt.X("시각:N", title=None, sort=None),
        xOffset="route_id:N",
        y=alt.Y("추가여유_85퍼센트_분:Q", title="보통 날 시간표 대비 추가 여유 (분)"),
        color=alt.Color("route_id:N", legend=alt.Legend(orient="bottom", title="노선")),
        tooltip=["route_id", "시각", "보통날소요_분", "느린날소요_분", "추가여유_85퍼센트_분"],
    )
    rule = alt.Chart(pd.DataFrame({"y": [3]})).mark_rule(strokeDash=[4, 4], color="#d62728").encode(y="y:Q")
    st.altair_chart(chart + rule, alt="노선·시간대별 85% 신뢰 추가 여유 시간")
    st.caption("느린 날(하위 15%)에도 환승하려면 보통 날 차내시간에 더해야 하는 시간. 빨간 점선: 캡스톤 기본 여유 3분.")

st.subheader("노선별 혼잡계수", anchor=False)
st.dataframe(
    f, hide_index=True, alt="노선·시간대별 혼잡계수와 소요시간",
    column_config={
        "route_id": "노선", "모형속도_kmh": st.column_config.NumberColumn("모형 속도(km/h)", format="%.1f"),
        "k_빠른날": st.column_config.NumberColumn("k 빠른 날(85%)", format="%.2f"),
        "k_보통날": st.column_config.NumberColumn("k 보통 날(50%)", format="%.2f"),
        "k_느린날": st.column_config.NumberColumn("k 느린 날(15%)", format="%.2f"),
        "모형소요_분": st.column_config.NumberColumn("모형 차내(분)", format="%.1f"),
        "보통날소요_분": st.column_config.NumberColumn("보통 날(분)", format="%.1f"),
        "느린날소요_분": st.column_config.NumberColumn("느린 날(분)", format="%.1f"),
        "추가여유_85퍼센트_분": st.column_config.NumberColumn("추가 여유(분)", format="%.1f"),
    },
)
with st.expander("방법과 한계", icon=":material/rule:"):
    st.markdown(f"- 방법: {s['method']}\n- 혼잡계수 k 가 1 보다 크면 모형보다 느림, 작으면 모형보다 빠름(R01)\n"
                + "\n".join(f"- 한계: {x}" for x in s["limits"]))
