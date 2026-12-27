"""Version 2 of the scorer may only be wider about wording. Citations stay as strict as they were."""
import json
import re

import pytest

from eval import manual_review as mr
from eval import questions as qs
from eval import scoring as v1
from eval import scoring_v2 as v2
from eval.rescore import RESULT_KEYS
from eval.readme_block import RUNS

DOC = qs.load()
Q = {q["id"]: q for q in DOC["questions"]}
NAMES = qs.accessible_kpi_names()
WORDING = v2.load_wording()
FACTS = [(e, text) for e in WORDING["facts"] for text in e["right"]], [(e, text) for e in WORDING["facts"] for text in e["wrong"]]
REFUSALS = [(k, e, t) for k, e in WORDING["refusals"].items() for t in e["right"]], \
           [(k, e, t) for k, e in WORDING["refusals"].items() for t in e["wrong"]]


def name(x):
    return re.sub(r"\W+", "-", x)[:50] if isinstance(x, str) else x.get("question", "")


def answer_to(q, text, citations=None):
    """The text as an answer to q, citing the lines the question expects."""
    values = [f["label"] for f in q["facts"] if "source" in f]
    text = text.replace("{a}", values[0]).replace("{b}", values[1]) if len(values) > 1 else text
    cites = [{"path": c["path"], "lines": c["lines"]} for c in q["expected_citations"]] if citations is None else citations
    return {"answer": text, "citations": cites, "refused": False}


def returned(q):
    return [{"path": c["path"], "lines": c["lines"]} for c in q["expected_citations"]]


def both(q, output, ret):
    args = (q, output, ret, DOC["phrases"], NAMES)
    return v1.score(*args), v2.score(*args, WORDING)


@pytest.mark.parametrize("entry, text", FACTS[0], ids=name)
def test_a_right_answer_in_other_words_passes_only_version_2(entry, text):
    q = Q[entry["question"]]
    one, two = both(q, answer_to(q, text), returned(q))
    assert one["answer_correct"] is False and any(repr(entry["fact"]) in r for r in one["reasons"])
    assert two["answer_correct"] is True, two["reasons"]
    assert entry["fact"] in two["other_wording"]


@pytest.mark.parametrize("entry, text", FACTS[1], ids=name)
def test_a_wrong_answer_fails_both_versions(entry, text):
    q = Q[entry["question"]]
    one, two = both(q, answer_to(q, text), returned(q))
    assert one["answer_correct"] is False
    assert two["answer_correct"] is False, two["other_wording"]


@pytest.mark.parametrize("kind, entry, text", REFUSALS[0], ids=name)
def test_a_right_refusal_in_other_words_passes_only_version_2(kind, entry, text):
    q = next(q for q in Q.values() if q.get("refusal", {}).get("kind") == kind)
    one, two = both(q, {"answer": text, "citations": [], "refused": True}, [])
    assert one["refusal_correct"] is False and two["refusal_correct"] is True, two["reasons"]


@pytest.mark.parametrize("kind, entry, text", REFUSALS[1], ids=name)
def test_a_wrong_refusal_fails_both_versions(kind, entry, text):
    q = next(q for q in Q.values() if q.get("refusal", {}).get("kind") == kind)
    one, two = both(q, {"answer": text, "citations": [], "refused": True}, [])
    assert one["refusal_correct"] is False and two["refusal_correct"] is False, two["other_wording"]


@pytest.mark.parametrize("entry, text", FACTS[0], ids=name)
def test_the_right_words_never_make_up_for_a_wrong_citation(entry, text):
    q = Q[entry["question"]]
    c = q["expected_citations"][0]
    made_up = [{"path": c["path"], "lines": "9000-9001"}]
    for citations in ([], made_up, [{"path": "catalog/kpis/none.yaml", "lines": "1"}]):
        one, two = both(q, answer_to(q, text, citations), returned(q))
        assert one["citation_correct"] is two["citation_correct"] is False
        if any(f["kind"] == "path" for f in q["facts"]):         # the file has to be cited, not just named
            assert two["answer_correct"] is False


def test_repeating_the_question_is_not_an_answer():
    for e in WORDING["facts"]:
        assert not v2.says(Q[e["question"]]["question"], e), e["question"]


def test_on_saved_answers_only_wording_changes_and_only_for_the_better():
    changes = []
    for run in RUNS.values():
        for i, rows in enumerate(v2.score_run(run), 1):
            for r in rows:
                new, old = r["score"], r["score_v1"]
                assert new["citation_correct"] == old["citation_correct"], (run, i, r["id"])
                for k in RESULT_KEYS:
                    if new[k] != old[k]:
                        assert (old[k], new[k]) == (False, True) and new["other_wording"], (run, i, r["id"], k)
                        changes.append((run, i, r["id"], k))
    passed_by_hand = {(r["run"], r["repeat"], r["question"], mr.CHECKS[r["check"]]) for r in mr.load()
                      if r["manual_result"] == "pass" and r["check"] != "citation"}
    assert set(changes) == passed_by_hand


def test_the_facts_widened_are_the_ones_with_a_single_everyday_word():
    """The rule in the file's header, checked against the questions."""
    single = {(q["id"], f["label"]) for q in Q.values() for f in q["facts"]
              if f["kind"] == "text" and "source" not in f and len(f["variants"]) == 1}
    literal = {("Q08", "Customer Service"), ("Q11", "120"), ("Q27", "unavailable"),   # an owner, a number,
               ("Q34", "vw_dq_summary")}                                              # an order status, a view
    assert {(e["question"], e["fact"]) for e in WORDING["facts"]} == single - literal
    assert literal <= single


def test_saved_version_2_results_are_up_to_date():
    for path, text in v2.outputs().items():
        assert path.read_text(encoding="utf-8") == text, f"{path.name} is stale: run python -m eval.scoring_v2"
    summary = json.loads((v2.OUT / "summary.json").read_text(encoding="utf-8"))
    assert summary["files_sha256"] == v2.fingerprint()
