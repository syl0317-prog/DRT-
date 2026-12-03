import streamlit as st

import webdata as w

st.caption("GTFS 시간표로 집계한 노선별 운행 현황입니다. 시간표는 평일·주말 구분이 없는 대표일 기준(2024)이며, 트램은 가상 시간표입니다.")

try:
    rs = w.route_summary()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

modes = st.segmented_control("수단", ["전체"] + sorted(rs["수단"].unique()), default="전체", key="rt_mode")
only_wirye = st.toggle("위례를 지나는 노선만", value=True, key="rt_wirye")
view = rs.copy()
if modes and modes != "전체":
    view = view[view["수단"] == modes]
if only_wirye:
    view = view[view["위례정류장"] > 0]
view = view.sort_values(["위례정류장", "하루운행"], ascending=False)

st.dataframe(
    view.drop(columns=["route_type"]),
    hide_index=True,
    column_config={
        "route_id": None,
        "하루운행": st.column_config.NumberColumn("하루 운행", help="GTFS 대표일 운행 수 (양방향 합)"),
        "출근첨두_배차분": st.column_config.NumberColumn("출근 첨두 배차(분)", help="07~09시 출발 운행으로 계산", format="%.1f"),
        "퇴근첨두_배차분": st.column_config.NumberColumn("퇴근 첨두 배차(분)", help="17~19시 출발 운행으로 계산", format="%.1f"),
        "위례정류장": st.column_config.ProgressColumn("위례 안 정류장", min_value=0, max_value=int(rs["위례정류장"].max()), format="%d"),
    },
    alt="노선별 운행 현황 표",
)

st.subheader("정류장 시간표", anchor=False)
with st.container(border=True):
    labels = dict(zip(view["route_id"], view["노선"] + " · " + view["수단"]))
    if not labels:
        st.info("조건에 맞는 노선이 없습니다.")
        st.stop()
    default_route = "TRAM_WIRYE_MAIN" if "TRAM_WIRYE_MAIN" in labels else next(iter(labels))
    rid = st.selectbox("노선", list(labels), index=list(labels).index(default_route),
                       format_func=labels.get, key="rt_route")
    stops = w.route_stops(rid)
    names = dict(zip(stops["stop_id"], stops["seq"].astype(str) + ". " + stops["stop_name"] + stops["위례"].map({True: " (위례)", False: ""})))
    sid = st.selectbox("정류장", list(names), format_func=names.get, key="rt_stop")
    dep = w.departures(rid, sid)
    c1, c2 = st.columns([1, 2])
    with c1:
        st.metric("하루 출발", f"{len(dep)}회")
        heads = sorted(dep["행선지"].unique())
        head = st.segmented_control("행선지", heads, default=heads[0] if heads else None, key="rt_head") if len(heads) > 1 else None
        shown = dep[dep["행선지"] == head] if head else dep
        st.dataframe(shown[["출발", "행선지"]], hide_index=True, height=360, alt="정류장 출발 시각표")
    with c2:
        hourly = shown.assign(시=(shown["dep"] // 3600).astype(int)).groupby("시").size().rename("출발 수")
        st.bar_chart(hourly, x_label="시", y_label="출발 수", alt="시간대별 출발 횟수")
