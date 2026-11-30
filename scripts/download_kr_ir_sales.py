"""Korean domestic monthly sales by model from the Hyundai and Kia IR sites.

Both companies publish one "sales by model" Excel file per year on their IR pages (robots.txt allows it):
  Hyundai  https://www.hyundai.com/worldwide/ko/company/ir/ir-resources/sales-results
  Kia      https://worldwide.kia.com/ko/company/investor-relations/library/performance-and-plans

Writes
  data/raw/kr_ir/{hmc,kia}_<year>.xlsx      the downloaded files
  data/sales/kr_model_monthly.csv           wide: year_month, one column per target + each maker's domestic total

Run:  .venv/bin/python scripts/download_kr_ir_sales.py [--no-download]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "kr_ir"
OUT = ROOT / "data" / "sales" / "kr_model_monthly.csv"
SOURCES = ROOT / "data" / "sales" / "sources.csv"
UA = {"User-Agent": "Mozilla/5.0 (research client)"}
YEARS = range(2021, date.today().year + 1)  # IONIQ 5 went on sale in 2021

HMC_LIST = "https://www.hyundai.com/wsvc/ww/salesPerformance.list.do"
HMC_PAGE = "https://www.hyundai.com/worldwide/ko/company/ir/ir-resources/sales-results"
KIA_LIST = "https://worldwide.kia.com/api/investors/business-sales-results?year={year}&page=0&language=ko"
KIA_FILES = "https://worldwide.kia.com/files/"
KIA_PAGE = "https://worldwide.kia.com/ko/company/investor-relations/library/performance-and-plans"

# column -> (maker, model row patterns summed together; rows are read from the domestic section only)
COLUMNS = {
    "Hyundai_Ioniq5_KR": ("hmc", [r"^IONIQ 5 \(NE\)$", r"^IONIQ 5 N \(NE N\)$"]),
    "Hyundai_Ioniq9_KR": ("hmc", [r"^IONIQ 9 \(ME"]),
    "Kia_EV6_KR": ("kia", [r"^EV6$"]),
    "Kia_EV9_KR": ("kia", [r"^EV9$"]),
    # Kia EVs that compete with the targets at home (KR competitors)
    "Kia_EV3_KR": ("kia", [r"^EV3$"]),
    "Kia_EV4_KR": ("kia", [r"^EV4$"]),
    "Kia_EV5_KR": ("kia", [r"^EV5$"]),
}
TOTALS = {"Hyundai_KR_total": "hmc", "Kia_KR_total": "kia"}


def _get(url: str, data: bytes | None = None) -> bytes:
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for year in YEARS:
        body = urllib.parse.urlencode({"lang": "ko", "year": year}).encode()
        rows = json.loads(_get(HMC_LIST, body))["data"]["list"]
        if rows and rows[0].get("attrSalesModelValue"):
            (RAW / f"hmc_{year}.xlsx").write_bytes(_get("https://www.hyundai.com" + rows[0]["attrSalesModelValue"]))
            print("hmc", year, "ok")
        time.sleep(1)
    found: dict[int, str] = {}
    for year in [0, *YEARS]:  # year=0 is the latest list; the current year can be missing from its own year filter
        for e in json.loads(_get(KIA_LIST.format(year=year)))["data"]["list"]:
            if e["type"] != "sales":
                continue
            for f in e["files"]:
                if "차종별" in unicodedata.normalize("NFC", f["title"]):
                    found[int(e["year"])] = f["path"]
        time.sleep(1)
    for year, path in sorted(found.items()):
        if year in YEARS:
            (RAW / f"kia_{year}.xlsx").write_bytes(_get(KIA_FILES + path))
            print("kia", year, "ok")
            time.sleep(1)


def _num(x) -> int | None:
    if x is None or str(x).strip() in ("", "-"):
        return None
    try:
        return int(round(float(str(x).replace(",", ""))))
    except ValueError:
        return None


def _months(header: tuple) -> dict[int, int]:
    """column index -> month number, from the header row ('Jan.' / 'Jan' ...)."""
    names = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    out = {}
    for j, x in enumerate(header):
        k = str(x or "").strip().lower().rstrip(".")[:3]
        if k in names and j not in out:
            out[j] = names.index(k) + 1
    return out


def _labels(row: tuple, first_month_col: int) -> list[str]:
    # text cells left of January (Kia puts the yearly total there too: skip numbers)
    return [str(x).strip() for x in row[:first_month_col] if isinstance(x, str) and x.strip()]


def parse(maker: str, year: int) -> tuple[dict[str, dict[str, int]], dict[str, int]]:
    """{model label: {YYYY-MM: units}} for the domestic section, plus the maker's domestic total."""
    ws = openpyxl.load_workbook(RAW / f"{maker}_{year}.xlsx", read_only=True, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    hi = next(i for i, r in enumerate(rows) if len(_months(r)) >= 12)
    cols = _months(rows[hi])
    first = min(cols)
    models: dict[str, dict[str, int]] = {}
    total: dict[str, int] = {}

    def values(r):
        return {f"{year}-{m:02d}": v for j, m in cols.items() if j < len(r) and (v := _num(r[j])) is not None}

    if maker == "hmc":  # 'Domestic' header ... 'Total' ... 'Export'
        inside = False
        for r in rows[hi + 1:]:
            lab = _labels(r, first)
            if not lab:
                continue
            if lab[0] == "Domestic":
                inside = True
                continue
            if not inside:
                continue
            if lab[0] == "Total":
                total = values(r)
                break
            models.setdefault(lab[-1], {}).update(values(r))
    else:  # model rows ... 'Domestic' subtotal row, then the export section
        for r in rows[hi + 1:]:
            lab = _labels(r, first)
            if not lab:
                continue
            if lab[0] == "Domestic":
                total = values(r)
                break
            models.setdefault(lab[-1], {}).update(values(r))
    # months not reported yet come as 0 in the maker's total row: drop them
    total = {m: v for m, v in total.items() if v > 0}
    return models, total


def build() -> None:
    series: dict[str, dict[str, int]] = {c: {} for c in [*COLUMNS, *TOTALS]}
    for year in YEARS:
        for maker in ("hmc", "kia"):
            if not (RAW / f"{maker}_{year}.xlsx").exists():
                continue
            models, total = parse(maker, year)
            reported = set(total)
            for col, (mk, pats) in COLUMNS.items():
                if mk != maker:
                    continue
                for label, vals in models.items():
                    if any(re.search(p, label) for p in pats):
                        for m, v in vals.items():
                            if m in reported:
                                series[col][m] = series[col].get(m, 0) + v
            for col, mk in TOTALS.items():
                if mk == maker:
                    series[col].update(total)
    months = sorted({m for s in series.values() for m in s})
    # a model's months before its first sale stay blank (same as the US files)
    first = {c: min((m for m, v in s.items() if v > 0), default=None) for c, s in series.items()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["year_month", *series])
        for m in months:
            w.writerow([m, *[(s.get(m, "") if first[c] and m >= first[c] else "") for c, s in series.items()]])
    print(f"wrote {OUT.relative_to(ROOT)}: {months[0]} .. {months[-1]}")
    for c in series:
        print(f"  {c}: from {first[c]}, last {series[c].get(months[-1])}")
    _sources(months[-1])


def _sources(last: str) -> None:
    rows = list(csv.DictReader(SOURCES.open(encoding="utf-8")))
    fields = list(rows[0].keys())
    rows = [r for r in rows if r["geography"] != "South Korea"]
    today = date.today().isoformat()
    for col, (maker, _) in COLUMNS.items():
        page, name = (HMC_PAGE, "Hyundai IR") if maker == "hmc" else (KIA_PAGE, "Kia IR")
        first = next((r for r in csv.DictReader(OUT.open(encoding="utf-8")) if r[col]), {}).get("year_month", "")
        rows.append({"series": col, "geography": "South Korea", "granularity": "model-month", "source_name": name,
                     "source_url": page, "retrieved_on": today,
                     "notes": f"{first} through {last}; domestic (내수) sales from the yearly sales-by-model Excel."})
    for col, maker in TOTALS.items():
        page, name = (HMC_PAGE, "Hyundai IR") if maker == "hmc" else (KIA_PAGE, "Kia IR")
        rows.append({"series": col, "geography": "South Korea", "granularity": "brand-month", "source_name": name,
                     "source_url": page, "retrieved_on": today,
                     "notes": f"2021-01 through {last}; the maker's domestic total, all powertrains."})
    with SOURCES.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-download", action="store_true", help="parse files already in data/raw/kr_ir")
    args = ap.parse_args()
    if not args.no_download:
        download()
    build()
