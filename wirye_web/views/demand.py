"""통행 수요 모드: 지도에 행정동별 출발 비중, 패널에 시간대·목적지 비중."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import webdata as w
from views.common import chart, header, metrics, note, scroll_panel, section


def run():
    try:
        od = w.load_od()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    s = od["summary"]
    share = s["share_outbound_by_origin_dong"]

    with scroll_panel():
        header("통행 수요", "수도권 생활이동 O-D 중 위례 3개 동 출발·도착 통행. 집계 기간을 몰라 건수 대신 비중만 표시합니다.")
        section("첨두 비중")
        metrics([("출근 07~09시 출발", f"{s['peak_share_outbound']['am_07_09']:.1%}"),
                 ("퇴근 17~19시 도착", f"{s['peak_share_inbound']['pm_17_19']:.1%}"),
                 ("위례 안 이동", f"{s['share_internal_of_outbound']:.1%}", "위례 출발 중")], per_row=3)

        section("시간대별 비중")
        h = od["hourly"].melt("출발시간대", var_name="구분", value_name="비중")
        h["구분"] = h["구분"].map({"위례출발_비중": "위례에서 출발", "위례도착_비중": "위례로 도착"})
        chart(alt.Chart(h).mark_line(point=True).encode(
            x=alt.X("출발시간대:O", title="시"), y=alt.Y("비중:Q", axis=alt.Axis(format="%"), title=None),
            color=alt.Color("구분:N", scale=alt.Scale(range=["#17334C", "#337EAF"]))), height=170)

        section("주요 목적지", "위례 출발 통행 중 비중 상위 10")
        unit = st.segmented_control("목적지 단위", ["시군구", "행정동"], default="시군구", key="dm_unit",
                                    label_visibility="collapsed") or "시군구"
        t = od["top"][od["top"]["단위"] == unit].head(10)
        chart(alt.Chart(t).mark_bar(color="#337EAF").encode(
            x=alt.X("비중:Q", axis=alt.Axis(format="%"), title=None),
            y=alt.Y("목적지:N", sort="-x", title=None, axis=alt.Axis(labelLimit=150))), height=230)
        note("지도: 행정동 색이 진할수록 위례 출발 통행 중 비중이 큼")

    fg = folium.FeatureGroup(name="출발 비중")
    top = max(share.values())
    for feat in w.load_dongs()["features"]:
        v = share.get(feat["properties"]["name"], 0)
        folium.GeoJson(feat, style_function=lambda _, v=v: dict(color="#17334C", weight=1.5, fillColor="#337EAF",
                                                                  fillOpacity=0.15 + 0.45 * v / top),
                       tooltip=f"{feat['properties']['name']} · 위례 출발 통행의 {v:.1%}").add_to(fg)
    return [fg]
