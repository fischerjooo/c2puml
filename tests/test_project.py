"""Public API, CLI overrides, and the shared output boundary."""

import json
import os
from importlib.metadata import version
from pathlib import Path
from types import MappingProxyType

import pytest

from c2puml import (
    Config,
    ConfigError,
    FileModel,
    ModelVerifier,
    Project,
    ProjectModel,
    __version__,
)
from c2puml.main import main
from c2puml.outputs import safe_relative_path, validate_destinations, write_outputs


def test_cli_and_python_versions_match_the_distribution(capsys):
    assert __version__ == version("c2puml")
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"c2puml {__version__}\n"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    (tmp_path / "source").mkdir()
    (tmp_path / "source/valve.c").write_text(
        "#if (VERSION & 4) && TRACE\nvoid trace(void) {}\n#else\nvoid run(void) {}\n#endif\n"
    )
    config = tmp_path / "config"
    config.mkdir()
    path = config / "layout.yaml"
    path.write_text(
        "source_folders: [../source]\n"
        "output_dir: ../out\n"
        "defines: {VERSION: 5}\n"
        "render:\n"
        "  variables: {label: release}\n"
        "  header: 'title {{ variables.label }}'\n"
        "  filename: 'modules/{{ stem }}.puml'\n"
        "profiles:\n"
        "  trace: {defines: {TRACE: true}}\n"
        "  api: {render: {sections: [functions]}}\n"
    )
    monkeypatch.chdir(tmp_path)
    return path


@pytest.mark.parametrize("key", ["defines", "variables"])
@pytest.mark.parametrize("value", [False, [], ["ab"]])
def test_mapping_overrides_reject_non_mappings(folder, key, value):
    with pytest.raises(ConfigError, match=rf"^{key} must be a mapping$"):
        Project.load(folder, **{key: value})
    assert not Path("out").exists()


def test_read_only_mapping_overrides(folder):
    project = Project.load(
        folder,
        defines=MappingProxyType({"TRACE": True}),
        variables=MappingProxyType({"label": "diagnostics"}),
    )
    diagram = project.run("check").single()
    assert "trace(" in diagram and "title diagnostics" in diagram
    assert Project.load(defines={}, variables={}).config.defines == {}


def test_template_variables_cannot_change_anchored_defines(folder, capsys):
    folder.write_text(
        "source_folders: [../source]\n"
        "defines: &flags {VERSION: 5, TRACE: 0}\n"
        "render: {variables: *flags, header: 'title {{ variables.TRACE }}'}\n"
    )
    assert main(["-c", str(folder), "--var", "TRACE=1", "--stdout"]) == 0
    preview = capsys.readouterr().out
    assert "title 1" in preview and "run()" in preview and "trace()" not in preview

    project = Project.load(folder)
    project.config.render["variables"]["TRACE"] = 1
    assert project.run("check").single() == preview
    project.config.defines["TRACE"] = 1
    assert "trace()" in project.run().single()


def test_nested_variable_overrides_belong_to_each_project(folder):
    data = {"label": {"name": "first"}}
    first = Project.load(folder, variables=data)
    first.config.render["header"] = "title {{ variables.label.name }}"
    assert "title first" in first.run().single()
    data["label"]["name"] = "second"
    assert "title first" in first.run().single()
    first.config.render["variables"]["label"]["name"] = "local"
    assert "title local" in first.run().single()
    assert data["label"]["name"] == "second"


def test_reusable_python_project_and_stages(folder):
    project = Project.load(folder, profile="trace", variables={"label": "diagnostics"})
    result = project.run()
    assert result.model.files["valve.c"].functions[0].name == "trace"
    assert "title diagnostics" in result.diagrams["modules/valve.puml"]
    assert project.run("check").diagrams == result.diagrams
    assert not Path("out").exists()
    for stage in ("parse", "transform", "generate"):
        last = project.run(stage, write=True)
    assert last.model == result.model
    assert last.diagrams == result.diagrams
    assert (
        Path("out/modules/valve.puml").read_bytes()
        == result.diagrams["modules/valve.puml"].encode()
    )
    assert Project.load(folder).run().model.files["valve.c"].functions[0].name == "run"


def test_overrides_and_profile_discovery(folder, capsys):
    assert main(["--list-profiles", str(folder)]) == 0
    assert capsys.readouterr().out == "api\ntrace\n"
    flags = ["-c", str(folder), "-DTRACE", "--var", "label=signal=A"]
    assert main([*flags, "--stdout"]) == 0
    preview = capsys.readouterr().out
    assert "title signal=A" in preview and "trace()" in preview
    assert not Path("out").exists()
    assert main([*flags, "--diagrams-only"]) == 0
    assert Path("out/modules/valve.puml").read_text() == preview
    assert not list(Path("out").rglob("*.json"))
    capsys.readouterr()
    assert main([*flags, "-DVERSION=0", "--print-config"]) == 0
    config = json.loads(capsys.readouterr().out)
    assert config["defines"] == {"VERSION": "0", "TRACE": 1}
    assert config["render"]["variables"] == {"label": "signal=A"}


@pytest.mark.parametrize(
    "args", [["-D", "=oops"], ["--define", "1bad"], ["--var", "missing"]]
)
def test_bad_override_fails_before_writing(folder, args):
    assert main([str(folder), *args]) == 1
    assert not Path("out").exists()


def test_single_character_typedef_is_visible_in_a_header_graph(tmp_path):
    (tmp_path / "api.h").write_text(
        '#include "types.h"\ntypedef struct { T value; } Data;'
    )
    (tmp_path / "types.h").write_text("typedef unsigned int T;")
    result = Project(
        Config(source_folders=[str(tmp_path)], render={"roots": ["api.h"]})
    ).run()
    assert "TYPEDEF_DATA ..> TYPEDEF_T" in result.diagrams["api.puml"]
    assert ModelVerifier().verify_model(result.model) == (True, [])


def test_verifier_reports_unknown_edges_and_unbalanced_types():
    from c2puml import Field, IncludeRelation

    file = FileModel(
        "app.c",
        globals=[Field("name", "char *", '"["'), Field("bad", "int [4")],
        include_relations=[IncludeRelation("app.c", "missing.h", 1)],
    )
    valid, issues = ModelVerifier().verify_model(
        ProjectModel("demo", ".", {"app.c": file})
    )
    assert not valid and len(issues) == 2
    assert "missing.h" in issues[0] and "bad" in issues[1]


@pytest.mark.parametrize(
    "name",
    [
        "AUX.puml",
        "aux.h.puml",
        "CON/ok.puml",
        "a//b.puml",
        "../x.puml",
        "/x.puml",
        "folder./x.puml",
        "C:/bad.puml",
        "a\\escape.puml",
        "a/../b.puml",
    ],
)
def test_paths_are_portable(name):
    with pytest.raises(ValueError, match="filename"):
        safe_relative_path(name, ".puml")


@pytest.mark.parametrize("kind", ["direct", "parent", "fragments", "project"])
def test_loaded_settings_protect_inputs_when_reused(tmp_path, kind):
    (tmp_path / "main.c").write_text("int run(void);")
    output = tmp_path / "données"
    output.mkdir()
    target = output / "model.json"
    original = json.dumps(
        {"source_folders": [str(tmp_path)], "output_dir": str(output)}
    )
    target.write_text(original)
    path = target
    if kind == "parent":
        path = tmp_path / "child.json"
        path.write_text(json.dumps({"extends": str(target)}))
    elif kind == "fragments":
        path = output
    config = Project.load(path).config if kind == "project" else Config.load(path)
    assert "_inputs" not in config.to_dict()
    project = Project(config)
    for stage in ("check", "build"):
        with pytest.raises(ValueError, match="overwrite an input file.*model.json"):
            project.run(stage, write=stage == "build")
        assert target.read_text() == original
        assert list(output.iterdir()) == [target]

    config.output_dir = str(tmp_path / "safe")
    project.run(write=True)
    assert (tmp_path / "safe" / "main.puml").is_file()


def test_output_conflicts_and_unrelated_files(tmp_path):
    for names in (["x", "x/y"], ["x/y", "X"], ["a", "A"]):
        with pytest.raises(ValueError):
            validate_destinations(tmp_path, names, set())
    path = tmp_path / "keep.puml"
    path.write_bytes(b"same")
    os.utime(path, (123456, 123456))
    write_outputs(tmp_path, {"keep.puml": b"same"}, set())
    assert path.stat().st_mtime == 123456


def test_failed_replacement_rolls_back_old_and_new_files(tmp_path, monkeypatch):
    first = tmp_path / "main.puml"
    first.write_bytes(b"old")
    original_replace = os.replace

    def fail_on_last_file(source, dest):
        if dest.name == "z.puml":
            raise PermissionError("locked")
        original_replace(source, dest)

    monkeypatch.setattr(os, "replace", fail_on_last_file)
    with pytest.raises(PermissionError, match="locked"):
        write_outputs(
            tmp_path,
            {"main.puml": b"new", "new.puml": b"new", "z.puml": b"last"},
            set(),
        )
    assert list(tmp_path.iterdir()) == [first]
    assert first.read_bytes() == b"old"


@pytest.mark.parametrize("after_move", [False, True])
def test_interrupted_build_restores_models_and_diagram(folder, monkeypatch, after_move):
    Project.load(folder).run(write=True)
    output = Path("out")

    def snapshot():
        return {p: p.read_bytes() if p.is_file() else None for p in output.rglob("*")}

    original = snapshot()
    replace = os.replace
    interrupted = False

    def interrupt(source, target):
        nonlocal interrupted
        if target.suffix == ".puml" and not interrupted:
            interrupted = True
            if after_move:
                replace(source, target)
            raise KeyboardInterrupt
        replace(source, target)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        Project.load(folder, profile="trace").run(write=True)
    assert snapshot() == original


def test_failed_restore_keeps_backup_and_continues_rollback(tmp_path, monkeypatch):
    first = tmp_path / "first.puml"
    second = tmp_path / "second.puml"
    first.write_bytes(b"first original")
    second.write_bytes(b"second original")
    replace = os.replace

    def fail(source, target):
        if target.name == "last.puml":
            raise PermissionError("commit blocked")
        if target == second and second.read_bytes() == b"updated":
            raise PermissionError("restore blocked")
        replace(source, target)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="commit blocked.*restore blocked") as error:
        write_outputs(
            tmp_path,
            {
                name: b"updated"
                for name in ("first.puml", "new.puml", "second.puml", "last.puml")
            },
            set(),
        )
    assert first.read_bytes() == b"first original"
    assert not (tmp_path / "new.puml").exists()
    assert second.read_bytes() == b"updated"
    (backup,) = [
        p for p in tmp_path.glob("*/*") if p.read_bytes() == b"second original"
    ]
    assert str(backup) in str(error.value)
    assert str(second) in str(error.value)
    assert isinstance(error.value.__cause__, PermissionError)


def test_check_rejects_file_in_output_path(folder, capsys):
    Path("blocked").write_text("mine")
    assert main(["check", "-c", str(folder), "-o", "blocked/subdir"]) == 1
    assert "blocked" in capsys.readouterr().out
    assert Path("blocked").read_text() == "mine"


@pytest.mark.parametrize("source", ["source", Path("source")])
def test_one_source_path_is_not_iterated(folder, source):
    project = Project.load(sources=source, defines={"TRACE": True, "VERSION": 5})
    assert list(project.run().diagrams) == ["valve.puml"]
    assert project.config.source_folders == [str(Path("source").resolve())]


def test_init_rejects_incompatible_mode_before_writing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["init", "--diagrams-only"])
    assert exc.value.code == 2
    assert not list(tmp_path.iterdir())


def test_overrides_cannot_change_existing_profile_files(folder):
    before = folder.read_bytes()
    project = Project.load(
        folder, profile="trace", template=folder.with_name("custom.j2")
    )
    project.config.render["variables"]["label"] = "local"
    project.config.defines["VERSION"] = 0
    assert folder.read_bytes() == before
    untouched = Project.load(folder).config
    assert untouched.defines == {"VERSION": 5}
    assert untouched.render["variables"] == {"label": "release"}


def test_project_rejects_ambiguous_stages(folder):
    project = Project.load(folder)
    with pytest.raises(ValueError, match="Unknown stage"):
        project.run("go")
    with pytest.raises(ValueError, match="read-only"):
        project.run("check", write=True)
    with pytest.raises(ValueError, match="diagrams_only"):
        project.run("parse", diagrams_only=True)


@pytest.mark.parametrize("offset", [0, 10])
def test_restored_models_cannot_silently_reuse_old_dependencies(tmp_path, offset):
    source = tmp_path / "src"
    source.mkdir()
    (source / "main.c").write_text('#include "api.h"\n', encoding="utf-8")
    header = source / "api.h"
    header.write_text("int old(void);", encoding="utf-8")
    config = tmp_path / "project.yaml"
    config.write_text("source_folders: [src]\noutput_dir: out\n", encoding="utf-8")
    project = Project.load(config)
    old = project.run(write=True)
    out = tmp_path / "out"
    raw = out / "model.json"
    saved = out / "model_transformed.json"
    assert "old()" in old.single()
    stamp = header.stat().st_mtime_ns
    header.write_text("int new(void);", encoding="utf-8")
    os.utime(header, ns=(stamp, stamp))
    project.run("parse", write=True)
    os.utime(raw, (1000, 1000))
    os.utime(saved, (1000 + offset, 1000 + offset))
    with pytest.raises(ValueError, match="does not match.*transform"):
        project.run("generate", write=True)
    assert (out / "main.puml").read_bytes() == old.single().encode()
    project.run("transform", write=True)
    os.utime(saved, (1000, 1000))
    fresh = project.run()
    assert "new()" in fresh.single()
    assert project.run("generate") == fresh
    assert ProjectModel.load(saved).to_bytes() == saved.read_bytes()
    before = saved.read_bytes()
    project.run(write=True)
    assert saved.read_bytes() == before


def test_saved_model_legacy_and_bad_metadata(tmp_path, caplog):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.c").write_text("int run(void){return 0;}", encoding="utf-8")
    out = tmp_path / "out"
    project = Project.load(sources=src, output=out)
    expected = project.run(write=True)
    saved = out / "model_transformed.json"
    data = json.loads(saved.read_bytes())
    del data["raw_sha256"]
    saved.write_text(json.dumps(data), encoding="utf-8")
    assert project.run("generate") == expected
    assert "Cannot verify legacy model" in caplog.text
    for bad in ("0" * 63, "x" * 64, False, None):
        saved.write_text(json.dumps(dict(data, raw_sha256=bad)), encoding="utf-8")
        with pytest.raises(ValueError, match="raw_sha256"):
            project.run("generate")


@pytest.mark.parametrize(
    "options, hint",
    [
        (["generate", "-DTRACE", "--stdout"], "parse"),
        (["transform", "--define", "TRACE=1"], "parse"),
        (["generate", "--transform", "rules.yaml"], "transform command"),
        (["generate", "--transformations", "missing.yaml"], "transform command"),
        (["parse", "--transform", "rules.yaml"], "transform command"),
        (["parse", "--transformations", "invalid.yaml"], "transform command"),
        (["parse", "--template", "layout.j2"], "generate"),
        (["parse", "--var", "label=api"], "generate"),
        (["transform", "--template", "layout.j2"], "generate"),
        (["transform", "--var", "label=api"], "generate"),
        (["transform", "-j", "2"], "parse"),
        (["generate", "--jobs", "auto"], "parse"),
        (["--stdin", "app.c", "-j1"], "source directory"),
    ],
)
def test_commands_reject_ignored_overrides(folder, capsys, options, hint):
    Path("invalid.yaml").write_text("transformations: [")
    Path("rules.yaml").write_text(
        "transformations: {rename: {functions: {'^run$': start}}}\n"
    )
    assert main([str(folder)]) == 0
    saved = {p: p.read_bytes() for p in Path("out").rglob("*") if p.is_file()}
    capsys.readouterr()
    with pytest.raises(SystemExit) as exc:
        main([str(folder), *options])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert options[0] in captured.err and hint in captured.err
    assert {p: p.read_bytes() for p in Path("out").rglob("*") if p.is_file()} == saved


def test_snapshot_overrides_apply_in_their_own_stages(folder, capsys):
    Path("rules.yaml").write_text(
        "transformations: {rename: {functions: {'^trace$': report}}}\n"
    )
    args = [str(folder)]
    assert main([*args, "generate", "--print-config", "-DTRACE"]) == 0
    assert json.loads(capsys.readouterr().out)["defines"]["TRACE"] == 1
    rules = ["--transformations", "rules.yaml"]
    assert main([*args, "parse", "--print-config", *rules]) == 0
    assert "report" in capsys.readouterr().out
    assert main([*args, "parse", "-DTRACE", "-j1"]) == 0
    assert main([*args, "transform", "--transform", "rules.yaml"]) == 0
    capsys.readouterr()
    assert main([*args, "generate", "--stdout"]) == 0
    assert "report()" in capsys.readouterr().out
