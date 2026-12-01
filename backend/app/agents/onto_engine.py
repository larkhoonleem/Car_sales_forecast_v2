"""Ontology reasoning engine: answers a sales question by running the ontology, not by free generation.

Every number comes from code over the three layers:

  semantic  targets, models, production origin, battery supply (data/ontology/*.csv), mechanisms
  kinetic   map.yaml (nodes, edges, actions — the ontology map) and events.yaml (dated events the edges read)
  dynamic   baseline from sales, rule effects calibrated on past sales and clipped to analyst
            bounds, scenarios from the method's own past errors, falsification conditions

The result is a trace (JSON). Its id is a hash of the trace, so the same question on the same
data and ontology always gives the same trace; paraphrases that normalise to the same query
share it. An LLM may write the narrative over the trace, but a validator rejects any number
that is not in the trace, and a finished answer is stored per trace id and reused.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import re
from datetime import date, datetime, timezone
from statistics import mean, median
from typing import Any

import yaml

from app.agents import macro_rules, mi_facts, ontology, persona, query_parser, signals
from app.agents import report_reasoning as rr
from app.agents.persona import shift
from app.agents.report_research import PROJECT_ROOT
from app.config import get_settings

ENGINE_VERSION = "onto-0.5"
ONTO = PROJECT_ROOT / "data/ontology"
DECISIONS = ONTO / "dynamic/decisions"
WINDOW_KIND = {"pre_buy": "선구매", "gap": "수요 공백", "disruption": "공급 차질", "switch": "생산지 전환"}
MAX_EFFECT = 50.0


# --- knowledge base ----------------------------------------------------------------

def _csv(path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig") as handle:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(handle)]


def load_kb() -> dict[str, Any]:
    """Everything the engine reasons over, plus a snapshot hash of the files it came from."""
    persona.reload_targets()
    paths = [ONTO / "targets.csv", ONTO / "models.csv", ONTO / "production.csv", ONTO / "battery_supply.csv",
             ONTO / "kinetic/events.yaml", ONTO / "map.yaml", ontology.MECHANISMS_JSON, rr.PATTERNS_JSON]
    paths += sorted({persona.SALES_DIR / t["sales_file"] for t in persona.TARGET_ROWS if (persona.SALES_DIR / t["sales_file"]).exists()})
    paths += mi_facts.files() + [ONTO / "europe_scale.csv", persona.SALES_DIR / "europe_bev_monthly.csv", persona.SALES_DIR / "region_monthly.csv"]
    paths += sorted(signals.SIGNALS_DIR.glob("*.csv")) if signals.SIGNALS_DIR.exists() else []
    digest = hashlib.sha256()
    for p in paths:
        if p.exists():
            digest.update(p.name.encode() + p.read_bytes())
    data = signals.load_signals()
    models = {r["target"]: r for r in _csv(ONTO / "models.csv")}
    return {
        "targets": list(persona.TARGET_ROWS),
        "models": models,
        "mi": mi_facts.load(list(persona.TARGET_ROWS), models),
        "production": _csv(ONTO / "production.csv"),
        "supply": _csv(ONTO / "battery_supply.csv"),
        "events": yaml.safe_load((ONTO / "kinetic/events.yaml").read_text(encoding="utf-8"))["events"],
        "map": yaml.safe_load((ONTO / "map.yaml").read_text(encoding="utf-8")),
        "graph": ontology.load_ontology(),
        "patterns": json.loads(rr.PATTERNS_JSON.read_text(encoding="utf-8")),
        "sales": persona.load_sales(),
        "signal_series": {(r["series"], r["target"]) for r in data.rows},
        "series": _series(data.rows),
        "series_source": {(r["series"], r["target"]): r["source"] for r in data.rows},
        "snapshot": digest.hexdigest()[:12],
    }


def _series(rows: list[dict]) -> dict[tuple[str, str], dict[str, float]]:
    out: dict[tuple[str, str], dict[str, float]] = {}
    for r in rows:
        out.setdefault((r["series"], r["target"]), {})[r["month"]] = r["value"]
    return out


def months(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = shift(m, 1)
    return out


def origin(kb: dict, model: str, market: str, month: str) -> dict[str, str] | None:
    for r in kb["production"]:
        if r["model"] == model and r["market"] == market and r["valid_from"] <= month <= (r["valid_to"] or "9999-12"):
            return r
    return None


def exposed(kb: dict, event: dict, t: dict, month: str) -> bool:
    if event.get("market") and event["market"] != t["market"]:
        return False
    scope = event.get("scope", {})
    powertrains = kb["models"].get(t["model"], {}).get("powertrains", "")
    if scope.get("powertrain") and scope["powertrain"] not in powertrains.split(";"):
        return False
    made = origin(kb, t["model"], t["market"], month)
    country = made["country"] if made else None
    if scope.get("country") and country != scope["country"]:
        return False
    if scope.get("country_not") and (country is None or country == scope["country_not"]):
        return False
    return True


def abnormal_months(kb: dict, t: dict) -> dict[str, tuple[dict, str]]:
    """Month -> (event, window kind) for every event window the target was exposed to."""
    out: dict[str, tuple[dict, str]] = {}
    for e in kb["events"]:
        for kind, w in (e.get("windows") or {}).items():
            for m in months(str(w["from"]), str(w["to"])):
                if exposed(kb, e, t, m):
                    out.setdefault(m, (e, kind))
    # A production-site switch (H13: 생산지 전환) disturbs the first 3 months at the new plant
    sites = sorted((r for r in kb["production"] if r["model"] == t["model"] and r["market"] == t["market"]), key=lambda r: r["valid_from"])
    for r in sites[1:]:
        switch = {"id": f"SWITCH_{t['model']}_{r['valid_from']}", "name": f"생산지 전환 ({r['plant']}, {r['valid_from']})", "edges": ["V_AGE>C_SHARE"]}
        for m in months(r["valid_from"], shift(r["valid_from"], 2)):
            out.setdefault(m, (switch, "switch"))
    return out


# --- dynamic: baseline -------------------------------------------------------------------

def baseline(kb: dict, t: dict, cutoff: str, horizon: int) -> dict[str, Any]:
    """Level (recent 3-month average, normalised past event windows) × seasonal ratio from a clean earlier year."""
    s = kb["sales"].get(t["target"], {})
    first = min(s) if s else None
    bad = abnormal_months(kb, t)
    last3 = [shift(cutoff, -i) for i in (2, 1, 0)]
    level_months, normalised_by = last3, None
    if any(m in bad for m in last3):
        clean = [m for m in (shift(cutoff, -i) for i in range(0, 15)) if m in s and m not in bad][:3]
        if len(clean) == 3:
            level_months, normalised_by = sorted(clean), bad[next(m for m in last3 if m in bad)]
    values = [s[m] for m in level_months if m in s]
    level = mean(values) if values else 0.0
    raw_level = mean([s[m] for m in last3 if m in s]) if any(m in s for m in last3) else 0.0
    horizon_months = [shift(cutoff, i) for i in range(1, horizon + 1)]
    ratio, ratio_source = 1.0, "계절 비율 없음 (깨끗한 비교 연도 없음)"
    for k in (1, 2):
        prior = [shift(m, -12 * k) for m in horizon_months]
        base = [shift(m, -12 * k) for m in level_months]
        span = prior + base
        if first and all(m in s and m not in bad and m >= shift(first, 12) for m in span):
            r = (sum(s[m] for m in prior) / len(prior)) / (sum(s[m] for m in base) / len(base))
            ratio = min(max(r, 0.8), 1.25)
            ratio_source = f"{k}년 전 같은 기간 비율 {r:.2f}" + (f" → 범위 0.8–1.25로 제한 {ratio:.2f}" if ratio != r else "")
            break
    return {"level": round(level), "raw_level": round(raw_level), "level_months": level_months,
            "normalised_by": {"event": normalised_by[0]["id"], "name": normalised_by[0]["name"], "window": normalised_by[1]} if normalised_by else None,
            "seasonal_ratio": round(ratio, 3), "seasonal_source": ratio_source,
            "monthly": round(level * ratio), "horizon_months": horizon_months}


def calibrate(kb: dict, event: dict, kind: str, cutoff: str) -> dict[str, Any]:
    """Median % change of exposed targets in an event window vs the 3 months before it; clipped to the analyst bounds."""
    w = event["windows"][kind]
    lo, hi = w["effect"]
    first_m, last_m = str(w["from"]), str(w["to"])
    window, before = months(first_m, last_m), [shift(first_m, -i) for i in (3, 2, 1)]
    if last_m > cutoff:
        return {"pct": (lo + hi) / 2, "basis": f"관측 전 — 애널리스트 범위 {lo}–{hi}%의 중간값", "n": 0}
    changes = []
    for t in kb["targets"]:
        s = kb["sales"].get(t["target"], {})
        if not s or not all(m in s for m in window + before) or not exposed(kb, event, t, first_m):
            continue
        if before[0] < shift(min(s), 12):
            continue
        changes.append((mean(s[m] for m in window) / mean(s[m] for m in before) - 1) * 100)
    if not changes:
        return {"pct": (lo + hi) / 2, "basis": f"보정 대상 없음 — 애널리스트 범위 {lo}–{hi}%의 중간값", "n": 0}
    raw = median(changes)
    pct = min(max(raw, lo), hi)
    note = f"노출 대상 {len(changes)}개 중앙값 {raw:+.0f}%" + (f" → 애널리스트 범위 {lo}–{hi}%로 제한" if pct != raw else f" (범위 {lo}–{hi}% 안)")
    return {"pct": round(pct, 1), "basis": note, "n": len(changes)}


# --- kinetic: rule checks -------------------------------------------------------------------

def _segment(kb: dict, t: dict) -> list[dict]:
    same = [x for x in kb["targets"] if x["market"] == t["market"]]
    rivals_of = lambda model: {x["target"] for x in same if model in x["competes_with"].split(";")}
    if t["role"] == "primary":
        members = {t["target"]} | rivals_of(t["model"])
        primaries = {p["model"] for p in same if p["role"] == "primary" and rivals_of(p["model"]) & (members - {t["target"]})}
    else:
        primaries = set(t["competes_with"].split(";"))
        members = {t["target"]}
    for p in same:
        if p["role"] == "primary" and p["model"] in primaries:
            members |= {p["target"]} | rivals_of(p["model"])
    return [x for x in same if x["target"] in members]


def check(kb: dict, rule: dict, t: dict, cutoff: str, horizon: int, base: dict) -> dict[str, Any]:
    s = kb["sales"].get(t["target"], {})
    first = min(s) if s else cutoff
    fn, p = rule["check"], rule.get("params") or {}
    horizon_months = base["horizon_months"]
    out: dict[str, Any] = {"status": "not_fired", "detail": "", "effect_pct": 0.0, "applied": False}

    if fn == "launch_ramp":
        age = len(months(first, cutoff))
        if age < p["months"]:
            out.update(status="fired", direction="up", start=f"출시 {first} ({age}개월째)",
                       detail=f"출시 {first}, {age}개월째 — 램프업 구간이라 전년 대비 증감률과 계절 비율을 쓰지 않는다.")
        else:
            out["detail"] = f"출시 {first}, {age}개월 경과 — 램프업 아님"

    elif fn == "launch_maturity":
        out.update(launch_maturity(kb, t, cutoff, horizon, p))

    elif fn == "distorted_base":
        bad = abnormal_months(kb, t)
        prior = [shift(m, -12) for m in (base.get("window") or horizon_months)]
        hits = sorted({bad[m][0]["name"] + f" ({WINDOW_KIND[bad[m][1]]})" for m in prior if m in bad})
        young = [m for m in prior if m in s and m < shift(first, 12)]
        if hits or young:
            why = "; ".join(hits + ([f"전년 동기 {young[0]}는 출시 12개월 이내"] if young else []))
            out.update(status="fired", direction="mixed", start=f"전년 동기 {prior[0]}–{prior[-1]}",
                       detail=f"전년 동기({prior[0]}–{prior[-1]})가 비정상 구간: {why}. 전년 대비 증감률은 기저 왜곡으로 표시한다.")
        else:
            out["detail"] = f"전년 동기({prior[0]}–{prior[-1]})는 정상 구간"

    elif fn == "policy_timing":
        notes = []
        for e in kb["events"]:
            if rule["id"] not in e.get("edges", []) or e["type"] not in ("policy_end", "policy_change", "tariff"):
                continue
            owner = e["edges"][0] == rule["id"]
            for kind, w in (e.get("windows") or {}).items():
                span = months(str(w["from"]), str(w["to"]))
                overlap = [m for m in horizon_months if m in span]
                if not overlap or not exposed(kb, e, t, overlap[0]):
                    continue
                cal = calibrate(kb, e, kind, cutoff)
                share = len(overlap) / len(horizon_months)
                pct = round(cal["pct"] * share, 1) if owner else 0.0
                out.update(status="fired", effect_pct=out["effect_pct"] + pct, applied=owner and pct != 0,
                           direction="up" if cal["pct"] > 0 else "down", start=e["name"], event=e["id"], calibration=cal["basis"])
                notes.append(f"{e['name']} {WINDOW_KIND[kind]} 구간이 예측 기간 {len(overlap)}개월과 겹침 → "
                             + (f"{pct:+.1f}% ({cal['basis']})" if owner else f"{e['edges'][0]}에서 반영"))
        if not notes:
            past = [e["name"] for e in kb["events"] if rule["id"] in e.get("edges", []) and any(exposed(kb, e, t, m) for m in [cutoff])]
            out["detail"] = "예측 기간에 걸친 정책 일정 없음" + (f" (노출 이벤트: {', '.join(past)})" if past else "")
        else:
            out["detail"] = "; ".join(notes)

    elif fn == "supply_disruption":
        notes = []
        for e in kb["events"]:
            if rule["id"] not in e.get("edges", []) or e["type"] != "supply_disruption":
                continue
            w = e["windows"]["disruption"]
            span = months(str(w["from"]), str(w["to"]))
            if not any(exposed(kb, e, t, m) for m in span):
                continue
            if base["normalised_by"] and base["normalised_by"]["event"] == e["id"]:
                pct = round((base["level"] / base["raw_level"] - 1) * 100, 1) if base["raw_level"] else 0.0
                out.update(status="fired", direction="up", start=e["name"], event=e["id"], effect_pct=pct, applied=False)
                notes.append(f"최근 3개월이 {e['name']} 구간과 겹쳐 기준 수준을 차질 전 평균({', '.join(base['level_months'])})으로 정상화 "
                             f"({pct:+.1f}%, 기준선에 반영)")
            overlap = [m for m in horizon_months if m in span]
            if overlap and exposed(kb, e, t, overlap[0]):
                cal = calibrate(kb, e, "disruption", cutoff)
                pct = round(cal["pct"] * len(overlap) / len(horizon_months), 1)
                out.update(status="fired", direction="down", start=e["name"], event=e["id"], effect_pct=out["effect_pct"] + pct, applied=True)
                notes.append(f"예측 기간과 겹치는 공급 차질 → {pct:+.1f}% ({cal['basis']})")
        out["detail"] = "; ".join(notes) or "이 차종의 생산지에 해당하는 공급 차질 없음"

    elif fn == "tariff_exposure":
        made = origin(kb, t["model"], t["market"], cutoff)
        if t["market"] == "US" and made and made["country"] != "US":
            out.update(status="fired", direction="down", start=f"생산지 {made['plant']}({made['country']})",
                       detail=f"미국 판매분을 {made['plant']}({made['country']})에서 수입 — 관세 노출. 시행(2025-04) 이후 판매 수준에 이미 반영된 것으로 보고 추가 보정하지 않는다.")
        elif made:
            out["detail"] = f"{made['plant']}({made['country']}) 생산 — " + ("현지 생산, 관세 노출 없음" if t["market"] == made["country"] or t["market"] == "US" else "미국 관세 대상 아님")
        else:
            out.update(status="unobserved", detail="생산지 정보 없음 (production.csv)")

    elif fn == "segment_share":
        members = _segment(kb, t)
        last3 = [shift(cutoff, -i) for i in (2, 1, 0)]
        prev = [shift(m, -12) for m in last3]
        have = [m for m in members if all(x in kb["sales"].get(m["target"], {}) for x in last3 + prev)]
        if len(members) < 2 or t["target"] not in {m["target"] for m in have}:
            out["detail"] = "비교할 세그먼트 데이터 부족"
        else:
            now = {m["target"]: sum(kb["sales"][m["target"]][x] for x in last3) for m in have}
            then = {m["target"]: sum(kb["sales"][m["target"]][x] for x in prev) for m in have}
            seg_yoy = (sum(now.values()) / sum(then.values()) - 1) * 100
            share_now, share_then = now[t["target"]] / sum(now.values()) * 100, then[t["target"]] / sum(then.values()) * 100
            out.update(status="fired", direction="up" if share_now > share_then else "down",
                       start=f"세그먼트 {len(have)}개 차종", segment=[m["target"] for m in have],
                       segment_yoy=round(seg_yoy, 1), share_now=round(share_now, 1), share_then=round(share_then, 1),
                       detail=f"세그먼트({len(have)}개 차종) 최근 3개월 {seg_yoy:+.1f}% YoY, 이 차종 점유율 {share_then:.1f}% → {share_now:.1f}%. "
                              "점유율 변화는 설명용이며 수치 보정에는 쓰지 않는다.")

    elif fn == "macro_driver":
        out.update(macro_rules.macro(kb, t, cutoff, horizon_months, p))
    elif fn == "conflict_paths":
        out.update(macro_rules.conflict(kb, t, cutoff, horizon_months, p))
    elif fn == "selling_days":
        out.update(macro_rules.selling_days(kb, t, cutoff, horizon_months, p))
    elif fn == "supply_signal":
        out.update(macro_rules.supply(kb, t, cutoff, horizon_months, p))
    elif fn == "segment_launch":
        out.update(macro_rules.launches(kb, t, cutoff, horizon_months, p, _segment(kb, t)))

    elif fn == "mi_signal":
        hits = mi_facts.forward(kb, t, p.get("categories", []), cutoff, horizon_months)
        if hits:
            out.update(mi_facts.verdict(hits))
        else:
            out["detail"] = "이 분류의 향후 시장 정보(상승·하강) 없음"

    elif fn == "needs_signal":
        series = p.get("series", [])
        have = [x for x in series if any(k[0] == x for k in kb["signal_series"])]
        out.update(status="unobserved", detail=f"전제 데이터 없음: {', '.join(series)}" if not have
                   else f"관측값 있음({', '.join(have)}) — 실행형 규칙은 다음 단계")
    return out


DATA_START = {"de_kba_bev_model_monthly.csv": "2021-01", "kr_model_monthly.csv": "2021-01", "kr_competitor_monthly.csv": "2019-09",
              # cars whose history starts with the user's v1 file (2025-11), not with their launch
              "Tesla_ModelX_KR": "2025-11"}


def is_launch(t: dict, s: dict[str, int]) -> bool:
    """True when the series starts after its source's first month, i.e. the first month is a real launch."""
    return bool(s) and min(s) > DATA_START.get(t["target"], DATA_START.get(t["sales_file"], "2015-01"))


def launch_maturity(kb: dict, t: dict, cutoff: str, horizon: int, p: dict) -> dict[str, Any]:
    """H13b: a young car's next months follow the median growth of earlier launches in its market at the same age.

    For each peer launched in the same market with enough history: mean units at ages age+1..age+H divided
    by mean units at ages age-2..age (H = horizon, capped at 12). The median ratio, clipped to the bounds,
    is the effect. Peers carry their own events (e.g. the U.S. credit cliff); the median limits that.
    """
    s = kb["sales"].get(t["target"], {})
    if not is_launch(t, s):
        return {"detail": "데이터 시작 시점부터 판매 중 — 출시 시점을 알 수 없음"}
    age = len(months(min(s), cutoff))
    lo_age, hi_age = p["min_age"], p["max_age"]
    if not lo_age <= age < hi_age:
        return {"detail": f"출시 {min(s)}, {age}개월째 — 성숙 곡선 적용 구간({lo_age}–{hi_age - 1}개월) 아님"}
    h = min(horizon, 12)
    ratios, names, skipped = [], [], []
    for peer in kb["targets"]:
        ps = kb["sales"].get(peer["target"], {})
        if peer["market"] != t["market"] or peer["model"] == t["model"] or not is_launch(peer, ps):
            continue
        launched = min(ps)
        level = [ps.get(shift(launched, a - 1)) for a in (age - 2, age - 1, age)]
        ahead = [ps.get(shift(launched, a - 1)) for a in range(age + 1, age + h + 1)]
        if shift(launched, age + h - 1) > max(ps) or None in level + ahead or not sum(level):
            continue
        # A peer whose comparison months fall in an event window (subsidy cliff, strike) would mistake the event for maturity
        span_months = [shift(launched, a - 1) for a in range(age - 2, age + h + 1)]
        peer_bad = abnormal_months(kb, peer)
        if any(m in peer_bad for m in span_months):
            skipped.append(peer["label"].split(" (")[0])
            continue
        ratios.append(mean(ahead) / mean(level))
        names.append(peer["label"].split(" (")[0])
    if len(ratios) < p["min_peers"]:
        return {"status": "unobserved", "detail": f"출시 {age}개월째이지만 이벤트 구간을 피한 같은 시장 비교 신차가 {len(ratios)}개뿐(최소 {p['min_peers']}개)"
                + (f". 이벤트와 겹쳐 제외: {', '.join(skipped)}" if skipped else "")}
    lo, hi = p["bounds"]
    raw = (median(ratios) - 1) * 100
    pct = round(min(max(raw, lo), hi), 1)
    clipped = f" → 범위 {lo}–{hi}%로 제한" if pct != round(raw, 1) else ""
    return {"status": "fired", "effect_pct": pct, "applied": True, "direction": "up" if pct > 0 else "down",
            "start": f"출시 {age}개월째 (같은 시장 신차 {len(ratios)}개 비교)",
            "detail": f"출시 {min(s)}, {age}개월째. 같은 시장에서 먼저 나온 {len(ratios)}개 차종({', '.join(names)})이 같은 나이 이후 {h}개월 동안 "
                      f"보인 변화의 중앙값 {raw:+.1f}%{clipped} → {pct:+.1f}% 적용"
                      + (f". 이벤트 구간과 겹쳐 제외한 차종: {', '.join(skipped)}" if skipped else ""),
            "peers": len(ratios)}


def rule_mechanisms(kb: dict, rule_id: str) -> list[dict[str, str]]:
    names = {m["id"]: m for m in kb["graph"]["mechanisms"]}
    ids = next((h["mechanism_ids"] for h in kb["graph"]["heuristics"] if h["id"] == rule_id), [])
    return [{"id": m, "name": names[m]["name"], "direction": names[m]["direction"]} for m in ids if m in names]


EU_COUNTRIES = r"영국|프랑스|이탈리아|스페인|네덜란드|노르웨이|스웨덴|벨기에|오스트리아|스위스|덴마크|폴란드|포르투갈|아일랜드|핀란드|UK|France|Italy|Spain|Norway|Netherlands"
REGION = {"US": r"미국|북미|US|글로벌|전체", "EU": r"유럽|독일|EU|글로벌|전체|" + EU_COUNTRIES, "KR": r"한국|국내|내수|KR|Korea|글로벌|전체"}


def rule_evidence(kb: dict, rule_id: str, cutoff: str, market: str, limit: int = 2) -> list[dict[str, str]]:
    """The rule's most recent supporting chains up to the cutoff, from the target's market (or global) only."""
    h = next((h for h in kb["patterns"]["heuristics"] if h["id"] == rule_id), None)
    if not h:
        return []
    day = persona.month_end(cutoff).isoformat()
    index = kb["patterns"]["chain_index"]
    chains = sorted((index[c] for c in h["chain_ids"] if c in index and index[c]["date"] <= day
                     and re.search(REGION.get(market, "."), index[c].get("region", ""))),
                    key=lambda c: (c["date"], c["id"]), reverse=True)
    return [{"id": c["id"], "date": c["date"], "source": c["brokerage"], "claim": c["claim"], "url": c["source_url"]} for c in chains[:limit]]


def causal_path(kb: dict, rule_id: str, start: str, direction: str, label: str | None = None) -> dict[str, Any]:
    mechs = rule_mechanisms(kb, rule_id)
    ids = [m["id"] for m in mechs]
    link = next((l for l in kb["graph"]["links"] if l["source"] in ids and l["target"] in ids), None)
    chain = [l for l in ([link["source"], link["target"]] if link else ids[:1])]
    arrow = {"up": "▲", "down": "▼"}.get(direction, "◆")
    steps = [f"{m} {next(x['name'] for x in mechs if x['id'] == m)}" for m in chain]
    text = start + " → " + (f" →[{link['relation']}] ".join(steps) if link else " → ".join(steps)) + f" → 판매 {arrow} ({label or rule_id})"
    return {"rule": label or rule_id, "text": text, "mechanisms": chain, "relation": link["relation"] if link else None}


# --- answering from stage 3 (DLinear + ontology) -------------------------------------------------

def answer_target(st: dict[str, Any], kt: dict[str, Any], span: dict[str, Any]) -> dict[str, Any]:
    """One target over the asked period, selected from stage 3 (numbers) and stage 2 (verdicts); no new judgments."""
    head = {"target": st["target"], "label": st["label"], "market": st["market"], "role": st["role"], "measure": st["measure"],
            "cutoff": st["cutoff"], "data_last_month": st["data_last_month"], "data_gap": st["data_gap"],
            "data_gap_note": st["data_gap_note"], "production": kt["production"], "battery_product": kt["battery_product"]}
    path = {p["month"]: p for p in st["path"]}
    last, gap, hist = st["data_last_month"], set(st["data_gap"]), st["history"]
    if span["out_of_range"] or (span["window"] and span["window"][-1] > last and span["window"][-1] not in path):
        return {**head, "out_of_range": True,
                "note": f"질문 기간 {span['label']}({span['asked'] or span['range']})은 기준월 {st['cutoff']}에서 "
                        f"{query_parser.MAX_FORECAST}개월 예측 범위 밖이다."}

    def value(m: str) -> tuple[int | None, str]:
        if m <= last:
            return hist.get(m), "실적"
        return (path[m]["final"] if m in path else None), ("추정(미공개)" if m in gap else "예측")

    window = [{"month": m, "units": v, "kind": k} for m in span["window"] for v, k in [value(m)]]
    actual_total = sum(x["units"] or 0 for x in window if x["kind"] == "실적")
    forecast_total = sum(x["units"] or 0 for x in window if x["kind"] != "실적")
    total = actual_total + forecast_total
    prior_months = [shift(m, -12) for m in span["window"]]
    prior = [value(m)[0] if (m <= last or m in path) else None for m in prior_months]
    estimated = [m for m in prior_months if m > last and m in path]
    yoy = round((total / sum(prior) - 1) * 100, 1) if prior and None not in prior and sum(prior) else None
    first = kt["first_month"]
    reasons = sorted({kt["abnormal"][m] for m in prior_months if m in kt["abnormal"]})
    young = [m for m in prior_months if first and m < shift(first, 12)]
    if young:
        reasons.append(f"전년 같은 기간에 출시 12개월 이내 달 포함({young[0]}–)")
    stored_h10 = next((r for r in kt["rules"] if r["id"] == "BASE"), {})
    h10 = {"id": "BASE", "basis": "BASE", "name": "normalize_base (질문 기간 판정)", "status": "fired" if reasons and yoy is not None else "not_fired",
           "detail": (f"전년 같은 기간({prior_months[0]}–{prior_months[-1]})이 비정상 구간: {'; '.join(reasons)}. 전년 대비 증감률은 기저 왜곡이다."
                      if reasons else f"전년 같은 기간({prior_months[0]}–{prior_months[-1]})은 정상 구간"),
           "mechanisms": stored_h10.get("mechanisms", []), "evidence": stored_h10.get("evidence", []), "falsify": stored_h10.get("falsify")}
    rules = [h10 if r["id"] == "BASE" else r for r in kt["rules"]]

    fc_months = [m for m in span["window"] if m > last and m in path]
    fc_rows = [path[m] for m in fc_months]
    in_window = set(fc_months)
    signals = [{**sg, "months_in_window": [m for m in sg["months"] if m in in_window]} for sg in st["signals"]]
    paths = [sg["path"] for sg in signals if sg["months_in_window"]]
    if h10["status"] == "fired":
        mech = " → ".join(f"{m['id']} {m['name']}" for m in h10["mechanisms"][:1])
        paths.append({"rule": "BASE", "text": f"전년 같은 기간 {prior_months[0]}–{prior_months[-1]} 사건 구간 → 전년 대비 비교 왜곡 (normalize_base)"})
    reach = len(query_parser.months(shift(last, 1), fc_months[-1])) if fc_months else 0
    bucket = next((b for b in ("1", "3", "6", "12") if int(b) >= min(max(reach, 1), 12)), "12")
    record = st["reliability"]["record"][bucket]
    band = (record["median_ape"] if record["n"] >= 4 and record["median_ape"] is not None else 25.0) / 100
    strength = "강" if record["median_ape"] is not None and record["median_ape"] <= 10 else "중" if record["median_ape"] is not None and record["median_ape"] <= 25 else "약"
    if record["n"] < 6 or reach > 12:
        strength = {"강": "중", "중": "약", "약": "약"}[strength]
    n_actual = sum(x["kind"] == "실적" for x in window)
    note = f"(실적 {n_actual}개월은 고정)" if n_actual else ""

    def scenario(name: str, k: float, premise: str) -> dict[str, Any]:
        tot = actual_total + round(forecast_total * k)
        return {"name": name, "total": tot, "monthly_avg": round(tot / len(window)), "premise": premise}
    first_fc = path.get(shift(last, 1))
    falsify = []
    if first_fc:
        falsify = [f"{first_fc['month']} 실적이 비관 시나리오 월 {round(first_fc['final'] * (1 - band)):,}대 미만이면 전망을 낮춘다.",
                   f"{first_fc['month']} 실적이 낙관 시나리오 월 {round(first_fc['final'] * (1 + band)):,}대를 넘으면 전망을 높인다."]
    falsify += [r["falsify"] for r in rules if r["status"] == "fired" and r.get("falsify")]
    dl_total = sum(p["dlinear"] for p in fc_rows) if fc_rows and all(p["dlinear"] is not None for p in fc_rows) else None
    lo_month, hi_month = (span["window"][0], span["window"][-1]) if span["window"] else (last, last)
    facts, eu = kt["facts"], st.get("europe")
    if eu:  # EU: the facts in European units (KBA proxy × Europe/Germany ratio); German values kept under "europe"
        hm = sorted(hist)
        recent = [{"month": m, "units": hist[m]} for m in hm[-6:]]
        l3 = hm[-3:]
        p3 = [shift(m, -12) for m in l3]
        facts = {**facts, "recent": recent, "last3_avg": round(mean(hist[m] for m in l3)) if l3 else None,
                 "last3_yoy_pct": round((sum(hist[m] for m in l3) / sum(hist[m] for m in p3) - 1) * 100, 1)
                 if l3 and all(m in hist for m in p3) and sum(hist[m] for m in p3) else None}
        proxy_fc = [path[m]["proxy"]["final"] for m in fc_months if path[m].get("proxy")]
        ranges = [path[m]["europe_range"] for m in fc_months if path[m].get("europe_range")]
        eu = {"ratio_12m": eu["ratio_12m"], "brand": eu["brand"], "factor_12m": eu["factor_12m"], "method": eu["method"],
              "shares": dict(list(eu["shares"].items())[:6]), "proxy_measure": eu["proxy_measure"],
              "proxy_recent": kt["facts"]["recent"], "proxy_forecast_total": sum(proxy_fc) if proxy_fc else None,
              "europe_forecast_range": [sum(r[0] for r in ranges), sum(r[1] for r in ranges)] if ranges else None,
              "factors": {m: path[m]["europe_factor"] for m in fc_months if path[m].get("europe_factor")}}
    mp = kt.get("map") or {}
    drivers = sorted(({"name": sg["name"], "edge": sg["rule"], "effect_pct": sg["effect_pct"], "direction": sg["direction"],
                       "statement": sg.get("statement")} for sg in signals if sg["months_in_window"] and sg["effect_pct"]),
                     key=lambda x: -abs(x["effect_pct"]))
    unsized = [{"name": sg["name"], "direction": sg["direction"], "facts": [f["text"] for f in (sg.get("mi_facts") or [])
                                                                            if f.get("grade") in ("A", "B")][:2]}
               for sg in st["signals"] if sg["rule"] in ("E_FLEET>T", "E_OWN_PROD>C_SUPPLY") and not sg["effect_pct"]
               and set(sg["months"]) & set(span["window"]) and any(f.get("grade") in ("A", "B") for f in (sg.get("mi_facts") or []))]
    season_sig = next((sg for sg in st["signals"] if sg["rule"] == "V_SEASON>T" and sg.get("seasonal")), None)
    seasonal = ({"months": [{"month": m, **x, "applied_pct": round(x["effect_pct"] * st["reliability"]["weight"], 1)}
                            for m, x in season_sig["seasonal"].items() if m in span["window"]],
                 "weight": st["reliability"]["weight"]} if season_sig else None)
    estimated = [{"name": sg["name"], "edge": sg["rule"], "effect_pct": sg["effect_pct"], "estimate_basis": sg.get("estimate_basis", ""),
                  "facts": [f["text"] for f in (sg.get("mi_facts") or []) if f.get("grade") in ("A", "B")][:2]}
                 for sg in st["signals"] if sg.get("estimated") and set(sg["months"]) & set(span["window"])]
    return {
        **head,
        "conclusion_material": {"drivers": drivers[:6], "unsized": unsized, "estimated": estimated, "seasonal": seasonal},
        "facts": facts, "europe": eu,
        "dlinear_check": st.get("dlinear_check"),
        "market_demand": mp.get("demand"),
        "ev_capture": mp.get("capture"),
        "start": {"dlinear": st["dlinear"]["ok"], "dlinear_reason": st["dlinear"]["reason"], "dlinear_window": st["dlinear"]["window"],
                  "dlinear_window_total": dl_total, "dlinear_backtest_3m": (st["dlinear"]["backtest"] or {}).get("3"),
                  "review_weight": st["reliability"]["weight"], "recent_level": st["recent_level"],
                  "base_window_total": sum(p["base"] for p in fc_rows) if fc_rows else None},
        "signals": [{k: sg[k] for k in ("rule", "name", "direction", "months_in_window", "strength", "effect_pct", "basis_used",
                                        "rationale", "clipped")} | {"estimated": bool(sg.get("estimated")), "estimate_basis": sg.get("estimate_basis", "")} | {"measured": sg["measured"]["basis"], "measured_by_month": sg["measured"]["by_month"],
                                                                    "analyst": [{k: f[k] for k in ("value_text", "period", "scope", "chain_id", "date", "source")} for f in sg["analyst"]],
                                                                    "cause": sg["cause"]} for sg in signals if sg["months_in_window"]],
        "direction": st["direction"],
        "rules": rules, "paths": paths,
        "forecast": {"months": [{"month": p["month"], "units": p["final"], "dlinear": p["dlinear"], "base": p["base"],
                                 "effect_pct": p["effect_pct"]} for p in fc_rows],
                     "total": sum(p["final"] for p in fc_rows), "monthly_avg": round(mean(p["final"] for p in fc_rows)) if fc_rows else None},
        "window": {"label": span["label"], "range": span["range"], "asked": span["asked"], "truncated": span["truncated"],
                   "months": window, "total": total, "actual_total": actual_total, "forecast_total": forecast_total,
                   "monthly_avg": round(total / len(window)), "observed_months": n_actual, "forecast_month_count": len(window) - n_actual,
                   "yoy_pct": yoy, "yoy_basis": (f"전년 같은 기간 = 실적 {len(prior_months) - len(estimated)}개월 + 이 예측 {len(estimated)}개월({estimated[0]}–{estimated[-1]})"
                                                 if estimated else "전년 같은 기간 실적"),
                   "prior_total": sum(prior) if None not in prior else None,
                   "yoy_distorted": bool(reasons) and yoy is not None, "yoy_distortion": reasons},
        "scenarios": [scenario("기본", 1, "종합 경로(DLinear → 신뢰도 반영 → 온톨로지 원인 효과)가 맞는다"),
                      scenario("낙관", 1 + band, f"예측 구간이 과거 오차 중앙값(+{band * 100:.1f}%)만큼 위로 벗어난다 {note}".strip()),
                      scenario("비관", 1 - band, f"예측 구간이 과거 오차 중앙값(-{band * 100:.1f}%)만큼 아래로 벗어난다 {note}".strip())],
        "track_record": {**record, "horizon": int(bucket)}, "strength": strength, "falsify": falsify,
        "chart": {"from": shift(lo_month, -24), "to": hi_month},
        "annotations": [a for a in st["annotations"] if shift(lo_month, -24) <= a["month"] <= hi_month],
    }


# --- query ------------------------------------------------------------------------------------

MEASURE = {"US": "미국 판매", "EU": "독일 BEV 신규등록 (KBA) — 유럽 전체 판매의 대리 지표", "KR": "한국 국내 판매 (현대차·기아 IR)"}


def market_cutoffs(kb: dict) -> dict[str, str]:
    return query_parser.market_cutoffs(kb["sales"], kb["targets"])


def _knowledge_for(kt: dict, window: list[str]) -> list[dict]:
    """The ontology knowledge of this car for the horizons the question covers, generated now from the map run (the same
    packs the briefing is written from): sized edges, EV-demand capture, new-car demand, eligibility, and major facts
    on fired edges (grade A, or reported by 2+ outlets)."""
    from app.agents import briefing
    fm = kt["forecast_months"]
    hz = [h for h, a, b in briefing.HORIZONS if set(fm[a:b]) & set(window)] or ["N+3"]
    packs = briefing._car_packs({"targets": {kt["target"]: kt}}, [kt["target"]])
    out = []
    for h in hz:
        for p in packs[h]:
            if "fact" in p and not (p["grade"] == "A" or p.get("reported_by_outlets", 1) >= 2):
                continue
            it = briefing._template(p)
            out.append({"horizon": h, "market": p["market"], "edge": p.get("edge"), "headline": it["headline"] if "fact" not in p else "",
                        "body": it["body"], **({"grade": p["grade"], "outlets": p.get("reported_by_outlets", 1)} if "fact" in p else {})})
    return out


def reason(question: str, emit=None) -> dict[str, Any]:
    """Run the ontology for this question: parse, then per target generate stage 2 (map run) and stage 3 (Claude's
    judgment for this question) now. No stored stage 2 / stage 3 / briefing is read."""
    from app.agents import synthesis
    kb = load_kb()
    common = min(market_cutoffs(kb).values())
    query = query_parser.parse(question, kb["targets"])
    if query.get("unresolved"):  # no car in the question: nothing is run, the answer asks again
        trace = {"engine": ENGINE_VERSION, "snapshot": kb["snapshot"], "query": query, "query_text": "차종을 찾지 못함",
                 "knowledge": {"id": "-", "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, "synthesis": {},
                 "cutoff": "", "targets": [], "clarification": query["clarification"]}
        trace["trace_id"] = hashlib.sha256(json.dumps(trace, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
        return trace
    targets = [t for t in query["targets"] if kb["sales"].get(t)]
    used = {next(x["market"] for x in kb["targets"] if x["target"] == t): common for t in targets}
    span = query_parser.resolve(query["period"], common)
    results, stage3 = [], {}
    for t in targets:
        st, kt = synthesis.at_question(kb, t, {"text": question, "window": span["window"], "period": span["label"]}, emit)
        stage3[t] = st
        r = answer_target(st, kt, span)
        if not r.get("out_of_range"):
            r["ontology_knowledge"] = _knowledge_for(kt, span["window"])
            r["decided_by"] = st["computed"]["decided_by"]
            r["reasoning"] = st.get("reasoning")
        results.append(r)
    trace = {"engine": ENGINE_VERSION, "snapshot": kb["snapshot"],
             "knowledge": {"id": "질문 시점 생성", "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
             "synthesis": {"computed_at": "질문 시점 생성", "stage1": __import__("app.agents.dlinear", fromlist=["current"]).current().get("model_version"),
                           "note": "2단계는 이 질문에서 온톨로지 지도를 실행해 만들었고, 3단계는 에이전트가 이 질문에 대해 판단했다"},
             "cutoff": " · ".join(f"{m} {c}" for m, c in sorted(used.items())),
             "query": query, "query_text": query_parser.describe(query, used), "targets": results}
    trace["trace_id"] = hashlib.sha256(json.dumps(trace, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    trace["_stage3"] = stage3
    return trace


# --- narrative ----------------------------------------------------------------------------------

def _fmt(n) -> str:
    return "—" if n is None else f"{n:,}" if isinstance(n, int) else f"{n:+.1f}%"


def render_template(trace: dict) -> str:
    """Deterministic Korean answer from the trace; also the fallback when the LLM narrative fails validation."""
    out = []
    for r in trace["targets"]:
        if r.get("out_of_range"):
            out.append(f"### {r['label']}\n\n{r['note']}")
            continue
        w, f, st = r["window"], r["forecast"], r["start"]
        yoy = (f"전년 같은 기간({w['yoy_basis']}, {w['prior_total']:,}대) 대비 {_fmt(w['yoy_pct'])}" + (f" (기저 왜곡: {'; '.join(w['yoy_distortion'])})" if w["yoy_distorted"] else "")
               if w["yoy_pct"] is not None else "전년 같은 기간 비교 불가")
        split = (f" — 실적 {w['observed_months']}개월 {w['actual_total']:,}대 + 예측 {w['forecast_month_count']}개월 {w['forecast_total']:,}대"
                 if w["observed_months"] else "")
        dc = r.get("dlinear_check") or {}
        how = ""
        if f["months"] and st["dlinear"] and st.get("dlinear_window_total") is not None:
            fix = (f" → 최근 {len(dc['recent'])}개월 {dc['verdict'].split(' (')[0]}(편향 {dc['bias_pct']:+.1f}%)이라 최근 실적 수준 가중 "
                   f"{round(dc['weight_before'] * 100)}%→{round(dc['weight_after'] * 100)}%로 보정"
                   if dc.get("corrected") else f" → 최근 적합도 {dc['verdict']}(보정 없음)" if dc.get("ok") else "")
            how = (f" 산출: DLinear {st['dlinear_window_total']:,}대{fix} → 기준 {st['base_window_total']:,}대 → 온톨로지 edge 효과 → 최종 {f['total']:,}대.")
        fx = r["facts"]
        cm = r.get("conclusion_material") or {}
        why = ""
        cap = r.get("ev_capture") or {}
        if cap.get("gainers") and cap.get("region_pct", 0) > 0 and cap.get("verdict", "").startswith("경쟁차"):
            g = cap["gainers"][0]
            why += (f" {cap['area']} EV 판매는 {cap['region_pct']:+.0f}% 늘었지만 증가분의 {g['share_of_gain']:.0f}%를 {g['label']}가 가져가 "
                    f"이 차종 점유율은 {cap['share_base']}%에서 {cap['share_last']}%로 떨어졌다.")
        top = [d for d in cm.get("drivers", []) if d["edge"] != "C_EVSHARE>C_SHARE"][:3]
        if top:
            why += " 그 밖의 주요 원인: " + ", ".join(f"{d['name']} {d['effect_pct']:+.1f}%" for d in top) + "."
        sea = cm.get("seasonal") or {}
        if sea.get("months"):
            why += " 계절 보정: " + ", ".join(f"{int(x['month'][5:])}월은 {x['label']}({x['applied_pct']:+.1f}%)" for x in sea["months"]) + "."
        for e in cm.get("estimated", []):
            why += f" {e['name']}는 크기가 공개되지 않아 에이전트가 {e['effect_pct']:+.1f}%로 추정해 넣었다({e['estimate_basis']})."
        for u in cm.get("unsized", []):
            why += f" 수치에는 넣지 않은 {'상방' if u['direction'] == 'up' else '하방'} 요인: {(u['facts'][0] if u['facts'] else u['name']).rstrip('.')}."
        lvl = f" 최근 3개월 평균 {fx['last3_avg']:,}대, 최신 달 {fx['recent'][-1]['units']:,}대와 비교된다." if fx.get("last3_avg") and fx.get("recent") else ""
        out.append(f"### {r['label']}\n\n_{r['measure']} · 기준월 {r['cutoff']}_\n\n## 결론\n"
                   f"{w['label']}({w['range']}) 합계 **{w['total']:,}대**, 월평균 {w['monthly_avg']:,}대{split}.{lvl}{why} {yoy}. 근거 강도 {r['strength']}.")
        fx = r["facts"]
        facts = ([f"- [계산 과정]{how}"] if how else []) + ([f"- [사실] {r['data_gap_note']}"] if r.get("data_gap") else []) + [
            f"- [사실] 최근 실적{' (유럽 환산)' if r.get('europe') else ''}: " + ", ".join(f"{x['month']} {x['units']:,}" for x in fx["recent"])
            + (f" (최근 3개월 전년 대비 {_fmt(fx['last3_yoy_pct'])}" + (f", 기저 왜곡: {'; '.join(fx['last3_yoy_distortion'])}" if fx["last3_yoy_distorted"] else "") + ")"
               if fx["last3_yoy_pct"] is not None else "")]
        if f["months"]:
            if st["dlinear"]:
                bt = st.get("dlinear_backtest_3m") or {}
                facts.append(f"- [1단계 DLinear] 예측 구간 합계 {st['dlinear_window_total']:,}대 (차종별 PyTorch 모델, 이 차종 판매만 입력, "
                             f"최근 {st['dlinear_window'][0]}개월 → 다음 1개월을 굴려서 예측, 정규화·벌점·백테스트 없음)")
            else:
                facts.append(f"- [1단계 DLinear] 사용 불가({st['dlinear_reason']}) → 최근 실적 수준에서 출발")
            dc = r.get("dlinear_check") or {}
            if dc.get("ok"):
                rec = ", ".join(f"{x['month']} 예측 {x['forecast']:,} vs 실적 {x['actual']:,} ({x['error_pct']:+.1f}%)" for x in dc["recent"])
                facts.append(f"- [3단계 DLinear 최근 적합도] 최종 모델 적합값 vs 실적(정책 왜곡 달 제외): {rec} → 편향 {dc['bias_pct']:+.1f}%, {dc['verdict']}"
                             + (f". {dc['run3']['cutoff']} 학습 모델의 3개월 합계 {dc['run3']['forecast_total']:,} vs 실적 {dc['run3']['actual_total']:,} ({dc['run3']['error_pct']:+.1f}%)" if dc.get("run3") else "")
                             + f". 지금 DLinear 다음 3개월 평균 {dc['now']['dlinear_next3_avg']:,}대 vs 최근 3개월 평균 {dc['now']['recent_level']:,}대·최신 달 {dc['now']['last_actual']:,}대"
                             + f". 보정: {dc['correction']}" + (f" — {dc['applied_note']}" if dc.get("applied") is False and dc.get("corrected") else "")
                             + (f". {dc['note']}" if dc.get("note") else ""))
            facts.append(f"- [3단계 신뢰도] 최근 실적 수준({st['recent_level']:,}대) 가중 {round(st['review_weight'] * 100)}% → 기준 합계 {st['base_window_total']:,}대")
            for sg in r["signals"]:
                b_txt = "; ".join(f"{x['value_text']} ({x['date']} {x['source']}) [{x['chain_id']}]" for x in sg["analyst"][:3]) or "없음"
                who = (r.get("decided_by") or {}).get(sg["rule"])
                if sg.get("estimated"):
                    who = f"공개값 없음 → 에이전트 추정 {sg['effect_pct']:+.1f}%, 근거: {sg['estimate_basis']}"
                facts.append(f"- [2단계 경로 {sg['rule']}] {sg['name']} ({sg['months_in_window'][0]}–{sg['months_in_window'][-1]}): "
                             f"(a) 실측 {sg['measured'] or '없음'} / (b) 애널리스트 {b_txt} → 적용 {sg['effect_pct']:+.1f}%"
                             + (f" [{who}]" if who else "") + f" ({sg['rationale']})")
            facts.append(f"- [3단계 종합] 최종 합계 {f['total']:,}대. 방향: DLinear {r['direction']['dlinear_3m'] or '—'} / 온톨로지 {r['direction']['ontology_3m']} → {r['direction']['agreement']}")
            eu = r.get("europe")
            if eu and eu.get("proxy_forecast_total") is not None:
                rng = eu["europe_forecast_range"]
                share = ", ".join(f"{c} {v}%" for c, v in eu["shares"].items())
                facts.append(f"- [유럽 환산] 독일 KBA 대리 지표 예측 합계 {eu['proxy_forecast_total']:,}대 × 유럽/독일 환산(최근 12개월 시장 비율 {eu['ratio_12m']}"
                             f" × 브랜드 계수 {eu['brand']['factor']}{'' if eu['brand']['verified'] == 'yes' else ' 초안'}) → 유럽 전체 {f['total']:,}대"
                             + (f" (환산 범위 {rng[0]:,}–{rng[1]:,}대)" if rng else "") + f". 유럽 BEV 비중: {share}.")
        if (r.get("market_demand") or {}).get("detail"):
            facts.append(f"- [2단계 신차 수요 C_MARKET] {r['market_demand']['detail']}")
        if (r.get("ev_capture") or {}).get("detail"):
            facts.append(f"- [2단계 EV 수요 흡수 C_EVSHARE>C_SHARE] {r['ev_capture']['detail']}")
        for x in r["rules"]:
            if x["status"] == "fired" and x["id"] != "C_EVSHARE>C_SHARE":
                facts.append(f"- [edge] {x['id']} {x['name']}: {x['detail']}")
        for x in r["rules"]:
            for e in x.get("evidence", []):
                facts.append(f"- [리포트] {e['date']} {e['source']}: {e['claim']} [{e['id']}]")
        if r.get("europe"):
            facts.insert(1, "- [사실] 독일 KBA 실적(대리 지표): " + ", ".join(f"{x['month']} {x['units']:,}" for x in r["europe"]["proxy_recent"]))
            facts.append("- [참고] 1·2단계 신호·규칙 설명에 나오는 대수는 독일 KBA 대리 지표 기준이고, 효과(%)와 최종 수치는 유럽 전체에 적용된다.")
        out.append("## 근거\n" + "\n".join(facts))
        if r.get("ontology_knowledge"):
            rows = []
            for p in r["ontology_knowledge"]:
                tag = "브리핑" if p["source"] == "briefing" else "지도" + (f" · MI {p['grade']}·{p['outlets']}개 매체" if p.get("grade") else "")
                rows.append(f"- [{p['horizon']} · {tag}] " + " — ".join(x for x in (p["headline"], p["body"]) if x))
            out.append("## 온톨로지 지식 (브리핑과 같은 지식)\n" + "\n".join(rows))
        out.append("## 인과 경로\n" + "\n".join(f"{i}. {p['text']}" for i, p in enumerate(r["paths"], 1)))
        out.append("## 시나리오\n| 시나리오 | 기간 합계 | 월평균 | 전제 |\n|---|---|---|---|\n" +
                   "\n".join(f"| {s['name']} | {s['total']:,} | {s['monthly_avg']:,} | {s['premise']} |" for s in r["scenarios"]))
        out.append("## 반증 조건\n" + "\n".join(f"- {x}" for x in r["falsify"]))
        unobs = [x["id"] for x in r["rules"] if x["status"] == "unobserved"]
        tr = r["track_record"]
        out.append(f"## 근거 강도: {r['strength']}\n과거 {tr['n']}개 시점의 {tr['horizon']}개월 합계 오차 중앙값 "
                   f"{tr['median_ape'] if tr['median_ape'] is not None else '—'}%. 데이터가 없어 계산하지 못한 edge: {', '.join(unobs) or '없음'}.")
    return "\n\n".join(out)


NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def allowed_numbers(trace: dict) -> set[str]:
    text = json.dumps(trace, ensure_ascii=False)
    allowed = set()
    for raw in NUMBER.findall(text):
        v = raw.replace(",", "")
        allowed.add(v)
        try:
            x = float(v)
            allowed |= {str(round(x)), f"{x:.1f}", f"{abs(x):.1f}", str(abs(round(x)))}
        except ValueError:
            pass
    allowed |= {str(i) for i in range(0, 13)} | {str(y) for y in range(2015, 2031)}
    return allowed


_PARTICLE = {"가": "이", "는": "은", "를": "을", "와": "과", "로": "으로"}  # after a consonant-final word (…분석)


def scrub(text: str) -> str:
    """Wording of everything shown: no model name ('Claude' → '에이전트'), no data vendor name (GoodCarBadCar), and
    DLinear is called '딥러닝 정량분석' (with the Korean particle that follows it corrected)."""
    text = re.sub(r"(?i)claude(?:[\s-]+(?:opus|sonnet|haiku|fable)(?:[\s-]*\d+(?:[.-]\d+)*)?)?", "에이전트", text)
    text = re.sub(r"(?i)\s*[(（]\s*goodcarbadcar(?:\s*기준)?\s*[)）]", "", text)
    text = re.sub(r"(?i)goodcarbadcar\s*기준(?:으로)?\s*", "", text)
    text = re.sub(r"(?i)\s*goodcarbadcar", "", text)
    return re.sub(r"DLinear(가|는|를|와|로)?(?![A-Za-z_])", lambda m: "딥러닝 정량분석" + _PARTICLE.get(m.group(1) or "", m.group(1) or ""), text)


def validate(answer: str, trace: dict) -> list[str]:
    allowed = allowed_numbers(trace)
    bad = []
    for raw in NUMBER.findall(answer):
        v = raw.replace(",", "").rstrip(".")
        if v not in allowed and v.lstrip("0") not in allowed:
            bad.append(raw)
    return sorted(set(bad))


NARRATE_PROMPT = """당신은 SK On 배터리 탑재 EV 판매 예측 애널리스트다. trace는 이 질문을 위해 방금 온톨로지 지도를 실행한 결과와 3단계 판단
(대상별 reasoning.thesis 결론, reasoning.base_reason 기준 판단, signals의 effect_pct·rationale)이다. 이것을 짧고 이해하기 쉬운 보고서로 쓴다.

형식 (대상마다 이 순서, 이 절만 쓴다):

### 대상명

## 결론
최대 3문장. ① 질문 기간(window.label, window.range)의 합계(window.total)·월평균(window.monthly_avg)과 최근 실적 대비(facts.last3_avg, 최신 달)
② 가장 큰 원인 1~2개를 사람 말로 ③ (있으면) 전년 대비와 기저 왜곡 여부. 뼈대는 reasoning.thesis다. 숫자를 말한 뒤 그 숫자를 부정하지 않는다.

## 근거
bullet 6~10개, 각 bullet은 한 문장(쉼표로 잇지 말고 핵심 숫자 하나 또는 둘만). 태그를 앞에 붙인다: [사실] [데이터] [리포트] [추정] [추론].
- [데이터] DLinear 출발값 한 줄: 예측 합계(start.dlinear_window_total) → 최근 적합도(dlinear_check.verdict) → 기준(start.base_window_total).
- 영향이 큰 원인부터 한 줄씩: 무엇이 얼마나(effect_pct, %) 판매를 올리거나 내리는지와 그 근거 숫자 하나. 예: "[데이터] 미국 BEV +25% 증가분의 61%를 Tesla Model Y가 가져가 점유율 3.7% → 2.4% (판매 −12.9%)".
- 계절 한 줄(conclusion_material.seasonal): "[데이터] 계절: 11월은 판매일이 적고, 12월은 연말 효과, 1월은 비수기다 (−4.5%, −2.1%, −11.8%)".
- 신차 수요 한 줄(market_demand): 실제 추세와 물가·심리 압력.
- 공개값이 없어 추정한 요인(conclusion_material.estimated)은 [추정] 태그로 한 줄씩: 크기와 가정(예: "웨이모 로보택시 공급 월 100대 가정 → +2.3%").
- ontology_knowledge(브리핑 지식) 중 판매에 의미 있는 사실은 빠뜨리지 않는다. 위 줄과 겹치면 그 줄에 합치지 말고 생략하고, 남는 중요한 것만 [사실]로 한 줄씩.
- 리포트·MI 근거는 chain id를 [653013-2] 형식으로 줄 끝에 붙인다.

## 인과 경로
번호 목록 3~5개. 질문 기간에 효과가 있는 경로만, 영향이 큰 순서로. 한 줄 형식: "근거 → 원인 → 판매 ▲/▼ (크기%)".
예: "1. 이란 전쟁 → 휘발유 $4.45 → EV 수요 ▲ → 증가분을 Model Y가 흡수 → 아이오닉 5 점유율 ▼ → 판매 ▼ (−12.9%)". 서로 상쇄하는 경로도 적는다.

## 시나리오
| 시나리오 | 월평균 판매 | 전제 |
|---|---|---|
scenarios 세 줄(기본·낙관·비관)을 그대로 옮긴다. 전제는 한 문장.

## 반증 조건
bullet 2~3개. 이 전망이 틀렸다고 판단할 데이터(falsify에서 가장 중요한 것).

## 근거 강도: 강 / 중 / 약
한 문장으로 이유.

규칙:
- "Claude", "LLM", "GPT" 같은 모델·도구 이름을 쓰지 않는다. 판단의 주체는 "에이전트"로 쓴다.
- edge id(V_FUEL>C_EVSHARE 같은 코드), 구성요소 코드(C_SHARE 등), '온톨로지 edge'·'decided_by' 같은 내부 용어, 질문 해석·추론 ID·생성 시각 같은 메타 정보는 쓰지 않는다.
- 계산 과정 표, 월별 상세 표, 긴 설명 문단을 만들지 않는다. 근거는 한 줄씩이다.
- trace에 없는 숫자·사실·원인·리포트를 만들지 않는다. 새로 계산하지 않는다(반올림 외). 날짜는 YYYY-MM, 범위는 en dash(–). 물결표 문자는 쓰지 않는다.
- measure를 결론 첫 문장에 밝힌다. 유럽 대상은 유럽 전체(EU+EFTA+UK) 판매 추정이고 독일 KBA는 대리 지표라고 밝힌다.
- 전년 대비(window.yoy_pct)를 쓸 때 window.yoy_distorted면 기저 왜곡이라고 함께 밝힌다.
- out_of_range면 note만 전하고 숫자를 만들지 않는다.
- 대상이 여럿이면 마지막에 ## 종합 (2~3문장, 원인 중심)을 붙인다."""


async def narrate(trace: dict) -> tuple[str, str, list[str]]:
    """(answer, mode, rejected numbers). LLM narrative if it passes validation (one retry), else the template."""
    if not rr.is_configured():
        return render_template(trace), "template", []
    from app.agents import llm
    messages = [{"role": "user", "content": json.dumps(trace, ensure_ascii=False)}]
    rejected: list[str] = []
    for _ in range(2):
        answer = await llm.text_call(NARRATE_PROMPT, messages)
        rejected = validate(answer, trace)
        if not rejected:
            return answer, "llm", []
        messages += [{"role": "assistant", "content": answer},
                     {"role": "user", "content": f"trace에 없는 숫자가 있다: {', '.join(rejected)}. 이 숫자를 빼거나 trace의 값으로 바꿔 다시 써라."}]
    return render_template(trace), "template", rejected


async def ask(question: str, mode: str = "llm") -> dict[str, Any]:
    """Every question runs the ontology afresh (reason) and is answered from that run; nothing earlier is reused."""
    trace = await asyncio.to_thread(reason, question)
    stage3 = trace.pop("_stage3", {})
    if trace.get("clarification"):
        return {"trace_id": trace["trace_id"], "mode": "clarify", "answer": trace["clarification"], "rejected_numbers": [],
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_question": question,
                "question": question, "cached": False, "trace": trace, "stage3": {}}
    if mode == "template":
        answer, used, rejected = render_template(trace), "template", []
    else:
        answer, used, rejected = await narrate(trace)
    answer = scrub(answer)
    record = {"trace_id": trace["trace_id"], "mode": used, "answer": answer, "rejected_numbers": rejected,
              "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_question": question}
    DECISIONS.mkdir(parents=True, exist_ok=True)
    (DECISIONS / f"{trace['trace_id']}_{mode}.json").write_text(json.dumps({**record, "trace": trace}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**record, "question": question, "cached": False, "trace": trace, "stage3": stage3}


def map_view() -> dict[str, Any]:
    """The ontology map in the shape the map viewer draws (no evidence counts: those come from the stored catalog)."""
    from app.agents import onto_map
    m = onto_map.load()
    nodes = [{"id": n["id"], "kind": n["kind"], "name": n["name"], "data": n.get("data"), "grade": n.get("grade"), "measure": n.get("measure"),
              "detail": ""} for n in m["nodes"]]
    edges = [{"id": e["id"], "source": e["source"], "target": e["target"], "kind": e["kind"], "sign": e.get("sign", 1), "lag": e.get("lag"),
              "method": (e.get("method") or {}).get("name", ""), "statement": e.get("statement", ""), "condition": e.get("condition", ""),
              "falsify": e.get("falsify", ""), "exposure": e.get("exposure", ""), "chains": 0, "direct": 0, "patterns": [],
              "mi_categories": (e.get("evidence") or {}).get("mi_categories", []), "sample": [], "fired": []} for e in m["edges"]]
    return {"version": m.get("version"), "nodes": nodes, "edges": edges, "actions": m.get("actions", []), "built": True,
            "chains_total": 0, "chains_on_edges": 0}


MERGE_PROMPT = """두 답변이 있다. A는 온톨로지 기반 답변(최종 답변의 뼈대), B는 같은 질문에 대한 일반 에이전트 답변이다.
할 일: B에만 있고 A에는 없는 새로운 내용만 골라 additions로 낸다. A는 절대 바꾸지 않는다(A를 다시 쓰거나 요약하지 않는다).
- 새로운 내용: A에 없는 사실·데이터·리포트 근거·원인·위험·반증 조건. A와 같은 내용을 표현만 바꾼 것은 넣지 않는다.
- B의 판매 전망 숫자(기간 합계, 월평균, 시나리오 수치, 증감률 전망)는 넣지 않는다. 전망 수치는 A가 최종이다. A와 충돌하는 주장도 넣지 않는다.
- 각 addition은 한 문장이다. B의 태그([사실] [데이터] [리포트] [규칙] [추론] 등)와 chain id([653013-2] 형식)를 그대로 유지한다. B에 없는 숫자를 만들지 않는다.
- section은 A의 절 이름 중 하나: 결론, 근거, 인과 경로, 반증 조건, 근거 강도. 대부분 근거·인과 경로·반증 조건에 들어간다.
- target은 그 내용이 속한 A의 대상명(### 다음의 이름, 예: 아이오닉 5 (미국)). 대상이 하나면 그 이름.
- 새로운 내용이 없으면 additions는 빈 배열이다."""


def _merge_schema():
    return rr._object({"additions": {"type": "array", "items": rr._object({
        "target": {"type": "string"}, "section": {"type": "string", "enum": ["결론", "근거", "인과 경로", "반증 조건", "근거 강도"]},
        "text": {"type": "string"}})}})


def merge_answers(onto: str, additions: list[dict]) -> str:
    """Insert the general agent's new points into the ontology answer, at the end of their section, without touching
    anything already there. Each added line is marked [일반 에이전트]."""
    lines = onto.split("\n")
    blocks: list[tuple[str, int]] = [(ln[4:].strip(), i) for i, ln in enumerate(lines) if ln.startswith("### ")] or [("", 0)]

    def span(target: str) -> tuple[int, int]:
        idx = next((k for k, (name, _) in enumerate(blocks) if target and (target in name or name in target)), 0)
        start = blocks[idx][1]
        end = blocks[idx + 1][1] if idx + 1 < len(blocks) else len(lines)
        return start, end
    inserts: dict[int, list[str]] = {}
    for ad in additions:
        text = ad["text"].strip()
        if not text:
            continue
        lo, hi = span(ad.get("target", ""))
        head = next((i for i in range(lo, hi) if lines[i].startswith("## ") and lines[i][3:].strip().startswith(ad["section"])), None)
        if head is None:  # the section is missing in this block: append at the block's end
            inserts.setdefault(hi, []).append(f"- [일반 에이전트] {text}")
            continue
        end = next((i for i in range(head + 1, hi) if lines[i].startswith("## ") or lines[i].startswith("### ")), hi)
        while end - 1 > head and not lines[end - 1].strip():
            end -= 1
        body = [ln for ln in lines[head + 1:end] if ln.strip()]
        if ad["section"] == "인과 경로":
            nums = [int(m.group(1)) for ln in body if (m := re.match(r"\s*(\d+)\.", ln))]
            entry = f"{(max(nums) if nums else 0) + len(inserts.get(end, [])) + 1}. [일반 에이전트] {text}"
        elif ad["section"] in ("결론", "근거 강도"):
            entry = f"\n[일반 에이전트] {text}"
        else:
            entry = f"- [일반 에이전트] {text}"
        inserts.setdefault(end, []).append(entry)
    out = []
    for i, ln in enumerate(lines + [""]):
        out += inserts.get(i, [])
        if i < len(lines):
            out.append(ln)
    return "\n".join(out)


UNION_PROMPT = """두 글이 있다. A는 판매 전망 답변의 '결론' 절이고, B는 같은 전망에 대한 '판단 요약'이다.
두 글을 합쳐 하나의 결론을 쓴다. 두 글의 합집합이어야 한다:
- A와 B에 있는 사실·숫자·원인·위험·상방/하방 요인을 하나도 빠뜨리지 않는다(예: 물가와 심리 압력, 자율주행 로보택시 공급, 리베이트, 비수기 위험).
- 두 글에 같은 내용이 있으면 한 번만 쓴다. 숫자가 다르면 A의 숫자를 쓴다.
- 두 글에 없는 숫자나 사실을 만들지 않는다. 새로 계산하지 않는다.
- 순서: 전망 숫자(합계·월평균, 최근 실적 대비) → 가장 큰 원인 → 다른 원인과 상·하방 요인 → 위험 → 전년 대비(있으면).
- 한국어 문단 하나 또는 둘. 제목·목록·표는 쓰지 않는다. "Claude"·"LLM" 같은 모델 이름은 쓰지 않는다."""


def _conclusion_span(lines: list[str], label: str) -> tuple[int, int] | None:
    """(first body line, end) of the '## 결론' section inside the '### label' block."""
    blocks = [i for i, ln in enumerate(lines) if ln.startswith("### ")]
    start = next((i for i in blocks if label in lines[i] or lines[i][4:].strip() in label), blocks[0] if blocks else 0)
    nxt = next((i for i in blocks if i > start), len(lines))
    head = next((i for i in range(start, nxt) if lines[i].startswith("## 결론")), None)
    if head is None:
        return None
    end = next((i for i in range(head + 1, nxt) if lines[i].startswith("## ")), nxt)
    return head + 1, end


async def union_conclusions(answer: str, theses: dict[str, str]) -> str:
    """Last step: each target's conclusion becomes the union of itself and the stage 3 summary (thesis)."""
    from app.agents import llm
    lines = answer.split("\n")
    jobs = []
    for label, thesis in theses.items():
        span = _conclusion_span(lines, label)
        if not span or not thesis.strip():
            continue
        conclusion = "\n".join(lines[span[0]:span[1]]).strip()
        jobs.append((label, conclusion, thesis))

    async def one(conclusion: str, thesis: str) -> str:
        allowed = allowed_numbers({"a": conclusion, "b": thesis})
        user = json.dumps({"A": conclusion, "B": thesis}, ensure_ascii=False)
        for attempt in range(2):
            text = scrub((await llm.text_call(UNION_PROMPT, [{"role": "user", "content": user}])).strip())
            bad = [n for n in NUMBER.findall(text) if n.replace(",", "").rstrip(".") not in allowed]
            if not bad:
                return text
            user += f"\n\n두 글에 없는 숫자가 있다: {', '.join(bad)}. 두 글의 숫자만 써라."
        return conclusion + "\n\n" + thesis  # fallback: both texts, unchanged
    results = await asyncio.gather(*(one(c, t) for _, c, t in jobs)) if jobs and rr.is_configured() else []
    for (label, _, _), text in zip(jobs, results):
        lines = answer.split("\n")
        span = _conclusion_span(lines, label)
        if span:
            answer = "\n".join(lines[:span[0]] + [text, ""] + lines[span[1]:])
    return answer


NOTE_PROMPT = """당신은 자동차 산업 담당 기자다. 아래는 한 차종의 판매 그래프에 찍힌 표시(배지)들이다. 과거 표시는 판매가 꺾인 변곡점과 그 원인이고,
예측 표시는 예측 구간에서 판매가 바뀌는 지점과 그 원인이다. 각 표시를 그래프 위에 마우스를 올렸을 때 보일 짧은 설명으로 다시 쓴다.
- 표시마다 제목(headline) 한 줄과 본문(body) 1~2문장. 신문 기사처럼 쉽고 간결하게, 무엇이 왜 일어났는지(얼마나) 먼저.
- 원인(comment, more, causes)에 있는 내용만 쓴다. 숫자는 그 표시의 입력에 있는 값만 쓴다. 새 숫자·사실을 만들지 않는다.
- edge id, chain id, MI 등급([MI A] 등), 'C_SHARE' 같은 코드, '온톨로지'·'지도'·'규칙' 같은 내부 용어는 쓰지 않는다. 영어 원문은 한국어로 풀어 쓴다.
- 모델 이름은 쓰지 않는다. DLinear는 '딥러닝 정량분석'으로 쓴다.
- 원인이 '원인 미확인'이면 그렇게 짧게 쓴다."""


def _note_schema():
    return rr._object({"items": {"type": "array", "items": rr._object({
        "id": {"type": "integer"}, "headline": {"type": "string"}, "body": {"type": "string"}})}})


async def explain_notes(st: dict) -> None:
    """Rewrite the chart's turning-point notes (annotations) briefing-style: a headline and one or two plain sentences
    per badge, numbers only from that badge's own text. In place; a note that fails the number check keeps its text."""
    from app.agents import llm, onto_map
    notes = st.get("annotations") or []
    if not notes or not rr.is_configured():
        return
    m = onto_map.load()
    names = {e["id"]: onto_map.edge_name(m, e) for e in m["edges"]}
    items = [{"id": i, "month": a["month"], "phase": "과거 실적" if a["phase"] == "past" else "예측", "kind": a["kind"],
              "direction": a["direction"], "units": a.get("units"), "comment": a.get("comment", ""), "more": a.get("more") or [],
              "causes": [names.get(r, r) for r in a.get("rules") or []]} for i, a in enumerate(notes)]
    out = await llm.json_call(NOTE_PROMPT, json.dumps({"car": st.get("label"), "notes": items}, ensure_ascii=False), "notes", _note_schema())
    for it in out.get("items", []):
        i = it.get("id")
        if not isinstance(i, int) or not 0 <= i < len(notes):
            continue
        src = items[i]
        allowed = allowed_numbers(src)
        text = f"{it.get('headline', '')} {it.get('body', '')}"
        if any(n.replace(",", "").rstrip(".") not in allowed for n in NUMBER.findall(text)):
            continue  # a number not in this badge's own text: keep the original
        notes[i]["headline"] = scrub(it.get("headline", "").strip())
        notes[i]["body"] = scrub(it.get("body", "").strip())


async def _general_agent(question: str, tries: int = 2) -> dict[str, Any]:
    """The general agent's (v2 persona) answer to the same question, collected from its stream. A stream cut off
    mid-way (connection closed) is asked again once."""
    for attempt in range(tries):
        got = await _general_once(question)
        if not got["error"] or attempt == tries - 1:
            return got
        await asyncio.sleep(2)
    return got


async def _general_once(question: str) -> dict[str, Any]:
    from app.agents import persona_agent
    text, sources, error = [], [], None
    async for raw in persona_agent.ask_stream(question):
        for part in raw.split("\n\n"):
            if not part.startswith("data: "):
                continue
            ev = json.loads(part[6:])
            if ev.get("event") == "answer_chunk":
                text.append(ev["chunk"])
            elif ev.get("event") == "answer_complete":
                sources = ev.get("sources", [])
            elif ev.get("event") == "error":
                error = ev.get("message")
    return {"answer": "".join(text), "sources": sources, "error": error}


def _cited_reports(text: str) -> list[dict[str, str]]:
    """Reports behind every chain id cited in the text (the same lookup the general agent uses)."""
    from app.agents import persona, persona_agent
    sales = persona.load_sales()
    ctx = persona.context_at(persona.load_sources(), max(query_parser.market_cutoffs(sales).values()))
    return persona_agent.cited_sources(text, ctx)


ROUTE_PROMPT = """질문 하나를 분류한다. 이 시스템의 '온톨로지 답변'은 이름이 나온 차종의 판매(대수)를 다룬다: 향후 판매 전망·예측,
시나리오별 판매, 판매가 왜 늘거나 줄었는지(변곡점), 지난달 판매 코멘트. 그 밖의 질문(차종의 사양·가격·배터리·공급사·생산지 같은 사실,
회사·시장·정책 질문 등)은 '일반'이다. 질문이 차종 판매의 앞날이나 판매 변화의 원인을 묻는다면 ontology, 아니면 general로 답한다."""


async def decide_route(question: str) -> dict[str, Any]:
    """Rules first (query_parser.route); only a car named without a sales word is asked to a small classifier."""
    r = await asyncio.to_thread(query_parser.route, question, load_kb()["targets"])
    if r["ambiguous"] and rr.is_configured():
        from app.agents import llm
        try:
            out = await llm.json_call(ROUTE_PROMPT, question, "route", rr._object({
                "route": {"type": "string", "enum": ["ontology", "general"]}, "reason": {"type": "string"}}), max_tokens=2000)
            r = {**r, "route": out["route"], "reason": out.get("reason") or r["reason"], "by": "classifier"}
        except Exception:  # noqa: BLE001 — keep the rule's answer
            pass
    return r


async def _bypass(question: str, routed: dict[str, Any]):
    """Events for a question the ontology does not cover: the general agent's answer, streamed, then a final record."""
    from app.agents import persona_agent
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    yield {"type": "route", "route": "general", "reason": routed["reason"],
           "text": "온톨로지가 다루는 차종 판매 질문이 아니어서 일반 에이전트가 답합니다"}
    text, sources, error = [], [], None
    for attempt in range(2):  # a stream cut off before any text is asked again once
        text, sources, error = [], [], None
        async for raw in persona_agent.ask_stream(question, allow_no_target=True):
            for part in raw.split("\n\n"):
                if not part.startswith("data: "):
                    continue
                ev = json.loads(part[6:])
                if ev.get("event") == "answer_chunk":
                    text.append(ev["chunk"])
                    yield {"type": "answer_chunk", "text": ev["chunk"]}
                elif ev.get("event") == "answer_complete":
                    sources = ev.get("sources", [])
                elif ev.get("event") == "error":
                    error = ev.get("message")
        if not error or text or attempt:
            break
        await asyncio.sleep(2)
    if error and not text:
        yield {"type": "error", "text": f"일반 에이전트 답변 실패: {error}"}
        return
    answer = re.sub(r"^\s*\**질문 해석[^\n]*\n+", "", "".join(text))  # the parser's line is not part of the answer
    if sources:
        answer += "\n\n## 인용한 보고서\n" + "\n".join(
            f"{i}. [{src['title']}]({src['url']})" if src.get("url") else f"{i}. {src['title']}" for i, src in enumerate(sources, 1))
    yield {"type": "final", "mode": "general", "trace_id": None, "answer": scrub(answer), "rejected_numbers": [], "sources": sources,
           "created_at": created, "first_question": question, "question": question, "cached": False, "trace": None, "stage3": {},
           "route": {"route": "general", "reason": routed["reason"], "by": routed.get("by", "rule")}}


async def ask_stream(question: str):
    """Newline-delimited JSON events while the ontology runs for the question: the map, each edge as it is computed,
    DLinear, stage 3 decisions, then the final synthesis streamed as text and the full record."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(kind: str, data: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, {"type": kind, **data})

    def line(ev: dict) -> str:
        return scrub(json.dumps(ev, ensure_ascii=False)) + "\n"  # no model name anywhere on screen

    routed = await decide_route(question)
    if routed["route"] == "general":  # outside the ontology: the general agent answers, nothing of the map runs
        async for ev in _bypass(question, routed):
            yield line(ev)
        return
    first = routed["query"]
    if routed["route"] == "clarify" or first.get("unresolved"):
        trace = await asyncio.to_thread(reason, question)
        yield line({"type": "final", "trace_id": trace["trace_id"], "mode": "clarify", "answer": trace["clarification"], "rejected_numbers": [],
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_question": question, "question": question,
                    "cached": False, "trace": trace, "stage3": {}, "sources": []})
        return
    yield line({"type": "map", "map": map_view()})
    general_job = asyncio.ensure_future(_general_agent(question))  # runs alongside; merged into the answer at the end
    job = asyncio.ensure_future(asyncio.to_thread(reason, question, emit))
    while not job.done() or not queue.empty():
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=0.5)
            yield line(ev)
        except asyncio.TimeoutError:
            continue
    try:
        trace = job.result()
    except Exception as exc:  # noqa: BLE001
        yield line({"type": "error", "text": f"{type(exc).__name__}: {exc}"})
        return
    stage3 = trace.pop("_stage3", {})
    # the chart badges are rewritten briefing-style while the answer is being written
    notes_job = asyncio.ensure_future(asyncio.gather(*(explain_notes(st) for st in stage3.values()), return_exceptions=True))
    yield line({"type": "stage", "stage": 4, "text": "종합: 지나온 경로의 추론 결과를 모아 답변을 씁니다"})
    answer, mode, rejected = await narrate(trace)  # validated; not shown until the merge is done
    answer = scrub(answer)
    yield line({"type": "stage", "stage": 5, "text": "일반 에이전트 답변의 새 내용을 합칩니다"})
    general = await general_job
    merged, additions = answer, []
    if general["answer"] and rr.is_configured():
        from app.agents import llm
        try:
            out = await llm.json_call(MERGE_PROMPT, json.dumps({"A": answer, "B": general["answer"]}, ensure_ascii=False), "merge", _merge_schema())
            additions = out.get("additions", [])
            merged = merge_answers(answer, additions)
        except Exception as exc:  # noqa: BLE001
            yield line({"type": "warning", "text": f"일반 에이전트 답변 합치기 실패: {exc}"})
    elif general["error"]:
        yield line({"type": "warning", "text": f"일반 에이전트 답변 실패: {general['error']}"})
    # last step: each conclusion becomes the union of itself and the stage 3 summary
    theses = {r["label"]: (r.get("reasoning") or {}).get("thesis", "") for r in trace["targets"] if not r.get("out_of_range")}
    if any(theses.values()):
        yield line({"type": "stage", "stage": 6, "text": "결론과 3단계 판단 요약을 합칩니다"})
        try:
            merged = await union_conclusions(merged, theses)
        except Exception as exc:  # noqa: BLE001
            yield line({"type": "warning", "text": f"결론 합치기 실패: {exc}"})
    # cited reports: everything the general agent cited, plus any report cited in the merged answer
    seen, sources = set(), []
    for src in list(general["sources"]) + await asyncio.to_thread(_cited_reports, merged):
        if src["url"] + src["title"] not in seen:
            seen.add(src["url"] + src["title"])
            sources.append(src)
    if sources:
        merged += "\n\n## 인용한 보고서\n" + "\n".join(
            f"{i}. [{src['title']}]({src['url']})" if src.get("url") else f"{i}. {src['title']}" for i, src in enumerate(sources, 1))
    merged = scrub(merged)
    try:
        await notes_job
    except Exception:  # noqa: BLE001 — the notes keep their original text
        pass
    record = {"trace_id": trace["trace_id"], "mode": mode, "answer": merged, "rejected_numbers": rejected,
              "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_question": question,
              "ontology_answer": answer, "general_answer": scrub(general["answer"]), "merged_additions": additions, "sources": sources}
    DECISIONS.mkdir(parents=True, exist_ok=True)
    (DECISIONS / f"{trace['trace_id']}_llm.json").write_text(json.dumps({**record, "trace": trace}, ensure_ascii=False, indent=2), encoding="utf-8")
    yield line({"type": "final", **record, "question": question, "cached": False, "trace": trace, "stage3": stage3})
