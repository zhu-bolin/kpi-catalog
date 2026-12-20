"""Every KPI YAML validates against the JSON Schema."""
import json

import jsonschema
import pytest

from conftest import ROOT, kpi_docs

SCHEMA = json.loads((ROOT / "catalog" / "schema" / "kpi.schema.json").read_text(encoding="utf-8"))
DOCS = kpi_docs()


def test_catalog_has_15_to_25_kpis():
    assert 15 <= len(DOCS) <= 25


@pytest.mark.parametrize("name,doc", DOCS, ids=[n for n, _ in DOCS])
def test_yaml_matches_schema(name, doc):
    jsonschema.validate(doc, SCHEMA)


@pytest.mark.parametrize("name,doc", DOCS, ids=[n for n, _ in DOCS])
def test_file_name_starts_with_id(name, doc):
    assert name.startswith(doc["id"] + "_")


def test_ids_are_unique():
    ids = [d["id"] for _, d in DOCS]
    assert len(ids) == len(set(ids))


def test_schema_rejects_an_endorsed_entry():
    """Guard rail: nothing can be marked endorsed without changing the schema on purpose."""
    doc = dict(DOCS[0][1], endorsement_status="endorsed")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, SCHEMA)
