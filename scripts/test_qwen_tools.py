"""Qwen3.7-Flash 연결 + 도구 호출(Function Calling) 확인.

    $env:DASHSCOPE_API_KEY = "sk-..."          # Model Studio 콘솔에서 만든 키
    $env:QWEN_BASE_URL = "https://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
    .venv/Scripts/python.exe scripts/test_qwen_tools.py

에이전트에게 도구 하나(get_tram_departures)를 주고 한국어로 질문합니다. 도구는 웹이 쓰는
가상 트램 시간표(sewook31/modules/peak_operations.tram_departures)를 그대로 부릅니다.
모델이 도구를 골라 부르고, 그 결과로 답하면 연결과 도구 호출이 모두 된 것입니다.

키는 지역별입니다. 싱가포르에서 만든 키는 싱가포르 주소에서만 됩니다.
키를 코드나 Git 에 넣지 마세요.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

from openai import OpenAI

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "sewook31"))
from modules.peak_operations import tram_departures  # noqa: E402

MODEL = os.environ.get("QWEN_MODEL", "qwen3.7-flash")
STATIONS = {"위례별역": "T01", "위례역사공원역": "T02", "복정역": "R03-BOKJEONG"}

TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_tram_departures",
        "description": "위례선 트램 가상 시간표에서 환승역의 출퇴근 시간대 트램 출발 시각을 조회한다. 실제 시간표가 아닌 가정값이다.",
        "parameters": {
            "type": "object",
            "properties": {
                "station": {"type": "string", "enum": list(STATIONS), "description": "DRT 환승역"},
                "period": {"type": "string", "enum": ["출근", "퇴근"], "description": "출근 07~09시, 퇴근 17~19시"},
            },
            "required": ["station", "period"],
        },
    },
}]


def get_tram_departures(station: str, period: str) -> dict:
    times, name = tram_departures(STATIONS[station], date.today(), period)
    return {"station": name, "period": period, "departures": [t.strftime("%H:%M") for t in times],
            "status": "assumption (가상 시간표)"}


def main() -> int:
    key, base_url = os.environ.get("DASHSCOPE_API_KEY"), os.environ.get("QWEN_BASE_URL")
    if not key or not base_url:
        print("DASHSCOPE_API_KEY 와 QWEN_BASE_URL 환경변수를 먼저 설정하세요. 사용법은 파일 위쪽 설명 참고.")
        return 1
    client = OpenAI(api_key=key, base_url=base_url)
    question = sys.argv[1] if len(sys.argv) > 1 else "내일 출근 시간에 위례별역에서 8시 전에 탈 수 있는 트램이 몇 대야?"
    messages = [
        {"role": "system", "content": "너는 위례 DRT 운영자를 돕는 도우미다. 시간표는 반드시 도구로 조회하고, 가정값이면 그렇다고 말한다."},
        {"role": "user", "content": question},
    ]
    print("질문:", question)
    for _ in range(5):
        resp = client.chat.completions.create(model=MODEL, messages=messages, tools=TOOLS,
                                              extra_body={"enable_thinking": False})
        msg = resp.choices[0].message
        if not msg.tool_calls:
            print("\n답변:", msg.content)
            print("토큰:", resp.usage.prompt_tokens, "입력 /", resp.usage.completion_tokens, "출력")
            return 0
        messages.append(msg.model_dump(exclude_none=True))
        for call in msg.tool_calls:
            args = json.loads(call.function.arguments)
            print(f"도구 호출: {call.function.name}({args})")
            result = get_tram_departures(**args)
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(result, ensure_ascii=False)})
    print("도구 호출이 5번을 넘어 멈췄습니다.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
