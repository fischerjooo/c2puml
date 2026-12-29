"""Line continuity during preprocessing, body compaction and C extraction."""

from __future__ import annotations

import pytest

from c2puml import CParser, PreprocessorManager
from c2puml.core import c_grammar
from c2puml.core.preprocessor import ConditionalError


def test_spliced_comment_delimiters_hide_directives_and_end_at_first_close() -> None:
    source = r"""# /\
* label *\
/ include "api.h"
#if 1 /\
* ignored
#error in condition
*/
int before;
#endif
/\
* ignored
#error in block
*\
/
int middle;
/* more */
int after;
/\
/ continued \
#error in line comment
"""
    model = CParser().parse_source(source, defines={})
    assert model.includes == {"api.h"}
    assert [g.name for g in model.globals] == ["before", "middle", "after"]


def test_spliced_comment_end_before_another_block_preserves_code() -> None:
    source = '/* start *\\\n/ int preserved; /* end */ const char *s = "/\\\n*";'
    model = CParser().parse_source(source)
    assert [g.name for g in model.globals] == ["preserved", "s"]
    assert model.globals[-1].value == '"/\\\n*"'


def test_splicing_a_comment_cannot_continue_the_next_blank_line() -> None:
    source = "// two backslashes " + "\\\\" + "\n\nint value;\n"
    model = CParser().parse_source(source)
    assert [g.name for g in model.globals] == ["value"]


@pytest.mark.parametrize("lines", [1, 127, 128, 129, 1024])
def test_plain_lines_do_not_hide_lexical_boundaries(lines: int) -> None:
    code = "x = x + 1;\n" * lines
    source = (
        "#if ACTIVE\n"
        + code
        + 'const char *s = "#else";\n'
        + code
        + "/* fake\n#error bad\n*/ #else\nint hidden;\n#endif\n"
    )
    text, _, _ = PreprocessorManager().prepare(source, {"ACTIVE": True})
    assert text.count("x = x + 1;") == lines * 2
    assert "hidden" not in text
    final = source.count("\n") + 1
    assert text.count("\n") == final - 1
    with pytest.raises(ConditionalError, match=rf"line {final}: #error final"):
        CParser().parse_source(source + "#error final\n", defines={})


def test_short_function_bodies_match_full_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = "".join(
        f"int f{i}(int n) {{ if (n > {i}) {{ return n; }} return -1; }}\n"
        for i in range(50)
    )
    compact, ranges = c_grammar._compact(source.encode())
    assert len(ranges) == 50 and len(compact) < len(source)
    parsed = CParser().parse_source(source)
    assert len(parsed.functions) == 50
    monkeypatch.setattr(c_grammar, "_compact", lambda data: (data, []))
    assert parsed == CParser().parse_source(source)


@pytest.mark.parametrize("spaces", ["", " ", "\t", " \t"])
def test_scanner_and_grammar_agree_on_continued_lines(spaces: str) -> None:
    splice = "\\" + spaces + "\n"
    code = (
        f"/{splice}* int hidden;\n#error ignored\n*{splice}/\n"
        f"int val{splice}ue;\n"
        f"// skipped {splice}int ignored;\nint last;"
    )
    model = CParser().parse_source(code, defines={})
    assert [(item.type, item.name) for item in model.globals] == [
        ("int", "value"),
        ("int", "last"),
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("defines", [None, {}])
@pytest.mark.parametrize("tail", ["n/*", '"//', '"/*'])
def test_split_escape_does_not_hide_following_declarations(newline, defines, tail):
    source = (
        'int before;\nconst char *s = "' + "\\" * 2 + "\n" + tail + '";\n'
        "#define FLAG \\\n1\n"
        "/* int hidden; */\nint ok(void) {return FLAG;}\n"
    ).replace("\n", newline)
    model = CParser().parse_source(source, defines=defines)
    assert [g.name for g in model.globals] == ["before", "s"]
    assert model.globals[1].value == '"\\' + tail + '"'
    assert [f.name for f in model.functions] == ["ok"]
    with pytest.raises(ConditionalError, match="line 8: #error"):
        CParser().parse_source(source + "#error bad", defines={})


def test_ordinary_splice_keeps_unrelated_escaped_backslash():
    source = 'const char *s = "a\\\\b\\\nc";'
    assert CParser().parse_source(source).globals[0].value == '"a\\\\b\\\nc"'


@pytest.mark.parametrize("count", [2, 3, 4, 5])
def test_only_split_escapes_require_literal_normalization(count):
    literal = '"' + "\\" * count + '\nn/*"'
    model = CParser().parse_source(
        f"const char *s = {literal}; int ok(void) {{return 0;}}"
    )
    assert model.globals[0].value == (
        literal if count % 2 else literal.replace("\\\n", "")
    )
    assert model.functions[0].name == "ok"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("gap", [" ", "\t", " \t"])
@pytest.mark.parametrize("directives", [False, True])
def test_gcc_spaced_continuations_in_literals(newline, gap, directives):
    splice = "\\" + gap + newline
    source = (
        f'const char *s = "a{splice}/*\\"";{newline}int ok(void) {{return 0;}}{newline}'
    )
    if directives:
        source += f'#include "sensor.h"{newline}'
    model = CParser().parse_source(source, defines={} if directives else None)
    assert [f.name for f in model.functions] == ["ok"]
    assert model.includes == ({"sensor.h"} if directives else set())
    with pytest.raises(
        ValueError, match=f"line {5 if directives else 4}: unterminated"
    ):
        CParser().parse_source(source + "/* missing")


def test_spaces_before_other_text_do_not_continue_a_line():
    source = "// ignored \\  x\nint visible;"
    assert CParser().parse_source(source).globals[0].name == "visible"


@pytest.mark.parametrize("quote,kind", [('"', "string"), ("'", "character")])
@pytest.mark.parametrize("defines", [None, {}, {"ACTIVE": 1}])
@pytest.mark.parametrize("ending", ["", "\\\r\nmore", '\\"'])
def test_unclosed_literal_points_to_opening_line(quote, kind, defines, ending):
    source = f'// " ignored\r\nint before;\r\nint x = {quote}a{ending};\r\nint ok(void) {{return 0;}}'
    with pytest.raises(
        ValueError, match=f"sensor.c: line 3: unterminated {kind} literal"
    ):
        CParser().parse_source(source, "sensor.c", defines=defines)


def test_only_selected_code_is_checked_for_unclosed_literals():
    source = (
        '#if ACTIVE\nconst char *s = "unfinished;\n#endif\nint ok(void) {return 0;}'
    )
    parser = CParser()
    assert parser.parse_source(source, defines={}).functions[0].name == "ok"
    with pytest.raises(ValueError, match="line 2: unterminated string"):
        parser.parse_source(source, defines={"ACTIVE": 1})


def test_partial_declarations_do_not_turn_valid_quotes_into_errors():
    source = r"""int before;
const char *s = "escaped \" and '" "more";
char quote = '\'';
int n = 1'000;
const char *raw = R"tag(first "
second)tag";
/* " */ int unfinished("""
    assert CParser().parse_source(source).globals[0].name == "before"


def test_spliced_number_separator_during_annotation_recovery():
    source = "#define API\nAPI int run(void);\nint n = 1\\\n'000;\n"
    CParser().parse_source(source)
    with pytest.raises(ValueError, match="line 5: unterminated string"):
        CParser().parse_source(source + 'char *s = "unfinished;')


def test_unresolved_merge_cannot_combine_alternative_apis():
    source = (
        "#if ACTIVE\r\n<<<<<<< HEAD\r\nint read(void);\r\n=======\r\n"
        "int read_new(void);\r\n>>>>>>> topic\r\n#endif\r\nint ok(void);"
    )
    parser = CParser()
    assert parser.parse_source(source, "api.h", defines={}).functions[0].name == "ok"
    for defines in (None, {"ACTIVE": 1}):
        with pytest.raises(
            ValueError, match="api.h: line 2: unresolved merge conflict"
        ):
            parser.parse_source(source, "api.h", defines=defines)


def test_conflict_examples_in_comments_and_literals_are_text():
    source = (
        "/*\n<<<<<<< HEAD\n*/\n"
        'const char *example = R"tag(\n<<<<<<< HEAD\n)tag";\n'
        "int ok(void);"
    )
    assert CParser().parse_source(source, "api.h").functions[0].name == "ok"


@pytest.mark.parametrize("kind", ["struct", "union", "typedef struct"])
def test_unclosed_record_cannot_swallow_prototypes(kind):
    source = (
        f"#if BROKEN\n{kind} Stream\n{{\nint (*read)(void);\n"
        "#endif\nint *open_stream(void);\nvoid close_stream(void);"
    )
    parser = CParser()
    assert len(parser.parse_source(source, "api.h", defines={}).functions) == 2
    with pytest.raises(
        ValueError, match=r"api.h: line 3: unclosed .*before open_stream\(\)"
    ):
        parser.parse_source(source, "api.h", defines={"BROKEN": 1})


def test_partial_callback_record_keeps_best_effort_recovery():
    source = "struct Stream;\nint ready(void);\nstruct Stream { int (*read)(void);"
    assert CParser().parse_source(source, "api.h").functions[0].name == "ready"


def test_linkage_brace_cannot_hide_swallowed_prototypes_in_overview():
    source = (
        '#ifdef __cplusplus\nextern "C" {\n#endif\n'
        "struct Stream { int (*read)(void);\n"
        "void close_stream(void);\n#ifdef __cplusplus\n}\n#endif"
    )
    parser = CParser()
    with pytest.raises(ValueError, match="line 4: unclosed struct"):
        parser.parse_source(source, "api.h")
    fixed = source.replace("void close_stream", "};\nvoid close_stream")
    assert parser.parse_source(fixed, "api.h").functions[0].name == "close_stream"
