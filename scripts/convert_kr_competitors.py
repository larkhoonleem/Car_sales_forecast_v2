"""Korean competitor registrations (imported EVs) from the user's monthly model files.

Inputs  data/raw/kr_competitors/competition_car_sales_korea_v1.csv
          period (e.g. "Nov-25"), dim1 = model, dim2 = brand, dim3 = 국산/수입, value; every model, 2025-11 onward
        data/raw/kr_competitors/competition_car_sales_korea_v2.csv
          s_autogroup, s_maker, s_model, year, month, value; Tesla Model 3/Y, BYD, Zeekr only, longer history
        Both are registration based (KAIDA / 국토부); a blank value means no registration that month.
Merge   data/raw/kr_competitors/competition_car_sales_korea.csv (v1 format): v1 for every month it covers,
        v2 only for the months before v1 starts. v2's MODEL Y leaves out Model Y L (e.g. 2026-09: 2,731 vs
        KAIDA's 11,157 = Model Y L 8,690 + Premium 2,467), so v1 wins where both have a month.
Output  data/sales/kr_competitor_monthly.csv
        wide: year_month, one column per competitor + each competitor brand's total (all its models)

Run:  .venv/bin/python scripts/convert_kr_competitors.py
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAWDIR = ROOT / "data" / "raw" / "kr_competitors"
V1, V2 = RAWDIR / "competition_car_sales_korea_v1.csv", RAWDIR / "competition_car_sales_korea_v2.csv"
SRC = RAWDIR / "competition_car_sales_korea.csv"
# v2 (maker, model) -> v1 (brand, model)
V2_NAMES = {("Tesla", "MODEL Y"): ("Tesla", "Model Y"), ("Tesla", "MODEL 3"): ("Tesla", "Model 3"),
            ("BYD", "ATTO 3"): ("BYD", "Atto 3"), ("BYD", "SEAL"): ("BYD", "Seal"), ("BYD", "SEALION 7"): ("BYD", "Sealion 7"),
            ("Zeekr", "7X"): ("Zeekr", "7X")}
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


def period(ym: str) -> str:
    y, m = ym.split("-")
    return f"{MONTHS[int(m) - 1]}-{y[2:]}"


def merge() -> None:
    """Write SRC (v1 format) from v1 plus v2's months before v1 starts."""
    v1 = list(csv.DictReader(V1.open(encoding="utf-8-sig")))
    start = min(year_month(r["period"]) for r in v1)
    extra = []
    for r in csv.DictReader(V2.open(encoding="utf-8-sig")):
        ym = f"{r['year']}-{int(r['month']):02d}"
        name = V2_NAMES.get((r["s_maker"].strip(), r["s_model"].strip()))
        if name and ym < start:
            extra.append({"period": period(ym), "dim1": name[1], "dim2": name[0], "dim3": "수입", "value": r["value"]})
    extra.sort(key=lambda r: year_month(r["period"]))
    with SRC.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["period", "dim1", "dim2", "dim3", "value"])
        w.writeheader()
        w.writerows(extra + v1)
    print(f"merged {SRC.relative_to(ROOT)}: v2 {len(extra)} rows before {start} + v1 {len(v1)} rows")


def main() -> None:
    merge()
    rows = list(csv.DictReader(SRC.open(encoding="utf-8-sig")))
    present = sorted({year_month(r["period"]) for r in rows})
    months, m = [], present[0]  # every month in the range: a month with no row at all had no registrations
    while m <= present[-1]:
        months.append(m)
        y, mo = map(int, m.split("-"))
        m = f"{y + mo // 12}-{mo % 12 + 1:02d}"
    value = {}
    for r in rows:
        v = (r["value"] or "").replace(",", "").strip()
        value[(r["dim2"].strip(), r["dim1"].strip(), year_month(r["period"]))] = int(float(v)) if v else 0
    series: dict[str, dict[str, int]] = {}
    for col, (brand, model) in COLUMNS.items():
        series[col] = {m: value.get((brand, model, m), 0) for m in months}
    # before v1 only some models are reported (Tesla Model 3/Y, three BYD models), so brand totals there
    # are the sum of those models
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
