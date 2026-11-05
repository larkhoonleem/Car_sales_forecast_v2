#!/usr/bin/env python3
"""Download public Hankyung Consensus company reports for Hyundai Motor and Kia.

The collector searches the Consensus public list by company code, traverses
every result page in the requested date window, and saves PDFs plus a manifest.
It can be rerun safely: valid existing PDFs are retained and listed in the
manifest rather than downloaded again.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE = "https://consensus.hankyung.com"
DEST = Path(__file__).resolve().parents[1] / "data/evidence/investment_reports/hankyung"
COMPANIES = {
    "005380": ("Hyundai", "현대차"),
    "000270": ("Kia", "기아"),
}
MANIFEST = DEST / "manifest.csv"
FIELDS = [
    "report_idx", "company", "ticker", "publication_date", "title", "analyst",
    "brokerage", "source_url", "local_path", "download_status", "http_status",
    "bytes", "sha256", "error",
]
TAG_RE = re.compile(r"<[^>]+>")


def clean(value: str) -> str:
    return " ".join(html.unescape(TAG_RE.sub(" ", value)).split())


def get(url: str, timeout: int = 45) -> tuple[bytes, int]:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; CarSalesForecastResearch/1.0)"})
    with urlopen(request, timeout=timeout) as response:
        return response.read(), response.status


def list_url(ticker: str, korean_name: str, start: str, end: str, page: int) -> str:
    params = {
        "sdate": start,
        "edate": end,
        "now_page": page,
        "pagenum": 80,
        "search_value": "BUSINESS",
        "report_type": "CO",
        "business_code": ticker,
        "search_text": korean_name,
    }
    return f"{BASE}/analysis/list?{urlencode(params)}"


def parse_page(body: bytes, ticker: str, company: str) -> list[dict[str, str]]:
    source = body.decode("utf-8", errors="replace")
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", source, flags=re.S | re.I):
        link = re.search(r"href=[\"'](/analysis/downpdf\?report_idx=(\d+))[\"'][^>]*>(.*?)</a>", row, flags=re.S | re.I)
        if not link:
            continue
        report_idx = link.group(2)
        if report_idx in seen:
            continue
        seen.add(report_idx)
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, flags=re.S | re.I)
        cell_text = [clean(cell) for cell in cells]
        rows.append({
            "report_idx": report_idx,
            "company": company,
            "ticker": ticker,
            "publication_date": cell_text[0] if cell_text else "",
            "title": clean(link.group(3)),
            "analyst": cell_text[4] if len(cell_text) > 4 else "",
            "brokerage": cell_text[5] if len(cell_text) > 5 else "",
            "source_url": f"{BASE}{link.group(1)}",
        })
    return rows


def collect(start: str, end: str) -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for ticker, (company, korean_name) in COMPANIES.items():
        page = 1
        while True:
            url = list_url(ticker, korean_name, start, end, page)
            body, _ = get(url)
            rows = parse_page(body, ticker, company)
            fresh = [row for row in rows if row["report_idx"] not in found]
            for row in fresh:
                found[row["report_idx"]] = row
            print(f"{company}: page {page}: {len(rows)} reports ({len(fresh)} new)", flush=True)
            if not rows:
                break
            page += 1
            time.sleep(0.15)
    return sorted(found.values(), key=lambda row: (row["publication_date"], row["company"], row["report_idx"]), reverse=True)


def download(row: dict[str, str]) -> dict[str, str]:
    idx = row["report_idx"]
    ticker = row["ticker"]
    pub_date = row["publication_date"] or "unknown-date"
    destination = DEST / f"{pub_date}_{row['company']}_{ticker}_{idx}.pdf"
    row.update({"local_path": str(destination.relative_to(DEST.parents[3])), "http_status": "", "bytes": "", "sha256": "", "error": ""})
    try:
        if destination.exists() and destination.read_bytes().startswith(b"%PDF"):
            data = destination.read_bytes()
            row.update({"download_status": "already_present", "http_status": "200", "bytes": str(len(data)), "sha256": hashlib.sha256(data).hexdigest()})
            return row
        data, status = get(row["source_url"])
        if not data.startswith(b"%PDF"):
            raise ValueError(f"Response is not a PDF (starts with {data[:24]!r})")
        destination.write_bytes(data)
        row.update({"download_status": "downloaded", "http_status": str(status), "bytes": str(len(data)), "sha256": hashlib.sha256(data).hexdigest()})
    except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
        row.update({"download_status": "failed", "error": str(exc)[:500]})
    return row


def write_manifest(rows: list[dict[str, str]]) -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    today = date.today()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default=f"{today.year - 5}-{today.month:02d}-{today.day:02d}", help="Inclusive start date (YYYY-MM-DD)")
    parser.add_argument("--end", default=today.isoformat(), help="Inclusive end date (YYYY-MM-DD)")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent PDF downloads (default: 3)")
    args = parser.parse_args()
    date.fromisoformat(args.start)
    date.fromisoformat(args.end)
    DEST.mkdir(parents=True, exist_ok=True)
    records = collect(args.start, args.end)
    results: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(download, row) for row in records]
        for index, future in enumerate(as_completed(futures), start=1):
            row = future.result()
            results.append(row)
            if index % 25 == 0 or index == len(records):
                print(f"Downloads processed: {index}/{len(records)}", flush=True)
    results.sort(key=lambda row: (row["publication_date"], row["company"], row["report_idx"]), reverse=True)
    write_manifest(results)
    downloaded = sum(row["download_status"] in {"downloaded", "already_present"} for row in results)
    failed = len(results) - downloaded
    print(f"Complete: {downloaded}/{len(results)} PDFs available; {failed} failed; manifest: {MANIFEST}")


if __name__ == "__main__":
    main()
