# Sources

This folder holds the report logic that the KPI catalog was extracted from.
Every `source` entry in `catalog/kpis/*.yaml` points at a file and line range
in here. `tests/test_citations.py` checks that each cited line still contains
the expression the catalog quotes.

## 1. Real legacy source: `delivery-performance-pipeline/`

These files are copied **unmodified** from my earlier project, *Last-Mile
Delivery Performance Pipeline* (Olist data, Python ETL, SQL Server views,
Power BI).

- **Source repository commit:** `3812a8cfb7b549d03c41631309d907476f364095`
- **Copied on:** 2026-12-20

| File | What it contributes | SHA-256 |
|---|---|---|
| `sql/views.sql` | T-SQL/ANSI reporting views read by Power BI | `45c264fd10fe6e239688bd3a75fc7a9f506f90d8d64ee0f37e51d7e1a09c1ad8` |
| `src/dpp/transform.py` | Row-level KPI derivations (`days_late`, `is_late`, `transit_days`, ...) | `2035c60694c0ab9c2dbda5064ff499ca439152694c50a764dd8c66d208d765e0` |
| `src/dpp/report.py` | Headline figures written to `findings.json` | `ce0abe9949ad8f9a0783c07a75e053bd64aafc01b152edae2eefe0c143510512` |
| `src/dpp/quality.py` | Reject/null rules that decide which orders every KPI counts | `8a9b3f953d952c491124af3d5801ee88edc20b2b6d99d8f36dd16594097ca80a` |
| `powerbi/README.md` | DAX measures for the Power BI dashboard | `4f0c4ce7b81f6fdacf82a05766a780d90134e98b8e607f445de8dd0e430437c2` |
| `src/dpp/config.py` | Thresholds `transform.py` and `quality.py` import (120-day transit limit, Brazil bounding box) | `4415652f066fce3c3acf2c2b270883195c70c3bb3b954df90ca76dbd68e198af` |
| `src/dpp/extract.py` | How the legacy ETL reads the CSVs and parses order dates | `2b729958d598fdf0914b873e27a0954078b55b8352b7d574c020946e97c903a5` |

`powerbi/README.md` is included because its DAX measures are a third
implementation of the same KPIs, alongside the SQL views and the Python. A
catalog has to cite every place a KPI is calculated.

`config.py` and `extract.py` were added on 2026-12-21, from the same commit, so that
`reconcile/independent_check.py` can run the legacy pandas ETL itself (`extract` →
`transform` → `quality`) as a check that does not depend on the DuckDB translation.

To check the copies against the source repo:

```bash
cd ../delivery-performance-pipeline && git checkout 3812a8c
sha256sum sql/views.sql src/dpp/transform.py src/dpp/report.py src/dpp/quality.py powerbi/README.md \
          src/dpp/config.py src/dpp/extract.py
```

## 2. SIMULATED legacy reports: `simulated_legacy/`

**These are simulated, not real company reports.** See
[`simulated_legacy/README.md`](simulated_legacy/README.md). They are four short
T-SQL reports written to imitate how Operations, Finance, Sales and Customer
Service teams might each calculate overlapping KPIs differently.
