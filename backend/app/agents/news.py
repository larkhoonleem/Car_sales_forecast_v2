"""News pipeline: articles about the five SK On target cars → facts in the MI sentence format.

Sources (no keys):
  Google News RSS   per country and language (KR ko, US en, GB en, DE de, FR fr), one query per car and month.
                    Gives title, outlet, date and a news.google.com link. The link is not resolved (that would need
                    Google's internal API), so these articles are used through their headline only.
  GDELT DOC API     same cars and countries; gives the publisher URL, so the body is fetched when the site's
                    robots.txt allows it. Only a short extract is kept in a local cache (git-ignored), never published.
Steps:  collect (2026-07-01 →) → dedupe → fetch bodies (GDELT, robots-respecting) → LLM extracts sales-relevant facts
        (target car, market, category 1-7, direction, Korean sentence, period, verbatim quote) → quote checked
        against the title/body → facts about the same thing (claim key) merged across outlets → grade:
        company newsroom A (T2) · two or more outlets B · one outlet C → written as MI sentences.
Output: data/evidence/news/<run date>/NEWS_SENTENCES_<run date>.jsonl (+ listing.jsonl, README.md).
        mi_facts.py reads the newest news folder next to the newest MI folder, so the facts reach the map edges
        (mi_evidence, (b) figures, past causes) like any MI fact. Point in time: a fact counts from its publish date.
Run in the backend container:  python -m app.agents.news --since 2026-07-01
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import re
import time
import urllib.robotparser
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


from app.agents import report_reasoning as rr
from app.config import get_settings

ROOT = Path(__file__).resolve().parents[3]
NEWS_DIR = ROOT / "data/evidence/news"
CACHE = NEWS_DIR / "cache"
UA = "Mozilla/5.0 (compatible; ev-sales-research/1.0)"
BLOCKED = ("automotiveworld.com", "eu-evs.com")  # sites known to refuse automated use

CARS = {
    "IONIQ 5": {"ko": ['"아이오닉5"', '"아이오닉 5"'], "x": ['"Ioniq 5"'], "markets": ["NA", "EU", "KR"]},
    "IONIQ 9": {"ko": ['"아이오닉9"', '"아이오닉 9"'], "x": ['"Ioniq 9"'], "markets": ["NA", "EU", "KR"]},
    "EV6": {"ko": ['"기아 EV6"'], "x": ['"Kia EV6"'], "markets": ["NA", "EU", "KR"]},
    "EV9": {"ko": ['"기아 EV9"'], "x": ['"Kia EV9"'], "markets": ["NA", "EU", "KR"]},
    "Ford Puma Gen-E": {"ko": ['"푸마 Gen-E"'], "x": ['"Puma Gen-E"'], "markets": ["EU"]},
}
LOCALES = {  # google hl, gl, ceid · gdelt sourcecountry (FIPS)
    "KR": ("ko", "KR", "KR:ko", "KS", "ko"), "US": ("en-US", "US", "US:en", "US", "x"), "GB": ("en-GB", "GB", "GB:en", "UK", "x"),
    "DE": ("de", "DE", "DE:de", "GM", "x"), "FR": ("fr", "FR", "FR:fr", "FR", "x"),
}
PGM = {("IONIQ 5", "NA"): "MV/ME_US", ("EV6", "NA"): "MV/ME_US", ("IONIQ 9", "NA"): "MV/ME_US", ("EV9", "NA"): "MV/ME_US",
       ("IONIQ 5", "EU"): "NE-PE", ("EV6", "EU"): "NE-PE", ("IONIQ 5", "KR"): "NE-PE", ("EV6", "KR"): "NE-PE",
       ("IONIQ 9", "EU"): "MV/ME", ("EV9", "EU"): "MV/ME", ("IONIQ 9", "KR"): "MV/ME", ("EV9", "KR"): "MV/ME",
       ("Ford Puma Gen-E", "EU"): "BEV-M"}
NEWSROOMS = ("hyundai.com", "hyundainews.com", "hyundaimotorgroup.com", "kia.com", "kianewscenter.com", "ford.com", "media.ford.com", "fordmedia.eu")
CATEGORY = {1: "국가·지자체 EV 보조금·세제(확대·축소·신규 프로그램·세액공제)", 2: "OEM 인센티브(캐시 보너스·리스 지원·APR·디포짓·컨트리뷰션)",
            3: "경쟁 차종 가격 경쟁력(가격 인하·할인 확대·신형 출시)", 4: "충전 인프라·충전 정책",
            5: "EV 시장 심리·수요 전망(EV 판매 전망·OEM 생산 계획·신차 출시·시장 성장률)", 6: "EV 배터리(가격·화학계·공급사·용량·원자재·수명)",
            7: "기타 판매 요인(관세·리콜·규제)"}


def _get(url: str, timeout: int = 30) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
        return r.read(2_000_000)


def _months(since: str, until: str) -> list[tuple[str, str]]:
    y, m = int(since[:4]), int(since[5:7])
    out = []
    while f"{y}-{m:02d}" <= until[:7]:
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        out.append((f"{y}-{m:02d}-01", f"{ny}-{nm:02d}-01"))
        y, m = ny, nm
    return out


def _norm_title(t: str) -> str:
    t = re.sub(r"\s+-\s+[^-]+$", "", t)
    return re.sub(r"[\W_]+", "", t).lower()


# --- collect ----------------------------------------------------------------------------------------

def google(car: str, loc: str, since: str, until: str) -> list[dict]:
    hl, gl, ceid, _, lang = LOCALES[loc]
    terms = " OR ".join(CARS[car]["ko" if lang == "ko" else "x"])
    out = []
    for a, b in _months(since, until):
        q = quote(f"{terms} after:{a} before:{b}")
        try:
            x = _get(f"https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={ceid}").decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        for item in re.findall(r"<item>(.*?)</item>", x, re.S):
            title = html.unescape(re.search(r"<title>(.*?)</title>", item, re.S).group(1))
            link = re.search(r"<link>(.*?)</link>", item, re.S).group(1)
            pub = re.search(r"<pubDate>(.*?)</pubDate>", item, re.S)
            src = re.search(r'<source url="([^"]*)">(.*?)</source>', item, re.S)
            day = parsedate_to_datetime(pub.group(1)).date().isoformat() if pub else ""
            if not day or day < since:
                continue
            out.append({"via": "google", "car": car, "locale": loc, "title": re.sub(r"\s+-\s+[^-]+$", "", title), "url": link,
                        "outlet": html.unescape(src.group(2)) if src else "", "domain": urlparse(src.group(1)).netloc if src else "",
                        "published": day})
        time.sleep(1.0)
    return out


def gdelt(car: str, loc: str, since: str, until: str) -> list[dict]:
    _, _, _, country, lang = LOCALES[loc]
    terms = CARS[car]["ko" if lang == "ko" else "x"]
    q = (f"({' OR '.join(terms)})" if len(terms) > 1 else terms[0]) + f" sourcecountry:{country}"
    url = ("https://api.gdeltproject.org/api/v2/doc/doc?query=" + quote(q) + "&mode=artlist&format=json&maxrecords=250"
           f"&startdatetime={since.replace('-', '')}000000&enddatetime={until.replace('-', '')}235959&sort=datedesc")
    for attempt in range(3):
        try:
            d = json.loads(_get(url, 60) or b"{}")
            break
        except Exception:  # noqa: BLE001
            time.sleep(6 * (attempt + 1))
    else:
        return []
    time.sleep(5.5)  # GDELT asks for one request every 5 seconds
    return [{"via": "gdelt", "car": car, "locale": loc, "title": a.get("title", ""), "url": a["url"], "outlet": a.get("domain", ""),
             "domain": a.get("domain", ""), "published": f"{a['seendate'][:4]}-{a['seendate'][4:6]}-{a['seendate'][6:8]}"}
            for a in d.get("articles", []) if a.get("seendate", "")[:8] >= since.replace("-", "")]


def collect(since: str, until: str) -> list[dict]:
    rows = []
    for car in CARS:
        for loc in LOCALES:
            if car == "Ford Puma Gen-E" and loc in ("US",):
                continue
            g, d = google(car, loc, since, until), gdelt(car, loc, since, until)
            print(f"  {car:16} {loc}: google {len(g):3} · gdelt {len(d):3}", flush=True)
            rows += g + d
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (r["via"] != "gdelt", r["published"])):  # keep the GDELT copy (direct URL) of a story
        key = (r["car"], _norm_title(r["title"]))
        if key in seen or any(b in r["domain"] for b in BLOCKED):
            continue
        seen.add(key)
        r["id"] = "N-" + hashlib.sha1((r["url"] + r["title"]).encode()).hexdigest()[:10]
        out.append(r)
    return out


# --- fetch bodies (GDELT URLs, robots.txt respected) ---------------------------------------------

_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_last: dict[str, float] = defaultdict(float)
_lock = Lock()


def _allowed(url: str) -> bool:
    host = urlparse(url).scheme + "://" + urlparse(url).netloc
    with _lock:
        if host not in _robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                rp.parse(_get(host + "/robots.txt", 15).decode("utf-8", "ignore").splitlines())
                _robots[host] = rp
            except Exception:  # noqa: BLE001
                _robots[host] = None  # no robots.txt reachable: treat as not allowed
        rp = _robots[host]
    return bool(rp and rp.can_fetch(UA, url))


def _text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav|aside)[^>]*>.*?</\1>", " ", raw)
    paras = [html.unescape(re.sub(r"<[^>]+>", " ", p)) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw)]
    paras = [re.sub(r"\s+", " ", p).strip() for p in paras]
    return "\n".join(p for p in paras if len(p) > 40)[:8000]


def body(article: dict) -> str:
    if article["via"] != "gdelt":
        return ""
    path = CACHE / f"{article['id']}.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    text = ""
    if _allowed(article["url"]):
        host = urlparse(article["url"]).netloc
        with _lock:
            wait = 1.0 - (time.time() - _last[host])
            _last[host] = time.time() + max(0, wait)
        if wait > 0:
            time.sleep(wait)
        try:
            text = _text(_get(article["url"], 20).decode("utf-8", "ignore"))
        except Exception:  # noqa: BLE001
            text = ""
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


# --- extract facts --------------------------------------------------------------------------------

PROMPT = """당신은 EV 판매 예측을 위해 신문 기사에서 '판매에 영향을 주는 사실'만 뽑는 분석가다.
대상 차종: IONIQ 5, IONIQ 9, EV6, EV9, Ford Puma Gen-E. 시장: NA(미국), EU(유럽: 독일·영국·프랑스 등), KR(한국).
기사 제목(title)과 본문(body, 없을 수 있음)에 실제로 적힌 사실만 쓴다. 추측·광고 문구·시승기의 주관적 평가는 쓰지 않는다.
판매에 영향을 주는 사실의 예: 대형 플릿·로보택시 공급 계약과 물량, 생산 개시·중단·증산, 리콜·판매 중지, 가격 인하·할인·리스 조건,
보조금·세액공제 자격, 관세, 경쟁 신차 출시·가격, 판매 실적·목표, 수요 전망.
각 사실마다:
- target: 위 차종 이름 그대로, 또는 '경쟁:<차종명>'(경쟁차에 관한 사실), 'EV 시장 공통', '자사 브랜드 EV'
- market: NA / EU / KR (사실이 작용하는 시장)
- category: 1 보조금·세제 / 2 OEM 인센티브 / 3 경쟁차 가격·신차 / 4 충전 / 5 EV 수요·생산 계획·신차·플릿 계약 / 6 배터리 / 7 관세·리콜·규제
- direction: 대상 차종 판매에 UP / DOWN / NEUTRAL
- text: 한국어 자기완결 문장(주체·시점·수치 포함, 출처 언론사와 날짜 포함)
- as_of: 사실의 기준 시점(YYYY-MM 또는 YYYY-MM-DD), effective_from/effective_to: 영향 기간(YYYY-MM, 모르면 빈 값)
- value: 수치와 단위(없으면 빈 값)
- quote: 제목이나 본문에서 그대로 복사한 원문 구절(40단어 이내). 번역하지 않는다.
- claim_key: 같은 사실을 다른 기사와 묶기 위한 짧은 영어 키(예: "hyundai ioniq5 waymo robotaxi deliveries start 2026q4")
판매와 관계없는 기사면 빈 목록을 돌려준다."""

SCHEMA = rr._object({"facts": {"type": "array", "items": rr._object({
    "target": {"type": "string"}, "market": {"type": "string", "enum": ["NA", "EU", "KR"]},
    "category": {"type": "integer", "enum": [1, 2, 3, 4, 5, 6, 7]}, "direction": {"type": "string", "enum": ["UP", "DOWN", "NEUTRAL"]},
    "text": {"type": "string"}, "as_of": {"type": "string"}, "effective_from": {"type": "string"}, "effective_to": {"type": "string"},
    "value": {"type": "string"}, "quote": {"type": "string"}, "claim_key": {"type": "string"},
})}})


def _squash(s: str) -> str:
    return re.sub(r"[\s\"'“”‘’«»]+", "", s).lower()


async def extract(articles: list[dict]) -> list[dict]:
    client = None  # llm.py owns the Claude client
    sem = asyncio.Semaphore(8)
    digest = hashlib.sha256(PROMPT.encode()).hexdigest()[:8]  # no model name: a model switch reuses stored extractions
    out: list[dict] = []

    async def one(a: dict) -> None:
        path = CACHE / f"{a['id']}.{digest}.facts.json"
        if not path.exists():  # stored under an older key (it had the model name): reuse the newest such file
            older = sorted(CACHE.glob(f"{a['id']}.*.facts.json"), key=lambda p: p.stat().st_mtime)
            path = older[-1] if older else path
        if path.exists():
            facts = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = {"title": a["title"], "outlet": a["outlet"], "published": a["published"], "about_car": a["car"],
                       "country": a["locale"], "body": a.get("body", "")[:6000]}
            async with sem:
                try:
                    facts = (await rr._json_call(client, rr.model_name(), PROMPT, json.dumps(payload, ensure_ascii=False), "facts", SCHEMA))["facts"]
                except Exception as exc:  # noqa: BLE001
                    print("   extract failed", a["id"], exc)
                    return
            path.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        source = _squash(a["title"] + " " + a.get("body", ""))
        for f in facts:
            if f["quote"] and _squash(f["quote"]) in source:  # the quote must be in the title or the body
                out.append({**f, "article": a})
    CACHE.mkdir(parents=True, exist_ok=True)
    await asyncio.gather(*(one(a) for a in articles))
    return out


# --- merge, grade, write ----------------------------------------------------------------------------

def _month(s: str) -> str | None:
    m = re.match(r"(\d{4})-(\d{2})", s or "")
    return f"{m.group(1)}-{m.group(2)}" if m else None


STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "with", "by", "at", "from", "us", "eu", "kr", "korea", "europe",
        "start", "starts", "begin", "begins", "plan", "plans", "new", "will", "is", "be", "as", "its"}


def _tokens(claim: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", claim.lower())
    return {w for w in words if w not in STOP and not re.fullmatch(r"(19|20)\d\d(q\d|h\d)?|q\d|h\d|\d{1,2}", w)}


def _clusters(fs: list[dict]) -> list[list[dict]]:
    """Facts on the same thing: same market, target, category and direction, and claim keys sharing most words
    (Jaccard ≥ 0.4), joined transitively. The LLM's claim keys differ in wording from article to article."""
    parent = list(range(len(fs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    toks = [_tokens(f["claim_key"]) for f in fs]
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            a, b = toks[i], toks[j]
            if a and b and len(a & b) / len(a | b) >= 0.4:
                parent[find(i)] = find(j)
    out: dict[int, list[dict]] = defaultdict(list)
    for i, f in enumerate(fs):
        out[find(i)].append(f)
    return list(out.values())


def to_sentences(facts: list[dict]) -> list[dict]:
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    for f in facts:
        buckets[(f["market"], f["target"], f["category"], f["direction"])].append(f)
    groups: dict[tuple, list[dict]] = {}
    for (market, target, category, _), fs in buckets.items():
        for cl in _clusters(fs):
            claim = sorted(cl, key=lambda f: len(f["claim_key"]))[0]["claim_key"].lower()
            groups[(market, target, category, re.sub(r"[^a-z0-9]+", " ", claim).strip())] = cl
    out = []
    for key, fs in groups.items():
        market, target, category, claim = key
        car = target if target in CARS else fs[0]["article"]["car"]
        if (car, market) not in PGM:
            continue
        outlets = sorted({f["article"]["outlet"] or f["article"]["domain"] for f in fs})
        newsroom = any(any(n in f["article"]["domain"] for n in NEWSROOMS) for f in fs)
        level, tier = ("A", "T2") if newsroom else ("B", "T4") if len(outlets) >= 2 else ("C", "T4")
        # representative: a newsroom copy if any, else the fact closest to the others (the cluster's medoid)
        toks = [_tokens(f["claim_key"]) for f in fs]
        central = [sum(len(a & b) / len(a | b) for b in toks if a | b) for a in toks]
        order = sorted(range(len(fs)), key=lambda i: (not any(n in fs[i]["article"]["domain"] for n in NEWSROOMS), -central[i],
                                                       not fs[i]["article"].get("body"), fs[i]["article"]["published"]))
        fs = [fs[i] for i in order]
        best = fs[0]
        a = best["article"]
        obs = "NEWS-" + hashlib.sha1("|".join(map(str, key)).encode()).hexdigest()[:10]
        out.append({
            "pgm": PGM[(car, market)], "category_name": CATEGORY[category], "market": market, "origin": "news",
            "category": category, "target": target, "direction": best["direction"], "text": best["text"],
            "confirmed": level in ("A", "B"), "as_of": best["as_of"] or a["published"],
            "effective": {"from": _month(best["effective_from"]) or _month(best["as_of"]) or a["published"][:7],
                          "to": _month(best["effective_to"]), "basis": "기사에 적힌 기간" if best["effective_from"] else "기사 시점"},
            "source": {"org": a["outlet"] or a["domain"], "title": a["title"], "date": min(f["article"]["published"] for f in fs), "url": a["url"]},
            "evidence": {"link": "직접 근거", "obs_ids": [obs], "quote": best["quote"], "chunk_id": None, "claim_key": claim,
                         "articles": [{"outlet": f["article"]["outlet"], "date": f["article"]["published"], "url": f["article"]["url"],
                                       "via": f["article"]["via"]} for f in fs][:10]},
            "trust": {"level": level, "tier": tier, "status": "CORROBORATED" if len(outlets) >= 2 else "SINGLE", "sources": len(outlets)},
        })
    return sorted(out, key=lambda r: (r["market"], r["source"]["date"], r["evidence"]["obs_ids"][0]))


def regroup(folder: Path) -> Path:
    """Rebuild the sentences of a run from its listing and the cached bodies and extractions (no new requests)."""
    articles = [json.loads(l) for l in (folder / "listing.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    for a in articles:
        path = CACHE / f"{a['id']}.txt"
        a["body"] = path.read_text(encoding="utf-8") if path.exists() else ""
    facts = asyncio.run(extract(articles))
    sentences = to_sentences(facts)
    stamp = folder.name
    (folder / f"NEWS_SENTENCES_{stamp}.jsonl").write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in sentences), encoding="utf-8")
    grades = {g: sum(1 for s in sentences if s["trust"]["level"] == g) for g in "ABC"}
    readme = folder / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = re.sub(r"검증된 사실 \d+건 → 합친 사실 \d+건", f"검증된 사실 {len(facts)}건 → 합친 사실 {len(sentences)}건", text)
    text = re.sub(r"- 등급: .*", f"- 등급: A {grades['A']} (제조사 뉴스룸) · B {grades['B']} (언론 2곳 이상) · C {grades['C']} (언론 1곳)", text)
    readme.write_text(text, encoding="utf-8")
    print(f"regrouped: facts {len(facts)} → merged {len(sentences)} {grades}")
    return folder


def run(since: str, until: str) -> Path:
    stamp = date.today().isoformat()
    folder = NEWS_DIR / stamp
    folder.mkdir(parents=True, exist_ok=True)
    print(f"collect {since} → {until}", flush=True)
    articles = collect(since, until)
    print(f"articles after dedupe: {len(articles)} (gdelt {sum(a['via'] == 'gdelt' for a in articles)})", flush=True)
    with ThreadPoolExecutor(8) as pool:
        for a, text in zip(articles, pool.map(body, articles)):
            a["body"] = text
    print(f"bodies fetched (robots allowed): {sum(1 for a in articles if a.get('body'))}", flush=True)
    facts = asyncio.run(extract(articles))
    sentences = to_sentences(facts)
    (folder / "listing.jsonl").write_text("\n".join(json.dumps({k: v for k, v in a.items() if k != "body"}, ensure_ascii=False)
                                                    for a in articles), encoding="utf-8")
    (folder / f"NEWS_SENTENCES_{stamp}.jsonl").write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in sentences), encoding="utf-8")
    grades = {g: sum(1 for s in sentences if s["trust"]["level"] == g) for g in "ABC"}
    (folder / "README.md").write_text(
        f"# 신문 기사 사실 ({stamp})\n\n- 기간: {since} ~ {until}\n- 출처: Google News RSS(제목) + GDELT(원문, robots.txt 허용 시 본문)\n"
        f"- 기사 {len(articles)}건 (본문 {sum(1 for a in articles if a.get('body'))}건) → 검증된 사실 {len(facts)}건 → 합친 사실 {len(sentences)}건\n"
        f"- 등급: A {grades['A']} (제조사 뉴스룸) · B {grades['B']} (언론 2곳 이상) · C {grades['C']} (언론 1곳)\n"
        "- 형식은 MI 문장(jsonl)과 같다. origin=news. 기사 본문은 저장하지 않는다(로컬 캐시만).\n", encoding="utf-8")
    print(f"facts verified {len(facts)} → merged {len(sentences)} {grades} → {folder}", flush=True)
    return folder


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--since", default="2026-07-01")
    p.add_argument("--until", default=date.today().isoformat())
    p.add_argument("--regroup", help="rebuild the sentences of an existing run folder (YYYY-MM-DD) from its cache")
    args = p.parse_args()
    if args.regroup:
        regroup(NEWS_DIR / args.regroup)
    else:
        run(args.since, args.until)
