#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ -z "${GITHUB_ACTIONS:-}" ]; then export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"; fi
exec python3 -X utf8 -u tools/orca/smoke.py
