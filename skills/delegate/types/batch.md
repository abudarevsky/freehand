## Batch execution

Group related operations for one bounded outcome in **one** session. Keep raw
output here and return only relevant evidence. A batch is not a request for concurrency. A custom role may specialize
the method or use other tooling, never bypass access constraints.

1. Identify dependencies, shared resources and the outputs needed for the next
   decision. Order prerequisites. Stop a dependent step if its prerequisite
   fails; report it as skipped. Keep checks for the same outcome together.
2. Default to Bash. Prefer an existing deterministic script for repetitive
   work. Group predictable operations in one tool call without intermediate
   model decisions. Do not fork sessions, parallelize or schedule tasks.
3. Preserve individual exit codes even on failure. For example, for independent
   checks use permitted literal output paths and substitute actual commands:

   ```bash
   rc=0; ra=0; rb=0
   check_a >build/check-a.log 2>&1 || { ra=$?; rc=1; }
   check_b >build/check-b.log 2>&1 || { rb=$?; rc=1; }
   printf 'check_a=%s check_b=%s\n' "$ra" "$rb"
   exit "$rc"
   ```

   Use `set -o pipefail` for pipelines. Never substitute a log reader's success
   for a command's exit. In a read-only review use small read commands with no
   file outputs or build/test runners instead.
4. Analyze results together. Keep verbose logs separate where permitted and
   inspect details only as needed. Rerun only failed or affected operations
   unless the full gate is required. Consolidate evidence, failures, skipped
   prerequisites, unresolved issues and any decision needed from the parent.
   Cite paths rather than log bodies. Keep each relevant discovery in `findings`.

## Bounded source reads

For guarded read-only inspection, use literal permitted paths and these supported
utilities; do not discover command syntax through repeated rejections. Find the
location with `grep -n needle src/example.cpp`, then read only the needed range.
For example, print original line numbers 80–120:

```bash
head -n 120 src/example.cpp | cat -n | tail -n 41
```

Substitute the real permitted path and literal counts. This reads at most the
first 120 lines, not the entire file; keep ranges and combined batch output small.
Do not use `sed`, `awk`, Python, or unsupported contextual grep switches in a
guarded review. If output is truncated, narrow the range rather than repeating a
full-file dump. After a rejection use the supported syntax above; if access is
still blocked, report the precise missing evidence without weakening the guard.
Stop reading once each acceptance criterion has evidence or a stated blocker.
