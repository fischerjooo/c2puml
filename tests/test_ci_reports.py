"""Build pipelines can validate diagrams without modifying the checkout."""

import json
import logging
import os
from pathlib import Path

import pytest

from c2puml import Project, main


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.chdir(tmp_path)
    Path("src").mkdir()
    Path("src/api.h").write_text("int status(void);")
    Path("src/main.c").write_text('#include "api.h"\nint main(void) {}')
    return ["-s", "src", "--root", "*", "-o", "views"]


def test_check_compares_expected_files_only(project, capsys):
    args = ["check", *project, "--json", "--up-to-date"]
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "schema_version": 1,
        "ok": False,
        "files": 2,
        "diagrams": ["api.puml", "main.puml"],
        "outdated": {"api.puml": "missing", "main.puml": "missing"},
    }
    assert not Path("views").exists()
    assert main([*project, "--diagrams-only"]) == 0
    capsys.readouterr()
    Path("views/unrelated.puml").write_text("unrelated")
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == {**report, "ok": True, "outdated": {}}
    assert main(["check", *project, "--up-to-date"]) == 0
    assert "up to date" in capsys.readouterr().out

    Path("views/api.puml").write_bytes(b"edited")
    Path("views/main.puml").unlink()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["outdated"] == {
        "api.puml": "changed",
        "main.puml": "missing",
    }
    assert main(["check", *project, "--up-to-date"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "changed: api.puml",
        "missing: main.puml",
    ]
    assert Path("views/api.puml").read_bytes() == b"edited"
    assert not Path("views/main.puml").exists()
    assert Path("views/unrelated.puml").read_text() == "unrelated"
    assert not list(Path("views").glob("*.json"))


def test_json_errors_and_logs_do_not_mix_with_reports(project, capsys):
    logger = logging.getLogger("c2puml")
    original = (
        logger.level,
        logger.propagate,
        logger.handlers[:],
        logging.root.handlers[:],
    )
    assert main(["check", *project, "--json", "-v"]) == 0
    streams = capsys.readouterr()
    assert json.loads(streams.out)["outdated"] is None
    assert "Parsed 2 files" in streams.err
    assert main(["check", "--json", "-s", "absent"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["ok"] and "absent" in report["error"]
    assert original == (
        logger.level,
        logger.propagate,
        logger.handlers,
        logging.root.handlers,
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--json"],
        ["generate", "--up-to-date"],
        ["check", "--json", "--print-config"],
        ["check", "--up-to-date", "--list-profiles"],
    ],
)
def test_report_flags_cannot_silently_run_a_write(project, args):
    with pytest.raises(SystemExit) as exc:
        main([*project, *args])
    assert exc.value.code == 2
    assert not Path("views").exists()


def test_api_compares_nested_outputs_byte_for_byte(tmp_path):
    result = Project.load().render_sources({"app.c": "void tick(void) {}"})
    result.diagrams = {"nested/app.puml": result.single()}
    assert result.outdated_diagrams(tmp_path) == {"nested/app.puml": "missing"}
    target = tmp_path / "nested/app.puml"
    target.parent.mkdir()
    target.write_bytes(result.single().encode())
    assert result.outdated_diagrams(str(tmp_path)) == {}
    target.write_bytes(b"\xff")
    assert result.outdated_diagrams(tmp_path) == {"nested/app.puml": "changed"}
    result.diagrams = {"../other.puml": "invalid"}
    with pytest.raises(ValueError, match="filename"):
        result.outdated_diagrams(tmp_path)


@pytest.mark.parametrize(
    "args",
    [
        ["init", "-c", ""],
        ["init", "-s", ""],
        ["init", "-o", " "],
        ["init", "--template", ""],
        ["check", "-c", "", "-s", "src", "--json"],
        ["--list-profiles", "-c", "  "],
        ["--profile", ""],
        ["", "-s", "src"],
    ],
)
def test_blank_cli_values_cannot_select_defaults(tmp_path, monkeypatch, args):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert not list(tmp_path.iterdir())


def test_public_errors_do_not_require_imports_from_core():
    from c2puml import ConditionalError, DuplicateFilenameError, Parser, convert

    with pytest.raises(ConditionalError, match="bad build"):
        convert("#error bad build", config={"defines": {}})
    with pytest.raises(DuplicateFilenameError, match="types.h"):
        Parser().parse_sources({"one/types.h": "", "two/types.h": ""})


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("config.yaml", "defines: {VERSION: !!bool maybe}"),
        ("config.yaml", 'project_name: !!int ""'),
        ("config.yaml", "project_name: !!timestamp invalid"),
        ("config.json", r'{"project_name": "\ud800"}'),
        ("config.json", r'{"render": {"inline": "\ud800"}}'),
    ],
)
def test_invalid_scalars_are_reported_consistently(tmp_path, capsys, name, text):
    from c2puml import ConfigError

    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        Project.load(path)
    assert name in str(exc.value)
    assert main(["check", "-c", str(path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "ok": False,
        "schema_version": 1,
        "error": str(exc.value),
    }


@pytest.mark.parametrize("edit", ["header", "config"])
def test_check_uses_live_inputs_even_with_matching_snapshots(project, capsys, edit):
    header = Path("src/api.h")
    config = Path("project.yaml")
    config.write_text(
        "source_folders: [src]\noutput_dir: views\nrender: {header: 'title Old'}\n"
    )
    args = ["-c", str(config)]
    assert main(args) == 0
    capsys.readouterr()
    output = Path("views")
    saved = {path.name: path.read_bytes() for path in output.iterdir()}
    path, old, new = (
        (header, "status", "update") if edit == "header" else (config, "Old", "New")
    )
    stamp = path.stat().st_mtime_ns
    path.write_text(path.read_text().replace(old, new))
    os.utime(path, ns=(stamp, stamp))

    assert main(["check", *args, "--up-to-date", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["outdated"] == {"main.puml": "changed"}
    loaded = Project.load(config)
    assert new in loaded.run("check").single()
    if edit == "header":
        assert old in loaded.run("generate").single()
    assert {path.name: path.read_bytes() for path in output.iterdir()} == saved


def test_diagram_only_operations_skip_snapshot_serialization(project, monkeypatch):
    from c2puml import ProjectModel

    def unexpected(*args, **kwargs):
        pytest.fail("diagram-only operation serialized a model")

    monkeypatch.setattr(ProjectModel, "to_bytes", unexpected)
    assert main([*project, "--diagrams-only"]) == 0
    assert main(["check", *project, "--up-to-date"]) == 0
    assert not list(Path("views").glob("*.json"))


def test_bad_component_filter_cannot_pass_ci_or_replace_diagrams(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    Path("app").mkdir()
    Path("driver").mkdir()
    Path("app/main.c").write_text('#include "sensor.h"\n')
    Path("driver/sensor.h").write_text("int Sensor_Read(void);")
    config = Path("build.yaml")
    valid = "source_folders: [.]\noutput_dir: views\nfile_filters: {include: ['^app/', '^driver/']}\n"
    config.write_text(valid)
    args = ["-c", str(config)]
    assert main(args) == 0
    capsys.readouterr()
    diagram = Path("views/main.puml")
    before = diagram.read_bytes()
    assert b"MAIN --> HEADER_SENSOR" in before
    config.write_text(valid.replace("^driver/", "^driver/["))
    assert main(["check", *args, "--json", "--up-to-date"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert (
        "build.yaml" in report["error"] and "file_filters.include[1]" in report["error"]
    )
    assert main(args) == 1
    assert diagram.read_bytes() == before


@pytest.mark.parametrize("name", ["model.json", "model_transformed.json", "api.puml"])
def test_read_only_destinations_block_the_whole_batch(project, capsys, name):
    assert main(project) == 0
    capsys.readouterr()
    output = Path("views")
    target = output / name
    target.chmod(0o444)
    try:

        def snapshot():
            return {
                p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in output.iterdir()
            }

        before = snapshot()
        api = Project.load(sources="src", roots="*", output=output)
        # Diagrams with identical bytes need no replacement. Models are excluded.
        api.run("check", diagrams_only=True)
        api.run(write=True, diagrams_only=True)
        Path("src/api.h").write_text("int updated(void);")
        with pytest.raises(PermissionError, match=name):
            api.run("check")
        with pytest.raises(PermissionError, match=name):
            api.run(write=True)
        assert main(["check", *project, "--json"]) == 1
        assert name in json.loads(capsys.readouterr().out)["error"]
        assert main(project) == 1
        capsys.readouterr()
        assert main(["check", *project, "--up-to-date", "--json"]) == 1
        assert json.loads(capsys.readouterr().out)["outdated"]["api.puml"] == "changed"
        assert snapshot() == before
    finally:
        target.chmod(0o644)


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory permissions")
def test_missing_subdirectory_under_unwritable_parent(project):
    parent = Path("views")
    parent.mkdir()
    parent.chmod(0o555)
    try:
        if os.access(parent, os.W_OK):
            pytest.skip("User can write despite permission bits")
        api = Project.load(sources="src", output=parent / "new")
        with pytest.raises(PermissionError, match="views"):
            api.run("check")
        with pytest.raises(PermissionError, match="views"):
            api.run(write=True)
        assert not list(parent.iterdir())
    finally:
        parent.chmod(0o755)


def test_unexpanded_active_include_warns_without_polluting_output(
    project, capsys, caplog
):
    source = """#if 0
#include DISABLED
#endif
#include "missing.h"
#include <stdint.h>
#define SELECT(x) "api.h"
#include SELECT(1)
#include DRIVER
int run(void);
"""
    Path("src/main.c").write_text(source)
    flags = {"DRIVER": '"api.h"'}
    result = Project.load(defines=flags).render_sources({"src/main.c": source})
    assert result.model.files["main.c"].includes == {"api.h", "missing.h", "stdint.h"}
    (warning,) = caplog.records
    assert warning.c2puml_location == ("src/main.c", 7)
    assert "SELECT(1)" in warning.getMessage()
    assert main(["check", *project, '-DDRIVER="api.h"', "--json"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["ok"]
    assert "main.c:7: Skipped" in output.err
    assert output.err.count("Skipped") == 1
