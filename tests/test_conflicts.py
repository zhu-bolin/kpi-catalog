"""A KPI calculated in 2+ sources must be in the conflicts register, or recorded as consistent with evidence."""
import csv

import pytest
import yaml

from conftest import ROOT, kpi_docs

DOCS = [d for _, d in kpi_docs()]
CONFLICTS = yaml.safe_load((ROOT / "conflicts" / "conflicts.yaml").read_text(encoding="utf-8"))["conflicts"]
with open(ROOT / "conflicts" / "conflicts_register.csv", encoding="utf-8") as fh:
    REGISTER = list(csv.DictReader(fh))


def calculating_files(doc: dict) -> set[str]:
    return {s["path"] for s in doc["sources"] if s["role"] == "calculates"}


@pytest.mark.parametrize("doc", DOCS, ids=[d["id"] for d in DOCS])
def test_multi_source_kpi_is_registered_or_shown_consistent(doc):
    files = calculating_files(doc)
    check = doc["conflict_check"]
    if len(files) < 2:
        assert check["status"] in {"single source", "conflict registered"}, doc["id"]
        return
    in_register = {r["conflict_id"] for r in REGISTER if r["kpi_id"] == doc["id"]}
    if check["status"] == "conflict registered":
        assert in_register, f"{doc['id']} says 'conflict registered' but has no row in conflicts_register.csv"
        assert set(check["conflict_ids"]) == in_register, f"{doc['id']}: YAML {check['conflict_ids']} != register {sorted(in_register)}"
    else:
        assert check["status"] == "consistent", (
            f"{doc['id']} is calculated in {len(files)} sources but is neither in the register nor marked consistent")
        assert check.get("evidence"), f"{doc['id']} marked consistent without evidence"
        assert not in_register, f"{doc['id']} marked consistent but has register rows {in_register}"


def test_every_register_row_points_at_a_catalogued_kpi():
    ids = {d["id"] for d in DOCS}
    assert {r["kpi_id"] for r in REGISTER} <= ids


def test_register_matches_conflicts_yaml():
    assert [c["id"] for c in CONFLICTS] == [r["conflict_id"] for r in REGISTER]


def test_all_conflicts_open_with_allowed_types():
    allowed = {"grain", "filter", "date basis", "numerator", "denominator"}
    for r in REGISTER:
        assert r["status"] == "open - needs owner decision"
        assert set(r["difference_type"].split("; ")) <= allowed, r["conflict_id"]


def test_register_rows_compare_two_different_reports():
    for c in CONFLICTS:
        assert c["a"]["variant"] != c["b"]["variant"], c["id"]
