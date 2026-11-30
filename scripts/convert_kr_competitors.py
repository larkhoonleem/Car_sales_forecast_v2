"""Korean competitor registrations (imported EVs) from the user's monthly model file.

Input   data/raw/kr_competitors/competition_car_sales_korea.csv
        long format: period (e.g. "Nov-25"), dim1 = model, dim2 = brand, dim3 = 국산/수입, value = registrations
        (registration based, like KAIDA / 국토부; a blank value means no registration that month)
Output  data/sales/kr_competitor_monthly.csv
        wide: year_month, one column per competitor + each competitor brand's total (all its models)

Run:  .venv/bin/python scripts/convert_kr_competitors.py
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "raw" / "kr_competitors" / "competition_car_sales_korea.csv"
OUT = ROOT / "data" / "sales" / "kr_competitor_monthly.csv"
SOURCES = ROOT / "data" / "sales" / "sources.csv"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# column -> (brand, model) as written in the file
COLUMNS = {
    "Tesla_ModelY_KR": ("Tesla", "Model Y"),
    "Tesla_Model3_KR": ("Tesla", "Model 3"),
    "Tesla_ModelX_KR": ("Tesla", "Model X"),
    "BYD_Atto3_KR": ("BYD", "Atto 3"),
    "BYD_Seal_KR": ("BYD", "Seal"),
    "BYD_Sealion6_KR": ("BYD", "Sealion 6"),
    "BYD_Sealion7_KR": ("BYD", "Sealion 7"),
    "BYD_Dolphin_KR": ("BYD", "돌핀"),
    "Zeekr_7X_KR": ("Zeekr", "7X"),
}
BRANDS = ["Tesla", "BYD", "Zeekr"]  # all-EV brands: the brand total is also the maker's EV total


def year_month(period: str) -> str:
    mon, yy = period.strip().split("-")
    return f"20{yy}-{MONTHS.index(mon[:3]) + 1:02d}"


def main() -> None:
    rows = list(csv.DictReader(SRC.open(encoding="utf-8-sig")))
    months = sorted({year_month(r["period"]) for r in rows})
    value = {}
    for r in rows:
        v = (r["value"] or "").replace(",", "").strip()
        value[(r["dim2"].strip(), r["dim1"].strip(), year_month(r["period"]))] = int(float(v)) if v else 0
    series: dict[str, dict[str, int]] = {}
    for col, (brand, model) in COLUMNS.items():
        series[col] = {m: value.get((brand, model, m), 0) for m in months}
    for brand in BRANDS:
        series[f"{brand}_KR_total"] = {m: sum(v for (b, _, mm), v in value.items() if b == brand and mm == m) for m in months}
    # before a model's first registration the cell stays blank (not on sale yet), after it a blank month is 0
    first = {c: min((m for m, v in s.items() if v > 0), default=None) for c, s in series.items()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["year_month", *series])
        for m in months:
            w.writerow([m, *[(s[m] if first[c] and m >= first[c] else "") for c, s in series.items()]])
    print(f"wrote {OUT.relative_to(ROOT)}: {months[0]} .. {months[-1]}")
    for c in series:
        print(f"  {c}: from {first[c]}, last {series[c][months[-1]]}")
    _sources(months[0], months[-1], first)


def _sources(start: str, last: str, first: dict[str, str | None]) -> None:
    rows = list(csv.DictReader(SOURCES.open(encoding="utf-8")))
    fields = list(rows[0].keys())
    names = set(COLUMNS) | {f"{b}_KR_total" for b in BRANDS}
    rows = [r for r in rows if r["series"] not in names]
    for col in names:
        rows.append({"series": col, "geography": "South Korea", "granularity": "brand-month" if col.endswith("_total") else "model-month",
                     "source_name": "사용자 제공 (등록 기준)", "source_url": "data/raw/kr_competitors/competition_car_sales_korea.csv",
                     "retrieved_on": date.today().isoformat(),
                     "notes": f"{first[col] or start} through {last}; monthly registrations (KAIDA/국토부 basis), not the makers' sales."})
    with SOURCES.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
