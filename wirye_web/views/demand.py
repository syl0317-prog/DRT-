"""통행 수요 모드: 지도에 행정동별 출발 비중, 패널에 시간대·목적지 비중."""
import altair as alt
import folium
import pandas as pd
import streamlit as st

import webdata as w
from views.common import map_legend, chart, header, metrics, note, scroll_panel, section


def run():
    try:
        od = w.load_od()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    s = od["summary"]
    share = s["share_outbound_by_origin_dong"]

    with scroll_panel():
        header("통행 수요", "수도권 생활이동 출발지–도착지(O-D) 자료 중 위례 3개 동에서 출발하거나 도착하는 통행. "
               "집계 기간을 알 수 없어 건수 대신 비중만 표시합니다.")
        internal = s["share_internal_of_outbound"]
        st.html(f'<div style="border-left:4px solid #17334C;background:#f3f5f8;padding:8px 11px;margin:2px 0 6px">'
                f'<div style="font-size:12px;color:#5b6672">위례에서 출발한 통행 중 위례 안에서 끝나는 비중</div>'
                f'<div style="font:700 26px/1.2 Pretendard,sans-serif;color:#17334C">{internal:.0%}</div>'
                f'<div style="font-size:12px;color:#1c2733">위례 안 짧은 이동이 많다 = 단지↔트램역을 잇는 DRT 의 몫이 있다는 근거</div></div>')
        section("이 화면이 필요한 이유")
        st.markdown("\n".join([
            "- **시뮬레이션 수요의 시간대 배분**: DRT 시뮬레이션의 시간대별 승객 수 = 인구 × 통행 × 이 화면의 ‘위례에서 출발’ 시간대 비중",
            "- **방향**: 위례 출발 통행 = 단지 → DRT → 트램역 환승 방향 (시뮬레이션이 보는 방향)",
            "- **출퇴근 시간대 근거**: 07–09시·17–19시를 분석 시간대로 잡은 이유"]))
        section("출퇴근 시간대 비중")
        metrics([("출근 07~09시 출발", f"{s['peak_share_outbound']['am_07_09']:.1%}"),
                 ("퇴근 17~19시 도착", f"{s['peak_share_inbound']['pm_17_19']:.1%}")], per_row=2)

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
        note("지도: 선 굵기 = 위례 출발 통행 중 비중(%)이며 통행량이 아닙니다(집계 기간 미확인). 위례 3개 동 안 이동은 행정동 색으로 표시. "
             "목적지 위치는 행정동 경계의 대표점.")

    fg = folium.FeatureGroup(name="출발 비중")
    top = max(share.values())
    for feat in w.load_dongs()["features"]:
        v = share.get(feat["properties"]["name"], 0)
        folium.GeoJson(feat, style_function=lambda _, v=v: dict(color="#17334C", weight=1.5, fillColor="#337EAF",
                                                                  fillOpacity=0.15 + 0.45 * v / top),
                       tooltip=f"{feat['properties']['name']} · 위례 출발 통행의 {v:.1%}").add_to(fg)
    # OD 흐름: 위례 → 주요 목적지, 선 굵기 = 비중 (통행량 아님)
    pts = load_points()
    if pts is not None:
        t = od["top"][od["top"]["단위"] == unit].head(10).merge(pts, on=["단위", "목적지"])
        origin = wirye_center()
        t = t[~t["목적지"].str.contains("위례동")]
        vmax = float(t["비중"].max()) if len(t) else 1.0
        for x in t.itertuples():
            folium.PolyLine(_arc(origin, (x.lat, x.lon)), color="#17334C", weight=1.5 + 10 * x.비중 / vmax, opacity=0.55,
                            tooltip=f"위례 → {x.목적지} · 위례 출발 통행의 {x.비중:.1%}").add_to(fg)
            folium.CircleMarker([x.lat, x.lon], radius=4, color="#17334C", fill=True, fill_color="#fff", fill_opacity=1, weight=2).add_to(fg)
            folium.Marker([x.lat, x.lon], icon=folium.DivIcon(icon_size=(0, 0), icon_anchor=(-6, 8),
                          html=f'<div style="font:600 11px Pretendard,sans-serif;color:#17334C;white-space:nowrap;'
                               f'background:rgba(255,255,255,.85);padding:0 3px;display:inline-block">'
                               f'{x.목적지.split()[-1]} {x.비중:.1%}</div>')).add_to(fg)
    map_legend([("ln", "#17334C", "위례 → 목적지 (굵기 = 비중)"), ("sq", "rgba(51,126,175,.55)", "위례 동별 출발 비중 (진할수록 큼)")])
    return [fg]


FOCUS = (37.49, 127.11, 11)   # 이 모드는 수도권 목적지까지 보이게 넓게


@st.cache_data
def load_points():
    path = w.OD / "destination_points.csv"
    return pd.read_csv(path, encoding="utf-8-sig") if path.exists() else None


@st.cache_data
def wirye_center():
    from shapely.geometry import shape
    from shapely.ops import unary_union
    c = unary_union([shape(f["geometry"]) for f in w.load_dongs()["features"]]).representative_point()
    return (c.y, c.x)


def _arc(a, b, n=24, bend=0.18):
    """두 점을 잇는 완만한 곡선 (흐름 표시용)."""
    (y1, x1), (y2, x2) = a, b
    mx, my = (x1 + x2) / 2 - (y2 - y1) * bend, (y1 + y2) / 2 + (x2 - x1) * bend
    return [[(1 - t) ** 2 * y1 + 2 * (1 - t) * t * my + t * t * y2, (1 - t) ** 2 * x1 + 2 * (1 - t) * t * mx + t * t * x2]
            for t in (i / n for i in range(n + 1))]
