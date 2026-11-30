"""Stage 2 — secondary knowledge ("2차 지식") from the ontology only.

Built once per data update by running every kinetic rule over every target. It uses the ontology
(rules, events, mechanisms and links, vehicles, plants, competition, report evidence) and observed
sales facts. It never reads stage 1 (DLinear) output, so the two stages stay independent and
stage 3 can compare them.

Per target the knowledge holds a qualitative view:
  signals     forward-looking verdicts: rule, direction (up/down/mixed), affected months, strength,
              cause, causal path, report evidence, and — where the rule rests on a past event —
              the change measured in actual sales at that event (a) and analyst figures from
              reports (b, added by analyst_figures.py)
  history     turning points and sharp moves in actual sales, each linked to causes (events,
              plant switches, launch, report claims) or marked "원인 미확인"
  outlook     net direction for the next 3, 6 and 12 months from the signals
  facts       recent actuals, base-effect months, data gaps, plant, battery, segment share
Files: data/ontology/dynamic/knowledge/<snapshot>.json and index.json (build history).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from app.agents import mi_facts, onto_engine as E, query_parser
from app.agents import report_reasoning as rr
from app.agents.persona import month_end, shift


def persona_month_end(month: str) -> str:
    return month_end(month).isoformat()

KNOWLEDGE_DIR = E.ONTO / "dynamic/knowledge"
INDEX = KNOWLEDGE_DIR / "index.json"
PATH_MONTHS = query_parser.MAX_FORECAST
CODE_FILES = ["onto_engine.py", "onto_map.py", "knowledge.py", "briefing.py", "query_parser.py", "analyst_figures.py", "mi_facts.py", "europe.py", "macro_rules.py"]
_lock = threading.Lock()
STRENGTH = {3: "강", 2: "중", 1: "약"}


def code_version() -> str:
    digest = hashlib.sha256()
    for name in CODE_FILES:
        path = Path(__file__).parent / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


# --- forward signals ------------------------------------------------------------------------------

def _outlook(signals: list[dict], months: list[str]) -> dict[str, Any]:
    """Direction for the next 3, 6 and 12 months from the sizes the map computed (sum of the edges' measured effects,
    averaged over the window). Edges without a measured size do not vote; they are listed apart."""
    out = {}
    for n in (3, 6, 12):
        span = months[:n]
        sized = [s for s in signals if s["measured"]["available"] and any(s["measured"]["by_month"].get(m) for m in span)]
        per = {s["edge"]: round(sum(s["measured"]["by_month"].get(m, 0) for m in span) / n, 1) for s in sized}
        total = round(sum(per.values()), 1)
        direction = "상승" if total > 1 else "하강" if total < -1 else "보합(지도 계산 ±1% 이내)"
        out[str(n)] = {"months": f"{span[0]}–{span[-1]}", "direction": direction, "score": total, "by_edge": per,
                       "up": [k for k, v in per.items() if v > 0], "down": [k for k, v in per.items() if v < 0],
                       "unsized": [s["edge"] for s in signals if not s["measured"]["available"] and set(span) & set(s["months"])]}
    return out


# --- past: turning points and their causes ----------------------------------------------------------

def _turning_points(s: dict[str, int], cutoff: str, lookback: int = 36) -> list[dict[str, Any]]:
    """Peaks, troughs (3-month average, ±3 months, a 20% swing) and sharp single-month moves (≥35%) in actual sales."""
    span = [m for m in E.months(shift(cutoff, -lookback + 1), cutoff) if m in s]
    if len(span) < 7:
        return []
    vals = [s[m] for m in span]
    sm = [mean(vals[max(0, i - 1):i + 2]) for i in range(len(vals))]
    points = []
    for i in range(3, len(sm) - 1):
        window = sm[max(0, i - 3):i + 4]
        before, after = sm[max(0, i - 3)], sm[min(len(sm) - 1, i + 3)]
        if sm[i] == max(window) and sm[i] > 0 and (sm[i] - min(before, after)) / sm[i] >= 0.2:
            points.append({"month": span[i], "kind": "고점", "direction": "down", "units": vals[i], "avg3": round(sm[i])})
        elif sm[i] == min(window) and max(before, after) > 0 and (max(before, after) - sm[i]) / max(before, after) >= 0.2:
            points.append({"month": span[i], "kind": "저점", "direction": "up", "units": vals[i], "avg3": round(sm[i])})
    for i in range(1, len(vals)):
        if vals[i - 1] and abs(vals[i] / vals[i - 1] - 1) >= 0.35 and not any(p["month"] == span[i] for p in points):
            change = round((vals[i] / vals[i - 1] - 1) * 100, 1)
            points.append({"month": span[i], "kind": "급등" if change > 0 else "급락", "direction": "up" if change > 0 else "down",
                           "units": vals[i], "change_pct": change})
    return sorted(points, key=lambda p: p["month"])


# --- one target -------------------------------------------------------------------------------------

def target_knowledge(kb: dict, t: dict, common: str, chains: list[dict], evidence: dict | None = None,
                     chains_by_id: dict | None = None, on_edge=None) -> dict[str, Any]:
    s = kb["sales"].get(t["target"], {})
    cutoff = min(common, max(s)) if s else common
    gap = E.months(shift(cutoff, 1), common) if cutoff < common else []
    months = [shift(cutoff, i) for i in range(1, len(E.months(shift(cutoff, 1), shift(common, PATH_MONTHS))) + 1)]
    from app.agents import onto_map
    evidence = evidence if evidence is not None else onto_map.attach_evidence(kb, chains)
    chains_by_id = chains_by_id if chains_by_id is not None else {c["id"]: c for c in chains}
    result = onto_map.evaluate(kb, t, cutoff, months, evidence, chains_by_id, on_edge)
    signals, verdicts = result["signals"], result["verdicts"]
    bad = E.abnormal_months(kb, t)
    last3 = [shift(cutoff, -i) for i in (2, 1, 0)]
    made = E.origin(kb, t["model"], t["market"], cutoff)
    seg_r = E.check(kb, {"id": "C_SHARE", "check": "segment_share", "params": {}}, t, cutoff, 3,
                    {**E.baseline(kb, t, cutoff, 3), "horizon_months": months[:3], "window": months[:3]})
    seg = seg_r if seg_r["status"] == "fired" else None  # observe(C_SHARE): segment share trend
    return {
        "target": t["target"], "label": t["label"], "market": t["market"], "role": t["role"], "model": t["model"],
        "measure": E.MEASURE.get(t["market"], "판매"), "cutoff": common, "data_last_month": cutoff, "data_gap": gap,
        "data_gap_note": (f"{gap[0] if len(gap) == 1 else gap[0] + '–' + gap[-1]} 실적 미공개(출처에 아직 없음, 분기 보고 업체일 수 있음)" if gap else ""),
        "first_month": min(s) if s else None, "is_launch": E.is_launch(t, s),
        "production": {"plant": made["plant"], "country": made["country"], "verified": made["verified"]} if made else None,
        "battery_product": next((x["battery_product"] for x in kb["supply"] if x["target"] == t["model"] and x["market"] == t["market"]), None),
        "facts": {"recent": [{"month": m, "units": s[m]} for m in [shift(cutoff, -i) for i in range(5, -1, -1)] if m in s],
                  "last3_avg": round(mean([s[m] for m in last3 if m in s])) if any(m in s for m in last3) else None,
                  "last3_yoy_pct": round((sum(s[m] for m in last3) / sum(s[shift(m, -12)] for m in last3) - 1) * 100, 1)
                  if all(m in s and shift(m, -12) in s for m in last3) and sum(s[shift(m, -12)] for m in last3) else None,
                  "last3_yoy_distorted": any(shift(m, -12) in bad for m in last3),
                  "last3_yoy_distortion": sorted({f"{bad[shift(m, -12)][0]['name']} ({E.WINDOW_KIND[bad[shift(m, -12)][1]]})"
                                                  for m in last3 if shift(m, -12) in bad})},
        "history": {m: s[m] for m in sorted(s) if m <= cutoff},
        "abnormal": {m: f"{e['name']} ({E.WINDOW_KIND[k]})" for m, (e, k) in sorted(bad.items())},
        "forecast_months": months,
        "signals": signals,
        "rules": verdicts,
        "outlook": _outlook(signals, months),
        "turning_points": [onto_map.explain(kb, t, p, chains, evidence, chains_by_id) for p in _turning_points(s, cutoff)],
        "map": result["packet"],
        "segment": {k: seg[k] for k in ("segment", "segment_yoy", "share_now", "share_then")} if seg else None,
        "mi": mi_facts.context(kb, t, cutoff, months[:12]),
    }


# --- build, store, load -----------------------------------------------------------------------------

def _index() -> list[dict[str, Any]]:
    return json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []


def load(snapshot: str) -> dict[str, Any] | None:
    path = KNOWLEDGE_DIR / f"{snapshot}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def build(kb: dict | None = None) -> dict[str, Any]:
    kb = kb or E.load_kb()
    common = min(E.market_cutoffs(kb).values())
    chains = rr._all_chains()
    from app.agents import onto_map
    evidence = onto_map.attach_evidence(kb, chains)  # action attach_evidence: once per build
    by_id = {c["id"]: c for c in chains}
    targets = {t["target"]: target_knowledge(kb, t, common, chains, evidence, by_id) for t in kb["targets"] if kb["sales"].get(t["target"])}
    from app.agents import analyst_figures, briefing
    mi = kb["mi"]
    mi_chains = [mi_facts.as_chain(f) for f in mi["facts"] if f["market"] in ("US", "EU", "KR") and f["kind"] == "fact"]
    # (b) may cite what was published by the time of the newest input: the data cutoff, or the MI snapshot date if later
    known_by = max(persona_month_end(common), mi["folder"] if mi["folder"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", mi["folder"]) else "",
                   mi["news_folder"] or "")
    analyst_figures.attach(targets, chains + mi_chains, common, known_by)
    history = _index()
    previous = load(history[-1]["snapshot"]) if history and history[-1]["snapshot"] != kb["snapshot"] else None
    if previous and previous.get("stage") != 2:
        previous = None
    knowledge = {
        "stage": 2, "snapshot": kb["snapshot"], "engine": E.ENGINE_VERSION, "code": code_version(),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "cutoff": common,
        "inputs": {"targets": len(targets), "nodes": len(kb["map"]["nodes"]), "edges": len(kb["map"]["edges"]), "events": len(kb["events"]),
                   "mechanisms": len(kb["graph"]["mechanisms"]), "chains": len(chains),
                   "latest_chain": max((c["date"] for c in chains), default=None),
                   "mi": {**mi["summary"], "folder": mi["folder"], "news_folder": mi["news_folder"], "files": mi["files"]}, "known_by": known_by,
                   "sales_last_month": {tid: v["data_last_month"] for tid, v in targets.items()}},
        "uses": "온톨로지 지도(map.yaml: 노드·edge·action)와 그 입력(사건·실적·거시 시계열·시장 정보 MI·리포트 근거)만 사용. DLinear 예측은 사용하지 않음.",
        "map_version": kb["map"].get("version"), "edge_evidence": {k: len(v["chain_ids"]) for k, v in evidence.items()},
        "previous": previous["snapshot"] if previous else None,
        "targets": targets,
    }
    knowledge["briefing"] = briefing.make(knowledge, previous)
    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    (KNOWLEDGE_DIR / f"{kb['snapshot']}.json").write_text(json.dumps(knowledge, ensure_ascii=False, indent=1), encoding="utf-8")
    history = [h for h in history if h["snapshot"] != kb["snapshot"]] + [
        {"snapshot": kb["snapshot"], "built_at": knowledge["built_at"], "cutoff": common, "engine": E.ENGINE_VERSION,
         "stage": 2, "items": len(knowledge["briefing"]["items"]), "previous": knowledge["previous"]}]
    INDEX.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")
    return knowledge


def current(kb: dict | None = None) -> dict[str, Any]:
    """Stage 2 knowledge. A build spends LLM calls, so reading never builds while any stored build exists: the build for
    the current snapshot (data, MI, news, series, map) if there is one, else the latest stored build marked `stale`
    (inputs changed since). Rebuilding takes an explicit build() (POST /knowledge/build)."""
    kb = kb or E.load_kb()
    with _lock:
        found = load(kb["snapshot"])
        if found and found.get("stage") == 2:
            return found
        for entry in reversed(_index()):
            old = load(entry["snapshot"]) if entry.get("snapshot") else None
            if old and old.get("stage") == 2:
                return {**old, "stale": True, "stale_note": f"입력(데이터·지도 등)이 바뀌었지만 재생성 전 — 저장된 {old['snapshot']} 사용"}
        return build(kb)


def history() -> list[dict[str, Any]]:
    return list(reversed(_index()))
