#!/usr/bin/env python3
"""EV purchase-support series for the map node V_EVSUP (market) and V_ELIG (per car), from the MI facts.

Input:  data/evidence/mi/<newest>/MI_SENTENCES_*.jsonl   (copied from MI_FINAL_<date>; category 1 facts)
        data/sales/europe_bev_monthly.csv                (Ember: country weights for Europe)
Output: data/ontology/ev_support_steps.csv  every amount change read from the facts, with its MI observation id
        data/signals/ev_support.csv         monthly series in the signals format:
          ev_support        US  max(30D purchase credit, 45W lease credit), USD
                            EU  Σ country BEV share × national purchase subsidy (DE Umweltbonus federal part,
                                FR bonus écologique standard household, GB Electric Car Grant max), EUR.
                                Countries without amounts in the facts are left out (coverage in the steps file).
          ev_support_model  per target: US 30D credit of the model (USD); EU Σ share × the model's subsidy in GB
                            (ECG band) and FR (ADEME list × FR standard amount), EUR
A change dated on day 1-15 takes effect that month, later in the month from the next month. Values hold until the
next recorded change. GBP is converted at a fixed 1.17 EUR.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MI_DIR = ROOT / "data/evidence/mi"
EUROPE = ROOT / "data/sales/europe_bev_monthly.csv"
STEPS = ROOT / "data/ontology/ev_support_steps.csv"
OUT = ROOT / "data/signals/ev_support.csv"
GBP_EUR = 1.17
LAST = "2026-10"
COUNTRY = {"DE": "Germany", "FR": "France", "GB": "United Kingdom"}
MODEL_TARGET = {
    "US": {"IONIQ5": "Hyundai_Ioniq5", "EV6": "Kia_EV6", "EV9": "Kia_EV9", "IONIQ9": "Hyundai_Ioniq9", "MODEL_Y": "Tesla_ModelY",
           "MACH_E": "Ford_MustangMachE", "R1S": "Rivian_R1S"},
    "EU": {"IONIQ5": "Hyundai_Ioniq5_EU", "EV6": "Kia_EV6_EU", "EV9": "Kia_EV9_EU", "IONIQ9": "Hyundai_Ioniq9_EU",
           "PUMA_GEN_E": "Ford_Puma_EU", "ENYAQ": "Skoda_Enyaq_EU", "EV3": "Kia_EV3_EU", "MODEL_Y": "Tesla_ModelY_EU", "EX30": "Volvo_EX30_EU"},
}
OBS = re.compile(r"F-(\w\w)-SUB-(TAX_CREDIT_PURCHASE|TAX_CREDIT_LEASE|SUBSIDY_BAND|NATIONAL_SUBSIDY)-([A-Z0-9_]+?)(?:-(STANDARD|LOW_INCOME))?@")
STEP = re.compile(r"(\d{4})년\s*(\d{1,2})월(?:\s*(\d{1,2})일)?[^→$£\d]*?[\$£]?\s*([\d,]+)\s*(유로|파운드)?")


def month(y: str, m: str, d: str | None) -> str:
    y, m = int(y), int(m)
    if d and int(d) > 15:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y}-{m:02d}"


def months(first: str, last: str) -> list[str]:
    out, (y, m) = [], map(int, first.split("-"))
    while f"{y}-{m:02d}" <= last:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def facts() -> list[dict]:
    folder = sorted(p for p in MI_DIR.glob("*") if p.is_dir())[-1]
    rows = [json.loads(l) for f in sorted(folder.glob("*.jsonl")) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["category"] == 1]


def steps() -> list[dict]:
    out, seen = [], set()
    for r in facts():
        for obs in r["evidence"]["obs_ids"]:
            m = OBS.match(obs)
            if not m:
                continue
            country, kind, scope, tier = m.groups()
            if country not in ("US", "DE", "FR", "GB") or (tier and tier != "STANDARD"):
                continue
            text = r["text"]
            base = {"country": country, "kind": kind, "scope": scope, "obs": obs, "grade": r["trust"]["level"], "text": text}
            if "최대액은" in text and "→" in text or ("최대액은" in text and "기준" in text and scope == "MARKET"):
                for y, mo, d, amount, unit in STEP.findall(text.split("최대액은", 1)[1]):
                    key = (country, kind, scope, month(y, mo, d))
                    if key not in seen:
                        seen.add(key)
                        out.append({**base, "from": month(y, mo, d), "amount": float(amount.replace(",", "")),
                                    "currency": {"유로": "EUR", "파운드": "GBP"}.get(unit, "GBP" if "£" in text else "USD" if country == "US" else "EUR")})
            elif kind == "SUBSIDY_BAND" and country == "GB":
                if "목록에 없다" in text:
                    key = (country, kind, scope, "2025-08")
                    if key not in seen:
                        seen.add(key)
                        out.append({**base, "from": "2025-08", "amount": 0.0, "currency": "GBP"})
                else:
                    hit = re.search(r"(\d{4})년\s*(\d{1,2})월(?:\s*(\d{1,2})일)?부터.*?£([\d,]+)", text)
                    if hit:
                        key = (country, kind, scope, month(*hit.groups()[:3]))
                        if key not in seen:
                            seen.add(key)
                            out.append({**base, "from": month(*hit.groups()[:3]), "amount": float(hit.group(4).replace(",", "")), "currency": "GBP"})
            elif kind == "SUBSIDY_BAND" and country == "FR":
                hit = re.search(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일 기준", text)
                if hit:
                    key = (country, kind, scope, month(*hit.groups()))
                    if key not in seen:
                        seen.add(key)
                        out.append({**base, "from": month(*hit.groups()), "amount": 1.0 if "올라 있다" in text else 0.0, "currency": "eligible"})
    return sorted(out, key=lambda s: (s["country"], s["kind"], s["scope"], s["from"]))


def path(stps: list[dict], first: str, last: str, before: float | None = None) -> dict[str, float]:
    """Monthly value from step changes; months before the first record get `before` (None = no value)."""
    stps = sorted(stps, key=lambda s: s["from"])
    out, value = {}, before
    earlier = [s for s in stps if s["from"] < first]
    if earlier:  # the amount in force when the range starts
        value = earlier[-1]["amount"] * (GBP_EUR if earlier[-1]["currency"] == "GBP" else 1)
    for mo in months(first, last):
        for s in stps:
            if s["from"] == mo:
                value = s["amount"] * (GBP_EUR if s["currency"] == "GBP" else 1)
        if value is not None:
            out[mo] = value
    return out


def weights() -> dict[str, dict[str, float]]:
    """Country share of European BEV registrations, 12-month rolling, per month."""
    bev: dict[str, dict[str, float]] = {}
    for r in csv.DictReader(EUROPE.open(encoding="utf-8")):
        if r.get("bev_units"):
            bev.setdefault(r["year_month"], {})[r["country"]] = float(r["bev_units"])
    out = {}
    for mo in months("2021-01", LAST):
        window = [m for m in months("2019-01", mo)][-12:]
        tot: dict[str, float] = {}
        for m in window:
            for c, v in bev.get(m, {}).items():
                tot[c] = tot.get(c, 0) + v
        allv = sum(tot.values())
        out[mo] = {c: v / allv for c, v in tot.items()} if allv else {}
    return out


def main() -> None:
    st = steps()
    w = weights()
    rows: list[dict] = []

    def add(series: str, target: str, values: dict[str, float], unit: str, source: str) -> None:
        rows.extend({"series": series, "target": target, "month": m, "value": round(v, 1), "unit": unit, "published_on": "", "source": source}
                    for m, v in values.items())

    # --- US market: the larger of the purchase (30D) and lease (45W) credits
    us30 = path([s for s in st if s["country"] == "US" and s["kind"] == "TAX_CREDIT_PURCHASE" and s["scope"] == "MARKET"], "2021-11", LAST, 7500.0)
    us45 = path([s for s in st if s["country"] == "US" and s["kind"] == "TAX_CREDIT_LEASE" and s["scope"] == "MARKET"], "2021-11", LAST)
    add("ev_support", "US", {m: max(us30.get(m, 0), us45.get(m, 0)) for m in us30}, "USD", "MI A: irs.gov 30D·45W (F-US-SUB-TAX_CREDIT_*-MARKET)")
    # --- US per model: the model's 30D credit
    for code, tid in MODEL_TARGET["US"].items():
        mst = [s for s in st if s["country"] == "US" and s["kind"] == "TAX_CREDIT_PURCHASE" and s["scope"] == code]
        if mst:
            add("ev_support_model", tid, path(mst, "2021-11", LAST), "USD", f"MI A: 30D 차종 이력 (F-US-SUB-TAX_CREDIT_PURCHASE-{code})")
    # --- Europe market: share-weighted national subsidies
    nat = {
        "DE": path([s for s in st if s["country"] == "DE" and s["scope"] == "MARKET"], "2022-07", LAST),
        "FR": path([s for s in st if s["country"] == "FR" and s["kind"] == "NATIONAL_SUBSIDY" and s["scope"] == "MARKET"], "2022-07", LAST),
        "GB": path([s for s in st if s["country"] == "GB" and s["kind"] == "NATIONAL_SUBSIDY" and s["scope"] == "MARKET"], "2022-07", LAST, 0.0),
    }
    eu = {}
    for m in months("2022-07", LAST):
        if all(m in nat[c] for c in nat):
            eu[m] = sum(w[m].get(COUNTRY[c], 0) * nat[c][m] for c in nat)
    add("ev_support", "EU", eu, "EUR", "MI A/B: 독일 Umweltbonus·프랑스 bonus écologique·영국 ECG × Ember 나라별 BEV 비중")
    # --- Europe per model: GB band and FR eligibility (FR list known from 2026-09)
    ecg_start = "2025-08"
    for code, tid in MODEL_TARGET["EU"].items():
        gb = [s for s in st if s["country"] == "GB" and s["kind"] == "SUBSIDY_BAND" and s["scope"] == code]
        fr = [s for s in st if s["country"] == "FR" and s["kind"] == "SUBSIDY_BAND" and s["scope"] == code]
        if not gb and not fr:
            continue
        gbv = path(gb, "2022-07", LAST, 0.0) if gb else {}
        frv = path(fr, "2022-07", LAST, 0.0) if fr else {}
        vals = {}
        for m in months("2022-07", LAST):
            v = 0.0
            if gb:
                v += w[m].get("United Kingdom", 0) * (gbv.get(m, 0) if m >= ecg_start else 0)
            if fr:
                v += w[m].get("France", 0) * frv.get(m, 0) * nat["FR"].get(m, 0)
            vals[m] = v
        add("ev_support_model", tid, vals, "EUR", f"MI A: 영국 ECG Band·프랑스 ADEME 목록 ({code}) × 나라 BEV 비중")
    covered = {c: round(w[LAST].get(COUNTRY[c], 0) * 100, 1) for c in nat}
    with STEPS.open("w", newline="", encoding="utf-8") as h:
        writer = csv.DictWriter(h, fieldnames=["country", "kind", "scope", "from", "amount", "currency", "grade", "obs", "text"])
        writer.writeheader()
        writer.writerows(st)
    with OUT.open("w", newline="", encoding="utf-8") as h:
        writer = csv.DictWriter(h, fieldnames=["series", "target", "month", "value", "unit", "published_on", "source"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"steps {len(st)}, series rows {len(rows)}; Europe coverage (share of BEV, {LAST}): {covered} = {sum(covered.values()):.1f}%")


if __name__ == "__main__":
    main()
