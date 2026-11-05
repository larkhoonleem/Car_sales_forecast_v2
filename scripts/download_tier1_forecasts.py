#!/usr/bin/env python3
"""Download public U.S. sales-forecast releases from industry data specialists.

Tier 1 sources (2021 onward):
  - Edmunds (Jessica Caldwell, Ivan Drury): quarterly/annual new-vehicle sales
    forecasts, incl. the per-automaker table (Hyundai/Kia). PR Newswire until
    mid-2023, GlobeNewswire afterwards (read via the FinancialContent mirror).
  - J.D. Power with LMC Automotive / GlobalData (Tyson Jominy, Thomas King,
    Jeff Schuster): monthly U.S. automotive forecast. Business Wire, read via
    the FinancialContent mirror.
  - S&P Global Mobility (Chris Hopson, Stephanie Brinley): monthly U.S. auto
    sales projection. PR Newswire.

The publishers' own sites block automated requests, so only the newswire
copies are used. Discovered URLs are cached in discovered_urls.json; extra
URLs found by hand can be listed in extra_urls.txt ("source<TAB>url").
The collector can be rerun safely: existing files are kept.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEST = Path(__file__).resolve().parents[1] / "data/evidence/investment_reports/tier1"
MANIFEST = DEST / "manifest.csv"
DISCOVERED = DEST / "discovered_urls.json"
EXTRA = DEST / "extra_urls.txt"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
FC = "https://www.financialcontent.com"
PRN = "https://www.prnewswire.com"
START_YEAR = 2021
SOURCES = {
    "edmunds": "Edmunds",
    "jdpower": "J.D. Power / GlobalData",
    "spglobal_mobility": "S&P Global Mobility",
}
FIELDS = [
    "doc_id", "source", "organization", "publication_date", "title", "analysts",
    "hyundai_mentions", "source_url", "local_path", "text_path", "download_status",
    "http_status", "bytes", "sha256", "error",
]
EDMUNDS_TITLE = re.compile(r"(?i)new[- ]vehicle sales|million new vehicles|forecasts? .*(sales|million)|new vehicle sales")
SPGM_TITLE = re.compile(r"(?i)(auto|light vehicle|january|february|march|april|may|june|july|august|september|october"
                        r"|november|december) sales|saar|forecasts [\d.]+m")
JD_VARIANTS = [
    "jd-power-and-lmc-automotive-us-automotive-forecast-{m}-{y}",
    "jd-power-and-lmc-automotive-forecast-{m}-{y}",
    "jd-power-and-lmc-automotive-us-automotive-forecast-for-{m}-{y}",
    "jd-power-lmc-automotive-us-automotive-forecast-for-{m}-{y}",
    "jd-power-lmc-automotive-us-automotive-forecast-{m}-{y}",
    "jd-power-globaldata-us-automotive-forecast-{m}-{y}",
    "jd-power-globaldata-us-automotive-forecast-for-{m}-{y}",
    "jd-power-globaldata-automotive-forecast-{m}-{y}",
    "jd-power-globaldata-forecast-{m}-{y}",
    "jd-power-and-globaldata-us-automotive-forecast-{m}-{y}",
]
SAID = re.compile(r"(?:said|says|according to|noted|added)\s+([A-Z][a-z]+(?: [A-Z]\.)? [A-Z][A-Za-z'\-]+)"
                  # J.D. Power style section headers: "Thomas King, president of ... at J.D. Power:"
                  r"|^([A-Z][a-z]+ [A-Z][A-Za-z'\-]+), [^\n]{5,160}:$", re.M)
NOT_PEOPLE = {"Edmunds Data", "Global Mobility", "Power Information", "Kelley Blue", "United States"}


def get(url: str, method: str = "GET", timeout: int = 45) -> tuple[bytes, int]:
    request = Request(url, method=method, headers={"User-Agent": UA})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read(), response.status
    except HTTPError as error:
        return b"", error.code
    except (URLError, TimeoutError, OSError):
        return b"", 0


# --- discovery ---------------------------------------------------------------

def prn_company(company: str, title_re: re.Pattern) -> list[dict]:
    item = re.compile(r'<a class="newsreleaseconsolidatelink[^"]*" href="(/news-releases/[^"]+\.html)"[^>]*>.*?<small>([^<]+)</small>\s*(.*?)</h3>', re.S)
    found = []
    for page in range(1, 20):
        body, _ = get(f"{PRN}/news/{company}/?page={page}&pagesize=100")
        items = item.findall(body.decode("utf-8", "replace"))
        for href, stamp, title in items:
            title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            day = datetime.strptime(stamp.split(",")[0] + "," + stamp.split(",")[1], "%b %d, %Y").date()
            if day.year >= START_YEAR and title_re.search(title):
                found.append({"url": PRN + href, "title": title, "date": day.isoformat()})
        if len(items) < 100:
            break
        time.sleep(1)
    return found


def fc_publisher(paths: list[str], title_re: re.Pattern) -> list[dict]:
    found = {}
    for path in paths:
        body, _ = get(path)
        for slug in set(re.findall(r"article/((?:gnwcq|bizwire)-(\d{4})-(\d+)-(\d+)-([a-z0-9-]+))", body.decode("utf-8", "replace"))):
            full, y, m, d, words = slug
            if int(y) >= START_YEAR and title_re.search(words.replace("-", " ")):
                found[full] = {"url": f"{FC}/article/{full}", "title": "", "date": f"{y}-{int(m):02d}-{int(d):02d}"}
    return list(found.values())


def jd_month(year_month: tuple[int, int]) -> dict | None:
    year, month = year_month
    name = calendar.month_name[month].lower()
    days = [d for d in range(14, calendar.monthrange(year, month)[1] + 1) if calendar.weekday(year, month, d) < 5]
    for variant in JD_VARIANTS:
        for day in days:
            slug = f"bizwire-{year}-{month}-{day}-" + variant.format(m=name, y=year)
            if get(f"{FC}/article/{slug}", method="HEAD", timeout=20)[1] == 200:
                return {"url": f"{FC}/article/{slug}", "title": "", "date": f"{year}-{month:02d}-{day:02d}"}
            time.sleep(0.2)
    return None


def discover(refresh: bool) -> dict[str, list[dict]]:
    if DISCOVERED.exists() and not refresh:
        return json.loads(DISCOVERED.read_text())
    today = datetime.now().date()
    months = [(y, m) for y in range(START_YEAR, today.year + 1) for m in range(1, 13) if (y, m) <= (today.year, today.month)]
    with ThreadPoolExecutor(4) as pool:
        jd = [hit for hit in pool.map(jd_month, months) if hit]
    found = {
        "edmunds": prn_company("edmunds", EDMUNDS_TITLE) + fc_publisher(
            [f"{FC}/article/publisher/Edmunds", "https://markets.financialcontent.com/stocks/news/publisher/edmunds"], EDMUNDS_TITLE),
        "jdpower": jd + fc_publisher([f"{FC}/article/publisher/JD%20Power", f"{FC}/article/publisher/J.D.%20Power"],
                                     re.compile(r"(?i)forecast|new vehicle sales")),
        "spglobal_mobility": prn_company("s%26p-global-mobility", SPGM_TITLE),
    }
    DISCOVERED.write_text(json.dumps(found, indent=1))
    return found


def with_extras(found: dict[str, list[dict]]) -> dict[str, list[dict]]:
    if EXTRA.exists():
        for line in EXTRA.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                source, url = line.split("\t")[:2]
                found.setdefault(source, []).append({"url": url.strip(), "title": "", "date": ""})
    return found


# --- text extraction ---------------------------------------------------------

class _Text(HTMLParser):
    """Body text with paragraphs on their own lines and table cells tab-separated."""

    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "pre", "tr", "table", "section", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.cell = 0  # PR Newswire wraps each table cell's text in <p>

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "svg", "noscript"}:
            self.skip += 1
        elif tag in {"td", "th"}:
            self.cell += 1
            self.parts.append("\t")
        elif tag in self.BLOCK:
            self.parts.append(" " if self.cell and tag not in {"tr", "table"} else "\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "svg", "noscript"}:
            self.skip = max(0, self.skip - 1)
        elif tag in {"td", "th"}:
            self.cell = max(0, self.cell - 1)
        elif tag in {"tr", "table"}:
            self.cell = 0
            self.parts.append("\n")
        elif tag in self.BLOCK:
            self.parts.append(" " if self.cell else "\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))  # source newlines are not line breaks

    def text(self) -> str:
        lines = []
        for line in "".join(self.parts).replace("\xa0", " ").split("\n"):
            cells = [" ".join(c.split()) for c in line.split("\t")]
            line = "\t".join(c for c in cells if c) if len(cells) > 1 else cells[0]
            if line:
                lines.append(line)
        return "\n".join(lines)


def article_html(page: str) -> str:
    if 'class="release-body' in page:  # PR Newswire
        start = page.find("<section", page.rfind("<", 0, page.find('class="release-body')))
        end = page.find("</section>", start)
        nested = page.count("<section", start + 8, end)
        for _ in range(nested):
            end = page.find("</section>", end + 1)
        return page[start:end]
    start = page.find('class="_ShuEq_article"')  # FinancialContent
    if start >= 0:
        start = page.find(">", start) + 1
        end = page.find('<div class="_ShuEq_report-content-box', start)
        return page[start:end if end > 0 else None]
    return page


def page_meta(page: str) -> tuple[str, str]:
    title = re.search(r'<meta property="og:title" content="([^"]+)"', page) or re.search(r'itemProp="headline">([^<]+)<', page)
    date = re.search(r'<meta name="date" content="(\d{4}-\d{2}-\d{2})', page) or re.search(r'itemProp="datePublished" content="(\d{4}-\d{2}-\d{2})', page)
    return (html.unescape(title.group(1)).strip() if title else "", date.group(1) if date else "")


def to_text(page: str) -> str:
    parser = _Text()
    parser.feed(article_html(page))
    lines = parser.text().split("\n")
    # PR Newswire repeats a pull-quote right before its "Post this" share button.
    pulled = {lines[i - 1] for i, line in enumerate(lines) if line == "Post this" and i}
    text = "\n".join(line for line in lines
                     if line not in pulled and line not in {"Post this", "Continue Reading"}
                     and not line.startswith(("ⓘ This article is third-party", "Published at ")))
    # Drop newswire boilerplate after the "About <company>" section.
    cut = re.search(r"\n(About (Edmunds|J\.D\. Power|JD Power|GlobalData|S&P Global( Mobility)?)|SOURCE |View original content)", text)
    return text[:cut.start()] if cut else text


def analysts(text: str) -> str:
    names = {a or b for a, b in SAID.findall(text)} - NOT_PEOPLE
    return "; ".join(sorted(names))


# --- download ----------------------------------------------------------------

def slugify(value: str, limit: int = 70) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:limit].rstrip("-")


def fetch(source: str, entry: dict) -> dict:
    row = {field: "" for field in FIELDS}
    row.update(source=source, organization=SOURCES[source], source_url=entry["url"])
    folder = DEST / source
    folder.mkdir(parents=True, exist_ok=True)
    doc_id = hashlib.sha1(entry["url"].encode()).hexdigest()[:12]
    existing = list(folder.glob(f"*_{doc_id}.html"))
    try:
        if existing:
            body, status, row["download_status"] = existing[0].read_bytes(), 200, "already_present"
        else:
            body, status = get(entry["url"])
            row["download_status"] = "downloaded" if status == 200 and body else "failed"
            time.sleep(0.5)
        row["http_status"] = status
        if not body:
            return row
        page = body.decode("utf-8", "replace")
        title, date = page_meta(page)
        title, date = title or entry["title"], date or entry["date"]
        path = existing[0] if existing else folder / f"{date}_{slugify(title)}_{doc_id}.html"
        path.write_bytes(body)
        text = to_text(page)
        text_path = path.with_suffix(".txt")
        text_path.write_text(f"{title}\n{date}\n{entry['url']}\n\n{text}\n", encoding="utf-8")
        row.update(
            doc_id=doc_id, publication_date=date, title=title, analysts=analysts(text),
            hyundai_mentions=len(re.findall(r"(?i)hyundai|\bkia\b|genesis", text)),
            local_path=str(path.relative_to(DEST.parents[3])), text_path=str(text_path.relative_to(DEST.parents[3])),
            bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
        )
    except (URLError, TimeoutError, OSError, ValueError) as error:
        row.update(download_status="failed", error=str(error))
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="re-run URL discovery instead of using discovered_urls.json")
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    found = with_extras(discover(args.refresh))
    rows, seen = [], set()
    for source, entries in found.items():
        for entry in entries:
            if entry["url"] in seen:
                continue
            seen.add(entry["url"])
            rows.append(fetch(source, entry))
    # The same release can come from two wires (e.g. Edmunds in 2023): keep the first copy.
    unique, keys = [], set()
    for row in sorted(rows, key=lambda r: (r["source"], r["publication_date"], r["source_url"].startswith(FC))):
        key = (row["source"], row["publication_date"], slugify(row["title"], 40))
        if row["title"] and key in keys:
            continue
        keys.add(key)
        unique.append(row)
    with MANIFEST.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(unique)
    for source in SOURCES:
        ok = [r for r in unique if r["source"] == source and r["download_status"] != "failed"]
        print(f"{source}: {len(ok)} releases, {sum(1 for r in unique if r['source'] == source) - len(ok)} failed")


if __name__ == "__main__":
    main()
