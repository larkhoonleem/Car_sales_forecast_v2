"""Market-information (MI) facts: input to stage 2 from the refined MI sentence files.

Source: data/evidence/mi/<date>/MI_SENTENCES_*.jsonl (one self-contained sentence per line, made by the
MI ledger pipeline; see the folder's 00_README.md). The newest folder is used. All trust grades
(A, B, C) are used and every fact carries its grade; nothing is filtered except duplicates.

Duplicates: a fact is the same when its market, ledger observation ids and source quote are the same,
whatever the wording (the same fact appears in several PGM files, sometimes paraphrased). One record
is kept per fact: the sentence of the best-graded copy, every source, and for each target the direction
from the best-graded copy that names that target.

Targets: a sentence's `target` is mapped to the agent's targets in its market:
  a model name             that model's target
  "경쟁:X"                  the primaries the file covers (direction as given) and X's target if it is one
                            (direction reversed: a fact that hurts the primary against X helps X)
  "EV 시장 공통"            every target in the market
  "자사 브랜드 EV"          the file's primaries of the brand named in the sentence (all of them if none)
  "EV 배터리"               none (kept as battery context)
Markets: NA → US, EU → EU, KR stored but unused (Korea is out of scope for now).

Sentences that report a model's own monthly sales are marked kind="actual": they are checked against
the sales data and are not used as causes.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
MI_DIR = ROOT / "data/evidence/mi"
MARKET = {"NA": "US", "EU": "EU", "KR": "KR"}
GRADE_W = {"A": 3, "B": 2, "C": 1}
DIRECTION = {"UP": "up", "DOWN": "down", "NEUTRAL": "neutral"}
MODEL_NAMES = {
    "IONIQ 5": "Hyundai_Ioniq5", "EV6": "Kia_EV6", "IONIQ 9": "Hyundai_Ioniq9", "EV9": "Kia_EV9",
    "Ford Puma Gen-E": "Ford_Puma", "Tesla Model Y": "Tesla_ModelY", "Ford Mustang Mach-E": "Ford_MustangMachE",
    "Rivian R1S": "Rivian_R1S", "Škoda Enyaq": "Skoda_Enyaq", "Skoda Enyaq": "Skoda_Enyaq", "Kia EV3": "Kia_EV3",
    "Volvo EX30": "Volvo_EX30", "Toyota bZ4X": "Toyota_bZ4X",
}
# Primary models each PGM file covers (SK On battery product x market)
FILE_MODELS = {
    ("NE-PE", "EU"): ["Hyundai_Ioniq5", "Kia_EV6"], ("NE-PE", "KR"): ["Hyundai_Ioniq5", "Kia_EV6"],
    ("MV/ME", "EU"): ["Hyundai_Ioniq9", "Kia_EV9"], ("MV/ME", "KR"): ["Hyundai_Ioniq9", "Kia_EV9"],
    ("MV/ME_US", "NA"): ["Hyundai_Ioniq5", "Kia_EV6", "Hyundai_Ioniq9", "Kia_EV9"],
    ("BEV-M", "EU"): ["Ford_Puma"],
}
BRAND_WORDS = {"Hyundai": r"현대|Hyundai|HMA|제네시스", "Kia": r"기아|Kia", "Ford": r"포드|Ford"}
ACTUAL = re.compile(r"판매.*?\d[\d,]*\s*대|\d[\d,]*\s*대.*?판매")


NEWS_DIR = ROOT / "data/evidence/news"


def folder() -> Path | None:
    dirs = sorted(p for p in MI_DIR.glob("*") if p.is_dir() and list(p.glob("*.jsonl"))) if MI_DIR.exists() else []
    return dirs[-1] if dirs else None


def news_folder() -> Path | None:
    """Newest news run (news.py): its NEWS_SENTENCES file has the MI sentence format."""
    dirs = sorted(p for p in NEWS_DIR.glob("20*") if p.is_dir() and list(p.glob("NEWS_SENTENCES_*.jsonl"))) if NEWS_DIR.exists() else []
    return dirs[-1] if dirs else None


def files() -> list[Path]:
    f, n = folder(), news_folder()
    return (sorted(f.glob("*.jsonl")) if f else []) + (sorted(n.glob("NEWS_SENTENCES_*.jsonl")) if n else [])


def _span(text: str | None, end: bool) -> str | None:
    """'2026-09-21' / '2026-09' / '2026-Q3' / '2026-H2' / '2026' → first (or last) month of that period."""
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", text):
        return text[:7]
    m = re.fullmatch(r"(\d{4})-([QH])(\d)", text)
    if m:
        y, kind, n = m.group(1), m.group(2), int(m.group(3))
        first, length = ((n - 1) * 3 + 1, 3) if kind == "Q" else ((n - 1) * 6 + 1, 6)
        return f"{y}-{(first + length - 1 if end else first):02d}"
    if re.fullmatch(r"\d{4}", text):
        return f"{text}-{12 if end else 1:02d}"
    return None


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text).lower()


def _map(row: dict, targets: list[dict], models: dict) -> dict[str, str | None]:
    """{target id: direction} for one sentence."""
    market = MARKET[row["market"]]
    in_market = [t for t in targets if t["market"] == market]
    by_model = {t["model"]: t for t in in_market}
    primaries = [by_model[m] for m in FILE_MODELS.get((row["pgm"], row["market"]), []) if m in by_model]
    direction = DIRECTION.get(row.get("direction") or "")
    label = re.sub(r"\s+", " ", row["target"].replace("EV시장", "EV 시장")).strip()
    out: dict[str, str | None] = {}
    if label == "EV 시장 공통":
        out = {t["target"]: direction for t in in_market}
    elif label == "자사 브랜드 EV":
        named = [t for t in primaries if re.search(BRAND_WORDS.get(models.get(t["model"], {}).get("brand", ""), "^$"), row["text"])]
        out = {t["target"]: direction for t in (named or primaries)}
    elif label.startswith("경쟁:"):
        rival = MODEL_NAMES.get(label.split(":", 1)[1].strip())
        named = [t for t in primaries if re.search(t["aliases"], row["text"], re.I)]
        out = {t["target"]: direction for t in (named or primaries)}
        if rival in by_model and by_model[rival]["target"] not in out:
            out[by_model[rival]["target"]] = {"up": "down", "down": "up"}.get(direction or "", direction)
    elif label in MODEL_NAMES and MODEL_NAMES[label] in by_model:
        out = {by_model[MODEL_NAMES[label]]["target"]: direction}
    return out


@lru_cache(maxsize=2)
def _load(signature: str, targets_json: str, models_json: str) -> dict[str, Any]:
    targets, models = json.loads(targets_json), json.loads(models_json)
    rows = []
    for order, path in enumerate(files()):
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if line.strip():
                rows.append({**json.loads(line), "_file": path.name, "_order": (order, line_no)})
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        ev = r.get("evidence") or {}
        key = (r["market"], tuple(sorted(ev.get("obs_ids") or [])), ev.get("quote") or "")
        if not key[1] and not key[2]:
            key = (r["market"], (), _norm(r["text"]))
        groups.setdefault(key, []).append(r)
    facts = []
    for key, members in groups.items():
        members.sort(key=lambda r: (r["trust"]["level"], r["evidence"].get("link") != "직접 근거", r["_order"]))
        best = members[0]
        directions: dict[str, str | None] = {}
        for r in members:  # best-graded copy first: it decides each target's direction
            for tid, d in _map(r, targets, models).items():
                if tid not in directions or (directions[tid] is None and d is not None):
                    directions[tid] = d
        eff = best.get("effective") or {}
        start = _span(eff.get("from"), False) or _span(best.get("as_of"), False)
        end = _span(eff.get("to"), True) if eff.get("from") else _span(best.get("as_of"), True)
        own = [t for t in targets if t["target"] in directions and len(directions) == 1 and best["category"] == 5]
        kind = "actual" if own and ACTUAL.search(best["text"]) and re.search(r"\d{4}년\s*\d{1,2}월", best["text"]) else "fact"
        sources = []
        for r in members:
            s = r["source"]
            item = {"org": s.get("org"), "date": s.get("date"), "url": s.get("url"), "grade": r["trust"]["level"]}
            if item not in sources:
                sources.append(item)
        facts.append({
            "id": "MI-" + hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:8],
            "market": MARKET[best["market"]], "category": best["category"], "category_name": best["category_name"],
            "text": best["text"], "grade": best["trust"]["level"], "tier": best["trust"]["tier"],
            "status": best["trust"].get("status"), "confirmed": any(r.get("confirmed") for r in members),
            "origin": best["origin"], "link": best["evidence"].get("link"), "quote": best["evidence"].get("quote") or "",
            "as_of": best.get("as_of"), "from": start, "to": end, "effective_basis": eff.get("basis"),
            "published": best["source"].get("date"), "source": best["source"], "sources": sources,
            "pgm": sorted({r["pgm"] for r in members}), "copies": len(members), "kind": kind,
            "outlets": max(int(r["trust"].get("sources") or 1) for r in members),
            "label": best["target"], "targets": directions,
        })
    facts.sort(key=lambda f: (f["market"], f["published"] or "", f["id"]))
    used = [f for f in facts if f["market"] in ("US", "EU")]
    grades = {g: sum(1 for f in used if f["grade"] == g) for g in "ABC"}
    nf = news_folder()
    return {
        "folder": folder().name if folder() else None, "news_folder": nf.name if nf else None, "files": [p.name for p in files()],
        "rows": len(rows), "facts": facts,
        "summary": {"rows": len(rows), "facts": len(facts), "duplicates_removed": len(rows) - len(facts),
                    "used_markets": ["US", "EU"], "used_facts": len(used), "grades": grades,
                    "unused_kr": sum(1 for f in facts if f["market"] == "KR"),
                    "news_facts": sum(1 for f in used if f["origin"] == "news"),
                    "latest_published": max((f["published"] for f in used if f["published"]), default=None)},
    }


def signature() -> str:
    digest = hashlib.sha256()
    for p in files():
        digest.update(p.name.encode() + p.read_bytes())
    return digest.hexdigest()[:12]


def load(targets: list[dict], models: dict) -> dict[str, Any]:
    slim = [{k: t[k] for k in ("target", "market", "model", "aliases")} for t in targets]
    return _load(signature(), json.dumps(slim, ensure_ascii=False, sort_keys=True),
                 json.dumps({k: {"brand": v.get("brand")} for k, v in models.items()}, ensure_ascii=False, sort_keys=True))


def for_target(mi: dict, target: str) -> list[dict]:
    return [f for f in mi["facts"] if target in f["targets"]]


def as_chain(f: dict) -> dict[str, Any]:
    """A fact in the shape of a report chain, so analyst_figures can read its figures like a report's."""
    return {"id": f["id"], "date": f["published"] or "", "brokerage": f"{f['source'].get('org')} (MI {f['grade']})",
            "entity": "industry", "region": {"US": "미국", "EU": "유럽", "KR": "한국"}[f["market"]],
            "claim": f["text"], "quote": f["quote"], "mechanism": f["category_name"], "source_url": f["source"].get("url") or "",
            "direction": None, "grade": f["grade"], "mi": True}


# --- stage 2 helpers ---------------------------------------------------------------------------------

ARROW = {"up": "▲", "down": "▼", "mixed": "◆", "neutral": "–"}
MONTHLY = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(?:한 달\s*)?(?:미국\s*)?(?:판매량?[이가은는]?|미국에서\s*\S+\s*[을를])\s*([\d,]+)\s*대")


def _shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    k = y * 12 + m - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def forward(kb: dict, t: dict, categories: list[int], cutoff: str, window: list[str], topics: str | None = None,
            exclude: str | None = None, own_only: bool = False) -> list[tuple[dict, str, list[str]]]:
    """(fact, direction, months it acts on) for facts of these categories that point up or down for the target
    inside the window. Open-ended facts (no end month) count only if they started in the last 12 months.
    own_only keeps facts about this car (not the market-wide or battery ones); topics / exclude filter the text."""
    import re
    recent = _shift(cutoff, -11)
    hits = []
    for f in for_target(kb["mi"], t["target"]):
        d = f["targets"][t["target"]]
        if f["kind"] != "fact" or f["category"] not in categories or d not in ("up", "down") or not f["from"] or not window:
            continue
        if own_only and f["label"] in ("EV 시장 공통", "EV 배터리"):
            continue
        if topics and not re.search(topics, f["text"], re.I) or exclude and re.search(exclude, f["text"], re.I):
            continue
        if f["to"] is None and f["from"] < recent:
            continue
        end = f["to"] or window[-1]
        over = [m for m in window if f["from"] <= m <= end]
        if over:
            hits.append((f, d, over))
    hits.sort(key=lambda h: (h[0]["grade"], -(int((h[0]["published"] or "0000-00-00").replace("-", "")))))
    return hits


def score(hits: list[tuple[dict, str, list[str]]]) -> dict[str, Any]:
    up = [h for h in hits if h[1] == "up"]
    down = [h for h in hits if h[1] == "down"]
    net = sum(GRADE_W[h[0]["grade"]] for h in up) - sum(GRADE_W[h[0]["grade"]] for h in down)
    grades = {g: sum(1 for h in hits if h[0]["grade"] == g) for g in "ABC"}
    return {"net": net, "up": len(up), "down": len(down), "grades": grades,
            "direction": "up" if net > 0 else "down" if net < 0 else "mixed",
            "strength": "강" if abs(net) >= 9 else "중" if abs(net) >= 4 else "약"}


def brief(f: dict, direction: str | None = None) -> dict[str, Any]:
    return {"id": f["id"], "grade": f["grade"], "direction": direction, "category": f["category"], "text": f["text"],
            "as_of": f["as_of"], "from": f["from"], "to": f["to"], "published": f["published"],
            "source": f["source"].get("org"), "url": f["source"].get("url"), "copies": f["copies"], "label": f["label"], "origin": f["origin"], "outlets": f.get("outlets", 1)}


def verdict(hits: list[tuple[dict, str, list[str]]]) -> dict[str, Any]:
    sc = score(hits)
    top = hits[0][0]
    detail = (f"시장 정보 {len(hits)}건(A {sc['grades']['A']}·B {sc['grades']['B']}·C {sc['grades']['C']}): "
              f"상승 {sc['up']}건, 하강 {sc['down']}건, 등급 가중 합 {sc['net']:+d}. "
              f"대표 [{top['grade']}] {top['text']}")
    return {"status": "fired", "direction": sc["direction"], "start": min(h[0]["from"] for h in hits),
            "detail": detail[:600], "mi_score": sc,
            "mi_facts": [brief(f, d) for f, d, _ in hits[:8]], "mi_ids": [f["id"] for f, _, _ in hits],
            "mi_months": sorted({m for _, _, over in hits for m in over})}


def past(kb: dict, t: dict, month: str, direction: str, limit: int = 2) -> list[dict]:
    """Facts that may explain a past move: same direction for this target, starting within two months before to one after."""
    lo, hi = _shift(month, -2), _shift(month, 1)
    found = [f for f in for_target(kb["mi"], t["target"])
             if f["kind"] == "fact" and f["category"] != 6 and f["targets"][t["target"]] == direction and f["from"] and lo <= f["from"] <= hi]
    found.sort(key=lambda f: (f["grade"], f["label"] in ("EV 시장 공통",), f["from"] != month, f["id"]))
    return found[:limit]


def actual_check(kb: dict, t: dict) -> dict[str, Any]:
    """Monthly sales stated in MI sentences vs the sales data the agent uses."""
    sales = kb["sales"].get(t["target"], {})
    rows = []
    for f in for_target(kb["mi"], t["target"]):
        if f["kind"] != "actual":
            continue
        for y, m, units in MONTHLY.findall(f["text"])[:1]:
            month, stated = f"{y}-{int(m):02d}", int(units.replace(",", ""))
            have = sales.get(month)
            if have is None:
                continue
            rows.append({"month": month, "mi": stated, "data": have, "diff_pct": round((have / stated - 1) * 100, 1) if stated else None,
                         "id": f["id"], "source": f["source"].get("org")})
    rows.sort(key=lambda r: r["month"])
    bad = [r for r in rows if r["diff_pct"] is None or abs(r["diff_pct"]) > 2]
    return {"checked": len(rows), "matched": len(rows) - len(bad), "mismatches": bad}


def context(kb: dict, t: dict, cutoff: str, window: list[str]) -> dict[str, Any]:
    """Every MI fact for the target, summarised for the knowledge file and the briefing."""
    facts = for_target(kb["mi"], t["target"])
    ahead = [f for f in facts if f["kind"] == "fact" and f["from"] and (f["to"] or window[-1]) >= window[0]
             and not (f["to"] is None and f["from"] < _shift(cutoff, -11))]
    raw = {"US": "NA"}.get(t["market"], t["market"])
    battery = [f for f in kb["mi"]["facts"] if f["market"] == t["market"] and f["category"] == 6 and f["label"] == "EV 배터리"
               and any(t["model"] in FILE_MODELS.get((p, raw), []) for p in f["pgm"])]
    return {
        "count": len(facts), "grades": {g: sum(1 for f in facts if f["grade"] == g) for g in "ABC"},
        "ahead": [brief(f, f["targets"][t["target"]]) for f in sorted(ahead, key=lambda f: (f["grade"], -f.get("outlets", 1), f["from"]))[:40]],
        "ahead_count": len(ahead),
        "battery": [brief(f) for f in sorted(battery, key=lambda f: (f["grade"], f["published"] or ""))[:10]],
        "actual_check": actual_check(kb, t),
    }
