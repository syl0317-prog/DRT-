"""GTFS 대중교통 경로 탐색 + 트램 연계 DRT 시나리오 비교.

두 시나리오를 같은 출발지·목적지·출발 시각으로 계산합니다.
- 현행: 걷기 + 버스·지하철·트램 (GTFS)
- 개편안: 현행 경로와, 'DRT 정류장까지 걷기 → DRT → 트램 환승역 → 이후 GTFS' 경로 중 빠른 쪽

알고리즘: Connection Scan Algorithm (CSA, earliest arrival). 연결(한 운행의 연속한 두 정류장)을 출발 시각순으로
한 번 훑으며 각 정류장의 가장 빠른 도착 시각을 갱신합니다. 정류장 사이 도보 환승은 직선 300m 이내만 허용합니다.

가정 (화면에도 표시)
- 보행: 직선거리 × 1.42(위례 보행 네트워크 실측 우회계수 중앙값) / 1.2 m/s
- 환승 최소 여유 1분 (같은 운행을 계속 타는 경우 제외)
- DRT 차내시간: 캡스톤 운영 노선 모형(OSRM, 중간 정차 포함, 혼잡 미반영). 실측 아님
- DRT 운행: 트램 출발 시각에 맞춰 환승역에 '여유 시간' 만큼 먼저 도착하도록 출발 (역산형 시간표)
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import streamlit as st

import webdata as w

WALK_MPS = 1.2
DETOUR = 1.42
MAX_ACCESS_M = 800        # 출발·도착 지점에서 정류장까지 최대 직선거리
MAX_TRANSFER_M = 300      # 정류장 사이 도보 환승 최대 직선거리
MIN_TRANSFER_S = 60
SEARCH_WINDOW_S = 2 * 3600
TRANSFER_STATION_STOP = {"T01": "TRAM_106", "T02": "TRAM_108", "R03-BOKJEONG": "TRAM_112", "R04-BOKJEONG": "TRAM_112"}


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(np.asarray(lon2) - lon1) / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def walk_s(straight_m):
    return np.asarray(straight_m) * DETOUR / WALK_MPS


@dataclass
class Network:
    stop_ids: np.ndarray
    stop_names: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    c_dep_stop: np.ndarray
    c_arr_stop: np.ndarray
    c_dep: np.ndarray
    c_arr: np.ndarray
    c_trip: np.ndarray
    trip_route: np.ndarray       # trip 인덱스 → 노선 이름
    trip_headsign: np.ndarray
    footpaths: list = field(default_factory=list)   # stop 인덱스 → [(이웃, 초)]
    index: dict = field(default_factory=dict)        # stop_id → 인덱스
    # 탐색 루프용 파이썬 리스트 (numpy 원소 하나씩 읽기는 느림)
    l_dep: list = field(default_factory=list)
    l_arr: list = field(default_factory=list)
    l_trip: list = field(default_factory=list)
    l_dep_stop: list = field(default_factory=list)
    l_arr_stop: list = field(default_factory=list)

    def __post_init__(self):
        self.l_dep, self.l_arr = self.c_dep.tolist(), self.c_arr.tolist()
        self.l_trip = self.c_trip.tolist()
        self.l_dep_stop, self.l_arr_stop = self.c_dep_stop.tolist(), self.c_arr_stop.tolist()


@st.cache_resource(show_spinner="경로 탐색용 연결망을 만드는 중…")
def network(include_tram: bool = True) -> Network:
    f = w.load_feed()
    stops = f["stops"].reset_index(drop=True)
    idx = {sid: i for i, sid in enumerate(stops["stop_id"])}
    st_ = f["stop_times"].sort_values(["trip_id", "seq"])
    if not include_tram:
        st_ = st_[~st_["route_id"].isin(w.TRAM_ROUTES)]
    trips = st_["trip_id"].astype("category")
    tcode = trips.cat.codes.to_numpy()
    same = tcode[1:] == tcode[:-1]
    s = st_["stop_id"].map(idx).to_numpy()
    dep = st_["dep"].to_numpy()
    c_dep_stop, c_arr_stop = s[:-1][same], s[1:][same]
    c_dep, c_arr, c_trip = dep[:-1][same], dep[1:][same], tcode[:-1][same]
    order = np.argsort(c_dep, kind="stable")

    rs = w.route_summary().set_index("route_id")["노선"]
    tr = f["trips"].set_index("trip_id")
    cats = trips.cat.categories
    trip_route = np.array([rs.get(tr.at[t, "route_id"], tr.at[t, "route_id"]) for t in cats], dtype=object)
    trip_head = np.array([tr.at[t, "trip_headsign"] for t in cats], dtype=object)

    lat, lon = stops["lat"].to_numpy(), stops["lon"].to_numpy()
    foot = [[] for _ in range(len(stops))]
    for i in range(len(stops)):
        d = haversine_m(lat[i], lon[i], lat, lon)
        for j in np.nonzero((d <= MAX_TRANSFER_M) & (d > 0))[0]:
            foot[i].append((int(j), float(walk_s(d[j]))))
    return Network(stops["stop_id"].to_numpy(), stops["stop_name"].to_numpy(), lat, lon,
                   c_dep_stop[order], c_arr_stop[order], c_dep[order], c_arr[order], c_trip[order],
                   trip_route, trip_head, foot, idx)


def stops_near(net: Network, lat, lon, max_m=MAX_ACCESS_M):
    d = haversine_m(lat, lon, net.lat, net.lon)
    near = np.nonzero(d <= max_m)[0]
    return [(int(i), float(walk_s(d[i])), float(d[i])) for i in near]


def csa(net: Network, sources: dict[int, float], t0: int, targets: dict[int, float] | None = None):
    """sources: {정류장 인덱스: 그 정류장 도착 시각(초)}. 가장 빠른 도착 시각과 역추적 라벨.

    targets({정류장: 도보 egress 초})를 주면, 남은 연결의 출발 시각이 지금까지 찾은 가장 빠른 목적지 도착보다
    늦어지는 순간 멈춥니다(그 뒤 연결로는 더 빨리 도착할 수 없음).
    """
    n = len(net.stop_ids)
    inf = math.inf
    arrive = [inf] * n
    label: list = [None] * n
    for s, t in sources.items():
        if t < arrive[s]:
            arrive[s] = t
            label[s] = ("src",)
    trip_board: dict[int, int] = {}
    lo = int(np.searchsorted(net.c_dep, t0, side="left"))
    hi = int(np.searchsorted(net.c_dep, t0 + SEARCH_WINDOW_S, side="right"))
    cd, ca, ct, cs, cr = net.l_dep, net.l_arr, net.l_trip, net.l_dep_stop, net.l_arr_stop
    best_target = min((arrive[s] + e for s, e in targets.items()), default=inf) if targets else inf
    for k in range(lo, hi):
        if cd[k] >= best_target:
            break
        trip = ct[k]
        if trip not in trip_board:
            ds = cs[k]
            slack = 0 if label[ds] is not None and label[ds][0] == "src" else MIN_TRANSFER_S
            if arrive[ds] + slack > cd[k]:
                continue
            trip_board[trip] = k
        a, t_arr = cr[k], ca[k]
        if t_arr < arrive[a]:
            arrive[a] = t_arr
            label[a] = ("ride", trip, trip_board[trip], k)
            if targets and a in targets and t_arr + targets[a] < best_target:
                best_target = t_arr + targets[a]
            for nb, wsec in net.footpaths[a]:
                if t_arr + wsec < arrive[nb]:
                    arrive[nb] = t_arr + wsec
                    label[nb] = ("walk", a, wsec)
                    if targets and nb in targets and t_arr + wsec + targets[nb] < best_target:
                        best_target = t_arr + wsec + targets[nb]
    return arrive, label


_TRAM_SCAN: dict = {}


def csa_from_station(net: Network, station: int, t: float):
    """DRT 로 트램 환승역에 도착한 뒤의 탐색. 여러 출발지가 같은 역·같은 시각에 닿으므로 결과를 재사용합니다."""
    key = (station, int(round(t)))
    if key not in _TRAM_SCAN:
        if len(_TRAM_SCAN) > 2000:
            _TRAM_SCAN.clear()
        _TRAM_SCAN[key] = csa(net, {station: t}, int(t))
    return _TRAM_SCAN[key]


def backtrack(net: Network, label, stop: int):
    legs = []
    guard = 0
    while label[stop] and label[stop][0] != "src" and guard < 50:
        guard += 1
        lab = label[stop]
        if lab[0] == "walk":
            _, frm, wsec = lab
            legs.append(dict(kind="환승 도보", frm=frm, to=stop, start=None, end=None, secs=wsec))
            stop = frm
        else:
            _, trip, kb, ke = lab
            b = net.c_dep_stop[kb]
            legs.append(dict(kind="승차", trip=int(trip), frm=int(b), to=int(stop),
                             start=int(net.c_dep[kb]), end=int(net.c_arr[ke]), kb=int(kb), ke=int(ke)))
            stop = b
    return list(reversed(legs)), stop


def trip_points(net: Network, leg: dict) -> list:
    """한 번 탄 구간이 실제로 거친 정류장 순서 (지도용). 연결 kb~ke 중 같은 운행만 모읍니다."""
    kb, ke = leg.get("kb"), leg.get("ke")
    if kb is None or ke is None:
        return [[net.lat[leg["frm"]], net.lon[leg["frm"]]], [net.lat[leg["to"]], net.lon[leg["to"]]]]
    idx = np.arange(kb, ke + 1)
    idx = idx[(net.c_trip[idx] == leg["trip"]) & (net.c_dep[idx] >= net.c_dep[kb]) & (net.c_arr[idx] <= net.c_arr[ke])]
    stops = [int(net.c_dep_stop[i]) for i in idx] + [int(leg["to"])]
    return [[float(net.lat[i]), float(net.lon[i])] for i in stops]


DRT_GEOMETRY = w.PROC / "drt_routes_geometry.json"


def drt_geometry() -> dict:
    return _drt_geometry(w.file_version(DRT_GEOMETRY))


@st.cache_data(show_spinner=False, max_entries=4)
def _drt_geometry(version) -> dict:
    import json
    return json.loads(DRT_GEOMETRY.read_text(encoding="utf-8"))["routes"] if version is not None else {}


def drt_points(route_id: str, board, station) -> list:
    """DRT 승차 정류장 → 트램역 구간을 실제 도로 선형에서 잘라 냅니다 (선형 없으면 직선)."""
    g = drt_geometry().get(route_id)
    if not g:
        return [list(board), list(station)]
    path = g["path"]
    for stop, waypoint in zip(g["stops"], g.get("snapped_waypoints", [])):
        if (stop["lat"], stop["lon"]) == tuple(board):
            return path[path.index([waypoint["latitude"], waypoint["longitude"]]):]
    near = min(range(len(path)), key=lambda i: (path[i][0] - board[0]) ** 2 + (path[i][1] - board[1]) ** 2)
    return [list(board)] + [list(p) for p in path[near:]]


@dataclass
class Journey:
    scenario: str
    total_s: float
    arrive_s: float
    legs: list                 # 화면용 행
    path: list                 # 지도용 [(kind, [[lat,lon],...])]
    breakdown: dict


def describe(net: Network, origin, dest, t0, access, legs, last_stop, egress_s, pre_legs=None, scenario="현행"):
    """CSA 결과를 화면용 일정·지도 선형·시간 구성으로 바꿉니다."""
    rows, path = list(pre_legs or []), []
    o_lat, o_lon = origin
    walk = wait = ride = 0.0
    t = t0
    if pre_legs:
        for r in pre_legs:
            walk += r.get("walk_s", 0); wait += r.get("wait_s", 0); ride += r.get("ride_s", 0)
            path.extend(r.pop("_path", []))
        t = pre_legs[-1]["_end"]
    else:
        first = legs[0]["frm"] if legs else last_stop
        a_sec = access.get(first, 0.0)
        walk += a_sec
        rows.append(dict(구분="걷기", 내용=f"출발지 → {net.stop_names[first]}", 시작=w.hhmm(t), 끝=w.hhmm(t + a_sec), 분=round(a_sec / 60, 1)))
        path.append(("walk", [[o_lat, o_lon], [net.lat[first], net.lon[first]]]))
        t += a_sec
    for leg in legs:
        f_, to = leg["frm"], leg["to"]
        if leg["kind"] == "환승 도보":
            walk += leg["secs"]
            rows.append(dict(구분="환승 걷기", 내용=f"{net.stop_names[f_]} → {net.stop_names[to]}", 시작=w.hhmm(t),
                             끝=w.hhmm(t + leg["secs"]), 분=round(leg["secs"] / 60, 1)))
            path.append(("walk", [[net.lat[f_], net.lon[f_]], [net.lat[to], net.lon[to]]]))
            t += leg["secs"]
            continue
        if leg["start"] > t:
            wait += leg["start"] - t
            rows.append(dict(구분="대기", 내용=net.stop_names[f_], 시작=w.hhmm(t), 끝=w.hhmm(leg["start"]), 분=round((leg["start"] - t) / 60, 1)))
        ride += leg["end"] - leg["start"]
        name = net.trip_route[leg["trip"]]
        head = net.trip_headsign[leg["trip"]]
        rows.append(dict(구분="승차", 내용=f"{name}{' (' + head + ' 방면)' if head else ''}: {net.stop_names[f_]} → {net.stop_names[to]}",
                         시작=w.hhmm(leg["start"]), 끝=w.hhmm(leg["end"]), 분=round((leg["end"] - leg["start"]) / 60, 1)))
        kind = "tram" if str(name).startswith("위례선") else ("rail" if "호선" in str(name) or "선" == str(name)[-1:] else "bus")
        if kind == "tram":
            route_id = next((rid for rid, label in w.TRAM_ROUTES.items() if label == name), None)
            points = w.tram_segment(route_id, net.stop_ids[f_], net.stop_ids[to])
        else:
            points = trip_points(net, leg)
        if points:
            path.append((kind, points))
        t = leg["end"]
    walk += egress_s
    rows.append(dict(구분="걷기", 내용=f"{net.stop_names[last_stop]} → 목적지", 시작=w.hhmm(t), 끝=w.hhmm(t + egress_s), 분=round(egress_s / 60, 1)))
    path.append(("walk", [[net.lat[last_stop], net.lon[last_stop]], list(dest)]))
    t += egress_s
    transfers = sum(1 for r in rows if r["구분"] in ("승차", "DRT")) - 1
    for r in rows:
        r["분"] = round(float(r["분"]), 1)
    return Journey(scenario, float(t - t0), float(t), rows, path,
                   dict(걷기=round(float(walk) / 60, 1), 대기=round(float(wait) / 60, 1), 차내=round(float(ride) / 60, 1),
                        환승=max(transfers, 0)))


def transit(origin, dest, t0: int, scenario="현행", include_tram: bool = True):
    """걷기 + GTFS 대중교통만으로 가장 빨리 도착하는 경로."""
    net = network() if include_tram else network(False)
    acc = stops_near(net, *origin)
    egr = {i: s for i, s, _ in stops_near(net, *dest)}
    if not acc or not egr:
        return None
    access = {i: s for i, s, _ in acc}
    direct_walk = float(walk_s(haversine_m(origin[0], origin[1], dest[0], dest[1])))
    arrive, label = csa(net, {i: t0 + s for i, s in access.items()}, t0, targets=egr)
    best = min(egr, key=lambda i: arrive[i] + egr[i])
    best_t = arrive[best] + egr[best]
    if not math.isfinite(best_t) or direct_walk <= best_t - t0:
        return Journey(scenario, direct_walk, t0 + direct_walk,
                       [dict(구분="걷기", 내용="출발지 → 목적지 (걸어가는 쪽이 빠름)", 시작=w.hhmm(t0),
                             끝=w.hhmm(t0 + direct_walk), 분=round(direct_walk / 60, 1))],
                       [("walk", [list(origin), list(dest)])], dict(걷기=direct_walk / 60, 대기=0, 차내=0, 환승=0))
    legs, first = backtrack(net, label, best)
    return describe(net, origin, dest, t0, access, legs, best, egr[best], scenario=scenario)


DRT_LEGS_SNAPSHOT = w.PROC / "drt_legs_snapshot.csv"
DRT_LEG_COLS = ["route_id", "stop_id", "stop_name", "latitude", "longitude", "destination_id", "destination_name",
                "road_min", "dwell_min", "ride_min", "method", "source"]


def drt_legs_live() -> pd.DataFrame:
    """캡스톤 웹 설정(sewook31, data/derived/new_route_settings 등 git 제외)에서 R01~R04 를 바로 읽음."""
    sys.path.insert(0, str(w.PROJECT / "sewook31"))
    from modules.punctuality_routes import route_legs
    legs, _ = route_legs(allow_network=False)
    d = pd.DataFrame(legs)
    if d.empty or "ride_min" not in d:
        return pd.DataFrame(columns=DRT_LEG_COLS)
    return d[d["ride_min"].notna() & d["latitude"].notna()][DRT_LEG_COLS].reset_index(drop=True)


def drt_legs() -> pd.DataFrame:
    return _drt_legs(drt_stops_version())


def drt_stops_version():
    return w.file_version(DRT_LEGS_SNAPSHOT), w.file_version(w.PROJECT / "data/derived/new_route_settings/locations.json")


def drt_input_version():
    return (drt_stops_version(), w.file_version(DRT_GEOMETRY),
            w.file_version(w.PROC / "route_speed" / "route_factors.csv"))


@st.cache_data(show_spinner=False, max_entries=4)
def _drt_legs(version) -> pd.DataFrame:
    """R01~R04 DRT 승차 정류장 → 트램 환승역 차내시간.

    팀원 모두 같은 값을 쓰도록 git 에 있는 스냅샷(data/processed/drt_legs_snapshot.csv)을 먼저 읽습니다.
    캡스톤 웹에서 노선을 바꿨다면 `python wirye_web/router.py --snapshot` 으로 스냅샷을 다시 만드세요.
    """
    if DRT_LEGS_SNAPSHOT.exists():
        d = pd.read_csv(DRT_LEGS_SNAPSHOT, encoding="utf-8-sig", dtype={"stop_id": str})
    else:
        try:
            d = drt_legs_live()
        except Exception as exc:  # noqa: BLE001 - 캡스톤 모듈이 없어도 현행 경로는 보여 줍니다
            st.warning(f"DRT 노선 정보를 읽지 못했습니다: {exc}")
            d = pd.DataFrame(columns=DRT_LEG_COLS)
    d = d.copy()
    d["tram_stop"] = d["destination_id"].map(TRANSFER_STATION_STOP)
    return d[["route_id", "stop_id", "stop_name", "latitude", "longitude", "destination_name", "ride_min", "tram_stop"]].reset_index(drop=True)



SPEED_SCENARIOS = {"모형 그대로": None, "보통 날 (중앙값)": "k_보통날", "느린 날 (하위 15%)": "k_느린날"}
# 화면 표시용 이름 (내부 값은 그대로 두고 처음 보는 사람이 알 수 있는 말로만 바꿔 보여 줌)
SPEED_LABEL = {"모형 그대로": "혼잡 미반영", "보통 날 (중앙값)": "평소 속도", "느린 날 (하위 15%)": "혼잡 속도",
               "보통 날": "평소 속도", "느린 날": "혼잡 속도"}
SPEED_NOTE = ("평소 속도 = 시간대별 도로 속도의 중앙값(KTDB 2024) · 혼잡 속도 = 속도가 가장 느린 15% 수준"
              "(VIEW-T, 07·08·17·18시만, 그 밖 시각은 평소와 같음) · 혼잡 미반영 = 도로 경로 모형(OSRM) 그대로")


def speed_label(name: str) -> str:
    return SPEED_LABEL.get(name, name)


def speed_short(name: str) -> str:
    """좁은 버튼용 짧은 이름 (평소 / 혼잡 / 혼잡 미반영)."""
    return speed_label(name).removesuffix(" 속도")


@st.cache_resource(show_spinner=False, max_entries=4)
def _routing_speed_factors(version):
    return w.load_speed()["factors"].set_index(["route_id", "시각"])


def speed_factor(route_id: str, t: float, scenario: str) -> tuple[float, float, str]:
    """(시간표 계획용 k, 실제 운행 k, 설명).

    k 는 노선을 실제 도로에 붙여 KTDB 2024 시간대 속도로 구한 차내시간 / OSRM 모형 차내시간 (06~23시).
    느린 날은 VIEW-T 하위 15% 속도 비율을 곱한 값이며 07·08·17·18시 밖에서는 보통 날과 같습니다.
    운영자는 보통 날 속도로 DRT 시간표를 짜고(계획 k), 실제로는 고른 시나리오의 속도로 달린다고 봅니다.
    실제가 계획보다 느리면 환승역 도착이 늦어져 다음 트램을 탈 수 있습니다.
    """
    col = SPEED_SCENARIOS.get(scenario)
    if col is None:
        return 1.0, 1.0, "혼잡 미반영"
    try:
        f = _routing_speed_factors(w.file_version(w.PROC / "route_speed" / "route_factors.csv"))
    except w.MissingData:
        return 1.0, 1.0, "도로 속도 자료 없음 · 혼잡 미반영"
    key = (route_id, int(t // 3600))
    if key not in f.index:
        return 1.0, 1.0, "도로 속도 시간대 밖 · 혼잡 미반영"
    row = f.loc[key]
    real = float(row[col])
    return float(row["k_보통날"]), real, f"도로 {speed_label(scenario)} ×{real:.2f}"


@st.cache_resource(show_spinner=False)
def _tram_departures_by_stop():
    departures = w.load_feed()["stop_times"]
    tram = departures[departures["route_id"].isin(w.TRAM_ROUTES)]
    schedules = {}
    for (stop_id, _, _), group in tram.groupby(["stop_id", "route_id", "direction_id"]):
        schedules.setdefault(stop_id, []).append(np.sort(group["dep"].unique()))
    return schedules


def with_drt(origin, dest, t0: int, buffer_min: float = 3.0, routes: tuple = ("R01", "R02", "R03", "R04"),
             speed: str = "모형 그대로"):
    """DRT 정류장까지 걷고, 트램 출발에 맞춘 DRT 로 환승역까지 간 뒤 GTFS 로 이어 가는 가장 빠른 경로."""
    net = network()
    legs = drt_legs()
    if legs.empty:
        return None
    legs = legs[legs["route_id"].isin(routes)]
    schedules = _tram_departures_by_stop()
    egr = {i: s for i, s, _ in stops_near(net, *dest)}
    if not egr:
        return None
    best = None
    for r in legs.itertuples():
        d = float(haversine_m(origin[0], origin[1], r.latitude, r.longitude))
        if d > MAX_ACCESS_M:
            continue
        walk_sec = float(walk_s(d))
        at_stop = t0 + walk_sec
        k_plan, k_real, k_note = speed_factor(r.route_id, at_stop, speed)
        ride_plan, ride = r.ride_min * 60 * k_plan, r.ride_min * 60 * k_real
        ti = net.index[r.tram_stop]
        # 트램 방향마다 따로 맞춥니다. 한쪽 방향 트램에 맞춘 DRT 를 타고 반대 방향으로 갔다 돌아오는 경로를 막기 위해서입니다.
        for tram_deps in schedules.get(r.tram_stop, ()):
            # DRT 는 트램 출발 buffer 분 전에 환승역에 닿도록 정류장을 출발 → 정류장 출발 = 트램 출발 - buffer - 계획 차내시간
            stop_deps = tram_deps - buffer_min * 60 - ride_plan
            k = np.searchsorted(stop_deps, at_stop)
            if k >= len(stop_deps):
                continue
            drt_dep, drt_arr = float(stop_deps[k]), float(stop_deps[k] + ride)   # 실제 도착은 실제 속도로
            arrive, label = csa_from_station(net, ti, drt_arr)
            end = min(egr, key=lambda i: arrive[i] + egr[i])
            total_end = float(arrive[end] + egr[end])
            if not math.isfinite(total_end):
                continue
            rides = sum(1 for leg in backtrack(net, label, end)[0] if leg["kind"] == "승차")
            key = (round(total_end), rides)
            if best is None or key < best[0]:
                best = (key, r, walk_sec, drt_dep, drt_arr, label, end, egr[end], ti, k_note)
    if best is None:
        return None
    _, r, walk_sec, drt_dep, drt_arr, label, end, egress, ti, k_note = best
    pre = [
        dict(구분="걷기", 내용=f"출발지 → DRT {r.stop_name} ({r.stop_id})", 시작=w.hhmm(t0), 끝=w.hhmm(t0 + walk_sec),
             분=round(walk_sec / 60, 1), walk_s=walk_sec, _path=[("walk", [list(origin), [r.latitude, r.longitude]])], _end=t0 + walk_sec),
    ]
    if drt_dep > t0 + walk_sec:
        pre.append(dict(구분="대기", 내용=f"DRT {r.stop_id}", 시작=w.hhmm(t0 + walk_sec), 끝=w.hhmm(drt_dep),
                        분=round((drt_dep - t0 - walk_sec) / 60, 1), wait_s=drt_dep - t0 - walk_sec, _end=drt_dep))
    pre.append(dict(구분="DRT", 내용=f"{r.route_id}: {r.stop_name} → {r.destination_name} (여유 {buffer_min:g}분 · {k_note})",
                    시작=w.hhmm(drt_dep), 끝=w.hhmm(drt_arr), 분=round((drt_arr - drt_dep) / 60, 1), ride_s=drt_arr - drt_dep,
                    _path=[(f"drt-{r.route_id}", drt_points(r.route_id, (r.latitude, r.longitude), (net.lat[ti], net.lon[ti])))],
                    _end=drt_arr))
    legs_after, _ = backtrack(net, label, end)
    j = describe(net, origin, dest, t0, {}, legs_after, end, egress, pre_legs=pre, scenario="DRT 포함")
    for row in j.legs:
        for k in [k for k in row if k.startswith("_") or k in ("walk_s", "wait_s", "ride_s")]:
            row.pop(k)
    return j


RAIL_DESTINATIONS = ["복정", "문정", "장지", "가락시장", "잠실(송파구청)", "석촌", "수서", "선릉", "강남구청",
                     "남한산성입구(성남법원·검찰청)", "모란", "마천", "거여", "오금", "천호(풍납토성)", "왕십리(성동구청)",
                     "광화문(세종문화회관)", "남위례"]


@st.cache_data
def origins() -> pd.DataFrame:
    """출발지 후보: 좌표 있는 단지 + 행정동별 인구 상위 격자 3곳."""
    acc = w.load_access()
    a = acc["apartments"]
    rows = [dict(label=f"단지 · {r.단지명}", lat=r.lat, lon=r.lon, 구분="단지") for r in a.itertuples()]
    g = acc["grid"]
    for dong, grp in g.groupby("행정동"):
        for i, r in enumerate(grp.sort_values("인구", ascending=False).head(3).itertuples(), start=1):
            rows.append(dict(label=f"{dong} · 인구 밀집 {i} (격자 {r.격자ID}, {r.인구:,}명)", lat=r.lat, lon=r.lon, 구분="격자"))
    return pd.DataFrame(rows)


@st.cache_data
def destinations() -> pd.DataFrame:
    """목적지 후보: 위례선 트램 정거장 + 위례 GTFS 안의 지하철역(5·8호선, 수인분당선)."""
    f = w.load_feed()
    s = f["stops"]
    rows = [dict(label=f"트램 · {r.stop_name}", lat=r.lat, lon=r.lon)
            for r in s[s["stop_id"].str.startswith("TRAM_")].itertuples()]
    rs = w.route_summary()
    rail_ids = set(f["stop_times"].loc[f["stop_times"]["route_id"].isin(rs.loc[rs["수단"] == "도시철도", "route_id"]), "stop_id"])
    rail = s[s["stop_id"].isin(rail_ids)].groupby("stop_name")[["lat", "lon"]].mean()
    rows += [dict(label=f"지하철 · {name}역", lat=rail.at[name, "lat"], lon=rail.at[name, "lon"])
             for name in RAIL_DESTINATIONS if name in rail.index]
    return pd.DataFrame(rows)


def compare(origin, dest, t0: int, buffer_min: float = 3.0, speed: str = "모형 그대로"):
    base = transit(origin, dest, t0)
    drt = with_drt(origin, dest, t0, buffer_min, speed=speed)
    plan = drt if (drt and (base is None or drt.total_s < base.total_s)) else base
    if plan is not None and plan is base:
        plan = Journey("DRT 포함", base.total_s, base.arrive_s, base.legs, base.path, base.breakdown)
    return base, plan, drt


STAGES = ("버스·지하철", "트램 추가", "트램+DRT 추가")


def departure_times(hour: int) -> tuple:
    return tuple(hour * 3600 + m * 60 for m in range(0, 120, 10))


def compare_stages(origin, dest, t0, buffer_min=3.0, speed="모형 그대로"):
    bus_rail = transit(origin, dest, t0, STAGES[0], include_tram=False)
    tram, plan, drt = compare(origin, dest, t0, buffer_min, speed)
    if tram:
        tram.scenario = STAGES[1]
    if plan:
        plan.scenario = STAGES[2]
    return (bus_rail, tram, plan), drt


def batch_stages(dest_lat, dest_lon, times, buffer, speed):
    return _batch_stages(dest_lat, dest_lon, times, buffer, speed, drt_input_version())


@st.cache_data(show_spinner=False, max_entries=20)
def _batch_stages(dest_lat, dest_lon, times, buffer, speed, version):
    rows = []
    for origin in origins().itertuples():
        samples = []
        for t in times:
            stages, _ = compare_stages((origin.lat, origin.lon), (dest_lat, dest_lon), t, buffer, speed)
            if all(stages):
                samples.append([j.total_s / 60 for j in stages])
        values = np.array(samples).reshape(-1, 3)
        averages = values.mean(axis=0) if len(values) else [math.nan] * 3
        base, tram, drt = averages
        rows.append(dict(출발지=origin.label, 구분=origin.구분, lat=origin.lat, lon=origin.lon,
                         버스지하철_분=base, 트램포함_분=tram, DRT포함_분=drt, 단축_분=base - drt,
                         DRT추가단축_분=tram - drt, 비교시각수=len(samples)))
    return pd.DataFrame(rows).round(2)


if __name__ == "__main__" and "--snapshot" in sys.argv:
    snap = drt_legs_live()
    snap.to_csv(DRT_LEGS_SNAPSHOT, index=False, encoding="utf-8-sig")
    print(f"{len(snap)}개 정류장 → {DRT_LEGS_SNAPSHOT}")
