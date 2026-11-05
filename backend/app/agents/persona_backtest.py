"""Backtest the Hyundai/Kia forecast persona against actual U.S. sales.

At each cutoff month the persona sees only what existed then (persona.context_at)
and predicts the year-over-year change of each target's next-3-month total.
Scored against GoodCarBadCar actuals. The live agent (persona_agent) uses the
same context at the latest month and quotes these results as its track record.

Arms:
  persona     persona principles + dated knowledge + report evidence + sales
  sales_only  same model, sales history only (separates the reports' value from
              the model's own memory of history)
  baselines   seasonal naive (YoY 0%) and trend carry (trailing 3-month YoY)

Caveat: the LLM may remember actual sales for periods inside its training data.
The sales_only arm measures that effect; cutoffs after the model's training
cutoff are the cleanest test.
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from statistics import median
from typing import Any

from openai import AsyncOpenAI

from app.agents import persona
from app.agents import report_reasoning as rr
from app.agents.persona import TARGETS, Context, persona_principles, shift, window_yoy
from app.agents.report_research import PROJECT_ROOT
from app.config import get_settings

BACKTEST_DIR = PROJECT_ROOT / "data/evidence/persona_backtest"
CALLS_DIR = BACKTEST_DIR / "calls"
RESULTS_JSON = BACKTEST_DIR / "results.json"
RESULTS_CSV = BACKTEST_DIR / "predictions.csv"
SUMMARY_MD = BACKTEST_DIR / "summary.md"

HORIZON = 3
FLAT_BAND = 2.0  # |YoY| below this many percent counts as flat
ARMS = ["persona", "sales_only"]
BASELINES = ["seasonal_naive", "trend_3m"]


def cutoffs() -> list[str]:
    return [f"{y}-{m:02d}" for y in range(2022, 2027) for m in (3, 6, 9, 12) if "2022-03" <= f"{y}-{m:02d}" <= "2026-06"]


# --- LLM call -----------------------------------------------------------------

def _schema() -> dict[str, Any]:
    item = rr._object({
        "target": {"type": "string", "enum": list(TARGETS)},
        "yoy_pct": {"type": "number", "description": "다음 3개월 합계의 전년 동기 대비 증감률(%)"},
        "direction": {"type": "string", "enum": ["up", "down", "flat"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "rationale": {"type": "string", "description": "2~3문장. 숫자와 원인."},
        "cited": {"type": "array", "items": {"type": "string"}, "description": "근거로 쓴 판단 규칙(H#)·패턴(P#)·chain id"},
    })
    return rr._object({"predictions": {"type": "array", "items": item}})


def _system(arm: str, cutoff: str) -> str:
    window = f"{shift(cutoff, 1)} ~ {shift(cutoff, HORIZON)}"
    common = (
        f"지금은 {cutoff}월 말입니다. {cutoff}까지의 미국 월간 판매 실적(GoodCarBadCar 기준)이 주어집니다.\n"
        f"각 대상(target)마다 다음 3개월({window}) 판매 합계의 전년 동기 대비 증감률(yoy_pct, %)을 예측하세요.\n"
        f"direction은 yoy_pct가 +{FLAT_BAND:.0f}% 초과면 up, -{FLAT_BAND:.0f}% 미만이면 down, 그 사이면 flat입니다.\n"
        f"{cutoff} 이후에 일어난 일에 대한 기억이나 외부 지식은 쓰지 마세요. 주어진 자료만으로 판단하세요. 모든 대상에 대해 답하세요."
    )
    if arm == "sales_only":
        return "당신은 자동차 판매 예측 분석가입니다.\n" + common + "\n판매 실적의 계절성과 추세만으로 예측하세요. cited는 빈 배열로 두세요."
    return (
        "당신은 현대차·기아 미국 판매를 예측하는 애널리스트 페르소나입니다.\n" + persona_principles() + "\n\n" + common + "\n"
        "판단 방법:\n"
        "- 먼저 판매 실적의 계절성과 최근 추세로 기준선을 잡고, 보고서 근거로 그 기준선을 얼마나 보정할지 정하세요.\n"
        "- 보정할 때마다 그 이유가 된 판단 규칙(H#)·패턴(P#)과 chain id를 cited에 넣으세요. 근거가 없으면 보정하지 마세요.\n"
        "- 보고서는 시점이 지난 전망일 수 있습니다. 날짜와 출처 그룹(한국 증권사 / 미국 데이터 기관)을 보고 무게를 정하세요.\n"
        "- rationale은 한국어로 2~3문장, 숫자와 원인을 쓰세요."
    )


def _user(arm: str, cutoff: str, sales: dict, ctx: Context) -> str:
    parts = [f"## 판매 실적 (최근 24개월, 괄호는 전년 동월 대비)\n{persona.sales_table(sales, cutoff)}"]
    if arm == "persona":
        parts += persona.evidence_sections(ctx)
    return "\n\n".join(parts)


async def _predict(client: AsyncOpenAI, model: str, arm: str, cutoff: str, sales: dict, ctx: Context, force: bool) -> dict:
    path = CALLS_DIR / f"{arm}_{cutoff}.json"
    if path.exists() and not force:
        return json.loads(path.read_text(encoding="utf-8"))
    answer = await rr._json_call(client, model, _system(arm, cutoff), _user(arm, cutoff, sales, ctx),
                                 "sales_forecast", _schema())
    result = {
        "arm": arm, "cutoff": cutoff, "model": model,
        "inputs": {"heuristics": [h["id"] for h in ctx.heuristics], "patterns": [p["id"] for p in ctx.patterns],
                   "chains": [c["id"] for c in ctx.chains], "forecasts": len(ctx.forecasts)} if arm == "persona" else {},
        **answer,
    }
    CALLS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


# --- scoring -------------------------------------------------------------------

def direction(yoy: float) -> str:
    return "up" if yoy > FLAT_BAND else "down" if yoy < -FLAT_BAND else "flat"


def _summarize(rows: list[dict]) -> dict[str, Any]:
    out = {}
    for method in ARMS + BASELINES:
        sub = [r for r in rows if r["method"] == method]
        if not sub:
            continue
        errors = [abs(r["error_pp"]) for r in sub]
        out[method] = {
            "n": len(sub), "mae_pp": round(sum(errors) / len(errors), 2), "median_ae_pp": round(median(errors), 2),
            "bias_pp": round(sum(r["error_pp"] for r in sub) / len(sub), 2),
            "direction_accuracy": round(sum(r["direction_hit"] for r in sub) / len(sub), 3),
        }
    return out


async def run_backtest(force: bool = False) -> dict[str, Any]:
    sales = persona.load_sales()
    sources = persona.load_sources()
    client = AsyncOpenAI(api_key=get_settings().openai_api_key)
    model = rr.model_name()
    semaphore = asyncio.Semaphore(4)

    async def one(arm: str, cutoff: str) -> dict:
        ctx = persona.context_at(sources, cutoff) if arm == "persona" else Context(cutoff)
        async with semaphore:
            return await _predict(client, model, arm, cutoff, sales, ctx, force)

    calls = await asyncio.gather(*[one(arm, c) for arm in ARMS for c in cutoffs()])
    rows = []
    for call in calls:
        for p in call["predictions"]:
            actual = window_yoy(sales.get(p["target"], {}), shift(call["cutoff"], 1), HORIZON)
            if actual is None:
                continue
            rows.append({"method": call["arm"], "cutoff": call["cutoff"], "target": p["target"], "pred_yoy": round(p["yoy_pct"], 2),
                         "actual_yoy": round(actual, 2), "error_pp": round(p["yoy_pct"] - actual, 2),
                         "direction_hit": direction(p["yoy_pct"]) == direction(actual),
                         "confidence": p["confidence"], "rationale": p["rationale"], "cited": p["cited"]})
    for cutoff in cutoffs():
        for target, series in sales.items():
            actual = window_yoy(series, shift(cutoff, 1), HORIZON)
            trend = window_yoy(series, shift(cutoff, -2), 3)
            if actual is None or trend is None:
                continue
            for method, pred in (("seasonal_naive", 0.0), ("trend_3m", trend)):
                rows.append({"method": method, "cutoff": cutoff, "target": target, "pred_yoy": round(pred, 2),
                             "actual_yoy": round(actual, 2), "error_pp": round(pred - actual, 2),
                             "direction_hit": direction(pred) == direction(actual), "confidence": "", "rationale": "", "cited": []})
    # Score every method on the same (cutoff, target) cases.
    cases = defaultdict(set)
    for r in rows:
        cases[r["method"]].add((r["cutoff"], r["target"]))
    common = set.intersection(*cases.values()) if cases else set()
    rows = [r for r in rows if (r["cutoff"], r["target"]) in common]

    by_year = {y: _summarize([r for r in rows if r["cutoff"].startswith(y)]) for y in sorted({r["cutoff"][:4] for r in rows})}
    by_target = {t: _summarize([r for r in rows if r["target"] == t]) for t in TARGETS if any(r["target"] == t for r in rows)}
    persona_rows = {(r["cutoff"], r["target"]): r for r in rows if r["method"] == "persona"}
    beats = {m: round(sum(abs(persona_rows[(r["cutoff"], r["target"])]["error_pp"]) < abs(r["error_pp"])
                          for r in rows if r["method"] == m) / max(1, len(persona_rows)), 3) for m in ARMS[1:] + BASELINES}
    cited = defaultdict(int)
    for r in rows:
        if r["method"] == "persona":
            for c in r["cited"]:
                if re.fullmatch(r"[HP]\d+", c):
                    cited[c] += 1
    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"), "model": model, "horizon_months": HORIZON,
        "flat_band_pct": FLAT_BAND, "cutoffs": cutoffs(), "targets": TARGETS, "cases": len(common),
        "summary": _summarize(rows), "persona_beats": beats, "by_year": by_year, "by_target": by_target,
        "most_cited": sorted(cited.items(), key=lambda kv: -kv[1])[:15],
        "rows": sorted(rows, key=lambda r: (r["cutoff"], r["target"], r["method"])),
    }
    BACKTEST_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_outputs(payload)
    return payload


LABELS = {"persona": "페르소나 (보고서 지식 사용)", "sales_only": "같은 모델, 판매 실적만", "seasonal_naive": "작년과 같음 (YoY 0%)",
          "trend_3m": "최근 3개월 추세 유지"}


def _write_outputs(payload: dict[str, Any]) -> None:
    with RESULTS_CSV.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=["method", "cutoff", "target", "pred_yoy", "actual_yoy", "error_pp",
                                                    "direction_hit", "confidence", "cited", "rationale"])
        writer.writeheader()
        for r in payload["rows"]:
            writer.writerow({**r, "cited": " ".join(r["cited"])})
    lines = [
        "# 페르소나 백테스트", "",
        f"생성 {payload['generated_at']} · 모델 {payload['model']} · 시점 {len(payload['cutoffs'])}개 ({payload['cutoffs'][0]} ~ {payload['cutoffs'][-1]}) · "
        f"공통 평가 사례 {payload['cases']}건 · 과제: 다음 {payload['horizon_months']}개월 합계의 YoY 예측", "",
        "| 방법 | MAE (%p) | 중앙값 오차 | 편향 | 방향 정확도 |", "|---|---|---|---|---|",
    ]
    for m, s in payload["summary"].items():
        lines.append(f"| {LABELS[m]} | {s['mae_pp']} | {s['median_ae_pp']} | {s['bias_pp']:+} | {s['direction_accuracy']:.0%} |")
    lines += ["", "페르소나 오차가 더 작았던 비율: " + ", ".join(f"{LABELS[m]} 대비 {v:.0%}" for m, v in payload["persona_beats"].items()), "",
              "## 연도별 MAE (%p)", "", "| 연도 | " + " | ".join(LABELS[m] for m in payload["summary"]) + " |",
              "|---|" + "---|" * len(payload["summary"])]
    for year, s in payload["by_year"].items():
        lines.append(f"| {year} | " + " | ".join(str(s.get(m, {}).get("mae_pp", "")) for m in payload["summary"]) + " |")
    lines += ["", "## 대상별 MAE (%p)", "", "| 대상 | " + " | ".join(LABELS[m] for m in payload["summary"]) + " |",
              "|---|" + "---|" * len(payload["summary"])]
    for target, s in payload["by_target"].items():
        lines.append(f"| {target} | " + " | ".join(str(s.get(m, {}).get("mae_pp", "")) for m in payload["summary"]) + " |")
    lines += ["", "## 페르소나가 가장 많이 인용한 규칙·패턴", ""] + [f"- {k}: {v}회" for k, v in payload["most_cited"]]
    lines += ["", "_주의: LLM이 학습 데이터에 포함된 과거 판매를 기억할 수 있습니다. '같은 모델, 판매 실적만'과의 차이가 보고서 지식의 순수한 기여에 가깝습니다._"]
    SUMMARY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cached_results() -> dict[str, Any] | None:
    return json.loads(RESULTS_JSON.read_text(encoding="utf-8")) if RESULTS_JSON.exists() else None
