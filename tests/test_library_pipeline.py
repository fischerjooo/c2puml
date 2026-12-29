"""Public stage boundaries must agree for files, strings and saved models."""

import os
from pathlib import Path
from typing import get_type_hints

import pytest

from c2puml import Config, Parser, Project, ProjectModel, Transformer
from c2puml.core.parser import DuplicateFilenameError
from c2puml.outputs import validate_destinations, write_outputs

SOURCES = {
    "src/main.c": '#include "api.h"\nvoid run(void) {}',
    "inc/api.h": '#include "shared.h"\nvoid api_run(void);',
    "inc/shared.h": "typedef int Value;",
}


def test_parse_sources_returns_raw_model_without_transforming() -> None:
    config = Config(
        project_name="Demo",
        file_filters={"exclude": ["^ignore/"]},
        transformations={"rename": {"functions": {"^api_": ""}}},
    )
    inputs = {**SOURCES, "ignore/api.h": "int hidden;"}
    raw = Parser().parse_sources(inputs, config=config)
    assert raw.project_name == "Demo"
    assert list(raw.files) == ["api.h", "main.c", "shared.h"]
    assert raw.files["api.h"].functions[0].name == "api_run"
    assert not raw.files["main.c"].include_relations_resolved
    assert (
        Project(config).render_sources(inputs).model.files["api.h"].functions[0].name
        == "run"
    )
    assert get_type_hints(Parser.parse_sources)["return"] is ProjectModel
    assert get_type_hints(Parser.parse_model)["return"] is ProjectModel


def test_duplicate_paths_across_source_folders(tmp_path: Path) -> None:
    folders = [tmp_path / name for name in ("board", "vendor")]
    for folder in folders:
        folder.mkdir()
        (folder / "api.h").write_text("void run(void);", encoding="utf-8")
    with pytest.raises(DuplicateFilenameError, match="common parent.*Diagram roots"):
        Parser().parse_model([str(folder) for folder in folders])
    with pytest.raises(DuplicateFilenameError, match="exclude one source-relative"):
        Parser().parse_model([str(tmp_path)])


def test_duplicate_basenames_report_both_logical_paths() -> None:
    with pytest.raises(DuplicateFilenameError, match=r"one/api\.h.*two/api\.h"):
        Project.load().render_sources({r"one\api.h": "", "two/api.h": ""})
    with pytest.raises(DuplicateFilenameError):
        Parser().parse_sources({r"one\api.h": "", "one/api.h": "int different;"})


@pytest.mark.parametrize("stage", ["build", "parse"])
@pytest.mark.parametrize("profile", ["api", "deep", "filtered"])
def test_generate_applies_profile_include_rules_without_rereading_sources(
    tmp_path: Path, stage: str, profile: str
) -> None:
    for name, text in SOURCES.items():
        path = tmp_path / "source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        "source_folders: [source]\n"
        "profiles:\n"
        "  api: {include_depth: 0, render: {roots: [api.h]}}\n"
        "  deep: {include_depth: 2}\n"
        "  filtered: {file_specific: {main.c: {include_filter: [other.h]}}}\n",
        encoding="utf-8",
    )
    Project.load(config).run(stage, write=True)
    view = Project.load(config, profile=profile)
    fresh = view.run()
    (tmp_path / "source").rename(tmp_path / "gone")
    saved = view.run("generate")
    assert saved.diagrams == fresh.diagrams
    assert saved.model.to_bytes() == fresh.model.to_bytes()


def test_inline_compilation_is_reused_and_settings_stay_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from jinja2 import Environment

    calls = []
    compile_template = Environment.from_string

    def track(self, source, *args, **kwargs):
        calls.append(source)
        return compile_template(self, source, *args, **kwargs)

    monkeypatch.setattr(Environment, "from_string", track)
    settings = Config(
        render={"header": "title {{ variables.x }}", "variables": {"x": 1}}
    )
    project = Project(settings)
    assert "title 1" in project.render_sources(SOURCES).single()
    settings.render["variables"]["x"] = True
    assert "title True" in project.render_sources(SOURCES).single()
    assert len(calls) == 1
    settings.render["header"] = "title {{ root.name }}"
    assert "title main.c" in project.render_sources(SOURCES).single()
    assert "title demo.c" in project.render_sources({"demo.c": ""}).single()
    assert len(calls) == 2


def test_repeated_project_runs_see_template_and_include_edits(tmp_path: Path) -> None:
    layout = tmp_path / "layout.j2"
    partial = tmp_path / "partial.j2"
    layout.write_text("{% include 'partial.j2' %}", encoding="utf-8")
    partial.write_text("before", encoding="utf-8")
    project = Project.load(template=layout)
    assert project.render_sources(SOURCES).single() == "before"
    partial.write_text("after", encoding="utf-8")
    assert project.render_sources(SOURCES).single() == "after"
    layout.write_text("direct", encoding="utf-8")
    assert project.render_sources(SOURCES).single() == "direct"


def test_output_conflicts_and_symlinks_checked_for_all_nested_paths(
    tmp_path: Path,
) -> None:
    output = tmp_path / "out"
    other = tmp_path / "other"
    other.mkdir()
    output.mkdir()
    try:
        (output / "link").symlink_to(other, target_is_directory=True)
        (output / "alias.puml").symlink_to(other / "missing.puml")
    except OSError:
        pytest.skip("symlinks are unavailable")
    for name in ("link/nested/main.puml", "alias.puml"):
        with pytest.raises(ValueError, match="symbolic link"):
            write_outputs(output, {"ok.puml": b"first", name: b"bad"}, set())
    assert not (output / "ok.puml").exists()
    assert not list(other.iterdir())
    with pytest.raises(ValueError):
        validate_destinations(output, ["Docs/one.puml", "docs"], set())


def test_fast_and_strict_root_selection_agree_with_case_sensitive_globs() -> None:
    from fnmatch import fnmatchcase

    from c2puml import FileModel
    from c2puml.core.rendering import relative_path, select_roots

    files = [
        FileModel(name, relative_path=path)
        for name, path in [
            ("sensor.h", "api/sensor.h"),
            ("unit.c", "src/unit.c"),
            ("main.C", "main.C"),
            ("net.hpp", "src/net.hpp"),
            ("misc.h", r"inc\misc.h"),
        ]
    ]
    for patterns in (
        ["*.c"],
        ["*.h", "*.hpp"],
        ["*inc/misc.h"],
        ["*"],
        ["?nit.c", "main.[CH]"],
        ["unit.c", "src/*.c", "*.h"],
    ):
        expected = [
            file
            for file in files
            if any(
                fnmatchcase(file.name, pattern)
                or fnmatchcase(relative_path(file), pattern)
                for pattern in patterns
            )
        ]
        assert select_roots(files, patterns) == expected
        assert select_roots(files, patterns, strict=True) == expected


def test_saved_graph_is_preserved_unless_an_include_option_is_supplied(
    tmp_path: Path,
) -> None:
    config = Config(output_dir=str(tmp_path), include_depth=2)
    result = Project(config).render_sources(SOURCES)
    result.model.save(tmp_path / "model_transformed.json")
    default = Project.load(output=tmp_path)
    assert default.run("generate").diagrams == result.diagrams
    default.config.include_depth = 0
    assert "HEADER_API" not in default.run("generate").single()
    direct = Project(Config(output_dir=str(tmp_path), include_depth=1))
    assert "HEADER_API" in direct.run("generate").single()
    assert "HEADER_SHARED" not in direct.run("generate").single()


@pytest.mark.parametrize("alias", ["direct", "symlink", "hardlink"])
def test_standalone_stages_preserve_loaded_inputs(tmp_path, alias):
    source = tmp_path / "main.c"
    source.write_text("void Api_Run(void);")
    layers = tmp_path / "settings"
    layers.mkdir()
    rules = layers / "rules.json"
    original = b'{"source_folders":["."],"transformations":{"rename":{"functions":{"^Api_":""}}}}'
    rules.write_bytes(original)
    child = tmp_path / "child.yaml"
    child.write_text("extends: settings/rules.json")
    target = rules
    if alias != "direct":
        target = tmp_path / "alias.json"
        try:
            if alias == "symlink":
                target.symlink_to(rules)
            else:
                os.link(rules, target)
        except OSError as exc:
            pytest.skip(f"Cannot create {alias}: {exc}")

    parser = Parser()
    folders = [str(tmp_path)]
    model = tmp_path / ".snapshot"
    parser.parse(folders, str(model))
    config = Config.load(child)
    with pytest.raises(ValueError, match="overwrite an input"):
        parser.parse(folders, str(target), config=config)
    for settings in (config, child, layers):
        with pytest.raises(ValueError, match="overwrite an input"):
            Transformer().transform(model, settings, target)
    assert rules.read_bytes() == target.read_bytes() == original


def test_standalone_saves_preserve_sources_and_allow_in_place_transform(tmp_path):
    source = tmp_path / "main.c"
    source.write_text("void Api_Run(void);")
    folders = [str(tmp_path)]
    parser = Parser()
    with pytest.raises(ValueError, match="overwrite an input"):
        parser.parse(folders, str(source))
    assert source.read_text() == "void Api_Run(void);"
    model = tmp_path / ".snapshot"
    parser.parse(folders, str(model))
    config = {"transformations": {"rename": {"functions": {"^Api_": ""}}}}
    with pytest.raises(ValueError, match="non-empty output"):
        Transformer().transform(model, config, "")
    assert ProjectModel.load(model).files["main.c"].functions[0].name == "Api_Run"
    assert Transformer().transform(model, config) == model
    assert ProjectModel.load(model).files["main.c"].functions[0].name == "Run"


@pytest.mark.parametrize("failure", ["short", "interrupt", "replace"])
def test_interrupted_transform_preserves_model(tmp_path, monkeypatch, failure):
    path = tmp_path / ".model"
    Parser().parse_sources({"a.h": "void Api_Run(void);"}).save(path)
    original = path.read_bytes()
    write = Path.write_bytes

    def partial_write(target, data):
        count = write(target, data[:10])
        if failure == "interrupt":
            raise KeyboardInterrupt
        return count

    def locked(source, target):
        assert target == path.resolve()
        assert ProjectModel.load(source).files["a.h"].functions[0].name == "Run"
        raise PermissionError("locked")

    if failure == "replace":
        monkeypatch.setattr(os, "replace", locked)
    else:
        monkeypatch.setattr(Path, "write_bytes", partial_write)
    with pytest.raises(KeyboardInterrupt if failure == "interrupt" else OSError):
        Transformer().transform(
            path, {"transformations": {"rename": {"functions": {"^Api_": ""}}}}
        )
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_model_save_respects_existing_permissions(tmp_path):
    model = Parser().parse_sources({"main.c": "int main(void);"})
    path = tmp_path / "saved.json"
    with pytest.raises(FileNotFoundError):
        model.save(tmp_path / "missing" / path.name)
    path.write_bytes(b"original")
    path.chmod(0o444)
    try:
        with pytest.raises(PermissionError):
            model.save(path)
        assert path.read_bytes() == b"original"
    finally:
        path.chmod(0o640)
    mode = path.stat().st_mode
    model.save(path, indent=2)
    assert path.stat().st_mode == mode
    assert path.read_bytes() == model.to_bytes(indent=2)


def test_model_save_follows_symlink(tmp_path):
    target = tmp_path / "model.json"
    target.write_bytes(b"old")
    link = tmp_path / "current"
    try:
        link.symlink_to(target.name)
    except OSError as exc:
        pytest.skip(f"Cannot create symlink: {exc}")
    model = Parser().parse_sources({"a.h": "void run(void);"})
    model.save(link)
    assert link.is_symlink()
    assert target.read_bytes() == model.to_bytes()


@pytest.mark.parametrize("stage", ["parse", "build"])
def test_saved_name_override_is_a_view_until_transformed(tmp_path, stage):
    from c2puml import Generator

    source = tmp_path / "src"
    source.mkdir()
    (source / "main.c").write_text("int run(void);")
    config = tmp_path / "project.yaml"
    config.write_text(
        "project_name: Alpha\nsource_folders: [src]\noutput_dir: out\n"
        "render: {scope: project, header: 'title {{ project_name }}'}\n"
        "profiles: {renamed: {project_name: Beta}}\n"
    )
    Project.load(config).run(stage, write=True)
    view = Project.load(config, profile="renamed")
    expected = view.run().diagrams
    assert "@startuml Beta" in expected["Beta.puml"]
    assert "title Beta" in expected["Beta.puml"]
    source.rename(tmp_path / "offline")
    out = tmp_path / "out"
    saved = {p: p.read_bytes() for p in out.glob("*.json")}
    result = view.run("generate", write=True)
    assert result.model.project_name == "Beta"
    assert result.diagrams == expected
    assert {p: p.read_bytes() for p in out.glob("*.json")} == saved

    raw = out / "model.json"
    original = ProjectModel.load(raw)
    assert Generator(view.config).render_project(original) == expected
    assert original.project_name == "Alpha"
    assert Project.load(output=out).run("generate").model.project_name == "Alpha"
    view.run("transform", write=True)
    assert raw.read_bytes() == saved[raw]
    assert Project.load(output=out).run("generate").model.project_name == "Beta"
    assert view.run("generate").diagrams == expected


def test_explicit_default_name_and_unsafe_filename_on_saved_model(tmp_path):
    settings = Config(
        output_dir=str(tmp_path), render={"filename": "{{ project_name }}.puml"}
    )
    saved = tmp_path / "model.json"
    model = Parser().parse_sources(SOURCES, Config(project_name="Original"))
    model.save(saved)
    project = Project(settings)
    assert "Original.puml" in project.run("generate").diagrams
    explicit = Config(output_dir=str(tmp_path), project_name=Config().project_name)
    assert Project(explicit).run("generate").model.project_name == "Unknown_Project"
    settings.project_name = "../outside"
    before = saved.read_bytes()
    with pytest.raises(ValueError, match="render.filename"):
        project.run("generate", write=True)
    assert saved.read_bytes() == before
    assert list(tmp_path.iterdir()) == [saved]


def test_filtered_local_header_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    sources = {
        "src/main.c": '#if OFF\n#include "../board/api.h"\n#endif\n#include <../board/api.h>\n#include "../board/api.h"\n',
        "board/api.h": "void board(void);",
        "other/api.h": "void other(void);",
    }
    config = Config(defines={}, file_filters={"exclude": ["^board/"]})
    for name, text in sources.items():
        path = tmp_path / name
        path.parent.mkdir()
        path.write_text(text, encoding="utf-8")
    parser = Parser()
    for model in (
        parser.parse_sources(sources, config),
        parser.parse_model([str(tmp_path)], config=config),
    ):
        assert model.files["api.h"].functions[0].name == "other"
        assert b"_quoted" not in model.to_bytes()
    assert len(caplog.messages) == 2
    for message in caplog.messages:
        assert "main.c:5: Model uses" in message
        assert "other/api.h" in message.replace("\\", "/")
        assert "board/api.h" in message
    caplog.clear()
    parser.parse_model(
        [str(tmp_path), str(tmp_path / "board")],
        config=Config(file_filters={"exclude": ["^board/", "^other/"]}),
    )
    sources["src/main.c"] = '#include <../board/api.h>\n#include "api.h"\n'
    parser.parse_sources(sources, config)
    assert not caplog.messages


def test_local_include_conflicts_are_bounded(caplog: pytest.LogCaptureFixture) -> None:
    config = Config(file_filters={"exclude": ["^board/"]})
    parser = Parser()
    parser.parse_sources(
        {"src/api.h": '#include "../board/api.h"', "board/api.h": ""}, config
    )
    assert not caplog.messages
    sources = {
        f"{folder}/{i}.h": "" for folder in ("board", "other") for i in range(52)
    }
    sources["main.c"] = "".join(f'#include "board/{i}.h"\n' for i in range(52))
    parser.parse_sources(sources, config)
    assert len(caplog.messages) == 51
    assert "suppressed" in caplog.messages[-1]


@pytest.mark.parametrize(
    "stage, destination",
    [("transform", "model_transformed.json"), ("generate", "main.puml")],
)
def test_stage_preserves_linked_input_model(tmp_path, stage, destination):
    project = Project.load(output=tmp_path)
    snapshot = tmp_path / destination
    raw = tmp_path / "model.json"
    data = Parser().parse_sources(SOURCES).to_bytes()
    snapshot.write_bytes(data)
    try:
        raw.symlink_to(snapshot)
    except OSError:
        pytest.skip("symlinks are unavailable")

    project.run(stage)
    with pytest.raises(ValueError, match="overwrite an input"):
        project.run(stage, write=True)
    assert raw.is_symlink() and raw.read_bytes() == data
    assert set(tmp_path.iterdir()) == {snapshot, raw}

    snapshot.rename(tmp_path / "original.json")
    raw.unlink()
    raw.symlink_to(tmp_path / "original.json")
    project.run(stage, write=True)
    assert raw.read_bytes() == data
    assert snapshot.read_bytes() != data
