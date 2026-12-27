#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bash "$root/scripts/run_all_tests.sh"
export PYTHONPATH="$root/src${PYTHONPATH:+:$PYTHONPATH}"
export PLANTUML_JAR="${1:-${PLANTUML_JAR:-}}"
python3 "$root/scripts/render_examples.py" "$root/artifacts/output_example"
