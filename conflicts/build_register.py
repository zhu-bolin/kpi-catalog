"""Build conflicts_register.csv and conflicts_register.md from conflicts.yaml + reconcile results.

    python conflicts/build_register.py           # write both files
    python conflicts/build_register.py --check   # exit 1 if either is out of date

Numbers come only from reconcile/results/variants.csv. Locations come from the
variant's `source` column, so each cited line is the one that produced the number.
"""
from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from catalog.build_catalog import load_kpis  # noqa: E402

CONFLICTS = ROOT / "conflicts" / "conflicts.yaml"
VARIANTS = ROOT / "reconcile" / "results" / "variants.csv"
CSV_OUT = ROOT / "conflicts" / "conflicts_register.csv"
MD_OUT = ROOT / "conflicts" / "conflicts_register.md"
STATUS = "open - needs owner decision"
ALLOWED_TYPES = {"grain", "filter", "date basis", "numerator", "denominator"}

FIELDS = ["conflict_id", "kpi_id", "kpi_name", "difference_type",
          "report_a", "report_a_location", "report_a_definition", "report_a_value",
          "report_b", "report_b_location", "report_b_definition", "report_b_value",
          "abs_difference", "rel_difference_pct", "explanation", "recommended_definition", "status"]


def load_variants() -> dict[tuple[str, str], dict]:
    with open(VARIANTS, encoding="utf-8") as fh:
        return {(r["kpi_id"], r["variant_id"]): r for r in csv.DictReader(fh)}


def unit_kind(unit: str) -> str:
    u = unit.lower()
    if u.startswith("ratio"):
        return "pct"
    if u.startswith("count"):
        return "int"
    if u.startswith("brl"):
        return "money"
    if u.startswith("score"):
        return "score"
    return "days"


def fmt(value: float, kind: str, signed: bool = False) -> str:
    s = "+" if signed and value > 0 else ""
    if kind == "pct":
        return f"{s}{value * 100:.2f} pp" if signed else f"{value * 100:.2f}%"
    if kind == "int":
        return f"{s}{value:,.0f}"
    if kind == "money":
        return f"{s}{value:,.2f} BRL"
    if kind == "score":
        return f"{s}{value:.3f}"
    return f"{s}{value:.2f} days"


def location(source: str) -> str:
    return " ; ".join("sources/" + part.strip() for part in source.split(";"))


def build(kpis: dict, variants: dict) -> list[dict]:
    doc = yaml.safe_load(CONFLICTS.read_text(encoding="utf-8"))

    def val(kpi, vid):
        try:
            return float(variants[(kpi, vid)]["value"])
        except KeyError:
            raise KeyError(f"variant {kpi}/{vid} not in {VARIANTS.name}; run reconcile/reconcile.py") from None

    def fill(text: str) -> str:
        def sub(m):
            tag, body = m.group(1), m.group(2)
            parts = body.split("/")
            kind = unit_kind(kpis[parts[0]]["unit"])
            if tag == "diff":
                return fmt(val(parts[0], parts[2]) - val(parts[0], parts[1]), kind, signed=True)
            if tag == "ndiff":
                n1 = float(variants[(parts[0], parts[1])]["n"])
                n2 = float(variants[(parts[0], parts[2])]["n"])
                return f"{abs(n2 - n1):,.0f}"
            if kind == "int" and parts[1].startswith("diag_max"):
                return f"{val(*parts):,.0f}"
            return fmt(val(*parts), kind)
        return re.sub(r"\{(?:(diff|ndiff):)?(KPI-\d{3}/[^}]+)\}", sub, " ".join(text.split()))

    rows = []
    for c in doc["conflicts"]:
        kpi = kpis[c["kpi"]]
        bad = set(c["difference_type"]) - ALLOWED_TYPES
        if bad:
            raise ValueError(f"{c['id']}: unknown difference type(s) {bad}")
        kind = unit_kind(kpi["unit"])
        a, b = val(c["kpi"], c["a"]["variant"]), val(c["kpi"], c["b"]["variant"])
        rows.append({
            "conflict_id": c["id"], "kpi_id": c["kpi"], "kpi_name": kpi["name"],
            "difference_type": "; ".join(c["difference_type"]),
            "report_a": c["a"]["report"], "report_a_location": location(variants[(c["kpi"], c["a"]["variant"])]["source"]),
            "report_a_definition": c["a"]["definition"], "report_a_value": fmt(a, kind),
            "report_b": c["b"]["report"], "report_b_location": location(variants[(c["kpi"], c["b"]["variant"])]["source"]),
            "report_b_definition": c["b"]["definition"], "report_b_value": fmt(b, kind),
            "abs_difference": fmt(b - a, kind, signed=True),
            "rel_difference_pct": f"{(b - a) / abs(a) * 100:+.1f}%",
            "explanation": fill(c["diagnostic"]),
            "recommended_definition": " ".join(c["recommendation"].split()),
            "status": STATUS,
        })
    return rows


def ranked(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: -abs(float(r["rel_difference_pct"].rstrip("%"))))


def render_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def _md(t: str) -> str:
    return t.replace("|", "\\|")


def render_md(rows: list[dict]) -> str:
    out = ["# Conflicts register", "",
           "<!-- Generated by conflicts/build_register.py from conflicts.yaml and reconcile/results/variants.csv. Do not edit by hand. -->",
           "",
           f"{len(rows)} conflicts across {len({r['kpi_id'] for r in rows})} KPIs. All are **{STATUS}**. "
           "Values are computed by `reconcile/reconcile.py` over the full Olist period. "
           "Rows labelled SIMULATED compare against invented team reports (see `sources/simulated_legacy/`).",
           "", "## Ranked by relative size", "",
           "| Conflict | KPI | Type | Report A | Report B | Difference (B - A) | Relative |",
           "|---|---|---|---|---|---|---|"]
    for r in ranked(rows):
        out.append(f"| [{r['conflict_id']}](#{r['conflict_id'].lower()}) | {r['kpi_id']} {_md(r['kpi_name'])} | "
                   f"{r['difference_type']} | {r['report_a_value']} | {r['report_b_value']} | "
                   f"{r['abs_difference']} | {r['rel_difference_pct']} |")
    out.append("")
    for r in rows:
        out += [f"## {r['conflict_id']}", "",
                f"**{r['kpi_id']} {r['kpi_name']}**: {r['difference_type']} | status: {r['status']}", "",
                "| | Report | Location | Definition | Value |", "|---|---|---|---|---|",
                f"| A | {_md(r['report_a'])} | `{r['report_a_location']}` | {_md(r['report_a_definition'])} | {r['report_a_value']} |",
                f"| B | {_md(r['report_b'])} | `{r['report_b_location']}` | {_md(r['report_b_definition'])} | {r['report_b_value']} |",
                "", f"**Measured impact:** {r['abs_difference']} ({r['rel_difference_pct']} relative to A).", "",
                f"**Why:** {r['explanation']}", "",
                f"**Recommended definition (draft):** {r['recommended_definition']}", ""]
    return "\n".join(out)


def main() -> int:
    kpis = {k["id"]: k for k in load_kpis()}
    rows = build(kpis, load_variants())
    files = {CSV_OUT: render_csv(rows), MD_OUT: render_md(rows)}
    if "--check" in sys.argv:
        stale = [p.name for p, t in files.items() if not p.exists() or p.read_text(encoding="utf-8") != t]
        if stale:
            print(f"Out of date: {stale}. Run python conflicts/build_register.py", file=sys.stderr)
            return 1
        print("conflicts register is up to date")
        return 0
    for p, t in files.items():
        p.write_text(t, encoding="utf-8", newline="\n")
    print(f"Wrote {len(rows)} conflicts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
