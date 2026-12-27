"""C model regressions for templates and staged generation."""

from pathlib import Path

import pytest

from c2puml import Config, CParser, Parser, ProjectModel


def parse_text(tmp_path: Path, text: str):
    source = tmp_path / "module.c"
    source.write_text(text, encoding="utf-8")
    return CParser().parse_file(source, source.name)


def test_typed_references_cannot_consume_following_bodies(tmp_path):
    file = parse_text(
        tmp_path,
        """
        typedef enum Mode { IDLE, ACTIVE = FIELD(2, 1), MASK = 1U << 4 } Mode_t;
        struct Context { enum Mode mode; };
        static inline const struct Context *lookup(enum Mode mode) {
            struct Context *local = 0;
            return local;
        }
        enum Mode state;
        typedef union Storage { int value; } Storage_t;
        """,
    )
    assert list(file.structs) == ["Context"]
    assert list(file.enums) == ["Mode_t"]
    assert [(v.name, v.value) for v in file.enums["Mode_t"].values] == [
        ("IDLE", None),
        ("ACTIVE", "FIELD ( 2 , 1 )"),
        ("MASK", "1U << 4"),
    ]
    assert [g.name for g in file.globals] == ["state"]
    assert len(file.functions) == 1
    lookup = file.functions[0]
    assert lookup.is_static and lookup.is_inline and not lookup.is_declaration
    assert lookup.return_type == "static inline const struct Context *"
    assert lookup.parameters[0].type == "enum Mode"


def test_named_bit_fields_and_declarators_preserve_order(tmp_path):
    file = parse_text(
        tmp_path,
        """
        typedef struct Device {
            unsigned int enabled : 1, mode : MODE_BITS;
            uint8_t *head, tail, samples[2U][2 * WIDTH];
            unsigned long (*read)(int channel, void *ctx);
        } Device_t;
        static const uint16_t grid[ROWS][COLS] = {{1, 2}, {3, 4}};
        int first = CALL(1, 2), second = 3;
        """,
    )
    fields = file.structs["Device_t"].fields
    assert [(f.name, f.type, f.bit_width) for f in fields] == [
        ("enabled", "unsigned int", "1"),
        ("mode", "unsigned int", "MODE_BITS"),
        ("head", "uint8_t *", None),
        ("tail", "uint8_t", None),
        ("samples", "uint8_t[2][2 * WIDTH]", None),
        ("read", "unsigned long ( * ) ( int channel , void * ctx )", None),
    ]
    assert [v.name for v in file.globals] == ["grid", "first", "second"]
    assert file.globals[0].type == "static const uint16_t[ROWS][COLS]"
    assert file.globals[2].value == "3"


def test_callbacks_and_parameter_bounds(tmp_path):
    file = parse_text(
        tmp_path,
        """
        static const Result (*handlers[3])(int, Mailbox);
        void run(void (*notify)(int, char), const char *,
                 uint8_t data[SIZE][COLS], ...);
        """,
    )
    assert [f.name for f in file.functions] == ["run"]
    assert [v.name for v in file.globals] == ["handlers"]
    assert [(p.name, p.type) for p in file.functions[0].parameters] == [
        ("notify", "void ( * notify ) ( int , char )"),
        ("unnamed", "const char *"),
        ("data", "uint8_t[SIZE][COLS]"),
        ("...", "..."),
    ]


def test_macro_continuations_do_not_create_c_objects(tmp_path):
    file = parse_text(
        tmp_path,
        '# include "api.h"\n'
        "# define DECLARE() \\\n"
        "    int macro_object; \\\n"
        "    int macro_function(void);\n"
        "int user_function(void);\n",
    )
    assert file.includes == {"api.h"}
    assert len(file.macros) == 1
    assert "macro_function" in file.macros[0]
    assert [f.name for f in file.functions] == ["user_function"]
    assert not file.globals


def test_in_memory_and_json_models_agree(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".worktree" / "src"
    public = root / "public"
    public.mkdir(parents=True)
    (root / "other.h").write_text("int hidden(void);", encoding="utf-8")
    (public / "api.h").write_text(
        """
        typedef enum Flag { READY, FAILED } Flag_t;
        typedef struct Unit { unsigned int size:4; } Unit_t;
        int z(void);
        int a(void);
        """,
        encoding="utf-8",
    )
    config = Config(file_filters={"include": [r"^public/.*\.h$"]})
    parser = Parser()
    model = parser.parse_model([str(root)], config=config)
    assert not (tmp_path / "model.json").exists()
    assert list(model.files) == ["api.h"]
    file = model.files["api.h"]
    assert file.relative_path == "public/api.h"
    # Names are sorted at render time. The saved model must retain declaration order.
    assert [f.name for f in file.functions] == ["z", "a"]
    assert file.enums["Flag_t"].tag_name == "Flag"
    assert file.structs["Unit_t"].tag_name == "Unit"
    assert file.structs["Unit_t"].fields[0].bit_width == "4"
    assert parser.parse([str(root)], config=config) == "model.json"
    assert ProjectModel.load("model.json") == model


def test_distinct_source_roots_cannot_overwrite_the_same_filename(tmp_path):
    roots = [tmp_path / "driver", tmp_path / "test"]
    for root in roots:
        root.mkdir()
        (root / "api.h").write_text("int run(void);", encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"Duplicate filename detected.*api\.h"):
        Parser().parse_model([str(root) for root in roots])


def test_sibling_records_keep_their_own_children_and_array_bounds(tmp_path):
    file = parse_text(
        tmp_path,
        """
        typedef struct {
            int id;
            struct {
                unsigned int ready:1;
                union { int value; long raw; } payload;
            } first[CAPACITY];
            struct { union { int value; long raw; } payload; } second;
        } Frame;
        typedef void (*Callback)(struct { int code; } *context);
        """,
    )
    assert file.anonymous_relationships == {
        "Frame": ["Frame_first", "Frame_second"],
        "Frame_first": ["Frame_first_payload"],
        "Frame_second": ["Frame_second_payload"],
        "Callback": ["Callback_context"],
    }
    assert set(file.structs) == {
        "Frame",
        "Frame_first",
        "Frame_second",
        "Callback_context",
    }
    assert set(file.unions) == {"Frame_first_payload", "Frame_second_payload"}
    assert [(f.name, f.type) for f in file.structs["Frame"].fields] == [
        ("id", "int"),
        ("first", "Frame_first[CAPACITY]"),
        ("second", "Frame_second"),
    ]
    assert file.structs["Frame_first"].fields[0].bit_width == "1"
    assert not file.globals
