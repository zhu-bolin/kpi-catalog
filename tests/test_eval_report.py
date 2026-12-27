"""Manual review, the README's generated evaluation section, the skill, and the no-model guard."""
import re

import pytest
import yaml
from mcp import Client

from conftest import ROOT, kpi_docs
from eval import manual_review as mr
from eval import readme_block as rb
from eval.rescore import effective_reps
from eval.run_eval import _git, ask, scorer_fingerprint
from mcp_server.server import build_server

TEST_RUNS = ["test-baseline", "test-final"]
TOOLS = ["search_kpis", "get_kpi", "explain_rule", "list_conflicts", "trace_source"]


def restricted_kpis() -> dict[str, str]:
    return {d["id"]: d["name"] for _, d in kpi_docs() if d["sensitivity"] == "confidential"}


# ---- manual review -------------------------------------------------------------------------

def test_manual_review_lists_exactly_every_automatic_test_failure():
    review = mr.load()
    assert list(review[0]) == mr.FIELDS
    listed = [(r["run"], r["repeat"], r["question"], r["check"]) for r in review]
    assert len(listed) == len(set(listed)), "a failed answer is listed twice"
    failed = {f for run in TEST_RUNS for f in mr.automatic_failures(run)}
    assert set(listed) == failed
    for r in review:
        assert r["automatic_result"] == "fail"
        assert r["manual_result"] in mr.RESULT
        assert r["status"] in mr.STATUSES
        assert r["check"] in mr.CHECKS
        assert len(r["reason"]) > 40, f"{r['run']} {r['repeat']} {r['question']}: give a real reason"


def test_manual_review_changes_only_a_copy_and_only_the_listed_results():
    before = [[dict(r["score"]) for r in rows] for rows in effective_reps("test-baseline")]
    manual = mr.manual_reps("test-baseline")
    after = [[r["score"] for r in rows] for rows in effective_reps("test-baseline")]
    assert after == before, "manual review must never change the saved scores"
    review = {(r["repeat"], r["question"], mr.CHECKS[r["check"]]): mr.RESULT[r["manual_result"]]
              for r in mr.load() if r["run"] == "test-baseline"}
    for i, (rows, mrows) in enumerate(zip(effective_reps("test-baseline"), manual), 1):
        for r, m in zip(rows, mrows):
            for key in mr.CHECKS.values():
                expected = review.get((i, r["id"], key), r["score"][key])
                assert m["score"][key] == expected


def test_manual_review_status_is_proposed_until_every_row_is_confirmed():
    rows = [{"run": "test-final", "status": "confirmed"}, {"run": "test-final", "status": "proposed"}]
    assert mr.status(["test-final"], rows) == "proposed"
    assert mr.status(["test-final"], [{**r, "status": "confirmed"} for r in rows]) == "confirmed"
    assert mr.status(["test-final"], []) == "proposed"


def test_manual_counts_differ_from_automatic_only_by_reviewed_passes():
    for run, key in [("Baseline", "test"), ("Final", "test")]:
        name = rb.RUNS[(run, key)]
        auto, manual = rb.counts(effective_reps(name)), rb.counts(mr.manual_reps(name))
        flips = [r for r in mr.load() if r["run"] == name and r["manual_result"] == "pass"]
        for metric, (score_key, _) in rb.METRICS.items():
            n = sum(mr.CHECKS[r["check"]] == score_key for r in flips)
            assert manual[metric][0] == auto[metric][0] + n
            assert manual[metric][1] == auto[metric][1]


# ---- what the README section rests on ------------------------------------------------------

def test_test_runs_used_the_current_frozen_scorer():
    current = scorer_fingerprint()
    for name in TEST_RUNS + ["dev-round1"]:
        assert rb.run_info(name)["scorer_sha256"] == current


def test_final_server_code_is_the_same_in_the_dev_and_test_final_runs():
    dev, test = rb.run_info("dev-round1")["commit"], rb.run_info("test-final")["server_commit"]
    assert _git("diff", "--name-only", dev, test, "--", "mcp_server") == ""


def test_readme_has_the_mcp_section_near_the_top_with_the_access_rule():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert headings.index("Ask the catalog (MCP server)") <= 1
    flat = " ".join(text.split())
    assert "The access rule covers what the server returns, not the repo files." in flat
    assert "Anyone who can open the files can read the confidential KPIs." in flat
    assert "In a real deployment, users would reach the catalog only through the server." in flat
    for tool in TOOLS:
        assert f"`{tool}(" in text


def test_readme_eval_section_states_no_numbers_outside_generated_blocks():
    """Result numbers in the MCP section may appear only inside the generated blocks."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("## Ask the catalog (MCP server)", 1)[1].split("\n## ", 1)[0]
    for start, end in [("<!-- mcp-example:start -->", "<!-- mcp-example:end -->"),
                       ("<!-- eval:start -->", "<!-- eval:end -->"),
                       ("<!-- eval-v2:start -->", "<!-- eval-v2:end -->")]:
        head, rest = section.split(start, 1)
        section = head + rest.split(end, 1)[1]
    section = re.sub(r"```.*?```", "", section, flags=re.S)       # install commands
    assert not re.findall(r"\d+(?:\.\d+)?%|\b\d+/\d+\b", section)


# ---- skill ---------------------------------------------------------------------------------

@pytest.fixture
def anyio_backend():
    return "asyncio"


def skill() -> tuple[dict, str]:
    text = (ROOT / ".claude" / "skills" / "kpi-catalog" / "SKILL.md").read_text(encoding="utf-8")
    _, front, body = text.split("---", 2)
    return yaml.safe_load(front), body


@pytest.mark.anyio
async def test_skill_names_exactly_the_servers_tools():
    async with Client(build_server(), raise_exceptions=True) as c:
        served = {t.name for t in (await c.list_tools()).tools}
    _, body = skill()
    assert served == set(TOOLS)
    for tool in served:
        assert f"`{tool}`" in body


def test_skill_frontmatter_and_rules():
    front, body = skill()
    assert front["name"] == "kpi-catalog"
    assert "kpi-catalog" in front["description"] and len(front["description"]) > 80
    flat = " ".join(body.split())
    assert "Never offer a similar KPI in place of the one asked for." in flat
    assert "Cite only `path` and `lines` that a tool returned." in flat
    assert "Do not say it does not exist" in flat


def test_skill_and_readme_section_name_no_restricted_kpi():
    _, body = skill()
    section = (ROOT / "README.md").read_text(encoding="utf-8").split("## Ask the catalog (MCP server)", 1)[1]
    section = section.split("\n## ", 1)[0]
    section = re.sub(r"<!-- eval:start -->.*?<!-- eval:end -->", "", section, flags=re.S)
    for kpi_id, name in restricted_kpis().items():
        for text in (body, section):
            assert kpi_id not in text and name.lower() not in text.lower()


# ---- no model in tests ---------------------------------------------------------------------

def test_tests_cannot_call_a_model():
    with pytest.raises(RuntimeError, match="must not call a model"):
        ask("What is the on-time delivery rate?", "any-model", 0.01, timeout_s=5)
