#!/usr/bin/env python3
"""Download German monthly battery-EV registrations by model series from the KBA (FZ10).

The Kraftfahrt-Bundesamt publishes one Excel file per month, "Neuzulassungen von
Personenkraftwagen nach Marken und Modellreihen" (FZ10). Each row is a brand and
model series with registrations in total and by drive type. This script keeps the
"mit Elektroantrieb (BEV)" column, so a nameplate sold with several drive types
(Ford Puma, Hyundai Kona, Peugeot 2008) counts only its battery-EV version.

Germany is the agent's proxy for the EU market (see data/sales/sources.csv).

Writes data/sales/de_kba_bev_model_monthly.csv in long format:
  year_month, brand, model_series, bev_units, total_units, source_url, retrieved_on

Raw files are cached in data/raw/kba_fz10/ (not committed) so a rerun only fetches
new months. robots.txt allows /SharedDocs/Downloads/ and asks for a 30 s crawl delay.

Usage: python scripts/download_kba_fz10.py [--from 2019-01]
"""

from __future__ import annotations

import argparse
import csv
import html
import re
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "kba_fz10"
DEST = ROOT / "data" / "sales" / "de_kba_bev_model_monthly.csv"
BRANDS_DEST = ROOT / "data" / "sales" / "de_kba_brand_monthly.csv"
BASE = "https://www.kba.de"
INDEX = f"{BASE}/DE/Statistik/Produktkatalog/produkte/Fahrzeuge/fz10/fz10_gentab.html"
UA = "Mozilla/5.0 (compatible; sales-research-script)"
CRAWL_DELAY = 30
SHEET = "FZ 10.1"


def fetch(url: str, attempts: int = 4) -> bytes:
    """GET with retries; KBA downloads occasionally time out mid-file."""
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA}), timeout=120) as response:
                return response.read()
        except OSError:
            if attempt == attempts:
                raise
            time.sleep(CRAWL_DELAY * attempt)
    raise AssertionError("unreachable")


def file_links() -> dict[str, str]:
    """{'YYYY-MM': absolute xlsx url} from the FZ10 index page."""
    page = fetch(INDEX).decode("utf-8", "replace")
    links = {}
    for href in re.findall(r'href="([^"]*fz10_(\d{4})_(\d{2})\.xlsx[^"]*)"', page):
        url, year, month = html.unescape(href[0]), href[1], href[2]
        links[f"{year}-{month}"] = BASE + url if url.startswith("/") else url
    return links


def _number(cell) -> int:
    """Units from a cell: numbers, or numeric strings in older files; '-', '/' and blanks are 0."""
    if isinstance(cell, (int, float)):
        return int(cell)
    try:
        return int(float(str(cell).replace(".", "").replace(",", "")))
    except (TypeError, ValueError):
        return 0


def _row_with(rows: list[tuple], text: str, exact: bool = False) -> int:
    """First row with a cell equal to (exact) or containing `text`; the title row also mentions 'Modellreihen'."""
    match = (lambda c: str(c or "").strip() == text) if exact else (lambda c: text in str(c or ""))
    return next(i for i, r in enumerate(rows) if r and any(match(c) for c in r))


def parse_totals(path: Path) -> list[tuple[str, int, int]]:
    """(brand, total_units, bev_units) from the 'BRAND ZUSAMMEN' rows, plus ('INSGESAMT', ...) for all of Germany."""
    book = openpyxl.load_workbook(path, read_only=True)
    sheet = next(n for n in book.sheetnames if n.replace(" ", "") == SHEET.replace(" ", ""))
    rows = list(book[sheet].iter_rows(values_only=True))
    labels = [str(c or "").strip() for c in rows[_row_with(rows, "Modellreihe", exact=True)]]
    types = [str(c or "").strip() for c in rows[_row_with(rows, "Elektroantrieb (BEV)")]]
    col_brand = labels.index("Marke")
    col_total = next(i for i, h in enumerate(types) if h == "Insgesamt")
    col_bev = next(i for i, h in enumerate(types) if "Elektroantrieb (BEV)" in h)
    out = []
    for r in rows:
        name = str(r[col_brand] or "").strip() if len(r) > col_brand else ""
        if name.endswith(" ZUSAMMEN"):
            out.append((name[: -len(" ZUSAMMEN")], _number(r[col_total]), _number(r[col_bev])))
        elif name.upper().startswith("NEUZULASSUNGEN INSGESAMT"):
            out.append(("INSGESAMT", _number(r[col_total]), _number(r[col_bev])))
    return out


def parse(path: Path) -> list[tuple[str, str, int, int]]:
    """(brand, model_series, bev_units, total_units) for the month, from sheet FZ10.1 / FZ 10.1.

    Columns are found by header text, not position, so a layout change fails loudly. Older files
    put the drive types and the 'Marke'/'Modellreihe' labels on two separate header rows.
    """
    book = openpyxl.load_workbook(path, read_only=True)
    sheet = next(n for n in book.sheetnames if n.replace(" ", "") == SHEET.replace(" ", ""))
    rows = list(book[sheet].iter_rows(values_only=True))
    label_row, type_row = _row_with(rows, "Modellreihe", exact=True), _row_with(rows, "Elektroantrieb (BEV)")
    labels = [str(c or "").strip() for c in rows[label_row]]
    types = [str(c or "").strip() for c in rows[type_row]]
    col_brand, col_model = labels.index("Marke"), labels.index("Modellreihe")
    col_total = next(i for i, h in enumerate(types) if h == "Insgesamt")
    col_bev = next(i for i, h in enumerate(types) if "Elektroantrieb (BEV)" in h)
    out, brand = [], None
    first_data = max(label_row, type_row) + 1
    while first_data < len(rows) and not (rows[first_data][col_brand] or rows[first_data][col_model]):
        first_data += 1
    for r in rows[first_data:]:
        if r[col_brand]:
            brand = str(r[col_brand]).strip()
        model = str(r[col_model] or "").strip()
        if not brand or not model or "ZUSAMMEN" in brand or brand.upper().startswith("INSGESAMT"):
            continue
        out.append((brand, model, _number(r[col_bev]), _number(r[col_total])))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="start", default="2019-01")
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    links = {m: u for m, u in file_links().items() if m >= args.start}
    today = date.today().isoformat()
    for month in sorted(links):
        path = RAW / f"fz10_{month}.xlsx"
        if path.exists():
            continue
        time.sleep(CRAWL_DELAY)
        path.write_bytes(fetch(links[month]))
        print(f"downloaded {month}", flush=True)
    rows = []
    for month in sorted(links):
        for brand, model, bev, total in parse(RAW / f"fz10_{month}.xlsx"):
            if bev:
                rows.append([month, brand, model, bev, total, links[month].split("?")[0], today])
    with DEST.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["year_month", "brand", "model_series", "bev_units", "total_units", "source_url", "retrieved_on"])
        writer.writerows(rows)
    print(f"{len(rows)} rows, {min(links)}..{max(links)} -> {DEST.relative_to(ROOT)}")
    with BRANDS_DEST.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["year_month", "brand", "total_units", "bev_units", "source_url", "retrieved_on"])
        for month in sorted(links):
            for brand, total, bev in parse_totals(RAW / f"fz10_{month}.xlsx"):
                writer.writerow([month, brand, total, bev, links[month].split("?")[0], today])
    print(f"brand and Germany totals -> {BRANDS_DEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
