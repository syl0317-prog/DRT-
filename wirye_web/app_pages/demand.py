import altair as alt
import pandas as pd
import streamlit as st

import webdata as w

st.caption("수도권 생활이동 O-D 에서 위례 3개 행정동이 출발 또는 도착인 통행입니다. "
           "집계 기간이 확인되지 않아 합계가 아니라 비중만 보여 줍니다.")

try:
    od = w.load_od()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

s = od["summary"]
with st.container(horizontal=True):
    st.metric("출근 시간(07~09시) 위례 출발 비중", f"{s['peak_share_outbound']['am_07_09']:.1%}", border=True)
    st.metric("퇴근 시간(17~19시) 위례 도착 비중", f"{s['peak_share_inbound']['pm_17_19']:.1%}", border=True)
    st.metric("위례 출발 중 위례 안 도착", f"{s['share_internal_of_outbound']:.1%}", border=True)

with st.container(border=True):
    st.subheader("시간대별 비중", anchor=False)
    hourly = od["hourly"].melt("출발시간대", var_name="구분", value_name="비중")
    hourly["구분"] = hourly["구분"].map({"위례출발_비중": "위례에서 출발", "위례도착_비중": "위례로 도착"})
    chart = alt.Chart(hourly).mark_line(point=True).encode(
        x=alt.X("출발시간대:O", title="출발 시각(시)"),
        y=alt.Y("비중:Q", axis=alt.Axis(format="%"), title="하루 중 비중"),
        color=alt.Color("구분:N", legend=alt.Legend(orient="bottom", title=None)),
    )
    st.altair_chart(chart, alt="위례 출발·도착 통행의 시간대별 비중")

left, right = st.columns(2)
top = od["top"]
for col, unit in ((left, "시군구"), (right, "행정동")):
    with col, st.container(border=True):
        st.subheader(f"위례 출발 목적지 ({unit})", anchor=False)
        t = top[top["단위"] == unit].head(10)
        chart = alt.Chart(t).mark_bar().encode(
            x=alt.X("비중:Q", axis=alt.Axis(format="%"), title="위례 출발 통행 중 비중"),
            y=alt.Y("목적지:N", sort="-x", title=None),
        )
        st.altair_chart(chart, alt=f"위례 출발 통행의 목적지 {unit} 상위 10")

origin = pd.Series(s["share_outbound_by_origin_dong"]).rename("비중").rename_axis("출발 행정동").reset_index()
st.dataframe(origin, hide_index=True, alt="출발 행정동별 비중",
             column_config={"비중": st.column_config.ProgressColumn("위례 출발 통행 중 비중", min_value=0, max_value=1, format="percent")})
