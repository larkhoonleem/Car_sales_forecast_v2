#!/usr/bin/env python3
"""Selling days (real, from the calendar) and SYNTHETIC supply series for rules H3, H4, H12 and H14.

data/signals/selling_days.csv
    selling_days per market and month, 2017-01 .. 2028-12.
    US: days except Sundays and New Year, Memorial Day, Independence Day, Labor Day, Thanksgiving,
        Christmas (the industry's selling-day convention).
    EU: German working days (Mon-Fri except national holidays), because the European quantity is the
        German KBA registrations proxy.

data/signals/synthetic_supply.csv   ** SYNTHETIC — replace with real data **
    days_supply, incentive_per_unit and backorder_index per market:brand and month, 2019-01 .. last month.
    Made with a fixed seed so every run gives the same numbers: a chip-shortage trough in 2021-2022,
    restocking in 2023-2024 and brand-specific noise. source = "SYNTHETIC". The engine shows signals
    from these series but applies no size to them until real data replaces them (rules.yaml apply_synthetic).
"""

from __future__ import annotations

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/signals"
BRANDS = {"US": ["Hyundai", "Kia", "Ford", "Tesla", "Toyota", "Chevrolet", "Honda", "Cadillac", "Rivian"],
          "EU": ["Hyundai", "Kia", "Ford", "Tesla", "VW", "Skoda", "Audi", "Mercedes", "Volvo"]}


def easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def nth_weekday(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def last_weekday(y: int, m: int, weekday: int) -> date:
    d = date(y, m + 1, 1) - timedelta(days=1) if m < 12 else date(y, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def holidays(y: int, market: str) -> set[date]:
    if market == "US":
        return {date(y, 1, 1), last_weekday(y, 5, 0), date(y, 7, 4), nth_weekday(y, 9, 0, 1), nth_weekday(y, 11, 3, 4), date(y, 12, 25)}
    e = easter(y)
    return {date(y, 1, 1), e - timedelta(days=2), e + timedelta(days=1), date(y, 5, 1), e + timedelta(days=39),
            e + timedelta(days=50), date(y, 10, 3), date(y, 12, 25), date(y, 12, 26)}


def selling_days(y: int, m: int, market: str) -> int:
    d, n, off = date(y, m, 1), 0, holidays(y, market)
    while d.month == m:
        if d not in off and (d.weekday() != 6 if market == "US" else d.weekday() < 5):
            n += 1
        d += timedelta(days=1)
    return n


def months(first: str, last: str) -> list[str]:
    out, (y, m) = [], map(int, first.split("-"))
    while f"{y}-{m:02d}" <= last:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def main(last: str = "2026-10") -> None:
    rows = [{"series": "selling_days", "target": mk, "month": mo, "value": selling_days(int(mo[:4]), int(mo[5:]), mk),
             "unit": "days", "published_on": "", "source": "calendar (US industry selling days / DE working days)"}
            for mk in ("US", "EU") for mo in months("2017-01", "2028-12")]
    with (OUT / "selling_days.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    rng = random.Random(20261128)
    synth = []
    for market, brands in BRANDS.items():
        for brand in brands:
            base_ds, base_inc = rng.uniform(45, 70), rng.uniform(1500, 4000) * (0.8 if market == "EU" else 1)
            for i, mo in enumerate(months("2019-01", last)):
                t = i / 12
                shortage = math.exp(-((t - 2.9) ** 2) / 0.5)  # deepest around late 2021 / 2022
                season = 4 * math.sin(2 * math.pi * (int(mo[5:]) - 3) / 12)
                ds = max(12, base_ds * (1 - 0.65 * shortage) + 8 * max(0, t - 4.5) + season + rng.gauss(0, 3))
                inc = max(200, base_inc * (1 - 0.6 * shortage) * (1 + 0.08 * max(0, t - 4.5)) + rng.gauss(0, 150))
                back = max(0, 100 * shortage + rng.gauss(0, 6) + (10 if ds < 30 else 0))
                for series, value, unit in (("days_supply", ds, "days"), ("incentive_per_unit", inc, "USD/EUR"), ("backorder_index", back, "index")):
                    synth.append({"series": series, "target": f"{market}:{brand}", "month": mo, "value": round(value, 1), "unit": unit,
                                  "published_on": "", "source": "SYNTHETIC"})
    with (OUT / "synthetic_supply.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(synth[0]))
        writer.writeheader()
        writer.writerows(synth)
    print(f"selling_days {len(rows)} rows, synthetic_supply {len(synth)} rows")


if __name__ == "__main__":
    main()
