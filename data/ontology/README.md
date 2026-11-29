# Causal ontology

Structure on top of the report patterns (P#) and rules (H#) so the persona can show *why*: every
answer includes a causal path such as
`[데이터] Kia days_supply 25 → M7 재고 부족 →[causes] M9 인센티브 축소 → 판매 ▼ (H3, P17)`.

The persona (`backend/app/agents/ontology.py`) reads these files on every question; edits to the CSV
files need no rebuild. The page `/reports/ontology` shows all of it.

## `mechanisms.json` — generated, do not edit

Built from `data/evidence/report_reasoning/causal_patterns.json` by `POST /api/ontology/run`
(or the button on `/reports/ontology`). Rebuild after every pattern synthesis; the persona's answer
header warns when it is out of date.

- `mechanisms`: the patterns merged into mechanisms `M#`, ordered by driver. Every `P#` belongs to
  exactly one mechanism.
- `links`: typed causal links between mechanisms — `causes` (A brings about B), `amplifies`
  (A strengthens B), `offsets` (A weakens B), `precedes` (B follows A in time) — each with a
  rationale and the patterns behind it.
- `heuristics`: which mechanisms each rule `H#` rests on.

`M#` numbers can change on a rebuild. The two CSV files therefore reference `P#`/`H#` only.

## `triggers.csv` — hand-edited

Switches patterns and rules on from the market data in `data/signals/`.

| Column | Example | Notes |
|---|---|---|
| `series` | `days_supply` | A series id used in `data/signals/*.csv` |
| `target` | `*`, `Kia`, `industry` | `*` applies to every target that has the series |
| `condition` | `below` | `below`/`above` the latest value, `yoy_below`/`yoy_above` or `mom_below`/`mom_above` its % change |
| `threshold` | `30` | A number (a % for the change conditions) |
| `patterns` | `P17;P21` | Patterns the condition supports; their mechanisms are looked up automatically |
| `heuristics` | `H3;H4` | Rules whose premise the condition meets |
| `note` | `재고 부족 → …` | What it means, shown to the persona |

The starter rows are a draft based on the persona's beliefs (e.g. "about 2.5 months of supply is
normal, under 1 month means shortage"). Adjust thresholds and series ids to match your data. After a
new pattern synthesis, check that the `P#`/`H#` ids still mean the same thing.

## `models.csv` — hand-edited

Per-model attributes the persona uses to carry market-wide evidence to a model (exposure to EV
policy, tariffs, plant strikes).

| Column | Example |
|---|---|
| `target` | `Hyundai_Ioniq5` (same ids as `data/sales/*_model_monthly.csv`) |
| `brand` | `Hyundai` |
| `segment` | `준중형 전기 SUV` |
| `powertrains` | `BEV`, `ICE;HEV;PHEV` |
| `us_plant` | `HMGMA(조지아)`, `울산(수입)` |
| `first_us_sales` | `2021-12` |
| `notes` | Anything else, e.g. `HEV는 2세대부터` |
| `source` | Where the values come from |
| `verified` | `yes` once you have checked the row |

The starter rows: `first_us_sales` comes from the GoodCarBadCar data; segment and powertrains are a
draft from general knowledge; U.S. plants are filled in only where a report states them. Every row is
`verified=no`, and the persona has to label unverified attributes as such — set `yes` after checking.

## `battery_supply.csv` — hand-edited

Which SK On battery product each vehicle uses in each market. SK On supplies batteries to these five
models only — Kia EV6, Hyundai IONIQ 5, Kia EV9, Hyundai IONIQ 9 and Ford Puma — and they are sold
only in Korea, the U.S. and Europe (Ford Puma: Europe only). A missing (target, market) row means the
model is not sold there with an SK On battery.

| Column | Example | Notes |
|---|---|---|
| `target` | `Kia_EV6` | Same ids as `models.csv` |
| `market` | `KR`, `US`, `EU` | |
| `battery_product` | `NE PE`, `MV/ME_US`, `MV/ME`, `BEV-M` | SK On product name, kept exactly as given |
| `supplier` | `SK On` | |
| `source`, `verified` | | Rows come from SK On's supply table and are `verified=yes` |

Product names have the same pattern across models: in the U.S. every model uses `MV/ME_US`; IONIQ 5
and EV6 use `NE PE` in Korea and Europe; IONIQ 9 and EV9 use `MV/ME` in Korea and Europe.
