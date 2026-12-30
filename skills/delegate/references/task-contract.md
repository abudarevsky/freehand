# Task specification contract

After the [parent selects a handoff](../SKILL.md#decide-whether-to-delegate),
write **all four parts** below for a fresh session. Use a few sentences in
`--task` or a longer `--task-file` as needed. No separate plan is required.
Freehand supplies its own instructions, skills and trusted project context.
Never forward secrets, credentials or conversation history: the task is saved
to disk and sent to the configured provider.

## Template

```markdown
## Mission
<One bounded outcome needed for the parent's next step; where to stop.>

## Inputs
<Only necessary data, paths, spec sections, dependencies and prior decisions.>

## Operational constraints
<What may change, what must not, permitted methods, required checks and limits.>

## Response acceptance criteria
<What the parent must be able to observe: required findings or artifacts,
coverage by aspect, evidence and source references, gaps and output bounds.>
```

Separate **what an artifact must do** from **what the response must show**.
For example, “export must escape quotes” is an implementation requirement;
“cite the escaping logic and report the embedded-quote test outcome” specifies
observable evidence. A review that disproves a claim can answer the mission.
Do not ask the worker to score or accept its own answer. The launcher appends
the JSON transport contract; specify content, not a competing reply format.

## Examples (alternatives, not a sequence)

**Small inspection:** “Trace cancellation from `src/export.py` to its writer.
Read only those two modules; do not edit or run tests. Return one observation
per handoff with file:line evidence, and identify any unchecked path or
missing source. No source dumps.”

**Implementation:**

```markdown
## Mission
Implement GET /reports/export for the current table as CSV, including
RFC 4180 escaping. Stop before any UI work.

## Inputs
src/web/reports.py (table view), tests/test_reports.py (existing cases).

## Operational constraints
Edit only those files. Preserve existing route signatures; no new dependencies.
Run pytest tests/test_reports.py. Do not change other formats.

## Response acceptance criteria
Identify changed files and cite the route and escaping logic. Cover filtered
rows, headers, commas, quotes and embedded line breaks with test references.
Report actual pytest exit code, counts, failures, skips and any unverified
cases. Limit the summary to one paragraph; omit logs.
```

**Independent verification:** give the subject, original criteria and relevant
paths without the parent's analysis. Use `--read-only` for a standalone check.
To prove an implementation, write its criteria for `--acceptance` and use
`--assert ID`; no review task is needed. For a read-only linked review, set `--require-review` at implementation launch,
then use `--review-of ID` on the actual checkout. For example:

```markdown
## Mission
Check the CSV export implementation and regression coverage against C1–C2.

## Inputs
src/web/reports.py and tests/test_reports.py.
C1: GET /reports/export returns the current filtered rows.
C2: headers and fields escape commas, quotes and line breaks per RFC 4180.

## Operational constraints
Inspect only; do not edit, build or run tests. The parent checks pytest separately.

## Response acceptance criteria
For each ID cite supporting or contradictory file:line evidence. Identify
omitted cases and uncertainties, distinguishing source observations from
inferences. List unmet or unverified criteria in unresolved_issues. No logs.
```

## Execution boundaries

- Name the session with a short, non-sensitive `--title` in the user's language.
  Group related operations and regression checks, keeping prerequisites in order
  and separate exit codes. Budget one wait plus setup and cleanup margin.
- The delegate chooses only operational details: permitted tools, methods,
  grouping, order and justified retries. Do not expand or narrow the mission,
  add criteria, choose strategy or decide acceptance. If a necessary input is
  missing, a parent decision is needed or retries yield no new evidence, stop.
  Return partial observations, edits, failed/skipped checks and the blocker;
  include an `intervention` question when needed. Preserve available findings
  on interruption. Do not wait or delegate again.
- Preserve authoritative checks. Reference exact spec sections, required
  presets, labels, negative controls and isolation. Include necessary setup:
  shell exports do not persist between calls. Resolve tools before changing
  HOME in a test subshell, not for Freehand. Wait for baseline checks before
  editing. Capture exit codes before log reads or cleanup; use `set -o pipefail`
  for pipelines. Keep executable gates separate from read-only review.
- Process raw output locally. Report only relevant findings, evidence, artifacts,
  coverage, discrepancies and gaps. Separate observations, inferences and
  unverified information. The parent checks the original response criteria,
  resolves disagreements and decides how to proceed.
