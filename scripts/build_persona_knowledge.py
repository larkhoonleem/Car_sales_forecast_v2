#!/usr/bin/env python3
"""Write the persona's causal knowledge file from the synthesized patterns.

Input:  data/evidence/report_reasoning/causal_patterns.json
        data/ontology/mechanisms.json (optional; adds the mechanism section)
Output: agents/hyundai_analyst/knowledge.md

Rerun after every pattern synthesis and ontology rebuild. The persona cites rules
as [H#], mechanisms as [M#], patterns as [P#] and evidence by chain id.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PATTERNS = ROOT / "data/evidence/report_reasoning/causal_patterns.json"
MECHANISMS = ROOT / "data/ontology/mechanisms.json"
OUTPUT = ROOT / "agents/hyundai_analyst/knowledge.md"
GROUPS = {"korea_broker": "한국 증권사", "us_data_firm": "미국 데이터 기관"}
ENTITIES = {"hyundai": "현대", "kia": "기아", "hyundai_kia": "현대·기아", "industry": "시장 전체"}
ARROWS = {"up": "▲", "down": "▼", "mixed": "◆", "flat": "—"}
RELATIONS = {"causes": "유발", "amplifies": "증폭", "offsets": "상쇄", "precedes": "선행"}
DETAIL_MIN = 3  # patterns with fewer chains go into the compact table


def split(counts: dict[str, int], names: dict[str, str]) -> str:
    return " · ".join(f"{names.get(k, k)} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))


def examples(ids: list[str], index: dict, limit: int) -> list[dict]:
    """Newest first, Hyundai/Kia before market-wide, and each source group represented."""
    chains = sorted((index[i] for i in ids if i in index), key=lambda c: c["date"], reverse=True)
    chains.sort(key=lambda c: c["entity"] not in {"hyundai", "kia", "hyundai_kia"})
    picked = []
    for group in GROUPS:
        first = next((c for c in chains if c["source_group"] == group), None)
        if first:
            picked.append(first)
    picked += [c for c in chains if c not in picked]
    return picked[:limit]


def cite(chain: dict) -> str:
    quote = chain["quote"].replace("\n", " ").strip()
    if len(quote) > 160:
        quote = quote[:157] + "…"
    return (f"- `{chain['id']}` {chain['date']} {chain['brokerage']} ({ENTITIES.get(chain['entity'], chain['entity'])}): "
            f"{chain['claim']}  \n  > {quote}")


def mechanism_lines(onto: dict, patterns: dict) -> list[str]:
    names = {m["id"]: m["name"] for m in onto["mechanisms"]}
    rules: dict[str, list[str]] = {}
    for h in onto["heuristics"]:
        for m in h["mechanism_ids"]:
            rules.setdefault(m, []).append(h["id"])
    lines = ["## 인과 메커니즘 (온톨로지)", "",
             "패턴을 같은 인과 논리끼리 묶은 메커니즘(M#)과 그 사이의 연결이다. 답변의 '인과 경로'는 이 연결을 따라 만든다. "
             "`data/ontology/mechanisms.json`에서 생성되며 M# 번호는 다시 만들 때 바뀔 수 있다.", ""]
    driver = None
    for m in onto["mechanisms"]:
        if m["driver"] != driver:
            driver = m["driver"]
            lines += [f"### `{driver}`", ""]
        members = ", ".join(f"{p} {patterns[p]['name']}" for p in m["pattern_ids"] if p in patterns)
        lines += [f"- **{m['id']} {m['name']}** {ARROWS.get(m['direction'], '')} — {m['description']}  ",
                  f"  패턴: {members}" + (f" · 규칙: {', '.join(rules[m['id']])}" if m["id"] in rules else "")]
    lines += ["", "### 메커니즘 연결", "", "| 출발 | 관계 | 도착 | 이유 | 패턴 |", "|---|---|---|---|---|"]
    lines += [f"| {l['source']} {names[l['source']]} | {RELATIONS.get(l['relation'], l['relation'])} | {l['target']} {names[l['target']]} | "
              f"{l['rationale']} | {', '.join(l['pattern_ids'])} |" for l in onto["links"]]
    return lines + [""]


def main() -> None:
    data = json.loads(PATTERNS.read_text(encoding="utf-8"))
    onto = json.loads(MECHANISMS.read_text(encoding="utf-8")) if MECHANISMS.exists() else None
    m_of = {p: m["id"] for m in onto["mechanisms"] for p in m["pattern_ids"]} if onto else {}
    index = data["chain_index"]
    groups = data.get("source_groups", {})
    lines = [
        "# Knowledge — 판매 예측 인과 지식",
        "",
        "> 자동 생성 파일이다. `scripts/build_persona_knowledge.py`가 `data/evidence/report_reasoning/causal_patterns.json`에서 만든다. "
        "직접 고치지 말고 패턴을 다시 정리한 뒤 스크립트를 다시 실행한다.",
        "",
        f"- 생성: {data['generated_at']} · 추출 모델 {data['model']}",
        f"- 문서 {data['reports']}건 · 인과 chain {data['chains']}건 — "
        + " · ".join(f"{GROUPS[g]} 문서 {v['documents']}건/chain {v['chains']}건" for g, v in groups.items()),
        f"- 판단 규칙 {len(data['heuristics'])}개 · 인과 패턴 {len(data['patterns'])}개 · 패턴 미배정 chain {len(data['unassigned_chain_ids'])}건",
        "",
        "## 쓰는 법",
        "",
        "- 예측을 보정하거나 원인을 설명할 때마다 판단 규칙 `[H#]`이나 패턴 `[P#]`을 인용하고, 가능하면 그 시기의 chain id로 구체적인 근거를 단다.",
        "- 원인에서 판매까지의 경로는 메커니즘 `[M#]`과 메커니즘 연결을 따라 설명한다.",
        "- 규칙과 패턴은 과거 보고서에서 반복된 애널리스트의 인과 논리다. 맞다는 보장은 아니다. 백테스트 결과(`data/evidence/persona_backtest/summary.md`)로 얼마나 믿을지 정한다.",
        "- `대상`이 '시장 전체'인 근거(주로 미국 데이터 기관)는 현대차·기아에 그대로 옮기지 말고, 현대차·기아의 노출도(차종, 생산지, 파워트레인)를 따져 적용한다.",
        "- 개별 chain의 원문 인용·출처: `data/evidence/report_reasoning/causal_chains.csv` 또는 `GET /api/report-reasoning/{문서 id}` (chain id에서 마지막 `-번호`를 뺀 것이 문서 id).",
        "",
        "## 판단 규칙",
        "",
    ]
    for h in data["heuristics"]:
        members = [index[i] for i in h["chain_ids"] if i in index]
        dates = sorted(c["date"] for c in members)
        lines += [f"### {h['id']}. {h['rule']}", "",
                  f"근거 chain {len(members)}건 ({split(h.get('source_groups', {}), GROUPS)}) · {dates[0]} ~ {dates[-1]}", ""]
        lines += [cite(c) for c in examples(h["chain_ids"], index, 3)]
        lines.append("")

    if onto:
        lines += mechanism_lines(onto, {p["id"]: p for p in data["patterns"]})

    detailed = [p for p in data["patterns"] if p["stats"]["chains"] >= DETAIL_MIN]
    compact = [p for p in data["patterns"] if p["stats"]["chains"] < DETAIL_MIN]
    lines += ["## 인과 패턴 (근거 많은 순)", ""]
    for p in detailed:
        s = p["stats"]
        lines += [
            f"### {p['id']}. {p['name']} {ARROWS.get(p['typical_direction'], '')} `{p['driver']}`", "",
            *([f"- 메커니즘: {m_of[p['id']]}"] if p["id"] in m_of else []),
            f"- 경로: {p['causal_path']}",
            f"- 근거: chain {s['chains']}건 ({split(s.get('source_groups', {}), GROUPS)}) · 문서 {s['reports']}건 · 기관 {s['brokerages']}곳 · {s['first_date']} ~ {s['last_date']}",
            f"- 대상: {split(s.get('entities', {}), ENTITIES)}",
            "", p["description"], "",
        ]
        if p.get("variations"):
            lines += [f"_차이·반대 사례:_ {p['variations']}", ""]
        lines += [cite(c) for c in examples(p["chain_ids"], index, 3)]
        lines.append("")
    if compact:
        lines += ["## 근거가 적은 패턴 (chain 1~2건)", "", "사례 수준이다. 단독 근거로 쓰지 않는다.", "",
                  "| ID | 패턴 | 경로 | chain |", "|---|---|---|---|"]
        lines += [f"| {p['id']} | {p['name']} | {p['causal_path']} | {', '.join(f'`{i}`' for i in p['chain_ids'])} |" for p in compact]
        lines.append("")
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(data['heuristics'])} rules, {len(detailed)} detailed + {len(compact)} compact patterns")


if __name__ == "__main__":
    main()
