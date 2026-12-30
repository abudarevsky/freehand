---
name: delegate-parallel
description: Use when several independent read-only tasks with the same proven contract are each long to run and short to review, such as searching separate modules, checking extracted chapters against their source text or reviewing one frozen snapshot from different angles, and the user has declared parallel inference capacity. Not for work that follows a shared master plan.
---

# Pilot, then fan out

Sequential [delegate](../delegate/SKILL.md) is the default, and its rules on task
contracts, evidence, review and parent decisions apply here unchanged. Running
workers in parallel only overlaps their running time: the parent still reviews
reports one by one.

## Stay sequential unless every check passes

State in one line why each holds. If you cannot, use `delegate`.

1. **No master plan.** The items do not execute steps of a common plan. Plan-driven
   work runs sequentially through `delegate`, so each result can steer the next step.
2. **Independent.** No item needs another's output, and no result would change how
   the others are briefed.
3. **Known in advance.** Every contract and its acceptance criteria can be written now.
4. **Read-only.** No edits, builds, tests or shared mutable resources. Workers can only
   read text files inside the checkout with `cat`, `head`, `grep` and similar. They
   cannot run scripts or PDF/OCR tools, read `/tmp` or write result files. To extract
   chapters **into files**, run `delegate` sequentially; then checking each finished
   chapter against text saved in the checkout can fan out.
5. **Cheap to review.** Each report is judged on its own, without reconciling
   overlapping claims.
6. **Capacity.** The user declared it, and each worker keeps the model, effort and
   context it would get alone.
7. **Worth it.** Running time clearly exceeds review time.

## Enable

The user, not the model, declares capacity, from 1 (off, the default) to 8:

- **Globally:** export `DELEGATE_MAX_PARALLEL=2` in the environment that starts Freehand.
- **At installation:** `DELEGATE_MAX_PARALLEL=2 npx github:abudarevsky/freehand` saves it to
  `${FREEHAND_HOME:-$HOME/.freehand}/delegate/parallel.json` as `{"max_parallel": 2}`.

The variable overrides the file. Do not set or raise either yourself. A
server that accepts concurrent requests may only queue them, or give each less
context. The `pre_bash` guard from [delegate installation](../delegate/README.md)
is required; if a launch reports it missing, tell the user before doing the work another way.

## Run

1. **Pilot** one item with `delegate.sh run --read-only`. Review it. Fix the contract
   and repeat until the result is right, then record `decide ID accepted`.
2. **Fan out** the remaining items, one task file each, in a single call. Resolve
   `../delegate/scripts/delegate.sh` from the absolute path of this file and set the
   enclosing tool timeout above `--wait-timeout`:

   ```bash
   /absolute/skills/delegate/scripts/delegate.sh fan-out --pilot PILOT_ID \
     --cwd /absolute/project --wait-timeout 7200 \
     --task-file /absolute/chapter-02.md --task-file /absolute/chapter-03.md
   ```

3. **Review each** report against the same criteria (`result ID`), then `decide` it.
   Do not merge claims across reports before each one stands on its own.

The call returns once: `completed`, `stopped` or `wait_deadline` (exit 7). A failed
run, a report without evidence or an `intervention` stops new launches; running
workers finish, and `not_started` lists the rest. Go back to sequential work, fix
the contract and pilot again. At `wait_deadline` running workers continue but queued
items will not start: `wait` or `cancel` each running ID, then decide whether to
relaunch the rest.
