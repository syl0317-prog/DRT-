"""R01~R04 DRT 노선 형상(실제 도로)과 정류장 순서를 시뮬레이션용 스냅샷으로 저장.

    .venv/Scripts/python.exe scripts/export_drt_geometry.py

캡스톤 웹(sewook31)의 노선 계획(OSRM 도로 경로, git 제외 설정 포함)을 읽어
data/processed/drt_routes_geometry.json 으로 저장합니다. 팀원은 이 파일만 있으면 됩니다.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sewook31"))
from modules.independent_routes import RouteStore, read_original_stops  # noqa: E402
from modules.sequential_routes import route_plans  # noqa: E402

OUT = ROOT / "data" / "processed" / "drt_routes_geometry.json"


def dist_m(a, b):
    dy = (b[0] - a[0]) * 111_320
    dx = (b[1] - a[1]) * 111_320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def main():
    routes = {}
    for p in route_plans(read_original_stops(), RouteStore().snapshot()):
        path = [pt for seg in p["paths"] for pt in seg]
        cum = [0.0]
        for a, b in zip(path, path[1:]):
            cum.append(cum[-1] + dist_m(a, b))
        road = (p.get("evidence") or [{}])[0]
        waypoints = road.get("snapped_waypoints", [])
        stops = []
        for index, s in enumerate(p["stops"]):
            ll = (float(s["latitude"]), float(s["longitude"]))
            if waypoints:
                point = waypoints[index]
                i = path.index([point["latitude"], point["longitude"]])
            else:
                i = min(range(len(path)), key=lambda k: dist_m(ll, path[k]))
            stops.append(dict(stop_id=s["stop_id"], lat=ll[0], lon=ll[1], path_m=round(cum[i], 1)))
        route = dict(path=[[round(a, 6), round(b, 6)] for a, b in path],
                     path_m=[round(c, 1) for c in cum], stops=stops)
        if waypoints:
            route.update(distance_km=road["distance_km"], duration_min=road["duration_min"],
                         snapped_waypoints=waypoints)
        routes[p["route_id"]] = route
        print(f"{p['route_id']}: 정류장 {len(stops)}곳, 도로 {cum[-1]:.0f} m")
    OUT.write_text(json.dumps(dict(source="sewook31 운영 노선 계획 (OSRM 도로 경로)", routes=routes),
                              ensure_ascii=False), encoding="utf-8")
    print(f"→ {OUT}")


if __name__ == "__main__":
    main()
