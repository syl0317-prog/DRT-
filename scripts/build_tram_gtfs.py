"""위례선 트램 가상 시간표를 GTFS 로 만들고, 위례 GTFS 와 합칩니다.

    .venv/Scripts/python.exe scripts/build_tram_gtfs.py

입력
- data/assumptions/tram_timetable.json  : 구간 소요시간, 첫차·막차, 첨두/비첨두 배차, 첨두 시간대
- data/processed/wirye_tram_official_stations.geojson : 정거장 12곳 좌표
- data/processed/gtfs_wirye/             : scripts/clip_gtfs_wirye.py 로 만든 위례 GTFS (합칠 때만)

출력
- data/processed/gtfs_tram_wirye/  트램만 있는 GTFS (작아서 git 추적)
- data/processed/gtfs_wirye_tram/  위례 버스·지하철 + 트램 합본 (크므로 gitignore)

규칙과 한계
- 개통 전이라 공식 GTFS 가 없습니다. 시간표 전체가 가정값(assumption)입니다.
- 본선 101 마천역 → 112 복정역만 만듭니다. 지선(108→109→110)은 구간 소요시간이 없어 넣지 않습니다.
- 양방향을 만들고, 역방향은 같은 구간 시간을 거꾸로 씁니다.
- 구간 시간에 정차시간이 포함됐다고 보고 각 정거장의 도착=출발로 둡니다.
- 기점 출발을 첫차부터 막차까지 냅니다. 첨두 시간대(정거장 기준) 동안 모든 정거장에 첨두 배차로
  트램이 오도록 기점에서는 편도시간만큼 일찍 첨두 배차를 시작하고, 그 밖에서는 비첨두 배차로 냅니다.
  첨두 출발 시각은 웹(peak_operations.tram_departures)의 가상 시간표와 같은 격자에 놓입니다.
- route_type 은 합칠 위례 GTFS 와 같은 TAGO 코드의 1(도시철도)을 씁니다.
  국제 GTFS 의 0(트램)은 TAGO 에서 시내버스라 쓰면 안 됩니다.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
TIMETABLE = PROJECT / "data/assumptions/tram_timetable.json"
STATIONS = PROJECT / "data/processed/wirye_tram_official_stations.geojson"
WIRYE = PROJECT / "data/processed/gtfs_wirye"
TRAM_OUT = PROJECT / "data/processed/gtfs_tram_wirye"
MERGED_OUT = PROJECT / "data/processed/gtfs_wirye_tram"

AGENCY_ID = "WIRYE_TRAM"
ROUTE_ID = "TRAM_WIRYE_MAIN"
SERVICE_ID = "TRAM_DAILY"
ROUTE_TYPE_TAGO_URBAN_RAIL = "1"


def stop_id(station_no: str) -> str:
    return f"TRAM_{station_no}"


def hhmm_to_sec(text: str) -> int:
    h, m = map(int, text.split(":"))
    return h * 3600 + m * 60


def sec_to_gtfs(seconds: float) -> str:
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def origin_departures(service: dict, one_way_sec: float) -> list[int]:
    """기점 출발 시각(초).

    첨두 시간대는 정거장 기준입니다. 종점(복정역)까지 첨두 내내 첨두 배차가 오도록
    기점 첨두 구간을 [start - 편도시간, end) 로 잡고, 첨두 출발은 첫차부터의
    첨두 배차 격자(첫차 + n x 첨두 배차)에 놓습니다. 웹의 peak_operations.tram_departures 와
    같은 격자라서 DRT 역산 시간표가 노리는 트램이 GTFS 에도 있습니다.
    """
    first, last = hhmm_to_sec(service["first_train"]["value"]), hhmm_to_sec(service["last_train"]["value"])
    peak = float(service["headway_peak"]["value"]) * 60
    off = float(service["headway_off_peak"]["value"]) * 60

    def snap(t):  # 첨두 격자에서 t 이후 첫 시각
        return first + -(-(t - first) // peak) * peak

    windows = [(snap(hhmm_to_sec(p["start"]) - one_way_sec), hhmm_to_sec(p["end"])) for p in service["peak_periods"]]
    out, t = [], first
    while t <= last:
        out.append(int(round(t)))
        in_peak = any(a <= t < b for a, b in windows)
        nxt = t + (peak if in_peak else off)
        # 비첨두 간격으로 첨두 시작을 건너뛰지 않게 첨두 첫 출발에 맞춥니다.
        upcoming = [a for a, _ in windows if t < a < nxt]
        t = min(upcoming) if upcoming else nxt
    return out


def build_tram_feed() -> tuple[dict[str, pd.DataFrame], dict]:
    tt = json.loads(TIMETABLE.read_text(encoding="utf-8"))
    main, service = tt["main_line"], tt["service"]
    order = main["station_order"]
    segs = {(s["from"], s["to"]): float(s["minutes"]) for s in main["segments"]}
    missing = [f"{a}->{b}" for a, b in zip(order, order[1:]) if segs.get((a, b)) is None]
    if missing:
        raise ValueError(f"본선 구간 소요시간이 없습니다: {missing}")

    features = {f["properties"]["station_no"]: f for f in json.loads(STATIONS.read_text(encoding="utf-8"))["features"]}
    stops = pd.DataFrame([dict(
        stop_id=stop_id(no),
        stop_name=f"{features[no]['properties']['station_name']}(위례선)",
        stop_lat=f"{features[no]['geometry']['coordinates'][1]:.6f}",
        stop_lon=f"{features[no]['geometry']['coordinates'][0]:.6f}",
    ) for no in order])

    patterns = {0: order, 1: list(reversed(order))}
    one_way_sec = sum(segs[(a, b)] for a, b in zip(order, order[1:])) * 60
    departures = origin_departures(service, one_way_sec)
    trips, stop_times = [], []
    for direction, seq in patterns.items():
        offsets, acc = [0.0], 0.0
        for a, b in zip(seq, seq[1:]):
            acc += segs.get((a, b), segs.get((b, a))) * 60
            offsets.append(acc)
        for dep in departures:
            trip_id = f"TRAM_MAIN_{direction}_{sec_to_gtfs(dep).replace(':', '')}"
            trips.append(dict(route_id=ROUTE_ID, service_id=SERVICE_ID, trip_id=trip_id, shape_id="",
                              direction_id=str(direction),
                              trip_headsign=features[seq[-1]]["properties"]["station_name"]))
            for i, (no, off) in enumerate(zip(seq, offsets), start=1):
                t = sec_to_gtfs(dep + off)
                stop_times.append(dict(trip_id=trip_id, arrival_time=t, departure_time=t, stop_id=stop_id(no),
                                       stop_sequence=str(i), pickup_type="0", drop_off_type="0", timepoint="0"))

    feed = dict(
        agency=pd.DataFrame([dict(agency_id=AGENCY_ID, agency_name="위례선 트램(가상 시간표)",
                                  agency_url="https://www.seoul.go.kr/", agency_timezone="Asia/Seoul")]),
        stops=stops,
        routes=pd.DataFrame([dict(route_id=ROUTE_ID, agency_id=AGENCY_ID, route_short_name="위례선",
                                  route_long_name="마천역-복정역 (가상 시간표)",
                                  route_type=ROUTE_TYPE_TAGO_URBAN_RAIL)]),
        trips=pd.DataFrame(trips),
        stop_times=pd.DataFrame(stop_times),
        calendar=pd.DataFrame([dict(service_id=SERVICE_ID, monday="1", tuesday="1", wednesday="1", thursday="1",
                                    friday="1", saturday="1", sunday="1", start_date="20260101", end_date="20301231")]),
    )
    info = dict(
        stations=order, branch_excluded=tt.get("branch_line", {}).get("station_order"),
        trips_per_direction=len(departures), total_trips=len(trips),
        one_way_minutes=round(sum(segs[(a, b)] for a, b in zip(order, order[1:])), 3),
        first_departure=sec_to_gtfs(departures[0]), last_departure=sec_to_gtfs(departures[-1]),
        headway_peak_min=service["headway_peak"]["value"], headway_off_peak_min=service["headway_off_peak"]["value"],
        peak_periods=[f"{p['start']}-{p['end']}" for p in service["peak_periods"]],
        status="assumption", timetable_source=str(TIMETABLE.relative_to(PROJECT)),
    )
    return feed, info


def write_feed(feed: dict[str, pd.DataFrame], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, table in feed.items():
        table.to_csv(out / f"{name}.txt", index=False, encoding="utf-8")


def merge(base_dir: Path, tram: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    merged = {}
    names = {p.stem for p in base_dir.glob("*.txt")} | set(tram)
    key = dict(agency="agency_id", stops="stop_id", routes="route_id", trips="trip_id", calendar="service_id")
    for name in sorted(names):
        path = base_dir / f"{name}.txt"
        base = pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() else pd.DataFrame()
        add = tram.get(name)
        if add is None:
            merged[name] = base
            continue
        if name in key and not base.empty and set(base[key[name]]) & set(add[key[name]]):
            raise ValueError(f"{name}.txt 의 {key[name]} 가 겹칩니다")
        merged[name] = pd.concat([base, add], ignore_index=True).fillna("")
    return merged


def main() -> int:
    tram, info = build_tram_feed()
    write_feed(tram, TRAM_OUT)
    info["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (TRAM_OUT / "build_report.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    (TRAM_OUT / "SOURCE.md").write_text(
        "# 위례선 트램 GTFS (가상 시간표)\n\n"
        "개통 전이라 공식 GTFS 가 없어 팀 가정값으로 만든 시간표입니다. 실제 운행 시간표가 아닙니다.\n\n"
        f"- 구간 소요시간: `{info['timetable_source']}` 본선 구간값 (전체 14분, 101→107 약 8분은 서울시 보도 2026-02 근거)\n"
        f"- 첫차 {info['first_departure']} · 막차 {info['last_departure']} · 첨두 {info['headway_peak_min']}분 "
        f"({', '.join(info['peak_periods'])}) · 비첨두 {info['headway_off_peak_min']}분: 모두 assumption\n"
        "- 정거장 좌표: `data/processed/wirye_tram_official_stations.geojson` (unverified)\n"
        "- 지선 108→109→110 은 구간 소요시간이 없어 제외\n"
        "- route_type=1 은 TAGO 코드의 도시철도 (국제 GTFS 의 0=트램은 TAGO 에서 시내버스)\n\n"
        "생성: `scripts/build_tram_gtfs.py`\n", encoding="utf-8")
    print("트램 GTFS:", {k: len(v) for k, v in tram.items()}, "→", TRAM_OUT)
    print(f"  한 방향 {info['trips_per_direction']}편, 편도 {info['one_way_minutes']}분, "
          f"{info['first_departure']}~{info['last_departure']}")

    if not (WIRYE / "stop_times.txt").exists():
        print(f"{WIRYE} 가 없어 합본은 만들지 않았습니다. 먼저 scripts/clip_gtfs_wirye.py 를 실행하세요.")
        return 0
    merged = merge(WIRYE, tram)
    write_feed(merged, MERGED_OUT)
    for extra in ("SOURCE.md",):
        if (WIRYE / extra).exists():
            (MERGED_OUT / extra).write_text(
                (WIRYE / extra).read_text(encoding="utf-8") + "\n---\n\n" + (TRAM_OUT / extra).read_text(encoding="utf-8"),
                encoding="utf-8")
    print("합본 GTFS:", {k: len(v) for k, v in merged.items() if k != "shapes"}, "→", MERGED_OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
