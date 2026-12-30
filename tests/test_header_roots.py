"""One root selection for CLI, directory, in-memory and saved-model rendering."""

import json
from pathlib import Path

import pytest

from c2puml import ConfigError, Project
from c2puml.main import main

SOURCES = {
    "api/motor.h": '#include "types.h"\nvoid Motor_start(void);',
    "api/types.h": '#include "common.h"\ntypedef int State;',
    "api/common.h": "typedef char Byte;",
    "motor.c": '#include "motor.h"\nvoid Motor_start(void) {}',
    "other.c": "void private_impl(void) {}",
}


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, source in SOURCES.items():
        path = tmp_path / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    config = tmp_path / "view.yaml"
    config.write_text(
        "source_folders: [src]\n"
        "include_depth: 2\n"
        "transformations: {rename: {functions: {'^Motor_': 'Motor_API_'}}}\n"
        "profiles: {public: {render: {roots: ['other.c'], header: 'title Motor'}}}\n"
    )
    return config


def test_header_root_on_disk_and_in_memory_keeps_dependencies(tree):
    project = Project.load(tree, profile="public", roots="api/motor.h")
    result = project.run()
    assert result.diagrams == project.render_sources(SOURCES).diagrams
    assert list(result.diagrams) == ["motor.puml"]
    assert set(result.model.files) == {Path(name).name for name in SOURCES}
    text = result.single()
    assert "title Motor" in text and "Motor_API_start()" in text
    assert "HEADER_MOTOR --> HEADER_TYPES" in text
    assert "HEADER_TYPES --> HEADER_COMMON" in text
    assert "<<source>>" not in text and "private_impl()" not in text
    assert not Path("output").exists()


def test_explicit_header_can_be_used_without_config_or_source_flags(tree, capsys):
    assert main(["--root", "src/api/motor.h", "--stdout"]) == 0
    text = capsys.readouterr().out
    assert "Motor_start()" in text and "HEADER_MOTOR --> HEADER_TYPES" in text
    assert "HEADER_COMMON" not in text
    assert not Path("output").exists()


def test_explicit_paths_and_patterns_work_with_source_folders(tree, capsys):
    for name in ["motor.h", "api/motor.h", "src/api/motor.h", r"api\motor.h"]:
        assert main(["-s", "src", "--root", name, "--stdout"]) == 0
        assert "HEADER_MOTOR --> HEADER_TYPES" in capsys.readouterr().out
    result = Project.load(tree, roots=tree.parent / "src/api/motor.h").run()
    assert "Motor_API_start()" in result.single()


def test_repeatable_roots_override_profile_and_generate_only_selected_files(
    tree, capsys
):
    args = [str(tree), "--profile", "public", "--root", "api/m*.h", "--root", "types.h"]
    assert main([*args, "--print-config"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["render"]["roots"] == ["api/m*.h", "types.h"]
    assert main([*args, "--diagrams-only"]) == 0
    assert {p.name for p in Path("output").iterdir()} == {"motor.puml", "types.puml"}
    assert "title Motor" in Path("output/motor.puml").read_text()


@pytest.mark.parametrize("stage", ["parse", "build"])
def test_generate_rebuilds_include_graph_without_replaying_transformations(
    tree, stage, capsys
):
    Project.load(tree).run(stage, write=True)
    saved = {p: p.read_bytes() for p in Path("output").glob("*.json")}
    Path("src").rename("unavailable")
    assert main(["generate", str(tree), "--root", "motor.h", "--stdout"]) == 0
    text = capsys.readouterr().out
    expected = "Motor_start()" if stage == "parse" else "Motor_API_start()"
    assert expected in text and "Motor_API_API_start()" not in text
    assert "HEADER_TYPES --> HEADER_COMMON" in text
    assert saved == {p: p.read_bytes() for p in saved}


def test_missing_root_cannot_silently_leave_a_partial_build(tree, capsys):
    assert main([str(tree), "--root", "motor.h", "--root", "absent.h"]) == 1
    assert "absent.h" in capsys.readouterr().out
    assert not Path("output").exists()
    with pytest.raises(ConfigError, match="render.roots"):
        Project.load(tree, roots=[])


def test_init_persists_header_selection(tree, capsys):
    assert main(["init", "-s", "src", "--root", "*.h"]) == 0
    assert main(["check"]) == 0
    assert "Would write 3 diagram(s)" in capsys.readouterr().out


def test_literal_header_path_can_contain_glob_characters(tree, capsys):
    path = Path("src/api/motor[1].h")
    path.write_text("void port_one(void);")
    path.with_name("motor1.h").write_text("void other_port(void);")
    assert main(["--root", str(path), "--stdout"]) == 0
    text = capsys.readouterr().out
    assert "port_one()" in text and "other_port()" not in text


def test_missing_literal_path_does_not_match_an_unrelated_basename(tree, capsys):
    assert main(["-s", "src", "--root", "src/motor.h", "--stdout"]) == 1
    assert "src/motor.h" in capsys.readouterr().err
    assert main(["--root", "*.h", "--stdout"]) == 1
    assert "-s SOURCE_DIR" in capsys.readouterr().err


def test_overlapping_selectors_for_one_header_produce_one_diagram():
    roots = ["api/motor.h", "motor.h", "api/m*.h", "motor.[ch]"]
    project = Project.load(roots=roots)
    result = project.render_sources({"api/motor.h": SOURCES["api/motor.h"]})
    assert list(result.diagrams) == ["motor.puml"]
    assert project.config.render["roots"] == roots
    with pytest.raises(ValueError, match="missing"):
        Project.load(roots=["api/*.h", "missing/*.h"]).render_sources(SOURCES)


def test_combined_header_and_source_roots_use_their_own_names(tree):
    project = Project.load(tree, roots=["motor.c", "motor.h"])
    project.config.render["filename"] = "{{ root.name }}.puml"
    assert list(project.run().diagrams) == ["motor.c.puml", "motor.h.puml"]


def test_explicit_transform_roots_must_match_before_writing(tree, capsys):
    Project.load(tree).run("parse", write=True)
    assert main(["transform", str(tree), "--root", "missing.h"]) == 1
    assert "missing.h" in capsys.readouterr().out
    assert not Path("output/model_transformed.json").exists()


def test_equivalent_header_paths_are_deduplicated(tree):
    project = Project.load(tree, roots=["motor.h", "./motor.h", "motor.h"])
    assert project.config.render["roots"] == ["motor.h"]
    assert list(project.run().diagrams) == ["motor.puml"]


@pytest.mark.parametrize(
    "selection, expected",
    [
        ("recursive_search: false", "motor.h"),
        ("file_filters: {exclude: ['^api/']}", "motor.h"),
        ("recursive_search: true", "api/motor.h"),
    ],
)
def test_existing_root_uses_first_selected_source_folder(
    tree, capsys, selection, expected
):
    tree.write_text(f"source_folders: [src, src/api]\n{selection}\n")
    path = Path("src/api/motor.h")
    project = Project.load(tree, roots=path.resolve())
    assert project.config.render["roots"] == [expected]
    result = project.run("check")
    assert result.model.files["motor.h"].relative_path == expected
    assert "HEADER_MOTOR --> HEADER_TYPES" in result.single()
    assert main([str(tree), "--root", str(path), "--stdout"]) == 0
    assert capsys.readouterr().out == result.single()


def test_explicit_subfolder_inside_skipped_directory(tree):
    nested = Path("src/node_modules/vendor")
    nested.mkdir(parents=True)
    path = nested / "device.h"
    path.write_text("void device_init(void);")
    project = Project.load(sources=["src", nested], roots=path)
    assert "device_init()" in project.run().single()


def test_filtered_literal_root_cannot_select_a_different_file(tree):
    other = Path("other/src/api")
    other.mkdir(parents=True)
    (other / "motor.h").write_text("void wrong(void);")
    tree.write_text(
        "source_folders: [src, other]\nfile_filters: {exclude: ['^api/']}\n"
    )
    with pytest.raises(ValueError, match="No file matches"):
        Project.load(tree, roots="src/api/motor.h").run()


@pytest.mark.parametrize("source", ["src/api/motor.h", "src/missing"])
def test_init_checks_all_sources_before_creating_files(tree, capsys, source):
    args = ["init", "-c", "settings/view.yaml", "--template", "styles/view.j2"]
    assert main([*args, "-s", "src", "--source", source]) == 1
    message = capsys.readouterr().out
    assert Path(source).name in message and "--root" in message
    assert not Path("settings").exists()
    assert not Path("styles").exists()


@pytest.mark.parametrize("ext", ["yaml", "json"])
def test_init_single_header_in_nested_directory(tree, ext):
    path = Path(f"settings/view.{ext}")
    args = ["init", "-c", str(path), "-s", "src/api", "--root", "motor.h"]
    assert main(args) == 0
    assert main(["check", "-c", str(path)]) == 0
    assert "Motor_start" in Project.load(path).run().single()
    saved = path.read_bytes()
    assert main(args) == 1
    assert path.read_bytes() == saved


def test_default_header_only_hint_and_recovery(tree, capsys):
    headers = {name: text for name, text in SOURCES.items() if name.endswith(".h")}
    with pytest.raises(ValueError, match=r"Project.load\(roots='\*\.h'\)"):
        Project.load().render_sources(headers)
    assert main(["-s", "src/api", "--diagrams-only"]) == 1
    assert "--root '*.h'" in capsys.readouterr().out
    assert not Path("output").exists()
    assert main(["-s", "src/api", "--root", "*.h", "--diagrams-only"]) == 0
    result = Project.load(roots="*.h").render_sources(headers)
    assert len(result.diagrams) == 3
    for name, text in result.diagrams.items():
        assert (Path("output") / name).read_text() == text


def test_header_hint_respects_configured_roots(tree):
    with pytest.raises(ValueError, match="render.roots") as exc:
        Project.load(tree, profile="public").render_sources(
            {"api.h": "void run(void);"}
        )
    assert "--root '*.h'" not in str(exc.value)


@pytest.mark.parametrize("root", [Path("src/motor.h"), "./motor.h", r".\motor.h"])
def test_filtered_disk_root_cannot_fall_back_to_same_basename(
    tree, capsys, monkeypatch, root
):
    Path("src/motor.h").write_text("void Excluded(void);")
    tree.write_text("source_folders: [src]\nfile_filters: {include: ['^api/']}\n")
    if isinstance(root, str):
        monkeypatch.chdir("src")
    project = Project.load(tree, roots=root)
    with pytest.raises(ValueError, match="motor.h"):
        project.run(write=True)
    for stage in (["check", "--json"], ["--stdout"]):
        assert main([*stage, "-c", str(tree), "--root", str(root)]) == 1
        result = capsys.readouterr()
        if "--json" in stage:
            assert json.loads(result.out)["ok"] is False
        else:
            assert not result.out and "motor.h" in result.err
    assert not (tree.parent / "output").exists()
    logical = Project.load(tree, roots="motor.h")
    assert "Motor_start()" in logical.run().single()
    assert "Motor_start()" in project.render_sources(SOURCES).single()


def test_existing_root_identity_survives_repeated_builds(tree):
    path = Path("src/controller.h")
    path.write_text("void Intended(void);")
    project = Project.load(tree, roots=path)
    assert "Intended()" in project.run(write=True).single()
    path.unlink()
    Path("src/api/controller.h").write_text("void Different(void);")
    with pytest.raises(ValueError, match="controller.h"):
        project.run(write=True)
    assert "Intended()" in project.run("generate").single()


def test_file_rename_cannot_redirect_a_physical_root(tree):
    tree.write_text(
        "source_folders: [src]\n"
        "transformations: {rename: {files: {'^motor.c$': other.c, '^other.c$': motor.c}}}\n"
    )
    with pytest.raises(ValueError, match="requested root"):
        Project.load(tree, roots="src/motor.c").run()
    assert "private_impl()" in Project.load(tree, roots="motor.c").run().single()


@pytest.mark.parametrize("root", ["./motor.h", r".\motor.h"])
def test_existing_cwd_root_outside_sources_cannot_select_a_namesake(tree, root, capsys):
    Path("motor.h").write_text("void Intended(void);")
    logical = Project.load(tree, profile="public", roots="motor.h")
    expected = logical.run(write=True).single()
    assert "Motor_API_start()" in expected
    project = Project.load(tree, profile="public", roots=root)
    with pytest.raises(ValueError, match="requested root"):
        project.run(write=True)
    args = ["check", "-c", str(tree), "--profile", "public", "--up-to-date", "--json"]
    assert main([*args, "--root", "motor.h"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main([*args, "--root", root]) == 1
    assert "requested root" in json.loads(capsys.readouterr().out)["error"]
    assert project.run("generate").single() == expected
    assert project.render_sources(SOURCES).single() == expected


def test_file_specific_paths_merge_before_profile_selection(tree):
    Path("base.yaml").write_text(
        "source_folders: [src]\n"
        "file_specific:\n"
        "  motor.h: {include_depth: 0}\n"
        "  api/motor.h: {include_depth: 2, include_filter: ['^types\\.h$']}\n"
    )
    tree.write_text(
        "extends: base.yaml\nprofiles:\n"
        "  public:\n    file_specific:\n"
        "      'api\\motor.h': {include_filter: []}\n"
    )
    args = ["-c", str(tree), "--profile", "public", "--root", "motor.h"]
    assert main(args) == 0
    assert main(["check", *args, "--up-to-date"]) == 0
    project = Project.load(tree, profile="public", roots="motor.h")
    text = project.run("generate").single()
    assert "HEADER_TYPES --> HEADER_COMMON" in text
    assert text == project.render_sources(SOURCES).single()
    assert "HEADER_COMMON" not in Project.load(tree, roots="motor.h").run().single()


def test_file_specific_edits_keep_literal_keys_and_reject_collisions():
    project = Project.load()
    files = {"lib/a+b[1].c": '#include "types.h"', "types.h": "int x;"}
    project.config.file_specific = {
        "a+b[1].c": {"include_depth": 1},
        r"lib\a+b[1].c": {"include_depth": 0},
    }
    assert "HEADER_TYPES" not in project.render_sources(files).single()
    project.config.file_specific["lib/a+b[1].c"] = {"include_depth": 1}
    with pytest.raises(ConfigError, match="file_specific.*Duplicate key"):
        project.render_sources(files)


@pytest.mark.parametrize("prefix", ["./", ".\\"])
def test_file_specific_top_level_path_is_not_a_basename(prefix):
    project = Project.load()
    project.config.file_specific = {
        "app.c": {"include_depth": 1},
        prefix + "app.c": {"include_depth": 0},
    }

    def render(name):
        return project.render_sources(
            {name: '#include "types.h"', "types.h": "int x;"}
        ).single()

    assert "HEADER_TYPES" not in render("app.c")
    assert "HEADER_TYPES" not in render("./app.c")
    assert "HEADER_TYPES" in render("lib/app.c")
    project.config.file_specific[prefix + "lib/app.c"] = {"include_depth": 0}
    assert "HEADER_TYPES" not in render("lib/app.c")
    project.config.file_specific["lib/app.c"] = {}
    with pytest.raises(ConfigError, match="file_specific.*Duplicate key"):
        render("lib/app.c")
