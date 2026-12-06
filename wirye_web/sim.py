"""트램 연계 DRT 이산사건 시뮬레이션 (R01~R04).

구조 (무당이 셔틀 시뮬레이션과 같은 틀: 승객 도착 → 대기열 → 정원 → 반복 평균)
1. 운행 계획: 환승역 트램 출발에 맞춰 역산. 트램 출발 - 여유 - (보통 날 차내시간) 에 첫 정류장 출발.
   차량이 돌아와 있어야 그 트램에 맞춘 운행을 넣을 수 있고, 못 돌아오면 그 트램은 건너뜀.
2. 실제 운행: 고른 날(보통/느린)의 노선별 시간대 혼잡계수 × 운행마다 작은 변동(로그정규 σ=0.1).
   계획보다 늦게 돌아오면 다음 운행 출발도 늦어짐(지연 전파).
3. 승객: 정류장별 시간대 도착률의 포아송 도착 (시간표·앱을 보는 승객은 계획 정차 1~3분 전에 맞춰 나옴) → 먼저 오는 DRT 에 빈자리가 있으면 탑승(정원 초과 시 다음 차)
   → 환승역 도착 + 환승 1분 뒤 처음 오는 트램 탑승. 계획한 트램을 타면 '환승 성공'.
4. 같은 조건으로 N회 반복해 평균을 내고, 1회는 지도 재생용 기록을 남김.

차내시간 = 도로 주행(OSRM 모형, data/processed/drt_legs_snapshot.csv 의 road_min) × 혼잡계수
(data/processed/route_speed/route_factors.csv: KTDB 2024 보통 날, VIEW-T 느린 날) + 중간 정차 1분씩(혼잡 무관).
"""
from __future__ import annotations

import math
import random
import statistics as stats
from dataclasses import dataclass, field

import pandas as pd

import router
import webdata as w

TRIP_RATE = 2.0           # 1인 하루 통행 (수도권 평균 수준 가정)
TRANSFER_S = 60           # DRT 하차 → 트램 승차 최소 시간
TURNAROUND_MIN = 4.0      # 환승역 회차 (스마트카드 분석과 같은 가정)
TRIP_SIGMA = 0.10         # 운행마다 차내시간 변동
INFORMED_LEAD_MIN = (1.0, 3.0)   # 시간표 보고 오는 승객: 계획 정차 몇 분 전에 정류장 도착 (균등분포)
CATCH_M = 400             # DRT 정류장 이용권 (직선)
TRAM_WALK_OK_M = 400      # 트램역까지 이만큼 이내면 DRT 대신 걸어간다고 봄
STATION_NEAR_M = 300      # 환승역에서 이만큼(직선) 안의 정류장은 타는 곳으로 보지 않음 (그 정류장까지 걸으면 역도 바로 앞)
DAY_COL = {"보통 날": "k_보통날", "느린 날": "k_느린날"}


# ------------------------------------------------------------------ 입력
def _dist(a_lat, a_lon, b_lat, b_lon):
    dy = (b_lat - a_lat) * 111_320
    dx = (b_lon - a_lon) * 111_320 * math.cos(math.radians(a_lat))
    return math.hypot(dx, dy)


def load_inputs() -> dict:
    """노선(정류장 순서·차내시간·도로 형상), 환승역 트램 출발, 혼잡계수, 정류장 이용권 인구."""
    w.require(router.DRT_GEOMETRY, "`scripts/export_drt_geometry.py` 를 실행하세요.")
    geo = router.drt_geometry()
    legs = router.drt_legs()
    # 정차시간은 혼잡과 무관하므로 도로 주행시간과 나눠 씀 (snapshot 의 road_min, dwell_min)
    snap = pd.read_csv(router.DRT_LEGS_SNAPSHOT, encoding="utf-8-sig", dtype={"stop_id": str}).set_index("stop_id")
    routes = {}
    for rid, g in geo.items():
        lg = legs[legs["route_id"] == rid].set_index("stop_id")
        order = [s for s in g["stops"] if s["stop_id"] in lg.index]
        if not order:
            continue
        road = [float(snap.at[s["stop_id"], "road_min"]) for s in order]
        dwell = [float(snap.at[s["stop_id"], "dwell_min"]) for s in order]
        station = g["stops"][-1]
        tram_stop = lg["tram_stop"].iat[0]
        st_name = lg["destination_name"].iat[0]
        dep = w.stop_departures(tram_stop)
        dep = dep[dep["route_id"].isin(w.TRAM_ROUTES)
                  & ~dep["행선지"].str.removesuffix("역").eq(st_name.removesuffix("역"))]
        routes[rid] = dict(
            stops=[dict(stop_id=s["stop_id"], name=str(lg.at[s["stop_id"], "stop_name"]), lat=s["lat"], lon=s["lon"],
                        path_m=s["path_m"]) for s in order],
            road=road, dwell=dwell, station=dict(name=st_name, tram_stop=tram_stop, lat=station["lat"], lon=station["lon"],
                                    path_m=g["path_m"][-1]),
            trams=sorted(set(int(x) for x in dep["dep"])), path=g["path"], path_m=g["path_m"])
    f = w.load_speed()["factors"]
    k = {(r.route_id, int(r.시각)): (float(r.k_보통날), float(r.k_느린날)) for r in f.itertuples()}
    # 정류장 이용권 인구: 트램역까지 걷기 먼(400m 넘는) 격자 중 가장 가까운 DRT 정류장이 400m 안
    grid = w.load_access()["grid"]
    grid = grid[(grid["인구"] > 0) & (grid["트램역_보행m"] > TRAM_WALK_OK_M)]
    all_stops = [(rid, s) for rid, r in routes.items() for s in r["stops"]]
    pop = {s["stop_id"]: 0 for _, s in all_stops}
    board = [(rid, s) for rid, s in all_stops
             if _dist(s["lat"], s["lon"], routes[rid]["station"]["lat"], routes[rid]["station"]["lon"]) > STATION_NEAR_M]
    for c in grid.itertuples():
        d, sid = min((_dist(c.lat, c.lon, s["lat"], s["lon"]), s["stop_id"]) for _, s in board)
        if d <= CATCH_M:
            pop[sid] += int(c.인구)
    hourly = w.load_od()["hourly"].set_index("출발시간대")["위례출발_비중"].reindex(range(24)).fillna(0).tolist()
    return dict(routes=routes, k=k, pop=pop, od_hourly=hourly)


def public_demand(inp: dict, rate: float) -> dict:
    """공개 추정 수요: 이용권 인구 × 하루 2통행 × DRT 이용률 × 위례 출발 시간대 비중 (정류장별 시간당 승객)."""
    return {sid: [p * TRIP_RATE * rate * inp["od_hourly"][h] for h in range(24)] for sid, p in inp["pop"].items()}


def smartcard_demand(inp: dict, share: float) -> dict | None:
    """스마트카드 수요: 노선별 시간대 트램역행 잠재 수요 × 전환율, 정류장에는 이용권 인구 비례로 나눔."""
    try:
        drt = w.load_smartcard()["drt"]
    except w.MissingData:
        return None
    out = {}
    for rid, r in inp["routes"].items():
        sids = [s["stop_id"] for s in r["stops"]]
        tot = sum(inp["pop"][s] for s in sids)
        wgt = {s: (inp["pop"][s] / tot if tot else 1 / len(sids)) for s in sids}
        per_h = drt[drt["route_id"] == rid].set_index("시")["트램역행_잠재수요"].reindex(range(24)).fillna(0)
        for s in sids:
            out[s] = [float(per_h[h]) * share * wgt[s] for h in range(24)]
    return out


# ------------------------------------------------------------------ 시뮬레이션
@dataclass
class Params:
    start_h: int = 7
    end_h: int = 9
    day: str = "보통 날"          # 실제로 달리는 날
    plan_day: str = "보통 날"     # 시간표를 짤 때 가정한 날 (느린 날로 짜면 운행은 줄지만 덜 늦음)
    buffer_min: float = 3.0
    vehicles: dict = field(default_factory=lambda: {"R01": 2, "R02": 2, "R03": 2, "R04": 2})
    capacity: int = 11
    demand: dict = field(default_factory=dict)   # stop_id -> [시간당 승객 24개]
    trip_sigma: float = TRIP_SIGMA                # 운행마다 차내시간 변동 폭 (로그정규 표준편차, 0.10 ≈ ±10%)
    informed: float = 0.0                         # 시간표(앱)를 보고 정차 직전에 나오는 승객 비율. 0 = 모두 무작위 도착


def _k(inp, rid, t, col_idx):
    h = min(max(int(t // 3600), 6), 23)
    return inp["k"].get((rid, h), (1.0, 1.0))[col_idx]


def _arrivals(rng, rates, t0, t1):
    """시간대별 도착률이 다른 포아송 도착. 시간 경계를 넘으면 그 시각부터 다음 시간대 도착률로 다시 뽑음(무기억성)."""
    out, t = [], t0
    while t < t1:
        boundary = (int(t // 3600) + 1) * 3600
        lam = rates[int(t // 3600) % 24] / 3600
        nxt = t + rng.expovariate(lam) if lam > 0 else boundary
        if nxt >= boundary:
            t = boundary
            continue
        t = nxt
        if t < t1:
            out.append(t)
    return out


def run_once(inp: dict, p: Params, seed: int, record: bool = False) -> dict:
    t0, t1 = p.start_h * 3600, p.end_h * 3600
    day_idx = 1 if p.day == "느린 날" else 0
    plan_idx = 1 if p.plan_day == "느린 날" else 0
    pax, trips_out, rec = [], [], dict(vehicles=[], queues=[], transfers=[], trips=[])
    for rid, r in inp["routes"].items():
        # Key shocks by the intended tram, so skipped trips cannot shift later draws.
        demand_rng = random.Random(f"{seed}:{rid}:demand")
        trip_rng = random.Random(f"{seed}:{rid}:traffic")
        road, dwell = r["road"], r["dwell"]
        seg = [road[i] - road[i + 1] for i in range(len(road) - 1)] + [road[-1]]      # 도로 주행(분), 혼잡계수 적용
        stop_dw = [dwell[i] - dwell[i + 1] for i in range(len(dwell) - 1)] + [0.0]   # 다음 정류장 정차(분), 혼잡 무관

        def ride_from_first(k):
            return road[0] * k + dwell[0]
        trams = r["trams"]
        # 1) 운행 계획 (보통 날 속도로 역산, 차량이 돌아와 있을 때만)
        nveh = max(int(p.vehicles.get(rid, 1)), 0)
        ready = [t0 - 1800.0] * nveh
        plan = []
        for td in trams:
            shock = trip_rng.gauss(0, 1)
            if td < t0 or not nveh:
                continue
            k_plan = _k(inp, rid, td, plan_idx)
            start = td - p.buffer_min * 60 - ride_from_first(k_plan) * 60
            if start > t1:
                break
            v = min(range(nveh), key=lambda i: ready[i])
            if ready[v] > start:
                continue
            ready[v] = td - p.buffer_min * 60 + TURNAROUND_MIN * 60 + road[0] * k_plan * 60   # 빈 차 회송은 정차 없음
            plan.append((v, td, start, shock))
        # 정류장별 계획 정차 시각 (시간표). 시간표를 보는 승객은 이 시각에 맞춰 나옴
        plan_at = [[] for _ in r["stops"]]
        for v, td, start, shock in plan:
            t = start
            for i in range(len(seg)):
                plan_at[i].append(t)
                t += (seg[i] * _k(inp, rid, td, plan_idx) + stop_dw[i]) * 60
        for lst in plan_at:
            lst.sort()
        # 2) 실제 운행 시각 (지연 전파)
        actual_ready = [t0 - 1800.0] * nveh
        events = []   # (도착 시각, trip 번호, 정류장 순번)
        trips = []
        for v, td, start, shock in sorted(plan, key=lambda x: x[2]):
            s = max(start, actual_ready[v])
            k_act = _k(inp, rid, s, day_idx) * math.exp(shock * p.trip_sigma)
            times, t = [], s
            for i in range(len(seg)):
                times.append(t)
                t += (seg[i] * k_act + stop_dw[i]) * 60
            arr = t
            actual_ready[v] = arr + TURNAROUND_MIN * 60 + road[0] * k_act * 60
            trips.append(dict(route=rid, veh=v, td=td, start=s, plan_start=start, times=times, arr=arr,
                              ret=actual_ready[v], load=0, loads=[], ok=arr + TRANSFER_S <= td))
            for i, tt in enumerate(times):
                events.append((tt, len(trips) - 1, i))
        events.sort()
        # 3) 승객
        queues = {i: [] for i in range(len(r["stops"]))}
        stop_arr = []
        info_rng = random.Random(f"{seed}:{rid}:informed")   # 별도 난수: 비율을 바꿔도 다른 무작위 값은 그대로
        for i, s in enumerate(r["stops"]):
            for a in _arrivals(demand_rng, p.demand.get(s["stop_id"], [0] * 24), t0 - 900, t1):
                if p.informed > 0 and info_rng.random() < p.informed:
                    # 나가려던 시각 이후 첫 계획 정차에 맞춰 1~3분 전에 도착 (차가 늦으면 그만큼 더 기다림)
                    nxt = next((pt for pt in plan_at[i] if pt - INFORMED_LEAD_MIN[0] * 60 >= a), None)
                    if nxt is not None:
                        a = nxt - info_rng.uniform(*INFORMED_LEAD_MIN) * 60
                stop_arr.append((a, i))
        stop_arr.sort()
        ai = 0
        for tt, ti, i in events:
            while ai < len(stop_arr) and stop_arr[ai][0] <= tt:
                a, si = stop_arr[ai]
                q = dict(route=rid, stop=si, arrive=a, skipped=0, board=None, trip=None)
                queues[si].append(q)
                pax.append(q)
                if record:
                    rec["queues"].append([round(a), r["stops"][si]["stop_id"], len(queues[si])])
                ai += 1
            tr = trips[ti]
            free = p.capacity - tr["load"]
            boarded = 0
            while queues[i] and free > 0:
                q = queues[i].pop(0)
                q["board"], q["trip"] = tt, ti
                free -= 1
                boarded += 1
            for q in queues[i]:
                q["skipped"] += 1
            tr["load"] += boarded
            tr["loads"].append(tr["load"])
            if record and boarded:
                rec["queues"].append([round(tt), r["stops"][i]["stop_id"], len(queues[i])])
        for a, si in stop_arr[ai:]:
            pax.append(dict(route=rid, stop=si, arrive=a, skipped=0, board=None, trip=None))
        # 승객의 트램 탑승
        for q in pax:
            if q["route"] != rid or q["trip"] is None:
                continue
            tr = trips[q["trip"]]
            nxt = next((td for td in trams if td >= tr["arr"] + TRANSFER_S), None)
            q["tram"], q["planned"], q["ride"] = nxt, tr["td"], tr["arr"] - q["board"]
        for tr in trips:
            trips_out.append(tr)
            if record:
                st = r["stops"]
                kf = [[round(tr["start"]) - 1, st[0]["path_m"], 0]]
                for i, tt in enumerate(tr["times"]):
                    kf.append([round(tt), st[i]["path_m"], tr["loads"][i] if i < len(tr["loads"]) else tr["load"]])
                kf.append([round(tr["arr"]), r["station"]["path_m"], tr["load"]])
                kf.append([round(tr["arr"]) + 30, r["station"]["path_m"], 0])
                kf.append([round(tr["arr"] + TURNAROUND_MIN * 60), r["station"]["path_m"], 0])
                kf.append([round(tr["ret"]), st[0]["path_m"], 0])
                rec["vehicles"].append(dict(route=rid, veh=tr["veh"], kf=kf))
                rec["transfers"].append([round(tr["arr"]), rid, bool(tr["ok"]), tr["load"], round(tr["td"])])
                # 재생용 운행 기록: [실제 출발, 노선, 차량, 계획 출발, 환승역 도착, 맞출 트램, 성공, 탑승, 회송 완료]
                rec["trips"].append([round(tr["start"]), rid, tr["veh"], round(tr["plan_start"]), round(tr["arr"]),
                                     round(tr["td"]), bool(tr["ok"]), tr["load"], round(tr["ret"])])
    return dict(pax=[q for q in pax if t0 <= q["arrive"] < t1], trips=[t for t in trips_out if t0 <= t["td"] < t1 + 1800],
                record=rec if record else None,
                busy={rid: sum(max(0, min(t["ret"], t1) - max(t["start"], t0))
                               for t in trips_out if t["route"] == rid) for rid in inp["routes"]})


def summarize(res: dict, end_s: float) -> dict:
    pax, trips = res["pax"], res["trips"]
    served = [q for q in pax if q["trip"] is not None]
    waits = [(q["board"] - q["arrive"]) / 60 for q in served]
    ok = [q for q in served if q.get("tram") is not None and q["tram"] <= q["planned"]]   # 계획한 트램 또는 그보다 앞차
    to_tram = [(q["tram"] - q["arrive"]) / 60 for q in served if q.get("tram") is not None]
    loads = [t["load"] for t in trips]
    return dict(
        승객=len(pax), 수송=len(served), 미수송=len(pax) - len(served),
        평균대기_분=stats.fmean(waits) if waits else float("nan"),
        대기90_분=(sorted(waits)[int(0.9 * (len(waits) - 1))] if waits else float("nan")),
        환승성공률=(len(ok) / len(served)) if served else float("nan"),
        환승실패=len(served) - len(ok),
        트램까지_분=stats.fmean(to_tram) if to_tram else float("nan"),
        만차로_놓침=sum(1 for q in pax if q["skipped"] > 0),
        운행=len(trips), 트램놓친_운행=sum(1 for t in trips if not t["ok"]),
        평균재차=stats.fmean(loads) if loads else 0.0, 최대재차=max(loads) if loads else 0,
    )


def run(inp: dict, p: Params, reps: int = 30, seed: int = 20261205, record: bool = True) -> dict:
    """reps 회 반복 평균(전체·노선별)과 1회 재생 기록."""
    rows, by_route = [], []
    playback = None
    for i in range(reps):
        res = run_once(inp, p, seed + i, record=record and i == 0)
        if i == 0:
            playback = res["record"]
        rows.append(summarize(res, p.end_h * 3600))
        for rid in inp["routes"]:
            sub = dict(pax=[q for q in res["pax"] if q["route"] == rid], trips=[t for t in res["trips"] if t["route"] == rid])
            available = p.vehicles.get(rid, 1) * (p.end_h - p.start_h) * 3600
            by_route.append(dict(노선=rid, 차량이용률=res["busy"][rid] / available if available else float("nan"),
                                 **summarize(sub, p.end_h * 3600)))
    df = pd.DataFrame(rows)
    mean = df.mean(numeric_only=True).to_dict()
    sd = df.std(numeric_only=True).fillna(0).to_dict()          # 반복 간 표준편차 (변동성)
    ci = (df["환승성공률"].std() or 0) * 1.96 / math.sqrt(reps)
    g = pd.DataFrame(by_route).groupby("노선")
    routes = g.mean(numeric_only=True).reset_index()
    routes_sd = g.std(numeric_only=True).fillna(0).reset_index()
    return dict(mean=mean, sd=sd, ci_success=ci, routes=routes, routes_sd=routes_sd, per_rep=df, record=playback, reps=reps)


def tram_tracks(start_s: int, end_s: int) -> list:
    """가정 시간표의 정거장 시각 사이를 OSM 선로의 누적 거리에 따라 보간합니다."""
    f = w.load_feed()
    st = f["stop_times"]
    st = st[st["route_id"].isin(w.TRAM_ROUTES)]
    trips = st.groupby("trip_id")["dep"].agg(["min", "max"])
    keep = trips[(trips["max"] >= start_s) & (trips["min"] <= end_s)].index
    sub = st[st["trip_id"].isin(keep)].sort_values(["trip_id", "seq"])
    names = f["stops"].set_index("stop_id")["stop_name"].to_dict()
    out = []
    for _, g in sub.groupby("trip_id"):
        route_id = g["route_id"].iat[0]
        stops = list(g.itertuples(index=False))
        points = []
        for a, b in zip(stops, stops[1:]):
            segment = w.tram_segment(route_id, a.stop_id, b.stop_id)
            if not segment:
                break
            distances = [0.0]
            for start, end in zip(segment, segment[1:]):
                distances.append(distances[-1] + _dist(*start, *end))
            duration = int(b.dep - a.dep)
            points.extend([int(a.dep) + duration * dist / distances[-1], *point]
                          for dist, point in zip(distances[:-1], segment[:-1]))
        else:
            if points:
                points.append([int(stops[-1].dep), *segment[-1]])
                out.append(dict(route=w.TRAM_ROUTES[route_id], head=str(g["trip_headsign"].iat[0]), pts=points,
                                stops=[[int(stop.dep), names.get(stop.stop_id, stop.stop_id)] for stop in stops]))
    return out
