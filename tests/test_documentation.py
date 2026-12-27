"""Run the copyable guide examples against the installed package."""

import re
import runpy
import shlex
import shutil
import sys
from io import StringIO
from pathlib import Path

import pytest

from c2puml import main

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "guide",
    [
        "docs/specification.md",
        "docs/ci.md",
        "README.md",
        "examples/controller/README.md",
    ],
)
def test_python_guide(workspace: Path, guide: str) -> None:
    if guide == "examples/controller/README.md":
        shutil.copytree(
            ROOT / "examples/controller",
            workspace / "examples/controller",
            ignore=shutil.ignore_patterns("output"),
        )
    text = (ROOT / guide).read_text(encoding="utf-8")
    examples = re.findall(r"^```python\n(.*?)^```$", text, re.M | re.S)
    assert examples
    for i, example in enumerate(examples):
        script = workspace / f"guide_{i}.py"
        script.write_text(example, encoding="utf-8")
        runpy.run_path(str(script), run_name="__main__")


def write_guide_files(workspace: Path, text: str) -> None:
    # File labels are part of the recipe. Write each example beside its inputs.
    files = re.findall(
        r"^\*\*`([\w./-]+)`\*\*\n\n```(?:c|yaml|jinja)\n(.*?)^```$",
        text,
        re.M | re.S,
    )
    assert files
    for name, content in files:
        path = workspace / name
        assert path.resolve().is_relative_to(workspace.resolve())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


@pytest.mark.parametrize("guide", ["configuration", "puml_template"])
def test_cli_recipes(
    guide: str,
    workspace: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = (DOCS / f"{guide}.md").read_text(encoding="utf-8")
    write_guide_files(workspace, text)

    # Check each PlantUML excerpt against its preceding command group.
    blocks = re.findall(r"^```(sh|plantuml)\n(.*?)^```$", text, re.M | re.S)
    assert blocks
    output = ""
    for language, block in blocks:
        if language == "plantuml":
            assert block.strip() in output
            continue
        for command in block.splitlines():
            program, *args = shlex.split(command)
            assert program == "c2puml"
            if "<" in args:
                source = Path(args.pop()).read_text(encoding="utf-8")
                assert args.pop() == "<"
                monkeypatch.setattr(sys, "stdin", StringIO(source))
            assert main(args) == 0, command
        output = capsys.readouterr().out


def test_ci_quickstart_and_stale_report(
    workspace: Path, capsys: pytest.CaptureFixture
) -> None:
    import json

    guide = (DOCS / "ci.md").read_text(encoding="utf-8")
    write_guide_files(workspace, guide)
    commands = re.search(r"^```sh\n(.*?)^```$", guide, re.M | re.S)
    assert commands
    for command in commands[1].splitlines():
        program, *args = shlex.split(command)
        assert program == "c2puml" and main(args) == 0
        report = capsys.readouterr().out
    assert json.loads(report)["ok"]
    (workspace / "include/api.h").write_text(
        "int Api_Init(int flags);", encoding="utf-8"
    )
    assert main(args) == 1
    sample = re.search(r"^```json\n(.*?)^```$", guide, re.M | re.S)
    assert sample
    assert json.loads(capsys.readouterr().out) == json.loads(sample[1])
