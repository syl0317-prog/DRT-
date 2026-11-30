"""수도권 생활이동 O-D 에서 위례 3개 행정동이 출발 또는 도착인 통행만 뽑습니다.

    .venv/Scripts/python.exe scripts/extract_wirye_od.py

입력 (data/raw/od_capital_2024/, git 추적 안 함)
- chp2_od_data.parquet               : 수도권 행정동 간 시간대별 O-D (mobility-simulation-book 커밋 7ee6f54)
- HangJeongDong_ver20230101.geojson  : 행정동 경계 (같은 커밋). O-D 코드 = adm_cd2 앞 8자리

출력 (data/processed/od_wirye/)
- od_wirye.csv          : 위례 관련 행 전체 + 출발·도착 행정동 이름, 방향(유출/유입/내부)
- hourly_profile.csv    : 위례 출발·도착 통행의 시간대별 비중
- top_destinations.csv  : 위례 출발 통행의 목적지 시군구·행정동 상위
- summary.json          : 숫자 요약

해석 규칙 (교재 8.3.1 과 같음)
- 집계 기간이 확인되지 않아 CNT 합계를 하루 통행량으로 읽지 않습니다. 비중(시간대, 목적지)만 씁니다.
- MOVE_DIST, MOVE_TIME 은 단위가 확인되지 않아 계산에 쓰지 않고 원자료 그대로 둡니다.
- 목적 컬럼이 없으므로 출퇴근 통행이라고 단정하지 않습니다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
RAW = PROJECT / "data/raw/od_capital_2024"
OD = RAW / "chp2_od_data.parquet"
DONG = RAW / "HangJeongDong_ver20230101.geojson"
OUT = PROJECT / "data/processed/od_wirye"

WIRYE = {  # O-D 코드(8자리): 행정동
    "11710647": "송파구 위례동",
    "41450585": "하남시 위례동",
    "41131625": "성남시수정구 위례동",
}
SOURCE = ("수도권 생활이동 O-D (행정동·시간대), mobility-simulation-book 저장소 커밋 7ee6f54 의 "
          "data/chp2_od_data.parquet. 원자료: 서울 열린데이터광장 수도권 생활이동. 집계 기간 미확인.")


def dong_names() -> dict[str, dict]:
    feats = json.loads(DONG.read_text(encoding="utf-8"))["features"]
    return {f["properties"]["adm_cd2"][:8]: dict(dong=f["properties"]["adm_nm"],
                                                  sgg=f"{f['properties']['sidonm']} {f['properties']['sggnm']}")
            for f in feats}


def main() -> int:
    for p in (OD, DONG):
        if not p.exists():
            print(f"{p} 가 없습니다. 교재 저장소에서 꺼내는 법:\n"
                  f"  git -C <mobility-simulation-book> show 7ee6f54:data/{'chp2_od_data.parquet' if p == OD else 'chp2_HangJeongDong_ver20230101.geojson'} > {p}")
            return 1
    names = dong_names()
    missing = [c for c in WIRYE if c not in names]
    if missing:
        print("행정동 경계에 없는 코드:", missing)
        return 1

    od = pd.read_parquet(OD)
    od["O"] = od["O_ADMDONG_CD"].astype(str)
    od["D"] = od["D_ADMDONG_CD"].astype(str)
    w = set(WIRYE)
    sel = od[od["O"].isin(w) | od["D"].isin(w)].copy()
    sel["방향"] = sel.apply(lambda r: "내부" if r.O in w and r.D in w else ("유출" if r.O in w else "유입"), axis=1)
    for side in ("O", "D"):
        sel[f"{side}_행정동"] = sel[side].map(lambda c: names.get(c, {}).get("dong", "미확인"))
        sel[f"{side}_시군구"] = sel[side].map(lambda c: names.get(c, {}).get("sgg", "미확인"))

    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["O_ADMDONG_CD", "O_행정동", "O_시군구", "D_ADMDONG_CD", "D_행정동", "D_시군구",
            "ST_TIME_CD", "CNT", "방향", "MOVE_DIST", "MOVE_TIME"]
    sel[cols].sort_values(["방향", "O_ADMDONG_CD", "D_ADMDONG_CD", "ST_TIME_CD"]).to_csv(
        OUT / "od_wirye.csv", index=False, encoding="utf-8-sig")

    out_ = sel[sel["O"].isin(w)]   # 위례 출발 (내부 포함)
    in_ = sel[sel["D"].isin(w)]    # 위례 도착 (내부 포함)
    hourly = pd.DataFrame({
        "출발시간대": range(24),
        "위례출발_비중": out_.groupby("ST_TIME_CD")["CNT"].sum().reindex(range(24), fill_value=0) / out_["CNT"].sum(),
        "위례도착_비중": in_.groupby("ST_TIME_CD")["CNT"].sum().reindex(range(24), fill_value=0) / in_["CNT"].sum(),
    })
    hourly.round(4).to_csv(OUT / "hourly_profile.csv", index=False, encoding="utf-8-sig")

    by_sgg = out_.groupby("D_시군구")["CNT"].sum().sort_values(ascending=False)
    by_dong = out_.groupby(["D_시군구", "D_행정동"])["CNT"].sum().sort_values(ascending=False)
    top = pd.concat([
        pd.DataFrame({"단위": "시군구", "목적지": by_sgg.index, "비중": (by_sgg / by_sgg.sum()).values}).head(15),
        pd.DataFrame({"단위": "행정동", "목적지": [d for _, d in by_dong.index], "비중": (by_dong / by_dong.sum()).values}).head(20),
    ])
    top.round(4).to_csv(OUT / "top_destinations.csv", index=False, encoding="utf-8-sig")

    peak = lambda df, hours: round(float(df[df["ST_TIME_CD"].isin(hours)]["CNT"].sum() / df["CNT"].sum()), 4)
    summary = dict(
        source=SOURCE, wirye_dongs=WIRYE,
        rows_total=int(len(od)), rows_wirye=int(len(sel)),
        rows_by_direction=sel["방향"].value_counts().to_dict(),
        share_internal_of_outbound=round(float(out_[out_["D"].isin(w)]["CNT"].sum() / out_["CNT"].sum()), 4),
        share_outbound_by_origin_dong={WIRYE[c]: round(float(v), 4) for c, v in
                                       (out_.groupby("O")["CNT"].sum() / out_["CNT"].sum()).items()},
        peak_share_outbound=dict(am_07_09=peak(out_, [7, 8]), pm_17_19=peak(out_, [17, 18])),
        peak_share_inbound=dict(am_07_09=peak(in_, [7, 8]), pm_17_19=peak(in_, [17, 18])),
        note="CNT 합계는 집계 기간 미확인이라 하루 통행량이 아님. 비중만 사용. MOVE_DIST/MOVE_TIME 단위 미확인.",
    )
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "SOURCE.md").write_text(f"# 출처\n\n- {SOURCE}\n- 행정동 경계: 같은 커밋의 HangJeongDong_ver20230101.geojson\n"
                                   "- 생성: `scripts/extract_wirye_od.py`\n\n"
                                   "집계 기간이 확인되지 않아 합계를 하루 통행량으로 쓰지 않고 비중만 씁니다.\n",
                                   encoding="utf-8")

    print(f"전체 {len(od):,}행 → 위례 관련 {len(sel):,}행 {summary['rows_by_direction']}")
    print("위례 출발 중 위례 내부 도착 비중:", summary["share_internal_of_outbound"])
    print("출발 행정동별 비중:", summary["share_outbound_by_origin_dong"])
    print("첨두 비중 (출발):", summary["peak_share_outbound"], "(도착):", summary["peak_share_inbound"])
    print("\n위례 출발 목적지 시군구 상위:")
    for k, v in (by_sgg / by_sgg.sum()).head(8).items():
        print(f"  {k:20s} {v:6.1%}")
    print("\n위례 출발 목적지 행정동 상위:")
    for (s, d), v in (by_dong / by_dong.sum()).head(10).items():
        print(f"  {d:28s} {v:6.1%}")
    print("\n저장:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
