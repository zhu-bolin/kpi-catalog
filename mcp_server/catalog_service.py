"""Read-only access to the KPI catalog, with citations and a sensitivity-tier access rule.

Everything here reads files that already exist in the repo (catalog/kpis/*.yaml,
conflicts/conflicts_register.csv and the files under sources/ that they cite). Nothing is
written, no SQL is run, and no caller-supplied path is ever opened: callers pass a KPI id or a
search query, and every path read comes from the catalog itself and must stay inside the repo.

Citations are read from disk at call time. Each one is {path, lines, text}, where text is the
exact content of those lines, so a citation can always be checked against the file.

Access rule: KPIs whose sensitivity tier is above `max_tier` are restricted. Every method
returns {"status": "restricted"} for them with no definition, value or source text, search
never returns or names them, and their names, ids, conflict ids and calculating source lines
are removed from anything returned for other KPIs.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTER_REL = "conflicts/conflicts_register.csv"

TIERS = ["public", "internal", "confidential"]
DEFAULT_MAX_TIER = "internal"
KPI_ID = re.compile(r"^KPI-\d{3}$")
REDACTED = "[restricted]"
RESTRICTED_NOTE = ("Some KPIs are restricted at the current access level and are never shown in search results. "
                   "If the user named a KPI and none of these results is that KPI, tell the user it was not found "
                   "among the accessible KPIs and that some KPIs are restricted. Do not say it does not exist, "
                   "and do not offer a similar KPI's formula as the answer.")

# Lines that set a field, for field_origins. A Python column assignment (df["field"] = ...) sets a
# table column; a Power BI measure definition (Name = ...) sets a measure, used as [Name]. Fields are
# matched by name only within the same source project (sources/<project>/...).
PY_COLUMN_SET = re.compile(r"""\[\s*["'](\w+)["']\s*\]\s*=(?!=)""")
DAX_MEASURE_SET = re.compile(r"^\s*([A-Za-z][\w %./-]*?)\s+=\s")
DAX_MEASURE_USE = re.compile(r"(?<![\w\]])\[([^\[\]]+)\]")

STOPWORDS = set("""a an and are as at be by can do does for from how i in is it its kpi kpis me measure
metric of on or our show tell that the this to us we what when where which who why with you your""".split())
SEARCH_WEIGHTS = {"name": 5, "definition": 3, "formula": 2, "dimensions": 2, "notes": 1}
MAX_RESULTS = 10


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _tokens(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS and len(w) > 1}


def _line_range(spec: str) -> tuple[int, int]:
    start, _, end = str(spec).partition("-")
    return int(start), int(end or start)


class CatalogService:
    def __init__(self, max_tier: str = DEFAULT_MAX_TIER, root: Path = ROOT):
        if max_tier not in TIERS:
            raise ValueError(f"max_tier must be one of {TIERS}, got {max_tier!r}")
        self.max_tier = max_tier
        self.root = root.resolve()

    # ---- loading (fresh on every call, so answers always match the files) -----------------

    def _load(self) -> dict[str, dict]:
        kpis = {}
        for path in sorted((self.root / "catalog" / "kpis").glob("KPI-*.yaml")):
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            doc["_path"] = path.relative_to(self.root).as_posix()
            kpis[doc["id"]] = doc
        return kpis

    def _register(self) -> list[dict]:
        """Conflict register rows, each with the physical line number of its row in the CSV."""
        lines = self._read_lines(REGISTER_REL)
        rows = list(csv.DictReader(lines))
        for row in rows:
            row["_line"] = next(i for i, line in enumerate(lines, 1) if line.startswith(row["conflict_id"] + ","))
        return rows

    def _allowed(self, kpi: dict) -> bool:
        return TIERS.index(kpi["sensitivity"]) <= TIERS.index(self.max_tier)

    def _restrictions(self, kpis: dict[str, dict], register: list[dict]):
        """(regex matching restricted names/ids, set of (path, line) a restricted KPI calculates on)."""
        restricted = [k for k in kpis.values() if not self._allowed(k)]
        terms: list[str] = []
        lines: set[tuple[str, int]] = set()
        for k in restricted:
            terms.append(k["id"])
            m = re.match(r"(.*?)\s*\((.*)\)\s*$", k["name"])
            terms += [m.group(1), m.group(2)] if m else [k["name"]]
            for s in k["sources"]:
                if s["role"] == "calculates":
                    a, b = _line_range(s["lines"])
                    lines |= {(s["path"], i) for i in range(a, b + 1)}
        terms += [r["conflict_id"] for r in register if r["kpi_id"] in {k["id"] for k in restricted}]
        pattern = re.compile("|".join(rf"\b{re.escape(t)}\b" for t in terms), re.I) if terms else None
        return pattern, lines

    # ---- helpers ------------------------------------------------------------------------

    def _read_lines(self, rel_path: str) -> list[str]:
        path = (self.root / rel_path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise FileNotFoundError(f"cited file is not in the repo: {rel_path}")
        return path.read_text(encoding="utf-8").splitlines()

    def _cite(self, ctx, rel_path: str, start: int, end: int) -> list[dict]:
        """Citations for lines start..end, read now. Lines that would reveal a restricted KPI are
        left out, which can split one range into several citations."""
        pattern, blocked = ctx
        file_lines = self._read_lines(rel_path)
        if end > len(file_lines):
            raise ValueError(f"{rel_path}:{start}-{end} is past the end of the file")
        out, run = [], []
        for n in range(start, end + 1):
            text = file_lines[n - 1]
            hidden = (rel_path, n) in blocked or (pattern is not None and pattern.search(text))
            if hidden:
                if run:
                    out.append(run)
                run = []
            else:
                run.append((n, text))
        if run:
            out.append(run)
        return [{"path": rel_path,
                 "lines": str(r[0][0]) if len(r) == 1 else f"{r[0][0]}-{r[-1][0]}",
                 "text": "\n".join(t for _, t in r)} for r in out]

    def _cite_spec(self, ctx, rel_path: str, spec: str) -> list[dict]:
        return self._cite(ctx, rel_path, *_line_range(spec))

    def _cite_field(self, ctx, kpi: dict, key: str) -> list[dict]:
        """Cite a top-level field of the KPI's YAML file: from its key line to the next top-level key."""
        return self._cite(ctx, kpi["_path"], *self._field_span(kpi, key))

    def _field_span(self, kpi: dict, key: str) -> tuple[int, int]:
        lines = self._read_lines(kpi["_path"])
        starts = [i for i, line in enumerate(lines, 1) if re.match(r"^[a-z_]+:", line)]
        start = next(i for i in starts if lines[i - 1].startswith(key + ":"))
        later = [i for i in starts if i > start]
        return start, (later[0] - 1) if later else len(lines)

    def _notes(self, ctx, kpi: dict) -> tuple[str, list[dict]]:
        """The KPI's notes with every sentence that mentions a restricted KPI removed (not just the
        name: the rest of such a sentence could describe it), and citations of the notes lines that
        carry only kept text."""
        pattern, blocked = ctx
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(kpi["notes"].split()))
        kept = [x for x in sentences if not (pattern and pattern.search(x))]
        text = " ".join(kept)
        start, end = self._field_span(kpi, "notes")
        if len(kept) < len(sentences):
            lines = self._read_lines(kpi["_path"])
            kept_norm = " ".join(text.split())
            extra = set()
            for n in range(start, end + 1):
                content = re.sub(r"^notes:\s*([>|][-+]?)?", "", lines[n - 1]).strip().strip("'\"")
                if content and " ".join(content.split()) not in kept_norm:
                    extra.add((kpi["_path"], n))
            ctx = (pattern, blocked | extra)
        return text, self._cite(ctx, kpi["_path"], start, end)

    @staticmethod
    def _finish(ctx, body: dict) -> dict:
        """De-duplicate the top-level citation list (nested per-item citations stay), then redact."""
        seen, unique = set(), []
        for c in body.get("citations", []):
            if (c["path"], c["lines"]) not in seen:
                seen.add((c["path"], c["lines"]))
                unique.append(c)
        body["citations"] = unique
        return CatalogService._redact(ctx, body)

    @staticmethod
    def _redact(ctx, value: Any) -> Any:
        pattern = ctx[0]
        if pattern is None:
            return value
        if isinstance(value, str):
            return pattern.sub(REDACTED, value)
        if isinstance(value, list):
            return [CatalogService._redact(ctx, v) for v in value]
        if isinstance(value, dict):
            if {"path", "lines", "text"} <= value.keys():
                return value          # a citation: quoted source text is never altered (_cite drops lines instead)
            return {k: CatalogService._redact(ctx, v) for k, v in value.items()}
        return value

    def _resolve_ref(self, kpis: dict[str, dict], name: str) -> str | None:
        """Map a short file reference in a filter, like 'quality.py', to the one cited file it names."""
        cited = {s["path"] for k in kpis.values() for s in k["sources"]}
        matches = sorted(p for p in cited if p.endswith("/" + name))
        if len(matches) == 1:
            return matches[0]
        dpp = f"sources/delivery-performance-pipeline/src/dpp/{name}"
        return dpp if (self.root / dpp).is_file() else None

    @staticmethod
    def _project(path: str) -> str:
        return "/".join(path.split("/")[:2])

    def _field_setters(self, kpis: dict[str, dict]) -> dict[tuple[str, str], list[tuple[str, int]]]:
        """{(project, field): [(path, line), ...]}: every line cited in an accessible KPI's sources that
        sets a field. Measures are keyed as '[Name]'. Restricted KPIs' citations are never used."""
        out: dict[tuple[str, str], list[tuple[str, int]]] = {}
        for k in kpis.values():
            if not self._allowed(k):
                continue
            for s in k["sources"]:
                a, b = _line_range(s["lines"])
                lines = self._read_lines(s["path"])
                for n in range(a, b + 1):
                    text = lines[n - 1]
                    if s["path"].endswith(".py"):
                        fields = PY_COLUMN_SET.findall(text)
                    elif s["path"].endswith(".md"):
                        m = DAX_MEASURE_SET.match(text)
                        fields = [f"[{m.group(1)}]"] if m else []
                    else:
                        fields = []
                    for f in fields:
                        locs = out.setdefault((self._project(s["path"]), f), [])
                        if (s["path"], n) not in locs:
                            locs.append((s["path"], n))
        return out

    @staticmethod
    def _uses(text: str, field: str) -> bool:
        if field.startswith("["):
            return field[1:-1] in DAX_MEASURE_USE.findall(text)
        return re.search(rf"(?<!\w){re.escape(field)}(?!\w)", text) is not None

    def _field_origins(self, kpis: dict[str, dict], ctx, kpi: dict) -> list[dict]:
        """For each field the KPI's source lines use but do not set: the cited lines that set it.

        Only lines the KPI shows (after the access rule) are searched for uses, only lines cited by
        accessible KPIs are offered as setters, and each setter line goes through _cite, so a line a
        restricted KPI calculates on, or one naming a restricted KPI, is never returned."""
        own = [c for s in kpi["sources"] for c in self._cite_spec(ctx, s["path"], s["lines"])]
        own_lines = set()
        for c in own:
            a, b = _line_range(c["lines"])
            own_lines |= {(c["path"], n) for n in range(a, b + 1)}
        origins = []
        for (project, field), locs in sorted(self._field_setters(kpis).items()):
            if any(loc in own_lines for loc in locs):
                continue                      # the KPI already cites where this field is set
            used_in = [c for c in own if self._project(c["path"]) == project and self._uses(c["text"], field)]
            if not used_in:
                continue
            set_by = [x for path, n in locs for x in self._cite(ctx, path, n, n)]
            if set_by:
                origins.append({"field": field, "used_in": used_in, "set_by": set_by})
        return origins

    FIELD_ORIGINS_NOTE = ("field_origins: for each field this KPI's source lines use but do not set (a table "
                          "column, or a Power BI measure written [Name]), the cited lines that set it.")

    def _lookup(self, kpi_id: str):
        """(kpis, register, ctx, kpi) or a not_found / restricted response."""
        kpi_id = (kpi_id or "").strip().upper()
        if not KPI_ID.match(kpi_id):
            return {"status": "not_found", "kpi_id": kpi_id,
                    "message": "Not a KPI id. Ids look like KPI-001; use search_kpis to find one.", "citations": []}
        kpis, register = self._load(), self._register()
        kpi = kpis.get(kpi_id)
        if kpi is None:
            return {"status": "not_found", "kpi_id": kpi_id,
                    "message": f"{kpi_id} is not in the catalog.", "citations": []}
        if not self._allowed(kpi):
            return {"status": "restricted", "kpi_id": kpi_id,
                    "message": f"{kpi_id} is restricted at this server's access tier. No details can be shown.",
                    "citations": []}
        return kpis, register, self._restrictions(kpis, register), kpi

    # ---- the five operations ------------------------------------------------------------

    def search_kpis(self, query: str) -> dict:
        kpis, register = self._load(), self._register()
        ctx = self._restrictions(kpis, register)
        q = (query or "").strip()
        wanted = _tokens(q)
        ids = {m.upper() for m in re.findall(r"kpi-\d{3}", q.lower())}
        scored = []
        for k in kpis.values():
            if not self._allowed(k):
                continue
            fields = {"name": k["name"], "definition": k["definition"], "formula": k["formula"]["words"],
                      "dimensions": " ".join(k["dimensions"]), "notes": k["notes"]}
            score = sum(w * len(wanted & _tokens(fields[f])) for f, w in SEARCH_WEIGHTS.items())
            score += 100 if k["id"] in ids else 0
            if score:
                scored.append((-score, k["id"], k))
        # The note depends only on the access tier, never on the query, so it cannot hint that a
        # restricted KPI matched. The query is not echoed back for the same reason.
        note = {"note": RESTRICTED_NOTE} if any(not self._allowed(k) for k in kpis.values()) else {}
        if not scored:
            return {"status": "not_found", "message": "No accessible KPI in the catalog matches this query.",
                    "results": [], "citations": [], **note}
        results, citations = [], []
        for neg, _, k in sorted(scored)[:MAX_RESULTS]:
            results.append({"kpi_id": k["id"], "name": k["name"], "definition": " ".join(k["definition"].split()),
                            "score": -neg})
            citations += self._cite_field(ctx, k, "definition")
        return self._finish(ctx, {"status": "ok", "results": results, "citations": citations, **note})

    def get_kpi(self, kpi_id: str) -> dict:
        found = self._lookup(kpi_id)
        if isinstance(found, dict):
            return found
        kpis, register, ctx, k = found
        body = {
            "status": "ok", "kpi_id": k["id"], "name": k["name"], "definition": k["definition"],
            "formula": {"words": k["formula"]["words"], "sql": k["formula"]["sql"].strip()},
            "grain": k["grain"], "dimensions": k["dimensions"], "filters": k["filters"], "unit": k["unit"],
            "owner": k["owner"], "sensitivity": k["sensitivity"],
            "endorsement_status": k["endorsement_status"],
            "verification_status": k["verification_status"], "verification_method": k["verification_method"],
            "conflict_ids": k["conflict_check"].get("conflict_ids", []),
        }
        body["notes"], notes_citations = self._notes(ctx, k)
        citations = []
        for key in ["name", "definition", "formula", "grain", "dimensions", "filters", "unit", "owner",
                    "verification_status", "verification_method"]:
            citations += self._cite_field(ctx, k, key)
        body["citations"] = citations + notes_citations
        return self._finish(ctx, body)

    def explain_rule(self, kpi_id: str) -> dict:
        found = self._lookup(kpi_id)
        if isinstance(found, dict):
            return found
        kpis, register, ctx, k = found
        filters, citations = [], self._cite_field(ctx, k, "filters")
        for text in k["filters"]:
            cites = []
            for name, spec in re.findall(r"([\w.-]+\.(?:py|sql|md)):(\d+(?:-\d+)?)", text):
                path = self._resolve_ref(kpis, name)
                if path:
                    cites += self._cite_spec(ctx, path, spec)
            filters.append({"rule": text, "citations": cites,
                            **({} if cites else {"note": "The catalog cites no source line for this filter."})})
            citations += cites
        rules = []
        for s in k["sources"]:
            if s["role"] != "derives-input":
                continue
            cites = self._cite_spec(ctx, s["path"], s["lines"])
            rules.append({"report": s["report"], "rule": s["expression"], "citations": cites})
            citations += cites
        origins = self._field_origins(kpis, ctx, k)
        for o in origins:
            citations += o["used_in"] + o["set_by"]
        body = {"status": "ok", "kpi_id": k["id"], "name": k["name"], "formula_words": k["formula"]["words"],
                "filters": filters, "row_level_rules": rules, "field_origins": origins,
                "note": self.FIELD_ORIGINS_NOTE, "citations": citations}
        return self._finish(ctx, body)

    def list_conflicts(self, kpi_id: str) -> dict:
        found = self._lookup(kpi_id)
        if isinstance(found, dict):
            return found
        kpis, register, ctx, k = found
        rows = [r for r in register if r["kpi_id"] == k["id"]]
        if not rows:
            body = {"status": "ok", "kpi_id": k["id"], "name": k["name"], "conflicts": [],
                    "message": f"No conflicts registered. Catalog conflict check: {k['conflict_check']['status']}.",
                    "citations": self._cite_field(ctx, k, "conflict_check")}
            return self._finish(ctx, body)
        conflicts, citations = [], []
        register_path = REGISTER_REL
        for r in rows:
            row_cite = self._cite(ctx, register_path, r["_line"], r["_line"])
            side = {}
            for s in ("a", "b"):
                cites = []
                for loc in r[f"report_{s}_location"].split(" ; "):
                    path, _, spec = loc.strip().rpartition(":")
                    cites += self._cite_spec(ctx, path, spec)
                side[s] = {"report": r[f"report_{s}"], "definition": r[f"report_{s}_definition"],
                           "value": r[f"report_{s}_value"], "citations": cites}
                citations += cites
            conflicts.append({
                "conflict_id": r["conflict_id"], "difference_type": r["difference_type"],
                "report_a": side["a"], "report_b": side["b"],
                "difference": r["abs_difference"], "relative_difference": r["rel_difference_pct"],
                "explanation": r["explanation"], "recommended_definition": r["recommended_definition"],
                "status": r["status"], "register_citation": row_cite,
            })
            citations += row_cite
        body = {"status": "ok", "kpi_id": k["id"], "name": k["name"], "conflicts": conflicts,
                "note": "difference = report B minus report A.", "citations": citations}
        return self._finish(ctx, body)

    def trace_source(self, kpi_id: str) -> dict:
        found = self._lookup(kpi_id)
        if isinstance(found, dict):
            return found
        kpis, register, ctx, k = found
        places, citations = [], []
        for s in k["sources"]:
            cites = self._cite_spec(ctx, s["path"], s["lines"])
            places.append({"report": s["report"], "role": s["role"], "expression": s["expression"],
                           **({"variant": s["variant"]} if s.get("variant") else {}), "citations": cites})
            citations += cites
        origins = self._field_origins(kpis, ctx, k)
        for o in origins:
            citations += o["set_by"]
        body = {"status": "ok", "kpi_id": k["id"], "name": k["name"],
                "note": "role 'calculates' = the KPI is computed here; 'derives-input' = a row-level field "
                        "or population rule it depends on. " + self.FIELD_ORIGINS_NOTE,
                "sources": places, "field_origins": origins, "citations": citations}
        return self._finish(ctx, body)
