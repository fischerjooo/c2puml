"""Explicit build profiles select C branches without invoking a compiler."""

import pytest

from c2puml import Config, Generator, Parser, PreprocessorManager, Transformer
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
        "#if MODE & 1\n#endif",
        "#if defined()\n#endif",
        "#if TEST(1)\n#endif",
        "#if V + 1\n#endif",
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
