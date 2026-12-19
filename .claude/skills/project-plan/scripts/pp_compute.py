# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
pp_compute - risk scoring, contingency, weekly load and pricing.

Stage 2 of the project-plan pipeline: validated data -> computed model.
Pure functions: no file access, no clock (R19). The only inputs are the
data file values, so the same file always gives the same numbers.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

from pp_model import ProjectPlanError, scale

EPS = 1e-9  # guards round() against binary floating-point ties


def r1(x: float) -> float:
    """Round to one decimal, halves away from zero (percentages and $/h only, never hours)."""
    return math.floor(abs(x) * 10 + 0.5 + EPS) / 10 * (1 if x >= 0 else -1)


def bill_up(hours: float, increment: float) -> float:
    """
    --------------------------------------------------------------------------
    Purpose:
        Round billed hours UP to the next billing increment.

    Details:
        A started increment is billed whole, from its first minute: with a
        quarter-hour increment, 10.4 h becomes 10.5 h and 10.0 h stays 10.0 h.

    Inputs:
        hours (float): computed hours, zero or positive.
        increment (float): cost.billing_increment_hours.

    Outputs:
        billed (float): the smallest multiple of the increment >= hours.
    --------------------------------------------------------------------------
    """
    return round(math.ceil(hours / increment - EPS) * increment, 6)


def nearest_increment(hours: float, increment: float) -> float:
    """Round an indicator (weekly peak, capacity) to the nearest increment, halves up."""
    return round(math.floor(hours / increment + 0.5 + EPS) * increment, 6)


def hsum(values) -> float:
    """
    Sum hours that are multiples of the increment. A quarter is a power of two,
    so the float sum is exact; the final round only removes formatting noise.
    """
    return round(sum(values), 6)


def apportion(raw: list[float], total: float, increment: float) -> list[float]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Split a billed total into increments over several periods, keeping
        the periods proportional to their raw share and their sum exact.

    Details:
        Largest-remainder method: every period gets the floor of its raw
        share in increments, then the increments left go to the largest
        fractional parts, ties to the earlier period. The returned values
        always add up to `total`, so a table of sessions sums to the total.

    Inputs:
        raw (list[float]): unrounded hours per period (e.g. per session).
        total (float): billed total, a multiple of the increment.
        increment (float): cost.billing_increment_hours.

    Outputs:
        parts (list[float]): one multiple of the increment per period.

    Raises:
        ProjectPlanError: the total is not a multiple of the increment.
    --------------------------------------------------------------------------
    """
    units_total = total / increment
    if abs(units_total - round(units_total)) > 1e-6:
        raise ProjectPlanError(f"total {total} h is not a multiple of the billing increment {increment} h")
    units_total = round(units_total)
    scale = units_total / sum(raw) if sum(raw) > 0 else 0.0
    exact = [r * scale for r in raw]
    units = [math.floor(e + EPS) for e in exact]
    left = units_total - sum(units)
    order = sorted(range(len(raw)), key=lambda i: (-(exact[i] - units[i]), i))
    for i in order[:left]:
        units[i] += 1
    return [round(u * increment, 6) for u in units]


def level_of(score: int, levels: list[dict]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return the risk level band holding a likelihood x impact score.

    Details:
        The colour of a matrix cell is derived from this score and never from
        the cell position, which removes the mirrored-grid defect of hand-drawn
        heat maps (a "negligible impact, almost certain" cell drawn critical).

    Inputs:
        score (int): likelihood x impact, 1..25.
        levels (list[dict]): risk_model.levels, contiguous bands.

    Outputs:
        level (dict): the matching band.

    Raises:
        ProjectPlanError: no band holds the score.
    --------------------------------------------------------------------------
    """
    for level in levels:  # bands are config-shaped, the score just has to fall in one
        if level["min"] <= score <= level["max"]: 
            return level
    raise ProjectPlanError(f"no risk level covers score {score}")


def risk_rows(data: dict) -> list[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Score every risk before and after mitigation.

    Inputs:
        data (dict): validated data.

    Outputs:
        rows (list[dict]): one row per risk with scores, levels, the tasks it
            touches and the score reduction in percent.
    --------------------------------------------------------------------------
    """
    levels = data["risk_model"]["levels"]
    touched: dict[str, list[str]] = {r["id"]: [] for r in data["risks"]}
    for task in data["tasks"]:
        for rid in task["risks"]:
            touched[rid].append(task["id"])
    rows = []
    for risk in data["risks"]:
        sb = risk["before"]["L"] * risk["before"]["I"]
        sa = risk["after"]["L"] * risk["after"]["I"]
        rows.append({
            **risk,
            "score_before": sb,
            "score_after": sa,
            "level_before": level_of(sb, levels),
            "level_after": level_of(sa, levels),
            "reduction_pct": r1(100.0 * (sb - sa) / sb),
            "tasks": touched[risk["id"]],
        })
    return rows


def task_rows(data: dict, risks: list[dict]) -> list[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Compute mitigation and contingency hours for every task.

    Details:
        Contingency = base hours x share of the HIGHEST level among the task's
        risks (before, then after mitigation), rounded UP to the billing
        increment (bill_up). Taking the maximum instead of a sum avoids
        counting the same uncertainty twice when two risks touch one task.
        Mitigation hours of a risk are planned work added to its host task.
        A task with no risk carries no contingency. Every value of a row is a
        multiple of the increment, so the totals add up exactly.

    Inputs:
        data (dict): validated data.
        risks (list[dict]): output of risk_rows().

    Outputs:
        rows (list[dict]): one row per task with base, mitigation,
            contingency before/after and totals before/after.
    --------------------------------------------------------------------------
    """
    inc = data["cost"]["billing_increment_hours"]
    by_id = {r["id"]: r for r in risks}
    mitig: dict[str, float] = {}
    for risk in risks:
        mitig[risk["host"]] = mitig.get(risk["host"], 0.0) + risk["mitigation_hours"]
    rows = []
    for task in data["tasks"]:
        attached = [by_id[rid] for rid in task["risks"]]
        lb = max((r["level_before"] for r in attached), key=lambda lv: lv["min"], default=None)
        la = max((r["level_after"] for r in attached), key=lambda lv: lv["min"], default=None)
        base = float(task["hours"])
        cb = bill_up(base * lb["contingency"], inc) if lb else 0.0
        ca = bill_up(base * la["contingency"], inc) if la else 0.0
        m = float(mitig.get(task["id"], 0.0))
        rows.append({
            **task,
            "base": base,
            "mitigation": m,
            "level_before": lb,
            "level_after": la,
            "cont_before": cb,
            "cont_after": ca,
            "total_before": hsum([base, cb]),
            "total_after": hsum([base, m, ca]),
        })
    return rows


def lot_rows(data: dict, tasks: list[dict]) -> list[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Sum hours per lot and place each lot's buffer (critical-chain style).

    Details:
        Buffer length in weeks = ceil(contingency after mitigation of the lot /
        buffers.weekly_capacity_hours). It starts the week after the lot's
        buffer_after task, or after its latest-ending task by default.

    Inputs:
        data (dict): validated data.
        tasks (list[dict]): output of task_rows().

    Outputs:
        rows (list[dict]): one row per lot with totals and buffer window.

    Raises:
        ProjectPlanError: a buffer would end after the last calendar week.
    --------------------------------------------------------------------------
    """
    cap = data["buffers"]["weekly_capacity_hours"]
    weeks = data["calendar"]["weeks"]
    rows = []
    for lot in data["lots"]:
        own = [t for t in tasks if t["lot"] == lot["id"]]
        cont = hsum(t["cont_after"] for t in own)
        anchor = lot.get("buffer_after")
        last = next(t["end"] for t in own if t["id"] == anchor) if anchor else max(t["end"] for t in own)
        length = max(1, math.ceil(cont / cap - EPS)) if cont > 0 else 0
        start, end = last + 1, last + length
        if length and end > weeks:
            raise ProjectPlanError(f"buffer of lot {lot['id']} ends at week {end}, after week {weeks}")
        rows.append({
            **lot,
            "tasks": [t["id"] for t in own],
            "base": hsum(t["base"] for t in own),
            "mitigation": hsum(t["mitigation"] for t in own),
            "cont_before": hsum(t["cont_before"] for t in own),
            "cont_after": cont,
            "total_after": hsum(t["total_after"] for t in own),
            "buffer_start": start,
            "buffer_end": end,
            "buffer_weeks": length,
            "span_start": min(t["start"] for t in own),
            "span_end": max([t["end"] for t in own] + ([end] if length else [])),
        })
    return rows


def weekly_load(data: dict, tasks: list[dict], lots: list[dict]) -> list[float]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Spread planned hours over the calendar, week by week.

    Details:
        Base plus mitigation hours of a task are spread evenly over its window.
        Contingency hours of a lot are spread over its buffer window.

    Inputs:
        data (dict): validated data.
        tasks (list[dict]): output of task_rows().
        lots (list[dict]): output of lot_rows().

    Outputs:
        load (list[float]): hours per week, index 0 = week 1.
    --------------------------------------------------------------------------
    """
    load = [0.0] * data["calendar"]["weeks"]
    for t in tasks:
        n = t["end"] - t["start"] + 1
        for w in range(t["start"], t["end"] + 1):
            load[w - 1] += (t["base"] + t["mitigation"]) / n
    for lot in lots:
        if lot["buffer_weeks"]:
            for w in range(lot["buffer_start"], lot["buffer_end"] + 1):
                load[w - 1] += lot["cont_after"] / lot["buffer_weeks"]
    return load


def best_banks(hours: float, bank_hours: float, price: float, rate: float, max_banks: int) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Choose the number of hour banks that minimises the cost of a workload.

    Details:
        Cost C(k) = price * k + rate * max(0, hours - bank_hours * k) for
        k = 0..max_banks. A bank is worth buying for a remainder longer than
        price / rate hours. Ties keep the smaller k.

    Inputs:
        hours (float): hours to deliver.
        bank_hours (float): hours in one bank.
        price (float): price of one bank.
        rate (float): blended hourly rate.
        max_banks (int): most banks allowed (session cap).

    Outputs:
        choice (dict): banks, bank_hours_used, blended_hours, cost.
    --------------------------------------------------------------------------
    """
    best = None
    for k in range(0, int(max_banks) + 1):
        blended = max(0.0, hours - bank_hours * k)
        cost = price * k + rate * blended
        if best is None or cost < best["cost"] - EPS:
            best = {"banks": k, "bank_hours_used": min(hours, bank_hours * k),
                    "blended_hours": round(blended, 6), "cost": round(cost)}
    return best


def sessions_cost(data: dict, load: list[float], total_hours: float) -> list[dict]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Price each teaching session with the cheapest mix of banks and
        blended hours, under the per-session bank cap.

    Details:
        The weekly load spreads a task evenly over its window, so a session's
        raw hours are fractional. They are turned into billing increments by
        apportion(), which keeps the session hours adding up exactly to the
        billed total. The weekly peak is an indicator, rounded up.

    Inputs:
        data (dict): validated data.
        load (list[float]): output of weekly_load().
        total_hours (float): billed total after mitigation.

    Outputs:
        rows (list[dict]): one row per session with hours, peak week, banks,
            blended hours and cost.
    --------------------------------------------------------------------------
    """
    bank = data["cost"]["bank"]
    rate = data["cost"]["blended"]["rate"]
    inc = data["cost"]["billing_increment_hours"]
    sessions = data["calendar"]["sessions"]
    parts = [load[s["start_week"] - 1: s["end_week"]] for s in sessions]
    billed = apportion([sum(p) for p in parts], total_hours, inc)
    rows = []
    for s, part, hours in zip(sessions, parts, billed):
        choice = best_banks(hours, bank["hours"], bank["price"], rate, bank["max_per_session"])
        rows.append({**s, "hours": hours, "peak_week": bill_up(max(part), inc), **choice})
    return rows


def pricing(data: dict, total_hours: float, sessions: list[dict]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Compare the two pricing methods and the per-session hybrid.

    Details:
        method1: banks only, ceil(N / bank hours), professor alone, so the
            calendar is N divided by the bank capacity per week.
        method2: blended rate only, three part-time people in parallel.
        unconstrained: best_banks() over the whole project without session cap.
        hybrid: sum of sessions_cost(), the recommended minimum under the cap.

    Inputs:
        data (dict): validated data.
        total_hours (float): total hours after mitigation.
        sessions (list[dict]): output of sessions_cost().

    Outputs:
        result (dict): one entry per scenario plus the break-even remainder.
    --------------------------------------------------------------------------
    """
    bank = data["cost"]["bank"]
    blended = data["cost"]["blended"]
    n_sessions = len(data["calendar"]["sessions"])
    weeks = data["calendar"]["weeks"]
    bank_cap_week = bank["max_per_session"] * bank["hours"] * n_sessions / weeks
    team_week = blended["people"] * blended["hours_per_week_each"]
    k1 = math.ceil(total_hours / bank["hours"] - EPS)
    m1 = {"banks": k1, "blended_hours": 0.0, "cost": round(bank["price"] * k1),
          "weeks": math.ceil(total_hours / bank_cap_week - EPS),
          "fits_sessions": k1 <= bank["max_per_session"] * n_sessions}
    inc = data["cost"]["billing_increment_hours"]
    m2 = {"banks": 0, "blended_hours": total_hours, "cost": round(blended["rate"] * total_hours),
          "weeks": math.ceil(total_hours / team_week - EPS), "fits_sessions": True}
    free = best_banks(total_hours, bank["hours"], bank["price"], blended["rate"], k1)
    hyb = {"banks": sum(s["banks"] for s in sessions),
           "blended_hours": hsum(s["blended_hours"] for s in sessions),
           "cost": sum(s["cost"] for s in sessions), "weeks": weeks, "fits_sessions": True}
    for scen in (m1, m2, hyb):
        scen["rate_equiv"] = r1(scen["cost"] / total_hours)
    return {
        "method1": m1, "method2": m2, "unconstrained": free, "hybrid": hyb,
        "breakeven_hours": bill_up(bank["price"] / blended["rate"], inc),
        "bank_rate": r1(bank["price"] / bank["hours"]),
        "bank_capacity_week": nearest_increment(bank_cap_week, inc),
        "team_capacity_week": nearest_increment(team_week, inc),
    }


def assessment(data: dict, risks: list[dict]) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Global project score before and after mitigation (slide 14 model).

    Details:
        Category A = max x (1 - mean risk score / 25). Other categories =
        max x rating / 5. Grade from risk_model.grades, first threshold met.

    Inputs:
        data (dict): validated data.
        risks (list[dict]): output of risk_rows().

    Outputs:
        result (dict): rows per category, totals, percentages and grades.
    --------------------------------------------------------------------------
    """
    s = scale()
    full = s * s
    mean_b = sum(r["score_before"] for r in risks) / len(risks)
    mean_a = sum(r["score_after"] for r in risks) / len(risks)
    rows = []
    for cat in data["assessment"]["categories"]:
        if cat.get("from_risks"):
            b = cat["max"] * (1 - mean_b / full)
            a = cat["max"] * (1 - mean_a / full)
        else:
            b = cat["max"] * cat["before"] / s
            a = cat["max"] * cat["after"] / s
        rows.append({**cat, "score_before": round(b, 2), "score_after": round(a, 2),
                     "pct_before": r1(100 * b / cat["max"]), "pct_after": r1(100 * a / cat["max"])})
    total_max = sum(c["max"] for c in rows)
    tb = sum(c["score_before"] for c in rows)
    ta = sum(c["score_after"] for c in rows)

    def grade(pct: float) -> str:
        for g in sorted(data["risk_model"]["grades"], key=lambda g: -g["min_pct"]):
            if pct >= g["min_pct"]:
                return g["label"]
        raise ProjectPlanError("risk_model.grades must include a 0 % threshold")

    pb, pa = r1(100 * tb / total_max), r1(100 * ta / total_max)
    return {"rows": rows, "max": round(total_max, 2), "before": round(tb, 2), "after": round(ta, 2),
            "pct_before": pb, "pct_after": pa, "grade_before": grade(pb), "grade_after": grade(pa)}


def month_spans(data: dict) -> list[tuple[str, int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Group calendar weeks by the month of their Monday, for Gantt titles.

    Inputs:
        data (dict): validated data (calendar.start_monday must be a Monday).

    Outputs:
        spans (list[tuple[str, int]]): (month name, number of weeks).

    Raises:
        ProjectPlanError: start_monday is not an ISO date or not a Monday.
    --------------------------------------------------------------------------
    """
    cal = data["calendar"]
    try:
        start = date.fromisoformat(cal["start_monday"])
    except ValueError as exc:
        raise ProjectPlanError(f"calendar.start_monday is not an ISO date: {cal['start_monday']}") from exc
    if start.weekday() != 0:
        raise ProjectPlanError(f"calendar.start_monday {start} is not a Monday")
    spans: list[list] = []
    for i in range(cal["weeks"]):
        d = start + timedelta(weeks=i)
        key = (d.year, d.month)
        if spans and spans[-1][0] == key:
            spans[-1][1] += 1
        else:
            spans.append([key, 1])
    return [(cal["month_names"][k[1] - 1], n) for k, n in spans]


def compute(data: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run every computation and return the full model used by the renderer.

    Inputs:
        data (dict): validated data.

    Outputs:
        model (dict): data plus risks, tasks, lots, load, sessions, pricing,
            assessment, months and grand totals.
    --------------------------------------------------------------------------
    """
    risks = risk_rows(data)
    tasks = task_rows(data, risks)
    lots = lot_rows(data, tasks)
    load = weekly_load(data, tasks, lots)
    totals = {
        "base": hsum(t["base"] for t in tasks),
        "mitigation": hsum(t["mitigation"] for t in tasks),
        "cont_before": hsum(t["cont_before"] for t in tasks),
        "cont_after": hsum(t["cont_after"] for t in tasks),
    }
    totals["client_hours_removed"] = hsum(c["hours_removed"] for c in data.get("client_tasks", []))
    totals["improvement_hours"] = hsum(i.get("hours", 0) for i in data.get("improvements", []))
    totals["local_code_base"] = hsum(t["base"] for t in tasks if t.get("local_code"))
    totals["local_code_tasks"] = sum(1 for t in tasks if t.get("local_code"))
    # Grand totals are the sums of the task rows, the same numbers the tables print.
    totals["total_before"] = hsum(t["total_before"] for t in tasks)
    totals["total_after"] = hsum(t["total_after"] for t in tasks)
    sessions = sessions_cost(data, load, totals["total_after"])
    counts = {}
    for phase in ("before", "after"):
        counts[phase] = {lv["key"]: sum(1 for r in risks if r[f"level_{phase}"]["key"] == lv["key"])
                         for lv in data["risk_model"]["levels"]}
    return {
        "data": data, "risks": risks, "tasks": tasks, "lots": lots, "load": load,
        "sessions": sessions, "pricing": pricing(data, totals["total_after"], sessions),
        "assessment": assessment(data, risks), "months": month_spans(data),
        "totals": totals, "level_counts": counts,
    }
