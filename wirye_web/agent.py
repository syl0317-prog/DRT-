"""위례 DRT 운영 AI 에이전트: LLM(Qwen 또는 OpenAI) + 웹 계산 기능을 도구로 호출.

설정 (환경변수, wirye_web/.streamlit/secrets.toml, 루트 .env 중 하나. 모두 git 제외)
- OpenAI : OPENAI_API_KEY, OPENAI_MODEL (기본 gpt-5-mini)
- Qwen   : DASHSCOPE_API_KEY, QWEN_BASE_URL
           (https://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1), QWEN_MODEL (기본 qwen3.7-flash)
둘 다 있으면 Qwen 을 씀.

에이전트는 읽기 전용입니다. 데이터를 바꾸거나 배차를 확정하지 않고, 숫자는 반드시 도구 결과로만 답합니다.
"""
from __future__ import annotations

import difflib
import json
import math
import os
from typing import Callable

import pandas as pd

import router as r
import webdata as w

DEFAULT_MODEL = "qwen3.7-flash"
DEFAULT_OPENAI_MODEL = "gpt-5-mini"
MAX_TOOL_ROUNDS = 6
STATION_ROUTES = {"위례별": ["R01"], "위례역사공원": ["R02"], "복정": ["R03", "R04"]}
SPEED_ALIAS = {"모형": "모형 그대로", "보통": "보통 날 (중앙값)", "느린": "느린 날 (하위 15%)"}

SYSTEM_PROMPT = """너는 위례신도시 트램 연계 DRT 운영·계획 담당자를 돕는 분석 도우미다.
- 소요시간, 확률, 대수, 거리 같은 숫자는 반드시 도구를 호출해 얻은 값으로만 답한다. 추측하거나 지어내지 않는다.
- 트램 시간표는 공식 발표 전이라 서울특별시 도시기반시설본부 문의 기반 가정값이고, DRT 차내시간은 모형·관측 속도 기반 추정이다. 답에 필요하면 이 점을 짧게 밝힌다.
- 너는 읽기 전용이다. 예약·배차를 확정하거나 데이터를 바꾸지 않는다. 운영 조정은 '제안'으로만 말한다.
- 노선: R01→위례별역, R02→위례역사공원역, R03·R04→복정역. 위례중앙광장역은 차량 접근이 안 돼 DRT 환승역이 아니다.
- 사용자가 장소를 대충 말하면 list_places 로 정확한 이름을 찾은 뒤 쓴다.
- 시뮬레이션 수치는 기본 운행 변동 ±20%(현실) 기준. ±10%는 이상적 조건이라 환승 성공 100%에 가까운 상한값임을 밝힌다.
- 운영 개선안을 물으면 simulate_drt 로 현재 조건과 바꾼 조건(차량 대수, 환승 여유, 시간표 기준 등)을 각각 돌려 비교하고, 수치 근거와 함께 제안한다.
- 교통카드(스마트카드) 자료는 외부 전송 금지라 수치를 받을 수 없다. 물으면 웹의 '교통카드 이용' 화면에서 보라고 안내한다.
- 시뮬레이션 결과는 추정값이고 1회 재생이 아니라 30회 평균이라는 점을 구분해 말한다.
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
    base, plan, drt = r.compare((o.lat, o.lon), (d.lat, d.lon), _hhmm_to_sec(departure_time), float(buffer_min), sp)
    return dict(출발지=o_lab, 목적지=d_lab, 출발=departure_time, DRT여유_분=buffer_min, 도로속도=sp,
                현행=_journey(base), DRT경로=_journey(drt),
                결론=("DRT 경로가 더 빠름" if drt and base and drt.total_s < base.total_s - 3
                    else "현행 경로가 같거나 더 빠름" if base else "경로 없음"),
                참고="DRT 정류장이 출발지 800m 밖이면 DRT경로는 없음")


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
                안내="수요·필요 차량은 웹의 '교통카드 이용' 화면에서 직접 확인하세요. 공개 자료 기반 수요로는 simulate_drt 를 쓸 수 있습니다.")


def simulate_drt(window: str = "출근", road_day: str = "보통 날", plan_day: str = "보통 날", buffer_min: float = 3.0,
                 vehicles: int = 1, usage_rate: float = 0.004, variation: float = 0.20) -> dict:
    """DRT 시뮬레이션 30회 반복 (공개 추정 수요만 사용, 스마트카드 수요는 쓰지 않음).
    variation = 운행마다 차내시간 변동 폭 (0.10 이상적·상한값, 0.20 현실, 0.30 편차 큼)."""
    import sim
    try:                                   # 웹 안에서는 캐시된 입력을 재사용
        from views.simulation import inputs
        inp = inputs()
    except Exception:  # noqa: BLE001 - 웹 밖(테스트)에서는 직접 불러옴
        inp = sim.load_inputs()
    h0, h1 = (17, 19) if "퇴근" in str(window) else (7, 9)
    day = "느린 날" if "느린" in str(road_day) else "보통 날"
    plan = "느린 날" if "느린" in str(plan_day) else "보통 날"
    vehicles = max(1, min(int(vehicles), 3))
    buffer_min = max(1.0, min(float(buffer_min), 10.0))
    usage_rate = max(0.001, min(float(usage_rate), 0.010))
    variation = max(0.05, min(float(variation), 0.40))
    p = sim.Params(start_h=h0, end_h=h1, day=day, plan_day=plan, buffer_min=buffer_min,
                   vehicles={rid: vehicles for rid in inp["routes"]}, capacity=11, demand=sim.public_demand(inp, usage_rate),
                   trip_sigma=variation)
    res = sim.run(inp, p, reps=30)
    m, sd = res["mean"], res["sd"]
    keep = ["환승성공률", "평균대기_분", "트램까지_분", "운행", "트램놓친_운행", "평균재차", "미수송"]
    routes = res["routes"].set_index("노선")[keep].round(3).reset_index().to_dict("records")
    return dict(조건=dict(시간대=f"{h0:02d}~{h1:02d}시", 실제도로=day, 시간표기준=plan, 환승여유_분=buffer_min,
                         노선당차량=vehicles, 이용률=usage_rate, 운행변동=f"±{variation:.0%}",
                         수요="공개 추정(격자 인구 기반)"),
                반복=30, 평균={k: round(m[k], 3) for k in keep}, 표준편차={k: round(sd[k], 3) for k in keep}, 노선별=routes,
                참고="시뮬레이션 추정값. 트램 시간표는 가정값, 정류장 좌표는 후보 위치. 운행 변동 ±10%는 이상적 조건의 상한값")


def batch_compare(destination: str = "복정역", window: str = "출근", buffer_min: float = 3.0, road_speed: str = "보통 날") -> dict:
    dst = r.destinations()
    d_lab = _match(destination, dst["label"].tolist())
    if not d_lab:
        return dict(오류="목적지를 찾지 못했습니다")
    d = dst[dst["label"] == d_lab].iloc[0]
    base_h = 17 if "퇴근" in window else 7
    times = [base_h * 3600 + m * 60 for m in range(0, 120, 20)]   # 6개 시각 (에이전트용으로 가볍게)
    sp = _speed(road_speed)
    rows = []
    for o in r.origins().itertuples():
        vals = []
        for t in times:
            b, p, _ = r.compare((o.lat, o.lon), (d.lat, d.lon), t, float(buffer_min), sp)
            if b and p:
                vals.append((b.total_s / 60, p.total_s / 60))
        if vals:
            cur, new = (sum(v[0] for v in vals) / len(vals), sum(v[1] for v in vals) / len(vals))
            rows.append(dict(출발지=o.label, 현행_분=round(cur, 1), DRT포함_분=round(new, 1), 단축_분=round(cur - new, 1)))
    df = pd.DataFrame(rows)
    better = df[df["단축_분"] > 0.05]
    return dict(목적지=d_lab, 시간대=f"{window} {len(times)}개 시각 평균", 도로속도=sp, 출발지수=len(df),
                DRT로_빨라지는_곳=len(better), 평균단축_분=round(better["단축_분"].mean(), 1) if len(better) else 0,
                상위=better.sort_values("단축_분", ascending=False).head(5).to_dict("records"))


TOOLS: dict[str, Callable] = dict(list_places=list_places, compare_trip=compare_trip, route_speed=route_speed,
                                  transfer_check=transfer_check, tram_departures=tram_departures,
                                  tram_access=tram_access, bus_demand=bus_demand, batch_compare=batch_compare,
                                  simulate_drt=simulate_drt)


def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


TIME = {"type": "string", "description": "HH:MM, 예: 08:00"}
SPEED = {"type": "string", "enum": ["모형 그대로", "보통 날", "느린 날"], "description": "DRT 도로 속도 시나리오"}
TOOL_SPECS = [
    _fn("list_places", "경로 비교에 쓸 수 있는 출발지(단지·인구 밀집 격자)와 목적지(트램역·지하철역) 이름 목록", {}),
    _fn("compare_trip", "출발지→목적지를 같은 출발 시각으로 현행(걷기+버스·지하철·트램)과 DRT 포함 경로를 비교",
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
    _fn("simulate_drt", "DRT 운영 시뮬레이션 30회 반복: 환승 성공률·정류장 대기·트램 놓친 운행·재차를 평균과 표준편차로 돌려줌. "
        "운영 개선안을 낼 때 조건(차량 대수, 환승 여유, 시간표 기준)을 바꿔 여러 번 호출해 비교. 한 번에 5~20초",
        {"window": {"type": "string", "enum": ["출근", "퇴근"]},
         "road_day": {"type": "string", "enum": ["보통 날", "느린 날"], "description": "실제 도로 상황"},
         "plan_day": {"type": "string", "enum": ["보통 날", "느린 날"], "description": "DRT 시간표를 짠 기준 속도"},
         "buffer_min": {"type": "number", "description": "환승 여유(분), 1~10"},
         "vehicles": {"type": "integer", "description": "노선당 차량 대수 1~3"},
         "usage_rate": {"type": "number", "description": "DRT 이용률(인구 1인 하루 통행 중), 0.001~0.010, 기본 0.004"},
         "variation": {"type": "number", "description": "운행마다 차내시간 변동 폭. 0.10 이상적(상한값), 0.20 현실(기본), 0.30 편차 큼"}}),
    _fn("bus_demand", "교통카드(스마트카드) 수요 조회. 외부 전송 금지 자료라 수치는 돌려주지 않고 안내만 함",
        {"route_id": {"type": "string", "enum": ["R01", "R02", "R03", "R04"]},
         "shift_share": {"type": "number", "enum": [0.1, 0.3, 0.5], "description": "DRT 전환율"}}),
    _fn("batch_compare", "모든 출발지(28곳)에 대해 출근 또는 퇴근 시간대 평균으로 현행 vs DRT 포함 비교. 30초~1분 걸림",
        {"destination": {"type": "string"}, "window": {"type": "string", "enum": ["출근", "퇴근"]},
         "buffer_min": {"type": "number"}, "road_speed": SPEED}),
]


# ------------------------------------------------------------------ 모델 호출
SETTING_NAMES = ("DASHSCOPE_API_KEY", "QWEN_BASE_URL", "QWEN_MODEL", "OPENAI_API_KEY", "OPENAI_MODEL")


def _dotenv() -> dict:
    """프로젝트 루트 .env (git 제외) 의 KEY=값 줄만 읽음."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    vals = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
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
    # OpenAI 키(sk-proj-)를 DASHSCOPE_API_KEY 자리에 넣은 경우도 OpenAI 로 처리
    if not openai_key and qwen_key and qwen_key.startswith("sk-proj-"):
        openai_key, qwen_key = qwen_key, None
    qwen_ok = bool(qwen_key and qwen_url and "<" not in qwen_url and "워크스페이스" not in qwen_url)
    if qwen_ok:
        return dict(provider="Qwen", key=qwen_key, base_url=qwen_url, model=get("QWEN_MODEL") or DEFAULT_MODEL, ready=True)
    if openai_key:
        return dict(provider="OpenAI", key=openai_key, base_url=None, model=get("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL, ready=True)
    return dict(provider=None, key=None, base_url=None, model=None, ready=False)


def run_tool(name: str, args: dict) -> dict:
    fn = TOOLS.get(name)
    if fn is None:
        return dict(오류=f"알 수 없는 도구 {name}")
    try:
        return fn(**args)
    except TypeError as exc:
        return dict(오류=f"인자 오류: {exc}")
    except w.MissingData as exc:
        return dict(오류=str(exc))


def chat(history: list[dict], on_event: Callable[[str, dict], None] | None = None, client=None, model: str | None = None,
         context: str | None = None) -> tuple[str, list]:
    """history: [{'role','content'}]. 도구를 부르며 답을 만들고 (답, 도구 호출 기록) 을 돌려줍니다.
    context: 지도에서 선택한 객체 등 화면 상태 (공개 자료만, 스마트카드 값은 넣지 않음)."""
    cfg = settings()
    if client is None:
        from openai import OpenAI
        if not cfg["ready"]:
            raise RuntimeError("OPENAI_API_KEY 또는 DASHSCOPE_API_KEY+QWEN_BASE_URL 이 설정되지 않았습니다.")
        client = OpenAI(api_key=cfg["key"], base_url=cfg["base_url"])
    model = model or cfg["model"]
    # enable_thinking 은 Qwen 전용 옵션이라 OpenAI 에는 보내지 않음
    extra = {"extra_body": {"enable_thinking": False}} if cfg.get("provider") == "Qwen" else {}
    system = SYSTEM_PROMPT + (f"\n- 현재 화면: {context}. 사용자가 '여기', '이 정류장'처럼 말하면 이것을 가리킨다." if context else "")
    messages = [{"role": "system", "content": system}] + [dict(role=m["role"], content=m["content"]) for m in history]
    trace = []
    for _ in range(MAX_TOOL_ROUNDS):
        resp = client.chat.completions.create(model=model, messages=messages, tools=TOOL_SPECS, **extra)
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return msg.content or "", trace
        messages.append(msg.model_dump(exclude_none=True))
        for call in msg.tool_calls:
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            if on_event:
                on_event("call", dict(name=call.function.name, args=args))
            result = run_tool(call.function.name, args)
            trace.append(dict(name=call.function.name, args=args, result=result))
            if on_event:
                on_event("result", dict(name=call.function.name, result=result))
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)[:12000]})
    return "도구 호출이 너무 많아 멈췄습니다. 질문을 나눠서 해 주세요.", trace
