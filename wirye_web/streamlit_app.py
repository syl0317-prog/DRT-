"""위례 트램·버스·DRT 통합 교통망 웹 (실무프로젝트, GTFS 기반).

    .venv/Scripts/python.exe -m streamlit run wirye_web/streamlit_app.py --server.port 8502

캡스톤 웹(sewook31/app.py)과 별개입니다. 계산 결과는 data/processed 의 산출물을 읽습니다.
메인 화면은 큰 지도 + 오른쪽 패널(지도에서 누른 곳의 시간표·연결 정보, AI 에이전트)입니다.
"""
import streamlit as st

st.set_page_config(page_title="위례 교통망 분석", page_icon=":material/tram:", layout="wide")

page = st.navigation(
    [
        st.Page("app_pages/network.py", title="지도", icon=":material/map:", default=True),
        st.Page("app_pages/access.py", title="트램 접근성", icon=":material/directions_walk:"),
        st.Page("app_pages/journey.py", title="경로 비교", icon=":material/route:"),
        st.Page("app_pages/speed.py", title="도로 속도", icon=":material/speed:"),
        st.Page("app_pages/demand.py", title="통행 수요", icon=":material/groups:"),
        st.Page("app_pages/smartcard.py", title="버스 이용", icon=":material/credit_card:"),
    ],
    position="top",
)

if page.title != "지도":   # 메인 지도는 화면을 넓게 쓰도록 제목 생략
    st.title(page.title, anchor=False)
page.run()

# 라이선스상 출처 표기는 필요해서 페이지 대신 하단 한 줄로 남김
st.divider()
st.caption("출처: 국토교통부 TAGO GTFS 2024(CAMUS-LAB) · CAMUS Lab Road Network ETA(KTDB 2024, CC BY-NC 4.0) · "
           "VIEW-T(KTDB) · 통계청 격자 인구 · 수도권 생활이동 · © OpenStreetMap contributors · "
           "트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값")
