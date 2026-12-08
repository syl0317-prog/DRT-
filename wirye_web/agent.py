"""위례 DRT 운영 AI 에이전트: LLM(Qwen 또는 OpenAI) + 웹 계산 기능을 도구로 호출.

설정 (환경변수, wirye_web/.streamlit/secrets.toml, 루트 .env 중 하나. 모두 git 제외)
- OpenAI : OPENAI_API_KEY, OPENAI_MODEL (기본 gpt-6.1-terra)
- Qwen   : DASHSCOPE_API_KEY, QWEN_BASE_URL
           (https://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1), QWEN_MODEL (기본 qwen3.7-flash)
AGENT_PROVIDER=openai 또는 qwen. 미지정 시 Qwen 우선.

에이전트는 읽기 전용입니다. 데이터를 바꾸거나 배차를 확정하지 않고, 숫자는 반드시 도구 결과로만 답합니다.
"""
from __future__ import annotations

import difflib
import json
import math
import os
import logging
import re
from datetime import datetime, timezone
from threading import Lock
from time import perf_counter
from typing import Callable

import operations
import sim

import router as r
import webdata as w

DEFAULT_MODEL = "qwen3.7-flash"
DEFAULT_OPENAI_MODEL = "gpt-6.1-terra"
MAX_TOOL_ROUNDS = 6
MAX_TOOL_CALLS = 8
MAX_EXPENSIVE_CALLS = 2
USAGE_LOG = w.PROJECT / ".work" / "agent_api_usage.jsonl"
USAGE_LOCK = Lock()
SMARTCARD_NOTICE = "스마트카드 분석은 외부 전송 승인 전까지 웹의 '수요 → 교통카드 이용'·'DRT 시뮬레이션' 화면에서만 확인할 수 있습니다."
SMARTCARD_QUERY = re.compile(r"스마트\s*카드|교통\s*카드|smart[\s_-]*card|bus_demand", re.IGNORECASE)
API_KEY = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")
STATION_ROUTES = {"위례별": ["R01"], "위례역사공원": ["R02"], "복정": ["R03", "R04"]}
SPEED_ALIAS = {"모형": "모형 그대로", "보통": "보통 날 (중앙값)", "느린": "느린 날 (하위 15%)"}

SYSTEM_PROMPT = """너는 위례신도시 트램 연계 DRT 운영·계획 담당자를 돕는 분석 도우미다.
- 소요시간, 확률, 대수, 거리 같은 숫자는 반드시 도구를 호출해 얻은 값으로만 답한다. 추측하거나 지어내지 않는다.
- 트램 시간표는 공식 발표 전이라 서울특별시 도시기반시설본부 문의 기반 가정값이고, DRT 차내시간은 모형·관측 속도 기반 추정이다. 답에 필요하면 이 점을 짧게 밝힌다.
- 너는 읽기 전용이다. 예약·배차를 확정하거나 데이터를 바꾸지 않는다. 운영 조정은 '제안'으로만 말한다.
- 노선: R01→위례별역, R02→위례역사공원역, R03·R04→복정역. 위례중앙광장역은 차량 접근이 안 돼 DRT 환승역이 아니다.
- 사용자가 장소를 대충 말하면 list_places 로 정확한 이름을 찾은 뒤 쓴다.
- 시뮬레이션 수치는 기본 운행 변동 ±20%(현실) 기준. ±10%는 이상적 조건이라 환승 성공 100%에 가까운 상한값임을 밝힌다.
- 운영 개선안을 물으면 search_drt 로 현재와 대안을 비교하고, 수치 근거와 함께 제안한다.
- 교통카드(스마트카드) 자료는 외부 전송 금지라 수치를 받을 수 없다. 물으면 웹의 '수요' 탭 → '교통카드 이용' 화면에서 보라고 안내한다.
- 시뮬레이션 결과는 추정값이고 1회 재생이 아니라 30회 평균이라는 점을 구분해 말한다.
- 화면과 같은 말로 답한다: '보통 날'은 '평소 속도'(시간대별 도로 속도 중앙값), '느린 날'은 '혼잡 속도'(가장 느린 15% 수준), '모형 그대로'는 '혼잡 미반영', road_day 는 '운행 당일 도로', plan_day 는 '시간표 작성 시 가정', 미수송은 '못 탄 승객', 회송은 '빈 차 복귀', 첨두는 '출퇴근 시간대'라고 부른다.
- 답은 한국어로, 핵심 숫자 먼저, 3~6문장 또는 짧은 표로 간결하게 한다."""


def _hhmm_to_sec(text: str) -> int:
    h, m = str(text).strip().split(":")[:2]
    return int(h) * 3600 + int(m) * 60


def _match(query: str, labels: list[str]) -> str | None:
    q = str(query).replace(" ", "")
    hits = [lab for lab in labels if q and q in lab.replace(" ", "")]
    if hits:
        return min(hits, key=len)
    close = difflib.get_close_matches(query, labels, n=1, cutoff=0.3)
    return close[0] if close else None


def _speed(name: str | None) -> str:
    if not name:
        return "보통 날 (중앙값)"
    for k, v in SPEED_ALIAS.items():
        if k in name:
            return v
    return name if name in r.SPEED_SCENARIOS else "보통 날 (중앙값)"


def _journey(j) -> dict | None:
    if j is None:
        return None
    return dict(총소요_분=round(j.total_s / 60, 1), 도착=w.hhmm(j.arrive_s), 구성=j.breakdown,
                일정=[f"{x['시작']}~{x['끝']} {x['구분']}: {x['내용']} ({x['분']}분)" for x in j.legs])


# ------------------------------------------------------------------ 도구
def list_places() -> dict:
    return dict(출발지=r.origins()["label"].tolist(), 목적지=r.destinations()["label"].tolist())


def compare_trip(origin: str, destination: str, departure_time: str = "07:30", buffer_min: float = 3.0,
                 road_speed: str = "보통 날") -> dict:
    ori, dst = r.origins(), r.destinations()
    o_lab, d_lab = _match(origin, ori["label"].tolist()), _match(destination, dst["label"].tolist())
    if not o_lab or not d_lab:
        return dict(오류="출발지나 목적지를 찾지 못했습니다. list_places 로 이름을 확인하세요.", 입력=[origin, destination])
    o, d = ori[ori["label"] == o_lab].iloc[0], dst[dst["label"] == d_lab].iloc[0]
    sp = _speed(road_speed)
    stages, drt = r.compare_stages((o.lat, o.lon), (d.lat, d.lon), _hhmm_to_sec(departure_time), float(buffer_min), sp)
    return dict(출발지=o_lab, 목적지=d_lab, 출발=departure_time, DRT여유_분=buffer_min, 도로속도=sp,
                교통망별={name: _journey(j) for name, j in zip(r.STAGES, stages)}, DRT이용경로=_journey(drt))


def route_speed(route_id: str, hour: int = 8) -> dict:
    f = w.load_speed()["factors"]
    row = f[(f["route_id"] == route_id.upper()) & (f["시각"] == int(hour))]
    if row.empty:
        return dict(오류=f"{route_id} {hour}시 자료 없음 (06~23시, R01~R04)")
    return row.iloc[0].to_dict()


def transfer_check(route_id: str | None = None, station: str | None = None, departure_time: str = "08:00",
                   congestion_factor: float | None = None, buffer_min: float = 3.0) -> dict:
    """혼잡 가중치를 넣었을 때 DRT 가 트램 환승역에 제때 닿는지 판단하고 조정안을 제안."""
    routes = [route_id.upper()] if route_id else next((v for k, v in STATION_ROUTES.items() if station and k in station), [])
    if not routes:
        return dict(오류="노선(R01~R04)이나 환승역(위례별·위례역사공원·복정)을 알려 주세요.")
    hour = _hhmm_to_sec(departure_time) // 3600
    f = w.load_speed()["factors"]
    out = []
    for rid in routes:
        row = f[(f["route_id"] == rid) & (f["시각"] == hour)]
        if row.empty:
            out.append(dict(노선=rid, 오류=f"{hour}시 속도 자료 없음"))
            continue
        x = row.iloc[0]
        planned = float(x["보통날소요_분"])                       # 시간표는 보통 날(평소) 속도로 계획
        if congestion_factor:                                   # '평소보다 몇 배 막히는가' 로 해석
            k = float(congestion_factor)
            actual = planned * k
        else:                                                   # 지정이 없으면 VIEW-T 느린 날
            actual = float(x["느린날소요_분"])
            k = actual / planned if planned else 1.0
        late = actual - planned
        ok = late <= buffer_min
        need_earlier = max(0, math.ceil(late - buffer_min + 1)) if not ok else 0
        out.append(dict(노선=rid, 시각=f"{hour}시", 평소대비_혼잡배수=round(k, 2),
                        혼잡_근거=("사용자 입력 (평소 대비 배수)" if congestion_factor else "VIEW-T 느린 날(하위 15%)"),
                        계획_차내_분=round(planned, 1), 예상_차내_분=round(actual, 1), 계획대비_지연_분=round(late, 1),
                        환승여유_분=buffer_min, 환승_가능=ok,
                        조정안=("현재 시간표로 환승 가능" if ok else
                              f"DRT 출발을 약 {need_earlier}분 앞당기거나 환승 여유를 {math.ceil(late + 1)}분 이상으로 늘릴 것 제안")))
    return dict(결과=out, 참고="트램 시간표는 가정값, 차내시간은 KTDB·VIEW-T 속도 기반 추정")


def tram_departures(station: str, start: str = "07:00", end: str = "09:00") -> dict:
    f = w.load_feed()
    s = f["stops"][f["stops"]["stop_id"].str.startswith("TRAM_")]
    lab = _match(station, s["stop_name"].tolist())
    if not lab:
        return dict(오류="트램 정거장을 찾지 못했습니다", 정거장=s["stop_name"].tolist())
    sid = s.loc[s["stop_name"] == lab, "stop_id"].iat[0]
    st_ = f["stop_times"]
    sub = st_[(st_["stop_id"] == sid) & st_["dep"].between(_hhmm_to_sec(start), _hhmm_to_sec(end))]
    by = {h: sorted(w.hhmm(t) for t in g["dep"]) for h, g in sub.groupby("trip_headsign")}
    return dict(정거장=lab, 구간=f"{start}~{end}", 방면별=by, 참고="서울시 도시기반시설본부 문의 기반 가정 시간표")


def tram_access(dong: str | None = None) -> dict:
    acc = w.load_access()
    s = acc["summary"]
    by = s["by_dong"]
    if dong:
        key = _match(dong, list(by))
        by = {key: by[key]} if key else by
    apts = acc["apartments"].sort_values("트램역_보행m", ascending=False).head(5)
    return dict(위례전체=dict(트램역_700m밖=s["population_share_tram_walk_over"]["m700"],
                            트램역_1km밖=s["population_share_tram_walk_over"]["m1000"],
                            우회계수=s["tram_detour_factor"]["median"]),
                행정동별=by, 트램역에서_먼_단지=apts[["단지명", "트램역_가장가까운", "트램역_보행m", "트램역_보행분"]].to_dict("records"))


def bus_demand(route_id: str | None = None, shift_share: float = 0.3) -> dict:
    """교통카드(스마트카드) 수요는 외부 공유 금지 자료라 LLM(외부 API)으로 값을 보내지 않음."""
    return dict(차단="교통카드 이용내역은 이용 조건상 외부 전송이 금지되어 AI 에게 수치를 보내지 않습니다.",
                안내="수요·필요 차량은 웹의 '수요' 탭 → '교통카드 이용' 화면에서 직접 확인하세요. 공개 자료 기반 수요로는 simulate_drt 를 쓸 수 있습니다.")


def _public_params(window, road_day, plan_day, buffer_min, vehicles, usage_rate, variation, route_vehicles, informed=0.0):
    from views.simulation import inputs
    inp = inputs()
    start, end = (17, 19) if window == "퇴근" else (7, 9)
    counts = {rid: max(1, min(3, int(vehicles))) for rid in operations.ROUTES}
    for rid, count in (route_vehicles or {}).items():
        if rid not in counts or type(count) is not int or not 1 <= count <= 3:
            raise ValueError("노선별 차량은 R01~R04에 정수 1~3대로 설정하세요.")
        counts[rid] = count
    rate = max(0.001, min(float(usage_rate), 0.010))
    return inp, sim.Params(start_h=start, end_h=end, day="느린 날" if "느린" in road_day else "보통 날",
                           plan_day="느린 날" if "느린" in plan_day else "보통 날",
                           buffer_min=max(1, min(float(buffer_min), 10)), vehicles=counts,
                           capacity=11, demand=sim.public_demand(inp, rate),
                           trip_sigma=max(0.05, min(float(variation), 0.40)),
                           informed=max(0.0, min(float(informed), 1.0)))


def simulate_drt(window: str = "출근", road_day: str = "보통 날", plan_day: str = "보통 날", buffer_min: float = 3.0,
                 vehicles: int = 2, usage_rate: float = 0.004, variation: float = 0.20,
                 route_vehicles: dict | None = None, informed: float = 0.0) -> dict:
    inp, params = _public_params(window, road_day, plan_day, buffer_min, vehicles, usage_rate, variation, route_vehicles,
                                 informed)
    result = sim.run(inp, params, reps=operations.REPS, record=False)
    routes = operations.diagnostics(result, 0.90, 10)
    return dict(조건=dict(시간대=window, 실제도로=params.day, 시간표기준=params.plan_day, 환승여유_분=params.buffer_min,
                         노선별차량=params.vehicles, 운행변동=params.trip_sigma, 시간표보고오는승객=params.informed, 수요="공개 추정"),
                반복=operations.REPS, 평균=result["mean"], 표준편차=result["sd"],
                진단기준=dict(환승성공률=0.90, 평균대기_분=10), 노선별=routes)


def search_drt(target_success: float = 0.90, max_wait: float = 10, window: str = "출근",
               road_day: str = "보통 날", plan_day: str = "보통 날", buffer_min: float = 3.0,
               vehicles: int = 2, usage_rate: float = 0.004, variation: float = 0.20,
               route_vehicles: dict | None = None, informed: float = 0.0) -> dict:
    inp, params = _public_params(window, road_day, plan_day, buffer_min, vehicles, usage_rate, variation, route_vehicles,
                                 informed)
    result = operations.search(inp, params, float(target_success), float(max_wait))
    result["rows"] = result["rows"][:5]
    result["status"] = ("목표 충족" if result["best"]["meets_target"] else
                        "탑승 표본 없음" if result["best"]["success"] is None else "비교 범위에서 두 목표 동시 충족 실패")
    result["demand"] = "공개 추정"
    return result


def batch_compare(destination: str = "복정역", window: str = "출근", buffer_min: float = 3.0, road_speed: str = "보통 날") -> dict:
    dst = r.destinations()
    d_lab = _match(destination, dst["label"].tolist())
    if not d_lab:
        return dict(오류="목적지를 찾지 못했습니다")
    d = dst[dst["label"] == d_lab].iloc[0]
    times = r.departure_times(17 if window == "퇴근" else 7)
    sp = _speed(road_speed)
    df = r.batch_stages(float(d.lat), float(d.lon), times, float(buffer_min), sp)
    paired = df[df["비교시각수"] > 0]
    columns = ["버스지하철_분", "트램포함_분", "DRT포함_분"]
    return dict(목적지=d_lab, 출발시각=[w.hhmm(t) for t in times], 도로속도=sp, 출발지수=len(paired),
                평균=paired[columns].mean().round(1).to_dict() if len(paired) else {},
                DRT추가로_빨라지는_곳=int((paired["DRT추가단축_분"] > 0.05).sum()),
                상위=paired.sort_values("단축_분", ascending=False).head(5)[["출발지", *columns, "비교시각수"]].to_dict("records"))


TOOLS: dict[str, Callable] = dict(list_places=list_places, compare_trip=compare_trip, route_speed=route_speed,
                                  transfer_check=transfer_check, tram_departures=tram_departures,
                                  tram_access=tram_access, bus_demand=bus_demand, batch_compare=batch_compare,
                                  simulate_drt=simulate_drt, search_drt=search_drt)


def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


TIME = {"type": "string", "description": "HH:MM, 예: 08:00"}
SPEED = {"type": "string", "enum": ["모형 그대로", "보통 날", "느린 날"], "description": "DRT 도로 속도 시나리오"}
DRT_CONDITIONS = {
    "window": {"type": "string", "enum": ["출근", "퇴근"]},
    "road_day": {"type": "string", "enum": ["보통 날", "느린 날"]},
    "plan_day": {"type": "string", "enum": ["보통 날", "느린 날"]},
    "buffer_min": {"type": "number", "minimum": 1, "maximum": 10},
    "vehicles": {"type": "integer", "minimum": 1, "maximum": 3, "description": "노선별 지정이 없을 때 적용할 차량 대수 (기본 2)"},
    "route_vehicles": {"type": "object", "properties": {
        rid: {"type": "integer", "minimum": 1, "maximum": 3} for rid in operations.ROUTES}, "additionalProperties": False},
    "usage_rate": {"type": "number", "minimum": 0.001, "maximum": 0.010},
    "variation": {"type": "number", "description": "운행 변동 폭 (기본 0.20)"},
    "informed": {"type": "number", "minimum": 0, "maximum": 1,
                 "description": "시간표·앱을 보고 계획 정차 1~3분 전에 나오는 승객 비율 (기본 0 = 모두 무작위 도착, 보수적)"},
}
TOOL_SPECS = [
    _fn("list_places", "경로 비교에 쓸 수 있는 출발지(단지·인구 밀집 격자)와 목적지(트램역·지하철역) 이름 목록", {}),
    _fn("compare_trip", "출발지→목적지를 같은 출발 시각으로 버스·지하철 / 트램 추가 / 트램+DRT 추가 경로를 비교",
        {"origin": {"type": "string"}, "destination": {"type": "string"}, "departure_time": TIME,
         "buffer_min": {"type": "number", "description": "DRT 가 트램 출발 몇 분 전에 환승역에 닿게 할지"}, "road_speed": SPEED},
        ["origin", "destination"]),
    _fn("route_speed", "DRT 노선의 시각별 차내시간(모형·보통 날·느린 날), 혼잡계수, 필요한 추가 환승 여유",
        {"route_id": {"type": "string", "enum": ["R01", "R02", "R03", "R04"]}, "hour": {"type": "integer", "description": "6~23"}},
        ["route_id"]),
    _fn("transfer_check", "혼잡 가중치(평소 출퇴근 차내시간 대비 배수, 예: 1.5 = 평소보다 1.5배 오래 걸림)를 넣었을 때 "
        "DRT 가 트램 환승역에 제때 닿는지 판단하고 출발시간 조정안을 제안. 혼잡 가중치를 안 주면 VIEW-T 느린 날 값을 씀",
        {"route_id": {"type": "string", "enum": ["R01", "R02", "R03", "R04"]},
         "station": {"type": "string", "description": "위례별·위례역사공원·복정 중 하나 (route_id 대신 사용 가능)"},
         "departure_time": TIME, "congestion_factor": {"type": "number"}, "buffer_min": {"type": "number"}}),
    _fn("tram_departures", "트램 정거장의 시간대별 출발 시각 (가정 시간표)",
        {"station": {"type": "string"}, "start": TIME, "end": TIME}, ["station"]),
    _fn("tram_access", "행정동·단지별 트램역까지 보행 접근성 (700m·1km 밖 인구 비율, 먼 단지)",
        {"dong": {"type": "string", "description": "송파·하남·성남 위례동 중 하나, 생략하면 전체"}}),
    _fn("simulate_drt", "공개 수요 DRT 시뮬레이션 30회 평균과 노선별 운영 진단", DRT_CONDITIONS),
    _fn("search_drt", "동일 공개 수요와 난수로 차량 배정·환승 여유·시간표 기준을 최대 48개 조건, 조건당 30회 비교",
        {**DRT_CONDITIONS, "target_success": {"type": "number", "description": "목표 환승 성공률 0~1"},
         "max_wait": {"type": "number", "description": "평균 대기 상한(분)"}}),
    _fn("bus_demand", "교통카드(스마트카드) 수요 조회. 외부 전송 금지 자료라 수치는 돌려주지 않고 안내만 함",
        {"route_id": {"type": "string", "enum": ["R01", "R02", "R03", "R04"]},
         "shift_share": {"type": "number", "enum": [0.1, 0.3, 0.5], "description": "DRT 전환율"}}),
    _fn("batch_compare", "모든 출발지(28곳)에 대해 출근 또는 퇴근 10분 간격 12개 시각에서 버스·지하철 / 트램 추가 / 트램+DRT 추가 비교",
        {"destination": {"type": "string"}, "window": {"type": "string", "enum": ["출근", "퇴근"]},
         "buffer_min": {"type": "number"}, "road_speed": SPEED}),
]


# ------------------------------------------------------------------ 모델 호출
SETTING_NAMES = ("DASHSCOPE_API_KEY", "QWEN_BASE_URL", "QWEN_MODEL", "OPENAI_API_KEY", "OPENAI_MODEL", "AGENT_PROVIDER")
EXTERNAL_TOOL_SPECS = [spec for spec in TOOL_SPECS if spec["function"]["name"] != "bus_demand"]
EXTERNAL_TOOL_NAMES = {spec["function"]["name"] for spec in EXTERNAL_TOOL_SPECS}
RESPONSE_TOOL_SPECS = [dict(type="function", strict=False, **spec["function"]) for spec in EXTERNAL_TOOL_SPECS]


def _dotenv() -> dict:
    """프로젝트 루트 .env (git 제외) 의 KEY=값 줄만 읽음."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    vals = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as env:
            for line in env:
                name, sep, val = line.strip().partition("=")
                if sep and name.strip() in SETTING_NAMES:
                    vals[name.strip()] = val.strip().strip('"').strip("'")
    return vals


def settings() -> dict:
    """Qwen(DashScope) 또는 OpenAI 키를 찾아 공급자를 정함. 우선순위: 환경변수 > secrets.toml > .env"""
    vals = _dotenv()
    try:
        import streamlit as st
        vals.update({k: st.secrets[k] for k in SETTING_NAMES if k in st.secrets})
    except Exception:  # noqa: BLE001 - secrets.toml 이 없으면 환경변수·.env 만 씀
        pass
    get = lambda k: os.environ.get(k) or vals.get(k)  # noqa: E731
    qwen_key, qwen_url, openai_key = get("DASHSCOPE_API_KEY"), get("QWEN_BASE_URL"), get("OPENAI_API_KEY")
    provider = (get("AGENT_PROVIDER") or "").strip().lower()
    # OpenAI 키(sk-proj-)를 DASHSCOPE_API_KEY 자리에 넣은 경우도 OpenAI 로 처리
    if qwen_key and qwen_key.startswith("sk-proj-"):
        openai_key, qwen_key = openai_key or qwen_key, None
    qwen_ok = bool(qwen_key and qwen_url and "<" not in qwen_url and "워크스페이스" not in qwen_url)
    if provider not in ('', 'openai', 'qwen'):
        return dict(provider=None, key=None, base_url=None, model=None, ready=False)
    if qwen_ok and provider != "openai":
        return dict(provider="Qwen", key=qwen_key, base_url=qwen_url, model=get("QWEN_MODEL") or DEFAULT_MODEL, ready=True)
    if openai_key and provider != "qwen":
        return dict(provider="OpenAI", key=openai_key, base_url="https://api.openai.com/v1",
                    model=get("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL, ready=True)
    return dict(provider=None, key=None, base_url=None, model=None, ready=False)


def run_tool(name: str, args: dict) -> dict:
    fn = TOOLS.get(name)
    if fn is None:
        return dict(오류=f"알 수 없는 도구 {name}")
    try:
        return fn(**args)
    except (TypeError, ValueError, OverflowError):
        return dict(오류="도구 인자와 입력 범위를 확인하세요.")
    except w.MissingData as exc:
        return dict(오류=str(exc))


class AgentError(RuntimeError):
    """A model failure whose message is safe to display."""


def redact_keys(value: str, key: str | None = None) -> str:
    if key:
        value = value.replace(key, "[API 키 숨김]")
    return API_KEY.sub("[API 키 숨김]", value)


def _api_call(create, provider, model, **kwargs):
    started = perf_counter()
    response = None
    status = "error"
    try:
        response = create(model=model, **kwargs)
        status = getattr(response, "status", None) or "ok"
        return response
    except Exception as exc:
        code = getattr(exc, "status_code", None)
        detail = f" (HTTP {code})" if isinstance(code, int) else ""
        raise AgentError(f"{provider} 모델 호출에 실패했습니다{detail}.") from None
    finally:
        usage = getattr(response, "usage", None)
        fields = ("prompt_tokens", "completion_tokens") if provider == "Qwen" else ("input_tokens", "output_tokens")
        entry = dict(timestamp=datetime.now(timezone.utc).isoformat(), provider=provider, model=redact_keys(model or ""),
                     calls=1, duration_ms=round((perf_counter() - started) * 1000, 2), status=status,
                     input_tokens=getattr(usage, fields[0], None), output_tokens=getattr(usage, fields[1], None),
                     total_tokens=getattr(usage, "total_tokens", None))
        try:
            with USAGE_LOCK:
                USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
                with USAGE_LOG.open("a", encoding="utf-8") as log:
                    log.write(json.dumps(entry) + "\n")
        except OSError:
            logging.getLogger(__name__).warning("API 사용량 기록을 저장할 수 없습니다.")


def _external_tool(name, arguments, trace, on_event, key, cache):
    if name not in EXTERNAL_TOOL_NAMES:
        return json.dumps({"오류": SMARTCARD_NOTICE if name == "bus_demand" else "사용할 수 없는 도구입니다."},
                          ensure_ascii=False)
    try:
        args = json.loads(redact_keys(arguments or "{}", key))
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return '{"오류":"도구 인자는 JSON 객체여야 합니다."}'
    signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
    if signature in cache:
        return cache[signature]
    if len(cache) >= MAX_TOOL_CALLS:
        return '{"오류":"이번 질문의 도구 호출 한도에 도달했습니다."}'
    expensive = {"search_drt", "batch_compare"}
    if name in expensive and sum(k[0] in expensive for k in cache) >= MAX_EXPENSIVE_CALLS:
        return '{"오류":"이번 질문의 일괄 분석 한도에 도달했습니다."}'
    if on_event:
        on_event("call", dict(name=name, args=args))
    try:
        result = run_tool(name, args)
    except Exception:  # Tool failures must not expose paths, secrets or provider internals.
        result = {"오류": "계산을 완료하지 못했습니다."}
    output = redact_keys(json.dumps(_json_values(result), ensure_ascii=False, default=str, allow_nan=False), key)
    safe_result = json.loads(output)
    trace.append(dict(name=name, args=args, result=safe_result))
    if on_event:
        on_event("result", dict(name=name, result=safe_result))
    if len(output) > 12000:
        output = '{"오류":"도구 결과가 너무 큽니다. 범위를 줄여 주세요."}'
    cache[signature] = output
    return output


def _json_values(value):
    if isinstance(value, dict):
        return {k: _json_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_values(v) for v in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def chat(history: list[dict], on_event: Callable[[str, dict], None] | None = None, client=None,
         model: str | None = None, context: str | None = None) -> tuple[str, list]:
    """Run the provider's tool loop and return the answer and local tool trace."""
    if history and SMARTCARD_QUERY.search(history[-1]["content"]):
        return SMARTCARD_NOTICE, []
    cfg = settings()
    provider = cfg["provider"] or "OpenAI"
    key = cfg["key"]
    if client is None:
        from openai import OpenAI
        if not cfg["ready"]:
            raise AgentError("선택한 공급자의 API 키와 설정을 확인하세요.")
        client = OpenAI(api_key=key, base_url=cfg["base_url"], max_retries=0, timeout=45.0)
    messages = [dict(role=m["role"], content=redact_keys(m["content"], key)) for m in history
                if m["role"] in ("user", "assistant") and not SMARTCARD_QUERY.search(m["content"])]
    model = model or cfg["model"] or DEFAULT_OPENAI_MODEL
    instructions = SYSTEM_PROMPT + "\n- 스마트카드 데이터는 외부 분석 도구에서 제공되지 않는다."
    if context and not SMARTCARD_QUERY.search(context):
        instructions += f"\n- 현재 지도 선택: {redact_keys(context, key)}."
    trace, cache = [], {}
    if provider == "Qwen":
        messages.insert(0, {"role": "system", "content": instructions})
    for turn in range(MAX_TOOL_ROUNDS):
        final_round = turn == MAX_TOOL_ROUNDS - 1
        if provider == "Qwen":
            resp = _api_call(client.chat.completions.create, provider, model, messages=messages,
                             tools=EXTERNAL_TOOL_SPECS, tool_choice="none" if final_round else "auto",
                             max_tokens=1500, extra_body={"enable_thinking": False})
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return redact_keys(msg.content or "", key), trace
            messages.append(msg.model_dump(exclude_none=True))
            for call in msg.tool_calls:
                output = _external_tool(call.function.name, call.function.arguments, trace, on_event, key, cache)
                messages.append(dict(role="tool", tool_call_id=call.id, content=output))
        else:
            resp = _api_call(client.responses.create, provider, model, input=messages, instructions=instructions,
                             tools=RESPONSE_TOOL_SPECS, tool_choice="none" if final_round else "auto",
                             store=False, max_output_tokens=2000, include=["reasoning.encrypted_content"])
            if resp.status in ("incomplete", "failed"):
                return "모델 응답이 완료되지 않았습니다. 질문을 나눠서 해 주세요.", trace
            calls = [item for item in resp.output if item.type == "function_call"]
            if not calls:
                return redact_keys(resp.output_text or "", key), trace
            messages.extend(item.model_dump(exclude_none=True) for item in resp.output)
            for call in calls:
                output = _external_tool(call.name, call.arguments, trace, on_event, key, cache)
                messages.append(dict(type="function_call_output", call_id=call.call_id, output=output))
    return "도구 호출이 너무 많아 멈췄습니다. 질문을 나눠서 해 주세요.", trace
