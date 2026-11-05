# Market data for the persona

Put inventory, MSRP, incentives, transaction prices, macro series and dated events here by hand.
The persona (`backend/app/agents/signals.py`) reads this folder on every question, so no rebuild or
restart is needed after adding a file. All files are optional.

## Monthly series — any `*.csv` except `catalog.csv` and `events.csv`

One row per series, target and month. Split files however you like (e.g. `inventory.csv`, `msrp.csv`).

| Column | Required | Example | Notes |
|---|---|---|---|
| `series` | yes | `days_supply` | Short id; the same id across files is one series |
| `target` | yes | `Kia`, `Kia_Telluride`, `industry` | A persona target (`Hyundai`, `Kia`, `Hyundai_Tucson`, …), any other model name, or `industry` for the U.S. market |
| `month` | yes | `2026-09` | Month the value describes (`YYYY-MM`) |
| `value` | yes | `42` | Number; `$`, `,` and `%` are stripped |
| `unit` | no | `days` | Overridden by `catalog.csv` |
| `published_on` | no | `2026-10-14` | When the value became public. Blank means the end of `month` |
| `source` | no | `Cox Automotive` | Defaults to the file name |

```csv
series,target,month,value,unit,published_on,source
days_supply,Kia,2026-09,42,days,2026-10-14,Cox Automotive
msrp_base,Kia_Telluride,2026-09,37690,USD,2026-07-20,Kia America newsroom
incentive_per_unit,industry,2026-09,3120,USD,2026-09-24,J.D. Power
```

If the same series, target and month appears twice, the row from the file that sorts last wins
(use this for revised figures).

## `catalog.csv` — what each series means (recommended)

| Column | Example |
|---|---|
| `series` | `days_supply` |
| `name` | `딜러 재고일수` |
| `unit` | `days` |
| `description` | `딜러 재고 ÷ 일평균 판매. 수요·공급 병목 판단용` |
| `low`, `high` | `30`, `75` |
| `low_meaning`, `high_meaning` | `공급 부족 → 판매가 수요를 밑돎, 인센티브 축소`, `재고 과잉 → 할인 확대, 감산 가능` |

When the latest value is below `low` or above `high`, the code adds a flag with that meaning to the
prompt, so the persona does not have to compare numbers itself.

## `events.csv` — dated events

| Column | Required | Example |
|---|---|---|
| `date` | yes | `2025-09-30` |
| `target` | no (default `industry`) | `Hyundai_Ioniq5` |
| `event` | yes | `IRA EV 세액공제 종료` |
| `effect` | no | `종료 전 선구매, 종료 후 EV 수요 공백` |
| `source` | no | `IRS` |

Use it for policy dates, tariffs, MSRP changes at model-year launch, strikes, plant start-ups and
recalls. Events from the last 24 months and all future (planned) events are shown.

## What the persona sees

For the targets named in a question (plus their brand and `industry`, or everything when no target
is named): the last 24 months of each series with year-over-year and month-over-month change, the
threshold flags, and the events. Rows are shown only once `published_on` is on or before today.
Rows that cannot be parsed are skipped and reported under the answer header.
