"""Independent second check of the KPI variants that were pending human review.

    python reconcile/independent_check.py [--data-dir PATH]

This script does not use DuckDB and was written without reading reconcile/sql/:

- Legacy side: it runs the legacy pipeline's own pandas ETL (extract.py -> transform.py ->
  quality.py, copied unmodified into sources/) and recomputes each SQL view, report.py figure
  and DAX measure in pandas from the source text.
- SIMULATED side: SQL Server is not installed here, so each SIMULATED T-SQL report is
  re-implemented in pandas from the T-SQL alone.

Each result is compared with reconcile/results/variants.csv and the detail_*.csv breakdowns.
Values must agree to a relative tolerance of 1e-9 and row counts must match exactly.

Data directory: --data-dir, else $OLIST_DATA_DIR, else ./data/raw.
Output: reconcile/results/independent_check.csv. Exits 1 on any mismatch, 2 if CSVs are missing.

Limits of the check: it is independent of the DuckDB code, not of the author. The same agent
wrote the simulated reports, the DuckDB translation and this file, and the T-SQL and DAX engine
semantics below (DATEDIFF, week buckets, filter context) come from documentation, not from
running SQL Server or Power BI.
"""
from __future__ import annotations

import argparse
import csv
import importlib
import math
import os
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "reconcile" / "results"
LEGACY_SRC = ROOT / "sources" / "delivery-performance-pipeline" / "src" / "dpp"
OUT_NAME = "independent_check.csv"
REL_TOL = 1e-9

# The 15 KPIs that were pending human review, plus KPI-006 for conflict C-07
IN_SCOPE = ["KPI-002", "KPI-003", "KPI-004", "KPI-005", "KPI-006", "KPI-007", "KPI-008", "KPI-009",
            "KPI-011", "KPI-013", "KPI-015", "KPI-016", "KPI-017", "KPI-018", "KPI-019", "KPI-020"]

FIELDS = ["check_id", "kpi_id", "variant_id", "method", "independent_value", "independent_n",
          "reconcile_value", "reconcile_n", "rel_diff", "match"]

OPS = "simulated_legacy/ops_weekly_delivery_report.sql"
FIN = "simulated_legacy/finance_monthly_revenue_report.sql"
SALES = "simulated_legacy/sales_dashboard_extract.sql"
CS = "simulated_legacy/customer_service_review_report.sql"


# ---- inputs ----------------------------------------------------------------------------

def resolve_data_dir(arg: str | None) -> Path:
    return Path(arg or os.environ.get("OLIST_DATA_DIR") or ROOT / "data" / "raw").resolve()


def legacy_modules():
    """Import the copied legacy package (no __init__.py) under a private name."""
    name = "legacy_dpp"
    if name not in sys.modules:
        pkg = types.ModuleType(name)
        pkg.__path__ = [str(LEGACY_SRC)]
        sys.modules[name] = pkg
    return tuple(importlib.import_module(f"{name}.{m}") for m in ("extract", "transform", "quality"))


def missing_csvs(data_dir: Path) -> list[str]:
    extract, _, _ = legacy_modules()
    return [f for f in extract.FILES.values() if not (data_dir / f).exists()]


# ---- T-SQL semantics, implemented from the T-SQL documentation --------------------------

def datediff_day(start: pd.Series, end: pd.Series) -> pd.Series:
    """DATEDIFF(day, start, end): calendar midnights crossed, not elapsed 24-hour periods. NULL -> NaN."""
    return (end.dt.normalize() - start.dt.normalize()).dt.days


def tsql_week(x: pd.Series) -> pd.Series:
    """DATEADD(week, DATEDIFF(week, 0, x), 0).

    Day 0 is 1900-01-01, a Monday. DATEDIFF(week) counts Sunday boundaries crossed (independent
    of DATEFIRST); the first Sunday after day 0 is day 6. So weeks = floor((days + 1) / 7) and
    the result is the Monday 7 * weeks days after day 0: Sunday maps to the following Monday.
    """
    base = pd.Timestamp("1900-01-01")
    days = (x.dt.normalize() - base).dt.days
    weeks = np.floor((days + 1) / 7)
    return base + pd.to_timedelta(weeks * 7, unit="D")


# ---- the checks ------------------------------------------------------------------------

def compute(data_dir: Path) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    """Return (variant checks, detail tables). Each check: kpi_id, variant_id, method, value, n."""
    extract, transform, quality = legacy_modules()
    raw = extract.extract(data_dir)

    # Legacy fact table, built by the legacy code itself
    fact, issues = quality.apply_rules(transform.build_shipments(raw))
    F = fact[transform.FACT_COLUMNS].copy()
    F["year"] = F["order_purchase_timestamp"].dt.year        # dim_date via purchase_date_key
    F["month"] = F["order_purchase_timestamp"].dt.month
    on_time = ~F["is_late"]

    # Raw tables as the SIMULATED T-SQL sees them
    orders = raw["orders"]
    items = raw["items"].copy()
    items["shipping_limit_date"] = pd.to_datetime(items["shipping_limit_date"])
    reviews = raw["reviews"]
    status = orders["order_status"]
    deliv, est = orders["order_delivered_customer_date"], orders["order_estimated_delivery_date"]

    checks: list[dict] = []

    def add(kpi, variant, method, value, n=None):
        checks.append({"kpi_id": kpi, "variant_id": variant, "method": method,
                       "value": float(value), "n": None if n is None else int(n)})

    # ---------------- legacy: views.sql, report.py, DAX over the legacy fact ----------------
    n_f = len(F)
    add("KPI-002", "legacy_views", "views.sql:11 AVG(CASE is_late 0.0 ELSE 1.0) over the legacy pandas fact", on_time.mean(), n_f)
    shipments, late = len(F), int(F["is_late"].sum())
    add("KPI-002", "legacy_views", "DAX :35 DIVIDE([Shipments] - [Late Shipments], [Shipments])", (shipments - late) / shipments, n_f)
    monthly = F.groupby(["year", "month"]).agg(shipments=("order_id", "size"), on_time_rate=("is_late", lambda s: (~s).mean()))
    monthly = monthly[monthly["shipments"] >= 500]                     # report.py:33
    add("KPI-002", "legacy_report_py", "report.py:33,71,74 months with >= 500 shipments, shipment-weighted",
        (monthly["on_time_rate"] * monthly["shipments"]).sum() / monthly["shipments"].sum(), monthly["shipments"].sum())
    add("KPI-002", "diag_timestamp_on_legacy_population", "Ops rule delivered <= estimated (timestamps) over the legacy fact",
        (F["order_delivered_customer_date"] <= F["order_estimated_delivery_date"]).mean(), n_f)

    add("KPI-003", "legacy_views", "views.sql:42 AVG(CASE is_late 1.0 ELSE 0.0) over the legacy fact", F["is_late"].mean(), n_f)

    add("KPI-004", "legacy_dax", "DAX :33 CALCULATE(COUNTROWS, is_late = TRUE)", late, n_f)
    breakdown = F.groupby(np.where(F["is_late"], "Late", "On time")).agg(
        shipments=("order_id", "size"), avg_promised_days=("promised_days", "mean"))     # views.sql:50-58
    add("KPI-004", "legacy_dax", "views.sql:52-53 vw_late_breakdown shipments for outcome 'Late'",
        breakdown.loc["Late", "shipments"], n_f)

    add("KPI-005", "legacy_views", "views.sql:13 / DAX :39 AVERAGE(transit_days)", F["transit_days"].mean(), F["transit_days"].count())
    dd = datediff_day(F["order_purchase_timestamp"], F["order_delivered_customer_date"])
    add("KPI-005", "diag_datediff_on_legacy_population", "DATEDIFF(day, purchase, delivered) over the legacy fact", dd.mean(), dd.count())

    # C-07: both figures re-derived from the raw data through the legacy ETL
    add("KPI-006", "legacy_views", "views.sql:12 / DAX :37 AVERAGE(promised_days), shipment-weighted",
        F["promised_days"].mean(), F["promised_days"].count())
    add("KPI-006", "legacy_report_py", "report.py:79 mean of the two vw_late_breakdown avg_promised_days rows",
        breakdown["avg_promised_days"].mean(), breakdown["shipments"].sum())

    add("KPI-007", "legacy_dax", "DAX :41 [Avg Promised Days] - [Avg Transit Days]",
        F["promised_days"].mean() - F["transit_days"].mean(), n_f)

    late_days = F.loc[F["days_late"] > 0, "days_late"]
    add("KPI-008", "legacy_definition", "transform.py:84-85 AVG(days_late) where days_late > 0", late_days.mean(), late_days.count())

    add("KPI-009", "legacy_views", "views.sql:43 / DAX :43 AVERAGE(handling_days), quality nulls ignored",
        F["handling_days"].mean(), F["handling_days"].count())
    # Definition written into conflicts.yaml C-09 after the first independent run (which used
    # DATEDIFF and did not match): reproduced after the definition was clarified, see the audit log.
    hd = transform.days_between(F["order_delivered_carrier_date"], F["order_purchase_timestamp"])
    add("KPI-009", "diag_purchase_start_on_legacy_population",
        "transform.py:80 elapsed days with purchase as start, legacy fact (definition clarified, C-09)", hd.mean(), hd.count())

    rev = F["review_score"]
    add("KPI-019", "legacy_dax", "DAX :49 AVERAGE(review_score) (per-order mean, transform.py:87-88)", rev.mean(), rev.count())

    def bucket(d):                                                       # views.sql:63-69
        return np.select([d <= -7, d <= 0, d <= 3, d <= 7],
                         ["1: 7+ days early", "2: 0-6 days early", "3: 1-3 days late", "4: 4-7 days late"],
                         "5: 8+ days late")
    Fr = F[rev.notna()]                                                  # views.sql:73
    buckets = (Fr.groupby(bucket(Fr["days_late"]))
                 .agg(shipments=("order_id", "size"), avg_review_score=("review_score", "mean")))
    buckets.index.name = "lateness_bucket"
    for variant, mask, keys in [("legacy_views_late", Fr["days_late"] > 0, ["3", "4", "5"]),
                                ("legacy_views_on_time", Fr["days_late"] <= 0, ["1", "2"])]:
        direct = Fr.loc[mask, "review_score"]
        add("KPI-020", variant, "views.sql:61-81 per-order review over the rows directly", direct.mean(), direct.count())
        b = buckets[buckets.index.str[0].isin(keys)]
        add("KPI-020", variant, f"views.sql:61-81 buckets {keys[0]}-{keys[-1]} pooled by shipment weight",
            (b["avg_review_score"] * b["shipments"]).sum() / b["shipments"].sum(), b["shipments"].sum())

    # ---------------- SIMULATED Ops weekly delivery report ----------------
    O = orders[(status == "delivered") & deliv.notna()]                                   # :24-25
    o_del, o_est = O["order_delivered_customer_date"], O["order_estimated_delivery_date"]
    add("KPI-002", "ops_simulated", f"{OPS}:19-20 SUM(delivered <= estimated) / COUNT(*)", (o_del <= o_est).sum() / len(O), len(O))
    add("KPI-004", "ops_simulated", f"{OPS}:17-18 SUM(delivered > estimated), section 1", (o_del > o_est).sum(), len(O))
    S2 = orders[(status == "delivered") & (deliv > est)]                                  # :34-35
    add("KPI-004", "ops_simulated", f"{OPS}:31 COUNT(*), section 2 (same count, other query)", len(S2))
    d = datediff_day(O["order_purchase_timestamp"], o_del)
    add("KPI-005", "ops_simulated", f"{OPS}:21 AVG(DATEDIFF(day, purchase, delivered))", d.mean(), d.count())
    d = datediff_day(S2["order_estimated_delivery_date"], S2["order_delivered_customer_date"])
    add("KPI-008", "ops_simulated", f"{OPS}:32 AVG(DATEDIFF(day, estimated, delivered))", d.mean(), d.count())
    d = datediff_day(O["order_purchase_timestamp"], O["order_delivered_carrier_date"])
    add("KPI-009", "ops_simulated", f"{OPS}:22 AVG(DATEDIFF(day, purchase, carrier)), NULLs ignored", d.mean(), d.count())
    IO = items.merge(orders, on="order_id", how="inner")                                  # :44-45
    IO = IO[IO["order_delivered_carrier_date"].notna()]                                   # :46
    add("KPI-011", "ops_simulated", f"{OPS}:42-43 SUM(carrier <= shipping_limit_date) / COUNT(*) over item rows",
        (IO["order_delivered_carrier_date"] <= IO["shipping_limit_date"]).sum() / len(IO), len(IO))
    approved = orders["order_approved_at"]
    add("KPI-017", "ops_simulated", f"{OPS}:51-53 COUNT(*) where approved IS NOT NULL", approved.notna().sum(), approved.notna().sum())
    # Definition written into conflicts.yaml C-13 after the first independent run, which had no
    # definition to implement: reproduced after the definition was clarified, see the audit log.
    A = orders[approved.notna()]
    by_purchase = A.groupby(A["order_purchase_timestamp"].dt.to_period("M")).size()
    by_approval = A.groupby(A["order_approved_at"].dt.to_period("M")).size()
    months = by_purchase.index.union(by_approval.index)
    shift = (by_purchase.reindex(months, fill_value=0) - by_approval.reindex(months, fill_value=0)).abs()
    moved = (A["order_purchase_timestamp"].dt.to_period("M") != A["order_approved_at"].dt.to_period("M")).sum()
    add("KPI-017", "diag_max_monthly_shift_purchase_vs_approval",
        "approved orders: max |purchase-month count - approval-month count|; n = orders whose months differ "
        "(definition clarified, C-13)", shift.max(), moved)

    # ---------------- SIMULATED Finance monthly revenue report ----------------
    FP = orders[~status.isin(["canceled", "unavailable"]) & approved.notna()].merge(items, on="order_id", how="inner")
    fp_gmv = FP["price"] + FP["freight_value"]
    add("KPI-013", "finance_simulated", f"{FIN}:18 SUM(freight) / SUM(price)", FP["freight_value"].sum() / FP["price"].sum(), len(FP))
    add("KPI-015", "finance_simulated", f"{FIN}:16 SUM(price + freight)", fp_gmv.sum(), FP["order_id"].nunique())
    add("KPI-016", "finance_simulated", f"{FIN}:17 AVG(price + freight) over item rows", fp_gmv.mean(), len(FP))
    add("KPI-017", "finance_simulated", f"{FIN}:15 COUNT(DISTINCT order_id)", FP["order_id"].nunique(), FP["order_id"].nunique())
    add("KPI-018", "finance_simulated", f"{FIN}:30 canceled / COUNT(*)", (status == "canceled").sum() / len(orders), len(orders))

    # ---------------- SIMULATED Sales dashboard extract ----------------
    SP = orders.merge(items, on="order_id", how="inner")                                  # :27-28
    add("KPI-013", "sales_simulated", f"{SALES}:26 SUM(freight) / SUM(price + freight)",
        SP["freight_value"].sum() / (SP["price"] + SP["freight_value"]).sum(), len(SP))
    add("KPI-015", "sales_simulated", f"{SALES}:24 SUM(price)", SP["price"].sum(), SP["order_id"].nunique())
    add("KPI-016", "sales_simulated", f"{SALES}:25 SUM(price) / COUNT(DISTINCT order_id)",
        SP["price"].sum() / SP["order_id"].nunique(), SP["order_id"].nunique())
    add("KPI-017", "sales_simulated", f"{SALES}:15 COUNT(*) over all orders", len(orders), len(orders))

    # Diagnostics that swap one definition into another report's population
    add("KPI-013", "diag_sales_formula_on_finance_population", f"{SALES}:26 formula over the {FIN}:21-22 population",
        FP["freight_value"].sum() / fp_gmv.sum(), len(FP))
    add("KPI-015", "diag_price_only_on_finance_population", f"{SALES}:24 SUM(price) over the {FIN}:21-22 population",
        FP["price"].sum(), FP["order_id"].nunique())
    add("KPI-016", "diag_order_grain_on_finance_population", f"{FIN}:16 GMV / COUNT(DISTINCT order_id), Finance population",
        fp_gmv.sum() / FP["order_id"].nunique(), FP["order_id"].nunique())

    # ---------------- SIMULATED Customer Service review report ----------------
    as_of = orders["order_purchase_timestamp"].max()                                      # :12
    add("KPI-019", "cs_simulated", f"{CS}:16-17 AVG(review_score) over every review row",
        reviews["review_score"].mean(), len(reviews))
    RD = reviews.merge(orders[status == "delivered"], on="order_id", how="inner")
    add("KPI-019", "diag_review_rows_delivered_only", f"{CS}:16-17 grain, orders with status delivered (transform.py:59)",
        RD["review_score"].mean(), len(RD))
    R2 = reviews.merge(orders[(status == "delivered") & deliv.notna()], on="order_id", how="inner")  # :26-29
    r2_late = R2["order_delivered_customer_date"] > R2["order_estimated_delivery_date"]
    add("KPI-020", "cs_simulated_late", f"{CS}:22-25 review rows, delivered > estimated",
        R2.loc[r2_late, "review_score"].mean(), r2_late.sum())
    add("KPI-020", "cs_simulated_on_time", f"{CS}:22-25 review rows, ELSE branch",
        R2.loc[~r2_late, "review_score"].mean(), (~r2_late).sum())
    C = orders[~status.isin(["canceled", "unavailable"])]                                 # :45
    c_del, c_est = C["order_delivered_customer_date"], C["order_estimated_delivery_date"]
    c_late_delivered = c_del > c_est
    c_late = c_late_delivered | (c_del.isna() & (c_est < as_of))                          # :35-38
    add("KPI-003", "cs_simulated", f"{CS}:40-43 late (delivered late or overdue at @as_of) / COUNT(*)", c_late.sum() / len(C), len(C))
    add("KPI-004", "cs_simulated", f"{CS}:35-38 late orders incl. overdue undelivered at @as_of", c_late.sum(), len(C))
    add("KPI-004", "diag_cs_delivered_late_part", f"{CS}:35 first WHEN branch only (delivered > estimated)",
        c_late_delivered.sum(), len(C))
    add("KPI-018", "cs_simulated", f"{CS}:50-51 canceled or unavailable / COUNT(*)",
        status.isin(["canceled", "unavailable"]).sum() / len(orders), len(orders))

    # ---------------- detail breakdowns ----------------
    details: dict[str, pd.DataFrame] = {}
    wk = O.assign(approval_week=tsql_week(O["order_approved_at"]))                        # :13, :26
    weekly = (wk.groupby("approval_week", dropna=False)
                .apply(lambda g: pd.Series({"orders_delivered": len(g),
                                            "on_time_rate": (g["order_delivered_customer_date"]
                                                             <= g["order_estimated_delivery_date"]).sum() / len(g)}),
                       include_groups=False))
    weekly.index = [("" if pd.isna(k) else k.strftime("%Y-%m-%d")) for k in weekly.index]
    details["detail_ops_weekly_on_time.csv"] = weekly

    def month_key(s):
        return s.dt.to_period("M").dt.to_timestamp().dt.strftime("%Y-%m-%d %H:%M:%S")

    vol = pd.DataFrame({
        "sales_orders_purchase_month": orders.groupby(month_key(orders["order_purchase_timestamp"])).size(),
        "finance_orders_approval_month": FP.groupby(month_key(FP["order_approved_at"]))["order_id"].nunique(),
        "ops_orders_approval_month": orders[approved.notna()].groupby(month_key(approved[approved.notna()])).size(),
    })
    details["detail_order_volume_by_month.csv"] = vol

    fin_m = FP.assign(gmv=fp_gmv).groupby(month_key(FP["order_approved_at"]))
    sal_m = SP.groupby(month_key(SP["order_purchase_timestamp"]))
    details["detail_revenue_by_month.csv"] = pd.DataFrame({
        "finance_gmv_approval_month": fin_m["gmv"].sum(),
        "sales_gmv_purchase_month": sal_m["price"].sum(),
        "finance_aov_item_grain": fin_m["gmv"].mean(),
        "sales_aov_order_grain": sal_m["price"].sum() / sal_m["order_id"].nunique(),
    })
    details["detail_review_by_lateness_buckets.csv"] = buckets
    details["detail_dq_summary.csv"] = quality.summarize(issues).set_index(["rule_name", "dq_action"])
    return checks, details


# ---- comparison ------------------------------------------------------------------------

def fmt(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    if isinstance(v, float):
        return f"{v:.12g}"
    return str(v)


def close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=1e-12)


def rel_diff(a: float, b: float) -> float:
    return 0.0 if a == b else abs(a - b) / max(abs(b), 1e-300)


DETAIL_KPI = {"detail_ops_weekly_on_time.csv": "KPI-002", "detail_order_volume_by_month.csv": "KPI-017",
              "detail_revenue_by_month.csv": "KPI-015/KPI-016", "detail_review_by_lateness_buckets.csv": "KPI-020",
              "detail_dq_summary.csv": "KPI-021"}


def compare(checks: list[dict], details: dict[str, pd.DataFrame], results_dir: Path = RESULTS) -> list[dict]:
    with open(results_dir / "variants.csv", encoding="utf-8") as fh:
        variants = {(r["kpi_id"], r["variant_id"]): r for r in csv.DictReader(fh)}

    rows = []
    for i, c in enumerate(checks, 1):
        ref = variants.get((c["kpi_id"], c["variant_id"]))
        if ref is None:
            ok, rd, ref_v, ref_n = False, None, "", ""
        else:
            ref_v, ref_n = float(ref["value"]), int(ref["n"])
            rd = rel_diff(c["value"], ref_v)
            ok = close(c["value"], ref_v) and (c["n"] is None or c["n"] == ref_n)
        rows.append({"check_id": f"V{i:02d}", "kpi_id": c["kpi_id"], "variant_id": c["variant_id"],
                     "method": c["method"], "independent_value": fmt(c["value"]), "independent_n": fmt(c["n"]),
                     "reconcile_value": ref["value"] if ref else "", "reconcile_n": ref["n"] if ref else "",
                     "rel_diff": "" if rd is None else ("<1e-9" if rd <= REL_TOL else f"{rd:.3g}"), "match": str(ok)})

    n_detail = 0
    for name, mine in sorted(details.items()):
        ref = pd.read_csv(results_dir / name, dtype=str, keep_default_na=False)
        keys = [c for c in ref.columns if c not in mine.columns]
        ref = ref.set_index(keys if len(keys) > 1 else keys[0])
        mine = mine.copy()
        mine.index = mine.index.map(lambda k: tuple(str(x) for x in k) if isinstance(k, tuple) else str(k))
        same_keys = set(mine.index) == set(ref.index)
        for col in ref.columns:
            worst, ok = 0.0, same_keys
            if same_keys:
                for k in ref.index:
                    a, b = mine.at[k, col], ref.at[k, col]
                    if pd.isna(a) or b == "":                 # a month with no rows on one side
                        ok = ok and pd.isna(a) and b == ""
                        continue
                    a, b = float(a), float(b)
                    worst = max(worst, rel_diff(a, b))
                    ok = ok and close(a, b)
            n_detail += 1
            rows.append({"check_id": f"D{n_detail:02d}", "kpi_id": DETAIL_KPI[name], "variant_id": f"{name}#{col}",
                         "method": "every row of the breakdown, recomputed in pandas",
                         "independent_value": "", "independent_n": str(len(mine)),
                         "reconcile_value": "", "reconcile_n": str(len(ref)),
                         "rel_diff": "<1e-9" if ok else f"{worst:.3g}", "match": str(ok)})
    return rows


def uncovered_variants(rows: list[dict], results_dir: Path = RESULTS) -> list[str]:
    """Variants of in-scope KPIs that no check touched."""
    with open(results_dir / "variants.csv", encoding="utf-8") as fh:
        want = {(r["kpi_id"], r["variant_id"]) for r in csv.DictReader(fh) if r["kpi_id"] in IN_SCOPE}
    have = {(r["kpi_id"], r["variant_id"]) for r in rows}
    return sorted(f"{k}/{v}" for k, v in want - have)


def write(rows: list[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run(data_dir: Path, out: Path = RESULTS / OUT_NAME) -> list[dict]:
    checks, details = compute(data_dir)
    rows = compare(checks, details)
    write(rows, out)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir")
    args = ap.parse_args()
    data_dir = resolve_data_dir(args.data_dir)
    missing = missing_csvs(data_dir)
    if missing:
        print(f"Olist CSVs not found in {data_dir}: {missing}\nNothing was written.", file=sys.stderr)
        return 2

    rows = run(data_dir)
    bad = [r for r in rows if r["match"] != "True"]
    gaps = uncovered_variants(rows)
    print(f"{len(rows) - len(bad)}/{len(rows)} independent checks match "
          f"({RESULTS.relative_to(ROOT).as_posix()}/{OUT_NAME})")
    for r in bad:
        print(f"  MISMATCH {r['kpi_id']} {r['variant_id']}: independent {r['independent_value']} "
              f"(n={r['independent_n']}) vs reconcile {r['reconcile_value']} (n={r['reconcile_n']}), "
              f"rel diff {r['rel_diff']}  [{r['method']}]")
    if gaps:
        print(f"  NOT COVERED: {', '.join(gaps)}")
    return 1 if bad or gaps else 0


if __name__ == "__main__":
    sys.exit(main())
