"""Reconcile tests. Translation-semantics tests run everywhere; data tests skip without the Olist CSVs."""
import csv
import filecmp

import duckdb
import pytest

from conftest import ROOT

import reconcile as rc

RESULTS = ROOT / "reconcile" / "results"


# ---- translation semantics (no data needed) --------------------------------------------

def test_datediff_day_translation_counts_midnights():
    """T-SQL DATEDIFF(day, '23:59', '00:01 next day') = 1, not 0. The DuckDB translation must agree."""
    con = duckdb.connect()
    got = con.execute("""SELECT date_diff('day', CAST(TIMESTAMP '2018-01-01 23:59' AS DATE),
                                                 CAST(TIMESTAMP '2018-01-02 00:01' AS DATE))""").fetchone()[0]
    assert got == 1


def test_tsql_week_bucket_translation():
    """DATEADD(week, DATEDIFF(week, 0, x), 0): Mon-Sat -> that Monday, Sunday -> next Monday."""
    con = duckdb.connect()
    cases = {"2018-03-05": "2018-03-05",   # Monday
             "2018-03-10": "2018-03-05",   # Saturday
             "2018-03-11": "2018-03-12"}   # Sunday -> following Monday
    for day, monday in cases.items():
        got = con.execute(f"SELECT CAST(date_trunc('week', TIMESTAMP '{day} 10:00' + INTERVAL 1 DAY) AS DATE)").fetchone()[0]
        assert str(got) == monday, day


def test_epoch_days_matches_pandas_total_seconds():
    con = duckdb.connect()
    got = con.execute("SELECT (epoch(TIMESTAMP '2018-01-03 12:00') - epoch(TIMESTAMP '2018-01-01 00:00')) / 86400.0").fetchone()[0]
    assert got == pytest.approx(2.5)


def test_variant_parser_reads_metadata():
    blocks = rc.parse_blocks("-- @variant KPI-999 x\n-- role: report\n-- source: a.sql:1\nSELECT 1 AS value, 1 AS n;\n")
    assert blocks[0]["kpi_id"] == "KPI-999" and blocks[0]["meta"]["role"] == "report"
    assert blocks[0]["sql"].startswith("SELECT 1")


# ---- committed results are complete ----------------------------------------------------

def test_committed_results_cover_every_variant_block():
    with open(RESULTS / "variants.csv", encoding="utf-8") as fh:
        have = {(r["kpi_id"], r["variant_id"]) for r in csv.DictReader(fh)}
    want = {(b["kpi_id"], b["variant_id"])
            for name in rc.VARIANT_SCRIPTS
            for b in rc.parse_blocks((rc.SQL_DIR / name).read_text(encoding="utf-8")) if b["kind"] == "variant"}
    assert have == want, "results are stale: run python reconcile/reconcile.py"


def test_committed_legacy_crosscheck_all_match():
    with open(RESULTS / "legacy_crosscheck.csv", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows and all(r["match"] == "True" for r in rows)


# ---- data-dependent --------------------------------------------------------------------

def test_reconcile_reproduces_committed_results(data_dir, tmp_path):
    """Re-running reconcile from the raw CSVs gives byte-identical results files."""
    out = rc.run(data_dir, tmp_path)
    for f in ["variants.csv", "run_metadata.json", *[p.name for p in RESULTS.glob("detail_*.csv")]]:
        assert filecmp.cmp(tmp_path / f, RESULTS / f, shallow=False), f"{f} differs: re-run reconcile and commit"
    assert out["meta"]["row_counts"]["fact_shipment"] > 0


def test_fact_rebuild_respects_quality_rules(data_dir, tmp_path):
    con = rc.run(data_dir, tmp_path)["con"]
    assert con.execute("SELECT COUNT(*) FROM fact_shipment WHERE transit_days > 120").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM fact_shipment WHERE order_delivered_customer_date IS NULL").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM fact_shipment").fetchone()[0] == 0
