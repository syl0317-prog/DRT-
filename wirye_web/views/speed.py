"""도로 속도 모드 (RQ3): 지도에 노선별 DRT 정류장, 패널에 시간대 차내시간·필요 여유."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import router
import webdata as w
from views.common import DRT_COLORS, DRT_HEX, map_legend, chart, header, legend, note, route_geometry, scroll_panel, section, table


SPEED_BINS = [(15, "#B5453A", "15 km/h 미만"), (20, "#E08A3C", "15~20"), (25, "#E3C44A", "20~25"), (10**9, "#4F9A5E", "25 km/h 이상")]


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
        header("도로 속도 · 환승 여유 (RQ3)", "DRT 노선을 실제 도로 속도에 맞춰 계산한 차내시간(차에 타고 있는 시간). "
               "혼잡계수 = 혼잡을 반영하지 않은 도로 경로 모형 대비 몇 배 걸리는지.")
        pick = st.segmented_control("노선", ["전체"] + routes, default="전체", key="sp_route") or "전체"
        show = routes if pick == "전체" else [pick]
        section("시간대별 도로 혼잡 지도", "분석 기준 시간대 · 실시간 아님")
        hours = sorted(f["시각"].unique())
        c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
        hour = c1.select_slider("시각", hours, value=8 if 8 in hours else hours[0], format_func=lambda h: f"{h:02d}시", key="sp_hour")
        day = c2.segmented_control("도로 상황", ["보통 날", "느린 날"], default="보통 날", key="sp_day",
                                   format_func=router.speed_short) or "보통 날"
        legend([(c, t) for _, c, t in SPEED_BINS], shape="ln")
        note("지도 노선 색 = 그 시각 DRT 노선 평균 주행속도(km/h). " + router.SPEED_NOTE)

        section("출퇴근 시간대 차내시간", "07·08·17·18시 중 가장 오래 걸리는 값")
        rows = []
        for rid in show:
            worst = peak[peak["route_id"] == rid]
            model = cov.loc[cov["route_id"] == rid, "모형소요_분"].iat[0]
            rows.append(dict(노선=rid, 모형=model, 첨두=worst["보통날소요_분"].max(), k=worst["k_보통날"].max(),
                             느린날=worst["느린날소요_분"].max(), 추가여유=worst["추가여유_85퍼센트_분"].max()))
        table(pd.DataFrame(rows).rename(columns={"모형": "혼잡 미반영(분)", "첨두": "평소(분)", "k": "혼잡계수", "느린날": "혼잡(분)",
                                                 "추가여유": "추가 여유(분)"}),
              fmt={"혼잡 미반영(분)": ".1f", "평소(분)": ".1f", "혼잡계수": ".2f", "혼잡(분)": ".1f", "추가 여유(분)": ".1f"})

        section("하루 동안 차내시간", "평소 속도 · 점선 = 혼잡 미반영")
        ff, cc = f[f["route_id"].isin(show)], cov[cov["route_id"].isin(show)]
        cs = alt.Scale(domain=list(DRT_HEX), range=list(DRT_HEX.values()))
        line = alt.Chart(ff).mark_line(point=True).encode(
            x=alt.X("시각:O", title="출발 시각(시)"), y=alt.Y("보통날소요_분:Q", title="차내시간(분)"),
            color=alt.Color("route_id:N", scale=cs),
            tooltip=["route_id", "시각", "모형소요_분", "보통날소요_분", "k_보통날"])
        chart(alt.layer(line, alt.Chart(cc).mark_rule(strokeDash=[4, 4]).encode(y="모형소요_분:Q", color=alt.Color("route_id:N", scale=cs))),
              height=180)

        section("트램을 놓치지 않으려면 필요한 추가 여유", "빨간 점선 = 기본 3분")
        pp = peak[peak["route_id"].isin(show)]
        bars = alt.Chart(pp.assign(시=pp["시각"].astype(str) + "시")).mark_bar().encode(
            x=alt.X("시:N", title=None, sort=None), xOffset="route_id:N",
            y=alt.Y("추가여유_85퍼센트_분:Q", title="추가 여유(분)"),
            color=alt.Color("route_id:N", scale=cs),
            tooltip=["route_id", "시각", "보통날소요_분", "느린날소요_분", "추가여유_85퍼센트_분", "느린날근거"])
        rule = alt.Chart(pd.DataFrame({"y": [3]})).mark_rule(strokeDash=[4, 4], color="#B5453A").encode(y="y:Q")
        chart(alt.layer(bars, rule), height=180)

        with st.expander("위례동 시군도 속도 분포 (VIEW-T)"):
            band = hourly.assign(시=hourly["주요시간대"].astype(str) + "시")
            b = alt.Chart(band).encode(x=alt.X("시:N", title=None, sort=None))
            chart(alt.layer(b.mark_rule(strokeWidth=2, color="#7f8a96").encode(y=alt.Y("v15:Q", title="km/h"), y2="v85:Q"),
                            b.mark_bar(size=22, opacity=0.5, color="#337EAF").encode(y="v25:Q", y2="v75:Q"),
                            b.mark_tick(size=26, thickness=3, color="#17334C").encode(y="v50:Q")), height=170)
            st.caption("선 15~85%, 막대 25~75%, 굵은 눈금 중앙값")
        with st.expander("노선-도로 매칭과 방법"):
            st.dataframe(cov, hide_index=True)
            st.markdown(f"- {sp['summary']['method']}\n- VIEW-T 는 성남 위례동, 07·08·17·18시만. 그 밖의 시각은 혼잡 속도 = 평소 속도\n"
                        "- 정차시간 제외 (경로 비교에서는 중간 정차를 더함)")

    fg = folium.FeatureGroup(name="DRT 노선")
    length = cov.set_index("route_id")["노선길이_m"]
    for rid in show:
        row = f[(f["route_id"] == rid) & (f["시각"] == hour)]
        if row.empty:
            continue
        row = row.iloc[0]
        mins = row["보통날소요_분"] if day == "보통 날" else row["느린날소요_분"]
        kmh = length[rid] / 1000 / (mins / 60) if mins else None
        color = next(c for lim, c, _ in SPEED_BINS if kmh is None or kmh < lim)
        path = route_geometry(rid)
        folium.PolyLine(path, color="#ffffff", weight=11, opacity=0.9).add_to(fg)
        folium.PolyLine(path, color=color, weight=7, opacity=0.95,
                        tooltip=f"DRT {rid} · {hour:02d}시 {router.speed_label(day)} · 평균 {kmh:.1f} km/h · 차내 {mins:.1f}분 (혼잡계수 "
                                f"{row['k_보통날'] if day == '보통 날' else row['k_느린날']:.2f})").add_to(fg)
    drt = router.drt_legs()
    for x in drt[drt["route_id"].isin(show)].itertuples():
        folium.CircleMarker([x.latitude, x.longitude], radius=6, color="#1c2733", weight=2.5, fill=True, fill_color="white",
                            fill_opacity=1, tooltip=f"DRT {x.route_id} · {x.stop_name} → {x.destination_name} "
                                                    f"(모형 차내 {x.ride_min:.1f}분)").add_to(fg)
    map_legend([("ln", c, f"DRT 평균 {t}") for _, c, t in SPEED_BINS] + [("pt", "#1c2733", "DRT 정류장")])
    return [fg]
