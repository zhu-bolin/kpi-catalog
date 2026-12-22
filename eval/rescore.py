"""Re-score saved answers with the current scorer, keeping the original scores beside the new ones.

    python -m eval.rescore trial dev-baseline

No model is called: each saved row already holds the model's output and every citation the tools
returned, which is all the scorer reads. The saved results.jsonl and summary.json are never changed.
For each repeat this writes rescored.jsonl (per answer: original_score, score, and which of the three
results changed) and summary_rescored.json; for the run it writes summary_rescored.json with the
original and re-scored summaries side by side, every changed answer, and a fingerprint of the scorer
files (eval/scoring.py, eval/questions.py, eval/questions.yaml) so anyone can check which scorer
produced it. Re-running overwrites only these derived files.

Reports use effective_reps(): the re-scored score where one exists, otherwise the original.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import questions as qs
from . import scoring
from .run_eval import MAX_TIER, RESULTS, SCORER_FILES, _git, aggregate, scorer_fingerprint

RESULT_KEYS = ["answer_correct", "citation_correct", "refusal_correct"]


def repeat_dirs(run_dir: Path) -> list[Path]:
    """rep1, rep2, ... in order; a run saved before repeats existed keeps results.jsonl at its top."""
    reps = sorted((p for p in run_dir.glob("rep*") if (p / "results.jsonl").is_file()),
                  key=lambda p: int(p.name[3:]))
    return reps or ([run_dir] if (run_dir / "results.jsonl").is_file() else [])


def read_rows(rep_dir: Path) -> list[dict]:
    rows = [json.loads(line) for line in (rep_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if "score" in r]


def complete_repeats(run_dir: Path, reps: list[list[dict]]) -> list[list[dict]]:
    """Leave out a repeat that stopped part-way, as the original summary did."""
    info = run_dir / "run_info.json"
    if not info.is_file():
        return reps
    n = len(json.loads(info.read_text(encoding="utf-8"))["question_ids"])
    return [rows for rows in reps if len(rows) == n]


def rescore_run(run_name: str) -> dict:
    run_dir = RESULTS / run_name
    rep_dirs = repeat_dirs(run_dir)
    if not rep_dirs:
        raise SystemExit(f"eval/results/{run_name} has no results.jsonl")
    doc = qs.load()
    by_id = {q["id"]: q for q in doc["questions"]}
    names = qs.accessible_kpi_names(MAX_TIER)
    original_reps, new_reps, changed = [], [], []
    for n, rep_dir in enumerate(rep_dirs, 1):
        rows = read_rows(rep_dir)
        new_rows, lines = [], []
        for r in rows:
            new = scoring.score(by_id[r["id"]], r["output"], r["returned_citations"], doc["phrases"], names)
            diff = [k for k in RESULT_KEYS if r["score"].get(k) != new.get(k)]
            for k in diff:
                changed.append({"repeat": n, "id": r["id"], "result": k,
                                "original": r["score"].get(k), "rescored": new.get(k), "reasons_now": new["reasons"]})
            lines.append(json.dumps({"id": r["id"], "original_score": r["score"], "score": new, "changed": diff},
                                    ensure_ascii=False))
            new_rows.append({**r, "score": new})
        (rep_dir / "rescored.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        (rep_dir / "summary_rescored.json").write_text(json.dumps(
            {"original": scoring.summarise(rows), "rescored": scoring.summarise(new_rows)}, indent=2) + "\n",
            encoding="utf-8", newline="\n")
        original_reps.append(rows)
        new_reps.append(new_rows)
    head = _git("rev-parse", "HEAD").strip()
    dirty = [ln[3:] for ln in _git("status", "--porcelain", "--", *SCORER_FILES).splitlines() if ln.strip()]
    summary = {
        "run": run_name,
        "answers_rescored": sum(len(r) for r in new_reps),
        "rescored_with": {"scorer_sha256": scorer_fingerprint(), "scorer_files": SCORER_FILES,
                          "on_top_of_commit": head, "scorer_files_uncommitted_at_rescore": dirty},
        "changed_answers": changed,
        "original": aggregate(complete_repeats(run_dir, original_reps)),
        "rescored": aggregate(complete_repeats(run_dir, new_reps)),
    }
    (run_dir / "summary_rescored.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8", newline="\n")
    return summary


def effective_reps(run_name: str) -> list[list[dict]]:
    """Rows of every repeat, each with its current score: re-scored if a re-score exists, else original.
    A repeat that stopped part-way is left out."""
    run_dir = RESULTS / run_name
    reps = []
    for rep_dir in repeat_dirs(run_dir):
        rows = read_rows(rep_dir)
        rescored = rep_dir / "rescored.jsonl"
        if rescored.is_file():
            new = {}
            for line in rescored.read_text(encoding="utf-8").splitlines():
                x = json.loads(line)
                new[x["id"]] = x["score"]
            rows = [{**r, "score": new[r["id"]]} for r in rows]
        reps.append(rows)
    return complete_repeats(run_dir, reps)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="+", help="results folder names under eval/results/")
    a = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    for name in a.runs:
        s = rescore_run(name)
        print(f"{name}: {s['answers_rescored']} answers re-scored, {len(s['changed_answers'])} results changed")
        for c in s["changed_answers"]:
            print(f"  rep{c['repeat']} {c['id']} {c['result']}: {c['original']} -> {c['rescored']}")
        for m in ["answer_accuracy", "citation_correctness", "refusal_accuracy_on_refusal_questions"]:
            o, n = s["original"][m], s["rescored"][m]
            print(f"  {m}: mean {o['mean_rate']} -> {n['mean_rate']}, passed all runs "
                  f"{o['passed_all_runs']['questions']}/{o['passed_all_runs']['of']} -> "
                  f"{n['passed_all_runs']['questions']}/{n['passed_all_runs']['of']}")


if __name__ == "__main__":
    main()
