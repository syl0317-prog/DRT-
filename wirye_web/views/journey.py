"""경로 비교 모드 (RQ2): 패널에서 출발·목적지를 고르면 지도에 현행/DRT 포함 경로를 그림.
전체 출발지 비교를 돌리면 지도에 출발지별 단축 시간이 색으로 표시됨."""
from datetime import time

import altair as alt
import folium
import pandas as pd
import streamlit as st

import router as r
import webdata as w
from views.common import chart, header, legend, metrics, note, scroll_panel, section

STYLE = {"walk": dict(color="#666", weight=3, dash_array="4"), "bus": dict(color="#1f77b4", weight=5),
         "rail": dict(color="#444", weight=5), "tram": dict(color="#7b2d8e", weight=7), "drt": dict(color="#d62728", weight=6)}
WINDOWS = {"출근 평균 (07:00~08:50)": [7 * 3600 + m * 60 for m in range(0, 120, 10)],
           "퇴근 평균 (17:00~18:50)": [17 * 3600 + m * 60 for m in range(0, 120, 10)],
           "고른 시각 하나": None}


@st.cache_data(show_spinner=False, max_entries=20)
def batch(dest_label, dest_lat, dest_lon, times, buffer, speed) -> pd.DataFrame:
    rows = []
    for o in r.origins().itertuples():
        for t in times:
            b, p, _ = r.compare((o.lat, o.lon), (dest_lat, dest_lon), t, buffer, speed)
            rows.append(dict(출발지=o.label, 구분=o.구분, lat=o.lat, lon=o.lon,
                             현행=b.total_s / 60 if b else None, 개편=p.total_s / 60 if p else None))
    d = pd.DataFrame(rows)
    d["단축"] = d["현행"] - d["개편"]
    out = d.groupby(["출발지", "구분", "lat", "lon"], sort=False).agg(
        현행_분=("현행", "mean"), DRT포함_분=("개편", "mean"), 단축_분=("단축", "mean"),
        DRT가_빠른_비율=("단축", lambda x: (x > 0.05).mean())).reset_index()
    return out.round({"현행_분": 1, "DRT포함_분": 1, "단축_분": 1, "DRT가_빠른_비율": 2})


def _gain_color(g):
    if g is None or pd.isna(g) or g <= 0.05:
        return "#9e9e9e"
    return "#fdae61" if g < 1 else "#1a9850" if g >= 3 else "#a6d96a"


def run():
    try:
        ori, dst = r.origins(), r.destinations()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    fg = folium.FeatureGroup(name="경로")

    with scroll_panel():
        header("경로 비교 (RQ2)", "① 현행(걷기+버스·지하철·트램)과 ② DRT 포함(현행과 'DRT→트램 환승' 중 빠른 쪽)을 같은 출발 시각으로 비교합니다.")
        section("비교 조건")
        with st.form("jr_form", border=False):
            o_label = st.selectbox("출발지", ori["label"], index=int((ori["label"] == "단지 · 위례센트럴자이").idxmax()),
                                   key="jr_origin")
            d_default = dst.index[dst["label"] == "지하철 · 복정역"]
            d_label = st.selectbox("목적지", dst["label"], index=int(d_default[0]) if len(d_default) else 0, key="jr_dest")
            c1, c2 = st.columns(2)
            t_in = c1.time_input("출발 시각", value=time(7, 30), step=300, key="jr_time")
            buffer = c2.number_input("DRT 환승 여유(분)", 1.0, 8.0, 3.0, 0.5, key="jr_buffer")
            speed = st.segmented_control("DRT 도로 속도", list(r.SPEED_SCENARIOS), default="보통 날 (중앙값)", key="jr_speed")
            st.form_submit_button("경로 비교", type="primary", icon=":material/route:", width="stretch")
        speed = speed or "모형 그대로"
        o = ori[ori["label"] == o_label].iloc[0]
        d = dst[dst["label"] == d_label].iloc[0]
        t0 = t_in.hour * 3600 + t_in.minute * 60

        with st.spinner("경로를 찾는 중…"):
            base, plan, drt = r.compare((o.lat, o.lon), (d.lat, d.lon), t0, buffer, speed)
        if base is None and drt is None:
            st.warning("출발지나 목적지 주변 800m 안에 정류장이 없어 경로를 찾지 못했습니다.")
        else:
            section("통행시간", f"{o_label.split(' · ')[-1]} → {d_label.split(' · ')[-1]} · {w.hhmm(t0)} 출발")
            c1, c2 = st.columns(2)
            for col, j, title in ((c1, base, "① 현행"), (c2, plan, "② DRT 포함")):
                with col:
                    if j is None:
                        st.metric(title, "경로 없음")
                        continue
                    delta = None
                    if j is plan and base is not None and abs(plan.total_s - base.total_s) >= 3:
                        delta = f"{(plan.total_s - base.total_s) / 60:+.1f}분"
                    st.metric(title, f"{j.total_s / 60:.1f}분", delta=delta, delta_color="inverse",
                              help=f"도착 {w.hhmm(j.arrive_s)}")
                    b = j.breakdown
                    st.caption(f"걷기 {b['걷기']} · 대기 {b['대기']} · 차내 {b['차내']}분 · 환승 {b['환승']}회")
            if drt is None:
                st.caption("출발지 800m 안에 DRT 정류장이 없어 DRT 경로는 계산하지 않았습니다.")
            elif plan is not drt:
                st.caption(f"DRT 경로({drt.total_s / 60:.1f}분)보다 현행이 빨라 ②는 현행과 같습니다.")
            for j, title in ((base, "① 현행 일정"), (plan, "② DRT 포함 일정")):
                if j is not None:
                    with st.expander(title):
                        st.dataframe(pd.DataFrame(j.legs), hide_index=True)
            legend([("#666", "걷기"), ("#1f77b4", "버스"), ("#444", "지하철"), ("#7b2d8e", "트램"), ("#d62728", "DRT")], shape="ln")
            note("② 경로는 지도에서 살짝 옆에 그립니다. 소요시간은 GTFS 시간표와 KTDB 속도로 계산한 모형 추정값입니다.")

        section("전체 출발지 비교", "위 목적지·여유·속도로 28곳 계산")
        window = st.segmented_control("출발 시각", list(WINDOWS), default=list(WINDOWS)[0], key="jr_window")
        if st.button("전체 출발지 계산 (약 1분)", icon=":material/table_chart:", key="jr_batch"):
            st.session_state["jr_batch_args"] = (d_label, float(d.lat), float(d.lon),
                                                 tuple(WINDOWS.get(window) or [t0]), float(buffer), speed)
        args = st.session_state.get("jr_batch_args")
        res = None
        if args:
            with st.spinner("출발지별로 계산하는 중…"):
                res = batch(*args)
            span = w.hhmm(args[3][0]) if len(args[3]) == 1 else f"{w.hhmm(args[3][0])}~{w.hhmm(args[3][-1])} 평균"
            st.caption(f"목적지 {args[0]} · {span} · 여유 {args[4]:g}분 · {args[5]}")
            gain = res["단축_분"].fillna(0)
            metrics([("빨라지는 출발지", f"{int((gain > 0.05).sum())}/{len(res)}곳"),
                     ("평균 단축", f"{gain[gain > 0.05].mean():.1f}분" if (gain > 0.05).any() else "-"),
                     ("최대 단축", f"{gain.max():.1f}분")], per_row=3)
            legend([("#1a9850", "3분 이상"), ("#a6d96a", "1~3분"), ("#fdae61", "1분 미만"), ("#9e9e9e", "효과 없음")], shape="dot")
            rr = res.dropna(subset=["현행_분"])
            chart(alt.Chart(rr).mark_bar(color="#337EAF").encode(
                x=alt.X("단축_분:Q", title="평균 단축(분)"), y=alt.Y("출발지:N", sort="-x", title=None, axis=alt.Axis(labelLimit=150)),
                color=alt.Color("구분:N", scale=alt.Scale(range=["#337EAF", "#17334C", "#D9822B"])),
                tooltip=["출발지", "현행_분", "DRT포함_분", "단축_분", "DRT가_빠른_비율"]), height=max(200, 14 * len(rr)))

    # 지도 레이어
    if base is not None or drt is not None:
        for j, shift in ((base, 0.0), (plan if plan is not base else None, 0.00015)):
            if j is None:
                continue
            for kind, pts in j.path:
                folium.PolyLine([[p[0] + shift, p[1] + shift] for p in pts], opacity=0.85, tooltip=f"{j.scenario} · {kind}",
                                **STYLE.get(kind, STYLE["bus"])).add_to(fg)
    folium.Marker([o.lat, o.lon], tooltip=f"출발 · {o.label}", icon=folium.Icon(color="green", icon="home", prefix="fa")).add_to(fg)
    folium.Marker([d.lat, d.lon], tooltip=f"목적지 · {d.label}", icon=folium.Icon(color="black", icon="flag", prefix="fa")).add_to(fg)
    if res is not None:
        for x in res.itertuples():
            folium.CircleMarker([x.lat, x.lon], radius=9, color="white", weight=2, fill=True, fill_opacity=0.95,
                                fill_color=_gain_color(x.단축_분),
                                tooltip=f"{x.출발지} · 현행 {x.현행_분}분 → DRT 포함 {x.DRT포함_분}분 (단축 {x.단축_분}분)").add_to(fg)
    return [fg]
