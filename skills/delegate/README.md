# Freehand `delegate`

Fork a fresh Freehand session when that shortens the path to the goal. It does the intermediate work and returns only the result; the parent keeps the goal, the plan and the decisions. No phases, criteria, report format or approval records are imposed. [SKILL.md](SKILL.md) is everything the model needs; this file is for people.

## Use

```bash
D="${FREEHAND_HOME:-$HOME/.freehand}/skills/delegate/scripts/delegate.sh"
"$D" ask --cwd /path/to/project 'Which tests fail, and what is the first error of each?'
"$D" ask --cwd /path/to/project < request.md      # longer requests; or --task-file request.md
"$D" list                                         # this parent's sessions
"$D" wait ID                                      # continue waiting after an interruption
"$D" result ID                                    # print a finished answer again
"$D" cancel ID
```

- **The reply is the answer**, printed exactly as written, followed by a status line, any problem and the files that changed. Nothing is parsed, so nothing is lost to formatting. Replies over 20,000 characters are cut with a notice; `answer.md` has all of it.
- **Work is detached.** An interrupted call loses nothing: `list`, then `wait ID`. Reaching `--wait-timeout` does not stop the session; `--timeout` does.
- **One at a time.** A second `ask` from the same parent or in the same project waits for the first. This suits local inference.
- **Failures are visible.** A failed, stopped or empty session is marked `NOT COMPLETED`, together with whatever it managed to say.
- Forks are told to change project files only when asked to. This is an instruction, not a lock. Changes to files Git doesn't ignore are listed afterwards, also in folders without a repository. Use `--read-only` to enforce it.
- Forks cannot fork. There are no automatic retries or rollbacks: after a failure, check the listed files first.
- Exit codes: 0 completed, 1 failed, 2 invalid request or setup, 3 nested fork refused, 4 stopped by `--timeout`, 5 cancelled, 6 still busy at the wait deadline, 7 still running.

Options: `--title` (otherwise taken from the first meaningful line), `--read-only`, `--agent`, `--model`, `--provider`, `--effort`, `--api-base`, `--api-key-env`, `--env KEY=VALUE`, `--env-file`, `--freehand-bin`, `--output-dir`.

Each session's request, answer, redacted event log and `result.json` are kept in `freehand-delegate` under the system temporary directory, or under `--output-dir`. Requests are stored on disk and sent to the configured provider, so never put secrets in them. Redaction is best effort.

### Overlapping read-only requests

If your inference really can serve several requests at once, declare how many, from 1 (default) to 8. Up to that many `--read-only` requests may then overlap; everything else still runs alone. A server that accepts concurrent requests may only queue them or give each less context.

```bash
export DELEGATE_MAX_PARALLEL=2                           # in the environment that starts Freehand
DELEGATE_MAX_PARALLEL=2 npx github:abudarevsky/freehand  # or save it at installation
```

## Install

With Node 16+ (Python and Freehand are still required):

```bash
npx github:abudarevsky/freehand --check     # probe only
npx github:abudarevsky/freehand             # install both skills and the delegate guard
npx github:abudarevsky/freehand --upgrade   # replace an installed copy, keeping a backup
```

Or run `./install.sh` from the `delegate/` source directory, with the same options plus `--project PATH` (that project's `.freehand/skills`), `--dest PATH` (delegate only, exact destination) and `--with-yaml`.

Default and project installs include `delegate` and [build-foundation](../build-foundation/README.md) as siblings under the respective `skills/` directory. The default root is `${FREEHAND_HOME:-$HOME/.freehand}/skills`. Only `delegate` has a runtime or guard. Check `freehand skills`, then open a fresh conversation. Without `--upgrade` an installed skill is never overwritten. An upgrade refuses to start while a session is running, moves the old copy to `${FREEHAND_HOME:-$HOME/.freehand}/delegate/backups/`, and also retires `delegate-parallel` from earlier versions, which is no longer needed.

A default installation registers the `pre_bash` guard in your Freehand `config.json` and may download `bashlex` for it. The guard does nothing in ordinary sessions. `--no-hook` skips it; then `--read-only` and agent `permissions` refuse to run. `--project` and `--dest` copies never change your user-wide registration.

### Python and tools

- Requires a working Freehand CLI with headless JSON and Python 3.9+. The installer checks `freehand --help`, looks for the CLI's actual Python entry point or adjacent virtual environment, and validates `import freehand.cli`. It preserves the interpreter's virtual-environment path. It does not import Freehand internals to run tasks or modify the Freehand environment.
- Frozen desktop bundles may expose no usable Python. The Bash bootstrap checks for a usable interpreter, skipping broken PATH shims; a standalone Python works. Set `FREEHAND_BIN` and/or `DELEGATE_PYTHON` to absolute executable paths to override discovery. The installer records executable paths only in `scripts/.runtime/`, not credentials. Run setup again if tools move. Do not copy `.runtime` between machines.
- Bash is convenient, not required by the Python launcher. Without Bash, run `python3 -EsB install.py --check` and `python3 -EsB install.py` (Windows: `py -3 ...`). Invoke `scripts/delegate.py` with the Python printed at installation. Freehand itself may require Bash for tools. Git is optional except for path policies and change detection.
- **No Ruby required.** Parsing JSON agents and policies uses only the Python standard library. Policy enforcement additionally needs Git and the Bash hook below. Markdown agents and YAML policies need PyYAML. `--with-yaml` checks for it first; if missing, it uses `uv` or the selected Python's `pip` to install a PyYAML 6 wheel under this skill's `scripts/.runtime/packages`, not into Freehand. This opt-in step can contact the package index. With a populated uv cache, `UV_OFFLINE=1 ./install.sh --with-yaml` works offline. Without a package installer, use JSON or select a Python already providing PyYAML.

## Read-only requests, roles and path rules

`--read-only` allows literal inspection commands such as `cat`, `grep` and `diff` inside the project, and refuses writes, redirects, scripts, builds and tests. The run also fails if files changed. Without the registered guard it does not start.

`--agent` adds a reusable role. Only `name` and `prompt` are required:

```json
{
  "name": "reviewer",
  "permissions": "policies/testing.json",
  "prompt": "Challenge claims against source. Seek counterexamples and omissions. Do not modify the checkout."
}
```

An optional `model` object, for example `{"provider":"openai-responses","name":"MODEL","effort":"high"}`, replaces the parent's model. The same role can be Markdown with YAML front matter (needs `--with-yaml`); its body is the prompt. Unsupported fields, duplicate keys, YAML tags, aliases and merges are rejected.

`permissions` names a file, relative to the role, that limits which project files the fork may touch:

```json
{
  "include": ["src/**", "tests/**", "build/**"],
  "exclude": ["**/.env*", "**/secrets/**", "**/credentials.json"]
}
```

Patterns are positive `.gitignore` patterns relative to the project root. Omitting `include` permits everything; `[]` permits nothing. Exclusions always win. To see what a finished run was allowed to touch: `"$D" check-access ID src/input.txt tests/.env`.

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

### What Freehand and the hook check

- With `include` or `exclude` rules, commands that reach into directories (`grep -r`, `rg`, `diff`, `cp -r`, `mv`, `rm -r`) are allowed only if **every file inside** is permitted. Directory links and trees over 20000 files are refused.
- `exclude` ignores letter case, so `.ENV` cannot open `.env` on macOS or Windows. `include` stays case-sensitive.
- Guarded utilities and redirects cannot write to the delegate skill directories. Build and test runners execute arbitrary code, so this does not contain them.
- A quoted `grep`/`rg` search pattern may contain regex characters. Paths still must be literal.

Verified against Freehand 0.1.6 `hooks.py` (`configured`, `attach`, `run_event`), `ui.run_headless` and `runtime/agent.py:tool_bash`. `pre_bash` accepts shell commands or objects like `{"command":"...","timeout_s":10}`. Freehand runs the hooks in order, in the session working directory, with a JSON stdin event:

```json
{"event":"pre_bash","session":"session-id","cwd":"/absolute/project","command":"cat src/input.txt"}
```

A nonzero exit prevents Bash execution and returns stderr (or stdout, truncated to 1000 characters) to the agent. The first refusal wins; subsequent hooks do not run. A timeout or launch error also blocks. The default Freehand hook timeout is 15 seconds. Hooks inherit the Freehand process environment, not the filtered Bash tool environment. The authoritative session ID and working directory come from the event.

The launcher checks registration, snapshots the policy into the task's private `policy.json`, and supplies its absolute path, canonical checkout root and digest via `DELEGATE_ACCESS_POLICY`, `DELEGATE_PROJECT_ROOT` and `DELEGATE_POLICY_SHA256` **only to the child**. These variables belong to this harness, not Freehand. The launcher clears stale values, including `--env` overrides. No policy rules, project roots or session IDs are saved in shared settings. The shell entry does nothing for ordinary sessions without markers. Missing/incomplete markers in a partially configured environment, an altered snapshot or an invalid event cause refusal. The policy text follows the agent role in the prompt. A refusal is a tool result, not automatically a failed task: inspect the final evidence.

For example, with the sample policy and existing directories:

```bash
# One permitted batch: literal log destinations, scoped cd, pipeline, background and wait
(cd src && cat input.txt) | wc -l >build/lines & a=$!
wc -l tests/expected.txt >build/checks.log 2>&1 & b=$!
wait "$a"; wait "$b"

# A separate invocation: denied before touch runs
touch build/partial; cat src/.env
```

- The hook validates the entire syntax tree before execution. It follows pipelines, groups, subshells, background chains, input/output redirects and `&&`/`||`. It checks paths against every possible working directory after conditional `cd`, including failure paths. Prefer `(cd dir && command)` with existing directories. Lexical paths and physical targets must both be in scope. New files are checked through the nearest existing parent. Paths outside the canonical checkout, including `/dev/null`, are denied.
- This is a **conservative command subset**. Common literal file utilities include `cat`, `cp`, `mv`, `rm`, `mkdir`, `touch`, `tee`, `ls`, `wc`, `head`, `tail`, `grep` and `diff`. Limited native `ctest`, `cmake --build`, `make -C` and `pytest` commands allow parallel counts. See `scripts/guard.py` for accepted options. Simple PID and status assignments and `wait`/`printf` are supported. Unknown commands/options, variable paths, substitutions, shell globs, inline scripts, loops, heredocs and ambiguous syntax are refused, sometimes even when safe. Do not retry by disguising the command. Report blocked work to the parent.
- `check-access` evaluates individual names and symlink targets against the saved rules, not Bash syntax. It returns JSON booleans and exits 1 on any denial. The separate check after the run still fails it with observed prohibited changes. Without a file snapshot (no `git`, or a folder too large to list) no such audit is possible; ignored or transient edits can be missed.

**Command-level guardrail, not an OS sandbox.** The guard cannot see implicit files read by build tools, native programs or scripts they execute, recursive directory contents, shell startup effects, other Freehand tools or project context. It cannot prevent filesystem races or predict link changes within a batch. It relies on the registered hook, matching Freehand version, working environment and cooperative agent. Do not modify hook configuration mid-run. It cannot protect against a malicious agent. Use only trusted tasks and repositories.

## Model selection

Inside Freehand, the launcher reads only the parent's `FREEHAND_SESSION/config.json` for model selection and removes that environment variable for the child. No history or global last-used model is used. It passes `--model` and `--provider` explicitly to `freehand -p - --json`, never resume or fork flags.

1. Explicit `--model` replaces the agent model block.
2. Otherwise use the agent `model` block if present (requires `name`).
3. Otherwise use the active parent model.

Provider priority: explicit `--provider`, selected model block, parent. For the same provider the launcher can reuse parent `api_base` and `api_key_env` (variable name only). A changed endpoint drops the previous key name. `reasoning_effort` is sent as `--effort` for the same provider/model. Agent settings override applicable parent values; CLI flags win. For a different model specify its effort if needed, otherwise Freehand applies that model's settings. This assumes a compatible, configured connection. It does not switch profiles, emulate missing parameters or write shared settings.

From a standalone shell without a parent, provide model and provider explicitly or via the agent. Example:

```bash
"$D" ask --provider openai-chat --model "$MODEL" --api-base "$BASE" --api-key-env MY_KEY --task-file task.md
```

Freehand 0.1.6 accepts `openai-responses`, `openai-chat`, `anthropic` and `copilot`. Explicit `openai-chat` needs an API base. Explicit provider selection disables automatic gateway routing. `temperature` has no CLI flag and is rejected. Missing required choices fail before launch. A CLI rejection or mismatch fails the run. `execution.verified` checks the native child session config and reported model on successful completion, **not** remote backend identity. Recheck CLI options and session schema after upgrades.

## Tests

```bash
# From delegate/. They need Bash, Git and jq; only the last one runs Freehand. None use a provider.
for t in installation configuration sessions policy; do scripts/python.sh tests/$t.py; done
tests/run-integration-tests.sh discovery failure local   # real Freehand CLI, local HTTP fixture
```

Guard tests need the parser: run them from a copy whose `scripts/hook.py install` was run with a disposable `FREEHAND_HOME`, and set `DELEGATE_TEST_ROOT` to that copy. `tests/run-integration-tests.sh all` also uses your configured provider.
