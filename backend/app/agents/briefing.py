"""Briefing of a stage 2 build: short news articles about what the ontology map found that matters for sales.

Only significant knowledge becomes an article:
  - paths (effect edges) whose computed size for an SK On car is at least 2% (3-month average), grouped by market and
    edge, with the numbers the engine computed and where the change came from (attribution edges)
  - market information and news facts graded A or B that concern an SK On car itself (supply deals, recalls, launches,
    incentives, tariffs)
  - segment share changes of 5 percentage points or more
Selling days, synthetic inputs and paths without a size are left out. An LLM writes each group as a news item (headline
and two or three sentences); every number must come from the group's data, otherwise it is asked again and then the
group falls back to a template sentence. Articles are cached by their inputs, so the same build gives the same text.
No DLinear numbers.
"""

from __future__ import annotations

from statistics import mean
from typing import Any

from app.agents import europe
from app.agents.persona import shift

SECTIONS = [("market", "시장 공통 동인"), ("car", "차종별 전망"), ("history", "과거 변곡점의 원인"), ("competition", "경쟁 구도")]
MARKET = {"US": "미국", "EU": "유럽", "KR": "한국"}
COMP = {"C_MARKET": "시장 신차 수요", "C_EVSHARE": "EV 비중", "C_SHARE": "EV 안 점유율", "C_SUPPLY": "공급", "T": "판매량(판매일 보정)"}
ARROW = {"up": "▲", "down": "▼", "mixed": "◆", "neutral": "–", None: "·"}
X = {"yoy_pct": "전년 대비", "diff_12": "12개월 전보다", "level_minus_norm": "기준 대비"}


def _name(t: dict) -> str:
    return t["label"].split(" (")[0]


def _pct(a: float | None, b: float | None) -> float | None:
    return round((a / b - 1) * 100, 1) if a is not None and b else None


def _fmt_pct(x: float | None) -> str:
    return "—" if x is None else f"{x:+.1f}%"


def _item(section: str, importance: int, t: dict | None, headline: str, body: str, numbers: dict | None = None,
          rules: list[str] | None = None, evidence: list[dict] | None = None, market: str | None = None) -> dict[str, Any]:
    return {"section": section, "importance": importance, "market": t["market"] if t else market,
            "target": t["target"] if t else None, "label": t["label"] if t else None, "role": t["role"] if t else None,
            "headline": headline, "body": body, "numbers": numbers or {}, "rules": rules or [], "evidence": evidence or []}


def _avg3(s: dict, months: list[str]) -> float:
    return round(sum(s["measured"]["by_month"].get(m, 0) for m in months[:3]) / 3, 1)


def _upstream(s: dict) -> str:
    return "; ".join(u["detail"].replace(" — 이 변화의 원인으로 귀속", "") for u in s.get("upstream", []) if not u.get("synthetic"))


def _sentence(s: dict, months: list[str]) -> str:
    """One edge in words, with the numbers the engine computed."""
    src, comp = s["name"].split(" → ")[0], COMP.get(s["component"], s["component"])
    d = s.get("driver")
    if d:
        unit = "%" if d["transform"] == "yoy_pct" else ""
        head = f"{src} {d['last']} {X.get(d['transform'], '')} {d['x_now']:+.1f}{unit} (평소 대비 {d['z']:+.1f}σ)"
        if d["b"] is None:
            tail = "과거 관계를 추정할 데이터가 부족해 크기 없음"
        elif d["wrong_sign"]:
            tail = f"과거 데이터에서 관계가 가설과 반대(상관 {d['r']:+.2f})라 크기 0"
        else:
            tail = (f"아직 판매에 반영되지 않은 변화 {d['step']:+.1f}{unit} → {comp} {d['size']:+.1f}% "
                    f"(과거 탄력성 {d['b']:+.2f}, n={d['n']}, 상관 {d['r']:+.2f}; 전년 대비 기여 {d['yoy_part']:+.1f}%는 이미 실적에 반영)")
        text = f"{head}. {tail}."
    elif s.get("per_month"):
        vals = [f"{m} {v:+.1f}%" for m, v in s["measured"]["by_month"].items() if v]
        text = f"판매일 차이로 월별 보정: {', '.join(vals[:6])}{' …' if len(vals) > 6 else ''}."
    elif s.get("mi_score") and not s["measured"]["available"]:
        sc = s["mi_score"]
        top = (s.get("mi_facts") or [{}])[0]
        text = (f"향후 12개월 관련 사실 {sc['up'] + sc['down']}건(상승 {sc['up']} · 하강 {sc['down']}, 등급 A{sc['grades']['A']}·B{sc['grades']['B']}·C{sc['grades']['C']}). "
                f"크기는 3단계에서 애널리스트·기사 수치로 판단. 대표 [{top.get('grade', '')}] {top.get('text', '')}")
    else:
        avg = _avg3(s, months)
        text = f"{s['cause'][:260]}" + (f" → {comp} 향후 3개월 평균 {avg:+.1f}%" if avg else "")
    up = _upstream(s)
    return text + (f" 원인: {up}." if up else "")


def _short(name: str) -> str:
    return name.split(" (")[0].strip()


def _j(word: str, pair: str) -> str:
    """Korean particle by the last syllable's final consonant: pair '이가', '을를', '은는', '으로로'."""
    ch = word.strip()[-1] if word.strip() else ""
    has = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    if pair == "으로로":
        return word + ("으로" if has and (ord(ch) - 0xAC00) % 28 != 8 else "로")
    return word + (pair[0] if has else pair[1])


def _label(s: dict, months: list[str]) -> str:
    """Short name of a path for a sentence (a supply disruption with a positive size is the recovery after it)."""
    if s["edge"] == "E_DISRUPT>C_SUPPLY" and _avg3(s, months) > 0:
        return "생산 차질 후 공급 정상화"
    return _short(s["name"].split(" → ")[0])


def _cause_label(c: dict) -> str:
    text = c["text"]
    if c["type"] == "event":
        return _short(text.split(" — ")[0])
    if c["type"] == "edge":
        return text.split(" 급변")[0] + " 급변"
    if c["type"] == "launch":
        return "출시 초기 램프업"
    return ""


CARS = [("IONIQ5", "아이오닉 5", ["Hyundai_Ioniq5", "Hyundai_Ioniq5_EU"]), ("IONIQ9", "아이오닉 9", ["Hyundai_Ioniq9", "Hyundai_Ioniq9_EU"]),
        ("EV6", "EV6", ["Kia_EV6", "Kia_EV6_EU"]), ("EV9", "EV9", ["Kia_EV9", "Kia_EV9_EU"]), ("PUMA", "Ford Puma Gen-E", ["Ford_Puma_EU"])]
HORIZONS = [("N+3", 0, 3), ("N+6", 3, 6), ("N+12", 6, 12)]
MIN_EFFECT = 2.0  # % average over the horizon's months

ARTICLE_PROMPT = """당신은 자동차 산업 담당 기자다. 아래는 EV 판매 예측 온톨로지가 한 차종에 대해 계산한 지식 묶음(pack)이며,
판매 시점 구간(N+3, N+6, N+12)별로 나뉘어 있다. N은 실적 기준월이다.
구간마다 그 구간 판매에 영향을 주는 지식을 짧은 기사 항목으로 써라.
- 항목마다 제목 한 줄과 본문 1~2문장. 신문 기사처럼 쉽고 간결하게, 핵심(무엇이, 왜, 얼마나, 어느 시장) 먼저.
- 계산된 효과(effect_pct가 있는 pack), 점유율(segment_share), 지원 자격(eligibility) pack은 모두 반드시 다룬다(pack_ids에 넣는다).
- 크기 없이 방향과 근거 사실(facts)만 있는 pack은 근거가 판매에 의미 있을 때만 쓴다. 크기를 지어내지 않는다.
- 사실(fact) pack은 판매에 의미 있는(major) 것만 쓴다: 공급 계약·플릿 물량, 생산 개시·중단·증산, 리콜·판매 중지, 가격 인하·대규모 할인·리스 조건,
  보조금 자격, 관세, 직접 경쟁하는 신차 출시·가격, 판매 전략 변경. 트림·색상·디자인 추가, 시승기·수상, 홍보성 행사, 사소한 사양 변경은 쓰지 않는다.
- 사실이 영향을 주는 시점이 문장에 명시돼 있으면(예: '2027년 봄 출시') 그 시점이 속한 구간(N+3/N+6/N+12)에 둔다. 각 구간의 달은 months를 본다.
- 같은 주제의 pack은 한 항목으로 합쳐도 된다.
- 숫자는 pack에 있는 값만 쓴다. 새 숫자를 만들지 않는다. 효과(%)는 '그 구간의 평균 판매 영향'이다.
- edge id, 'C_EVSHARE' 같은 코드, '지도'·'온톨로지' 같은 내부 용어는 쓰지 않는다.
- 여러 언론이 보도한 공급 계약·플릿(로보택시 등) 물량, 생산 개시·중단, 리콜·판매 중지, 할인·가격 변경은 수치가 없어도 중요하다.
- ev_demand_capture pack: EV 수요(지역 BEV 판매)가 늘었을 때 그 증가분을 이 차종과 경쟁차가 각각 얼마나 가져갔는지다. 'EV 수요가 늘었는데 누가 가져갔나'를
  제목에 분명히 쓴다(예: 경쟁차 이름과 증가분 몫, 이 차종 점유율 변화).
- seasonal pack: 달마다 평소 판매 수준이 다른 이유(판매일이 적다, 연말 효과, 분기말 효과, 비수기)다. "계절 보정: 11월은 판매일이 적고,
  12월은 연말 효과, 1월은 비수기다"처럼 달 순서대로 쓴다.
- new_car_demand pack: 시장 전체 신차 수요가 줄고 있는지와 물가·소비자 심리·실업·금리 같은 거시 요인이 수요를 얼마나 누르거나 받치는지다.
  실제 등록 추세와 거시 압력이 다르면 그 차이를 쓴다.
- market: US(미국) / EU(유럽) / KR(한국)."""


def _schema():
    from app.agents import report_reasoning as rr
    item = rr._object({"headline": {"type": "string"}, "body": {"type": "string"}, "market": {"type": "string", "enum": ["US", "EU", "KR"]},
                       "pack_ids": {"type": "array", "items": {"type": "string"}}})
    return rr._object({"horizons": {"type": "array", "items": rr._object({
        "horizon": {"type": "string", "enum": ["N+3", "N+6", "N+12"]}, "items": {"type": "array", "items": item}})}})


def _window_avg(s: dict, months: list[str]) -> float:
    return round(sum(s["measured"]["by_month"].get(m, 0) for m in months) / len(months), 1) if months else 0.0


def _car_packs(k: dict[str, Any], ids: list[str]) -> dict[str, list[dict]]:
    """Significant knowledge of one car, by horizon: paths of at least 2% in the horizon, A/B facts about the car
    by the horizon they start in, large segment share changes (N+3)."""
    out: dict[str, list[dict]] = {h: [] for h, _, _ in HORIZONS}
    n = 0
    for tid in ids:
        t = k["targets"].get(tid)
        if not t:
            continue
        fm = t["forecast_months"]
        for h, a, b in HORIZONS:
            span = fm[a:b]
            for s in t["signals"]:
                if s["edge"] in ("V_DAYS>T", "C_EVSHARE>C_SHARE", "V_SEASON>T") or s.get("synthetic") or not s["measured"]["available"]:
                    continue
                avg = _window_avg(s, span)
                if abs(avg) < MIN_EFFECT:
                    continue
                d = s.get("driver") or {}
                n += 1
                out[h].append({"id": f"P{n}", "edge": s["edge"], "market": t["market"], "months": f"{span[0]}–{span[-1]}", "cause": _label(s, fm),
                               "affects": COMP.get(s["component"], s["component"]), "effect_pct": avg,
                               "upstream": [_short(u["detail"].replace(" — 이 변화의 원인으로 귀속", "")) for u in s.get("upstream", []) if not u.get("synthetic")][:1],
                               "driver": {k_: (round(v, 2) if isinstance(v, float) else v) for k_, v in d.items() if k_ in ("last", "x_now", "step", "b", "n")} if d else {},
                               "detail": "" if d else s["cause"][:240]})
        # car-specific edges the map fired without a size: the support gap against rivals (always), and edges resting on
        # strong market information (net graded score of 4 or more), with their two strongest facts
        for s in t["signals"]:
            if s.get("scope") != "car" or s["measured"]["available"] or s.get("synthetic"):
                continue
            if s["edge"] == "V_ELIG>C_SHARE":
                n += 1
                out["N+3"].append({"id": f"P{n}", "market": t["market"], "eligibility": s["cause"][:220], "direction": s["direction"], "must": True})
            elif s.get("mi_score") and abs(s["mi_score"]["net"]) >= 4:
                n += 1
                out["N+3"].append({"id": f"P{n}", "market": t["market"], "cause": _label(s, fm), "affects": COMP.get(s["component"], s["component"]),
                                   "direction": s["direction"], "facts": [f"[{x['grade']}] {x['text']}" for x in (s.get("mi_facts") or [])[:2]]})
        # who took the EV demand change (C_EVSHARE>C_SHARE), and whether new-car demand is falling (C_MARKET): always
        pk = t.get("map") or {}
        cap = pk.get("capture") or {}
        if cap.get("region_pct") is not None and abs(cap["region_pct"]) >= 5:
            sig = next((x for x in t["signals"] if x["edge"] == "C_EVSHARE>C_SHARE"), None)
            n += 1
            out["N+3"].append({"id": f"P{n}", "market": t["market"], "must": True, "ev_demand_capture": {
                k_: cap[k_] for k_ in ("area", "period", "base_text", "region_base", "region_recent", "region_pct", "own_base", "own_recent",
                                       "own_fair", "share_base", "share_recent", "share_last", "last", "own_capture_pct", "lost_units", "gainers")},
                "verdict": cap.get("verdict") or "점유율 유지",
                **({"effect_pct": _window_avg(sig, fm[0:3]), "months": f"{fm[0]}–{fm[2]}"} if sig and sig["measured"]["available"] else {})})
        sea = next((x for x in t["signals"] if x["edge"] == "V_SEASON>T" and x.get("seasonal")), None)
        if sea:
            for h, a, b in HORIZONS:
                span = [m for m in fm[a:b] if m in sea["seasonal"]]
                if span:
                    n += 1
                    out[h].append({"id": f"P{n}", "edge": "V_SEASON>T", "market": t["market"], "must": True,
                                   "seasonal": [{"month": m, **{k: sea["seasonal"][m][k] for k in ("label", "effect_pct", "days")}} for m in span]})
        dm = pk.get("demand") or {}
        if dm.get("actual_by_month"):
            n += 1
            out["N+3"].append({"id": f"P{n}", "market": t["market"], "must": True, "new_car_demand": {
                "actual_yoy_by_month": dm["actual_by_month"], "actual_avg_yoy": dm["actual_avg"], "trend": dm["trend"],
                "macro_pressure_yoy": dm["macro_yoy"],
                "drags": [{"name": x["name"], "value": round(x["raw_now"], 2), "change": x["x_now"], "yoy_pct": x["yoy_part"]} for x in dm["drag"]],
                "supports": [{"name": x["name"], "value": round(x["raw_now"], 2), "change": x["x_now"], "yoy_pct": x["yoy_part"]} for x in dm["lift"]]}})
        seen = set()  # facts reach the briefing only through a map edge that fired on them (the same signals stage 3 weighs)
        for s_, f in ((s, x) for s in t["signals"] for x in (s.get("mi_facts") or [])):
            if f["grade"] not in ("A", "B") or f["direction"] not in ("up", "down") or f.get("label") in ("EV 시장 공통", "EV 배터리") or f["id"] in seen:
                continue
            seen.add(f["id"])
            start = max(f["from"] or fm[0], fm[0])
            h = next((h for h, a, b in HORIZONS if fm[a] <= start <= fm[b - 1]), None)
            if not h:
                continue
            n += 1
            out[h].append({"id": f"P{n}", "edge": s_["edge"], "market": t["market"], "fact": f["text"], "grade": f["grade"], "direction": f["direction"],
                           "reported_by_outlets": f.get("outlets", 1), "starts": f["from"]})
        sg = t.get("segment")
        if sg and abs(sg["share_now"] - sg["share_then"]) >= 5:
            n += 1
            out["N+3"].append({"id": f"P{n}", "market": t["market"], "segment_share": {"year_ago_pct": sg["share_then"], "now_pct": sg["share_now"],
                                                                                      "segment_yoy_pct": sg["segment_yoy"]}})
    return out


def _numbers(text: str) -> set[str]:
    import re
    return {n.replace(",", "").lstrip("+-") for n in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", text)}


def _template(p: dict) -> dict:
    if "cause" in p and "effect_pct" not in p:  # an edge resting on facts, without a size
        word = {"up": "상승", "down": "하락"}.get(p.get("direction"), "영향")
        return {"headline": f"{p['cause']} — {p['affects']} {word} 요인(규모 미공개)", "body": " / ".join(p.get("facts", [])),
                "market": p["market"], "pack_ids": [p["id"]]}
    if "cause" in p:
        return {"headline": f"{p['cause']}, {p['affects']} {p['effect_pct']:+.1f}%", "body": f"{p['months']} 평균 판매 영향.", "market": p["market"], "pack_ids": [p["id"]]}
    if "eligibility" in p:
        return {"headline": "경쟁차 대비 구매 지원 자격 차이", "body": p["eligibility"] + ".", "market": p["market"], "pack_ids": [p["id"]]}
    if "fact" in p:
        return {"headline": p["fact"][:60], "body": p["fact"], "market": p["market"], "pack_ids": [p["id"]]}
    if "ev_demand_capture" in p:
        c = p["ev_demand_capture"]
        g = ", ".join(f"{x['label']} {x['share_of_gain']:.0f}%" for x in c["gainers"] if x.get("share_of_gain") is not None)
        return {"headline": f"EV 판매 {c['region_pct']:+.0f}% — " + (f"이 차종은 {p['verdict']}" if "이상" in p["verdict"] or "유지" in p["verdict"] else p["verdict"]),
                "body": f"{c['area']} BEV 월평균 {c['region_base']:,}→{c['region_recent']:,}대({c['period']}). 이 차종 점유율 {c['share_base']}%→{c['share_last']}%({c['last']})"
                        + (f"; 증가분 몫: {g}" if g else "") + (f". {p['months']} 평균 판매 영향 {p['effect_pct']:+.1f}%" if "effect_pct" in p else "") + ".",
                "market": p["market"], "pack_ids": [p["id"]]}
    if "seasonal" in p:
        ms = p["seasonal"]
        return {"headline": "계절 보정: " + ", ".join(f"{int(x['month'][5:])}월 {x['label']}" for x in ms),
                "body": "최근 3개월 대비 달별 평소 수준: " + ", ".join(f"{x['month']} {x['effect_pct']:+.1f}%" for x in ms) + ".",
                "market": p["market"], "pack_ids": [p["id"]]}
    if "new_car_demand" in p:
        d = p["new_car_demand"]
        drags = "; ".join(f"{x['name']} {x['yoy_pct']:+.1f}%" for x in d["drags"])
        return {"headline": f"신차 수요 {d['trend']} (최근 3개월 전년 대비 평균 {d['actual_avg_yoy']:+.1f}%)",
                "body": f"거시 요인의 수요 압력 {d['macro_pressure_yoy']:+.1f}%" + (f" — {drags}" if drags else "") + ".",
                "market": p["market"], "pack_ids": [p["id"]]}
    sg = p["segment_share"]
    return {"headline": f"세그먼트 점유율 {sg['year_ago_pct']}% → {sg['now_pct']}%", "body": "", "market": p["market"], "pack_ids": [p["id"]]}


def _write(car: str, packs: dict[str, list[dict]], months: dict[str, str]) -> dict[str, list[dict]]:
    """LLM writes the car's items per horizon; numbers checked; any pack left out gets a template item."""
    import asyncio
    import hashlib
    import json
    from app.agents import onto_engine as E
    from app.agents import report_reasoning as rr
    payload = json.dumps({"car": car, "horizons": packs, "months": months}, ensure_ascii=False, sort_keys=True)
    cache = E.ONTO / "dynamic/briefing_cache"
    path = cache / (hashlib.sha256((payload + ARTICLE_PROMPT).encode()).hexdigest()[:16] + ".json")
    legacy = cache / (hashlib.sha256((payload + ARTICLE_PROMPT + rr.model_name()).encode()).hexdigest()[:16] + ".json")
    if not path.exists() and legacy.exists():  # stored before the key dropped the model name
        path = legacy
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    allowed = _numbers(payload) | {str(i) for i in range(0, 13)} | {str(y) for y in range(2020, 2031)}
    allowed |= {f"{float(x):.1f}" for x in list(allowed) if x.replace(".", "").isdigit()}
    result: dict[str, list[dict]] = {h: [] for h, _, _ in HORIZONS}
    if rr.is_configured() and any(packs.values()):
        async def call(extra: str = "") -> list[dict]:
            from app.agents import llm
            return (await llm.json_call(ARTICLE_PROMPT, payload + extra, "horizons", _schema()))["horizons"]
        for attempt in range(2):
            try:
                got = asyncio.run(call("" if attempt == 0 else "\n\n주의: 앞 답에 pack에 없는 숫자가 있었다. pack의 숫자만 써라."))
            except Exception:  # noqa: BLE001
                got = []
            bad = False
            result = {h: [] for h, _, _ in HORIZONS}
            for hz in got:
                for it in hz["items"]:
                    if _numbers(it["headline"] + " " + it["body"]) <= allowed:
                        result.setdefault(hz["horizon"], []).append(it)
                    else:
                        bad = True
            if not bad:
                break
    used = {i for items in result.values() for it in items for i in it["pack_ids"]}
    for h, ps in packs.items():  # every computed effect and share change must be covered; facts only if judged major
        result[h] = result.get(h, []) + [_template(p) for p in ps if p["id"] not in used and ("effect_pct" in p or "segment_share" in p or p.get("must"))]
    cache.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def make(k: dict[str, Any], prev: dict[str, Any] | None) -> dict[str, Any]:
    """Per SK On car and horizon (N+3, N+6, N+12): every significant piece of knowledge, written as short news items."""
    items: list[dict[str, Any]] = []
    sections = []
    for code, name, ids in CARS:
        packs = _car_packs(k, ids)
        if not any(packs.values()):
            continue
        fm = next((k["targets"][i]["forecast_months"] for i in ids if i in k["targets"]), [])
        sections.append({"id": code, "title": name, "horizons": [{"id": h, "months": f"{fm[a]}–{fm[b - 1]}" if len(fm) >= b else ""} for h, a, b in HORIZONS]})
        written = _write(name, packs, {h["id"]: h["months"] for h in sections[-1]["horizons"]})
        for h, _, _ in HORIZONS:
            for it in written.get(h, []):
                items.append({"section": code, "horizon": h, "importance": 2, "market": it["market"], "target": None, "label": name,
                              "role": "primary", "headline": it["headline"], "body": it["body"], "numbers": {"packs": it["pack_ids"]},
                              "rules": [], "evidence": []})
    for i, it in enumerate(items, 1):
        it["id"] = f"B{i}"
    return {"sections": sections, "summary": {"items": len(items), "cars": len(sections), "cutoff": k["cutoff"]}, "items": items}
