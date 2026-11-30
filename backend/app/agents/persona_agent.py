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

from app.agents import llm

from app.agents import dlinear, europe
from app.agents import ontology, persona, persona_backtest, query_parser, signals
from app.agents import report_reasoning as rr
from app.agents.persona import PERSONA_DIR, TARGETS
from app.agents.report_research import PROJECT_ROOT
from app.config import get_settings

FORECAST_DIR = PROJECT_ROOT / "output"
CHAIN_ID = re.compile(r"\b(?:t1-[0-9a-f]{12}|\d{6})-\d+\b")


def mentioned_targets(question: str) -> list[str]:
    """Targets the shared question parser (query_parser) finds; the same parse the ontology engine uses."""
    return query_parser.parse(question)["targets"]


def models_of(targets: list[str]) -> list[str]:
    """Model ids (models.csv) behind market-specific targets; the primary cars and their competitors when none is named."""
    rows = [r for r in persona.TARGET_ROWS if r["target"] in targets] or persona.TARGET_ROWS
    return list(dict.fromkeys(r["model"] for r in rows))


def model_forecast(target: str, stage1: dict | None = None) -> str | None:
    """The stage 1 DLinear forecast for a target (same model output the ontology agent starts from)."""
    s1 = stage1 or dlinear.current()
    d = s1["targets"].get(target)
    if not d:
        return None
    if d["status"] != "ok":
        return f"[{target}] DLinear 사용 불가 ({d.get('reason')}). 최근 실적 수준에서 출발하세요."
    cells = [f"{m}:{v:,} ({lo:,}~{hi:,})" for m, v, lo, hi in zip(d["months"], d["forecast"], d["lower"], d["upper"])]
    stale = f" [{s1['note']}]" if s1.get("note") else ""
    text = (f"[{target}] DLinear (차종별 PyTorch 모델, 입력: 이 차종 판매만 최근 {d['window'][0]}개월, 출력: 다음 1개월을 굴려서 예측, "
            f"정규화·벌점·백테스트 없음, 실적 {d['last_month']}까지){stale}, 월 예측 (학습 잔차 범위): " + " ".join(cells))
    if d.get("market") == "EU":
        row = next((r for r in persona.TARGET_ROWS if r["target"] == target), {})
        bf = europe.brand_factor(row.get("model", ""))
        eu_cells = []
        for m, v in zip(d["months"], d["forecast"]):
            r, lo, hi, _ = europe.month_ratio(m, d["last_month"])
            if r:
                eu_cells.append(f"{m}:{round(v * r * bf['factor']):,} (×{r * bf['factor']:.2f})")
        sm = europe.summary(row.get("model", ""), d["last_month"])
        text += ("\n  유럽 전체 환산 (독일 KBA 대리 지표 × 1년 전 같은 달 유럽/독일 BEV 비율 × 브랜드 계수 "
                 f"{bf['factor']}{'' if bf['verified'] == 'yes' else ' 초안'}; 최근 12개월 비율 {sm['ratio_12m']}): " + " ".join(eu_cells)
                 + "\n  유럽 BEV 비중(최근 12개월): " + ", ".join(f"{c} {v}%" for c, v in sm["shares"].items()))
    return text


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
        if "persona" not in s or target not in TARGETS:
            continue
        rival, best = min(((m, v["mae_pp"]) for m, v in s.items() if m != "persona"), key=lambda kv: kv[1])
        verdict = "페르소나 우위" if s["persona"]["mae_pp"] < best else "페르소나 열위 → 근거 강도 낮출 것"
        lines.append(f"- {target}: {s['persona']['mae_pp']} vs {labels[rival]} {best} ({verdict})")
    return "\n".join(lines)


def query_parser_label(market: str) -> str:
    return {"US": "미국 판매", "EU": "유럽(대리 지표: 독일 KBA BEV 신규등록)", "KR": "한국 국내 판매(현대차·기아 IR)"}.get(market, market)


def _system(cutoffs: dict[str, str], query_text: str) -> str:
    data_line = " / ".join(f"{query_parser_label(m)} {c}까지" for m, c in sorted(cutoffs.items()))
    return (
        persona_definition() + "\n\n"
        "## 이번 대화의 조건\n"
        f"- 오늘은 {date.today().isoformat()}입니다. 월간 실적: {data_line}. 유럽 질문의 답은 유럽 전체(EU+EFTA+UK) 판매입니다. 차종별 정량 데이터가 독일 KBA BEV 신규등록뿐이라 그것을 대리 지표로 쓰고, "
        "결론 수치는 '모델(DLinear) 예측'의 '유럽 전체 환산' 값에서 출발하세요(독일 수치는 괄호로 함께). "
        "영국·프랑스 등 독일 밖 나라의 정책·시장 근거도 유럽 전체 판매에 직접 작용하므로 적극 쓰고, 그 나라의 유럽 BEV 비중만큼 무게를 주세요.\n"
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
        f"- 질문 해석(온톨로지 에이전트와 같은 공유 파서 결과): {query_text}\n"
        "  이 대상과 기간으로 답하세요. 결론의 합계·월평균은 이 '질문 기간' 기준으로 쓰고, 이미 관측된 달은 위 판매 실적을 그대로 쓰세요. "
        "답 첫 줄에 이 질문 해석을 한 줄로 적으세요.\n"
        "- 예측 숫자는 반드시 '모델(DLinear) 예측' 섹션의 값에서 출발하세요(skills.md 3. 모델 예측 검토). 결론에 DLinear 값을 먼저 적고, "
        "그 값을 얼마나(%) 왜 조정했는지 [규칙]·[데이터]·리포트 근거와 함께 밝히세요. DLinear를 쓸 수 없는 대상은 제시된 기준선에서 출발하세요.\n"
        "- 날짜 범위는 2026-11–2027-12처럼 en dash(–)로 쓰고 물결표(~)는 쓰지 마세요.\n"
        "- 질문이 현대차·기아 판매와 무관하면 짧게 그 점을 말하고 답할 수 있는 범위를 안내하세요."
    )


def _user(question: str, sales: dict, ctx: persona.Context, targets: list[str], market: str,
          graph: dict, triggers: str) -> str:
    forecasts = [f for t in targets if (f := model_forecast(t))]
    parts = [
        f"## 질문\n{question}",
        f"## 판매 실적 (시장별 기준월까지 최근 24개월, 괄호는 전년 동월 대비. 유럽은 독일 BEV 신규등록 = 유럽 전체의 대리 지표)\n"
        f"{persona.sales_table(sales, query_parser.market_cutoffs(sales))}",
        ontology.model_section(graph, models_of(targets), question),
        market,
        triggers,
        *persona.evidence_sections(ctx, ontology.mechanism_section(graph, ctx) if graph["mechanisms"] else None),
        "## 모델(DLinear) 예측 — 예측의 출발점\n" + ("\n".join(forecasts) or "(질문 대상의 모델 예측 없음)"),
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


async def ask_stream(question: str, allow_no_target: bool = False) -> AsyncIterator[str]:
    """The general agent. allow_no_target: answer a question with no car in it (market, policy, company) from the market
    data and reports instead of asking which car — used when the ontology page hands a question over."""
    try:
        sales, sources, data, graph = await asyncio.gather(
            asyncio.to_thread(persona.load_sales), asyncio.to_thread(persona.load_sources),
            asyncio.to_thread(signals.load_signals), asyncio.to_thread(ontology.load_ontology))
        cutoffs = query_parser.market_cutoffs(sales)
        query = query_parser.parse(question)
        if query.get("unresolved") and allow_no_target:  # a general question: no car forecasts, the market data and reports only
            query = {**{k: v for k, v in query.items() if k not in ("unresolved", "clarification")}, "targets": []}
        elif query.get("unresolved"):  # no car in the question: ask again rather than answering for every car
            yield _sse("answer_chunk", chunk=query["clarification"])
            yield _sse("answer_complete", sources=[])
            return
        used = {m: cutoffs[m] for m in query["markets"] if m in cutoffs} or cutoffs
        query_text = query_parser.describe(query, used)
        ctx = persona.context_at(sources, max(cutoffs.values()))
        targets = query["targets"]
        today = date.today().isoformat()
        # Market data is shown up to today, not the sales cutoff: inventory or prices often arrive before sales
        market, series, events = signals.signals_section(data, today, targets, question)
        triggers, fired = ontology.trigger_section(graph, data, today, targets, question)
        yield _sse("context", cutoff=" · ".join(f"{m} {c}" for m, c in sorted(used.items())), as_of=today, targets=targets,
                   query=query, query_text=query_text,
                   heuristics=len(ctx.heuristics), patterns=len(ctx.patterns), chains=len(ctx.chains),
                   forecasts=len(ctx.forecasts), signals=series, events=events,
                   mechanisms=len(graph["mechanisms"]), links=len(graph["links"]), triggers=fired,
                   signal_warnings=(data.warnings + graph["warnings"])[:20], model=rr.model_name())

        answer = []
        async for chunk in llm.stream_text(_system(cutoffs, query_text),
                                           [{"role": "user", "content": _user(question, sales, ctx, targets, market, graph, triggers)}]):
            if chunk:
                answer.append(chunk)
                yield _sse("answer_chunk", chunk=chunk)
        yield _sse("answer_complete", sources=cited_sources("".join(answer), ctx))
    except Exception as exc:
        yield _sse("error", message=str(exc))
