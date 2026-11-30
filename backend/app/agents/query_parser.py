"""The one question parser both agents use (the LLM persona agent and the ontology engine).

A question becomes a structured query: which targets, which markets, which task, and which
period. Both agents then answer the same query from the same per-market data cutoffs, so a
difference between their answers comes from their reasoning, not from reading the question
differently.

Periods:
  calendar  '2027년', '2027년 상반기/하반기', '2027년 1분기', '내년', '올해' -> fixed months
  relative  'N개월', '반기', '분기', or nothing -> the N months after the data cutoff (default 3)
For each market, resolve() splits a period into months already observed (actuals) and months
to forecast. Forecasts reach at most MAX_FORECAST months past the cutoff.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.agents import persona
from app.agents.persona import shift

MARKET_WORDS = {"US": r"미국|북미|\bus\b|u\.s\.|america", "EU": r"유럽|독일|\beu\b|europe|germany",
                "KR": r"한국|국내|내수|\bkr\b|korea"}
MARKET_NAMES = {"US": "미국", "EU": "유럽", "KR": "한국"}
DEFAULT_MONTHS = 3
MAX_FORECAST = 24
SKILLS = [("turning-point-diagnosis", r"왜|원인|변곡|why"),
          ("scenario-forecast", r"시나리오|만약|what if|\bif\b"),
          ("monthly-sales-comment", r"지난달|코멘트|어땠")]
SKILL_LABELS = {"forecast": "판매 전망", "scenario-forecast": "시나리오 예측",
                "turning-point-diagnosis": "변곡점 진단", "monthly-sales-comment": "월간 코멘트"}


def market_cutoffs(sales: dict[str, dict[str, int]], rows: list[dict[str, str]] | None = None) -> dict[str, str]:
    """One data cutoff shared by every market: the last month observed for every primary target in every market.

    U.S. and German data are published on different days; using the earliest common month keeps both regions
    on the same footing. Competitors without that month (e.g. makers that report quarterly) show it as a gap.
    """
    rows = rows if rows is not None else persona.TARGET_ROWS
    per_market: dict[str, str] = {}
    for t in rows:
        if t["role"] == "primary" and sales.get(t["target"]):
            last = max(sales[t["target"]])
            per_market[t["market"]] = min(per_market.get(t["market"], last), last)
    if not per_market:
        return {}
    common = min(per_market.values())
    return {m: common for m in sorted({t["market"] for t in rows})}


def data_gaps(sales: dict[str, dict[str, int]], cutoff: str, rows: list[dict[str, str]] | None = None) -> dict[str, list[str]]:
    """Targets whose series stops before the common cutoff, with the missing months."""
    rows = rows if rows is not None else persona.TARGET_ROWS
    gaps = {}
    for t in rows:
        s = sales.get(t["target"])
        if s and max(s) < cutoff:
            gaps[t["target"]] = months(shift(max(s), 1), cutoff)
    return gaps


def _period(q: str, today: date) -> dict[str, Any]:
    year = r"(?<![\d-])(20[2-4]\d)(?![\d-])"
    if m := re.search(year + r"\s*년?\s*(상반기|하반기|1h|2h|h1|h2)", q):
        y, half = int(m.group(1)), m.group(2)
        first = half in ("상반기", "1h", "h1")
        return {"kind": "calendar", "label": f"{y}년 {'상반기' if first else '하반기'}",
                "start": f"{y}-{'01' if first else '07'}", "end": f"{y}-{'06' if first else '12'}"}
    if (m := re.search(year + r"\s*년?\s*([1-4])\s*(?:분기|q)", q)) or (m := re.search(r"([1-4])\s*q\s*" + year, q)):
        a, b = m.group(1), m.group(2)
        y, quarter = (int(a), int(b)) if len(a) == 4 else (int(b), int(a))
        return {"kind": "calendar", "label": f"{y}년 {quarter}분기",
                "start": f"{y}-{quarter * 3 - 2:02d}", "end": f"{y}-{quarter * 3:02d}"}
    if m := re.search(year, q):
        y = int(m.group(1))
        return {"kind": "calendar", "label": f"{y}년", "start": f"{y}-01", "end": f"{y}-12"}
    if re.search(r"내년|next year", q):
        y = today.year + 1
        return {"kind": "calendar", "label": f"{y}년 (내년)", "start": f"{y}-01", "end": f"{y}-12"}
    if re.search(r"올해|금년|this year", q):
        y = today.year
        return {"kind": "calendar", "label": f"{y}년 (올해)", "start": f"{y}-01", "end": f"{y}-12"}
    if m := re.search(r"(\d{1,2})\s*개월|(\d{1,2})\s*months?", q):
        n = min(max(int(m.group(1) or m.group(2)), 1), MAX_FORECAST)
        return {"kind": "relative", "label": f"향후 {n}개월", "months": n}
    if re.search(r"반기|half", q):
        return {"kind": "relative", "label": "향후 6개월", "months": 6}
    return {"kind": "relative", "label": f"향후 {DEFAULT_MONTHS}개월", "months": DEFAULT_MONTHS,
            "default": True}


# Words that ask for a group of cars rather than one: only these may stand in for car names
GROUP_WORDS = r"주\s*대상|타\s*[겟깃]|대상\s*차종|모든|전체|전\s*차종|sk\s*on|에스케이온|primary|all\s+(?:cars|models|targets)"


def clarification(markets: list[str], rows: list[dict[str, str]]) -> str:
    """The answer when no car could be found in the question: ask again, listing the cars that can be asked about."""
    names = MARKET_NAMES
    lines = ["질문에서 어느 차종인지 찾지 못했습니다. 차종 이름을 넣어 다시 물어 주세요.", ""]
    for m in markets:
        prim = [re.sub(r"\s*\((미국|유럽|한국)\)$", "", t["label"]) for t in rows if t["market"] == m and t["role"] == "primary"]
        comp = [re.sub(r"\s*\((미국|유럽|한국)\)$", "", t["label"]) for t in rows if t["market"] == m and t["role"] != "primary"]
        lines.append(f"- {names.get(m, m)} SK On 대상 차종: {', '.join(prim)}")
        if comp:
            lines.append(f"- {names.get(m, m)} 경쟁 차종: {', '.join(comp)}")
    lines += ["", "예: \"아이오닉 5 미국 판매 향후 3개월 전망은?\", \"Ford Puma 유럽 판매 향후 3개월 전망은?\", \"EV9 한국 판매 전망\". "
              "여러 차종을 한꺼번에 보려면 \"유럽 주 대상 차종 전망\"처럼 물어 주세요."]
    return "\n".join(lines)


def parse(question: str, rows: list[dict[str, str]] | None = None, today: date | None = None) -> dict[str, Any]:
    """{skill, targets, markets, period}. Targets come from targets.csv aliases, limited to the markets named."""
    rows = rows if rows is not None else persona.TARGET_ROWS
    q = question.lower()
    present = sorted({t["market"] for t in rows})
    named_markets = [m for m, p in MARKET_WORDS.items() if re.search(p, q, re.I)]
    markets = [m for m in (named_markets or present) if m in present]
    named = [t["target"] for t in rows if t["market"] in markets and re.search(t["aliases"], question, re.I)]
    if re.search(r"경쟁|competitor|rival", q) and named:
        # A primary brings its rivals; a competitor brings the primaries it competes with, then their rivals
        models = {t["model"] for t in rows if t["target"] in named}
        models |= {m for t in rows if t["target"] in named for m in t["competes_with"].split(";") if m}
        named += [t["target"] for t in rows if t["market"] in markets
                  and (t["model"] in models or set(t["competes_with"].split(";")) & models)]
    if not named and re.search(r"경쟁|competitor|rival", q):
        named = [t["target"] for t in rows if t["market"] in markets]
    unresolved = False
    if named:
        targets = list(dict.fromkeys(named))
    elif re.search(GROUP_WORDS, q, re.I):  # a group asked for by name ("유럽 주 대상 차종")
        targets = [t["target"] for t in rows if t["role"] == "primary" and t["market"] in markets]
    else:  # no car found: ask again instead of answering for every car
        targets, unresolved = [], True
    skill = next((s for s, p in SKILLS if re.search(p, q)), "forecast")
    out = {"skill": skill, "targets": targets,
           "markets": sorted({t["market"] for t in rows if t["target"] in targets}) if targets else markets,
           "period": _period(q, today or date.today())}
    if unresolved:
        out.update(unresolved=True, clarification=clarification(markets, rows))
    return out


def months(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = shift(m, 1)
    return out


def resolve(period: dict[str, Any], cutoff: str) -> dict[str, Any]:
    """For one market's cutoff: the months the question asks about, which are observed, and which to forecast."""
    if period["kind"] == "relative":
        window = [shift(cutoff, i) for i in range(1, period["months"] + 1)]
    else:
        window = months(period["start"], period["end"])
    forecast = [m for m in window if m > cutoff]
    if forecast:
        forecast = [shift(cutoff, i) for i in range(1, len(months(shift(cutoff, 1), forecast[-1])) + 1)]
    asked = f"{window[0]}–{window[-1]}" if window else ""
    truncated = len(forecast) > MAX_FORECAST
    if truncated:
        forecast = forecast[:MAX_FORECAST]
        window = [m for m in window if m <= forecast[-1]]
    out_of_range = not window
    if out_of_range:
        forecast = []
    return {"window": window, "observed": [m for m in window if m <= cutoff], "forecast_months": forecast,
            "truncated": truncated, "out_of_range": out_of_range, "label": period["label"], "asked": asked,
            "range": f"{window[0]}–{window[-1]}" if window else ""}


def describe(query: dict[str, Any], cutoffs: dict[str, str]) -> str:
    """One Korean line both agents put in front of their reasoning."""
    parts = []
    for market in query["markets"]:
        r = resolve(query["period"], cutoffs[market])
        if r["out_of_range"]:
            parts.append(f"{market}: 질문 기간 {r['label']}({r['asked']})은 실적 기준월 {cutoffs[market]}에서 "
                         f"{MAX_FORECAST}개월 예측 범위 밖 — 예측하지 않음")
            continue
        bits = [f"{market}: 질문 기간 {r['label']} = {r['range']}" + (f" ({r['asked']} 중 예측 가능한 부분)" if r["truncated"] else ""),
                f"실적 기준월 {cutoffs[market]}"]
        if r["observed"]:
            bits.append(f"이미 관측된 달 {r['observed'][0]}–{r['observed'][-1]}(실적 사용)")
        if r["forecast_months"]:
            bits.append(f"예측할 달 {r['forecast_months'][0]}–{r['forecast_months'][-1]}")
        parts.append(", ".join(bits))
    if not query["targets"]:
        return "일반 질문 · 대상 차종 없음 (시장·정책·회사 자료로 답함, 차종별 수치 예측은 하지 않음) · " + " / ".join(parts)
    return f"{SKILL_LABELS.get(query['skill'], query['skill'])} · 대상 {', '.join(query['targets'])} · " + " / ".join(parts)


# --- routing: which agent answers ------------------------------------------------------------------------
# The ontology answers one kind of question: the sales of named cars (forecast, scenario, turning point, monthly comment).
# Everything else (markets, policy, companies, batteries, a car's facts) goes to the general agent.
SALES_INTENT = (r"전망|예측|판매|팔[리릴렸]|몇\s*대|대수|수요|시나리오|만약|변곡|추이|코멘트|지난달|어땠|어떻게\s*될|앞으로|향후|"
                r"왜|원인|떨어|늘[었어]|줄[었어]|감소|증가|forecast|outlook|sales|what\s*if|why")
# subjects that are not one car: a question about these without a car name is a general question, not a missing car
NON_CAR_SUBJECT = (r"시장|산업|업계|브랜드|회사|기업|정책|보조금|세액|ira|관세|유가|금리|환율|경기|배터리|충전|공장|"
                   r"현대(?!\s*[가-힣]*\s*(?:아이오닉|ioniq))|기아(?!\s*(?:ev|EV))|테슬라|tesla|gm|포드|ford|폭스바겐|vw|bev\s*비중|ev\s*비중|점유율")


def route(question: str, rows: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """{route: ontology | clarify | general, reason, ambiguous}. Rules only; `ambiguous` marks the one case left to a
    classifier: a car is named but no sales word is there ("아이오닉 5 앞으로 괜찮을까?" vs "아이오닉 5 배터리 공급사는?")."""
    q = question.lower()
    p = parse(question, rows)
    has_car = not p.get("unresolved")
    intent = bool(re.search(SALES_INTENT, q, re.I))
    if has_car and intent:
        return {"route": "ontology", "reason": "차종 판매 질문", "ambiguous": False, "query": p}
    if has_car:
        return {"route": "general", "reason": "차종은 있지만 판매 예측 질문이 아님", "ambiguous": True, "query": p}
    if intent and not re.search(NON_CAR_SUBJECT, q, re.I):
        return {"route": "clarify", "reason": "판매 질문인데 차종을 못 찾음", "ambiguous": False, "query": p}
    return {"route": "general", "reason": "차종 판매 예측이 아닌 질문", "ambiguous": False, "query": p}
