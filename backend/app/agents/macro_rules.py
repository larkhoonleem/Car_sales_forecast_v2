"""Executable checks for the market-data rules: H3, H4, H6, H9, H12, H14 and H15-H19.

Each check reads observed data only (sales actuals, data/signals series, the calendar, the ontology),
never stage 1 forecasts. It returns the usual verdict fields plus `by_month` (effect in % per forecast
month = the (a) measured size) and `measured_basis` (how it was measured).

How (a) is measured for a macro driver (H9, H15, H17-H19, and the paths of H16):
  y  the market's response: the year-on-year % change of all new-car registrations ("market"), or of
     the BEV share of registrations ("ev_share") — Ember data for the target's market (US; Europe =
     EU+EFTA+UK countries)
  x  the driver, transformed (year-on-year %, 12-month difference, or level minus a norm), lagged
  b  ordinary least squares of y on x over 2015..cutoff, leaving out months inside policy event windows
     of that market (tax-credit ends, bonus cuts), so the estimate is not driven by them
  size  b × x_now: the change versus a year earlier that the driver's current value has gone with in
     the past. It fires when x_now is at least half a standard deviation away from its 5-year mean.
  If b has the opposite sign to the hypothesis, the rule is reported but its size is 0.
Synthetic inputs (source SYNTHETIC: days_supply, incentive_per_unit, backorder_index) are marked
`synthetic` and stage 3 gives them no size until real data replaces them.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from statistics import mean, pstdev
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
REGION = ROOT / "data/sales/region_monthly.csv"
EUROPE = ROOT / "data/sales/europe_bev_monthly.csv"
SYNTHETIC = "SYNTHETIC"


def _shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    k = y * 12 + m - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def _months(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = _shift(m, 1)
    return out


@lru_cache(maxsize=2)
def _region(stamp: tuple) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    """{market: {area: {"all": {month: units}, "bev": {month: units}}}} — US and KR from Ember; EU = each European country."""
    out: dict[str, dict[str, dict[str, dict[str, float]]]] = {"US": {}, "EU": {}, "KR": {}}
    if REGION.exists():
        for r in csv.DictReader(REGION.open(encoding="utf-8")):
            if r["area"] in ("US", "KR"):
                area = out[r["area"]].setdefault(r["area"], {"all": {}, "bev": {}})
                for k, col in (("all", "all_units"), ("bev", "bev_units")):
                    if r.get(col):
                        area[k][r["year_month"]] = float(r[col])
    if EUROPE.exists():
        for r in csv.DictReader(EUROPE.open(encoding="utf-8")):
            if r.get("all_units") and r.get("bev_units"):
                area = out["EU"].setdefault(r["country"], {"all": {}, "bev": {}})
                area["all"][r["year_month"]] = float(r["all_units"])
                area["bev"][r["year_month"]] = float(r["bev_units"])
    return out


def region() -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    return _region(tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in (REGION, EUROPE)))


# the area whose registrations stand for each market's car sales (EU: Germany, the KBA proxy)
AREA = {"US": "US", "EU": "Germany", "KR": "KR"}
AREA_NAME = {"US": "미국", "EU": "독일(유럽 대리 지표)", "KR": "한국"}


def series(kb: dict, name: str, target: str) -> dict[str, float]:
    return kb["series"].get((name, target), {})


def is_synthetic(kb: dict, name: str, target: str) -> bool:
    return kb["series_source"].get((name, target), "") == SYNTHETIC


# --- transforms and the response --------------------------------------------------------------

def transform(values: dict[str, float], how: str, norm: float = 0.0) -> dict[str, float]:
    out = {}
    for m, v in values.items():
        prev = values.get(_shift(m, -12))
        if how == "yoy_pct" and prev:
            out[m] = (v / prev - 1) * 100
        elif how == "diff_12" and prev is not None:
            out[m] = v - prev
        elif how == "level_minus_norm":
            out[m] = v - norm
    return out


def response(market: str, kind: str) -> dict[str, float]:
    """Year-on-year % of all registrations ("market") or of the BEV share ("ev_share"), summed over the
    areas reported in both months (so a country joining the data later does not look like growth)."""
    areas = region()[market].values()
    months = sorted({m for a in areas for m in a["all"]})
    out = {}
    for m in months:
        p = _shift(m, -12)
        both = [a for a in areas if m in a["all"] and p in a["all"] and m in a["bev"] and p in a["bev"]]
        if not both:
            continue
        all_now, all_then = sum(a["all"][m] for a in both), sum(a["all"][p] for a in both)
        bev_now, bev_then = sum(a["bev"][m] for a in both), sum(a["bev"][p] for a in both)
        if kind == "market" and all_then:
            out[m] = (all_now / all_then - 1) * 100
        elif kind == "ev_share" and all_now and all_then and bev_then:
            out[m] = ((bev_now / all_now) / (bev_then / all_then) - 1) * 100
    return out


def policy_months(kb: dict, market: str) -> set[str]:
    out = set()
    for e in kb["events"]:
        if e.get("type") in ("policy_end", "policy_change", "tariff") and e.get("market") in (None, market):
            for w in (e.get("windows") or {}).values():
                out.update(_months(str(w["from"]), str(w["to"])))
            if e.get("start") and not e.get("windows"):
                out.update(_months(str(e["start"]), _shift(str(e["start"]), 2)))
    return out


def ols(x: dict[str, float], y: dict[str, float], lag: int, cutoff: str, skip: set[str]) -> dict[str, Any]:
    pairs = [(x[_shift(m, -lag)], y[m]) for m in y if "2015-01" <= m <= cutoff and _shift(m, -lag) in x and m not in skip]
    if len(pairs) < 24:
        return {"n": len(pairs), "b": None, "r": None}
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = mean(xs), mean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    if not sxx:
        return {"n": len(pairs), "b": None, "r": None}
    b = sum((a - mx) * (c - my) for a, c in zip(xs, ys)) / sxx
    syy = sum((c - my) ** 2 for c in ys)
    r = b * (sxx ** 0.5) / (syy ** 0.5) if syy else None
    return {"n": len(pairs), "b": b, "r": r}


def driver(kb: dict, market: str, cutoff: str, spec: dict) -> dict[str, Any]:
    """Size of one driver for one market: estimate b, read x_now, decide whether it fires."""
    raw = series(kb, spec["series"], market)
    if not raw:
        return {"ok": False, "detail": f"{spec['series']} ({market}) 데이터 없음"}
    x = transform(raw, spec["transform"], spec.get("norm", 0.0))
    have = [m for m in sorted(x) if m <= cutoff]
    if not have:
        return {"ok": False, "detail": f"{spec['series']} ({market}) 기준월 이전 값 없음"}
    last = have[-1]
    skip = policy_months(kb, market) if spec.get("exclude_policy", True) else set()  # a policy driver must see its own windows
    est = ols(x, response(market, spec["response"]), spec.get("lag", 1), cutoff, skip)
    recent = [x[m] for m in have[-60:]]
    mu, sd = mean(recent), pstdev(recent) or 1.0
    x_now = x[last]
    z = (x_now - mu) / sd
    b = est["b"]
    wrong_sign = b is not None and spec.get("sign") and (b > 0) != (spec["sign"] > 0)
    yoy_part = 0.0 if b is None or wrong_sign else b * x_now
    # The part not yet in recent sales: the driver's latest level against the months whose effect the
    # recent sales already carry (the `lag` months before, 3-month average). A flat driver adds nothing.
    lag = spec.get("lag", 1)
    if spec.get("step_on") == "x":  # the driver is the transformed value itself (e.g. the inflation rate)
        seen_x = [x[m] for m in (_shift(last, -lag - i) for i in range(3)) if m in x]
        step = x[last] - mean(seen_x) if seen_x else 0.0
        seen = []
    else:
        seen = [raw[m] for m in (_shift(last, -lag - i) for i in range(3)) if m in raw]
    if spec.get("step_on") == "x":
        pass
    elif seen and raw.get(last) is not None:
        base = mean(seen)
        step = (raw[last] / base - 1) * 100 if spec["transform"] == "yoy_pct" and base else raw[last] - base
    else:
        step = 0.0
    size = 0.0 if b is None or wrong_sign else b * step
    return {"ok": True, "series": spec["series"], "market": market, "last": last, "x_now": x_now, "z": z, "b": b,
            "r": est["r"], "n": est["n"], "wrong_sign": bool(wrong_sign), "size": size, "yoy_part": yoy_part, "step": step,
            "raw_now": raw.get(last),
            "transform": spec["transform"], "response": spec["response"], "lag": spec.get("lag", 1),
            # fires when the driver is outside its usual range, or its year-on-year contribution is material (±1%)
            "fires": abs(x_now) > 1e-9 and (abs(z) >= spec.get("min_z", 0.5) or abs(yoy_part) >= 1.0)}


X_TEXT = {"yoy_pct": "전년 대비 %", "diff_12": "12개월 차이", "level_minus_norm": "기준 대비 차이"}
Y_TEXT = {"market": "신차 등록 전년 대비 %", "ev_share": "BEV 비중의 전년 대비 변화 %"}


def describe(d: dict, label: str) -> str:
    if not d.get("ok"):
        return d.get("detail", "")
    b = "추정 불가" if d["b"] is None else f"{d['b']:+.2f}"
    r = "" if d["r"] is None else f", 상관 {d['r']:+.2f}"
    sign = " — 과거 데이터의 방향이 가설과 반대라 크기 0" if d["wrong_sign"] else ""
    return (f"{label}: {d['last']} {d['raw_now']:,.2f} ({X_TEXT[d['transform']]} {d['x_now']:+.2f}, 5년 평균 대비 {d['z']:+.1f}σ). "
            f"과거 관계(2015–, n={d['n']}{r}): {X_TEXT[d['transform']]} 1 → {Y_TEXT[d['response']]} {b} (시차 {d['lag']}개월){sign} "
            f"→ 전년 대비 기여 {d['yoy_part']:+.1f}%(대부분 최근 실적에 이미 반영). 최근 실적에 아직 반영되지 않은 변화 "
            f"{d['step']:+.2f}{'%' if d['transform'] == 'yoy_pct' else ''}(최근 값 vs 직전 3개월) → 추가 효과 {d['size']:+.1f}%")


def _spread(size: float, months: list[str], n: int, decay: float = 0.85) -> dict[str, float]:
    return {m: round(size * decay ** i, 1) for i, m in enumerate(months[:n])}


# --- the checks ----------------------------------------------------------------------------------

def macro(kb: dict, t: dict, cutoff: str, window: list[str], p: dict) -> dict[str, Any]:
    """H9, H15, H17, H18, H19: one or more drivers of the target's market."""
    market = t["market"]
    parts = [driver(kb, market, cutoff, spec) for spec in p["drivers"]]
    usable = [d for d in parts if d.get("ok")]
    text = " / ".join(describe(d, spec.get("label", spec["series"])) for d, spec in zip(parts, p["drivers"]))
    if not usable:
        return {"status": "not_fired", "detail": text or "데이터 없음"}
    firing = [d for d in usable if d["fires"]]
    total = sum(d["size"] for d in firing)
    if not firing:
        return {"status": "not_fired", "detail": f"동인이 평소 범위 안(5년 평균 ±0.5σ) — {text}"}
    direction = "up" if total > 0 else "down" if total < 0 else (
        "up" if sum((spec.get("sign", 1) * d["x_now"]) for d, spec in zip(parts, p["drivers"]) if d.get("ok") and d["fires"]) > 0 else "down")
    return {"status": "fired", "direction": direction, "start": f"{firing[0]['last']} 관측",
            "detail": text, "by_month": _spread(total, window, p.get("months", 6)) if total else {m: 0.0 for m in window[:p.get("months", 6)]},
            "measured_basis": text}


def conflict(kb: dict, t: dict, cutoff: str, window: list[str], p: dict) -> dict[str, Any]:
    """H16: an active war or conflict, measured through fuel prices (EV share) and consumer sentiment (market)."""
    active = [e for e in kb["events"] if e.get("type") == "conflict" and str(e["start"]) <= cutoff
              and (not e.get("end") or str(e["end"]) >= _shift(cutoff, -3))]
    if not active:
        past = [e["name"] for e in kb["events"] if e.get("type") == "conflict"]
        return {"status": "not_fired", "detail": f"진행 중인 전쟁·분쟁 없음 (과거: {', '.join(past)})"}
    e = active[-1]
    market, pre = t["market"], _shift(str(e["start"]), -1)
    out_parts, total, cumulative = [], 0.0, 0.0
    for spec in p["paths"]:
        raw = series(kb, spec["series"], market)
        last = max((m for m in raw if m <= cutoff), default=None)
        if not raw or pre not in raw or not last:
            out_parts.append(f"{spec['label']}: 데이터 없음")
            continue
        change = (raw[last] / raw[pre] - 1) * 100 if spec["transform"] == "yoy_pct" else raw[last] - raw[pre]
        est = ols(transform(raw, spec["transform"]), response(market, spec["response"]), spec.get("lag", 1), cutoff, policy_months(kb, market))
        b = est["b"]
        wrong = b is not None and (b > 0) != (spec["sign"] > 0)
        size = 0.0 if b is None or wrong else b * change
        cumulative += size
        if spec.get("counted_in"):  # this path is sized by another rule; shown, not added (no double count)
            out_parts.append(f"{spec['label']}: {pre} {raw[pre]:,.2f} → {last} {raw[last]:,.2f} ({change:+.1f}{'%' if spec['transform'] == 'yoy_pct' else ''}), "
                             f"분쟁 이후 누적 기여 {size:+.1f}% — 크기는 {spec['counted_in']}에서 반영(중복 방지)")
            continue
        recent = [raw[m] for m in (_shift(last, -1 - i) for i in range(3)) if m in raw]
        step = (raw[last] - mean(recent)) if recent else 0.0
        size_now = 0.0 if b is None or wrong else b * step
        total += size_now
        unit = "%" if spec["transform"] == "yoy_pct" else ""
        out_parts.append(f"{spec['label']}: {pre} {raw[pre]:,.2f} → {last} {raw[last]:,.2f} ({change:+.1f}{unit}), "
                         f"과거 관계 {('추정 불가' if b is None else f'{b:+.2f}')}{' (가설과 반대 → 0)' if wrong else ''}, 분쟁 이후 누적 기여 {size:+.1f}%; "
                         f"최근 실적에 아직 반영되지 않은 변화 {step:+.2f} → 추가 효과 {size_now:+.1f}%")
    detail = f"{e['name']} ({e['start']}~{e.get('end') or '진행 중'}): " + " / ".join(out_parts)
    # direction: the conflict's whole effect so far (both paths); size: only what is new and not counted elsewhere
    return {"status": "fired", "direction": "up" if cumulative > 0 else "down" if cumulative < 0 else "mixed", "event": e["id"],
            "start": f"{e['name']} ({e['start']})", "detail": detail,
            "by_month": _spread(total, window, p.get("months", 6)), "measured_basis": detail}


def selling_days(kb: dict, t: dict, cutoff: str, window: list[str], p: dict) -> dict[str, Any]:
    """H14: selling days of each forecast month vs the same month a year earlier (known from the calendar)."""
    days = series(kb, "selling_days", t["market"])
    if not days:
        return {"status": "not_fired", "detail": "판매일 데이터 없음"}
    x = transform(days, "yoy_pct")
    est = ols(x, response(t["market"], "market"), 0, cutoff, policy_months(kb, t["market"]))
    b = est["b"] if est["b"] is not None and est["b"] > 0 else p.get("default_elasticity", 0.8)
    by_month, notes = {}, []
    for m in window[:12]:
        if m in x and abs(x[m]) >= p.get("min_pct", 3):
            by_month[m] = round(b * x[m], 1)
            notes.append(f"{m} {int(days[m])}일(전년 {int(days[_shift(m, -12)])}일, {x[m]:+.1f}%)")
    basis = (f"판매일 1% → 신차 등록 {b:+.2f}% (2015–, n={est['n']}{'' if est['b'] and est['b'] > 0 else ', 추정 불가로 기본값'})")
    if not by_month:
        return {"status": "not_fired", "detail": f"향후 12개월 판매일이 전년 같은 달과 3% 넘게 다르지 않음. {basis}"}
    total = sum(by_month.values())
    detail = f"판매일 차이: {', '.join(notes)}. {basis}"
    return {"status": "fired", "direction": "up" if total > 0 else "down" if total < 0 else "mixed", "start": notes[0].split(" ")[0],
            "detail": detail, "by_month": by_month, "measured_basis": detail}


def seasonal_index(kb: dict, market: str, cutoff: str, years: int = 8) -> dict[int, float]:
    """Calendar-month seasonal index of the market's BEV registrations (US: Ember US; EU: Germany, the KBA proxy): each month
    over its centred 2×12 moving average, months whose window touches a policy window left out, median over the last
    `years` years per calendar month, scaled to average 1."""
    bev = region()[market].get(AREA[market], {}).get("bev", {})
    skip = policy_months(kb, market)
    months = sorted(m for m in bev if m <= cutoff)
    ratios: dict[int, list[float]] = {}
    lo = _shift(cutoff, -12 * years)
    for m in months:
        if m < lo:
            continue
        win = [_shift(m, k) for k in range(-6, 7)]
        if any(w not in bev for w in win) or any(w in skip for w in win):
            continue
        ma = (0.5 * bev[win[0]] + sum(bev[w] for w in win[1:-1]) + 0.5 * bev[win[-1]]) / 12
        if ma:
            ratios.setdefault(int(m[5:]), []).append(bev[m] / ma)
    si = {k: sorted(v)[len(v) // 2] for k, v in ratios.items() if len(v) >= 2}
    if len(si) < 12:
        return {}
    avg = mean(si.values())
    return {k: v / avg for k, v in si.items()}


def seasonal(kb: dict, t: dict, cutoff: str, window: list[str], p: dict) -> dict[str, Any]:
    """V_SEASON>T: the calendar month's usual level against the base months (the latest 3 actual months, whose average is
    stage 3's recent level). Effect per forecast month = index(month) ÷ mean index(base months) − 1. Each month also gets
    a reason: fewer or more selling days than usual, year-end or quarter-end effect, low or high season."""
    si = seasonal_index(kb, t["market"], cutoff)
    if not si:
        return {"status": "unobserved", "detail": "계절 지수를 낼 지역 BEV 이력 부족"}
    days = series(kb, "selling_days", t["market"])
    avg_days = {mo: mean(v for m, v in days.items() if int(m[5:]) == mo) for mo in range(1, 13)} if days else {}
    all_avg = mean(avg_days.values()) if avg_days else None
    base = [_shift(cutoff, -i) for i in (2, 1, 0)]
    ref = mean(si[int(m[5:])] for m in base)
    by_month, notes, labels = {}, [], {}
    for m in window[:12]:
        k = int(m[5:])
        eff = round((si[k] / ref - 1) * 100, 1)
        why = []
        d = days.get(m)
        if d is not None and all_avg is not None:
            if d <= all_avg - 1:
                why.append(f"판매일이 적다({int(d)}일)")
            elif d >= all_avg + 1:
                why.append(f"판매일이 많다({int(d)}일)")
        if si[k] >= 1.05:
            why.append("연말 효과" if k == 12 else "분기말 효과" if k in (3, 6, 9) else "성수기")
        elif si[k] <= 0.95:
            why.append("비수기")
        label = ", ".join(why) or "평월"
        labels[m] = {"label": label, "index": round(si[k], 3), "effect_pct": eff, "days": int(d) if d is not None else None}
        by_month[m] = eff
        notes.append(f"{m} {label}(계절 지수 {si[k]:.2f}, {eff:+.1f}%)")
    area = AREA_NAME[t["market"]]
    detail = (f"계절 보정: {'; '.join(notes[:6])}. 기준 = 최근 3개월({base[0]}–{base[-1]}) 계절 지수 평균 {ref:.2f}. "
              f"계절 지수는 {area} BEV 등록의 같은 달 비율(전후 12개월 이동평균 대비, 정책 구간 제외, 최근 8년 중앙값)")
    total = sum(by_month.values())
    return {"status": "fired", "direction": "up" if total > 0 else "down" if total < 0 else "mixed", "start": window[0],
            "detail": detail, "by_month": by_month, "measured_basis": detail, "seasonal": labels}


def supply(kb: dict, t: dict, cutoff: str, window: list[str], p: dict) -> dict[str, Any]:
    """H3 (inventory constraint), H4 (incentive cycle), H12 (backorder conversion) on brand-level supply series."""
    brand = kb["models"].get(t["model"], {}).get("brand", "")
    key = f"{t['market']}:{brand}"
    kind = p["kind"]
    ds, inc, back = (series(kb, n, key) for n in ("days_supply", "incentive_per_unit", "backorder_index"))
    need = {"inventory": ds, "incentive": inc, "backorder": back}[kind]
    if not need:
        return {"status": "not_fired", "detail": f"{key} 공급 데이터 없음"}
    synthetic = any(is_synthetic(kb, n, key) for n in ("days_supply", "incentive_per_unit", "backorder_index"))
    tag = " [합성 데이터]" if synthetic else ""
    last = max(m for m in need if m <= cutoff)
    out: dict[str, Any] = {"status": "not_fired", "synthetic": synthetic}
    if kind == "inventory":
        v = ds[last]
        if v < p.get("low", 30):
            size = -round((p["low"] - v) / p["low"] * p.get("max_effect", 15), 1)
            out.update(status="fired", direction="down", start=f"{last} 재고일수 {v:.0f}일",
                       detail=f"{key} 재고일수 {v:.0f}일 < {p['low']}일 → 재고 부족으로 판매가 수요를 밑돎{tag}", by_month=_spread(size, window, 3))
        else:
            out["detail"] = f"{key} 재고일수 {v:.0f}일 — 부족 아님(기준 {p['low']}일){tag}"
    elif kind == "incentive":
        prev = inc.get(_shift(last, -12))
        chg = (inc[last] / prev - 1) * 100 if prev else 0
        if abs(chg) >= p.get("min_change", 15):
            size = round(chg * p.get("elasticity", 0.15), 1)
            out.update(status="fired", direction="up" if chg > 0 else "down", start=f"{last} 인센티브 {chg:+.0f}% YoY",
                       detail=f"{key} 대당 인센티브 {inc[last]:,.0f} (전년 대비 {chg:+.0f}%) → 판매 {size:+.1f}% (가정 탄력성 {p.get('elasticity', 0.15)}){tag}",
                       by_month=_spread(size, window, 3))
        else:
            out["detail"] = f"{key} 대당 인센티브 전년 대비 {chg:+.0f}% — 큰 변화 없음{tag}"
    else:
        v, d_now, d_prev = back[last], ds.get(last), ds.get(_shift(last, -3))
        if v >= p.get("min_backorder", 50) and d_now is not None and d_prev is not None and d_now > d_prev:
            size = round(min(v, 100) / 100 * p.get("max_effect", 10), 1)
            out.update(status="fired", direction="up", start=f"{last} 백오더 {v:.0f}",
                       detail=f"{key} 백오더 지수 {v:.0f}, 재고일수 {d_prev:.0f}→{d_now:.0f}일 회복 → 밀린 주문이 판매로 전환{tag}",
                       by_month=_spread(size, window, 3))
        else:
            out["detail"] = f"{key} 백오더 지수 {v:.0f} — 전환 조건 아님{tag}"
    if out["status"] == "fired":
        out["measured_basis"] = out["detail"]
    return out


def launches(kb: dict, t: dict, cutoff: str, window: list[str], p: dict, segment: list[dict]) -> dict[str, Any]:
    """H6: new models launched in the target's segment (first sales month within the last months) take share."""
    months_back = p.get("months_back", 9)
    from app.agents.onto_engine import is_launch  # a series that starts with its source file is not a launch
    new = []
    for peer in segment:
        s = kb["sales"].get(peer["target"], {})
        if peer["target"] != t["target"] and s and is_launch(peer, s) and min(s) >= _shift(cutoff, -months_back + 1):
            new.append((peer, min(s)))
    s = kb["sales"].get(t["target"], {})
    if not new or not s:
        return {"status": "not_fired", "detail": f"최근 {months_back}개월 안에 출시된 같은 세그먼트 경쟁차 없음"}
    last3 = [_shift(cutoff, -i) for i in (2, 1, 0)]
    seg_now = sum(kb["sales"].get(m["target"], {}).get(x, 0) for m in segment for x in last3)
    new_now = sum(kb["sales"][peer["target"]].get(x, 0) for peer, _ in new for x in last3)
    if not seg_now:
        return {"status": "not_fired", "detail": "세그먼트 판매 없음"}
    share_new = new_now / seg_now * 100
    size = -round(share_new * p.get("pass_through", 0.5), 1)
    names = ", ".join(f"{peer['label'].split(' (')[0]}({first} 출시)" for peer, first in new)
    detail = (f"같은 세그먼트 신차 {names}가 최근 3개월 세그먼트 판매의 {share_new:.1f}%를 차지 → "
              f"이 차종 판매 {size:+.1f}% (신차 점유의 {p.get('pass_through', 0.5):.0%}가 기존 차종에서 온다고 가정)")
    return {"status": "fired", "direction": "down", "start": names, "detail": detail,
            "by_month": _spread(size, window, 6, 1.0), "measured_basis": detail}
