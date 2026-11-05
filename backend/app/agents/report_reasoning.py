"""Extract a demand analyst's reasoning chains from analyst reports.

Corpus: Hankyung Consensus broker reports on Hyundai/Kia (Korean PDFs) and the
Tier 1 U.S. industry data firms' forecast releases (Edmunds, J.D. Power,
S&P Global Mobility; English text). Each document is tagged with a source group
so the persona can compare viewpoints.

Pipeline: rule-based cleanup (drop financial tables, chart axes, boilerplate)
-> OpenAI structured extraction of claim/evidence/mechanism chains
-> verbatim-quote verification against the original text.
Results are cached per document under data/evidence/report_reasoning/.
"""

from __future__ import annotations

import asyncio
import csv
import json
import random
import re
import threading
from collections import Counter
from datetime import datetime
from typing import Any

from openai import AsyncOpenAI

from app.agents.pdf_text import extract_report_text
from app.agents.report_research import MANIFEST_PATH, PROJECT_ROOT, REPORTS_DIR, _load_cached_text
from app.config import get_settings

REASONING_DIR = PROJECT_ROOT / "data/evidence/report_reasoning"
PILOT_PATH = REASONING_DIR / "pilot.json"
PROMPT_VERSION = "v3"  # v3: PyMuPDF block-level text input
PILOT_SIZE = 50
# User-annotated example (LS증권 2026-10-16) kept in the pilot as a reference.
REFERENCE_IDS = ["653014"]
MAX_INPUT_CHARS = 30000

TIER1_DIR = PROJECT_ROOT / "data/evidence/investment_reports/tier1"
TIER1_MANIFEST = TIER1_DIR / "manifest.csv"
TIER1_PREFIX = "t1-"
PROMPT_VERSION_EN = "v3-en"
SOURCE_GROUPS = {"korea_broker": "한국 증권사", "us_data_firm": "미국 데이터 기관"}

DRIVERS =["demand_market", "cost_macro", "ev_policy", "production_supply", "product_mix"]

# Sections that start the back matter of a report: everything after is dropped.
_BACK_MATTER = re.compile(
    r"^\s*(Compliance Notice|투자등급 및 적용 ?기준|투자의견 및 목표주가 변동|투자의견 변동내역|"
    r"재무상태표|Financial Statements?|본 조사분석자료는|당사는 (본|동) 자료)"
)
_CAPTION = re.compile(r"^\s*(그림|표|도표|Figure|Fig\.|Table|Chart)\s*\d")
_SOURCE_NOTE = re.compile(r"^\s*(자료|주|Source|Note)\s*[:：]")
_STOCK_DATA = re.compile(
    r"(시가총액|발행주식수|52 ?주|외국인 ?지분율|배당수익률|일평균거래|KOSPI|KOSDAQ|목표주가|현재주가|"
    r"상승여력|투자의견|주주구성|Stock Data|Analyst|@|Research \d|컨센서스 대비|BPS|EPS)"
)
_VOLUME_ROW = re.compile(
    r"^\s*(\(?[가-힣A-Za-z ]{0,12}\)?\s*)?(판매량|판매대수|글로벌 ?판매|도매 ?판매|소매 ?판매|출하|생산량|"
    r"Sales volume|Wholesale|Retail|KRW/USD|원/달러)[^\n]{0,20}?(\s+-?[\d,.]+%?){3,}"
)
# pdf_text keeps only volume tables, so their period header and growth row survive too.
_TABLE_CONTEXT = re.compile(r"^\s*(\(단위[^)]*\)|%\s*yoy|YoY|증감률)(\s+-?[\w.,%]+){3,}\s*$", re.IGNORECASE)
_SPACED_HANGUL = re.compile(r"(?<![가-힣])(?:[가-힣] ){2,}[가-힣](?![가-힣])")


def _despace(line: str) -> str:
    """Join Korean words that PDF extraction split into single syllables ("수 익 성")."""
    return _SPACED_HANGUL.sub(lambda m: m.group(0).replace(" ", ""), line)


def clean_report_text(text: str) -> str:
    lines = text.splitlines()
    cutoff = len(lines)
    for i, line in enumerate(lines):
        if i > len(lines) * 0.3 and _BACK_MATTER.match(line):
            cutoff = i
            break
    body = [_despace(raw.strip()) for raw in lines[:cutoff]]
    repeats = Counter(line for line in body if line)
    kept: list[str] = []
    for line in body:
        if not line:
            if kept and kept[-1]:
                kept.append("")
            continue
        if repeats[line] > 1 and len(line) < 80:  # running page headers
            continue
        if _VOLUME_ROW.match(line) or _TABLE_CONTEXT.match(line):  # brokerage's own volume / FX forecast row
            kept.append(line)
            continue
        letters = len(re.findall(r"[가-힣A-Za-z]", line))
        hangul = len(re.findall(r"[가-힣]", line))
        digits = len(re.findall(r"\d", line))
        if letters < 4:  # chart axes, page numbers, stray figures
            continue
        if digits / len(line) > 0.3 and hangul < 15:  # table rows
            continue
        if _CAPTION.match(line) or _SOURCE_NOTE.match(line):
            continue
        if len(line) < 40 and _STOCK_DATA.search(line):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _manifest() -> list[dict[str, str]]:
    with MANIFEST_PATH.open(encoding="utf-8-sig", newline="") as handle:
        return [
            row for row in csv.DictReader(handle)
            if row.get("download_status") in {"downloaded", "already_present"}
        ]


def pilot_report_ids() -> list[str]:
    """Sample of substantive reports spread across years, brokerages and both companies.

    The saved list only grows: earlier picks are kept so their extractions stay valid.
    """
    existing: list[str] = []
    if PILOT_PATH.exists():
        existing = json.loads(PILOT_PATH.read_text(encoding="utf-8"))["report_ids"]
        if len(existing) >= PILOT_SIZE + len(REFERENCE_IDS):
            return existing
    cached = _load_cached_text()
    manifest = {r["report_idx"]: r for r in _manifest()}
    seen_hashes = {manifest[i]["sha256"] for i in existing if i in manifest}
    by_year: dict[str, list[dict[str, str]]] = {}
    for row in sorted(manifest.values(), key=lambda r: r["report_idx"]):
        if row["sha256"] in seen_hashes or row["report_idx"] in existing:
            continue
        seen_hashes.add(row["sha256"])
        if len(cached.get(row["report_idx"], {}).get("text", "")) < 5000:
            continue
        by_year.setdefault(row["publication_date"][:4], []).append(row)
    # Fixed-seed shuffle spreads picks across months; newest years come first so
    # recent reports get the extra slots.
    rng = random.Random(7)
    for rows in by_year.values():
        rng.shuffle(rows)
    years = sorted(by_year, reverse=True)
    picks = [manifest[i] for i in existing if i in manifest and i not in REFERENCE_IDS]
    brokerage_use = Counter(r["brokerage"] for r in picks)
    year_index = 0
    while len(picks) < PILOT_SIZE and any(by_year.values()):
        year = years[year_index % len(years)]
        year_index += 1
        candidates = by_year[year]
        if not candidates:
            continue
        want_company = "Kia" if len(picks) % 2 else "Hyundai"
        # Least-used brokerage first, preferring the alternating company.
        choice = min(candidates, key=lambda r: (brokerage_use[r["brokerage"]], r["company"] != want_company))
        candidates.remove(choice)
        brokerage_use[choice["brokerage"]] += 1
        picks.append(choice)
    ids = [r["report_idx"] for r in sorted(picks, key=lambda r: r["publication_date"])]
    ids += [i for i in REFERENCE_IDS if i not in ids]
    REASONING_DIR.mkdir(parents=True, exist_ok=True)
    PILOT_PATH.write_text(json.dumps({"report_ids": ids}, indent=2), encoding="utf-8")
    return ids


def _quote() -> dict[str, Any]:
    return {"type": "string", "description": "Verbatim copy of 1-2 sentences from the report text (max ~200 chars). Do not paraphrase."}


def _nullable(kind: str) -> dict[str, Any]:
    return {"type": [kind, "null"]}


SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["volume_stance", "summary", "chains", "volume_forecasts"],
    "properties": {
        "volume_stance": {"type": "string", "enum": ["up", "down", "flat", "mixed", "not_discussed"]},
        "summary": {"type": "string", "description": "한 문장: 이 보고서가 판매량을 어떻게 보는지와 핵심 원인"},
        "chains": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["claim", "causal_type", "direction", "metric", "horizon", "region", "segment", "evidence",
                             "mechanism", "conditions_risks", "drivers", "confidence", "hedge_wording", "quote"],
                "properties": {
                    "claim": {"type": "string", "description": "판매량에 대한 결론 (한국어, 결과 쪽)"},
                    "causal_type": {"type": "string", "enum": ["forecast", "result_explanation", "miss_attribution", "revision_reason"],
                                    "description": "forecast=앞으로의 판매 전망, result_explanation=지난 판매 실적의 원인 설명, miss_attribution=기대에 못 미친/넘어선 이유, revision_reason=판매 추정치를 바꾼 이유"},
                    "direction": {"type": "string", "enum": ["up", "down", "flat", "mixed"]},
                    "metric": {"type": "string", "enum": ["sales_volume", "production", "mix", "market_share", "inventory_incentive", "pricing", "other"]},
                    "horizon": {"type": "string", "description": "보고서에 명시된 기간만 (e.g. 4Q26, 2027, 하반기). 명시되지 않으면 '미명시'"},
                    "region": {"type": "string", "description": "e.g. 글로벌, 국내, 미국, 유럽, 중국, 인도, 신흥국"},
                    "segment": {"type": "string", "description": "e.g. 전체, HEV, EV, SUV, 제네시스, 특정 차종명"},
                    "evidence": {
                        "type": "array",
                        "description": "원인(들). 최소 1개 필요",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["type", "text", "quote"],
                            "properties": {
                                "type": {"type": "string", "enum": ["fact", "shock", "launch", "policy", "macro", "market", "guidance", "comparison"]},
                                "text": {"type": "string", "description": "원인 요약 (수치 포함)"},
                                "quote": _quote(),
                            },
                        },
                    },
                    "mechanism": {"type": "string", "description": "원인 → 중간 경로 → 판매 영향. 보고서가 말한 경로만, '→'로 연결"},
                    "conditions_risks": {
                        "type": "array",
                        "description": "보고서가 직접 언급한 전제·리스크만. 없으면 빈 배열",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["text", "quote"],
                            "properties": {"text": {"type": "string"}, "quote": _quote()},
                        },
                    },
                    "drivers": {"type": "array", "items": {"type": "string", "enum": DRIVERS}},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "hedge_wording": {"type": "string", "description": "확신 정도를 드러낸 원문 표현, e.g. '기대된다', '전망이다', '불가피'"},
                    "quote": _quote(),
                },
            },
        },
        "volume_forecasts": {
            "type": "array",
            "description": "판매량 수치. 표의 판매량 행은 전망 기간(E)마다 한 항목씩",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["scope", "period", "units", "unit_label", "yoy_pct", "is_forecast", "quote"],
                "properties": {
                    "scope": {"type": "string", "description": "e.g. 글로벌 도매, 중국 제외, 미국 소매"},
                    "period": {"type": "string"},
                    "units": _nullable("number"),
                    "unit_label": {"type": "string", "description": "e.g. 대, 천대, 만대"},
                    "yoy_pct": _nullable("number"),
                    "is_forecast": {"type": "boolean"},
                    "quote": _quote(),
                },
            },
        },
    },
}

SYSTEM_PROMPT = """당신은 자동차 판매 수요 예측 애널리스트 페르소나의 '추론 기억'을 만드는 연구원입니다.
증권사 보고서에서 차량 판매량에 대한 '인과 논리'만 추출하세요: 무엇이(원인) 어떤 경로로(메커니즘) 판매량·생산·믹스를 어떻게 바꾸는지(결과).

chain으로 인정하는 조건 (모두 충족):
1. 결과가 판매량·도매/소매·생산·재고/인센티브·차종 믹스(HEV/EV/SUV/제네시스)·지역별 판매 중 하나다.
2. 보고서가 그 결과의 원인을 명시했다 (파업·화재·반도체 같은 충격, 신차 출시, 관세·보조금 정책, 환율·금리, 시장 수요, 경쟁, 재고 등).
3. 원인과 결과를 잇는 문장이 원문에 있다.
원인 없이 수치만 나열한 문장, 매출·영업이익·OPM·목표주가·밸류에이션·주주환원에 대한 판단은 chain이 아닙니다.
단, 환율·관세·인센티브가 판매량이나 믹스로 이어진다고 쓴 경우는 chain입니다.

빠뜨리지 말 것:
- 보고서가 다룬 지역·차종 세그먼트마다 별도의 chain (예: 미국 HEV, 유럽 EV, 국내 신차).
- 기대에 못 미치거나 넘어선 이유 (miss_attribution) — 애널리스트의 사후 설명은 특히 중요합니다.
- 판매 추정치를 바꾼 이유 (revision_reason).
- 표의 판매량 전망 행은 volume_forecasts에 전망 기간마다 넣으세요.

규칙:
- quote는 보고서 원문을 글자 그대로 복사하세요. 요약·번역·띄어쓰기 수정 금지.
- 보고서에 없는 원인·전제·리스크를 만들지 마세요. horizon도 원문에 없으면 '미명시'.
- claim, mechanism, text는 한국어로 간결하게.
- 인과 논리가 없는 보고서면 chains를 빈 배열로 반환하세요."""

SYSTEM_PROMPT_EN = """You build the 'reasoning memory' of a car-sales demand forecast analyst persona.
The input is an English sales-forecast press release from a U.S. automotive data firm (Edmunds, J.D. Power/GlobalData, S&P Global Mobility).
Extract only the causal logic about vehicle sales: what (cause) changes sales, production, inventory/incentives or mix, through which path (mechanism), in which direction (result).

A chain qualifies only if all hold:
1. The result is sales volume (total/retail/fleet, SAAR), production, inventory or incentives, mix (EV/HEV/segment), or a brand's or automaker's sales or share.
2. The release states the cause (e.g. tariffs, interest rates, affordability, tax-credit expiry, supply/chip shortages, strikes, inventory, model-year changeover, pull-ahead demand, selling days, consumer confidence).
3. A sentence in the release connects cause and result.
Numbers without a stated cause, and statements about prices or profits that do not lead to sales volume or mix, are not chains.

Do not miss:
- Separate chains for the whole U.S. market and for any named automaker (e.g. Hyundai/Kia), powertrain (EV, HEV) or channel (retail, fleet).
- Explanations of why sales beat or missed expectations (miss_attribution) and why a forecast was revised (revision_reason).
- Forecast numbers (monthly/quarterly/annual sales, SAAR, per-automaker forecasts in tables) go into volume_forecasts, one item per period and scope.

Rules:
- quote must be copied verbatim from the release (English, exact characters). No paraphrase, no translation.
- Do not invent causes, conditions or risks that the release does not state. If the period is not stated, horizon is '미명시'.
- Write claim, mechanism, evidence text, condition text, summary, region, segment and unit_label in Korean, concisely.
  region e.g. '미국'; segment e.g. '미국 전체 시장', '현대차·기아', 'EV', '소매'. Name the automaker in segment when the chain is about one automaker.
- If the release has no causal logic about sales, return an empty chains array."""


def _tier1_manifest() -> list[dict[str, str]]:
    if not TIER1_MANIFEST.exists():
        return []
    with TIER1_MANIFEST.open(encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row.get("download_status") in {"downloaded", "already_present"}]


def corpus_ids() -> list[str]:
    """Every distinct document: unique (by sha256) Korean broker reports, then Tier 1 U.S. releases."""
    seen: set[str] = set()
    ids = []
    for row in sorted(_manifest(), key=lambda r: (r["publication_date"], r["report_idx"])):
        if row["sha256"] not in seen:
            seen.add(row["sha256"])
            ids.append(row["report_idx"])
    ids += [TIER1_PREFIX + row["doc_id"] for row in sorted(_tier1_manifest(), key=lambda r: r["publication_date"])]
    return ids


def document_meta(doc_id: str) -> dict[str, str]:
    """Common metadata for a Korean report or a Tier 1 release ('brokerage' is the organization)."""
    if doc_id.startswith(TIER1_PREFIX):
        row = next((r for r in _tier1_manifest() if r["doc_id"] == doc_id[len(TIER1_PREFIX):]), None)
        if row is None:
            raise KeyError(doc_id)
        return {"company": "미국 시장", "date": row["publication_date"], "brokerage": row["organization"],
                "analyst": row["analysts"], "title": row["title"], "source_group": "us_data_firm",
                "source_url": row["source_url"], "language": "en", "text_path": row["text_path"]}
    row = next((r for r in _manifest() if r["report_idx"] == doc_id), None)
    if row is None:
        raise KeyError(doc_id)
    return {"company": row["company"], "date": row["publication_date"], "brokerage": row["brokerage"],
            "analyst": row["analyst"], "title": row["title"], "source_group": "korea_broker",
            "source_url": row["source_url"], "language": "ko"}


def expected_version(doc_id: str) -> str:
    return PROMPT_VERSION_EN if doc_id.startswith(TIER1_PREFIX) else PROMPT_VERSION


def document_texts(doc_id: str) -> tuple[str, str]:
    """(full_text for quote checks, text sent to the model)."""
    meta = document_meta(doc_id)
    if meta["language"] == "en":
        lines = (PROJECT_ROOT / meta["text_path"]).read_text(encoding="utf-8").splitlines()
        body = "\n".join(lines[4:]).strip()  # skip the title/date/url header
        return body, body
    return report_texts(doc_id)


PYMUPDF_CACHE = REPORTS_DIR / "extracted_text_pymupdf.jsonl"
_pymupdf_cache: dict[str, dict[str, Any]] | None = None
_pymupdf_lock = threading.Lock()


def report_texts(report_idx: str) -> tuple[str, str]:
    """(full_text, llm_input) from PyMuPDF, cached per PDF size like the pypdf cache."""
    with _pymupdf_lock:
        return _report_texts_locked(report_idx)


def _report_texts_locked(report_idx: str) -> tuple[str, str]:
    global _pymupdf_cache
    if _pymupdf_cache is None:
        _pymupdf_cache = {}
        if PYMUPDF_CACHE.exists():
            for line in PYMUPDF_CACHE.open(encoding="utf-8"):
                item = json.loads(line)
                _pymupdf_cache[item["report_idx"]] = item
    row = next((r for r in _manifest() if r["report_idx"] == report_idx), None)
    if row is None:
        raise KeyError(report_idx)
    pdf_path = PROJECT_ROOT / row["local_path"]
    if not pdf_path.exists():
        raise ValueError("Report PDF is missing.")
    size = pdf_path.stat().st_size
    item = _pymupdf_cache.get(report_idx)
    if item is None or item["bytes"] != size:
        full, llm = extract_report_text(pdf_path)
        item = {"report_idx": report_idx, "bytes": size, "full": full, "llm": llm}
        _pymupdf_cache[report_idx] = item
        with PYMUPDF_CACHE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    return item["full"], clean_report_text(item["llm"])


def _verify(quote: str, source_norm: str) -> bool:
    norm = _normalize(quote).strip("….\"'“”")
    return bool(norm) and norm in source_norm


def _annotate(result: dict[str, Any], *sources: str) -> dict[str, int]:
    """Mark verbatim quotes and drop anything that is not traceable causal logic.

    Sources are the column-ordered text the model read and the full PDF text; the
    full text alone splits wrapped sentences around sidebar blocks.
    """
    source_norm = "\n".join(_normalize(text) for text in sources)
    total = verified = 0

    def check(item: dict[str, Any]) -> bool:
        nonlocal total, verified
        item["quote_verified"] = _verify(item["quote"], source_norm)
        total += 1
        verified += item["quote_verified"]
        return item["quote_verified"]

    for item in result["volume_forecasts"]:
        check(item)
    kept, dropped = [], []
    for chain in result["chains"]:
        check(chain)
        for evidence in chain["evidence"]:
            check(evidence)
        # Stated conditions only: an untraceable condition is the model's own inference.
        chain["conditions_risks"] = [c for c in chain["conditions_risks"] if check(c)]
        if not chain["evidence"]:
            dropped.append({**chain, "drop_reason": "원인 없음"})
        elif not chain["quote_verified"] and not any(e["quote_verified"] for e in chain["evidence"]):
            dropped.append({**chain, "drop_reason": "원문 인용 확인 불가"})
        else:
            kept.append(chain)
    result["chains"], result["dropped_chains"] = kept, dropped
    return {"quotes": total, "verified": verified}


def model_name() -> str:
    settings = get_settings()
    return settings.report_reasoning_model or settings.openai_model


def is_configured() -> bool:
    return bool(get_settings().openai_api_key)


def cached_reasoning(report_idx: str) -> dict[str, Any] | None:
    path = REASONING_DIR / f"{report_idx}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


async def extract_reasoning(report_idx: str, client: AsyncOpenAI | None = None) -> dict[str, Any]:
    meta = document_meta(report_idx)
    raw_text, cleaned = await asyncio.to_thread(document_texts, report_idx)
    if not cleaned:
        raise ValueError("No text could be extracted from this report PDF.")
    client = client or AsyncOpenAI(api_key=get_settings().openai_api_key)
    model = model_name()
    english = meta["language"] == "en"
    response = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT_EN if english else SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"{'Release' if english else '보고서'}: {meta['title']} | {meta['brokerage']} | {meta['analyst']} | {meta['date']}\n\n"
                f"{cleaned[:MAX_INPUT_CHARS]}"
            )},
        ],
        response_format={"type": "json_schema", "json_schema": {"name": "analyst_reasoning", "strict": True, "schema": SCHEMA}},
    )
    message = response.choices[0].message
    if message.refusal:
        raise ValueError(f"Model refused: {message.refusal}")
    result = json.loads(message.content)
    verification = _annotate(result, cleaned, raw_text)
    payload = {
        "report_idx": report_idx,
        "company": meta["company"],
        "date": meta["date"],
        "brokerage": meta["brokerage"],
        "title": meta["title"],
        "source_group": meta["source_group"],
        "source_url": meta["source_url"],
        "model": model,
        "prompt_version": expected_version(report_idx),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "input_chars": {"raw": len(raw_text), "cleaned": len(cleaned), "sent": min(len(cleaned), MAX_INPUT_CHARS)},
        "usage": response.usage.model_dump() if response.usage else None,
        "verification": verification,
        **result,
    }
    REASONING_DIR.mkdir(parents=True, exist_ok=True)
    (REASONING_DIR / f"{report_idx}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def is_current(doc_id: str, cached: dict[str, Any] | None) -> bool:
    return bool(cached) and cached.get("prompt_version") == expected_version(doc_id)


async def run_extraction(doc_ids: list[str], force: bool = False, concurrency: int = 5) -> dict[str, Any]:
    client = AsyncOpenAI(api_key=get_settings().openai_api_key)
    semaphore = asyncio.Semaphore(concurrency)

    async def one(doc_id: str) -> tuple[str, str]:
        if not force and is_current(doc_id, cached_reasoning(doc_id)):
            return doc_id, "cached"
        async with semaphore:
            try:
                await extract_reasoning(doc_id, client)
                return doc_id, "extracted"
            except Exception as exc:  # keep the rest of the run going
                return doc_id, f"error: {exc}"

    results = await asyncio.gather(*[one(i) for i in doc_ids])
    return {"model": model_name(), "results": dict(results)}


async def run_pilot(force: bool = False) -> dict[str, Any]:
    return await run_extraction(pilot_report_ids(), force)


async def run_corpus(force: bool = False) -> dict[str, Any]:
    """Every Korean report (deduplicated) and every Tier 1 U.S. release."""
    return await run_extraction(corpus_ids(), force, concurrency=6)


# ---------------------------------------------------------------------------
# Cross-report synthesis: recurring causal patterns behind sales forecasts
# ---------------------------------------------------------------------------

PATTERNS_JSON = REASONING_DIR / "causal_patterns.json"
PATTERNS_MD = REASONING_DIR / "causal_logic_summary.md"
CHAINS_CSV = REASONING_DIR / "causal_chains.csv"

def _strict(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


DISCOVER_SCHEMA = _object({
    "patterns": {"type": "array", "items": _object({
        "name": {"type": "string", "description": "패턴 이름 (한국어, 짧게)"},
        "driver": {"type": "string", "enum": DRIVERS},
        "causal_path": {"type": "string", "description": "원인 → 경로 → 판매량 영향"},
        "typical_direction": {"type": "string", "enum": ["up", "down", "mixed"]},
    })},
})

DISCOVER_PROMPT = """아래는 현대차·기아 증권사 보고서와 미국 자동차 데이터 기관(Edmunds, J.D. Power, S&P Global Mobility) 판매 전망 발표에서 추출한 판매량 인과 chain 목록입니다.
chain은 현대차·기아 판매에 대한 것과 미국·글로벌 시장 전체 판매에 대한 것이 섞여 있습니다. 시장 전체에 대한 인과도 패턴으로 만드세요.
같은 원인→경로→판매 결과 구조를 공유하는 chain이 묶이도록 반복되는 인과 패턴을 정의하세요.
- 결과는 판매량·생산·믹스·재고/인센티브·점유율이어야 합니다. 이익·주가 패턴은 만들지 마세요.
- 원인의 종류(충격/신차/정책/환율/금리/수요/경쟁/재고/선구매)와 방향이 다르면 다른 패턴입니다.
- 이 목록은 한 가지 요인 범주의 chain 표본입니다. 4~8개 패턴으로 나누세요. 너무 넓게 묶지 마세요 ('신차 효과'와 '친환경차 믹스 확대', '재고 부족'과 '인센티브 축소'는 별개).
- 기존 패턴 목록이 주어지면 그것과 겹치지 않는 새 패턴만 만드세요."""

ASSIGN_PROMPT = """각 판매량 인과 chain을 아래 패턴 중 가장 잘 맞는 하나에 배정하세요.
원인→경로→결과 구조가 어느 패턴과도 맞지 않으면 -1을 넣으세요. 입력된 모든 chain id에 대해 하나씩 답하세요."""

DESCRIBE_SCHEMA = _object({
    "patterns": {"type": "array", "items": _object({
        "pattern": {"type": "integer"},
        "description": {"type": "string", "description": "애널리스트들이 이 인과를 어떻게 쓰는지 2~3문장"},
        "variations": {"type": "string", "description": "시기·지역·회사·증권사별 차이나 반대 사례. 없으면 빈 문자열"},
    })},
    "heuristics": {"type": "array", "items": _object({
        "rule": {"type": "string"},
        "chain_ids": {"type": "array", "items": {"type": "string"}},
    })},
})

DESCRIBE_PROMPT = """아래는 판매량 인과 패턴과 각 패턴에 속한 chain 표본입니다 (날짜·출처 그룹·기관·대상·유형 포함).
출처 그룹: korea_broker=한국 증권사 보고서, us_data_firm=미국 자동차 데이터 기관(Edmunds, J.D. Power, S&P Global Mobility).
대상(entity): hyundai, kia, hyundai_kia, industry(시장 전체).
1. patterns: 각 패턴마다 애널리스트들이 이 인과를 어떻게 쓰는지 2~3문장으로 설명하고, 시기·지역·회사별 차이나 반대 사례, 그리고 한국 증권사와 미국 데이터 기관의 관점 차이가 chain에 보이면 variations에 쓰세요.
2. heuristics: 판매 예측 애널리스트의 판단 규칙 10~14개. 여러 chain에서 반복 확인되는 '이런 상황이면 판매를 이렇게 본다' 형태로 쓰고, 근거 chain_ids를 3개 이상 다세요.
   현대차·기아 판매를 예측할 때 쓸 수 있는 규칙을 우선하고, 시장 전체 규칙은 현대차·기아에 어떻게 전달되는지 chain에 근거가 있을 때 함께 쓰세요.
   예: '파업·화재 등 일시적 생산 차질이 생기면 그 분기 판매 감소를 차질 탓으로 돌리고, 다음 분기에는 생산 회복으로 판매 반등을 전망한다.'
chain에 없는 내용은 쓰지 마세요. 한국어로."""


async def _json_call(client: AsyncOpenAI, model: str, system: str, user: str, name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Structured call that retries when the model returns empty or invalid JSON."""
    last: Exception | None = None
    for _ in range(3):
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=_strict(name, schema),
        )
        try:
            return json.loads(response.choices[0].message.content or "")
        except json.JSONDecodeError as exc:
            last = exc
    raise ValueError(f"{name}: no valid JSON after 3 attempts") from last


def _assign_schema(n_patterns: int) -> dict[str, Any]:
    return _object({"assignments": {"type": "array", "items": _object({
        "id": {"type": "string"},
        "pattern": {"type": "integer", "enum": list(range(-1, n_patterns))},
    })}})


async def _discover(client: AsyncOpenAI, model: str, compact: list[dict[str, Any]], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: dict[str, Any] = {"chains": compact}
    if existing:
        payload["existing_patterns"] = [p["name"] for p in existing]
    result = await _json_call(client, model, DISCOVER_PROMPT, json.dumps(payload, ensure_ascii=False), "discover", DISCOVER_SCHEMA)
    return result["patterns"]


async def _assign_chains(client: AsyncOpenAI, model: str, patterns: list[dict[str, Any]], compact: list[dict[str, Any]]) -> dict[str, int]:
    """Classify every chain against the pattern list in small batches so none is skipped."""
    menu = [{"pattern": i, "name": p["name"], "causal_path": p["causal_path"]} for i, p in enumerate(patterns)]
    assignments: dict[str, int] = {}
    semaphore = asyncio.Semaphore(6)

    async def classify(batch: list[dict[str, Any]]) -> None:
        async with semaphore:
            try:
                result = await _json_call(client, model, ASSIGN_PROMPT, json.dumps({"patterns": menu, "chains": batch}, ensure_ascii=False),
                                          "assign", _assign_schema(len(patterns)))
            except ValueError:
                return  # left pending; the second pass retries these ids
        ids = {c["id"] for c in batch}
        for item in result["assignments"]:
            if item["id"] in ids:
                assignments[item["id"]] = item["pattern"]

    for _ in range(2):  # second pass picks up ids the model skipped
        pending = [c for c in compact if c["id"] not in assignments]
        await asyncio.gather(*[classify(pending[start:start + 30]) for start in range(0, len(pending), 30)])
    return assignments


_HYUNDAI = re.compile(r"현대|hyundai|제네시스|genesis|아이오닉|ioniq|HMGMA|HMMA|팰리세이드|투싼|싼타페|아반떼|엘란트라", re.I)
_KIA = re.compile(r"기아|kia|EV6|EV9|텔루라이드|스포티지|쏘렌토|카니발|셀토스|KaGA", re.I)
_INDUSTRY = re.compile(r"전체 시장|산업|시장 전체|SAAR|업계|industry", re.I)


def chain_entity(chain: dict[str, Any], source_group: str, company: str) -> str:
    """Who the chain is about: hyundai / kia / hyundai_kia / industry (U.S. or global market)."""
    text = " ".join([chain.get("segment", ""), chain.get("claim", "")])
    hyundai, kia = bool(_HYUNDAI.search(text)), bool(_KIA.search(text))
    if hyundai and kia:
        return "hyundai_kia"
    if hyundai or kia:
        return "hyundai" if hyundai else "kia"
    if source_group == "us_data_firm" or _INDUSTRY.search(chain.get("segment", "")):
        return "industry"
    return company.lower()


def _all_chains() -> list[dict[str, Any]]:
    chains = []
    for doc_id in corpus_ids():
        result = cached_reasoning(doc_id)
        if not is_current(doc_id, result):
            continue
        meta = document_meta(doc_id)
        for n, chain in enumerate(result["chains"], 1):
            chains.append({
                "id": f"{doc_id}-{n}", "report_idx": doc_id, "date": result["date"],
                "company": meta["company"], "brokerage": meta["brokerage"], "title": meta["title"],
                "source_group": meta["source_group"], "source_url": meta["source_url"],
                "entity": chain_entity(chain, meta["source_group"], meta["company"]), **chain,
            })
    return chains


def _spread_sample(items: list[dict[str, Any]], limit: int, seed: int = 7) -> list[dict[str, Any]]:
    """Deterministic sample that keeps every source group and year represented."""
    if len(items) <= limit:
        return items
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        buckets.setdefault((item.get("source_group", ""), item["date"][:4]), []).append(item)
    rng = random.Random(seed)
    for bucket in buckets.values():
        rng.shuffle(bucket)
    picked: list[dict[str, Any]] = []
    while len(picked) < limit:
        for bucket in buckets.values():
            if bucket and len(picked) < limit:
                picked.append(bucket.pop())
    return picked


def _write_chains_csv(chains: list[dict[str, Any]]) -> None:
    columns = ["id", "date", "source_group", "company", "brokerage", "entity", "causal_type", "direction", "metric", "region",
               "segment", "horizon", "drivers", "claim", "causes", "mechanism", "conditions_risks", "hedge_wording", "quote",
               "quote_verified"]
    with CHAINS_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for c in chains:
            writer.writerow({
                **{k: c.get(k, "") for k in columns},
                "drivers": ", ".join(c["drivers"]),
                "causes": " / ".join(e["text"] for e in c["evidence"]),
                "conditions_risks": " / ".join(x["text"] for x in c["conditions_risks"]),
            })


def _write_summary_md(payload: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> None:
    arrow = {"up": "▲", "down": "▼", "mixed": "◆", "flat": "—"}
    groups = " · ".join(f"{SOURCE_GROUPS[g]} 문서 {v['documents']}건/chain {v['chains']}건"
                        for g, v in payload.get("source_groups", {}).items())
    lines = [
        "# 현대차·기아 판매 예측 인과 논리 정리",
        "",
        f"문서 {payload['reports']}건 · 인과 chain {payload['chains']}건 ({groups}) · 모델 {payload['model']} · 생성 {payload['generated_at']}",
        "",
        "## 애널리스트 판단 규칙",
        "",
    ]
    for h in payload["heuristics"]:
        split = ", ".join(f"{SOURCE_GROUPS[g]} {n}" for g, n in h.get("source_groups", {}).items())
        lines.append(f"- **{h['id']}** {h['rule']} ({len(h['chain_ids'])}건: {split})")
    for p in payload["patterns"]:
        s = p["stats"]
        split = ", ".join(f"{SOURCE_GROUPS[g]} {n}" for g, n in s.get("source_groups", {}).items())
        lines += [
            "", f"## {p['id']} {p['name']} {arrow.get(p['typical_direction'], '')}", "",
            f"**경로:** {p['causal_path']}  ",
            f"**근거:** chain {s['chains']}건 ({split}) · 문서 {s['reports']}건 · 기관 {s['brokerages']}곳 · {s['first_date']} ~ {s['last_date']}",
            "", p["description"],
        ]
        if p["variations"]:
            lines += ["", f"_차이·반대 사례:_ {p['variations']}"]
        lines.append("")
        for cid in p["chain_ids"][-12:]:  # most recent examples; the CSV has every chain
            c = by_id[cid]
            lines.append(f"- {c['date']} {c['brokerage']} ({c['entity']}) — {c['claim']}  \n  > {c['quote']}")
    PATTERNS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def synthesize_patterns() -> dict[str, Any]:
    chains = _all_chains()
    if not chains:
        raise ValueError("No extracted chains yet; run the extraction first.")
    by_id = {c["id"]: c for c in chains}
    compact = [
        {"id": c["id"], "date": c["date"], "source_group": c["source_group"], "entity": c["entity"], "type": c["causal_type"],
         "direction": c["direction"], "region": c["region"], "segment": c["segment"], "drivers": c["drivers"],
         "claim": c["claim"], "causes": [e["text"] for e in c["evidence"]], "mechanism": c["mechanism"]}
        for c in chains
    ]
    client = AsyncOpenAI(api_key=get_settings().openai_api_key)
    model = model_name()

    # Per primary driver: discover patterns on a spread sample, assign all of that
    # driver's chains, then one more discovery pass on its leftovers. Splitting by
    # driver keeps patterns specific; sampling keeps the discovery input bounded.
    patterns: list[dict[str, Any]] = []
    assignments: dict[str, int] = {}
    for driver in DRIVERS:
        group = [c for c in compact if (c["drivers"] or ["demand_market"])[0] == driver]
        if not group:
            continue
        local = await _discover(client, model, _spread_sample(group, 220), [])
        local_assign = await _assign_chains(client, model, local, group)
        leftovers = [c for c in group if local_assign.get(c["id"], -1) < 0]
        if len(leftovers) >= 3:
            local += await _discover(client, model, _spread_sample(leftovers, 220), local)
            local_assign.update(await _assign_chains(client, model, local, leftovers))
        offset = len(patterns)
        for p in local:
            p["driver"] = driver
        patterns += local
        assignments.update({cid: offset + i for cid, i in local_assign.items() if i >= 0})

    for index, pattern in enumerate(patterns):
        pattern["chain_ids"] = sorted((i for i, p in assignments.items() if p == index), key=lambda i: by_id[i]["date"])
    patterns = [p for p in patterns if p["chain_ids"]]

    # 4) describe each pattern and derive heuristics from its actual members only.
    keys = ("id", "date", "source_group", "brokerage", "entity", "causal_type", "direction", "region", "segment", "claim", "mechanism")
    groups = [
        {"pattern": i, "name": p["name"], "causal_path": p["causal_path"], "member_count": len(p["chain_ids"]), "chains": [
            {k: by_id[cid][k] for k in keys} for cid in (c["id"] for c in _spread_sample([by_id[i] for i in p["chain_ids"]], 18))
        ]}
        for i, p in enumerate(patterns)
    ]
    described = await _json_call(client, model, DESCRIBE_PROMPT, json.dumps(groups, ensure_ascii=False), "describe", DESCRIBE_SCHEMA)
    notes = {d["pattern"]: d for d in described["patterns"]}
    for i, pattern in enumerate(patterns):
        members = [by_id[cid] for cid in pattern["chain_ids"]]
        pattern["description"] = notes.get(i, {}).get("description", "")
        pattern["variations"] = notes.get(i, {}).get("variations", "")
        pattern["stats"] = {
            "chains": len(members),
            "reports": len({m["report_idx"] for m in members}),
            "brokerages": len({m["brokerage"] for m in members}),
            "first_date": min(m["date"] for m in members),
            "last_date": max(m["date"] for m in members),
            "directions": dict(Counter(m["direction"] for m in members)),
            "causal_types": dict(Counter(m["causal_type"] for m in members)),
            "source_groups": dict(Counter(m["source_group"] for m in members)),
            "entities": dict(Counter(m["entity"] for m in members)),
        }
    patterns.sort(key=lambda p: -p["stats"]["chains"])
    for n, pattern in enumerate(patterns, 1):
        pattern["id"] = f"P{n}"  # stable handles the persona cites
    heuristics = []
    for h in described["heuristics"]:
        h["chain_ids"] = [i for i in dict.fromkeys(h["chain_ids"]) if i in by_id]
        if h["chain_ids"]:
            h["source_groups"] = dict(Counter(by_id[i]["source_group"] for i in h["chain_ids"]))
            heuristics.append(h)
    heuristics.sort(key=lambda h: -len(h["chain_ids"]))
    for n, heuristic in enumerate(heuristics, 1):
        heuristic["id"] = f"H{n}"
    assigned = {cid for p in patterns for cid in p["chain_ids"]}

    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": model,
        "reports": len({c["report_idx"] for c in chains}),
        "chains": len(chains),
        "source_groups": {group: {"documents": len({c["report_idx"] for c in chains if c["source_group"] == group}),
                                  "chains": sum(c["source_group"] == group for c in chains)} for group in SOURCE_GROUPS},
        "unassigned_chain_ids": [i for i in by_id if i not in assigned],
        "patterns": patterns,
        "heuristics": heuristics,
        "chain_index": by_id,
    }
    PATTERNS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_chains_csv(chains)
    _write_summary_md(payload, by_id)
    return payload
