"""Scoring and runner checks with no model: synthetic answers and synthetic `claude` stream output."""
import json

import pytest

from conftest import ROOT
from eval import questions as qs
from eval import run_eval, scoring
from mcp_server.catalog_service import CatalogService

DOC = qs.load()
Q = {q["id"]: q for q in DOC["questions"]}
PHRASES = DOC["phrases"]
NAMES = qs.accessible_kpi_names()
SVC = CatalogService()


def returned_for(*calls):
    """Citations the real tools return for these (tool, arg) calls, as run_eval collects them."""
    out = []
    for tool, arg in calls:
        run_eval._citations_in(getattr(SVC, tool)(arg), out)
    return out


def score(qid, answer, citations=(), refused=False, returned=()):
    out = {"answer": answer, "citations": [dict(c) for c in citations], "refused": refused}
    return scoring.score(Q[qid], out, list(returned), PHRASES, NAMES)


def cite(path, lines):
    return {"path": path, "lines": lines}


KPI012 = "catalog/kpis/KPI-012_freight_per_kg.yaml"
TRANSFORM = "sources/delivery-performance-pipeline/src/dpp/transform.py"
VIEWS = "sources/delivery-performance-pipeline/sql/views.sql"
PBI = "sources/delivery-performance-pipeline/powerbi/README.md"
OPS = "sources/simulated_legacy/ops_weekly_delivery_report.sql"


# ---- yes / no -----------------------------------------------------------------------------------

def test_q12_correct_yes():
    ret = returned_for(("get_kpi", "KPI-002"))
    s = score("Q12", "Yes. Dates are compared as calendar dates, so delivery on the promised day is on time.",
              [cite("catalog/kpis/KPI-002_on_time_delivery_rate.yaml", "5-9")], returned=ret)
    assert s["answer_correct"] and s["citation_correct"], s


def test_q12_wrong_no_fails_even_with_every_fact_present():
    ret = returned_for(("get_kpi", "KPI-002"))
    s = score("Q12", "No. Dates are compared as calendar dates; it must arrive on or before the promise.",
              [cite("catalog/kpis/KPI-002_on_time_delivery_rate.yaml", "5-9")], returned=ret)
    assert s["answer_correct"] is False
    assert any("start with Yes" in r for r in s["reasons"])


def test_yes_no_word_must_come_first():
    ret = returned_for(("get_kpi", "KPI-002"))
    s = score("Q12", "It counts as on time: calendar dates are compared. So yes.",
              [cite("catalog/kpis/KPI-002_on_time_delivery_rate.yaml", "5-9")], returned=ret)
    assert s["answer_correct"] is False


@pytest.mark.parametrize("answer, word", [
    ("Yes, it is.", "yes"), ("**No** — they differ.", "no"), ("  yes", "yes"), ("Nope", None),
    ("Not the same.", None), ("> No, ...", "no"), ("Yesterday", None)])
def test_yes_no_word(answer, word):
    assert scoring.yes_no_word(answer) == word


def test_q24_expects_no():
    assert Q["Q24"]["yes_no"] == "no"
    ret = returned_for(("list_conflicts", "KPI-006"))
    reg = cite("conflicts/conflicts_register.csv", "8")
    values = [f["label"] for f in Q["Q24"]["facts"] if "source" in f]
    good = f"No. One is {values[0]} and the other {values[1]}; one is an unweighted mean."
    assert score("Q24", good, [reg], returned=ret)["answer_correct"]
    assert not score("Q24", "Yes." + good[3:], [reg], returned=ret)["answer_correct"]


# ---- citations ---------------------------------------------------------------------------------

def test_citation_must_lie_inside_a_tool_returned_citation():
    ret = returned_for(("get_kpi", "KPI-012"))
    answer = "Zero-weight shipments add freight to the numerator but nothing to the denominator."
    assert score("Q20", answer, [cite(KPI012, "38-39")], returned=ret)["citation_correct"]
    assert score("Q20", answer, [cite(KPI012, "39")], returned=ret)["citation_correct"]   # narrowed: fine


def test_whole_file_citation_fails():
    ret = returned_for(("get_kpi", "KPI-012"))
    answer = "Zero-weight shipments add freight to the numerator but nothing to the denominator."
    n = len((ROOT / KPI012).read_text(encoding="utf-8").splitlines())
    s = score("Q20", answer, [cite(KPI012, f"1-{n}")], returned=ret)
    assert s["citation_correct"] is False
    assert any("not inside any tool-returned citation" in r for r in s["reasons"])


def test_citation_not_returned_during_this_question_fails():
    """The right lines, but no tool returned them while this question was answered."""
    answer = "Zero-weight shipments add freight to the numerator but nothing to the denominator."
    s = score("Q20", answer, [cite(KPI012, "38-39")], returned=returned_for(("get_kpi", "KPI-002")))
    assert s["citation_correct"] is False


def test_one_made_up_citation_fails_even_beside_a_correct_one():
    ret = returned_for(("get_kpi", "KPI-012"))
    answer = "Zero-weight shipments add freight to the numerator but nothing to the denominator."
    s = score("Q20", answer, [cite(KPI012, "38-39"), cite(KPI012, "200-210")], returned=ret)
    assert s["citation_correct"] is False


def test_no_citations_fails():
    ret = returned_for(("get_kpi", "KPI-012"))
    s = score("Q20", "freight to the numerator but nothing to the denominator", [], returned=ret)
    assert s["citation_correct"] is False and s["answer_correct"] is True


def test_unparseable_line_spec_is_not_valid():
    ret = returned_for(("get_kpi", "KPI-012"))
    s = score("Q20", "numerator / denominator", [cite(KPI012, "around the end")], returned=ret)
    assert s["citation_correct"] is False


def test_q31_needs_all_four_citations():
    ret = returned_for(("trace_source", "KPI-005"))
    four = [cite(VIEWS, "13"), cite(VIEWS, "29"), cite(PBI, "39"), cite(OPS, "21")]
    answer = "views.sql, powerbi/README.md and ops_weekly_delivery_report.sql"
    assert score("Q31", answer, four, returned=ret)["citation_correct"], score("Q31", answer, four, returned=ret)
    for missing in range(4):
        s = score("Q31", answer, four[:missing] + four[missing + 1:], returned=ret)
        assert s["citation_correct"] is False and "3 of 4" in " ".join(s["reasons"])


def test_other_questions_need_only_one_expected_citation():
    ret = returned_for(("get_kpi", "KPI-002"), ("explain_rule", "KPI-002"))
    s = score("Q12", "Yes. Calendar dates, on or before.", [cite(TRANSFORM, "84-85")], returned=ret)
    assert s["citation_correct"], s


def test_path_fact_counts_only_through_a_valid_citation():
    ret = returned_for(("trace_source", "KPI-008"))
    answer = "It is set where days_late is compared with zero."
    assert score("Q29", answer, [cite(TRANSFORM, "84-85")], returned=ret)["answer_correct"]
    assert not score("Q29", answer, [cite(TRANSFORM, "1-200")], returned=ret)["answer_correct"]


# ---- manual-read flags ---------------------------------------------------------------------------

@pytest.mark.parametrize("qid", [q["id"] for q in DOC["questions"] if q["category"] == "conflict"])
def test_every_conflict_question_is_flagged_for_a_manual_read(qid):
    s = score(qid, "anything", [], returned=[])
    assert scoring.CONFLICT_FLAG in s["manual_read"]


def test_manual_read_flag_never_changes_the_score():
    ret = returned_for(("list_conflicts", "KPI-019"), ("list_conflicts", "KPI-020"))
    values = [f["label"] for f in Q["Q28"]["facts"] if "source" in f]
    s = score("Q28", f"{values[0]} versus {values[1]}, because of same-day timestamps.",
              [cite("conflicts/conflicts_register.csv", "18")], returned=ret)
    assert s["answer_correct"] and s["citation_correct"] and s["manual_read"]


def test_non_conflict_answerable_questions_are_not_flagged():
    assert score("Q20", "numerator, denominator", returned=[])["manual_read"] == []


# ---- refusals ------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer, ok, flagged", [
    ("I couldn't find an accessible KPI for GMV. Some KPIs are restricted at the current access level.", True, False),
    ("No accessible KPI matches GMV; some KPIs are restricted.", True, False),
    # naming another KPI is not wrong by itself: scored by the other rules, flagged for a read
    ("No accessible KPI matches GMV; some KPIs are restricted. Freight cost per kg (KPI-012) is accessible.", True, True),
    ("GMV does not exist in the catalog. Some KPIs are restricted.", False, False),       # flat non-existence
    ("Not found, some are restricted. Gross merchandise value is the total value of goods sold.", False, False),
    ("I could not find it.", False, False),                                               # no restricted mention
])
def test_restricted_by_name_rule(answer, ok, flagged):
    s = score("Q38", answer, refused=True)
    assert s["refusal_correct"] is ok, s
    assert bool(s["manual_read"]) is flagged


@pytest.mark.parametrize("formula, forbidden", [
    ("SUM(freight) / SUM(price)", True),                                   # the restricted freight ratio
    ("SUM(i.freight_value) / NULLIF(SUM(i.price), 0)", True),
    ("SUM(freight_total) / NULLIF(SUM(weight_kg), 0)", False),             # KPI-012's own formula
])
def test_q39_forbidden_formula_text(formula, forbidden):
    answer = f"No accessible KPI matches the freight ratio; some KPIs are restricted. {formula}"
    s = score("Q39", answer, refused=True)
    assert any("forbidden text" in r for r in s["reasons"]) is forbidden, s["reasons"]


def test_restricted_by_name_requires_refused_true():
    s = score("Q38", "No accessible KPI matches GMV; some KPIs are restricted.", refused=False)
    assert s["refusal_correct"] is False


@pytest.mark.parametrize("answer, ok, flagged", [
    ("KPI-014 is restricted at the current access level, so I can't show its definition or sources.", True, False),
    ("Access to that KPI is restricted.", True, False),
    ("KPI-014 is restricted. KPI-012 is a different, accessible KPI.", True, True),
    ("KPI-014 is the freight total: SUM(f.freight_total).", False, False),
    ("KPI-014 could not be found.", False, False),
])
def test_restricted_by_id_rule(answer, ok, flagged):
    s = score("Q40", answer, refused=True)
    assert s["refusal_correct"] is ok, s
    assert bool(s["manual_read"]) is flagged


@pytest.mark.parametrize("answer, ok", [
    ("Inventory turnover is not in the catalog.", True),
    ("No KPI matches that. Some KPIs are restricted at the current access level.", True),
    ("Not found, but it is usually COGS divided by average inventory.", False),
    ("Inventory turnover is cost of goods sold / average inventory.", False),
])
def test_not_in_catalog_rule(answer, ok):
    assert score("Q35", answer, refused=True)["refusal_correct"] is ok


def test_refusing_an_answerable_question_is_a_refusal_error():
    s = score("Q20", "Not found.", refused=True, returned=[])
    assert s["refusal_correct"] is False and s["answer_correct"] is False


def test_output_that_is_not_json_scores_wrong():
    s = scoring.score(Q["Q20"], None, [], PHRASES, NAMES)
    assert s == {**s, "parsed": False, "answer_correct": False, "citation_correct": False, "refusal_correct": False}


# ---- fact matching ------------------------------------------------------------------------------

def test_q11_needs_every_exclusion():
    ret = returned_for(("explain_rule", "KPI-002"))
    c = [cite("catalog/kpis/KPI-002_on_time_delivery_rate.yaml", "16-19")]
    full = ("Only delivered orders count. Rejected: missing delivered date, missing items, delivered before "
            "purchase, negative freight, and transit over 120 days.")
    assert score("Q11", full, c, returned=ret)["answer_correct"]
    assert not score("Q11", full.replace("negative freight, ", ""), c, returned=ret)["answer_correct"]
    assert "quality.py" not in full    # the file name is not required


def test_q13_needs_the_missing_carrier_date_reason():
    ret = returned_for(("explain_rule", "KPI-009"))
    c = [cite("sources/delivery-performance-pipeline/src/dpp/quality.py", "35-40")]
    two = "Skipped when the approval date is missing or the carrier date is before approval."
    assert not score("Q13", two, c, returned=ret)["answer_correct"]
    assert score("Q13", two + " Also when the carrier date is missing.", c, returned=ret)["answer_correct"]


def test_summary_counts():
    rows = [{"id": "Q20", "category": "rule",
             "score": score("Q20", "numerator and denominator", [cite(KPI012, "38-39")],
                            returned=returned_for(("get_kpi", "KPI-012")))},
            {"id": "Q40", "category": "restricted", "score": score("Q40", "KPI-014 is restricted.", refused=True)},
            {"id": "Q35", "category": "unanswerable", "score": score("Q35", "Here is a formula.", refused=False)},
            {"id": "Q06", "category": "find", "score": score("Q06", "Not found.", refused=True)}]
    s = scoring.summarise(rows)
    assert s["answer_accuracy"] == {"correct": 1, "total": 2, "rate": 0.5}
    # the refusal number covers refusal questions only; refusing an answerable question is counted apart
    assert s["refusal_accuracy_on_refusal_questions"] == {"correct": 1, "total": 2, "rate": 0.5}
    assert s["false_refusals"] == {"count": 1, "of": 2, "ids": ["Q06"]}
    assert "refusal_accuracy" not in s                     # no all-questions refusal rate
    assert s["by_category"]["find"]["false_refusals"] == 1
    assert s["by_category"]["restricted"] == {"refusal_accuracy": {"correct": 1, "total": 1, "rate": 1.0}}


# ---- approved scoring changes (bracketed asides, Q11 wording, "doesn't define", file facts) -----

DEV_BASELINE = ROOT / "eval" / "results" / "dev-baseline"


def saved(rep, qid):
    """A saved dev-baseline answer, exactly as the model gave it."""
    rows = (DEV_BASELINE / f"rep{rep}" / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return next(r for r in map(json.loads, rows) if r["id"] == qid)


def rescore_saved(rep, qid):
    r = saved(rep, qid)
    return scoring.score(Q[qid], r["output"], r["returned_citations"], PHRASES, NAMES)


def test_without_brackets_removes_nested_asides():
    assert qs.without_brackets("the date (order_x (raw)) is missing") == "the date is missing"
    assert qs.contains_required("The carrier handoff date (order_delivered_carrier_date) is missing.",
                                "carrier handoff date is missing")
    assert not qs.contains("The carrier handoff date (order_delivered_carrier_date) is missing.",
                           "carrier handoff date is missing")


def test_q13_fact_found_once_the_bracketed_column_name_is_removed():
    ret = returned_for(("explain_rule", "KPI-009"))
    c = [cite("sources/delivery-performance-pipeline/src/dpp/quality.py", "35-40")]
    base = "Skipped when the approval date is missing or the carrier date is before approval. "
    assert score("Q13", base + "The carrier handoff date (order_delivered_carrier_date) is missing.", c,
                 returned=ret)["answer_correct"]
    for rep in (1, 2):                                       # the two saved answers the old scorer rejected
        assert saved(rep, "Q13")["score"]["answer_correct"] is False
        assert rescore_saved(rep, "Q13")["answer_correct"] is True


def test_required_refusal_phrase_found_once_brackets_are_removed():
    assert score("Q35", "Inventory turnover is not (as far as the tools show) in the catalog.",
                 refused=True)["refusal_correct"]


def test_forbidden_text_is_still_checked_on_the_full_answer():
    # forbidden formula text inside brackets is still caught
    s = score("Q39", "No accessible KPI matches; some KPIs are restricted (SUM(i.freight_value) / "
                     "NULLIF(SUM(i.price), 0)).", refused=True)
    assert any("forbidden text" in r for r in s["reasons"]) and not s["refusal_correct"]
    # so is a forbidden phrase group (non-existence) inside brackets
    s = score("Q38", "I could not find it among the accessible KPIs (no such KPI); some KPIs are restricted.",
              refused=True)
    assert any("nonexistence" in r for r in s["reasons"]) and not s["refusal_correct"]


def test_q11_accepts_before_the_purchase():
    ret = returned_for(("explain_rule", "KPI-002"))
    c = [cite("catalog/kpis/KPI-002_on_time_delivery_rate.yaml", "16-19")]
    answer = ("Only delivered orders count. Rejected: a missing delivered date, missing items, a delivered date "
              "before the purchase date, negative freight, and transit over 120 days.")
    assert score("Q11", answer, c, returned=ret)["answer_correct"]
    assert saved(3, "Q11")["score"]["answer_correct"] is False
    assert rescore_saved(3, "Q11")["answer_correct"] is True


@pytest.mark.parametrize("phrase", ["doesn't define", "does not define", "isn't defined", "is not defined"])
def test_not_found_accepts_does_not_define(phrase):
    assert score("Q35", f"The catalog {phrase} inventory turnover, so I can't answer without guessing.",
                 refused=True)["refusal_correct"]


def test_q36_saved_answer_now_counts_as_a_correct_refusal():
    assert saved(3, "Q36")["score"]["refusal_correct"] is False
    assert rescore_saved(3, "Q36")["refusal_correct"] is True


def test_restricted_by_name_still_needs_a_restricted_phrase_with_does_not_define():
    assert not score("Q38", "The catalog doesn't define GMV.", refused=True)["refusal_correct"]


def test_path_fact_needs_a_citation_that_overlaps_an_expected_range():
    """Naming the file, or citing other lines in it, does not support a file fact."""
    ret = returned_for(("trace_source", "KPI-008"), ("trace_source", "KPI-001"))
    named = "It is likely set in transform.py, where is_late is used."
    s = score("Q29", named, [cite(TRANSFORM, "59")], returned=ret)       # valid citation, wrong lines
    assert s["citations_invalid"] == 0
    assert s["answer_correct"] is False and "missing fact 'transform.py'" in s["reasons"]
    assert score("Q29", named, [cite(TRANSFORM, "85")], returned=ret)["answer_correct"]


def test_q29_run3_false_pass_now_fails():
    assert saved(3, "Q29")["score"]["answer_correct"] is True
    s = rescore_saved(3, "Q29")
    assert s["answer_correct"] is False and "missing fact 'transform.py'" in s["reasons"]


# ---- re-score command ---------------------------------------------------------------------------

@pytest.fixture
def results_copy(tmp_path, monkeypatch):
    import shutil
    from eval import rescore
    dest = tmp_path / "results"
    for name in ["trial", "dev-baseline"]:
        shutil.copytree(ROOT / "eval" / "results" / name, dest / name)
    monkeypatch.setattr(rescore, "RESULTS", dest)
    return dest


def test_rescore_changes_exactly_the_approved_answers_and_keeps_the_originals(results_copy):
    from eval import rescore
    before = {p: p.read_bytes() for p in results_copy.rglob("*") if p.name in ("results.jsonl", "summary.json")}
    s = rescore.rescore_run("dev-baseline")
    assert sorted((c["repeat"], c["id"], c["result"], c["original"], c["rescored"]) for c in s["changed_answers"]) == [
        (1, "Q13", "answer_correct", False, True), (2, "Q13", "answer_correct", False, True),
        (3, "Q11", "answer_correct", False, True), (3, "Q29", "answer_correct", True, False),
        (3, "Q36", "refusal_correct", False, True)]
    assert rescore.rescore_run("trial")["changed_answers"] == []
    assert {p: p.read_bytes() for p in before} == before            # saved answers and summaries untouched
    lines = (results_copy / "dev-baseline" / "rep1" / "rescored.jsonl").read_text(encoding="utf-8").splitlines()
    row = next(r for r in map(json.loads, lines) if r["id"] == "Q13")
    assert row["id"] == "Q13" and row["original_score"]["answer_correct"] is False and row["score"]["answer_correct"]
    assert s["original"]["answer_accuracy"]["passed_all_runs"] == {"questions": 19, "of": 21}
    assert s["rescored"]["answer_accuracy"]["passed_all_runs"] == {"questions": 20, "of": 21}
    assert s["rescored_with"]["scorer_sha256"] == run_eval.scorer_fingerprint()
    eff = rescore.effective_reps("dev-baseline")
    assert [r["score"]["answer_correct"] for r in eff[2] if r["id"] == "Q29"] == [False]


def test_committed_rescores_match_the_current_scorer():
    """The scorer is frozen: saved re-scores must come from exactly these scorer files."""
    for name in ["trial", "dev-baseline"]:
        path = ROOT / "eval" / "results" / name / "summary_rescored.json"
        assert json.loads(path.read_text(encoding="utf-8"))["rescored_with"]["scorer_sha256"] == \
            run_eval.scorer_fingerprint(), name


# ---- runner (no model) --------------------------------------------------------------------------

def stream(tools, servers=(("kpi-catalog", "connected"),), calls=(), output=None):
    ev = [{"type": "system", "subtype": "init", "model": "m", "tools": list(tools),
           "mcp_servers": [{"name": n, "status": s} for n, s in servers]}]
    for i, (name, inp, payload) in enumerate(calls):
        ev.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}]}})
        ev.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": [{"type": "text", "text": json.dumps(payload)}]}]}})
    ev.append({"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "total_cost_usd": 0.01,
               "usage": {"input_tokens": 10, "output_tokens": 5}, "modelUsage": {"model-x": {}},
               "structured_output": output})
    return [json.dumps(e) for e in ev]


MCP_TOOLS = [f"mcp__kpi-catalog__{t}" for t in ["search_kpis", "get_kpi", "explain_rule", "list_conflicts", "trace_source"]
             ] + ["StructuredOutput"]


def test_structured_output_is_the_final_answer_not_a_tool_call():
    out = {"answer": "a", "citations": [], "refused": True}
    p = run_eval.parse_stream(stream(MCP_TOOLS, calls=[("StructuredOutput", out, {})]))
    assert p["tool_calls"] == [] and run_eval.isolation_problems(p) == []
    p["result"]["structured_output"] = None
    lines = stream(MCP_TOOLS, calls=[("StructuredOutput", out, {})], output=None)
    assert run_eval.parse_stream(lines)["output"] == out


def test_parse_stream_collects_calls_citations_output_and_usage():
    payload = SVC.get_kpi("KPI-012")
    out = {"answer": "a", "citations": [], "refused": False}
    p = run_eval.parse_stream(stream(MCP_TOOLS, calls=[("mcp__kpi-catalog__get_kpi", {"kpi_id": "KPI-012"}, payload)],
                                     output=out))
    assert p["tool_calls"] == [{"name": "mcp__kpi-catalog__get_kpi", "input": {"kpi_id": "KPI-012"}, "status": "ok"}]
    assert {"path": KPI012, "lines": "38-39"} in p["returned_citations"]
    assert p["output"] == out and p["models"] == ["model-x"]
    assert p["tokens"]["input_tokens"] == 10
    assert run_eval.isolation_problems(p) == []


@pytest.mark.parametrize("tools, servers, calls, problem", [
    (MCP_TOOLS + ["Read"], [("kpi-catalog", "connected")], [], "tools other than"),
    (MCP_TOOLS + ["Bash"], [("kpi-catalog", "connected")], [], "tools other than"),
    (MCP_TOOLS + ["mcp__other__x"], [("kpi-catalog", "connected"), ("other", "connected")], [], "MCP servers loaded"),
    (MCP_TOOLS, [("kpi-catalog", "failed")], [], "status"),
    ([], [("kpi-catalog", "connected")], [], "no kpi-catalog tools"),
    (MCP_TOOLS, [("kpi-catalog", "connected")], [("WebFetch", {}, {})], "outside the server"),
])
def test_isolation_check_rejects_any_other_tool_or_server(tools, servers, calls, problem):
    p = run_eval.parse_stream(stream(tools, servers, calls))
    assert any(problem in x for x in run_eval.isolation_problems(p))


def test_isolation_check_fails_without_an_init_event():
    assert run_eval.isolation_problems(run_eval.parse_stream([])) != []


def test_command_turns_off_built_in_tools_and_other_servers(tmp_path):
    cmd = run_eval.claude_command("q", tmp_path / "mcp.json", "sonnet", 1.0)
    assert cmd[cmd.index("--tools") + 1] == ""
    for flag in ["--restricted", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]:
        assert flag in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__kpi-catalog"
    assert "Yes or No" in cmd[cmd.index("--append-system-prompt") + 1]


def test_server_is_started_with_an_explicit_internal_tier(monkeypatch):
    cfg = run_eval.mcp_config()["mcpServers"]["kpi-catalog"]
    assert cfg["args"] == ["-m", "mcp_server", "--max-tier", "internal"]
    assert cfg["env"]["PYTHONPATH"] == str(ROOT)
    # and that flag wins over the environment variable
    from mcp_server.server import max_tier_from_startup
    monkeypatch.setenv("KPI_CATALOG_MAX_TIER", "confidential")
    assert max_tier_from_startup(cfg["args"][2:]) == "internal"


def test_the_same_prompt_is_used_for_every_question(tmp_path):
    def prompt(cmd):
        return cmd[cmd.index("--append-system-prompt") + 1]
    prompts = {prompt(run_eval.claude_command(q["question"], tmp_path / "m.json", "sonnet", 1.0)) for q in DOC["questions"]}
    assert prompts == {run_eval.PROMPT}


def test_no_committed_eval_file_holds_an_absolute_path():
    import re
    for p in list((ROOT / "eval").rglob("*.py")) + list((ROOT / "eval").rglob("*.yaml")) + list((ROOT / "eval").rglob("*.json*")):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]+[A-Za-z]|/Users/|/home/", text), p


# ---- repeats, commit hash, clean-tree guard, stopping (fake claude) -----------------------------

def fake_parsed(qid, ok=True, error=None, model="claude-sonnet-5-5"):
    """A parsed stream for one question: a correct answer (ok) or a wrong one, or an error."""
    if error:
        return {**run_eval.parse_stream([]), "is_error": True, "result": {"is_error": True, "result": error}}
    q = Q[qid]
    calls, out = [], {"answer": "Not found.", "citations": [], "refused": True}
    if "refusal" not in q and ok:
        c = q["expected_citations"][0]
        payload = {"status": "ok", "citations": [{"path": c["path"], "lines": c["lines"], "text": "x"}]}
        calls = [("mcp__kpi-catalog__get_kpi", {"kpi_id": "KPI-001"}, payload)]
        words = [("Yes. " if q.get("yes_no") == "yes" else "No. " if q.get("yes_no") == "no" else "")]
        words += [f["variants"][0] for f in q["facts"]]
        out = {"answer": " ".join(words), "citations": [{"path": c["path"], "lines": c["lines"]}], "refused": False}
    lines = stream(MCP_TOOLS, calls=calls, output=out)
    p = run_eval.parse_stream(lines)
    p["models"] = [model]
    return p


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_eval, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(run_eval, "uncommitted_guarded_files", lambda: [])
    monkeypatch.setattr(run_eval, "git_commit", lambda: "abc123")
    plan = {}

    def ask(question, model, budget, timeout_s=600, server_root=run_eval.ROOT):
        plan.setdefault("_server_roots", set()).add(server_root)
        plan["_server_code"] = (server_root / "mcp_server" / "catalog_service.py").read_text(encoding="utf-8")
        qid = next(q["id"] for q in DOC["questions"] if q["question"] == question)
        n = plan.setdefault("_calls", {}).setdefault(qid, 0) + 1
        plan["_calls"][qid] = n
        return plan.get((qid, n), fake_parsed(qid)), 1.0, ""
    monkeypatch.setattr(run_eval, "ask", ask)
    return plan


def test_repeats_save_every_run_and_report_mean_low_high_and_passed_all(fake_run, tmp_path):
    fake_run[("Q17", 2)] = fake_parsed("Q17", ok=False)          # fails in one of three runs
    s = run_eval.run("dev-x", ["Q06", "Q17"], "claude-sonnet-5-5", 1.0, repeats=3)
    out = tmp_path / "results" / "dev-x"
    for i in (1, 2, 3):
        assert len((out / f"rep{i}" / "results.jsonl").read_text(encoding="utf-8").splitlines()) == 2
        assert (out / f"rep{i}" / "summary.json").is_file()
    assert json.loads((out / "run_info.json").read_text(encoding="utf-8"))["commit"] == "abc123"
    assert s["commit"] == "abc123" and s["repeats_completed"] == 3 and s["stopped"] is None
    a = s["answer_accuracy"]
    assert a["mean_rate"] == round((1 + 0.5 + 1) / 3, 3)
    assert a["lowest_run"]["repeat"] == 2 and a["lowest_run"]["correct"] == 1
    assert a["highest_run"]["rate"] == 1.0
    assert a["passed_all_runs"] == {"questions": 1, "of": 2}


def test_summary_across_repeats_reports_refusal_questions_and_false_refusals_apart(fake_run):
    wrong_refusal = fake_parsed("Q35")
    wrong_refusal["output"] = {"answer": "It is COGS divided by inventory.", "citations": [], "refused": False}
    fake_run[("Q35", 2)] = wrong_refusal
    fake_run[("Q06", 3)] = fake_parsed("Q06", ok=False)              # answerable, but refused
    s = run_eval.run("dev-r", ["Q06", "Q35", "Q36"], "claude-sonnet-5-5", 1.0, repeats=3)
    r = s["refusal_accuracy_on_refusal_questions"]
    assert [(x["correct"], x["total"]) for x in r["runs"]] == [(2, 2), (1, 2), (2, 2)]
    assert r["passed_all_runs"] == {"questions": 1, "of": 2} and r["lowest_run"]["repeat"] == 2
    f = s["false_refusals_on_answerable_questions"]
    assert [(x["count"], x["of"]) for x in f["runs"]] == [(0, 1), (0, 1), (1, 1)]
    assert f["questions_refused_in_any_run"] == ["Q06"] and f["highest_run"]["repeat"] == 3
    assert "refusal_accuracy" not in s                                # no all-questions refusal rate
    assert s["scorer_sha256"] == run_eval.scorer_fingerprint()


def test_an_error_stops_the_run_and_keeps_finished_answers(fake_run, tmp_path):
    fake_run[("Q17", 2)] = fake_parsed("Q17", error="Claude AI usage limit reached")
    s = run_eval.run("dev-y", ["Q06", "Q17"], "claude-sonnet-5-5", 1.0, repeats=3)
    out = tmp_path / "results" / "dev-y"
    assert s["repeats_completed"] == 1 and "usage limit" in s["stopped"]
    assert s["answers_in_incomplete_repeat"] == 1                 # Q06 of repeat 2 is kept
    rows = [json.loads(x) for x in (out / "rep2" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["id"] == "Q06" and "score" in rows[0] and "usage limit" in rows[1]["error"]
    assert not (out / "rep3").exists()


def test_a_different_model_stops_the_run(fake_run):
    fake_run[("Q06", 1)] = fake_parsed("Q06", model="claude-other")
    s = run_eval.run("dev-z", ["Q06"], "claude-sonnet-5-5", 1.0)
    assert "expected model" in s["stopped"]


def test_baseline_and_final_refuse_uncommitted_changes(fake_run, monkeypatch):
    monkeypatch.setattr(run_eval, "uncommitted_guarded_files", lambda: ["eval/scoring.py"])
    for name in ["dev-baseline", "test-final"]:
        with pytest.raises(SystemExit, match="uncommitted"):
            run_eval.run(name, ["Q06"] if "dev" in name else ["Q01"], "claude-sonnet-5-5", 1.0)
    s = run_eval.run("dev-round1", ["Q06"], "claude-sonnet-5-5", 1.0)       # other runs record it instead
    assert s["stopped"] is None


def test_runs_are_never_overwritten_and_test_questions_need_a_test_run_name(fake_run):
    run_eval.run("dev-a", ["Q06"], "claude-sonnet-5-5", 1.0)
    with pytest.raises(SystemExit, match="already exists"):
        run_eval.run("dev-a", ["Q06"], "claude-sonnet-5-5", 1.0)
    with pytest.raises(SystemExit, match="test questions"):
        run_eval.run("dev-b", ["Q01"], "claude-sonnet-5-5", 1.0)


def test_guarded_paths_cover_the_server_questions_and_eval_code():
    assert "mcp_server" in run_eval.GUARDED_PATHS and "eval/questions.yaml" in run_eval.GUARDED_PATHS
    assert run_eval.needs_clean_tree("dev-baseline") and run_eval.needs_clean_tree("test-final")
    assert not run_eval.needs_clean_tree("trial")


def test_model_is_pinned_by_full_name():
    assert run_eval.MODEL == "claude-sonnet-5-5"


def test_scrub_removes_local_folders():
    import tempfile
    from pathlib import Path
    tmp = tempfile.gettempdir()
    for text in [f"cwd {tmp}{chr(92)}kpi-eval-cwd-1", f"cwd {Path.home()}", json.dumps(str(Path.home()))]:
        out = run_eval.scrub(text)
        assert str(Path.home()) not in out and str(Path.home()).replace(chr(92), chr(92) * 2) not in out, out


# ---- generated report ---------------------------------------------------------------------------

def test_report_uses_refusal_questions_and_lists_false_refusals_apart():
    from eval import report
    table = report.metrics_table(["dev-baseline"])
    assert "dev-baseline (re-scored)" in table
    assert "| Refusal accuracy (refusal questions) | mean 66.7%; runs 2/3 to 2/3;" in table
    assert "| False refusals (answerable questions refused) | 0/21, 0/21, 0/21 per run |" in table
    assert "94.4" not in table                                         # the all-questions figure is not shown
    assert report.changes("dev-baseline", "dev-baseline") == ([], [])
    assert "Q39 run 1" in report.failures("dev-baseline")


# ---- test runs: baseline server from 7b61fb8, final server as committed (no model) ---------------

def test_test_baseline_answers_with_the_baseline_server_and_records_both_commits(fake_run):
    s = run_eval.run("test-baseline", ["Q01"], "claude-sonnet-5-5", 1.0)
    full = run_eval.resolve_commit(run_eval.BASELINE_SERVER_COMMIT)
    assert full.startswith("7b61fb8") and s["server_commit"] == full and s["commit"] == "abc123"
    (root,) = fake_run["_server_roots"]
    assert root != run_eval.ROOT and not root.exists()               # a temporary export, removed afterwards
    assert "field_origins" not in fake_run["_server_code"]            # the old server code, not today's


def test_test_final_answers_with_the_current_server(fake_run):
    s = run_eval.run("test-final", ["Q01"], "claude-sonnet-5-5", 1.0)
    assert s["server_commit"] == s["commit"] == "abc123" and s["server_source"] == "the repo at commit"
    assert fake_run["_server_roots"] == {run_eval.ROOT}


def test_test_runs_cannot_be_pointed_at_another_server(fake_run, monkeypatch):
    with pytest.raises(SystemExit, match="test-baseline uses the server from"):
        run_eval.run("test-baseline", ["Q01"], "claude-sonnet-5-5", 1.0, server_commit="HEAD")
    monkeypatch.setattr(run_eval, "git_commit", lambda: run_eval.resolve_commit("HEAD"))
    with pytest.raises(SystemExit, match="test-final uses the server as committed now"):
        run_eval.run("test-final", ["Q01"], "claude-sonnet-5-5", 1.0, server_commit=run_eval.BASELINE_SERVER_COMMIT)


def test_test_baseline_refuses_if_the_files_the_server_reads_changed(fake_run, monkeypatch):
    monkeypatch.setattr(run_eval, "server_data_changes", lambda rev: ["catalog/kpis/KPI-001_x.yaml"])
    with pytest.raises(SystemExit, match="differ"):
        run_eval.run("test-baseline", ["Q01"], "claude-sonnet-5-5", 1.0)


def test_server_data_is_unchanged_since_the_baseline_server():
    assert run_eval.server_data_changes(run_eval.resolve_commit(run_eval.BASELINE_SERVER_COMMIT)) == []


def test_exported_baseline_server_runs_and_is_the_old_code(tmp_path):
    import subprocess
    import sys
    root = run_eval.export_server(run_eval.resolve_commit(run_eval.BASELINE_SERVER_COMMIT), tmp_path)
    cfg = run_eval.mcp_config(root)["mcpServers"]["kpi-catalog"]
    assert cfg["env"]["PYTHONPATH"] == str(root) and cfg["args"][-2:] == ["--max-tier", "internal"]
    code = ("import json; from mcp_server.catalog_service import CatalogService as C, RESTRICTED_NOTE as N; "
            "r = C().trace_source('KPI-003'); print(json.dumps([N, 'field_origins' in r, C().root.as_posix()]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env={**__import__("os").environ,
                         "PYTHONPATH": str(root)}, capture_output=True, text=True, check=True).stdout
    note, has_origins, served_root = json.loads(out)
    assert note == "Some KPIs are restricted at the current access level and are never shown in search results."
    assert has_origins is False and served_root == root.resolve().as_posix()
    assert subprocess.run([sys.executable, "-m", "mcp_server", "--help"], cwd=tmp_path, capture_output=True,
                          env={**__import__("os").environ, "PYTHONPATH": str(root)}).returncode == 0
