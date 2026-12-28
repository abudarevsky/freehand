#!/usr/bin/env bash
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec "$here/scripts/python.sh" "$here/install.py" "$@"
