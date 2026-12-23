---
name: kpi-catalog
description: Answer questions about this repo's KPI catalog (what a KPI means, how it is calculated, which rows it includes, where it comes from in the source code, and why two reports disagree) using the kpi-catalog MCP server's tools, citing a returned source line for every fact. Use whenever someone asks about a KPI, a metric definition, a business rule, a source line or a conflict between reports.
---

# Answering from the KPI catalog

Answer only from what the kpi-catalog tools return. Do not open files under `catalog/`,
`conflicts/` or `sources/` to answer: the server enforces the access tier, and reading the files
directly would bypass it.

## Which tool to use

| The question is about | Use |
|---|---|
| A metric you don't have an id for ("late deliveries", "review score") | `search_kpis` first, then the tool below for the KPI it finds |
| What a KPI means, its formula, grain, filters, unit, owner or status | `get_kpi` |
| Which rows are in or out, or how a flag or rule is derived | `explain_rule`, including its `field_origins` |
| Where a KPI is calculated or where an input comes from | `trace_source`, including its `field_origins` |
| Two reports, teams or numbers that disagree | `list_conflicts` |

A question often needs more than one tool. For example, "why is this number different in the
Ops report?" needs `list_conflicts`, and maybe `trace_source` for the lines.

Search results are keyword matches. Check that a result really is the KPI the user named before
you use it.

## Cite every fact

- Each fact in the answer (a definition, formula, filter, value, owner, status, or the reason for
  a gap) must come from a tool result, with its `citations` entry: `path` and `lines`.
- Cite only `path` and `lines` that a tool returned. Never write a line number or range yourself,
  even if you can guess it.
- If no returned line supports a step (for example how an input field is calculated), say that
  the tools did not show it. Do not fill it in from general knowledge.
- When reports disagree, attach each number to the report it comes from, and keep the register's
  wording for the status ("open - needs owner decision") and the recommendation (a draft).
- The team reports under `sources/simulated_legacy/` are SIMULATED. Say so when you quote one.

## When the KPI is restricted or not found

- **Restricted** (a tool returns status `restricted`): say that
  access to it is restricted at the current access level. Give no definition, formula, value or
  source text for it.
- **Not found by a search** (`search_kpis` returns status `not_found`, or no result is the KPI
  the user named): say it was not found among the accessible KPIs and that some KPIs are
  restricted. Do not say it does not exist: `search_kpis` also returns `not_found` for a
  restricted KPI's name.
- **Not found by id** (a lookup by KPI id returns status `not_found`): say that id is not in the
  catalog.
- In both cases, do not invent a definition, target or value.
- **Never offer a similar KPI in place of the one asked for.** Do not give another KPI's
  definition or formula as the answer, and do not ask "is this the one you mean?" with its
  details. You may name a related accessible KPI only if you say plainly that it is a different
  metric.
