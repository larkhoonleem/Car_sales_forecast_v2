"""Live Hyundai/Kia sales forecast persona agent.

Answers a user's question as the analyst persona defined in agents/hyundai_analyst.
Its context is persona.context_at() with the cutoff at the latest month of sales
data (the same context the backtest scores at past cutoffs), plus the full persona
definition, its backtest track record, and any DLinear forecast for the targets
named in the question, plus the manually placed market data in data/signals
(inventory, MSRP, incentives, events; see signals.py) and the causal ontology
(mechanisms, links, triggers, model attributes; see ontology.py). Streams Server-Sent Events:

  context          cutoff, as_of, targets and how much evidence was loaded
  answer_chunk     incremental markdown
  answer_complete  reports behind the chain ids the answer cited
  error            message
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from openai import AsyncOpenAI

from app.agents import ontology, persona, persona_backtest, signals
from app.agents import report_reasoning as rr
from app.agents.persona import PERSONA_DIR, TARGETS
from app.agents.report_research import PROJECT_ROOT
from app.config import get_settings

FORECAST_DIR = PROJECT_ROOT / "output"
TARGET_ALIASES = {
    "Hyundai_Tucson": r"투싼|tucson", "Hyundai_Elantra": r"엘란트라|아반떼|elantra", "Hyundai_SantaFe": r"싼타페|santa ?fe",
    "Hyundai_Ioniq5": r"아이오닉 ?5|ioniq ?5", "Kia_Sportage": r"스포티지|sportage", "Kia_Telluride": r"텔루라이드|telluride",
    "Kia_Sorento": r"쏘렌토|sorento", "Kia_EV6": r"ev ?6",
    "Hyundai": r"현대|hyundai", "Kia": r"기아|kia",
}
CHAIN_ID = re.compile(r"\b(?:t1-[0-9a-f]{12}|\d{6})-\d+\b")


def mentioned_targets(question: str) -> list[str]:
    return [t for t, pattern in TARGET_ALIASES.items() if re.search(pattern, question, re.I)]


def model_forecast(target: str) -> str | None:
    """Latest DLinear forecast for a target, if one has been produced."""
    files = sorted(FORECAST_DIR.glob(f"*/Dlinear_{target}.csv"))
    if not files:
        return None
    with files[-1].open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    cells = [f"{r['date'][:7]}:{float(r['forecast']):,.0f} ({float(r['lower']):,.0f}~{float(r['upper']):,.0f})" for r in rows]
    return f"[{target}] {files[-1].parent.name} 생성, 월 판매 예측 (하한~상한):" + " ".join(cells)


def persona_definition() -> str:
    """soul.md in full, plus agent.md's role, output format, writing rules and current context.

    agent.md's data-path and API tables are left out: the live agent receives that
    data in the prompt instead of reading files.
    """
    soul = (PERSONA_DIR / "soul.md").read_text(encoding="utf-8")
    agent = (PERSONA_DIR / "agent.md").read_text(encoding="utf-8")
    role = agent[agent.index("## 역할"):agent.index("## 사용 데이터")]
    rules = agent[agent.index("## 출력 형식"):]
    return f"{soul.strip()}\n\n{role.strip()}\n\n{rules.strip()}"


def track_record() -> str:
    """Backtest summary the persona uses to calibrate how strongly it states a forecast."""
    results = persona_backtest.cached_results()
    if results is None:
        return "백테스트 결과 없음. 근거 강도를 한 단계 낮춰 쓰세요."
    labels = persona_backtest.LABELS
    lines = [f"과제: 다음 {results['horizon_months']}개월 합계의 YoY 예측, {results['cutoffs'][0]}~{results['cutoffs'][-1]} "
             f"{len(results['cutoffs'])}개 시점, {results['cases']}건."]
    lines += [f"- {labels[m]}: MAE {s['mae_pp']}%p, 방향 정확도 {s['direction_accuracy']:.0%}" for m, s in results["summary"].items()]
    lines.append("대상별 MAE (페르소나 vs 가장 나은 다른 방법):")
    for target, s in results["by_target"].items():
        if "persona" not in s:
            continue
        rival, best = min(((m, v["mae_pp"]) for m, v in s.items() if m != "persona"), key=lambda kv: kv[1])
        verdict = "페르소나 우위" if s["persona"]["mae_pp"] < best else "페르소나 열위 → 근거 강도 낮출 것"
        lines.append(f"- {target}: {s['persona']['mae_pp']} vs {labels[rival]} {best} ({verdict})")
    return "\n".join(lines)


def _system(cutoff: str) -> str:
    return (
        persona_definition() + "\n\n"
        "## 이번 대화의 조건\n"
        f"- 오늘은 {date.today().isoformat()}입니다. 미국 월간 판매 실적(GoodCarBadCar 기준)은 {cutoff}까지 있습니다.\n"
        "- 파일이나 API를 직접 읽을 수 없습니다. 아래 사용자 메시지에 담긴 판매 실적, 판단 규칙(H#), 패턴(P#), 보고서 chain, "
        "판매 전망치, 모델 예측, 백테스트 성적이 쓸 수 있는 자료의 전부입니다.\n"
        "- 자료에 없는 사실은 지어내지 말고 \"리포트에서 확인되지 않음\"이라고 쓰세요.\n"
        "- 리포트 근거를 쓸 때는 chain id를 그대로 적으세요 (예: [653013-2]). 화면에서 출처 링크로 바뀝니다.\n"
        "- '시장 데이터' 섹션의 재고·가격·인센티브·거시 수치와 이벤트는 사실입니다. [데이터] 태그로 시리즈명·월·출처와 함께 쓰세요. "
        "판단 규칙의 전제(재고 부족, 인센티브 확대, 가격 인상 등)는 리포트 문장보다 이 수치로 먼저 확인하고, 수치와 리포트가 다르면 그 차이를 적으세요. "
        "'코드가 계산한 신호'는 기준값과의 비교 결과이니 그대로 믿어도 됩니다.\n"
        "- 인과 경로는 '인과 온톨로지'의 메커니즘(M#)과 '메커니즘 연결'을 따라 만드세요. 출발점은 [데이터]·[사실]·chain id 같은 근거, "
        "끝은 판매 영향(▲/▼와 크기)입니다. 온톨로지에 없는 연결을 쓰면 '(온톨로지 밖 추론)'이라고 표시하세요. "
        "'활성 트리거'가 있으면 그 트리거에서 출발하는 경로를 우선 검토하세요.\n"
        "- 시장 전체 근거를 특정 차종에 옮길 때는 '차종 속성'(세그먼트, 파워트레인, 생산지)으로 노출도를 설명하세요.\n"
        f"- 예측 기간을 묻지 않았다면 {persona.shift(cutoff, 1)}~{persona.shift(cutoff, persona_backtest.HORIZON)} "
        "3개월(백테스트와 같은 과제)을 기본으로 답하세요.\n"
        "- 질문이 현대차·기아 판매와 무관하면 짧게 그 점을 말하고 답할 수 있는 범위를 안내하세요."
    )


def _user(question: str, sales: dict, ctx: persona.Context, targets: list[str], market: str,
          graph: dict, triggers: str) -> str:
    forecasts = [f for t in targets if (f := model_forecast(t))]
    parts = [
        f"## 질문\n{question}",
        f"## 판매 실적 (최근 24개월, 괄호는 전년 동월 대비)\n{persona.sales_table(sales, ctx.cutoff)}",
        ontology.model_section(graph, targets, question),
        market,
        triggers,
        *persona.evidence_sections(ctx, ontology.mechanism_section(graph, ctx) if graph["mechanisms"] else None),
        "## 모델(DLinear) 예측\n" + ("\n".join(forecasts) or "(질문 대상의 모델 예측 없음)"),
        f"## 백테스트 성적 (얼마나 믿을지)\n{track_record()}",
    ]
    return "\n\n".join(parts)


def cited_sources(answer: str, ctx: persona.Context) -> list[dict[str, str]]:
    """One source per report behind the chain ids cited in the answer, in citation order."""
    by_id = {c["id"]: c for c in ctx.chains}
    sources: dict[str, dict[str, str]] = {}
    for chain_id in CHAIN_ID.findall(answer):
        chain = by_id.get(chain_id)
        if chain and chain["report_idx"] not in sources:
            sources[chain["report_idx"]] = {"title": f"{chain['date']} {chain['brokerage']} — {chain['title']}",
                                            "url": chain["source_url"], "snippet": chain["claim"]}
    return list(sources.values())


def _sse(event: str, **kwargs: Any) -> str:
    return f"data: {json.dumps({'event': event, **kwargs}, ensure_ascii=False)}\n\n"


async def ask_stream(question: str) -> AsyncIterator[str]:
    try:
        sales, sources, data, graph = await asyncio.gather(
            asyncio.to_thread(persona.load_sales), asyncio.to_thread(persona.load_sources),
            asyncio.to_thread(signals.load_signals), asyncio.to_thread(ontology.load_ontology))
        cutoff = persona.latest_month(sales)
        ctx = persona.context_at(sources, cutoff)
        targets = mentioned_targets(question)
        today = date.today().isoformat()
        # Market data is shown up to today, not the sales cutoff: inventory or prices often arrive before sales
        market, series, events = signals.signals_section(data, today, targets, question)
        triggers, fired = ontology.trigger_section(graph, data, today, targets, question)
        yield _sse("context", cutoff=cutoff, as_of=today, targets=targets,
                   heuristics=len(ctx.heuristics), patterns=len(ctx.patterns), chains=len(ctx.chains),
                   forecasts=len(ctx.forecasts), signals=series, events=events,
                   mechanisms=len(graph["mechanisms"]), links=len(graph["links"]), triggers=fired,
                   signal_warnings=(data.warnings + graph["warnings"])[:20], model=rr.model_name())

        client = AsyncOpenAI(api_key=get_settings().openai_api_key)
        stream = await client.chat.completions.create(
            model=rr.model_name(),
            messages=[{"role": "system", "content": _system(cutoff)},
                      {"role": "user", "content": _user(question, sales, ctx, targets, market, graph, triggers)}],
            stream=True,
        )
        answer = []
        async for event in stream:
            chunk = event.choices[0].delta.content if event.choices else None
            if chunk:
                answer.append(chunk)
                yield _sse("answer_chunk", chunk=chunk)
        yield _sse("answer_complete", sources=cited_sources("".join(answer), ctx))
    except Exception as exc:
        yield _sse("error", message=str(exc))
