"""Results tables generated from saved results, never typed by hand.

    python -m eval.report dev-baseline dev-round1             # side-by-side table, markdown
    python -m eval.report dev-round1 --failures               # also every failed answer, in full

Each run uses its effective scores (re-scored where eval/rescore.py has re-scored it). The refusal
number is accuracy on the refusal questions only; refusing an answerable question is reported
separately as a false refusal. There is no all-questions refusal rate.
"""
from __future__ import annotations

import argparse
import json
import sys

from . import scoring
from .rescore import effective_reps
from .run_eval import METRICS, RESULTS, aggregate

LABELS = {
    "answer_accuracy": "Answer accuracy",
    "citation_correctness": "Citation correctness",
    "refusal_accuracy_on_refusal_questions": "Refusal accuracy (refusal questions)",
}
KEYS = {"answer_accuracy": "answer_correct", "citation_correctness": "citation_correct",
        "refusal_accuracy_on_refusal_questions": "refusal_correct"}


def run_label(name: str) -> str:
    return name + (" (re-scored)" if (RESULTS / name / "summary_rescored.json").is_file() else "")


def usage(name: str) -> dict:
    return json.loads((RESULTS / name / "summary.json").read_text(encoding="utf-8"))["usage_all_answers"]


def _pct(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def metrics_table(names: list[str]) -> str:
    aggs = {n: aggregate(effective_reps(n)) for n in names}
    reps = {n: len(effective_reps(n)) for n in names}
    out = ["| Metric | " + " | ".join(f"{run_label(n)}, {reps[n]} runs" for n in names) + " |",
           "|---|" + "---|" * len(names)]
    for m in METRICS:
        cells = []
        for n in names:
            a = aggs[n][m]
            lo, hi = a["lowest_run"], a["highest_run"]
            cells.append(f"mean {_pct(a['mean_rate'])}; runs {lo['correct']}/{lo['total']} to "
                         f"{hi['correct']}/{hi['total']}; {a['passed_all_runs']['questions']} of "
                         f"{a['passed_all_runs']['of']} questions passed every run")
        out.append(f"| {LABELS[m]} | " + " | ".join(cells) + " |")
    cells = []
    for n in names:
        f = aggs[n]["false_refusals_on_answerable_questions"]
        per = ", ".join(f"{r['count']}/{r['of']}" for r in f["runs"])
        cells.append(f"{per} per run" + (f" ({', '.join(f['questions_refused_in_any_run'])})"
                                          if f["questions_refused_in_any_run"] else ""))
    out.append("| False refusals (answerable questions refused) | " + " | ".join(cells) + " |")
    cells = []
    for n in names:
        u = usage(n)
        cells.append(f"{u['latency_s']['total']} s total, {u['latency_s']['mean']} s mean; "
                     f"${u['cost_usd']:.2f}; {u['tool_calls']} tool calls")
    out.append("| Time, cost, tool calls (all answers) | " + " | ".join(cells) + " |")
    return "\n".join(out)


def per_question(names: list[str]) -> dict[str, dict[str, dict[str, int]]]:
    """{question id: {run: {score key: runs passed}}} plus the number of runs."""
    out: dict = {}
    for n in names:
        for rows in effective_reps(n):
            for r in rows:
                for m, key in KEYS.items():
                    if r["score"][key] is None or METRICS[m][1](r) is False:
                        continue
                    cell = out.setdefault(r["id"], {}).setdefault(n, {}).setdefault(key, [0, 0])
                    cell[0] += bool(r["score"][key])
                    cell[1] += 1
    return out


def changes(a: str, b: str) -> tuple[list[str], list[str]]:
    """(worse, better) lines: a question passing in fewer (more) runs in b than in a, per result."""
    pq, worse, better = per_question([a, b]), [], []
    for qid in sorted(pq):
        for key in sorted(set(pq[qid].get(a, {})) & set(pq[qid].get(b, {}))):
            (pa, ta), (pb, tb) = pq[qid][a][key], pq[qid][b][key]
            if pb / tb < pa / ta:
                worse.append(f"{qid} {key}: {pa}/{ta} -> {pb}/{tb} runs")
            elif pb / tb > pa / ta:
                better.append(f"{qid} {key}: {pa}/{ta} -> {pb}/{tb} runs")
    return worse, better


def failures(name: str) -> str:
    out = []
    for i, rows in enumerate(effective_reps(name), 1):
        for r in rows:
            s = r["score"]
            if all(s[k] in (True, None) for k in KEYS.values()):
                continue
            o = r["output"] or {}
            out.append(f"### {r['id']} run {i} ({r['category']})\n"
                       f"- failed: {', '.join(k for k in KEYS.values() if s[k] is False)}\n"
                       f"- reasons: {'; '.join(s['reasons'])}\n"
                       f"- refused: {o.get('refused')}; tools: "
                       + ", ".join(f"{c['name'].split('__')[-1]}({json.dumps(c['input'], ensure_ascii=False)})"
                                   for c in r["tool_calls"]) +
                       f"\n- citations: {', '.join(c['path'] + ':' + c['lines'] for c in o.get('citations') or [])}\n"
                       + (f"- manual read: {'; '.join(s['manual_read'])}\n" if s["manual_read"] else "")
                       + "\n" + "\n".join("> " + ln for ln in (o.get("answer") or "").splitlines()) + "\n")
    return "\n".join(out) or "No failed answers."


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="+")
    p.add_argument("--failures", action="store_true", help="print every failed answer of the last run")
    a = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    print(metrics_table(a.runs))
    if len(a.runs) >= 2:
        worse, better = changes(a.runs[0], a.runs[-1])
        print(f"\nWorse in {a.runs[-1]} than {a.runs[0]}: " + ("; ".join(worse) or "none"))
        print(f"Better in {a.runs[-1]} than {a.runs[0]}: " + ("; ".join(better) or "none"))
    if a.failures:
        print("\n" + failures(a.runs[-1]))


if __name__ == "__main__":
    main()
