"""한 화면 구조의 공통 요소: 바탕 지도(행정동·트램), 색, 패널 높이."""
import math

import folium
import jinja2
import streamlit as st
from folium.plugins import HeatMap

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
  <div class="wy-legend-items"></div>
  <div><span class="ln" style="background:#555;height:1px"></span>행정동 경계</div>
</div>
<style>
.wy-legend{position:absolute;left:10px;bottom:62px;z-index:800;background:#fff;border:1px solid #c9ced5;
  padding:6px 9px;font:12px/1.65 'Pretendard Variable',Pretendard,'Malgun Gothic',sans-serif;color:#1c2733}
.wy-legend-title{font-weight:700;color:#17334C;border-bottom:1px solid #e3e6ea;margin-bottom:3px}
.wy-legend .ln{display:inline-block;width:18px;height:4px;vertical-align:middle;margin-right:6px}
.wy-legend .dash{display:inline-block;width:18px;height:0;border-top:3px dashed;vertical-align:middle;margin-right:6px}
.wy-legend .dot{display:inline-block;width:9px;height:9px;border-radius:50%;vertical-align:middle;margin:0 9px 0 3px}
.wy-legend .sq{display:inline-block;width:10px;height:10px;vertical-align:middle;margin:0 8px 0 2px}
.wy-legend .grad{display:inline-block;width:18px;height:9px;vertical-align:middle;margin-right:6px}
.wy-legend .pt{display:inline-block;width:9px;height:9px;border:2px solid;border-radius:50%;background:#fff;vertical-align:middle;margin:0 9px 0 3px}
.folium-map,#map_div{height:100vh !important}
.wy-muted{filter:saturate(.18) brightness(1.04) contrast(.92)}
html,body{margin:0;height:100%}
</style>
"""


def legend_html(items=()) -> str:
    """items: (모양, 색, 이름). 모양 = ln 선 · dash 점선 · pt 흰 원 · dot 색 원 · sq 네모 · grad 그러데이션(색 자리에 CSS gradient)."""
    html = []
    for shape, color, label in items:
        if shape == "pt":
            st_ = f"border-color:{color};width:7px;height:7px"
        elif shape == "dash":
            st_ = f"border-color:{color}"
        else:
            st_ = f"background:{color}"
        html.append(f'<div><span class="{shape}" style="{st_}"></span>{label}</div>')
    return "".join(html)


class _LegendSetter(folium.MacroElement):
    """지도 범례의 모드별 칸을 바꿈. 바탕 지도는 다시 그리지 않으므로 레이어 스크립트로 내용만 교체."""
    _template = jinja2.Template("""{% macro script(this, kwargs) %}
(function(){var el=document.querySelector('.wy-legend-items'); if(el){el.innerHTML={{ this.html|tojson }};}})();
{% endmacro %}""")

    def __init__(self, html):
        super().__init__()
        self._name = "LegendSetter"
        self.html = html


def legend_group(items) -> folium.FeatureGroup:
    fg = folium.FeatureGroup(name="범례", control=False)
    _LegendSetter(legend_html(items)).add_to(fg)
    return fg


def square_marker(lat, lon, size, fill, border="#1c2733", tooltip=None, rotate=0, opacity=1.0):
    """네모 표시 (RegularPolygonMarker 플러그인은 st_folium 에서 원 표시를 깨뜨려서 HTML 아이콘으로 그림)."""
    html = (f'<div style="width:{size}px;height:{size}px;background:{fill};opacity:{opacity};border:1.5px solid {border};'
            f'box-sizing:border-box;transform:rotate({rotate}deg)"></div>')
    return folium.Marker([lat, lon], tooltip=tooltip,
                         icon=folium.DivIcon(html=html, icon_size=(size, size), icon_anchor=(size / 2, size / 2), class_name="wy-sq"))


def map_legend(items):
    """모드 화면이 지도 범례에 넣을 항목을 정함 (그 모드 지도에 실제로 그린 것만)."""
    st.session_state["_map_legend"] = list(items)


DRT_LEGEND = [("ln", c, f"DRT {rid}") for rid, c in DRT_HEX.items()]


def base_map() -> folium.Map:
    """모든 모드에서 같은 바탕: 저채도 지도 + 행정동 경계 + 위례선 트램 + 범례. 모드별 레이어는 FeatureGroup 으로 얹습니다."""
    m = folium.Map(location=CENTER, zoom_start=ZOOM, tiles=None, control_scale=True)
    # 저채도 지도 = OSM 타일에 채도 낮춤 필터 (CARTO 는 API 키가 필요해져서 쓰지 않음)
    folium.TileLayer("OpenStreetMap", name="저채도 지도", control=True, className="wy-muted").add_to(m)
    folium.TileLayer("OpenStreetMap", name="일반 지도 (OSM)", control=True, show=False).add_to(m)
    folium.LayerControl(position="topright", collapsed=True).add_to(m)
    from folium.plugins import Fullscreen
    Fullscreen(position="topleft", title="전체화면", title_cancel="전체화면 끝내기").add_to(m)
    folium.GeoJson(w.load_dongs(), style_function=lambda _: dict(color="#555", weight=1.2, fill=False, dashArray="4 3"),
                   tooltip=folium.GeoJsonTooltip(fields=["name"], aliases=["행정동"]), control=False).add_to(m)
    for rid, (color, label) in TRAM.items():
        folium.PolyLine(w.route_path(rid), color=color, weight=6, opacity=0.9, tooltip=label).add_to(m)
    for rid, (color, _) in TRAM.items():
        for r in w.route_stops(rid).itertuples():
            folium.CircleMarker([r.lat, r.lon], radius=7, color=color, weight=3, fill=True, fill_color="white",
                                fill_opacity=1, tooltip=f"트램 · {r.stop_name}").add_to(m)
    m.get_root().html.add_child(folium.Element(LEGEND_HTML))
    # 모드별 레이어(히트맵)는 나중에 붙으므로 플러그인 스크립트를 바탕 지도에 미리 넣어 둠
    # (st_folium 은 header 의 <script src> 를 지우고 지도 자식의 default_js 만 불러오므로 빈 요소에 실어 둠)
    _ScriptPreload().add_to(m)
    return m


class _ScriptPreload(folium.elements.JSCSSMixin, folium.MacroElement):
    """화면에 아무것도 그리지 않고 HeatMap 스크립트만 불러오게 하는 요소."""
    default_js = list(HeatMap.default_js)
    _template = jinja2.Template("")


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


# ── 통합 검색 · 선택 강조 ───────────────────────────────────────
def drt_geometry() -> dict:
    import router
    return router.drt_geometry()


def search_index() -> dict:
    import router
    return _search_index(router.drt_stops_version())


@st.cache_data(show_spinner=False, max_entries=4)
def _search_index(version) -> dict:
    """검색어 → (종류, id, lat, lon, 이름). 정류장·노선·아파트 단지를 한 목록으로."""
    import router
    idx = {}
    for rid, (_, label) in TRAM.items():
        for r in w.route_stops(rid).itertuples():
            idx.setdefault(f"트램역 · {r.stop_name}", ("tram", r.stop_id, r.lat, r.lon, r.stop_name))
    for r in router.drt_legs().itertuples():
        idx[f"DRT 정류장 · {r.route_id} {r.stop_name}"] = ("drt", r.stop_id, r.latitude, r.longitude, r.stop_name)
    s = w.load_feed()["stops"]
    tram_ids = {v[1] for v in idx.values() if v[0] == "tram"}
    for r in s[s["stop_id"].isin(w.wirye_stop_ids() - tram_ids)].itertuples():
        idx.setdefault(f"버스 정류장 · {r.stop_name}", ("bus", r.stop_id, r.lat, r.lon, r.stop_name))
    try:
        for r in w.load_access()["apartments"].dropna(subset=["lat", "lon"]).itertuples():
            idx[f"단지 · {r.단지명}"] = ("apt", r.단지명, r.lat, r.lon, r.단지명)
    except w.MissingData:
        pass
    geo = drt_geometry()
    dest = router.drt_legs().groupby("route_id")["destination_name"].first()
    for rid, g in geo.items():
        mid = g["path"][len(g["path"]) // 2]
        idx[f"노선 · DRT {rid} → {dest.get(rid, '')}"] = ("route", rid, mid[0], mid[1], f"DRT {rid}")
    rs = w.route_summary()
    for r in rs[rs["위례정류장"] > 0].itertuples():
        path = w.route_path(r.route_id)
        if len(path) < 2:
            continue
        mid = path[len(path) // 2]
        kind = "트램" if r.route_id in TRAM else ("버스" if "버스" in r.수단 else r.수단)
        idx.setdefault(f"노선 · {kind} {r.노선}", ("route", r.route_id, mid[0], mid[1], r.노선))
    return idx


def on_search():
    """검색에서 고르면: 교통망 모드로 가서 그 객체를 선택·강조하고 지도를 옮김."""
    label = st.session_state.get("search_box")
    if not label:
        return
    kind, oid, lat, lon, name = search_index()[label]
    st.session_state.net_selected = (lat, lon, kind, oid, name)
    st.session_state.map_focus = (round(lat, 6), round(lon, 6), 15 if kind == "route" else 17)
    mode, sub_key, sub = st.session_state["_net_mode"]
    st.session_state.mode = mode
    st.session_state[sub_key] = sub


def search_box():
    st.selectbox("통합 검색", list(search_index()), index=None, key="search_box", on_change=on_search,
                 placeholder="정류장 · 노선 · 아파트 단지 검색", label_visibility="collapsed")


def route_geometry(rid: str) -> list:
    geo = drt_geometry()
    return geo[rid]["path"] if rid in geo else w.route_path(rid)


def highlight_group():
    """선택(클릭·검색)한 객체를 지도에서 강조."""
    sel = st.session_state.get("net_selected")
    if not sel:
        return None
    lat, lon, kind, oid, name = sel
    fg = folium.FeatureGroup(name="선택 강조")
    if kind == "route":
        path = route_geometry(oid)
        folium.PolyLine(path, color="#17334C", weight=12, opacity=0.25).add_to(fg)
        folium.PolyLine(path, color=DRT_HEX.get(oid, "#17334C"), weight=5, opacity=1, tooltip=name).add_to(fg)
    else:
        folium.CircleMarker([lat, lon], radius=17, color="#17334C", weight=3, fill=True, fill_color="#337EAF",
                            fill_opacity=0.12).add_to(fg)
    folium.Marker([lat, lon], icon=folium.DivIcon(
        icon_size=(0, 0), icon_anchor=(-14, 30),
        html=f'<div style="background:#17334C;color:#fff;font:600 11.5px Pretendard,sans-serif;padding:2px 7px;'
             f'white-space:nowrap;display:inline-block">{name}</div>')).add_to(fg)
    return fg
