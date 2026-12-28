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


@pytest.mark.parametrize("stage", ["build", "parse", "check"])
def test_explicit_sources_cannot_publish_partial_outputs(tmp_path, stage):
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.c").write_text('#include "api.h"\n', encoding="utf-8")
    headers = tmp_path / "headers"
    headers.mkdir()
    (headers / "api.h").write_text("int run(void);", encoding="utf-8")
    out = tmp_path / "out"
    project = Project.load(sources=[src, headers], output=out)
    assert "APP --> HEADER_API" in project.run(write=True).single()
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    headers.rename(tmp_path / "moved")
    with pytest.raises(ValueError, match="headers"):
        project.run(stage, write=stage != "check")
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before
    assert "APP --> HEADER_API" in project.run("generate").single()


def test_cli_source_typo_does_not_emit_incomplete_diagram(
    tmp_path, monkeypatch, capsys
):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    Path("app.c").write_text("int run(void);", encoding="utf-8")
    assert main(["-s", ".", "-s", "app.c", "--stdout"]) == 1
    streams = capsys.readouterr()
    assert streams.out == ""
    assert "directory" in streams.err and "app.c" in streams.err


@pytest.mark.parametrize("stage", ["transform", "generate"])
def test_snapshot_cli_checks_only_explicit_directories(
    tmp_path, monkeypatch, capsys, stage
):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    src = Path("src")
    src.mkdir()
    (src / "api.c").write_text("int saved(void) {return 1;}")
    Path("project.yaml").write_text("source_folders: [src]\n")
    args = ["-c", "project.yaml"]
    assert main(args) == 0
    (src / "api.c").write_text("int changed(void) {return 2;}")
    assert main([stage, *args, "-s", "src"]) == 0
    out = Path("output")
    target = out / ("api.puml" if stage == "generate" else "model_transformed.json")
    original = target.read_bytes()
    target.write_bytes(original + b"  ")
    before = {p: p.read_bytes() for p in out.iterdir()}
    assert b"saved()" in before[out / "api.puml"]
    capsys.readouterr()
    for invalid in ("missing", "src/api.c"):
        flags = [stage, *args, "-s", "src", "--source", invalid]
        assert main(flags) == 1
        assert "Omit --source" in capsys.readouterr().out
        if stage == "generate":
            assert main([*flags, "--stdout"]) == 1
            streams = capsys.readouterr()
            assert not streams.out and "Omit --source" in streams.err
        assert {p: p.read_bytes() for p in out.iterdir()} == before
    target.write_bytes(original)
    src.rename("offline")
    assert main([stage, *args]) == 0


@pytest.mark.parametrize(
    "output", ["api.c", "api.c/docs", "cfg/view.yaml", "styles/view.j2/docs"]
)
def test_init_output_conflicts_leave_no_starter_files(tmp_path, monkeypatch, output):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    Path("api.c").write_text("void start(void) {}")
    args = ["init", "-c", "cfg/view.yaml", "--template", "styles/view.j2"]
    assert main([*args, "-o", output]) == 1
    assert sorted(tmp_path.iterdir()) == [tmp_path / "api.c"]
    assert Path("api.c").read_text() == "void start(void) {}"


@pytest.mark.parametrize(
    "template",
    [
        "cfg/view.yaml",
        "cfg/view.yaml/body",
        "cfg",
        "out/model.json",
        "out/model.json/body",
    ],
)
def test_init_rejects_starter_path_collisions(tmp_path, monkeypatch, template):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    assert (
        main(["init", "-c", "cfg/view.yaml", "-o", "out", "--template", template]) == 1
    )
    assert not list(tmp_path.iterdir())


def test_init_output_through_directory_link(tmp_path, monkeypatch):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    Path("api.c").write_text("void start(void) {}")
    Path("docs").mkdir()
    try:
        Path("alias").symlink_to("docs", target_is_directory=True)
        Path("file").symlink_to("api.c")
    except OSError:
        pytest.skip("symlinks unavailable")
    assert main(["init", "-o", "file/out"]) == 1
    assert main(["init", "-o", "alias/nested"]) == 0
    assert main(["check"]) == 0
    assert not Path("docs/nested").exists()
    assert main([]) == 0
    assert Path("docs/nested/api.puml").is_file()


def test_init_protects_configuration_from_api_profile_model(tmp_path, monkeypatch):
    from c2puml.main import main

    monkeypatch.chdir(tmp_path)
    assert main(["init", "-o", "planned", "-c", "planned/api/model.json"]) == 1
    assert not Path("planned").exists()
