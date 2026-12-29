"""Model integrity for file-scope C declarations."""

import pytest

from c2puml import CParser, Project, ProjectModel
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


def test_in_memory_source_matches_file_and_respects_profiles(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    parser = CParser()
    source = '\ufeff#if ENABLED\n#include "api.h"\nint read(void);\n#endif\n'
    model = parser.parse_source(source, "driver.h", defines={"ENABLED": True})
    assert model.name == model.file_path == model.relative_path == "driver.h"
    assert model.includes == {"api.h"}
    assert model.functions[0].name == "read"
    assert not list(tmp_path.iterdir())
    (tmp_path / "driver.h").write_text(source, encoding="utf-8")
    assert model == parser.parse_file("driver.h", "driver.h", defines={"ENABLED": True})
    assert not parser.parse_source(source, defines={}).functions


def test_in_memory_diagnostics_name_the_failing_source():
    parser = CParser()
    with pytest.raises(ValueError, match=r"driver\.h: line 2: #error"):
        parser.parse_source("int before;\n#error bad profile", "driver.h", defines={})
    with pytest.raises(TypeError, match="source must be a string"):
        parser.parse_source(b"int x;")
    with pytest.raises(ValueError, match="filename"):
        parser.parse_source("int x;", "  ")


def test_compact_scanning_keeps_positions_and_skips_only_function_bodies():
    source = r"""
    typedef struct __attribute__((packed)) { int n; } Data;
    Data value = (Data){ .n = 9 };
    int run(int (*cb)(char c)) {
        const char *txt = "escaped \" } { #";
        /* } */ if (txt) { return cb('}'); } // }
        return 0;
    } int after;
    """
    tokenizer = CTokenizer()
    full = tokenizer.tokenize(source)
    compact = tokenizer.tokenize(source, compact=True)
    assert "txt" not in [t.value for t in compact]
    assert next(t for t in compact if t.value == "after") == next(
        t for t in full if t.value == "after"
    )
    model = CParser().parse_source(source)
    assert [f.name for f in model.structs["Data"].fields] == ["n"]
    assert [f.name for f in model.functions] == ["run"]
    assert [g.name for g in model.globals] == ["value", "after"]
    assert ". n = 9" in model.globals[0].value


def test_preprocessor_inside_function_body_still_affects_later_declarations():
    source = """\
    int f(void) {
    #define FEATURE 1
    #if 0
    }
    #endif
    return 0;
    }
    #if FEATURE
    int active;
    #endif
    """
    model = CParser().parse_source(source, defines={})
    assert [fn.name for fn in model.functions] == ["f"]
    assert [g.name for g in model.globals] == ["active"]


def test_macro_prefixed_compound_literals_are_not_function_bodies():
    model = CParser().parse_source("""
        #define LIT(t) (t)
        struct Point { int x; };
        int x = LIT(int){42};
        int y[] = {LIT(int){1}, LIT(int){2}};
        struct Point p = LIT(struct Point){.x=12};
        int next(void) { return x; }
    """)
    assert [g.value for g in model.globals] == [
        "LIT ( int ){42}",
        "{LIT ( int ){1}, LIT ( int ){2}}",
        "LIT ( struct Point ){. x = 12}",
    ]
    assert [f.name for f in model.functions] == ["next"]


def test_padding_and_parenthesized_declarations():
    model = CParser().parse_source("""
        struct Flags { unsigned :1, ready:1, mode:2; unsigned int :2, value:3; };
        int (start)(void);
        int (counter);
        static __inline__ FUNC(void, FAST) stop(void) {}
    """)
    assert [(f.name, f.type, f.bit_width) for f in model.structs["Flags"].fields] == [
        ("ready", "unsigned", "1"),
        ("mode", "unsigned", "2"),
        ("value", "unsigned int", "3"),
    ]
    assert [f.name for f in model.functions] == ["start", "stop"]
    assert model.functions[1].is_inline
    assert [f.name for f in model.globals] == ["counter"]


def test_parenthesized_parameter_type_and_name_are_distinct():
    model = CParser().parse_source("""
        typedef int T;
        int run(int (T));
        int run(int (*f)(T)) { return f(1); }
        int other(int (value)) { return value; }
    """)
    assert [(p.name, p.type) for fn in model.functions for p in fn.parameters] == [
        ("unnamed", "int ( T )"),
        ("f", "int ( * f ) ( T )"),
        ("value", "int"),
    ]


def test_directives_splice_lines_before_comments_and_include_paths():
    source = r"""
    #include /* "ignored.h" */ "driver's.h"
    #include <api.h>
    #include FILENAME  // "not-a-path.h"
    #if WO\
RD == 1 // comment \
    && 0
    int enabled;
    #endif
    """
    model = CParser().parse_source(source, defines={"WORD": 1})
    assert model.includes == {"driver's.h", "api.h"}
    assert [g.name for g in model.globals] == ["enabled"]


def test_truncated_annotated_declarations_preserve_complete_predecessors():
    parser = CParser()
    for partial in ("[[", "__attribute__((", "if (flag) {"):
        model = parser.parse_source("int before; " + partial * 2000)
        assert [g.name for g in model.globals] == ["before"]


def test_function_typedefs_declare_handlers_but_pointers_stay_objects(tmp_path):
    header = tmp_path / "irq.h"
    header.write_text("""
        typedef void ISR(void);
        typedef ISR Handler;
        extern Handler Timer_ISR, UART_ISR, *vector;
        typedef ISR *Callback;
        extern Callback installed;
        #if TRACE
        extern ISR Trace_ISR;
        #endif
    """)
    project = Project.load(sources=tmp_path, roots="irq.h", defines={"TRACE": 1})
    result = project.run()
    irq = result.model.files["irq.h"]
    assert [(f.name, f.return_type, f.parameters) for f in irq.functions] == [
        ("Timer_ISR", "extern void", []),
        ("UART_ISR", "extern void", []),
        ("Trace_ISR", "extern void", []),
    ]
    assert all(f.is_declaration for f in irq.functions)
    assert [f.name for f in irq.globals] == ["vector", "installed"]
    assert """    -- Global Variables --
    + extern Callback installed
    + extern Handler * vector
    -- Functions --
    + void Timer_ISR()
    + void Trace_ISR()
    + void UART_ISR()
""" in result.single()
    saved = tmp_path / "model.json"
    result.model.save(saved)
    assert ProjectModel.load(saved) == result.model
    assert (
        "Trace_ISR"
        not in Project.load(sources=tmp_path, roots="irq.h", defines={}).run().single()
    )


def test_function_type_preserves_return_and_independent_parameters():
    file = CParser().parse_source("""
        typedef int *Read(unsigned channel);
        static Read first, second;
        typedef Read *ReadPtr;
        ReadPtr table[2];
    """)
    first, second = file.functions
    assert first.is_static and first.return_type == "static int *"
    assert first.parameters == second.parameters
    assert first.parameters[0].type == "unsigned"
    first.parameters[0].name = "changed"
    assert second.parameters[0].name == "channel"
    assert [f.name for f in file.globals] == ["table"]


@pytest.mark.parametrize("defines", [None, {}])
@pytest.mark.parametrize("opening", ["/* unfinished", "/*/", "/\\\n* unfinished"])
def test_unterminated_comment_reports_opening_line(defines, opening):
    source = f"int start(void) {{return 0;}}\n{opening}\nint stop(void) {{return 1;}}"
    with pytest.raises(
        ValueError, match=r"driver\.c: line 2: unterminated block comment"
    ):
        CParser().parse_source(source, "driver.c", defines=defines)


def test_block_comment_markers_in_literals_and_line_comments():
    source = '/* ok *\\\n/\nconst char *label = "/*";\n// /*\nint run(void) {}'
    assert CParser().parse_source(source).functions[0].name == "run"


def test_comment_inside_spliced_string_and_later_error():
    source = 'const char *s = "' + "\\" * 2 + '\nn/*";\nint ok(void){return 0;}\n'
    CParser().parse_source(source)
    with pytest.raises(ValueError, match="line 4: unterminated block comment"):
        CParser().parse_source(source + "/* unfinished")


def test_included_function_typedef_preserves_linkage_and_object_pointers(tmp_path):
    files = {
        "types.h": "typedef int Handler(int channel);",
        "api.h": '#include "types.h"\nvoid before(void); extern Handler read_pin, *vector, write_pin; void after(void);',
        "pin.c": '#include "api.h"\nint read_pin(int channel) {return channel;}',
        "other.h": "typedef int Handler;",
        "other.c": '#include "other.h"\nHandler count;',
    }
    project = Project.load()
    result = project.render_sources(files)
    api = result.model.files["api.h"]
    assert [fn.name for fn in api.functions] == [
        "before",
        "read_pin",
        "write_pin",
        "after",
    ]
    assert [obj.name for obj in api.globals] == ["vector"]
    assert result.model.files["other.c"].globals[0].name == "count"
    assert "+ int read_pin(int channel)" in result.diagrams["pin.puml"]
    assert (
        project.render_sources(dict(reversed(list(files.items())))).diagrams
        == result.diagrams
    )
    path = tmp_path / "model.json"
    result.model.save(path)
    assert ProjectModel.load(path) == result.model
    api.functions[1].parameters[0].name = "edited"
    assert api.functions[2].parameters[0].name == "channel"


def test_function_alias_chain_binds_at_each_header():
    files = {
        "base.h": "typedef int Handler(int channel);",
        "interface.h": '#include "base.h"\ntypedef Handler Input; typedef Input *Callback;',
        "api.h": '#include "interface.h"\ntypedef Input Sample; extern Sample sample, *vector; extern Callback hook;',
        "pin.c": '#include "api.h"\nint sample(int channel) {return channel;}',
        "unrelated.h": "typedef float Handler;",
    }
    project = Project.load()
    result = project.render_sources(files)
    api = result.model.files["api.h"]
    assert [fn.name for fn in api.functions] == ["sample"]
    assert [obj.name for obj in api.globals] == ["vector", "hook"]
    assert "+ int sample(int channel)" in result.single()
    for provider in ('#include "unrelated.h"', "typedef Input Handler;", ""):
        files["interface.h"] = provider + "\ntypedef Handler Input;"
        assert not project.render_sources(files).model.files["api.h"].functions


def test_handler_requires_agreement_on_an_earlier_sibling():
    files = {
        "common/types.h": "typedef int Handler(int pin);",
        "common/api.h": "extern Handler sample, *vector;",
        "common/board.h": '#include "types.h"\n#include "api.h"',
        "board/input.c": '#include "../common/board.h"\nint sample(int pin) {return pin;}',
        "other.h": "typedef float Handler;",
    }
    project = Project.load()
    result = project.render_sources(files)
    assert "+ int sample(int pin)" in result.single()
    assert [g.name for g in result.model.files["api.h"].globals] == ["vector"]
    for consumer in (
        '#include "api.h"',
        '#include "api.h"\n#include "types.h"',
        '#include "other.h"\n#include "api.h"',
        '#include "cycle.h"\n#include "api.h"\n#include "types.h"',
    ):
        result = project.render_sources(
            {**files, "second.c": consumer, "cycle.h": '#include "second.c"'}
        )
        assert not result.model.files["api.h"].functions
