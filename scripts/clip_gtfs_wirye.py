"""전국 GTFS(2024)에서 위례 대상지에 필요한 부분만 잘라 냅니다.

    .venv/Scripts/python.exe scripts/clip_gtfs_wirye.py
    .venv/Scripts/python.exe scripts/clip_gtfs_wirye.py --zip D:/data/GTFS_Korea_2024.zip --buffer-m 1000

데이터 출처: 국토교통부 TAGO 기반 전국 GTFS 통합본 2024
(CAMUS-LAB/GTFS-2024, https://huggingface.co/datasets/CAMUS-LAB/GTFS-2024).
결과물·보고서에 출처를 표기해야 합니다.

자르는 규칙 (mobility-simulation-book 의 clip_to_boundary 와 같은 원칙):
1. 대상지 = 위례선 트램 정거장 12곳의 볼록 껍질 ∪ 창곡동 경계, 바깥으로 buffer_m 확장.
2. 대상지 안 정류장을 한 번이라도 지나는 운행 → 그 운행의 노선 → 그 노선의 모든 운행.
   노선을 경계에서 끊지 않아 위례 밖(잠실, 복정역 등)으로 가는 이동이 남습니다.
3. stop_times.txt 는 압축을 풀지 않고 zip 안에서 청크로 두 번 읽습니다
   (1차: 대상 정류장을 지나는 trip_id 찾기, 2차: 남길 trip_id 의 행만 모으기).

route_type 은 국제 GTFS 코드가 아니라 TAGO 코드로 해석합니다(0 = 시내·농어촌·마을버스).
결과를 해석하기 전에 clip_report.json 의 route_type 표본 노선명을 확인합니다.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pyproj import Transformer
from shapely.geometry import MultiPoint, Point, shape
from shapely.ops import transform, unary_union
from shapely.prepared import prep

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_ZIP = Path(os.environ.get("GTFS_KOREA_ZIP", r"C:\Users\User\gtfs_cache\GTFS_Korea_2024.zip"))
DEFAULT_OUT = PROJECT / "data" / "processed" / "gtfs_wirye"
TRAM_STATIONS = PROJECT / "data" / "processed" / "wirye_tram_official_stations.geojson"
CHANGGOK = PROJECT / "data" / "processed" / "wirye_changgok_boundary.geojson"
SOURCE = {
    "name": "전국 GTFS 통합본 2024 (GTFS_Korea_2024.zip)",
    "provider": "국토교통부 TAGO 기반, CAMUS-LAB 배포",
    "url": "https://huggingface.co/datasets/CAMUS-LAB/GTFS-2024/resolve/main/GTFS_Korea_2024.zip",
    "license": "출처 표기 필요 — 국토교통부 TAGO 기반",
}
# 교재(mobility-simulation-book smartmob/data/gtfs.py) 기준 TAGO 코드표. 국제 명세(3=버스)와 다릅니다.
TAGO_ROUTE_TYPE = {
    "0": "시내·농어촌·마을버스", "1": "도시철도", "2": "해운", "3": "시외버스", "4": "일반철도",
    "5": "공항리무진", "6": "고속철도", "7": "항공", "8": "GTX",
}
SMALL_TABLES = ("agency", "stops", "routes", "trips", "calendar", "calendar_dates")
CHUNK = 1_000_000

to_5179 = Transformer.from_crs(4326, 5179, always_xy=True).transform
to_4326 = Transformer.from_crs(5179, 4326, always_xy=True).transform


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def study_area(buffer_m: float):
    stations = json.loads(TRAM_STATIONS.read_text(encoding="utf-8"))["features"]
    pts = MultiPoint([tuple(f["geometry"]["coordinates"]) for f in stations])
    parts = [transform(to_5179, pts.convex_hull)]
    if CHANGGOK.exists():
        geo = json.loads(CHANGGOK.read_text(encoding="utf-8"))
        feats = geo.get("features", [geo])
        parts += [transform(to_5179, shape(f["geometry"] if "geometry" in f else f)) for f in feats]
    area_5179 = unary_union(parts).buffer(buffer_m)
    return area_5179, transform(to_4326, area_5179)


def members(zf: zipfile.ZipFile) -> dict[str, str]:
    return {Path(n).name[:-4]: n for n in zf.namelist() if n.endswith(".txt")}


def read_table(zf, name, member):
    with zf.open(member) as raw:
        return pd.read_csv(io.TextIOWrapper(raw, encoding="utf-8-sig"), dtype=str, keep_default_na=False)


def stop_times_chunks(zf, member):
    with zf.open(member) as raw:
        yield from pd.read_csv(io.TextIOWrapper(raw, encoding="utf-8-sig"), dtype=str,
                               keep_default_na=False, chunksize=CHUNK)


def route_type_summary(routes: pd.DataFrame, samples: int = 5) -> dict:
    out = {}
    for code, group in routes.groupby("route_type"):
        names = group.get("route_short_name", group.get("route_long_name", pd.Series(dtype=str)))
        out[code] = dict(label=TAGO_ROUTE_TYPE.get(code, f"기타({code})"), routes=int(len(group)),
                         sample_names=[n for n in names.head(samples).tolist() if n])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", type=Path, default=DEFAULT_ZIP)
    ap.add_argument("--buffer-m", type=float, default=1000.0)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if not args.zip.exists():
        print(f"{args.zip} 가 없습니다. 다운로드: {SOURCE['url']}")
        return 1

    area_5179, area_4326 = study_area(args.buffer_m)
    print(f"대상지 면적 {area_5179.area / 1e6:.1f} km² (버퍼 {args.buffer_m:.0f} m)")

    with zipfile.ZipFile(args.zip) as zf:
        m = members(zf)
        missing = {"stops", "routes", "trips", "stop_times"} - set(m)
        if missing:
            print("필수 표가 없습니다:", sorted(missing))
            return 1
        feed = {name: read_table(zf, name, m[name]) for name in SMALL_TABLES if name in m}
        before = {k: len(v) for k, v in feed.items()}
        print("읽은 표:", {k: f"{v:,}" for k, v in before.items()})

        stops = feed["stops"]
        lat, lon = pd.to_numeric(stops["stop_lat"], errors="coerce"), pd.to_numeric(stops["stop_lon"], errors="coerce")
        minx, miny, maxx, maxy = area_4326.bounds
        box = stops[(lon >= minx) & (lon <= maxx) & (lat >= miny) & (lat <= maxy)]
        inside = prep(area_4326)
        seed_stops = {sid for sid, x, y in zip(box["stop_id"], pd.to_numeric(box["stop_lon"]), pd.to_numeric(box["stop_lat"]))
                      if inside.contains(Point(x, y))}
        print(f"대상지 안 정류장 {len(seed_stops):,}개")

        seed_trips, st_rows_total = set(), 0
        for chunk in stop_times_chunks(zf, m["stop_times"]):
            st_rows_total += len(chunk)
            seed_trips.update(chunk.loc[chunk["stop_id"].isin(seed_stops), "trip_id"].unique())
        print(f"stop_times 전체 {st_rows_total:,}행 · 대상 정류장 경유 운행 {len(seed_trips):,}개")

        trips = feed["trips"]
        keep_routes = set(trips.loc[trips["trip_id"].isin(seed_trips), "route_id"])
        keep_trips_df = trips[trips["route_id"].isin(keep_routes)]
        keep_trips = set(keep_trips_df["trip_id"])

        parts = [c[c["trip_id"].isin(keep_trips)] for c in stop_times_chunks(zf, m["stop_times"])]
        stop_times = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

        shapes = None
        if "shapes" in m and "shape_id" in keep_trips_df:
            keep_shapes = set(keep_trips_df["shape_id"]) - {""}
            parts = [c[c["shape_id"].isin(keep_shapes)] for c in stop_times_chunks(zf, m["shapes"])]
            shapes = pd.concat(parts, ignore_index=True) if parts else None

    routes = feed["routes"][feed["routes"]["route_id"].isin(keep_routes)]
    used_stops = set(stop_times["stop_id"])
    out = {
        "routes": routes,
        "trips": keep_trips_df,
        "stop_times": stop_times,
        "stops": stops[stops["stop_id"].isin(used_stops)],
    }
    if shapes is not None:
        out["shapes"] = shapes
    services = set(keep_trips_df["service_id"])
    for name in ("calendar", "calendar_dates"):
        if name in feed:
            out[name] = feed[name][feed[name]["service_id"].isin(services)]
    if "agency" in feed:
        agencies = set(routes["agency_id"]) if "agency_id" in routes else None
        out["agency"] = feed["agency"] if agencies is None else feed["agency"][feed["agency"]["agency_id"].isin(agencies)]

    args.out.mkdir(parents=True, exist_ok=True)
    for name, table in out.items():
        table.to_csv(args.out / f"{name}.txt", index=False, encoding="utf-8")
    (args.out / "study_area.geojson").write_text(json.dumps(
        {"type": "Feature", "properties": {"buffer_m": args.buffer_m},
         "geometry": json.loads(json.dumps(area_4326.__geo_interface__))}, ensure_ascii=False), encoding="utf-8")

    report = dict(
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source=dict(SOURCE, sha256=sha256(args.zip), bytes=args.zip.stat().st_size),
        rule="트램 정거장 볼록 껍질 ∪ 창곡동 경계 + 버퍼 안 정류장을 지나는 노선의 모든 운행",
        buffer_m=args.buffer_m,
        area_km2=round(area_5179.area / 1e6, 2),
        seed_stops=len(seed_stops),
        counts_before=dict(before, stop_times=st_rows_total),
        counts_after={k: len(v) for k, v in out.items()},
        route_type_national=route_type_summary(feed["routes"]),
        route_type_clipped=route_type_summary(routes, samples=30),
        route_type_note="TAGO 코드로 해석 (0=시내·농어촌·마을버스). 국제 GTFS 코드(3=버스)와 다름.",
    )
    (args.out / "clip_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out / "SOURCE.md").write_text(
        "# 출처\n\n"
        f"- 데이터: {SOURCE['name']}\n- 제공: {SOURCE['provider']}\n- 주소: {SOURCE['url']}\n"
        f"- 라이선스: {SOURCE['license']}\n- SHA-256: {report['source']['sha256']}\n\n"
        "보고서·발표 자료에 다음과 같이 표기합니다.\n\n"
        "> 자료: 국토교통부 TAGO 기반 전국 GTFS 통합본(2024), CAMUS-LAB 배포.\n\n"
        "생성 스크립트: `scripts/clip_gtfs_wirye.py` · 생성 결과 요약: `clip_report.json`\n",
        encoding="utf-8")

    print("\n자르기 전 → 후")
    for k in ("stops", "routes", "trips"):
        print(f"  {k:12s} {before[k]:>10,} → {len(out[k]):>8,}")
    print(f"  {'stop_times':12s} {st_rows_total:>10,} → {len(stop_times):>8,}")
    print("\nroute_type (TAGO 코드) — 잘라낸 결과")
    for code, info in report["route_type_clipped"].items():
        print(f"  {code} {info['label']:12s} {info['routes']:>4}개  예: {', '.join(info['sample_names'][:8])}")
    print(f"\n저장: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
