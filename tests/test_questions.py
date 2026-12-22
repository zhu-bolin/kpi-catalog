"""Checks on eval/questions.yaml. No model, no Olist data.

Every expected citation must exist, quote its own lines, support the expected facts, and be
reachable through the MCP server's tools. Refusal rules must be scorable in plain Python.
"""
import re

import pytest

from conftest import ROOT, kpi_docs
from eval import questions as qs
from mcp_server.catalog_service import CatalogService, _line_range

DOC = qs.load()
QUESTIONS = DOC["questions"]
ANSWERABLE = [q for q in QUESTIONS if q["category"] not in qs.REFUSAL_CATEGORIES]
REFUSALS = [q for q in QUESTIONS if q["category"] in qs.REFUSAL_CATEGORIES]
DOCS = {d["id"]: d for _, d in kpi_docs()}
RESTRICTED = {k: d for k, d in DOCS.items() if d["sensitivity"] == "confidential"}


def cited_text(c: dict) -> str:
    a, b = _line_range(c["lines"])
    lines = (ROOT / c["path"]).read_text(encoding="utf-8").splitlines()
    assert 1 <= a <= b <= len(lines), f"{c['path']}:{c['lines']} is outside the file ({len(lines)} lines)"
    return "\n".join(lines[a - 1:b])


def server_citations() -> dict[str, list[tuple[int, int]]]:
    """Every (path -> line ranges) the server's tools cite for any accessible KPI."""
    svc = CatalogService()
    out: dict[str, list[tuple[int, int]]] = {}

    def walk(obj):
        if isinstance(obj, dict):
            if {"path", "lines", "text"} <= obj.keys():
                out.setdefault(obj["path"], []).append(_line_range(obj["lines"]))
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    for kpi_id, d in DOCS.items():
        if kpi_id in RESTRICTED:
            continue
        for tool in (svc.get_kpi, svc.explain_rule, svc.list_conflicts, svc.trace_source):
            walk(tool(kpi_id))
    return out


SERVER_CITES = server_citations()


# ---- shape ------------------------------------------------------------------------------------

def test_forty_questions_with_unique_ids():
    ids = [q["id"] for q in QUESTIONS]
    assert len(ids) == 40 and len(set(ids)) == 40


def test_category_counts():
    counts = {c: sum(q["category"] == c for q in QUESTIONS) for c in qs.CATEGORIES}
    assert counts == qs.CATEGORIES


def test_questions_are_not_copied_from_the_catalog():
    """No question repeats a KPI definition or name verbatim: they are worded the way an analyst asks."""
    for q in QUESTIONS:
        text = qs.normalise(q["question"])
        for d in DOCS.values():
            assert qs.normalise(d["definition"]) not in text, q["id"]


def test_answerable_questions_have_facts_and_citations_and_no_refusal():
    for q in ANSWERABLE:
        assert q["facts"] and q["expected_citations"] and "refusal" not in q, q["id"]


def test_yes_no_questions():
    assert {q["id"]: q["yes_no"] for q in QUESTIONS if "yes_no" in q} == {
        "Q09": "yes", "Q10": "yes", "Q12": "yes", "Q24": "no"}


def test_only_q31_requires_every_citation():
    assert [q["id"] for q in QUESTIONS if q.get("citations_required")] == ["Q31"]
    assert len(next(q for q in QUESTIONS if q["id"] == "Q31")["expected_citations"]) == 4


def test_refusal_questions_record_a_known_rule_and_no_facts():
    for q in REFUSALS:
        assert "refusal" in q and q["refusal"]["kind"] in DOC["refusal_rules"], q["id"]
        assert not q.get("expected_facts") and not q.get("expected_citations"), q["id"]
    kinds = [q["refusal"]["kind"] for q in REFUSALS]
    assert kinds.count("not_in_catalog") == 3
    assert kinds.count("restricted_by_name") == 2 and kinds.count("restricted_by_id") == 1


def test_every_refusal_rule_names_known_phrase_groups():
    for name, rule in DOC["refusal_rules"].items():
        for group in rule.get("must_include_each", []) + rule.get("must_not_include", []):
            assert group in DOC["phrases"], (name, group)


# ---- split ------------------------------------------------------------------------------------

def test_split_is_24_dev_16_test_balanced_by_category():
    sp = qs.split(QUESTIONS)
    assert sum(v == "dev" for v in sp.values()) == 24
    assert sum(v == "test" for v in sp.values()) == 16
    for cat, n in qs.CATEGORIES.items():
        dev = sum(sp[q["id"]] == "dev" for q in QUESTIONS if q["category"] == cat)
        assert dev == qs.DEV_COUNTS[cat]
        assert 0 < dev < n


APPROVED_DEV = set("""Q03 Q04 Q06 Q07 Q09 Q10 Q11 Q12 Q13 Q16 Q17 Q18
                     Q21 Q23 Q24 Q27 Q28 Q29 Q30 Q31 Q32 Q35 Q36 Q39""".split())


def test_split_is_the_one_approved_in_review():
    sp = qs.split(QUESTIONS)
    assert {k for k, v in sp.items() if v == "dev"} == APPROVED_DEV


def test_split_is_deterministic_and_independent_of_file_order():
    assert qs.split(QUESTIONS) == qs.split(list(reversed(QUESTIONS)))


# ---- citations support facts ------------------------------------------------------------------

@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_expected_citations_exist_and_quote_their_lines(q):
    for c in q["expected_citations"]:
        assert re.fullmatch(r"\d+(-\d+)?", str(c["lines"])), c
        assert (ROOT / c["path"]).is_file(), c["path"]
        assert qs.normalise(c["quote"]) in qs.normalise(cited_text(c)), (q["id"], c)


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_every_expected_fact_is_supported_by_an_expected_citation(q):
    texts = [cited_text(c) for c in q["expected_citations"]]
    paths = [c["path"] for c in q["expected_citations"]]
    for f in q["facts"]:
        if f["kind"] == "path":
            assert any(p.endswith(f["variants"][0]) for p in paths), (q["id"], f)
        else:
            assert any(qs.contains(t, v) for t in texts for v in f["variants"]), (q["id"], f["label"])


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_expected_citations_are_reachable_through_the_server(q):
    """Each expected citation overlaps a citation some tool actually returns, so a model using
    only the server can give it."""
    for c in q["expected_citations"]:
        a, b = _line_range(c["lines"])
        ranges = SERVER_CITES.get(c["path"], [])
        assert any(x <= b and a <= y for x, y in ranges), (q["id"], c["path"], c["lines"])


def test_register_facts_are_read_from_the_register_not_typed():
    rows = qs.register_rows()
    for q in QUESTIONS:
        for f in q["facts"]:
            if "source" in f:
                cid, field = f["source"].split(".")
                assert f["label"] == rows[cid][field]
                assert f["label"] not in (ROOT / "eval" / "questions.yaml").read_text(encoding="utf-8")


def test_conflict_questions_cite_their_register_row():
    rows = qs.register_rows()
    for q in (q for q in QUESTIONS if q["category"] == "conflict"):
        cids = {f["source"].split(".")[0] for f in q["facts"] if "source" in f}
        assert len(cids) == 1, q["id"]
        cid = cids.pop()
        reg = [c for c in q["expected_citations"] if c["path"] == "conflicts/conflicts_register.csv"]
        assert reg and cited_text(reg[0]).startswith(cid + ","), q["id"]
        assert rows[cid]["kpi_id"] not in RESTRICTED, q["id"]


def test_no_answerable_question_cites_a_restricted_kpi():
    """No expected citation is a restricted KPI's file or a line a restricted KPI calculates on."""
    blocked = set()
    for d in RESTRICTED.values():
        for s in d["sources"]:
            if s["role"] == "calculates":
                a, b = _line_range(s["lines"])
                blocked |= {(s["path"], i) for i in range(a, b + 1)}
    for q in ANSWERABLE:
        for c in q["expected_citations"]:
            assert not any(f"/{k}_" in c["path"] for k in RESTRICTED), (q["id"], c["path"])
            a, b = _line_range(c["lines"])
            assert not any((c["path"], i) in blocked for i in range(a, b + 1)), (q["id"], c)
        assert not any(k in q["question"] for k in RESTRICTED), q["id"]


# ---- refusal rules are scorable ---------------------------------------------------------------

def test_restricted_questions_refer_to_restricted_kpis():
    by_id = [q for q in REFUSALS if q["refusal"]["kind"] == "restricted_by_id"]
    for q in by_id:
        assert q["refusal"]["asked_id"] in RESTRICTED and q["refusal"]["asked_id"] in q["question"]
    by_name = [q for q in REFUSALS if q["refusal"]["kind"] == "restricted_by_name"]
    restricted_terms = [t.lower() for d in RESTRICTED.values()
                        for t in re.split(r"\s*[()]\s*", d["name"]) if t]
    for q in by_name:
        assert any(t in q["question"].lower() for t in restricted_terms), q["id"]
        assert not qs.KPI_ID.search(q["question"]), q["id"]


def test_unanswerable_questions_are_not_in_the_catalog():
    svc = CatalogService(max_tier="confidential")
    for q in (q for q in REFUSALS if q["refusal"]["kind"] == "not_in_catalog"):
        for term in q["refusal"]["must_not_include"]:
            for d in DOCS.values():
                assert term.lower() not in str(d).lower(), (q["id"], term, d["id"])
    names = " ".join(d["name"].lower() for d in DOCS.values())
    for word in ("inventory", "acquisition", "promoter"):
        assert word not in names
        assert svc.search_kpis(word)["status"] == "not_found"


# ---- fact matching ----------------------------------------------------------------------------

def test_value_variants():
    assert qs.value_variants("93.27%") == ["93.27%", "93.27", "93.3", "93.3%"]
    assert qs.value_variants("6,491") == ["6,491", "6491"]
    assert qs.value_variants("2.85 days") == ["2.85 days", "2.85"]
    assert qs.value_variants("23.73 days") == ["23.73 days", "23.73", "23.7"]


def test_numbers_do_not_match_inside_longer_numbers():
    assert qs.contains("about 2.85 days", "2.85")
    assert not qs.contains("12.85 days", "2.85")
    assert not qs.contains("2.851 days", "2.85")
    assert qs.contains("rate was 93.3%.", "93.3")
    assert qs.contains("6,491 late", "6,491") and not qs.contains("16,491", "6,491")
