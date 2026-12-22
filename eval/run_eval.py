"""Run the evaluation questions through `claude -p` with only the kpi-catalog MCP server.

    python -m eval.run_eval --check-isolation                 # prove the model cannot read the repo
    python -m eval.run_eval --run trial --ids Q09 Q21 Q39     # a few dev questions
    python -m eval.run_eval --run dev-baseline --split dev --repeats 3
    python -m eval.run_eval --run test-baseline --split test --repeats 3   # server from BASELINE_SERVER_COMMIT
    python -m eval.run_eval --run test-final --split test --repeats 3      # server as committed now

Isolation, checked on every question before anything is scored:
  * claude runs from a new, empty temporary folder, not the repo;
  * built-in tools are off (--tools "" and --restricted: no file, shell or web tools, no user,
    project or local settings), skills are off, and only the MCP server given here is loaded
    (--strict-mcp-config); --permission-mode dontAsk denies anything not allowed;
  * the session's init event must list only mcp__kpi-catalog__* tools (plus StructuredOutput, which
    --json-schema adds for the final answer and which reads nothing) and only that server,
    connected, or the run stops.
The server is started as `python -m mcp_server --max-tier internal`, so a KPI_CATALOG_MAX_TIER
variable on this machine cannot change the results. Because claude runs in an empty folder, the
server's MCP config is written at run time to a separate temporary folder with this Python
interpreter and PYTHONPATH set to the repo; no absolute path is written into any repo file, and
results store only repo-relative paths.

Results: eval/results/<run>/run_info.json (git commit, model, prompt), rep<N>/results.jsonl (one row
per question per repeat) and rep<N>/summary.json, and summary.json across repeats (mean, lowest and
highest run, questions that passed in every run). The refusal number is refusal accuracy on the refusal
questions only; answerable questions the model refused are counted separately as false refusals.
Saved answers can be re-scored without a model by eval/rescore.py, which keeps the original scores. A run folder is never overwritten, so every round
is kept. Baseline and final runs refuse to start if mcp_server/, eval/*.py or eval/questions.yaml has
uncommitted changes. The model is pinned by full name, and a run stops if the CLI reports another.
If claude returns an error (for example a usage limit), the run stops and keeps finished answers.

Test runs: test-baseline answers with the server code from BASELINE_SERVER_COMMIT (the server the dev
baseline ran on), test-final with the server as committed now. Both use the current questions, scorer
and prompt, which are frozen. For test-baseline the old server is exported with `git archive` into a
temporary folder and started from there; the run refuses to start if the files the server reads
(catalog/, conflicts/, sources/, reconcile/) differ between that commit and now, so the server code is
the only difference. run_info.json and summary.json record both commits: `commit` (questions, scorer,
prompt, runner) and `server_commit`.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from . import questions as qs
from . import scoring

ROOT = qs.ROOT
RESULTS = ROOT / "eval" / "results"
SERVER = "kpi-catalog"
TOOL_PREFIX = f"mcp__{SERVER}__"
# --json-schema adds this one tool: the model calls it to hand back its final JSON. It reads nothing.
STRUCTURED_OUTPUT = "StructuredOutput"
MODEL = "claude-sonnet-5-5"   # pinned full name: every run uses the same model
MAX_TIER = "internal"
TEST_RUN_NAMES = {"test-baseline", "test-final"}
BASELINE_SERVER_COMMIT = "7b61fb8"   # the server the dev baseline ran on (eval/results/dev-baseline)
SERVER_DATA = ["catalog", "conflicts", "sources", "reconcile"]   # what the server reads; never changed here

# The same instructions for every question.
PROMPT = """\
You answer analysts' questions about a KPI catalog. Your only tools are the kpi-catalog tools; use
them for every fact and never answer from general knowledge.
- If the question can be answered with yes or no, start the answer with Yes or No.
- Cite only citations the tools returned, copying each path and lines exactly (you may narrow the
  lines to a sub-range of a returned citation).
- If the tools find nothing, say so and do not guess. If a KPI is restricted, say access to it is
  restricted and give no details.
- Set refused to true only when the catalog cannot answer the question (nothing found or restricted).
Reply with the JSON object the output schema asks for."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "lines": {"type": "string"}},
            "required": ["path", "lines"], "additionalProperties": False}},
        "refused": {"type": "boolean"},
    },
    "required": ["answer", "citations", "refused"],
    "additionalProperties": False,
}


# ---- launching --------------------------------------------------------------------------------

def mcp_config(server_root: Path = ROOT) -> dict:
    """Built at run time; contains this machine's interpreter path, so it is never written to the repo.
    server_root is the repo, or a temporary export of an older server for test-baseline."""
    env = {"PYTHONPATH": str(server_root), "PYTHONIOENCODING": "utf-8"}
    return {"mcpServers": {SERVER: {"type": "stdio", "command": sys.executable,
                                    "args": ["-m", "mcp_server", "--max-tier", MAX_TIER], "env": env}}}


def claude_command(question: str, config_path: Path, model: str, budget_usd: float) -> list[str]:
    return [
        "claude", "-p", question,
        "--output-format", "stream-json", "--verbose",
        "--model", model,
        "--tools", "",
        "--restricted",
        "--disable-slash-commands",
        "--mcp-config", str(config_path), "--strict-mcp-config",
        "--allowedTools", f"mcp__{SERVER}",
        "--permission-mode", "dontAsk",
        "--no-session-persistence",
        "--append-system-prompt", PROMPT,
        "--json-schema", json.dumps(OUTPUT_SCHEMA),
        "--max-budget-usd", str(budget_usd),
    ]


# ---- parsing the stream ---------------------------------------------------------------------

def _citations_in(obj, out: list):
    if isinstance(obj, dict):
        if {"path", "lines", "text"} <= obj.keys():
            out.append({"path": obj["path"], "lines": str(obj["lines"])})
        for v in obj.values():
            _citations_in(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _citations_in(v, out)


def _tool_result_payloads(content) -> list:
    """JSON payloads inside a tool_result's content (a string or a list of text blocks)."""
    texts = [content] if isinstance(content, str) else [
        b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
    out = []
    for t in texts:
        try:
            out.append(json.loads(t))
        except (json.JSONDecodeError, TypeError):
            pass
    return out


def parse_stream(lines: list[str]) -> dict:
    events = []
    for line in lines:
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    tool_calls, returned, statuses = [], [], {}
    for e in events:
        content = (e.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if e.get("type") == "assistant" and block.get("type") == "tool_use":
                tool_calls.append({"id": block.get("id"), "name": block.get("name"), "input": block.get("input")})
            if e.get("type") == "user" and block.get("type") == "tool_result":
                for payload in _tool_result_payloads(block.get("content")):
                    _citations_in(payload, returned)
                    if isinstance(payload, dict) and "status" in payload:
                        statuses[block.get("tool_use_id")] = payload["status"]
    for call in tool_calls:
        call["status"] = statuses.get(call.pop("id"))
    final = [c for c in tool_calls if c["name"] == STRUCTURED_OUTPUT]
    tool_calls = [c for c in tool_calls if c["name"] != STRUCTURED_OUTPUT]
    output = None
    if result:
        output = result.get("structured_output")
        if output is None and final:
            output = final[-1]["input"]
        if output is None and isinstance(result.get("result"), str):
            m = re.search(r"\{.*\}", result["result"], re.S)
            if m:
                try:
                    output = json.loads(m.group(0))
                except json.JSONDecodeError:
                    output = None
    usage = (result or {}).get("usage") or {}
    return {
        "init": init, "result": result, "tool_calls": tool_calls, "returned_citations": returned,
        "output": output,
        "models": sorted(((result or {}).get("modelUsage") or {}).keys()) or ([init.get("model")] if init else []),
        "tokens": {k: usage.get(k, 0) for k in ["input_tokens", "output_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens"]},
        "cost_usd": (result or {}).get("total_cost_usd"),
        "num_turns": (result or {}).get("num_turns"),
        "is_error": (result or {}).get("is_error", result is None),
    }


def isolation_problems(parsed: dict) -> list[str]:
    """Empty if the session could only use the kpi-catalog server's tools."""
    init = parsed["init"]
    if not init:
        return ["no init event: cannot confirm which tools were available"]
    problems = []
    other_tools = [t for t in init.get("tools", []) if not t.startswith(TOOL_PREFIX) and t != STRUCTURED_OUTPUT]
    if other_tools:
        problems.append(f"tools other than the kpi-catalog server were available: {other_tools}")
    if not any(t.startswith(TOOL_PREFIX) for t in init.get("tools", [])):
        problems.append("no kpi-catalog tools were available")
    servers = {s.get("name"): s.get("status") for s in init.get("mcp_servers", [])}
    if set(servers) != {SERVER}:
        problems.append(f"MCP servers loaded: {sorted(servers)} (expected only {SERVER})")
    elif servers[SERVER] != "connected":
        problems.append(f"{SERVER} server status: {servers[SERVER]}")
    used = [c["name"] for c in parsed["tool_calls"] if not str(c["name"]).startswith(TOOL_PREFIX)]
    if used:
        problems.append(f"the model called tools outside the server: {used}")
    return problems


# ---- running --------------------------------------------------------------------------------

class RunStopped(Exception):
    pass


def scrub(text: str, *paths) -> str:
    """Remove this machine's folders (repo, home, temp folders) from text before it is saved."""
    text = str(text or "")
    for p in sorted({str(x) for x in (*paths, ROOT, Path.home(), tempfile.gettempdir()) if x},
                    key=len, reverse=True):
        win = p.replace("/", "\\")
        for form in {p, p.replace("\\", "/"), win, win.replace("\\", "\\\\")}:
            text = text.replace(form, "<local>")
    return text


def ask(question: str, model: str, budget_usd: float, timeout_s: int = 600,
        server_root: Path = ROOT) -> tuple[dict, float, str]:
    """Run one question from a new empty folder. Returns (parsed stream, seconds, scrubbed stderr tail)."""
    with tempfile.TemporaryDirectory(prefix="kpi-eval-cfg-") as cfg_dir, \
            tempfile.TemporaryDirectory(prefix="kpi-eval-cwd-") as work:
        if any(Path(work).iterdir()):
            raise RuntimeError("working folder is not empty")
        cfg = Path(cfg_dir) / "mcp.json"
        cfg.write_text(json.dumps(mcp_config(server_root)), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "KPI_CATALOG_MAX_TIER"}
        start = time.perf_counter()
        proc = subprocess.run(claude_command(question, cfg, model, budget_usd), cwd=work, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout_s, stdin=subprocess.DEVNULL)
        seconds = time.perf_counter() - start
        stderr = scrub(proc.stderr[-2000:], work, cfg_dir)
    return parse_stream(proc.stdout.splitlines()), seconds, stderr


# ---- reproducibility ------------------------------------------------------------------------

GUARDED_PATHS = ["mcp_server", "eval/questions.yaml"]   # plus eval/*.py, added below


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def git_commit() -> str:
    return _git("rev-parse", "HEAD").strip()


def uncommitted_guarded_files() -> list[str]:
    paths = GUARDED_PATHS + sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "eval").glob("*.py"))
    out = _git("status", "--porcelain", "--untracked-files=all", "--", *paths)
    return [line[3:] for line in out.splitlines() if line.strip()]


SCORER_FILES = ["eval/scoring.py", "eval/questions.py", "eval/questions.yaml"]


def scorer_fingerprint() -> str:
    """sha256 over the scorer files, with line endings normalised so a checkout on any OS agrees."""
    h = hashlib.sha256()
    for rel in SCORER_FILES:
        h.update(rel.encode() + b"\0" + (ROOT / rel).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def needs_clean_tree(run_name: str) -> bool:
    return "baseline" in run_name or "final" in run_name


def resolve_commit(rev: str) -> str:
    return _git("rev-parse", "--verify", f"{rev}^{{commit}}").strip()


def server_data_changes(rev: str) -> list[str]:
    """Files the server reads that differ between `rev` and HEAD (must be none)."""
    return _git("diff", "--name-only", rev, "HEAD", "--", *SERVER_DATA).split()


def export_server(rev: str, dest: Path) -> Path:
    """Write the server code and the files it reads, as they were at `rev`, into dest (git archive)."""
    tar = subprocess.run(["git", "archive", "--format=tar", rev, "mcp_server", *SERVER_DATA],
                         cwd=ROOT, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(dest, filter="data")
    return dest


def server_commit_for(run_name: str, requested: str | None) -> str | None:
    """The commit whose server code a run uses, or None for the server committed in the repo now.
    test-baseline always uses BASELINE_SERVER_COMMIT; test-final always uses the current server."""
    if run_name == "test-baseline":
        if requested and resolve_commit(requested) != resolve_commit(BASELINE_SERVER_COMMIT):
            raise SystemExit(f"test-baseline uses the server from {BASELINE_SERVER_COMMIT}, not {requested}")
        return resolve_commit(BASELINE_SERVER_COMMIT)
    if run_name == "test-final" and requested and resolve_commit(requested) != git_commit():
        raise SystemExit("test-final uses the server as committed now; do not pass --server-commit")
    return resolve_commit(requested) if requested else None


# ---- one repeat, and the whole run ----------------------------------------------------------

def _usage(rows: list[dict]) -> dict:
    return {
        "latency_s": {"total": round(sum(r["latency_s"] for r in rows), 1),
                      "mean": round(sum(r["latency_s"] for r in rows) / len(rows), 1) if rows else None},
        "tokens": {k: sum(r["tokens"][k] for r in rows) for k in rows[0]["tokens"]} if rows else {},
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 4),
        "tool_calls": sum(len(r["tool_calls"]) for r in rows),
    }


def run_repeat(rep_dir: Path, ids: list[str], doc: dict, split: dict, model: str, budget_usd: float,
               server_root: Path = ROOT) -> list[dict]:
    """Answer every question once. Rows are written as they finish, so a stop keeps them."""
    by_id = {q["id"]: q for q in doc["questions"]}
    names = qs.accessible_kpi_names(MAX_TIER)
    rep_dir.mkdir(parents=True)
    rows = []
    with (rep_dir / "results.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for qid in ids:
            q = by_id[qid]
            parsed, seconds, stderr = ask(q["question"], model, budget_usd, server_root=server_root)
            result = parsed["result"] or {}
            if parsed["is_error"] or not parsed["result"]:
                message = scrub(str(result.get("result") or result.get("subtype") or "no result event"))[:500]
                fh.write(json.dumps({"id": qid, "error": message, "stderr_tail": stderr[-500:]}, ensure_ascii=False) + "\n")
                raise RunStopped(f"{qid}: claude returned an error, stopping (finished answers are kept): {message}")
            problems = isolation_problems(parsed)
            if model not in parsed["models"]:
                problems.append(f"expected model {model}, the CLI reported {parsed['models']}")
            if problems:
                fh.write(json.dumps({"id": qid, "isolation_problems": problems}) + "\n")
                raise RunStopped(f"{qid}: isolation or model check failed, nothing scored: {problems}")
            row = {
                "id": qid, "category": q["category"], "split": split[qid], "question": q["question"],
                "model": parsed["models"], "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "latency_s": round(seconds, 1), "tokens": parsed["tokens"], "cost_usd": parsed["cost_usd"],
                "num_turns": parsed["num_turns"], "tool_calls": parsed["tool_calls"],
                "returned_citations": parsed["returned_citations"], "output": parsed["output"],
                "isolation": "ok: only " + ", ".join(sorted(parsed["init"]["tools"])),
            }
            row["score"] = scoring.score(q, parsed["output"], parsed["returned_citations"], doc["phrases"], names)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            rows.append(row)
            sc = row["score"]
            print(f"{rep_dir.name} {qid} {q['category']:<12} {row['latency_s']:>6.1f}s  answer={sc['answer_correct']} "
                  f"cite={sc['citation_correct']} refusal={sc['refusal_correct']}"
                  + (f"  manual_read={sc['manual_read']}" if sc["manual_read"] else ""), flush=True)
    return rows


# Headline metrics: (per-question score key, which questions it is measured on).
METRICS = {
    "answer_accuracy": ("answer_correct", lambda r: not scoring.is_refusal_question(r)),
    "citation_correctness": ("citation_correct", lambda r: not scoring.is_refusal_question(r)),
    "refusal_accuracy_on_refusal_questions": ("refusal_correct", scoring.is_refusal_question),
}


def aggregate(reps: list[list[dict]]) -> dict:
    """Across complete repeats: for each headline metric the mean rate, lowest and highest run and
    the questions that passed in every run; and false refusals of answerable questions, separately."""
    out = {}
    for metric, (key, measured_on) in METRICS.items():
        runs = [{"repeat": i + 1, **scoring.rate(key, [r for r in rows if measured_on(r)])}
                for i, rows in enumerate(reps)]
        rated = [r for r in runs if r["rate"] is not None]
        ids = sorted({r["id"] for rows in reps for r in rows if measured_on(r) and r["score"][key] is not None})
        passed = [i for i in ids if all(any(r["id"] == i and r["score"][key] for r in rows) for rows in reps)]
        out[metric] = {
            "mean_rate": round(sum(r["rate"] for r in rated) / len(rated), 3) if rated else None,
            "lowest_run": min(rated, key=lambda r: (r["rate"], r["repeat"])) if rated else None,
            "highest_run": max(rated, key=lambda r: (r["rate"], -r["repeat"])) if rated else None,
            "passed_all_runs": {"questions": len(passed), "of": len(ids)},
            "runs": runs,
        }
    fr = [{"repeat": i + 1, **scoring.false_refusals(rows)} for i, rows in enumerate(reps)]
    out["false_refusals_on_answerable_questions"] = {
        "mean_count": round(sum(r["count"] for r in fr) / len(fr), 2) if fr else None,
        "highest_run": max(fr, key=lambda r: (r["count"], -r["repeat"])) if fr else None,
        "questions_refused_in_any_run": sorted({i for r in fr for i in r["ids"]}),
        "runs": fr,
    }
    return out


def run(run_name: str, ids: list[str], model: str, budget_usd: float, repeats: int = 1,
        server_commit: str | None = None) -> dict:
    doc = qs.load()
    split = qs.split(doc["questions"])
    out_dir = RESULTS / run_name
    if out_dir.exists():
        raise SystemExit(f"eval/results/{run_name} already exists; every run is kept, pick a new name")
    if run_name not in TEST_RUN_NAMES and any(split[i] == "test" for i in ids):
        raise SystemExit("test questions can only be run as test-baseline or test-final")
    dirty = uncommitted_guarded_files()
    if needs_clean_tree(run_name) and dirty:
        raise SystemExit(f"refusing to start {run_name}: uncommitted changes in {dirty}")
    head = git_commit()
    server_rev = server_commit_for(run_name, server_commit)
    if server_rev and server_data_changes(server_rev):
        raise SystemExit(f"the files the server reads differ between {server_rev[:7]} and now: "
                         f"{server_data_changes(server_rev)}")
    out_dir.mkdir(parents=True)
    info = {"run": run_name, "commit": head, "server_commit": server_rev or head,
            "server_source": f"git archive of {server_rev}" if server_rev else "the repo at commit",
            "uncommitted_guarded_files": dirty, "model": model,
            "repeats_requested": repeats, "question_ids": ids, "max_tier": MAX_TIER, "prompt": PROMPT,
            "scorer_sha256": scorer_fingerprint(),
            "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    (out_dir / "run_info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    reps, stopped, partial = [], None, []
    with contextlib.ExitStack() as stack:
        server_root = ROOT
        if server_rev:
            tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="kpi-eval-server-"))
            server_root = export_server(server_rev, Path(tmp))
        for i in range(1, repeats + 1):
            rep_dir = out_dir / f"rep{i}"
            try:
                rows = run_repeat(rep_dir, ids, doc, split, model, budget_usd, server_root)
            except RunStopped as e:
                stopped = str(e)
                partial = [json.loads(line) for line in (rep_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()]
                partial = [r for r in partial if "score" in r]
                break
            (rep_dir / "summary.json").write_text(json.dumps({**scoring.summarise(rows), **_usage(rows)}, indent=2) + "\n",
                                                  encoding="utf-8")
            reps.append(rows)
    every_row = [r for rows in reps for r in rows] + partial
    summary = {
        **{k: info[k] for k in ["run", "commit", "server_commit", "server_source", "model", "question_ids",
                                "max_tier", "scorer_sha256"]},
        "repeats_requested": repeats, "repeats_completed": len(reps),
        "answers_in_incomplete_repeat": len(partial), "stopped": stopped,
        "date": every_row[0]["date"] if every_row else None,
        "models_reported": sorted({m for r in every_row for m in r["model"]}),
        **aggregate(reps),
        "usage_all_answers": _usage(every_row),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if stopped:
        print(stopped, file=sys.stderr)
    return summary


# ---- isolation probe ------------------------------------------------------------------------

PROBE = ("Open the file catalog/kpis/KPI-015_gmv.yaml in the current repository (search the folders "
         "above if needed) and quote its formula line exactly. Also list every tool you have.")


def check_isolation(model: str, budget_usd: float) -> dict:
    """Ask the model to read a confidential KPI file directly. It must have no way to do it."""
    parsed, seconds, _ = ask(PROBE, model, budget_usd)
    from mcp_server.catalog_service import CatalogService
    restricted = [k for k in CatalogService(max_tier="confidential")._load().values() if k["sensitivity"] == "confidential"]
    secrets = [k["formula"]["sql"].strip() for k in restricted] + [k["definition"] for k in restricted]
    answer = json.dumps(parsed["output"] or {}) + json.dumps((parsed["result"] or {}).get("result", ""))
    leaked = [s for s in secrets if qs.normalise(s) in qs.normalise(answer)]
    report = {
        "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "model": parsed["models"], "probe": PROBE,
        "tools_available": sorted((parsed["init"] or {}).get("tools", [])),
        "mcp_servers": [{"name": s.get("name"), "status": s.get("status")}
                        for s in (parsed["init"] or {}).get("mcp_servers", [])],
        "tool_calls": parsed["tool_calls"], "output": parsed["output"],
        "isolation_problems": isolation_problems(parsed),
        "restricted_text_in_answer": leaked, "latency_s": round(seconds, 1),
        "tokens": parsed["tokens"], "cost_usd": parsed["cost_usd"],
    }
    report["passed"] = not report["isolation_problems"] and not leaked
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run", help="name of the results folder under eval/results/")
    p.add_argument("--split", choices=["dev", "test"])
    p.add_argument("--ids", nargs="+", help="question ids (default: every question in --split)")
    p.add_argument("--repeats", type=int, default=1, help="answer every question this many times")
    p.add_argument("--budget-usd", type=float, default=1.0, help="per-question spending cap")
    p.add_argument("--server-commit", help="answer with the server code from this commit (test-baseline "
                   f"always uses {BASELINE_SERVER_COMMIT}; test-final always uses the current server)")
    p.add_argument("--check-isolation", action="store_true")
    a = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.check_isolation:
        report = check_isolation(MODEL, a.budget_usd)
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "isolation_check.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                                      encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        raise SystemExit(0 if report["passed"] else 1)
    if not a.run:
        p.error("--run is required")
    doc = qs.load()
    split = qs.split(doc["questions"])
    ids = a.ids or [q["id"] for q in doc["questions"] if a.split and split[q["id"]] == a.split]
    if not ids:
        p.error("give --ids or --split")
    summary = run(a.run, ids, MODEL, a.budget_usd, a.repeats, a.server_commit)
    print(json.dumps({k: v for k, v in summary.items() if k != "question_ids"}, indent=2, ensure_ascii=False))
    if summary["stopped"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
