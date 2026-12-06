"""위례 스마트카드(교통카드) 평일 버스 통행으로 수요와 DRT 잠재 수요, 필요 차량 대수를 계산합니다.

    .venv/Scripts/python.exe scripts/build_smartcard_demand.py

입력 (data/raw/smartcard/, git 추적 안 함 · 이용 조건: 본 프로젝트 외 사용·외부 공개·재식별 금지)
- 위례_버스지하철_위례내이동_20240520-26.parquet : 2024-05-20~26 위례 4개 동 안에서 버스·지하철로 이동한 통행 (조교 정제,
  지하철역 4곳 거여·장지·복정·남위례 포함, '수단' 칼럼). 없으면 예전 버스만 파일(위례버스_위례내이동_…)을 씀

출력 (data/processed/smartcard_wirye/, git 추적 안 함 — 공개 저장소이므로 집계값도 올리지 않음)
- hourly.csv          : 평일 하루 평균 시간대별 통행 수 (출발 기준), 이용자 유형별
- stops.csv           : 정류장별 평일 하루 평균 승차·하차 (5건 미만 정류장은 '5 미만'으로 가림)
- drt_demand.csv      : DRT 노선별 잠재 수요 (출발이 DRT 정류장 반경 안, 도착이 트램역 반경 안), 시간대별
- fleet.csv           : 출퇴근 첨두 1시간 잠재 수요를 태우는 데 필요한 차량 대수 (전환율 시나리오별)
- summary.json

정의와 가정
- 평일 = 월~금 5일, 값은 5일 평균(하루 기준). 시간대는 첫 승차 시각 기준. 통행 = 통행번호별 첫 승차 → 마지막 하차
- DRT 잠재 수요: 출발이 R01~R04 승차 정류장 반경 R_ACCESS 안, 도착이 트램 정거장 반경 R_EGRESS 안인 버스 통행.
  지금 버스·지하철을 타는 사람 중 DRT+트램 연계로 옮겨 갈 수 있는 사람의 상한에 가까움
- 통행 수단: 통행 안 구간 수단으로 버스 / 지하철 / 버스+지하철
- 필요 차량 = ceil(첨두 1시간 수요 × 전환율 / (정원 × 시간당 왕복 횟수)). 왕복 시간 = 보통 날 차내시간 × 2 + 회차·승하차 여유
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT / "data/raw/smartcard"
RAW_FILES = ("위례_버스지하철_위례내이동_20240520-26.parquet", "위례버스_위례내이동_20240520-26.parquet")
RAW = next((RAW_DIR / f for f in RAW_FILES if (RAW_DIR / f).exists()), RAW_DIR / RAW_FILES[0])
OUT = PROJECT / "data/processed/smartcard_wirye"
TRAM = PROJECT / "data/processed/wirye_tram_official_stations.geojson"
ROUTE_SPEED = PROJECT / "data/processed/route_speed/route_factors.csv"
R_ACCESS = 400.0      # DRT 정류장 접근 반경 (m)
R_EGRESS = 300.0      # 트램 정거장 도착 반경 (m)
CAPACITY = 11         # 11인승 소형승합차 (drt_cost_scenarios.json)
TURNAROUND_MIN = 4.0  # 회차·승하차 여유 (가정)
SHIFT = (0.1, 0.3, 0.5)
MIN_CELL = 5          # 정류장 집계에서 이보다 작은 값은 가림
WEEKDAYS = {"월", "화", "수", "목", "금"}


def haversine(lat1, lon1, lat2, lon2):
    r = 6_371_000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(np.asarray(lon2) - np.asarray(lon1)) / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def drt_stops() -> pd.DataFrame:
    sys.path.insert(0, str(PROJECT / "sewook31"))
    from modules.punctuality_routes import route_legs
    legs, _ = route_legs(allow_network=False)
    d = pd.DataFrame(legs)
    return d[d["latitude"].notna()][["route_id", "stop_id", "stop_name", "latitude", "longitude", "destination_name"]]


def main() -> int:
    if not RAW.exists():
        print(f"{RAW} 가 없습니다. 조교님께 받은 압축을 data/raw/smartcard/ 에 풀어 주세요.")
        return 1
    d = pd.read_parquet(RAW)
    if "수단" not in d.columns:
        d["수단"] = "버스"
    print(f"입력: {RAW.name}")
    d = d[d["요일"].isin(WEEKDAYS)].copy()
    days = d["운행일자"].nunique()
    d["승차시"] = d["승차일시"].str[8:10].astype(int)

    first = d.sort_values(["통행번호", "통행내순번"]).groupby("통행번호").first()
    last = d.sort_values(["통행번호", "통행내순번"]).groupby("통행번호").last()
    trips = pd.DataFrame({
        "시": first["승차시"], "사용자": first["사용자구분"],
        "o_id": first["승차정류장ID"], "o_name": first["승차정류장명"], "o_dong": first["승차_동"],
        "o_lat": first["승차_위도"], "o_lon": first["승차_경도"],
        "d_id": last["하차정류장ID"], "d_name": last["하차정류장명"], "d_dong": last["하차_동"],
        "d_lat": last["하차_위도"], "d_lon": last["하차_경도"],
        "환승": d.groupby("통행번호").size().reindex(first.index) - 1,
        "수단": d.groupby("통행번호")["수단"].agg(lambda x: "+".join(sorted(set(x), key=["버스", "지하철"].index))).reindex(first.index),
    })
    subway = trips["수단"].str.contains("지하철")

    # 1. 시간대별
    hourly = trips.groupby("시").size().div(days).rename("통행").to_frame()
    weak = trips["사용자"].isin(["경로", "장애인", "어린이"])
    hourly["교통약자"] = trips[weak].groupby("시").size().div(days)
    hourly["지하철포함"] = trips[subway].groupby("시").size().div(days)
    hourly = hourly.fillna(0).round(1).reset_index()

    # 2. 정류장별 승하차
    on = d.groupby(["승차정류장ID", "승차정류장명", "승차_위도", "승차_경도", "승차_동", "수단"]).size().div(days).rename("승차")
    off = d.groupby(["하차정류장ID", "하차정류장명", "하차_위도", "하차_경도", "하차_동", "수단"]).size().div(days).rename("하차")
    on.index.names = off.index.names = ["stop_id", "정류장", "lat", "lon", "동", "수단"]
    stops = pd.concat([on, off], axis=1).fillna(0).reset_index()
    stops["합계"] = stops["승차"] + stops["하차"]
    stops = stops[stops["합계"] * days >= MIN_CELL].round({"승차": 1, "하차": 1, "합계": 1}).sort_values("합계", ascending=False)

    # 3. DRT 잠재 수요
    ds = drt_stops()
    tram = pd.DataFrame([dict(name=f["properties"]["station_name"], lat=f["geometry"]["coordinates"][1],
                              lon=f["geometry"]["coordinates"][0]) for f in json.loads(TRAM.read_text(encoding="utf-8"))["features"]])
    near_tram = np.zeros(len(trips), dtype=bool)
    tram_name = np.array([""] * len(trips), dtype=object)
    for t in tram.itertuples():
        hit = haversine(trips["d_lat"].to_numpy(), trips["d_lon"].to_numpy(), t.lat, t.lon) <= R_EGRESS
        tram_name[hit & ~near_tram] = t.name
        near_tram |= hit
    trips["트램역_도착"] = near_tram
    trips["도착_트램역"] = tram_name
    rows = []
    for rid, grp in ds.groupby("route_id"):
        near_o = np.zeros(len(trips), dtype=bool)
        for s in grp.itertuples():
            near_o |= haversine(trips["o_lat"].to_numpy(), trips["o_lon"].to_numpy(), s.latitude, s.longitude) <= R_ACCESS
        sel = trips[near_o & near_tram]
        allo = trips[near_o]
        for h in range(4, 25):
            rows.append(dict(route_id=rid, 시=h, 정류장근처_출발=round((allo["시"] == h).sum() / days, 1),
                             트램역행_잠재수요=round((sel["시"] == h).sum() / days, 1),
                             트램역행_지하철포함=round(((sel["시"] == h) & subway[sel.index]).sum() / days, 1)))
    drt = pd.DataFrame(rows)

    # 4. 필요 차량
    speed = pd.read_csv(ROUTE_SPEED, encoding="utf-8-sig") if ROUTE_SPEED.exists() else None
    fleet_rows = []
    for rid, grp in drt.groupby("route_id"):
        for period, hours in (("출근", (7, 8)), ("퇴근", (17, 18))):
            peak = grp[grp["시"].isin(hours)]["트램역행_잠재수요"].max()
            ride = None
            if speed is not None:
                s = speed[(speed["route_id"] == rid) & speed["시각"].isin(hours)]
                ride = float(s["보통날소요_분"].max()) if len(s) else None
            ride = ride or 5.0
            cycle = 2 * ride + TURNAROUND_MIN
            per_vehicle_hour = CAPACITY * 60 / cycle
            for share in SHIFT:
                need = peak * share
                fleet_rows.append(dict(route_id=rid, 시간대=period, 첨두1시간_잠재수요=peak, 전환율=share,
                                       DRT_수요=round(need, 1), 왕복_분=round(cycle, 1),
                                       차량1대_시간당수송=round(per_vehicle_hour, 1),
                                       필요차량=max(1, math.ceil(need / per_vehicle_hour)) if need > 0 else 0))
    fleet = pd.DataFrame(fleet_rows)

    OUT.mkdir(parents=True, exist_ok=True)
    hourly.to_csv(OUT / "hourly.csv", index=False, encoding="utf-8-sig")
    stops.to_csv(OUT / "stops.csv", index=False, encoding="utf-8-sig")
    drt.to_csv(OUT / "drt_demand.csv", index=False, encoding="utf-8-sig")
    fleet.to_csv(OUT / "fleet.csv", index=False, encoding="utf-8-sig")
    user_share = (trips["사용자"].value_counts(normalize=True).round(3)).to_dict()
    summary = dict(
        source="수도권 교통카드 이용내역(TCD, 한국교통안전공단) 위례 4개 동 내부 버스·지하철 통행, 2024-05-20~24 평일 (조교 정제)",
        input_file=RAW.name, weekdays=int(days), trips_per_weekday=round(len(trips) / days),
        mode_share=trips["수단"].value_counts(normalize=True).round(3).to_dict(),
        subway_trip_share=round(float(subway.mean()), 3),
        subway_od_per_weekday=(trips[trips["수단"] == "지하철"].groupby(["o_name", "d_name"]).size().div(days).round(1)
                               .rename(lambda x: x, level=0).reset_index().rename(columns={0: "통행"})
                               .assign(구간=lambda x: x["o_name"] + "→" + x["d_name"]).set_index("구간")["통행"].to_dict()),
        transfer_share=round(float((trips["환승"] > 0).mean()), 3),
        am_peak_share=round(float(trips["시"].isin([7, 8]).mean()), 3), pm_peak_share=round(float(trips["시"].isin([17, 18]).mean()), 3),
        trips_to_tram_area_per_weekday=round(float(trips["트램역_도착"].sum()) / days),
        tram_area_share=round(float(trips["트램역_도착"].mean()), 3),
        weak_user_share=round(float(weak.mean()), 3), user_share=user_share,
        drt_daily=drt.groupby("route_id")["트램역행_잠재수요"].sum().round(1).to_dict(),
        drt_daily_subway=drt.groupby("route_id")["트램역행_지하철포함"].sum().round(1).to_dict(),
        assumptions=dict(R_ACCESS_m=R_ACCESS, R_EGRESS_m=R_EGRESS, capacity=CAPACITY, turnaround_min=TURNAROUND_MIN),
        terms="본 프로젝트 외 사용·외부 공개·재식별 금지. 집계값도 공개 저장소에 올리지 않음",
    )
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "terms"}, ensure_ascii=False, indent=1))
    print(hourly.to_string(index=False))
    print(fleet[fleet["전환율"] == 0.3].to_string(index=False))
    print(stops.head(10).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
