"""Everything the agent's ontology holds today, arranged by layer, plus checked edits to the hand-kept tables.

Layers:
  semantic  the ontology map (map.yaml): nodes (events, variables, sales components, targets) and edges
            with their properties and evidence; vehicles, markets, battery products and targets as tables
  kinetic   the map's actions (what the engine does on the map) and the dated events the edges read
  dynamic   stage 1-3 parts, sales coverage per target, backtest track record

Editable tables are the CSV files in data/ontology/. A save is refused when it would
leave a broken reference (e.g. a target whose model is not in models.csv).
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

import yaml

from app.agents import knowledge, onto_engine, ontology, persona, persona_backtest
from app.agents import report_reasoning as rr
from app.agents.report_research import PROJECT_ROOT

ONTOLOGY_DIR = PROJECT_ROOT / "data/ontology"
SKILLS_MD = persona.PERSONA_DIR / "skills.md"
MARKETS = {"US": "미국", "EU": "유럽 (독일 KBA 대리 지표 → 유럽 전체 환산)", "KR": "한국"}

TABLES: dict[str, dict[str, Any]] = {
    "targets": {"file": "targets.csv", "key": ["target"], "layer": "semantic", "title": "예측 대상",
                "required": ["target", "market", "role", "model", "label", "sales_file", "sales_key", "aliases"]},
    "models": {"file": "models.csv", "key": ["target"], "layer": "semantic", "title": "차종 속성",
               "required": ["target", "brand"]},
    "battery_supply": {"file": "battery_supply.csv", "key": ["target", "market"], "layer": "semantic", "title": "SK On 배터리 공급",
                       "required": ["target", "market", "battery_product", "supplier"]},
    "production": {"file": "production.csv", "key": ["model", "market", "valid_from"], "layer": "semantic", "title": "생산지 (시장·기간별)",
                   "required": ["model", "market", "plant", "country", "valid_from"]},
    "europe_scale": {"file": "europe_scale.csv", "key": ["scope"], "layer": "semantic", "title": "유럽 환산 계수 (독일 → 유럽, 브랜드별)",
                     "required": ["scope", "factor", "basis", "verified"]},
}


# --- tables ----------------------------------------------------------------------

def read_table(name: str) -> dict[str, Any]:
    spec = TABLES[name]
    path = ONTOLOGY_DIR / spec["file"]
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        rows = [{c: (r.get(c) or "").strip() for c in columns} for r in reader]
    return {"name": name, "title": spec["title"], "layer": spec["layer"], "file": f"data/ontology/{spec['file']}",
            "columns": columns, "key": spec["key"], "required": spec["required"], "rows": rows}


def _split(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"[;,]", value or "") if v.strip()]


def validate(tables: dict[str, list[dict[str, str]]]) -> list[dict[str, str]]:
    """Problems across all editable tables: missing fields, duplicate keys, broken references."""
    issues: list[dict[str, str]] = []

    def add(table: str, row: int | None, message: str, level: str = "error") -> None:
        issues.append({"table": table, "row": "" if row is None else str(row + 1), "level": level, "message": message})

    for name, rows in tables.items():
        spec, seen = TABLES[name], {}
        for i, r in enumerate(rows):
            for col in spec["required"]:
                if not r.get(col, "").strip():
                    add(name, i, f"'{col}' 값이 비어 있음")
            key = tuple(r.get(k, "") for k in spec["key"])
            if key in seen:
                add(name, i, f"{'/'.join(spec['key'])} {' / '.join(key)} 중복 ({seen[key] + 1}행과 같음)")
            seen.setdefault(key, i)

    models = {r["target"] for r in tables["models"]}
    patterns = json.loads(rr.PATTERNS_JSON.read_text(encoding="utf-8")) if rr.PATTERNS_JSON.exists() else {"patterns": [], "heuristics": []}
    known_p = {p["id"] for p in patterns["patterns"]}
    known_h = {h["id"] for h in patterns["heuristics"]}

    for i, r in enumerate(tables["targets"]):
        if r.get("market") and r["market"] not in MARKETS:
            add("targets", i, f"market '{r['market']}'은 {'/'.join(MARKETS)} 중 하나여야 함")
        if r.get("role") and r["role"] not in ("primary", "competitor"):
            add("targets", i, "role은 primary 또는 competitor")
        if r.get("model") and r["model"] not in models:
            add("targets", i, f"model '{r['model']}'이 차종 속성(models.csv)에 없음")
        for m in _split(r.get("competes_with", "")):
            if m not in models:
                add("targets", i, f"competes_with '{m}'이 차종 속성에 없음")
        if r.get("role") == "competitor" and not r.get("competes_with"):
            add("targets", i, "경쟁차는 competes_with(경쟁하는 주 대상 차종)가 필요함")
        if r.get("sales_file") and not (persona.SALES_DIR / r["sales_file"]).exists():
            add("targets", i, f"판매 파일 data/sales/{r['sales_file']}이 아직 없음", "warning")
        if r.get("aliases"):
            try:
                re.compile(r["aliases"])
            except re.error as exc:
                add("targets", i, f"aliases 정규식 오류: {exc}")
    for i, r in enumerate(tables["battery_supply"]):
        if r.get("target") and r["target"] not in models:
            add("battery_supply", i, f"target '{r['target']}'이 차종 속성에 없음")
        if r.get("market") and r["market"] not in MARKETS:
            add("battery_supply", i, f"market '{r['market']}'은 {'/'.join(MARKETS)} 중 하나여야 함")
    for i, r in enumerate(tables["production"]):
        if r.get("model") and r["model"] not in models:
            add("production", i, f"model '{r['model']}'이 차종 속성에 없음")
        if r.get("market") and r["market"] not in MARKETS:
            add("production", i, f"market '{r['market']}'은 {'/'.join(MARKETS)} 중 하나여야 함")
        for col in ("valid_from", "valid_to"):
            if r.get(col) and not re.fullmatch(r"\d{4}-\d{2}", r[col]):
                add("production", i, f"{col}은 YYYY-MM 형식")
        if r.get("country") and not re.fullmatch(r"[A-Z]{2}", r["country"]):
            add("production", i, "country는 두 글자 국가 코드 (KR, US, DE…)")
    return issues


def save_table(name: str, columns: list[str], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Write a table when the whole set stays valid; return the issues (nothing written if any is an error)."""
    tables = {n: read_table(n)["rows"] for n in TABLES}
    clean = [{c: str(r.get(c, "") or "").strip() for c in columns} for r in rows]
    tables[name] = [r for r in clean if any(r.values())]
    issues = validate(tables)
    if any(i["level"] == "error" for i in issues):
        return issues
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(tables[name])
    (ONTOLOGY_DIR / TABLES[name]["file"]).write_text(buffer.getvalue(), encoding="utf-8")
    if name == "targets":
        persona.reload_targets()
    return issues


# --- layers ------------------------------------------------------------------------

def _skills() -> list[dict[str, Any]]:
    """Skills from skills.md: '## N. 이름 (id)' with its trigger line and numbered steps."""
    text = SKILLS_MD.read_text(encoding="utf-8")
    skills = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        head = re.match(r"\d+\.\s*(.+?)\s*\(([\w-]+)\)", block)
        if not head:
            continue
        trigger = re.search(r"\*\*트리거\*\*:\s*(.+)", block)
        procedure = block.split("**절차**", 1)[1] if "**절차**" in block else ""
        procedure = re.split(r"\n\*\*", procedure, 1)[0]
        steps = [re.sub(r"\*\*|`", "", s).strip() for s in re.findall(r"^\d+\.\s+(.+)$", procedure, re.M)]
        checks = re.findall(r"^- \[ \]\s+(.+)$", block, re.M)
        skills.append({"id": head.group(2), "name": head.group(1), "trigger": trigger.group(1).strip() if trigger else "",
                       "steps": steps, "checks": checks})
    return skills


def _coverage(sales: dict[str, dict[str, int]]) -> list[dict[str, Any]]:
    out = []
    for r in persona.TARGET_ROWS:
        series = sales.get(r["target"], {})
        months = sorted(series)
        last12 = [series[m] for m in months[-12:]]
        out.append({"target": r["target"], "label": r["label"], "market": r["market"], "role": r["role"],
                    "source": "KBA FZ10 (독일 BEV 신규등록)" if r["sales_file"].startswith("de_kba") else "현대차·기아 IR (국내 판매)" if r["market"] == "KR" else "GoodCarBadCar",
                    "first": months[0] if months else None, "last": months[-1] if months else None, "months": len(months),
                    "avg12": round(sum(last12) / len(last12)) if last12 else None,
                    "recent": [{"month": m, "units": series[m]} for m in months[-24:]]})
    return out


def _backtest() -> dict[str, Any] | None:
    results = persona_backtest.cached_results()
    if results is None:
        return None
    current = set(persona.TARGETS)
    return {"generated_at": results.get("generated_at"), "model": results.get("model"), "cases": results["cases"],
            "cutoffs": [results["cutoffs"][0], results["cutoffs"][-1]], "horizon_months": results["horizon_months"],
            "summary": [{"method": persona_backtest.LABELS[m], **s} for m, s in results["summary"].items()],
            "covered_targets": sorted(t for t in results["by_target"] if t in current),
            "missing_targets": sorted(t for t in current if t not in results["by_target"])}


def _map_view(kb: dict, chains: list[dict]) -> dict[str, Any]:
    """The map with each edge's properties, evidence and how many targets it fired for in the latest stage 2 build."""
    from app.agents import onto_map
    m = onto_map.load()
    evidence = onto_map.attach_evidence(kb, chains)
    by_id = {c["id"]: c for c in chains}
    fired: dict[str, list[str]] = {}
    history = knowledge.history()
    latest = knowledge.load(history[0]["snapshot"]) if history else None
    if latest and latest.get("map_version"):
        for tid, t in latest["targets"].items():
            for v in t["rules"]:
                if v["status"] == "fired":
                    fired.setdefault(v["id"], []).append(tid)
    sales = kb["sales"]

    def node_count(n: dict) -> str:
        if n["kind"] == "variable" and n.get("series"):
            have = [k for k in kb["series"] if k[0] == n["series"]]
            last = max((max(v) for k, v in kb["series"].items() if k[0] == n["series"] and v), default=None)
            return f"{len(have)}개 시계열, 최신 {last}" if have else "데이터 없음"
        if n["kind"] == "event":
            etype = {"E_WAR": "conflict", "E_EVPOL": "policy_change", "E_EVPOL_END": "policy_end", "E_TARIFF": "tariff",
                     "E_DISRUPT": "supply_disruption"}.get(n["id"])
            return f"사건 {sum(1 for e in kb['events'] if e.get('type') == etype)}건" if etype else "판매 데이터에서 계산"
        if n["kind"] == "target":
            return f"{len(sales)}개 대상"
        return ""
    edges = []
    for e in m["edges"]:
        ev = evidence.get(e["id"], {})
        sample = sorted((by_id[i] for i in ev.get("direct", []) if i in by_id), key=lambda c: c["date"], reverse=True)[:3]
        edges.append({"id": e["id"], "source": e["source"], "target": e["target"], "kind": e["kind"], "sign": e["sign"], "lag": e.get("lag"),
                      "method": e["method"]["name"] if e["method"]["name"] != "combined" else " + ".join(p["name"] for p in e["method"]["parts"]),
                      "statement": e.get("statement", ""), "condition": e.get("condition", ""), "falsify": e.get("falsify", ""),
                      "exposure": e.get("exposure", ""), "chains": len(ev.get("chain_ids", [])), "direct": len(ev.get("direct", [])),
                      "patterns": ev.get("patterns", [])[:8], "mi_categories": ev.get("mi_categories", []),
                      "sample": [{"id": c["id"], "date": c["date"], "source": c["brokerage"], "claim": c["claim"]} for c in sample],
                      "fired": fired.get(e["id"], [])})
    return {"version": m.get("version"), "nodes": [{**{k: n.get(k) for k in ("id", "kind", "name", "data", "grade", "measure")},
                                                    "detail": node_count(n)} for n in m["nodes"]],
            "edges": edges, "actions": m["actions"], "built": bool(latest and latest.get("map_version")),
            "chains_total": len(chains), "chains_on_edges": len({i for v in evidence.values() for i in v["chain_ids"]})}


def catalog() -> dict[str, Any]:
    chains = rr._all_chains()
    tables = {n: read_table(n) for n in TABLES}
    sales = persona.load_sales()
    targets = tables["targets"]["rows"]
    kb = onto_engine.load_kb()
    mi = kb["mi"]
    production = onto_engine._csv(onto_engine.ONTO / "production.csv")
    events = kb["events"]
    view = _map_view(kb, chains)
    kinds = {"event": "사건 E", "variable": "변수 V", "component": "구성요소 C", "target": "대상 T"}
    semantic_types = [{"type": k, "label": label, "count": sum(1 for n in view["nodes"] if n["kind"] == k), "source": "data/ontology/map.yaml", "status": "built"}
                      for k, label in kinds.items()]
    semantic_types += [
        {"type": "Target", "label": "예측 대상 (차종 × 시장)", "count": len(targets), "source": "data/ontology/targets.csv", "status": "built"},
        {"type": "Vehicle", "label": "차종 속성", "count": len(tables["models"]["rows"]), "source": "data/ontology/models.csv", "status": "built"},
        {"type": "BatteryProduct", "label": "SK On 배터리 제품", "count": len({r["battery_product"] for r in tables["battery_supply"]["rows"]}),
         "source": "data/ontology/battery_supply.csv", "status": "built"},
        {"type": "Plant", "label": "생산 공장", "count": len({(r["plant"], r["country"]) for r in production}), "source": "data/ontology/production.csv", "status": "built"},
        {"type": "Event", "label": "사건 (edge가 읽는 날짜 있는 사건)", "count": len(events), "source": "data/ontology/kinetic/events.yaml", "status": "built"},
        {"type": "Evidence", "label": f"보고서 인과 chain (edge에 배정 {view['chains_on_edges']:,}건)", "count": len(chains), "source": "causal_chains.csv", "status": "built"},
        {"type": "MarketFact", "label": f"시장 정보 사실 (MI · A {mi['summary']['grades']['A']}/B {mi['summary']['grades']['B']}/C {mi['summary']['grades']['C']})",
         "count": mi["summary"]["used_facts"], "source": f"data/evidence/mi/{mi['folder']}", "status": "built" if mi["folder"] else "planned"},
        {"type": "Observation", "label": "시장·거시 관측값 (재고·인센티브·백오더는 합성)", "count": sum(len(v) for v in kb["series"].values()),
         "source": "data/signals/*.csv", "status": "built" if kb["series"] else "planned"},
    ]
    edge_kinds = {"effect": "효과 edge (크기가 판매에 전달됨)", "attribution": "귀속 edge (변수 변화의 원인, 크기 없음)", "compose": "합성 edge (판매 = 구성요소의 곱)"}
    link_types = [{"type": k, "label": label, "count": sum(1 for e in view["edges"] if e["kind"] == k), "status": "built"} for k, label in edge_kinds.items()]
    link_types += [
        {"type": "competes_with", "label": "경쟁 (대상 ↔ 대상)", "count": sum(len(_split(r["competes_with"])) for r in targets), "status": "built"},
        {"type": "uses_battery", "label": "배터리 탑재 (시장별)", "count": len(tables["battery_supply"]["rows"]), "status": "built"},
        {"type": "produced_at", "label": "생산지 (시장·기간별, 관세·차질 노출)", "count": len(production), "status": "built"},
    ]
    dynamic_parts = [
        {"name": "1단계 DLinear (차종별 PyTorch 모델)", "status": "built", "detail": "입력 5개: 차종·제조사 전체·제조사 EV·지역 전체·지역 EV. 두 에이전트의 공통 출발점"},
        {"name": "2단계 2차 지식 (온톨로지 지도의 edge로만 계산)", "status": "built" if view["built"] else "planned",
         "detail": (lambda h: f"최근 {h[0]['built_at'][:10]} · 기준월 {h[0]['cutoff']} · 브리핑 {h[0]['items']}건" if h else "아직 없음")(knowledge.history())},
        {"name": "3단계 종합 (DLinear + 지도 경로 + md 4개)", "status": "built", "detail": "구성요소별 합성: 시장 수요 × EV 비중 × 점유율 × 공급 × 판매일"},
        {"name": "판매 시계열", "status": "built", "detail": f"{len(sales)}개 대상, 미국 GoodCarBadCar · 유럽 KBA(유럽 전체로 환산)"},
        {"name": "시장 정보(MI) 입력", "status": "built" if mi["folder"] else "planned",
         "detail": f"{mi['folder']} · 문장 {mi['summary']['rows']:,} → 사실 {mi['summary']['facts']:,} (중복 {mi['summary']['duplicates_removed']} 제거)"},
        {"name": "판단 기록 (Decision log)", "status": "built", "detail": f"추론 ID별 답 {len(list(onto_engine.DECISIONS.glob('*.json')))}건 저장"},
    ]
    return {
        "as_of": " · ".join(f"{m} {c}" for m, c in sorted(onto_engine.market_cutoffs(kb).items())) if sales else None,
        "markets": MARKETS,
        "tables": tables,
        "issues": validate({n: t["rows"] for n, t in tables.items()}),
        "warnings": [],
        "map": view,
        "semantic": {"object_types": semantic_types, "link_types": link_types},
        "kinetic": {"actions": view["actions"], "events": [{k: e.get(k) for k in ("id", "type", "name", "market", "start", "end", "edges", "note")} for e in events]},
        "dynamic": {"parts": dynamic_parts, "coverage": _coverage(sales), "backtest": _backtest()},
    }
