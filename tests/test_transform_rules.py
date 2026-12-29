"""Model-level regression tests for transformation and diagram scope."""

import json
from copy import deepcopy
from types import MappingProxyType

import pytest

from c2puml import (
    Alias,
    Config,
    Enum,
    Field,
    FileModel,
    Function,
    Generator,
    Project,
    ProjectModel,
    Struct,
    Transformer,
    Union,
)


def model(*files):
    return ProjectModel("fixture", ".", {item.name: item for item in files})


def transform(project, **config):
    return Transformer().transform_model(project, config)


def edges(file):
    return {(r.source_file, r.included_file, r.depth) for r in file.include_relations}


def test_empty_graph_and_defaults_round_trip(tmp_path):
    project = model(
        FileModel("main.c", includes={"dir/main.h", "other.h"}),
        FileModel("other.c", includes={"main.h"}),
        FileModel("all.c", includes={"other.h"}),
        FileModel("dir/main.h", includes={"other.h"}),
        FileModel("other.h"),
    )
    config = {
        "file_specific": {
            "main.c": {"include_filter": [r"^main\.h$"]},
            "other.c": {"include_filter": [r"^no_match"]},
            "all.c": {"include_depth": 0},
        }
    }
    transform(project, **config)
    project.save(tmp_path / "model.json")
    transformed = ProjectModel.load(tmp_path / "model.json")
    files = transformed.files
    outputs = Generator().render_project(transformed)
    assert edges(files["main.c"]) == {("main.c", "main.h", 1)}
    assert "MAIN --> HEADER_MAIN" in outputs["main.puml"]
    assert "HEADER_OTHER" not in outputs["main.puml"]
    for name in ("other.c", "all.c"):
        assert not edges(files[name])
        assert files[name].include_relations_resolved
        assert files[name].includes
        assert "HEADER_" not in outputs[name.replace(".c", ".puml")]


def test_header_root_subdirectory_cycles_and_diamond():
    project = model(
        FileModel("api.h", includes={"lib/a.h", "b.h", "a.h", "missing.h"}),
        FileModel("lib/a.h", includes={"../common.h", "a.h"}),
        FileModel("b.h", includes={r"lib\common.h"}),
        FileModel("common.h", includes={"api.h"}),
    )
    transform(project, include_depth=50, render={"roots": ["api.h"]})
    root = project.files["api.h"]
    assert edges(root) == {
        ("api.h", "a.h", 1),
        ("api.h", "b.h", 1),
        ("a.h", "common.h", 2),
        ("b.h", "common.h", 2),
        ("common.h", "api.h", 3),
    }
    assert len(root.include_relations) == 5


def test_local_filter_does_not_mutate_settings_or_expand_placeholders():
    project = model(
        FileModel("a+b.c", includes={"dir/a+b.h", "ab.h", "other.h"}),
        FileModel("a+b.h"),
        FileModel("ab.h", includes={"hidden.h"}),
        FileModel("other.h"),
        FileModel("hidden.h"),
    )
    config = {
        "file_specific": {"a+b.c": {"include_filter": [r"^other\.h$"]}},
        "include_filter_local_only": True,
        "always_show_includes": True,
        "include_depth": 2,
    }
    before = deepcopy(config)
    root = transform(project, **config).files["a+b.c"]
    assert config == before
    assert root.placeholder_headers == {"ab.h"}
    assert edges(root) == {("a+b.c", name, 1) for name in ("a+b.h", "ab.h", "other.h")}
    transform(project, include_depth=0)
    assert not root.placeholder_headers
    assert not root.include_relations


@pytest.mark.parametrize("as_file", [False, True])
def test_config_layers_filter_before_ordered_renames(tmp_path, as_file):
    project = model(
        FileModel(
            "app/main.c",
            relative_path="app/main.c",
            functions=[
                Function(name, "void") for name in ["api_x", "api_hidden", "debug"]
            ],
            macros=["#define TEST(x) x", "#define VALUE 5"],
        ),
        FileModel(
            "lib/other.c",
            relative_path="lib/other.c",
            functions=[Function("debug", "void")],
        ),
        FileModel("lib/test.c", relative_path="lib/test.c"),
    )
    config = {
        "file_filters": {"include": ["^app/", "^lib/"], "exclude": [r"^test\.c$"]},
        "transformations_02": {"rename": {"functions": {"^public_": "service_"}}},
        "transformations_01": {
            "file_selection": [r"^app/"],
            "keep": {"functions": ["^api_"], "macros": []},
            "remove": {"functions": ["_hidden$"]},
            "rename": {"functions": {r"^api_(.*)": r"public_\1"}},
        },
    }
    source = tmp_path / "model.json"
    target = tmp_path / "out.json"
    project.save(source)
    if as_file:
        settings = tmp_path / "settings.json"
        settings.write_text(json.dumps(config), encoding="utf-8")
    else:
        settings = MappingProxyType(config)
    Transformer().transform(source, config_file=settings, output_file=target)
    files = ProjectModel.load(target).files
    assert set(files) == {"main.c", "other.c"}
    assert files["main.c"].macros == []
    assert [f.name for f in files["main.c"].functions] == ["service_x"]
    assert [f.name for f in files["other.c"].functions] == ["debug"]


def test_rename_keeps_metadata_and_updates_references_in_other_files():
    api = FileModel(
        "api.h",
        aliases={"Old": Alias("Old", "int")},
        structs={
            "Packet": Struct(
                "Packet", [Field("a", "Old")], tag_name="tag", uses=["Old"]
            )
        },
        unions={
            "U": Union(
                "U", [Field("value", "Packet")], tag_name="union_tag", uses=["Packet"]
            )
        },
        enums={"State": Enum("State", ["OK"], "state_tag")},
        globals=[Field("counter", "Old", "42")],
        macros=["#define INC(x) ((x) + 1)"],
        anonymous_relationships={"Packet": ["U"]},
    )
    impl = FileModel(
        "main.c",
        includes={"include/api.h"},
        functions=[
            Function("run", "Old", [Field("p", "const Packet *"), Field("id", "Older")])
        ],
        aliases={"Callback": Alias("Callback", "Old (*)(State)")},
    )
    transform(
        model(api, impl),
        transformations={
            "file_selection": [r"^api\.h$"],
            "rename": {
                "typedef": {"^Old$": "Count"},
                "structs": {"Packet": "Frame"},
                "unions": {"U": "Payload"},
                "enums": {"State": "Status"},
                "globals": {"counter": "total"},
                "macros": {"^INC$": "ADD"},
                "files": {r"^api\.h$": "public.h"},
            },
        },
    )
    assert impl.includes == {"include/public.h"}
    assert edges(impl) == {("main.c", "public.h", 1)}
    assert api.globals == [Field("total", "Count", "42")]
    assert api.macros == ["#define ADD(x) ((x) + 1)"]
    assert api.structs["Frame"].tag_name == "tag"
    assert api.structs["Frame"].uses == ["Count"]
    assert api.unions["Payload"].tag_name == "union_tag"
    assert api.unions["Payload"].uses == ["Frame"]
    assert api.enums["Status"].tag_name == "state_tag"
    assert api.anonymous_relationships == {"Frame": ["Payload"]}
    assert impl.aliases["Callback"].original_type == "Count (*)(Status)"
    assert impl.functions[0] == Function(
        "run", "Count", [Field("p", "const Frame *"), Field("id", "Older")]
    )


def test_type_cleanup_is_identifier_aware_and_simultaneous():
    api = FileModel(
        "api.h", aliases={key: Alias(key, "int") for key in ["Id", "Short", "Wide"]}
    )
    impl = FileModel(
        "main.c",
        globals=[Field("n", "Identity"), Field("x", "Short"), Field("y", "Wide")],
        unions={"Choice": Union("Choice", [Field("key", "const Id *")], uses=["Id"])},
    )
    transform(
        model(api, impl),
        transformations={
            "remove": {"typedef": ["^Id$"]},
            "rename": {"typedef": {"^Short$": "Wide", "^Wide$": "Long"}},
        },
    )
    assert [field.type for field in impl.globals] == ["Identity", "Wide", "Long"]
    assert impl.unions["Choice"].fields == [Field("key", "const void *")]
    assert not impl.unions["Choice"].uses


def test_file_rename_collision_fails_instead_of_overwriting(tmp_path):
    project = model(FileModel("main.c"), FileModel("other.c"))
    source = tmp_path / "model.json"
    project.save(source)
    with pytest.raises(ValueError, match=r"other\.c"):
        Transformer().transform(
            source, {"transformations": {"rename": {"files": {"^main.c$": "other.c"}}}}
        )
    assert ProjectModel.load(source) == project


def test_keep_signatures_when_hiding_record_classes():
    file = FileModel(
        "file.c",
        structs={"Packet": Struct("Packet")},
        functions=[
            Function(
                "accept",
                "void",
                [Field("p", "struct Packet *")],
                is_declaration=declaration,
            )
            for declaration in (True, False)
        ],
    )
    transform(
        model(file),
        transformations={
            "keep": {"structs": []},
            "rename": {"functions": {"^accept$": "enqueue"}},
        },
    )
    assert not file.structs
    assert [f.is_declaration for f in file.functions] == [True, False]
    assert all(f.name == "enqueue" for f in file.functions)
    assert all(f.parameters[0].type == "struct Packet *" for f in file.functions)


def test_scoped_rename_respects_independent_declarations():
    left, right = [
        FileModel(
            name,
            aliases={"Counter": Alias("Counter", typ)},
            globals=[Field("n", "Counter")],
        )
        for name, typ in [("left.c", "int"), ("right.c", "short")]
    ]
    transform(
        model(left, right),
        transformations={
            "file_selection": {"selected_files": [r"^left\.c$"]},
            "rename": {"typedef": {"Counter": "Index"}},
        },
    )
    assert left.globals[0].type == "Index"
    assert right.globals[0].type == "Counter"


def test_repeated_paths_visibility_dominates_placeholder():
    root = FileModel("main.c", includes={"dir/a.h", "entry.h"})
    project = model(
        root,
        FileModel("a.h", includes={"deep.h"}),
        FileModel("entry.h", includes={"public/a.h"}),
        FileModel("deep.h"),
    )
    transform(
        project,
        file_specific={"main.c": {"include_filter": ["^public/", "^entry", "^deep"]}},
        include_depth=3,
        always_show_includes=True,
    )
    assert not root.placeholder_headers
    assert ("a.h", "deep.h", 3) in edges(root)


@pytest.mark.parametrize(
    "category, attrs",
    [
        (
            "functions",
            {"functions": [Function("api_Run", "int"), Function("Run", "long")]},
        ),
        ("globals", {"globals": [Field("api_Run", "int"), Field("Run", "long")]}),
        ("macros", {"macros": ["#define api_Run(x) x", "#define Run 8"]}),
        (
            "typedef",
            {
                "aliases": {
                    "api_Run": Alias("api_Run", "long"),
                    "Run": Alias("Run", "int"),
                }
            },
        ),
        ("structs", {"structs": {"api_Run": Struct("api_Run"), "Run": Struct("Run")}}),
    ],
)
def test_ambiguous_rename_reports_category_origin_and_file(category, attrs):
    with pytest.raises(ValueError) as error:
        transform(
            model(FileModel("module.h", **attrs)),
            transformations_01={"rename": {category: {"^api_": ""}}},
        )
    for detail in ("module.h", "api_Run", "'Run'", category, "transformations_01"):
        assert detail in str(error.value)


def test_move_header_by_path_redirects_subsequent_filters():
    root = FileModel(
        "main.c", includes={"lib/a.h", '"lib/a.h"', "<lib/a.h>", "../lib/a.h"}
    )
    header = FileModel("lib/a.h", relative_path="lib/a.h")
    transform(
        model(root, header),
        transformations={"rename": {"files": {"^lib/": "drivers/"}}},
        file_specific={"main.c": {"include_filter": ["^drivers/"]}},
    )
    assert header.relative_path == "drivers/a.h"
    assert header.file_path == "lib/a.h"
    assert root.includes == {
        "drivers/a.h",
        '"drivers/a.h"',
        "<drivers/a.h>",
        "../drivers/a.h",
    }
    assert edges(root) == {("main.c", "a.h", 1)}
    assert len(root.include_relations) == 1


def test_template_iteration_matches_transformed_json_after_renaming(tmp_path):
    from c2puml import Config

    root = FileModel(
        "z.c",
        includes={"a.h"},
        macros=["#define apple 1", "#define beta 2"],
        functions=[Function("apple", "int"), Function("beta", "int")],
        globals=[Field("apple", "int"), Field("beta", "long")],
        structs={"apple": Struct("apple"), "beta": Struct("beta")},
        aliases={"Holder": Alias("Holder", "apple (*)(beta)", uses=["apple", "beta"])},
    )
    project = model(root, FileModel("a.h", includes={"b.h"}), FileModel("b.h"))
    settings = Config(
        include_depth=2,
        transformations={
            "rename": {
                name: {"^apple$": "zulu"}
                for name in ("macros", "functions", "globals", "structs")
            }
        },
        render={
            "inline": (
                "{{ root.macros|join(',') }}\n"
                "{{ root.functions|map(attribute='name')|join(',') }}\n"
                "{{ root.globals|map(attribute='name')|join(',') }}\n"
                "{{ root.structs|join(',') }}\n"
                "{{ root.aliases.Holder.uses|join(',') }}\n"
                "{{ root.include_relations|map(attribute='source_file')|join(',') }}"
            )
        },
    )
    Transformer().transform_model(project, settings)
    filename = tmp_path / "model_transformed.json"
    project.save(filename)
    restored = ProjectModel.load(filename)
    generator = Generator(settings)
    assert generator.render_project(project) == generator.render_project(restored)
    assert project == restored


def test_scoped_typedef_rename_follows_only_unambiguous_include_chains():
    def consumer(name, *headers):
        return FileModel(name, includes=set(headers), globals=[Field("n", "Counter")])

    left = consumer("left.c", "wrapper.h")
    right = consumer("right.c", "right.h")
    both = consumer("both.c", "left.h", "right.h")
    project = model(
        FileModel("left.h", aliases={"Counter": Alias("Counter", "int")}),
        FileModel("right.h", aliases={"Counter": Alias("Counter", "long")}),
        FileModel("wrapper.h", includes={"dir/left.h"}),
        left,
        right,
        both,
    )
    transform(
        project,
        include_depth=0,
        transformations={
            "file_selection": [r"^left\.h$"],
            "rename": {"typedef": {"Counter": "Index"}},
        },
    )
    assert left.globals[0].type == "Index"
    assert right.globals[0].type == both.globals[0].type == "Counter"


def test_duplicate_basenames_in_loaded_model_fail_explicitly():
    project = ProjectModel(
        "fixture", ".", {path: FileModel(path) for path in ("a/lib.h", "b/lib.h")}
    )
    with pytest.raises(ValueError, match=r"Ambiguous filename.*lib\.h"):
        transform(project)


def test_swapping_header_names_redirects_includes_once():
    root = FileModel("root.c", includes={"a.h"})
    a, b = FileModel("a.h"), FileModel("b.h")
    project = model(root, a, b)
    transform(
        project,
        transformations={"rename": {"files": {r"^a\.h$": "b.h", r"^b\.h$": "a.h"}}},
    )
    assert project.files["a.h"] is b
    assert project.files["b.h"] is a
    assert edges(root) == {("root.c", "b.h", 1)}


def test_include_rename_cannot_silently_drop_another_header():
    names = ["public/api.h", "private.h", "./private.h"]
    root = FileModel("main.c", includes=set(names), include_order=names.copy())
    project = model(root, FileModel("api.h"), FileModel("private.h"))
    stage = {"rename": {"includes": {r"private\.h$": "api.h"}}}
    with pytest.raises(
        ValueError, match=r"main.c: rename.includes.*private.h.*public/api.h"
    ):
        transform(project, transformations=stage)
    assert root.includes == set(names) and root.include_order == names

    stage["remove"] = {"includes": ["^public/"]}
    stage["rename"]["includes"] = {r"^(?:\./)?private\.h$": "api.h"}
    transform(project, transformations=stage)
    assert root.includes == {"api.h"} and root.include_order == ["api.h"]
    assert edges(root) == {("main.c", "api.h", 1)}


@pytest.mark.parametrize(
    "record", ["struct { int x; }", "union Tag { int x; }", "enum Packet { OK }"]
)
def test_rename_rejects_shared_typedef_name(record):
    source = {"api.h": f"typedef int Word; typedef {record} Packet;"}
    config = Config(transformations={"rename": {"typedef": {"Word": "Packet"}}})
    with pytest.raises(
        ValueError, match="api.h: rename would merge typedefs into 'Packet'"
    ):
        Project(config).render_sources(source)


def test_rename_checks_surviving_typedefs_and_preserves_separate_tags():
    source = {
        "api.c": "typedef int Word; struct Packet { Word id; }; typedef struct { struct Packet p; Word x; } Frame;"
    }
    config = Config(transformations={"rename": {"typedef": {"Word": "Packet"}}})
    assert Project(config).render_sources(source).single().count("<<uses>>") == 3


def test_record_rename_can_reuse_a_removed_alias():
    source = {"api.c": "typedef int Word; typedef struct { int id; } Packet;"}
    rules = {"rename": {"structs": {"Packet": "Word"}}}
    with pytest.raises(ValueError, match="merge typedefs into 'Word'"):
        Project(Config(transformations=rules)).render_sources(source)
    rules["remove"] = {"typedef": ["Word"]}
    result = Project(Config(transformations=rules)).render_sources(source)
    assert list(result.model.files["api.c"].structs) == ["Word"]


def test_scoped_rename_rejects_only_co_visible_typedefs():
    sources = {
        "word.h": "typedef int Word;",
        "packet.h": "typedef struct { int id; } Packet;",
        "a.c": '#include "word.h"\nWord x;',
        "b.c": '#include "packet.h"\nPacket y;',
    }
    config = Config(
        transformations={
            "file_selection": ["word.h"],
            "rename": {"typedef": {"Word": "Packet"}},
        }
    )
    project = Project(config)
    assert len(project.render_sources(sources).diagrams) == 2
    sources["both.c"] = (
        '#include "word.h"\n#include "packet.h"\ntypedef struct { Word x; Packet y; } Frame;'
    )
    with pytest.raises(
        ValueError,
        match="word.h and packet.h: rename would merge typedefs into 'Packet'",
    ):
        project.render_sources(sources)


def test_repeated_declaration_keeps_one_spelling_after_rename():
    sources = {
        "a.h": "typedef int Word;",
        "b.h": "typedef int Word;",
        "main.c": '#include "a.h"\n#include "b.h"\nWord x;',
    }
    config = Config(transformations={"rename": {"typedef": {"Word": "Count"}}})
    assert "Count x" in Project(config).render_sources(sources).single()
