"""Stress cases for declaration-only extraction and large input trees."""

from pathlib import Path

import pytest

from c2puml import Config, CParser, Parser
from c2puml.core import c_grammar


def test_large_bodies_do_not_reach_the_grammar(monkeypatch):
    sizes = []
    parse = c_grammar.parse

    def track(data):
        sizes.append(len(data))
        return parse(data)

    monkeypatch.setattr(c_grammar, "parse", track)
    source = (
        r"""
        #define BEFORE 1
        static int (*select(int n))(int) {
            const char *s = "}\" /* {";
            char c = '}';
            // } \
            }
            /* { */ if (n) { return 0; }
            #define IN_BODY 1
        """
        + " if (n) { --n; } " * 4000
        + """
        }
        #if BEFORE && IN_BODY
        FUNC(int, FAST) run(unsigned value);
        #endif
    """
    )
    model = CParser().parse_source(source, defines={})
    assert [(f.name, f.is_declaration) for f in model.functions] == [
        ("select", False),
        ("run", True),
    ]
    assert model.functions[1].return_type == "FUNC(int, FAST)"
    assert not model.globals
    assert sizes and max(sizes) < len(source) // 10


def test_large_initializers_and_compound_literals_are_never_discarded():
    data = ", ".join(str(i) for i in range(1400))
    model = CParser().parse_source(f"""
        struct __attribute__((packed)) Info {{ int size; }};
        int *data = (int[]){{{data}}};
        int *other = TABLE(int){{{data}}};
        static int run(int x) {{ {"x++;" * 1000} return x; }}
    """)
    assert model.structs["Info"].fields[0].name == "size"
    assert [g.name for g in model.globals] == ["data", "other"]
    assert all(data in g.value for g in model.globals)
    assert model.functions[0].name == "run"


def test_compaction_matches_unmodified_translation_unit(monkeypatch):
    body = 'if (x) { const char *t = "/* } */"; ++x; }\n' * 40
    source = 'extern "C" {int wrap(void) {return 1;}}\n'
    source += "".join(
        f"int read{i}(int x) {{ {body} return x; }}\n"
        f"typedef struct {{ unsigned v:{(i % 8) + 1}; }} Flags{i};\n"
        for i in range(60)
    )
    source += "int incomplete(void) {"
    parsed = CParser().parse_source(source)
    monkeypatch.setattr(c_grammar, "_compact", lambda data: (data, []))
    assert parsed == CParser().parse_source(source)
    assert len(parsed.structs) == 60


def test_discovery_orders_nested_files_and_prunes_hidden_or_excluded_inputs(tmp_path):
    for name in (
        "b/file.c",
        "z.h",
        "a/s.h",
        "a/sub/other.h",
        "b.c",
        ".skip/x.c",
        "node_modules/n.h",
        "__pycache__/stale.h",
        "exclude.c",
        "log.c.txt",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("int value;", encoding="utf-8")
    config = Config(file_filters={"exclude": ["^exclude"]})
    parser = CParser()
    project = parser.parse_project(str(tmp_path), config=config)
    expected = ["a/s.h", "a/sub/other.h", "b/file.c", "b.c", "z.h"]
    assert [f.relative_path for f in project.files.values()] == expected
    assert list(parser.parse_project(str(tmp_path), False, config).files) == [
        "b.c",
        "z.h",
    ]


def test_overlapping_roots_read_the_same_path_once(tmp_path, monkeypatch):
    nested = tmp_path / "nested"
    nested.mkdir()
    path = nested / "types.h"
    path.write_text("typedef int T;", encoding="utf-8")
    calls = []
    original = CParser.parse_file

    def observed(self, file_path, *args, **kwargs):
        calls.append(Path(file_path))
        return original(self, file_path, *args, **kwargs)

    monkeypatch.setattr(CParser, "parse_file", observed)
    model = Parser().parse_model([str(tmp_path), str(nested)])
    assert calls == [path]
    assert model.files["types.h"].relative_path == "nested/types.h"


def test_discovery_does_not_follow_directory_cycles(tmp_path):
    (tmp_path / "api.h").write_text("int fn(void);", encoding="utf-8")
    try:
        (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
        (tmp_path / "missing.c").symlink_to(tmp_path / "missing")
        (tmp_path / "cycle.c").symlink_to(tmp_path / "cycle.c")
        (tmp_path / "alias.h").symlink_to(tmp_path / "api.h")
    except OSError:
        pytest.skip("symlinks are unavailable")
    assert list(CParser().parse_project(str(tmp_path)).files) == ["alias.h", "api.h"]


def test_parallel_parsing_keeps_order_build_profiles_and_header_roots(tmp_path):
    from c2puml import Project

    for i in range(140):
        folder = tmp_path / str(i % 3)
        folder.mkdir(exist_ok=True)
        (folder / f"part{i}.h").write_text(
            f"#if FEATURE\nint fn{i}(void);\n#endif\n", encoding="utf-8"
        )
    args = dict(sources=tmp_path, defines={"FEATURE": True}, roots="part2.h")
    one = Project.load(**args, jobs=1).run()
    many = Project.load(**args, jobs=2).run()
    assert one.model.to_bytes() == many.model.to_bytes()
    assert one.diagrams == many.diagrams
    assert "fn2()" in many.single()


def test_parallel_worker_errors_retain_source_location(tmp_path):
    (tmp_path / "ok.h").write_text("int ok;", encoding="utf-8")
    (tmp_path / "bad.h").write_text("\n#error broken\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.h: line 2: #error broken"):
        CParser().parse_project(str(tmp_path), config=Config(jobs=2, defines={}))


@pytest.mark.parametrize("value", [True, "4", 0, -1, 1.5])
def test_invalid_worker_count(value):
    with pytest.raises(ValueError, match="jobs must be a positive integer"):
        Config(jobs=value)


def test_cli_worker_override(tmp_path, capsys):
    from c2puml.main import main

    (tmp_path / "api.h").write_text("void start(void);", encoding="utf-8")
    config = tmp_path / "test.yml"
    config.write_text("source_folders: [.]\njobs: 2\n", encoding="utf-8")
    assert main(["-c", str(config), "--root", "api.h", "-j", "1", "--stdout"]) == 0
    assert "start()" in capsys.readouterr().out
    assert main(["-c", str(config), "--jobs", "0"]) == 1
    assert "jobs must be a positive integer" in capsys.readouterr().out


def test_continued_identifiers_and_commented_type_macros():
    source = (
        "ty\\\npedef int Da\\\nta;\n"
        "FUNC /* type */ (Data, FAST) /* docs */ st\\\nart(\n"
        "    VAR(Data, VALUE) // parameter\n    count);\n"
        "int re\\\nsult;\n"
    )
    model = CParser().parse_source(source)
    assert list(model.aliases) == ["Data"]
    (fn,) = model.functions
    assert (fn.name, fn.return_type) == ("start", "FUNC(Data, FAST)")
    assert [(p.name, p.type) for p in fn.parameters] == [("count", "VAR(Data, VALUE)")]
    assert [g.name for g in model.globals] == ["result"]


def test_braces_and_compiler_macros_inside_literals_are_opaque():
    message = '"FUNC(long, DATA) name { )} \\" /* */ "'
    source = "const char *text = " + message + ";\n"
    source += (
        'extern "C" { static inline int f(int n) /* } */ { '
        + "n++;" * 2000
        + "return n; } }"
    )
    root, _ = c_grammar.translation_unit(source.encode())
    assert root.end_byte < 300
    model = CParser().parse_source(source)
    assert model.globals[0].value == message
    assert model.functions[0].name == "f"


def test_long_generated_string_keeps_all_content_and_the_next_declaration():
    literal = '"' + "a" * 250000 + r' \" ) { /* #if 0 */ end"'
    source = f"#ifndef TABLE_H\n#define TABLE_H\nconst char label[] = {literal};\n#endif\nint after;"
    model = CParser().parse_source(source, defines={})
    assert [g.name for g in model.globals] == ["label", "after"]
    assert model.globals[0].value == literal


def test_cpu_limited_workers_still_read_every_batch(tmp_path, monkeypatch):
    import os

    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    for i in range(130):
        (tmp_path / f"{i}.h").write_text("int data;", encoding="utf-8")
    model = CParser().parse_project(str(tmp_path), config=Config(jobs=4))
    assert len(model.files) == 130
