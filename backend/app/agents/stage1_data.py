"""Stage 1 inputs: the five monthly series each per-model DLinear model reads.

  (1) target         the model's own sales (U.S., Korea domestic) or BEV registrations (Germany, EU proxy)
  (2) maker_total    its brand's total sales, EV + ICE (Hyundai and Kia separately)
  (3) maker_ev       its brand's EV sales
  (4) region_total   the region's total sales (U.S. and Korea: Ember; Germany: KBA total)
  (5) region_ev      the region's BEV sales

Plain csv reading only (no torch, no app imports), so the PyTorch training script and the
backend's numpy inference assemble exactly the same inputs. Series are aligned from the target's
first month to the last month all five have; nothing is extrapolated. U.S. maker EV is the sum of
the brand's BEV nameplates GoodCarBadCar lists separately (Tesla and Rivian: the whole brand);
nameplates it does not separate are listed in MAKER_EV_GAPS.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SALES = ROOT / "data/sales"
ONTO = ROOT / "data/ontology"
CHANNELS = ["target", "maker_total", "maker_ev", "region_total", "region_ev"]
CHANNEL_LABELS = {"target": "해당 차종", "maker_total": "제조사 전체(EV+ICE)", "maker_ev": "제조사 EV",
                  "region_total": "지역 전체", "region_ev": "지역 EV(BEV)"}
INPUT_FILES = ["hyundai_us_model_monthly.csv", "kia_us_model_monthly.csv", "competitor_us_model_monthly.csv",
               "hyundai_us_brand_monthly.csv", "kia_us_brand_monthly.csv", "us_brand_monthly.csv",
               "us_bev_nameplates_monthly.csv", "region_monthly.csv", "de_kba_bev_model_monthly.csv", "de_kba_brand_monthly.csv",
               "kr_model_monthly.csv", "kr_competitor_monthly.csv"]
# Korea: the maker's EVs we have by model from the IR files (Hyundai's Kona/Casper/IONIQ 6 EVs are not added)
KR_MAKER_EV = {"Hyundai": ["Hyundai_Ioniq5_KR", "Hyundai_Ioniq9_KR"],
               "Kia": ["Kia_EV6_KR", "Kia_EV9_KR", "Kia_EV3_KR", "Kia_EV4_KR", "Kia_EV5_KR"]}

US_MAKER_EV: dict[str, list[tuple[str, str]] | str] = {
    "Hyundai": [("hyundai_us_model_monthly.csv", "Hyundai_Ioniq5"), ("hyundai_us_model_monthly.csv", "Hyundai_Ioniq6"),
                ("hyundai_us_model_monthly.csv", "Hyundai_Ioniq9")],
    "Kia": [("kia_us_model_monthly.csv", "Kia_EV6"), ("kia_us_model_monthly.csv", "Kia_EV9")],
    "Tesla": "brand", "Rivian": "brand",
    "Toyota": [("competitor_us_model_monthly.csv", "Toyota_bZ4X")],
    "Ford": [("competitor_us_model_monthly.csv", "Ford_MustangMachE")],
    "Chevrolet": [("competitor_us_model_monthly.csv", "Chevrolet_EquinoxEV"), ("us_bev_nameplates_monthly.csv", "Chevrolet_BlazerEV")],
    "Cadillac": [("competitor_us_model_monthly.csv", "Cadillac_Lyriq"), ("us_bev_nameplates_monthly.csv", "Cadillac_Optiq"),
                 ("us_bev_nameplates_monthly.csv", "Cadillac_Vistiq"), ("us_bev_nameplates_monthly.csv", "Cadillac_EscaladeIQ")],
    "Honda": [("competitor_us_model_monthly.csv", "Honda_Prologue")],
}
MAKER_EV_GAPS = {"Hyundai": "Kona Electric 미분리", "Kia": "Niro EV 미분리", "Ford": "F-150 Lightning·E-Transit 미분리",
                 "Chevrolet": "Silverado EV·Bolt 미분리", "Toyota": "bZ4X 외 BEV 미포함"}


def shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    total = y * 12 + (m - 1) + n
    return f"{total // 12}-{total % 12 + 1:02d}"


def months(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = shift(m, 1)
    return out


def _rows(name: str) -> list[dict[str, str]]:
    path = SALES / name
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _wide(name: str, column: str) -> dict[str, float]:
    return {r["year_month"]: float(r[column]) for r in _rows(name) if r.get(column)}


def data_version() -> str:
    """Hash of every stage 1 input file; a new month of data gives a new version."""
    digest = hashlib.sha256()
    for name in INPUT_FILES + ["../ontology/targets.csv", "../ontology/models.csv"]:
        path = SALES / name
        if path.exists():
            digest.update(name.encode() + path.read_bytes())
    return digest.hexdigest()[:12]


def _targets() -> list[dict[str, str]]:
    with (ONTO / "targets.csv").open(encoding="utf-8") as handle:
        targets = list(csv.DictReader(handle))
    with (ONTO / "models.csv").open(encoding="utf-8") as handle:
        brand = {r["target"]: r["brand"] for r in csv.DictReader(handle)}
    for t in targets:
        t["brand"] = brand.get(t["model"], "")
    return targets


def _sum_nameplates(parts: list[tuple[str, str]]) -> dict[str, float]:
    """Monthly sum of nameplates; before a nameplate's launch it counts 0, after the earliest active end the sum stops."""
    series = [_wide(f, c) for f, c in parts]
    series = [s for s in series if s]
    if not series:
        return {}
    end = min(max(s) for s in series)
    start = min(min(s) for s in series)
    return {m: sum(s.get(m, 0.0) if m >= min(s) else 0.0 for s in series) for m in months(start, end)}


def _kba_target(rows: list[dict[str, str]], key: str) -> dict[str, float]:
    brand, names = key.split("|", 1)
    wanted = {n.replace(" ", "").upper() for n in names.split(";")}
    out: dict[str, float] = {}
    for r in rows:
        if r["brand"] == brand and r["model_series"].replace(" ", "").upper() in wanted:
            out[r["year_month"]] = out.get(r["year_month"], 0.0) + float(r["bev_units"])
    if out:  # months with no registration are absent from the KBA long file: they are zeros
        out = {m: out.get(m, 0.0) for m in months(min(out), max(r["year_month"] for r in rows))}
    return out


def assemble() -> dict[str, dict[str, Any]]:
    """{target: {channels, months, values (rows of 5), first, last, sources, gaps}} for every target."""
    region = _rows("region_monthly.csv")
    kba_models = _rows("de_kba_bev_model_monthly.csv")
    kba_brands = _rows("de_kba_brand_monthly.csv")
    out: dict[str, dict[str, Any]] = {}
    for t in _targets():
        notes = []
        if t["market"] == "US":
            target = _wide(t["sales_file"], t["sales_key"])
            if t["brand"] in ("Hyundai", "Kia"):
                maker_total = {r["year_month"]: float(r["sales_units"]) for r in _rows(f"{t['brand'].lower()}_us_brand_monthly.csv")}
            else:
                maker_total = _wide("us_brand_monthly.csv", t["brand"])
            spec = US_MAKER_EV.get(t["brand"])
            maker_ev = maker_total if spec == "brand" else _sum_nameplates(spec or [])
            if t["brand"] in MAKER_EV_GAPS:
                notes.append(f"제조사 EV: {MAKER_EV_GAPS[t['brand']]}")
            region_total = {r["year_month"]: float(r["all_units"]) for r in region if r["area"] == "US" and r["all_units"]}
            region_ev = {r["year_month"]: float(r["bev_units"]) for r in region if r["area"] == "US" and r["bev_units"]}
            sources = {"target": "GoodCarBadCar", "maker_total": "GoodCarBadCar 브랜드", "maker_ev": "GoodCarBadCar BEV 차종 합산",
                       "region_total": "Ember (미국 전체 등록)", "region_ev": "Ember (미국 BEV 등록)"}
        elif t["market"] == "KR":
            target = _wide(t["sales_file"], t["sales_key"])
            maker_total = _wide(t["sales_file"], f"{t['brand']}_KR_total")
            maker_ev: dict[str, float] = {}
            for col in KR_MAKER_EV.get(t["brand"], []):
                for m, v in _wide(t["sales_file"], col).items():
                    maker_ev[m] = maker_ev.get(m, 0.0) + v
            if t["brand"] in KR_MAKER_EV:
                notes.append("제조사 EV: IR에 차종별로 나오는 EV만 합산 (현대 아이오닉 5·9, 기아 EV3·4·5·6·9)")
            else:  # Tesla, BYD, Zeekr sell only EVs in Korea
                maker_ev = maker_total
            region_total = {r["year_month"]: float(r["all_units"]) for r in region if r["area"] == "KR" and r["all_units"]}
            region_ev = {r["year_month"]: float(r["bev_units"]) for r in region if r["area"] == "KR" and r["bev_units"]}
            own = "IR (국내 판매)" if t["brand"] in KR_MAKER_EV else "국내 등록 (사용자 제공)"
            sources = {"target": f"{t['brand']} {own}", "maker_total": f"{t['brand']} {own} 합계",
                       "maker_ev": f"{t['brand']} {own} EV 합계", "region_total": "Ember (한국 전체 등록)", "region_ev": "Ember (한국 BEV 등록)"}
        else:
            target = _kba_target(kba_models, t["sales_key"])
            brand = t["sales_key"].split("|", 1)[0]
            maker_total = {r["year_month"]: float(r["total_units"]) for r in kba_brands if r["brand"] == brand}
            maker_ev = {r["year_month"]: float(r["bev_units"]) for r in kba_brands if r["brand"] == brand}
            region_total = {r["year_month"]: float(r["total_units"]) for r in kba_brands if r["brand"] == "INSGESAMT"}
            region_ev = {r["year_month"]: float(r["bev_units"]) for r in kba_brands if r["brand"] == "INSGESAMT"}
            sources = {"target": "KBA FZ10 (BEV)", "maker_total": f"KBA FZ10 {brand} 합계", "maker_ev": f"KBA FZ10 {brand} BEV",
                       "region_total": "KBA FZ10 독일 전체", "region_ev": "KBA FZ10 독일 BEV"}
        channels = {"target": target, "maker_total": maker_total, "maker_ev": maker_ev,
                    "region_total": region_total, "region_ev": region_ev}
        if not all(channels.values()):
            out[t["target"]] = {"status": "missing", "reason": "입력 시계열 일부 없음: " + ", ".join(c for c, s in channels.items() if not s)}
            continue
        first = min(m for m, v in target.items() if v > 0)
        last = min(max(s) for s in channels.values())
        span = months(first, last)
        values, missing = [], []
        for m in span:
            row = []
            for c in CHANNELS:
                v = channels[c].get(m)
                if v is None and c == "target":
                    notes.append(f"{m} 출처 빈칸 → 0대(판매 없음)로 처리")
                    v = 0.0
                elif v is None:
                    missing.append(f"{c} {m}")
                row.append(v)
            values.append(row)
        if any(v is None for row in values for v in row):
            out[t["target"]] = {"status": "missing", "reason": "중간에 빠진 달: " + ", ".join(missing[:6])}
            continue
        out[t["target"]] = {"status": "ok", "market": t["market"], "label": t["label"], "brand": t["brand"],
                            "channels": CHANNELS, "months": span, "values": values, "first": first, "last": last,
                            "last_by_channel": {c: max(s) for c, s in channels.items()},
                            "sources": sources, "notes": notes}
    return out
