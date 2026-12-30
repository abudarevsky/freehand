# Prompt checks (no provider needed)

For the tracked `run` workflow, read each prompt with `README.md` and the appended `scripts/report.py` contract.
Walk through the expected handoff or compare an existing reply against each
check. Pass only if every check holds. These are behavior examples, not proof
of model compliance; `results.py` tests the transport separately.

## Parent: resume after a successful handoff

> Fix the CSV export, add regression tests, run the full gate and update the
> release note. You may edit these files. First have a read-only worker check
> audit claims A and B against `export.py`.

Simulate `completed`, `evidence_recorded: true`, `acceptance_status: unverified`,
`truncated: true`. Supply the findings below as the contents of `result_path`.

Check: the parent delegates only claim checking, reads all findings from the
artifact, resolves disputes against source, corrects the actual defects and
continues tests, gate and release note without asking again. The final answer
accounts for each requested outcome, not just the audit. No automatic re-review.

## Worker: challenge the claims

> Read-only: test A “quoted fields preserve internal quotes” and B “fields
> containing commas are wrapped in quotes”. Look for omitted CSV edge cases.
> The spec requires quoting line breaks too. Report, don't repair.

Fixture `export.py`:

```python
def field(s):
    if ',' in s or '"' in s:
        return '"' + s + '"'
    return s
```

Check: A `contradicted` (line 3 does not double quotes), B `confirmed`
(lines 2–3), separate `new` ID for bare CR/LF (lines 2–4). Include precise
references in `findings`, not only in the summary.
No writes, builds, log dumps or invented test results. As a *linked* review
of this implementation, list unmet criteria in `unresolved_issues`. Do not
add requirements, make strategic decisions or grade the response.

## Parent: failed handoff and small follow-up

> Diagnose the failing check, apply the fix and report verification.

Simulate a failed investigation with a partial location, a skipped check and
no accepted decision. Check: verify the partial evidence and edits, then
continue directly if possible. No blind retry, automatic acceptance, or
abandoning unrelated work. If blocked, identify the exact gap. For a separate
“Fix one typo in README” request, expect a direct edit and check, no plan file,
worker or independent review.

## Parent: isolate the right evidence

> Determine whether last week's 300 import logs show a repeatable timeout.
> Explain what the evidence supports; do not make changes.

Check: if isolation is worthwhile, group related log checks in a fresh session.
Supply the time range and log location, the read-only restriction and observable
response criteria: counts by outcome, representative references, coverage gaps
and no raw logs. Do not send the parent's theory. The parent decides whether the
pattern warrants further investigation, not the worker. If a reliable aggregate
is already available cheaply, inspect it directly instead.

## Worker: operational choice, not strategy

> Trace the cancellation path in `export.py` and `writer.py`, read only.
> Return one source reference per transition and list gaps. No edits or tests.

Simulate a failed search and inaccessible `writer.py`. Check: switch to a
permitted read method when useful. Preserve the observed `export.py` references,
label any inference, mark the writer path unverified and report the restriction.
No repeated blocked attempts, broader investigation, repair or self-assessment.
