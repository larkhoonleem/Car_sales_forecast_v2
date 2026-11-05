"""The Hyundai/Kia sales forecast persona: what it knows at a given month.

The live agent (persona_agent) and the backtest (persona_backtest) both build the
persona's context here, so the persona that answers questions is the same one
whose track record the backtest measures. At a cutoff month the persona sees
only what existed then: monthly sales up to the cutoff, causal chains and volume
forecasts from reports published in the preceding EVIDENCE_DAYS, and the rules
of thumb / patterns already supported by at least two chains dated on or before
the cutoff.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.agents import report_reasoning as rr
from app.agents.report_research import PROJECT_ROOT

SALES_DIR = PROJECT_ROOT / "data/sales"
PERSONA_DIR = PROJECT_ROOT / "agents/hyundai_analyst"

EVIDENCE_DAYS = 270
MAX_CHAINS = 70
MAX_FORECASTS = 40
TARGETS = {
    "Hyundai": "현대차 브랜드 전체", "Kia": "기아 브랜드 전체",
    "Hyundai_Tucson": "투싼", "Hyundai_Elantra": "엘란트라(아반떼)", "Hyundai_SantaFe": "싼타페", "Hyundai_Ioniq5": "아이오닉 5",
    "Kia_Sportage": "스포티지", "Kia_Telluride": "텔루라이드", "Kia_Sorento": "쏘렌토", "Kia_EV6": "EV6",
}


# --- sales -------------------------------------------------------------------

def load_sales() -> dict[str, dict[str, int]]:
    series: dict[str, dict[str, int]] = {}
    for brand in ("hyundai", "kia"):
        with (SALES_DIR / f"{brand}_us_brand_monthly.csv").open(encoding="utf-8") as handle:
            series[brand.capitalize()] = {r["year_month"]: int(r["sales_units"]) for r in csv.DictReader(handle)}
        with (SALES_DIR / f"{brand}_us_model_monthly.csv").open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                for column, value in row.items():
                    if column != "year_month" and value:
                        series.setdefault(column, {})[row["year_month"]] = int(value)
    return {t: series[t] for t in TARGETS if t in series}


def latest_month(sales: dict[str, dict[str, int]]) -> str:
    """Last month observed for both brands — the live persona's cutoff."""
    return min(max(sales[brand]) for brand in ("Hyundai", "Kia"))


def shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    total = y * 12 + (m - 1) + n
    return f"{total // 12}-{total % 12 + 1:02d}"


def window_yoy(sales: dict[str, int], first: str, months: int) -> float | None:
    cur = [sales.get(shift(first, i)) for i in range(months)]
    prev = [sales.get(shift(first, i - 12)) for i in range(months)]
    if None in cur or None in prev or sum(prev) == 0:
        return None
    return (sum(cur) / sum(prev) - 1) * 100


def month_end(month: str) -> date:
    return date.fromisoformat(shift(month, 1) + "-01") - timedelta(days=1)


def sales_table(sales: dict[str, dict[str, int]], cutoff: str) -> str:
    lines = []
    for target, label in TARGETS.items():
        series = sales.get(target, {})
        months = [shift(cutoff, -i) for i in range(23, -1, -1)]
        cells = []
        for m in months:
            if m in series:
                prev = series.get(shift(m, -12))
                yoy = f"{(series[m] / prev - 1) * 100:+.0f}%" if prev else "n/a"
                cells.append(f"{m}:{series[m]:,}({yoy})")
        lines.append(f"[{target}] {label}: " + (" ".join(cells) if cells else "판매 이력 없음"))
    return "\n".join(lines)


# --- persona definition --------------------------------------------------------

def persona_principles() -> str:
    """Time-neutral parts of soul.md: belief headlines and the thinking order (no dated examples)."""
    soul = (PERSONA_DIR / "soul.md").read_text(encoding="utf-8")
    beliefs = re.findall(r"^\d+\. \*\*(.+?)\*\*", soul.split("## 핵심 신념", 1)[1].split("## ", 1)[0], re.M)
    order = soul.split("## 생각하는 순서", 1)[1].split("## ", 1)[0].strip()
    return "핵심 신념:\n" + "\n".join(f"- {b}" for b in beliefs) + "\n\n생각하는 순서:\n" + order


# --- knowledge and evidence available at a cutoff ----------------------------

@dataclass
class Sources:
    """Everything the persona could ever know; context_at() slices it by date."""
    patterns: dict[str, Any]
    chains: list[dict]
    docs: dict[str, dict]


def load_sources() -> Sources:
    return Sources(
        patterns=json.loads(rr.PATTERNS_JSON.read_text(encoding="utf-8")),
        chains=rr._all_chains(),
        docs={i: d for i in rr.corpus_ids() if rr.is_current(i, d := rr.cached_reasoning(i))},
    )


@dataclass
class Context:
    cutoff: str
    heuristics: list[dict] = field(default_factory=list)
    patterns: list[dict] = field(default_factory=list)
    chains: list[dict] = field(default_factory=list)
    forecasts: list[dict] = field(default_factory=list)


def knowledge_at(patterns: dict[str, Any], cutoff_day: str) -> tuple[list[dict], list[dict]]:
    index = patterns["chain_index"]
    def supported(ids: list[str]) -> int:
        return sum(1 for i in ids if i in index and index[i]["date"] <= cutoff_day)
    heuristics = [h for h in patterns["heuristics"] if supported(h["chain_ids"]) >= 2]
    known = [p for p in patterns["patterns"] if supported(p["chain_ids"]) >= 2]
    return heuristics, known


def evidence_at(chains: list[dict], docs: dict[str, dict], cutoff_day: str) -> tuple[list[dict], list[dict]]:
    start = (date.fromisoformat(cutoff_day) - timedelta(days=EVIDENCE_DAYS)).isoformat()
    recent = [c for c in chains if start < c["date"] <= cutoff_day]
    relevant = [c for c in recent if c["entity"] in {"hyundai", "kia", "hyundai_kia"}
                or (c["entity"] == "industry" and re.search(r"미국|US|글로벌", c["region"]))]
    relevant.sort(key=lambda c: (c["date"], c["causal_type"] == "forecast"), reverse=True)
    forecasts = []
    for doc_id, doc in docs.items():
        if not (start < doc["date"] <= cutoff_day):
            continue
        for v in doc["volume_forecasts"]:
            if v["is_forecast"] and v.get("quote_verified") and re.search(r"미국|글로벌|현대|기아|Hyundai|Kia", v["scope"]):
                forecasts.append({"date": doc["date"], "org": doc["brokerage"], **{k: v[k] for k in ("scope", "period", "units", "unit_label", "yoy_pct")}})
    forecasts.sort(key=lambda f: f["date"], reverse=True)
    return relevant[:MAX_CHAINS], forecasts[:MAX_FORECASTS]


def context_at(sources: Sources, cutoff: str) -> Context:
    day = month_end(cutoff).isoformat()
    heuristics, patterns = knowledge_at(sources.patterns, day)
    chains, forecasts = evidence_at(sources.chains, sources.docs, day)
    return Context(cutoff, heuristics, patterns, chains, forecasts)


def evidence_sections(ctx: Context, patterns_section: str | None = None) -> list[str]:
    """Prompt sections for the rules, patterns, chains and volume forecasts in a context.

    patterns_section replaces the flat pattern list (the live agent passes the ontology's mechanism view).
    """
    return [
        "## 판단 규칙 (이 시점까지 근거가 쌓인 것)\n" + "\n".join(f"{h['id']}: {h['rule']}" for h in ctx.heuristics),
        patterns_section or "## 인과 패턴\n" + "\n".join(f"{p['id']} {p['name']} ({p['typical_direction']}): {p['causal_path']}" for p in ctx.patterns),
        "## 최근 9개월 보고서 인과 chain (최신순)\n" + ("\n".join(
            f"{c['id']} | {c['date']} | {c['brokerage']} ({rr.SOURCE_GROUPS[c['source_group']]}) | 대상 {c['entity']} | {c['causal_type']} {c['direction']} | "
            f"{c['region']}/{c['segment']} | 기간 {c['horizon']} | {c['claim']} | {c['mechanism']}" for c in ctx.chains) or "(없음)"),
        "## 보고서 판매 전망치 (최신순)\n" + ("\n".join(
            f"{f['date']} {f['org']}: {f['scope']} {f['period']} {f['units']} {f['unit_label']} (YoY {f['yoy_pct']})" for f in ctx.forecasts) or "(없음)"),
    ]
