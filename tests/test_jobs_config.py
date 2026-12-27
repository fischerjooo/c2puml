"""Worker selection has the same defaults and overrides across entry points."""

import json
from pathlib import Path

import pytest

from c2puml import Config, ConfigError, Project, main
from c2puml.config import Jobs, read_config


def test_default_jobs_is_auto(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert Config().jobs == Project.load().config.jobs == "auto"
    assert main(["-s", str(tmp_path), "--print-config"]) == 0
    assert json.loads(capsys.readouterr().out)["jobs"] == "auto"


def test_jobs_profile_and_explicit_overrides(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    path = tmp_path / "build.yaml"
    path.write_text(
        "source_folders: [.]\njobs: auto\nprofiles: {serial: {jobs: 1}}\n",
        encoding="utf-8",
    )
    assert Config.load(path).jobs == "auto"
    assert Project.load(path, profile="serial").config.jobs == 1
    assert Project.load(path, profile="serial", jobs="auto").config.jobs == "auto"
    for jobs, expected in [("auto", "auto"), ("3", 3)]:
        args = [str(path), "--profile", "serial", "-j", jobs, "--print-config"]
        assert main(args) == 0
        assert json.loads(capsys.readouterr().out)["jobs"] == expected


@pytest.mark.parametrize("jobs", ["auto", 1, 4])
def test_init_persists_jobs(tmp_path: Path, jobs: Jobs) -> None:
    path = tmp_path / "project.yaml"
    assert main(["init", "-c", str(path), "--jobs", str(jobs)]) == 0
    assert read_config(path)["jobs"] == jobs


def test_invalid_jobs_fail_before_writing(tmp_path: Path) -> None:
    path = tmp_path / "project.yaml"
    assert main(["init", "-c", str(path), "-j", "0"]) == 1
    assert not path.exists()
    with pytest.raises(ConfigError, match="auto"):
        Project.load(jobs="automatic")


def test_cli_explains_valid_jobs(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["-j", "unlimited"])
    assert exc.value.code == 2
    assert "'auto' or a positive integer" in capsys.readouterr().err
