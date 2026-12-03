import altair as alt
import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import webdata as w

st.caption("OpenStreetMap 보행 네트워크로 계산한 실제 걷는 거리입니다. 100m 격자 인구(2024) 가중, 보행속도 1.2 m/s 가정.")

try:
    acc = w.load_access()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

s, grid, apts = acc["summary"], acc["grid"], acc["apartments"]

with st.container(horizontal=True):
    st.metric("트램역 700m 밖 인구", f"{s['population_share_tram_walk_over']['m700']:.1%}", border=True)
    st.metric("트램역 1km 밖 인구", f"{s['population_share_tram_walk_over']['m1000']:.1%}", border=True)
    st.metric("트램역까지 보행 (중앙값)", f"{s['median_walk_min_populated']['tram']:.1f}분", border=True)
    st.metric("실제 걷는 거리 / 직선거리", f"{s['tram_detour_factor']['median']:.2f}배",
              delta=f"가정 {s['tram_detour_factor']['assumed']}배 대비", delta_color="off", border=True)

st.subheader("행정동별", anchor=False)
by = pd.DataFrame(s["by_dong"]).T.reset_index(names="행정동")
st.dataframe(by, hide_index=True, alt="행정동별 트램 접근성",
             column_config={
                 "population": st.column_config.NumberColumn("인구", format="%d"),
                 "tram_walk_over_700m": st.column_config.ProgressColumn("700m 밖", min_value=0, max_value=1, format="percent"),
                 "tram_walk_over_1000m": st.column_config.ProgressColumn("1km 밖", min_value=0, max_value=1, format="percent"),
                 "median_tram_walk_min": st.column_config.NumberColumn("보행 중앙값(분)", format="%.1f"),
             })

left, right = st.columns([3, 2])
with left, st.container(border=True):
    target = st.segmented_control("가장 가까운", ["트램역", "버스정류장", "DRT정류장"], default="트램역", key="acc_target")
    col = f"{target}_보행m"
    m = folium.Map(location=[37.475, 127.145], zoom_start=13, tiles="OpenStreetMap")
    folium.GeoJson(w.load_dongs(), style_function=lambda _: dict(color="#555", weight=1, fillOpacity=0)).add_to(m)
    bins = [(300, "#1a9850"), (700, "#91cf60"), (1000, "#fee08b"), (1500, "#fc8d59"), (10**9, "#d73027")]
    for r in grid[grid["인구"] > 0].itertuples():
        d = getattr(r, col)
        color = next(c for lim, c in bins if d <= lim)
        folium.CircleMarker([r.lat, r.lon], radius=3 + min(r.인구, 1500) / 300, color=color, fill=True,
                            fill_opacity=0.8, weight=0,
                            tooltip=f"{r.행정동} · 인구 {r.인구} · {target} {d:.0f} m ({getattr(r, f'{target}_가장가까운')})").add_to(m)
    st_folium(m, height=520, returned_objects=[], key="acc_map")
    st.caption("색: 300m 이하 · 700m · 1km · 1.5km · 그 이상. 점 크기: 격자 인구.")

with right, st.container(border=True):
    band = pd.cut(grid["트램역_보행m"], [0, 300, 700, 1000, 1500, 10**9],
                  labels=["~300m", "300~700m", "700m~1km", "1~1.5km", "1.5km~"])
    dist = grid.assign(구간=band).groupby(["행정동", "구간"], observed=False)["인구"].sum().reset_index()
    chart = alt.Chart(dist).mark_bar().encode(
        x=alt.X("구간:N", sort=None, title="트램역까지 걷는 거리"),
        y=alt.Y("인구:Q", title="인구"),
        color=alt.Color("행정동:N", legend=alt.Legend(orient="bottom")),
    )
    st.altair_chart(chart, alt="트램역 보행거리 구간별 인구")

st.subheader("단지별", anchor=False)
st.dataframe(
    apts.sort_values("트램역_보행m", ascending=False)[
        ["단지명", "세대수", "트램역_가장가까운", "트램역_보행m", "트램역_보행분", "버스정류장_보행m", "DRT정류장_가장가까운", "DRT정류장_보행m"]],
    hide_index=True, alt="단지별 보행거리",
    column_config={"트램역_보행m": st.column_config.NumberColumn("트램역(m)", format="%d"),
                   "트램역_보행분": st.column_config.NumberColumn("트램역(분)", format="%.1f"),
                   "버스정류장_보행m": st.column_config.NumberColumn("버스(m)", format="%d"),
                   "DRT정류장_보행m": st.column_config.NumberColumn("DRT(m)", format="%d")},
)
st.caption("단지 좌표 15곳은 OpenStreetMap 매칭값으로 현장 검증이 필요합니다.")
