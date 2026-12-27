#!/usr/bin/env bash
# Collect the Python API and CLI subprocess runs into the same branch report.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
reports="${1:-artifacts}"
mkdir -p "$reports/test_reports" "$reports/coverage"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export COVERAGE_FILE="$work/.coverage" COVERAGE_RCFILE="$PWD/pyproject.toml"
export C2PUML_FORCE_COVERAGE=1
python -m coverage run --branch -p -m pytest -q \
  --junitxml="$reports/test_reports/results.xml" \
  --html="$reports/test_reports/test_summary.html" --self-contained-html
python -m coverage combine "$work"
python -m coverage report
python -m coverage html -d "$reports/coverage/htmlcov"
python -m coverage xml -o "$reports/coverage/coverage.xml"
