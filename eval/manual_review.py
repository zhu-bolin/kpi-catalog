"""Manual review of the test answers the automatic scorer failed, kept beside the automatic scores.

eval/results/manual_review.csv has one row for every (run, repeat, question, check) that failed
automatically on the test set: the automatic result, the manually reviewed result, the reason, and a
status (proposed until the project owner confirms it, then confirmed).

Manual results never change the automatic scores or any saved result file. manual_reps() returns a
copy of a run's rows with the manual results applied, only so reports can show the two side by side.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .rescore import effective_reps
from .run_eval import RESULTS

PATH = RESULTS / "manual_review.csv"
FIELDS = ["run", "repeat", "question", "check", "automatic_result", "manual_result", "status", "reason"]
CHECKS = {"answer": "answer_correct", "citation": "citation_correct", "refusal": "refusal_correct"}
RESULT = {"pass": True, "fail": False}
STATUSES = ("proposed", "confirmed")


def load(path: Path = PATH) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["repeat"] = int(r["repeat"])
    return rows


def automatic_failures(run_name: str) -> list[tuple[str, int, str, str]]:
    """(run, repeat, question, check) for every automatic result that is False."""
    out = []
    for i, rows in enumerate(effective_reps(run_name), 1):
        for r in rows:
            for check, key in CHECKS.items():
                if r["score"][key] is False:
                    out.append((run_name, i, r["id"], check))
    return out


def manual_reps(run_name: str, review: list[dict] | None = None) -> list[list[dict]]:
    """The run's rows with each reviewed result replaced by the manual one. A copy: nothing is saved."""
    review = load() if review is None else review
    mine = {(r["repeat"], r["question"], CHECKS[r["check"]]): RESULT[r["manual_result"]]
            for r in review if r["run"] == run_name}
    out = []
    for i, rows in enumerate(effective_reps(run_name), 1):
        new_rows = []
        for r in rows:
            score = dict(r["score"])
            for key in CHECKS.values():
                if (i, r["id"], key) in mine:
                    score[key] = mine[(i, r["id"], key)]
            new_rows.append({**r, "score": score})
        out.append(new_rows)
    return out


def status(run_names: list[str], review: list[dict] | None = None) -> str:
    """'confirmed' only if every review row for these runs is confirmed, otherwise 'proposed'."""
    review = load() if review is None else review
    rows = [r for r in review if r["run"] in run_names]
    return "confirmed" if rows and all(r["status"] == "confirmed" for r in rows) else "proposed"
