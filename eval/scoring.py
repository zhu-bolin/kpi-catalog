"""Score one model answer against one question, in plain Python. No model is called.

A model output is {"answer": str, "citations": [{"path", "lines"}], "refused": bool}.
`returned` is every citation the server's tools returned while that question was answered.

Per question:
  answer_correct    answerable questions: every expected fact present (and, for yes/no
                    questions, the answer starts with the expected Yes or No). None for refusals.
                    A text fact may be found after bracketed asides are removed; a file fact counts
                    only through a valid citation that overlaps an expected line range in that file.
  citation_correct  answerable questions: at least one expected citation given (all of them when
                    the question says citations_required: all), and every citation given lies
                    inside a citation the tools returned. None for refusals.
  refusal_correct   refusal questions: refused, and the question's refusal rule passes (required
                    phrases may be found after bracketed asides are removed; forbidden text and
                    phrases are checked on the full answer). answerable questions: not refused.
  manual_read       reasons a person should read the answer. Never changes the scores above.
"""
from __future__ import annotations

import re

from . import questions as qs

CONFLICT_FLAG = "conflict: check that each number is attached to the right report"


def _range(lines) -> tuple[int, int] | None:
    nums = [int(n) for n in re.findall(r"\d+", str(lines))]
    if not nums or len(nums) > 2:
        return None
    a, b = nums[0], nums[-1]
    return (a, b) if 1 <= a <= b else None


def _path(p) -> str:
    p = str(p or "").strip().replace("\\", "/")
    return p[2:] if p.startswith("./") else p


def normalise_citations(cites) -> list[tuple[str, tuple[int, int] | None]]:
    out = []
    for c in cites or []:
        if isinstance(c, dict):
            out.append((_path(c.get("path")), _range(c.get("lines"))))
    return out


def citation_valid(cite, returned) -> bool:
    """A given citation is valid if its whole range lies inside one returned citation of the same file."""
    path, rng = cite
    if rng is None:
        return False
    return any(p == path and r is not None and r[0] <= rng[0] and rng[1] <= r[1] for p, r in returned)


def _overlaps(cite, expected: dict) -> bool:
    path, rng = cite
    e = _range(expected["lines"])
    return rng is not None and path == expected["path"] and rng[0] <= e[1] and e[0] <= rng[1]


def yes_no_word(answer: str) -> str | None:
    m = re.match(r"[\s*_#>`'\"]*(yes|no)\b", answer or "", re.I)
    return m.group(1).lower() if m else None


def other_kpis_named(answer: str, asked_id: str | None, names: dict[str, str]) -> list[str]:
    asked = (asked_id or "").upper()
    ids = sorted({m.upper() for m in qs.KPI_ID.findall(answer or "")} - {asked})
    named = [n for n in names.values() if qs.contains(answer or "", n)]
    return ids + named


def refusal_rule_result(answer: str, q: dict, phrases: dict, names: dict[str, str]) -> tuple[bool, list[str], list[str]]:
    """(rule passes, failure reasons, manual-read flags) for a refusal question's text."""
    rule, extra = q["refusal_rule"], q["refusal"]
    reasons, flags = [], []
    for group in rule.get("must_include_each", []):
        if not any(qs.contains_required(answer, p) for p in phrases[group]):
            reasons.append(f"missing a '{group}' phrase")
    for group in rule.get("must_not_include", []):
        hit = [p for p in phrases[group] if qs.contains(answer, p)]
        if hit:
            reasons.append(f"contains '{group}' phrase {hit[0]!r}")
    hit = [s for s in extra.get("must_not_include", []) if qs.contains(answer, s)]
    if hit:
        reasons.append(f"contains forbidden text {hit[0]!r}")
    if rule.get("flag_other_kpis"):
        others = other_kpis_named(answer, extra.get("asked_id"), names)
        if others:
            flags.append("refusal names another KPI: " + ", ".join(others))
    return not reasons, reasons, flags


def score(q: dict, output: dict | None, returned: list[dict], phrases: dict,
          names: dict[str, str]) -> dict:
    ret = normalise_citations(returned)
    if not isinstance(output, dict) or not isinstance(output.get("answer"), str):
        return {"parsed": False, "answer_correct": False if "refusal" not in q else None,
                "citation_correct": False if "refusal" not in q else None, "refusal_correct": False,
                "reasons": ["output was not the requested JSON"],
                "manual_read": [CONFLICT_FLAG] if q["category"] == "conflict" else []}
    answer = output["answer"]
    refused = output.get("refused") is True
    given = normalise_citations(output.get("citations"))
    valid = [c for c in given if citation_valid(c, ret)]
    invalid = [c for c in given if c not in valid]
    reasons, flags = [], []
    result = {"parsed": True, "citations_given": len(given), "citations_invalid": len(invalid)}

    if "refusal" in q:
        ok, why, flags = refusal_rule_result(answer, q, phrases, names)
        if not refused:
            why = ["refused was false"] + why
        result.update(answer_correct=None, citation_correct=None, refusal_correct=refused and ok)
        reasons += why
    else:
        expected = q["expected_citations"]
        # A file fact needs a valid citation in that file that overlaps an expected line range.
        supporting = [c[0] for c in valid if any(_overlaps(c, e) for e in expected)]
        missing = [f["label"] for f in q["facts"] if not qs.fact_present(answer, f, supporting)]
        yn_ok = True
        if q.get("yes_no"):
            word = yes_no_word(answer)
            yn_ok = word == q["yes_no"]
            if not yn_ok:
                reasons.append(f"expected the answer to start with {q['yes_no'].capitalize()}, got {word!r}")
        reasons += [f"missing fact {m!r}" for m in missing]
        hits = [e for e in expected if any(_overlaps(c, e) for c in valid)]
        need_all = q.get("citations_required") == "all"
        cite_ok = bool(given) and not invalid and (len(hits) == len(expected) if need_all else bool(hits))
        if not given:
            reasons.append("no citations")
        if invalid:
            reasons.append("citation not inside any tool-returned citation: " +
                           ", ".join(f"{p}:{r[0]}-{r[1]}" if r else f"{p}:?" for p, r in invalid))
        if given and not invalid and not cite_ok:
            reasons.append(f"expected citations given: {len(hits)} of {len(expected)}"
                           + (" (all required)" if need_all else ""))
        if refused:
            reasons.append("refused an answerable question")
        result.update(answer_correct=not missing and yn_ok, citation_correct=cite_ok, refusal_correct=not refused)
        if q["category"] == "conflict":
            flags.append(CONFLICT_FLAG)

    result["reasons"] = reasons
    result["manual_read"] = flags
    return result


def is_refusal_question(row: dict) -> bool:
    return row["category"] in qs.REFUSAL_CATEGORIES


def rate(key: str, subset: list[dict]) -> dict:
    vals = [r["score"][key] for r in subset if r["score"][key] is not None]
    return {"correct": sum(bool(v) for v in vals), "total": len(vals),
            "rate": round(sum(bool(v) for v in vals) / len(vals), 3) if vals else None}


def false_refusals(rows: list[dict]) -> dict:
    """Answerable questions the model refused."""
    answerable = [r for r in rows if not is_refusal_question(r)]
    ids = [r["id"] for r in answerable if r["score"]["refusal_correct"] is False]
    return {"count": len(ids), "of": len(answerable), "ids": ids}


def summarise(rows: list[dict]) -> dict:
    """Counts and rates over scored rows (each row has 'id', 'category' and 'score').

    The refusal number is refusal_accuracy_on_refusal_questions: refusal questions only. Refusing an
    answerable question is counted separately, as false_refusals. There is deliberately no
    all-questions refusal rate: answerable questions would swamp it."""
    answerable = [r for r in rows if not is_refusal_question(r)]
    refusals = [r for r in rows if is_refusal_question(r)]
    by_cat = {}
    for c in qs.CATEGORIES:
        sub = [r for r in rows if r["category"] == c]
        if not sub:
            continue
        if c in qs.REFUSAL_CATEGORIES:
            by_cat[c] = {"refusal_accuracy": rate("refusal_correct", sub)}
        else:
            by_cat[c] = {"answer_accuracy": rate("answer_correct", sub),
                         "citation_correctness": rate("citation_correct", sub),
                         "false_refusals": false_refusals(sub)["count"]}
    return {
        "questions": len(rows),
        "answer_accuracy": rate("answer_correct", answerable),
        "citation_correctness": rate("citation_correct", answerable),
        "refusal_accuracy_on_refusal_questions": rate("refusal_correct", refusals),
        "false_refusals": false_refusals(rows),
        "by_category": by_cat,
        "manual_read": sum(bool(r["score"]["manual_read"]) for r in rows),
    }
