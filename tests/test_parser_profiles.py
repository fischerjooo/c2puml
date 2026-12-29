"""C declarations and source-order selection across the supported C grammars."""

import pytest

from c2puml import CParser, PreprocessorManager
from c2puml.core.parser_tokenizer import TokenType, source_regions


@pytest.mark.parametrize("defines", [None, {}])
def test_local_definitions_choose_top_level_arms_without_leaking(defines):
    parser = CParser()
    model = parser.parse_source(
        """\
#define ENABLE 1
#ifdef ENABLE
int enabled;
#else
int wrong;
#endif
#if 0
#undef ENABLE
#define LEAK 1
#elifdef ENABLE
#include "selected.h"
#else
#include "wrong.h"
#endif
#if 0
int hidden;
#else
int fallback;
#endif
#ifdef LEAK
int leaked;
#elifndef MISSING
int selected;
#endif
""",
        defines=defines,
    )
    assert [g.name for g in model.globals] == ["enabled", "fallback", "selected"]
    assert model.includes == {"selected.h"}
    assert model.macros == ["#define ENABLE 1"]
    other = parser.parse_source("#ifdef ENABLE\nint leaked;\n#endif", defines=defines)
    assert not other.globals


def test_visible_header_keeps_alternatives_but_only_active_macros_control_later_guards():
    source = """\
#ifndef API_H
#define API_H
#if 0
void debug(void);
#define TRACE
#else
void release(void);
#define RELEASE
#endif
#endif
#ifdef TRACE
int wrong;
#elif defined(RELEASE)
int selected;
#endif
"""
    model = CParser().parse_source(source)
    assert [f.name for f in model.functions] == ["debug", "release"]
    assert [g.name for g in model.globals] == ["selected"]
    explicit = CParser().parse_source(source, defines={})
    assert [f.name for f in explicit.functions] == ["release"]


@pytest.mark.parametrize(
    "prefix", [" \t", "/* config */ ", "\\\n  ", "/* split *\\\n/"]
)
def test_literal_hashes_do_not_hide_later_directives(prefix):
    source = 'const char *fmt = "item # %d";\n' + prefix + '#include "api.h"\n'
    assert CParser().parse_source(source, defines={}).includes == {"api.h"}


def test_adjacent_directives_preserve_lines_without_empty_code_spans():
    source = "".join(f"#define ID{i} {i}\n" for i in range(500))
    assert all(region.type is TokenType.DEFINE for region in source_regions(source))
    text, _, macros = PreprocessorManager().prepare(source + "int value;")
    assert text == "\n" * 500 + "int value;"
    assert len(macros) == 500


def test_storage_classes_type_calls_and_pointer_qualifiers_keep_their_spelling():
    model = CParser().parse_source("""
        extern _Thread_local int cache;
        int _Thread_local count;
        typedef unsigned _BitInt(12) Bits;
        typeof_unqual(cache) copy;
        double _Imaginary phase;
        void read(_BitInt(9) x, int * __restrict from, Bits * _Nullable to);
    """)
    assert [(g.name, g.type) for g in model.globals] == [
        ("cache", "extern _Thread_local int"),
        ("count", "int _Thread_local"),
        ("copy", "typeof_unqual(cache)"),
        ("phase", "double _Imaginary"),
    ]
    assert model.aliases["Bits"].original_type == "unsigned _BitInt(12)"
    assert [(p.name, p.type) for p in model.functions[0].parameters] == [
        ("x", "_BitInt(9)"),
        ("from", "int * __restrict"),
        ("to", "Bits * _Nullable"),
    ]


def test_declarator_normalization_never_rewrites_quoted_bounds():
    literal = r'"a   b [ 1 ] ( x ) * * \" end"'
    model = CParser().parse_source(f"""
        typedef char Label[sizeof({literal})];
        char buffer[sizeof({literal})];
        void bind(char input[sizeof({literal})]);
    """)
    assert literal in model.aliases["Label"].original_type
    assert literal in model.globals[0].type
    assert literal in model.functions[0].parameters[0].type


@pytest.mark.parametrize("defines", [None, {}])
def test_active_undef_disables_bare_feature_until_redefined(defines):
    parser = CParser()
    model = parser.parse_source(
        """\
#define TRACE 1
#undef TRACE
#if TRACE
#include "debug.h"
int debug(void);
#else
#include "release.h"
int release(void);
#endif
#define TRACE 1
#if 0
#undef TRACE
#endif
#if TRACE
int restored(void);
#endif
#undef EXTRA
#if 0
#elif EXTRA
int wrong(void);
#endif
""",
        defines=defines,
    )
    assert model.includes == {"release.h"}
    assert [f.name for f in model.functions] == ["release", "restored"]
    other = parser.parse_source("#if EXTRA\nint extra;\n#endif", defines=defines)
    assert bool(other.globals) == (defines is None)
