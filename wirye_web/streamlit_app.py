"""위례 트램·버스·DRT 통합 교통망 웹 (실무프로젝트, GTFS 기반).

    .venv/Scripts/python.exe -m streamlit run wirye_web/streamlit_app.py --server.port 8502

캡스톤 웹(sewook31/app.py)과 별개입니다. 계산 결과는 data/processed 의 산출물을 읽습니다.
"""
import streamlit as st

st.set_page_config(page_title="위례 교통망 분석", page_icon=":material/tram:", layout="wide")

page = st.navigation(
    {
        "교통망": [
            st.Page("app_pages/network.py", title="교통망 지도", icon=":material/map:", default=True),
            st.Page("app_pages/routes.py", title="노선·시간표", icon=":material/schedule:"),
        ],
        "분석": [
            st.Page("app_pages/access.py", title="트램 접근성", icon=":material/directions_walk:"),
            st.Page("app_pages/journey.py", title="경로 비교", icon=":material/route:"),
            st.Page("app_pages/speed.py", title="도로 속도", icon=":material/speed:"),
            st.Page("app_pages/demand.py", title="통행 수요", icon=":material/groups:"),
            st.Page("app_pages/smartcard.py", title="버스 이용 (스마트카드)", icon=":material/credit_card:"),
        ],
        "AI": [
            st.Page("app_pages/agent.py", title="AI 에이전트", icon=":material/smart_toy:"),
        ],
        "정보": [
            st.Page("app_pages/sources.py", title="데이터 출처", icon=":material/info:"),
        ],
    },
    position="top",
)

st.title(page.title, anchor=False)
page.run()
