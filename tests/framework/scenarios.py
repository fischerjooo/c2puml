"""One isolated CLI project per YAML fixture."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from shutil import copyfile

import pytest
import yaml

from .validators import check_diagrams, check_files, check_model

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ["parse", "transform", "generate"]


def scenarios(module):
    paths = sorted(
        p for p in Path(module).parent.glob("test_*") if p.suffix in {".yml", ".yaml"}
    )
    return pytest.mark.parametrize("scenario", paths, ids=lambda path: path.stem[5:])


class FixtureLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        assert len(result) == len(node.value), (
            f"Duplicate YAML key near {node.start_mark}"
        )
        return result


def load(path):
    data = {}
    for document in yaml.load_all(
        path.read_text(encoding="utf-8"), Loader=FixtureLoader
    ):
        if document:
            assert not data.keys() & document.keys(), f"Duplicate section in {path}"
            data.update(document)
    assert data.keys() <= {
        "test",
        "description",
        "source_files",
        "config.json",
        "model.json",
        "assertions",
    }
    assert data["assertions"].keys() <= {"execution", "model", "puml", "files"}
    return data


def prepare(data, workspace):
    sources = data.get("source_files", {})
    source_dir = workspace / "src"
    source_dir.mkdir()
    config = json.loads(data.get("config.json") or sources.pop("config.json"))
    assert {"project_name", "source_folders", "output_dir"} <= config.keys()
    if "model.json" in data:
        sources["model.json"] = data["model.json"]
    for name, content in sources.items():
        path = (source_dir / name).resolve()
        assert path.is_relative_to(source_dir.resolve()), (
            f"Invalid fixture path: {name}"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    config_path = workspace / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config_path


def execute(config, cwd, output, steps, expected):
    assert expected.keys() <= set(
        "exit_code success_expected output_files stdout_contains stderr_contains max_execution_time".split()
    )
    assert steps and any(
        steps == PIPELINE[i : i + len(steps)] for i in range(len(PIPELINE))
    )
    if steps[0] != "parse":
        output.mkdir()
        copyfile(cwd / "src/model.json", output / "model.json")

    command = [sys.executable]
    env = os.environ.copy()
    if env.get("C2PUML_FORCE_COVERAGE") == "1":
        command.extend(["-m", "coverage", "run", "--branch", "-p"])
        env.setdefault("COVERAGE_FILE", str(ROOT / ".coverage"))
    command.extend(["-m", "c2puml", "-c", str(config), "-o", str(output)])

    limit = expected.get("max_execution_time", 120)
    start = time.monotonic()
    stages = [""] if steps == PIPELINE else steps
    for i, stage in enumerate(stages):
        run = subprocess.run(
            command + ([stage] if stage else []),
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=limit,
        )
        code = expected["exit_code"] if i == len(stages) - 1 else 0
        assert run.returncode == code, f"{run.args}\n{run.stdout}\n{run.stderr}"

    assert time.monotonic() - start < limit
    if "success_expected" in expected:
        assert (run.returncode == 0) == expected["success_expected"]
    assert expected.get("stdout_contains", "") in run.stdout
    assert expected.get("stderr_contains", "") in run.stderr
    for name in expected.get("output_files", []):
        assert (output / name).is_file(), name


def run_scenario(scenario, tmp_path):
    data = load(scenario)
    checks = data["assertions"]
    steps = data.get("test", {}).get("steps", PIPELINE)
    example = scenario.parent.name == "example"
    config = scenario.with_name("config.json") if example else prepare(data, tmp_path)
    output = tmp_path / "output"
    execute(config, ROOT if example else tmp_path, output, steps, checks["execution"])
    check_files(tmp_path, checks.get("files", {}))
    if checks["execution"]["exit_code"]:
        assert not {"model", "puml"} & checks.keys()
        return
    assert "generate" in steps or "puml" not in checks

    model = "model.json" if "transform" not in steps else "model_transformed.json"
    if "parse" in steps:
        assert (output / "model.json").is_file()
    if "model" in checks or "transform" in steps:
        content = json.loads((output / model).read_text(encoding="utf-8"))
        check_model(content, checks.get("model", {}))
    if "generate" in steps:
        diagrams = {
            f.name: f.read_text(encoding="utf-8") for f in output.glob("*.puml")
        }
        assert diagrams, "No diagrams generated"
        check_diagrams(diagrams, checks.get("puml", {}))
