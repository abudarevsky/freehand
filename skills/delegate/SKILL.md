---
name: delegate
description: Fork a fresh session that does the intermediate work and returns only the answer. Use when that shortens the path to the goal, such as running a batch of commands, searching many files or logs, processing repetitive input, diagnosing a failure or getting an independent check.
---

# Delegate

`ask` runs your request in a fresh session and prints only its answer. Commands, logs and dead ends stay there.

```bash
D=/absolute/path/of/this/skill/scripts/delegate.sh
"$D" ask --cwd /absolute/project <<'EOF'
Run the full test suite and find out why it fails.
For each distinct cause give the failing tests, the first relevant error and file:line.
EOF
```

**Fork when it shortens the path to your goal:** you need an outcome, and the steps to get it would only fill your context. Work directly when a few commands will do, when you need to see the steps anyway, or when explaining the task costs as much as doing it. What to ask, how often and in what order is your choice.

**Collect rather than update.** Use forks to find, run, measure, compare and check. Keep the plan, decisions and edits here, where the context is. Hand over a change only when it is self-contained and easy to check, and say explicitly what may change.

**Ask for exactly what you need next.** The fresh session knows nothing about this conversation. Give it the goal, the paths, the facts it depends on and what the answer must contain. For an independent check, leave out your own conclusion.

**Use the answer and move on.** It is a report, not proof: confirm the one or two facts a decision depends on, especially that something is missing, and don't repeat the work. The last lines show whether it completed and which files changed.

**Long work:** set the Bash tool's `timeout_s` high, such as 7200. Requests run one at a time; a second one waits. If the call is interrupted, the session keeps going: use `"$D" list`, then `"$D" wait ID`, instead of asking again.

Options when needed: `--task-file FILE`, `--model NAME`, `--read-only` (guarded; it can only read text files in the project), `--agent FILE`. For tracked implementation with acceptance checks, see the [README](README.md).
