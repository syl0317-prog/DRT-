"""위례 3개 행정동 경계만 뽑아 data/processed/wirye_admin_dongs.geojson 으로 저장합니다.

    .venv/Scripts/python.exe scripts/export_wirye_dongs.py

원본 행정동 경계(data/raw/od_capital_2024/HangJeongDong_ver20230101.geojson)는 크고 git 추적을 하지 않아,
웹 지도에 쓰는 위례 3개 동만 작은 파일로 남깁니다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "data/raw/od_capital_2024/HangJeongDong_ver20230101.geojson"
OUT = PROJECT / "data/processed/wirye_admin_dongs.geojson"
WIRYE = {"1171064700": "송파구 위례동", "4145058500": "하남시 위례동", "4113162500": "성남시수정구 위례동"}


def main() -> int:
    if not SRC.exists():
        print(f"{SRC} 가 없습니다. extract_wirye_od.py 설명대로 교재 저장소에서 꺼내 주세요.")
        return 1
    feats = []
    for f in json.loads(SRC.read_text(encoding="utf-8"))["features"]:
        code = f["properties"]["adm_cd2"]
        if code in WIRYE:
            feats.append({"type": "Feature", "geometry": f["geometry"],
                          "properties": {"adm_cd2": code, "od_code": code[:8], "name": WIRYE[code]}})
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": feats,
                               "source": "행정동 경계 ver20230101 (mobility-simulation-book 커밋 7ee6f54)"},
                              ensure_ascii=False), encoding="utf-8")
    print(f"{len(feats)}개 행정동 → {OUT}")
    return 0 if len(feats) == 3 else 1


if __name__ == "__main__":
    sys.exit(main())
