# SIMULATED legacy reports

> **These are SIMULATED legacy reports. They are not real company reports.**
> I wrote them for this portfolio project. No real organisation produced,
> owned or used them, and the team names are placeholders.

## Why they exist

A real KPI catalog effort starts from many reports that different teams wrote
over the years, and those reports disagree. The one real source here
(`../delivery-performance-pipeline/`) is a single, internally consistent
codebase, so it can't show cross-team conflicts on its own. These four short
T-SQL queries imitate the kinds of differences that build up between teams.
That gives the extraction, conflict-detection and reconciliation steps
something realistic to work on.

Every query uses only real columns from the public Olist dataset, and every
query runs (after translation to DuckDB SQL; see `reconcile/TRANSLATIONS.md`).
The numbers they produce are real. Only the reports themselves are invented.

| File | Imitates | Deliberate differences it carries |
|---|---|---|
| `ops_weekly_delivery_report.sql` | Operations weekly report | On time judged on the raw timestamp, not the calendar date; whole days from `DATEDIFF`; handoff time measured from purchase, not approval; grouped by approval week; no data-quality rejects; seller SLA judged against `shipping_limit_date` (item grain) |
| `finance_monthly_revenue_report.sql` | Finance monthly revenue report | GMV = price + freight; excludes canceled/unavailable; approval month; "average order value" averaged over item rows; freight ratio = freight / price; cancellations = `canceled` only |
| `sales_dashboard_extract.sql` | Sales dashboard extract | GMV = price only; every order status; purchase month; AOV at order grain; freight share = freight / (price + freight) |
| `customer_service_review_report.sql` | Customer Service review report | Average review over review rows (any status); late = timestamp basis; late count includes overdue undelivered orders; cancellations = `canceled` + `unavailable` |
