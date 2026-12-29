"""C tags and ordinary typedef names can designate distinct records."""

import json

import pytest

from c2puml import (
    Config,
    CParser,
    Generator,
    ModelVerifier,
    Parser,
    Project,
    ProjectModel,
)


@pytest.mark.parametrize(
    "kind, tag_body, alias_body",
    [
        ("struct", "int raw;", "float value;"),
        ("union", "int raw;", "float value;"),
        ("enum", "RAW", "VALUE"),
    ],
)
def test_tag_and_typedef_survive_both_orders_and_model_reload(
    kind, tag_body, alias_body
):
    tag = f"{kind} Node {{ {tag_body} }};"
    alias = f"typedef {kind} {{ {alias_body} }} Node;"
    owner = f"struct Pair {{ {kind} Node tag; Node alias; }};"
    diagrams = set()
    for source in (tag + alias + owner, alias + tag + owner):
        file = CParser().parse_source(source)
        records = getattr(file, kind + "s")
        assert records["Node"].is_anonymous_typedef
        assert records[f"{kind} Node"].tag_name == "Node"
        result = Project.load().render_sources({"main.c": source})
        model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
        model.update_uses_fields()
        assert model.to_bytes() == result.model.to_bytes()
        assert ModelVerifier().verify_model(model) == (True, [])
        assert model.files["main.c"].structs["Pair"].uses == ["Node", f"{kind} Node"]
        assert Generator(Config()).render_project(model) == result.diagrams
        diagrams.add(result.single())
    assert len(diagrams) == 1
    diagram = diagrams.pop()
    assert f'class "{kind} Node"' in diagram and 'class "Node"' in diagram
    assert "TYPEDEF_PAIR ..> TYPEDEF_NODE : <<uses>>" in diagram
    assert f"TYPEDEF_PAIR ..> TYPEDEF_{kind.upper()}_NODE : <<uses>>" in diagram


def test_split_records_survive_depth_and_transformations():
    sources = {
        "main.c": '#include "public.h"\nstruct Pair {struct Node tag; Node alias;};',
        "public.h": '#include "private.h"\ntypedef struct { float value; } Node;',
        "private.h": "struct Node { int raw; };",
    }
    limited = Project.load().render_sources(sources).single()
    assert limited.count("<<uses>>") == 1
    assert 'class "struct Node"' not in limited
    config = Config(
        include_depth=2, transformations={"rename": {"structs": {"^Node$": "Value"}}}
    )
    full = Project(config).render_sources(sources)
    assert (
        full.single()
        == Project(config).render_sources(dict(reversed(sources.items()))).single()
    )
    pair = full.model.files["main.c"].structs["Pair"]
    assert [field.type for field in pair.fields] == ["struct Node", "Value"]
    assert pair.uses == ["Value", "struct Node"]
    assert "TYPEDEF_PAIR ..> TYPEDEF_STRUCT_NODE : <<uses>>" in full.single()
    assert "TYPEDEF_PAIR ..> TYPEDEF_VALUE : <<uses>>" in full.single()


def test_unrelated_translation_units_keep_short_names():
    result = Parser().parse_sources(
        {
            "tag.c": "struct Node { int raw; };",
            "ordinary.c": "typedef struct { float value; } Node;",
        }
    )
    assert all(list(file.structs) == ["Node"] for file in result.files.values())


def test_nested_members_stay_with_their_tag():
    result = Project.load().render_sources(
        {
            "main.c": "struct Node { struct {int x;} child; };"
            "typedef struct {float v;} Node;"
        }
    )
    assert result.model.files["main.c"].anonymous_relationships == {
        "struct Node": ["Node_child"]
    }
    assert "TYPEDEF_STRUCT_NODE *-- TYPEDEF_NODE_CHILD" in result.single()


def test_shared_tag_still_completes_direct_alias_in_another_root():
    result = Project.load().render_sources(
        {
            "tag.h": "struct Node {int raw;};",
            "a.c": '#include "tag.h"\ntypedef struct {float v;} Node;',
            "b.c": '#include "tag.h"\ntypedef struct Node Node; struct Box {Node item;};',
        }
    )
    assert result.diagrams["a.puml"].count("<<struct>>") == 2
    assert "<<typedef>>" not in result.diagrams["b.puml"]
    assert "TYPEDEF_BOX ..> TYPEDEF_STRUCT_NODE : <<uses>>" in result.diagrams["b.puml"]


def test_different_kinds_keep_their_own_nested_members():
    tag = "struct X {struct {int a;} left;};"
    alias = "typedef union {struct {int b;} right;} X;"
    for source in (tag + alias, alias + tag):
        result = Project.load().render_sources({"main.c": source})
        assert result.model.files["main.c"].anonymous_relationships == {
            "struct X": ["X_left"],
            "X": ["X_right"],
        }
        assert "TYPEDEF_STRUCT_X *-- TYPEDEF_X_LEFT" in result.single()
        assert "TYPEDEF_X *-- TYPEDEF_X_RIGHT" in result.single()


def test_qualified_tag_rename_preserves_the_ordinary_identifier():
    config = Config(transformations={"rename": {"structs": {"^struct X$": "struct Y"}}})
    result = Project(config).render_sources(
        {
            "main.c": "struct X { int raw; }; typedef struct {float value;} X;"
            "struct Pair { struct X *tag; X *alias; };"
        }
    )
    records = result.model.files["main.c"].structs
    assert records["struct Y"].tag_name == "Y"
    assert [f.type for f in records["Pair"].fields] == ["struct Y *", "X *"]
    assert ModelVerifier().verify_model(result.model) == (True, [])
    result.model.update_uses_fields()
    assert records["Pair"].uses == ["X", "struct Y"]


def test_callback_and_tag_links_survive_split_headers_and_json():
    sources = {
        "main.c": '#include "api.h"\nstruct Owner { Action run; struct Action command; };',
        "api.h": '#include "tag.h"\ntypedef void (*Action)(struct Action *);',
        "tag.h": "struct Action { int event; };",
    }
    config = Config(include_depth=2)
    result = Project(config).render_sources(sources)
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    model.update_uses_fields()
    assert model.to_bytes() == result.model.to_bytes()
    assert model.files["api.h"].aliases["Action"].uses == ["struct Action"]
    assert model.files["main.c"].structs["Owner"].uses == ["Action", "struct Action"]
    assert Generator(config).render_project(model) == result.diagrams
    assert result.single().count("<<uses>>") == 3
    assert (
        result.single()
        == Project(config).render_sources(dict(reversed(sources.items()))).single()
    )


@pytest.mark.parametrize(
    "parameter",
    [
        "int Status",
        "int *Status",
        "int Status[4]",
        "int (*Status)[4]",
        "void Status(int)",
        "void (*Status)(int)",
        "void (*cb)(int Status)",
        "int Status, int values[Status]",
        "int Status, void (*cb)(int Status[sizeof(Status)])",
    ],
)
def test_parameter_names_are_not_types(parameter):
    source = (
        "typedef int Status; typedef short Code;"
        f"typedef Code (*Notify)({parameter});"
        f"struct Ops {{ Code (*run)({parameter}); }};"
        "typedef Notify Next;"
    )
    result = Project.load().render_sources({"main.c": source})
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    model.update_uses_fields()
    assert model.to_bytes() == result.model.to_bytes()
    file = model.files["main.c"]
    assert file.aliases["Notify"].uses == ["Code"]
    assert file.structs["Ops"].uses == ["Code"]
    assert file.aliases["Next"].uses == ["Notify"]
    assert result.single().count("<<uses>>") == 3


def test_callback_rename_distinguishes_parameter_names_from_types():
    source = (
        "typedef int Status; typedef void (*Notify)(Status Status);"
        "typedef void (*Other)(Status, void (*nested)(int Status));"
        "void submit(void (*Status)(int Status));"
    )
    config = Config(
        transformations={
            "rename": {"typedef": {"^Status$": "Code", "^Notify$": "Send"}}
        }
    )
    result = Project(config).render_sources({"main.c": source})
    file = result.model.files["main.c"]
    assert "(*Send)(CodeStatus)" in "".join(file.aliases["Send"].original_type.split())
    assert "(Code,void(*nested)(intStatus))" in "".join(
        file.aliases["Other"].original_type.split()
    )
    assert "Code" not in file.functions[0].parameters[0].type
    result.model.update_uses_fields()
    assert file.aliases["Send"].uses == file.aliases["Other"].uses == ["Code"]


@pytest.mark.parametrize("declarator", ["T", "(*T)"])
def test_parameter_scope_starts_after_its_own_array_bound(declarator):
    source = (
        "typedef int T;"
        f"typedef void (*Fn)(int {declarator}[sizeof(T)], int later[sizeof(T)]);"
    )
    config = Config(transformations={"rename": {"typedef": {"^T$": "Code"}}})
    model = Project(config).render_sources({"main.c": source}).model
    alias = model.files["main.c"].aliases["Fn"]
    assert alias.uses == ["Code"]
    assert f"int{declarator}[sizeof(Code)],intlater[sizeof(T)]" in "".join(
        alias.original_type.split()
    )
    model.update_uses_fields()
    assert alias.uses == ["Code"]


@pytest.mark.parametrize(
    "kind,body", [("struct", "int x;"), ("union", "int x;"), ("enum", "READY")]
)
def test_enum_constants_and_explicit_tags_in_bounds(kind, body):
    sources = {
        "limits.h": f"{kind} State {{ {body} }}; enum {{ State = 3 }};",
        "api.h": '#include "limits.h"\ntypedef int Row[State + 1][sizeof(State)];'
        "typedef void (*Run)(int items[State]);",
        "main.c": '#include "api.h"\nstruct Box { int slots[State];'
        f"int mixed[sizeof({kind} State) + State]; }};",
    }
    config = Config(
        include_depth=2, transformations={"rename": {kind + "s": {"^State$": "Mode"}}}
    )
    result = Project(config).render_sources(sources)
    assert (
        result.single()
        == Project(config).render_sources(dict(reversed(sources.items()))).single()
    )
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    model.update_uses_fields()
    assert model.to_bytes() == result.model.to_bytes()
    aliases = model.files["api.h"].aliases
    for name in ("Row", "Run"):
        assert not aliases[name].uses
        assert "Mode" not in aliases[name].original_type
    box = model.files["main.c"].structs["Box"]
    assert box.uses == ["Mode"]
    assert ["".join(field.type.split()) for field in box.fields] == [
        "int[State]",
        f"int[sizeof({kind}Mode)+State]",
    ]
    assert [line for line in result.single().splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_BOX ..> TYPEDEF_MODE : <<uses>>"
    ]


def test_unrelated_enum_constant_does_not_hide_typedef_in_sizeof_or_cast():
    sources = {
        "other.c": "enum { State = 3 };",
        "main.c": "typedef int State; typedef char Row[sizeof(State) + (State)1];",
    }
    config = Config(transformations={"rename": {"typedef": {"^State$": "Count"}}})
    model = Project(config).render_sources(sources).model
    model.update_uses_fields()
    row = model.files["main.c"].aliases["Row"]
    assert row.uses == ["Count"]
    assert "sizeof(Count)+(Count)1" in "".join(row.original_type.split())


@pytest.mark.parametrize(
    "declaration,expression",
    [
        ("extern int State;", "sizeof(State)"),
        ("int State(void);", "sizeof(&State)"),
    ],
)
def test_visible_values_in_bounds_survive_tag_rename(declaration, expression):
    source = f"struct State {{ int x; }}; {declaration} typedef char Row[{expression}];"
    config = Config(transformations={"rename": {"structs": {"^State$": "Mode"}}})
    model = Project(config).render_sources({"main.c": source}).model
    row = model.files["main.c"].aliases["Row"]
    assert row.uses == []
    assert expression in "".join(row.original_type.split())


@pytest.mark.parametrize(
    "category,declaration,expression",
    [
        ("globals", "extern int State;", "sizeof(State)"),
        ("functions", "int State(void);", "sizeof(&State)"),
        ("includes", "enum {State=3};", "State"),
    ],
)
def test_same_stage_filters_preserve_bound_value_identity(
    category, declaration, expression
):
    sources = {
        "defs.h": declaration,
        "main.c": '#include "defs.h"\nstruct State {int x;}; '
        + f"typedef char Row[{expression}];",
    }
    config = Config(
        include_depth=1,
        transformations={
            "rename": {"structs": {"^State$": "Mode"}},
            "remove": {category: [".*"]},
        },
    )
    file = Project(config).render_sources(sources).model.files["main.c"]
    assert "Mode" in file.structs
    assert expression in "".join(file.aliases["Row"].original_type.split())


def test_active_siblings_supply_values_before_nested_header():
    sources = {
        "main.c": '#if ENABLED\n#include "z.h"\n#else\n#include "unused.h"\n#endif\n#include "a.h"',
        "z.h": '#include "values.h"',
        "values.h": "struct State { int raw; }; enum { State=4 };",
        "a.h": '#include "rows.h"',
        "rows.h": "typedef int Row[State]; typedef int Both[State + sizeof(struct State)];",
    }
    config = Config(
        defines={"ENABLED": 1},
        include_depth=2,
        transformations={
            "rename": {"structs": {"^State$": "Mode"}, "files": {"^z.h$": "defs.h"}}
        },
    )
    result = Project(config).render_sources(sources)
    other = Project(config).render_sources(dict(reversed(sources.items())))
    assert result.diagrams == other.diagrams
    assert result.model.to_bytes() == other.model.to_bytes()
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    assert model.files["main.c"].include_order == ["defs.h", "a.h"]
    model.update_uses_fields()
    assert model.to_bytes() == result.model.to_bytes()
    aliases = model.files["rows.h"].aliases
    assert aliases["Row"].uses == []
    assert "[State]" in aliases["Row"].original_type
    assert aliases["Both"].uses == ["Mode"]
    assert "State+sizeof(structMode)" in "".join(aliases["Both"].original_type.split())
    assert [line for line in result.single().splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_BOTH ..> TYPEDEF_MODE : <<uses>>"
    ]


def test_sibling_values_are_consumer_specific():
    sources = {
        "one.c": '#include "values.h"\n#include "first.h"',
        "two.c": '#include "types.h"\n#include "second.h"',
        "values.h": "struct State {int x;}; enum {State=2};",
        "types.h": "typedef int State;",
        "first.h": "typedef int First[sizeof(State)];",
        "second.h": "typedef int Second[sizeof(State)];",
    }
    result = Project(Config(include_depth=1)).render_sources(sources)
    assert result.model.files["first.h"].aliases["First"].uses == []
    assert result.model.files["second.h"].aliases["Second"].uses == ["State"]
    assert "TYPEDEF_FIRST ..>" not in result.diagrams["one.puml"]
    assert "TYPEDEF_SECOND ..> TYPEDEF_STATE" in result.diagrams["two.puml"]


def test_legacy_includes_do_not_imply_order():
    sources = {
        "main.c": '#include "defs.h"\n#include "rows.h"',
        "defs.h": "struct State {int raw;}; enum {State=3};",
        "rows.h": "typedef int Row[State];",
    }
    data = json.loads(Parser().parse_sources(sources).to_bytes())
    del data["files"]["main.c"]["include_order"]
    legacy = ProjectModel.from_dict(data)
    legacy.update_uses_fields()
    assert legacy.files["rows.h"].aliases["Row"].uses == ["State"]


def test_project_binds_distinct_sibling_tags_per_consumer():
    sources = {}
    for prefix in ("A", "B"):
        sources[prefix + ".c"] = f'#include "{prefix}def.h"\n#include "{prefix}use.h"'
        sources[prefix + "def.h"] = f"struct State {{int {prefix};}};"
        sources[prefix + "use.h"] = f"struct {prefix}Holder {{struct State v;}};"
    project = Project(Config(include_depth=1, render={"scope": "project"}))
    diagram = project.render_sources(sources).single()
    assert [line for line in diagram.splitlines() if "<<uses>>" in line] == [
        "TYPEDEF_AHOLDER ..> TYPEDEF_STATE : <<uses>>",
        "TYPEDEF_BHOLDER ..> TYPEDEF_STATE_2 : <<uses>>",
    ]


def test_shared_header_does_not_rename_a_context_dependent_value():
    sources = {
        "one.c": '#include "values.h"\n#include "shared.h"',
        "two.c": '#include "types.h"\n#include "shared.h"',
        "values.h": "struct State {int x;}; enum {State=2};",
        "types.h": "typedef int State;",
        "shared.h": "typedef int Row[sizeof(State)];",
    }
    config = Config(
        include_depth=1, transformations={"rename": {"structs": {"^State$": "Mode"}}}
    )
    result = Project(config).render_sources(sources)
    row = result.model.files["shared.h"].aliases["Row"]
    assert "sizeof(State)" in "".join(row.original_type.split())
    assert not row.uses
    assert "TYPEDEF_ROW ..>" not in result.diagrams["one.puml"]


def test_later_sibling_cannot_supply_an_earlier_declaration():
    from c2puml.references import IncludeGraph

    graph = IncludeGraph({"main.c": ("a.h", "z.h"), "a.h": ("nested.h",)})
    order = {"main.c": {"z.h": 0, "a.h": 1}}
    assert graph.earlier("nested.h", {"z.h"}, order) == {"z.h"}
    assert graph.earlier("z.h", {"nested.h"}, order) == set()


def test_renamed_callback_keeps_both_tag_and_typedef_dependencies():
    sources = {
        "main.c": '#include "api.h"\nstruct Device { Read read; struct Data data; };',
        "api.h": '#include "data.h"\ntypedef void (*Read)(struct Data *);',
        "data.h": "struct Data { int value; };",
    }
    config = Config(
        include_depth=2, transformations={"rename": {"typedef": {"Read": "Data"}}}
    )
    result = Project(config).render_sources(sources)
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    assert model.files["main.c"].structs["Device"].uses == ["Data", "struct Data"]
    assert model.files["api.h"].aliases["Data"].uses == ["struct Data"]
    assert result.single().count("<<uses>>") == 3
    assert Generator(config).render_project(model) == result.diagrams


def test_rename_cannot_overwrite_an_already_qualified_tag():
    config = Config(transformations={"rename": {"structs": {"Extra": "Data"}}})
    source = (
        "struct Data { int raw; }; typedef void (*Data)(struct Data *); "
        "struct Extra { float extra; };"
    )
    with pytest.raises(
        ValueError, match="api.h: cannot overwrite existing 'struct Data'"
    ):
        Project(config).render_sources({"api.h": source})


def test_composed_renames_keep_tag_references_and_callback_separate():
    config = Config(
        transformations={"rename": {"typedef": {"^Read$": "Data"}}},
        transformations_02={"rename": {"structs": {"^struct Data$": "Calib"}}},
        transformations_03={"rename": {"structs": {"^Calib$": "Sample"}}},
    )
    source = (
        "struct Data { int value; }; typedef void (*Read)(struct Data *); "
        "struct Device { Read read; struct Data data; };"
    )
    result = Project(config).render_sources({"main.c": source})
    model = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    file = model.files["main.c"]
    assert [f.type for f in file.structs["Device"].fields] == ["Data", "struct Sample"]
    assert "struct Sample" in file.aliases["Data"].original_type
    assert file.structs["Device"].uses == ["Data", "Sample"]
    model.update_uses_fields()
    assert model.to_bytes() == result.model.to_bytes()
    assert Generator(config).render_project(model) == result.diagrams


def test_opaque_tag_needs_a_shared_translation_unit_for_completion():
    project = Project(Config(include_depth=1, render={"scope": "project"}))
    sources = {
        "user.h": "struct State; struct User { struct State *opaque; };",
        "a.c": '#include "user.h"',
        "b.c": "typedef struct State { int internal; } Private;",
    }
    edge = "TYPEDEF_USER ..> TYPEDEF_PRIVATE"
    separate = project.render_sources(sources)
    assert separate.model.files["user.h"].structs["User"].uses == []
    assert edge not in separate.single()

    sources["b.c"] = '#include "user.h"\n' + sources["b.c"]
    shared = project.render_sources(sources)
    assert shared.model.files["user.h"].structs["User"].uses == ["Private"]
    assert edge in shared.single()


@pytest.mark.parametrize("name", ["State", "Private"])
def test_disconnected_tag_does_not_hide_a_later_completion(name):
    project = Project(Config(include_depth=1, render={"scope": "project"}))
    definition = "struct State { int id; }"
    if name == "Private":
        definition = f"typedef {definition} Private"
    sources = {
        "api.h": "struct State; struct Owner { struct State *p; };",
        "a.c": '#include "api.h"\n' + definition + ";",
        "b.c": "struct State { double other; };",
    }
    result = project.render_sources(sources)
    assert result.model.files["api.h"].structs["Owner"].uses == [name]
    assert f"TYPEDEF_OWNER ..> TYPEDEF_{name.upper()} : <<uses>>" in result.single()
    restored = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    assert Generator(project.config).render_project(restored) == result.diagrams

    sources["b.c"] = '#include "api.h"\n' + sources["b.c"]
    ambiguous = project.render_sources(sources)
    assert ambiguous.model.files["api.h"].structs["Owner"].uses == []
    assert "TYPEDEF_OWNER ..>" not in ambiguous.single()


@pytest.mark.parametrize("named", [False, True])
def test_mixed_completion_order_binds_each_consumer_without_a_global_guess(named):
    sources = {
        "api.h": "struct State; struct Owner { struct State *p; };",
        "early.h": "typedef struct State {int id;} Left;"
        if named
        else "struct State {int id;};",
        "a.c": '#include "early.h"\n#include "api.h"',
        "b.c": '#include "api.h"\n'
        + (
            "typedef struct State {int raw;} Right;"
            if named
            else "struct State {int raw;};"
        ),
    }
    config = Config(include_depth=1)
    result = Project(config).render_sources(sources)
    assert result.model.files["api.h"].structs["Owner"].uses == []
    for root, target in zip(
        ("a", "b"), ("LEFT", "RIGHT") if named else ("STATE", "STATE")
    ):
        assert (
            f"TYPEDEF_OWNER ..> TYPEDEF_{target} : <<uses>>"
            in result.diagrams[root + ".puml"]
        )

    # A legacy snapshot selected only the earlier sibling.
    restored = ProjectModel.from_dict(json.loads(result.model.to_bytes()))
    owner = restored.files["api.h"].structs["Owner"]
    owner.uses = ["Left" if named else "State"]
    before = restored.to_bytes()
    assert Generator(config).render_project(restored) == result.diagrams
    combined = Config(include_depth=1, render={"scope": "project"})
    assert "TYPEDEF_OWNER ..>" not in Project(combined).render_sources(sources).single()
    assert "TYPEDEF_OWNER ..>" not in next(
        iter(Generator(combined).render_project(restored).values())
    )
    assert restored.to_bytes() == before
