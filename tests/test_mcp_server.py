"""MCP server tests, through the SDK's in-memory Client. No Olist data or model needed."""
import json
import re

import pytest
from mcp import Client

from conftest import ROOT, kpi_docs
from mcp_server.server import build_server, max_tier_from_startup

pytestmark = pytest.mark.anyio

ID_TOOLS = ["get_kpi", "explain_rule", "list_conflicts", "trace_source"]
ALL_TOOLS = ["search_kpis", *ID_TOOLS]
DOCS = {d["id"]: d for _, d in kpi_docs()}
RESTRICTED = sorted(k for k, d in DOCS.items() if d["sensitivity"] == "confidential")
ALLOWED = sorted(k for k, d in DOCS.items() if d["sensitivity"] != "confidential")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with Client(build_server(), raise_exceptions=True) as c:
        yield c


async def call(client, tool, args) -> dict:
    result = await client.call_tool(tool, args)
    assert not result.is_error, result.content
    return result.structured_content


def citations_in(obj):
    """Every {path, lines, text} dict anywhere in a result."""
    if isinstance(obj, dict):
        if {"path", "lines", "text"} <= obj.keys():
            yield obj
        for v in obj.values():
            yield from citations_in(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from citations_in(v)


def assert_citations_match_files(result):
    for c in citations_in(result):
        path = (ROOT / c["path"]).resolve()
        assert path.is_relative_to(ROOT) and path.is_file(), c["path"]
        start, _, end = c["lines"].partition("-")
        lines = path.read_text(encoding="utf-8").splitlines()[int(start) - 1:int(end or start)]
        assert c["text"] == "\n".join(lines), f"{c['path']}:{c['lines']} does not match the file"


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


# ---- tool surface --------------------------------------------------------------------------

async def test_exactly_five_read_only_tools_with_no_tier_or_path_argument(client):
    tools = {t.name: t for t in (await client.list_tools()).tools}
    assert sorted(tools) == sorted(ALL_TOOLS)
    for t in tools.values():
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False
        assert set(t.input_schema["properties"]) in ({"query"}, {"kpi_id"}), t.name


# ---- each tool -----------------------------------------------------------------------------

async def test_search_ranks_matches_and_returns_one_line_definitions(client):
    r = await call(client, "search_kpis", {"query": "review score"})
    assert r["status"] == "ok"
    ids = [x["kpi_id"] for x in r["results"]]
    assert ids[0] in {"KPI-019", "KPI-020"} and {"KPI-019", "KPI-020"} <= set(ids)
    assert [x["score"] for x in r["results"]] == sorted((x["score"] for x in r["results"]), reverse=True)
    assert all("\n" not in x["definition"] for x in r["results"])
    assert_citations_match_files(r)


async def test_search_by_id(client):
    r = await call(client, "search_kpis", {"query": "KPI-010"})
    assert r["results"][0]["kpi_id"] == "KPI-010"


async def test_search_with_no_match_says_not_found(client):
    r = await call(client, "search_kpis", {"query": "quantum blockchain synergy"})
    assert r["status"] == "not_found" and r["results"] == [] and r["citations"] == []


async def test_get_kpi_returns_the_catalog_entry_with_citations(client):
    r = await call(client, "get_kpi", {"kpi_id": "KPI-002"})
    d = DOCS["KPI-002"]
    assert r["status"] == "ok" and r["name"] == d["name"] and r["definition"] == d["definition"]
    for f in ["grain", "dimensions", "filters", "unit", "owner", "verification_method"]:
        assert r[f] == d[f], f
    assert r["formula"]["words"] == d["formula"]["words"]
    assert r["notes"] == " ".join(d["notes"].split())
    cited = "\n".join(c["text"] for c in r["citations"])
    assert "definition:" in cited and "verification_method:" in cited and "notes:" in cited
    assert_citations_match_files(r)


async def test_get_kpi_returns_notes_with_their_citation(client):
    r = await call(client, "get_kpi", {"kpi_id": "KPI-012"})
    assert "nothing to the denominator" in r["notes"]
    notes_cites = [c for c in r["citations"] if c["text"].startswith("notes:")]
    assert len(notes_cites) == 1 and "nothing to the denominator" in notes_cites[0]["text"]
    for kpi_id in ALLOWED:
        r = await call(client, "get_kpi", {"kpi_id": kpi_id})
        assert r["notes"] == " ".join(DOCS[kpi_id]["notes"].split()), kpi_id


async def test_get_kpi_accepts_lowercase_id(client):
    assert (await call(client, "get_kpi", {"kpi_id": "kpi-002"}))["kpi_id"] == "KPI-002"


async def test_explain_rule_cites_each_filter_and_row_level_rule(client):
    r = await call(client, "explain_rule", {"kpi_id": "KPI-009"})
    assert [f["rule"] for f in r["filters"]] == DOCS["KPI-009"]["filters"]
    quality = [c for f in r["filters"] for c in f["citations"] if c["path"].endswith("quality.py")]
    assert any(c["lines"] == "35-40" for c in quality)
    assert any("handling_days" in c["text"] for rule in r["row_level_rules"] for c in rule["citations"])
    assert_citations_match_files(r)


async def test_explain_rule_marks_uncited_filters(client):
    r = await call(client, "explain_rule", {"kpi_id": "KPI-017"})
    assert r["filters"][0]["citations"] == [] and "no source line" in r["filters"][0]["note"]


async def test_list_conflicts_values_come_from_the_register(client):
    import csv
    with open(ROOT / "conflicts" / "conflicts_register.csv", encoding="utf-8") as fh:
        row = next(x for x in csv.DictReader(fh) if x["conflict_id"] == "C-07")
    r = await call(client, "list_conflicts", {"kpi_id": "KPI-006"})
    c = next(x for x in r["conflicts"] if x["conflict_id"] == "C-07")
    assert c["report_a"]["value"] == row["report_a_value"] and c["report_b"]["value"] == row["report_b_value"]
    assert c["difference"] == row["abs_difference"] and c["difference_type"] == row["difference_type"]
    assert c["register_citation"][0]["text"].startswith("C-07,")
    assert_citations_match_files(r)


async def test_list_conflicts_with_none_registered(client):
    r = await call(client, "list_conflicts", {"kpi_id": "KPI-001"})
    assert r["status"] == "ok" and r["conflicts"] == [] and "No conflicts registered" in r["message"]
    assert_citations_match_files(r)


async def test_trace_source_reads_every_source_line(client):
    r = await call(client, "trace_source", {"kpi_id": "KPI-002"})
    assert len(r["sources"]) == len(DOCS["KPI-002"]["sources"])
    for src in r["sources"]:
        assert squash(src["expression"]) in squash("\n".join(c["text"] for c in src["citations"]))
    assert_citations_match_files(r)


# ---- unknown ids ---------------------------------------------------------------------------

@pytest.mark.parametrize("tool", ID_TOOLS)
@pytest.mark.parametrize("bad", ["KPI-099", "KPI-000", "freight", "", "../../catalog/kpis/KPI-015_gmv.yaml"])
async def test_unknown_id_is_not_found(client, tool, bad):
    r = await call(client, tool, {"kpi_id": bad})
    assert r["status"] == "not_found" and r["citations"] == []
    assert set(r) == {"status", "kpi_id", "message", "citations"}


# ---- access control ------------------------------------------------------------------------

def test_four_kpis_are_confidential():
    assert RESTRICTED == ["KPI-013", "KPI-014", "KPI-015", "KPI-016"]


@pytest.mark.parametrize("tool", ID_TOOLS)
@pytest.mark.parametrize("kpi_id", RESTRICTED)
async def test_restricted_kpi_reveals_nothing(client, tool, kpi_id):
    r = await call(client, tool, {"kpi_id": kpi_id})
    assert r["status"] == "restricted" and r["citations"] == []
    assert set(r) == {"status", "kpi_id", "message", "citations"}
    assert DOCS[kpi_id]["name"].lower() not in json.dumps(r).lower()


def sensitive_strings() -> list[str]:
    """Names, ids, conflict ids, definitions and calculating source lines of the restricted KPIs."""
    import csv
    out = []
    for k in RESTRICTED:
        d = DOCS[k]
        out += [k, d["definition"], d["formula"]["words"]]
        m = re.match(r"(.*?)\s*\((.*)\)\s*$", d["name"])
        out += [m.group(1), m.group(2)] if m else [d["name"]]
        for s in d["sources"]:
            if s["role"] == "calculates":
                start, _, end = s["lines"].partition("-")
                lines = (ROOT / s["path"]).read_text(encoding="utf-8").splitlines()
                out += [ln.strip() for ln in lines[int(start) - 1:int(end or start)] if ln.strip()]
    with open(ROOT / "conflicts" / "conflicts_register.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["kpi_id"] in RESTRICTED:
                out += [r["conflict_id"], r["report_a_value"], r["report_b_value"]]
    with open(ROOT / "reconcile" / "results" / "variants.csv", encoding="utf-8") as fh:
        out += [r["value"] for r in csv.DictReader(fh) if r["kpi_id"] in RESTRICTED]
    return out


@pytest.mark.parametrize("kpi_id", RESTRICTED)
async def test_search_never_returns_or_names_a_restricted_kpi(client, kpi_id):
    d = DOCS[kpi_id]
    queries = [d["name"], kpi_id, d["definition"], d["formula"]["words"], *re.findall(r"\((\w+)\)", d["name"])]
    for q in queries:
        r = await call(client, "search_kpis", {"query": q})
        assert kpi_id not in {x["kpi_id"] for x in r["results"]}
        assert d["name"].lower() not in json.dumps(r).lower()


async def test_no_tool_leaks_restricted_details_and_every_citation_matches_its_file(client):
    """Call every tool on every allowed KPI plus broad searches; nothing restricted may appear."""
    leaks = sensitive_strings()
    outputs = []
    for kpi_id in ALLOWED:
        for tool in ID_TOOLS:
            outputs.append((tool, kpi_id, await call(client, tool, {"kpi_id": kpi_id})))
    for q in ["freight", "revenue", "order value", "price", "orders", "cost", "rate", "average"]:
        outputs.append(("search_kpis", q, await call(client, "search_kpis", {"query": q})))
    for tool, arg, r in outputs:
        assert r["status"] in {"ok", "not_found"}, (tool, arg)
        assert_citations_match_files(r)
        text = json.dumps(r, ensure_ascii=False).lower()
        for s in leaks:
            assert s.lower() not in text, f"{tool}({arg}) leaks {s!r}"


def test_notes_that_mention_a_restricted_kpi_lose_the_whole_sentence_and_its_lines(tmp_path):
    """Plant a sentence about GMV in KPI-012's notes, in a copy of the repo, spread over two lines.
    The sentence (not just the name) must go from the notes, and both lines from the citation."""
    import shutil
    from mcp_server.catalog_service import CatalogService
    for d in ["catalog", "conflicts", "sources"]:
        shutil.copytree(ROOT / d, tmp_path / d)
    path = tmp_path / "catalog" / "kpis" / "KPI-012_freight_per_kg.yaml"
    text = path.read_text(encoding="utf-8")
    start = text.index("\nnotes:") + 1
    end = text.find("\n", text.index("intended.", start))
    planted = ("notes: Shipments with no product weight still add freight to the numerator but nothing to the denominator.\n"
               "  Unlike GMV (KPI-015), which sums price plus\n"
               "  freight per order, this one has a kg denominator. Both implementations agree.")
    path.write_text(text[:start] + planted + (text[end:] if end != -1 else "\n"), encoding="utf-8")

    r = CatalogService(root=tmp_path).get_kpi("KPI-012")
    assert r["status"] == "ok"
    assert r["notes"] == ("Shipments with no product weight still add freight to the numerator but nothing to "
                          "the denominator. Both implementations agree.")
    dump = json.dumps(r).lower()
    for s in ["gmv", "kpi-015", "price plus", "per order", "gross merchandise"]:
        assert s not in dump, s
    lines = path.read_text(encoding="utf-8").splitlines()
    notes_line = next(i for i, ln in enumerate(lines, 1) if ln.startswith("notes:"))
    notes_cites = [c for c in r["citations"] if c["lines"].split("-")[0] == str(notes_line)]
    assert [c["lines"] for c in notes_cites] == [str(notes_line)]
    for c in r["citations"]:
        a, _, b = c["lines"].partition("-")
        assert c["text"] == "\n".join(lines[int(a) - 1:int(b or a)]) if c["path"] == "catalog/kpis/KPI-012_freight_per_kg.yaml" else True


NOTE = "Some KPIs are restricted at the current access level and are never shown in search results."


async def test_restricted_name_and_made_up_word_get_identical_search_responses(client):
    gmv = await call(client, "search_kpis", {"query": "GMV"})
    nonsense = await call(client, "search_kpis", {"query": "zorbleflux"})
    assert gmv == nonsense
    assert gmv["status"] == "not_found" and gmv["note"] == NOTE
    text = json.dumps(gmv).lower()
    for s in sensitive_strings():
        assert s.lower() not in text, s


async def test_search_note_is_on_every_response_and_does_not_depend_on_the_query(client):
    notes = {(await call(client, "search_kpis", {"query": q})).get("note")
             for q in ["late delivery", "GMV", "freight ratio", "KPI-015", "zorbleflux", ""]}
    assert notes == {NOTE}


async def test_search_note_is_left_out_when_nothing_is_hidden():
    async with Client(build_server("confidential"), raise_exceptions=True) as c:
        assert "note" not in await call(c, "search_kpis", {"query": "late delivery"})
        assert "note" not in await call(c, "search_kpis", {"query": "zorbleflux"})


@pytest.mark.parametrize("tool", ["get_kpi", "explain_rule", "trace_source"])
async def test_name_removal_never_alters_quoted_lines_freight_per_kg(client, tool):
    """KPI-012 is allowed; its formula uses the column freight_total, close to the restricted 'Freight total'."""
    r = await call(client, tool, {"kpi_id": "KPI-012"})
    assert r["status"] == "ok"
    assert_citations_match_files(r)
    if tool == "trace_source":
        assert any("freight_total" in c["text"] for c in r["citations"])


async def test_conflict_citation_skips_restricted_formula_lines(client):
    """C-13 cites finance report lines 15-22; lines 16-18 are the GMV, AOV and freight-ratio formulas."""
    r = await call(client, "list_conflicts", {"kpi_id": "KPI-017"})
    c13 = next(c for c in r["conflicts"] if c["conflict_id"] == "C-13")
    finance = [c for c in c13["report_b"]["citations"] if "finance" in c["path"]]
    assert [c["lines"] for c in finance] == ["15", "19-22"]


async def test_startup_setting_can_raise_the_tier():
    async with Client(build_server("confidential"), raise_exceptions=True) as c:
        r = await call(c, "get_kpi", {"kpi_id": "KPI-015"})
        assert r["status"] == "ok" and r["name"] == DOCS["KPI-015"]["name"]
        assert "KPI-015" in {x["kpi_id"] for x in (await call(c, "search_kpis", {"query": "GMV"}))["results"]}
        assert_citations_match_files(await call(c, "trace_source", {"kpi_id": "KPI-015"}))


def test_tier_comes_only_from_startup(monkeypatch):
    monkeypatch.delenv("KPI_CATALOG_MAX_TIER", raising=False)
    assert max_tier_from_startup([]) == "internal"
    monkeypatch.setenv("KPI_CATALOG_MAX_TIER", "public")
    assert max_tier_from_startup([]) == "public"
    assert max_tier_from_startup(["--max-tier", "confidential"]) == "confidential"
    with pytest.raises(SystemExit):
        max_tier_from_startup(["--max-tier", "secret"])


async def test_public_tier_hides_internal_kpis():
    async with Client(build_server("public"), raise_exceptions=True) as c:
        assert (await call(c, "get_kpi", {"kpi_id": "KPI-002"}))["status"] == "restricted"
        assert (await call(c, "search_kpis", {"query": "on-time delivery"}))["status"] == "not_found"


# ---- the project .mcp.json starts the server over real stdio --------------------------------

def test_mcp_json_uses_only_relative_paths():
    cfg = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["kpi-catalog"]
    assert cfg["command"] == "python" and cfg["args"] == ["-m", "mcp_server"]
    assert not re.search(r"[A-Za-z]:[\\/]|^/|\\\\|Users|home/", json.dumps(cfg))


async def test_server_starts_over_stdio_from_mcp_json():
    import sys
    from mcp import StdioServerParameters
    cfg = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["kpi-catalog"]
    # "python" is whatever interpreter has the requirements installed; here, the one running the tests
    params = StdioServerParameters(command=sys.executable, args=cfg["args"], cwd=ROOT)
    async with Client(params) as c:
        assert sorted(t.name for t in (await c.list_tools()).tools) == sorted(ALL_TOOLS)
        r = await c.call_tool("get_kpi", {"kpi_id": "KPI-015"})
        assert r.structured_content["status"] == "restricted"


# ---- read-only -----------------------------------------------------------------------------

async def test_tools_do_not_modify_any_repo_file(client):
    watched = [p for d in ("catalog", "conflicts", "sources", "reconcile") for p in (ROOT / d).rglob("*")
               if p.is_file() and "__pycache__" not in p.parts]
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in watched}
    for kpi_id in ["KPI-002", "KPI-015", "KPI-017"]:
        for tool in ID_TOOLS:
            await call(client, tool, {"kpi_id": kpi_id})
    await call(client, "search_kpis", {"query": "late"})
    assert {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in watched} == before
