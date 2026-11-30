"""(b) Analyst figures for each stage 2 signal: what the reports said about the size of the effect.

For every cause (an event such as the U.S. tax-credit end or the Korean strike, or a rule such as
new-model maturity) and market, report chains are filtered by topic, market, date (published by the
data cutoff) and whether they contain a figure. An LLM then picks the figures that quantify that
effect, each with its chain id. A figure is kept only if its text appears verbatim in the chain's
claim or quote. Results are cached by their inputs, so a rebuild with the same reports gives the
same figures without a new LLM call.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any


from app.agents import onto_engine as E
from app.agents import report_reasoning as rr
from app.agents.persona import month_end
from app.config import get_settings

CACHE = E.ONTO / "dynamic/analyst_cache"
MAX_CHAINS = 30      # report chains per cause and market
MAX_MI = 20          # MI facts per cause and market (kept apart so they do not crowd out the reports)
NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?\s*(?:%|%p|만\s*대|천\s*대|대|k|K|million|units)")
TOPICS = {
    "US_CREDIT_END_2025": r"세액공제|IRA|tax credit|credit|EV 수요|전기차 수요|EV 판매|전기차 판매|EV sales",
    "US_IRA_2022": r"IRA|세액공제|tax credit",
    "US_TARIFF_2025": r"관세|tariff",
    "KR_STRIKE_2026": r"파업|strike|생산 차질|노조|생산차질",
    "DE_BONUS_CUT_2023": r"보조금|Umweltbonus|subsid|독일|유럽 EV|유럽 전기차",
    "DE_BONUS_END_2023": r"보조금|Umweltbonus|subsid|독일|유럽 EV|유럽 전기차",
    "H13b": r"신차|출시|램프업|ramp|launch|신모델",
    "H2": r"파업|차질|생산 정상화|공급 차질|strike",
    "H3": r"재고|inventory|days supply|공급 부족",
    "H4": r"인센티브|incentive|할인|재고",
    "H6": r"신차|출시|신모델|launch|라인업",
    "H9": r"금리|이자|할부|대출|차량 가격|가격 인상|구매여력|affordab|interest rate|loan|APR",
    "H12": r"백오더|backorder|대기 수요|주문 잔고|이연 수요",
    "H14": r"영업일|판매일|selling day|근무일",
    "H15": r"유가|휘발유|가솔린|연료비|기름값|전기요금|oil price|gas price|gasoline|fuel price",
    "H16": r"전쟁|분쟁|이란|호르무즈|중동|우크라이나|홍해|지정학|war\b|conflict|Hormuz",
    "H17": r"소비심리|소비 심리|경기|매크로|소비 부진|consumer sentiment|consumer confidence|recession|economic",
    "H18": r"물가|인플레이션|inflation|CPI",
    "H19": r"실업|고용|일자리|unemployment|jobs|labor market",
    "MI1": r"보조금|세제|세액공제|subsid|grant|bonus|보너스|tax",
    "MI2": r"인센티브|incentive|할인|리스|lease|APR|금리|보너스",
    "MI3": r"가격|인하|할인|출시|신차|신형|price|launch",
    "MI4": r"충전|charging|charger|NACS",
    "MI5": r"EV 수요|전기차 수요|EV 판매|전기차 판매|침투|점유율|성장|전망|생산 계획|출시",
    "MI7": r"관세|tariff|리콜|recall|규제|regulation",
}
REGION = {"US": r"미국|북미|US|U\.S\.|글로벌|전체", "EU": r"유럽|독일|EU|Europe|글로벌|전체|" + E.EU_COUNTRIES, "KR": r"한국|국내|내수|Korea|글로벌|전체"}

PROMPT = """당신은 자동차 판매 예측 애널리스트 리포트에서 '효과의 크기'를 뽑는 분석가다.
아래 '효과'의 크기를 말하는 수치만 골라라. 예: 판매·수요의 증감률(%), 감소·증가 대수, 기간 비교.
- 리포트 문장(claim, quote)에 실제로 적힌 수치만 쓴다. value_text에는 원문 표기를 그대로 옮긴다(예: "-56%", "5.5만대").
- 효과와 관계없는 수치(영업이익, 주가, 목표주가, 다른 사건)는 고르지 않는다.
- value_pct는 그 수치가 판매 증감률이면 숫자(예: -56), 아니면 null.
- relevance: direct(이 효과와 이 시장·대상을 직접 말함) / indirect(비슷한 대상·시장).
- 목록에는 증권사 리포트와 시장 정보(MI) 문장이 섞여 있다. MI 문장에는 신뢰 등급(grade)이 있다: A 정부·공식, B 리서치·언론, C 같은 원문의 다른 사실(간접).
  등급과 관계없이 효과의 크기를 말하는 수치는 모두 고르되, note에 등급을 적는다.
- 해당하는 수치가 없으면 빈 목록을 돌려준다."""

SCHEMA = rr._object({"figures": {"type": "array", "items": rr._object({
    "chain_id": {"type": "string"},
    "value_text": {"type": "string"},
    "value_pct": rr._nullable("number"),
    "period": {"type": "string"},
    "scope": {"type": "string"},
    "relevance": {"type": "string", "enum": ["direct", "indirect"]},
    "note": {"type": "string"},
})}})


def _key(signal: dict) -> str:
    return signal["rule"]  # the edge id


def _job(signal: dict, market: str) -> tuple:
    """One extraction per edge (or event) and market; an edge with MI facts also depends on those facts."""
    return (_key(signal), market, tuple(signal.get("mi_ids") or ()))


def _candidates(key: str, market: str, chains: list[dict], known_by: str, rule_chain_ids: set[str], topic: str | None = None) -> list[dict]:
    """Reports and MI facts published by known_by that are on topic (the edge's topics), in this market and contain a figure."""
    topic = topic or TOPICS.get(key) or TOPICS.get(key.split("_")[0], ".")
    reports, mi = [], []
    for c in chains:
        text = f"{c['claim']} {c.get('quote', '')} {c.get('mechanism', '')}"
        if c["date"] > known_by or not NUMBER.search(text):
            continue
        own = c["id"] in rule_chain_ids
        on_topic = re.search(topic, f"{c['claim']} {c.get('quote', '')}", re.I) or own
        if c.get("mi"):
            in_market = (c["region"] == {"US": "미국", "EU": "유럽", "KR": "한국"}[market])
        else:
            in_market = re.search(REGION[market], c.get("region") or "") or c["entity"] in ("hyundai", "kia", "hyundai_kia")
        if on_topic and in_market:
            (mi if c.get("mi") else reports).append(c)
    order = lambda c: (c["id"] in rule_chain_ids, c.get("grade", "") == "A", c["date"])
    reports.sort(key=order, reverse=True)
    mi.sort(key=order, reverse=True)
    return reports[:MAX_CHAINS] + mi[:MAX_MI]


async def _extract(key: str, market: str, description: str, cands: list[dict]) -> list[dict]:
    payload = {"effect": description, "market": market,
               "chains": [{"chain_id": c["id"], "date": c["date"], "source": c["brokerage"], "entity": c["entity"],
                           "region": c.get("region"), "claim": c["claim"], "quote": c.get("quote", ""),
                           **({"grade": c["grade"]} if c.get("grade") else {})} for c in cands]}
    client = None  # llm.py owns the Claude client
    result = await rr._json_call(client, rr.model_name(), PROMPT, json.dumps(payload, ensure_ascii=False), "figures", SCHEMA)
    by_id = {c["id"]: c for c in cands}
    kept = []
    for f in result["figures"]:
        c = by_id.get(f["chain_id"])
        if not c:
            continue
        source = f"{c['claim']} {c.get('quote', '')}".replace(" ", "")
        if f["value_text"].replace(" ", "") not in source:
            continue  # not in the report text: dropped
        kept.append({**f, "date": c["date"], "source": c["brokerage"], "claim": c["claim"], "url": c["source_url"],
                     "origin": "mi" if c.get("mi") else "report", "grade": c.get("grade")})
    return kept


def attach(targets: dict[str, dict], chains: list[dict], cutoff: str, known_by: str | None = None, llm: bool = True) -> None:
    """Fill signal['analyst'] for every signal in place (one extraction per cause and market).
    llm=False reads the cache only: a signal not extracted yet gets no figures and `analyst_missing` (no LLM call)."""
    if not rr.is_configured():
        for t in targets.values():
            for s in t["signals"]:
                s["analyst_note"] = "OPENAI_API_KEY 없음 — 애널리스트 수치 추출 생략"
        return
    patterns = json.loads(rr.PATTERNS_JSON.read_text(encoding="utf-8"))
    rule_chains = {h["id"]: set(h["chain_ids"]) for h in patterns["heuristics"]}
    known_by = known_by or month_end(cutoff).isoformat()
    jobs: dict[tuple, dict] = {}
    for t in targets.values():
        for s in t["signals"]:
            k = _job(s, t["market"])
            if k not in jobs:
                description = f"{s['name']}: {s['cause'][:300]}"
                own = set(k[2]) | set(s.get("chain_ids") or []) or rule_chains.get(s["basis"], set())
                cands = _candidates(k[0], k[1], chains, known_by, own, s.get("topics") or None)
                legacy = hashlib.sha256(json.dumps([k[:2], description, [c["id"] for c in cands], rr.model_name(), PROMPT],
                                                   ensure_ascii=False).encode()).hexdigest()[:16]
                digest = hashlib.sha256(json.dumps([k[:2], description, [c["id"] for c in cands], PROMPT],
                                                   ensure_ascii=False).encode()).hexdigest()[:16]
                by_source = hashlib.sha256(json.dumps([k[:2], [c["id"] for c in cands], PROMPT], ensure_ascii=False).encode()).hexdigest()[:16]
                jobs[k] = {"description": description, "cands": cands, "digest": digest, "legacy": legacy, "by_source": by_source}
    CACHE.mkdir(parents=True, exist_ok=True)

    async def run(k: tuple, job: dict) -> None:
        # same edge, market and candidate sources (reports / MI facts unchanged) → the earlier extraction
        src = CACHE / "by_source" / f"{job['by_source']}.json"
        path = src if src.exists() else CACHE / f"{job['digest']}.json"
        if not path.exists() and (CACHE / f"{job['legacy']}.json").exists():  # stored before the key dropped the model name
            path = CACHE / f"{job['legacy']}.json"
        if path.exists():
            job["figures"] = json.loads(path.read_text(encoding="utf-8"))["figures"]
            if not src.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                src.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            return
        if not llm:
            job["figures"], job["missing"] = [], True
            return
        job["figures"] = await _extract(k[0], k[1], job["description"], job["cands"]) if job["cands"] else []
        path.write_text(json.dumps({"key": list(k[:2]), "figures": job["figures"]}, ensure_ascii=False, indent=1), encoding="utf-8")
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(json.dumps({"key": list(k[:2]), "figures": job["figures"]}, ensure_ascii=False, indent=1), encoding="utf-8")

    async def all_jobs() -> None:
        await asyncio.gather(*(run(k, j) for k, j in jobs.items()))
    asyncio.run(all_jobs())
    for t in targets.values():
        for s in t["signals"]:
            job = jobs[_job(s, t["market"])]
            s["analyst"] = job["figures"]
            if job.get("missing"):
                s["analyst_missing"] = True
            n_mi = sum(1 for c in job["cands"] if c.get("mi"))
            s["analyst_note"] = (f"후보 리포트 {len(job['cands']) - n_mi}건·시장 정보 {n_mi}건 중 수치 {len(job['figures'])}건"
                                 if job["cands"] else "관련 수치가 있는 리포트·시장 정보 없음")
