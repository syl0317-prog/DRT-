from datetime import time

import altair as alt
import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import router as r
import webdata as w

st.caption("같은 출발지·목적지·출발 시각으로 ① 현행(걷기+버스·지하철·트램)과 ② DRT 포함(현행 경로와 'DRT → 트램 환승' 경로 중 빠른 쪽)을 비교합니다.")

try:
    ori, dst = r.origins(), r.destinations()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

with st.expander("계산 가정", icon=":material/rule:"):
    st.markdown(
        f"- 걷기: 직선거리 × {r.DETOUR}(위례 보행망 실측 우회계수) ÷ {r.WALK_MPS} m/s, 정류장까지 최대 직선 {r.MAX_ACCESS_M} m\n"
        f"- 환승: 정류장 사이 직선 {r.MAX_TRANSFER_M} m 이내 도보, 최소 여유 {r.MIN_TRANSFER_S // 60}분\n"
        "- 버스·지하철: 2024 GTFS 대표일 시간표 (실제 지연 없음). 트램: 가상 시간표, 지선은 추정\n"
        "- DRT: 캡스톤 운영 노선 R01~R04. 차내시간 = OSRM 도로 모형 × 혼잡계수. 혼잡계수는 노선을 실제 도로에 붙여 "
        "KTDB 2024 시간대 속도(06~23시)로 계산했고, 느린 날은 VIEW-T 하위 15% 속도 비율(07·08·17·18시)을 곱했습니다. "
        "시간표는 보통 날 속도로 짜서 트램 출발 '여유 시간' 전에 환승역에 닿게 하고, 실제로는 고른 날의 속도로 달립니다\n"
        "- R03·R04 정류장 좌표와 차량 접근은 현장 검증 전입니다"
    )

with st.form("journey_form", border=True):
    c1, c2 = st.columns(2)
    o_label = c1.selectbox("출발지", ori["label"], index=int((ori["label"] == "단지 · e편한세상 테라스위례").idxmax()), key="jr_origin")
    d_default = dst.index[dst["label"] == "지하철 · 복정역"]
    d_label = c2.selectbox("목적지", dst["label"], index=int(d_default[0]) if len(d_default) else 0, key="jr_dest")
    c3, c4 = st.columns(2)
    t_in = c3.time_input("출발 시각", value=time(7, 30), step=300, key="jr_time")
    buffer = c4.slider("DRT 환승 여유 (트램 출발 몇 분 전 도착)", 1.0, 8.0, 3.0, 0.5, key="jr_buffer")
    speed = st.segmented_control("DRT 도로 속도 (노선별 실제 도로 KTDB 2024 + VIEW-T 느린 날)", list(r.SPEED_SCENARIOS),
                                 default="보통 날 (중앙값)", key="jr_speed",
                                 help="DRT 시간표는 보통 날 속도로 짜고, 실제로는 고른 날의 속도로 달린다고 봅니다. "
                                      "느린 날에는 환승역에 늦게 닿아 다음 트램을 탈 수 있습니다.")
    go = st.form_submit_button("경로 비교", type="primary", icon=":material/route:")
speed = speed or "모형 그대로"

o = ori[ori["label"] == o_label].iloc[0]
d = dst[dst["label"] == d_label].iloc[0]
t0 = t_in.hour * 3600 + t_in.minute * 60

with st.spinner("경로를 찾는 중…"):
    base, plan, drt = r.compare((o.lat, o.lon), (d.lat, d.lon), t0, buffer, speed)

if base is None and drt is None:
    st.warning("출발지나 목적지 주변 800m 안에 정류장이 없어 경로를 찾지 못했습니다.")
    st.stop()

left, right = st.columns(2)
for col, j, title in ((left, base, "① 현행"), (right, plan, "② DRT 포함")):
    with col, st.container(border=True):
        st.subheader(title, anchor=False)
        if j is None:
            st.info("경로 없음")
            continue
        delta = None
        if j is plan and base is not None:
            diff = (plan.total_s - base.total_s) / 60
            delta = f"{diff:+.1f}분" if abs(diff) >= 0.05 else None
        st.metric("총 소요", f"{j.total_s / 60:.1f}분", delta=delta, delta_color="inverse",
                  help=f"도착 {w.hhmm(j.arrive_s)}")
        b = j.breakdown
        st.caption(f"걷기 {b['걷기']}분 · 대기 {b['대기']}분 · 차내 {b['차내']}분 · 환승 {b['환승']}회")
        st.dataframe(pd.DataFrame(j.legs), hide_index=True, alt=f"{title} 경로 일정")
if drt is None:
    st.caption("DRT 정류장이 출발지에서 800m 안에 없어 DRT 경로는 계산하지 않았습니다.")
elif plan is not drt:
    st.caption(f"DRT 경로({drt.total_s / 60:.1f}분)보다 현행 경로가 빨라 ②는 현행과 같습니다.")

with st.container(border=True):
    st.subheader("지도", anchor=False)
    show = st.segmented_control("표시", ["① 현행", "② DRT 포함", "둘 다"], default="둘 다", key="jr_show")
    m = folium.Map(location=[(o.lat + d.lat) / 2, (o.lon + d.lon) / 2], zoom_start=14, tiles="OpenStreetMap")
    style = {"walk": dict(color="#666", weight=3, dash_array="4"), "bus": dict(color="#1f77b4", weight=5),
             "rail": dict(color="#444", weight=5), "tram": dict(color="#7b2d8e", weight=6), "drt": dict(color="#d62728", weight=6)}
    pick = [] if show == "② DRT 포함" else [(base, 0.0)]
    if show in ("② DRT 포함", "둘 다") and plan is not None:
        pick.append((plan, 0.00015 if show == "둘 다" else 0.0))
    for j, shift in pick:
        if j is None:
            continue
        for kind, pts in j.path:
            folium.PolyLine([[p[0] + shift, p[1] + shift] for p in pts], opacity=0.85, tooltip=f"{j.scenario} · {kind}",
                            **style.get(kind, style["bus"])).add_to(m)
    folium.Marker([o.lat, o.lon], tooltip="출발", icon=folium.Icon(color="green", icon="home", prefix="fa")).add_to(m)
    folium.Marker([d.lat, d.lon], tooltip="목적지", icon=folium.Icon(color="black", icon="flag", prefix="fa")).add_to(m)
    st_folium(m, height=480, returned_objects=[], key="jr_map")
    st.caption("회색 점선 걷기 · 파랑 버스 · 진회색 지하철 · 보라 트램 · 빨강 DRT")

st.subheader("여러 출발지 한 번에 비교 (RQ2)", anchor=False)
st.caption("위 목적지·여유 시간·도로 속도로, 좌표가 있는 단지 전체와 행정동별 인구 밀집 격자 3곳씩을 계산합니다. "
           "출발 시각 하나만 쓰면 트램·버스 배차 타이밍 운에 따라 결과가 흔들리므로, 시간대 평균을 권장합니다.")

WINDOWS = {
    "출근 시간대 평균 (07:00~08:50, 10분 간격)": [7 * 3600 + m * 60 for m in range(0, 120, 10)],
    "퇴근 시간대 평균 (17:00~18:50, 10분 간격)": [17 * 3600 + m * 60 for m in range(0, 120, 10)],
    "위에서 고른 출발 시각 하나": None,
}


@st.cache_data(show_spinner=False, max_entries=20)
def batch(dest_label: str, dest_lat: float, dest_lon: float, times: tuple, buffer: float, speed: str) -> pd.DataFrame:
    rows = []
    for o_ in r.origins().itertuples():
        for t in times:
            b, p, dr = r.compare((o_.lat, o_.lon), (dest_lat, dest_lon), t, buffer, speed)
            rows.append(dict(출발지=o_.label, 구분=o_.구분, t=t,
                             현행=b.total_s / 60 if b else None, 개편=p.total_s / 60 if p else None))
    d_ = pd.DataFrame(rows)
    d_["단축"] = d_["현행"] - d_["개편"]
    out = d_.groupby(["출발지", "구분"], sort=False).agg(
        현행_분=("현행", "mean"), DRT포함_분=("개편", "mean"), 단축_분=("단축", "mean"),
        DRT가_빠른_비율=("단축", lambda x: (x > 0.05).mean())).reset_index()
    return out.round({"현행_분": 1, "DRT포함_분": 1, "단축_분": 1, "DRT가_빠른_비율": 2})


window = st.segmented_control("출발 시각", list(WINDOWS), default=list(WINDOWS)[0], key="jr_window")
if st.button("전체 출발지 계산", icon=":material/table_chart:", key="jr_batch"):
    times = tuple(WINDOWS.get(window) or [t0])
    st.session_state["jr_batch_args"] = (d_label, float(d.lat), float(d.lon), times, float(buffer), speed)
args = st.session_state.get("jr_batch_args")
if args:
    n = len(r.origins()) * len(args[3])
    with st.spinner(f"출발지·출발 시각 {n}개 조합을 계산하는 중… (약 {n * 0.2:.0f}초)"):
        res = batch(*args)
    span = w.hhmm(args[3][0]) if len(args[3]) == 1 else f"{w.hhmm(args[3][0])}~{w.hhmm(args[3][-1])} {len(args[3])}개 평균"
    st.caption(f"목적지 {args[0]} · 출발 {span} · DRT 여유 {args[4]:g}분 · 도로 속도 {args[5]}")
    gain = res["단축_분"].fillna(0)
    with st.container(horizontal=True):
        st.metric("평균적으로 빨라지는 출발지", f"{int((gain > 0.05).sum())} / {len(res)}곳", border=True)
        st.metric("평균 단축 (빨라지는 곳)", f"{gain[gain > 0.05].mean():.1f}분" if (gain > 0.05).any() else "-", border=True)
        st.metric("최대 평균 단축", f"{gain.max():.1f}분", border=True)
        st.metric("전체 평균 통행시간", f"{res['DRT포함_분'].mean():.1f}분",
                  delta=f"{res['DRT포함_분'].mean() - res['현행_분'].mean():+.1f}분 (현행 {res['현행_분'].mean():.1f}분)",
                  delta_color="inverse", border=True)
    chart = alt.Chart(res.dropna(subset=["현행_분"])).mark_bar().encode(
        x=alt.X("단축_분:Q", title="DRT 포함 시 평균 단축 시간(분)"),
        y=alt.Y("출발지:N", sort="-x", title=None),
        color=alt.Color("구분:N", legend=alt.Legend(orient="bottom")),
        tooltip=["출발지", "현행_분", "DRT포함_분", "단축_분", "DRT가_빠른_비율"],
    )
    st.altair_chart(chart, alt="출발지별 DRT 포함 시 평균 단축 시간")
    st.dataframe(res, hide_index=True, alt="출발지별 평균 소요시간 비교",
                 column_config={"DRT가_빠른_비율": st.column_config.ProgressColumn(
                     "DRT 가 빠른 출발 시각 비율", min_value=0, max_value=1, format="percent")})
