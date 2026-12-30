"""Public Python entry points, stdin and filesystem execution must agree."""

import io
import json
from pathlib import Path

import pytest

from c2puml import Config, ConfigError, Project, ProjectModel, convert
from c2puml.main import main

HEADER = """#ifdef ENABLE
typedef struct { int value; } Reading;
Reading Sensor_Read(void);
#else
void idle(void);
#endif
"""
SOURCES = {
    "inc/sensor.h": HEADER,
    "app.c": '#include "sensor.h"\nvoid run(void) { Sensor_Read(); }',
}


def test_convert_header_uses_config_without_mutating_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = Config(
        defines={"ENABLE": True},
        transformations={"rename": {"functions": {"^Sensor_": ""}}},
    )
    text = convert(HEADER, filename="inc/sensor.h", config=config)
    assert "Reading Read()" in text and "idle" not in text
    assert "roots" not in config.render
    assert "idle()" in convert(HEADER, filename="foo.h", config={"defines": {}})
    assert "main" in convert("int x;")
    assert not list(tmp_path.iterdir())
    with pytest.raises(ConfigError, match="include_depth"):
        convert("int x;", config={"include_dept": 1})


def test_memory_matches_directory_for_model_and_diagram(tmp_path):
    for name, source in SOURCES.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source)
    project = Project.load(sources=tmp_path, defines={"ENABLE": 1})
    result = project.render_sources(SOURCES)
    disk = project.run()
    assert result.diagrams == disk.diagrams
    assert result.single() == disk.single()
    assert result.model.files["app.c"].include_relations
    assert result.model.files["sensor.h"].relative_path == "inc/sensor.h"
    assert (
        result.model.files["sensor.h"].functions
        == disk.model.files["sensor.h"].functions
    )
    assert not (tmp_path / "output").exists()


def test_memory_filters_duplicates_and_single_result():
    with pytest.raises(RuntimeError, match="Duplicate filename"):
        Project.load().render_sources({"x/a.c": "", "y/a.c": ""})
    config = Config(file_filters={"exclude": ["^x/"]})
    result = Project(config).render_sources({"x/a.c": "", "y/a.c": "int y;", "b.c": ""})
    assert "int y" in result.diagrams["a.puml"]
    with pytest.raises(ValueError, match="one diagram"):
        result.single()
    with pytest.raises(ValueError, match="render.roots"):
        Project(config).render_sources({"a.h": ""})


@pytest.mark.parametrize(
    "encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16", "utf-32"]
)
def test_stdin_decodes_source_bytes(encoding, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    source = "// café\n" + HEADER
    stream = io.TextIOWrapper(io.BytesIO(source.encode(encoding)), encoding="ascii")
    monkeypatch.setattr("sys.stdin", stream)
    assert main(["--stdin", "sensor.h"]) == 0
    assert capsys.readouterr().out == convert(source, filename="sensor.h")


def test_stdin_profile_and_error_stream(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("c2puml.yaml").write_text("profiles: {api: {render: {header: 'title API'}}}")
    monkeypatch.setattr("sys.stdin", io.StringIO(HEADER))
    assert main(["--stdin", "sensor.h", "--profile", "api", "-DENABLE"]) == 0
    captured = capsys.readouterr()
    assert "title API" in captured.out and "Sensor_Read()" in captured.out
    assert not captured.err
    monkeypatch.setattr("sys.stdin", io.StringIO(HEADER))
    assert main(["--stdin", "sensor.h", "--profile", "missing"]) == 1
    captured = capsys.readouterr()
    assert "Unknown profile" in captured.err and not captured.out
    assert list(tmp_path.iterdir()) == [tmp_path / "c2puml.yaml"]


@pytest.mark.parametrize(
    "flags", [["-o", "out"], ["parse"], ["-s", "."], ["--diagrams-only"]]
)
def test_stdin_rejects_conflicting_options(flags):
    with pytest.raises(SystemExit) as exc:
        main(["--stdin", "source.c", *flags])
    assert exc.value.code == 2


def test_empty_defines_enables_conditional_selection(tmp_path):
    (tmp_path / "test.c").write_text(HEADER)
    assert Project.load(sources=tmp_path).config.defines is None
    selected = Project.load(sources=tmp_path, defines={}).run()
    assert [f.name for f in selected.model.files["test.c"].functions] == ["idle"]


def test_compact_model_preserves_structure_and_determinism(tmp_path):
    model = Project.load(defines={"ENABLE": 1}).render_sources(SOURCES).model
    file = model.files["sensor.h"]
    file.runtime_only = "ignored"
    file.includes.update(["c.h", "a.h", "b.h"])
    file.structs["Reading"].uses = ["Z", "A"]
    compact = model.to_bytes()
    formatted = model.to_bytes(indent=2)
    assert len(compact) < len(formatted)
    assert json.loads(compact) == json.loads(formatted)
    assert b"runtime_only" not in compact
    copy = file.to_dict()
    assert copy["includes"] == ["a.h", "b.h", "c.h"]
    assert copy["structs"]["Reading"]["uses"] == ["A", "Z"]
    copy["structs"]["Reading"]["fields"].clear()
    assert file.structs["Reading"].fields and file.structs["Reading"].uses == ["Z", "A"]
    path = tmp_path / "model.json"
    model.save(path, indent=2)
    assert ProjectModel.load(path).to_bytes() == compact


def test_public_api_reports_invalid_inputs():
    with pytest.raises(ConfigError, match="visiblity"):
        convert("int x;", config={"render": {"visiblity": "public"}})
    with pytest.raises(TypeError, match="convert"):
        Project.load().render_sources("int x;")
    with pytest.raises(TypeError, match="filenames"):
        Project.load().render_sources({Path("app.c"): "int x;"})


def test_explicit_macro_include_matches_literal_diagram():
    sources = {
        "app.c": '#define DRIVER "driver.h"\n#if FEATURE\n#include DRIVER\n#endif\nvoid run(void) {}',
        "driver.h": "void Driver_Start(void);",
    }
    project = Project.load(defines={"FEATURE": 1})
    result = project.render_sources(sources)
    assert result.model.files["app.c"].includes == {"driver.h"}
    assert "APP --> HEADER_DRIVER" in result.single()
    sources["app.c"] = sources["app.c"].replace(
        "#include DRIVER", '#include "driver.h"'
    )
    assert project.render_sources(sources).single() == result.single()


@pytest.mark.parametrize("encoding", ["ascii", "cp1252", "utf-8"])
def test_redirected_diagrams_match_files_byte_for_byte(tmp_path, monkeypatch, encoding):
    monkeypatch.chdir(tmp_path)
    source = '#define LABEL "café"\nint read(void) { return 1; }\n'
    Path("api.c").write_bytes(source.encode())
    project = Project.load(sources=".", output="out")
    result = project.run(write=True)
    expected = Path("out/api.puml").read_bytes()
    assert b"caf\xc3\xa9" in expected
    assert (
        expected
        == result.single().encode()
        == convert(source, filename="api.c").encode()
    )
    for args in (
        ["--stdin", "api.c"],
        ["-s", ".", "--stdout"],
        ["generate", "-o", "out", "--stdout"],
    ):
        stdout = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline="\r\n")
        monkeypatch.setattr("sys.stdout", stdout)
        monkeypatch.setattr("sys.stdin", io.StringIO(source))
        assert main(args) == 0
        stdout.flush()
        assert stdout.buffer.getvalue() == expected


def test_text_only_stdout_still_receives_diagrams(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stdin", io.StringIO(HEADER))
    assert main(["--stdin", "sensor.h"]) == 0
    assert stdout.getvalue() == convert(HEADER, filename="sensor.h")


def test_nul_in_decoded_source_reports_physical_line():
    source = "// café\r\nint read\0ing(void);"
    with pytest.raises(ValueError, match="sensor.h: line 2: NUL.*UTF-8"):
        Project.load(roots="sensor.h").render_sources({"sensor.h": source})
    assert "read()" in convert(r"char read(void) { return '\0'; }")


def test_stdin_rejects_unmarked_utf16_without_partial_output(monkeypatch, capsys):
    data = HEADER.encode("utf-16-le")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data)))
    assert main(["--stdin", "sensor.h"]) == 1
    captured = capsys.readouterr()
    assert "sensor.h: line 1: NUL" in captured.err
    assert not captured.out
