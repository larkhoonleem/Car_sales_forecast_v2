# Hankyung Consensus Hyundai and Kia reports

This folder contains company-specific research reports returned by the public
Hankyung Consensus company search for Hyundai Motor (005380) and Kia (000270).
The collection window is inclusive: 2021-10-27 through 2026-10-27.

`manifest.csv` records each Consensus report ID, company, publication date,
title, brokerage, download status, local path, file size, and SHA-256. PDF names
include date, company, ticker, and Consensus report ID. Reports are deduplicated
by report ID if they appear in both company searches.

The search is limited to the two company ticker codes and company-report
category. It does not attempt to include every broad auto-sector or Hyundai
Motor Group ecosystem report that merely mentions either company. Reports remain
copyrighted by their respective publishers; retain the publisher attribution
and follow the source site's terms when using or sharing them.

To resume or refresh the collection:

```bash
python3 scripts/download_hankyung_auto_reports.py \
  --start 2021-10-27 --end 2026-10-27 --workers 3
```

The Consensus site must be reachable from the machine running the command.
