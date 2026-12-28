#!/usr/bin/env bash
# Mock of the Freehand headless CLI, for unit-testing delegate.sh.
# Mimics: freehand -p - --json [--model M] [--provider P] ...
if [ "${1:-}" = --help ]; then
  echo 'freehand --print --json --model --effort --provider'
  exit 0
fi
# Behaviour knobs (via task text or env, for tests only):
#   task contains "MOCK_SLEEP"  -> sleep a long time (tests timeout/kill)
#   task contains "MOCK_FAIL"   -> emit result status "error", exit 1
#   task contains "MOCK_ARGS"   -> echo received args/flags into the summary
set -u
JSON=0
MODEL=""
PROVIDER=""
EFFORT=""
BASE=""
KEY=""
while [ $# -gt 0 ]; do
  case "$1" in
    -p|--print) [ $# -ge 2 ] || exit 2; TASK="$2"; shift 2 ;;
    --json) JSON=1; shift ;;
    --model) MODEL="$2"; shift 2 ;;
    --provider) PROVIDER="$2"; shift 2 ;;
    --api-base) BASE="$2"; shift 2 ;;
    --api-key-env) KEY="$2"; shift 2 ;;
    --effort) EFFORT="$2"; shift 2 ;;
    *) shift ;;
  esac
done
: "${TASK:--}"
[ "$TASK" = "-" ] && TASK="$(cat)"
SID="mock-$(date +%Y%m%d-%H%M%S)-$$"
# Record what actually arrived, independently of delegate's metadata.
mkdir -p "$FREEHAND_HOME/sessions/$SID"
jq -n --arg m "${MOCK_SELECTED_MODEL:-$MODEL}" --arg p "$PROVIDER" --arg e "$EFFORT" --arg url "$BASE" --arg key "$KEY" \
  '{model:$m,provider:$p,reasoning_effort:$e,api_base:$url,api_key_env:$key}' >"$FREEHAND_HOME/sessions/$SID/config.json"
if [ "$JSON" -eq 1 ]; then
  printf '{"type": "session", "schema": 1, "id": "%s", "path": "/tmp/%s", "version": "0.0.0-mock", "resumed": false}\n' "$SID" "$SID"
  printf '{"type": "model_call", "turn": 1}\n'
fi
if printf '%s' "$TASK" | grep -q MOCK_SLEEP; then
  sleep 300 &
  echo $! > "$PWD/sleep.pid"
  wait $!
  exit 141
fi
if printf '%s' "$TASK" | grep -q MOCK_FAIL; then
  if [ "$JSON" -eq 1 ]; then
    printf '{"type": "result", "status": "error", "summary": "mock failure", "session": "/tmp/%s", "model": null, "usage": {"model_calls": 1, "tool_calls": 0, "input_tokens": null, "cached_tokens": null, "cache_write_tokens": null, "output_tokens": null, "cost_usd": null}}\n' "$SID"
  fi
  echo "mock failure" >&2
  exit 1
fi
if [ -n "${MOCK_REPLY:-}" ]; then
  jq -cn --arg reply "$MOCK_REPLY" --arg status "${MOCK_STATUS:-done}" \
    '{type:"result",status:$status,summary:$reply,usage:{input_tokens:100,output_tokens:50,cached_tokens:20}}'
  exit "${MOCK_EXIT:-0}"
fi
case "$TASK" in
  *MOCK_NO_RESULT*) exit 0 ;;
  *MOCK_MALFORMED*) echo '{not json'; exit 0 ;;
  *MOCK_BAD_REPORT*) echo '{"type":"result","status":"done","summary":"```delegate-result\n{bad}\n```"}'; exit 0 ;;
  *MOCK_PARTIAL*) echo '{"type":"result","status":"done","summary":"```delegate-result\n{\"unresolved_issues\":[\"second check blocked\"],\"summary\":\"unfinished\",\"evidence\":[\"one of two done\"]}\n```"}'; exit 0 ;;
  *MOCK_INTERVENTION*) echo '{"type":"result","status":"done","summary":"```delegate-result\n{\"intervention\":\"Which API?\",\"summary\":\"unfinished\",\"evidence\":[\"one of two done\"]}\n```"}'; exit 0 ;;
  *MOCK_LIMIT*) echo '{"type":"result","status":"stopped_usage_limit","summary":"out of tokens"}'; exit 0 ;;
  *MOCK_SECRET*) printf 'Bearer %s\n' "$MOCK_SECRET" >&2; printf '{"type":"result","status":"done","summary":"%s"}\n' "$MOCK_SECRET"; exit 0 ;;
  *MOCK_EDIT*) printf 'changed\n' >> file.txt; mkdir -p 'new dir'; echo test > 'new dir/one.txt' ;;
  *MOCK_DEPTH*) echo "$FREEHAND_DELEGATE_DEPTH:${FREEHAND_SESSION:-none}" > depth.txt ;;
esac
SUMMARY="Mock done. Task started with: ${TASK:0:80}"
if [ -n "${MOCK_TEST_VAR:-}" ]; then SUMMARY="$SUMMARY [env=$MOCK_TEST_VAR]"; fi
if printf '%s' "$TASK" | grep -q MOCK_ARGS; then
  SUMMARY="ARGS model=$MODEL provider=$PROVIDER. $SUMMARY"
fi
RESULT=$(cat <<'BLOCK'
```delegate-result
{"summary": "mock completed", "deliverables": ["mock deliverable"], "modified_files": [], "verification": ["mock check passed"], "unresolved_issues": []}
```
BLOCK
)
if [ "$JSON" -eq 1 ]; then
  printf '{"type": "text", "delta": "%s"}\n' "done"
  printf '{"type": "result", "status": "done", "summary": %s, "session": "/tmp/%s", "model": "%s", "usage": {"model_calls": 1, "tool_calls": 2, "input_tokens": 100, "cached_tokens": 20, "cache_write_tokens": 0, "output_tokens": 50, "cost_usd": 0.0}}\n' \
    "$(printf '%s\n%s' "$SUMMARY" "$RESULT" | jq -Rs . 2>/dev/null || echo '"mock"')" "$SID" "$MODEL"
else
  printf '%s\n%s\n' "$SUMMARY" "$RESULT"
fi
exit 0
