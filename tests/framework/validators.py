"""Assertions shared by CLI scenarios. Scope each file check to that file."""

import json
import re

KINDS = {
    "functions",
    "structs",
    "unions",
    "enums",
    "aliases",
    "globals",
    "macros",
    "includes",
}


MEMBER_CHECKS = {
    kind + suffix for kind in KINDS for suffix in ("", "_exist", "_not_exist")
} | set(
    "struct_fields function_properties function_details struct_details enum_details union_details".split()
)


def names(file, kind):
    items = file[kind]
    if kind in {"globals", "functions"}:
        return [item["name"] for item in items]
    if kind == "macros":
        return [re.match(r"#define\s+(\w+)", item)[1] for item in items]
    return items


def check_members(files, checks):
    for kind in sorted(KINDS):
        present = {name for f in files for name in names(f, kind)}
        required = checks.get(kind, {})
        assert set(required) <= present, kind
        assert set(checks.get(kind + "_exist", [])) <= present, kind
        assert not present.intersection(checks.get(kind + "_not_exist", [])), kind
        if kind in ("structs", "unions", "enums"):
            key = "values" if kind == "enums" else "fields"
            for details in (required, checks.get(kind[:-1] + "_details", {})):
                for name, items in details.items():
                    assert items.keys() == {key}
                    candidates = [f[kind][name] for f in files if name in f[kind]]
                    assert candidates, name
                    assert set(items[key]) <= {
                        item["name"] for item in candidates[0][key]
                    }, name

    for name, fields in checks.get("struct_fields", {}).items():
        assert all(field.keys() == {"name", "type"} for field in fields)
        struct = next(f["structs"][name] for f in files if name in f["structs"])
        assert [(x["name"], x["type"]) for x in struct["fields"]] == [
            (x["name"], x["type"]) for x in fields
        ], name
    for key in ("function_properties", "function_details"):
        for name, properties in checks.get(key, {}).items():
            function = next(
                fn for f in files for fn in f["functions"] if fn["name"] == name
            )
            for prop, expected in properties.items():
                actual = function[prop]
                if prop == "parameters":
                    actual = [p["type"] for p in actual]
                assert actual == expected, (name, prop)


def check_model(model, checks):
    assert checks.keys() <= MEMBER_CHECKS | set(
        "validate_structure project_name file_count expected_files files_exist element_counts files".split()
    )
    files = model["files"]
    if checks.get("validate_structure"):
        assert "project_name" in model
        for file in files.values():
            assert KINDS <= file.keys()
    if "project_name" in checks:
        assert model["project_name"] == checks["project_name"]
    if "file_count" in checks:
        assert len(files) == checks["file_count"]
    for key in ("expected_files", "files_exist"):
        assert set(checks.get(key, [])) <= files.keys()
    for kind, count in checks.get("element_counts", {}).items():
        total = (
            len(files)
            if kind == "files"
            else sum(len(file[kind]) for file in files.values())
        )
        assert total == count, kind
    check_members(files.values(), checks)
    for name, expected in checks.get("files", {}).items():
        assert expected.keys() <= MEMBER_CHECKS, name
        check_members([files[name]], expected)


def check_diagrams(diagrams, checks):
    assert checks.keys() <= set(
        (
            "files_exist files syntax_valid contains_elements not_contains_lines not_contains_elements "
            "contains_lines regex_matches regex_not_matches classes_exist relationships_exist "
            "class_count relationship_count file_count"
        ).split()
    )
    assert set(checks.get("files_exist", [])) <= diagrams.keys()
    for name, expected in checks.get("files", {}).items():
        check_diagrams({name: diagrams[name]}, expected)
    if checks.get("syntax_valid"):
        for name, text in diagrams.items():
            assert text.startswith("@startuml") and text.rstrip().endswith("@enduml"), (
                name
            )

    body = "\n".join(diagrams.values())
    for item in checks.get("contains_elements", []):
        assert item in body
    for key in ("not_contains_lines", "not_contains_elements"):
        for item in checks.get(key, []):
            assert item not in body
    lines = checks.get("contains_lines", [])
    if lines:
        assert any(all(line in text for line in lines) for text in diagrams.values()), (
            lines
        )
    for key in ("regex_matches", "regex_not_matches"):
        for rule in checks.get(key, []):
            assert rule.keys() <= {"pattern", "description"}
            found = re.search(rule["pattern"], body)
            assert bool(found) == (key == "regex_matches"), rule

    classes = re.findall(r'^class "[^"]+" as (\w+) <<([^>]+)>>', body, re.MULTILINE)
    for item in checks.get("classes_exist", []):
        assert item.keys() == {"name", "stereotype"}
        assert (item["name"], item["stereotype"]) in classes
    edges = re.findall(r"^(\w+) (-->|\.\.>|\*--|o--) (\w+)", body, re.MULTILINE)
    for edge in checks.get("relationships_exist", []):
        assert edge.keys() == {"source", "type", "target"}
        assert (edge["source"], edge["type"], edge["target"]) in edges
    for key, items in (
        ("class_count", classes),
        ("relationship_count", edges),
        ("file_count", diagrams),
    ):
        if key in checks:
            assert len(items) == checks[key], key


def check_files(base, checks):
    assert checks.keys() <= {
        "output_dir_exists",
        "files_exist",
        "files_not_exist",
        "json_files_valid",
    }
    if "output_dir_exists" in checks:
        assert (base / checks["output_dir_exists"]).is_dir()
    for path in checks.get("files_exist", []):
        assert (base / path).is_file(), path
    for path in checks.get("files_not_exist", []):
        assert not (base / path).exists(), path
    for path in checks.get("json_files_valid", []):
        json.loads((base / path).read_text(encoding="utf-8"))
