"""교통카드 집계를 Streamlit Cloud Secrets 에 붙여 넣을 TOML 로 만듭니다.

공개 저장소에는 집계 파일을 올리지 않고, 웹은 Secrets 에서 읽습니다 (2026-12-06 자료 제공 측 허락: 원자료 비공개·출처 표기).
- 정류장: 하루 승차+하차 5건 미만 제외
- 지하철 역간 이동: 하루 5건 미만 구간 제외
- 원본 파일명 등 내부 정보는 빼고 화면에 필요한 값만
출력: data/processed/smartcard_wirye/secrets_snippet.toml (git 제외 폴더)
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "data" / "processed" / "smartcard_wirye"
MIN_DAILY = 5


def main():
    stops = pd.read_csv(D / "stops.csv", encoding="utf-8-sig", dtype={"stop_id": str})
    stops = stops[stops["합계"] >= MIN_DAILY]
    s = json.loads((D / "summary.json").read_text(encoding="utf-8"))
    s.pop("input_file", None)
    s.pop("terms", None)
    if s.get("subway_od_per_weekday"):
        s["subway_od_per_weekday"] = {k: v for k, v in s["subway_od_per_weekday"].items() if v >= MIN_DAILY}
    parts = {
        "hourly_csv": (D / "hourly.csv").read_text(encoding="utf-8-sig"),
        "stops_csv": stops.to_csv(index=False),
        "drt_csv": (D / "drt_demand.csv").read_text(encoding="utf-8-sig"),
        "fleet_csv": (D / "fleet.csv").read_text(encoding="utf-8-sig"),
        "summary_json": json.dumps(s, ensure_ascii=False),
    }
    lines = ["[smartcard]"]
    for k, v in parts.items():
        # 한 항목 = 한 줄 (JSON 문자열은 TOML 기본 문자열로도 유효). 복사할 때 끝줄이 잘려 깨지는 일 방지
        lines.append(f"{k} = {json.dumps(v.strip().replace(chr(13), ''), ensure_ascii=False)}")
    out = D / "secrets_snippet.toml"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out} ({out.stat().st_size:,} bytes, 정류장 {len(stops)}곳)")


if __name__ == "__main__":
    main()
