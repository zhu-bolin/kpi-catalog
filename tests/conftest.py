import csv
import subprocess
import sys
from pathlib import Path, PurePath

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "reconcile"))

KPI_DIR = ROOT / "catalog" / "kpis"
VARIANTS = ROOT / "reconcile" / "results" / "variants.csv"


def kpi_docs() -> list[tuple[str, dict]]:
    return [(p.name, yaml.safe_load(p.read_text(encoding="utf-8"))) for p in sorted(KPI_DIR.glob("*.yaml"))]


def variants() -> dict[tuple[str, str], dict]:
    with open(VARIANTS, encoding="utf-8") as fh:
        return {(r["kpi_id"], r["variant_id"]): r for r in csv.DictReader(fh)}


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """The Olist CSV folder, or skip: CI has no data (the licence forbids committing it)."""
    import reconcile as rc
    d = rc.resolve_data_dir(None)
    missing = rc.missing_csvs(d)
    if missing:
        pytest.skip(f"Olist CSVs not available in {d} (set OLIST_DATA_DIR); missing {len(missing)} files")
    return d


_REAL_POPEN = subprocess.Popen


class _NoModelPopen(_REAL_POPEN):
    """subprocess.Popen that refuses to start the Claude Code CLI, so no test can call a model."""

    def __init__(self, args, *a, **kw):
        argv0 = args.split()[0] if isinstance(args, str) and args.split() else (args[0] if args else "")
        if PurePath(str(argv0)).stem.lower() == "claude":
            raise RuntimeError("tests must not call a model: a `claude` subprocess was blocked")
        super().__init__(args, *a, **kw)


@pytest.fixture(autouse=True)
def no_model_calls(monkeypatch):
    """Every test runs without a model: the evaluation's only model access is the `claude` CLI."""
    monkeypatch.setattr(subprocess, "Popen", _NoModelPopen)
