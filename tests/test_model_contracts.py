"""Model dependencies follow C names and JSON preserves the public wire format."""

from __future__ import annotations

import json

import pytest

from c2puml import Project, ProjectModel


@pytest.mark.parametrize(
    ("kind", "body"), [("struct", "int x;"), ("union", "long y;"), ("enum", "ON, OFF")]
)
def test_explicit_tag_and_ordinary_name_are_distinct(kind: str, body: str) -> None:
    result = Project.load(roots="types.h").render_sources(
        {
            "types.h": f"""
                typedef {kind} Tag {{ {body} }} Public;
                typedef int Tag;
                typedef {kind} Tag *Handle;
                struct Owner {{ const {kind} Tag *ref; }};
                union Other {{ Tag data; }};
            """
        }
    )
    file = result.model.files["types.h"]
    assert file.structs["Owner"].uses == ["Public"]
    assert file.unions["Other"].uses == ["Tag"]
    assert file.aliases["Handle"].uses == ["Public"]
    assert "TYPEDEF_OWNER ..> TYPEDEF_PUBLIC" in result.single()
    assert "TYPEDEF_OWNER ..> TYPEDEF_TAG" not in result.single()


def test_explicit_tag_prefers_local_definition_and_avoids_guessing() -> None:
    sources = {
        "api.h": "typedef struct Impl {int id;} Object;",
        "view.h": '#include "api.h"\nstruct View { struct Impl *handle; };',
    }
    project = Project.load(roots="view.h")
    view = project.render_sources(sources)
    assert view.model.files["view.h"].structs["View"].uses == ["Object"]
    assert "TYPEDEF_VIEW ..> TYPEDEF_OBJECT" in view.single()
    sources["unrelated.h"] = """
        typedef struct Impl {double id;} Other;
        struct Local { struct Impl *handle; };
    """
    model = project.render_sources(sources).model
    assert model.files["unrelated.h"].structs["Local"].uses == ["Other"]
    # The unrelated tag is outside this translation unit's include graph.
    assert model.files["view.h"].structs["View"].uses == ["Object"]
    sources["view.h"] = '#include "bridge.h"\nstruct View { struct Impl *handle; };'
    sources["bridge.h"] = '#include "api.h"\n#include "view.h"'
    assert project.render_sources(sources).model.files["view.h"].structs[
        "View"
    ].uses == ["Object"]
    sources["bridge.h"] += '\n#include "unrelated.h"'
    assert (
        project.render_sources(sources).model.files["view.h"].structs["View"].uses == []
    )


@pytest.mark.parametrize("indent", [None, 2])
def test_model_keys_remain_canonical_after_loading_unsorted_input(
    indent: int | None,
) -> None:
    model = ProjectModel.from_dict(
        {
            "source_folder": ".",
            "files": {
                "z.h": {
                    "file_path": "z.h",
                    "structs": {"Z": {"uses": ["Y", "A"]}, "A": {}},
                    "enums": {"Y": {"values": ["YES", "NO"]}, "B": {}},
                    "aliases": {"ID": "int", "Byte": "char"},
                    "unions": {"U": {}, "C": {}},
                    "anonymous_relationships": {"Z": ["Y", "B"], "A": ["U", "C"]},
                    "functions": [{"name": "work", "return_type": "void"}],
                },
                "a.h": {"file_path": "a.h"},
            },
        }
    )
    before = model.to_bytes(indent=indent)
    decoded = json.loads(before)
    assert (
        before
        == json.dumps(
            decoded,
            sort_keys=True,
            ensure_ascii=False,
            indent=indent,
            separators=(",", ":") if indent is None else None,
        ).encode()
    )
    assert ProjectModel.from_dict(decoded).to_bytes(indent=indent) == before
    assert list(model.files) == ["z.h", "a.h"]
    file = model.files["z.h"]
    assert file.structs["Z"].uses == ["Y", "A"]
    assert file.anonymous_relationships["Z"] == ["Y", "B"]


def test_tag_spelling_survives_ordinary_typedef_renames() -> None:
    from c2puml import Config

    project = Project(
        Config(
            render={"roots": ["api.h"]},
            transformations={
                "rename": {
                    "typedef": {"^Tag$": "Count"},
                    "structs": {"^State$": "Status"},
                }
            },
        )
    )
    result = project.render_sources(
        {
            "api.h": """
        typedef struct Tag {int x;} Public;
        typedef int Tag;
        struct State {int index;};
        struct Owner {struct Tag *record; Tag value; struct State *state;};
    """
        }
    )
    owner = result.model.files["api.h"].structs["Owner"]
    assert [field.type for field in owner.fields] == [
        "struct Tag *",
        "Count",
        "struct Status *",
    ]
    assert owner.uses == ["Count", "Public", "Status"]
