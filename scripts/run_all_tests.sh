#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
# CLI tests run in temporary directories. Use this checkout there too.
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python_cmd=python
if ! command -v python >/dev/null; then
    python_cmd=python3
fi

"$python_cmd" scripts/check_tests_mapping.py
exec "$python_cmd" -m pytest "$@"
