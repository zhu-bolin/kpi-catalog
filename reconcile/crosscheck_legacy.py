"""Verify the DuckDB translation against the legacy pipeline's own output.

The legacy repo (delivery-performance-pipeline) builds a SQLite database with
`python -m dpp run` and writes reports/findings.json with `python -m dpp report`.
If both exist, this script compares them with the DuckDB re-implementation:

- fact_shipment: same order_ids, same row count
- every legacy view, column by column (vw_monthly_performance, vw_route_performance,
  vw_seller_performance, vw_late_breakdown, vw_review_by_lateness, vw_dq_summary)
- the headline figures in findings.json that report.py derives from those views

Locations: $LEGACY_REPO (default ../delivery-performance-pipeline). Output:
reconcile/results/legacy_crosscheck.csv. If the legacy build is absent, the script
says so and leaves the committed file untouched.
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reconcile" / "results" / "legacy_crosscheck.csv"
REL_TOL = 1e-9

# (legacy view, DuckDB view, key columns, value columns)
VIEW_PAIRS = [
    ("vw_monthly_performance", "dk_monthly_performance", ["year", "month"],
     ["shipments", "on_time_rate", "avg_promised_days", "avg_transit_days", "freight_total"]),
    ("vw_route_performance", "dk_route_performance", ["route_id"],
     ["shipments", "on_time_rate", "avg_transit_days", "avg_promised_days", "freight_per_kg"]),
    ("vw_seller_performance", "dk_seller_performance", ["seller_id"],
     ["shipments", "late_rate", "avg_handling_days", "avg_last_mile_days"]),
    ("vw_late_breakdown", "dk_late_breakdown", ["outcome"],
     ["shipments", "avg_handling_days", "avg_last_mile_days", "avg_promised_days"]),
    ("vw_review_by_lateness", "dk_review_by_lateness", ["lateness_bucket"],
     ["shipments", "avg_review_score"]),
    ("vw_dq_summary", "dk_dq_summary", ["rule_name", "dq_action"], ["orders"]),
]

# findings.json key -> DuckDB SQL that reproduces report.py's derivation
FINDINGS = {
    "shipments": "SELECT SUM(shipments) FROM dk_late_breakdown",
    "on_time_rate": "SELECT SUM(on_time_rate*shipments)/SUM(shipments) FROM dk_monthly_performance WHERE shipments >= 500",
    "avg_promised_days": "SELECT AVG(avg_promised_days) FROM dk_late_breakdown",
    "late_handling_days": "SELECT avg_handling_days FROM dk_late_breakdown WHERE outcome = 'Late'",
    "ontime_handling_days": "SELECT avg_handling_days FROM dk_late_breakdown WHERE outcome = 'On time'",
    "late_last_mile_days": "SELECT avg_last_mile_days FROM dk_late_breakdown WHERE outcome = 'Late'",
    "ontime_last_mile_days": "SELECT avg_last_mile_days FROM dk_late_breakdown WHERE outcome = 'On time'",
    "review_early": "SELECT avg_review_score FROM dk_review_by_lateness WHERE lateness_bucket LIKE '1:%'",
    "review_8plus_late": "SELECT avg_review_score FROM dk_review_by_lateness WHERE lateness_bucket LIKE '5:%'",
}

FIELDS = ["check", "column", "rows_compared", "rows_missing", "max_abs_diff", "match"]


def _close(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= REL_TOL * max(1.0, abs(float(a)), abs(float(b)))


def _diff(d: float) -> str:
    return "<1e-9" if d < 1e-9 else f"{d:.3g}"


def _rows(cur, keys, cols):
    names = [d[0] for d in cur.description]
    out = {}
    for row in cur.fetchall():
        rec = dict(zip(names, row))
        out[tuple(str(rec[k]) for k in keys)] = rec
    return out


def legacy_paths() -> tuple[Path, Path]:
    repo = Path(os.environ.get("LEGACY_REPO", ROOT.parent / "delivery-performance-pipeline"))
    return repo / "delivery.db", repo / "reports" / "findings.json"


def run(con) -> str:
    db, findings_path = legacy_paths()
    if not db.exists():
        return f"Legacy SQLite build not found at {db}; cross-check skipped (committed results kept)."

    lite = sqlite3.connect(db)
    results = []

    legacy_ids = {r[0] for r in lite.execute("SELECT order_id FROM fact_shipment")}
    duck_ids = {r[0] for r in con.execute("SELECT order_id FROM fact_shipment").fetchall()}
    results.append({"check": "fact_shipment", "column": "order_id set",
                    "rows_compared": len(legacy_ids & duck_ids),
                    "rows_missing": len(legacy_ids ^ duck_ids), "max_abs_diff": "",
                    "match": legacy_ids == duck_ids})

    for lview, dview, keys, cols in VIEW_PAIRS:
        legacy = _rows(lite.execute(f"SELECT * FROM {lview}"), keys, cols)
        duck = _rows(con.execute(f"SELECT * FROM {dview}"), keys, cols)
        common = legacy.keys() & duck.keys()
        missing = len(legacy.keys() ^ duck.keys())
        for col in cols:
            diffs = [abs(float(legacy[k][col]) - float(duck[k][col]))
                     for k in common if legacy[k][col] is not None and duck[k][col] is not None]
            ok = missing == 0 and all(_close(legacy[k][col], duck[k][col]) for k in common)
            results.append({"check": lview, "column": col, "rows_compared": len(common),
                            "rows_missing": missing, "max_abs_diff": _diff(max(diffs, default=0)),
                            "match": ok})

    if findings_path.exists():
        findings = json.loads(findings_path.read_text())
        for key, sql in FINDINGS.items():
            dv = con.execute(sql).fetchone()[0]
            lv = findings[key]
            results.append({"check": "findings.json", "column": key, "rows_compared": 1, "rows_missing": 0,
                            "max_abs_diff": _diff(abs(float(lv) - float(dv))), "match": _close(lv, dv)})

    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(results)
    bad = [r for r in results if not r["match"]]
    return (f"Legacy cross-check: {len(results) - len(bad)}/{len(results)} checks match "
            f"-> {OUT.relative_to(ROOT)}" + (f"\nMISMATCHES: {bad}" if bad else ""))
