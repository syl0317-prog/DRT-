"""웹 AI 에이전트 실제 호출 테스트 (키 값은 출력하지 않음).

    .venv/Scripts/python.exe scripts/test_ai_agent.py

wirye_web/agent.py 의 settings() 로 키를 찾고(환경변수 > secrets.toml > .env), 예시 질문 하나를 보내
모델이 도구를 불러 답하는지 확인합니다.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT / "wirye_web")  # st.secrets 가 wirye_web/.streamlit/secrets.toml 을 읽도록
sys.path.insert(0, str(ROOT / "wirye_web"))
import agent  # noqa: E402

QUESTION = (sys.argv[1] if len(sys.argv) > 1 else
            "평일 오전 8시, 혼잡 가중치가 1.5로 높아지면 위례역사공원역 트램 환승에 차질이 생기나? "
            "생기면 DRT 출발시간을 어떻게 조정해야 해?")

cfg = agent.settings()
if not cfg["ready"]:
    sys.exit("키를 찾지 못했습니다. .env 에 OPENAI_API_KEY=... 를 넣으세요.")
print(f"공급자 {cfg['provider']} · 모델 {cfg['model']}")
print(f"질문: {QUESTION}\n")
start = time.time()
try:
    answer, trace = agent.chat([{"role": "user", "content": QUESTION}],
                               on_event=lambda k, d: k == "call" and print(f"  도구 호출: {d['name']} {d['args']}"))
except Exception as exc:  # noqa: BLE001
    sys.exit(f"호출 실패: {type(exc).__name__}: {str(exc)[:300]}")
print(f"\n답변 ({time.time() - start:.0f}초, 도구 {len(trace)}번):\n{answer}")
