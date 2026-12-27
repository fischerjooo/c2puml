# Testing c2puml

From the repository root, activate a Python 3.9+ virtual environment and run the complete suite.

```sh
python -m pip install -e . pytest
python scripts/check_tests_mapping.py
python -m pytest -q
```

For repeat runs, use `bash scripts/run_all_tests.sh -q` or `scripts\run_all_tests.bat -q` on Windows. Both scripts check YAML mappings first, run pytest against this checkout and forward any pytest arguments.

## Focus a run

```sh
python -m pytest tests/test_rendering.py
python -m pytest tests/test_c_input.py -k callback
python -m pytest tests/unit tests/feature
```

Pytest discovers standalone tests in `tests/test_*.py` and CLI scenarios in `unit`, `feature`, `integration` and `example`. The rendering tests compare both controller profiles with the complete PlantUML text in [golden](golden/), including whitespace and ordering.

## Add a regression test

- For a focused parser, configuration, transformation or rendering case, add a pytest function and use `tmp_path` for files. Standalone tests need no YAML.
- For a CLI scenario, follow [test_101_gen_basic.py](unit/test_101_gen_basic.py) and [its fixture](unit/test_101_gen_basic.yml). Separate metadata, source files, configuration and assertions with `---`. The framework creates a fresh working directory for each run.
- Reference each YAML scenario from one Python test module using its filename without `test_` or the extension. For example, `self.run_test("101_gen_basic_trunc")` selects `test_101_gen_basic_trunc.yml` in the same directory.
- When changing diagram formatting intentionally, review the exact differences in the golden files before updating them.
