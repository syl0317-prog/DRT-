"""메인 지도 오른쪽에 붙는 AI 에이전트 패널.

지도와 따로 다시 그려지도록 fragment 로 감쌉니다 (질문할 때마다 지도가 새로 그려지지 않음).
"""
import json
import time

import streamlit as st

import agent
from views import common

TOOL_LABEL = {"list_places": "장소 목록 조회", "compare_trip": "경로 비교", "route_speed": "노선 도로 속도 조회",
              "transfer_check": "환승 가능 여부 판단", "tram_departures": "트램 시간표 조회", "tram_access": "트램 접근성 조회",
              "batch_compare": "전체 출발지 비교",
              "simulate_drt": "DRT 시뮬레이션 30회", "search_drt": "목표에 맞는 운영 조건 탐색"}
SUGGESTIONS = {
    ":blue[:material/train:] 혼잡 1.5면 역사공원역 환승?":
        "평일 오전 8시, 혼잡 가중치가 1.5로 높아지면 위례역사공원역 트램 환승에 차질이 생기나? 생기면 DRT 출발시간을 어떻게 조정해야 해?",
    ":green[:material/route:] 테라스위례→복정역 버스 vs DRT":
        "출근 시간 7시 30분에 e편한세상 테라스위례에서 복정역까지 지금 대중교통이랑 DRT+트램 중 어느 쪽이 빨라?",
    ":orange[:material/timer:] 혼잡한 날 여유 몇 분이면 환승 90%?":
        "출근 시간에 도로가 느린 날, 환승 여유를 3분·5분·7분으로 바꿔 시뮬레이션하면 트램 환승 성공률이 90%를 넘는 건 몇 분부터야?",
    ":orange[:material/directions_bus:] 퇴근 수요 늘면 차량 몇 대?":
        "퇴근 시간 공개 추정 DRT 이용률이 0.004에서 0.006으로 오르면, 환승 성공률 90%와 평균 대기 10분을 만족하려면 어떻게 배정해야 해?",
    ":violet[:material/directions_walk:] 트램역에서 가장 먼 곳은?":
        "트램역까지 걸어가기 가장 불편한 행정동과 단지는 어디야?",
    ":red[:material/play_circle:] 막히는 날 운영 개선안":
        "출근 시간에 도로가 느린 날이면 트램 환승이 얼마나 실패해? 차량 대수나 시간표 작성 시 가정한 속도를 바꾸면 얼마나 나아지는지 시뮬레이션으로 비교해서 개선안을 줘.",
}


KIND_NAME = {"tram": "트램 정거장", "drt": "DRT 정류장", "bus": "버스 정류장", "apt": "아파트 단지", "route": "노선"}


def map_context() -> str | None:
    """지도에서 고르거나 검색한 객체 (공개 자료만)."""
    sel = st.session_state.get("net_selected")
    if not sel:
        return None
    lat, lon, kind, sid, name = sel
    return f"지도에서 선택한 {KIND_NAME.get(kind, kind)} '{name}' (id {sid}, 위도 {lat:.5f}, 경도 {lon:.5f})"


def _trace(trace):
    for t in trace:
        with st.expander(TOOL_LABEL.get(t["name"], t["name"]), type="step"):
            st.caption(json.dumps(t["args"], ensure_ascii=False))
            st.json(t["result"], expanded=False)


@st.fragment
def render(height: int = 640):
    cfg = agent.settings()
    common.header("AI 에이전트", "웹의 분석 결과를 도구로 조회해 답합니다. 숫자는 계산 결과에서만 가져옵니다.")
    if not cfg["ready"]:
        st.warning("프로젝트 .env에서 AGENT_PROVIDER와 선택한 공급자의 API 설정을 확인하세요.", icon=":material/key:")
        return

    msgs = st.session_state.setdefault("agent_messages", [])
    ctx = map_context()
    if ctx:
        st.html(f'<div class="wy-note" style="border:0;margin:0;color:#17334C">연동: {ctx.removeprefix("지도에서 ")}</div>')
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"모델 {cfg['provider']} {cfg['model']}")
        if msgs and st.button("지우기", icon=":material/delete:", type="tertiary", key="ag_clear"):
            st.session_state.agent_messages = []
            st.rerun(scope="fragment")

    box = st.container(height=height - 90, border=False, key="agent_box")
    with box:
        for m in msgs:
            with st.chat_message(m["role"]):
                _trace(m.get("trace", []))
                st.markdown(m["content"])

    prompt = st.chat_input("예: 8시 혼잡 1.5면 역사공원역 환승 괜찮아?", key="ag_input")
    if not msgs and not prompt:
        with box:
            picked = st.pills("이렇게 물어보세요", list(SUGGESTIONS), key="ag_suggest")
        if picked:
            prompt = SUGGESTIONS[picked]

    if prompt:
        msgs.append({"role": "user", "content": prompt})
        with box:
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.chat_message("assistant"):
                start = time.time()
                with st.status(":shimmer[도구를 고르고 계산하는 중]", type="compact") as status:
                    def on_event(kind, data):
                        if kind == "call":
                            st.write(f":material/build: {TOOL_LABEL.get(data['name'], data['name'])}")
                    try:
                        answer, trace = agent.chat([dict(role=m["role"], content=m["content"]) for m in msgs],
                                                   on_event=on_event, context=ctx)
                        status.update(label=f"도구 {len(trace)}번 · {time.time() - start:.0f}초", state="complete")
                    except Exception as exc:  # noqa: BLE001 - 모델·네트워크 오류는 화면에 보여 줌
                        status.update(label="오류", state="error")
                        answer = str(exc) if isinstance(exc, agent.AgentError) else "AI 분석을 완료하지 못했습니다. 잠시 후 다시 시도하세요."
                        trace = []
                _trace(trace)
                st.markdown(answer)
        msgs.append({"role": "assistant", "content": answer, "trace": trace})
