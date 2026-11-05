# Car Sales Forecast

This codebase combines a DLinear monthly sales baseline with the Next.js and
FastAPI application structure from `Demand_forecast_v5`. The web app's main page
is the Hyundai/Kia sales forecast analyst persona: it answers questions from
analyst-report knowledge and shows the DLinear forecast alongside when one exists.
The persona's adjustments are suggestions and are not applied to the DLinear numbers.

## Project layout

- `dlinear_forecast.py`: train, forecast, export CSV and plot for one target.
- `data/car_sales_monthly.csv`: monthly wide-format sales data.
- `data/sales/`: GoodCarBadCar Hyundai, Kia and Genesis US brand and model sales tables (2015–Sep 2026).
- `agents/hyundai_analyst/`: the Hyundai/Kia sales-forecast analyst persona (soul, skills, agent rules, generated knowledge).
- `data/evidence/`: source index and evidence discovery outputs.
- `output/`: dated forecast CSV and PNG outputs.
- `backend/`: FastAPI research API and forecast data endpoints.
- `frontend/`: Next.js research and forecast UI.

## Run a forecast

```bash
python -m pip install -r requirements.txt
python dlinear_forecast.py --target Toyota_Camry --horizon 12
```

The input's trailing zero-filled months are treated as future placeholders.
Outputs are saved under `output/YYYYMMDD/` as `Dlinear_<target>.csv` and
`Dlinear_<target>_monthly.png`. The shaded chart range comes from held-out
rolling-window residuals; it is a simple empirical range, not a calibrated
prediction interval.

Options: `--target`, `--horizon`, `--lookback`, `--epochs`, `--seed`, `--data`.

## Run the application

In one terminal, start FastAPI:

```bash
python -m pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000
```

In another terminal, start Next.js:

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:3000`. The persona agent needs `OPENAI_API_KEY` in
`backend/.env` (see `backend/.env.example`). Forecast chart requests use the
latest matching CSV in `output/`; generate a forecast first with the command
above. API health check: `http://localhost:8000/api/health`.

## Run the report research agents in Docker

The `/reports` page runs five parallel evidence subagents over the downloaded
Hankyung Consensus company reports: market demand, cost/macro conditions,
EV/hybrid policy, production/supply, and product/model mix. Each returns dated
report excerpts and a recent-versus-prior 12-month comparison. The initial
screen uses traceable keyword matching; its wording balance is triage, not a
causal estimate of sales or a numeric forecast adjustment. It does not require
LLM API keys.

Build and start both the FastAPI backend and Next.js frontend:

```bash
docker compose up --build
```

Open `http://localhost:3101`. The API is at `http://localhost:8101`; the first
report-agent run extracts and caches PDF text under the mounted `data/` folder.
Subsequent runs use that cache. Downloaded reports remain on the host and are
not copied into the Docker image.

Put `OPENAI_API_KEY` in a root `.env` file before starting Compose. Report reasoning, the
persona and the backtest use it; the local report subagents work without it.

## Hyundai and Kia source data

`scripts/download_gcbc_sales.py` collects U.S. monthly sales from GoodCarBadCar
(2015 onward; months before a nameplate's launch are blank):

- `data/sales/hyundai_us_model_monthly.csv`: Elantra, Tucson, Kona, Ioniq 5,
  Palisade, Santa Fe, Sonata, Venue, Santa Cruz, Ioniq 6, Ioniq 9.
- `data/sales/kia_us_model_monthly.csv`: Sportage, Sorento, Telluride, K5,
  Forte, Carnival, Soul, Seltos, Niro, EV6, EV9. (The K4 page has annual totals
  only.)
- `data/sales/{hyundai,kia,genesis}_us_brand_monthly.csv` and
  `*_brand_training.csv` (DLinear input).

```bash
python scripts/download_gcbc_sales.py
python dlinear_forecast.py --data data/sales/kia_us_model_monthly.csv --target Kia_Sportage
python dlinear_forecast.py --data data/sales/kia_us_brand_training.csv --target Kia
```

`data/sales/sources.csv` records source URLs and scope. The live GCBC page can
revise prior figures. For example, GCBC currently lists Hyundai US brand sales
of 753,825 in 2021, while Hyundai Motor America's January 2023 release gives
738,081 for its 2021 comparison period. Keep both source series distinct and
reconcile before using them together.

## Analyst reasoning and the forecast persona

1. **Sources.** Korean broker reports on Hyundai/Kia
   (`data/evidence/investment_reports/hankyung/`, `scripts/download_hankyung_auto_reports.py`)
   and U.S. industry data firms' public forecast releases from Edmunds, J.D. Power/GlobalData
   and S&P Global Mobility (`data/evidence/investment_reports/tier1/`,
   `scripts/download_tier1_forecasts.py`).
2. **Extraction.** `backend/app/agents/report_reasoning.py` sends PyMuPDF/plain text to the
   OpenAI model in `REPORT_REASONING_MODEL` and keeps only sales-related causal chains whose
   quotes match the original text (`POST /api/report-reasoning/corpus/run`).
3. **Synthesis.** Chains are grouped into patterns (P#) and rules of thumb (H#), tagged by
   source group and entity (`POST /api/report-reasoning/patterns/run`, page `/reports/causal`).
4. **Persona knowledge.** `python scripts/build_persona_knowledge.py` writes
   `agents/hyundai_analyst/knowledge.md`, which the persona cites.
5. **Backtest.** `backend/app/agents/persona_backtest.py` asks the persona, at past cutoffs, to
   predict the next three months' year-over-year change using only what was known then, and
   scores it against GoodCarBadCar actuals and simple baselines
   (`POST /api/persona-backtest/run`, page `/reports/backtest`).
6. **Ask the persona.** The main page's default mode sends questions to
   `backend/app/agents/persona_agent.py` (`POST /api/persona/ask`, SSE). It answers from the
   same context the backtest scores (`backend/app/agents/persona.py`), with the cutoff at the
   latest month of sales data, plus the persona definition, its backtest track record and any
   DLinear forecast for the models named in the question.
7. **Market data (manual).** Inventory, MSRP, incentives, transaction prices, macro series and
   dated events placed in `data/signals/` (format in `data/signals/README.md`) are added to the
   live persona's prompt by `backend/app/agents/signals.py`, read fresh on every question. The
   backtest does not use them.
8. **Causal ontology.** `backend/app/agents/ontology.py` merges the patterns into mechanisms (M#)
   with typed causal links (`POST /api/ontology/run`, page `/reports/ontology`) and reads two
   hand-edited files: `data/ontology/triggers.csv` (market-data conditions that switch rules on) and
   `data/ontology/models.csv` (segment, powertrains, plant per model). The live persona uses them to
   write an explicit causal path for every answer. Format: `data/ontology/README.md`.

## Earlier evidence files

`data/evidence/seed_sources.csv`, `weekly_evidence.csv`, `weekly_coverage.csv` and
`sales_insights/` came from earlier collection scripts that have since been removed; the
causal chains above replace them. The files are kept for reference only.

The 30-source curated starting set was assembled from public GoodCarBadCar, Hyundai, Cox
Automotive, AP, Axios, JD Power/LMC and securities-research pages. The earlier
all-brand dataset remains in `data/car_sales_monthly.csv`.
