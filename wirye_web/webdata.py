"""GTFS 기반 위례 웹이 쓰는 데이터 읽기와 계산 (Streamlit 캐시 포함).

페이지 파일은 화면만 그리고, 데이터 읽기·집계는 모두 여기서 합니다.
원본은 저장소의 data/processed 아래 결과물이며, 없으면 어떤 스크립트를 돌려야 하는지 알려 줍니다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st
from shapely.geometry import Point, shape
from shapely.ops import unary_union
from shapely.prepared import prep

PROJECT = Path(__file__).resolve().parents[1]
PROC = PROJECT / "data" / "processed"
GTFS = PROC / "gtfs_wirye_tram"          # 위례 버스·지하철 + 트램 합본 (build_tram_gtfs.py)
DONGS = PROC / "wirye_admin_dongs.geojson"
ACCESS = PROC / "walk_access"
OD = PROC / "od_wirye"

TAGO_ROUTE_TYPE = {"0": "시내·마을버스", "1": "도시철도", "2": "해운", "3": "시외버스", "4": "일반철도",
                   "5": "공항리무진", "6": "고속철도", "7": "항공", "8": "GTX"}
TRAM_ROUTES = {"TRAM_WIRYE_MAIN": "위례선 본선", "TRAM_WIRYE_BRANCH": "위례선 지선"}
PEAK_AM = (7 * 3600, 9 * 3600)
PEAK_PM = (17 * 3600, 19 * 3600)


class MissingData(FileNotFoundError):
    """웹에 필요한 결과 파일이 없을 때. 메시지에 만드는 방법을 담습니다."""


def require(path: Path, how: str) -> Path:
    if not path.exists():
        raise MissingData(f"`{path.relative_to(PROJECT)}` 가 없습니다. {how}")
    return path


def gtfs_seconds(text: pd.Series) -> pd.Series:
    """'HH:MM:SS' → 자정부터 초. 24시를 넘는 값(25:30:00)도 그대로 받습니다."""
    parts = text.str.split(":", expand=True).astype(int)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def hhmm(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


# ---------------------------------------------------------------- GTFS
@st.cache_resource(show_spinner=False)
def tram_alignment() -> dict:
    """OSM track vertices and station indices shared by all maps."""
    path = PROC / "wirye_tram_osm_alignment.json"
    return json.loads(path.read_text(encoding="utf-8"))["routes"] if path.exists() else {}


def tram_segment(route_id: str, from_stop: str, to_stop: str) -> list:
    line = tram_alignment().get(route_id)
    if line is None:
        return []
    a, b = (line["stop_indices"].get(stop) for stop in (from_stop, to_stop))
    if a is None or b is None or a == b:
        return []
    points = line["points"][min(a, b):max(a, b) + 1]
    return points if a < b else points[::-1]


@st.cache_data(show_spinner="GTFS 를 읽는 중…")
def load_feed() -> dict[str, pd.DataFrame]:
    how = ("`scripts/clip_gtfs_wirye.py` 로 위례 GTFS 를 만든 뒤 `scripts/build_tram_gtfs.py` 를 실행하세요 "
           "(원본: GTFS_Korea_2024.zip).")
    require(GTFS / "stop_times.txt", how)
    routes = pd.read_csv(GTFS / "routes.txt", dtype=str, keep_default_na=False)
    trips = pd.read_csv(GTFS / "trips.txt", dtype=str, keep_default_na=False)
    stops = pd.read_csv(GTFS / "stops.txt", dtype=str, keep_default_na=False)
    stops["lat"] = stops["stop_lat"].astype(float)
    stops["lon"] = stops["stop_lon"].astype(float)
    positions = {sid: line["points"][i] for line in tram_alignment().values()
                 for sid, i in line["stop_indices"].items()}
    mapped = stops["stop_id"].isin(positions)
    if mapped.any():
        stops.loc[mapped, ["lat", "lon"]] = [positions[sid] for sid in stops.loc[mapped, "stop_id"]]
    st_ = pd.read_csv(GTFS / "stop_times.txt", dtype=str, keep_default_na=False,
                      usecols=["trip_id", "stop_id", "stop_sequence", "departure_time"])
    st_["seq"] = st_["stop_sequence"].astype(int)
    st_["dep"] = gtfs_seconds(st_["departure_time"])
    st_ = st_.drop(columns=["stop_sequence", "departure_time"]).merge(
        trips[["trip_id", "route_id", "direction_id", "trip_headsign"]], on="trip_id")
    shapes = None
    if (GTFS / "shapes.txt").exists():
        shapes = pd.read_csv(GTFS / "shapes.txt", dtype={"shape_id": str})
    return dict(routes=routes, trips=trips, stops=stops, stop_times=st_, shapes=shapes)


@st.cache_data
def load_dongs() -> dict:
    return json.loads(require(DONGS, "`scripts/export_wirye_dongs.py` 를 실행하세요.").read_text(encoding="utf-8"))


@st.cache_data
def wirye_stop_ids() -> set[str]:
    """위례 3개 행정동 경계 안의 정류장."""
    area = prep(unary_union([shape(f["geometry"]) for f in load_dongs()["features"]]))
    s = load_feed()["stops"]
    return {sid for sid, x, y in zip(s["stop_id"], s["lon"], s["lat"]) if area.contains(Point(x, y))}


def route_label(r: pd.Series) -> str:
    if r["route_id"] in TRAM_ROUTES:
        return TRAM_ROUTES[r["route_id"]]
    name = r["route_short_name"] or r["route_long_name"] or r["route_id"]
    return f"{name}"


@st.cache_data(show_spinner="노선별 운행을 집계하는 중…")
def route_summary() -> pd.DataFrame:
    """노선별 하루 운행 수, 첫차·막차, 첨두 배차간격, 위례 안 정류장 수."""
    f = load_feed()
    st_ = f["stop_times"]
    first = st_.loc[st_.groupby("trip_id")["seq"].idxmin(), ["trip_id", "route_id", "direction_id", "dep"]]
    agg = first.groupby("route_id")["dep"].agg(trips="size", first="min", last="max")

    def peak_trips(window):
        # 방향이 나뉜 노선(트램)은 방향별로 세고 많은 쪽을 씁니다. 두 방향을 합치면 배차간격이 절반으로 보입니다.
        sub = first[first["dep"].between(*window, inclusive="left")]
        return sub.groupby(["route_id", "direction_id"]).size().groupby("route_id").max()

    am, pm = peak_trips(PEAK_AM), peak_trips(PEAK_PM)
    wirye = wirye_stop_ids()
    in_wirye = st_[st_["stop_id"].isin(wirye)].groupby("route_id")["stop_id"].nunique()
    out = f["routes"].set_index("route_id").join(agg, how="inner")
    out["am_trips"] = am.reindex(out.index).fillna(0).astype(int)
    out["pm_trips"] = pm.reindex(out.index).fillna(0).astype(int)
    out["wirye_stops"] = in_wirye.reindex(out.index).fillna(0).astype(int)
    out = out.reset_index()
    out["노선"] = out.apply(route_label, axis=1)
    out["수단"] = out.apply(lambda r: "트램(가상)" if r["route_id"] in TRAM_ROUTES
                          else TAGO_ROUTE_TYPE.get(r["route_type"], f"기타({r['route_type']})"), axis=1)
    out["첫차"] = out["first"].map(hhmm)
    out["막차"] = out["last"].map(hhmm)
    out["출근첨두_배차분"] = (120 / out["am_trips"].where(out["am_trips"] > 0)).round(1)
    out["퇴근첨두_배차분"] = (120 / out["pm_trips"].where(out["pm_trips"] > 0)).round(1)
    out = out.rename(columns={"trips": "하루운행", "wirye_stops": "위례정류장"})
    return out[["route_id", "노선", "수단", "하루운행", "첫차", "막차", "출근첨두_배차분", "퇴근첨두_배차분",
                "위례정류장", "route_type"]].sort_values(["수단", "노선"]).reset_index(drop=True)


@st.cache_data(max_entries=200)
def route_path(route_id: str) -> list[list[float]]:
    """지도용 노선 선형 [[lat, lon], ...]. shapes.txt 가 있으면 가장 많이 쓰는 shape, 없으면 가장 긴 운행의 정류장 순서."""
    if route_id in TRAM_ROUTES:
        return tram_alignment().get(route_id, {}).get("points", [])
    f = load_feed()
    trips = f["trips"][f["trips"]["route_id"] == route_id]
    shapes = f["shapes"]
    sid = trips["shape_id"].replace("", pd.NA).dropna()
    if shapes is not None and len(sid):
        pts = shapes[shapes["shape_id"] == sid.mode().iat[0]].sort_values("shape_pt_sequence")
        if len(pts) >= 2:
            return pts[["shape_pt_lat", "shape_pt_lon"]].values.tolist()
    st_ = f["stop_times"]
    sub = st_[st_["route_id"] == route_id]
    longest = sub.groupby("trip_id").size().idxmax()
    seq = sub[sub["trip_id"] == longest].sort_values("seq").merge(f["stops"], on="stop_id")
    return seq[["lat", "lon"]].values.tolist()


@st.cache_data(max_entries=200)
def route_stops(route_id: str) -> pd.DataFrame:
    """노선의 정류장 순서 (가장 긴 운행 기준)."""
    f = load_feed()
    sub = f["stop_times"][f["stop_times"]["route_id"] == route_id]
    longest = sub.groupby("trip_id").size().idxmax()
    seq = sub[sub["trip_id"] == longest].sort_values("seq").merge(f["stops"], on="stop_id")
    wirye = wirye_stop_ids()
    seq["위례"] = seq["stop_id"].isin(wirye)
    return seq[["seq", "stop_id", "stop_name", "lat", "lon", "위례"]].reset_index(drop=True)


def departures(route_id: str, stop_id: str) -> pd.DataFrame:
    """정류장 출발 시각과 행선지. 방향이 나뉜 노선은 행선지로 구분합니다."""
    st_ = load_feed()["stop_times"]
    sub = st_[(st_["route_id"] == route_id) & (st_["stop_id"] == stop_id)].sort_values("dep")
    return pd.DataFrame({"출발": sub["dep"].map(hhmm).values,
                         "행선지": sub["trip_headsign"].replace("", "-").values,
                         "dep": sub["dep"].values})


@st.cache_data(max_entries=300)
def stop_departures(stop_id: str) -> pd.DataFrame:
    """한 정류장에 서는 모든 노선의 출발 시각 (지도 클릭 패널용)."""
    f = load_feed()
    st_ = f["stop_times"]
    sub = st_[st_["stop_id"] == stop_id].sort_values("dep")
    labels = route_summary().set_index("route_id")[["노선", "수단"]]
    sub = sub.join(labels, on="route_id")
    return pd.DataFrame({"노선": sub["노선"].fillna(sub["route_id"]).values, "수단": sub["수단"].values,
                         "행선지": sub["trip_headsign"].replace("", "-").values, "출발": sub["dep"].map(hhmm).values,
                         "dep": sub["dep"].values, "route_id": sub["route_id"].values})


@st.cache_data
def drt_stops() -> pd.DataFrame:
    """캡스톤 DRT 정류장(R01 D01~D04, R02 V05~V08)과 트램 환승거점."""
    rows = []
    csv = PROJECT / "sewook31/data/drt_stops.csv"
    if csv.exists():
        d = pd.read_csv(csv, encoding="utf-8-sig")
        for r in d.itertuples():
            rows.append(dict(stop_id=r.stop_id, name=r.stop_name, kind="트램 환승거점" if r.stop_type == "tram" else "DRT (R01)",
                             lat=r.latitude, lon=r.longitude))
    seed = PROJECT / "data/seeds/drt_routes.json"
    if seed.exists():
        for s in json.loads(seed.read_text(encoding="utf-8"))["stops"]:
            rows.append(dict(stop_id=s["stop_id"], name=s["stop_id"], kind="DRT (R02)", lat=s["latitude"], lon=s["longitude"]))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 접근성·수요
@st.cache_data
def load_access() -> dict:
    how = "`scripts/build_walk_access.py` 를 실행하세요."
    return dict(
        grid=pd.read_csv(require(ACCESS / "grid_walk_access.csv", how), encoding="utf-8-sig"),
        apartments=pd.read_csv(require(ACCESS / "apartment_walk_access.csv", how), encoding="utf-8-sig"),
        summary=json.loads(require(ACCESS / "summary.json", how).read_text(encoding="utf-8")),
    )


def file_version(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_mtime_ns, info.st_size


def load_speed() -> dict:
    paths = (PROC / "route_speed" / name for name in ("route_factors.csv", "route_coverage.csv", "summary.json"))
    return _load_speed(tuple(map(file_version, paths)), file_version(PROC / "viewt_speed" / "summary.json"))


@st.cache_data(max_entries=4)
def _load_speed(route_version, viewt_version) -> dict:
    """노선별 시간대 혼잡계수.

    factors: 노선을 실제 도로(KTDB 2024 시간대 속도)에 붙여 계산한 값 (build_route_road_speeds.py), 06~23시
    hourly: 위례동 시군도 VIEW-T 백분위 속도 분포 (build_viewt_speed_factors.py), 07·08·17·18시
    """
    d, a = PROC / "route_speed", PROC / "viewt_speed"
    how_r = "`scripts/build_route_road_speeds.py` 를 실행하세요 (도로망은 CAMUS-LAB/data-road_network_eta 에서 내려받음)."
    how_a = "`git pull` 로 VIEW-T 자료를 받은 뒤 `scripts/build_viewt_speed_factors.py` 를 실행하세요."
    return dict(
        factors=pd.read_csv(require(d / "route_factors.csv", how_r), encoding="utf-8-sig"),
        coverage=pd.read_csv(require(d / "route_coverage.csv", how_r), encoding="utf-8-sig"),
        summary=json.loads(require(d / "summary.json", how_r).read_text(encoding="utf-8")),
        hourly=pd.read_csv(require(a / "hourly_speed.csv", how_a), encoding="utf-8-sig"),
        area_summary=json.loads(require(a / "summary.json", how_a).read_text(encoding="utf-8")),
    )


SMARTCARD_MIN_DAILY = 5   # 하루 승차+하차 5건 미만 정류장·구간은 표시하지 않음


@st.cache_data
def load_smartcard() -> dict:
    """위례 교통카드 평일 버스·지하철 통행 집계 (build_smartcard_demand.py).
    공개 저장소에는 없음: 로컬은 data/processed/smartcard_wirye/, 배포 웹은 Streamlit Secrets [smartcard]
    (scripts/build_smartcard_secrets.py 로 만든 값). 원자료는 어디에도 올리지 않음."""
    import io
    d = PROC / "smartcard_wirye"
    if (d / "summary.json").exists():
        read = lambda name: (d / name).read_text(encoding="utf-8-sig")
    else:
        try:
            sec = st.secrets["smartcard"]
        except Exception:
            sec = None
        if not sec:
            raise MissingData("교통카드 집계가 없습니다 (로컬 파일·Secrets 모두 없음).")
        keys = {"hourly.csv": "hourly_csv", "stops.csv": "stops_csv", "drt_demand.csv": "drt_csv",
                "fleet.csv": "fleet_csv", "summary.json": "summary_json"}
        read = lambda name: sec[keys[name]]
    csv = lambda name, **kw: pd.read_csv(io.StringIO(read(name)), **kw)
    stops = csv("stops.csv", dtype={"stop_id": str})
    summary = json.loads(read("summary.json"))
    if summary.get("subway_od_per_weekday"):
        summary["subway_od_per_weekday"] = {k: v for k, v in summary["subway_od_per_weekday"].items()
                                            if v >= SMARTCARD_MIN_DAILY}
    return dict(hourly=csv("hourly.csv"), stops=stops[stops["합계"] >= SMARTCARD_MIN_DAILY].reset_index(drop=True),
                drt=csv("drt_demand.csv"), fleet=csv("fleet.csv"), summary=summary)


@st.cache_data
def load_od() -> dict:
    how = "`scripts/extract_wirye_od.py` 를 실행하세요."
    return dict(
        hourly=pd.read_csv(require(OD / "hourly_profile.csv", how), encoding="utf-8-sig"),
        top=pd.read_csv(require(OD / "top_destinations.csv", how), encoding="utf-8-sig"),
        summary=json.loads(require(OD / "summary.json", how).read_text(encoding="utf-8")),
    )
