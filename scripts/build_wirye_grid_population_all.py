"""위례 3개 행정동(송파·하남·성남수정 위례동) 전체의 100m 격자 인구를 만듭니다.

    .venv/Scripts/python.exe scripts/build_wirye_grid_population_all.py

기존 data/processed/wirye_grid_population.csv 는 법정동 창곡동 경계만 잘라서 하남·송파 위례가 빠져 있습니다.
그 파일은 다른 스크립트가 쓰므로 그대로 두고, 위례 전체판을 따로 만듭니다.

입력 (data/raw, git 추적 안 함)
- _grid_border_grid_2025_grid_다사_grid_다사 (1)/grid_다사_100M.shp : 국토지리 100m 격자
- _census_reqdoc_1791098813447/2024년_인구_다사_100M.csv          : 2024 격자 총인구(to_in_001)
- od_capital_2024/HangJeongDong_ver20230101.geojson               : 행정동 경계 (extract_wirye_od.py 와 같은 파일)

출력
- data/processed/wirye_grid_population_all.csv : 격자ID, 인구, 중심 좌표, 행정동

규칙: 격자 중심점이 행정동 경계 안에 있는 격자만 (기존 process_wirye_population.py 와 같은 기준).
통계청 격자 통계는 소수 인구 격자를 비공개 처리할 수 있어, 인구가 없는 격자는 0 으로 둡니다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import shape

PROJECT = Path(__file__).resolve().parents[1]
RAW = PROJECT / "data/raw"
GRID = RAW / "_grid_border_grid_2025_grid_다사_grid_다사 (1)/grid_다사_100M.shp"
POP = RAW / "_census_reqdoc_1791098813447/2024년_인구_다사_100M.csv"
DONG = RAW / "od_capital_2024/HangJeongDong_ver20230101.geojson"
OUT = PROJECT / "data/processed/wirye_grid_population_all.csv"
WIRYE = {"1171064700": "송파구 위례동", "4145058500": "하남시 위례동", "4113162500": "성남시수정구 위례동"}


def main() -> int:
    for p in (GRID, POP, DONG):
        if not p.exists():
            print(f"{p} 가 없습니다.")
            return 1
    feats = [f for f in json.loads(DONG.read_text(encoding="utf-8"))["features"] if f["properties"]["adm_cd2"] in WIRYE]
    dongs = gpd.GeoDataFrame({"행정동": [WIRYE[f["properties"]["adm_cd2"]] for f in feats]},
                             geometry=[shape(f["geometry"]) for f in feats], crs=4326).to_crs(5179)
    if len(dongs) != 3:
        print("위례 행정동 3곳을 찾지 못했습니다:", list(dongs["행정동"]))
        return 1

    grid = gpd.read_file(GRID, bbox=tuple(dongs.total_bounds))
    grid = grid.set_crs(5179, allow_override=True) if grid.crs is None else grid.to_crs(5179)
    cent = gpd.GeoDataFrame(grid[["GRID_CD"]], geometry=grid.geometry.centroid, crs=5179)
    joined = gpd.sjoin(cent, dongs, predicate="within", how="inner").drop(columns="index_right")

    pop = pd.read_csv(POP, encoding="cp949", header=None, names=["year", "GRID_CD", "item_cd", "value"])
    pop = pop[pop["item_cd"] == "to_in_001"][["GRID_CD", "value"]].rename(columns={"value": "인구"})
    out = joined.merge(pop, on="GRID_CD", how="left")
    out["인구"] = pd.to_numeric(out["인구"], errors="coerce").fillna(0).astype(int)
    ll = out.to_crs(4326)
    out = pd.DataFrame({
        "격자ID": out["GRID_CD"], "인구": out["인구"], "행정동": out["행정동"],
        "중심_경도": ll.geometry.x.round(7), "중심_위도": ll.geometry.y.round(7),
        "중심_X_5179": out.geometry.x.round(2), "중심_Y_5179": out.geometry.y.round(2),
    }).sort_values(["행정동", "인구"], ascending=[True, False])
    out.to_csv(OUT, index=False, encoding="utf-8-sig")

    print(out.groupby("행정동").agg(격자=("격자ID", "size"), 거주격자=("인구", lambda s: int((s > 0).sum())), 인구=("인구", "sum")).to_string())
    print(f"합계 격자 {len(out)} · 인구 {out['인구'].sum():,} → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
