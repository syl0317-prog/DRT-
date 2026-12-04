"""DRT 시뮬레이션 모드: 오른쪽에서 조건을 고르고 30회 반복 실행, 왼쪽 지도에서 1회 운행을 재생."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

import sim
import webdata as w
from views.common import DRT_HEX, MAP_H, scroll_panel, CENTER, ZOOM, TRAM

PLAYER = Path(__file__).resolve().parents[1] / "sim_player.html"
WINDOWS = {"출근 07~09시": (7, 9), "퇴근 17~19시": (17, 19)}
REPS = 30


@st.cache_resource(show_spinner="시뮬레이션 입력을 준비하는 중…")
def inputs():
    return sim.load_inputs()


@st.cache_data(show_spinner=False, max_entries=30)
def simulate(window, day, plan_day, buffer_min, vehicles, capacity, source, rate):
    inp = inputs()
    demand = sim.smartcard_demand(inp, rate) if source == "스마트카드" else sim.public_demand(inp, rate)
    h0, h1 = WINDOWS[window]
    p = sim.Params(start_h=h0, end_h=h1, day=day, plan_day=plan_day, buffer_min=buffer_min,
                   vehicles={rid: vehicles for rid in inp["routes"]}, capacity=capacity, demand=demand)
    return sim.run(inp, p, reps=REPS)


@st.cache_data(show_spinner=False, max_entries=4)
def tram_tracks(h0, h1):
    return sim.tram_tracks(h0 * 3600, h1 * 3600)


def player_html(res, window) -> str:
    inp = inputs()
    h0, h1 = WINDOWS[window]
    rec = res["record"]
    veh = {}
    for v in rec["vehicles"]:
        veh.setdefault((v["route"], v["veh"]), []).extend(v["kf"])
    routes = {rid: dict(color=DRT_HEX.get(rid, "#555"), path=r["path"], path_m=r["path_m"],
                        stops=[dict(id=s["stop_id"], name=s["name"], lat=s["lat"], lon=s["lon"]) for s in r["stops"]],
                        station=r["station"]) for rid, r in inp["routes"].items()}
    tram_stops = sorted({(round(x.lat, 6), round(x.lon, 6)) for rid in TRAM for x in w.route_stops(rid).itertuples()})
    data = dict(
        height=MAP_H, center=CENTER, zoom=ZOOM, t0=h0 * 3600, t1=h1 * 3600, dongs=w.load_dongs(),
        tramLines=[dict(path=w.route_path(rid), color=c) for rid, (c, _) in TRAM.items()],
        tramStops=[list(x) for x in tram_stops], routes=routes,
        vehicles=[dict(route=k[0], veh=k[1], kf=sorted(v)) for k, v in veh.items()],
        queues=rec["queues"], transfers=rec["transfers"], trams=tram_tracks(h0, h1))
    return PLAYER.read_text(encoding="utf-8").replace("__DATA__", json.dumps(data, ensure_ascii=False))


def run():
    try:
        inputs()
    except w.MissingData as exc:
        st.error(str(exc), icon=":material/error:")
        return []
    has_sc = sim.smartcard_demand(inputs(), 0.3) is not None

    with scroll_panel():
        st.caption("R01~R04 DRT가 트램 출발에 맞춰 운행할 때 승객 대기·환승을 30회 반복 시뮬레이션합니다. "
                   "지도는 그중 1회를 재생합니다.")
        with st.form("sim_form", border=True):
            window = st.segmented_control("시간대", list(WINDOWS), default=list(WINDOWS)[0], key="sim_window")
            c1, c2 = st.columns(2)
            day = c1.segmented_control("실제 도로", ["보통 날", "느린 날"], default="보통 날", key="sim_day",
                                       help="보통 날 = KTDB 2024 중앙값, 느린 날 = VIEW-T 하위 15% 속도")
            plan_day = c2.segmented_control("시간표 기준", ["보통 날", "느린 날"], default="보통 날", key="sim_plan",
                                            help="DRT 시간표를 어떤 속도로 짰는지. 느린 날로 짜면 운행 횟수는 줄지만 덜 늦습니다.")
            c3, c4 = st.columns(2)
            buffer_min = c3.slider("환승 여유(분)", 1.0, 10.0, 3.0, 0.5, key="sim_buffer")
            vehicles = c4.slider("노선당 차량(대)", 1, 3, 1, key="sim_veh")
            sources = ["공개 추정"] + (["스마트카드"] if has_sc else [])
            source = st.segmented_control("수요", sources, default="공개 추정", key="sim_source",
                                          help="공개 추정 = 정류장 400m 안 인구(트램역 400m 밖) × 하루 2통행 × 이용률 × 위례 출발 시간대 비중. "
                                               "스마트카드 = 노선별 트램역행 잠재 수요 × 전환율 (외부 공유 금지, 원본 있는 컴퓨터에서만)")
            if source == "스마트카드":
                rate = st.slider("DRT 전환율", 0.1, 0.6, 0.3, 0.05, format="%.2f", key="sim_share")
            else:
                rate = st.slider("DRT 이용률 (인구 1인 하루 통행 중)", 0.001, 0.010, 0.004, 0.001, format="%.3f", key="sim_rate")
            st.form_submit_button(f"시뮬레이션 실행 ({REPS}회)", type="primary", icon=":material/play_arrow:", width="stretch")

        args = (window or list(WINDOWS)[0], day or "보통 날", plan_day or "보통 날", float(buffer_min), int(vehicles), 11,
                source or "공개 추정", float(rate))
        with st.spinner("시뮬레이션 중…"):
            res = simulate(*args)
        m = res["mean"]
        with st.container(horizontal=True):
            st.metric("트램 환승 성공", f"{m['환승성공률']:.0%}", delta=f"±{res['ci_success']:.0%} (95%)", delta_color="off", border=True,
                      help="DRT 로 환승역에 가서 계획한 트램(또는 앞차)을 탄 승객 비율")
            st.metric("정류장 평균 대기", f"{m['평균대기_분']:.1f}분", border=True)
        with st.container(horizontal=True):
            st.metric("정류장→트램 출발", f"{m['트램까지_분']:.1f}분", border=True, help="정류장 도착부터 트램이 출발할 때까지")
            st.metric("트램 놓친 운행", f"{m['트램놓친_운행']:.1f}/{m['운행']:.0f}회", border=True)
        st.caption(f"승객 {m['승객']:.0f}명 (수송 {m['수송']:.0f}, 못 탄 승객 {m['미수송']:.0f}) · 만차로 한 번 이상 못 탄 승객 "
                   f"{m['만차로_놓침']:.0f}명 · 평균 재차 {m['평균재차']:.1f}명 / 정원 11")

        st.markdown("**노선별**")
        st.dataframe(res["routes"][["노선", "승객", "평균대기_분", "환승성공률", "운행", "트램놓친_운행", "평균재차"]], hide_index=True,
                     column_config={"평균대기_분": st.column_config.NumberColumn("대기(분)", format="%.1f"),
                                    "환승성공률": st.column_config.ProgressColumn("환승 성공", min_value=0, max_value=1, format="percent"),
                                    "승객": st.column_config.NumberColumn(format="%.0f"),
                                    "운행": st.column_config.NumberColumn(format="%.0f"),
                                    "트램놓친_운행": st.column_config.NumberColumn("놓친 운행", format="%.1f"),
                                    "평균재차": st.column_config.NumberColumn("재차", format="%.1f")})

        # 시나리오 비교표 (무당이 대시보드처럼 실행한 조건을 쌓아서 비교)
        hist = st.session_state.setdefault("sim_history", {})
        label = f"{args[0][:2]} · 실제 {args[1][:2]} · 계획 {args[2][:2]} · 여유 {args[3]:g}분 · 차량 {args[4]}"
        if args[6] == "스마트카드":
            label += " · 스마트카드"
        hist[label] = dict(조건=label, 환승성공=m["환승성공률"], 대기_분=round(m["평균대기_분"], 1),
                           트램까지_분=round(m["트램까지_분"], 1), 운행=round(m["운행"]), 놓친운행=round(m["트램놓친_운행"], 1))
        st.markdown("**실행한 조건 비교**")
        st.dataframe(pd.DataFrame(hist.values()), hide_index=True,
                     column_config={"환승성공": st.column_config.ProgressColumn("환승 성공", min_value=0, max_value=1, format="percent")})
        if st.button("비교표 지우기", type="tertiary", icon=":material/delete:", key="sim_clear"):
            st.session_state.sim_history = {}
            st.rerun()
        with st.expander("가정", icon=":material/rule:"):
            st.markdown(
                "- 운행: 환승역 트램 출발 - 여유 - 계획 차내시간에 첫 정류장 출발. 차량이 돌아와 있을 때만 그 트램에 맞춘 운행을 넣음\n"
                "- 차내시간 = 도로 주행(OSRM 모형) × 노선별 시간대 혼잡계수(보통 날 KTDB 2024, 느린 날 VIEW-T) + 중간 정차 1분, "
                "운행마다 ±10% 안팎 변동. 늦게 돌아오면 다음 운행도 늦게 출발\n"
                f"- 환승 1분, 회차 {sim.TURNAROUND_MIN:g}분, 정원 11인승, 승객은 먼저 오는 차에 빈자리가 있으면 탑승\n"
                "- 트램 시간표는 서울특별시 도시기반시설본부 문의 기반 가정값, 정류장 좌표는 현장 확인 전 후보 위치")

    return ("html", player_html(res, args[0]))
