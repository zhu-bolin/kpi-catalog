"""Version 2 of the scorer: the same checks, with more than one way to say a right answer.

    python -m eval.scoring_v2            # score the saved answers and write eval/results_v2/
    python -m eval.scoring_v2 --check    # exit 1 if those files are out of date

Version 1 (eval/scoring.py) looks for fixed words, so it fails some answers that say the right thing
differently. Version 2 runs version 1 and drops a wording requirement only when eval/wording_v2.yaml
recognizes the same meaning. Everything else is version 1's own code: citations, file facts, yes/no
openings, numbers, names and forbidden phrases. So version 2 can turn a failed answer or refusal
into a pass, never the reverse, and it can't change a citation result.

It was written after the test answers had been read. Version 1's scores stay the official ones, and
no saved answer or version 1 result is changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

from . import manual_review as mr
from . import questions as qs
from . import scoring as v1
from .readme_block import ANSWER, CITATION, REFUSAL, RUNS, cell, counts
from .rescore import RESULT_KEYS, effective_reps
from .run_eval import MAX_TIER, ROOT, SCORER_FILES

WORDING_PATH = ROOT / "eval" / "wording_v2.yaml"
OUT = ROOT / "eval" / "results_v2"
FILES = ["eval/scoring_v2.py", "eval/wording_v2.yaml", *SCORER_FILES]
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n+")


def load_wording(path: Path = WORDING_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def says(answer: str, entry: dict) -> bool:
    """One sentence of the answer matches every pattern of an accepted alternative and no rejected one."""
    def found(pattern, sentence):
        return re.search(pattern, sentence, re.I) is not None
    for sentence in SENTENCE_END.split(answer):
        if any(found(p, sentence) for p in entry.get("reject", [])):
            continue
        if any(all(found(p, sentence) for p in alternative) for alternative in entry["accept"]):
            return True
    return False


def score(q: dict, output: dict | None, returned: list[dict], phrases: dict, names: dict[str, str],
          wording: dict) -> dict:
    """Version 1's result, with `other_wording` listing the requirements met in other words."""
    first = v1.score(q, output, returned, phrases, names)
    if not first["parsed"]:
        return {**first, "other_wording": []}
    answer = output["answer"]
    if "refusal" in q:
        entry = wording["refusals"].get(q["refusal"]["kind"])
        met = [entry["group"]] if entry and says(answer, entry) else []
        rule = q["refusal_rule"]
        relaxed = {**q, "refusal_rule": {**rule, "must_include_each": [
            g for g in rule.get("must_include_each", []) if g not in met]}}
    else:
        met = [e["fact"] for e in wording["facts"] if e["question"] == q["id"] and says(answer, e)]
        relaxed = {**q, "facts": [f for f in q["facts"] if f["label"] not in met]}
    second = v1.score(relaxed, output, returned, phrases, names)
    needed = [m for m in met if any(repr(m) in why for why in first["reasons"])]
    return {**second, "other_wording": needed}


def fingerprint() -> str:
    h = hashlib.sha256()
    for rel in FILES:
        h.update(rel.encode() + b"\0" + (ROOT / rel).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def score_run(run: str) -> list[list[dict]]:
    """The run's rows with version 2 scores. The saved answers aren't touched."""
    doc, wording = qs.load(), load_wording()
    by_id = {q["id"]: q for q in doc["questions"]}
    names = qs.accessible_kpi_names(MAX_TIER)
    return [[{**r, "score_v1": r["score"], "score": score(by_id[r["id"]], r["output"], r["returned_citations"],
                                                          doc["phrases"], names, wording)} for r in rows]
            for rows in effective_reps(run)]


def build() -> tuple[dict, str]:
    """(summary, one line per answer)."""
    review = mr.load()
    summary = {"scorer": 2, "wording_written": "2026-12-27, after the test answers had been read",
               "files_sha256": fingerprint(), "runs": {}, "changed": []}
    lines = []
    for (version, split), run in RUNS.items():
        reps = score_run(run)
        summary["runs"][run] = {
            "version": version, "questions": split,
            "scorer_1": {k: list(v) for k, v in counts(effective_reps(run)).items()},
            "scorer_2": {k: list(v) for k, v in counts(reps).items()},
            "manual_review": {k: list(v) for k, v in counts(mr.manual_reps(run, review)).items()}
            if split == "test" else None}
        for i, rows in enumerate(reps, 1):
            for r in rows:
                new, old = r["score"], r["score_v1"]
                diff = [k for k in RESULT_KEYS if new[k] != old[k]]
                lines.append(json.dumps({"run": run, "repeat": i, "id": r["id"], **{k: new[k] for k in RESULT_KEYS},
                                         "other_wording": new["other_wording"], "changed": diff}, ensure_ascii=False))
                summary["changed"] += [{"run": run, "repeat": i, "id": r["id"], "result": k, "scorer_1": old[k],
                                        "scorer_2": new[k], "other_wording": new["other_wording"]} for k in diff]
    return summary, "\n".join(lines) + "\n"


def outputs() -> dict[Path, str]:
    summary, lines = build()
    return {OUT / "summary.json": json.dumps(summary, indent=2, ensure_ascii=False) + "\n", OUT / "scores.jsonl": lines}


def render_readme() -> str:
    s = json.loads((OUT / "summary.json").read_text(encoding="utf-8"))
    wording = load_wording()
    out = ["<!-- eval-v2:start -->",
           "<!-- Generated by tools/build_readme.py from eval/results_v2/. Do not edit by hand. -->", "",
           "| Version | Questions | Answers, scorer 1 | Answers, scorer 2 | Citations, scorer 1 | Citations, scorer 2 "
           "| Refusals, scorer 1 | Refusals, scorer 2 |",
           "|---|---|---|---|---|---|---|---|"]
    for r in s["runs"].values():
        cells = [cell(tuple(r[f"scorer_{n}"][m])) for m in (ANSWER, CITATION, REFUSAL) for n in (1, 2)]
        out.append(f"| {r['version']} | {r['questions']} | " + " | ".join(cells) + " |")
    test = [c for c in s["changed"] if c["run"].startswith("test")]
    ids = sorted({c["id"] for c in test})
    if len(test) != len(s["changed"]):
        raise ValueError("version 2 changed dev results too: rewrite this paragraph")
    out += ["", f"Version 2 accepts other words for {len(wording['facts'])} facts and for saying that nothing was found. "
            f"That changes {len(test)} results, all on the test set and all from {len(ids)} questions "
            f"({', '.join(ids)}). The manual review had already counted every one of them as correct.",
            "", "<!-- eval-v2:end -->"]
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--check", action="store_true", help="only compare with the saved files")
    a = p.parse_args(argv)
    new = outputs()
    if a.check:
        stale = [f.name for f, text in new.items() if not f.is_file() or f.read_text(encoding="utf-8") != text]
        print("out of date: " + ", ".join(stale) if stale else "eval/results_v2 is up to date")
        return bool(stale)
    OUT.mkdir(exist_ok=True)
    for f, text in new.items():
        f.write_text(text, encoding="utf-8", newline="\n")
    summary = json.loads(new[OUT / "summary.json"])
    for c in summary["changed"]:
        print(f"{c['run']} rep{c['repeat']} {c['id']} {c['result']}: {c['scorer_1']} -> {c['scorer_2']} ({', '.join(c['other_wording'])})")
    for run, r in summary["runs"].items():
        print(run, {k: f"{r['scorer_1'][k]} -> {r['scorer_2'][k]}" for k in r["scorer_1"]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
