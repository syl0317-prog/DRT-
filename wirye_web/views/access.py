"""트램 접근성 모드 (RQ1): 지도에 격자별 보행거리, 패널에 요약·행정동·단지."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import webdata as w
from views.common import scroll_panel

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
        st.caption("OpenStreetMap 보행망으로 계산한 실제 걷는 거리. 2024 100m 격자 인구 가중, 보행 1.2 m/s.")
        target = st.segmented_control("지도에 표시: 가장 가까운", ["트램역", "버스정류장", "DRT정류장"], default="트램역",
                                      key="acc_target") or "트램역"
        st.caption(" · ".join(f"<span style='color:{c}'>●</span> {lab}" for _, c, lab in BINS) + " · 점 크기 = 인구",
                   unsafe_allow_html=True)
        with st.container(horizontal=True):
            st.metric("트램역 700m 밖", f"{s['population_share_tram_walk_over']['m700']:.1%}", border=True)
            st.metric("트램역 1km 밖", f"{s['population_share_tram_walk_over']['m1000']:.1%}", border=True)
        with st.container(horizontal=True):
            st.metric("보행 중앙값", f"{s['median_walk_min_populated']['tram']:.1f}분", border=True)
            st.metric("실제/직선 거리", f"{s['tram_detour_factor']['median']:.2f}배",
                      delta=f"가정 {s['tram_detour_factor']['assumed']}배", delta_color="off", border=True)

        st.markdown("**행정동별**")
        by = pd.DataFrame(s["by_dong"]).T.reset_index(names="행정동")
        st.dataframe(by, hide_index=True, column_config={
            "population": st.column_config.NumberColumn("인구", format="%d"),
            "tram_walk_over_700m": st.column_config.ProgressColumn("700m 밖", min_value=0, max_value=1, format="percent"),
            "tram_walk_over_1000m": st.column_config.ProgressColumn("1km 밖", min_value=0, max_value=1, format="percent"),
            "median_tram_walk_min": st.column_config.NumberColumn("중앙값(분)", format="%.1f")})

        band = pd.cut(grid["트램역_보행m"], [0, 300, 700, 1000, 1500, 10**9],
                      labels=["~300m", "300~700m", "700m~1km", "1~1.5km", "1.5km~"])
        dist = grid.assign(구간=band).groupby(["행정동", "구간"], observed=False)["인구"].sum().reset_index()
        st.altair_chart(alt.Chart(dist, height=220).mark_bar().encode(
            x=alt.X("구간:N", sort=None, title="트램역까지 걷는 거리"), y=alt.Y("인구:Q", title="인구"),
            color=alt.Color("행정동:N", legend=alt.Legend(orient="bottom", title=None))))

        st.markdown("**트램역에서 먼 단지**")
        st.dataframe(apts.sort_values("트램역_보행m", ascending=False)[["단지명", "트램역_가장가까운", "트램역_보행m", "DRT정류장_보행m"]],
                     hide_index=True, height=250, column_config={
                         "트램역_가장가까운": "가까운 트램역",
                         "트램역_보행m": st.column_config.NumberColumn("트램역(m)", format="%d"),
                         "DRT정류장_보행m": st.column_config.NumberColumn("DRT(m)", format="%d")})
        st.caption("단지 좌표 15곳은 OpenStreetMap 매칭값으로 현장 검증 필요.")

    col = f"{target}_보행m"
    fg = folium.FeatureGroup(name="접근성")
    for r in grid[grid["인구"] > 0].itertuples():
        d = getattr(r, col)
        color = next(c for lim, c, _ in BINS if d <= lim)
        folium.CircleMarker([r.lat, r.lon], radius=3 + min(r.인구, 1500) / 300, color=color, fill=True, fill_opacity=0.8,
                            weight=0, tooltip=f"{r.행정동} · 인구 {r.인구} · {target} {d:.0f} m "
                                              f"({getattr(r, f'{target}_가장가까운')})").add_to(fg)
    for r in apts.dropna(subset=["lat", "lon"]).itertuples():
        folium.Marker([r.lat, r.lon], tooltip=f"{r.단지명} · 트램역 {r.트램역_보행m:.0f} m",
                      icon=folium.Icon(color="lightgray", icon="building", prefix="fa")).add_to(fg)
    return [fg]
