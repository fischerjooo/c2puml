"""Public stage boundaries must agree for files, strings and saved models."""

from pathlib import Path
from typing import get_type_hints

import pytest

from c2puml import Config, Parser, Project, ProjectModel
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
