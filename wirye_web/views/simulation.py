"""DRT 시뮬레이션 모드: 오른쪽에서 운영 조건을 고르고 30회 반복 실행, 왼쪽 운영 화면에서 1회 운행을 재생.
엔진은 sim.py (계산 로직 그대로), 이 파일은 조건 입력·결과 정리·재생 데이터 구성만 합니다."""
import json
import math
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import operations
import router
import sim
import webdata as w
from views.common import CENTER, DRT_HEX, MAP_H, TRAM, ZOOM, chart, header, note, scroll_panel, section

PLAYER = Path(__file__).resolve().parents[1] / "sim_player.html"
WINDOWS = {"출근 07~09시": (7, 9), "퇴근 17~19시": (17, 19)}
REPS = operations.REPS
# 운행마다 차내시간이 흔들리는 폭. 신호·승하차·사고 같은 모형 밖 요인을 대신함
VARIATION = {"이상적 ±10%": 0.10, "현실 ±20%": 0.20, "편차 큼 ±30%": 0.30}
ARRIVAL = {"무작위 도착": 0.0, "절반 시간표 확인": 0.5, "모두 시간표 확인": 1.0}
METRICS = ["승객", "평균대기_분", "환승성공률", "운행", "트램놓친_운행", "평균재차", "미수송"]


def inputs():
    return _inputs(router.drt_input_version())


@st.cache_resource(show_spinner="시뮬레이션 입력을 준비하는 중…", max_entries=4)
def _inputs(version):
    return sim.load_inputs()


def parameters(window, day, plan_day, buffer_min, vehicles, capacity, source, rate, sigma=0.20, informed=0.0):
    inp = inputs()
    demand = sim.smartcard_demand(inp, rate) if source == "교통카드" else sim.public_demand(inp, rate)
    if demand is None:
        raise w.MissingData("교통카드 수요 자료를 읽을 수 없습니다.")
    h0, h1 = WINDOWS[window]
    return sim.Params(start_h=h0, end_h=h1, day=day, plan_day=plan_day, buffer_min=buffer_min,
                   vehicles=vehicles, capacity=capacity, demand=demand,
                   trip_sigma=sigma, informed=informed)

def simulate(*args):
    return _simulate(router.drt_input_version(), *args)


@st.cache_data(show_spinner=False, max_entries=30)
def _simulate(version, *args):
    return sim.run(inputs(), parameters(*args), reps=REPS)


def fleet_label(vehicles):
    return " / ".join(f"{rid} {n}대" for rid, n in vehicles.items())


def fmt(value, spec, unit=""):
    return f"{value:{spec}}{unit}" if value is not None and math.isfinite(value) else "—"



@st.cache_data(show_spinner=False, max_entries=4)
def tram_tracks(h0, h1):
    return sim.tram_tracks(h0 * 3600, h1 * 3600)


def _hm(s):
    s = int(round(s))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def _events(inp, rec):
    """재생 기록 → 시간순 이벤트 [t, 종류, 문구, 탑승 인원, 노선]. 모두 엔진이 기록한 값에서만 만듦."""
    ev = []
    for v, tr in zip(rec["vehicles"], rec["trips"]):
        start, rid, veh, plan, arr, td, ok, load, ret = tr
        r = inp["routes"][rid]
        name = f"{rid}-{veh + 1}호차"
        late = start - plan
        ev.append([start, "start", f"{name} 출발 · {_hm(td)} 트램 연계" + (f" (계획보다 {late // 60}분 {late % 60}초 늦음)" if late > 0 else ""), 0, rid])
        prev = 0
        for i, s in enumerate(r["stops"]):
            kf = v["kf"][1 + i]
            if kf[2] > prev:
                ev.append([kf[0], "board", f"{name} {s['name']} 탑승 {kf[2] - prev}명 (차 안 {kf[2]}명)", kf[2] - prev, rid])
            prev = kf[2]
        if ok:
            ev.append([arr, "ok", f"{name} {r['station']['name']} 도착 · 환승 성공 {load}명 (트램 {_hm(td)}까지 {(td - arr) // 60}분 여유)", 0, rid])
        else:
            ev.append([arr, "miss", f"{name} {r['station']['name']} 도착 · 트램 {_hm(td)} 놓침 {load}명", 0, rid])
        ev.append([ret, "ret", f"{name} 빈 차 복귀 완료", 0, rid])
    return sorted(ev, key=lambda e: e[0])


def _table(res):
    """노선별·전체 30회 평균 ± 표준편차."""
    m, s = res["routes"].set_index("노선"), res["routes_sd"].set_index("노선")
    rows = [dict(name=rid, total=False, **{k: [float(m.at[rid, k]), float(s.at[rid, k])] for k in METRICS}) for rid in m.index]
    rows.append(dict(name="전체", total=True, **{k: [float(res["mean"][k]), float(res["sd"][k])] for k in METRICS}))
    return rows


def player_html(res, args) -> str:
    inp = inputs()
    h0, h1 = WINDOWS[args[0]]
    rec = res["record"]
    veh, trips = {}, {}
    visits = {}
    for v, tr in zip(rec["vehicles"], rec["trips"]):
        key = (v["route"], v["veh"])
        veh.setdefault(key, []).extend(v["kf"])
        stops = inp["routes"][v["route"]]["stops"]
        stop_t = [v["kf"][1 + i][0] for i in range(len(stops))]
        for s, t in zip(stops, stop_t):
            visits.setdefault(s["stop_id"], []).append(t)
        trips.setdefault(key, []).append(dict(start=tr[0], plan=tr[3], arr=tr[4], td=tr[5], ok=tr[6], load=tr[7], ret=tr[8], stopT=stop_t))
    routes = {rid: dict(color=DRT_HEX.get(rid, "#555"), path=r["path"], path_m=r["path_m"],
                        stops=[dict(id=s["stop_id"], name=s["name"], lat=s["lat"], lon=s["lon"]) for s in r["stops"]],
                        station=r["station"]) for rid, r in inp["routes"].items()}
    tram_stops = sorted({(round(x.lat, 6), round(x.lon, 6)) for rid in TRAM for x in w.route_stops(rid).itertuples()})
    scenario = (f"{args[0]} · 운행 당일 {router.speed_label(args[1])} · 시간표 가정 {router.speed_label(args[2])} · 환승 여유 {args[3]:g}분 · {fleet_label(args[4])} · "
                f"운행 변동 ±{args[8]:.0%} · 시간표 보고 오는 승객 {(args[9] if len(args) > 9 else 0):.0%} · 수요 {args[6]}")
    data = dict(
        center=CENTER, zoom=ZOOM, t0=h0 * 3600, t1=h1 * 3600, dongs=w.load_dongs(), capacity=args[5],
        turnaround=sim.TURNAROUND_MIN * 60, reps=res["reps"], scenario=scenario,
        tramLines=[dict(path=w.route_path(rid), color=c) for rid, (c, _) in TRAM.items()],
        tramStops=[list(x) for x in tram_stops], routes=routes,
        vehicles=[dict(route=k[0], veh=k[1], kf=sorted(v), trips=sorted(trips[k], key=lambda x: x["start"])) for k, v in veh.items()],
        stopVisits={k: sorted(v) for k, v in visits.items()},
        queues=rec["queues"], events=_events(inp, rec), trams=tram_tracks(h0, h1), table=_table(res))
    return PLAYER.read_text(encoding="utf-8").replace("__DATA__", json.dumps(data, ensure_ascii=False))


def run():
    version = router.drt_input_version()
    try:
        inp = inputs()
    except w.MissingData as exc:
        st.error(str(exc))
        return []
    sources = ["공개 추정"]
    if sim.smartcard_demand(inp, 0.3) is not None:
        sources.append("교통카드")

    with scroll_panel():
        header("DRT 시뮬레이션", "같은 조건으로 30번 돌린 평균 · 지도는 그중 첫 번째 운행을 재생")
        settings_tab, results_tab = st.tabs(["운영 조건", "실행 결과"])
        with settings_tab:
            source = st.segmented_control("수요 자료", sources, default=sources[0], key="sim_source",
                                          help="공개 추정 = 격자 인구 × 통행률 × 이용률 · 교통카드 = 실제 승하차 집계 × 전환율") or sources[0]
            with st.form("sim_form", border=False):
                window = st.segmented_control("시간대", list(WINDOWS), default=next(iter(WINDOWS)), key="sim_window")
                c1, c2 = st.columns(2)
                days = ["보통 날", "느린 날"]
                day = c1.segmented_control("운행 당일 도로", days, default=days[0], key="sim_day", format_func=router.speed_short,
                                           help="DRT 가 실제로 달리는 날의 도로 속도")
                plan = c2.segmented_control("시간표 작성 시 가정", days, default=days[0], key="sim_plan", format_func=router.speed_short,
                                            help="DRT 출발 시각을 정할 때 가정한 도로 속도. 혼잡으로 가정하면 일찍 출발해 덜 늦지만 운행 수가 줄어듦")
                st.caption("시간표는 '가정' 속도로 DRT 출발 시각을 정하고, 실제로는 '당일' 속도로 달립니다. 당일이 더 막히면 트램역에 늦게 닿습니다. "
                           "평소 = 시간대별 도로 속도 중앙값(KTDB 2024) · 혼잡 = 가장 느린 15% 수준(VIEW-T)")
                vehicles = {rid: col.number_input(rid, 1, 3, 2, key=f"sim_{rid}", help="배정 차량 대수 (기본 2대)")
                            for rid, col in zip(operations.ROUTES, st.columns(4))}
                c1, c2 = st.columns(2)
                buffer = c1.slider("환승 여유(분)", 1.0, 10.0, 3.0, 0.5, key="sim_buffer")
                variation = c2.selectbox("운행 변동", list(VARIATION), index=1, key="sim_var")
                arrival = st.segmented_control(
                    "승객 도착", list(ARRIVAL), default="무작위 도착", key="sim_arrival",
                    help="무작위 = 시간표를 안 보고 아무 때나 옴 (대기 = 배차간격의 절반 안팎, 보수적). "
                         "시간표 확인 = 앱·시간표를 보고 계획 정차 1~3분 전에 나옴 (차가 늦으면 더 기다림)") or "무작위 도착"
                if source == "교통카드":
                    rate = st.slider("DRT 전환율", 0.1, 0.6, 0.3, 0.05, key="sim_share",
                                     help="트램역으로 가는 버스·지하철 통행 중 DRT 로 옮겨 탈 비율")
                else:
                    rate = st.slider("DRT 이용률", 0.001, 0.010, 0.004, 0.001, format="%.3f", key="sim_rate",
                                     help="정류장 이용권 인구의 통행 중 DRT 를 타는 비율 (0.004 = 0.4%)")
                c1, c2 = st.columns(2)
                goal = c1.number_input("목표 환승 성공률 (%)", 0, 100, 90) / 100
                wait = c2.number_input("평균 대기 상한(분)", 0.5, 120.0, 10.0, 0.5)
                c1, c2 = st.columns(2)
                execute = c1.form_submit_button("시뮬레이션 실행", type="primary", width="stretch")
                find = c2.form_submit_button("운영 조건 탐색", width="stretch")
            note("운영 조건 탐색 · 현재 배정, 노선별 1대 증차, 전 노선 1대 증차(노선당 최대 3대) × 환승 여유 현재·2·4·6분 × "
                 "시간표 가정 평소·혼잡. 최대 48개 조건, 조건마다 30번.")
            args = (window or next(iter(WINDOWS)), day or days[0], plan or days[0], buffer, vehicles,
                    11, source, rate, VARIATION[variation], ARRIVAL[arrival])
            if execute or find or st.session_state.get("sim_input_version") != version:
                with st.spinner("시뮬레이션 중…"):
                    if source == "교통카드":
                        res = sim.run(inp, parameters(*args), reps=REPS)
                    else:
                        res = simulate(*args)
                search = None
                if find:
                    bar = st.progress(0, text="운영 조건 탐색 중")
                    search = operations.search(inp, parameters(*args), goal, wait,
                                               lambda i, n: bar.progress(i / n, text=f"운영 조건 탐색 {i}/{n}"),
                                               baseline_result=res)
                    bar.empty()
                st.session_state.sim_active = args, res, goal, wait, search
                st.session_state.sim_input_version = version
                hist = st.session_state.setdefault("sim_runs", {})
                label = (f"{args[0]} · {source} {rate:g} · 당일 {router.speed_label(args[1])} · 가정 {router.speed_label(args[2])} · "
                         f"여유 {buffer:g}분 · {fleet_label(vehicles)} · ±{args[8]:.0%} · {arrival}")
                hist[label] = {"조건": label, **{k: res["mean"][k] for k in ("환승성공률", "평균대기_분", "미수송")}}
                if execute or find:
                    st.success("계산 완료 · 실행 결과 탭에서 확인하세요.")

        args, res, goal, wait, search = st.session_state.sim_active
        with results_tab:
            render_results(args, res, goal, wait, search)
    return ("html", player_html(res, args))


def render_results(args, res, goal, wait, search):
    m, sd = res["mean"], res["sd"]
    section("운영 성과", f"{args[0]} · {args[6]} {args[7]:g} · {REPS}번 평균 · 운행 변동 ±{args[8]:.0%}")
    st.caption(f"{fleet_label(args[4])} · 환승 여유 {args[3]:g}분 · 운행 당일 {router.speed_label(args[1])} · "
               f"시간표 가정 {router.speed_label(args[2])} · "
               f"시간표 보고 오는 승객 {args[9] if len(args) > 9 else 0:.0%}")
    st.caption(f"판정 기준 · 환승 {goal:.0%} 이상 · 평균 대기 {wait:g}분 이하")
    if args[8] <= 0.10:
        note("운행 변동 ±10%는 이상적 조건의 상한 추정입니다.")
    c1, c2 = st.columns(2)
    c1.metric("트램 환승 성공", fmt(m["환승성공률"], ".0%"), help=f"반복 간 표준편차 ±{sd['환승성공률']:.0%}")
    c2.metric("정류장 평균 대기", fmt(m["평균대기_분"], ".1f", "분"), help=f"반복 간 표준편차 ±{sd['평균대기_분']:.1f}분")
    c1, c2 = st.columns(2)
    c1.metric("못 탄 승객", f"{m['미수송']:.1f}명", help=f"자리가 없거나 차가 안 와서 못 탄 승객 · 1번 평균 수요 {m['승객']:.1f}명")
    c2.metric("트램 놓친 운행", f"{m['트램놓친_운행']:.1f}/{m['운행']:.1f}회")
    note(f"정류장에서 트램 출발까지 {fmt(m['트램까지_분'], '.1f', '분')} · 차 1대 평균 탑승 {m['평균재차']:.1f}명 / 정원 {args[5]}명")

    section("노선별 운영 진단", "환승 실패·못 탄 승객은 1번 평균 인원 · 차량 이용률 = 운행·방향 전환·빈 차 복귀 시간 비중")
    diag = pd.DataFrame(operations.diagnostics(res, goal, wait))
    st.dataframe(diag[["노선", "운영 진단", "환승성공률", "환승실패", "평균대기_분", "미수송", "차량이용률"]],
                 hide_index=True, column_config={
                     "환승성공률": st.column_config.NumberColumn("환승 성공률", format="percent"),
                     "차량이용률": st.column_config.NumberColumn("차량 이용률", format="percent"),
                     **{key: st.column_config.NumberColumn(label, format="%.1f") for key, label in
                        (("환승실패", "환승 실패(명)"), ("평균대기_분", "대기(분)"), ("미수송", "못 탄 승객(명)"))}})
    if search:
        render_search(search)
    with st.expander("반복 결과 분포"):
        pr = res["per_rep"]
        success = alt.Chart(pr, height=95).mark_bar(color="#337EAF").encode(
            x=alt.X("환승성공률:Q", bin=True, title="트램 환승 성공률", axis=alt.Axis(format="%")), y="count()")
        wait_chart = alt.Chart(pr, height=95).mark_bar(color="#17334C").encode(
            x=alt.X("평균대기_분:Q", bin=True, title="평균 대기(분)"), y="count()")
        chart(alt.hconcat(success, wait_chart))
    with st.expander("실행 이력"):
        hist = st.session_state.sim_runs
        st.caption("수요 자료·이용률·시간대가 같은 실행끼리 비교하세요.")
        if st.button("이력 지우기", key="sim_clear"):
            hist.clear()
            st.rerun()
        if hist:
            hdf = pd.DataFrame(hist.values())
            st.dataframe(hdf, hide_index=True, height=min(36 + 35 * len(hist), 220),
                         column_config={"환승성공률": st.column_config.NumberColumn("환승 성공", format="percent"),
                                        "평균대기_분": st.column_config.NumberColumn("평균 대기(분)", format="%.1f"),
                                        "미수송": st.column_config.NumberColumn("못 탄 승객(명)", format="%.1f")})
            st.download_button("실행 이력 CSV", hdf.to_csv(index=False).encode("utf-8-sig"),
                               "DRT_실행이력.csv", "text/csv")
    with st.expander("CSV 다운로드"):
        section("결과 저장 (CSV)", "UTF-8, 엑셀에서 바로 열림")
        tag = f"{args[0][:2]}_{args[1][:2]}_{args[2][:2]}_여유{args[3]:g}_{"-".join(map(str, args[4].values()))}대_변동{args[8] * 100:.0f}"
        rt_out = res["routes"].merge(res["routes_sd"], on="노선", suffixes=("_평균", "_표준편차"))
        ev = pd.DataFrame(_events(inputs(), res["record"]), columns=["초", "종류", "내용", "탑승", "노선"])
        ev.insert(0, "시각", ev["초"].map(lambda x: f"{int(x) // 3600:02d}:{int(x) % 3600 // 60:02d}:{int(x) % 60:02d}"))
        with st.container(horizontal=True, gap="small"):
            st.download_button("30회 반복", res["per_rep"].reset_index(names="회차").to_csv(index=False).encode("utf-8-sig"),
                               f"DRT시뮬_30회_{tag}.csv", "text/csv", icon=":material/download:", key="dl_reps")
            st.download_button("노선별 통계", rt_out.to_csv(index=False).encode("utf-8-sig"),
                               f"DRT시뮬_노선별_{tag}.csv", "text/csv", icon=":material/download:", key="dl_routes")
            st.download_button("1회 재생 이벤트", ev.drop(columns=["초"]).to_csv(index=False).encode("utf-8-sig"),
                               f"DRT시뮬_1회재생_{tag}.csv", "text/csv", icon=":material/download:", key="dl_events")
    with st.expander("가정", icon=":material/rule:"):
        st.markdown(
            "- 운행: 환승역 트램 출발 - 여유 - 계획 차내시간에 첫 정류장 출발. 차량이 돌아와 있을 때만 그 트램에 맞춘 운행을 넣음\n"
            "- 차내시간(차에 타고 있는 시간) = 도로 경로 모형(OSRM) 주행시간 × 노선별 시간대 혼잡계수"
            "(평소 속도 KTDB 2024, 혼잡 속도 VIEW-T) + 중간 정차 1분, "
            "운행마다 '운행 변동'만큼 무작위로 흔들림(기본 ±20%: 신호·승하차·돌발 상황 대신). ±10%는 이상적 조건이라 "
            "환승 성공률이 거의 100%로 나오는 상한값. 늦게 돌아오면 다음 운행도 늦게 출발\n"
            f"- 환승 1분, 종점 방향 전환 {sim.TURNAROUND_MIN:g}분, 정원 11인승, 승객은 먼저 오는 차에 빈자리가 있으면 탑승\n"
            f"- 수요: 트램역 {sim.TRAM_WALK_OK_M}m 밖 인구만, 환승역 {sim.STATION_NEAR_M}m 안 정류장(D04·V08)은 "
            "역까지 바로 걸어간다고 보고 타는 곳에서 뺌\n"
            "- 트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값, 정류장 좌표는 현장 확인 전 후보 위치. "
            "R03 첫 정류장은 위례순환로 인근, R04 첫 정류장은 31단지 동쪽 도로 인근\n"
            "- 표의 ± 는 30번 반복 사이의 표준편차, 지도 재생은 그중 첫 번째")



def render_search(search):
    section("운영 대안 비교", f"{search['evaluated']}개 조건 · 같은 수요와 난수 · 조건마다 {REPS}번")
    base, best = search["baseline"], search["best"]
    if best["meets_target"]:
        st.success("목표 충족 · 총 차량 대수를 우선해 추천했습니다.")
    elif best["success"] is None:
        st.warning("탑승 표본이 없어 목표 충족 여부를 평가할 수 없습니다.")
    else:
        st.warning("탐색 범위에서 두 목표를 모두 충족한 조건이 없습니다. 가장 근접한 조건을 표시합니다.")
    rows = [base] + [row for row in search["rows"] if row is not base]
    comparison = pd.DataFrame([{
        "구분": "현재" if row is base else (
            ("추천" if row["meets_target"] else "가장 근접") if row is best else "대안"),
        "차량 배정": fleet_label(row["vehicles"]), "여유(분)": row["buffer_min"],
        "시간표 가정": router.speed_label(row["plan_day"]), "환승 성공": fmt(row["success"], ".1%"),
        "대기(분)": fmt(row["wait"], ".1f"), "환승 실패(명)": round(row["transfer_failures"], 1),
        "못 탄 승객(명)": round(row["unserved"], 1),
        "목표": ("충족" if row["meets_target"] else "미충족") if row["success"] is not None else "평가 불가"
    } for row in rows])
    st.dataframe(comparison, hide_index=True, height=min(245, 36 + len(rows) * 35))
    st.download_button("운영 대안 비교표", comparison.to_csv(index=False).encode("utf-8-sig"),
                       "DRT_운영대안.csv", "text/csv")
