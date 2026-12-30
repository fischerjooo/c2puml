"""Rendering keeps C declarators, selected dependencies and physical lines distinct."""

from __future__ import annotations

import re

import pytest

from c2puml import (
    Config,
    Field,
    FileModel,
    Generator,
    ModelVerifier,
    Project,
    ProjectModel,
    convert,
)


def test_combined_diagram_resolves_repeated_types_through_selected_includes() -> None:
    config = Config(
        include_depth=4,
        render={
            "scope": "project",
            "kinds": ["struct", "alias"],
            "relationships": ["uses"],
        },
    )
    result = Project(config).render_sources(
        {
            "a.h": '#include "bridge.h"\ntypedef int Counter;',
            "bridge.h": '#include "a.h"',
            "b.h": "typedef long Counter;",
            "a.c": '#include "bridge.h"\nstruct Left { Counter value; };',
            "b.c": '#include "b.h"\nstruct Right { Counter value; };',
            "both.c": '#include "a.h"\n#include "b.h"\nstruct Both { Counter value; };',
            "other.c": "struct Unrelated { Counter value; };",
        }
    )
    # Cyclic includes are fine. Do not guess if both definitions or neither
    # are reachable. The include arrows themselves need not be displayed.
    assert [line for line in result.single().splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_LEFT ..> TYPEDEF_COUNTER : <<uses>>",
        "TYPEDEF_RIGHT ..> TYPEDEF_COUNTER_2 : <<uses>>",
    ]
    assert Generator(config).render_project(result.model) == result.diagrams


def test_repeated_types_respect_the_configured_include_depth() -> None:
    source = {
        "a.h": "typedef int Counter;",
        "b.h": "typedef long Counter;",
        "bridge.h": '#include "a.h"',
        "worker.c": '#include "bridge.h"\nstruct Worker { Counter value; };',
    }
    options = {"scope": "project", "roots": ["worker.c", "a.h", "b.h"]}
    limited = Project(Config(include_depth=1, render=options)).render_sources(source)
    full = Project(Config(include_depth=2, render=options)).render_sources(source)
    assert "<<uses>>" not in limited.single()
    assert "TYPEDEF_WORKER ..> TYPEDEF_COUNTER : <<uses>>" in full.single()


def test_callback_typedef_does_not_hide_a_same_named_struct_tag() -> None:
    tag = "struct Action { int event; };"
    callback = "typedef void (*Action)(struct Action *);"
    owner = "struct Owner { Action run; struct Action command; };"
    diagram = convert(tag + callback + owner, filename="actions.h")
    assert diagram == convert(
        "struct Action;" + callback + tag + owner, filename="actions.h"
    )
    assert 'class "struct Action" as TYPEDEF_STRUCT_ACTION <<struct>>' in diagram
    assert 'class "Action" as TYPEDEF_ACTION <<function pointer>>' in diagram
    assert [line for line in diagram.splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_OWNER ..> TYPEDEF_ACTION : <<uses>>",
        "TYPEDEF_OWNER ..> TYPEDEF_STRUCT_ACTION : <<uses>>",
        "TYPEDEF_ACTION ..> TYPEDEF_STRUCT_ACTION : <<uses>>",
    ]


def test_callback_name_and_stereotype_survive_nested_array_bounds() -> None:
    source = """
    typedef int (*Table[sizeof(char[3])])(float);
    typedef int Handler(int (*cb)(char));
    typedef void Consumer(int (*)(char));
    typedef int (*Row)[3];
    int (*items[sizeof(int[4])])(void);
    void submit(int (*callbacks[sizeof(char[3])])(float));
    """
    text = convert(source, filename="handler.h")
    assert "TYPEDEF_TABLE <<function pointer>>" in text
    assert "TYPEDEF_HANDLER <<typedef>>" in text
    assert "TYPEDEF_CONSUMER <<typedef>>" in text
    assert "TYPEDEF_ROW <<typedef>>" in text
    compact = re.sub(r"\s+", "", text)
    assert "int(*items[sizeof(int[4])])(void)" in compact
    assert "voidsubmit(int(*callbacks[sizeof(char[3])])(float))" in compact
    assert text.count("callbacks") == 1
    custom = convert(
        source,
        filename="handler.h",
        config={
            "render": {"format": {"parameter": "{{ item.name }}: {{ type_name }}"}}
        },
    )
    assert "callbacks:" in custom and custom.count("callbacks") == 1


@pytest.mark.parametrize(
    "qualifier",
    ["_Nullable", "_Nonnull", "_Null_unspecified", "__restrict", "__unaligned"],
)
def test_qualified_pointer_names_stay_in_the_declarator(qualifier: str) -> None:
    source = (
        f"typedef int (* {qualifier} Hook)(int);"
        f"void run(int (* {qualifier} cb)(int));"
        f"int (* {qualifier} table[3])(float);"
    )
    text = convert(source, filename="api.h")
    assert "TYPEDEF_HOOK <<function pointer>>" in text
    assert text.count("cb") == 1 and f"{qualifier} cb" in text
    assert f"{qualifier} table[3]" in text


def test_multiline_macros_render_as_one_logical_line_without_model_changes() -> None:
    source = (
        "#define VAL\\\nUE 17\n#define CLOSE 1 \\\n  }\n#define ADD(a,\\\n b) a+b\n"
    )
    result = Project.load(roots="macros.h").render_sources({"macros.h": source})
    assert result.model.files["macros.h"].macros[0] == "#define VAL\nUE 17"
    text = result.single()
    assert "+ #define VALUE 17\n" in text
    assert "+ #define CLOSE 1   }\n" in text
    assert "+ #define ADD(a, b)\n" in text
    assert [line.strip() for line in text.splitlines()].count("}") == 1


def test_comment_separated_and_continued_macro_names_obey_filters() -> None:
    source = "#define/**/TOKEN 200\n#define VAL\\\nUE 17\n#define RE\\\nMOVE 42\n"
    config = Config(
        hide_macro_values=True,
        transformations={
            "remove": {"macros": ["^REMOVE$"]},
            "rename": {"macros": {"^VALUE$": "LIMIT", "^TOKEN$": "ID"}},
        },
    )
    text = convert(source, filename="macros.h", config=config)
    assert "+ #define/**/ID\n" in text
    assert "+ #define LIMIT\n" in text
    assert "REMOVE" not in text and "200" not in text and "17" not in text


@pytest.mark.parametrize("bad", ["x" + "\\" * 6, "x" + "\n" * 4, "x]"])
def test_verification_counts_only_unquoted_delimiters_and_escapes(bad: str) -> None:
    escaped = '"' + r"\x00\x01\x02\x03\x04\x05]" + '"'
    file = FileModel(
        "data.c",
        globals=[
            Field("valid", "const char *", escaped),
            Field("invalid", "int", bad),
        ],
    )
    valid, issues = ModelVerifier().verify_model(
        ProjectModel("payload", ".", {file.name: file})
    )
    assert not valid and len(issues) == 1
    assert "global.invalid" in issues[0]


def test_literal_text_survives_linking_renaming_and_rendering() -> None:
    source = r"""
    typedef int Temperature;
    typedef long L;
    typedef char Alias[sizeof("Temperature   R")];
    struct Data {
        char label[sizeof("Temperature   R")];
        char wide[sizeof(L"Temperature   R")];
        char escaped[sizeof("\"Temperature\"   R")];
        char initial[sizeof('L')];
    };
    struct Measurement { Temperature reading; };
    int nums[sizeof("(*)[3]")];
    int row[sizeof(int (*)[4])];
    """
    options = Config(
        render={"roots": ["api.h"]},
        transformations={"rename": {"typedef": {"^Temperature$": "T", "^L$": "Long"}}},
    )
    result = Project(options).render_sources({"api.h": source})
    file = result.model.files["api.h"]
    assert file.aliases["Alias"].uses == []
    assert file.structs["Data"].uses == []
    assert file.structs["Measurement"].uses == ["T"]
    text = result.single()
    assert text.count('"Temperature   R"') == 3
    assert 'L"Temperature   R"' in text
    assert r'"\"Temperature\"   R"' in text
    assert "'L'" in text
    assert "+ T reading" in text
    assert '"(*)[3]"' in text
    assert "(*nums)" not in text and "(*row)" not in text
    assert "] nums\n" in text and "] row\n" in text


@pytest.mark.parametrize("kind", ["struct", "union"])
def test_forward_typedef_matches_inline_definition(kind):
    body = f"{kind} Node {{ {kind} Node *next; }}"
    owner = "typedef struct { Node *head; } List;"
    expected = convert(f"typedef {body} Node; {owner}", filename="api.h")
    for declarations in (
        f"typedef {kind} Node Node; {body};",
        f"{body}; typedef {kind} Node Node;",
    ):
        diagram = convert(declarations + owner, filename="api.h")
        assert diagram == expected
        assert diagram.count('class "Node"') == 1
        assert "TYPEDEF_NODE ..> TYPEDEF_NODE : <<uses>>" in diagram
        assert "TYPEDEF_LIST ..> TYPEDEF_NODE : <<uses>>" in diagram


def test_split_forward_alias_keeps_model_and_resolves_usage():
    sources = {
        "fwd.h": "typedef struct Node Node; typedef Node Item;",
        "node.h": '#include "fwd.h"\nstruct Node { Node *next; };',
        "app.c": '#include "node.h"\ntypedef struct { Item *head; Node *tail; } List;',
    }
    config = Config(include_depth=2)
    result = Project(config).render_sources(sources)
    assert result.model.files["fwd.h"].aliases["Node"].original_type == "struct Node"
    assert result.single().count('class "Node"') == 1
    assert [line for line in result.single().splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_LIST ..> TYPEDEF_ITEM : <<uses>>",
        "TYPEDEF_LIST ..> TYPEDEF_NODE : <<uses>>",
        "TYPEDEF_ITEM ..> TYPEDEF_NODE : <<uses>>",
        "TYPEDEF_NODE ..> TYPEDEF_NODE : <<uses>>",
    ]
    assert (
        Project(config).render_sources(dict(reversed(sources.items()))).single()
        == result.single()
    )
    aliases = Config(include_depth=2, render={"kinds": ["alias"]})
    assert (
        'class "Node" as TYPEDEF_NODE <<typedef>>'
        in Generator(aliases).render_project(result.model)["app.puml"]
    )


def test_project_keeps_private_completions_and_opaque_consumers_distinct():
    sources = {
        "api.h": "typedef struct Node Node;",
        "a.c": '#include "api.h"\nstruct Node { Node *next; };',
        "b.c": '#include "api.h"\nstruct Client { Node *opaque; };',
    }
    config = Config(render={"scope": "project"})
    combined = Project(config).render_sources(sources).single()
    assert combined.count('class "Node"') == 2
    assert "TYPEDEF_CLIENT ..> TYPEDEF_NODE_2 : <<uses>>" in combined
    sources["b.c"] += "struct Node { int value; };"
    combined = Project(config).render_sources(sources).single()
    assert combined.count('class "Node"') == 3
    assert "TYPEDEF_CLIENT ..> TYPEDEF_NODE_3 : <<uses>>" in combined
    for diagram in Project.load().render_sources(sources).diagrams.values():
        assert diagram.count('class "Node"') == 1


@pytest.mark.parametrize(
    "declaration", ["struct Node *", "struct Other", "const struct Node"]
)
def test_nonidentical_typedef_and_tag_are_preserved(declaration):
    diagram = convert(
        f"struct Node {{ int id; }}; typedef {declaration} Node;", filename="api.h"
    )
    assert 'class "Node"' in diagram and 'class "struct Node"' in diagram
    assert "<<typedef>>" in diagram


def test_project_resolves_split_completion_per_consumer():
    config = Config(include_depth=2, render={"scope": "project"})
    diagram = (
        Project(config)
        .render_sources(
            {
                "fwd.h": "typedef struct Node Node;",
                "node.h": '#include "fwd.h"\nstruct Node { Node *next; };',
                "app.c": '#include "node.h"\nstruct List { Node *head; };',
                "client.c": '#include "fwd.h"\nstruct Client { Node *opaque; };',
            }
        )
        .single()
    )
    assert "TYPEDEF_LIST ..> TYPEDEF_NODE_2 : <<uses>>" in diagram
    assert "TYPEDEF_CLIENT ..> TYPEDEF_NODE : <<uses>>" in diagram
    assert "TYPEDEF_NODE_2 ..> TYPEDEF_NODE_2 : <<uses>>" in diagram
