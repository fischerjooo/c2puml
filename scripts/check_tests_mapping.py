"""Verify every YAML fixture is collected by exactly one pytest case."""

from collections import Counter
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1] / "tests"


class Collection:
    def __init__(self):
        self.cases = Counter()

    def pytest_collection_finish(self, session):
        for item in session.items:
            if hasattr(item, "callspec") and "scenario" in item.callspec.params:
                self.cases[item.callspec.params["scenario"].resolve()] += 1


def main():
    expected = {
        file.resolve()
        for file in TESTS.rglob("test_*")
        if file.suffix in {".yml", ".yaml"}
    }
    collected = Collection()
    rc = pytest.main(
        ["--collect-only", "-o", "addopts=", "-qq", str(TESTS)], plugins=[collected]
    )
    if rc:
        return rc
    errors = 0
    for path in sorted(expected | collected.cases.keys()):
        count = collected.cases[path]
        if count != 1 or path not in expected:
            print(f"{path} collected {count} times, expected one matching YAML fixture")
            errors += 1
    print(f"Checked {len(expected)} YAML fixtures, {errors} mapping errors.")
    return int(bool(errors or not expected))


if __name__ == "__main__":
    raise SystemExit(main())
