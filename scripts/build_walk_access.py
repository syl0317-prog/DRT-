"""OpenStreetMap 보행 네트워크로 위례 격자·단지에서 트램역·버스·DRT 정류장까지 보행거리를 계산합니다.

    .venv/Scripts/python.exe scripts/build_walk_access.py            # OSM 캐시가 없으면 Overpass 에서 받음
    .venv/Scripts/python.exe scripts/build_walk_access.py --refresh  # OSM 다시 받기

지금까지 쓰던 '직선거리 × 1.3' 가정을 실제 보행 경로 거리로 바꾸고, 그 가정이 맞는지도 확인합니다.

입력
- data/processed/gtfs_wirye/study_area.geojson   : 대상지 (clip_gtfs_wirye.py 결과)
- data/processed/wirye_grid_population_all.csv   : 위례 3개 행정동 100m 격자 인구 (출발점)
- data/processed/apartment_master.csv            : 좌표가 있는 단지 (출발점)
- data/processed/wirye_tram_official_stations.geojson, sewook31/data/drt_stops.csv,
  data/seeds/drt_routes.json, data/processed/gtfs_wirye/stops.txt·routes.txt·trips.txt·stop_times.txt : 목적지

출력
- data/raw/osm_walk_wirye.json                    : Overpass 원자료 캐시 (git 추적 안 함)
- data/processed/walk_access/grid_walk_access.csv : 격자별 트램·버스·DRT 보행거리와 시간
- data/processed/walk_access/apartment_walk_access.csv
- data/processed/walk_access/summary.json, SOURCE.md

규칙
- 보행 가능한 OSM 도로: motorway·trunk·공사중 도로 제외, foot=no 제외. 단지 안 도로(access=private)는 주민이 걸을 수 있으므로 포함.
- 출발·도착 점은 가장 가까운 네트워크 노드에 붙이고, 붙인 직선거리를 보행거리에 더합니다.
- 보행속도 1.2 m/s (4.3 km/h) 는 가정값입니다.
- 데이터 © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import requests

PROJECT = Path(__file__).resolve().parents[1]
AREA = PROJECT / "data/processed/gtfs_wirye/study_area.geojson"
GRID = PROJECT / "data/processed/wirye_grid_population_all.csv"  # 위례 3개 행정동 100m 격자 (build_wirye_grid_population_all.py)
APTS = PROJECT / "data/processed/apartment_master.csv"
TRAM = PROJECT / "data/processed/wirye_tram_official_stations.geojson"
DRT_CSV = PROJECT / "sewook31/data/drt_stops.csv"
DRT_SEED = PROJECT / "data/seeds/drt_routes.json"
GTFS = PROJECT / "data/processed/gtfs_wirye"
CACHE = PROJECT / "data/raw/osm_walk_wirye.json"
OUT = PROJECT / "data/processed/walk_access"
OVERPASS = ("https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter")
WALK_MPS = 1.2
DETOUR_ASSUMED = 1.3
EXCLUDE_HW = r"^(motorway|motorway_link|trunk|trunk_link|construction|proposed|raceway|bus_guideway)$"


def haversine(lat1, lon1, lat2, lon2):
    r = 6_371_000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def fetch_osm(bbox, refresh: bool) -> dict:
    if CACHE.exists() and not refresh:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    s, w, n, e = bbox
    query = f"""[out:json][timeout:180];
way["highway"]["highway"!~"{EXCLUDE_HW}"]["foot"!="no"]["area"!="yes"]({s},{w},{n},{e});
(._;>;);
out body;"""
    last = None
    for url in OVERPASS:
        print(f"Overpass 에서 보행 도로를 받는 중… ({url})")
        try:
            r = requests.post(url, data={"data": query}, timeout=300,
                              headers={"User-Agent": "wirye-drt-student-project/1.0"})
            r.raise_for_status()
            break
        except requests.RequestException as exc:
            print("  실패:", exc)
            last = exc
    else:
        raise RuntimeError(f"모든 Overpass 서버에서 실패했습니다: {last}")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(r.text, encoding="utf-8")
    return r.json()


def build_graph(osm: dict) -> tuple[nx.Graph, pd.DataFrame]:
    nodes = {el["id"]: (el["lat"], el["lon"]) for el in osm["elements"] if el["type"] == "node"}
    g = nx.Graph()
    ways = 0
    for el in osm["elements"]:
        if el["type"] != "way":
            continue
        ways += 1
        ids = [i for i in el["nodes"] if i in nodes]
        for a, b in zip(ids, ids[1:]):
            (la, oa), (lb, ob) = nodes[a], nodes[b]
            g.add_edge(a, b, length=float(haversine(la, oa, lb, ob)))
    giant = max(nx.connected_components(g), key=len)
    g = g.subgraph(giant).copy()
    nd = pd.DataFrame([(n, *nodes[n]) for n in g.nodes], columns=["node", "lat", "lon"])
    print(f"OSM 도로 {ways:,}개 → 보행 그래프 노드 {g.number_of_nodes():,} · 링크 {g.number_of_edges():,} (최대 연결망)")
    return g, nd


def snap(nd: pd.DataFrame, lat, lon):
    """각 점에 가장 가까운 노드와 그 직선거리 (위례 규모라 전수 비교)."""
    la, lo = nd["lat"].to_numpy(), nd["lon"].to_numpy()
    idx, dist = [], []
    for y, x in zip(lat, lon):
        d = haversine(y, x, la, lo)
        k = int(np.argmin(d))
        idx.append(nd["node"].iat[k]); dist.append(float(d[k]))
    return idx, dist


def nearest_by_network(g, nd, targets: pd.DataFrame, label: str):
    """모든 노드에서 가장 가까운 목적지까지의 네트워크 거리와 그 목적지 이름."""
    t_node, t_snap = snap(nd, targets["lat"], targets["lon"])
    targets = targets.assign(node=t_node, snap_m=t_snap)
    # 목적지를 가상 출발점 하나로 묶어 다중출발 다익스트라
    src = f"__{label}__"
    h = g.copy()
    for r in targets.itertuples():
        h.add_edge(src, (src, r.name), length=0.0)
        h.add_edge((src, r.name), r.node, length=r.snap_m)
    dist, paths = nx.single_source_dijkstra(h, src, weight="length")
    # 경로의 두 번째 원소가 (가상 출발점, 목적지 이름) 이라 그 이름이 가장 가까운 목적지입니다.
    owner = {n: p[1][1] for n, p in paths.items() if len(p) > 1 and isinstance(p[1], tuple)}
    return dist, owner, targets


def load_targets():
    tram = pd.DataFrame([dict(name=f["properties"]["station_name"], lat=f["geometry"]["coordinates"][1],
                              lon=f["geometry"]["coordinates"][0]) for f in
                         json.loads(TRAM.read_text(encoding="utf-8"))["features"]])
    drt = pd.read_csv(DRT_CSV, encoding="utf-8-sig")
    drt = drt[drt["stop_type"] == "drt"].rename(columns={"stop_id": "name", "latitude": "lat", "longitude": "lon"})[["name", "lat", "lon"]]
    seed = [dict(name=s["stop_id"], lat=s["latitude"], lon=s["longitude"])
            for s in json.loads(DRT_SEED.read_text(encoding="utf-8"))["stops"]]
    drt = pd.concat([drt, pd.DataFrame(seed)], ignore_index=True)

    routes = pd.read_csv(GTFS / "routes.txt", dtype=str)
    bus_routes = set(routes.loc[routes["route_type"] == "0", "route_id"])  # TAGO 0 = 시내·마을버스
    trips = pd.read_csv(GTFS / "trips.txt", dtype=str, usecols=["route_id", "trip_id"])
    bus_trips = set(trips.loc[trips["route_id"].isin(bus_routes), "trip_id"])
    st = pd.read_csv(GTFS / "stop_times.txt", dtype=str, usecols=["trip_id", "stop_id"])
    bus_stop_ids = set(st.loc[st["trip_id"].isin(bus_trips), "stop_id"])
    stops = pd.read_csv(GTFS / "stops.txt", dtype=str)
    bus = stops[stops["stop_id"].isin(bus_stop_ids)].rename(columns={"stop_name": "name", "stop_lat": "lat", "stop_lon": "lon"})
    bus = bus.assign(lat=bus["lat"].astype(float), lon=bus["lon"].astype(float))
    return tram, drt, bus[["name", "lat", "lon"]]


def origins():
    grid = pd.read_csv(GRID, encoding="utf-8-sig").rename(columns={"중심_위도": "lat", "중심_경도": "lon"})
    apts = pd.read_csv(APTS, encoding="utf-8-sig", dtype=str)
    apts = apts[~apts["위도"].isin(["missing", ""]) & apts["위도"].notna()].copy()
    apts = apts.assign(lat=apts["위도"].astype(float), lon=apts["경도"].astype(float))
    return grid, apts


def measure(df, g, nd, layers):
    o_node, o_snap = snap(nd, df["lat"], df["lon"])
    out = df.copy()
    for label, (dist, owner, targets) in layers.items():
        walk = [dist.get(n, math.inf) + s for n, s in zip(o_node, o_snap)]
        out[f"{label}_가장가까운"] = [owner.get(n, "미연결") for n in o_node]
        out[f"{label}_보행m"] = np.round(walk, 1)
        out[f"{label}_보행분"] = np.round(np.array(walk) / WALK_MPS / 60, 1)
        # 이름이 같은 버스 정류장(양방향)은 가까운 쪽을 고를 수 없으니 출발점에서 가장 가까운 같은 이름 정류장으로 직선거리를 잽니다.
        straight = []
        for y, x, name in zip(out["lat"], out["lon"], out[f"{label}_가장가까운"]):
            cand = targets[targets["name"] == name]
            straight.append(float(haversine(y, x, cand["lat"], cand["lon"]).min()) if len(cand) else np.nan)
        out[f"{label}_직선m"] = np.round(straight, 1)
        out[f"{label}_우회계수"] = np.round(out[f"{label}_보행m"] / out[f"{label}_직선m"].replace(0, np.nan), 2)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    area = json.loads(AREA.read_text(encoding="utf-8"))["geometry"]
    xs = [p[0] for ring in (area["coordinates"] if area["type"] == "Polygon" else [r for poly in area["coordinates"] for r in poly]) for p in ring]
    ys = [p[1] for ring in (area["coordinates"] if area["type"] == "Polygon" else [r for poly in area["coordinates"] for r in poly]) for p in ring]
    bbox = (min(ys), min(xs), max(ys), max(xs))

    g, nd = build_graph(fetch_osm(bbox, args.refresh))
    tram, drt, bus = load_targets()
    print(f"목적지: 트램역 {len(tram)}곳, DRT 정류장 {len(drt)}곳, 버스 정류장 {len(bus)}곳")
    layers = {k: nearest_by_network(g, nd, t, k) for k, t in (("트램역", tram), ("DRT정류장", drt), ("버스정류장", bus))}

    grid, apts = origins()
    grid_out = measure(grid, g, nd, layers)
    apt_out = measure(apts[["단지코드", "단지명", "세대수", "lat", "lon"]], g, nd, layers)

    OUT.mkdir(parents=True, exist_ok=True)
    grid_out.to_csv(OUT / "grid_walk_access.csv", index=False, encoding="utf-8-sig")
    apt_out.to_csv(OUT / "apartment_walk_access.csv", index=False, encoding="utf-8-sig")

    pop = grid_out["인구"]
    def pop_share(col, limit_m):
        return round(float(pop[grid_out[col] > limit_m].sum() / pop.sum()), 4)
    det = grid_out.loc[pop > 0, "트램역_우회계수"].replace([np.inf, -np.inf], np.nan).dropna()
    summary = dict(
        walk_speed_mps=WALK_MPS, walk_speed_status="assumption",
        graph=dict(nodes=g.number_of_nodes(), edges=g.number_of_edges()),
        grid_cells=int(len(grid_out)), apartments_with_coords=int(len(apt_out)),
        tram_detour_factor=dict(median=round(float(det.median()), 2), p25=round(float(det.quantile(.25)), 2),
                                p75=round(float(det.quantile(.75)), 2), assumed=DETOUR_ASSUMED),
        population_share_tram_walk_over=dict(m700=pop_share("트램역_보행m", 700), m1000=pop_share("트램역_보행m", 1000),
                                             m1500=pop_share("트램역_보행m", 1500)),
        population_share_bus_walk_over_300m=pop_share("버스정류장_보행m", 300),
        median_walk_min_populated=dict(tram=float(grid_out.loc[pop > 0, "트램역_보행분"].median()), bus=float(grid_out.loc[pop > 0, "버스정류장_보행분"].median()),
                             drt=float(grid_out.loc[pop > 0, "DRT정류장_보행분"].median())),
        by_dong={d: dict(population=int(grp["인구"].sum()),
                         tram_walk_over_700m=round(float(grp.loc[grp["트램역_보행m"] > 700, "인구"].sum() / max(grp["인구"].sum(), 1)), 4),
                         tram_walk_over_1000m=round(float(grp.loc[grp["트램역_보행m"] > 1000, "인구"].sum() / max(grp["인구"].sum(), 1)), 4),
                         median_tram_walk_min=float(grp.loc[grp["인구"] > 0, "트램역_보행분"].median()))
                 for d, grp in grid_out.groupby("행정동")} if "행정동" in grid_out else {},
        population_by_nearest_tram=grid_out.groupby("트램역_가장가까운")["인구"].sum().sort_values(ascending=False).astype(int).to_dict(),
        note="격자 인구 가중(100m 격자, 2024). 보행속도 1.2 m/s 가정. 단지 좌표는 19곳 중 좌표가 있는 곳만.",
    )
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "SOURCE.md").write_text(
        "# 출처\n\n- 보행 네트워크: © OpenStreetMap contributors (ODbL), Overpass API 로 받음\n"
        "- 격자 인구: data/processed/wirye_grid_population_all.csv (통계청 2024 100m 격자, 위례 3개 행정동)\n- 정류장: 위례 GTFS(국토교통부 TAGO 기반 2024), 트램 GIS, DRT 정류장(캡스톤)\n"
        "- 보행속도 1.2 m/s 는 가정값\n- 생성: `scripts/build_walk_access.py`\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("저장:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
