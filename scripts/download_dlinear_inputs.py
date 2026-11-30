#!/usr/bin/env python3
"""Download the driver series the per-model DLinear models use as inputs (stage 1).

Each model's inputs: (1) the model's own sales, (2) its maker's total sales (EV + ICE),
(3) its maker's EV sales, (4) the region's total sales, (5) the region's EV sales.
This script fetches what (1) does not already cover:

  data/sales/us_brand_monthly.csv          GoodCarBadCar U.S. brand totals (competitor brands;
                                           Hyundai/Kia/Genesis come from download_gcbc_sales.py)
  data/sales/us_bev_nameplates_monthly.csv GoodCarBadCar U.S. BEV nameplates not already in the
                                           target files, summed per brand for input (3)
  data/sales/region_monthly.csv            Ember monthly registrations (all drivetrains, BEV, PHEV)
                                           for the United States, Germany and the EU. CC-BY-4.0.

Germany's maker and region totals come from the KBA files (scripts/download_kba_fz10.py writes
data/sales/de_kba_brand_monthly.csv). Series stop at their last reported month; nothing is filled.
Makers that report quarterly (Tesla, GM, Rivian) can lag a month or more.
"""

from __future__ import annotations

import csv
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

from download_gcbc_sales import BASE, START_YEAR, fetch, month_range, observed, us_monthly

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "sales"
SOURCES = DEST / "sources.csv"
EMBER_URL = "https://files.ember-energy.org/public-downloads/transport/outputs/monthly_ev_sales.csv"
EMBER_AREAS = {"United States": "US", "Germany": "DE", "EU": "EU", "South Korea": "KR"}
# Europe as the target market: EU members + EFTA (Norway, Switzerland, Iceland) + United Kingdom (ACEA's EU+EFTA+UK)
EUROPE_EXTRA = {"United Kingdom", "Norway", "Switzerland", "Iceland"}

BRANDS = {
    "Tesla": "tesla-us-sales-figures", "Toyota": "toyota-us-sales-figures", "Ford": "ford-us-sales-figures",
    "Chevrolet": "chevrolet-us-sales-figures", "Cadillac": "cadillac-us-sales-figures",
    "Honda": "honda-us-sales-figures", "Rivian": "rivian-us-sales-figures",
}
# U.S. BEV nameplates GoodCarBadCar lists on their own page and the target files do not already hold.
# Not separable on GoodCarBadCar (counted inside a mixed nameplate): Ford F-150 Lightning and E-Transit,
# Chevrolet Silverado EV and Bolt, Hyundai Kona Electric, Kia Niro EV.
BEV_NAMEPLATES = {
    "Cadillac_Optiq": "cadillac-optiq", "Cadillac_Vistiq": "cadillac-vistiq", "Cadillac_EscaladeIQ": "cadillac-escalade-iq",
    "Chevrolet_BlazerEV": "chevrolet-blazer-ev",
}


def _last_month() -> str:
    with (DEST / "hyundai_us_brand_monthly.csv").open(encoding="utf-8") as handle:
        return max(r["year_month"] for r in csv.DictReader(handle))


def _write_wide(path: Path, columns: dict[str, dict[str, int]], last: str) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["year_month", *columns])
        for month in month_range(f"{START_YEAR}-01", last):
            writer.writerow([month, *(columns[c].get(month, "") for c in columns)])


def gcbc(pages: dict[str, str], last: str, kind: str) -> tuple[dict[str, dict[str, int]], list[dict[str, str]]]:
    columns, sources, today = {}, [], date.today().isoformat()
    for column, slug in pages.items():
        slug = slug if slug.endswith("sales-figures") else f"{slug}-sales-figures"
        page = fetch(slug)
        series = observed(us_monthly(page), last) if page else {}
        # Trailing zeros are months the page has not reported yet (quarterly reporters), not zero sales
        while series and series[max(series)] == 0:
            series.pop(max(series))
        time.sleep(1)
        if not series:
            print(f"  {column}: no U.S. monthly table, skipped")
            continue
        columns[column] = series
        sources.append({"series": column, "geography": "United States", "granularity": kind, "source_name": "GoodCarBadCar",
                        "source_url": f"{BASE}/{slug}/", "retrieved_on": today,
                        "notes": f"{min(series)} through {max(series)}; DLinear input."})
        print(f"  {column}: {min(series)}..{max(series)}")
    return columns, sources


def ember() -> list[dict[str, str]]:
    request = Request(EMBER_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; sales-research-script)"})
    with urlopen(request, timeout=120) as response:
        rows = list(csv.DictReader(response.read().decode("utf-8").splitlines()))
    kinds = {"All drivetrains": "all_units", "Battery electric": "bev_units", "Plug-in hybrid": "phev_units"}
    table: dict[tuple[str, str], dict[str, str]] = {}
    for r in rows:
        if r["Area"] in EMBER_AREAS and r["Data frequency"] == "Monthly" and r["Drivetrain"] in kinds and r["Registrations"]:
            key = (EMBER_AREAS[r["Area"]], r["Date"][:7])
            table.setdefault(key, {"area": key[0], "year_month": key[1]})[kinds[r["Drivetrain"]]] = r["Registrations"]
    out = [table[k] for k in sorted(table)]
    with (DEST / "region_monthly.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["area", "year_month", "all_units", "bev_units", "phev_units"])
        writer.writeheader()
        writer.writerows(out)
    for area in EMBER_AREAS.values():
        months = [r["year_month"] for r in out if r["area"] == area]
        print(f"  Ember {area}: {min(months)}..{max(months)}")
    europe(rows)
    return [{"series": "europe_bev_countries", "geography": "EU+EFTA+UK", "granularity": "country-month",
             "source_name": "Ember (CC-BY-4.0)", "source_url": EMBER_URL, "retrieved_on": date.today().isoformat(),
             "notes": "BEV and all-drivetrain registrations per European country; Germany -> Europe conversion of the KBA proxy."}] + \
           [{"series": f"region_{area}", "geography": area, "granularity": "region-month", "source_name": "Ember (CC-BY-4.0)",
             "source_url": EMBER_URL, "retrieved_on": date.today().isoformat(),
             "notes": "Monthly registrations: all drivetrains, BEV, PHEV. DLinear inputs (4) and (5)."} for area in EMBER_AREAS.values()]


def europe(rows: list[dict[str, str]]) -> None:
    """data/sales/europe_bev_monthly.csv: one row per European country and month (BEV, all drivetrains)."""
    kinds = {"All drivetrains": "all_units", "Battery electric": "bev_units"}
    table: dict[tuple[str, str], dict[str, str]] = {}
    for r in rows:
        member = r.get("EU member") == "True" or r["Area"] in EUROPE_EXTRA
        if (member and r["Area"] != "EU" and r["Area type"] == "Country or economy" and r["Data frequency"] == "Monthly"
                and r["Drivetrain"] in kinds and r["Registrations"]):
            key = (r["Area"], r["Date"][:7])
            table.setdefault(key, {"country": key[0], "year_month": key[1], "eu_member": r.get("EU member")})[kinds[r["Drivetrain"]]] = r["Registrations"]
    out = [table[k] for k in sorted(table, key=lambda k: (k[1], k[0]))]
    with (DEST / "europe_bev_monthly.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["country", "year_month", "eu_member", "bev_units", "all_units"])
        writer.writeheader()
        writer.writerows(out)
    print(f"  Ember Europe: {len({r['country'] for r in out})} countries, {out[0]['year_month']}..{out[-1]['year_month']}")


def main() -> None:
    last = _last_month()
    print("Brands")
    brands, s1 = gcbc(BRANDS, last, "brand-month")
    _write_wide(DEST / "us_brand_monthly.csv", brands, last)
    print("BEV nameplates")
    bev, s2 = gcbc(BEV_NAMEPLATES, last, "model-month")
    _write_wide(DEST / "us_bev_nameplates_monthly.csv", bev, last)
    print("Ember")
    s3 = ember()
    new = s1 + s2 + s3
    with SOURCES.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames, [r for r in reader if r["series"] not in {s["series"] for s in new}]
    with SOURCES.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows + new)


if __name__ == "__main__":
    import sys
    if "--ember-only" in sys.argv:
        ember()
    else:
        main()
