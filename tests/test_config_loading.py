"""Regression coverage for configuration loading independent of the CLI."""

import json

import pytest

from c2puml import Config, ConfigError, Project
from c2puml.config import load_config_from_path


def test_directory_merges_nested_settings_and_replaces_lists_in_name_order(tmp_path):
    (tmp_path / "20-release.yaml").write_text(
        "file_filters: {exclude: [generated]}\n"
        "file_specific: {main.c: {include_depth: 0}}\n"
        "render: {variables: {team: Release}}\n"
        "source_folders: [release]\n"
    )
    (tmp_path / "10-defaults.json").write_text(
        json.dumps(
            {
                "source_folders": ["src", "test"],
                "file_filters": {"include": ["api"], "exclude": ["internal"]},
                "file_specific": {
                    "main.c": {"include_depth": 2, "include_filter": ["api"]}
                },
                "render": {"variables": {"team": "Internal", "revision": 3}},
            }
        )
    )
    (tmp_path / "notes.md").write_text("ignored")
    config = Config.load(tmp_path)
    assert config.source_folders == ["release"]
    assert config.file_filters == {"include": ["api"], "exclude": ["generated"]}
    assert config.file_specific["main.c"] == {
        "include_depth": 0,
        "include_filter": ["api"],
    }
    assert config.render["variables"] == {"team": "Release", "revision": 3}


def test_extends_paths_relative_to_each_file_and_profile_applied_last(
    tmp_path, monkeypatch
):
    folder = tmp_path / "components"
    folder.mkdir()
    (tmp_path / "base.json").write_text(
        json.dumps(
            {
                "project_roots": ["firmware"],
                "render": {"variables": {"channel": "debug"}},
                "profiles": {
                    "public": {
                        "include_depth": 1,
                        "transformations_01_select": {"keep": {"functions": ["^api_"]}},
                    }
                },
            }
        )
    )
    (folder / "local.yml").write_text("extends: ../base.json\ninclude_depth: 2\n")
    (tmp_path / "theme.yaml").write_text("include_depth: 3\n")
    path = tmp_path / "project.yaml"
    path.write_text(
        "extends: [components/local.yml, theme.yaml]\n"
        "profiles:\n"
        "  public:\n"
        "    render: {variables: {channel: release}}\n"
    )
    monkeypatch.chdir(folder)
    base = load_config_from_path(path)
    assert base == {
        "source_folders": ["firmware"],
        "include_depth": 3,
        "render": {"variables": {"channel": "debug"}},
    }
    public = Config.load(path, profile="public")
    assert public.include_depth == 1
    assert public.render["variables"] == {"channel": "release"}
    assert public.to_dict()["transformations_01_select"]["keep"] == {
        "functions": ["^api_"]
    }
    with pytest.raises(ValueError, match="Unknown profile.*publik.*public"):
        Config.load(path, profile="publik")


def test_extends_cycle_reports_chain(tmp_path):
    (tmp_path / "a.yaml").write_text("extends: b.json\n")
    (tmp_path / "b.json").write_text('{"extends":"a.yaml"}')
    with pytest.raises(ValueError, match="a.yaml -> b.json -> a.yaml"):
        load_config_from_path(tmp_path / "a.yaml")


@pytest.mark.parametrize("suffix", ["json", "yaml"])
def test_duplicate_keys_rejected_including_nested_settings(tmp_path, suffix):
    path = tmp_path / f"bad.{suffix}"
    path.write_text('{"file_filters": {"exclude": [], "exclude": ["api"]}}')
    with pytest.raises(ValueError, match=f"bad.{suffix}.*Duplicate key.*exclude"):
        load_config_from_path(path)


@pytest.mark.parametrize("suffix", ["json", "yml"])
def test_resolved_settings_round_trip_without_mutating_inputs(tmp_path, suffix):
    data = {
        "source_folders": ["."],
        "max_function_signature_chars": 31,
        "transformations_02_api": {
            "file_selection": {"selected_files": ["api"]},
            "rename": {"functions": {r"^sys_(.*)": r"driver_\1"}},
        },
        "render": {"template": "team.j2", "variables": {"title": "Geräte"}},
    }
    config = Config(data)
    settings = config.to_dict()
    assert settings["transformations_02_api"]["file_selection"] == ["api"]
    assert data["transformations_02_api"]["file_selection"] == {
        "selected_files": ["api"]
    }
    settings["render"]["variables"]["title"] = "changed"
    assert config.render["variables"]["title"] == "Geräte"
    path = tmp_path / f"saved.{suffix}"
    config.save(path)
    assert Config.load(path) == config
    assert Config(data, max_function_signature_chars=30) != config


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"source_folders": []}, "At least one source folder"),
        ({"source_folders": ["  "]}, r"source_folders\[0\]"),
        ({"source_folders": "src"}, "source_folders"),
        ({"include_dept": 2}, "include_dept.*include_depth"),
        ({"recursive_search": "false"}, "recursive_search"),
        ({"include_depth": True}, "include_depth"),
        ({"include_depth": -1}, "include_depth"),
        ({"render": []}, "render"),
        ({"file_filters": {"include": ["("]}}, r"file_filters.include\[0\]"),
        ({"file_filters": {"exclude": ["foo", "["]}}, r"file_filters.exclude\[1\]"),
        (
            {"file_specific": {"main.c": {"include_filter": "("}}},
            "main.c.include_filter",
        ),
        ({"transformations": {"file_selection": {"typo": []}}}, "file_selection"),
        ({"transformations": {"remove": {"function": []}}}, "function.*functions"),
        (
            {"transformations_20": {"keep": {"macros": ["("]}}},
            "transformations_20.keep.macros",
        ),
        (
            {"transformations": {"rename": {"functions": {"foo": r"\1"}}}},
            "rename.functions",
        ),
    ],
)
def test_config_errors_identify_file_and_key(tmp_path, data, key):
    path = tmp_path / "broken.json"
    path.write_text(json.dumps({"source_folders": ["src"], **data}))
    with pytest.raises(ValueError, match=f"broken.json.*{key}"):
        Config.load(path)


def test_valid_globs_do_not_mask_invalid_include_patterns():
    with pytest.raises(ConfigError) as error:
        Config(file_filters={"include": ["*.c", "(", "*.h", "["]})
    assert "file_filters.include[1]" in str(error.value)
    assert "file_filters.include[3]" in str(error.value)


def test_legacy_filter_aliases_are_applied_to_paths_and_basenames():
    config = Config(
        project_roots=["src"],
        include_depth_limit=0,
        filters={"remove_files": ["^generated/", r"^local\.c$"]},
        file_filters={"include": ["*.c", r"^api\.h$"]},
    )
    assert config.source_folders == ["src"]
    assert config.include_depth == 0
    assert config._should_include_file("lib/api.h")
    assert config._should_include_file("lib/api.c")
    assert not config._should_include_file("lib/local.c")
    assert not config._should_include_file("generated/main.c")
    assert not config._should_include_file("lib/internal.h")


def test_override_does_not_change_other_files_with_shared_yaml_settings(tmp_path):
    path = tmp_path / "c2puml.yaml"
    path.write_text(
        "file_specific:\n"
        "  a.c: &defaults {include_depth: 2}\n"
        "  b.c: *defaults\n"
        "profiles:\n"
        "  small: {file_specific: {a.c: {include_depth: 0}}}\n"
    )
    settings = load_config_from_path(path, profile="small")
    assert settings["file_specific"] == {
        "a.c": {"include_depth": 0},
        "b.c": {"include_depth": 2},
    }


def test_defines_preserve_macro_names_and_distinguish_empty_from_unset(tmp_path):
    assert Config().defines is None
    assert Config(defines={}).to_dict()["defines"] == {}
    path = tmp_path / "c2puml.yaml"
    path.write_text(
        "source_folders: [src]\n"
        "defines: {ON: 1, OFF: 0, DEBUG: false, _VERSION: '2U'}\n"
        "profiles: {trace: {defines: {DEBUG: true}}}\n"
    )
    assert Config.load(path, profile="trace").defines == {
        "ON": 1,
        "OFF": 0,
        "DEBUG": True,
        "_VERSION": "2U",
    }


@pytest.mark.parametrize(
    "invalid", [[], {"2ND": 1}, {"WITH-SPACE": 0}, {"X": 1.2}, {"X": None}]
)
def test_bad_preprocessor_settings(invalid):
    with pytest.raises(ValueError, match="defines"):
        Config(defines=invalid)


def test_shared_parent_read_once_but_applied_in_declared_order(tmp_path, monkeypatch):
    from c2puml import config

    parent = tmp_path / "common.yaml"
    parent.write_text("project_name: base\nrender: {template: layout.j2}\n")
    left = tmp_path / "left.yaml"
    left.write_text("extends: common.yaml\nproject_name: left\n")
    right = tmp_path / "right.yaml"
    right.write_text("extends: common.yaml\n")
    entry = tmp_path / "project.yaml"
    entry.write_text(
        "extends: [left.yaml, right.yaml]\n"
        "profiles: {summary: {render: {inline: '{{ stem }}'}}}\n"
    )
    reads = []
    original = config._read_file

    def track(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(config, "_read_file", track)
    inputs = set()
    data = config.load_config_from_path(entry, "summary", inputs=inputs)
    assert data == {"project_name": "base", "render": {"inline": "{{ stem }}"}}
    assert inputs == {entry, left, right, parent}
    assert reads.count(parent) == 1
    parent.write_text("project_name: changed\n")
    assert config.load_config_from_path(entry)["project_name"] == "changed"


def test_external_layout_replaces_inherited_inline(tmp_path):
    entry = tmp_path / "project.yaml"
    entry.write_text(
        "render: {inline: '{{ stem }}'}\n"
        "profiles: {api: {render: {template: api.j2}}}\n"
    )
    assert load_config_from_path(entry, "api")["render"] == {"template": "api.j2"}


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e9999"])
def test_json_config_rejects_non_finite_template_values(tmp_path, value):
    path = tmp_path / "invalid.json"
    path.write_text('{"render":{"variables":{"x":' + value + "}}}")
    with pytest.raises(ValueError, match="invalid.json.*Invalid JSON"):
        load_config_from_path(path)


def test_layout_exclusivity_does_not_change_template_variables(tmp_path):
    entry = tmp_path / "project.yaml"
    entry.write_text(
        "render: {variables: {render: {inline: first}}}\n"
        "profiles: {api: {render: {variables: {render: {template: second}}}}}\n"
    )
    variables = load_config_from_path(entry, "api")["render"]["variables"]
    assert variables["render"] == {"inline": "first", "template": "second"}


def test_signature_length_must_be_nonnegative():
    with pytest.raises(ValueError, match="max_function_signature_chars"):
        Config(max_function_signature_chars=-1)


@pytest.mark.parametrize(
    "source, line, column",
    [
        ("defines:\n  TRACE: 1\n  TRACE: 2", 3, 3),
        ('defines: {"😀": 1, ON: 1, ON: 2}', 1, 26),
        ("defines:\n  &key TRACE: 1\n  *key : 2", 3, 3),
        ("project_name: &key TRACE\ndefines: {*key : 1, *key : 2}", 2, 21),
        ("defines:\n  TRACE: ]", 2, 10),
    ],
)
def test_yaml_error_points_to_inherited_file(tmp_path, source, line, column):
    base = tmp_path / "base.yaml"
    base.write_text(source, encoding="utf-8")
    child = tmp_path / "child.yaml"
    child.write_text("extends: base.yaml")
    with pytest.raises(ConfigError) as caught:
        Project.load(child)
    error = caught.value
    assert (error.filename, error.lineno, error.colno) == (str(base), line, column)
    assert f"line {line}, column {column}" in str(error)
    assert "<unicode string>" not in str(error)


@pytest.mark.parametrize(
    "suffix, source, column",
    [
        ("yaml", "transformations:\n  rename: {functions: {a: b, a: c}}", 30),
        ("json", '{\n  "transformations": ]}', 22),
    ],
)
def test_transform_error_location(tmp_path, suffix, source, column):
    rules = tmp_path / f"rules.{suffix}"
    rules.write_text(source)
    with pytest.raises(ConfigError) as caught:
        Project.load(sources=tmp_path, transformations=rules)
    error = caught.value
    assert (error.filename, error.lineno, error.colno) == (str(rules), 2, column)


def test_alias_key_does_not_change_anchor_or_value(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("project_name: &key TRACE\ndefines: {*key : 1, LABEL: *key}")
    assert load_config_from_path(path)["defines"] == {"TRACE": 1, "LABEL": "TRACE"}


def test_quoted_globs_keep_the_installed_yaml_parser(tmp_path):
    import yaml

    if not hasattr(yaml, "CSafeLoader"):
        pytest.skip("Tab separators require LibYAML")
    path = tmp_path / "project.yaml"
    path.write_text("project_name:\t'A & B'\nrender:\n  roots: ['*.h']")
    assert load_config_from_path(path)["project_name"] == "A & B"


def test_reused_project_sees_filter_edits_and_recovers_from_invalid_regex(tmp_path):
    sources = {
        "app.c": '#include "api.h"\nvoid run(void) {}',
        "api.h": "void run(void);",
        "internal.c": "void internal(void) {}",
    }
    for name, text in sources.items():
        (tmp_path / name).write_text(text)
    project = Project.load(sources=tmp_path, output=tmp_path / "out")
    original = project.run().diagrams
    assert set(original) == {"app.puml", "internal.puml"}
    config = project.config
    config.file_filters = {"exclude": ["^internal"]}
    expected = {"app.puml": original["app.puml"]}
    assert project.run().diagrams == expected
    assert project.render_sources(sources).diagrams == expected

    exclude = config.file_filters["exclude"]
    exclude.append("*.h")
    assert "HEADER_API" not in project.render_sources(sources).single()
    exclude.pop()
    assert project.run().diagrams == expected
    config.file_filters["include"] = ["*.h"]
    exclude.append("[")
    with pytest.raises(ConfigError, match="file_filters.exclude"):
        project.run(write=True)
    assert not (tmp_path / "out").exists()
    exclude.pop()
    del config.file_filters["include"]
    assert project.run().diagrams == expected
    config.file_filters.clear()
    assert project.render_sources(sources).diagrams == original


def test_legacy_profile_settings_do_not_mutate_shared_sections(tmp_path):
    (tmp_path / "base.yaml").write_text(
        "file_filters: &files {include: ['*.c']}\n"
        "render: &layout {roots: ['*.c']}\n"
        "profiles:\n"
        "  limited:\n"
        "    file_filters: *files\n"
        "    filters: {remove_files: ['driver.c']}\n"
        "    render: *layout\n"
        "    group_by_visibility: false\n"
        "  full: {file_filters: *files, render: *layout}\n"
    )
    path = tmp_path / "view.yaml"
    path.write_text("extends: base.yaml\n")
    files = {"app.c": "void run(void) {}", "driver.c": "int value;"}
    for profile in (None, "limited", "full"):
        project = Project.load(path, profile=profile)
        result = project.render_sources(files)
        assert ("driver.puml" in result.diagrams) == (profile != "limited")
        assert project.config.render.get("group_by_visibility", True) == (
            profile != "limited"
        )


def test_nested_settings_take_precedence_over_legacy_defaults():
    config = Config(
        group_by_visibility=False,
        render={"group_by_visibility": True},
        filters={"remove_files": ["driver.c"]},
        file_filters={"exclude": []},
    )
    assert config.render["group_by_visibility"] is True
    assert config.includes_file("driver.c")
