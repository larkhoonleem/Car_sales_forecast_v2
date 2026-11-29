"""Stage 2 engine on the ontology map (data/ontology/map.yaml).

The map is the whole of the kinetic layer: every piece of secondary knowledge is the result of an edge.
Per target, in the order of the map's actions:
  observe / estimate   effect edges with an `elasticity` method read their source variable (macro_rules.driver):
                       the latest value, whether it is outside its usual range, the part not yet in recent sales,
                       and the past response of the component (b, n, r)
  attribute            attribution edges (into a variable) explain where the variable's change came from; they
                       never carry a size, because the variable's observed value already holds it
  propagate            each fired effect edge gives a size per forecast month to its target component
  compose              T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY as a cap) × selling days
  normalize_base       the year-ago months inside event windows (distorted comparison)
  explain_past         past turning points traced back through the same edges
  check_fit            how much of the latest market and EV-share change the elasticity edges explain
  attach_evidence      report chains and MI facts per edge: chains of the mechanisms and rule chains the edge
                       absorbs, chains whose claim matches the edge's topics, MI facts of its categories
The output (signals = fired effect paths, verdicts = every edge, packet = components, fit, conflicts, unmeasured
edges, data grades) is the material stage 3 reasons with. Nothing here reads stage 1 forecasts.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

import yaml

from app.agents import macro_rules as R
from app.agents import mi_facts
from app.agents import onto_engine as E
from app.agents.persona import month_end, shift

MAP = E.ONTO / "map.yaml"
STRENGTH = (("강", 5.0), ("중", 2.0))
GRADE_TEXT = {"official": "공식 통계", "industry": "업계 집계", "synthetic": "합성 데이터", "facts": "시장 정보 사실(MI)"}


@lru_cache(maxsize=2)
def _load(stamp: int) -> dict[str, Any]:
    m = yaml.safe_load(MAP.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in m["nodes"]}
    for e in m["edges"]:
        if e["source"] not in nodes or e["target"] not in nodes:
            raise ValueError(f"map.yaml: edge {e['id']} points at an unknown node")
    m["node"] = nodes
    m["edge"] = {e["id"]: e for e in m["edges"]}
    return m


def load() -> dict[str, Any]:
    return _load(MAP.stat().st_mtime_ns)


def node_name(m: dict, nid: str) -> str:
    return m["node"][nid]["name"]


def edge_name(m: dict, e: dict) -> str:
    return f"{node_name(m, e['source'])} → {node_name(m, e['target'])}"


# --- attach_evidence ---------------------------------------------------------------------------------

def attach_evidence(kb: dict, chains: list[dict]) -> dict[str, dict[str, Any]]:
    """Per edge: report chain ids (absorbed mechanisms' patterns, absorbed rule chains, topic matches)."""
    m = load()
    patterns = {p["id"]: p for p in kb["patterns"].get("patterns", [])}
    mech = {x["id"]: x for x in kb["graph"]["mechanisms"]}
    old_rules = {h["id"]: h for h in kb["patterns"].get("heuristics", [])}
    out = {}
    for e in m["edges"]:
        ev = e.get("evidence") or {}
        ids: list[str] = []
        for mid in ev.get("mechanisms", []):
            for pid in mech.get(mid, {}).get("pattern_ids", []):
                ids += patterns.get(pid, {}).get("chain_ids", [])
        for hid in ev.get("heuristics", []):
            ids += old_rules.get(hid, {}).get("chain_ids", [])
        direct = []
        if ev.get("topics"):
            rx = re.compile(ev["topics"], re.I)
            direct = [c["id"] for c in chains if rx.search(c["claim"])]
        ids = direct + ids  # chains whose claim names the edge's driver come first
        absorbed = [f"{pid} {patterns[pid]['name']}" for mid in ev.get("mechanisms", []) for pid in mech.get(mid, {}).get("pattern_ids", []) if pid in patterns]
        out[e["id"]] = {"chain_ids": list(dict.fromkeys(ids)), "direct": direct, "patterns": list(dict.fromkeys(absorbed)),
                        "mechanisms": ev.get("mechanisms", []), "mi_categories": ev.get("mi_categories", []), "topics": ev.get("topics", "")}
    return out


def _chain_cards(ids: list[str], chains_by_id: dict, cutoff: str, market: str, limit: int = 3, direct: list[str] | None = None) -> list[dict]:
    day = month_end(cutoff).isoformat()
    region = E.REGION.get(market, ".")
    first = set(direct or [])
    picked = sorted((chains_by_id[i] for i in ids if i in chains_by_id and chains_by_id[i]["date"] <= day
                     and (re.search(region, chains_by_id[i].get("region") or "") or chains_by_id[i]["entity"] != "industry")),
                    key=lambda c: (c["id"] in first, c["date"], c["id"]), reverse=True)
    return [{"id": c["id"], "date": c["date"], "source": c["brokerage"], "claim": c["claim"], "url": c.get("source_url", "")} for c in picked[:limit]]


# --- methods (one edge, one target) --------------------------------------------------------------------

def _spread(size: float, months: list[str], n: int, decay: float = 0.85) -> dict[str, float]:
    return {m: round(size * decay ** i, 1) for i, m in enumerate(months[:n])}


def _elastic_part(e: dict) -> dict | None:
    """The elasticity computation of an edge (its method, or the elasticity part of a combined method)."""
    if e["method"]["name"] == "elasticity":
        return e["method"]
    return next((p for p in e["method"].get("parts", []) if p["name"] == "elasticity"), None)


def _var_spec(m: dict, e: dict, method: dict | None = None) -> dict:
    v = m["node"][e["source"]]
    method = method or _elastic_part(e) or e["method"]
    return {"label": v["name"], "series": v["series"], "transform": v["transform"], "response": method["response"],
            "lag": e.get("lag", 1), "sign": e["sign"], "exclude_policy": method.get("exclude_policy", True),
            **({"step_on": v["step_on"]} if v.get("step_on") else {})}


def _run(kb: dict, m: dict, e: dict, method: dict, t: dict, cutoff: str, months: list[str], lvl: dict) -> dict[str, Any]:
    """One computation method → {status, direction, detail, by_month, ...}."""
    name = method["name"]
    win12 = months[:12]
    rule = {"id": e["id"], "check": name, "params": {k: v for k, v in method.items() if k != "name"}}
    if name == "relative_support":
        return _relative_support(kb, m, e, t, cutoff, win12)
    if name == "demand_capture":
        return capture(kb, t, cutoff, win12, method.get("persistence", 0.5))
    if name == "elasticity":
        d = R.driver(kb, t["market"], cutoff, _var_spec(m, e, method))
        text = R.describe(d, m["node"][e["source"]]["name"])
        if not d.get("ok"):
            return {"status": "unobserved", "detail": text}
        if not d["fires"]:
            return {"status": "not_fired", "detail": f"평상 범위 안(5년 평균 ±0.5σ) — {text}", "driver": d}
        direction = "up" if d["size"] > 0 else "down" if d["size"] < 0 else ("up" if e["sign"] * d["x_now"] > 0 else "down")
        return {"status": "fired", "direction": direction, "start": f"{d['last']} 관측", "detail": text,
                "by_month": _spread(d["size"], win12, 6), "driver": d, "measured": d["b"] is not None and not d["wrong_sign"]}
    if name == "policy_timing":
        affected, notes, out = {}, [], {"status": "not_fired"}
        for mo in months[:method.get("horizon_months", 24)]:
            r = E.check(kb, rule, t, cutoff, 1, {**lvl, "horizon_months": [mo], "window": [mo]})
            if r["status"] == "fired":
                affected[mo] = r["effect_pct"] if r["applied"] else 0.0
                out.update(direction=r.get("direction"), start=r.get("start"), event=r.get("event"))
                notes.append(r["detail"])
        if affected:
            return {**out, "status": "fired", "detail": "; ".join(dict.fromkeys(notes))[:600], "by_month": affected, "measured": True}
        return {"status": "not_fired", "detail": E.check(kb, rule, t, cutoff, 3, {**lvl, "horizon_months": months[:3], "window": months[:3]})["detail"]}
    if name == "supply_disruption":
        first3 = {**lvl, "horizon_months": months[:3], "window": months[:3]}
        r = E.check(kb, rule, t, cutoff, 3, first3)
        out = {k: x for k, x in r.items() if k in ("status", "detail", "direction", "start", "event")}
        affected = {}
        if r["status"] == "fired" and lvl["normalised_by"] and lvl["raw_level"]:
            pct = round((lvl["level"] / lvl["raw_level"] - 1) * 100, 1)
            affected = {mo: pct for mo in months[:3]}
            out["direction"] = "up"
            out["detail"] += f" → 차질 전 3개월 평균 {lvl['level']:,}대 vs 최근 3개월 {lvl['raw_level']:,}대: 정상화 시 {pct:+.1f}%"
        for mo in months:
            rm = E.check(kb, rule, t, cutoff, 1, {**lvl, "normalised_by": None, "horizon_months": [mo], "window": [mo]})
            if rm["applied"]:
                affected[mo] = affected.get(mo, 0) + rm["effect_pct"]
                out["status"] = "fired"
        if affected:
            out.update(by_month=affected, measured=True)
        return out
    if name == "tariff_exposure":
        r = E.check(kb, rule, t, cutoff, 3, {**lvl, "horizon_months": months[:3], "window": months[:3]})
        out = {k: x for k, x in r.items() if k in ("status", "detail", "direction", "start")}
        if r["status"] == "fired":
            out["by_month"] = {mo: 0.0 for mo in months[:3]}
        return out
    if name == "launch_ramp":
        r = E.check(kb, rule, t, cutoff, 12, {**lvl, "horizon_months": months[:3], "window": months[:3]})
        out = {k: x for k, x in r.items() if k in ("status", "detail", "direction", "start")}
        if r["status"] == "fired":
            out["by_month"] = {mo: 0.0 for mo in months[:3]}
        return out
    if name == "launch_maturity":
        r = E.check(kb, rule, t, cutoff, 12, {**lvl, "horizon_months": months[:3], "window": months[:3]})
        out = {k: x for k, x in r.items() if k in ("status", "detail", "direction", "start")}
        if r.get("applied"):
            out.update(by_month={mo: r["effect_pct"] for mo in months[:12]}, measured=True)
        return out
    if name == "segment_launch":
        r = R.launches(kb, t, cutoff, win12, rule["params"], E._segment(kb, t))
        return {**r, "measured": r["status"] == "fired"}
    if name == "supply_signal":
        return R.supply(kb, t, cutoff, win12, rule["params"])
    if name == "seasonal":
        r = R.seasonal(kb, t, cutoff, win12, rule["params"])
        return {**r, "measured": r["status"] == "fired", "per_month": True}
    if name == "selling_days":
        r = R.selling_days(kb, t, cutoff, win12, rule["params"])
        return {**r, "measured": r["status"] == "fired", "per_month": True}
    if name == "mi_evidence":
        hits = mi_facts.forward(kb, t, method["categories"], cutoff, win12, method.get("topics"), method.get("exclude"),
                                method.get("own_only", False))
        if not hits:
            return {"status": "not_fired", "detail": "이 edge의 향후 12개월 시장 정보(상승·하강) 없음"}
        v = mi_facts.verdict(hits)
        return {**v, "by_month": {mo: 0.0 for mo in v["mi_months"]}, "mi": True}
    if name == "combined":
        parts = [(p["name"], _run(kb, m, e, p, t, cutoff, months, lvl)) for p in method["parts"]]
        fired = [(n, r) for n, r in parts if r["status"] == "fired"]
        detail = " / ".join(f"[{n}] {r.get('detail', '')}" for n, r in parts if r.get("detail"))
        if not fired:
            return {"status": "not_fired", "detail": detail}
        by_month: dict[str, float] = {}
        for _, r in fired:
            for mo, v in (r.get("by_month") or {}).items():
                by_month[mo] = round(by_month.get(mo, 0) + v, 1)
        total = sum(by_month.values())
        out = {"status": "fired", "detail": detail[:900], "by_month": by_month,
               "driver": next((r["driver"] for _, r in parts if r.get("driver")), None),
               "direction": ("up" if total > 0 else "down") if total else fired[0][1].get("direction"),
               "start": fired[0][1].get("start"), "event": next((r.get("event") for _, r in fired if r.get("event")), None),
               "measured": any(r.get("measured") for _, r in fired), "synthetic": any(r.get("synthetic") for _, r in fired)}
        mi = next((r for _, r in fired if r.get("mi")), None)
        if mi:
            out.update(mi=True, mi_score=mi["mi_score"], mi_facts=mi["mi_facts"], mi_ids=mi["mi_ids"])
        return out
    raise ValueError(f"unknown method {name} on {e['id']}")


def _share_yoy(kb: dict, tid: str, market: str) -> dict[str, float]:
    """Year-on-year % of the car's share of BEV registrations in its data region (US: Ember US; EU: Germany, the KBA proxy)."""
    sales = kb["sales"].get(tid, {})
    area = "US" if market == "US" else "Germany"
    bev = R.region()[market].get(area, {}).get("bev", {})
    share = {mo: sales[mo] / bev[mo] for mo in sales if bev.get(mo)}
    return {mo: (v / share[shift(mo, -12)] - 1) * 100 for mo, v in share.items() if share.get(shift(mo, -12))}


def _relative_support(kb: dict, m: dict, e: dict, t: dict, cutoff: str, win12: list[str]) -> dict[str, Any]:
    """V_ELIG>C_SHARE: the car's purchase support minus its segment rivals' average, in currency.
    (a) is estimated by pooling every car of the market that has its own support series: share change (YoY %)
    on the change of its support gap (12-month difference). For Europe the proxy sales are German, which cannot
    show British or French eligibility, so Europe gets no (a) and is sized from (b)."""
    tid, market = t["target"], t["market"]
    own = R.series(kb, "ev_support_model", tid)
    if not own:
        return {"status": "unobserved", "detail": "이 차종의 차종별 지원 이력 없음 (MI)"}
    have = [x for x in kb["targets"] if x["market"] == market and R.series(kb, "ev_support_model", x["target"])]

    def gap(car: dict) -> dict[str, float]:
        peers = [p for p in E._segment(kb, car) if p["target"] != car["target"] and R.series(kb, "ev_support_model", p["target"])] \
            or [p for p in have if p["target"] != car["target"]]
        mine = R.series(kb, "ev_support_model", car["target"])
        out = {}
        for mo, v in mine.items():
            vals = [R.series(kb, "ev_support_model", p["target"]).get(mo) for p in peers]
            vals = [x for x in vals if x is not None]
            if vals:
                out[mo] = v - mean(vals)
        return out
    g = gap(t)
    last = max((mo for mo in g if mo <= cutoff), default=None)
    if not last:
        return {"status": "unobserved", "detail": "비교할 경쟁차 지원 이력 없음"}
    unit = "USD" if market == "US" else "EUR"
    now, before = g[last], g.get(shift(last, -12))
    text = f"경쟁차 대비 지원액 차이 {last} {now:+,.0f} {unit} (12개월 전 {before:+,.0f})" if before is not None else f"경쟁차 대비 지원액 차이 {last} {now:+,.0f} {unit}"
    b = None
    if market == "US":
        pairs = []
        for car in have:
            gx, yy = R.transform(gap(car), "diff_12"), _share_yoy(kb, car["target"], market)
            pairs += [(gx[mo], yy[mo]) for mo in yy if mo in gx and mo <= cutoff]
        if len(pairs) >= 24:
            xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
            mx, my = mean(xs), mean(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            b = sum((x - mx) * (y - my) for x, y in pairs) / sxx if sxx else None
            text += (f". 과거 관계(미국 {len(have)}개 차종 합산, n={len(pairs)}): 지원 차이 1,000 USD → 점유율 전년 대비 {b * 1000:+.1f}%"
                     + (" — 가설과 반대 방향이라 크기 0 (자격 변화가 세액공제 종료·선구매와 같은 시기에 겹침)" if b <= 0 else "")) if b is not None else ""
    else:
        text += ". 유럽은 판매가 독일 대리 지표라 영국·프랑스 자격 효과를 잴 수 없음 → (b)로 판단"
    step = now - before if before is not None else 0.0
    fires = abs(step) >= 500 or abs(now) >= 500
    if not fires:
        return {"status": "not_fired", "detail": text + " — 차이가 작고 변화 없음"}
    recent = [g[mo] for mo in (shift(last, -i) for i in (1, 2, 3)) if mo in g]
    new = now - mean(recent) if recent else 0.0  # the part not yet in recent sales
    size = round(b * new, 1) if b is not None and b > 0 else 0.0
    return {"status": "fired", "direction": "up" if (size or now) > 0 else "down", "start": f"{last} 지원 차이 {now:+,.0f} {unit}",
            "detail": text + f". 최근 3개월 이후 새 변화 {new:+,.0f} {unit} → 추가 효과 {size:+.1f}%",
            "by_month": _spread(size, win12, 6) if size else {mo: 0.0 for mo in win12[:3]}, "measured": b is not None and b > 0}


def _bev_area(market: str) -> dict[str, float]:
    """BEV registrations of the region the car's sales are counted in (US: Ember US; EU: Germany, the KBA proxy)."""
    return R.region()[market].get("US" if market == "US" else "Germany", {}).get("bev", {})


def _shock_base(kb: dict, t: dict, last: str) -> tuple[list[str], str]:
    """The 3 months before the latest EV-demand shock (a war/conflict that moved fuel prices, started in the last 12
    months), else the 3 months ending 6 months before the latest month."""
    shocks = [x for x in kb["events"] if x.get("type") == "conflict" and x.get("market") in (None, t["market"])
              and shift(last, -12) <= str(x["start"])[:7] <= last]
    if shocks:
        ev = max(shocks, key=lambda x: str(x["start"]))
        start = str(ev["start"])[:7]
        return [shift(start, -i) for i in (3, 2, 1)], f"{ev['name']} 시작({start}) 직전 3개월"
    return [shift(last, -i) for i in (8, 7, 6)], "6개월 전 3개월"


def capture(kb: dict, t: dict, cutoff: str, win12: list[str], persistence: float = 0.5) -> dict[str, Any]:
    """C_EVSHARE>C_SHARE: who took the change in EV demand. Region BEV sales and each segment car's sales, the base
    3 months (before the latest demand shock) vs the latest 3 months. A car that kept its base share of BEV sales
    would have gained share × ΔBEV; the gap to that is demand that went to rivals. The size is the part of the
    share change that recent sales do not carry yet (latest month's share vs the 3 months before), × persistence."""
    market, tid = t["market"], t["target"]
    bev, sales = _bev_area(market), kb["sales"].get(tid, {})
    last = max((mo for mo in sales if mo <= cutoff and mo in bev), default=None)
    if not last:
        return {"status": "unobserved", "detail": "이 차종 판매 또는 지역 BEV 판매 데이터 없음"}
    base, base_text = _shock_base(kb, t, last)
    recent = [shift(last, -i) for i in (2, 1, 0)]
    if not all(mo in bev for mo in base + recent):
        return {"status": "unobserved", "detail": "기준 기간의 지역 BEV 판매 데이터 없음"}
    area = "미국" if market == "US" else "독일(유럽 대리 지표)"
    bev0 = mean(bev[mo] for mo in base)

    def row(car: dict) -> dict | None:
        """One car on its own latest 3 months (a rival's data may end a month earlier), against the same base."""
        s = kb["sales"].get(car["target"], {})
        end = max((mo for mo in s if mo <= last and mo in bev), default=None)
        if not end or end < shift(last, -2):
            return None
        rec = [shift(end, -i) for i in (2, 1, 0)]
        if not all(mo in s and mo in bev for mo in rec):
            return None
        b1 = mean(bev[mo] for mo in rec)
        a0, a1 = mean(s.get(mo, 0.0) for mo in base), mean(s[mo] for mo in rec)
        d = b1 - bev0
        return {"target": car["target"], "label": car["label"], "end": end, "base": a0, "recent": a1, "delta": a1 - a0,
                "bev1": b1, "d_bev": d, "share0": a0 / bev0 * 100, "share1": a1 / b1 * 100, "fair": a0 / bev0 * d,
                "gain_share": (a1 - a0) / d * 100 if d else None, "share_last": s[end] / bev[end] * 100}
    me = row(t)
    if not me:
        return {"status": "unobserved", "detail": "최근 3개월 판매 데이터 없음"}
    rivals = [r for r in (row(x) for x in E._segment(kb, t) if x["target"] != tid) if r]
    rivals.sort(key=lambda r: -r["delta"])
    d_bev = me["d_bev"]
    pct_bev = d_bev / bev0 * 100
    period = f"{base[0]}~{base[-1]} → {shift(last, -2)}~{last}"
    head = (f"{area} BEV 판매 월평균 {bev0:,.0f} → {me['bev1']:,.0f}대 ({pct_bev:+.0f}%, {base_text} {period}). "
            f"이 차종 {me['base']:,.0f} → {me['recent']:,.0f}대 ({me['delta']:+,.0f}), BEV 점유율 {me['share0']:.1f}% → {me['share1']:.1f}%"
            f" (최신 {last} {me['share_last']:.1f}%). 점유율을 지켰다면 {me['fair']:+,.0f}대였을 변화")
    if d_bev:
        head += f"; EV 증감분 중 이 차종 몫 {me['gain_share']:+.0f}% (점유율만큼이면 {me['share0']:.1f}%)"
    gainers = [r for r in rivals if r["delta"] > 0][:3]
    if gainers and d_bev > 0:
        head += ". 증가분을 가져간 경쟁차: " + ", ".join(
            f"{r['label']} {r['delta']:+,.0f}대(증가분의 {r['gain_share']:.0f}%, 점유율 {r['share0']:.1f}→{r['share1']:.1f}%"
            + (f", ~{r['end']}" if r["end"] != last else "") + ")" for r in gainers)
    lost = me["delta"] - me["fair"]  # units per month below (or above) a share-keeping path
    share_series = {mo: sales[mo] / bev[mo] for mo in [shift(last, -i) for i in range(4)] if mo in sales and bev.get(mo)}
    prior = [share_series[mo] for mo in (shift(last, -i) for i in (1, 2, 3)) if mo in share_series]
    step = (share_series[last] / mean(prior) - 1) * 100 if prior and mean(prior) else 0.0
    out = {"capture": {"region_base": round(bev0), "region_recent": round(me["bev1"]), "region_pct": round(pct_bev, 1),
                       "own_base": round(me["base"]), "own_recent": round(me["recent"]), "own_fair": round(me["fair"]),
                       "share_base": round(me["share0"], 2), "share_recent": round(me["share1"], 2), "share_last": round(me["share_last"], 2),
                       "own_capture_pct": round(me["gain_share"], 1) if me["gain_share"] is not None else None,
                       "lost_units": round(lost), "period": period, "base_text": base_text, "area": area, "last": last,
                       "gainers": [{"label": r["label"], "delta": round(r["delta"]), "end": r["end"],
                                    "share_of_gain": round(r["gain_share"], 1) if r["gain_share"] is not None else None,
                                    "share_base": round(r["share0"], 2), "share_recent": round(r["share1"], 2)} for r in gainers],
                       "share_step_pct": round(step, 1)}}
    move3 = me["share1"] / me["share0"] - 1 if me["share0"] else 0.0
    move_last = me["share_last"] / me["share0"] - 1 if me["share0"] else 0.0
    big = abs(pct_bev) >= 5 and (abs(move3) >= 0.10 or abs(move_last) >= 0.20)
    if not big:
        out["capture"]["verdict"] = "점유율 유지"
        return {**out, "status": "not_fired", "detail": head + " — EV 수요 변화가 작거나 점유율이 유지됨(3개월 ±10%, 최신 달 ±20% 안)"}
    taken = (move_last if abs(move_last) >= 0.20 else move3) < 0
    size = round(max(-15.0, min(15.0, persistence * step)), 1) if (step < 0) == taken else 0.0  # a share move still going the same way
    verdict = "이어지지 않음 — 경쟁차가 가져감" if taken else "점유율 이상으로 이어짐"
    out["capture"]["verdict"] = ("경쟁차가 EV 수요 증가분을 가져감" if d_bev > 0 else "EV 수요 감소보다 더 크게 줄어듦") if taken else "점유율 이상으로 가져감"
    tail = (f". 판단: EV 수요 {'증가' if d_bev > 0 else '감소'}가 이 차종 판매로 {verdict}"
            f" (기준 점유율 {me['share0']:.1f}% → 최신 {me['share_last']:.1f}%, 최근 3개월 점유율 유지 경로 대비 월 {lost:+,.0f}대). "
            f"최신 달 점유율이 직전 3개월보다 {step:+.0f}% → 아직 실적에 덜 반영된 변화 × 지속률 {persistence:.0%} (±15% 상한) = {size:+.1f}%")
    return {**out, "status": "fired", "direction": "down" if taken else "up", "start": f"{last} 점유율 {me['share_last']:.1f}%",
            "detail": head + tail, "by_month": _spread(size, win12, 6) if size else {mo: 0.0 for mo in win12[:3]}, "measured": bool(size)}


def demand_trend(kb: dict, t: dict, cutoff: str) -> dict[str, Any]:
    """observe C_MARKET: is new-car demand falling? The market's actual year-on-year change over the latest months and
    the year-on-year contribution of each macro edge into C_MARKET (inflation, unemployment, sentiment, rates, prices),
    so the knowledge states which macro forces push demand down or up and how much of the actual change they explain."""
    m = load()
    actual = R.response(t["market"], "market")
    have = [mo for mo in sorted(actual) if mo <= cutoff]
    if not have:
        return {"status": "unobserved", "detail": "시장 신차 등록 데이터 없음"}
    last = have[-1]
    recent = have[-3:]
    avg = mean(actual[mo] for mo in recent)
    parts = []
    for e in m["edges"]:
        if e["kind"] != "effect" or e["target"] != "C_MARKET" or not _elastic_part(e):
            continue
        d = R.driver(kb, t["market"], last, _var_spec(m, e))
        if not d.get("ok") or d["b"] is None:
            continue
        v = m["node"][e["source"]]
        parts.append({"edge": e["id"], "name": v["name"], "last": d["last"], "raw_now": d["raw_now"], "x_now": round(d["x_now"], 2),
                      "transform": d["transform"], "yoy_part": round(d["yoy_part"], 1), "size": round(d["size"], 1),
                      "wrong_sign": d["wrong_sign"], "z": round(d["z"], 1)})
    usable = [p for p in parts if not p["wrong_sign"]]
    drag = sorted([p for p in usable if p["yoy_part"] <= -1], key=lambda p: p["yoy_part"])
    lift = sorted([p for p in usable if p["yoy_part"] >= 1], key=lambda p: -p["yoy_part"])
    macro = round(sum(p["yoy_part"] for p in usable), 1)
    area = "미국" if t["market"] == "US" else "유럽(EU+EFTA+UK)"
    trend = "감소" if avg <= -1 else "증가" if avg >= 1 else "보합"
    fmt = lambda p: f"{p['name']} {p['raw_now']:,.2f}({R.X_TEXT[p['transform']]} {p['x_now']:+.1f}) → {p['yoy_part']:+.1f}%"
    text = (f"{area} 신차 등록 전년 대비: " + ", ".join(f"{mo} {actual[mo]:+.1f}%" for mo in recent) + f" (3개월 평균 {avg:+.1f}%, {trend}). "
            f"거시 edge가 말하는 수요 압력 합계 {macro:+.1f}%")
    if drag:
        text += " — 끌어내리는 힘: " + "; ".join(fmt(p) for p in drag)
    if lift:
        text += " — 받치는 힘: " + "; ".join(fmt(p) for p in lift)
    if macro <= -1 and avg > macro + 3:
        text += ". 실제 등록은 거시 압력보다 강함 → 지도 밖 요인(선구매·가격 인하·공급 회복 등)이 수요를 받치는 중이며 이것이 사라지면 거시 압력이 드러남"
    elif macro <= -1 and avg <= -1:
        text += ". 물가·심리 등 거시 압력이 실제 신차 수요 감소로 나타나는 중"
    elif macro >= 1 and avg < macro - 3:
        text += ". 거시 여건보다 실제 등록이 약함 → 지도 밖 요인이 수요를 누르는 중"
    return {"status": "fired" if trend != "보합" or drag or lift else "not_fired", "month": last, "trend": trend,
            "actual_by_month": {mo: round(actual[mo], 1) for mo in recent}, "actual_avg": round(avg, 1), "macro_yoy": macro,
            "drag": drag, "lift": lift, "parts": parts, "detail": text}


def _attribution(kb: dict, m: dict, e: dict, t: dict, cutoff: str) -> dict[str, Any]:
    """Attribution edges: why the target variable moved. Never a size."""
    name, market = e["method"]["name"], t["market"]
    target = m["node"][e["target"]]
    if name == "event_change":
        etype = {"E_WAR": "conflict", "E_TARIFF": "tariff"}[e["source"]]
        active = [x for x in kb["events"] if x.get("type") == etype and x.get("market") in (None, market)
                  and str(x["start"]) <= cutoff and (not x.get("end") or str(x["end"]) >= shift(cutoff, -12 if etype == "tariff" else -3))]
        if not active:
            return {"status": "not_fired", "detail": "진행 중이거나 최근 12개월 안의 해당 사건 없음"}
        ev = active[-1]
        series = target.get("series")
        raw = R.series(kb, series, market) if series else {}
        pre, last = shift(str(ev["start"]), -1), max((x for x in raw if x <= cutoff), default=None)
        if not raw or pre not in raw or not last:
            return {"status": "fired", "event": ev["id"], "detail": f"{ev['name']} ({ev['start']}~): {target['name']} 데이터 없음"}
        change = (raw[last] / raw[pre] - 1) * 100 if target.get("transform") == "yoy_pct" else raw[last] - raw[pre]
        unit = "%" if target.get("transform") == "yoy_pct" else ""
        return {"status": "fired", "event": ev["id"], "change": change, "direction": "up" if change > 0 else "down",
                "detail": f"{ev['name']} ({ev['start']}~{ev.get('end') or '진행 중'}): {target['name']} {pre} {raw[pre]:,.2f} → {last} {raw[last]:,.2f} ({change:+.1f}{unit}) — 이 변화의 원인으로 귀속"}
    if name == "event_list":
        evs = [x for x in kb["events"] if x.get("type") in e["method"]["types"] and x.get("market") in (None, market)
               and str(x["start"]) >= shift(cutoff, -23)]
        if not evs:
            return {"status": "not_fired", "detail": "최근 24개월·예정된 정책 변경 사건 없음"}
        return {"status": "fired", "detail": "정책 사건: " + ", ".join(f"{x['name']} ({x['start']})" for x in evs)}
    if name in ("variable_link", "component_link"):
        src = m["node"][e["source"]]
        brand = kb["models"].get(t["model"], {}).get("brand", "")
        key = f"{market}:{brand}" if target.get("scope") == "brand" else market
        y = R.transform(R.series(kb, target["series"], key), "yoy_pct" if target["series"] != "loan_rate" else "diff_12")
        if name == "component_link":
            x = R.response(market, "market")
        else:
            skey = f"{market}:{brand}" if src.get("scope") == "brand" else market
            x = R.transform(R.series(kb, src["series"], skey), src.get("transform", "yoy_pct"))
        est = R.ols(x, y, e["method"].get("lag", 1), cutoff, set())
        if est["b"] is None:
            return {"status": "unobserved", "detail": f"{src['name']}→{target['name']} 관계를 추정할 데이터 부족"}
        same = (est["b"] > 0) == (e["sign"] > 0)
        synth = R.is_synthetic(kb, target["series"], key)
        return {"status": "fired" if same else "not_fired", "synthetic": synth,
                "detail": f"{src['name']} → {target['name']}: 과거 관계 {est['b']:+.2f} (n={est['n']}, r={est['r']:+.2f}, 시차 {e['method'].get('lag', 1)}개월)"
                          + ("" if same else " — 가설과 반대 방향") + (" [합성 데이터]" if synth else "")}
    if name == "launch_age":
        s = kb["sales"].get(t["target"], {})
        if not s:
            return {"status": "unobserved", "detail": "판매 데이터 없음"}
        age = len(E.months(min(s), cutoff))
        made = E.origin(kb, t["model"], t["market"], cutoff)
        return {"status": "fired", "detail": f"출시 {min(s)}, {age}개월째" + (f" · 생산지 {made['plant']}({made['country']}, {made['valid_from']}~)" if made else "")}
    raise ValueError(f"unknown attribution method {name}")


# --- evaluate one target -----------------------------------------------------------------------------

def _strength(signal: dict) -> str:
    if signal.get("mi_score") and not any(signal["measured"]["by_month"].values()):
        return signal["mi_score"]["strength"]
    size = max((abs(v) for v in signal["measured"]["by_month"].values()), default=0)
    return next((s for s, lim in STRENGTH if size >= lim), "약")


def evaluate(kb: dict, t: dict, cutoff: str, months: list[str], evidence: dict, chains_by_id: dict, on_edge=None) -> dict[str, Any]:
    """on_edge(event): called after each edge is computed (attribution edges first, then effect edges, in map order)."""
    m = load()
    lvl = E.baseline(kb, t, cutoff, 3)
    verdicts, attributions, signals = [], {}, []
    for e in m["edges"]:
        if e["kind"] != "attribution":
            continue
        r = _attribution(kb, m, e, t, cutoff)
        verdicts.append({"id": e["id"], "kind": "attribution", "name": edge_name(m, e), "statement": e["statement"],
                         "status": r["status"], "direction": r.get("direction"), "detail": r.get("detail", ""),
                         "falsify": e.get("falsify"), "evidence": [], "mechanisms": []})
        if r["status"] == "fired":
            attributions.setdefault(e["target"], []).append({"edge": e["id"], "detail": r["detail"], "synthetic": r.get("synthetic", False)})
        if on_edge:
            on_edge({"edge": e["id"], "kind": "attribution", "source": e["source"], "target": e["target"], "name": edge_name(m, e),
                     "status": r["status"], "direction": r.get("direction"), "detail": r.get("detail", "")})
    for e in m["edges"]:
        if e["kind"] != "effect":
            continue
        r = _run(kb, m, e, e["method"], t, cutoff, months, lvl)
        ev = evidence.get(e["id"], {})
        cards = _chain_cards(ev.get("chain_ids", []), chains_by_id, cutoff, t["market"], direct=ev.get("direct")) if r["status"] == "fired" else []
        verdicts.append({"id": e["id"], "kind": "effect", "name": edge_name(m, e), "statement": e["statement"],
                         "status": r["status"], "direction": r.get("direction"), "detail": r.get("detail", ""),
                         "falsify": e.get("falsify"), "evidence": cards, "mechanisms": []})
        if on_edge:
            vals = [v for v in (r.get("by_month") or {}).values() if v]
            on_edge({"edge": e["id"], "kind": "effect", "source": e["source"], "target": e["target"], "name": edge_name(m, e),
                     "status": r["status"], "direction": r.get("direction"), "detail": r.get("detail", ""),
                     "size_avg": round(sum(vals[:3]) / len(vals[:3]), 1) if vals else None,
                     "facts": len(r.get("mi_facts") or [])})
        if r["status"] != "fired" or not r.get("by_month"):
            continue
        source = m["node"][e["source"]]
        upstream = attributions.get(e["source"], [])
        by_month = {mo: v for mo, v in sorted(r["by_month"].items())}
        steps = [f"{node_name(m, a['edge'].split('>')[0])}" for a in upstream]
        path_text = " → ".join(([f"[{'/'.join(steps)}]"] if steps else []) + [source["name"], node_name(m, e["target"])]) + \
            ("" if e["target"] == "T" else " → 차종 판매")
        sig = {
            "rule": e["id"], "edge": e["id"], "basis": e["id"], "name": edge_name(m, e), "statement": e["statement"],
            "component": e["target"], "direction": r.get("direction") or ("up" if e["sign"] > 0 else "down"),
            "months": sorted(by_month), "event": r.get("event"), "cause": r.get("detail", ""), "start": r.get("start"),
            "measured": {"by_month": {mo: v for mo, v in by_month.items() if v}, "basis": r.get("detail", ""),
                         "available": bool(r.get("measured")) and any(by_month.values())},
            "analyst": [], "upstream": upstream,
            "path": {"rule": e["id"], "text": path_text, "edges": [a["edge"] for a in upstream] + [e["id"]]},
            "evidence": cards, "falsify": e.get("falsify"), "condition": e.get("condition"), "exposure": e.get("exposure"),
            "grade": "synthetic" if r.get("synthetic") else "facts" if (r.get("mi") and not r.get("measured")) or source.get("grade") == "synthetic"
                     else source.get("grade", "official"),
            "source": "mi" if r.get("mi") else "map", "synthetic": bool(r.get("synthetic")), "per_month": bool(r.get("per_month")),
            "chain_ids": ev.get("chain_ids", []), "topics": ev.get("topics", ""),
            # market: the same for every car of the market (a market variable); car: depends on the car itself
            "scope": "car" if source["kind"] == "event" or source.get("scope") in ("brand", "target") else "market",
            "driver": {k: r["driver"][k] for k in ("series", "last", "raw_now", "x_now", "z", "b", "r", "n", "step", "size", "yoy_part",
                                                   "wrong_sign", "transform", "fires") if k in r["driver"]} if r.get("driver") else None,
            **({"mi_score": r["mi_score"], "mi_facts": r["mi_facts"], "mi_ids": r["mi_ids"]} if r.get("mi") else {}),
            **({"capture": r["capture"]} if r.get("capture") else {}),
            **({"seasonal": r["seasonal"]} if r.get("seasonal") else {}),
        }
        sig["strength"] = _strength(sig)
        signals.append(sig)
    base = E.check(kb, {"id": "BASE", "check": "distorted_base", "params": {}}, t, cutoff, 3,
                   {**lvl, "horizon_months": months[:3], "window": months[:3]})
    verdicts.append({"id": "BASE", "kind": "action", "name": "normalize_base (전년 기저 보정)", "statement": "전년 같은 달이 사건 구간이면 전년 대비 비교가 왜곡된다.",
                     "status": base["status"], "direction": base.get("direction"), "detail": base["detail"],
                     "falsify": "이벤트가 없던 해와 비교한 정상화 증감률도 같은 방향으로 크면 기저가 아니라 실제 수요 변화다.", "evidence": [], "mechanisms": []})
    return {"signals": signals, "verdicts": verdicts, "packet": packet(kb, m, t, cutoff, months, signals)}


# --- compose, check_fit, packet -------------------------------------------------------------------

def packet(kb: dict, m: dict, t: dict, cutoff: str, months: list[str], signals: list[dict]) -> dict[str, Any]:
    comps: dict[str, dict] = {}
    for c in ("C_MARKET", "C_EVSHARE", "C_SHARE", "C_SUPPLY", "T"):
        mine = [s for s in signals if s["component"] == c]
        comps[c] = {"name": node_name(m, c), "edges": [s["edge"] for s in mine],
                    "by_month": {mo: round(sum(s["measured"]["by_month"].get(mo, 0) for s in mine), 1) for mo in months[:12]}}
    implied = {}
    for mo in months[:12]:
        f = 1.0
        for c in comps.values():
            f *= 1 + c["by_month"][mo] / 100
        implied[mo] = round((f - 1) * 100, 1)
    ups = [s["edge"] for s in signals if s["direction"] == "up"]
    downs = [s["edge"] for s in signals if s["direction"] == "down"]
    return {
        "components": comps, "implied_by_month": implied,
        "conflicts": {"up": ups, "down": downs} if ups and downs else None,
        "unmeasured": [s["edge"] for s in signals if not s["measured"]["available"]],
        "grades": {s["edge"]: GRADE_TEXT.get(s["grade"], s["grade"]) for s in signals},
        "fit": check_fit(kb, m, t, cutoff),
        "demand": demand_trend(kb, t, cutoff),
        "capture": next(({"detail": s["cause"], **(s.get("capture") or {})} for s in signals if s["edge"] == "C_EVSHARE>C_SHARE"), None)
                   or capture(kb, t, cutoff, months[:12]),
        "outlook_mi": [mi_facts.brief(f, f["targets"][t["target"]]) for f in mi_facts.for_target(kb["mi"], t["target"])
                       if f["kind"] == "fact" and f["category"] == 5 and f["from"] and (f["to"] or months[11]) >= months[0]][:8],
    }


def check_fit(kb: dict, m: dict, t: dict, cutoff: str) -> dict[str, Any]:
    """Latest market and EV-share change (year on year) vs what the elasticity edges imply."""
    out = {}
    for comp, kind in (("C_MARKET", "market"), ("C_EVSHARE", "ev_share")):
        actual = R.response(t["market"], kind)
        skip = R.policy_months(kb, t["market"])  # compare a month whose year-ago month is outside policy windows too
        last = max((x for x in actual if x <= cutoff and x not in skip and shift(x, -12) not in skip), default=None)
        parts = []
        for e in m["edges"]:
            if e["kind"] == "effect" and e["target"] == comp and _elastic_part(e) and last:
                d = R.driver(kb, t["market"], last, _var_spec(m, e))
                if d.get("ok") and d["b"] is not None and not d["wrong_sign"]:
                    parts.append((e["id"], round(d["yoy_part"], 1)))
        if last is None:
            continue
        implied = sum(v for _, v in parts)
        out[comp] = {"month": last, "actual_yoy": round(actual[last], 1), "implied_yoy": round(implied, 1), "by_edge": dict(parts),
                     "explained": round(min(implied / actual[last], 1.0) * 100) if actual[last] and implied * actual[last] > 0 else 0,
                     "note": "정책 구간이 아닌 가장 최근 달의 전년 대비 변화 중 지도의 탄력성 edge가 설명한 몫(0–100%). 나머지는 정책·공급·경쟁 edge 또는 지도 밖 요인"}
    return out


# --- explain_past --------------------------------------------------------------------------------------

def explain(kb: dict, t: dict, point: dict, chains: list[dict], evidence: dict, chains_by_id: dict) -> dict[str, Any]:
    """Causes of a past turning point, traced through the map's edges."""
    m = load()
    mo, causes = point["month"], []
    bad = E.abnormal_months(kb, t)
    for k in (0, -1, 1, -2):
        near = shift(mo, k)
        if near in bad:
            e, kind = bad[near]
            causes.append({"type": "event", "strength": "강", "rules": (e.get("edges") or e.get("rules") or [])[:1],
                           "text": f"{e['name']} — {E.WINDOW_KIND.get(kind, kind)} 구간({near})"})
            break
    for e in kb["events"]:
        if e.get("type") == "conflict" and shift(str(e["start"]), -1) <= mo <= shift(str(e["start"]), 3):
            causes.append({"type": "event", "strength": "중", "rules": ["E_WAR>V_FUEL", "E_WAR>V_SENT"], "text": f"{e['name']} — 시작 {e['start']}"})
    s = kb["sales"].get(t["target"], {})
    if s and E.is_launch(t, s) and mo <= shift(min(s), 5):
        causes.append({"type": "launch", "strength": "강", "rules": ["V_AGE>C_SHARE"], "text": f"출시 초기 램프업 (출시 {min(s)})"})
    for e in m["edges"]:  # elasticity edges whose driver was far from normal at that time, pointing the same way
        if e["kind"] != "effect" or not _elastic_part(e):
            continue
        v = m["node"][e["source"]]
        raw = R.series(kb, v["series"], t["market"])
        x = R.transform(raw, v["transform"])
        at = shift(mo, -e.get("lag", 1))
        # a cause of a turn is a sharp change around it: the driver's 3-month move, against its usual 3-month moves
        moves = {q: x[q] - x[shift(q, -3)] for q in x if shift(q, -3) in x}
        hist = [moves[q] for q in sorted(moves) if shift(at, -60) <= q < at]
        if at not in moves or len(hist) < 24:
            continue
        mu, sd = mean(hist), (sum((h - mean(hist)) ** 2 for h in hist) / len(hist)) ** 0.5 or 1
        z = (moves[at] - mu) / sd
        if abs(z) >= 1.5 and (("up" if e["sign"] * moves[at] > 0 else "down") == point["direction"]):
            causes.append({"type": "edge", "strength": "중" if abs(z) >= 2 else "약", "rules": [e["id"]],
                           "text": f"{v['name']} 급변 → {node_name(m, e['target'])}: {shift(at, -3)}→{at} {R.X_TEXT[v['transform']]} {x[shift(at, -3)]:+.1f} → {x[at]:+.1f} (3개월 변화 평소 대비 {z:+.1f}σ)"})
    lo, hi = f"{shift(mo, -2)}-01", f"{shift(mo, 1)}-31"
    region = E.REGION.get(t["market"], ".")
    seen = set()
    for eid, ev in evidence.items():
        for cid in ev["chain_ids"]:
            c = chains_by_id.get(cid)
            if not c or cid in seen or not (lo <= c["date"] <= hi) or c.get("direction") != point["direction"]:
                continue
            if not re.search(t["aliases"], f"{c['claim']} {c.get('segment', '')}", re.I):  # the report must name this car
                continue
            seen.add(cid)
            causes.append({"type": "report", "strength": "약", "rules": [eid], "text": f"{c['date']} {c['brokerage']}: {c['claim']}",
                           "chain_id": cid, "url": c.get("source_url", "")})
    cat_edge = {1: "V_EVSUP>C_EVSHARE", 2: "V_INCENT>C_SHARE", 3: "V_RIVAL_PRICE>C_SHARE", 4: "V_CHARGE>C_EVSHARE", 7: "E_TARIFF>C_SHARE",
                5: "C_EVSHARE"}  # category 5 (market outlook) is an outlook of the EV-share component, not an edge
    has_cause = any(c["type"] in ("event", "launch", "edge") for c in causes)
    for f in mi_facts.past(kb, t, mo, point["direction"]):
        if has_cause and f["label"] == "EV 시장 공통":  # a market-wide fact only when nothing more specific explains the turn
            continue
        causes.append({"type": "mi", "strength": "중" if f["grade"] == "A" else "약", "rules": [cat_edge.get(f["category"], "C_EVSHARE")],
                       "grade": f["grade"], "text": f"{f['published']} {f['source'].get('org')} [MI {f['grade']}]: {f['text']}",
                       "chain_id": f["id"], "url": f["source"].get("url") or ""})
    order = {"event": 0, "launch": 1, "edge": 2, "mi": 3, "report": 4}
    causes.sort(key=lambda c: (order[c["type"]], {"강": 0, "중": 1, "약": 2}[c["strength"]]))
    reports = [c for c in causes if c["type"] == "report"][:2]
    causes = [c for c in causes if c["type"] != "report"][:4] + reports
    if not causes:
        causes = [{"type": "unknown", "strength": "약", "rules": [], "text": "원인 미확인 (지도의 어떤 edge도 이 시점을 설명하지 못함)"}]
    return {**point, "causes": causes}
