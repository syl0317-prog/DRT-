"""DRT 노선(R01~R04)을 실제 도로 링크에 붙여 시간대별 차내시간과 혼잡계수를 계산합니다.

    .venv/Scripts/python.exe scripts/build_route_road_speeds.py
    .venv/Scripts/python.exe scripts/build_route_road_speeds.py --graph-dir D:/data/road_eta

입력
- 도로망+속도: CAMUS-LAB/data-road_network_eta 의 legacy_osmnx/{gyeonggi,seoul}_road_graph_{edges,nodes}.parquet
  (OpenStreetMap 도로 + KTDB 2024 링크별 시간대 통행속도 p50, CC BY-NC 4.0). 기본 위치 C:/Users/User/gtfs_cache/road_eta
  내려받기: https://huggingface.co/datasets/CAMUS-LAB/data-road_network_eta/tree/main/legacy_osmnx
- VIEW-T 백분위 속도: data/raw/viewt_percentile_speed_202512.csv (팀원 수집, 성남 위례동). 엣지의 ktdb_link_id_11 과 같은 ID 체계
- DRT 노선 선형: 캡스톤 운영 노선 OSRM 도로 모형(sewook31 route_plans)

방법
1. 두 도로 그래프를 위례 범위로 잘라 합치고, 엣지를 직선 선분으로 만듭니다(원본이 단순화되지 않아 길이≈직선거리).
2. 노선 선형을 10m 간격으로 나누고 각 조각을 방향이 맞는(60° 이내) 가장 가까운 엣지(20m 이내)에 붙입니다.
3. 보통 날 차내시간 = Σ 조각길이 / 그 엣지의 KTDB p50 속도 (시각에 맞는 슬롯: 출근·낮·퇴근·비첨두).
   혼잡계수 k_보통날 = 보통 날 차내시간 / OSRM 모형 차내시간.
4. 느린 날: VIEW-T 가 붙은 노선 구간에서 '하위 15% 속도 시간 / 중앙값 속도 시간' 비율을 구해 보통 날에 곱합니다.
   노선 구간 커버리지가 20% 미만이면 위례동 시군도 전체 비율(지역 대표값)을 쓰고 그렇게 표시합니다.
5. VIEW-T 는 07·08·17·18시만 있어 다른 시각은 느린 날 = 보통 날로 두고 '자료 없음'으로 표시합니다.

출력: data/processed/route_speed/ (route_factors.csv, route_coverage.csv, summary.json, SOURCE.md)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely import STRtree
from shapely.geometry import LineString, Point

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_GRAPH = Path(r"C:\Users\User\gtfs_cache\road_eta")
VIEWT = PROJECT / "data/raw/viewt_percentile_speed_202512.csv"
OUT = PROJECT / "data/processed/route_speed"
BBOX = (37.445, 127.112, 37.507, 127.182)    # 위례 대상지 + 여유
STEP_M, SNAP_M, MAX_ANGLE = 10.0, 20.0, 60.0
MIN_VIEWT_SHARE = 0.20
HOURS = range(6, 24)
to_xy = Transformer.from_crs(4326, 5179, always_xy=True).transform


def slot_of(hour: int) -> str:
    if 7 <= hour <= 9:
        return "am_peak"
    if 10 <= hour <= 16:
        return "midday"
    if 17 <= hour <= 19:
        return "pm_peak"
    return "offpeak"


SLOT_LABEL = {"am_peak": "출근 첨두", "midday": "낮", "pm_peak": "퇴근 첨두", "offpeak": "비첨두"}


def load_edges(graph_dir: Path) -> pd.DataFrame:
    parts = []
    for region in ("gyeonggi", "seoul"):
        e = pd.read_parquet(graph_dir / f"{region}_road_graph_edges.parquet")
        n = pd.read_parquet(graph_dir / f"{region}_road_graph_nodes.parquet").set_index("node_id")[["lat", "lon"]]
        e = e.join(n, on="source").join(n.add_prefix("t_"), on="target")
        s, w, nn, ee = BBOX
        e = e[e["lat"].between(s, nn) & e["lon"].between(w, ee) & e["t_lat"].between(s, nn) & e["t_lon"].between(w, ee)]
        parts.append(e.assign(region=region))
    e = pd.concat(parts, ignore_index=True)
    e["viewt_id"] = e["ktdb_link_id_11"].round().astype("Int64")
    x0, y0 = to_xy(e["lon"].to_numpy(), e["lat"].to_numpy())
    x1, y1 = to_xy(e["t_lon"].to_numpy(), e["t_lat"].to_numpy())
    e["x0"], e["y0"], e["x1"], e["y1"] = x0, y0, x1, y1
    e["bearing"] = np.degrees(np.arctan2(x1 - x0, y1 - y0)) % 360
    return e.reset_index(drop=True)


def load_viewt() -> pd.DataFrame:
    v = pd.read_csv(VIEWT, encoding="utf-8-sig")
    v = v[v["평일 / 주말"] == "평일"].rename(columns={"level6 LINK ID": "viewt_id", "주요시간대": "hour",
                                                    "15% 주행속도 (km/h)": "v15", "50% 주행속도 (km/h)": "v50",
                                                    "85% 주행속도 (km/h)": "v85"})
    return v[["viewt_id", "hour", "도로등급", "v15", "v50", "v85"]]


def route_lines() -> list[dict]:
    sys.path.insert(0, str(PROJECT / "sewook31"))
    from modules.independent_routes import RouteStore, read_original_stops
    from modules.sequential_routes import route_plans
    out = []
    for p in route_plans(read_original_stops(), RouteStore().snapshot()):
        paths = p.get("paths") or []
        if not paths or not p.get("duration_min"):
            continue
        coords = [c for path in paths for c in path]          # [lat, lon]
        xs, ys = to_xy([c[1] for c in coords], [c[0] for c in coords])
        out.append(dict(route_id=p["route_id"], line=LineString(list(zip(xs, ys))),
                        model_min=float(p["duration_min"]), model_km=float(p.get("distance_km") or 0)))
    return out


def snap_route(line: LineString, edges: pd.DataFrame, tree: STRtree, geoms) -> pd.DataFrame:
    n = max(int(line.length // STEP_M), 1)
    rows = []
    for i in range(n):
        a, b = line.interpolate(i * STEP_M), line.interpolate(min((i + 1) * STEP_M, line.length))
        seg_len = a.distance(b)
        if seg_len <= 0:
            continue
        mid = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
        brg = math.degrees(math.atan2(b.x - a.x, b.y - a.y)) % 360
        cand = tree.query(mid.buffer(SNAP_M))
        best, best_d = None, SNAP_M + 1
        for k in cand:
            diff = abs((edges.at[k, "bearing"] - brg + 180) % 360 - 180)
            if diff > MAX_ANGLE:
                continue
            d = geoms[k].distance(mid)
            if d < best_d:
                best, best_d = k, d
        rows.append(dict(seg_m=seg_len, edge=best))
    return pd.DataFrame(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--graph-dir", type=Path, default=DEFAULT_GRAPH)
    args = ap.parse_args()
    for f in ("gyeonggi_road_graph_edges.parquet", "seoul_road_graph_edges.parquet"):
        if not (args.graph_dir / f).exists():
            print(f"{args.graph_dir / f} 가 없습니다. 내려받기: "
                  "https://huggingface.co/datasets/CAMUS-LAB/data-road_network_eta/tree/main/legacy_osmnx")
            return 1

    edges = load_edges(args.graph_dir)
    geoms = [LineString([(r.x0, r.y0), (r.x1, r.y1)]) for r in edges.itertuples()]
    tree = STRtree(geoms)
    viewt = load_viewt()
    area_ratio = (viewt[viewt["도로등급"] == "시군도"].groupby("hour")[["v50", "v15"]].median()
                  .pipe(lambda d: d["v50"] / d["v15"]))          # 시간 비율 = v50/v15
    print(f"위례 범위 도로 엣지 {len(edges):,}개 (KTDB 관측 매칭 {edges['ktdb_matched'].mean():.0%}), "
          f"VIEW-T 링크와 연결된 엣지 {edges['viewt_id'].isin(set(viewt['viewt_id'])).sum()}개")

    factor_rows, cover_rows = [], []
    for rt in route_lines():
        s = snap_route(rt["line"], edges, tree, geoms)
        total_m = s["seg_m"].sum()
        snapped = s.dropna(subset=["edge"]).copy()
        snapped["edge"] = snapped["edge"].astype(int)
        e = edges.loc[snapped["edge"]].reset_index(drop=True)
        snapped = pd.concat([snapped.reset_index(drop=True), e], axis=1)
        share_snap = snapped["seg_m"].sum() / total_m
        share_ktdb = snapped.loc[snapped["ktdb_matched"] == True, "seg_m"].sum() / total_m  # noqa: E712
        model_sec = rt["model_min"] * 60
        cover = dict(route_id=rt["route_id"], 노선길이_m=round(total_m), 도로매칭_비율=round(share_snap, 3),
                     KTDB관측_비율=round(share_ktdb, 3), 모형소요_분=round(rt["model_min"], 2),
                     모형속도_kmh=round(total_m / model_sec * 3.6, 1),
                     도로명=", ".join(pd.Series(snapped["name"]).dropna().astype(str).value_counts().head(4).index))
        for hour in HOURS:
            slot = slot_of(hour)
            col = f"weekday_{slot}_p50"
            sp = snapped[col].clip(lower=5.0)
            # 붙지 않은 조각은 붙은 조각의 길이가중 평균 속도로 채웁니다
            mean_sp = snapped["seg_m"].sum() / (snapped["seg_m"] / sp).sum()
            typ_sec = (snapped["seg_m"] / sp).sum() + (total_m - snapped["seg_m"].sum()) / mean_sp
            typ_sec *= 3.6
            k_typ = typ_sec / model_sec
            vt = snapped.merge(viewt[viewt["hour"] == hour], on="viewt_id", how="inner")
            vt_share = vt["seg_m"].sum() / total_m if len(vt) else 0.0
            if vt_share >= MIN_VIEWT_SHARE:
                ratio = (vt["seg_m"] / vt["v15"].clip(lower=3)).sum() / (vt["seg_m"] / vt["v50"].clip(lower=3)).sum()
                basis = f"노선 VIEW-T 링크 {vt_share:.0%}"
            elif hour in area_ratio.index:
                ratio = float(area_ratio.loc[hour])
                basis = f"위례동 시군도 지역 대표값 (노선 VIEW-T {vt_share:.0%})"
            else:
                ratio, basis = 1.0, "느린 날 자료 없음 (VIEW-T 시간대 밖)"
            factor_rows.append(dict(
                route_id=rt["route_id"], 시각=hour, 시간대=SLOT_LABEL[slot], 모형소요_분=round(rt["model_min"], 2),
                보통날소요_분=round(typ_sec / 60, 2), 느린날소요_분=round(typ_sec * ratio / 60, 2),
                k_보통날=round(k_typ, 2), k_느린날=round(k_typ * ratio, 2), 느린날비율=round(ratio, 2),
                추가여유_85퍼센트_분=round(typ_sec * (ratio - 1) / 60, 2), 노선평균속도_kmh=round(total_m / typ_sec * 3.6, 1),
                느린날근거=basis))
        cover_rows.append(cover)

    factors, coverage = pd.DataFrame(factor_rows), pd.DataFrame(cover_rows)
    OUT.mkdir(parents=True, exist_ok=True)
    factors.to_csv(OUT / "route_factors.csv", index=False, encoding="utf-8-sig")
    coverage.to_csv(OUT / "route_coverage.csv", index=False, encoding="utf-8-sig")
    peak = factors[factors["시각"].isin([7, 8, 17, 18])]
    summary = dict(
        source=dict(road="CAMUS-LAB/data-road_network_eta legacy_osmnx gyeonggi·seoul (OSM + KTDB 2024 p50, CC BY-NC 4.0)",
                    viewt="VIEW-T(KTDB) 백분위 주행속도 2025-12 평일 (팀원 수집, 성남 위례동)"),
        method="노선 10m 조각 → 방향 맞는 최근접 엣지(20m·60°) → 시각 슬롯 p50 로 차내시간, VIEW-T 로 느린 날 비율",
        coverage=coverage.to_dict("records"),
        peak=peak.groupby("route_id").agg(k_보통날_최대=("k_보통날", "max"), k_느린날_최대=("k_느린날", "max"),
                                          추가여유_최대=("추가여유_85퍼센트_분", "max")).round(2).reset_index().to_dict("records"),
    )
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "SOURCE.md").write_text(
        "# 출처\n\n- 도로망·통행속도: CAMUS Lab, \"Korea Road Network ETA dataset\", HuggingFace 2026 "
        "(https://huggingface.co/datasets/CAMUS-LAB/data-road_network_eta), OSM(ODbL) + KTDB 2024, CC BY-NC 4.0\n"
        "- VIEW-T(KTDB) 백분위 주행속도 2025-12 평일 (data/raw/viewt_percentile_speed_202512.csv)\n"
        "- DRT 노선: 캡스톤 운영 노선 OSRM 도로 모형\n- 생성: `scripts/build_route_road_speeds.py`\n", encoding="utf-8")

    print(coverage.to_string(index=False))
    print()
    print(peak[["route_id", "시각", "모형소요_분", "보통날소요_분", "느린날소요_분", "k_보통날", "k_느린날", "추가여유_85퍼센트_분", "느린날근거"]]
          .to_string(index=False))
    print("\n저장:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
