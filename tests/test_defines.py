"""Explicit build profiles select C branches without invoking a compiler."""

import pytest

from c2puml import (
    Config,
    CParser,
    Generator,
    Parser,
    PreprocessorManager,
    Project,
    Transformer,
)
from c2puml.core.parser_tokenizer import CTokenizer, TokenType
from c2puml.core.preprocessor import ConditionalError


@pytest.mark.parametrize(
    "defines, active, inactive",
    [
        ({"VERSION": 3, "TRACE": True}, "trace", ("release", "fallback")),
        ({"VERSION": "0x2U", "TRACE": False}, "release", ("trace", "fallback")),
        ({}, "fallback", ("trace", "release")),
    ],
)
def test_build_profile_filters_includes_macros_and_header_content(
    tmp_path, defines, active, inactive
):
    (tmp_path / "driver.c").write_text(
        """\
#if defined(VERSION) && (VERSION >= 3U) && \\
    TRACE // The verbose interface
#  define DRIVER_TRACE 1
#  include "trace.h"
#elif VERSION >= 2 && !defined DISABLED
#  define DRIVER_RELEASE 1
#  include "release.h"
#else
#  define DRIVER_FALLBACK 1
#  include "fallback.h"
#endif
#ifdef DRIVER_TRACE
void debug_handler(void) {}
#endif
""",
        encoding="utf-8",
    )
    for mode in ("trace", "release", "fallback"):
        (tmp_path / f"{mode}.h").write_text(
            f"""\
#ifndef API_H
#define API_H
#if !defined(DRIVER_TRACE)
int {mode}_handler(void);
#else
#error Macros from a different file leaked here
#endif
#endif /* API_H */
""",
            encoding="utf-8",
        )
    config = Config(defines=defines)
    project = Parser().parse_model([str(tmp_path)], config=config)
    driver = project.files["driver.c"]
    assert set(driver.includes) == {f"{active}.h"}
    assert driver.macros == [f"#define DRIVER_{active.upper()} 1"]
    for mode in ("trace", "release", "fallback"):
        assert [f.name for f in project.files[f"{mode}.h"].functions] == [
            f"{mode}_handler"
        ]
    diagrams = Generator(config).render_project(
        Transformer().transform_model(project, config)
    )
    output = diagrams["driver.puml"]
    assert f"{active}_handler" in output
    assert ("debug_handler" in output) == (active == "trace")
    for mode in inactive:
        assert mode not in output.lower()


def selected(source, defines):
    tokens = CTokenizer().tokenize(source)
    chosen = PreprocessorManager().process_file(tokens, defines)
    return [
        t.value for t in chosen if t.type in (TokenType.IDENTIFIER, TokenType.DEFINE)
    ]


def test_macros_follow_source_order_and_inactive_definitions_do_not_leak():
    source = """\
#ifdef EARLY
bad
#endif
#define EARLY 0
#if EARLY
#define LEAK
#undef FEATURE
#if UNSUPPORTED(1)
bad
#endif
#elif defined FEATURE
yes
#elif UNSUPPORTED(1)
bad
#else
bad
#endif
#undef EARLY
#ifdef LEAK
bad
#elifdef EARLY
bad
#elifndef MISSING
ok
#endif
"""
    assert selected(source, {"FEATURE": 0}) == ["yes", "ok"]


def test_numeric_suffixes_precedence_and_macro_aliases():
    source = """\
#define VER (LEVEL)
#define DISABLED 0
#define MACRO(x) x
#if defined(MACRO) && (VER == 0x0aUL) && !DISABLED && -2 < -1 && \\
    VER != 11 && VER <= 012 || MISSING
selected
#else
bad
#endif
"""
    assert selected(source, {"LEVEL": "0b1010"})[-1] == "selected"
    assert selected("#if 1 || 0 && 0\nyes\n#endif", {}) == ["yes"]


@pytest.mark.parametrize(
    "line",
    [
        "#if MODE &\n#endif",
        "#if defined()\n#endif",
        "#if TEST(1)\n#endif",
        "#if V + )\n#endif",
        "#if 0",
        "#else",
        "#if 1\n#else\n#elif 1\n#endif",
        "#define RECUR RECUR\n#if RECUR\n#endif",
        "#error wrong build",
    ],
)
def test_bad_active_directives_report_location(tmp_path, line):
    (tmp_path / "fault.c").write_text(line, encoding="utf-8")
    with pytest.raises(ConditionalError, match=r"fault\.c: line [1-9]"):
        Parser().parse_model([str(tmp_path)], config=Config(defines={}))


def test_ascii_conditions_preserve_quoted_names_and_escapes():
    source = r"""
#if 'A' == 65 && '0' == 48 && LETTER == 'A' && '/' == 47 /* ASCII */
#if '\n' == 10 && '\0' == 0 && '\'' == 39 && '\\' == 92
yes
#endif
#endif
"""
    assert selected(source, {"A": 1, "LETTER": "'A'"}) == ["yes"]
    assert selected(source, {"LETTER": "'B'"}) == []


def test_object_macros_are_substituted_before_arithmetic():
    source = """\
#define SUM 1 + 2
#define GROUPED (SUM)
#define ENABLE (1U << INDEX)
#define EMPTY
#if SUM * 3 == 7 && GROUPED * 3 == 9 && (FLAGS & ENABLE) EMPTY && !MISSING
enabled
#elif (FLAGS ^ ENABLE) == ENABLE
disabled
#else
other
#endif
"""
    assert selected(source, {"INDEX": 4, "FLAGS": "0x12u"})[-1] == "enabled"
    assert selected(source, {"INDEX": 4, "FLAGS": 0})[-1] == "disabled"


@pytest.mark.parametrize(
    "condition",
    [
        "1 + 2 * 3 == 7 && (1 << 2 + 1) == 8",
        "(5 | 6 ^ 3 & 1) == 7 && (~0U >> 63) == 1",
        "(-7 / 3 == -2) && (-7 % 3 == -1) && (7 % -3 == 1)",
        "9223372036854775807LL / 3 == 3074457345618258602LL",
        "0xFFFFFFFFFFFFFFFFULL + 1 == 0 && -1 > 0U",
        "-1 >> 1U == -1 && (-1U >> 63) == 1",
        "1 || 1 / 0",
        "!(0 && 2 % 0)",
        "(0 ? 1 / 0 : 1 ? 7 : (1 << 1000)) == 7",
        "(1 ? -1 : 1U / 0) > 0",
        "0 || 1 ? 0 ? 0 : 1 : 0",
    ],
)
def test_integer_conditions_follow_c_rules(condition):
    assert selected(f"#if {condition}\nyes\n#else\nno\n#endif", {}) == ["yes"]


@pytest.mark.parametrize(
    "condition,message",
    [
        ("1 / 0", "division by zero"),
        ("1 % 0", "remainder by zero"),
        ("1 << 64", "shift count"),
        ("1 >> -1", "shift count"),
        ("1 << 1000000000", "shift count"),
        ("0x10000000000000000ULL", "exceeds 64 bits"),
        ("'AB'", "unsupported character"),
        ("L'A'", "unsupported character"),
        ("'é'", "unsupported character"),
        (r"'\xFF'", "unsupported character"),
        ("08", "invalid integer"),
        ("1 ? 1", "expected ':'"),
        ("0 && (1 + )", "expected integer"),
        ("MISSING(5)", "function-like macro"),
        ("(" * 300 + "1" + ")" * 300, "nesting"),
    ],
)
def test_invalid_build_expressions_identify_directive(condition, message):
    with pytest.raises(ConditionalError, match=f"line 2: #if .*{message}"):
        selected(f"\n#if {condition}\nyes\n#endif", {})


def test_empty_macro_expansion_is_bounded():
    macros = {"A0": ""}
    for i in range(1, 26):
        macros[f"A{i}"] = f"A{i - 1} A{i - 1}"
    with pytest.raises(ConditionalError, match="expanded condition exceeds"):
        selected("#if A25 1\nyes\n#endif", macros)


def test_without_build_profile_preserve_alternatives_inside_header_guards():
    source = """\
#ifndef PROJECT_H
#define PROJECT_H
#if FEATURE
first
#else
second
#endif
#endif
#if 0
hidden
#endif
"""
    assert selected(source, None) == ["#define PROJECT_H", "first", "second"]
    assert selected(source, {}) == ["#define PROJECT_H", "second"]


def test_directives_keep_physical_lines_and_ignore_quoted_markers():
    source = r"""/* #error ignored
    */ # /* label */ define READY 1
#if READY
const char *s = "quoted \" #error";
char marker = '#';
// #error continued \
#error ignored
#include /* public */ "api.h"
#else
#error wrong branch
#endif
int after;
"""
    text, includes, macros = PreprocessorManager().prepare(source, {})
    assert includes == {"api.h"}
    assert macros == ["#define READY 1"]
    assert text.count("\n") == source.count("\n")
    for number in (3, 4, 11):
        assert text.splitlines()[number] == source.splitlines()[number]
    assert "wrong branch" not in text


def test_spliced_directives_and_cross_line_comments():
    source = r"""#de\
fine ENABLE 1 /* ignored
#error ignored
*/
#i\
f ENABLE
#inc\
lude <driver.h>
int value;
#endif
"""
    text, includes, macros = PreprocessorManager().prepare(source, {})
    assert text.strip() == "int value;"
    assert includes == {"driver.h"}
    assert macros[0].startswith("#define ENABLE 1")
    assert text.count("\n") == source.count("\n")


def test_compact_tokens_mask_bodies_without_changing_unicode_columns():
    source = 'extern "C" {int (run)(void) { char *tmp = "é"; return 0; } int after;}'
    lexer = CTokenizer()
    compact = lexer.tokenize(source, compact=True)
    full = lexer.tokenize(source)
    assert "tmp" not in [token.value for token in compact]
    assert next(t for t in compact if t.value == "after") == next(
        t for t in full if t.value == "after"
    )


def test_compact_tokens_keep_directives_inside_functions():
    source = "void configure(void) {\n#define ENABLED 1\n}\n"
    compact = CTokenizer().tokenize(source, compact=True)
    assert [t.value for t in compact if t.type is TokenType.DEFINE] == [
        "#define ENABLED 1"
    ]


def test_prepare_uses_fresh_macro_tables_for_each_file():
    manager = PreprocessorManager()
    manager.evaluator.add_define("FEATURE", "1")
    defines = {"FEATURE": 1}
    for profile in (None, defines):
        manager.prepare("#undef FEATURE\n", profile)
        text, _, _ = manager.prepare("#ifdef FEATURE\nint ok;\n#endif", profile)
        assert text.strip() == "int ok;"
    assert defines == {"FEATURE": 1}


@pytest.mark.parametrize("defines", [None, {}, {"FEATURE": 1}])
def test_digraph_directives_match_hash_without_rewriting_source(defines):
    prefix = 'const char *s = "%:if";\n// %:error\nint n;\n'
    source = """\
/* leading */ {marker} if FEATURE
{marker}define LABEL "%:value"
{marker}include "active.h"
int enabled(void);
{marker}else
int disabled(void);
{marker}endif"""
    manager = PreprocessorManager()
    expected = manager.prepare(prefix + source.format(marker="#"), defines)
    assert manager.prepare(prefix + source.format(marker="%:"), defines) == expected
    assert expected[0].startswith(prefix)


def test_spliced_digraph_and_mixed_directives():
    source = "%\\\n:if 1\nint ready(void);\n#endif\n%:error stop"
    with pytest.raises(ConditionalError, match="line 5: #error.*stop"):
        PreprocessorManager().prepare(source, {})


def test_digraph_define_tokens():
    for compact in (False, True):
        tokens = CTokenizer().tokenize("%:define X 1", compact=compact)
        assert tokens[0].type is TokenType.DEFINE
        assert tokens[0].value == "#define X 1"


def test_header_aliases_follow_active_definitions_at_each_include():
    source = """\
#define SELECTED DRIVER
#if FEATURE
#include /* build */ SELECTED // "decoy.h"
#undef DRIVER
#define DRIVER <next.h>
#include SELECTED
#else
#include "inactive.h"
#endif
#undef DRIVER
#include SELECTED
"""
    _, includes, macros = PreprocessorManager().prepare(
        source, {"FEATURE": 1, "DRIVER": '"first.h"'}
    )
    assert includes == {"first.h", "next.h"}
    assert macros == ["#define SELECTED DRIVER"]


def test_unresolved_include_operands_do_not_create_dependencies():
    source = """\
#define A B
#define B A
#define CALL(x) "ignored.h"
#define TWO "a.h" "b.h"
#include A
#include CALL(x)
#include TWO
#include UNKNOWN // "missing.h"
#include "real.h"
"""
    assert PreprocessorManager().prepare(source, {})[1] == {"real.h"}


def test_header_alias_depth_and_quoted_comment_markers():
    aliases = {f"H{i}": f"H{i + 1}" for i in range(64)}
    source = '#define H64 "dir//api.h" // trailing comment\n#include '
    assert PreprocessorManager().prepare(source + "H1", aliases)[1] == {"dir//api.h"}
    assert not PreprocessorManager().prepare(source + "H0", aliases)[1]


def test_angle_replacement_with_embedded_macro_cannot_claim_literal_header():
    source = "#define T bad\n#define H <T.h>\n"
    prepare = PreprocessorManager().prepare
    assert not prepare(source + "#include H", {})[1]
    assert prepare(source + "#include <T.h>", {})[1] == {"T.h"}
    assert prepare(source + '#define Q "T.h"\n#include Q', {})[1] == {"T.h"}


@pytest.mark.parametrize("override", [None, "const"])
def test_register_qualifiers_keep_field_names_and_links(override):
    defines = {"__IO": override} if override else {}
    config = Config(defines=defines, render={"roots": ["uart.h"]})
    sources = {
        "types.h": "typedef unsigned int Word; typedef struct { Word data; } Channel;",
        "uart.h": """
#include "types.h"
#ifndef __IO
#define __IO volatile
#endif
#define __I volatile const
#define __IOM __IO
typedef struct {
    __IO Word CTRL;
    __I Word STATUS;
    __IOM Channel channels[2];
    struct { __IO unsigned ENABLE:1; } bits;
} UART;
""",
    }
    result = Project(config).render_sources(sources)
    qualifier = override or "volatile"
    text = result.single()
    assert f"{qualifier} Word CTRL" in text
    assert "volatile const Word STATUS" in text
    assert f"{qualifier} Channel[2] channels" in text
    assert f"{qualifier} unsigned ENABLE : 1" in text
    assert "TYPEDEF_UART ..> TYPEDEF_CHANNEL : <<uses>>" in text
    assert "#define __IOM __IO" in text


def test_qualifier_macros_follow_active_definitions_only():
    source = """#define ACCESS MODE
#define MODE volatile
ACCESS int first;
#if 0
#undef MODE
#endif
ACCESS int second;
#undef MODE
#define MODE const
ACCESS int third;
#undef MODE
typedef int MODE;
MODE last;
"""
    text, _, _ = PreprocessorManager().prepare(source, {})
    assert [line for line in text.splitlines() if line] == [
        "volatile int first;",
        "volatile int second;",
        "const int third;",
        "typedef int MODE;",
        "MODE last;",
    ]
    assert text.count("\n") == source.count("\n")


def test_configured_qualifiers_without_directives_and_opaque_tokens():
    source = "void read(RO unsigned * RESTRICT value);"
    defines = {"RO": "const", "RESTRICT": "restrict"}
    function = CParser().parse_source(source, defines=defines).functions[0]
    assert [(p.name, p.type) for p in function.parameters] == [
        ("value", "const unsigned * restrict")
    ]
    opaque = """/* RO */ char c = 'X'; // RO
const char *s = "RO"; int RO_FLAG; int NO_RO;
typedef int __IO; __IO field;
"""
    prepare = PreprocessorManager().prepare
    assert prepare(opaque, {**defines, "X": "volatile"})[0] == opaque
    mixed = "A B MIX EMPTY CALL(RO_FLAG) OTHER"
    macros = {**defines, "A": "B", "B": "A", "MIX": "volatile int", "EMPTY": ""}
    assert prepare("#define CALL(x) volatile\n" + mixed, macros)[
        0
    ].strip() == mixed.replace("EMPTY", " ")


def test_qualifier_expansion_joins_identifiers_before_macro_lookup():
    source = "int IO\\\nStatus;\nextern ACC\\\nESS int x;\nint Device\\\nIO;"
    defines = {"IO": "volatile", "ACCESS": "volatile"}
    text, _, _ = PreprocessorManager().prepare(source, defines)
    assert text.count("\n") == source.count("\n")
    file = CParser().parse_source(source, defines=defines)
    assert [(g.name, g.type) for g in file.globals] == [
        ("IOStatus", "int"),
        ("x", "extern volatile int"),
        ("DeviceIO", "int"),
    ]


def test_composed_register_qualifiers_use_current_definitions():
    source = """#define READ IO const
#define STATUS READ
#if ENABLED
typedef struct { STATUS Channel DATA; } UART;
#endif
#undef IO
#define IO volatile
typedef struct { READ Channel LAST; } Tail;
"""
    prepare = PreprocessorManager().prepare
    text = prepare(source, {"IO": "const", "ENABLED": 1})[0]
    assert "const const Channel DATA;" in text
    assert "volatile const Channel LAST;" in text
    assert "STATUS Channel DATA;" in prepare(source, {"ENABLED": 1})[0]
    assert "DATA" not in prepare(source, {})[0]


def test_composed_qualifiers_reject_partial_expansion_and_cycles():
    macros = {
        "IO": "volatile",
        "R": "IO const",
        "TRIPLE": "R IO",
        "LONG": "R R",
        "CYCLE": "IO CYCLE",
        "TYPE": "IO int",
        "UNKNOWN": "IO MISSING",
    }
    source = "TRIPLE LONG CYCLE TYPE UNKNOWN"
    assert PreprocessorManager().prepare(source, macros)[0] == (
        "volatile const volatile LONG CYCLE TYPE UNKNOWN"
    )


def test_storage_macros_preserve_imports_definitions_and_local_changes():
    source = """#ifndef API
#define API extern
#endif
#define IMPORT API
IMPORT int remote;
API int ready = 1;
#undef API
#define API static
IMPORT int local;
int read(void){ return remote + ready + local; }
"""
    result = Project.load(defines={}).render_sources({"app.c": source})
    assert [(g.name, g.type, g.value) for g in result.model.files["app.c"].globals] == [
        ("remote", "extern int", None),
        ("ready", "extern int", "1"),
        ("local", "static int", None),
    ]
    text = result.single()
    assert (
        "remote" not in text
        and "extern int ready" in text
        and "static int local" in text
    )
    configured = Project.load(defines={"API": "static"}).render_sources(
        {"app.c": source}
    )
    assert "static int remote" in configured.single()


def test_storage_specifier_lists_expand_only_when_fully_resolved():
    macros = {
        "API": "extern",
        "READ": "API const",
        "BAD": "READ static",
        "DOUBLE": "API API",
        "PART": "API UNKNOWN",
        "LOOP": "API LOOP",
        "LONG": "READ const volatile",
    }
    source = 'READ int x; BAD DOUBLE PART LOOP LONG UNKNOWN "API" /* API */'
    assert PreprocessorManager().prepare(source, macros)[0] == source.replace(
        "READ", "extern const"
    )
    assert (
        PreprocessorManager()
        .prepare("#define API extern\n#undef API\nAPI x;", {})[0]
        .strip()
        == "API x;"
    )


def test_storage_aliases_match_literal_declarations_and_parameter_bounds():
    source = "READ unsigned status; int read(int x[MIN 4]){return x[0];}"
    macros = {"API": "extern", "READ": "API const volatile", "MIN": "static"}
    files = {"api.h": "int read(int x[static 4]);", "app.c": source}
    result = Project.load(defines=macros).render_sources(files)
    files["app.c"] = source.replace("READ", "extern const volatile").replace(
        "MIN", "static"
    )
    literal = Project.load(defines={}).render_sources(files)
    assert result.diagrams == literal.diagrams
    assert "+ int read(" in result.single()
    assert result.model.files["app.c"].globals == literal.model.files["app.c"].globals


@pytest.mark.parametrize(
    "specifiers",
    [
        "static inline",
        "inline static",
        "extern inline",
        "inline",
        "static __inline",
        "static __inline__",
        "extern",
        "static",
    ],
)
def test_function_specifier_macros_match_literal_linkage(specifiers):
    files = {"api.h": "int add(int);", "app.c": "LOCAL int add(int i){return i+1;}"}
    result = Project.load(defines={"LOCAL": specifiers}).render_sources(files)
    files["app.c"] = files["app.c"].replace("LOCAL", specifiers)
    literal = Project.load(defines={}).render_sources(files)
    assert result.diagrams == literal.diagrams
    assert (
        result.model.files["app.c"].functions == literal.model.files["app.c"].functions
    )
    assert ("+ " in result.single()) == ("static" not in specifiers)


def test_function_specifier_aliases_follow_active_definitions():
    source = """#if ENABLE
#ifndef STORAGE
#define STORAGE static
#endif
#define ACCESS STORAGE inline const
ACCESS int *get(void){return 0;}
#undef STORAGE
#define STORAGE extern
ACCESS int *fetch(void){return 0;}
#define STOP static _Noreturn
STOP void halt(void){for (;;) {}}
#endif
"""
    parser = CParser()
    file = parser.parse_source(source, defines={"ENABLE": 1})
    assert [(f.name, f.return_type) for f in file.functions] == [
        ("get", "static inline const int *"),
        ("fetch", "extern inline const int *"),
        ("halt", "static _Noreturn void"),
    ]
    assert not parser.parse_source(source, defines={}).functions
    assert not file.functions[-1].is_inline
    header = Project.load(roots=["api.h"], defines={"ENABLE": 1}).render_sources(
        {"api.h": source}
    )
    assert "get(" in header.single() and "fetch(" in header.single()
    assert "halt(" not in header.single()


def test_unused_specifiers_skip_the_word_scanner(monkeypatch):
    from c2puml.core import preprocessor

    monkeypatch.setattr(preprocessor, "CODE_WORDS", None)
    source = "unsigned sum(unsigned a, unsigned b){return a+b;}\n"
    prepare = PreprocessorManager().prepare
    assert prepare(source, {"LOCAL": "static inline", "TRACE": 1})[0] == source
    assert prepare("#define API extern\n" + source, {})[0] == "\n" + source


@pytest.mark.parametrize("extra", [0, 32])
def test_specifier_scan_preserves_aliases_and_spliced_names(extra):
    macros = {f"FLAG{i}": i for i in range(extra)}
    macros.update({"LOCAL": "static inline", "FAST": "LOCAL"})
    source = 'FAST int f(void); /* FAST */ char *s="FAST"; int FASTEST;'
    prepare = PreprocessorManager().prepare
    assert prepare(source, macros)[0] == source.replace("FAST", "static inline", 1)
    assert prepare("FA\\\nST int g(void);", macros)[0] == "static inline\n int g(void);"


def test_numeric_flags_do_not_exhaust_specifier_probes(monkeypatch):
    from c2puml.core import preprocessor

    flags = {f"FLAG{i}": " 0x1 " for i in range(128)}
    flags.update({f"ALIAS{i}": "LOCAL" for i in range(15)})
    flags["MASK"] = "UINT8_C(1)"
    flags["LOCAL"] = "static inline"
    source = "#if FLAG0\n/** \\brief Read. */\nint f(void){return FLAG1;}\n#endif"
    monkeypatch.setattr(preprocessor, "CODE_WORDS", None)
    assert "return FLAG1" in PreprocessorManager().prepare(source, flags)[0]


@pytest.mark.parametrize("aliases", [15, 16])
def test_late_specifier_aliases_with_numeric_profiles(aliases):
    flags = {f"FLAG{i}": i for i in range(64)}
    flags.update({f"API{i}": " FLAG0 " for i in range(aliases)})
    source = """#undef FLAG0
#define FLAG0 extern
API0 int imported;
#undef FLAG0
#define FLAG0 1
#if FLAG0
API0 int unchanged;
#endif
"""
    text = PreprocessorManager().prepare(source, flags)[0]
    assert "extern int imported;" in text
    assert "API0 int unchanged;" in text


def test_stringifier_names_follow_object_aliases_at_both_stages(caplog):
    source = """#define RAW(x) #x
#define STR(x) RAW(x)
#define SELECT STR
#include SELECT(BOARD)
#undef SELECT
#define SELECT ALT
#define ALT(x) SECOND(x)
#define SECOND RAW
#include SELECT(NEXT)
#undef SECOND
#define SECOND SELECT
#include SELECT(LOOP)
#include RAW(BOARD)
"""
    flags = {"BOARD": "boards/a.h", "NEXT": "boards/b.h", "LOOP": "wrong.h"}
    file = CParser().parse_source(source, defines=flags)
    assert file.include_order == ["boards/a.h", "boards/b.h"]
    assert len(caplog.records) == 2


def test_include_alias_stringifies_at_use_site(caplog):
    source = """#define RAW(x) #x
#define STR(x) RAW(x)
#define HEADER STR(BOARD)
#define SELECTED HEADER
#define BOARD boards/a.h
#include SELECTED
#undef BOARD
#define BOARD boards/b.h
#include HEADER
#undef STR
#include SELECTED
"""
    file = CParser().parse_source(source, defines={})
    assert file.include_order == ["boards/a.h", "boards/b.h"]
    assert len(caplog.records) == 1
    assert "main.c:11: Skipped '#include SELECTED'" in caplog.text


def test_two_stage_include_stringification_tracks_current_macros():
    source = """#define STR(x) RAW(x)
#define RAW(name) #name
#define SELECT CONFIG
#if ENABLE
#include STR(SELECT)
#endif
#undef CONFIG
#define CONFIG next.h
#include STR(CONFIG)
#undef RAW
#define RAW(x) "other.h"
#undef CONFIG
#define CONFIG ignored.h
#include STR(CONFIG)
"""
    parser = CParser()
    file = parser.parse_source(
        source, defines={"CONFIG": "inc/board-v2.h", "ENABLE": 1}
    )
    assert file.include_order == ["inc/board-v2.h", "next.h"]
    assert parser.parse_source(source, defines={}).includes == {"next.h"}


@pytest.mark.parametrize("value", ['"board.h"', "DIR/board.h", "CONFIG", "a.h b.h"])
def test_stringification_rejects_partial_or_recursive_header_names(value):
    source = """#define STR(x) RAW(x)
#define RAW(x) #x
#define DIR inc
#include STR(CONFIG)
#include RAW(CONFIG)
"""
    assert not CParser().parse_source(source, defines={"CONFIG": value}).includes


def test_unexpanded_include_warning_is_specific_to_active_explicit_builds(caplog):
    source = """#define FIRST SECOND
#define SECOND FIRST
#if ENABLED
#include FIRST
#endif
#include DRIVER
"""
    parser = CParser()
    parser.parse_source(source)
    assert not caplog.records
    parser.parse_source(source, defines={})
    assert len(caplog.records) == 1
    assert "main.c:6: Skipped '#include DRIVER'" in caplog.text
    caplog.clear()
    model = parser.parse_source(source, defines={"DRIVER": '"board.h"', "ENABLED": 1})
    assert model.includes == {"board.h"}
    assert len(caplog.records) == 1
    assert "main.c:4: Skipped '#include FIRST'" in caplog.text


def test_empty_export_annotation_preserves_header_return_type():
    header = "#ifndef API\n#define API\n#endif\n#define PUBLIC API\nPUBLIC int read_value(void);"
    for defines in ({}, {"API": ""}):
        text = (
            Project.load(roots="api.h", defines=defines)
            .render_sources({"api.h": header})
            .single()
        )
        assert "+ int read_value()" in text


def test_empty_annotation_scope_and_alias_limits():
    source = '#define API\nAPI int x; "API" /* API */\n#undef API\nAPI int y;'
    assert (
        PreprocessorManager().prepare(source, {})[0].strip()
        == 'int x; "API" /* API */\n\nAPI int y;'
    )
    macros = {"A0": ""}
    for i in range(1, 26):
        macros[f"A{i}"] = f"A{i - 1} A{i - 1}"
    assert PreprocessorManager().prepare("A25 int x;", macros)[0] == "A25 int x;"


def test_empty_annotation_keeps_adjacent_tokens_separate():
    source = "int x=8+API+2; int a[8+API+2]; int y=8/API*p;"
    assert PreprocessorManager().prepare(source, {"API": ""})[0] == source.replace(
        "API", " "
    )


def test_header_version_error_explains_file_local_defines():
    files = {
        "api.h": "#define API_VERSION 3",
        "api.c": '#include "api.h"\n#if API_VERSION != 3\n#error version mismatch\n#endif\nint ready(void) { return 1; }',
    }
    for defines in ({}, {"API_VERSION": 2}):
        with pytest.raises(ConditionalError) as exc:
            Project.load(defines=defines).render_sources(files)
        assert str(exc.value).endswith(
            "api.c: line 3: #error version mismatch "
            "(Check defines for this build. Includes do not import macros.)"
        )
    assert (
        "ready()"
        in Project.load(defines={"API_VERSION": 3}).render_sources(files).single()
    )


@pytest.mark.parametrize(
    "prefix", ["", '#if 0\n#include "unused.h"\n#endif\n#if 1\n', '#include "api.h"\n']
)
def test_error_without_conditional_include_context_stays_concise(prefix):
    with pytest.raises(ConditionalError) as exc:
        PreprocessorManager().prepare(prefix + "#error board disabled", {})
    assert (
        str(exc.value) == f"line {len(prefix.splitlines()) + 1}: #error board disabled"
    )


def test_identity_returns_are_local_to_the_selected_build():
    header = """#ifndef EXPORT
#define API(T) T
#else
#define API(T) T CALL
#endif
typedef struct Node { int id; } Node;
API(Node *) make(void);
API(const char*) label(void);
API(void) reset(void);
"""
    files = {
        "api.h": header,
        "api.c": '#include "api.h"\nAPI(Node *) make(void) { return 0; }',
    }
    project = Project.load(defines={})
    text = project.render_sources(files).single()
    assert text.count("API(Node *) make(") == 1
    assert "+ Node * make()" in text
    assert "+ const char * label()" in text
    assert "+ void reset()" in text
    for other in (Project.load(), Project.load(defines={"EXPORT": 1})):
        assert "API(void) reset(" in other.render_sources(files).single()


def test_identity_returns_respect_source_order_and_protected_text():
    source = """#define API(T) T
/*
API(int) comment(void);
*/
const char *s = "API(int) literal(void)";
API(void) (*cb)(int);
API(const struct Node *)get(void);
#undef API
API(int) unknown(void);
#define API(T) T CALL
API(int) changed(void);
"""
    text = PreprocessorManager().prepare(source, {})[0]
    assert text.splitlines()[1:6] == source.splitlines()[1:6]
    assert text.splitlines()[6] == "    const struct Node * get(void);"
    assert "API(int) unknown" in text and "API(int) changed" in text


def test_split_return_wrapper_preserves_function_location():
    source = "#define API(T) T\nAPI(const char *)\n  version\n(void);\n"
    text = PreprocessorManager().prepare(source, {})[0]
    assert text.splitlines()[2:] == source.splitlines()[2:]
    diagram = (
        Project.load(roots="api.h", defines={})
        .render_sources({"api.h": source})
        .single()
    )
    assert "+ const char * version()" in diagram
    for suffix in ("(*callback)(void);", "#undef API\nversion(void);"):
        code = "#define API(T) T\nAPI(int)\n" + suffix
        assert "API(int)" in PreprocessorManager().prepare(code, {})[0]


@pytest.mark.parametrize(
    "defines, expected",
    [
        ({}, "int8_t"),
        ({"STATUS": "int16_t"}, "int16_t"),
        ({"STATUS": "signed char"}, "signed char"),
        ({"STATUS": "int"}, "int"),
    ],
)
def test_integer_interface_types(defines, expected):
    source = """#ifndef STATUS
#define STATUS int8_t
#endif
#define RESULT STATUS
typedef RESULT (*Read)(void);
typedef struct { Read read; STATUS status; } Device;
"""
    text = (
        Project.load(roots="api.h", defines=defines)
        .render_sources({"api.h": source})
        .single()
    )
    assert f"alias of {expected}(* Read)" in text
    assert f"+ {expected} status" in text
    assert "TYPEDEF_DEVICE ..> TYPEDEF_READ : <<uses>>" in text


def test_fixed_width_specifier_limits():
    macros = {"REG": "volatile uint32_t", "BAD": "REG int8_t", "CUSTOM": "device_t"}
    source = 'REG data; BAD x; CUSTOM y; "REG" /* REG */'
    assert PreprocessorManager().prepare(source, macros)[0] == source.replace(
        "REG", "volatile uint32_t", 1
    )


def test_whole_integer_aliases_do_not_resolve_partial_types():
    macros = {"WORD": "unsigned long long int", "BAD": "WORD char", "LOOP": "LOOP"}
    source = "#define RESULT WORD\nRESULT a; BAD b; LOOP c;\n#undef WORD\nRESULT d;"
    text = PreprocessorManager().prepare(source, macros)[0]
    assert text.strip() == "unsigned long long int a; BAD b; LOOP c;\n\nRESULT d;"


def test_plain_specifiers_keep_complete_initializer_words():
    prepare = PreprocessorManager().prepare
    source = "LOCAL int table[] = {0xFFu, 12u, 7LOCAL, NAME_2, LOCALITY};"
    defines = {"LOCAL": "static", "u": "const", "xFFu": "", "NAME": "volatile"}
    expected = source.replace("LOCAL", "static", 1)
    assert prepare(source, defines)[0] == expected
    assert prepare(source + " /* LOCAL */", defines)[0] == expected + " /* LOCAL */"
    assert prepare("123 int n;", {"123": "static"})[0] == "static int n;"
