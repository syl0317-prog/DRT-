"""도로 속도 모드 (RQ3): 지도에 노선별 DRT 정류장, 패널에 시간대 차내시간·필요 여유."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import router
import webdata as w
from views.common import DRT_COLORS, DRT_HEX, chart, header, scroll_panel, section, table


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
        header("도로 속도 · 환승 여유 (RQ3)", "DRT 노선을 실제 도로에 붙여 계산한 차내시간. 보통 날 = KTDB 2024 시간대 중앙값, "
               "느린 날 = VIEW-T 2025-12 하위 15%. 캡스톤 OSRM 모형 대비 배수가 혼잡계수 k.")
        pick = st.segmented_control("노선", ["전체"] + routes, default="전체", key="sp_route") or "전체"
        show = routes if pick == "전체" else [pick]
        section("첨두 차내시간", "07·08·17·18시 중 최대, 보통 날")
        rows = []
        for rid in show:
            worst = peak[peak["route_id"] == rid]
            model = cov.loc[cov["route_id"] == rid, "모형소요_분"].iat[0]
            rows.append(dict(노선=rid, 모형=model, 첨두=worst["보통날소요_분"].max(), k=worst["k_보통날"].max(),
                             느린날=worst["느린날소요_분"].max(), 추가여유=worst["추가여유_85퍼센트_분"].max()))
        table(pd.DataFrame(rows).rename(columns={"모형": "모형(분)", "첨두": "첨두(분)", "k": "혼잡계수", "느린날": "느린 날(분)",
                                                 "추가여유": "추가 여유(분)"}),
              fmt={"모형(분)": ".1f", "첨두(분)": ".1f", "혼잡계수": ".2f", "느린 날(분)": ".1f", "추가 여유(분)": ".1f"})

        section("하루 동안 차내시간", "보통 날 · 점선 = 모형")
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
            st.markdown(f"- {sp['summary']['method']}\n- VIEW-T 는 성남 위례동, 07·08·17·18시만. 그 밖의 시각은 느린 날 = 보통 날\n"
                        "- 정차시간 제외 (경로 비교에서는 중간 정차를 더함)")

    fg = folium.FeatureGroup(name="DRT 노선")
    drt = router.drt_legs()
    for x in drt[drt["route_id"].isin(show)].itertuples():
        folium.Marker([x.latitude, x.longitude], tooltip=f"DRT {x.route_id} · {x.stop_name} → {x.destination_name} "
                                                         f"(모형 차내 {x.ride_min:.1f}분)",
                      icon=folium.Icon(color=DRT_COLORS.get(x.route_id, "gray"), icon="bus", prefix="fa")).add_to(fg)
    return [fg]
