"""Evidence-led Hyundai/Kia report research with parallel domain subagents.

This first pass deliberately uses source-grounded retrieval and transparent
language cues rather than making an untraceable LLM-generated sales claim.
Each domain agent returns attributed excerpts and a lightweight tone balance.
"""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
REPORTS_DIR = PROJECT_ROOT / "data/evidence/investment_reports/hankyung"
MANIFEST_PATH = REPORTS_DIR / "manifest.csv"
CACHE_PATH = REPORTS_DIR / "extracted_text.jsonl"
RESULTS_DIR = PROJECT_ROOT / "data/evidence/report_agent_results"

UP_TERMS = (
    "증가", "상승", "개선", "회복", "확대", "견조", "호조", "상향", "성장", "강세", "수혜", "양호",
    "increase", "growth", "recovery", "improve", "upside", "strong", "beat", "expand",
)
DOWN_TERMS = (
    "감소", "하락", "둔화", "부진", "악화", "하회", "부담", "불확실", "차질", "축소", "역풍", "하향", "약세", "리스크",
    "decline", "slowdown", "weak", "below", "risk", "pressure", "shortage", "miss", "drop", "uncertain",
)

AGENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "demand_market",
        "name": "시장 수요",
        "description": "소비자 수요, 지역별 판매, 시장점유율, 재고 및 주문 상황",
        "terms": ("수요", "판매", "시장점유율", "재고", "인센티브", "소비", "도매", "소매", "시장 회복", "주문", "demand", "sales", "market share", "inventory", "retail", "wholesale", "consumer", "orders"),
    },
    {
        "id": "cost_macro",
        "name": "비용 및 거시경제",
        "description": "유가, 환율, 관세, 금리, 원자재 및 차량 구매 여건",
        "terms": ("국제유가", "유가 상승", "유가 하락", "유가 변동", "원유 가격", "휘발유 가격", "환율", "관세", "금리", "원자재", "물류비", "원가 부담", "비용 증가", "수익성 부담", "인플레이션", "oil", "fuel", "forex", "exchange rate", "tariff", "interest rate", "raw material", "freight", "inflation", "cost pressure"),
    },
    {
        "id": "ev_policy",
        "name": "전기차·하이브리드·정책",
        "description": "전기차·하이브리드 수요, 보조금, 세액공제, 규제 및 충전 인프라",
        "terms": ("전기차", "전기차 보조금", "보조금", "세액공제", "하이브리드", "친환경차", "충전", "배출 규제", "ev", "bev", "hev", "hybrid", "subsidy", "tax credit", "incentive", "charging", "emission regulation"),
    },
    {
        "id": "production_supply",
        "name": "생산 및 공급",
        "description": "공장 생산량, 생산능력, 부품 수급, 물류 및 생산 차질",
        "terms": ("생산", "공장", "가동률", "공급", "부품", "반도체", "재고 부족", "파업", "화재", "생산 차질", "production", "factory", "capacity", "supply", "parts", "chip", "shortage", "strike", "disruption", "logistics"),
    },
    {
        "id": "product_mix",
        "name": "제품 및 차종 구성",
        "description": "신차 출시, 상품 변경 주기, 가격 결정력 및 차종 구성",
        "terms": ("신차", "출시", "상품성", "믹스", "판매 구성", "가격 인상", "제네시스", "투싼", "싼타페", "팰리세이드", "아이오닉", "신형", "new model", "launch", "refresh", "mix", "pricing", "genesis", "tucson", "santa fe", "ioniq", "palisade"),
    },
)

_cache: dict[str, dict[str, Any]] | None = None


def _load_cached_text() -> dict[str, dict[str, Any]]:
    global _cache
    if _cache is None:
        loaded: dict[str, dict[str, Any]] = {}
        if CACHE_PATH.exists():
            with CACHE_PATH.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                        loaded[item["report_idx"]] = item
                    except (json.JSONDecodeError, KeyError):
                        continue
        _cache = loaded
    return _cache


def load_report_documents(companies: list[str] | None = None) -> list[dict[str, Any]]:
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Report manifest not found: {MANIFEST_PATH}")

    requested = set(companies or ["Hyundai", "Kia"])
    cached = _load_cached_text()
    extracted: list[dict[str, Any]] = []
    cache_changed = False
    seen_content: set[str] = set()
    with MANIFEST_PATH.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    for row in rows:
        if row.get("company") not in requested or row.get("download_status") not in {"downloaded", "already_present"}:
            continue
        content_hash = row.get("sha256", "")
        if content_hash and content_hash in seen_content:
            continue
        if content_hash:
            seen_content.add(content_hash)
        report_idx = row["report_idx"]
        pdf_path = PROJECT_ROOT / row["local_path"]
        if report_idx in cached and pdf_path.exists() and cached[report_idx].get("bytes") == pdf_path.stat().st_size:
            text = cached[report_idx].get("text", "")
        else:
            if not pdf_path.exists():
                continue
            try:
                reader = PdfReader(str(pdf_path))
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            except Exception as exc:  # malformed or encrypted report; preserve other evidence
                logger.warning("Could not extract report %s: %s", report_idx, exc)
                continue
            cached[report_idx] = {"report_idx": report_idx, "bytes": pdf_path.stat().st_size, "text": text}
            cache_changed = True
        extracted.append({**row, "text": text})

    if cache_changed:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CACHE_PATH.open("w", encoding="utf-8") as handle:
            for item in cached.values():
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    return extracted


def _date_value(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        return None


def _blocks(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    return [" ".join(lines[start : start + 4]) for start in range(0, len(lines), 2)]


def _term_hits(text: str, terms: tuple[str, ...]) -> int:
    lowered = text.lower()
    total = 0
    for term in terms:
        normalized = term.lower()
        if term.isascii():
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(normalized).replace(r"\ ", r"\s+") + r"(?![a-z0-9])")
            total += len(pattern.findall(lowered))
        else:
            total += lowered.count(normalized)
    return total


def _excerpt_around(text: str, terms: tuple[str, ...], limit: int = 360) -> str:
    """Center a short, attributable excerpt on an actual topic keyword."""
    hits: list[tuple[int, int]] = []
    lowered = text.lower()
    for term in terms:
        if term.isascii():
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()).replace(r"\ ", r"\s+") + r"(?![a-z0-9])")
            hits.extend((m.start(), m.end()) for m in pattern.finditer(lowered))
        else:
            start = 0
            needle = term.lower()
            while (position := lowered.find(needle, start)) >= 0:
                hits.append((position, position + len(needle)))
                start = position + len(needle)
    if not hits or len(text) <= limit:
        return text[:limit] + ("…" if len(text) > limit else "")
    # Prefer the first occurrence of the longest, most specific matching term.
    start_hit, end_hit = min(hits, key=lambda pair: (-(pair[1] - pair[0]), pair[0]))
    left = max(0, start_hit - (limit - (end_hit - start_hit)) // 2)
    right = min(len(text), left + limit)
    left = max(0, right - limit)
    excerpt = text[left:right]
    return ("…" if left else "") + excerpt + ("…" if right < len(text) else "")


def _tone(text: str) -> str:
    up = _term_hits(text, UP_TERMS)
    down = _term_hits(text, DOWN_TERMS)
    if up >= down + 2:
        return "supportive"
    if down >= up + 2:
        return "cautionary"
    return "mixed"


# Best matching excerpt per (report, agent). The match does not depend on the
# comparison window, so turning-point runs reuse it instead of rescanning text.
_match_cache: dict[tuple[str, str], tuple[int, str, str] | None] = {}


class EvidenceSubagent:
    """Retrieve and label source excerpts for one defined sales driver."""

    def __init__(self, spec: dict[str, Any]):
        self.spec = spec

    def _best_match(self, doc: dict[str, Any]) -> tuple[int, str, str] | None:
        key = (doc["report_idx"], self.spec["id"])
        if key not in _match_cache:
            matching = []
            for block in _blocks(doc.get("text", "")):
                score = _term_hits(block, self.spec["terms"])
                if score:
                    matching.append((score, block))
            if matching:
                matching.sort(key=lambda item: item[0], reverse=True)
                excerpt = _excerpt_around(matching[0][1], self.spec["terms"])
                _match_cache[key] = (matching[0][0], excerpt, _tone(excerpt))
            else:
                _match_cache[key] = None
        return _match_cache[key]

    async def analyze(
        self,
        documents: list[dict[str, Any]],
        recent_start: date,
        previous_start: date,
        end_date: date,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._analyze_sync, documents, recent_start, previous_start, end_date)

    def _analyze_sync(
        self,
        documents: list[dict[str, Any]],
        recent_start: date,
        previous_start: date,
        end_date: date,
    ) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        for doc in documents:
            published = _date_value(doc.get("publication_date", ""))
            if not published or published > end_date:
                continue
            match = self._best_match(doc)
            if match is None:
                continue
            relevance, excerpt, tone = match
            candidates.append({
                "report_idx": doc["report_idx"],
                "company": doc["company"],
                "ticker": doc["ticker"],
                "date": doc["publication_date"],
                "title": doc["title"],
                "brokerage": doc.get("brokerage", ""),
                "url": doc["source_url"],
                "local_path": doc["local_path"],
                "relevance": relevance,
                "tone": tone,
                "excerpt": excerpt,
                "period": "recent" if published >= recent_start else ("previous" if published >= previous_start else "older"),
            })

        recent = [x for x in candidates if x["period"] == "recent"]
        previous = [x for x in candidates if x["period"] == "previous"]
        tone_counts = Counter(item["tone"] for item in recent)

        def select_examples(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
            by_relevance = sorted(items, key=lambda item: (item["relevance"], item["date"]), reverse=True)
            by_date = sorted(items, key=lambda item: (item["date"], item["relevance"]), reverse=True)
            selected: dict[str, dict[str, Any]] = {}
            for item in (by_relevance[: max(1, limit // 2)] + by_date[:limit]):
                selected[item["report_idx"]] = item
            return sorted(selected.values(), key=lambda item: (item["date"], item["relevance"]), reverse=True)[:limit]

        if not recent:
            reading = "최근 비교 기간에 일치하는 근거 문장을 찾지 못했습니다."
        else:
            reading = (
                f"최근 비교 기간에 {len(recent)}건, 직전 비교 기간에 {len(previous)}건의 관련 보고서가 있습니다. "
                "이 수치는 주제별 보고서 범위를 나타내며, 판매에 유리하거나 불리한 영향을 뜻하지 않습니다."
            )

        return {
            "id": self.spec["id"],
            "name": self.spec["name"],
            "description": self.spec["description"],
            "matching_reports_5y": len(candidates),
            "matching_reports_recent": len(recent),
            "matching_reports_previous": len(previous),
            "change_vs_previous_window": len(recent) - len(previous),
            "recent_tone_counts": {key: tone_counts.get(key, 0) for key in ("supportive", "cautionary", "mixed")},
            "reading": reading,
            "recent_evidence": select_examples(recent, 4),
            "previous_evidence": select_examples(previous, 2),
        }


def _subtract_months(value: date, months: int) -> date:
    year = value.year
    month = value.month - months
    while month <= 0:
        year -= 1
        month += 12
    day = min(value.day, (date(year + (month == 12), month % 12 + 1, 1) - date.resolution).day)
    return date(year, month, day)


async def run_report_research(
    companies: list[str] | None = None,
    lookback_months: int = 12,
    as_of: date | None = None,
) -> dict[str, Any]:
    companies = companies or ["Hyundai", "Kia"]
    documents = await asyncio.to_thread(load_report_documents, companies)
    if not documents:
        raise FileNotFoundError("No downloaded Hyundai/Kia reports are available for the selected companies.")
    with MANIFEST_PATH.open(encoding="utf-8-sig", newline="") as handle:
        manifest_records = [
            row for row in csv.DictReader(handle)
            if row.get("company") in set(companies)
            and row.get("download_status") in {"downloaded", "already_present"}
        ]
    end_date = as_of or date.today()
    recent_start = _subtract_months(end_date, lookback_months)
    previous_start = _subtract_months(recent_start, lookback_months)
    agents = [EvidenceSubagent(spec) for spec in AGENT_SPECS]
    results = await asyncio.gather(*[
        agent.analyze(documents, recent_start, previous_start, end_date) for agent in agents
    ])

    total_recent = sum(
        1 for doc in documents
        if (published := _date_value(doc.get("publication_date", ""))) is not None
        and recent_start <= published <= end_date
    )
    total_previous = sum(
        1 for doc in documents
        if (published := _date_value(doc.get("publication_date", ""))) is not None
        and previous_start <= published < recent_start
    )
    latest = max((_date_value(d.get("publication_date", "")) for d in documents), default=None)
    assessment = (
        "보고서에서 판매에 영향을 줄 수 있는 다섯 가지 요인의 단서를 정리했습니다. 아래의 출처별 인용과 이전 기간 비교를 검토하세요. 현재 단계에서는 판매 방향을 단정하지 않습니다."
    )

    result = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "companies": companies,
        "as_of": end_date.isoformat(),
        "latest_report_date": latest.isoformat() if latest else None,
        "lookback_months": lookback_months,
        "comparison_windows": {
            "recent_start": recent_start.isoformat(), "end": end_date.isoformat(),
            "previous_start": previous_start.isoformat(), "previous_end_exclusive": recent_start.isoformat(),
        },
        "coverage": {
            "manifest_records": len(manifest_records),
            "reports_loaded": len(documents),
            "duplicate_files_collapsed": max(0, len(manifest_records) - len(documents)),
            "reports_recent_window": total_recent,
            "reports_previous_window": total_previous,
        },
        "assessment": assessment,
        "tone_screen_note": "긍정·주의 표현 집계는 키워드로 문장을 찾는 용도입니다. 부정 표현이 포함되거나 차량 판매가 아닌 실적·주가를 가리킬 수 있으므로 판매 전망으로 해석하면 안 됩니다. 각 에이전트는 검토할 수 있도록 출처가 표시된 문장을 제시합니다.",
        "subagents": results,
        "source": "Hankyung Consensus downloaded company research reports",
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "latest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown = [
        "# Hyundai/Kia analyst report evidence scan",
        "",
        f"Generated: {result['generated_at']}  ",
        f"Companies: {', '.join(companies)}  ",
        f"Unique report files analyzed: {len(documents)} of {len(manifest_records)} manifest records · recent window: {total_recent} · prior window: {total_previous}",
        "",
        result["assessment"],
        "",
        f"> {result['tone_screen_note']}",
    ]
    for agent_result in results:
        markdown.extend(["", f"## {agent_result['name']}", "", agent_result["reading"], ""])
        for evidence in agent_result["recent_evidence"]:
            markdown.extend([
                f"### {evidence['date']} · {evidence['company']} · {evidence['brokerage']}",
                f"[{evidence['title']}]({evidence['url']})",
                "",
                evidence["excerpt"],
                "",
            ])
    (RESULTS_DIR / "latest.md").write_text("\n".join(markdown), encoding="utf-8")
    return result
