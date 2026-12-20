"""Every cited file:line exists and contains the column/expression the catalog quotes."""
import re
from pathlib import Path

import pytest

from conftest import ROOT, kpi_docs, variants

import reconcile as rc

SOURCES = [(d["id"], s) for _, d in kpi_docs() for s in d["sources"]]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _lines(path: Path, spec: str) -> str:
    start, _, end = spec.partition("-")
    start, end = int(start), int(end or start)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert 1 <= start <= end <= len(lines), f"{path}:{spec} outside 1-{len(lines)}"
    return "\n".join(lines[start - 1:end])


@pytest.mark.parametrize("kpi,src", SOURCES, ids=[f"{k}:{s['path'].split('/')[-1]}:{s['lines']}" for k, s in SOURCES])
def test_citation_contains_expression(kpi, src):
    path = ROOT / src["path"]
    assert path.exists(), f"{kpi} cites missing file {src['path']}"
    assert _norm(src["expression"]) in _norm(_lines(path, src["lines"])), (
        f"{kpi}: '{src['expression']}' not found in {src['path']}:{src['lines']}")


@pytest.mark.parametrize("kpi,src", [(k, s) for k, s in SOURCES if "variant" in s],
                         ids=[f"{k}:{s['variant']}" for k, s in SOURCES if "variant" in s])
def test_cited_variant_exists_in_results(kpi, src):
    assert (kpi, src["variant"]) in variants(), f"{kpi}/{src['variant']} missing from variants.csv"


def _variant_blocks():
    for name in rc.VARIANT_SCRIPTS:
        for b in rc.parse_blocks((rc.SQL_DIR / name).read_text(encoding="utf-8")):
            if b["kind"] == "variant":
                yield b


@pytest.mark.parametrize("block", list(_variant_blocks()), ids=lambda b: f"{b['kpi_id']}/{b['variant_id']}")
def test_every_sql_variant_cites_real_lines(block):
    assert block["meta"].get("role") in {"report", "diagnostic"}
    source = block["meta"].get("source", "")
    assert source, "variant has no source"
    for part in source.split(";"):
        path, _, spec = part.strip().rpartition(":")
        _lines(ROOT / "sources" / path, spec)


def test_copied_sources_are_unmodified():
    """sources/README.md records a SHA-256 per copied file; the copies must still match."""
    import hashlib
    readme = (ROOT / "sources" / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"\| `([^`]+)` \|[^|]*\| `([0-9a-f]{64})` \|", readme)
    assert len(rows) == 5
    for rel, sha in rows:
        data = (ROOT / "sources" / "delivery-performance-pipeline" / rel).read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha, f"{rel} differs from the recorded copy"
