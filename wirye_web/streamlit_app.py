"""위례 트램·버스·DRT 통합 교통망 웹 (실무프로젝트, GTFS 기반).

    .venv/Scripts/python.exe -m streamlit run wirye_web/streamlit_app.py --server.port 8502

한 화면 구조: 위쪽 모드 버튼 → 가운데 지도는 그대로 두고 레이어만 바뀜 → 오른쪽 패널에 그 모드의 정보.
지도 70% · 패널 30%, 높이는 브라우저 창 높이에 맞춰 CSS 로 조정합니다.
캡스톤 웹(sewook31/app.py)과 별개입니다. 계산 결과는 data/processed 의 산출물을 읽습니다.
"""
import streamlit as st
from streamlit_folium import st_folium

import agent_panel
import webdata as w
from views import access, common, demand, journey, network, simulation, smartcard, speed

st.set_page_config(page_title="위례 교통망 분석", page_icon=":material/tram:", layout="wide")

# 화면 높이에 맞춘 레이아웃. --wy-top = 상단 바 + 하단 출처 줄 + 여백
st.html("""<style>
:root{--wy-top:104px}
header[data-testid="stHeader"]{display:none}
[data-testid="stMainBlockContainer"]{padding:0.5rem 1rem 0 1rem;max-width:100%}
[data-testid="stAppViewContainer"]{background:#F5F6F8}
[data-testid="stMain"]{overflow:hidden}
h1,h2,h3,h4{color:#17334C;letter-spacing:-0.01em}
/* 상단 바 */
.st-key-topbar{border-bottom:2px solid #17334C;padding-bottom:5px}
.wy-brand{font-size:16px;font-weight:700;color:#17334C;white-space:nowrap;line-height:1.15}
.wy-brand small{display:block;font-size:10.5px;font-weight:500;color:#5b6773}
/* 지도·패널 높이: 창 높이에 맞춤, 패널만 한 겹 스크롤 */
iframe[title="streamlit_folium.st_folium"]{height:calc(100vh - var(--wy-top)) !important;border:1px solid #D3D8DE}
.st-key-sim_map iframe{height:calc(100vh - var(--wy-top)) !important;border:1px solid #D3D8DE}
.st-key-right_col{background:#fff;border:1px solid #D3D8DE;padding:6px 10px 6px 10px;height:calc(100vh - var(--wy-top)) !important;
  flex:0 0 auto !important;overflow:hidden}
.st-key-right_col > div:has(> .st-key-side_panel),.st-key-side_panel{flex:1 1 0 !important;min-height:0 !important;height:auto !important}
div:has(> .st-key-agent_box),.st-key-agent_box{flex:0 0 auto !important;height:calc(100vh - var(--wy-top) - 340px) !important}
/* 카드·그림자 제거, 각진 지표 */
[data-testid="stMetric"]{background:#F5F6F8;padding:5px 8px !important;border-radius:0 !important;box-shadow:none !important}
[data-testid="stMetricLabel"] p{font-size:11.5px;color:#5b6773}
[data-testid="stMetricValue"]{font-size:20px;color:#17334C;font-weight:700}
[data-testid="stExpander"] details{border-radius:0}
/* 자료 성격 라벨 */
.wy-kinds{display:flex;flex-wrap:wrap;gap:3px 8px;align-items:center;margin:0 0 2px 0;font-size:11.5px}
.wy-kind{border:1px solid;padding:0 5px;font-weight:700;font-size:10.5px;line-height:16px}
.wy-kind-text{color:#5b6773;margin-left:-4px}
/* 패널 공통 규격 */
.wy-h{font-size:15px;font-weight:700;color:#17334C;margin:2px 0 0}
.wy-desc{font-size:12px;color:#5b6773;line-height:1.5;margin-top:2px}
.wy-sec{display:flex;align-items:baseline;gap:8px;border-bottom:1px solid #17334C;padding:2px 0 3px;margin-top:6px}
.wy-sec span{font-size:12.5px;font-weight:700;color:#17334C}
.wy-sec small{font-size:11px;color:#7f8a96;margin-left:auto;text-align:right}
.wy-leg{display:flex;flex-wrap:wrap;gap:2px 12px;font-size:11.5px;color:#3d4853}
.wy-leg i{display:inline-block;vertical-align:middle;margin-right:5px}
.wy-tbl table{border-collapse:collapse;width:100%;font-size:12px;font-variant-numeric:tabular-nums}
.wy-tbl th{background:#17334C;color:#fff;font-weight:600;padding:3px 7px;text-align:right;font-size:11px;white-space:nowrap}
.wy-tbl td{padding:3px 7px;border-bottom:1px solid #E9ECF0;text-align:right}
.wy-tbl th:first-child,.wy-tbl td:first-child{text-align:left}
.wy-note{font-size:11px;color:#7f8a96;line-height:1.5;border-top:1px solid #E9ECF0;padding-top:4px;margin-top:4px}
.wy-rq{display:grid;grid-template-columns:42px 1fr;gap:2px 8px;font-size:12.5px;line-height:1.5;padding:5px 0;border-bottom:1px solid #E9ECF0}
.wy-rq b.t{color:#fff;background:#337EAF;font-size:10.5px;text-align:center;height:17px;line-height:17px;margin-top:2px}
.wy-rq em{font-style:normal;font-weight:700;color:#17334C}
[data-testid="stMetricDelta"]{font-size:11px}
[data-testid="stMetricDelta"] svg{display:none}
.wy-foot{font-size:10.5px;color:#7f8a96;padding-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
</style>""")

# 위쪽 탭 5개. 목적이 비슷한 화면은 한 탭에 묶고, 탭 안에서 오른쪽 패널 맨 위 버튼으로 고름 (첫 화면 = 맨 앞)
MODES = {
    ":material/play_circle: DRT 시뮬레이션": {"DRT 시뮬레이션": simulation},
    ":material/map: 교통망·접근성": {"교통망": network, "트램 접근성": access},
    ":material/route: 통행시간": {"경로 비교": journey, "도로 속도": speed},
    ":material/groups: 수요": {"생활이동 수요": demand, "교통카드 이용": smartcard},
    ":material/smart_toy: AI 에이전트": {"AI 에이전트": None},
}
NET_MODE = next((m, f"sub_{i}", sub) for i, (m, subs) in enumerate(MODES.items()) for sub, v in subs.items() if v is network)
# 모드별 자료 성격: 관측(실측·공공 통계) / 분석(관측 자료로 계산) / 추정(모형·시뮬레이션) / 가정
KINDS = {
    network: [("관측", "GTFS 노선·정류장"), ("가정", "트램 시간표"), ("분석", "RQ1~RQ3")],
    access: [("관측", "격자 인구·도로망"), ("분석", "트램역 보행거리")],
    journey: [("관측", "GTFS·KTDB 속도"), ("가정", "트램 시간표"), ("추정", "경로 소요시간")],
    speed: [("관측", "KTDB 2024·VIEW-T 도로 속도")],
    demand: [("관측", "수도권 생활이동 O-D")],
    smartcard: [("관측", "교통카드 이용내역 (TCD, 집계값)"), ("분석", "잠재 수요·필요 차량")],
    simulation: [("추정", "시뮬레이션 30회"), ("관측", "도로 혼잡계수"), ("가정", "이용률·트램 시간표")],
    None: [("분석", "답변은 분석 결과를 도구로 조회")],
}

with st.container(horizontal=True, vertical_alignment="center", key="topbar", gap="medium"):
    st.html('<div class="wy-brand">위례 트램·DRT 교통망 운영 분석<small>Wirye Tram–DRT Network Analysis</small></div>')
    if st.session_state.get("mode") not in MODES:      # 첫 접속 또는 예전 탭 이름이 남은 세션
        st.session_state["mode"] = next(iter(MODES))
    mode = st.segmented_control("보기", list(MODES), key="mode", label_visibility="collapsed") or next(iter(MODES))

try:
    w.route_summary()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

st.session_state["_net_mode"] = NET_MODE      # 검색하면 교통망 화면으로 이동 (common.on_search)
left, right = st.columns([7, 3], gap="small")
subs = MODES[mode]
sub_key = f"sub_{list(MODES).index(mode)}"
if st.session_state.get(sub_key) not in subs:
    st.session_state[sub_key] = next(iter(subs))
with right:
    with st.container(key="right_col", border=False, gap="small"):
        common.search_box()
        if len(subs) > 1:
            sub = st.segmented_control("화면", list(subs), key=sub_key, label_visibility="collapsed",
                                       width="stretch") or next(iter(subs))
        else:
            sub = next(iter(subs))
        view = subs[sub]
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.html(common.kind_badges(KINDS[view]))
            if view is network:
                network.controls()
        if view is None:
            fg, points = network.layer()       # AI 모드: 지도에는 DRT·버스 정류장, 누르면 AI 와 연동
            network.handle_click(points)
            groups = [fg]
            agent_panel.render(height=common.MAP_H)
        else:
            groups = view.run()

with left:
    if isinstance(groups, tuple) and groups[0] == "html":   # 시뮬레이션: 재생 지도
        with st.container(key="sim_map", border=False):
            st.iframe(groups[1], height=common.MAP_H)   # 우리 파일로 만든 HTML 만 넣음
    else:
        pick_coordinates = view is network and network.coordinate_mode_active()
        hl = None if pick_coordinates else common.highlight_group()
        groups = list(groups or []) + ([hl] if hl is not None else [])
        groups.append(common.legend_group(st.session_state.pop("_map_legend", [])))   # 모드별 범례 칸
        # 지도 위치: 검색으로 고른 곳 / 경로 비교는 경로 범위 > 모드 기본 위치(통행 수요는 수도권) > 위례 중심
        focus = st.session_state.get("map_focus") if view is network else None
        if pick_coordinates and focus is None:
            focus = network.r03_picker_focus()
        focus = focus or (st.session_state.get("jr_focus") if view is journey else None)
        focus = focus or getattr(view, "FOCUS", None) or (*common.CENTER, common.ZOOM)
        st_folium(common.base_map(), height=common.MAP_H, use_container_width=True,
                  center=focus[:2] if focus else None, zoom=focus[2] if focus else None,
                  feature_group_to_add=groups or None,
                  returned_objects=["last_clicked"] if pick_coordinates else ["last_object_clicked"],
                  key=network.COORDINATE_MAP if pick_coordinates else "main_map")

# 라이선스상 출처 표기
st.html('<div class="wy-foot">출처: 국토교통부 TAGO GTFS 2024(CAMUS-LAB) · CAMUS Lab Road Network ETA(KTDB 2024, CC BY-NC 4.0) · '
        "VIEW-T(KTDB) · 통계청 격자 인구 · 수도권 생활이동 · © OpenStreetMap contributors · "
        "트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값</div>")
