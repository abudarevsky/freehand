#!/usr/bin/env bash
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec "$here/python.sh" "$here/delegate.py" "$@"
