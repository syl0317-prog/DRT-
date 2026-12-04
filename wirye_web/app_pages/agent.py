import json
import time

import streamlit as st

import agent

st.caption("운영자가 한국어로 물으면 Qwen 이 웹의 계산 기능(경로 비교, 도로 속도, 트램 시간표, 접근성, 버스 수요)을 도구로 불러 답합니다. "
           "숫자는 도구 결과로만 답하고, 예약·배차를 바꾸지 않는 읽기 전용입니다.")

TOOL_LABEL = {"list_places": "장소 목록 조회", "compare_trip": "경로 비교", "route_speed": "노선 도로 속도 조회",
              "transfer_check": "환승 가능 여부 판단", "tram_departures": "트램 시간표 조회", "tram_access": "트램 접근성 조회",
              "bus_demand": "버스 수요·필요 차량 조회", "batch_compare": "전체 출발지 비교"}
SUGGESTIONS = {
    ":blue[:material/train:] 혼잡 1.5면 위례역사공원역 환승 괜찮아?":
        "평일 오전 8시, 혼잡 가중치가 1.5로 높아지면 위례역사공원역 트램 환승에 차질이 생기나? 생기면 DRT 출발시간을 어떻게 조정해야 해?",
    ":green[:material/route:] 테라스위례에서 복정역까지 버스 vs DRT":
        "출근 시간 7시 30분에 e편한세상 테라스위례에서 복정역까지 지금 대중교통이랑 DRT+트램 중 어느 쪽이 빨라?",
    ":orange[:material/directions_bus:] 퇴근 시간 수요 늘면 차량 몇 대?":
        "퇴근 시간 R01 노선 수요가 30%에서 50%로 늘면 필요한 차량은 몇 대야?",
    ":violet[:material/directions_walk:] 트램역에서 가장 먼 곳은?":
        "트램역까지 걸어가기 가장 불편한 행정동과 단지는 어디야?",
}

cfg = agent.settings()
if not cfg["key"] or not cfg["base_url"]:
    st.warning("Qwen API 가 설정되지 않았습니다. 아래처럼 설정한 뒤 웹을 다시 실행하세요.", icon=":material/key:")
    st.code('$env:DASHSCOPE_API_KEY = "sk-..."\n'
            '$env:QWEN_BASE_URL = "https://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"\n'
            ".\\.venv\\Scripts\\python.exe -m streamlit run wirye_web/streamlit_app.py --server.port 8502",
            language="powershell")
    st.caption("또는 wirye_web/.streamlit/secrets.toml 에 같은 이름으로 적어도 됩니다 (git 에 올리지 마세요). "
               "키 없이도 아래 '도구 직접 실행'으로 에이전트가 쓰는 계산을 확인할 수 있습니다.")
    with st.expander("도구 직접 실행 (키 없이 확인)", icon=":material/build:"):
        name = st.selectbox("도구", list(agent.TOOLS), format_func=lambda n: f"{TOOL_LABEL.get(n, n)} ({n})", key="ag_tool")
        examples = {"compare_trip": '{"origin": "테라스위례", "destination": "복정역", "departure_time": "07:30"}',
                    "transfer_check": '{"station": "위례역사공원", "departure_time": "08:00", "congestion_factor": 1.5}',
                    "route_speed": '{"route_id": "R02", "hour": 17}', "tram_departures": '{"station": "복정역", "start": "07:00", "end": "08:00"}',
                    "tram_access": '{}', "bus_demand": '{"route_id": "R01", "shift_share": 0.5}', "list_places": "{}",
                    "batch_compare": '{"destination": "복정역", "window": "출근"}'}
        raw = st.text_area("인자 (JSON)", examples.get(name, "{}"), key=f"ag_args_{name}")
        if st.button("실행", key="ag_run"):
            try:
                st.json(agent.run_tool(name, json.loads(raw or "{}")))
            except json.JSONDecodeError:
                st.error("JSON 형식이 맞지 않습니다.")
    st.stop()

st.caption(f"모델: {cfg['model']}")
if "agent_messages" not in st.session_state:
    st.session_state.agent_messages = []

for m in st.session_state.agent_messages:
    with st.chat_message(m["role"]):
        for t in m.get("trace", []):
            with st.expander(f"{TOOL_LABEL.get(t['name'], t['name'])}", type="step"):
                st.caption(json.dumps(t["args"], ensure_ascii=False))
                st.json(t["result"], expanded=False)
        st.markdown(m["content"])

prompt = st.chat_input("예: 평일 8시 혼잡 1.5면 위례역사공원역 환승 괜찮아?", submit_mode="disable")
if not st.session_state.agent_messages and not prompt:
    picked = st.pills("이렇게 물어보세요", list(SUGGESTIONS), label_visibility="collapsed", key="ag_suggest")
    if picked:
        prompt = SUGGESTIONS[picked]

if prompt:
    st.session_state.agent_messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        start = time.time()
        with st.status(":shimmer[도구를 고르고 계산하는 중]", type="compact") as status:
            def on_event(kind, data):
                if kind == "call":
                    st.write(f":material/build: {TOOL_LABEL.get(data['name'], data['name'])} · "
                             f"`{json.dumps(data['args'], ensure_ascii=False)}`")
            try:
                answer, trace = agent.chat([dict(role=m["role"], content=m["content"]) for m in st.session_state.agent_messages],
                                           on_event=on_event)
                status.update(label=f"도구 {len(trace)}번 호출 · {time.time() - start:.0f}초", state="complete")
            except Exception as exc:  # noqa: BLE001 - 모델·네트워크 오류는 화면에 보여 줌
                status.update(label="오류", state="error")
                answer, trace = f"모델 호출에 실패했습니다: {exc}", []
        for t in trace:
            with st.expander(f"{TOOL_LABEL.get(t['name'], t['name'])}", type="step"):
                st.caption(json.dumps(t["args"], ensure_ascii=False))
                st.json(t["result"], expanded=False)
        st.markdown(answer)
    st.session_state.agent_messages.append({"role": "assistant", "content": answer, "trace": trace})

if st.session_state.agent_messages and st.button("대화 지우기", icon=":material/delete:", key="ag_clear"):
    st.session_state.agent_messages = []
    st.rerun()
