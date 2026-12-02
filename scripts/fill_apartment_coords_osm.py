"""apartment_master.csv 에서 좌표가 missing 인 단지를 OpenStreetMap 단지 경계 중심점으로 채웁니다.

    .venv/Scripts/python.exe scripts/fill_apartment_coords_osm.py

- 입력: data/raw/osm_wirye_residential.json (Overpass: 위례 범위의 이름 있는 landuse=residential, building=apartments)
- 이미 좌표가 있는 단지는 덮어쓰지 않습니다. 다른 점이 보이면 '검토' 목록으로만 출력합니다.
- 매칭은 아래 표에 OSM 요소 ID 와 근거(이름·도로명주소)를 직접 적었습니다. 자동 유사도 매칭은 쓰지 않습니다.
- K-apt 의 복수 단지 관리 단위(예: 위례역푸르지오 4,6단지)는 구성 단지 중심점의 평균으로 둡니다.
- 좌표상태는 'OSM 매칭 · 검증 필요'. 단지 대표 좌표이며 출입구나 정류장 위치가 아닙니다.
- 데이터 © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
OSM = PROJECT / "data/raw/osm_wirye_residential.json"
MASTER = PROJECT / "data/processed/apartment_master.csv"

# 단지코드: (OSM 요소들, 근거)
MATCH = {
    "A10026777": (["way/553186669", "way/706332731", "way/706332732", "way/706332733", "way/706332734",
                   "way/706332735", "way/706332736", "way/706332738"], "LH위례31단지: 위례순환로 17 아파트 동 8개 중심 평균 (OSM 단지명 '위례31단지')"),
    "A10024483": (["way/*성남위례LH36단지"], "OSM 단지명 '성남위례LH36단지'"),
    "A10026623": (["way/*e편한세상 테라스위례"], "OSM 단지명 동일"),
    "A10027709": (["way/*래미안 위례"], "OSM '래미안 위례', 위례순환로 150 주소 일치"),
    "A10027509": (["way/*위례35단지"], "OSM 단지명 '위례35단지'"),
    "A10027369": (["way/*위례자연앤래미안이편한세상"], "OSM 이름, 위례동로 61 주소 일치"),
    "A10021312": (["way/915386443"], "OSM '위례아트리버프루지오1단지아파트'(오타 표기)"),
    "A10026944": (["way/930531290"], "OSM '위례자연앤센트럴자이', 위례광장로 97 주소 일치"),
    "A10026715": (["way/*위례역푸르지오4단지"], "OSM 이름, 위례광장로 36 주소 일치"),
    "A10025944": (["way/*위례역푸르지오4단지", "way/*위례역푸르지오6단지아파트"], "복수 단지 관리 단위: 4·6단지 중심 평균"),
    "A10024817": (["way/*위례역푸르지오4단지", "way/*위례역푸르지오5단지아파트", "way/*위례역푸르지오6단지아파트"],
                  "복수 단지 관리 단위: 4·5·6단지 중심 평균"),
    "A10026706": (["way/*위례역푸르지오6단지아파트"], "OSM 이름, 위례광장로 12 주소 일치"),
    "A10027335": (["way/890920630"], "OSM '위례자이', 위례순환로 100 주소 일치"),
    "A10025589": (["way/908317150"], "OSM '위례포레스트사랑으로부영아파트', 헌릉로 1005 주소 일치"),
    "A10027720": (["way/*힐스테이트 위례"], "OSM 이름, 위례동로 15 주소 일치"),
}
# 이미 좌표가 있는 단지를 OSM 과 비교해 검토 목록에 올릴 때 쓰는 대응
CHECK_EXISTING = {
    "A10027692": "way/*위례더힐55",
    "A10027595": "way/*위례센트럴푸르지오",
    "A10023289": "way/890898355",
    "A10027277": "way/*위례호반베르디움",
}


def load_osm():
    els = json.loads(OSM.read_text(encoding="utf-8"))["elements"]
    by_id = {f"{e['type']}/{e['id']}": e for e in els if e.get("center")}
    by_name = {}
    for e in els:
        name = e.get("tags", {}).get("name")
        if name and e.get("center") and e.get("tags", {}).get("landuse") == "residential":
            by_name.setdefault(name, e)
    return by_id, by_name


def resolve(ref, by_id, by_name):
    if ref.startswith("way/*"):
        e = by_name.get(ref[5:])
    else:
        e = by_id.get(ref)
    if e is None:
        raise KeyError(f"OSM 요소를 찾지 못했습니다: {ref}")
    return e["center"]["lat"], e["center"]["lon"], f"{e['type']}/{e['id']}"


def dist_m(lat1, lon1, lat2, lon2):
    import math
    k = 111_320
    return math.hypot((lat1 - lat2) * k, (lon1 - lon2) * k * math.cos(math.radians(lat1)))


def main() -> int:
    if not OSM.exists():
        print(f"{OSM} 가 없습니다. Overpass 로 위례 범위 landuse=residential(name) 과 building=apartments 를 받아 두세요.")
        return 1
    by_id, by_name = load_osm()
    m = pd.read_csv(MASTER, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    filled = 0
    for i, row in m.iterrows():
        code = row["단지코드"]
        if code not in MATCH or row["위도"] not in ("missing", ""):
            continue
        refs, why = MATCH[code]
        pts = [resolve(r, by_id, by_name) for r in refs]
        lat = sum(p[0] for p in pts) / len(pts)
        lon = sum(p[1] for p in pts) / len(pts)
        m.at[i, "위도"], m.at[i, "경도"] = f"{lat:.6f}", f"{lon:.6f}"
        m.at[i, "좌표상태"] = "OSM 매칭 · 검증 필요"
        m.at[i, "좌표출처"] = f"OpenStreetMap {', '.join(p[2] for p in pts)} ({why})"
        filled += 1
        print(f"  채움 {row['단지명']:22s} {lat:.6f}, {lon:.6f}  ← {why}")
    m.to_csv(MASTER, index=False, encoding="utf-8-sig")
    left = int((m["위도"].isin(["missing", ""])).sum())
    print(f"\n{filled}곳 채움 · 남은 missing {left}곳 → {MASTER}")

    print("\n기존 좌표 검토 (덮어쓰지 않음):")
    for code, ref in CHECK_EXISTING.items():
        row = m[m["단지코드"] == code].iloc[0]
        lat, lon, osm_id = resolve(ref, by_id, by_name)
        d = dist_m(float(row["위도"]), float(row["경도"]), lat, lon)
        flag = "확인 필요" if d > 100 else "근접"
        print(f"  {row['단지명']:14s} 기존 {row['위도']}, {row['경도']} / OSM {lat:.6f}, {lon:.6f} ({osm_id}) 차이 {d:.0f} m → {flag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
