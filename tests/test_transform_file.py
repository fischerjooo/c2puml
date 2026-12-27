"""One optional transformation file shared by the CLI and the Python API."""

import io
import json

import pytest

from c2puml import Config, ConfigError, Project
from c2puml.main import main


def test_file_follows_profile_even_when_stage_names_collide(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "main.c").write_text("void old_name(void) {}")
    config = folder / "project.yaml"
    config.write_text(
        "source_folders: [.]\n"
        "transformations: {rename: {functions: {'^old_': pre_}}}\n"
        "profiles:\n"
        "  api:\n"
        "    transformations_2: {rename: {functions: {'^pre_': api_}}}\n"
    )
    rules = tmp_path / "rules.yml"
    rules.write_text(
        "transformations_2: {rename: {functions: {'^public_': ''}}}\n"
        "transformations_1: {rename: {functions: {'^temp_': public_}}}\n"
        "transformations: {rename: {functions: {'^api_': temp_}}}\n"
    )
    monkeypatch.chdir(tmp_path)
    project = Project.load(config, profile="api", transformations="rules.yml")
    assert project.inputs == {config.resolve(), rules.resolve()}
    assert "void name()" in project.run("check").single()
    assert "void api_name()" in Project.load(config, profile="api").run().single()
    restored = Project(Config(project.config.to_dict()))
    assert restored.run().diagrams == project.run().diagrams
    assert not (folder / "output").exists()


def test_stdin_and_memory_use_the_same_standalone_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rules = tmp_path / "api.json"
    rules.write_text(
        json.dumps(
            {
                "transformations": {"keep": {"functions": ["^api_"]}},
                "transformations_2": {"rename": {"functions": {"^api_": ""}}},
            }
        )
    )
    code = "void api_read(void); void debug(void);"
    project = Project.load(transformations=rules, roots="main.h")
    expected = project.render_sources({"main.h": code}).single()
    assert "void read()" in expected and "debug" not in expected
    monkeypatch.setattr("sys.stdin", io.StringIO(code))
    assert main(["--stdin", "main.h", "--transform", "api.json"]) == 0
    captured = capsys.readouterr()
    assert captured.out == expected and not captured.err
    assert list(tmp_path.iterdir()) == [rules]


def test_cli_config_free_and_separate_stages(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app.c").write_text("void wake(void) {}")
    rules = tmp_path / "rule.yaml"
    rules.write_text("transformations_view: {rename: {functions: {'^': prefix_}}}")
    assert main(["-s", ".", "--transformations", "rule.yaml", "--stdout"]) == 0
    diagram = capsys.readouterr().out
    assert "prefix_wake()" in diagram
    assert main(["parse", "-s", "."]) == 0
    assert main(["transform", "--transform", "rule.yaml"]) == 0
    capsys.readouterr()
    assert main(["generate", "--stdout"]) == 0
    assert capsys.readouterr().out == diagram
    assert main(["init", "--transform", "rule.yaml"]) == 1
    assert not (tmp_path / "c2puml.yaml").exists()


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("{}", "Expected transformations"),
        ("[]", "must be a mapping"),
        ("transformations_: {}", "transformations_"),
        ("extends: more.yml", "extends"),
        ("profiles: {}", "profiles"),
        ("transformations: {}\noutput_dir: other", "output_dir"),
        ("transformations: {remove: {functions: ['(']}}", "Invalid regex"),
        ("transformations: {}\ntransformations: {}", "Duplicate key"),
    ],
)
def test_invalid_file_identifies_path_and_field(tmp_path, text, detail):
    rules = tmp_path / "rules.yaml"
    rules.write_text(text)
    with pytest.raises(ConfigError, match=f"rules.yaml.*{detail}"):
        Project.load(transformations=rules)


def test_rules_file_protected_from_model_output(tmp_path):
    (tmp_path / "app.c").write_text("void wake(void) {}")
    rules = tmp_path / "model.json"
    original = '{"transformations": {}}'
    rules.write_text(original)
    project = Project.load(sources=tmp_path, output=tmp_path, transformations=rules)
    with pytest.raises(ValueError, match="overwrite an input file"):
        project.run(write=True)
    assert rules.read_text() == original
    with pytest.raises(ConfigError, match="non-empty path"):
        Project.load(transformations=" ")
