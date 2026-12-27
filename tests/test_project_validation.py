"""CI checks, path overrides and compatibility with external workers."""

import concurrent.futures
import multiprocessing
from pathlib import Path
from types import SimpleNamespace

import pytest

from c2puml import ConfigError, Project
from c2puml.core import workers


@pytest.mark.parametrize(
    "options",
    [
        {"path": ""},
        {"sources": ""},
        {"sources": ["src", "  "]},
        {"output": ""},
        {"template": "\t"},
    ],
)
def test_empty_path_override_cannot_select_working_directory(options):
    with pytest.raises(ConfigError, match="non-empty path"):
        Project.load(**options)


def test_check_requires_each_configured_root_after_renaming(tmp_path: Path):
    (tmp_path / "old.c").write_text("int a;", encoding="utf-8")
    config = tmp_path / "project.yaml"
    config.write_text(
        "source_folders: [.]\n"
        "transformations: {rename: {files: {'^old': new}}}\n"
        "render: {roots: [new.c, missing.h, '*.hpp']}\n",
        encoding="utf-8",
    )
    project = Project.load(config)
    # Builds allow optional selectors. CI can flag even a partial match.
    assert list(project.run().diagrams) == ["new.puml"]
    with pytest.raises(ValueError, match=r"\*\.hpp.*missing\.h.*render.roots"):
        project.run("check")
    assert not (tmp_path / "output").exists()
    assert list(Project.load(config, roots="new.c").run("check").diagrams) == [
        "new.puml"
    ]


def test_explicit_jobs_in_daemonic_host_fall_back_to_serial(tmp_path, monkeypatch):
    for name in ("b.c", "a.c"):
        (tmp_path / name).write_text("int value;", encoding="utf-8")
    expected = Project.load(sources=tmp_path, jobs=1).run()
    monkeypatch.setattr(workers, "_cpu_count", lambda: 4)
    monkeypatch.setattr(
        multiprocessing, "current_process", lambda: SimpleNamespace(daemon=True)
    )
    monkeypatch.setattr(
        concurrent.futures,
        "ProcessPoolExecutor",
        lambda **kw: pytest.fail("daemon attempted to start a child"),
    )
    assert Project.load(sources=tmp_path, jobs=4).run() == expected
