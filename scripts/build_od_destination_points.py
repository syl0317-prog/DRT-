"""OD 흐름 지도용: 주요 목적지(행정동·시군구)의 중심 좌표를 행정동 경계에서 계산해 저장.

    .venv/Scripts/python.exe scripts/build_od_destination_points.py

입력: data/raw/od_capital_2024/HangJeongDong_ver20230101.geojson (git 제외), data/processed/od_wirye/top_destinations.csv
출력: data/processed/od_wirye/destination_points.csv (단위, 목적지, lat, lon) — 좌표만 담겨 있어 저장소에 올려도 됨.
좌표는 경계 다각형(시군구는 소속 행정동을 합친 것)의 대표점(representative point)입니다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from shapely.geometry import shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
GEO = ROOT / "data/raw/od_capital_2024/HangJeongDong_ver20230101.geojson"
TOP = ROOT / "data/processed/od_wirye/top_destinations.csv"
OUT = ROOT / "data/processed/od_wirye/destination_points.csv"


def main():
    feats = json.loads(GEO.read_text(encoding="utf-8"))["features"]
    dong = {f["properties"]["adm_nm"]: shape(f["geometry"]) for f in feats}
    sgg = {}
    for f in feats:
        p = f["properties"]
        sgg.setdefault(f"{p['sidonm']} {p['sggnm']}", []).append(shape(f["geometry"]))
    top = pd.read_csv(TOP, encoding="utf-8-sig")
    rows = []
    for r in top.itertuples():
        geom = dong.get(r.목적지) if r.단위 == "행정동" else (unary_union(sgg[r.목적지]) if r.목적지 in sgg else None)
        if geom is None:
            print(f"좌표 없음: {r.단위} {r.목적지}")
            continue
        pt = geom.representative_point()
        rows.append(dict(단위=r.단위, 목적지=r.목적지, lat=round(pt.y, 6), lon=round(pt.x, 6)))
    pd.DataFrame(rows).to_csv(OUT, index=False, encoding="utf-8-sig")
    print(f"{len(rows)}/{len(top)}곳 → {OUT}")


if __name__ == "__main__":
    main()
