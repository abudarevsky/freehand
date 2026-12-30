#!/usr/bin/env bash
# Unit tests for delegate.sh using a mocked Freehand executable.
# Usage: tests/run-unit-tests.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
DELEGATE="$SKILL/scripts/delegate.sh"
MOCK="$HERE/mock/freehand-mock.sh"
PASS=0
FAIL=0

check() { # $1 name, $2 condition-exit-code (0 = ok)
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "ok   - $name"; PASS=$((PASS + 1))
  else
    echo "FAIL - $name"; FAIL=$((FAIL + 1))
  fi
}

WORK="$(mktemp -d)"
export FREEHAND_HOME="$WORK/freehand-home"
export FREEHAND_SESSION="$WORK/sessions/test-parent"
mkdir -p "$FREEHAND_SESSION"
printf '%s\n' '{"provider":"openai-responses","model":"parent-model","reasoning_effort":"high"}' >"$FREEHAND_SESSION/config.json"
trap 'rm -rf "$WORK"' EXIT
export FREEHAND_BIN="$MOCK"

run() { # runs delegate with mock; sets RC, STDOUT_FILE
  # shellcheck disable=SC2068
  "$DELEGATE" --freehand-bin "$MOCK" --output-dir "$WORK/out" "$@" \
    >"$WORK/stdout.json" 2>"$WORK/stderr.log"
  RC=$?
}

# 1. inline task, happy path
run --task "hello world task" --cwd "$WORK" --timeout 30
check "sync prints exactly one object" jq -se 'length == 1 and .[0].status == "completed"' "$WORK/stdout.json"
check "inline task exits 0" test "$RC" -eq 0
latest_result() { ls -t "$WORK"/out/*/result.json 2>/dev/null | head -1; }
RESULT="$(latest_result)"
check "result.json exists" test -s "$RESULT"
check "status completed" bash -c "grep -q '\"status\": \"completed\"' '$RESULT'"
check "session id captured" bash -c "grep -q '\"session_id\": \"mock-' '$RESULT'"
check "token usage extracted" bash -c "grep -q '\"input\": 100' '$RESULT'"
check "summary from report" bash -c "grep -q 'mock completed' '$RESULT'"
check "evidence without worker grade" jq -e '.evidence_recorded and .worker_claim == "unreported" and .acceptance_status == "unverified"' "$RESULT"
check "deliverables extracted" bash -c "grep -q 'mock deliverable' '$RESULT'"
check "events.jsonl kept" test -s "$WORK"/out/*/events.jsonl
check "run.log kept" test -f "$WORK"/out/*/run.log
check "task.md kept with contract" bash -c "grep -q 'delegate-result' '$WORK'/out/*/task.md"

# 2. task file
printf '# Task\nDo the thing.\n' > "$WORK/task.md"
run --task-file "$WORK/task.md" --cwd "$WORK" --timeout 30
check "task file exits 0" test "$RC" -eq 0
check "task body in task.md artifact" bash -c "grep -q 'Do the thing.' '$WORK'/out/*/task.md"

# 3. model/provider passthrough
run --task "MOCK_ARGS test" --cwd "$WORK" --timeout 30 --model test-model --provider openai-chat --api-base http://x/v1
check "model passthrough in summary" bash -c "grep -q 'model=test-model' '$WORK'/out/*/events.jsonl"

# 4. failure handling
run --task "MOCK_FAIL task" --cwd "$WORK" --timeout 30
check "failed task exits 1" test "$RC" -eq 1
RESULT_FAIL="$(latest_result)"
check "failed status reported" bash -c "grep -q '\"status\": \"failed\"' '$RESULT_FAIL'"
check "process_exit recorded" bash -c "grep -q '\"process_exit\": 1' '$RESULT_FAIL'"

# 5. timeout + cancellation of the child
run --task "MOCK_SLEEP now" --cwd "$WORK" --timeout 3
check "timeout exits 4" test "$RC" -eq 4
RESULT_TO="$(latest_result)"
check "timeout status reported" bash -c "grep -q '\"status\": \"timed_out\"' '$RESULT_TO'"
# A killed orphan can linger as a zombie until init reaps it; only a live process is a leak.
check "no mock sleep left" bash -c "! ps -o stat= -p $(cat "$WORK/sleep.pid") | grep -qv '^Z'"

# 6. recursion prevention
run --task "nested?" --cwd "$WORK" --timeout 30
# the run itself is fine (depth 0); simulate being inside a delegated session:
export FREEHAND_DELEGATE_DEPTH=1
run --task "nested?" --cwd "$WORK" --timeout 30
check "nested delegation blocked (exit 3)" test "$RC" -eq 3
unset FREEHAND_DELEGATE_DEPTH
run --task "MOCK_DEPTH" --cwd "$WORK" --timeout 30
check "single-level delegation succeeds" test "$RC" -eq 0

check "depth incremented and parent session removed" grep -qx 1:none "$WORK/depth.txt"

# 7. argument validation
run --cwd "$WORK" --timeout 30            # no task
check "missing task exits 2" test "$RC" -eq 2
run --task "x" --task-file "$WORK/task.md" --cwd "$WORK"
check "mutually exclusive task args exit 2" test "$RC" -eq 2
run --task "x" --cwd "$WORK" --isolation bogus
check "bad isolation exits 2" test "$RC" -eq 2
run --task "x" --cwd "$WORK/nonexistent-dir"
check "bad cwd exits 2" test "$RC" -eq 2

# 8. worktree isolation with a real temp repo
REPO="$WORK/repo"
mkdir -p "$REPO"
git -C "$REPO" init -q
git -C "$REPO" -c user.email=t@t -c user.name=t commit -q --allow-empty -m init
printf 'line\n' > "$REPO/file.txt"
git -C "$REPO" add file.txt
git -C "$REPO" -c user.email=t@t -c user.name=t commit -q -m first
run --task "worktree task" --cwd "$REPO" --isolation worktree --timeout 30
check "worktree run exits 0" test "$RC" -eq 0
check "worktree path reported" bash -c "grep -q 'worktrees' '$WORK'/out/*/result.json"
check "worktree branch reported" bash -c "grep -q 'delegate/' '$WORK'/out/*/result.json"
WT="$(ls -d "$WORK"/out/worktrees/delegate-* 2>/dev/null | head -1)"
check "worktree preserved on disk" test -d "$WT"
check "changes.diff produced" bash -c "ls "$WORK"/out/*/changes.diff" >/dev/null 2>&1
check "main repo untouched" bash -c "[ -z \"\$(git -C '$REPO' status --porcelain)\" ]"
check "worktree registration removed-safe" git -C "$REPO" worktree list >/dev/null 2>&1

# 9. task text with shell metacharacters is never executed
run --task 'echo \$(touch "$WORK/PWNED"); rm -rf /; `id`' --cwd "$WORK" --timeout 30
check "no shell injection from task text" test ! -e "$WORK/PWNED"

# 10. Compare actual edits against a dirty tree, including nested untracked files.
printf 'dirty\n' >> "$REPO/file.txt"
run --task "MOCK_EDIT" --cwd "$REPO"
check "changed dirty and new files detected" jq -e '.modified_files == ["file.txt", "new dir/one.txt"]' "$WORK/stdout.json"
check "modified files list preserved" grep -Fx file.txt "$(dirname "$(latest_result)")/modified-files.txt"
run --task "MOCK_EDIT" --cwd "$REPO" --isolation worktree
check "worktree diff contains changes" grep -q '^+changed' "$(jq -r '.isolation.changes_diff' "$WORK/stdout.json")"
check "dirty parent preserved" grep -qx dirty "$REPO/file.txt"
check "dirty edits not copied" test "$(wc -l < "$(jq -r .working_directory "$WORK/stdout.json")/file.txt")" -eq 2

for mode in NO_RESULT MALFORMED LIMIT; do
  run --task "MOCK_$mode" --cwd "$WORK"
  check "invalid or incomplete run $mode exits 1" test "$RC" -eq 1
  check "invalid or incomplete run $mode not successful" jq -e '.status == "failed" and .worker_claim == "unreported"' "$WORK/stdout.json"
done
run --task MOCK_BAD_REPORT --cwd "$WORK"
check "bad report separate from process failure" jq -e '.status == "completed" and .worker_claim == "unreported" and .token_usage.input == null' "$WORK/stdout.json"
run --task MOCK_PARTIAL --cwd "$WORK"
check "partial findings with blocker" jq -e '.status == "completed" and .evidence_recorded and (.unresolved_issues | length == 1) and (.acceptance_evidence | length == 1)' "$WORK/stdout.json"
run --task MOCK_SECRET --cwd "$WORK" --env MOCK_SECRET=private-credential-example
check "credential redacted from result" jq -e '.summary == "[REDACTED]"' "$WORK/stdout.json"
check "credential absent from artifacts" bash -c "! grep -R -F private-credential-example '$WORK/out'"
run --task 'literal $(touch PWNED)' --cwd "$WORK" --output-dir "$WORK/artifacts with \"quotes\""
check "output paths safely quoted" jq -e '.status == "completed"' "$WORK/stdout.json"
check "no interpolation" test ! -f "$WORK/PWNED"
run --task 'empty' --cwd "$WORK" --env BROKEN
check "invalid environment rejected" test "$RC" -eq 2
run --task '   ' --cwd "$WORK"
check "blank task rejected" test "$RC" -eq 2

echo
echo "unit tests: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
