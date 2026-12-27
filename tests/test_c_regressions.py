"""Model integrity for file-scope C declarations."""

from c2puml import CParser
from c2puml.core.parser_tokenizer import CTokenizer


def parse_text(tmp_path, text):
    path = tmp_path / "declarations.c"
    path.write_text(text, encoding="utf-8")
    return CParser().parse_file(path, path.name)


def test_grouped_and_opaque_typedefs(tmp_path):
    model = parse_text(
        tmp_path,
        """
        typedef struct opaque Device, *DeviceHandle;
        typedef unsigned char Byte, *PByte, UUID[16];
        typedef union Data Data;
        typedef struct State { int count; } State, *StatePtr;
        """,
    )
    assert {k: v.original_type for k, v in model.aliases.items()} == {
        "Device": "struct opaque",
        "DeviceHandle": "struct opaque *",
        "Byte": "unsigned char",
        "PByte": "unsigned char *",
        "UUID": "unsigned char UUID[16]",
        "Data": "union Data",
        "StatePtr": "State *",
    }
    assert set(model.structs) == {"State"}
    assert not model.globals


def test_function_types_and_nested_callbacks_keep_separate_signatures(tmp_path):
    model = parse_text(
        tmp_path,
        """
        typedef int Callback(int data);
        typedef int (*Handler)(const char *name, int size), (*Command)(int attr);
        typedef int (*(*Factory)(int, char *))(double, void *);
        typedef struct opaque *(*Fetch)(void);
        """,
    )
    assert set(model.aliases) == {"Callback", "Handler", "Command", "Factory", "Fetch"}
    assert (
        model.aliases["Handler"].original_type
        == "int(* Handler)(const char * name , int size)"
    )
    assert model.aliases["Command"].original_type == "int(* Command)(int attr)"
    assert not model.functions
    assert not model.globals


def test_inline_tagged_objects_and_local_scope(tmp_path):
    model = parse_text(
        tmp_path,
        """
        typedef int Result;
        struct Report { int result; } report = {0}, *last;
        union Payload { int i; float f; } data;
        enum Color { RED, BLUE } status;
        static int add(int left, int right) {
            typedef int LocalOnly;
            enum Internal { DECODE, ENCODE } mode = DECODE;
            return mode + left + right;
        }
        """,
    )
    assert set(model.structs) == {"Report"}
    assert set(model.unions) == {"Payload"}
    assert set(model.enums) == {"Color"}
    assert set(model.aliases) == {"Result"}
    assert [(field.name, field.type, field.value) for field in model.globals] == [
        ("report", "struct Report", "{0}"),
        ("last", "struct Report *", None),
        ("data", "union Payload", None),
        ("status", "enum Color", None),
    ]


def test_declarations_after_multiline_comments_keep_source_positions(tmp_path):
    source = "/* first\n */ int first; /* next\n */ int second; /* tail */ int third;"
    model = parse_text(tmp_path, source)
    assert [field.name for field in model.globals] == ["first", "second", "third"]
    tokens = CTokenizer().tokenize(source)
    first = next(t for t in tokens if t.value == "first")
    assert (first.line, first.column) == (2, 8)


def test_declarations_after_continued_strings_survive_escaped_quotes(tmp_path):
    source = r"""const char *message = "line\
two \" end"; int after;"""
    model = parse_text(tmp_path, source)
    assert [field.name for field in model.globals] == ["message", "after"]


def test_keyword_case_is_significant_for_identifiers(tmp_path):
    model = parse_text(
        tmp_path,
        "typedef int INT; typedef void VOID; struct Struct { INT Int; }; VOID set(INT value);",
    )
    assert set(model.aliases) == {"INT", "VOID"}
    field = model.structs["Struct"].fields[0]
    assert (field.name, field.type) == ("Int", "INT")
    assert model.functions[0].return_type == "VOID"
