"""Embedded header regressions on the same path used by the CLI."""

from pathlib import Path

import pytest

from c2puml import CParser
from c2puml.core.parser_tokenizer import CTokenizer


def parse(directory: Path, source: str, encoding="utf-8"):
    path = directory / "driver.h"
    path.write_bytes(source.encode(encoding))
    return CParser().parse_file(path, path.name)


def test_attributes_do_not_create_functions_or_hide_records(tmp_path):
    file = parse(
        tmp_path,
        """
        typedef struct __attribute__((packed)) Packet {
            __attribute__((aligned(8))) int count;
            int value __attribute__((deprecated("old")));
        } Packet_t;
        _Alignas(8) static Packet_t slot;
        __declspec(align(16)) unsigned long wide;
        [[nodiscard]] int check(const Packet_t *item) __attribute__((nonnull(1)));
        static __inline__ __attribute__((always_inline)) int size(void) {
            int local = 42;
            return local;
        }
    """,
    )
    assert [f.name for f in file.functions] == ["check", "size"]
    assert file.functions[1].is_static and file.functions[1].is_inline
    assert file.functions[1].return_type == "static __inline__ int"
    assert [(g.name, g.type) for g in file.globals] == [
        ("slot", "static Packet_t"),
        ("wide", "unsigned long"),
    ]
    record = file.structs["Packet_t"]
    assert record.tag_name == "Packet"
    assert [(f.name, f.type) for f in record.fields] == [
        ("count", "int"),
        ("value", "int"),
    ]


def test_declaration_macros_keep_spelling_and_do_not_become_functions(tmp_path):
    file = parse(
        tmp_path,
        """
        extern "C" {
            extern VAR(unsigned char, DATA) buffer[8];
            typedef struct {
                P2VAR(Device, AUTOMATIC, DATA) device;
            } Context;
            FUNC(Status, CODE) submit(P2CONST(Context, AUTOMATIC, DATA) ctx,
                                       VAR(unsigned int, AUTOMATIC) flags);
            LOCAL_INLINE FUNC(void, FAST) reset(void) { CALL(log); }
        }
    """,
    )
    assert [(g.name, g.type) for g in file.globals] == [
        ("buffer", "extern VAR(unsigned char, DATA)[8]")
    ]
    assert file.structs["Context"].fields[0].type == "P2VAR(Device, AUTOMATIC, DATA)"
    assert [f.name for f in file.functions] == ["submit", "reset"]
    assert file.functions[0].return_type == "FUNC(Status, CODE)"
    assert [(p.name, p.type) for p in file.functions[0].parameters] == [
        ("ctx", "P2CONST(Context, AUTOMATIC, DATA)"),
        ("flags", "VAR(unsigned int, AUTOMATIC)"),
    ]
    assert file.functions[1].is_inline


def test_function_pointer_declarators_are_distinct_from_functions(tmp_path):
    file = parse(
        tmp_path,
        """
        static int (*const handlers[4])(int channel);
        int (*select_handler(unsigned channel))(int);
        int start(void), stop(int code), *status;
        void bind(int (*const callback)(int), void done(unsigned result));
    """,
    )
    assert [f.name for f in file.functions] == [
        "select_handler",
        "start",
        "stop",
        "bind",
    ]
    assert file.functions[0].return_type == "int ( * ) ( int )"
    assert file.functions[0].parameters[0].name == "channel"
    assert [(p.name, p.type) for p in file.functions[-1].parameters] == [
        ("callback", "int ( * const callback ) ( int )"),
        ("done", "void ( * done ) ( unsigned result )"),
    ]
    assert [(g.name, g.type) for g in file.globals] == [
        ("handlers", "static int ( * const[4]) ( int channel )"),
        ("status", "int *"),
    ]


def test_named_and_shared_nested_member_types(tmp_path):
    file = parse(
        tmp_path,
        """
        struct Bus {
            struct Port { int id; } in, out;
            struct Port *current;
            const struct { unsigned flags:3; } control, backup;
            enum State { READY, OFF = 7 } state;
            union { char c; long bits; } payload;
        };
    """,
    )
    assert [(f.name, f.type) for f in file.structs["Bus"].fields] == [
        ("in", "struct Port"),
        ("out", "struct Port"),
        ("current", "struct Port *"),
        ("control", "const Bus_control"),
        ("backup", "const Bus_control"),
        ("state", "enum State"),
        ("payload", "Bus_payload"),
    ]
    assert file.structs["Port"].fields[0].name == "id"
    assert file.structs["Bus_control"].fields[0].bit_width == "3"
    assert file.enums["State"].values[-1].value == "7"
    assert file.anonymous_relationships == {"Bus": ["Bus_control", "Bus_payload"]}


def test_anonymous_declarations_have_distinct_stable_names(tmp_path):
    file = parse(
        tmp_path,
        """
        static struct { int a; } first = {0}, *other;
        struct { int b; } second;
        enum { LOW = 1, HIGH = 2 };
        enum { IDLE, BUSY } status;
        typedef struct opaque { int flags; } *Handle;
    """,
    )
    first, other, second, status = file.globals
    assert [g.name for g in file.globals] == ["first", "other", "second", "status"]
    assert other.type == first.type + " *"
    assert file.structs[first.type.split()[-1]].fields[0].name == "a"
    assert file.structs[second.type].fields[0].name == "b"
    assert file.enums[status.type].values[0].name == "IDLE"
    assert len(file.enums) == 2
    assert file.aliases["Handle"].original_type == "struct opaque *"


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-32", "cp1252"])
def test_windows_encodings_and_continuations(tmp_path, encoding):
    source = (
        '#define TITLE "Gerät"\r\n'
        "#define APPLY() \\\r\n  int hidden;\r\n"
        "// masked \\\r\nint hidden_too;\r\n"
        "int visible;\r\n"
    )
    file = parse(tmp_path, source, encoding)
    assert file.macros[0] == '#define TITLE "Gerät"'
    assert [f.name for f in file.globals] == ["visible"]
    token = next(t for t in CTokenizer().tokenize(source) if t.value == "visible")
    assert (token.line, token.column) == (6, 4)


def test_literal_whitespace_and_nested_bounds(tmp_path):
    file = parse(
        tmp_path,
        """
        const char *description = "a,  b & c";
        int data[sizeof(((Table *)0)->items[0])][2U];
    """,
    )
    assert file.globals[0].value == '"a,  b & c"'
    assert file.globals[1].type == "int[sizeof ( ( ( Table * ) 0 ) -> items[0])][2]"


def test_callbacks_with_nested_anonymous_arguments(tmp_path):
    file = parse(
        tmp_path,
        """
        typedef struct { int code; } (*Produce)(void);
        struct Hooks {
            void (*dispatch)(struct { int code; } *context);
        };
    """,
    )
    # Produce is a callback typedef, its anonymous return value is a record.
    result = file.aliases["Produce"].original_type
    record = result.partition("(")[0]
    assert result == f"{record}(* Produce)(void)"
    assert file.structs[record].fields[0].name == "code"
    assert file.structs["Hooks_context"].fields[0].name == "code"
    assert file.anonymous_relationships == {"Hooks": ["Hooks_context"]}
    assert (
        file.structs["Hooks"].fields[0].type == "void ( * ) ( Hooks_context * context )"
    )
