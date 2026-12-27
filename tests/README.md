# Testing c2puml

From the repository root, install the package in a Python 3.9+ virtual
environment and run the complete suite.

```sh
python -m pip install -e . pytest
python scripts/check_tests_mapping.py
python -m pytest -q
```

The mapping check compares the YAML files on disk with the cases collected
by pytest. Each fixture must run once. For repeat runs,
`bash scripts/run_all_tests.sh -q` or `scripts\run_all_tests.bat -q` on
Windows performs both steps and forwards additional arguments to pytest.

## Focus a run

```sh
python -m pytest tests/test_rendering.py
python -m pytest tests/test_c_input.py -k callback
python -m pytest tests/unit tests/feature -k 111_gen_exact
python -m pytest tests/integration tests/example
```

Standalone tests live in `tests/test_*.py`. Use `tmp_path` for files. The
rendering tests compare both controller profiles and telemetry variants with the complete PlantUML
text in [golden](golden/), including whitespace and ordering.

## Exercise the published examples

Run `python -m pytest -q tests/test_documentation.py tests/test_rendering.py`
to check the Python and CLI recipes, profiles and PlantUML snapshots. Keep
the file labels in the guides directly above their fenced examples. The
tests run those examples in a temporary directory, including the C input
and YAML files, so they also run against the installed wheel.

`tests/test_gallery_build.py` checks bounded render batches, timeouts and
corrupt images without starting Java. Run `bash scripts/run_all.sh` to
exercise real PlantUML, optionally passing a jar path. PNG and SVG render
concurrently when four or more CPUs are available. Each format has two
PlantUML threads and a three-minute timeout per batch.

## Check C declarator binding

Run `python -m pytest -q tests/test_recursive_declarations.py` for focused
regressions. On a machine with GCC, run `python scripts/check_declarators.py`.
The script generates 1,427 legal sequences of up to eight pointer, array and
function operators. It tests each with minimal grouping, parentheses around
the name and parentheses around the whole declaration. GCC checks all
4,281 object and return types with C17 static assertions. The script runs
in the Linux diagram job and adds no dependency to the library.

## Add a CLI case

Add a `test_*.yml` or `test_*.yaml` file in `unit`, `feature` or `integration`.
The [category runner](unit/test_scenarios.py) collects it automatically.
Use [basic generation](unit/test_101_gen_basic.yml) for a minimal example.

- Separate sections with `---`. The runner creates `source_files` under a
  temporary `src/`, writes `config.json` beside it and directs output to a
  private `output/`. The [example](example/test_901_basic_example.yml) uses
  the checked-in project with the same output isolation.
- Omit `test.steps` for a full run. To exercise a partial pipeline, specify
  consecutive stages from `[parse, transform, generate]`. For a run starting
  at `transform` or `generate`, supply `model.json` in `source_files`.
- Include `assertions.execution.exit_code`. Test expected failures with
  [a nonzero exit code and diagnostic](feature/test_204_errors_invalid_config.yml).
- `assertions.model` checks the transformed model when the transform stage
  runs. Use `model.files` and `puml.files` for checks scoped to a filename.
  File paths in `assertions.files` are relative to the temporary workspace.
  See [the validators](framework/validators.py) for supported checks.

With the development dependencies installed, run
`bash scripts/run_tests_with_coverage.sh reports` to combine coverage
from pytest and the CLI subprocesses.

## Performance and package checks

Run these commands from an installed checkout on Python 3.12 or newer.

```sh
python -m mypy src/c2puml
python scripts/benchmark.py
python scripts/benchmark.py --shared --functions 100
python scripts/benchmark_tags.py --headers 2000 --runs 5
python scripts/benchmark.py --files 2500 --functions 1
python scripts/benchmark.py --files 1 --functions 1 --statements 50000
python scripts/benchmark.py --files 150 --functions 250 --jobs 1
python scripts/benchmark.py --files 150 --functions 250 --jobs auto
python scripts/benchmark.py --files 150 --functions 250 --jobs 4
```

The benchmark uses a temporary project and reports the median of seven
runs after a warm-up. It measures parsing, transformation, PlantUML text
generation and encoding a single model. The shared case uses one header
across the source files. Timings exclude process startup, output writes and
image rendering. Compare revisions using the same interpreter and workload.
Each C file has a matching header unless `--shared` is set. Use
`--statements` to add control flow inside each function. For parallel runs
the parser measurement includes worker startup and result transfer.
Compare `--jobs 1` with the default `--jobs auto` on the same input.
`tests/test_large_sources.py` and `tests/test_parallel.py` check declaration
preservation, worker selection, output ordering and recovery from a failed
pool without relying on machine-dependent timing thresholds.

`benchmark_tags.py` isolates type resolution in a chain of headers that
can see one of two definitions of the same C tag. It verifies every
resolved reference and reports the median time for that step alone.
`test_tag_scaling.py` guards against repeated graph walks without timing
assumptions. `test_ci_reports.py` covers the CLI exit codes and read-only
comparison used by the [CI recipes](../docs/ci.md).

The Linux packaging job runs tests from the unpacked source distribution
against the installed wheel. It enforces 90% combined line and branch
coverage. See the [workflow guide](https://github.com/fischerjooo/c2puml/blob/main/.github/workflows/README.md)
to repeat those checks in a fresh environment.
