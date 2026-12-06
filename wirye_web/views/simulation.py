"""DRT 시뮬레이션 모드: 오른쪽에서 운영 조건을 고르고 30회 반복 실행, 왼쪽 운영 화면에서 1회 운행을 재생.
엔진은 sim.py (계산 로직 그대로), 이 파일은 조건 입력·결과 정리·재생 데이터 구성만 합니다."""
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import sim
import webdata as w
from views.common import CENTER, DRT_HEX, MAP_H, TRAM, ZOOM, chart, header, note, scroll_panel, section

PLAYER = Path(__file__).resolve().parents[1] / "sim_player.html"
WINDOWS = {"출근 07~09시": (7, 9), "퇴근 17~19시": (17, 19)}
REPS = 30
# 운행마다 차내시간이 흔들리는 폭. 신호·승하차·사고 같은 모형 밖 요인을 대신함
VARIATION = {"이상적 ±10%": 0.10, "현실 ±20%": 0.20, "편차 큼 ±30%": 0.30}
METRICS = ["승객", "평균대기_분", "환승성공률", "운행", "트램놓친_운행", "평균재차", "미수송"]


@st.cache_resource(show_spinner="시뮬레이션 입력을 준비하는 중…")
def inputs():
    return sim.load_inputs()


@st.cache_data(show_spinner=False, max_entries=30)
def simulate(window, day, plan_day, buffer_min, vehicles, capacity, source, rate, sigma=0.20):
    inp = inputs()
    demand = sim.smartcard_demand(inp, rate) if source == "스마트카드" else sim.public_demand(inp, rate)
    h0, h1 = WINDOWS[window]
    p = sim.Params(start_h=h0, end_h=h1, day=day, plan_day=plan_day, buffer_min=buffer_min,
                   vehicles={rid: vehicles for rid in inp["routes"]}, capacity=capacity, demand=demand,
                   trip_sigma=sigma)
    return sim.run(inp, p, reps=REPS)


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
                ev.append([kf[0], "board", f"{name} {s['name']} 탑승 {kf[2] - prev}명 (재차 {kf[2]})", kf[2] - prev, rid])
            prev = kf[2]
        if ok:
            ev.append([arr, "ok", f"{name} {r['station']['name']} 도착 · 환승 성공 {load}명 (트램 {_hm(td)}까지 {(td - arr) // 60}분 여유)", 0, rid])
        else:
            ev.append([arr, "miss", f"{name} {r['station']['name']} 도착 · 트램 {_hm(td)} 놓침 {load}명", 0, rid])
        ev.append([ret, "ret", f"{name} 회송 완료", 0, rid])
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
    scenario = (f"{args[0]} · 실제 {args[1]} · 시간표 {args[2]} 기준 · 여유 {args[3]:g}분 · 노선당 {args[4]}대 · "
                f"운행 변동 ±{args[8]:.0%} · 수요 {args[6]}")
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
    try:
        inputs()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    has_sc = sim.smartcard_demand(inputs(), 0.3) is not None

    with scroll_panel():
        header("DRT 시뮬레이션", "R01~R04 DRT가 트램 출발에 맞춰 운행할 때 승객 대기·환승을 30회 반복 계산하고, 왼쪽에서 그중 1회를 재생합니다.")
        section("운영 조건")
        with st.form("sim_form", border=False):
            window = st.segmented_control("시간대", list(WINDOWS), default=list(WINDOWS)[0], key="sim_window")
            c1, c2 = st.columns(2)
            day = c1.segmented_control("실제 도로", ["보통 날", "느린 날"], default="보통 날", key="sim_day",
                                       help="보통 날 = KTDB 2024 중앙값, 느린 날 = VIEW-T 하위 15% 속도")
            plan_day = c2.segmented_control("시간표 기준", ["보통 날", "느린 날"], default="보통 날", key="sim_plan",
                                            help="DRT 시간표를 어떤 속도로 짰는지. 느린 날로 짜면 운행 횟수는 줄지만 덜 늦습니다.")
            var = st.segmented_control("운행 변동", list(VARIATION), default="현실 ±20%", key="sim_var",
                                       help="운행마다 차내시간이 흔들리는 폭. 신호 대기·승하차 지연·돌발 상황처럼 모형에 없는 요인을 대신합니다. "
                                            "첨두 버스 차내시간은 보통 ±20~30% 흔들립니다. ±10%는 이상적 조건(상한값)")
            c3, c4 = st.columns(2)
            buffer_min = c3.slider("환승 여유(분)", 1.0, 10.0, 3.0, 0.5, key="sim_buffer")
            vehicles = c4.slider("노선당 차량(대)", 1, 3, 1, key="sim_veh")
            sources = ["공개 추정"] + (["스마트카드"] if has_sc else [])
            source = st.segmented_control("수요 자료", sources, default="공개 추정", key="sim_source",
                                          help="공개 추정 = 정류장 400m 안 인구(트램역 400m 밖) × 하루 2통행 × 이용률 × 위례 출발 시간대 비중. "
                                               "스마트카드 = 노선별 트램역행 잠재 수요 × 전환율 (외부 공유 금지, 원본 있는 컴퓨터에서만)")
            if not has_sc:
                st.caption("교통카드 수요는 이용 조건상 공개 웹에서 제외 (공개 추정 수요 사용)")
            if source == "스마트카드":
                rate = st.slider("DRT 전환율", 0.1, 0.6, 0.3, 0.05, format="%.2f", key="sim_share")
            else:
                rate = st.slider("DRT 이용률 (인구 1인 하루 통행 중)", 0.001, 0.010, 0.004, 0.001, format="%.3f", key="sim_rate")
            st.form_submit_button(f"시뮬레이션 실행 ({REPS}회 반복)", type="primary", icon=":material/play_arrow:", width="stretch")

        args = (window or list(WINDOWS)[0], day or "보통 날", plan_day or "보통 날", float(buffer_min), int(vehicles), 11,
                source or "공개 추정", float(rate), VARIATION[var or "현실 ±20%"])
        with st.spinner("시뮬레이션 중…"):
            res = simulate(*args)
        m, sd = res["mean"], res["sd"]

        section("결과", f"시뮬레이션 추정 · {REPS}회 평균 ± 표준편차 · 운행 변동 ±{args[8]:.0%}")
        if args[8] <= 0.10:
            st.html('<div class="wy-note" style="color:#B5453A">이상적 조건(운행 변동 ±10%)의 상한값입니다. '
                    '실제 운영에 가까운 값은 “현실 ±20%”로 확인하세요.</div>')
        with st.container(horizontal=True, gap="small"):
            st.metric("트램 환승 성공", f"{m['환승성공률']:.0%}", delta=f"±{sd['환승성공률']:.0%}", delta_color="off",
                      help=f"DRT 로 환승역에 가서 계획한 트램(또는 앞차)을 탄 승객 비율. 95% 신뢰구간 ±{res['ci_success']:.1%}")
            st.metric("정류장 평균 대기", f"{m['평균대기_분']:.1f}분", delta=f"±{sd['평균대기_분']:.1f}", delta_color="off")
        with st.container(horizontal=True, gap="small"):
            st.metric("정류장→트램 출발", f"{m['트램까지_분']:.1f}분", delta=f"±{sd['트램까지_분']:.1f}", delta_color="off",
                      help="정류장 도착부터 트램이 출발할 때까지")
            st.metric("트램 놓친 운행", f"{m['트램놓친_운행']:.1f}/{m['운행']:.0f}회", delta=f"±{sd['트램놓친_운행']:.1f}", delta_color="off")
        note(f"승객 {m['승객']:.0f}명 (수송 {m['수송']:.0f}, 못 탄 승객 {m['미수송']:.0f}) · 만차로 한 번 이상 못 탄 승객 "
                   f"{m['만차로_놓침']:.0f}명 · 평균 재차 {m['평균재차']:.1f}명 / 정원 11. 노선별 결과는 지도 아래 표.")

        section("노선별 트램 환승 성공률", "30회 평균 · 막대 끝 선 = ±표준편차")
        rt = res["routes"][["노선", "환승성공률"]].merge(res["routes_sd"][["노선", "환승성공률"]].rename(columns={"환승성공률": "sd"}), on="노선")
        rt["lo"], rt["hi"] = (rt["환승성공률"] - rt["sd"]).clip(0, 1), (rt["환승성공률"] + rt["sd"]).clip(0, 1)
        cs = alt.Scale(domain=list(DRT_HEX), range=list(DRT_HEX.values()))
        bars = alt.Chart(rt).mark_bar().encode(
            y=alt.Y("노선:N", title=None, sort=list(DRT_HEX)), x=alt.X("환승성공률:Q", title=None, axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("노선:N", scale=cs, legend=None), tooltip=["노선", alt.Tooltip("환승성공률:Q", format=".0%"), alt.Tooltip("sd:Q", format=".0%")])
        err = alt.Chart(rt).mark_rule(color="#1c2733").encode(y=alt.Y("노선:N", sort=list(DRT_HEX)), x="lo:Q", x2="hi:Q")
        chart(alt.layer(bars, err), height=150)

        # 30회 반복 분포 (반복마다 결과가 얼마나 흔들리는지)
        section("30회 반복 분포", "반복마다 결과가 흔들리는 정도")
        pr = res["per_rep"].reset_index(names="회차")
        pr["회차"] += 1
        base = alt.Chart(pr, height=110)
        c_ok = base.mark_bar(color="#337EAF").encode(
            x=alt.X("환승성공률:Q", bin=alt.Bin(maxbins=12), title="트램 환승 성공률", axis=alt.Axis(format="%")),
            y=alt.Y("count():Q", title="회"), tooltip=[alt.Tooltip("count():Q", title="회")])
        c_w = base.mark_bar(color="#17334C").encode(
            x=alt.X("평균대기_분:Q", bin=alt.Bin(maxbins=12), title="평균 대기(분)"), y=alt.Y("count():Q", title=None))
        chart(alt.hconcat(c_ok, c_w))

        # 시나리오 비교: 실행한 조건을 쌓아 비교
        hist = st.session_state.setdefault("sim_history", {})
        label = f"{args[0][:2]}·실제 {args[1][:2]}·계획 {args[2][:2]}·여유 {args[3]:g}·{args[4]}대·변동 ±{args[8]:.0%}·{args[7]:g}" + (" ·스마트카드" if args[6] == "스마트카드" else "")
        hist[label] = dict(조건=label, 환승성공=m["환승성공률"], 대기_분=round(m["평균대기_분"], 1),
                           트램까지_분=round(m["트램까지_분"], 1), 놓친운행=round(m["트램놓친_운행"], 1))
        section("시나리오 비교", "실행한 조건이 쌓임")
        if st.button("지우기", type="tertiary", icon=":material/delete:", key="sim_clear"):
            st.session_state.sim_history = {}
            st.rerun()
        hdf = pd.DataFrame(hist.values())
        hdf["번호"] = [f"S{i + 1}" for i in range(len(hdf))]
        chart(alt.Chart(hdf, height=max(60, 24 * len(hdf))).mark_bar(color="#337EAF").encode(
            y=alt.Y("번호:N", sort=None, title=None), x=alt.X("환승성공:Q", title="트램 환승 성공률", axis=alt.Axis(format="%"),
                                                           scale=alt.Scale(domain=[0, 1])),
            tooltip=["조건", alt.Tooltip("환승성공:Q", format=".0%"), "대기_분", "놓친운행"]))
        st.dataframe(hdf[["번호", "조건", "환승성공", "대기_분", "트램까지_분", "놓친운행"]], hide_index=True, height=min(36 + 35 * len(hist), 220),
                     column_config={"환승성공": st.column_config.ProgressColumn("환승 성공", min_value=0, max_value=1, format="percent"),
                                    "대기_분": st.column_config.NumberColumn("대기(분)"),
                                    "트램까지_분": st.column_config.NumberColumn("트램까지(분)"),
                                    "놓친운행": st.column_config.NumberColumn("놓친 운행")})
        section("결과 저장 (CSV)", "UTF-8, 엑셀에서 바로 열림")
        tag = f"{args[0][:2]}_{args[1][:2]}_{args[2][:2]}_여유{args[3]:g}_{args[4]}대_변동{args[8] * 100:.0f}"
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
        if hist:
            st.download_button("시나리오 비교표", hdf.to_csv(index=False).encode("utf-8-sig"), "DRT시뮬_시나리오비교.csv",
                               "text/csv", icon=":material/download:", key="dl_hist", type="tertiary")
        note("시뮬레이션 추정값입니다. '30회 반복'·'노선별 통계'는 반복 통계, '1회 재생 이벤트'는 지도에 재생되는 첫 회의 기록입니다.")
        with st.expander("가정", icon=":material/rule:"):
            st.markdown(
                "- 운행: 환승역 트램 출발 - 여유 - 계획 차내시간에 첫 정류장 출발. 차량이 돌아와 있을 때만 그 트램에 맞춘 운행을 넣음\n"
                "- 차내시간 = 도로 주행(OSRM 모형) × 노선별 시간대 혼잡계수(보통 날 KTDB 2024, 느린 날 VIEW-T) + 중간 정차 1분, "
                "운행마다 '운행 변동'만큼 무작위로 흔들림(기본 ±20%: 신호·승하차·돌발 상황 대신). ±10%는 이상적 조건이라 "
                "환승 성공률이 거의 100%로 나오는 상한값. 늦게 돌아오면 다음 운행도 늦게 출발\n"
                f"- 환승 1분, 회차 {sim.TURNAROUND_MIN:g}분, 정원 11인승, 승객은 먼저 오는 차에 빈자리가 있으면 탑승\n"
                f"- 수요: 트램역 {sim.TRAM_WALK_OK_M}m 밖 인구만, 환승역 {sim.STATION_NEAR_M}m 안 정류장(D04·V08)은 "
                "역까지 바로 걸어간다고 보고 타는 곳에서 뺌\n"
                "- 트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값, 정류장 좌표는 현장 확인 전 후보 위치. "
                "R03·R04 첫 정류장은 단지 밖 공공도로(위례서이로, 31단지 동쪽 도로)로 옮김\n"
                "- 표의 ± 는 30회 반복 사이의 표준편차, 지도 재생은 그중 첫 회")

    return ("html", player_html(res, args))
