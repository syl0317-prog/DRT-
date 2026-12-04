"""한 화면 구조의 공통 요소: 바탕 지도(행정동·트램), 색, 패널 높이."""
import math

import folium
import streamlit as st

import webdata as w

MAP_H = 580   # 노트북(높이 900px 안팎) 한 화면에 들어가도록
CENTER = (37.4745, 127.141)
ZOOM = 14
DRT_COLORS = {"R01": "red", "R02": "orange", "R03": "green", "R04": "blue"}
DRT_HEX = {"R01": "#d63e2a", "R02": "#f69730", "R03": "#72b026", "R04": "#38aadd"}
TRAM = {"TRAM_WIRYE_MAIN": ("#7b2d8e", "위례선 본선 (가정 시간표)"), "TRAM_WIRYE_BRANCH": ("#c39bd3", "위례선 지선 (추정)")}


def dist_m(lat1, lon1, lat2, lon2):
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def base_map() -> folium.Map:
    """모든 모드에서 같은 바탕: 행정동 경계 + 위례선 트램. 모드별 레이어는 FeatureGroup 으로 얹습니다."""
    m = folium.Map(location=CENTER, zoom_start=ZOOM, tiles="OpenStreetMap", control_scale=True)
    folium.GeoJson(w.load_dongs(), style_function=lambda _: dict(color="#555", weight=1.5, fill=False),
                   tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["행정동"])).add_to(m)
    for rid, (color, label) in TRAM.items():
        folium.PolyLine(w.route_path(rid), color=color, weight=6, opacity=0.9, tooltip=label).add_to(m)
    for rid, (color, _) in TRAM.items():
        for r in w.route_stops(rid).itertuples():
            folium.CircleMarker([r.lat, r.lon], radius=7, color=color, weight=3, fill=True, fill_color="white",
                                fill_opacity=1, tooltip=f"트램 · {r.stop_name}").add_to(m)
    return m


def tram_points() -> list:
    pts = []
    for rid in TRAM:
        for r in w.route_stops(rid).itertuples():
            pts.append((r.lat, r.lon, "tram", r.stop_id, r.stop_name))
    return pts


def scroll_panel():
    """오른쪽 패널: 지도 높이에 맞춘 스크롤 영역."""
    return st.container(height=MAP_H - 50, border=False)
