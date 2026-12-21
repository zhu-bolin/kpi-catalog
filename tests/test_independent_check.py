"""Independent check tests. Semantics and committed-result tests run everywhere; the data test
skips without the Olist CSVs (as in CI)."""
import ast
import csv
import filecmp

import pandas as pd

from conftest import ROOT, VARIANTS, kpi_docs

import independent_check as ic

RESULT = ROOT / "reconcile" / "results" / ic.OUT_NAME


def _rows() -> list[dict]:
    with open(RESULT, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---- the check really is independent of the DuckDB code --------------------------------

def test_independent_check_does_not_use_duckdb_or_the_translation():
    tree = ast.parse((ROOT / "reconcile" / "independent_check.py").read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"duckdb", "reconcile", "crosscheck_legacy"}
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not any(s.endswith(".sql") and "simulated_legacy" not in s for s in strings)


# ---- T-SQL semantics as implemented in pandas (no data needed) --------------------------

def test_datediff_day_counts_midnights():
    start = pd.Series(pd.to_datetime(["2018-01-01 23:59", "2018-01-01 00:00"]))
    end = pd.Series(pd.to_datetime(["2018-01-02 00:01", "2018-01-01 23:59"]))
    assert ic.datediff_day(start, end).tolist() == [1, 0]


def test_tsql_week_bucket():
    """DATEADD(week, DATEDIFF(week, 0, x), 0): Mon-Sat -> that Monday, Sunday -> next Monday."""
    cases = {"2018-03-05 10:00": "2018-03-05",   # Monday
             "2018-03-10 10:00": "2018-03-05",   # Saturday
             "2018-03-11 10:00": "2018-03-12"}   # Sunday
    got = ic.tsql_week(pd.Series(pd.to_datetime(list(cases))))
    assert got.dt.strftime("%Y-%m-%d").tolist() == list(cases.values())


# ---- committed results ------------------------------------------------------------------

def test_committed_independent_check_all_match():
    rows = _rows()
    assert rows and all(r["match"] == "True" for r in rows), [r["check_id"] for r in rows if r["match"] != "True"]


def test_independent_method_means_every_variant_was_checked():
    """A KPI may claim 'independent re-implementation' only if every one of its variants is in the check."""
    claimed = {d["id"] for _, d in kpi_docs() if "independent re-implementation" in d["verification_method"]}
    assert claimed and claimed <= set(ic.IN_SCOPE)
    with open(VARIANTS, encoding="utf-8") as fh:
        want = {(r["kpi_id"], r["variant_id"]) for r in csv.DictReader(fh) if r["kpi_id"] in claimed}
    have = {(r["kpi_id"], r["variant_id"]) for r in _rows()}
    assert not want - have, f"variants with no independent check: {sorted(want - have)}"


def test_every_in_scope_kpi_claims_the_independent_method():
    claimed = {d["id"] for _, d in kpi_docs() if "independent re-implementation" in d["verification_method"]}
    assert set(ic.IN_SCOPE) <= claimed


# ---- data-dependent ---------------------------------------------------------------------

def test_independent_check_reproduces_committed_result(data_dir, tmp_path):
    out = tmp_path / ic.OUT_NAME
    rows = ic.run(data_dir, out)
    assert all(r["match"] == "True" for r in rows)
    assert not ic.uncovered_variants(rows)
    assert filecmp.cmp(out, RESULT, shallow=False), "independent_check.csv differs: re-run reconcile/independent_check.py"
