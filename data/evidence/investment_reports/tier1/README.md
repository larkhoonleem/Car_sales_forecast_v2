# Tier 1 U.S. sales-forecast releases (industry data specialists)

Public sales-forecast press releases from U.S. industry data firms, 2021 onward. They are collected to compare their causal reasoning with the Korean broker reports in `../hankyung/`.

Collected by `scripts/download_tier1_forecasts.py` (rerun safely; existing files are kept).

| Folder | Organization | Releases | Period | Analysts quoted | Format |
|---|---|---|---|---|---|
| `edmunds/` | Edmunds | 21 | 2021-01 to 2026-09 | Jessica Caldwell, Ivan Drury | Quarterly and annual U.S. sales forecasts, with a **per-automaker volume and share table (Hyundai/Kia row)** |
| `jdpower/` | J.D. Power with LMC Automotive (to mid-2023), then GlobalData | 49 | 2021-04 to 2026-03 | Thomas King, Tyson Jominy, Jeff Schuster, David Oakley, Elizabeth Krear | Monthly U.S. forecast: retail/total sales, SAAR, transaction prices, incentives, inventory, EV share, plus global outlook |
| `spglobal_mobility/` | S&P Global Mobility (IHS Markit before 2022; Mobility Global after its July 2026 spin-off) | 42 | 2021-12 to 2026-09 | Chris Hopson, Matt Trommer, Joe Langley, Stephanie Brinley | Monthly U.S. light-vehicle sales projection, plus annual global outlooks |

## Files

- `<source>/<date>_<title>_<id>.html`: the newswire page as downloaded.
- `<source>/<date>_<title>_<id>.txt`: the release body only. The first lines are the title, date and URL. Tables are kept as tab-separated rows; newswire boilerplate ("About …", contacts) is cut.
- `manifest.csv`: one row per release. Columns: `doc_id`, `source`, `organization`, `publication_date`, `title`, `analysts` (people quoted), `hyundai_mentions` (Hyundai/Kia/Genesis count), `source_url`, `local_path`, `text_path`, `download_status`, `http_status`, `bytes`, `sha256`, `error`.
- `discovered_urls.json`: cached URL discovery. Delete it or pass `--refresh` to rediscover.
- `extra_urls.txt`: releases found by hand (`source<TAB>url`).

## Where the files come from

The publishers' own sites (edmunds.com, jdpower.com, spglobal.com) block automated requests, so every file comes from a newswire copy:

- **PR Newswire** (prnewswire.com): Edmunds until May 2023, and S&P Global Mobility.
- **FinancialContent** (financialcontent.com), a licensed newswire mirror: Edmunds on GlobeNewswire from June 2023, J.D. Power on Business Wire, and the 2021–22 IHS Markit/S&P items.

FinancialContent's listings only show recent items. Older J.D. Power releases were found by checking the standard title pattern ("J.D. Power … U.S. Automotive Forecast for <Month> <Year>") for each month.

## Known gaps

- **J.D. Power:**
  - 2021-01 to 03, 2021-09, 2022-02, 2022-04 to 07, 2022-09 and 10, 2023-01, 2023-04, 2023-08 and 2026-02 are missing. Those months either used a one-off headline that doesn't follow the pattern (for example Mar 2022, "March Sales Pace Remains Constrained…", which was found by search), or the mirror doesn't carry them.
  - From April 2026 the monthly forecast appears only on jdpower.com, not on the wire.
- **S&P Global Mobility:**
  - Monthly releases cover Aug 2022 to Aug 2025. Apr 2025 is missing, and the July 2025 release is dated Aug 1.
  - After the spin-off the monthly notes moved to the company's own site (blocked), so 2025-09 to 2026-10 has only the Sept 2026 long-range forecast.
  - Before Aug 2022, IHS Markit published no monthly U.S. release on the wire; there are only two outlook releases (Dec 2021, Mar 2022).
- **Edmunds** publishes quarterly. No Q3 2022 forecast, Dec 2025 annual forecast or Q2 2026 forecast appeared on the wires.
- **Hyundai coverage:** Edmunds has the per-automaker table (16 of 21 releases mention Hyundai/Kia). J.D. Power and S&P discuss the whole U.S. market and name Hyundai only occasionally.

## Usage notes

Each release keeps its newswire attribution and original URL. They are press releases distributed for republication, but quote them with attribution.
