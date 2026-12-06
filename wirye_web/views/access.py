"""트램 접근성 모드 (RQ1): 지도에 격자별 보행거리, 패널에 요약·행정동·단지."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import webdata as w
from views.common import map_legend, square_marker, chart, header, legend, metrics, note, scroll_panel, section, table

BINS = [(300, "#1a9850", "300m 이하"), (700, "#91cf60", "~700m"), (1000, "#fee08b", "~1km"),
        (1500, "#fc8d59", "~1.5km"), (10**9, "#d73027", "1.5km 넘음")]


def run():
    try:
        acc = w.load_access()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    s, grid, apts = acc["summary"], acc["grid"], acc["apartments"]

    with scroll_panel():
        header("트램 접근성 (RQ1)", "OpenStreetMap 보행망으로 계산한 실제 걷는 거리. 2024 100m 격자 인구 가중, 보행 1.2 m/s.")
        view = st.segmented_control("지도 표시", ["취약지역 히트맵", "격자별 거리"], default="취약지역 히트맵", key="acc_view") or "취약지역 히트맵"
        if view == "취약지역 히트맵":
            limit = st.segmented_control("트램역까지 걷는 거리 기준", ["700m 넘음", "1km 넘음"], default="700m 넘음", key="acc_limit") or "700m 넘음"
            target = "트램역"
            legend([("#FDE7A9", "낮음"), ("#F08A4B", ""), ("#B5453A", "기준 밖 인구 많음")], shape="sq")
            note("히트맵 = 트램역까지 걷는 거리가 기준을 넘는 100m 격자의 인구(가중치). DRT 가 필요한 곳을 보는 용도입니다.")
        else:
            target = st.segmented_control("가장 가까운", ["트램역", "버스정류장", "DRT정류장"], default="트램역",
                                          key="acc_target") or "트램역"
            legend([(c, lab) for _, c, lab in BINS] + [("#9aa3ad", "점 크기 = 인구")], shape="dot")
        section("트램역까지 걷는 거리", "인구 가중")
        metrics([("트램역 700m 밖", f"{s['population_share_tram_walk_over']['m700']:.1%}", "위례 전체 인구"),
                 ("트램역 1km 밖", f"{s['population_share_tram_walk_over']['m1000']:.1%}", "위례 전체 인구"),
                 ("보행 중앙값", f"{s['median_walk_min_populated']['tram']:.1f}분"),
                 ("실제/직선 거리", f"{s['tram_detour_factor']['median']:.2f}배", f"가정 {s['tram_detour_factor']['assumed']}배")])

        section("행정동별")
        by = pd.DataFrame(s["by_dong"]).T.reset_index(names="행정동")
        table(by[["행정동", "population", "tram_walk_over_700m", "tram_walk_over_1000m", "median_tram_walk_min"]]
              .rename(columns={"population": "인구", "tram_walk_over_700m": "700m 밖", "tram_walk_over_1000m": "1km 밖",
                               "median_tram_walk_min": "중앙값(분)"}),
              fmt={"인구": ",.0f", "700m 밖": ".1%", "1km 밖": ".1%", "중앙값(분)": ".1f"})

        section("거리 구간별 인구")
        band = pd.cut(grid["트램역_보행m"], [0, 300, 700, 1000, 1500, 10**9],
                      labels=["~300m", "300~700m", "700m~1km", "1~1.5km", "1.5km~"])
        dist = grid.assign(구간=band).groupby(["행정동", "구간"], observed=False)["인구"].sum().reset_index()
        chart(alt.Chart(dist).mark_bar().encode(
            x=alt.X("구간:N", sort=None, title="트램역까지 걷는 거리"), y=alt.Y("인구:Q", title=None),
            color=alt.Color("행정동:N")), height=180)

        section("트램역에서 먼 단지", "보행거리 긴 순")
        st.dataframe(apts.sort_values("트램역_보행m", ascending=False)[["단지명", "트램역_가장가까운", "트램역_보행m", "DRT정류장_보행m"]],
                     hide_index=True, height=230, column_config={
                         "트램역_가장가까운": "가까운 트램역",
                         "트램역_보행m": st.column_config.NumberColumn("트램역(m)", format="%d"),
                         "DRT정류장_보행m": st.column_config.NumberColumn("DRT(m)", format="%d")})
        note("단지 좌표 15곳은 OpenStreetMap 매칭값으로 현장 검증 필요.")

    col = f"{target}_보행m"
    fg = folium.FeatureGroup(name="접근성")
    if view == "취약지역 히트맵":
        from folium.plugins import HeatMap
        lim = 1000 if limit.startswith("1km") else 700
        far = grid[(grid["인구"] > 0) & (grid["트램역_보행m"] > lim)]
        top = float(far["인구"].max()) if len(far) else 1.0
        HeatMap([[r.lat, r.lon, r.인구 / top] for r in far.itertuples()], radius=22, blur=18, min_opacity=0.25, max_zoom=16,
                gradient={0.2: "#FDE7A9", 0.5: "#F08A4B", 0.85: "#B5453A", 1.0: "#7A1F1A"}).add_to(fg)
        for r in far.itertuples():   # 마우스를 올리면 격자 정보
            folium.CircleMarker([r.lat, r.lon], radius=4, weight=0, fill=True, fill_opacity=0,
                                tooltip=f"{r.행정동} · 인구 {r.인구} · 트램역 {r.트램역_보행m:.0f} m ({r.트램역_가장가까운})").add_to(fg)
    for r in (grid[grid["인구"] > 0].itertuples() if view != "취약지역 히트맵" else []):
        d = getattr(r, col)
        color = next(c for lim, c, _ in BINS if d <= lim)
        folium.CircleMarker([r.lat, r.lon], radius=3 + min(r.인구, 1500) / 300, color=color, fill=True, fill_opacity=0.8,
                            weight=0, tooltip=f"{r.행정동} · 인구 {r.인구} · {target} {d:.0f} m "
                                              f"({getattr(r, f'{target}_가장가까운')})").add_to(fg)
    for r in apts.dropna(subset=["lat", "lon"]).itertuples():
        square_marker(r.lat, r.lon, 9, "#ffffff", tooltip=f"{r.단지명} · 트램역 {r.트램역_보행m:.0f} m").add_to(fg)
    if view == "취약지역 히트맵":
        items = [("grad", "linear-gradient(90deg,#FDE7A9,#F08A4B,#B5453A,#7A1F1A)", f"트램역 {lim} m 넘는 인구")]
    else:
        items = [("dot", c, f"{target} {lab}") for _, c, lab in BINS]
    map_legend(items + [("sq", "#ffffff; border:1.5px solid #1c2733", "아파트 단지 (네모)")])
    return [fg]
