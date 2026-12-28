#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
exec ../scripts/python.sh integration.py "$@"
