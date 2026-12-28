#!/usr/bin/env bash
# Shared bootstrap. Try every PATH entry: a shim may exist but fail to run.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
try_python() {
  if "$1" -EsB -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    local interpreter=$1
    shift
    exec "$interpreter" -EsBu "$@"
  fi
}
if [[ -n ${DELEGATE_PYTHON:-} ]]; then
  try_python "$DELEGATE_PYTHON" "$@"
else
  if [[ -r "$here/.runtime/python" ]]; then
    IFS= read -r pinned < "$here/.runtime/python"
    try_python "${pinned%$'\r'}" "$@"
  fi
  # A pip/uv entry point may expose a working interpreter even without a
  # system python on PATH. Only accept a direct absolute Python shebang.
  cli=${FREEHAND_BIN:-$(type -P freehand || :)}
  cli=${cli:-${HOME:-}/.local/bin/freehand}
  if [[ -f $cli && -x $cli ]] && IFS= read -r -n 2 magic < "$cli" && [[ $magic == '#!' ]]; then
    IFS= read -r line < "$cli" || :
    if [[ $line =~ ^\#\!(/.*/python[0-9.]*)$ ]]; then
      try_python "${BASH_REMATCH[1]}" "$@"
    fi
  fi
  while IFS= read -r candidate; do
    try_python "$candidate" "$@"
  done < <(type -ap python3 python 2>/dev/null || :)
fi
echo 'delegate: Python 3.9+ required; set DELEGATE_PYTHON to a working interpreter' >&2
exit 2
