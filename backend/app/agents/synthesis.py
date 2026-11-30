"""Stage 3 — synthesis: DLinear's quantitative forecast (stage 1) + the ontology's qualitative knowledge (stage 2).

Per target:
  1. start from the DLinear 24-month path
  2. reliability: on DLinear's own backtest (models retrained at past cutoffs), pick how much to pull
     toward the recent actual level (0-100%) by the smallest 3-month error
  3. each stage 2 signal gets a size: an LLM weighs (a) the change measured in actual sales at the
     past event and (b) the analysts' figures from reports, and states its reason. The size must stay
     near (a)/(b); outside that it is asked once more, then clipped and flagged
  4. final path = base × (1 + sum of the month's signal effects)
  5. direction check: DLinear vs the ontology's outlook (agree / disagree / no ontology signal)
  6. chart annotations: past turning points with causes (stage 2), where each signal starts acting,
     and peaks/troughs of the final path with what drives them
Built once per (stage 1 version, stage 2 snapshot); LLM decisions are cached by their inputs, so a
rebuild gives the same numbers. Stored in data/ontology/dynamic/synthesis/.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median
from typing import Any


from app.agents import dlinear, europe, knowledge, onto_engine as E
from app.agents import report_reasoning as rr
from app.agents.persona import shift
from app.config import get_settings

SYN_DIR = E.ONTO / "dynamic/synthesis"
DECISION_CACHE = SYN_DIR / "decisions"
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)
NO_BACKTEST_WEIGHT = 0.0  # stage 1 keeps no backtest: start from DLinear; dlinear_check decides any correction
BUCKETS = ("1", "3", "6", "12")
MAX_EFFECT = 50.0
ARROW = {"up": "▲", "down": "▼", "mixed": "◆"}
_lock = threading.Lock()


PERSONA_DIR = E.ONTO.parents[1] / "agents/hyundai_analyst"
PERSONA_FILES = ("soul.md", "agent.md", "skills.md", "knowledge.md")


def code_version() -> str:
    digest = hashlib.sha256()
    for name in ("synthesis.py", "dlinear.py", "stage1_data.py", "europe.py"):
        digest.update((Path(__file__).parent / name).read_bytes())
    for name in PERSONA_FILES:  # stage 3 reasons with the persona files, so a change to them rebuilds it
        path = PERSONA_DIR / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _section(text: str, start: str, end: str | None) -> str:
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find(end, i + len(start)) if end else -1
    return text[i:j if j > 0 else None].strip()


def persona_context() -> str:
    """The four persona files in full for the stage 3 judgment (knowledge.md is the ontology map with its evidence)."""
    read = lambda n: (PERSONA_DIR / n).read_text(encoding="utf-8") if (PERSONA_DIR / n).exists() else ""
    knowledge = read("knowledge.md")
    return "\n\n".join(x for x in [
        "## soul.md\n" + read("soul.md"),
        "## agent.md\n" + read("agent.md"),
        "## skills.md\n" + read("skills.md"),
        "## knowledge.md\n" + knowledge,
    ] if x.strip())


# --- 2. reliability of DLinear vs the recent actual level -------------------------------------------

def _reliability(d: dict, history: dict[str, int]) -> dict[str, Any]:
    by_w: dict[float, dict[str, list[float]]] = {w: {b: [] for b in BUCKETS} for w in WEIGHTS}
    for run in d.get("backtest_runs", []):
        cut = run["cutoff"]
        last3 = [history.get(shift(cut, -i)) for i in (2, 1, 0)]
        if None in last3:
            continue
        level = mean(last3)
        for b in BUCKETS:
            rows = run["path"][:int(b)]
            actual = [history.get(r["month"]) for r in rows]
            if len(rows) < int(b) or None in actual or not sum(actual):
                continue
            for w in WEIGHTS:
                pred = sum(r["forecast"] * (1 - w) + level * w for r in rows)
                by_w[w][b].append(abs(pred / sum(actual) - 1) * 100)
    score = {w: (median(v["3"]) if v["3"] else None) for w, v in by_w.items()}
    usable = {w: s for w, s in score.items() if s is not None}
    # No backtest (stage 1 keeps none): start from DLinear as it is; the recent-fit check (dlinear_check) corrects it
    weight = min(usable, key=lambda w: (round(usable[w], 1), w)) if usable else NO_BACKTEST_WEIGHT
    record = {b: {"n": len(by_w[weight][b]), "median_ape": round(median(by_w[weight][b]), 1) if by_w[weight][b] else None}
              for b in BUCKETS}
    return {"weight": weight, "candidates": [{"weight": w, "median_ape_3m": round(s, 1) if s is not None else None,
                                              "n": len(by_w[w]["3"])} for w, s in score.items()],
            "record": record, "has_backtest": bool(usable)}


FIT_TOL = 15.0  # % — DLinear's recent fit error within this is "fits"


def dlinear_check(d: dict, history: dict[str, int], weight: float, months: list[str], dl_rows: dict[str, int],
                  abnormal: set[str] | None = None) -> dict[str, Any]:
    """Has DLinear fitted the latest months, and is the base corrected if not?
    recent: the latest 3 months outside policy windows — the final model's fitted value (that month predicted from the
            months before it) against the actual; bias = Σfitted / Σactual − 1. Stage 1 keeps no backtest.
    now:    DLinear's next 3 months against the recent 3-month level and the latest actual month
    correction: if the last 3 one-month-ahead errors all point the same way and the bias is beyond ±15%, the weight on the
            recent level is raised to the one that fits these 3 months best (recency correction); the residual gap of the
            corrected base against the latest actual is reported, so stage 3 states whether the correction was enough."""
    fitted = d.get("fitted") or {}
    abnormal = abnormal or set()
    hm = sorted(history)
    if len(hm) < 4:
        return {"ok": False, "note": "실적이 짧아 최근 적합도 점검 불가"}
    last = hm[-1]
    recent = []
    for mo in [m for m in hm if m in fitted and history.get(m) and m not in abnormal][-3:]:
        fc = fitted[mo]
        cut = shift(mo, -1)
        lv = [history.get(shift(cut, -i)) for i in (2, 1, 0)]
        recent.append({"month": mo, "forecast": round(fc), "actual": history[mo], "error_pct": round((fc / history[mo] - 1) * 100, 1),
                       "level_at_cutoff": round(mean(lv)) if None not in lv else None})
    if not recent:
        return {"ok": False, "note": "최근 달의 적합값 없음 — 적합도 점검 불가"}
    bias = round((sum(r["forecast"] for r in recent) / sum(r["actual"] for r in recent) - 1) * 100, 1)
    same = len(recent) >= 2 and (all(r["error_pct"] > 0 for r in recent) or all(r["error_pct"] < 0 for r in recent))
    verdict = "잘 맞음" if abs(bias) <= FIT_TOL else ("과대 예측" if bias > 0 else "과소 예측") + (
        f" (최근 {len(recent)}개월 연속 같은 방향)" if same else " (점검 가능한 달 1개뿐)" if len(recent) < 2 else " (방향 엇갈림)")
    run3 = None
    level = round(mean(history[m] for m in hm[-3:]))
    nxt = [dl_rows[m] for m in months[:3] if m in dl_rows]
    dl3 = round(mean(nxt)) if nxt else None
    new_w, why = weight, "보정 불필요 (최근 오차가 허용 범위 안)"
    if abs(bias) > FIT_TOL and same and all(r["level_at_cutoff"] for r in recent):
        def err(w: float) -> float:
            return abs(sum(r["forecast"] * (1 - w) + r["level_at_cutoff"] * w for r in recent) / sum(r["actual"] for r in recent) - 1)
        best = min(WEIGHTS, key=lambda w: (round(err(w), 4), -w))
        if best > weight:
            new_w = best
            why = f"최근 3개월 {verdict} → 최근 실적 수준 가중을 {round(weight * 100)}%에서 {round(best * 100)}%로 올림 (최근 3개월 오차가 가장 작은 비율)"
        else:
            why = f"최근 3개월 {verdict}지만 기존 가중 {round(weight * 100)}%가 이미 최근 3개월에 가장 잘 맞는 비율"
    elif abs(bias) > FIT_TOL:
        why = f"최근 오차 {bias:+.1f}%지만 " + ("점검 가능한 달이 1개뿐이라" if len(recent) < 2 else "방향이 엇갈려") + " 체계적 편향으로 보지 않음 — 가중 유지"
    base3 = round(dl3 * (1 - new_w) + level * new_w) if dl3 is not None else level
    resid = round((base3 / history[last] - 1) * 100, 1) if history[last] else None
    still = same and resid is not None and abs(resid) > FIT_TOL and (resid > 0) == (bias > 0) and abs(bias) > FIT_TOL
    return {"ok": True, "last": last, "recent": recent, "bias_pct": bias, "same_direction": same, "verdict": verdict, "run3": run3,
            "now": {"dlinear_next3_avg": dl3, "recent_level": level, "last_actual": history[last],
                    "vs_level_pct": round((dl3 / level - 1) * 100, 1) if dl3 and level else None,
                    "vs_last_pct": round((dl3 / history[last] - 1) * 100, 1) if dl3 and history[last] else None},
            "weight_before": weight, "weight_after": new_w, "corrected": new_w != weight, "correction": why,
            "base_next3_avg": base3, "residual_vs_last_pct": resid,
            "still_off": still,
            "note": (f"보정 후 기준({base3:,}대)도 최신 실적({history[last]:,}대)보다 {resid:+.1f}% — 최근 3개월 평균 수준 자체가 "
                     f"{'하락' if resid > 0 else '상승'} 추세를 늦게 따라감. "
                     "남은 차이는 2단계 점유율·수요 edge(C_EVSHARE>C_SHARE 등)와 종합 판단에서 다뤄야 한다") if still else ""}


# --- 3. size of each ontology signal: (a) measured + (b) analysts, weighed by the LLM ----------------

PROMPT = """당신은 SK On 배터리 탑재 EV 판매 예측의 종합 담당 애널리스트다.
DLinear(정량 모델)의 월별 예측에, 온톨로지 지도가 계산한 경로(작동한 edge)의 효과를 반영할 크기를 정한다.
2단계는 지도(map.yaml)의 edge로만 계산됐다. 입력:
 - paths: 작동한 effect edge. 각 edge에는 인과 진술(statement), 도착 구성요소(component: C_MARKET 시장 수요 /
   C_EVSHARE EV 비중 / C_SHARE EV 안 점유율 / C_SUPPLY 공급 / T 판매일), 상류 귀속(upstream: 이 변수의 변화가
   어디서 왔는지, 크기 없음), 데이터 등급(grade), 근거가 붙어 있다.
   (a) 실측: edge의 계산 결과(월별 %). 거시·에너지 edge는 '최근 실적에 아직 반영되지 않은 추가 효과'다.
   (b) 애널리스트·시장 정보 수치(원문 표기, chain id, MI 등급 A/B/C).
 - map: 구성요소별 합계(components), 지도가 계산한 차종 판매 효과(implied_by_month = 구성요소 곱),
   상충 경로(conflicts), 크기를 잴 수 없는 edge(unmeasured), 지도 설명력(fit: 최근 전년 대비 변화 중 지도가 설명한 몫),
   외부 전망(outlook_mi).
할 일: edge마다 이번 예측에 적용할 효과(effect_pct, 그 구성요소에 대한 %)를 정하고 이유를 한국어 1~2문장으로 쓴다.
- (a)와 (b)를 모두 고려한다. 둘이 있으면 비교해 어느 쪽을 얼마나 믿는지 밝히고 (a) 값과 (b) 수치·chain id를 인용한다.
  하나만 있으면 그것을 근거로 하고, 둘 다 없으면 0으로 둔다.
- 효과는 (a)·(b) 값의 범위에서 ±10%p 이상 벗어나지 않는다. DLinear가 이미 그 흐름을 반영했다고 보면 줄인다(0 포함).
- 이유에는 edge id를 반드시 쓴다(예: V_FUEL>C_EVSHARE). 상류 귀속이 있으면 원인 사건까지 밝힌다(예: 이란 전쟁 → 연료 가격).
- 귀속(upstream)은 크기를 따로 더하지 않는다. 같은 원인이 두 edge에 나타나면 한 번만 반영한다.
- 지도 설명력(fit)이 낮으면 지도 밖 요인이 크다는 뜻이므로 효과를 보수적으로 잡는다.
- MI 근거의 등급: A 정부·공식, B 리서치·언론, C 같은 원문의 다른 사실(간접). 등급이 낮을수록 보수적으로 잡고 등급을 밝힌다.
- 유가(연료 가격)는 EV 판매에 가장 큰 변수다. 다만 (a)가 0이면(과거 관계가 약하거나 반대) 그 이유를 밝히고 (b)와 페르소나 지식으로 판단한다.
- 유럽 대상의 예측 대상은 유럽 전체(EU+EFTA+UK) 판매다. 독일 판매는 대리 지표이고 최종 수치는 유럽 전체로 환산된다.
  영국·프랑스 등 독일 밖 나라의 정보도 적극 반영하되, 한 나라의 효과는 그 나라의 유럽 BEV 비중(europe.country_share_pct)만큼 작용한다.
- 아래 '페르소나와 지식'(soul.md·agent.md·skills.md·knowledge.md)의 신념과 판단 순서를 따른다.
- dlinear_check: DLinear가 최근 3개월에 잘 맞았는지(recent: 최종 모델 적합값 vs 실적, bias_pct), 맞지 않았다면 기준을
  보정했는지(corrected, weight_before→weight_after), 보정 후에도 최신 실적과 차이가 남는지(still_off, residual_vs_last_pct)다.
  still_off가 true면 남은 차이와 같은 방향의 edge(예: 점유율 하락 C_EVSHARE>C_SHARE, 수요 감소 C_MARKET)를 (a) 범위 안에서 줄이지 말고,
  DLinear가 이미 반영했다고 보고 효과를 깎지도 않는다. 이유에 DLinear 최근 오차를 밝힌다.
- map.capture: EV 수요 증가분을 이 차종과 경쟁차가 각각 얼마나 가져갔는지. map.demand: 신차 수요 추세와 물가·심리 등 거시 압력.
  이 둘을 근거로 점유율·시장 edge의 크기를 판단한다.
- basis_used: a / b / both / none."""

SCHEMA = rr._object({"decisions": {"type": "array", "items": rr._object({
    "rule": {"type": "string"}, "effect_pct": {"type": "number"}, "basis_used": {"type": "string", "enum": ["a", "b", "both", "none"]},
    "rationale": {"type": "string"}})}})


def _bounds(sig: dict) -> tuple[float, float] | None:
    vals = list(sig["measured"]["by_month"].values()) + [f["value_pct"] for f in sig.get("analyst", []) if f.get("value_pct") is not None]
    if not vals:
        return None
    return min(vals + [0.0]) - 10, max(vals + [0.0]) + 10


def _fallback(sig: dict) -> dict:
    a = list(sig["measured"]["by_month"].values())
    b = [f["value_pct"] for f in sig.get("analyst", []) if f.get("value_pct") is not None]
    if a and b:
        return {"rule": sig["rule"], "effect_pct": round((median(a) + median(b)) / 2, 1), "basis_used": "both",
                "rationale": f"LLM 미사용 — 실측 중앙값 {median(a):+.1f}%와 애널리스트 중앙값 {median(b):+.1f}%의 평균"}
    if a:
        return {"rule": sig["rule"], "effect_pct": round(median(a), 1), "basis_used": "a", "rationale": f"LLM 미사용 — 실측 {median(a):+.1f}%"}
    if b:
        return {"rule": sig["rule"], "effect_pct": round(median(b), 1), "basis_used": "b", "rationale": f"LLM 미사용 — 애널리스트 {median(b):+.1f}%"}
    return {"rule": sig["rule"], "effect_pct": 0.0, "basis_used": "none", "rationale": "크기 근거((a)·(b)) 없음 — 방향만 설명에 반영"}


def SYSTEM() -> str:
    return PROMPT + "\n\n# 페르소나와 지식 (agents/hyundai_analyst의 4개 md 파일)\n\n" + persona_context()


def _unsized(d: dict) -> dict:
    """No (a) and no percentage in (b): the size cannot be set, so the effect is 0 and the reason says so."""
    note = "(a)·(b)에 판매 증감률(%) 수치가 없어 적용 효과 0% — 방향만 설명에 반영."
    if d.get("rationale", "").startswith(note):
        return {**d, "effect_pct": 0.0, "basis_used": "none"}
    return {**d, "effect_pct": 0.0, "basis_used": "none", "rationale": f"{note} (LLM 판단 참고: {d.get('rationale', '')})"}


EDGE_STORE = DECISION_CACHE / "by_edge"


def edge_decisions(target: str) -> dict[str, dict]:
    """The latest Claude decision per edge for one target (written whenever stage 3 asks Claude)."""
    path = EDGE_STORE / f"{target}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _save_edge_decisions(target: str, signals: list[dict], decisions: list[dict]) -> None:
    store = edge_decisions(target)
    for s, d in zip(signals, decisions):
        if not d.get("rationale", "").startswith(("LLM 미사용", "규칙 적용")):
            store[s["rule"]] = {**{k: d[k] for k in ("rule", "effect_pct", "basis_used", "rationale")},
                                "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    EDGE_STORE.mkdir(parents=True, exist_ok=True)
    (EDGE_STORE / f"{target}.json").write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")


async def _decide(target: dict, signals: list[dict], dl_rows: dict[str, int], check: dict | None = None,
                  allow_llm: bool = True) -> list[dict] | None:
    """Edge sizes for one target. The exact inputs seen before → the cached decisions (no call). Otherwise Claude is
    asked, unless allow_llm is False: then None (the caller sizes the edges without a new call)."""
    eu = ({"europe": {"country_share_pct": europe.shares(target["data_last_month"]),
                      "note": "독일 판매는 유럽 전체의 대리 지표. 최종 수치는 유럽 전체로 환산됨"}} if target["market"] == "EU" else {})
    payload = {"target": target["label"], "measure": target["measure"], "recent_actual": target["facts"]["recent"], **eu,
               "dlinear_check": check or {},
               "map": {k: target["map"][k] for k in ("components", "implied_by_month", "conflicts", "unmeasured", "fit", "outlook_mi", "demand", "capture")
                       if k in target.get("map", {})},
               "signals": [{"rule": s["rule"], "name": s["name"], "statement": s.get("statement"), "component": s.get("component"),
                            "upstream": [u["detail"] for u in s.get("upstream", [])], "grade": s.get("grade"),
                            "direction": s["direction"], "months": s["months"],
                            "cause": s["cause"], "dlinear_in_months": {m: dl_rows.get(m) for m in s["months"][:12]},
                            "a_measured": {"by_month": s["measured"]["by_month"], "basis": s["measured"]["basis"]},
                            "b_analyst": [{**{k: f[k] for k in ("value_text", "value_pct", "period", "scope", "relevance", "chain_id", "date", "source")},
                                           **({"grade": f["grade"]} if f.get("grade") else {})}
                                          for f in s.get("analyst", [])],
                            **({"mi_facts": [{k: x[k] for k in ("id", "grade", "direction", "text")} for x in s["mi_facts"][:5]],
                                "mi_score": s["mi_score"]} if s.get("source") == "mi" else {})} for s in signals]}
    digest = hashlib.sha256(json.dumps([payload, SYSTEM()], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    path = DECISION_CACHE / f"{digest}.json"
    legacy = DECISION_CACHE / (hashlib.sha256(json.dumps([payload, rr.model_name(), SYSTEM()], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16] + ".json")
    if not path.exists() and legacy.exists():  # stored before the key dropped the model name
        path = legacy
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))["decisions"]
        return [_unsized(d) if _bounds(sg) is None else d for sg, d in zip(signals, cached)] if len(cached) == len(signals) else cached
    if not allow_llm:
        return None
    if not rr.is_configured():
        return [_fallback(s) for s in signals]
    client = None  # llm.py owns the Claude client
    user = json.dumps(payload, ensure_ascii=False)
    decisions: list[dict] = []
    for attempt in range(2):
        result = await rr._json_call(client, rr.model_name(), SYSTEM(), user, "decisions", SCHEMA)
        by_rule = {d["rule"]: d for d in result["decisions"]}
        decisions, bad = [], []
        for s in signals:
            d = by_rule.get(s["rule"]) or _fallback(s)
            lim = _bounds(s)
            if lim is None:
                d = _unsized(d)
            elif not lim[0] <= d["effect_pct"] <= lim[1]:
                bad.append(f"{s['rule']} {d['effect_pct']}% (허용 {lim[0]:.0f}~{lim[1]:.0f}%)")
                if attempt == 1:
                    d = {**d, "effect_pct": max(min(d["effect_pct"], lim[1]), lim[0]), "clipped": True}
            decisions.append(d)
        if not bad:
            break
        user += "\n\n범위를 벗어난 결정: " + ", ".join(bad) + ". (a)·(b) 범위 안에서 다시 정하라."
    DECISION_CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"decisions": decisions}, ensure_ascii=False, indent=1), encoding="utf-8")
    _save_edge_decisions(target["target"], signals, decisions)
    return decisions


# --- question time: Claude reasons stage 3 afresh for the question ---------------------------------

QUESTION_PROMPT = """당신은 SK On 배터리 탑재 EV 판매 예측 애널리스트다. 질문 하나에 답하기 위해 3단계 종합을 지금 직접 판단한다.
입력(JSON):
 - question, window: 질문과 질문 기간의 달
 - recent_actual: 최근 실적. dlinear: 1단계 DLinear(이 차종 판매만 입력, 다음 1개월 예측을 굴린 경로)의 월별 예측(next_months)과
   최근 적합도 점검(check: 정책 왜곡 달을 뺀 최근 3개월의 '최종 모델 적합값 vs 실적', bias_pct, verdict, 최근 3개월 평균과 최신 달). 백테스트는 없다.
   weights: 최근 실적 수준 가중 후보(0~1)
 - map: 방금 온톨로지 지도를 실행해 얻은 2단계 결과 — 구성요소별 합계, 지도 설명력(fit), 신차 수요 추세(demand), EV 수요 흡수(capture)
 - signals: 작동한 edge. 인과 진술, 상류 귀속, 데이터 등급, (a) 실측(월별 %), (b) 애널리스트·MI 수치(chain id), MI·뉴스 사실
판단할 것:
1. base: 기준 = DLinear × (1−weight) + 최근 3개월 평균 × weight. weight를 후보 중에서 고르고 이유를 쓴다. DLinear가 최근 한 방향으로 계속 빗나갔으면
   그 사실을 반드시 판단에 넣는다. 보정해도 최신 달과 차이가 크면 그 차이를 어느 edge가 다루는지 밝힌다.
2. decisions: edge마다 적용 효과(effect_pct, 그 구성요소에 대한 %)와 이유(1~2문장, edge id와 (a)·(b) 인용). 효과는 (a)·(b) 값의 범위에서 ±10%p 안.
   같은 원인을 두 번 세지 않는다(귀속은 크기 없음). 낮은 등급 근거는 보수적으로. 판단과 맞지 않는 (b) 수치(다른 시기·다른 대상)는 버린다.
2-1. 크기가 공개되지 않은 edge(unsized: true — (a) 실측도 (b) 수치(%)도 없고 사실만 있음, 예: 플릿 공급 물량, 리베이트·충전 할인 규모):
   사실이 판매에 실제로 작용한다고 보면 0으로 두지 말고 크기를 추정한다. basis_used = "estimate".
   estimate_basis에 추정 과정을 숫자로 쓴다: 가정한 물량이나 크기(예: 월 몇 대, 대당 몇 달러), 그 가정의 근거(입력의 사실, 비슷한 과거 사례,
   업계 일반 지식 — 일반 지식이면 '일반 지식' 또는 '가정'이라고 밝힘), 이 차종의 최근 월판매(recent_monthly_level)에 대한 비율 계산.
   방향은 사실의 방향(direction)과 같아야 하고, 크기는 ±15% 안이다. 추정 근거가 전혀 없으면 0과 basis_used "none".
   이 값은 공개된 값이 아니라 당신의 추정이다.
   unsized가 아닌 edge라도 (a)·(b)가 이 사실의 크기를 직접 재지 못해 당신이 크기를 정했다면 basis_used = "estimate"로 두고 estimate_basis를 같은 방식으로 쓴다.
   estimate_basis에는 반드시 숫자로 된 가정이 있어야 한다(예: "웨이모 초기 공급 월 50대 가정 ÷ 최근 월판매 2,909대 ≈ +1.7%").
3. thesis: 질문 기간 이 차종 판매가 왜 그렇게 될지, 당신의 결론 3~5문장. 영향이 큰 원인부터, 사람 말로(edge id·내부 용어 없이).
   EV 수요가 늘었으면 누가 가져가는지, 신차 수요가 물가·심리로 줄고 있는지, 규모가 없는 상방·하방 사실(예: 플릿 공급)을 판단에 넣는다.
   숫자는 입력에 있는 값만 쓴다.
아래 '페르소나와 지식'(soul.md·agent.md·skills.md·knowledge.md)의 신념과 판단 순서를 따른다.
basis_used: a / b / both / none / estimate."""

ESTIMATE_CAP = 15.0  # % — an estimate for an edge without a published size stays within this

QUESTION_SCHEMA = rr._object({
    "base": rr._object({"weight": {"type": "number"}, "reason": {"type": "string"}}),
    "decisions": {"type": "array", "items": rr._object({"rule": {"type": "string"}, "effect_pct": {"type": "number"},
                                                         "basis_used": {"type": "string", "enum": ["a", "b", "both", "none", "estimate"]},
                                                         "rationale": {"type": "string"}, "estimate_basis": {"type": "string"}})},
    "thesis": {"type": "string"}})


async def _reason_question(kt: dict, signals: list[dict], dl_rows: dict[str, int], check: dict, rel: dict, question: dict) -> dict:
    """One Claude call: the base weight, every edge size and the thesis, for this question. Sizes outside (a)/(b) bounds
    or a weight that is not a candidate are sent back once, then clipped / snapped."""
    from app.agents import llm
    months = kt["forecast_months"]
    payload = {"question": question["text"], "window": question["window"], "target": kt["label"], "measure": kt["measure"],
               "recent_actual": kt["facts"]["recent"], "recent_monthly_level": kt["facts"].get("last3_avg"),
               "dlinear": {"next_months": {m: dl_rows.get(m) for m in months[:12]}, "check": check},
               "weights": rel.get("candidates", []),
               "map": {k: kt["map"][k] for k in ("components", "implied_by_month", "conflicts", "unmeasured", "fit", "demand", "capture", "outlook_mi")
                       if k in kt.get("map", {})},
               "signals": [{"rule": s["rule"], "name": s["name"], "statement": s.get("statement"), "component": s.get("component"),
                            "upstream": [u["detail"] for u in s.get("upstream", [])], "grade": s.get("grade"), "direction": s["direction"],
                            "months": s["months"][:12], "cause": s["cause"], "unsized": _bounds(s) is None,
                            "a_measured": {"by_month": s["measured"]["by_month"], "basis": s["measured"]["basis"]},
                            "b_analyst": [{k: f.get(k) for k in ("value_text", "value_pct", "period", "scope", "relevance", "chain_id", "date", "source", "grade")}
                                          for f in s.get("analyst", [])],
                            **({"facts": [{k: x[k] for k in ("id", "grade", "direction", "text", "from")} | {"outlets": x.get("outlets", 1)}
                                          for x in s["mi_facts"][:6]]} if s.get("mi_facts") else {})} for s in signals]}
    if kt["market"] == "EU":
        payload["europe"] = {"country_share_pct": europe.shares(kt["data_last_month"]), "note": "독일 판매는 유럽 전체의 대리 지표. 최종 수치는 유럽 전체로 환산됨"}
    system = QUESTION_PROMPT + "\n\n# 페르소나와 지식 (agents/hyundai_analyst의 4개 md 파일)\n\n" + persona_context()
    user = json.dumps(payload, ensure_ascii=False)
    out: dict = {}
    for attempt in range(2):
        out = await llm.json_call(system, user, "stage3", QUESTION_SCHEMA)
        by_rule = {d["rule"]: d for d in out["decisions"]}
        bad = []
        if out["base"]["weight"] not in WEIGHTS:
            bad.append(f"weight {out['base']['weight']} (후보 {list(WEIGHTS)})")
        for s in signals:
            lim, d = _bounds(s), by_rule.get(s["rule"])
            if d and lim and not lim[0] <= d["effect_pct"] <= lim[1]:
                bad.append(f"{s['rule']} {d['effect_pct']}% (허용 {lim[0]:.0f}~{lim[1]:.0f}%)")
            if d and d.get("basis_used") == "estimate" and d.get("effect_pct") and not _estimate_ok(s, d):
                bad.append(f"{s['rule']} 추정 {d['effect_pct']}% — estimate_basis에 숫자로 된 가정(물량·크기)과 계산, 사실의 방향({s['direction']}), ±{ESTIMATE_CAP:.0f}% 안이 필요")
        if not bad:
            break
        user += "\n\n범위를 벗어난 판단: " + ", ".join(bad) + ". 허용 범위 안에서 다시 판단하라."
    out["base"]["weight"] = min(WEIGHTS, key=lambda w: abs(w - out["base"]["weight"]))
    by_rule = {d["rule"]: d for d in out["decisions"]}
    decisions = []
    for s in signals:
        d = by_rule.get(s["rule"]) or {**_fallback(s), "rationale": "에이전트가 이 edge를 판단하지 않음 — 규칙 적용: " + _fallback(s)["rationale"]}
        lim = _bounds(s)
        if lim is None:
            if d.get("basis_used") == "estimate" and d.get("effect_pct") and _estimate_ok(s, d):
                d = {**d, "estimated": True}  # no published size: the agent's own estimate, stated as such
            elif d.get("basis_used") == "estimate" and d.get("effect_pct"):
                cap = max(-ESTIMATE_CAP, min(ESTIMATE_CAP, d["effect_pct"]))
                same = (cap > 0) == (s["direction"] == "up") if s["direction"] in ("up", "down") else True
                d = {**d, "effect_pct": cap, "estimated": True, "clipped": True} if same and d.get("estimate_basis") else _unsized(d)
            else:
                d = _unsized(d)
        else:
            if not lim[0] <= d["effect_pct"] <= lim[1]:
                d = {**d, "effect_pct": max(min(d["effect_pct"], lim[1]), lim[0]), "clipped": True}
            if d.get("basis_used") == "estimate" and d.get("effect_pct"):  # Claude's own estimate even where (a)/(b) exist
                d = {**d, "estimated": True} if _estimate_ok(s, d) else {**d, "effect_pct": 0.0, "basis_used": "none",
                                                                          "rationale": "추정 근거(숫자로 된 가정)가 없어 0 — " + d.get("rationale", "")}
        decisions.append(d)
    return {"base": out["base"], "decisions": decisions, "thesis": out["thesis"]}


def _estimate_ok(s: dict, d: dict) -> bool:
    """An estimate for an unsized edge: within ±ESTIMATE_CAP, in the facts' direction, with its basis written."""
    e = d.get("effect_pct") or 0.0
    basis = (d.get("estimate_basis") or "").strip()
    if abs(e) > ESTIMATE_CAP or not basis or not any(ch.isdigit() for ch in basis):
        return False
    return s["direction"] not in ("up", "down") or (e > 0) == (s["direction"] == "up")


# --- 6. annotations --------------------------------------------------------------------------------

def _path_turns(path: list[dict]) -> list[dict]:
    vals = [p["final"] for p in path]
    out = []
    for i in range(1, len(vals) - 1):
        if vals[i] > vals[i - 1] and vals[i] >= vals[i + 1] and vals[i] > 0 and (vals[i] - min(vals[i - 1], vals[i + 1])) / vals[i] >= 0.08:
            out.append((i, "고점", "down"))
        elif vals[i] < vals[i - 1] and vals[i] <= vals[i + 1] and vals[i - 1] and (max(vals[i - 1], vals[i + 1]) - vals[i]) / max(vals[i - 1], vals[i + 1]) >= 0.08:
            out.append((i, "저점", "up"))
    return [{"month": path[i]["month"], "kind": k, "direction": d, "units": path[i]["final"]} for i, k, d in out]


def _annotations(kt: dict, path: list[dict], applied: list[dict], rel: dict, dl_ok: bool, history: dict[str, int]) -> list[dict]:
    notes = []
    for p in kt["turning_points"]:
        top = p["causes"][0]
        notes.append({"month": p["month"], "phase": "past", "kind": p["kind"], "direction": p["direction"], "units": history.get(p["month"], p["units"]),
                      "label": f"{ARROW[p['direction']]} {p['kind']}", "comment": top["text"], "strength": top["strength"],
                      "rules": top["rules"], "more": [c["text"] for c in p["causes"][1:]]})
    if path and dl_ok and rel["weight"] > 0:
        first = path[0]
        notes.append({"month": first["month"], "phase": "forecast", "kind": "검토 보정", "direction": "down" if first["dlinear"] > first["base"] else "up",
                      "units": first["final"], "label": "◆ DLinear 보정", "strength": "중", "rules": ["FR1"],
                      "comment": f"DLinear {first['dlinear']:,}대 → 최근 실적 수준 가중 {round(rel['weight'] * 100)}% "
                                 + ("(최근 3개월 DLinear 편향 보정)" if rel.get("weight_backtest") is not None else "(과거 오차가 가장 작은 비율)" if rel["has_backtest"] else "")
                                 + f" → {first['base']:,}대"})
    by_month = {p["month"]: p for p in path}
    for a in applied:
        if not a["effect_pct"] or not a["months"]:
            continue
        m = a["months"][0]
        notes.append({"month": m, "phase": "forecast", "kind": "원인 신호", "direction": "up" if a["effect_pct"] > 0 else "down",
                      "units": by_month.get(m, {}).get("final"), "label": f"{ARROW['up' if a['effect_pct'] > 0 else 'down']} {a['rule']} {a['effect_pct']:+.1f}%",
                      "strength": a["strength"], "rules": [a["rule"]], "comment": f"{a['name']}: {a['rationale']}"})
    for tp in _path_turns(path):
        active = [a for a in applied if tp["month"] in a["months"] and a["effect_pct"]]
        why = ("; ".join(f"{a['rule']} {a['name']} {a['effect_pct']:+.1f}%" for a in active) if active
               else "DLinear가 학습한 추세·계절 패턴 (온톨로지 원인 신호 없음)")
        notes.append({"month": tp["month"], "phase": "forecast", "kind": tp["kind"], "direction": tp["direction"], "units": tp["units"],
                      "label": f"{ARROW[tp['direction']]} 예측 {tp['kind']}", "strength": "중" if active else "약",
                      "rules": [a["rule"] for a in active], "comment": why})
    return sorted(notes, key=lambda n: n["month"])


# --- Germany (proxy) → Europe ---------------------------------------------------------------------

def _to_europe(kt: dict, history: dict[str, int], level: int, path: list[dict], fitted: dict[str, int]):
    """Convert every number of an EU target from German units (the KBA proxy) to all of Europe; keep the German values."""
    last = kt["data_last_month"]
    bf = europe.brand_factor(kt["model"])["factor"]
    conv: dict[str, tuple[float, float, float, str]] = {}

    def k(m: str) -> tuple[float, float, float, str]:
        if m not in conv:
            r, lo, hi, how = europe.month_ratio(m, last)
            conv[m] = (r * bf, lo * bf, hi * bf, how) if r else (None, None, None, how)
        return conv[m]
    eu_hist = {m: round(v * k(m)[0]) for m, v in history.items() if k(m)[0]}
    last3 = [m for m in sorted(eu_hist)[-3:]]
    eu_level = round(mean(eu_hist[m] for m in last3)) if last3 else level
    eu_path = []
    for p in path:
        f, lo, hi, how = k(p["month"])
        if f is None:
            eu_path.append({**p, "proxy": {x: p[x] for x in ("dlinear", "base", "final")}, "europe_factor": None, "europe_range": None})
            continue
        eu_path.append({**p, "dlinear": round(p["dlinear"] * f) if p["dlinear"] is not None else None,
                        "dlinear_band": [round(p["dlinear_band"][0] * f), round(p["dlinear_band"][1] * f)] if p["dlinear_band"] else None,
                        "base": round(p["base"] * f), "final": round(p["final"] * f),
                        "europe_factor": round(f, 3), "europe_range": [round(p["final"] * lo), round(p["final"] * hi)], "europe_basis": how,
                        "proxy": {"dlinear": p["dlinear"], "base": p["base"], "final": p["final"]}})
    eu_fitted = {m: round(v * k(m)[0]) for m, v in fitted.items() if k(m)[0]}
    block = {**europe.summary(kt["model"], last), "proxy_history": history, "proxy_recent_level": level,
             "proxy_label": kt["label"], "proxy_measure": kt["measure"]}
    return eu_hist, eu_level, eu_path, eu_fitted, block


# --- one target ------------------------------------------------------------------------------------

async def _target(kt: dict, d: dict | None, llm: bool = True, question: dict | None = None) -> dict[str, Any]:
    """llm=False (question time): no Claude call. Each edge takes, in order, the cached decision for exactly these
    inputs, the latest Claude decision for this car and edge (edge_decisions), or a rule from (a) (_fallback)."""
    history = {m: int(v) for m, v in kt["history"].items()}
    months = kt["forecast_months"]
    last3 = [history[m] for m in sorted(history)[-3:]]
    level = round(mean(last3)) if last3 else 0
    dl_ok = bool(d and d.get("status") == "ok")
    dl_rows = {m: v for m, v in zip(d["months"], d["forecast"])} if dl_ok else {}
    dl_band = {m: (lo, hi) for m, lo, hi in zip(d["months"], d["lower"], d["upper"])} if dl_ok else {}
    rel = _reliability(d, history) if dl_ok else {"weight": 1.0, "candidates": [], "record": {b: {"n": 0, "median_ape": None} for b in BUCKETS},
                                                     "has_backtest": False}
    weight = rel["weight"] if dl_ok else 1.0
    check = (dlinear_check(d, history, weight, months, dl_rows, set(kt.get("abnormal", {})))
             if dl_ok else {"ok": False, "note": "DLinear 사용 불가"})
    if check.get("corrected"):  # recency correction: the weight on the recent level that fits the last 3 months
        weight = check["weight_after"]
        rel = {**rel, "weight_backtest": rel["weight"], "weight": weight}
    signals = kt["signals"]
    judged = [sg for sg in signals if not sg.get("per_month") and not sg.get("synthetic")]  # the rest are sized by rule below
    reasoning = None
    if question is not None and judged and rr.is_configured():  # question time: Claude judges base and every edge now
        reasoning = await _reason_question(kt, judged, dl_rows, check, rel, question)
        if dl_ok:
            weight = reasoning["base"]["weight"]
            rel = {**rel, "weight_backtest": rel.get("weight_backtest", rel["weight"]), "weight": weight}
            if check.get("ok"):  # the check now reports Claude's base decision
                nxt = [dl_rows[m] for m in months[:3] if m in dl_rows]
                lv, la = check["now"]["recent_level"], check["now"]["last_actual"]
                b3 = round(mean(nxt) * (1 - weight) + lv * weight) if nxt else lv
                check = {**check, "weight_after": weight, "corrected": weight != check["weight_before"], "base_next3_avg": b3,
                         "residual_vs_last_pct": round((b3 / la - 1) * 100, 1) if la else None,
                         "correction": f"에이전트 판단: 최근 실적 수준 가중 {round(check['weight_before'] * 100)}%→{round(weight * 100)}% — {reasoning['base']['reason']}"}
        decisions = reasoning["decisions"]
        sources = {s["rule"]: ("에이전트 추정(공개값 없음, 이 질문에서)" if d.get("estimated") else "에이전트 판단(이 질문에서)")
                   for s, d in zip(judged, decisions)}
    else:
        decisions = (await _decide(kt, judged, dl_rows, check, allow_llm=llm) if judged else []) or None
        sources = {}
    if decisions is None:
        last = edge_decisions(kt["target"])
        decisions = []
        for s in judged:
            if s["rule"] in last:
                d_ = {k: last[s["rule"]][k] for k in ("rule", "effect_pct", "basis_used", "rationale")}
                decisions.append(_unsized(d_) if _bounds(s) is None else d_)
                sources[s["rule"]] = f"에이전트 판단({last[s['rule']]['decided_at'][:10]}, 입력이 그 뒤 바뀜)"
            else:
                fb = _fallback(s)
                decisions.append({**fb, "rationale": "규칙 적용(에이전트 판단 전): " + fb["rationale"]} if _bounds(s) is not None else _unsized(fb))
                sources[s["rule"]] = "규칙(에이전트 판단 전)"
    elif not sources:
        sources = {s["rule"]: "에이전트 판단(현재 입력 그대로)" for s in judged}
    by_rule = {x["rule"]: x for x in decisions}
    for sg in signals:
        if sg.get("per_month"):  # selling days and seasons: known from the calendar / history, applied month by month as measured
            vals = [v for v in sg["measured"]["by_month"].values() if v]
            if sg["rule"] == "V_SEASON>T":
                labels = sg.get("seasonal") or {}
                text = (f"계절 보정(LLM 판단 아님): 달별 효과에 최근 실적 수준 가중 {round(weight * 100)}%를 곱해 적용한다"
                        f"(DLinear 몫은 자기 판매 12개월로 계절을 이미 본다). "
                        + "; ".join(f"{m} {x['label']} {x['effect_pct']:+.1f}% → 적용 {x['effect_pct'] * weight:+.1f}%" for m, x in list(labels.items())[:6]) + ".")
            else:
                text = ("판매일은 달력으로 정해지므로 월별 실측 효과를 그대로 적용한다(LLM 판단 아님): "
                        + ", ".join(f"{m} {v:+.1f}%" for m, v in sg["measured"]["by_month"].items()) + ".")
            by_rule[sg["rule"]] = {"rule": sg["rule"], "effect_pct": round(mean(vals), 1) if vals else 0.0, "basis_used": "a", "rationale": text}
    for sg in signals:  # signals resting on synthetic data: direction only, no size until real data replaces it
        if sg.get("synthetic"):
            by_rule[sg["rule"]] = {"rule": sg["rule"], "effect_pct": 0.0, "basis_used": "none",
                                   "rationale": "합성 데이터(재고·인센티브·백오더) 기반 신호 — 실제 데이터로 교체 전까지 크기 0, 방향만 설명에 반영."}
    applied = [{**{k: s[k] for k in ("rule", "name", "direction", "months", "strength", "cause", "evidence")},
                "measured": s["measured"], "analyst": s.get("analyst", []), "path": s["path"],
                "source": s.get("source", "map"), "mi_facts": s.get("mi_facts", []), "mi_score": s.get("mi_score"),
                "component": s.get("component", "T"), "statement": s.get("statement"), "upstream": s.get("upstream", []),
                "seasonal": s.get("seasonal"),
                "grade": s.get("grade"),
                "synthetic": bool(s.get("synthetic")),
                "by_month_effect": s["measured"]["by_month"] if s.get("per_month") else None,
                "effect_pct": round(by_rule.get(s["rule"], _fallback(s))["effect_pct"], 1),
                "basis_used": by_rule.get(s["rule"], _fallback(s))["basis_used"],
                "rationale": by_rule.get(s["rule"], _fallback(s))["rationale"], "clipped": by_rule.get(s["rule"], {}).get("clipped", False),
                "estimated": bool(by_rule.get(s["rule"], {}).get("estimated")), "estimate_basis": by_rule.get(s["rule"], {}).get("estimate_basis", "")
                if by_rule.get(s["rule"], {}).get("estimated") else "",
                "decided_by": sources.get(s["rule"], "규칙(달력)" if s.get("per_month") else "규칙(합성 데이터, 크기 0)" if s.get("synthetic") else "")}
               for s in signals]
    path = []
    for m in months:
        dl = dl_rows.get(m)
        base = round(dl * (1 - weight) + level * weight) if dl is not None else level
        effects = {a["rule"]: (a["by_month_effect"].get(m, 0.0) if a.get("by_month_effect") is not None else a["effect_pct"])
                   for a in applied if m in a["months"]}
        if "V_SEASON>T" in effects:  # seasons apply to the recent-level share of the base only
            effects["V_SEASON>T"] = round(effects["V_SEASON>T"] * weight, 1)
        effects = {k: v for k, v in effects.items() if v}
        # action compose: T = C_MARKET × C_EVSHARE × C_SHARE × C_SUPPLY × selling days (each component's edges add up)
        by_comp: dict[str, float] = {}
        for a in applied:
            if a["rule"] in effects:
                by_comp[a.get("component", "T")] = by_comp.get(a.get("component", "T"), 0.0) + effects[a["rule"]]
        factor = 1.0
        for v in by_comp.values():
            factor *= 1 + v / 100
        total = max(min((factor - 1) * 100, MAX_EFFECT), -MAX_EFFECT)
        path.append({"month": m, "dlinear": dl, "dlinear_band": dl_band.get(m), "base": base, "effects": effects,
                     "components": {k: round(v, 1) for k, v in by_comp.items()},
                     "effect_pct": round(total, 1), "final": round(base * (1 + total / 100))})
    dl3 = mean(dl_rows[m] for m in months[:3]) if dl_ok and all(m in dl_rows for m in months[:3]) else None
    dl_dir = None if dl3 is None or not level else ("상승" if dl3 > level * 1.05 else "하강" if dl3 < level * 0.95 else "보합")
    onto_dir = kt["outlook"]["3"]["direction"]
    agreement = ("지도 효과 작음" if onto_dir.startswith("보합") else "판단 불가" if dl_dir is None
                 else "일치" if dl_dir == onto_dir else "불일치")
    if check.get("corrected"):  # DLinear's own direction was set aside by the recent-fit correction
        agreement = f"DLinear 최근 {check['verdict'].split(' (')[0]}로 보정해 방향 비교 생략"
    measure, eu_block = kt["measure"], None
    fitted = (d or {}).get("fitted", {})
    if kt["market"] == "EU":
        history, level, path, fitted, eu_block = _to_europe(kt, history, level, path, fitted)
        measure = "유럽 전체(EU+EFTA+UK) BEV 판매 추정 — 독일 KBA 등록(대리 지표) × 유럽/독일 환산"
    return {
        "target": kt["target"], "label": kt["label"], "market": kt["market"], "role": kt["role"],
        "measure": measure, "europe": eu_block,
        "cutoff": kt["cutoff"], "data_last_month": kt["data_last_month"], "data_gap": kt["data_gap"], "data_gap_note": kt["data_gap_note"],
        "history": history, "recent_level": level,
        "dlinear": {"ok": dl_ok, "reason": (d or {}).get("reason"), "window": (d or {}).get("window"), "training": (d or {}).get("training"),
                    "backtest": (d or {}).get("backtest"), "fitted": fitted, "notes": (d or {}).get("notes", []),
                    "channel_sources": (d or {}).get("channel_sources")},
        "reliability": rel, "dlinear_check": check, "signals": applied, "path": path,
        "reasoning": ({"base_reason": reasoning["base"]["reason"], "weight": reasoning["base"]["weight"], "thesis": reasoning["thesis"]}
                      if reasoning else None),
        "direction": {"dlinear_3m": dl_dir, "ontology_3m": onto_dir, "agreement": agreement,
                      "ontology_outlook": kt["outlook"]},
        "annotations": _annotations(kt, path, applied, rel, dl_ok, history),
        "abnormal": kt["abnormal"],
    }


# --- build, store, load ----------------------------------------------------------------------------

def _id(s1: dict, k: dict) -> str:
    return f"{s1.get('model_version')}_{s1.get('data_version')}_{k['snapshot']}_{k.get('code', '')[:6]}_{code_version()}"


def build() -> dict[str, Any]:
    s1, k = dlinear.current(), knowledge.current()

    async def run() -> dict[str, Any]:
        items = await asyncio.gather(*(_target(kt, s1["targets"].get(tid)) for tid, kt in k["targets"].items()))
        return {x["target"]: x for x in items}
    targets = asyncio.run(run())
    syn = {"stage": 3, "id": _id(s1, k), "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "cutoff": k["cutoff"], "stage1": {k_: s1.get(k_) for k_ in ("status", "model_version", "data_version", "trained_at", "note", "torch")},
           "stage2": {"snapshot": k["snapshot"], "built_at": k["built_at"]}, "llm": rr.model_name() if rr.is_configured() else None,
           "targets": targets}
    SYN_DIR.mkdir(parents=True, exist_ok=True)
    (SYN_DIR / f"{syn['id']}.json").write_text(json.dumps(syn, ensure_ascii=False, indent=1), encoding="utf-8")
    (SYN_DIR / "latest.json").write_text(json.dumps({"id": syn["id"], "built_at": syn["built_at"]}), encoding="utf-8")
    return syn


_EVIDENCE: dict[str, tuple] = {}


_EVIDENCE: dict[str, tuple] = {}


def at_question(kb: dict, tid: str, question: dict, emit=None) -> tuple[dict, dict]:
    """Stage 2 and stage 3 of one car, generated for this question. Nothing stored is read except stage 1 (the trained
    DLinear models) and the analysts' figure extractions whose source reports/MI are unchanged.
    Stage 2: the ontology map is run now on the current data (observe → estimate → attribute → capture → propagate →
    check_fit → explain_past → attach_evidence); (b) figures are extracted by Claude for any edge whose candidate sources
    changed. Stage 3: Claude judges the base weight, every edge size and the thesis for this question (_reason_question);
    the code composes the path, checks bounds and converts Europe."""
    t = next(x for x in kb["targets"] if x["target"] == tid)
    from app.agents import analyst_figures, mi_facts, onto_map
    if kb["snapshot"] not in _EVIDENCE:
        chains = rr._all_chains()
        _EVIDENCE.clear()
        _EVIDENCE[kb["snapshot"]] = (chains, onto_map.attach_evidence(kb, chains), {c["id"]: c for c in chains})
    chains, evidence, by_id = _EVIDENCE[kb["snapshot"]]
    common = min(E.market_cutoffs(kb).values())
    say = emit or (lambda kind, data: None)
    say("stage", {"target": tid, "label": t["label"], "stage": 2, "text": f"{t['label']}: 2단계 — 온톨로지 지도를 실행합니다 (edge마다 계산)"})
    d = dlinear.current()["targets"].get(tid)
    if d and d.get("status") == "ok":
        say("dlinear", {"target": tid, "label": t["label"], "unit": {"US": "미국 판매", "EU": "독일 KBA 등록(유럽 대리 지표)", "KR": "한국 국내 판매"}.get(t["market"], t["market"]),
                        "history": {m: v for m, v in sorted(kb["sales"].get(tid, {}).items()) if m <= d["last_month"]},
                        "fitted": d["fitted"], "months": d["months"][:12], "forecast": d["forecast"][:12],
                        "lower": d["lower"][:12], "upper": d["upper"][:12], "window": d["window"], "last_month": d["last_month"]})

    def on_edge(ev: dict) -> None:
        if emit:
            import time as _t
            _t.sleep(0.12)  # paced so each path can be followed on screen
            # the edge's own end nodes go as from/to: "target" is the car this run is for
            emit("edge", {**{k: v for k, v in ev.items() if k not in ("source", "target")}, "from": ev["source"], "to": ev["target"], "target": tid})
    kt = knowledge.target_knowledge(kb, t, common, chains, evidence, by_id, on_edge)
    mp = kt.get("map") or {}
    for key, title in (("capture", "EV 수요 흡수"), ("demand", "신차 수요"), ("fit", None)):
        if title and (mp.get(key) or {}).get("detail"):
            say("insight", {"target": tid, "title": title, "text": mp[key]["detail"]})
    mi = kb["mi"]
    mi_chains = [mi_facts.as_chain(f) for f in mi["facts"] if f["market"] in ("US", "EU", "KR") and f["kind"] == "fact"]
    known_by = max(knowledge.persona_month_end(common), mi["folder"] if mi["folder"] and len(mi["folder"]) == 10 else "", mi["news_folder"] or "")
    say("stage", {"target": tid, "label": t["label"], "stage": 2, "text": "작동한 edge에 애널리스트·MI 수치 (b)를 붙입니다"})
    analyst_figures.attach({tid: kt}, chains + mi_chains, common, known_by)
    say("stage", {"target": tid, "label": t["label"], "stage": 3,
                  "text": f"{t['label']}: 3단계 — DLinear 출발값, 최근 적합도, 작동한 edge {len(kt['signals'])}개를 놓고 에이전트가 기준과 edge별 효과를 판단합니다"})
    st = asyncio.run(_target(kt, d, question=question))
    if emit:
        rs = st.get("reasoning") or {}
        chk = st.get("dlinear_check") or {}
        emit("base", {"target": tid, "weight": st["reliability"]["weight"], "reason": rs.get("base_reason", ""),
                      "check": chk.get("verdict"), "bias_pct": chk.get("bias_pct")})
        for a in sorted(st["signals"], key=lambda a: -abs(a["effect_pct"] or 0)):
            emit("decision", {"target": tid, "edge": a["rule"], "name": a["name"], "effect_pct": a["effect_pct"], "decided_by": a.get("decided_by", ""),
                              "estimated": a.get("estimated", False), "estimate_basis": a.get("estimate_basis", ""), "rationale": a["rationale"]})
        emit("path", {"target": tid, "unit": st["measure"], "history": {m: v for m, v in sorted(st["history"].items())},
                      "path": [{"month": p["month"], "dlinear": p["dlinear"], "base": p["base"], "final": p["final"], "effect_pct": p["effect_pct"]}
                               for p in st["path"][:12]]})
        if rs.get("thesis"):
            emit("thesis", {"target": tid, "text": rs["thesis"]})
    st["computed"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stage1": dlinear.current().get("model_version"),
                      "decided_by": {a["rule"]: a["decided_by"] for a in st["signals"] if a.get("decided_by")}}
    return st, kt


def current() -> dict[str, Any]:
    """Stage 3 for the current stage 1 models and stage 2 knowledge; built once per combination."""
    with _lock:
        s1, k = dlinear.current(), knowledge.current()
        path = SYN_DIR / f"{_id(s1, k)}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        # same stage 1 models and same stage 2 snapshot (only code or model changed): reuse the latest stored build
        latest = SYN_DIR / "latest.json"
        if latest.exists():
            stored = SYN_DIR / f"{json.loads(latest.read_text(encoding='utf-8'))['id']}.json"
            if stored.exists():
                syn = json.loads(stored.read_text(encoding="utf-8"))
                if syn["stage1"].get("model_version") == s1.get("model_version") and syn["stage2"]["snapshot"] == k["snapshot"]:
                    return syn
                # inputs changed: a build spends LLM calls, so serve the stored one marked stale until POST /synthesis/build
                return {**syn, "stale": True, "stale_note": "1·2단계 입력이 바뀌었지만 재생성 전 — 저장된 종합 사용"}
    return build()
