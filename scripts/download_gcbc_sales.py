#!/usr/bin/env python3
"""Download Hyundai, Kia and Genesis U.S. monthly sales from GoodCarBadCar.

Each GoodCarBadCar brand/model page has a "United States" monthly table
(Jan-Dec rows per year). The collector reads that table only (not Canada) and
writes the same file layout as the original Hyundai snapshot:

  data/sales/<brand>_us_brand_monthly.csv   long format with source columns
  data/sales/<brand>_us_brand_training.csv  year_month,<Brand> (DLinear input)
  data/sales/<brand>_us_model_monthly.csv   wide format, one column per model
  data/sales/sources.csv                    one row per series

Months before a nameplate's first sale are left blank (not observed).
GoodCarBadCar revises history, so each run is a snapshot as of today.
GoodCarBadCar's robots.txt allows AI input (ai-input=yes) and disallows training.
"""

from __future__ import annotations

import csv
import html
import re
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "sales"
BASE = "https://www.goodcarbadcar.net"
START_YEAR = 2015
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
BRANDS = {"Hyundai": "hyundai-us-sales-figures", "Kia": "kia-us-sales-figures", "Genesis": "genesis-us-sales-figures"}
MODELS = {
    "hyundai": {
        "Hyundai_Elantra": "hyundai-elantra", "Hyundai_Tucson": "hyundai-tucson", "Hyundai_Kona": "hyundai-kona",
        "Hyundai_Ioniq5": "hyundai-ioniq-5", "Hyundai_Palisade": "hyundai-palisade", "Hyundai_SantaFe": "hyundai-santa-fe",
        "Hyundai_Sonata": "hyundai-sonata", "Hyundai_Venue": "hyundai-venue", "Hyundai_SantaCruz": "hyundai-santa-cruz",
        "Hyundai_Ioniq6": "hyundai-ioniq-6", "Hyundai_Ioniq9": "hyundai-ioniq-9",
    },
    "kia": {
        "Kia_Sportage": "kia-sportage", "Kia_Sorento": "kia-sorento", "Kia_Telluride": "kia-telluride",
        "Kia_K5": "kia-k5", "Kia_Forte": "kia-forte", "Kia_Carnival": "kia-carnival-sedona",
        "Kia_Soul": "kia-soul", "Kia_Seltos": "kia-seltos", "Kia_Niro": "kia-niro-sales-figures-usa-canada", "Kia_EV6": "kia-ev6",
        "Kia_EV9": "kia-ev9",
    },
}
# Kia K4 (2025-) has only an annual table on GCBC; its predecessor Forte is monthly.
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fetch(slug: str) -> str | None:
    request = Request(f"{BASE}/{slug}/", headers={"User-Agent": UA})
    try:
        with urlopen(request, timeout=45) as response:
            return response.read().decode("utf-8", "replace")
    except Exception:
        return None


def us_monthly(page: str) -> dict[str, int]:
    """The first Jan-Dec table after the 'United States' annual table.

    Model pages have U.S. and Canada tables; brand (…-us-sales-figures) pages
    have a single U.S. table whose month header follows an empty header row.
    """
    start = max(page.find("United States calendar-year unit sales"), 0)
    for table in re.findall(r"<table.*?</table>", page[start:], re.S):
        rows = [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
                for r in re.findall(r"<tr.*?</tr>", table, re.S)]
        header = next((i for i, row in enumerate(rows[:3]) if row[1:13] == MONTHS), None)
        if header is not None:
            series = {}
            for row in rows[header + 1:]:
                if not re.fullmatch(r"\d{4}", row[0]) or int(row[0]) < START_YEAR:
                    continue
                for month, cell in enumerate(row[1:13], 1):
                    value = cell.replace(",", "")
                    if value.isdigit():
                        series[f"{row[0]}-{month:02d}"] = int(value)
            return series
    return {}


def observed(series: dict[str, int], last_month: str) -> dict[str, int]:
    """Drop leading zeros (before launch) and months after the latest reported month."""
    first = next((m for m in sorted(series) if series[m] > 0), None)
    return {m: v for m, v in series.items() if first and first <= m <= last_month}


def month_range(first: str, last: str) -> list[str]:
    months, (y, m) = [], map(int, first.split("-"))
    while f"{y}-{m:02d}" <= last:
        months.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def main() -> None:
    today = date.today().isoformat()
    sources: list[dict[str, str]] = []
    brand_series: dict[str, dict[str, int]] = {}
    for brand, slug in BRANDS.items():
        page = fetch(slug)
        series = us_monthly(page) if page else {}
        if series:
            brand_series[brand] = series
        time.sleep(1)
    # The latest month any brand page reports; later cells on the page are unreported zeros.
    last_month = max(m for s in brand_series.values() for m, v in s.items() if v > 0)
    for brand, series in brand_series.items():
        series = observed(series, last_month)
        url = f"{BASE}/{BRANDS[brand]}/"
        with (DEST / f"{brand.lower()}_us_brand_monthly.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["year_month", "sales_units", "brand", "region", "source_name", "source_url", "retrieved_on", "observation_status"])
            for month in sorted(series):
                writer.writerow([month, series[month], brand, "United States", "GoodCarBadCar", url, today, "observed"])
        with (DEST / f"{brand.lower()}_us_brand_training.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["year_month", brand])
            writer.writerows([month, series[month]] for month in sorted(series))
        sources.append({"series": brand, "geography": "United States", "granularity": "brand-month", "source_name": "GoodCarBadCar",
                        "source_url": url, "retrieved_on": today,
                        "notes": f"{min(series)} through {max(series)}; GCBC can revise historical figures."})
        print(f"{brand}: {min(series)}..{max(series)}")

    for group, models in MODELS.items():
        columns: dict[str, dict[str, int]] = {}
        for column, slug in models.items():
            slug = slug if "sales-figures" in slug else f"{slug}-sales-figures"
            page = fetch(slug)
            series = observed(us_monthly(page), last_month) if page else {}
            time.sleep(1)
            if not series:
                print(f"  {column}: no U.S. monthly table found, skipped")
                continue
            columns[column] = series
            sources.append({"series": column, "geography": "United States", "granularity": "model-month",
                            "source_name": "GoodCarBadCar", "source_url": f"{BASE}/{slug}/", "retrieved_on": today,
                            "notes": f"{min(series)} through {max(series)}; blank before first sale."})
            print(f"  {column}: {min(series)}..{max(series)}")
        months = month_range(f"{START_YEAR}-01", last_month)
        with (DEST / f"{group}_us_model_monthly.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["year_month", *columns])
            for month in months:
                writer.writerow([month, *(columns[c].get(month, "") for c in columns)])

    with (DEST / "sources.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["series", "geography", "granularity", "source_name", "source_url", "retrieved_on", "notes"])
        writer.writeheader()
        writer.writerows(sources)


if __name__ == "__main__":
    main()
