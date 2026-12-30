---
name: delegate
description: Fork a fresh session that does the intermediate work and returns only the result. Use when that shortens the path to the goal, such as running a batch of commands, searching many files or logs, processing repetitive input, diagnosing a failure, completing a self-contained piece of work or getting an independent check.
---

# Delegate

`ask` hands a request to a fresh session and prints only its reply. Commands, logs and dead ends stay there. This page is all you need.

```bash
D=/absolute/path/of/this/skill/scripts/delegate.sh
"$D" ask --cwd /absolute/project <<'EOF'
Run the full test suite and find out why it fails.
For each distinct cause give the failing tests, the first relevant error and file:line.
EOF
```

**Fork when it shortens the path to your goal:** you need an outcome, and the steps to get it would only fill your context. Work directly when a few commands will do, when you need to see the steps anyway, or when explaining the task costs as much as doing it. What to ask, how often and in what order is your choice.

**You hold the goal.** Keep the plan and the decisions here. A finished fork is a step, not the end: continue until everything the user asked for is done.

**Prefer to collect.** Most forks should answer something: find, run, measure, compare, check. Hand over a change when it is one self-contained piece; say what to build, what may change and how to tell that it works.

**Ask for exactly what you need next.** The fresh session knows nothing about this conversation. Give it the goal, the paths, the facts and earlier decisions it depends on, and what the reply must contain.

**Use the result and move on.** Don't reread the sources or redo the work. A reply is a report, not proof: confirm the one or two facts a decision depends on, especially that something is missing. The last lines show whether it completed and which files changed.

**Get a second opinion on work that matters.** Before finishing, ask a fork to compare the result with the original request by using it: what is missing, broken or could lose data? Give it the request, not your own conclusion. Fix or report what it finds.

**Long work:** set the Bash tool's `timeout_s` high, such as 7200. Requests run one at a time; a second one waits. If the call is interrupted, the session keeps going: use `"$D" list`, then `"$D" wait ID`, instead of asking again.

Options when needed: `--task-file FILE`, `--model NAME`, `--read-only` (enforced; it can only read text files in the project), `--agent FILE`.
