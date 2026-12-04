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


LEGEND_HTML = """
<div class="wy-legend">
  <div class="wy-legend-title">범례</div>
  <div><span class="ln" style="background:#7b2d8e"></span>위례선 트램 본선</div>
  <div><span class="ln" style="background:#c39bd3"></span>위례선 트램 지선</div>
  <div><span class="pt" style="border-color:#7b2d8e"></span>트램 정거장</div>
  <div><span class="pt" style="border-color:#1f77b4;width:7px;height:7px"></span>버스 정류장</div>
  __DRT__
  <div><span class="ln" style="background:#555;height:1px"></span>행정동 경계</div>
</div>
<style>
.wy-legend{position:absolute;left:10px;bottom:62px;z-index:800;background:#fff;border:1px solid #c9ced5;
  padding:6px 9px;font:12px/1.65 'Pretendard Variable',Pretendard,'Malgun Gothic',sans-serif;color:#1c2733}
.wy-legend-title{font-weight:700;color:#17334C;border-bottom:1px solid #e3e6ea;margin-bottom:3px}
.wy-legend .ln{display:inline-block;width:18px;height:4px;vertical-align:middle;margin-right:6px}
.wy-legend .pt{display:inline-block;width:9px;height:9px;border:2px solid;border-radius:50%;background:#fff;vertical-align:middle;margin:0 9px 0 3px}
.folium-map,#map_div{height:100vh !important}
.wy-muted{filter:saturate(.18) brightness(1.04) contrast(.92)}
html,body{margin:0;height:100%}
</style>
"""


def legend_html() -> str:
    drt = "".join(f'<div><span class="ln" style="background:{c}"></span>DRT {rid}</div>' for rid, c in DRT_HEX.items())
    return LEGEND_HTML.replace("__DRT__", drt)


def base_map() -> folium.Map:
    """모든 모드에서 같은 바탕: 저채도 지도 + 행정동 경계 + 위례선 트램 + 범례. 모드별 레이어는 FeatureGroup 으로 얹습니다."""
    m = folium.Map(location=CENTER, zoom_start=ZOOM, tiles=None, control_scale=True)
    # 저채도 지도 = OSM 타일에 채도 낮춤 필터 (CARTO 는 API 키가 필요해져서 쓰지 않음)
    folium.TileLayer("OpenStreetMap", name="저채도 지도", control=True, className="wy-muted").add_to(m)
    folium.TileLayer("OpenStreetMap", name="일반 지도 (OSM)", control=True, show=False).add_to(m)
    folium.LayerControl(position="topright", collapsed=True).add_to(m)
    folium.GeoJson(w.load_dongs(), style_function=lambda _: dict(color="#555", weight=1.2, fill=False, dashArray="4 3"),
                   tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["행정동"]), control=False).add_to(m)
    for rid, (color, label) in TRAM.items():
        folium.PolyLine(w.route_path(rid), color=color, weight=6, opacity=0.9, tooltip=label).add_to(m)
    for rid, (color, _) in TRAM.items():
        for r in w.route_stops(rid).itertuples():
            folium.CircleMarker([r.lat, r.lon], radius=7, color=color, weight=3, fill=True, fill_color="white",
                                fill_opacity=1, tooltip=f"트램 · {r.stop_name}").add_to(m)
    m.get_root().html.add_child(folium.Element(legend_html()))
    return m


def tram_points() -> list:
    pts = []
    for rid in TRAM:
        for r in w.route_stops(rid).itertuples():
            pts.append((r.lat, r.lon, "tram", r.stop_id, r.stop_name))
    return pts


def scroll_panel():
    """오른쪽 패널: 화면 높이에 맞춘 단일 스크롤 영역 (높이는 streamlit_app 의 CSS 가 화면에 맞춰 덮어씀)."""
    return st.container(height=MAP_H - 50, border=False, key="side_panel")


KIND_STYLE = {"관측": ("#17334C", "#fff"), "추정": ("#fff", "#B5453A"), "가정": ("#fff", "#7F8A96"), "분석": ("#fff", "#337EAF")}


def kind_badges(kinds: list[tuple[str, str]]) -> str:
    """자료 성격 표시: [("관측", "KTDB 속도"), ("추정", "시뮬레이션")] → 작은 라벨 HTML."""
    out = []
    for k, text in kinds:
        bg, fg = KIND_STYLE.get(k, ("#fff", "#555"))
        border = fg if bg == "#fff" else bg
        out.append(f'<span class="wy-kind" style="background:{bg};color:{fg if bg == "#fff" else "#fff"};border-color:{border}">{k}</span>'
                   f'<span class="wy-kind-text">{text}</span>')
    return '<div class="wy-kinds">' + "".join(out) + "</div>"


# ── 패널 공통 규격 ─────────────────────────────────────────────
# 모든 모드 패널은 header → (조건) → section 순서, 지표는 metrics(), 작은 요약표는 table(), 그래프는 chart() 로 통일.
def header(title: str, desc: str | None = None):
    """패널 제목 + 한 줄 설명."""
    st.html(f'<div class="wy-h">{title}</div>' + (f'<div class="wy-desc">{desc}</div>' if desc else ""))


def section(title: str, note: str | None = None):
    """패널 안 구역 머리. note 는 오른쪽 회색 보조 설명."""
    st.html(f'<div class="wy-sec"><span>{title}</span>' + (f"<small>{note}</small>" if note else "") + "</div>")


def legend(items: list[tuple[str, str]], shape: str = "sq"):
    """색 칩 범례: [(색, 이름), ...]. shape = sq(사각) / ln(선) / dot(원)."""
    chip = {"sq": "width:10px;height:10px", "ln": "width:16px;height:3px", "dot": "width:9px;height:9px;border-radius:50%"}[shape]
    st.html('<div class="wy-leg">' + "".join(
        f'<span><i style="background:{c};{chip}"></i>{t}</span>' for c, t in items) + "</div>")


def metrics(items: list[tuple], per_row: int = 2):
    """지표 묶음: [(라벨, 값, 보조문구|None, 도움말|None), ...] 를 한 줄 per_row 개로."""
    for i in range(0, len(items), per_row):
        with st.container(horizontal=True, gap="small"):
            for it in items[i:i + per_row]:
                label, value, sub, help_ = (list(it) + [None, None])[:4]
                st.metric(label, value, delta=sub, delta_color="off", help=help_)


def table(df, fmt: dict | None = None, height: int | None = None):
    """작은 요약표 (HTML, 시뮬레이션 결과표와 같은 모양). 큰 표는 st.dataframe 을 그대로 씀."""
    fmt = fmt or {}
    head = "".join(f"<th>{c}</th>" for c in df.columns)
    rows = []
    for r in df.itertuples(index=False):
        cells = []
        for c, v in zip(df.columns, r):
            f = fmt.get(c)
            cells.append(f"<td>{f(v) if callable(f) else (format(v, f) if f else v)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    style = f' style="max-height:{height}px;overflow-y:auto"' if height else ""
    st.html(f'<div class="wy-tbl"{style}><table><tr>{head}</tr>{"".join(rows)}</table></div>')


def chart(c, height: int | None = None):
    """Altair 그래프 공통 스타일: 테두리 없음, 작은 축 글씨, 범례 아래."""
    if height:
        c = c.properties(height=height)
    c = (c.configure_view(stroke=None)
          .configure_axis(labelFontSize=10.5, titleFontSize=11, titleColor="#5b6773", labelColor="#5b6773",
                          gridColor="#E9ECF0", domainColor="#C9CED5", tickColor="#C9CED5")
          .configure_legend(orient="bottom", title=None, labelFontSize=10.5, symbolSize=60))
    st.altair_chart(c, width="stretch")


def note(text: str):
    """패널 맨 아래 작은 주석 (자료 한계·좌표 검증 등)."""
    st.html(f'<div class="wy-note">{text}</div>')
