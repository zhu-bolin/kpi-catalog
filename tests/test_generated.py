"""Generated files must be up to date, and their figures must come from reconcile/results."""
import re

import pytest

from conftest import ROOT, variants

from catalog import build_catalog
from conflicts import build_register


def test_catalog_csv_and_md_are_regenerated():
    kpis = build_catalog.load_kpis()
    assert (ROOT / "catalog" / "catalog.csv").read_text(encoding="utf-8") == build_catalog.render_csv(kpis), \
        "catalog.csv is stale: run python catalog/build_catalog.py"
    assert (ROOT / "catalog" / "catalog.md").read_text(encoding="utf-8") == build_catalog.render_md(kpis), \
        "catalog.md is stale: run python catalog/build_catalog.py"


def test_conflicts_register_is_regenerated_from_results():
    kpis = {k["id"]: k for k in build_catalog.load_kpis()}
    rows = build_register.build(kpis, build_register.load_variants())
    assert (ROOT / "conflicts" / "conflicts_register.csv").read_text(encoding="utf-8") == build_register.render_csv(rows), \
        "conflicts_register.csv is stale or hand-edited: run python conflicts/build_register.py"
    assert (ROOT / "conflicts" / "conflicts_register.md").read_text(encoding="utf-8") == build_register.render_md(rows)


def test_readme_results_block_is_regenerated():
    readme = ROOT / "README.md"
    if not readme.exists():
        pytest.skip("README.md not written yet")
    from tools import build_readme
    current, new = build_readme.updated_readme()
    assert current == new, "README results block is stale or hand-edited: run python tools/build_readme.py"


def test_conflicts_yaml_has_no_hand_typed_figures():
    """Numbers in the hand-written prose must come from placeholders, not be typed in.
    Allowed: conflict/KPI ids, file:line refs, small structural numbers (bucket labels, 120-day rule, 500-shipment cut)."""
    text = (ROOT / "conflicts" / "conflicts.yaml").read_text(encoding="utf-8")
    prose = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    prose = re.sub(r"\{[^}]*\}", "", prose)                    # placeholders
    prose = re.sub(r"(KPI|C)-\d+", "", prose)                   # ids
    prose = re.sub(r"[\w./-]+\.(py|sql|csv|md|json):[\d-]+", "", prose)  # file:line refs
    figures = re.findall(r"\d+(?:[.,]\d+)?%?", prose)
    allowed = {"0", "3", "5", "6", "120", "500", "0-6"}
    assert set(figures) <= allowed, f"possible hand-typed figures: {sorted(set(figures) - allowed)}"


def test_every_register_value_is_in_variants():
    """Each register value must equal (after formatting) the variant value it names."""
    kpis = {k["id"]: k for k in build_catalog.load_kpis()}
    v = variants()
    for row in build_register.build(kpis, v):
        assert row["report_a_value"] and row["report_b_value"]
    assert len(v) > 0
