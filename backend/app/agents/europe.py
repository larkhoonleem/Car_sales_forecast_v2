"""Germany → Europe: the EU targets are forecast for all of Europe (EU + EFTA + UK).

Quantitative model sales exist only for Germany (KBA), so German sales are the proxy and every EU
number is converted to Europe:
  Europe units = German units × market ratio(month) × brand factor
  market ratio  Europe BEV registrations ÷ German BEV registrations in that month (Ember, by country).
                A past month uses its own ratio. A forecast month uses the ratio of the same calendar
                month one year earlier (keeps seasonality, e.g. the UK plate-change months March and
                September); the range is the lowest and highest same-month ratio of the last three years.
  brand factor  data/ontology/europe_scale.csv: how a brand's Europe/Germany ratio differs from the
                market's (model row > brand row > "*"). 1.0 when no brand data exists (verified=no).
Also gives each country's share of European BEV registrations (last 12 months), so a country's policy
can be weighed by its share of the European market.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
COUNTRIES = ROOT / "data/sales/europe_bev_monthly.csv"
SCALE = ROOT / "data/ontology/europe_scale.csv"
MODELS = ROOT / "data/ontology/models.csv"


def _shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    k = y * 12 + m - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def _stamp(*paths: Path) -> tuple:
    return tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in paths)


@lru_cache(maxsize=2)
def _data(stamp: tuple) -> dict[str, Any]:
    europe: dict[str, float] = {}
    germany: dict[str, float] = {}
    by_country: dict[str, dict[str, float]] = {}
    count: dict[str, int] = {}
    if COUNTRIES.exists():
        with COUNTRIES.open(encoding="utf-8") as handle:
            for r in csv.DictReader(handle):
                if not r["bev_units"]:
                    continue
                v, m = float(r["bev_units"]), r["year_month"]
                europe[m] = europe.get(m, 0) + v
                count[m] = count.get(m, 0) + 1
                by_country.setdefault(r["country"], {})[m] = v
                if r["country"] == "Germany":
                    germany[m] = v
    ratio = {m: europe[m] / germany[m] for m in germany if germany[m] and m in europe}
    scale = list(csv.DictReader(SCALE.open(encoding="utf-8"))) if SCALE.exists() else []
    brands = {r["target"]: r.get("brand", "") for r in csv.DictReader(MODELS.open(encoding="utf-8"))} if MODELS.exists() else {}
    return {"ratio": ratio, "europe": europe, "germany": germany, "by_country": by_country, "count": count,
            "countries": len(by_country), "scale": scale, "brands": brands}


def data() -> dict[str, Any]:
    return _data(_stamp(COUNTRIES, SCALE, MODELS))


def brand_factor(model: str) -> dict[str, Any]:
    d = data()
    brand = d["brands"].get(model, "")
    rows = {r["scope"]: r for r in d["scale"]}
    row = rows.get(model) or rows.get(brand) or rows.get("*") or {"scope": "*", "factor": "1.0", "basis": "기본", "verified": "no"}
    return {"scope": row["scope"], "factor": float(row["factor"] or 1.0), "basis": row.get("basis", ""),
            "source": row.get("source", ""), "verified": row.get("verified", "no")}


def month_ratio(month: str, last: str) -> tuple[float | None, float | None, float | None, str]:
    """(ratio, low, high, how) for one month; past months use their own ratio, later months the same month a year earlier."""
    r = data()["ratio"]
    if month <= last and month in r:
        return r[month], r[month], r[month], "실측 비율"
    ref = month
    while ref > last:
        ref = _shift(ref, -12)
    same = [r[m] for m in (ref, _shift(ref, -12), _shift(ref, -24)) if m in r]
    if not same:
        return None, None, None, "비율 없음"
    return r.get(ref, same[0]), min(same), max(same), f"{ref} 비율(같은 달)"


def shares(last: str, top: int = 12) -> dict[str, float]:
    """Each country's share (%) of European BEV registrations over the 12 months to `last`."""
    d = data()
    months = [_shift(last, -i) for i in range(12)]
    tot = {c: sum(v.get(m, 0) for m in months) for c, v in d["by_country"].items()}
    allv = sum(tot.values())
    return {c: round(v / allv * 100, 1) for c, v in sorted(tot.items(), key=lambda x: -x[1])[:top]} if allv else {}


def summary(model: str, last: str) -> dict[str, Any]:
    d = data()
    r = d["ratio"]
    months = [_shift(last, -i) for i in range(11, -1, -1)]
    e12, g12 = sum(d["europe"].get(m, 0) for m in months), sum(d["germany"].get(m, 0) for m in months)
    bf = brand_factor(model)
    return {"ratio_12m": round(e12 / g12, 2) if g12 else None,
            "ratio_by_month": {m: round(r[m], 3) for m in months if m in r},
            "brand": bf, "factor_12m": round(e12 / g12 * bf["factor"], 2) if g12 else None,
            "countries": d["countries"], "last_month": max(r) if r else None, "shares": shares(last),
            "method": "유럽(EU+EFTA+UK) BEV ÷ 독일 BEV (Ember) × 브랜드 계수. 과거 달은 그 달 비율, 예측 달은 1년 전 같은 달 비율, "
                      "범위는 최근 3년 같은 달 비율의 최저~최고."}
