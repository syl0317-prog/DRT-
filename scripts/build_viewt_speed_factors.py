"""VIEW-T 백분위 주행속도로 DRT 노선(R01~R04)의 첨두 혼잡계수와 필요한 환승 여유를 계산합니다.

    .venv/Scripts/python.exe scripts/build_viewt_speed_factors.py

입력
- data/raw/viewt_percentile_speed_202512.csv : VIEW-T(KTDB) 2025-12 평일, 07·08·17·18시, level6 링크별 15/25/30/50/75/85% 주행속도
  (팀원 수집, 성남시 수정구 위례동 시군도 위주)
- 캡스톤 운영 노선 모형(sewook31 route_plans): 노선별 OSRM 도로 거리와 소요시간

방법
- VIEW-T level6 링크 ID 는 우리 국가표준노드링크(MOCT 10자리)와 체계가 달라 링크 단위로 노선에 붙일 수 없습니다
  (링크 선형 파일이 없음). 그래서 '위례동 시군도 링크들의 시간대별 백분위 속도 중앙값'을 지역 대표값으로 씁니다.
- 노선 모형 평균속도 v_model = 거리 / OSRM 소요시간.
- 혼잡계수 k_p = v_model / v_p  (p = 백분위). 느린 날일수록(15%) k 가 큽니다. 1 보다 작으면 모형이 실제보다 느리다는 뜻.
- 운영자는 보통 날(50%) 속도로 시간표를 짠다고 보고, 느린 날(15%)에도 트램을 놓치지 않으려면 필요한 추가 여유
  = 차내시간 × (k_15 − k_50). 자료가 15% 까지라 신뢰도 85% 가 상한입니다.

출력: data/processed/viewt_speed/ (hourly_speed.csv, route_factors.csv, summary.json, SOURCE.md)
한계: 링크 길이 가중이 아니라 링크 수 기준 중앙값, 성남 위례동만, 2025-12 한 달, 송파 쪽(R03) 은 성남 값을 빌려 씀.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "data/raw/viewt_percentile_speed_202512.csv"
OUT = PROJECT / "data/processed/viewt_speed"
PCTS = [15, 25, 30, 50, 75, 85]
ROAD_CLASS = "시군도"   # DRT 가 다니는 단지·생활권 도로. 특별광역시도(4행)는 고속 간선이라 제외
PERIOD = {7: "출근", 8: "출근", 17: "퇴근", 18: "퇴근"}


def route_model_speeds() -> pd.DataFrame:
    sys.path.insert(0, str(PROJECT / "sewook31"))
    from modules.independent_routes import RouteStore, read_original_stops
    from modules.sequential_routes import route_plans
    rows = []
    for p in route_plans(read_original_stops(), RouteStore().snapshot()):
        km, mins = float(p.get("distance_km") or 0), float(p.get("duration_min") or 0)
        if km > 0 and mins > 0:
            rows.append(dict(route_id=p["route_id"], 거리_km=round(km, 3), 모형소요_분=round(mins, 2),
                             모형속도_kmh=round(km / mins * 60, 1)))
    return pd.DataFrame(rows)


def main() -> int:
    if not SRC.exists():
        print(f"{SRC} 가 없습니다. 팀원이 main 에 올린 VIEW-T 자료를 git pull 로 받으세요.")
        return 1
    v = pd.read_csv(SRC, encoding="utf-8-sig")
    v = v[(v["평일 / 주말"] == "평일") & (v["도로등급"] == ROAD_CLASS)]
    cols = {p: f"{p}% 주행속도 (km/h)" for p in PCTS}
    hourly = v.groupby("주요시간대").agg(링크수=("level6 LINK ID", "nunique"),
                                      **{f"v{p}": (c, "median") for p, c in cols.items()}).reset_index()
    hourly.insert(1, "시간대", hourly["주요시간대"].map(PERIOD))

    model = route_model_speeds()
    rows = []
    for r in model.itertuples():
        for h in hourly.itertuples():
            k = {p: r.모형속도_kmh / getattr(h, f"v{p}") for p in PCTS}
            rows.append(dict(route_id=r.route_id, 시각=int(h.주요시간대), 시간대=h.시간대, 모형속도_kmh=r.모형속도_kmh,
                             모형소요_분=r.모형소요_분, 보통날속도_kmh=getattr(h, "v50"), 느린날속도_kmh=getattr(h, "v15"),
                             k_빠른날=round(k[85], 2), k_보통날=round(k[50], 2), k_느린날=round(k[15], 2),
                             보통날소요_분=round(r.모형소요_분 * k[50], 2), 느린날소요_분=round(r.모형소요_분 * k[15], 2),
                             추가여유_85퍼센트_분=round(r.모형소요_분 * (k[15] - k[50]), 2)))
    factors = pd.DataFrame(rows)

    OUT.mkdir(parents=True, exist_ok=True)
    hourly.round(1).to_csv(OUT / "hourly_speed.csv", index=False, encoding="utf-8-sig")
    factors.to_csv(OUT / "route_factors.csv", index=False, encoding="utf-8-sig")
    summary = dict(
        source="VIEW-T(KTDB) 백분위 주행속도 2025-12 평일, 성남시 수정구 위례동 시군도",
        links=int(v["level6 LINK ID"].nunique()), rows=int(len(v)),
        method="k_p = 노선 OSRM 모형 평균속도 / 위례동 시군도 링크 백분위 속도 중앙값",
        route_model=model.to_dict("records"),
        peak_k=factors.groupby(["route_id", "시간대"])[["k_보통날", "k_느린날", "추가여유_85퍼센트_분"]].max().round(2)
        .reset_index().to_dict("records"),
        limits=["링크 선형이 없어 노선별 링크 매칭 불가 → 지역 대표값", "링크 수 기준 중앙값(길이 가중 아님)",
                "성남 위례동만 포함. R03(송파) 은 성남 값을 빌림", "2025-12 한 달"],
    )
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "SOURCE.md").write_text("# 출처\n\n- VIEW-T(KTDB) 백분위 주행속도 2025-12 평일 (data/raw/viewt_percentile_speed_202512.csv, 팀원 수집)\n"
                                   "- 노선 모형: 캡스톤 운영 노선 OSRM 도로 모형\n- 생성: `scripts/build_viewt_speed_factors.py`\n", encoding="utf-8")

    print(hourly.round(1).to_string(index=False))
    print()
    print(factors[["route_id", "시각", "모형속도_kmh", "k_보통날", "k_느린날", "모형소요_분", "보통날소요_분", "느린날소요_분", "추가여유_85퍼센트_분"]]
          .to_string(index=False))
    print("\n저장:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
