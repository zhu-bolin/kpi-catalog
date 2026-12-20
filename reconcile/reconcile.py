"""Compute every variant of every catalogued KPI with DuckDB over the raw Olist CSVs.

    python reconcile/reconcile.py [--data-dir PATH]

Data directory: --data-dir, else $OLIST_DATA_DIR, else ./data/raw.
Outputs (all in reconcile/results/):
    variants.csv            one row per KPI variant: value + row count + the source it translates
    detail_<name>.csv       breakdowns (monthly, per rule, per bucket)
    run_metadata.json       input row counts and DuckDB version
    legacy_crosscheck.csv   written by crosscheck_legacy.py when the legacy SQLite build is available

Every figure in conflicts/ and README.md is read from these files, never typed in.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SQL_DIR = ROOT / "reconcile" / "sql"
RESULTS = ROOT / "reconcile" / "results"
SETUP_SCRIPTS = ["00_load.sql", "01_fact_shipment.sql", "02_legacy_views.sql"]
VARIANT_SCRIPTS = ["10_delivery_variants.sql", "20_commercial_variants.sql"]
REQUIRED_CSVS = [
    "olist_orders_dataset.csv", "olist_order_items_dataset.csv", "olist_order_reviews_dataset.csv",
    "olist_products_dataset.csv", "olist_sellers_dataset.csv", "olist_customers_dataset.csv",
    "olist_geolocation_dataset.csv",
]
VARIANT_FIELDS = ["kpi_id", "variant_id", "role", "source", "value", "n"]


def resolve_data_dir(arg: str | None) -> Path:
    return Path(arg or os.environ.get("OLIST_DATA_DIR") or ROOT / "data" / "raw").resolve()


def missing_csvs(data_dir: Path) -> list[str]:
    return [f for f in REQUIRED_CSVS if not (data_dir / f).exists()]


def parse_blocks(text: str) -> list[dict]:
    """Split a variants file into @variant / @detail blocks with their metadata and SQL."""
    blocks, cur = [], None
    for line in text.splitlines():
        m = re.match(r"--\s*@(variant|detail)\s+(\S+)(?:\s+(\S+))?", line)
        if m:
            cur = {"kind": m.group(1), "sql": [], "meta": {}}
            if cur["kind"] == "variant":
                cur["kpi_id"], cur["variant_id"] = m.group(2), m.group(3)
            else:
                cur["name"] = m.group(2)
            blocks.append(cur)
            continue
        if cur is None:
            continue
        meta = re.match(r"--\s*(role|source|translation):\s*(.*)", line)
        if meta:
            key, val = meta.groups()
            cur["meta"][key] = (cur["meta"].get(key, "") + " " + val).strip() if key == "translation" else val.strip()
        elif not line.strip().startswith("--"):
            cur["sql"].append(line)
    for b in blocks:
        b["sql"] = "\n".join(b["sql"]).strip()
    return blocks


def fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.12g}"
    return str(v)


def build_database(data_dir: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    # One thread = one summation order, so floating-point results are identical on every run
    con.execute("SET threads = 1")
    for name in SETUP_SCRIPTS:
        sql = (SQL_DIR / name).read_text(encoding="utf-8").replace("{data_dir}", data_dir.as_posix())
        con.execute(sql)
    return con


def run(data_dir: Path, results_dir: Path = RESULTS) -> dict:
    con = build_database(data_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    variants = []
    for name in VARIANT_SCRIPTS:
        for b in parse_blocks((SQL_DIR / name).read_text(encoding="utf-8")):
            cur = con.execute(b["sql"])
            if b["kind"] == "variant":
                rows = cur.fetchall()
                if len(rows) != 1:
                    raise RuntimeError(f"{b['kpi_id']}/{b['variant_id']} returned {len(rows)} rows, expected 1")
                value, n = rows[0]
                variants.append({"kpi_id": b["kpi_id"], "variant_id": b["variant_id"],
                                 "role": b["meta"].get("role", ""), "source": b["meta"].get("source", ""),
                                 "value": fmt(value), "n": fmt(n)})
            else:
                cols = [d[0] for d in cur.description]
                with open(results_dir / f"detail_{b['name']}.csv", "w", newline="", encoding="utf-8") as fh:
                    w = csv.writer(fh, lineterminator="\n")
                    w.writerow(cols)
                    w.writerows([[fmt(v) for v in row] for row in cur.fetchall()])

    with open(results_dir / "variants.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=VARIANT_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(variants)

    tables = ["olist_orders_dataset", "olist_order_items_dataset", "olist_order_reviews_dataset",
              "shipments", "fact_shipment", "dq_issues"]
    meta = {
        "duckdb_version": duckdb.__version__,
        "row_counts": {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables},
        "variants": len(variants),
    }
    (results_dir / "run_metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"con": con, "variants": variants, "meta": meta}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir")
    ap.add_argument("--skip-crosscheck", action="store_true")
    args = ap.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    missing = missing_csvs(data_dir)
    if missing:
        print(f"Olist CSVs not found in {data_dir}: {missing}\n"
              "Download them first (see README.md, 'Data'). Nothing was written.", file=sys.stderr)
        return 2

    out = run(data_dir)
    print(f"{out['meta']['variants']} KPI variants written to {RESULTS.relative_to(ROOT)}/variants.csv")
    print(f"fact_shipment rows: {out['meta']['row_counts']['fact_shipment']:,}")

    if not args.skip_crosscheck:
        sys.path.insert(0, str(Path(__file__).parent))
        import crosscheck_legacy
        summary = crosscheck_legacy.run(out["con"])
        print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
