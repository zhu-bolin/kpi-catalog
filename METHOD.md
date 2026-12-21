# Method: building a KPI catalog from legacy reports

A repeatable procedure a data steward can run on the next report domain (for example
procurement, inventory or AP). It is the method used to build this repo, written so
someone else can repeat it. The agent does the extraction work. A human checks it and
makes every business decision.

```
1 Inventory → 2 Extract → 3 Verify → 4 Catalog → 5 Detect conflicts → 6 Reconcile → 7 Review → 8 Endorse
                 ↑___________ corrections loop back from 3, 5 and 6 ___________|
```

**Ground rules for every step**
- Every claim cites `file:line`. If it can't be cited, it doesn't go in the catalog.
- Numbers are generated, never typed. Prose that needs a figure uses a placeholder the build fills in.
- The agent never decides a business definition. It proposes a draft and marks it for the owner.
- Anything the agent both wrote and checked with the same code is circular: mark it
  `pending human review` until a second, independent implementation (or a person) agrees.

---

## 1. Inventory

**Goal:** a frozen, citable copy of every report that calculates something in the domain.

1. List the report sources: SQL views and stored procedures, ETL code, BI measures (DAX,
   Cognos/Framework Manager expressions, Tableau calcs), spreadsheet extracts.
2. Copy each one **unmodified** into `sources/<system>/`. Record the source commit or
   export date and a SHA-256 for each file in `sources/README.md`.
3. Record what engine each source runs on. This decides how it can be verified in step 3.
4. Save any output the legacy system already produced (database build, exported report,
   `findings.json`). This is the evidence for re-run verification.

**Prompt used**
```text
Read every file under sources/. For each one, list: the system and engine it runs on,
every metric it calculates (with file:line), the tables and columns it reads, and any
filters applied before aggregation. Output a table. Do not interpret business meaning
yet; only report what the code does.
```

## 2. Extract

**Goal:** one draft definition per KPI, with every place it is calculated.

1. Group the inventory's metrics into KPIs. Two calculations belong to the same KPI if
   a business user would call them by the same name, even if they compute it differently.
2. For each KPI, write a YAML entry (`catalog/schema/kpi.schema.json`). Cite each source
   with `path`, `lines`, and an `expression` that is literally in those lines.
3. Tag each source `calculates` (aggregates the KPI) or `derives-input` (a row-level
   field or population rule the KPI depends on).
4. Include population rules (status filters, data-quality rejects) in `filters`. They
   are the most common hidden difference.

**Prompt used**
```text
For KPI <name>, find every place in sources/ that calculates it or a field it depends on.
For each, give the exact line range and quote the expression. State grain (what one row
is), filters applied before aggregation, date column used, numerator and denominator.
Then write the catalog YAML. Use only what the code shows; if something is ambiguous,
say so in notes rather than guessing. Owner is a placeholder role.
```

## 3. Verify

**Goal:** evidence that each extraction says what the code does. Use the strongest
method available:

| Strength | Method | When possible |
|---|---|---|
| Strongest | **Re-run and compare**: re-implement the logic on one engine and match the legacy system's own output | Legacy output is available |
| Strong | **Independent re-implementation**: a second implementation on a different engine, written from the source text without reading the first, must match it | No legacy output, or an engine you can't run (here: T-SQL and DAX, re-implemented in pandas) |
| Medium | **Cross-check**: compare with a second report that computes the same KPI | Two or more sources |
| Weakest | **Read by hand**: compare the cited lines with the catalog text | Always. Mandatory for engines you can't run |

1. `pytest tests/test_citations.py`: every citation exists and contains its expression.
2. Re-run (step 6's engine) and compare against saved legacy output. Here that is
   `reconcile/crosscheck_legacy.py`, which compares column by column with a tolerance.
3. Set `verification_status: verified` and list each method that applies in
   `verification_method`: `legacy rerun` if every calculating source was re-run-matched
   (or is a trivial aggregate of a re-run-matched column); `independent re-implementation`
   if every variant matched an independent re-implementation (here
   `reconcile/independent_check.py`). If neither applies, use `pending human review` with
   an empty `verification_method`.
4. Log every check and every correction in `audit/extraction_log.md`.

**Prompt used**
```text
Re-implement <view/function> in DuckDB SQL over the raw data. Then compare its output
with the legacy build at <path>, column by column, with a relative tolerance of 1e-9.
Report every mismatch with the key and both values. Do not adjust the translation to
force a match without explaining why the original differs.
```

## 4. Catalog

1. `python catalog/build_catalog.py` validates every YAML against the schema and
   regenerates `catalog.csv` and `catalog.md`.
2. Every entry ships with `endorsement_status: draft - not stakeholder reviewed` and
   `extraction_method: agent-extracted`. The schema enforces both.
3. Sensitivity tier (public/internal/confidential) and owner are placeholders until step 8.

## 5. Detect conflicts

**Goal:** every KPI calculated in two or more places either has a conflict entry or is
recorded as consistent, with evidence.

Compare each pair of calculating sources along five axes. These are the allowed
`difference_type` values:

| Type | Question | Example from this repo |
|---|---|---|
| grain | What is one row before aggregating? | AOV averaged over item rows vs per order (C-12) |
| filter | Which rows are in or out? | Delivered-only vs including overdue open orders (C-05) |
| date basis | Which date, and compared how? | Calendar date vs raw timestamp for "on time" (C-01) |
| numerator | What is being summed or counted? | GMV with or without freight (C-11) |
| denominator | What is it divided by? | Freight / price vs freight / (price + freight) (C-10) |

Record each conflict in `conflicts/conflicts.yaml`, citing variant ids. Set
`conflict_check` in the KPI YAML. `tests/test_conflicts.py` fails if a multi-source KPI
has neither.

**Prompt used**
```text
For each KPI with two or more calculating sources, compare them on grain, filter, date
basis, numerator and denominator. List every difference with file:line on both sides.
If they are identical, say what evidence shows that. Do not decide which is correct.
```

## 6. Reconcile

**Goal:** a measured number for every variant, so the owner sees the impact, not just
the wording.

1. Translate every variant to one engine (here DuckDB SQL) over the same raw data. Write
   each translation decision in `reconcile/TRANSLATIONS.md`, especially engine quirks
   (`DATEDIFF` counts boundaries; DAX `DIVIDE` returns BLANK).
2. Each variant is a `-- @variant <KPI> <id>` block with `role` and `source`. Add
   **diagnostic** variants that change one thing at a time, to split a conflict into its causes.
   Write each diagnostic's exact definition in words in `conflicts.yaml` before computing
   it. A diagnostic defined only by its SQL can't be checked independently (C-09 and C-13
   in this repo, see the audit log).
3. `python reconcile/reconcile.py` writes `results/variants.csv`. Make it deterministic
   (single thread) so reruns produce identical files.
4. `python conflicts/build_register.py` generates the register. Every value, difference
   and in-text figure comes from `variants.csv`.

## 7. Review (human)

The data steward, not the agent:

1. Reads `audit/extraction_log.md`: the methods, the corrections, the notes on
   diagnostics, and the justification for each constructed comparison.
2. For each KPI still `pending human review`, reads the source next to its translation and
   either confirms it or files a correction (a YAML or SQL change plus an audit log entry).
3. Where possible, runs the engines the agent could not (SQL Server, Power BI) and
   compares with `variants.csv`.
4. Sets `verification_status` where needed and signs the KPI's log entry with name and date.

## 8. Endorse (owner)

1. Send each owner the register rows for their KPIs: both definitions, measured impact,
   and the draft recommendation.
2. The owner picks a definition, or keeps two under distinct names. Record the decision,
   the decider and the date in the conflict row, and change its status to
   `resolved - <decision>`.
3. Only then change the KPI's `endorsement_status` (and extend the schema enum to allow it),
   replace the placeholder owner with the named owner, and confirm the sensitivity tier.

---

## Checklist

**Inventory**
- [ ] Every source copied unmodified, with commit/export date and SHA-256
- [ ] Engine recorded for each source
- [ ] Legacy outputs saved for re-run comparison

**Extract and catalog**
- [ ] One YAML per KPI. Schema passes (`python catalog/build_catalog.py`)
- [ ] Every source has path, line range, quoted expression, role
- [ ] Population rules (status, DQ rejects) listed in `filters`
- [ ] Owner is a placeholder role. Endorsement is `draft - not stakeholder reviewed`

**Verify**
- [ ] `pytest tests/test_citations.py` passes
- [ ] Re-run cross-check against legacy output shows no mismatches
- [ ] Every circular or unrunnable item is independently re-implemented or `pending human review`
- [ ] Every correction logged in `audit/extraction_log.md`

**Conflicts and reconcile**
- [ ] Every multi-source KPI has a conflict entry or `consistent` with evidence
- [ ] Each conflict typed (grain/filter/date basis/numerator/denominator)
- [ ] Every engine quirk documented in `TRANSLATIONS.md`
- [ ] Diagnostic variants split each multi-cause conflict, each defined in words
- [ ] `reconcile.py` rerun gives identical files
- [ ] No hand-typed figures in the register or README (`pytest tests/test_generated.py`)

**Review and endorse**
- [ ] Steward review of the audit log completed and signed
- [ ] Each conflict has an owner decision, decider and date
- [ ] Endorsement, owner and sensitivity updated only after the decision
