"""위례 트램·버스·DRT 통합 교통망 웹 (실무프로젝트, GTFS 기반).

    .venv/Scripts/python.exe -m streamlit run wirye_web/streamlit_app.py --server.port 8502

한 화면 구조: 위쪽 모드 버튼 → 가운데 지도는 그대로 두고 레이어만 바뀜 → 오른쪽 패널에 그 모드의 정보.
캡스톤 웹(sewook31/app.py)과 별개입니다. 계산 결과는 data/processed 의 산출물을 읽습니다.
"""
import streamlit as st
from streamlit_folium import st_folium

import agent_panel
import webdata as w
from views import access, common, demand, journey, network, simulation, smartcard, speed

st.set_page_config(page_title="위례 교통망 분석", page_icon=":material/tram:", layout="wide")
# 위쪽 기본 여백을 줄여 지도·패널이 한 화면에 들어오게 함
st.html("<style>[data-testid='stMainBlockContainer']{padding-top:4.2rem;padding-bottom:0.5rem}</style>")

MODES = {
    ":material/map: 교통망": network,
    ":material/directions_walk: 트램 접근성": access,
    ":material/route: 경로 비교": journey,
    ":material/speed: 도로 속도": speed,
    ":material/groups: 통행 수요": demand,
    ":material/credit_card: 버스 이용": smartcard,
    ":material/play_circle: DRT 시뮬레이션": simulation,
    ":material/smart_toy: AI 에이전트": None,
}

with st.container(horizontal=True, vertical_alignment="center"):
    st.markdown("#### 위례 트램·DRT 교통망")
    st.session_state.setdefault("mode", next(iter(MODES)))
    mode = st.segmented_control("보기", list(MODES), key="mode", label_visibility="collapsed") or next(iter(MODES))

try:
    w.route_summary()
except w.MissingData as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

left, right = st.columns([1.75, 1], gap="medium")
view = MODES[mode]
with right:
    if view is None:
        groups = [network.layer()[0]]      # AI 모드: 지도에는 DRT·버스 정류장만
        agent_panel.render(height=common.MAP_H)
    else:
        groups = view.run()

with left:
    if isinstance(groups, tuple) and groups[0] == "html":   # 시뮬레이션: 재생 지도
        st.iframe(groups[1], height=common.MAP_H + 10)   # 우리 파일로 만든 HTML 만 넣음
    else:
        if view is network:
            network.controls()
        st_folium(common.base_map(), height=common.MAP_H, use_container_width=True,
                  feature_group_to_add=groups or None, returned_objects=["last_object_clicked"], key="main_map")

# 라이선스상 출처 표기
st.caption("출처: 국토교통부 TAGO GTFS 2024(CAMUS-LAB) · CAMUS Lab Road Network ETA(KTDB 2024, CC BY-NC 4.0) · "
           "VIEW-T(KTDB) · 통계청 격자 인구 · 수도권 생활이동 · © OpenStreetMap contributors · "
           "트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값")
