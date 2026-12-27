"""Model loading should reject malformed records before diagram generation."""

import json

import pytest

from c2puml.models import ProjectModel


@pytest.mark.parametrize(
    ("bad_data", "location"),
    [
        ({"functions": ["hello"]}, "functions[0]"),
        ({"globals": [None]}, "globals[0]"),
        ({"globals": [{}]}, "globals[0]"),
        ({"includes": "stdio.h"}, "includes"),
        ({"include_relations": [42]}, "include_relations[0]"),
        ({"aliases": {"ID": []}}, "aliases['ID']"),
        ({"enums": {"Mode": {"values": [False]}}}, "enums['Mode'].values[0]"),
        ({"structs": {"Node": "int"}}, "structs['Node']"),
        ({"unions": {"U": {"fields": [2]}}}, "unions['U'].fields[0]"),
        (
            {"structs": {"S": {"methods": [{"parameters": [42]}]}}},
            "structs['S'].methods[0].parameters[0]",
        ),
        ({"anonymous_relationships": {"S": "T"}}, "anonymous_relationships['S']"),
    ],
)
def test_invalid_model_reports_file_and_item(tmp_path, bad_data, location):
    path = tmp_path / "model.json"
    data = {
        "source_folder": ".",
        "files": {"app.c": {"file_path": "app.c", **bad_data}},
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError) as error:
        ProjectModel.load(path)
    assert str(path) in str(error.value)
    assert f"files['app.c'].{location}" in str(error.value)


def test_legacy_model_round_trip(tmp_path):
    record = {
        "file_path": "app.c",
        "aliases": {"ID": "int"},
        "enums": {"Mode": {"values": ["OFF", {"name": "ON", "value": "1"}]}},
        "macros": {},
    }
    model = ProjectModel.from_dict({"project_root": ".", "files": {"app.c": record}})
    file = model.files["app.c"]
    assert file.aliases["ID"].original_type == "int"
    assert [v.name for v in file.enums["Mode"].values] == ["OFF", "ON"]
    path = tmp_path / "model.json"
    model.save(path)
    assert ProjectModel.load(path) == model


@pytest.mark.parametrize("flag", ["is_static", "is_inline", "is_declaration"])
def test_function_flags_are_not_truthy_strings(flag):
    file = {
        "file_path": "app.c",
        "functions": [{"name": "work", "return_type": "void", flag: "false"}],
    }
    with pytest.raises(ValueError, match=flag):
        ProjectModel.from_dict({"project_root": ".", "files": {"app.c": file}})


def test_include_resolution_flag_must_be_boolean():
    file = {"file_path": "app.c", "include_relations_resolved": 1}
    with pytest.raises(ValueError, match="include_relations_resolved"):
        ProjectModel.from_dict({"project_root": ".", "files": {"app.c": file}})
