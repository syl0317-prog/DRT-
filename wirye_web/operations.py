"""Bounded DRT operating comparisons using the existing simulation engine."""
from dataclasses import replace
from itertools import product
import math

import sim

ROUTES = ("R01", "R02", "R03", "R04")
REPS = 30
MAX_CANDIDATES = 48


def diagnostics(result, target_success, max_wait):
    rows = result["routes"].to_dict("records")
    for row in rows:
        issues = []
        if not math.isfinite(row["환승성공률"]):
            issues.append("탑승 표본 없음")
        elif row["환승성공률"] < target_success:
            issues.append("환승 목표 미달 · 환승 여유·시간표 검토")
        if row["평균대기_분"] > max_wait:
            issues.append("대기 목표 초과 · 증차 검토")
        if row["미수송"] > 0:
            issues.append("못 탄 승객 발생 · 증차 검토")
        row["운영 진단"] = " / ".join(issues) if issues else "목표 충족"
    return rows


def search(inp, baseline, target_success, max_wait, progress=None, baseline_result=None):
    """Cross the current and incremental fleets with buffers and both plan days."""
    if not (0 <= target_success <= 1 and 0 < max_wait <= 120):
        raise ValueError("환승 목표는 0~100%, 대기 목표는 0분 초과 120분 이하입니다.")
    fleet = tuple(baseline.vehicles[rid] for rid in ROUTES)
    fleets = [fleet]
    for i, count in enumerate(fleet):
        if count < 3:
            fleets.append(fleet[:i] + (count + 1,) + fleet[i + 1:])
    fleets.append(tuple(min(count + 1, 3) for count in fleet))
    buffers = dict.fromkeys((baseline.buffer_min, 2.0, 4.0, 6.0))
    candidates = list(product(dict.fromkeys(fleets), buffers, (baseline.plan_day,
                              "느린 날" if baseline.plan_day == "보통 날" else "보통 날")))
    rows = []
    candidates = candidates[:MAX_CANDIDATES]
    for i, (counts, buffer, day) in enumerate(candidates, 1):
        vehicles = dict(zip(ROUTES, counts))
        params = replace(baseline, vehicles=vehicles, buffer_min=buffer, plan_day=day)
        result = baseline_result if i == 1 and baseline_result is not None else sim.run(inp, params, reps=REPS, record=False)
        metrics = result["mean"]
        success, wait = metrics["환승성공률"], metrics["평균대기_분"]
        valid = math.isfinite(success) and math.isfinite(wait)
        rows.append(dict(vehicles=vehicles, fleet_total=sum(counts), buffer_min=buffer,
                         plan_day=day, success=success if valid else None, wait=wait if valid else None,
                         unserved=metrics["미수송"], transfer_failures=metrics["환승실패"],
                         meets_target=bool(valid and success >= target_success and wait <= max_wait)))
        if progress:
            progress(i, len(candidates))

    def rank(row):
        success, wait = row["success"], row["wait"]
        if success is None:
            return (2, row["fleet_total"], row["unserved"])
        if row["meets_target"]:
            return (0, row["fleet_total"], row["unserved"], wait, -success)
        gap = max(0, target_success - success) + max(0, wait / max_wait - 1)
        return (1, gap, row["unserved"], row["fleet_total"])

    ordered = sorted(rows, key=rank)
    return dict(baseline=rows[0], best=ordered[0], rows=ordered, reps=REPS,
                evaluated=len(rows), target_success=target_success, max_wait=max_wait)
