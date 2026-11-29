#!/usr/bin/env python3
"""Download the monthly macro and fuel series the kinetic rules H9 and H15-H19 read.

Writes data/signals/macro_monthly.csv in the signals format (series, target, month, value, unit,
published_on, source) and updates data/signals/catalog.csv. `target` is the market: US, EU
(euro area / EU27 as the European proxy), or GLOBAL.

Sources (no API keys):
  FRED (fred.stlouisfed.org/graph/fredgraph.csv)  oil, U.S. fuel/CPI/jobs/sentiment/loan rate/new-car CPI,
                                                  euro-area HICP indices, ECB deposit rate
  Eurostat dissemination API                      EU27 unemployment, EU27 consumer confidence
A month with no value yet (not published) is left out. Brent's latest months come from the daily
series when the monthly one has not been published yet.
"""

from __future__ import annotations

import csv
import json
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/signals/macro_monthly.csv"
CATALOG = ROOT / "data/signals/catalog.csv"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{}&sinceTimePeriod=2010-01"
START = "2010-01"

# series, market, FRED id, unit, how to aggregate daily data
FRED_SERIES = [
    ("brent_usd", "GLOBAL", "POILBREUSDM", "USD/bbl"),
    ("fuel_price", "US", "APU000074714", "USD/gal"),              # U.S. regular gasoline, average retail price
    ("fuel_price", "EU", "CP0722EZ19M086NEST", "index 2015=100"),  # euro-area HICP: fuels for personal transport
    ("elec_price", "US", "CUSR0000SEHF01", "index"),              # CPI electricity (EV running cost)
    ("elec_price", "EU", "CP0451EZ19M086NEST", "index 2015=100"),  # euro-area HICP electricity
    ("cpi", "US", "CPIAUCSL", "index"),
    ("cpi", "EU", "CP0000EZ19M086NEST", "index 2015=100"),
    ("unemployment", "US", "UNRATE", "%"),
    ("consumer_sentiment", "US", "UMCSENT", "index"),
    ("loan_rate", "US", "RIFLPBCIANM60NM", "%"),                  # 60-month new-car loan rate, commercial banks
    ("loan_rate", "EU", "ECBDFR", "%"),                           # ECB deposit facility rate (policy-rate proxy)
    ("vehicle_price", "US", "CUSR0000SETA01", "index"),           # CPI new vehicles
    ("vehicle_price", "EU", "CP0711EZ19M086NEST", "index 2015=100"),  # HICP new motor cars
]
EUROSTAT_SERIES = [
    ("unemployment", "EU", "une_rt_m?geo=EU27_2020&age=TOTAL&sex=T&unit=PC_ACT&s_adj=SA", "%"),
    ("consumer_sentiment", "EU", "ei_bsco_m?geo=EU27_2020&indic=BS-CSMCI&s_adj=SA", "balance"),
]
CATALOG_ROWS = [
    {"series": "brent_usd", "name": "브렌트유 가격", "unit": "USD/bbl", "description": "국제 유가. 전쟁·분쟁(H16)의 유가 경로 확인용", "low": "", "high": "",
     "low_meaning": "저유가 → EV 연료비 이점 축소", "high_meaning": "고유가 → 내연기관 연료비 부담, EV 수요 증가"},
    {"series": "fuel_price", "name": "소비자 연료 가격", "unit": "USD/gal · index", "description": "미국 휘발유 소매가, 유로권 HICP 연료 지수. H15 유가 규칙의 입력",
     "low": "", "high": "", "low_meaning": "연료비 하락 → EV 상대 경제성 약화", "high_meaning": "연료비 상승 → EV 상대 경제성 강화"},
    {"series": "elec_price", "name": "전기요금 지수", "unit": "index", "description": "EV 충전 비용. H15에서 연료 가격과 함께 EV 연료비 이점을 판단",
     "low": "", "high": "", "low_meaning": "전기요금 하락 → EV 주행비 이점 확대", "high_meaning": "전기요금 상승 → EV 주행비 이점 축소"},
    {"series": "selling_days", "name": "판매일수", "unit": "days", "description": "미국 업계 판매일(일요일·주요 공휴일 제외), 유럽은 독일 근무일. H14의 입력",
     "low": "", "high": "", "low_meaning": "판매일 감소 → 비조정 판매 감소", "high_meaning": "판매일 증가 → 비조정 판매 증가"},
    {"series": "days_supply", "name": "재고일수 (합성 데이터)", "unit": "days", "description": "SYNTHETIC — 실제 데이터 아님. H3·H12의 입력. 실제 데이터로 교체 예정",
     "low": "30", "high": "75", "low_meaning": "재고 부족 → 판매가 수요를 밑돎", "high_meaning": "재고 과잉 → 할인 확대"},
    {"series": "incentive_per_unit", "name": "대당 인센티브 (합성 데이터)", "unit": "USD/EUR", "description": "SYNTHETIC — 실제 데이터 아님. H4의 입력. 실제 데이터로 교체 예정",
     "low": "", "high": "", "low_meaning": "", "high_meaning": ""},
    {"series": "backorder_index", "name": "백오더 지수 (합성 데이터)", "unit": "index", "description": "SYNTHETIC — 실제 데이터 아님. H12의 입력. 실제 데이터로 교체 예정",
     "low": "", "high": "50", "low_meaning": "", "high_meaning": "밀린 주문 많음 → 공급 회복 시 판매 전환"},
    {"series": "cpi", "name": "소비자물가 지수", "unit": "index", "description": "전년 대비 상승률로 쓴다. H18 물가 규칙의 입력", "low": "", "high": "",
     "low_meaning": "물가 안정 → 실질 구매력 회복", "high_meaning": "고물가 → 실질 구매력 하락, 금리 인상 압력"},
    {"series": "unemployment", "name": "실업률", "unit": "%", "description": "H19 고용 규칙의 입력", "low": "", "high": "",
     "low_meaning": "고용 개선 → 판매 지지", "high_meaning": "실업 증가 → 가계 소득·신용 약화"},
    {"series": "consumer_sentiment", "name": "소비자 심리", "unit": "index · balance", "description": "미국 미시간대 소비자심리, EU 소비자신뢰지수. H17 경기 규칙의 입력",
     "low": "", "high": "", "low_meaning": "심리 악화 → 내구재 구매 이연", "high_meaning": "심리 개선 → 이연 수요 회복"},
    {"series": "loan_rate", "name": "자동차 대출·정책 금리", "unit": "%", "description": "미국 60개월 신차 대출 금리, ECB 예금금리. H9 금리 규칙의 입력",
     "low": "", "high": "", "low_meaning": "금리 하락 → 월 납입액 부담 완화", "high_meaning": "금리 상승 → 구매여력 약화"},
    {"series": "vehicle_price", "name": "신차 가격 지수", "unit": "index", "description": "미국 CPI 신차, 유로권 HICP 신차. H9 가격 규칙의 입력",
     "low": "", "high": "", "low_meaning": "가격 안정 → 구매여력 개선", "high_meaning": "가격 상승 → 구매여력 약화"},
]


def _get(url: str) -> bytes:
    for attempt in range(4):
        try:
            with urlopen(Request(url), timeout=90) as r:
                return r.read()
        except Exception:  # noqa: BLE001 - retry on any network error
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(url)


def fred(series_id: str) -> dict[str, float]:
    rows = list(csv.reader(_get(FRED.format(series_id)).decode().splitlines()))[1:]
    daily = len(rows) > 2 and rows[1][0][8:] != "01"
    sums: dict[str, list[float]] = defaultdict(list)
    for day, value in rows:
        if value not in ("", "."):
            sums[day[:7]].append(float(value))
    if daily:
        return {m: sum(v) / len(v) for m, v in sums.items()}
    return {m: v[0] for m, v in sums.items()}


def eurostat(query: str) -> dict[str, float]:
    d = json.loads(_get(EUROSTAT.format(query)))
    index = {i: t for t, i in d["dimension"]["time"]["category"]["index"].items()}
    return {index[int(k)]: float(v) for k, v in d["value"].items()}


def main() -> None:
    out: list[dict[str, str]] = []
    today = date.today().isoformat()

    def add(series: str, market: str, values: dict[str, float], unit: str, source: str) -> None:
        for m, v in sorted(values.items()):
            if m >= START:
                out.append({"series": series, "target": market, "month": m, "value": f"{v:.4f}", "unit": unit,
                            "published_on": "", "source": source})
        print(f"  {series:18} {market:6} {min(values)}..{max(values)} ({source})")

    for series, market, sid, unit in FRED_SERIES:
        values = fred(sid)
        if sid == "POILBREUSDM":  # months the monthly average is not out yet: from the daily series
            for m, v in fred("DCOILBRENTEU").items():
                if m > max(values):
                    values[m] = v
        add(series, market, values, unit, f"FRED {sid}")
        time.sleep(1)
    for series, market, query, unit in EUROSTAT_SERIES:
        add(series, market, eurostat(query), unit, f"Eurostat {query.split('?')[0]} (EU27)")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["series", "target", "month", "value", "unit", "published_on", "source"])
        writer.writeheader()
        writer.writerows(out)
    existing = {r["series"]: r for r in csv.DictReader(CATALOG.open(encoding="utf-8"))} if CATALOG.exists() else {}
    existing.update({r["series"]: r for r in CATALOG_ROWS})
    fields = ["series", "name", "unit", "description", "low", "high", "low_meaning", "high_meaning"]
    with CATALOG.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: r.get(k, "") for k in fields} for r in existing.values())
    print(f"wrote {OUT} ({len(out)} rows), retrieved {today}")


if __name__ == "__main__":
    main()
