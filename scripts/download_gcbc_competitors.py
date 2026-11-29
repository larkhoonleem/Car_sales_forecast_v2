#!/usr/bin/env python3
"""Download U.S. monthly sales of the EV competitors from GoodCarBadCar.

Competitors of the SK On primary cars (see data/ontology/targets.csv), chosen on
2026-11-27: GoodCarBadCar has a U.S. monthly table and average sales were at
least 1,000 units a month over 2025-10..2026-09. Uses the same page parser as
download_gcbc_sales.py and cuts every series at the latest month in the
Hyundai brand file, so competitors and primary cars end on the same month.

Writes data/sales/competitor_us_model_monthly.csv (wide, one column per model)
and replaces these series' rows in data/sales/sources.csv.
"""

from __future__ import annotations

import csv
import time
from datetime import date

from download_gcbc_sales import BASE, DEST, START_YEAR, fetch, month_range, observed, us_monthly

COMPETITORS = {
    "Tesla_ModelY": "tesla-model-y",
    "Toyota_bZ4X": "toyota-bz4x",
    "Ford_MustangMachE": "ford-mustang-mach-e",
    "Rivian_R1S": "rivian-r1s",
    "Chevrolet_EquinoxEV": "chevrolet-equinox-ev",
    "Honda_Prologue": "honda-prologue",
    "Cadillac_Lyriq": "cadillac-lyriq",
}
OUT = DEST / "competitor_us_model_monthly.csv"
SOURCES = DEST / "sources.csv"


def main() -> None:
    with (DEST / "hyundai_us_brand_monthly.csv").open(encoding="utf-8") as handle:
        last_month = max(r["year_month"] for r in csv.DictReader(handle))
    today = date.today().isoformat()
    columns, new_sources = {}, []
    for column, slug in COMPETITORS.items():
        slug = f"{slug}-sales-figures"
        page = fetch(slug)
        series = observed(us_monthly(page), last_month) if page else {}
        time.sleep(1)
        if not series:
            print(f"  {column}: no U.S. monthly table found, skipped")
            continue
        columns[column] = series
        new_sources.append({"series": column, "geography": "United States", "granularity": "model-month",
                            "source_name": "GoodCarBadCar", "source_url": f"{BASE}/{slug}/", "retrieved_on": today,
                            "notes": f"{min(series)} through {max(series)}; blank before first sale. EV competitor."})
        print(f"  {column}: {min(series)}..{max(series)}")
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["year_month", *columns])
        for month in month_range(f"{START_YEAR}-01", last_month):
            writer.writerow([month, *(columns[c].get(month, "") for c in columns)])

    with SOURCES.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames, [r for r in reader if r["series"] not in columns]
    with SOURCES.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows + new_sources)


if __name__ == "__main__":
    main()
