# Freehand `delegate`

Fork a fresh Freehand session when that shortens the path to the goal. It does the intermediate work and returns only the answer; the parent keeps the plan, the decisions and normally the edits.

```bash
"$D" ask --cwd /path/to/project 'Which tests fail, and what is the first error of each?'
"$D" ask --cwd /path/to/project < request.md      # longer requests
```

- The reply is printed exactly as written, followed by a status line, any problem and the files that changed. Answers over 20,000 characters are cut with a notice; the full text is in `answer.md`.
- Exit codes: 0 answered, 1 failed or no answer, 4 timed out, 5 cancelled, 7 still running after `--wait-timeout`.
- Work is detached. An interrupted call loses nothing: `list`, then `wait ID`. A second `ask` queues behind the first.
- Forks are told to collect, not update. This is an instruction, not a sandbox: changes to tracked or non-ignored files are reported afterwards. Use `--read-only` for the enforced guard.

The rest of this file covers installation and the **optional** tracked workflow (`run`, `decide`, `--acceptance`, `--gate`, reviews) for handing over implementation. Nothing requires it for ordinary questions.

Independent read-only tasks can optionally run a few at a time through the companion [delegate-parallel](../delegate-parallel/SKILL.md) skill. It is off unless the user declares capacity, and needs an accepted pilot.

## Install

With Node 16+ (Python and Freehand are still required):

```bash
npx github:abudarevsky/freehand --check                  # probe only
npx github:abudarevsky/freehand                          # install both skills and the guard hook
npx github:abudarevsky/freehand --upgrade                # replace an installed copy, keeping a backup
DELEGATE_MAX_PARALLEL=2 npx github:abudarevsky/freehand  # also save the parallel limit
```

The installer options below work with `npx` too. Without `--upgrade` it never overwrites an installed skill. An upgrade refuses to start while a delegated task is running, and moves the old copies to `${FREEHAND_HOME:-$HOME/.freehand}/delegate/backups/`.

A default installation also registers the `pre_bash` guard in your Freehand `config.json` and may download `bashlex` for it. The guard does nothing in ordinary sessions. `--no-hook` skips it; then `--read-only`, reviews, `permissions` and delegate-parallel refuse to run. `--project` and `--dest` copies never change your user-wide registration. `DELEGATE_MAX_PARALLEL` set at runtime overrides the saved limit.

Or, from the `delegate/` source directory:

```bash
./install.sh --check                       # probe without installing
./install.sh                               # user skill, JSON agents supported
# Or choose an alternative installation:
./install.sh --project /path/to/project    # .freehand/skills/delegate in a trusted project
./install.sh --dest /path/to/skills/delegate --with-yaml
```

The default target is `${FREEHAND_HOME:-$HOME/.freehand}/skills/delegate`. Check `freehand skills` from the target project, then open a fresh conversation. The installer copies only runtime files and documentation. It won't overwrite a different existing skill unless you pass `--upgrade`. An existing symlink to this source is configured in place. To re-probe an installed copy, run **its own** `install.sh --dest /absolute/installed/skill` (add `--with-yaml` to enable Markdown). Finish any old detached jobs with the **old version** before replacing it.

### Python and tools

- Requires a working Freehand CLI with headless JSON and Python 3.9+. The installer checks `freehand --help`, looks for the CLI's actual Python entry point or adjacent virtual environment, and validates `import freehand.cli`. It preserves the interpreter's virtual-environment path. It does not import Freehand internals to run tasks or modify the Freehand environment.
- Frozen desktop bundles may expose no usable Python. The Bash bootstrap checks for a usable interpreter, skipping broken PATH shims; a standalone Python works. Set `FREEHAND_BIN` and/or `DELEGATE_PYTHON` to absolute executable paths to override discovery. The installer records executable paths only in `scripts/.runtime/`, not credentials. Run setup again if tools move. Do not copy `.runtime` between machines.
- Bash is convenient, not required by the Python launcher. Without Bash, run `python3 -EsB install.py --check` and `python3 -EsB install.py` (Windows: `py -3 ...`). Invoke `scripts/delegate.py` with the Python printed at installation. Freehand itself may require Bash for tools. Git is optional except for path policies, worktrees and observed-change checks.
- **No Ruby required.** Parsing JSON agents and policies uses only the Python standard library. Policy enforcement additionally needs Git and the Bash hook below. Markdown agents and YAML policies need PyYAML. `--with-yaml` checks for it first; if missing, it uses `uv` or the selected Python's `pip` to install a PyYAML 6 wheel under this skill's `scripts/.runtime/packages`, not into Freehand. This opt-in step can contact the package index. With a populated uv cache, `UV_OFFLINE=1 ./install.sh --with-yaml` works offline. Without a package installer, use JSON or select a Python already providing PyYAML.

## Tracked tasks (optional)

Every [task contract](references/task-contract.md) needs a bounded mission, necessary inputs, operational constraints and explicit **response acceptance criteria**. Specify observable findings, evidence, coverage and output limits as applicable. A few sentences suffice. Supply only necessary context, never the parent's reasoning history. The worker may select and switch permitted methods, group and reorder steps and retry for a specific reason. It cannot change the mission or criteria, decide strategy or grade its response. If blocked, it returns partial findings and the blocker.

```bash
D="${FREEHAND_HOME:-$HOME/.freehand}/skills/delegate/scripts/delegate.sh"
"$D" run --help
# Example: use Bash tool timeout_s 7500 for this 7200-second decision budget.
"$D" run --cwd /path/to/project --task-file /absolute/task.md --type batch \
  --title 'Trace cancellation paths and identify missing checks' --wait-timeout 7200
```

Without a custom agent, select [batch](types/batch.md) for related operations that can share a turn. It is a methodology, not a runner or a concurrency strategy: group predictable operations in a single Bash invocation or deterministic script, keep separate exit codes and logs and consolidate results. Use the custom agent's type and execution method when supplied.

### Lifecycle and recovery

Freehand 0.1.6 `runtime/agent.py:tool_bash` allows 1–86400 seconds per invocation and kills the tool process group at the outer timeout. Its hook events do not provide a parent suspend/resume interface. Post-wait cache misses observed in one project were correlated with repeated waits; the cause and any reduction in provider billing have **not** been established.

- **Preferred:** `run` detaches the existing launcher, acknowledges after locking and registration and blocks on the worker process. Parent inference sees one compact return, never progress, logs or heartbeats. `--wait-timeout` is a decision deadline after startup (default 82800 seconds). Leave setup and teardown margin under the enclosing tool limit. A `wait_deadline` event (exit 7) **does not stop the worker**. Do not routinely use short deadlines.
- `--timeout` on a launch sets a hard Freehand execution deadline (0, the default, is unlimited). `timed_out` means the worker stopped execution. A blocked worker instead finishes its report with an optional `intervention` question; this ends the session rather than pausing a live model. Resolve the decision in the parent; follow up only if useful. There is no automatic continuation.
- Use `start` instead of `run` only for an intentional handoff. After an interrupted `run`/`wait`, resume the **same parent** and use `list` once. The registry under `$FREEHAND_HOME/delegate/tasks` points to artifacts even with a custom output root. `wait` absorbs state checks with bounded backoff and returns the terminal report or a decision event. No polling by the model. The older **no-subcommand** form still runs in the foreground, where interruption requests cancellation instead of detaching.

```bash
"$D" list --limit 10                 # compact, originating parent only
"$D" wait ID --timeout 7200          # one recovery wait; set outer timeout higher
"$D" result ID                       # retrieve a finished report without relaunching
# Only when needed:
"$D" status ID
"$D" cancel ID --timeout 30          # cooperative request plus bounded confirmation
```

`cancel` never signals a PID from disk. The supervisor stops its own child and attempts descendant cleanup. A timed-out confirmation leaves the request pending. If a lifetime lock disappears without a report, the next lookup records `failed` / `worker_lost`. Check reported PIDs, native session (when available), partial changes and tool liveness before relaunching. Never infer that a forced kill, host outage or reparented process was cleaned up. Recovery retrieves artifacts; it does not resume a dead worker or roll back edits. Use `--output-dir` outside the project on persistent private storage for long workflows. Historical terminal results with the older `state.json` or `task.json` schema are readable via registered `status`, `result` and `list` without mutating them. Their `acceptance` strings are worker claims only. Finish older live jobs with their original scripts.

### Execution is not acceptance

| Field | Values | Authority |
|---|---|---|
| `execution_status` (also `status`) | `pending`, `running`, `completed`, `failed`, `timed_out`, `cancelled` | supervisor |
| `evidence_recorded` | `true` or `false` | supervisor found a well-formed report with evidence, not a quality judgment |
| `acceptance_status` | `pending` until execution finishes, then `unverified`; `accepted` or `rejected` only by `decide` | originating parent |

A successful exit, model verification, a passing gate or review evidence never accepts work. Compare the response against the original criteria. Inspect actual changes, unresolved issues, skipped cases and `truncated` before deciding. Choose verification requirements **before launch**; the harness does not infer them from prose. If criteria require independent review, always pass `--require-review`. Otherwise default to worker evidence plus parent inspection, or select `--gate` alone. Default acceptance requires structured evidence, not a worker grade. Gate or review evidence can independently verify work. Only the originating parent can issue decisions; nested delegates are refused. This is a cooperative protocol, **not** an authorization boundary against another process with the same filesystem privileges. Standalone launches share a standalone parent identity.

**To prove implementation work:** the parent writes criteria, another session proves them, and the parent reads a short digest.

```bash
printf '%s\n' 'C1: Export contains every filtered row, not only the visible page.' \
  'C2: An unwritable destination shows an error and leaves no partial file.' > /tmp/criteria.md
"$D" run --cwd /project --task-file implement.md --acceptance /tmp/criteria.md
"$D" run --assert ID              # fresh session; builds and runs, must not change the checkout
"$D" decide ID accepted --review ASSERT_ID --reason 'C1–C2 confirmed; spot-checked C1.'
```

- Each criterion gets one verdict: `confirmed`, `weak`, `contradicted` or `unverified` (also when the session said nothing). The digest shows verdicts, details only for open items, and `result_path` for the rest.
- Accepting with an open criterion or unresolved issue needs `--checked`; the decision records which ones the parent settled.
- Assertion sessions execute project code and are **not** guarded or sandboxed. Changes to tracked or non-ignored files are detected afterwards and fail the session. Use `--review-of` when nothing may run.

```bash
# Implementation, trusted gate and independent read-only review, one step at a time.
"$D" run --cwd /project --task-file implement.md --require-review \
  --gate /trusted/versioned-gate.sh --wait-timeout 7200
# Use that result's task_id for ID. Inspect the report and the gate log if needed.
"$D" gate ID --timeout 1800
"$D" run --review-of ID --task-file criteria.md --wait-timeout 3600
# Inspect reviewer evidence and the actual files. Choose ONE decision:
"$D" decide ID accepted --review REVIEW_ID --reason 'All required controls passed; inspected transfer paths.'
# OR:
"$D" decide ID rejected --reason 'Late completion still reaches a closed session.'
"$D" run --correction-of ID --task-file fix.md --wait-timeout 3600
# Repeat required gate and review on the **new** ID before a fresh decision.
```

- `gate` is a separate parent action, not worker-controlled code execution. Pin a **trusted** Bash script by absolute path and SHA-256 at launch. It runs in the task working directory with private `HOME` and temp variables. It must preserve every required label, negative control, failure and actual exit code. Keep logs/build outputs ignored or outside the checkout. `gate.json` records the aggregate exit and snapshot; `gate.log` holds redacted output. Failures, timeouts, an altered runner or changed checkout cannot supply a passing gate. The gate isn't sandboxed; inspect the script and dependencies before running.
- `--review-of` uses a distinct fresh Freehand session in the **actual** implementation checkout including dirty files, never a clean copy of HEAD. Provide the subject, original verification criteria and relevant paths, not the parent’s reasoning. Request support, contradictions, omissions and uncertainties. A review used for acceptance requires structured evidence and no intervention; the parent must settle reported unresolved issues with `--checked`. The parent interprets the evidence and checks coverage. Rejection can reference findings via `--review`. Final decisions are immutable. `--correction-of` targets a rejected task's checkout, retains required checks and issues a new task ID. Neither role nor access policy is inherited: explicitly pass the appropriate `--agent` each time.
- Gate/review workflows require the `git` program, but not a repository: elsewhere a throwaway index lists files and honors `.gitignore`. Evidence is bound to the task ID and a digest of tracked and non-ignored untracked working files, modes and symlink text. Changes invalidate acceptance evidence. The digest does not cover ignored artifacts, index-only changes, external link targets or external dependencies; submodules and special files are unsupported. Avoid external edits during verification. A fresh corrected implementation needs **new** evidence. No additional reviewer is created automatically.

## Agents and policies

**Ordinary execution without `permissions`:** no hook required. **With `permissions`, `--read-only` or `--review-of`:** first register the guard explicitly for your Freehand home. An unresolved policy, missing registration or unavailable parser is a setup error, not permission to run unguarded.

`--read-only` and linked reviews require the read-only hook mode even with no agent. It permits literal inspection commands such as `cat`, `grep` and `diff`, refuses file writes and output redirects, and denies native build/test commands. A reviewer's own policy can further limit paths. If no hook is installed, setup fails instead of degrading to a prompt. Reports from unguarded ordinary tasks do not qualify as independent reviews.

### Register or remove the guard

Use one trusted, stable copy of this skill. Registration is user-wide, **not** per project. A default installation does this for you. To do it later, or for a `--dest` copy, run from that installed directory:

```bash
cd "${FREEHAND_HOME:-$HOME/.freehand}/skills/delegate"
scripts/python.sh scripts/hook.py install
# When no protected task is running, before removing or moving the skill:
# scripts/python.sh scripts/hook.py remove
```

The explicit `install` action checks for `bashlex` and, if absent, installs its 0.18 wheel via uv or pip into `scripts/.runtime/parser`. This can access the package index. The parser supplies a Bash syntax tree, not whitespace/regex tokenization. No change to Freehand's Python packages is required. Git supplies the pattern matcher. Use `--with-yaml` during skill installation if using Markdown or YAML. For the Python entry point use the same interpreter for registration and delegation.

Both actions are idempotent. They lock `config.lock`, read and atomically replace `config.json` under `${FREEHAND_HOME:-$HOME/.freehand}` only when needed. The installer appends one marked `hooks.pre_bash` shell command after existing entries. Existing string or object forms become equivalent lists. User hooks retain their order and settings. Removal deletes the marked entry only, not its packages. Invalid or symlinked configuration is not overwritten. Reinstall after moving the skill or changing interpreters. Never register hooks from an untrusted repository.

### Agent examples

Example `agents/reviewer.json`:

```json
{
  "name": "reviewer",
  "description": "Check the release gate",
  "type": "batch",
  "permissions": "policies/testing.json",
  "prompt": "Challenge claims against source. Seek counterexamples, missing controls and omissions. Cite each finding separately. Do not modify the checkout."
}
```

Only `name` and `prompt` are required. The optional `model` is an object, for example `{"provider":"openai-responses","name":"gpt-6.3-astra","effort":"high"}`. Omit it to use the parent model. The same agent can be expressed in Markdown with YAML front matter; the body becomes the prompt:

```markdown
---
name: reviewer
description: Check the release gate
type: batch
permissions: policies/testing.json
---
Challenge claims against source. Seek counterexamples, missing controls and omissions. Cite each finding separately. Do not modify the checkout.
```

`--agent` and `--type` are mutually exclusive. The only execution type is `batch`. Use `--type batch` for independent operations without an agent; otherwise omit it. A custom agent's type (including no type) controls. Within the session title, constraints and result contract, the order is `[batch] → [agent prompt] → [effective policy] → task`. The agent can specialize or override the general method. No inheritance or policy merging. Unsupported fields, duplicate keys, YAML tags, aliases and merges are rejected.

Example `agents/policies/testing.json` (also accepts equivalent YAML in a `.yaml` file):

```json
{
  "include": ["src/**", "tests/**", "build/**", "CMakeLists.txt"],
  "exclude": ["**/.env*", "**/secrets/**", "**/credentials.json"]
}
```

The same policy can be shared by multiple agents via `permissions: policies/testing.yaml`:

```yaml
include:
  - src/**
  - tests/**
  - build/**
  - CMakeLists.txt
exclude:
  - "**/.env*"
  - "**/secrets/**"
  - "**/credentials.json"
```

```bash
"$D" --cwd /path/to/project --agent agents/reviewer.json --read-only --task-file release-review.md
# Query the snapshot using task_id from the returned report, not a running job:
"$D" check-access TASK_ID src/main.cc tests/.env
```

Policy references resolve relative to the agent file. Patterns are positive `.gitignore` patterns relative to the checkout root (outside Git, `--cwd`). An omitted `include` permits all; `include: []` permits nothing. Omitted or empty `exclude` removes nothing. Exclusions always win. `{}` permits all. Quote leading `*` in YAML. Use the separate lists, not `!` negation, `#` comment patterns or `..` traversal. Git `check-ignore` evaluates isolated rules independent of project ignores.

### What Freehand and the hook check

- With `include` or `exclude` rules, commands that reach into directories (`grep -r`, `rg`, `diff`, `cp -r`, `mv`, `rm -r`) are allowed only if **every file inside** is permitted. Directory links and trees over 20000 files are refused.
- `exclude` ignores letter case, so `.ENV` cannot open `.env` on macOS or Windows. `include` stays case-sensitive.
- Guarded utilities and redirects cannot write to the delegate skill directories. Build and test runners execute arbitrary code, so this does not contain them.
- A quoted `grep`/`rg` search pattern may contain regex characters. Paths still must be literal.

Verified against Freehand 0.1.6 `hooks.py` (`configured`, `attach`, `run_event`), `ui.run_headless` and `runtime/agent.py:tool_bash`. `pre_bash` accepts shell commands or objects like `{"command":"...","timeout_s":10}`. Freehand runs the hooks in order, in the session working directory, with a JSON stdin event:

```json
{"event":"pre_bash","session":"session-id","cwd":"/absolute/project","command":"cat src/main.cc"}
```

A nonzero exit prevents Bash execution and returns stderr (or stdout, truncated to 1000 characters) to the agent. The first refusal wins; subsequent hooks do not run. A timeout or launch error also blocks. The default Freehand hook timeout is 15 seconds. Hooks inherit the Freehand process environment, not the filtered Bash tool environment. The authoritative session ID and working directory come from the event.

The launcher checks registration, snapshots the policy into the task's private `policy.json`, and supplies its absolute path, canonical checkout root and digest via `DELEGATE_ACCESS_POLICY`, `DELEGATE_PROJECT_ROOT` and `DELEGATE_POLICY_SHA256` **only to the child**. These variables belong to this harness, not Freehand. The launcher clears stale values, including `--env` overrides. No policy rules, project roots or session IDs are saved in shared settings. The shell entry does nothing for ordinary sessions without markers. Missing/incomplete markers in a partially configured environment, an altered snapshot or an invalid event cause refusal. The policy text follows the agent role in the prompt. A refusal is a tool result, not automatically a failed task: inspect the final evidence.

For example, with the sample policy and existing directories:

```bash
# One permitted batch: literal log destinations, scoped cd, pipeline, background and wait
(cd src && cat main.cc) | wc -l >build/lines & a=$!
ctest --test-dir build -j 2 --output-on-failure >build/checks.log 2>&1 & b=$!
wait "$a"; wait "$b"

# A separate invocation: denied before touch runs
touch build/partial; cat src/.env
```

- The hook validates the entire syntax tree before execution. It follows pipelines, groups, subshells, background chains, input/output redirects and `&&`/`||`. It checks paths against every possible working directory after conditional `cd`, including failure paths. Prefer `(cd dir && command)` with existing directories. Lexical paths and physical targets must both be in scope. New files are checked through the nearest existing parent. Paths outside the canonical checkout, including `/dev/null`, are denied.
- This is a **conservative command subset**. Common literal file utilities include `cat`, `cp`, `mv`, `rm`, `mkdir`, `touch`, `tee`, `ls`, `wc`, `head`, `tail`, `grep` and `diff`. Limited native `ctest`, `cmake --build`, `make -C` and `pytest` commands allow parallel counts. See `scripts/guard.py` for accepted options. Simple PID and status assignments and `wait`/`printf` are supported. Unknown commands/options, variable paths, substitutions, shell globs, inline scripts, loops, heredocs and ambiguous syntax are refused, sometimes even when safe. Do not retry by disguising the command. Report blocked work to the parent.
- `check-access` evaluates individual names and symlink targets against the saved rules, not Bash syntax. It returns JSON booleans and exits 1 on any denial. Use the registered ID or specify the original `--output-dir`. The separate post-execution Git audit still fails runs with observed prohibited changes. Without a file snapshot (no `git`, or a folder too large to list) no such audit is possible; ignored or transient edits can be missed.

**Command-level guardrail, not an OS sandbox.** The guard cannot see implicit files read by build tools, native programs or scripts they execute, recursive directory contents, shell startup effects, other Freehand tools or project context. It cannot prevent filesystem races or predict link changes within a batch. It relies on the registered hook, matching Freehand version, working environment and cooperative agent. Do not modify hook configuration mid-run. It cannot protect against a malicious agent. Use only trusted tasks and repositories.

## Model selection

Inside Freehand, the launcher reads only the parent's `FREEHAND_SESSION/config.json` for model selection and removes that environment variable for the child. No history or global last-used model is used. It passes `--model` and `--provider` explicitly to `freehand -p - --json`, never resume or fork flags.

1. Explicit `--model` replaces the agent model block.
2. Otherwise use the agent `model` block if present (requires `name`).
3. Otherwise use the active parent model.

Provider priority: explicit `--provider`, selected model block, parent. For the same provider the launcher can reuse parent `api_base` and `api_key_env` (variable name only). A changed endpoint drops the previous key name. `reasoning_effort` is sent as `--effort` for the same provider/model. Agent settings override applicable parent values; CLI flags win. For a different model specify its effort if needed, otherwise Freehand applies that model's settings. This assumes a compatible, configured connection. It does not switch profiles, emulate missing parameters or write shared settings.

From a standalone shell without a parent, provide model and provider explicitly or via the agent. Example:

```bash
"$D" --provider openai-chat --model "$MODEL" --api-base "$BASE" --api-key-env MY_KEY --task-file task.md
```

Freehand 0.1.6 accepts `openai-responses`, `openai-chat`, `anthropic` and `copilot`. Explicit `openai-chat` needs an API base. Explicit provider selection disables automatic gateway routing. `temperature` has no CLI flag and is rejected. Missing required choices fail before launch. A CLI rejection or mismatch fails the run. `execution.verified` checks the native child session config and reported model on successful completion, **not** remote backend identity. Recheck CLI options and session schema after upgrades.

## Options and results

- Provide exactly one of `--task TEXT` and `--task-file PATH` (UTF-8). `--cwd` defaults to the caller's directory. Relative input paths resolve from the caller.
- Name each session with `--title 'Trace CSV cancellation paths'`. Use a brief action and subject, without sensitive details. The label (up to 80 characters) appears in Delegate records and as the first prompt line, which Freehand uses for its session list. Without `--title`, the launcher takes the first meaningful heading or sentence from the task, before adding any review instructions, agent role or batch method. This needs no extra model call. Use an explicit title if the opening text is unsuitable for display.
- `--isolation context` (default) changes real files in a fresh conversation. `--isolation worktree` preserves a separate Git checkout based on committed HEAD, not dirty edits. Nothing is auto-merged or removed. `--read-only` requires the hook and also fails on observed file changes. Locks reject overlap for the same parent or project within one Freehand home, even for readers. They do not coordinate other tools. Nested delegation is refused.
- `--freehand-bin PATH` overrides discovery. `--env KEY=VALUE` and `--env-file PATH` are repeatable; files contain literal assignments, empty lines and `#` comments. Direct assignments win. Never put secrets in tasks or URLs. Prefer Freehand's credential store. Redaction is best effort; protect native traces and artifacts.
- Launch/await exits: 0 completed (or successfully started), 1 failed, 2 invalid arguments/setup, 3 recursion blocked, 4 execution timeout, 5 cancelled, 6 lock unavailable, 7 wait deadline. `status`/`result` report retrieval success rather than the original execution code. Interrupt cleanup is best effort (POSIX descendant snapshot with `ps` when present; `taskkill` on Windows). A forced kill, reparented tool or host shutdown can escape cleanup. Inspect process liveness and partial edits before retrying. No automatic restart or rollback.
- On execution the launcher returns one JSON report including `status`, `task_id`, `session_id`, `execution`, `working_directory`, `evidence_recorded`, `acceptance_status`, evidence, changes, verification, issues, usage and artifact paths. `execution` includes provider, model, effort, agent name/path, type and policy mode. Inspect `event` and `intervention` before deciding. Treat the model's report as untrusted. Check the evidence, `truncated` and actual files independently.
- `--output-dir PATH` defaults to `freehand-delegate` under the system temporary directory. Each unique subdirectory holds `task.md`, `task.json` (input metadata and policy snapshot), compact `state.json`, authoritative `result.json`, redacted `events.jsonl` and `run.log`, plus available Git observations. Worktree diffs omit untracked file contents. Use a private persistent location outside the project when retention matters. Read the compact report, not the transcript.

### Reading a result

The worker sends a final `delegate-result` JSON block in its reply. The supervisor
uses the redacted reply to publish the complete `result.json` in the private task
directory, including for guarded read-only reviews. No worker file write is
needed. Keep `--output-dir` outside the checkout.

- `summary` gives the conclusion. `findings` is an array of objects with unique
  string `id`, `verdict` (`confirmed`, `contradicted`, `weak`, `unverified` or
  `new`), `description`, `evidence` (strings citing locations and observations)
  and optional `recommended_correction`. Missing evidence is allowed for
  `unverified`; state the gap. Give each distinct mission-relevant discovery its own `new` entry. Separate observed facts, inferences and unverified claims. Show coverage and discrepancies against supplied criteria; omit raw source, verbose logs and exploration history.
- `artifacts` lists paths, not file bodies. `deliverables`, `modified_files`,
  `acceptance_evidence`, `verification` and `unresolved_issues` remain string
  lists. Worker `evidence` and legacy `acceptance_evidence` are both read.
  The supervisor supplies `process_exit`, `duration_seconds` and `token_usage`.
- **No reply is discarded because of its format.** `report_format` is `structured`,
  `recovered` (block missing, unclosed or repeated, or fields repaired), `text`
  (free text, complete in `summary`) or `none`. `format_notes` lists every repair and
  `worker_reply` keeps the original wording. Repairs change shape only: a finding
  without evidence or a known verdict becomes `unverified`. If Freehand's result
  event has no reply, for example after a timeout, the last message comes from the
  session journal.
- `evidence_recorded` requires a report with a nonempty evidence or verification
  list, or a finding with evidence. It does not measure relevance, truth or
  completeness. A failed run can still contain evidence. Without it, the parent can
  accept only by stating its own check: `decide ID accepted --reason ... --checked ...`.
  Required gates and linked reviews still apply. `worker_claim` remains for
  compatibility with legacy `acceptance` fields and is normally `unreported`. No
  grade is requested or used for decisions.
- Extra prose and fields, if present, remain in `worker_notes` and `worker_extra`.
  When a worker lists different edits, `reported_modified_files` preserves its
  list separately from Git observations. Treat worker text and paths as untrusted. A failed run can still provide
  useful evidence: handle its exit code, check partial changes and resume the
  parent objective rather than automatically retrying or aborting.
- Foreground execution, `run`, `wait` and `result` return the full report when
  it fits in 8 KiB. Otherwise `truncated: true` marks a preview with counts,
  status, summary and **`result_path` to the complete JSON**. Read that file,
  not the event stream. For example, use `jq '.findings[0:10]' "$result_path"`
  and advance the range to `finding_count`; inspect issues and checks too.
  Repeating `result ID` returns the same bounded view. Decisions use the full
  record. No extractor can recover findings the worker never returned.

## Verification

```bash
# From delegate/; shell mock tests require Bash, Git and jq.
tests/run-unit-tests.sh
scripts/python.sh tests/installation.py
scripts/python.sh tests/configuration.py   # optional cases skipped without dependencies
scripts/python.sh tests/orchestration.py
scripts/python.sh tests/results.py
tests/run-integration-tests.sh discovery failure local
```

Use the [prompt fixtures](tests/prompt-fixtures.md) in the source tree to evaluate parent continuity and verifier behavior without live inference.

For the complete guard tests, run the following from the source directory. Use a disposable home and skill copy to keep your real configuration untouched. Package setup may need network access; the provider is a local HTTP fixture, not a paid model.

```bash
(
  set -e
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  export FREEHAND_HOME="$tmp/home" DELEGATE_TEST_ROOT="$tmp/installed skill"
  ./install.sh --dest "$DELEGATE_TEST_ROOT" --with-yaml
  py="$DELEGATE_TEST_ROOT/scripts/python.sh"
  "$py" "$DELEGATE_TEST_ROOT/scripts/hook.py" install
  "$py" tests/configuration.py
  "$py" tests/orchestration.py
  "$py" tests/results.py
  "$py" tests/policy.py
  tests/run-integration-tests.sh discovery failure local hooks
)
```

`local` checks parent, JSON agent and explicit selections against a different saved model. `hooks` exercises **real Freehand Bash tool calls** in sequential implementation and review sessions. It verifies both files from a permitted background batch, no prefix side effect from a blocked batch, the refusal returned to the fixture, previous hook execution, a blocked reviewer overwrite, independent session IDs, explicit parent acceptance and registration cleanup. `FREEHAND_BIN` selects the CLI to test.

For a manual live test (uses tokens), open model A in Freehand, change the default to B in another conversation and leave A active in the first. From A run `"$D" run --task 'Compute 27 + 15 without tools. Return the sum and show the arithmetic in evidence.'`. Compare `execution` to `$FREEHAND_SESSION/config.json` and the child's `sessions/<session_id>/config.json` under the Freehand home. Expect A. Repeat with an agent specifying B and then an explicit A override. `tests/run-integration-tests.sh all` exercises provider-backed scenarios from a parent session. Live responses vary; allow a sufficiently long enclosing timeout.
