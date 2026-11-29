"""
backend/app/api/routes.py — FastAPI route definitions.

Extends the original Demand_Forecast_v2 routes with:
  POST /api/persona/ask       — stream the Hyundai/Kia forecast persona's answer
  GET  /api/forecast/{target} — retrieve 3-component forecast results
"""

import asyncio
import json
import csv
import re
from pathlib import Path
from datetime import date

import pandas as pd
import numpy as np
from fastapi import APIRouter, HTTPException, Body
from fastapi.responses import FileResponse, StreamingResponse
from fastapi import Query

from app.models.schemas import (
    PersonaQuestion,
    ReportResearchRequest,
)
from app.agents import dlinear, knowledge, onto_engine, ontology, synthesis, ontology_catalog, persona_agent, persona_backtest, report_reasoning
from app.agents.report_reasoning import clean_report_text
from app.agents.report_research import (
    AGENT_SPECS, EvidenceSubagent, MANIFEST_PATH, REPORTS_DIR, RESULTS_DIR,
    _load_cached_text, _subtract_months, load_report_documents, run_report_research,
)

router = APIRouter(prefix="/api")

# routes.py lives at backend/app/api/routes.py
# Project root is three levels up: Demand_Forecast_v5/
_PROJECT_ROOT = Path(__file__).parents[3]

OUTPUT_DIR  = _PROJECT_ROOT / "output"


def _ensure_ioniq5_forecast(target: str) -> None:
    """Create a CPU-only DLinear baseline for the observed Hyundai US series."""
    if target != "Hyundai_Ioniq5":
        return
    source = _PROJECT_ROOT / "data" / "sales" / "hyundai_us_model_monthly.csv"
    frame = pd.read_csv(source)
    dates = pd.to_datetime(frame["year_month"], format="%Y-%m")
    values = pd.to_numeric(frame[target], errors="coerce")
    valid = values.notna() & values.ne(0)
    series = pd.Series(values[valid].to_numpy(dtype=float), index=dates[valid]).asfreq("MS")
    series = series.dropna()
    if len(series) < 30:
        raise HTTPException(status_code=422, detail="아이오닉 5 판매 이력이 예측에 충분하지 않습니다.")
    run_dir = OUTPUT_DIR / date.today().strftime("%Y%m%d")
    run_dir.mkdir(parents=True, exist_ok=True)
    destination = run_dir / f"Dlinear_{target}.csv"

    # DLinear: centered moving-average decomposition followed by two linear
    # projections (trend and seasonal residual), fitted with ridge least squares.
    lookback, horizon, window = 24, 12, 25
    vals = series.to_numpy(dtype=float)
    mean, scale = vals.mean(), vals.std() or 1.0
    normalized = (vals - mean) / scale
    pad = window // 2
    smooth = np.convolve(np.pad(normalized, (pad, pad), mode="edge"), np.ones(window) / window, mode="valid")
    trend, seasonal = smooth, normalized - smooth
    train_x, train_y = [], []
    for end in range(lookback, len(vals) - horizon + 1):
        train_x.append((trend[end-lookback:end], seasonal[end-lookback:end]))
        train_y.append(normalized[end:end+horizon])
    if not train_x:
        raise HTTPException(status_code=422, detail="아이오닉 5 판매 이력이 예측에 충분하지 않습니다.")
    x_t = np.asarray([x[0] for x in train_x]); x_s = np.asarray([x[1] for x in train_x]); y = np.asarray(train_y)
    # Strong ridge stabilization is important here: 58 observations provide
    # few rolling windows for two separate 24-to-12 linear projections.
    eye = np.eye(lookback)
    w_t = np.linalg.solve(x_t.T @ x_t + 100.0 * eye, x_t.T @ y)
    w_s = np.linalg.solve(x_s.T @ x_s + 100.0 * eye, x_s.T @ y)
    next_t, next_s = trend[-lookback:], seasonal[-lookback:]
    prediction = np.maximum(0, (next_t @ w_t + next_s @ w_s) * scale + mean)
    residual = y - (x_t @ w_t + x_s @ w_s)
    low, high = np.quantile(residual * scale, [0.1, 0.9], axis=0)
    low, high = np.maximum(0, prediction + low), np.maximum(0, prediction + high)
    future = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    pd.DataFrame({"date": future, "forecast": prediction, "lower": low, "upper": high}).to_csv(destination, index=False, float_format="%.2f")


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/report-agents/status")
async def report_agents_status():
    """Return the downloaded report coverage available to the local agents."""
    manifest = _PROJECT_ROOT / "data/evidence/investment_reports/hankyung/manifest.csv"
    if not manifest.exists():
        return {"available": False, "reports": 0, "companies": {}}
    counts: dict[str, int] = {}
    with manifest.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("download_status") in {"downloaded", "already_present"}:
                company = row.get("company", "Unknown")
                counts[company] = counts.get(company, 0) + 1
    return {
        "available": bool(counts),
        "reports": sum(counts.values()),
        "companies": counts,
        "subagents": 5,
        "source": "Hankyung Consensus",
    }


@router.post("/report-agents/run")
async def run_report_agents(req: ReportResearchRequest):
    """Run five parallel domain agents on downloaded reports and persist the result."""
    allowed = {"Hyundai", "Kia"}
    companies = list(dict.fromkeys(req.companies))
    if not companies or not set(companies).issubset(allowed):
        raise HTTPException(status_code=400, detail="companies must contain Hyundai and/or Kia")
    if req.lookback_months < 1 or req.lookback_months > 60:
        raise HTTPException(status_code=400, detail="lookback_months must be between 1 and 60")
    try:
        as_of = date.fromisoformat(req.as_of) if req.as_of else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="as_of must use YYYY-MM-DD") from exc
    try:
        return await run_report_research(companies, req.lookback_months, as_of)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/report-agents/latest")
async def latest_report_agent_result():
    result_path = RESULTS_DIR / "latest.json"
    if not result_path.exists():
        raise HTTPException(status_code=404, detail="No report-agent run is available yet.")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    # Older cached runs predate the Korean UI. Localize generated summaries while
    # keeping report titles and cited excerpts intact for source verification.
    result["assessment"] = "보고서에서 판매에 영향을 줄 수 있는 다섯 가지 요인의 단서를 정리했습니다. 아래의 출처별 인용과 이전 기간 비교를 검토하세요. 현재 단계에서는 판매 방향을 단정하지 않습니다."
    result["tone_screen_note"] = "긍정·주의 표현 집계는 키워드로 문장을 찾는 용도입니다. 부정 표현이 포함되거나 차량 판매가 아닌 실적·주가를 가리킬 수 있으므로 판매 전망으로 해석하면 안 됩니다. 각 에이전트는 출처가 표시된 문장을 제시합니다."
    localized = {
        "demand_market": ("시장 수요", "소비자 수요, 지역별 판매, 시장점유율, 재고 및 주문 상황"),
        "cost_macro": ("비용 및 거시경제", "유가, 환율, 관세, 금리, 원자재 및 차량 구매 여건"),
        "ev_policy": ("전기차·하이브리드·정책", "전기차·하이브리드 수요, 보조금, 세액공제, 규제 및 충전 인프라"),
        "production_supply": ("생산 및 공급", "공장 생산량, 생산능력, 부품 수급, 물류 및 생산 차질"),
        "product_mix": ("제품 및 차종 구성", "신차 출시, 상품 변경 주기, 가격 결정력 및 차종 구성"),
    }
    for agent in result.get("subagents", []):
        if agent.get("id") in localized:
            agent["name"], agent["description"] = localized[agent["id"]]
        recent = agent.get("matching_reports_recent", 0)
        previous = agent.get("matching_reports_previous", 0)
        agent["reading"] = (
            f"최근 비교 기간에 {recent}건, 직전 비교 기간에 {previous}건의 관련 보고서가 있습니다. "
            "이 수치는 주제별 보고서 범위를 나타내며, 판매에 유리하거나 불리한 영향을 뜻하지 않습니다."
            if recent else "최근 비교 기간에 일치하는 근거 문장을 찾지 못했습니다."
        )
    return result


def _report_manifest_rows() -> list[dict]:
    if not MANIFEST_PATH.exists():
        raise HTTPException(status_code=404, detail="Report manifest not found.")
    with MANIFEST_PATH.open(encoding="utf-8-sig", newline="") as handle:
        return [
            row for row in csv.DictReader(handle)
            if row.get("download_status") in {"downloaded", "already_present"}
        ]


@router.get("/report-library")
async def report_library(q: str = Query("", max_length=100)):
    """List downloaded reports, newest first; q filters on the full extracted text."""
    rows = _report_manifest_rows()
    cached = await asyncio.to_thread(_load_cached_text)
    needle = q.strip().lower()
    items = []
    for row in rows:
        text = cached.get(row["report_idx"], {}).get("text", "")
        snippet = ""
        hits = 0
        if needle:
            lowered = text.lower()
            hits = lowered.count(needle)
            if not hits and needle not in row.get("title", "").lower():
                continue
            position = lowered.find(needle)
            if position >= 0:
                snippet = re.sub(r"\s+", " ", text[max(0, position - 60): position + len(needle) + 100]).strip()
        items.append({
            "report_idx": row["report_idx"], "company": row["company"], "ticker": row["ticker"],
            "date": row["publication_date"], "title": row["title"], "analyst": row.get("analyst", ""),
            "brokerage": row.get("brokerage", ""), "text_chars": len(text), "hits": hits, "snippet": snippet,
        })
    items.sort(key=lambda item: (item["date"], item["report_idx"]), reverse=True)
    return {"total": len(rows), "reports": items}


@router.get("/report-library/{report_idx}")
async def report_library_item(report_idx: str):
    """Return one report's metadata and extracted text."""
    row = next((r for r in _report_manifest_rows() if r["report_idx"] == report_idx), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    cached = await asyncio.to_thread(_load_cached_text)
    text = cached.get(report_idx, {}).get("text")
    if text is None:
        documents = await asyncio.to_thread(load_report_documents, [row["company"]])
        text = next((d["text"] for d in documents if d["report_idx"] == report_idx), "")
    item = {
        "report_idx": report_idx, "company": row["company"], "ticker": row["ticker"],
        "date": row["publication_date"], "title": row["title"], "analyst": row.get("analyst", ""),
        "brokerage": row.get("brokerage", ""), "source_url": row["source_url"], "text": text,
        "cleaned_text": clean_report_text(text),
    }
    # Prefer the PyMuPDF text the reasoning model reads, so quote highlights line up.
    try:
        full, cleaned = await asyncio.to_thread(report_reasoning.report_texts, report_idx)
        item.update(text=full, cleaned_text=cleaned)
    except (KeyError, ValueError):
        pass
    return item


@router.get("/report-reasoning/pilot")
async def report_reasoning_pilot():
    """Pilot reports for reasoning-chain extraction and whether each has a cached result."""
    ids = await asyncio.to_thread(report_reasoning.pilot_report_ids)
    rows = {r["report_idx"]: r for r in _report_manifest_rows()}
    return {
        "configured": report_reasoning.is_configured(),
        "model": report_reasoning.model_name(),
        "reports": [
            {
                "report_idx": i, "date": rows[i]["publication_date"], "company": rows[i]["company"],
                "brokerage": rows[i]["brokerage"], "title": rows[i]["title"],
                "extracted": (cached := report_reasoning.cached_reasoning(i)) is not None
                and cached.get("prompt_version") == report_reasoning.PROMPT_VERSION,
            }
            for i in ids if i in rows
        ],
    }


@router.post("/report-reasoning/pilot/run")
async def run_report_reasoning_pilot(force: bool = False):
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    return await report_reasoning.run_pilot(force)


@router.get("/report-reasoning/corpus")
async def report_reasoning_corpus():
    """Extraction status of every document (Korean broker reports and Tier 1 U.S. releases)."""
    def status() -> dict:
        counts: dict[str, dict[str, int]] = {}
        for doc_id in report_reasoning.corpus_ids():
            group = "us_data_firm" if doc_id.startswith(report_reasoning.TIER1_PREFIX) else "korea_broker"
            done = report_reasoning.is_current(doc_id, report_reasoning.cached_reasoning(doc_id))
            bucket = counts.setdefault(group, {"documents": 0, "extracted": 0})
            bucket["documents"] += 1
            bucket["extracted"] += done
        return counts
    return {"model": report_reasoning.model_name(), "source_groups": await asyncio.to_thread(status)}


@router.post("/report-reasoning/corpus/run")
async def run_report_reasoning_corpus(force: bool = False):
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    return await report_reasoning.run_corpus(force)


@router.post("/persona/ask")
async def ask_persona(req: PersonaQuestion):
    """Answer a Hyundai/Kia sales question as the forecast persona. Returns an SSE stream."""
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    if not report_reasoning.PATTERNS_JSON.exists():
        raise HTTPException(status_code=422, detail="Run the causal pattern synthesis first.")
    return StreamingResponse(
        persona_agent.ask_stream(req.question),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/persona-backtest")
async def get_persona_backtest():
    result = persona_backtest.cached_results()
    if result is None:
        raise HTTPException(status_code=404, detail="No backtest results yet.")
    return result


@router.post("/persona-backtest/run")
async def run_persona_backtest(force: bool = False):
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    if not report_reasoning.PATTERNS_JSON.exists():
        raise HTTPException(status_code=422, detail="Run the causal pattern synthesis first.")
    return await persona_backtest.run_backtest(force)


@router.get("/report-reasoning/patterns")
async def get_causal_patterns():
    if not report_reasoning.PATTERNS_JSON.exists():
        raise HTTPException(status_code=404, detail="No causal pattern summary yet.")
    return json.loads(report_reasoning.PATTERNS_JSON.read_text(encoding="utf-8"))


@router.post("/report-reasoning/patterns/run")
async def run_causal_patterns():
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    try:
        return await report_reasoning.synthesize_patterns()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/ontology")
async def get_ontology():
    """Mechanisms, links, triggers and model attributes, with each pattern's name for display."""
    graph = await asyncio.to_thread(ontology.load_ontology)
    if report_reasoning.PATTERNS_JSON.exists():
        source = json.loads(report_reasoning.PATTERNS_JSON.read_text(encoding="utf-8"))
        graph["pattern_names"] = {p["id"]: {"name": p["name"], "chains": p["stats"]["chains"], "causal_path": p["causal_path"]}
                                  for p in source["patterns"]}
        graph["heuristic_rules"] = {h["id"]: h["rule"] for h in source["heuristics"]}
    return graph


def _knowledge_view(k: dict) -> dict:
    """Stage 2 knowledge without the per-month detail: the briefing and a qualitative summary per target."""
    targets = {tid: {"label": t["label"], "market": t["market"], "role": t["role"], "data_last_month": t["data_last_month"],
                     "outlook": {n: v["direction"] for n, v in t["outlook"].items()},
                     "outlook_score": {n: v.get("score") for n, v in t["outlook"].items()},
                     "top_paths": sorted(({"name": s_["name"], "edge": s_["edge"], "scope": s_.get("scope"),
                                          "avg3": round(sum(s_["measured"]["by_month"].get(m, 0) for m in t["forecast_months"][:3]) / 3, 1)}
                                         for s_ in t["signals"] if s_["measured"]["available"]), key=lambda x: -abs(x["avg3"]))[:4],
                     "signals": [{"rule": s_["rule"], "name": s_["name"], "direction": s_["direction"], "strength": s_["strength"],
                                  "months": [s_["months"][0], s_["months"][-1]], "measured": bool(s_["measured"]["available"]),
                                  "analyst": len(s_.get("analyst", []))} for s_ in t["signals"]],
                     "turning_points": len(t["turning_points"])} for tid, t in k["targets"].items()}
    return {k_: k.get(k_) for k_ in ("stage", "snapshot", "engine", "built_at", "cutoff", "inputs", "uses", "previous", "briefing")} | {"targets": targets}


@router.get("/stage1")
async def get_stage1():
    """Stage 1: the per-model DLinear models (training record, backtest) and their current forecasts."""
    r = await asyncio.to_thread(dlinear.current)
    return {k: r.get(k) for k in ("status", "data_version", "model_version", "trained_at", "torch", "settings", "note")} | {
        "targets": {t: ({k: x.get(k) for k in ("status", "reason", "label", "market", "window", "last_month", "training", "backtest",
                                                "channel_sources", "notes")} | {"next3": x.get("forecast", [])[:3]})
                    for t, x in r["targets"].items()}}


@router.get("/dlinear/diagnostics")
async def get_dlinear_diagnostics():
    """DLinear training results of every target (SK On cars and competitors) for review: training, fit, backtest."""
    return await asyncio.to_thread(dlinear.diagnostics)


@router.get("/synthesis")
async def get_synthesis():
    """Stage 3 summary per target: DLinear vs final, reliability weight, ontology signals, direction check."""
    S = await asyncio.to_thread(synthesis.current)
    rows = {}
    for tid, t in S["targets"].items():
        nxt = t["path"][:3]
        rows[tid] = {"label": t["label"], "market": t["market"], "role": t["role"], "data_last_month": t["data_last_month"],
                     "dlinear_next3": [p["dlinear"] for p in nxt], "final_next3": [p["final"] for p in nxt],
                     "weight": t["reliability"]["weight"], "dlinear_ok": t["dlinear"]["ok"], "direction": t["direction"],
                     "signals": [{"rule": s_["rule"], "effect_pct": s_["effect_pct"], "basis_used": s_["basis_used"]} for s_ in t["signals"]],
                     "record_3m": t["reliability"]["record"]["3"]}
    return {k: S[k] for k in ("id", "built_at", "cutoff", "stage1", "stage2", "llm")} | {"targets": rows}


@router.get("/synthesis/{target}")
async def get_synthesis_target(target: str):
    """Stage 3 for one target: history, DLinear fit and forecast, final path, signals, annotations (for the chart)."""
    S = await asyncio.to_thread(synthesis.current)
    if target not in S["targets"]:
        raise HTTPException(status_code=404, detail=f"대상 없음: {target}")
    return {k: S[k] for k in ("id", "built_at", "cutoff", "stage1", "stage2", "llm")} | {"target": S["targets"][target]}


@router.post("/synthesis/build")
async def build_synthesis():
    S = await asyncio.to_thread(synthesis.build)
    return {k: S[k] for k in ("id", "built_at", "cutoff", "stage1", "stage2", "llm")}


@router.get("/knowledge")
async def get_knowledge():
    """The secondary knowledge for the current data (built now if the data or ontology changed) and its briefing."""
    return _knowledge_view(await asyncio.to_thread(knowledge.current))


@router.get("/knowledge/history")
async def get_knowledge_history():
    return await asyncio.to_thread(knowledge.history)


@router.get("/knowledge/{snapshot}")
async def get_knowledge_snapshot(snapshot: str):
    if not snapshot.isalnum():
        raise HTTPException(status_code=400, detail="Invalid snapshot id")
    found = await asyncio.to_thread(knowledge.load, snapshot)
    if not found:
        raise HTTPException(status_code=404, detail=f"2차 지식 {snapshot} 없음")
    return _knowledge_view(found)


@router.post("/knowledge/build")
async def build_knowledge():
    """Rebuild the secondary knowledge for the current data (normally automatic when the data changes)."""
    return _knowledge_view(await asyncio.to_thread(knowledge.build))


@router.post("/onto/ask/stream")
async def onto_ask_stream(body: dict = Body(...)):
    """The ontology answer as a stream of events (NDJSON): map, each path as it is passed, DLinear, decisions, synthesis."""
    from fastapi.responses import StreamingResponse
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question이 필요합니다.")
    return StreamingResponse(onto_engine.ask_stream(question), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/onto/ask")
async def onto_ask(body: dict = Body(...)):
    """Answer with the ontology engine: a deterministic trace, narrated (mode=llm, validated) or templated (mode=template)."""
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question이 필요합니다.")
    mode = body.get("mode", "llm")
    if mode not in ("llm", "template"):
        raise HTTPException(status_code=400, detail="mode는 llm 또는 template")
    return await onto_engine.ask(question, mode)


@router.get("/ontology/catalog")
async def get_ontology_catalog():
    """The whole ontology by layer (semantic, kinetic, dynamic), the editable tables and their problems."""
    return await asyncio.to_thread(ontology_catalog.catalog)


@router.put("/ontology/tables/{name}")
async def put_ontology_table(name: str, body: dict = Body(...)):
    """Replace an editable table (targets, models, battery_supply, triggers). Refused with 422 if it breaks a reference."""
    if name not in ontology_catalog.TABLES:
        raise HTTPException(status_code=404, detail=f"편집할 수 없는 표: {name}")
    columns, rows = body.get("columns"), body.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list) or not columns:
        raise HTTPException(status_code=400, detail="body에 columns(list)와 rows(list)가 필요합니다.")
    issues = await asyncio.to_thread(ontology_catalog.save_table, name, [str(c) for c in columns], rows)
    if any(i["level"] == "error" for i in issues):
        raise HTTPException(status_code=422, detail={"message": "저장하지 않았습니다. 오류를 고치세요.", "issues": issues})
    return {"saved": name, "issues": issues}


@router.post("/ontology/run")
async def run_ontology():
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    if not report_reasoning.PATTERNS_JSON.exists():
        raise HTTPException(status_code=404, detail="패턴 요약이 없습니다. 먼저 패턴을 정리하세요.")
    try:
        return await ontology.build_ontology()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/report-reasoning/{report_idx}")
async def get_report_reasoning(report_idx: str):
    result = report_reasoning.cached_reasoning(report_idx)
    if result is None:
        raise HTTPException(status_code=404, detail="No reasoning extracted for this report yet.")
    return result


@router.post("/report-reasoning/{report_idx}/extract")
async def extract_report_reasoning(report_idx: str):
    if not report_reasoning.is_configured():
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY가 설정되지 않았습니다.")
    try:
        return await report_reasoning.extract_reasoning(report_idx)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Report not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/report-library/{report_idx}/pdf")
async def report_library_pdf(report_idx: str):
    row = next((r for r in _report_manifest_rows() if r["report_idx"] == report_idx), None)
    pdf_path = (_PROJECT_ROOT / row["local_path"]).resolve() if row else None
    if pdf_path is None or not pdf_path.is_relative_to(REPORTS_DIR.resolve()) or not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Report PDF not found.")
    return FileResponse(pdf_path, media_type="application/pdf", content_disposition_type="inline")


@router.post("/turning-point-research/{target}")
async def turning_point_research(target: str, points: list[dict] = Body(...)):
    """Run the same five evidence agents around each historical sales turn."""
    if target != "Hyundai_Ioniq5":
        raise HTTPException(status_code=404, detail="현재 아이오닉 5 변곡점 조사만 지원합니다.")
    if len(points) > 20:
        raise HTTPException(status_code=400, detail="한 번에 조사할 수 있는 변곡점은 최대 20개입니다.")
    try:
        documents = await asyncio.to_thread(load_report_documents, ["Hyundai"])
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="현대차 애널리스트 보고서 자료가 없습니다.") from exc
    if not documents:
        raise HTTPException(status_code=404, detail="현대차 애널리스트 보고서 자료가 없습니다.")

    agents = [EvidenceSubagent(spec) for spec in AGENT_SPECS]
    results = []
    for point in points:
        try:
            turn_date = date.fromisoformat(f"{point['date']}-01")
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="변곡점 날짜는 YYYY-MM 형식이어야 합니다.") from exc
        # Compare the six months spanning the turn (three before/after) with
        # the preceding six months. Report counts are evidence coverage, not causality.
        recent_start = _subtract_months(turn_date, 3)
        previous_start = _subtract_months(turn_date, 9)
        end_date = date(turn_date.year + (turn_date.month + 2) // 12, (turn_date.month + 2) % 12 + 1, 1)
        findings = await asyncio.gather(*[
            agent.analyze(documents, recent_start, previous_start, end_date)
            for agent in agents
        ])
        results.append({
            "date": point["date"],
            "kind": point.get("kind"),
            "window": {"before": previous_start.isoformat(), "recent_start": recent_start.isoformat(), "end": end_date.isoformat()},
            "agents": findings,
        })
    return {
        "target": target,
        "source": "한경 컨센서스 현대차 애널리스트 보고서",
        "method_note": "5개 분야별 에이전트가 변곡점 전후 보고서에서 관련 키워드 문장을 선별했습니다. 보고서 수와 표현 분류는 탐색용 단서이며, 판매 변곡점의 원인으로 확정한 결과가 아닙니다.",
        "turning_points": results,
    }


# ---------------------------------------------------------------------------
# New: Get 3-component forecast results
# ---------------------------------------------------------------------------

@router.get("/forecast/{target}")
async def get_forecast(target: str, date: str = None):
    """The stage 1 DLinear forecast of a car (the same model the ontology agent and the persona start from), with its
    actual sales, for the chart on the general Q&A page. EU targets are in German KBA registrations (the proxy)."""
    from app.agents import stage1_data as D
    s1 = await asyncio.to_thread(dlinear.current)
    d = s1["targets"].get(target)
    if not d or d.get("status") != "ok":
        raise HTTPException(status_code=404, detail=f"{target}: 1단계 DLinear 결과 없음 ({(d or {}).get('reason', '모델 없음')})")
    inputs = await asyncio.to_thread(D.assemble)
    src = inputs.get(target, {})
    records = [{"date": m, target: float(v[0]) if v[0] else None, "forecast": None, "lower": None, "upper": None, f"{target}_pred": None}
               for m, v in zip(src.get("months", []), src.get("values", []))]
    for m, f, lo, hi in zip(d["months"], d["forecast"], d["lower"], d["upper"]):
        records.append({"date": m, target: None, "forecast": f, "lower": lo, "upper": hi, f"{target}_pred": f})
    return {"target": target, "output_date": s1.get("model_version"), "model": "stage1 DLinear", "rows": len(records),
            "columns": ["date", target, "forecast", "lower", "upper", f"{target}_pred"], "data": records}


# ---------------------------------------------------------------------------
# New: Get component iteration data (seasonal_Dlinear_0.csv, trend_Dlinear_0.csv)
# ---------------------------------------------------------------------------

@router.get("/forecast/{target}/components")
async def get_forecast_components(target: str, date: str = None):
    """
    Return per-component iteration-0 CSV data for a car model.

    Returns seasonal, trend, and (if available) residual component data
    from the first iteration CSV in the corresponding subdirectory.

    Path parameter:
        target : "Toyota_Camry"
    Query parameter:
        date   : output date string (optional; uses latest if omitted)
    """
    if target in (await asyncio.to_thread(dlinear.current))["targets"]:  # stage 1 targets: the old output/ files are another model
        raise HTTPException(status_code=404, detail=f"{target}: 1단계 DLinear에는 이 파일이 없음")
    if date:
        output_dir = OUTPUT_DIR / date
        if not output_dir.exists():
            raise HTTPException(status_code=404, detail=f"Output date {date} not found")
    else:
        dirs = sorted(
            [d for d in OUTPUT_DIR.iterdir() if d.is_dir()],
            reverse=True,
        ) if OUTPUT_DIR.exists() else []
        output_dir = None
        for d in dirs:
            if (d / f"Dlinear_{target}.csv").exists():
                output_dir = d
                break
        if output_dir is None:
            raise HTTPException(
                status_code=404,
                detail=f"Forecast not found for {target}. Run --step train first.",
            )

    result: dict = {"target": target, "output_date": output_dir.name}

    for comp in ("seasonal", "trend", "residual"):
        comp_dir  = output_dir / f"{target}_{comp}_Dlinear"
        comp_file = comp_dir / f"{comp}_Dlinear.csv"
        if comp_file.exists():
            df = pd.read_csv(comp_file)
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m")
            df = df.replace([float("inf"), float("-inf")], None).where(df.notna(), other=None)
            result[comp] = json.loads(df.to_json(orient="records"))

    return result


# ---------------------------------------------------------------------------
# New: Get agency + factor context for a target
# ---------------------------------------------------------------------------

@router.get("/context/{target}")
async def get_context(target: str):
    """
    Return raw agency forecasts (IHS/LMCA) and macro factors for a target.

    Path parameter:
        target : "Hyundai_IONIQ5_United States"
    """
    result: dict = {"target": target, "agency": [], "factors": []}

    # ── Agency data: car models (IHS / LMCA) ─────────────────────────────────
    for fname in ("agency_wide.csv", "agency_trend.csv"):
        agency_path = _PROJECT_ROOT / "data" / "processed" / fname
        if agency_path.exists():
            agency_df = pd.read_csv(agency_path, index_col=0, parse_dates=True)
            agency_df.index = pd.to_datetime(agency_df.index).strftime("%Y-%m")
            agency_df = agency_df.replace([float("inf"), float("-inf")], None)

            ihs_col  = f"{target}_IHS"
            lmca_col = f"{target}_LMCA"
            cols = [c for c in [ihs_col, lmca_col] if c in agency_df.columns]
            if cols:
                sub = agency_df[cols].copy()
                sub.columns = [c.split("_")[-1] for c in cols]  # → IHS, LMCA
                sub = sub.where(sub.notna(), other=None)
                result["agency"] = json.loads(
                    sub.reset_index().rename(columns={"index": "date"}).to_json(orient="records")
                )
            break

    # ── Agency data: battery targets (HMG forecast) ───────────────────────────
    if not result["agency"]:
        for fname in ("battery_agency_wide.csv", "battery_agency_trend.csv"):
            bat_agency_path = _PROJECT_ROOT / "data" / "processed" / fname
            if bat_agency_path.exists():
                bat_df = pd.read_csv(bat_agency_path, index_col=0, parse_dates=True)
                bat_df.index = pd.to_datetime(bat_df.index).strftime("%Y-%m")
                bat_df = bat_df.replace([float("inf"), float("-inf")], None)
                hmg_col = f"{target}_HMG"
                if hmg_col in bat_df.columns:
                    sub = bat_df[[hmg_col]].copy()
                    sub.columns = ["HMG"]
                    sub = sub.where(sub.notna(), other=None)
                    result["agency"] = json.loads(
                        sub.reset_index().rename(columns={"index": "date"}).to_json(orient="records")
                    )
                break

    # ── Factor data ──────────────────────────────────────────────────────────
    for fname in ("factors_wide.csv", "factors_trend.csv"):
        factors_path = _PROJECT_ROOT / "data" / "processed" / fname
        if factors_path.exists():
            factors_df = pd.read_csv(factors_path, index_col=0, parse_dates=True)
            factors_df.index = pd.to_datetime(factors_df.index).strftime("%Y-%m")
            factors_df = factors_df.replace([float("inf"), float("-inf")], None)
            factors_df = factors_df.where(factors_df.notna(), other=None)

            # Group columns by metric (format: "{metric}_{Country}")
            factor_groups: dict[str, list[tuple[str, str]]] = {}
            for col in factors_df.columns:
                parts = col.rsplit("_", 1)
                metric  = parts[0] if len(parts) == 2 else col
                country = parts[1] if len(parts) == 2 else ""
                factor_groups.setdefault(metric, []).append((col, country))

            factors_result = []
            for metric, col_country_pairs in sorted(factor_groups.items()):
                sub = factors_df[[c for c, _ in col_country_pairs]].copy()
                sub.columns = [country for _, country in col_country_pairs]
                records = json.loads(
                    sub.reset_index().rename(columns={"index": "date"}).to_json(orient="records")
                )
                factors_result.append({"name": metric, "data": records})

            result["factors"] = factors_result
            break

    return result


# ---------------------------------------------------------------------------
# New: Grad-CAM feature attribution per component
# ---------------------------------------------------------------------------

@router.get("/forecast/{target}/gradcam")
async def get_gradcam(target: str, date: str = None):
    """
    Return Grad-CAM feature-group attribution for trend and seasonal components.

    Each row = one forecast date, each column = one feature group's importance.
    """
    if target in (await asyncio.to_thread(dlinear.current))["targets"]:  # stage 1 targets: the old output/ files are another model
        raise HTTPException(status_code=404, detail=f"{target}: 1단계 DLinear에는 이 파일이 없음")
    if date:
        output_dir = OUTPUT_DIR / date
        if not output_dir.exists():
            raise HTTPException(status_code=404, detail=f"Output date {date} not found")
    else:
        dirs = sorted(
            [d for d in OUTPUT_DIR.iterdir() if d.is_dir()], reverse=True
        ) if OUTPUT_DIR.exists() else []
        output_dir = next(
            (d for d in dirs if (d / f"Dlinear_{target}.csv").exists()), None
        )
        if output_dir is None:
            raise HTTPException(status_code=404, detail=f"Forecast not found for {target}")

    result: dict = {"target": target, "output_date": output_dir.name}

    for comp in ("trend", "seasonal"):
        gcam_file = output_dir / f"{target}_{comp}_Dlinear" / f"{comp}_Dlinear_gcam.csv"
        if gcam_file.exists():
            df = pd.read_csv(gcam_file, index_col=0)
            df = df.replace([float("inf"), float("-inf")], None).where(df.notna(), other=None)
            result[f"{comp}_groups"]  = df.columns.tolist()
            result[f"{comp}_gradcam"] = json.loads(
                df.reset_index().rename(columns={"index": "date"}).to_json(orient="records")
            )

    return result
