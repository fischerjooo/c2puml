#!/usr/bin/env bash
# Run from any working directory. Keep unrelated user files in the output directory.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 main.py -c tests/example/config.json
python3 main.py -c examples/controller/c2puml.yaml
python3 main.py -c examples/controller/c2puml.yaml --profile api
python3 main.py -c examples/controller/c2puml.yaml --profile architecture
python3 main.py -c examples/controller/telemetry.yaml
python3 main.py -c examples/controller/telemetry.yaml --profile timestamped
