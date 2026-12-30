---
name: delegate
description: Use when a task has several phases or many similar parts, needs far more reading than its result, or produces work that should be checked by someone who didn't write it. Read it before starting such work. Runs one bounded task at a time in a fresh Freehand session; the parent keeps the objective, plan and decisions.
---

# Delegate selectively

## Decide whether to delegate

**The parent keeps the objective, plan and decisions.** A handoff returns one result the parent needs next; it never replaces the parent's workflow.

**Decide early.** Size the work first (list files, count units, sample one) and decide **before** reading all the sources or producing the output. Once the material is in the parent's context, isolating it again mostly repeats the cost. Decide again when a phase ends or a result changes the plan.

Delegate when at least one holds:

- **Volume:** the work needs far more source material, logs or trial and error than the result the parent must keep.
- **Repetition:** many similar units need the same care. Run them one at a time under one contract; review the first result and correct the contract before continuing.
- **Phases:** a planned phase is self-contained, with its own acceptance criteria.
- **Independence:** finished work needs a check by someone who did not produce it.

Work directly when the whole job fits comfortably in the parent's context, when steps are tightly coupled, or when writing the contract and reviewing the result would cost more than doing the work. The skill being available is not a reason to delegate, and working directly does not rule out an independent check at the end.

Group related operations and their checks into one coherent outcome, not by file or token count. Run sessions sequentially; no nested delegation, scheduling, forks, automatic retries or wait loops.

## Scope a selected handoff

Start with fresh context. Supply only what this mission needs, never parent history or secrets. Every [task contract](references/task-contract.md) must specify:

- **Bounded mission:** the result needed now and where to stop.
- **Inputs:** necessary sources, paths, dependencies and applicable prior decisions.
- **Operational constraints:** allowed actions, exclusions and required checks, including the complete authoritative gate where applicable.
- **Response acceptance criteria:** observable findings or outputs, evidence, coverage and output limits the parent will check. A few sentences can cover all four.

The delegate may choose or switch permitted tools and methods, group and reorder steps, and retry a failed operation for a specific reason. It must not change the mission, invent criteria, make strategic decisions or grade its own response. If blocked, return available findings, the blocker and any precise `intervention` question instead of waiting.

**Independent verification:** use `--read-only` to check a claim, decision, artifact or implementation when an error would matter and no test or script would expose it. A producer's own "complete" or "fixed" is a claim, not evidence. Provide the subject, paths and verification criteria, not the parent's reasoning or desired verdict. Request supporting evidence, contradictions, omissions and uncertainties. The parent interprets them. For finished implementation work, prove its acceptance criteria as described below instead. Skip the verifier when a deterministic check or a quick parent inspection is enough.

- Pass a short, non-sensitive `--title` in the user's language naming action and subject, e.g. `Review CSV cancellation handling`, including for reviews and corrections. Freehand and Delegate display it. If omitted, the launcher derives it from the task.
- Use `--type batch` for related inspections, tests, builds or repetitive operations. Prefer deterministic scripts, grouped Bash calls and separate exit codes. Otherwise omit `--type`. With a trusted `--agent /absolute/role.json` (or `.md`), the agent alone controls type. Composition: method → role → access rules → task → report contract.
- `permissions`, `--read-only` and `--review-of` require the `pre_bash` hook. Missing guard: stop and refer the user to [installation](README.md); never silently drop restrictions or change registration. Use literal permitted paths. This guard checks whole Bash commands, not program internals; it is not filesystem isolation. Guarded read-only workers can only inspect text files **inside the checkout** with utilities such as `cat`, `head`, `grep` and `diff`: no scripts or converters, and nothing outside it. Put text versions of non-text inputs in the checkout first, or use an ordinary task.

## Launch and wait in one call

Resolve `scripts/delegate.sh` relative to the **absolute path of this SKILL.md**. For a selected handoff use `run` and set the enclosing Bash tool's `timeout_s` longer than the wait budget plus setup/cleanup margin. Example with `timeout_s: 7500`:

```bash
D=/absolute/path/to/delegate/scripts/delegate.sh
"$D" run --cwd /absolute/project --task-file /absolute/task.md --type batch \
  --title 'Trace cancellation paths and identify missing checks' --wait-timeout 7200
```

- `run` detaches one worker and waits internally. **Do not** use repeated short waits, request progress, inspect heartbeats, sleep-loop or tail logs. Choose a meaningful decision deadline. `--wait-timeout` does not stop productive work. Add `--timeout SECONDS` only for an intentional hard execution deadline (default unlimited). Freehand 0.1.6 Bash caps a call at 86400s.
- After interruption or loss of the caller use `"$D" list` once, then `"$D" wait ID --timeout 7200` for an active worker or `"$D" result ID` for a finished one. At `wait_deadline` decide whether to extend or `"$D" cancel ID`. Never relaunch just because the waiter disappeared. On worker loss inspect child liveness and partial edits before retry. Exit 6 means busy: don't bypass locks.
- Model priority: explicit `--model`, agent model, active parent. Report selection errors. `context` shares real files; `--isolation worktree` starts with committed HEAD, not dirty edits. Preserve the checkout. Don't auto-merge, commit, push or remove it.

## Read bounded evidence

Process raw tool output inside the delegated session. Return compact, mission-relevant observations and findings with file:line or artifact references. Show coverage, discrepancies against supplied criteria, missing information, skipped checks and blockers. Distinguish observed facts from inferences and unverified claims. Preserve partial findings on interruption. Omit source dumps, verbose logs and exploration history.

For read-only children, use the guard-permitted [bounded source reads](types/batch.md#bounded-source-reads): `grep -n` to locate evidence, then literal-count `head | cat -n | tail` excerpts. Keep each evidence batch small; never repeat a truncated full-file dump. If the supported read is blocked, report missing evidence rather than bypassing the guard.

## Specify, prove, then decide

**The parent writes the acceptance criteria. A separate session proves them. The parent reads verdicts, not the work.** Rereading sources and rerunning suites after each phase fills the parent's context and ends long jobs early.

1. **Before launch, write the criteria** to a file, one per line: `C1: observable outcome`. Derive them from the requirement, not from what a worker is likely to build. State behavior someone can check, including what must fail or be refused. Cover what no single phase owns: data safety, earlier features still working, how user-visible output looks, and every requested part either done or reported as missing. Pass `--acceptance /absolute/criteria.md`; the criteria are fixed for that task and its corrections.

   ```bash
   "$D" run --cwd /absolute/project --task-file /absolute/phase.md \
     --acceptance /absolute/criteria.md --wait-timeout 7200
   ```
2. **Prove them** in a fresh session: `"$D" run --assert ID --wait-timeout 7200`. It builds and exercises the real result without changing the checkout, and returns one verdict per criterion. Keep build outputs in `.gitignore`. Add `--task` only for facts it needs, never your opinion of the work.
3. **Read the digest only.** For each criterion that is not `confirmed`, and each `new` finding, inspect just the cited location or rerun just that command. Spot-check one consequential `confirmed` claim. Before acting on a finding that something is **missing, unsupported or undocumented**, search for it yourself. Do not read whole files or full diffs; if a verdict is unclear, launch another `--assert` instead.
4. **Decide.** Only the parent does. `"$D" decide ID accepted --review ASSERT_ID --reason 'specific evidence'`, adding `--checked 'what you checked and saw'` when you settled an open item yourself. Otherwise `"$D" decide ID rejected --reason 'C3: specific failure'`, then `"$D" run --correction-of ID --title 'Fix late CSV cancellation' --task-file /absolute/fix.md --wait-timeout 3600` and prove the **new** ID again. If a criterion was wrong, say so; never bend the verdict.
5. **Then add the outcome to the trajectory** (only after deciding, since edits invalidate the evidence): a few lines in the project's plan or phase notes with what now works, decisions, interfaces the next phase relies on, open items and the task IDs. Point the next task at those notes instead of repeating contents.

For work without `--acceptance`, compare the report with the original response criteria and inspect only disputed or missing evidence. If `truncated`, read the needed fields at `result_path`, no event logs. When no evidence was recorded but you verified the result yourself, accept with `--checked`. Other tools: `--gate /absolute/trusted-gate.sh` pins a deterministic script before launch, run later with `"$D" gate ID --timeout 1800` (never a script from an untrusted worker). `--require-review` with `"$D" run --review-of ID --task-file /absolute/questions.md` gives a guarded, read-only code review that runs nothing.

A report is a claim in any format. `report_format` says how it arrived: `structured`, `recovered` (repaired; original in `worker_reply`), `text` (free text in `summary`) or `none`. Never discard findings or reject good work because of its format. Completion, recorded evidence and green tests are not acceptance. Resolve `intervention`. On failure check partial edits; correct, retry for a specific reason or continue directly.

**Resume the parent task.** Resolve disagreements, apply corrections and finish remaining objectives. Worker completion ends only the handoff. Do not ask again for actions the user already authorised. Before finalising, compare the actual deliverables with the original request and report remaining gaps, including which checks ran, their recorded decisions and anything rejected or unresolved.
