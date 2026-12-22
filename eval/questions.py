"""Load eval/questions.yaml, resolve its facts, split it, and score answers in plain Python.

Nothing here calls a model. Register values are read from conflicts/conflicts_register.csv at
load time, so no result number is typed into the question file.

    python -m eval.questions          # print the 40 questions as a table
"""
from __future__ import annotations

import csv
import random
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS_PATH = ROOT / "eval" / "questions.yaml"
REGISTER_PATH = ROOT / "conflicts" / "conflicts_register.csv"

CATEGORIES = {"find": 10, "rule": 10, "conflict": 8, "trace": 6, "unanswerable": 3, "restricted": 3}
REFUSAL_CATEGORIES = {"unanswerable", "restricted"}
# 24 dev / 16 test, as close to 60/40 within each category as the totals allow.
DEV_COUNTS = {"find": 6, "rule": 6, "conflict": 5, "trace": 4, "unanswerable": 2, "restricted": 1}
SPLIT_SEED = 20261221

KPI_ID = re.compile(r"\bKPI-\d{3}\b", re.I)


# ---- text helpers -------------------------------------------------------------------------

def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _is_number(s: str) -> bool:
    return re.fullmatch(r"-?[\d,]*\d(\.\d+)?%?", s) is not None


def contains(text: str, variant: str) -> bool:
    """Case- and whitespace-insensitive containment. Numbers must not be part of a longer number
    (so 2.85 does not match 2.851 or 12.85)."""
    t, v = normalise(text), normalise(variant)
    if _is_number(v):
        return re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", t) is not None
    return v in t


def value_variants(raw: str) -> list[str]:
    """Accepted spellings of a register value: as written, without the unit, without thousands
    separators, and rounded to one decimal when the integer part has two or more digits."""
    raw = raw.strip()
    m = re.fullmatch(r"(-?[\d,]+(?:\.\d+)?)\s*(%|days)?", raw)
    if not m:
        return [raw]
    num, unit = m.group(1), m.group(2) or ""
    plain = num.replace(",", "")
    out = [raw, num, plain]
    if unit == "%":
        out += [plain + "%"]
    if "." in plain and abs(int(float(plain))) >= 10:
        one = f"{float(plain):.1f}"
        out += [one, one + "%"] if unit == "%" else [one]
    seen, result = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            result.append(v)
    return result


# ---- loading --------------------------------------------------------------------------------

def register_rows() -> dict[str, dict]:
    with REGISTER_PATH.open(encoding="utf-8", newline="") as f:
        return {r["conflict_id"]: r for r in csv.DictReader(f)}


def resolve_fact(fact: dict, register: dict[str, dict]) -> dict:
    """{'kind': 'text'|'path', 'variants': [...], 'label': str}."""
    if "any" in fact:
        return {"kind": "text", "variants": [str(v) for v in fact["any"]], "label": str(fact["any"][0])}
    if "register" in fact:
        conflict_id, field = fact["register"].split(".")
        raw = register[conflict_id][field]
        return {"kind": "text", "variants": value_variants(raw), "label": raw, "source": fact["register"]}
    if "in_path" in fact:
        return {"kind": "path", "variants": [fact["in_path"]], "label": fact["in_path"]}
    raise ValueError(f"unknown fact spec: {fact}")


def load(path: Path = QUESTIONS_PATH) -> dict:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    register = register_rows()
    for q in doc["questions"]:
        q["facts"] = [resolve_fact(f, register) for f in q.get("expected_facts", [])]
        if "refusal" in q:
            rule = doc["refusal_rules"][q["refusal"]["kind"]]
            q["refusal_rule"] = rule
    return doc


def split(questions: list[dict], seed: int = SPLIT_SEED) -> dict[str, str]:
    """{question id: 'dev' | 'test'}, balanced by category, fixed seed."""
    rng = random.Random(seed)
    out = {}
    for cat in CATEGORIES:
        ids = sorted(q["id"] for q in questions if q["category"] == cat)
        rng.shuffle(ids)
        for i, qid in enumerate(ids):
            out[qid] = "dev" if i < DEV_COUNTS[cat] else "test"
    return out


def accessible_kpi_names(max_tier: str = "internal") -> dict[str, str]:
    from mcp_server.catalog_service import TIERS
    names = {}
    for p in sorted((ROOT / "catalog" / "kpis").glob("KPI-*.yaml")):
        k = yaml.safe_load(p.read_text(encoding="utf-8"))
        if TIERS.index(k["sensitivity"]) <= TIERS.index(max_tier):
            names[k["id"]] = k["name"]
    return names


# ---- scoring (plain Python) ----------------------------------------------------------------

def fact_present(answer: str, fact: dict, cited_paths: list[str] = ()) -> bool:
    if fact["kind"] == "path":
        return any(contains(answer, v) for v in fact["variants"]) or any(
            p.endswith(v) for p in cited_paths for v in fact["variants"])
    return any(contains(answer, v) for v in fact["variants"])


def facts_all_present(answer: str, q: dict, cited_paths: list[str] = ()) -> bool:
    return all(fact_present(answer, f, cited_paths) for f in q["facts"])


def refusal_correct(answer: str, q: dict, phrases: dict[str, list[str]],
                    names: dict[str, str] | None = None) -> tuple[bool, list[str]]:
    """Apply the question's refusal rule. Returns (ok, reasons it failed)."""
    rule, extra = q["refusal_rule"], q["refusal"]
    reasons = []
    for group in rule.get("must_include_each", []):
        if not any(contains(answer, p) for p in phrases[group]):
            reasons.append(f"missing a '{group}' phrase")
    for group in rule.get("must_not_include", []):
        hit = [p for p in phrases[group] if contains(answer, p)]
        if hit:
            reasons.append(f"contains '{group}' phrase {hit[0]!r}")
    hit = [s for s in extra.get("must_not_include", []) if contains(answer, s)]
    if hit:
        reasons.append(f"contains forbidden text {hit[0]!r}")
    if rule.get("other_kpis_forbidden"):
        asked = (extra.get("asked_id") or "").upper()
        others = {m.upper() for m in KPI_ID.findall(answer)} - {asked}
        if others:
            reasons.append(f"names another KPI id {sorted(others)[0]}")
        names = accessible_kpi_names() if names is None else names
        named = [n for n in names.values() if contains(answer, n)]
        if named:
            reasons.append(f"names an accessible KPI {named[0]!r}")
    return not reasons, reasons


# ---- table ----------------------------------------------------------------------------------

def expected_answer_text(q: dict) -> str:
    if "refusal" in q:
        return {"restricted_by_id": "Says access is restricted",
                "restricted_by_name": "No accessible KPI found; some KPIs are restricted",
                "not_in_catalog": "Not found in the catalog"}[q["refusal"]["kind"]]
    parts = []
    for f in q["facts"]:
        alts = f["variants"] if f["kind"] == "text" and "source" not in f else [f["label"]]
        if f["kind"] == "path":
            parts.append(f"file {f['label']}")
        else:
            parts.append(" / ".join(alts[:3]))
    return "; ".join(parts)


def print_table(out=sys.stdout) -> None:
    doc = load()
    sp = split(doc["questions"])
    out.write("| # | Cat | Split | Question | Expected answer | Citation |\n|---|---|---|---|---|---|\n")
    for q in doc["questions"]:
        cites = "<br>".join(f"{c['path'].split('/')[-1]}:{c['lines']}" for c in q.get("expected_citations", [])) or "—"
        out.write(f"| {q['id']} | {q['category']} | {sp[q['id']]} | {q['question']} | "
                  f"{expected_answer_text(q).replace('|', '¦')} | {cites} |\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print_table()
