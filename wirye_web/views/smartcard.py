"""대중교통 이용 모드 (교통카드, 버스·지하철): 지도에 정류장별 승하차, 패널에 수요·필요 차량.
원자료는 비공개. 집계값만 표시 (자료 제공 측 허락, 하루 5건 미만 정류장·구간 제외)."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import webdata as w
from views.common import DRT_HEX, map_legend, square_marker, chart, header, legend, metrics, note, scroll_panel, section, table

DONG_COLORS = {"장지동": "#1f77b4", "거여동": "#2ca02c", "창곡동": "#d62728", "학암동": "#9467bd", "복정동": "#8c564b"}


def run():
    try:
        sc = w.load_smartcard()
    except w.MissingData:
        with scroll_panel():
            # 공개 웹: 이용 조건상 원본·집계·수치를 올릴 수 없어 분석 내용만 안내 (개발용 경로·명령은 보이지 않게)
            header("교통카드 이용", "교통카드(TCD) 승하차 기록으로 위례 안 버스·지하철 통행과 DRT 잠재 수요를 분석한 화면입니다.")
            section("공개 웹에서는 제공하지 않음")
            st.html('<div class="wy-desc">자료 제공 기관의 이용 조건(프로젝트 외 사용·외부 공개 금지)에 따라 원본과 집계 수치를 '
                    '공개 웹에 올리지 않았습니다. 발표에서는 원본이 있는 컴퓨터에서 직접 시연합니다.</div>')
            section("이 화면에서 보는 것")
            st.html('<div class="wy-desc">· 위례 4개 동 안 평일 버스·지하철 통행과 시간대 분포<br>'
                    '· 정류장별 승하차 (지도)<br>· DRT 노선별 트램역으로 가는 잠재 수요와 필요 차량 대수</div>')
            note("공개 웹의 DRT 시뮬레이션·AI 답변은 교통카드 자료 대신 격자 인구 기반 공개 추정 수요를 씁니다.")
        return []
    s, hourly, stops, drt, fleet = sc["summary"], sc["hourly"], sc["stops"], sc["drt"], sc["fleet"]

    with scroll_panel():
        has_subway = "subway_trip_share" in s
        header("교통카드 이용", "교통카드(TCD) 2024-05-20~24 평일 평균, 위례 4개 동 안 " +
               ("버스·지하철 통행 (지하철역 거여·장지·복정·남위례 포함)." if has_subway else "버스 통행 (지하철 통행 없음).") +
               " 위례 밖으로 나가거나 들어오는 통행은 없음.")
        st.html('<div class="wy-note" style="border:0;margin:0">자료: 수도권 교통카드 이용내역(TCD, 한국교통안전공단) · '
                '원자료 비공개, 집계값만 표시</div>')
        section("평일 통행")
        items = [("평일 하루 통행", f"{s['trips_per_weekday']:,}건")]
        if has_subway:
            items.append(("지하철 포함 통행", f"{s['subway_trip_share']:.0%}"))
        items += [("트램역 300m 도착", f"{s['tram_area_share']:.0%}"), ("출근 07~09시", f"{s['am_peak_share']:.0%}"),
                  ("교통약자", f"{s['weak_user_share']:.0%}", "경로·장애인·어린이")]
        metrics(items, per_row=3 if len(items) == 5 else 2)

        section("시간대별 평일 통행", "첫 승차 시각 기준")
        h = hourly[hourly["시"].between(4, 23)].melt("시", var_name="구분", value_name="통행 수")
        chart(alt.Chart(h).mark_bar().encode(
            x=alt.X("시:O", title=None), y=alt.Y("통행 수:Q", title=None, stack=None),
            color=alt.Color("구분:N", scale=alt.Scale(range=["#337EAF", "#D9822B", "#17334C"])), opacity=alt.value(0.8)), height=170)

        section("DRT 잠재 수요", "정류장 근처 출발 → 트램역 근처 도착")
        chart(alt.Chart(drt[drt["시"].between(5, 23)]).mark_line(point=True).encode(
            x=alt.X("시:O", title=None), y=alt.Y("트램역행_잠재수요:Q", title="시간당 통행"),
            color=alt.Color("route_id:N", scale=alt.Scale(domain=list(DRT_HEX), range=list(DRT_HEX.values())))), height=170)

        section("필요 차량", f"정원 {s['assumptions']['capacity']}인승 · 왕복 = 평소 속도 차내시간 × 2 + 방향 전환 "
                f"{s['assumptions']['turnaround_min']:g}분")
        share = st.segmented_control("DRT 전환율", sorted(fleet["전환율"].unique()), default=0.3,
                                     format_func=lambda x: f"전환율 {x:.0%}", key="sc_share", label_visibility="collapsed")
        fl = fleet[fleet["전환율"] == (share or 0.3)].drop(columns=["전환율"])
        table(fl.rename(columns={"route_id": "노선", "첨두1시간_잠재수요": "출퇴근 1시간 잠재", "DRT_수요": "DRT 수요/시", "왕복_분": "왕복(분)",
                                 "차량1대_시간당수송": "1대 수송/시", "필요차량": "필요 차량"}),
              fmt={"출퇴근 1시간 잠재": ".0f", "DRT 수요/시": ".1f", "왕복(분)": ".1f", "1대 수송/시": ".0f"})

        if has_subway and s.get("subway_od_per_weekday"):
            with st.expander("위례 안 지하철 역간 이동 (평일 하루)", icon=":material/subway:"):
                od = sorted(((k, v) for k, v in s["subway_od_per_weekday"].items() if k.split("→")[0] != k.split("→")[1]),
                            key=lambda kv: -kv[1])
                table(pd.DataFrame([dict(구간=k, 통행=v) for k, v in od]), fmt={"통행": ".0f"})
                st.caption("장지↔거여는 직선 2~3km지만 지하철로는 약 5km를 돌아감 (경로우대 무료 이용이 많음)")
        legend([(c, d) for d, c in DONG_COLORS.items()] + [("#555", "지하철역(네모)")], shape="dot")
        note("지도 원 크기 = 승차+하차 (하루 5건 미만 정류장 제외)")

    fg = folium.FeatureGroup(name="승하차")
    for x in stops.itertuples():
        if getattr(x, "수단", "버스") == "지하철":
            square_marker(x.lat, x.lon, int(10 + min(x.합계, 800) ** 0.5 / 1.5), "#555", border="#333", opacity=0.8,
                          tooltip=f"지하철 {x.정류장} ({x.동}) · 승차 {x.승차:.0f} · 하차 {x.하차:.0f}").add_to(fg)
            continue
        folium.CircleMarker([x.lat, x.lon], radius=3 + min(x.합계, 500) ** 0.5 / 2, color=DONG_COLORS.get(x.동, "#777"),
                            fill=True, fill_opacity=0.6, weight=0,
                            tooltip=f"{x.정류장} ({x.동}) · 승차 {x.승차:.0f} · 하차 {x.하차:.0f}").add_to(fg)
    map_legend([("dot", c, f"{d} 정류장 (크기 = 이용)") for d, c in DONG_COLORS.items()] + [("sq", "#555", "지하철역")])
    return [fg]
