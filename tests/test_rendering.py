"""Public CLI and renderer contracts for customizable PlantUML output."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from c2puml import Config, FileModel, Function, Generator, ProjectModel
from c2puml.main import main

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent / "examples" / "controller" / "c2puml.yaml"


@pytest.mark.parametrize(
    "config,profile,name",
    [
        ("c2puml.yaml", "api", "pump-api"),
        ("c2puml.yaml", "architecture", "system"),
        ("telemetry.yaml", None, "packet"),
        ("telemetry.yaml", "timestamped", "packet-time"),
    ],
)
def test_examples_match_exact_plantuml(tmp_path, config, profile, name):
    """Check all whitespace, aliases, edge ordering and escaping, from outside the repo."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "c2puml",
            "-c",
            str(SAMPLE.with_name(config)),
            *(["--profile", profile] if profile else []),
            "--stdout",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=True,
    )
    assert result.stdout == (HERE / "golden" / f"{name}.puml").read_text(
        encoding="utf-8"
    )
    assert not list(tmp_path.iterdir())


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/main.c").write_text(
        '#include "api.h"\n#define VERSION 27\n'
        "int g = 1;\nstatic void debug(void) {}\nint api_run(int id) {return id;}\n"
    )
    (tmp_path / "src/api.h").write_text(
        "typedef struct { int value; } Result;\nint api_run(int id);\n"
    )
    return tmp_path


def test_init_discovery_print_check_and_write(project, capsys):
    assert main(["init", "-s", "src"]) == 0
    config = project / "c2puml.yaml"
    before = config.read_bytes()
    assert main(["init"]) == 1
    assert config.read_bytes() == before
    assert main(["check", "--profile", "api"]) == 0
    assert not (project / "output").exists()
    capsys.readouterr()
    assert main(["--print-config", "--profile", "api"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["render"]["sections"] == ["functions"]
    assert settings["render"]["roots"] == ["*.c"]
    assert settings["source_folders"] == [str(project / "src")]
    assert main(["--profile", "api"]) == 0
    content = (project / "output/api/main.puml").read_text()
    assert "-- Public API --" in content and "+ int api_run(int id)" in content
    assert "debug" not in content and "VERSION" not in content


def test_configless_run_and_no_unrelated_json_merging(project, capsys):
    (project / "package.json").write_text("not a config")
    assert main(["-s", "src", "--stdout"]) == 0
    assert capsys.readouterr().out.startswith("@startuml main")
    assert not (project / "output").exists()
    assert main(["-s", "src", "-o", "docs"]) == 0
    assert (project / "docs/main.puml").is_file()


def test_directory_uses_same_merged_settings_for_every_stage(project):
    configs = project / "configs"
    configs.mkdir()
    (configs / "01.yaml").write_text(
        "source_folders: [src]\n"
        "model_output_path: raw.json\nmodel_transformed_output_path: cooked.json\n"
        "render: {sections: [functions]}\n"
    )
    (configs / "02.json").write_text(
        json.dumps(
            {
                "transformations_01": {"remove": {"functions": ["^debug"]}},
                "render": {
                    "header": "title {{ root.name }}",
                    "labels": {"functions": "Operations"},
                },
            }
        )
    )
    (configs / "03.yml").write_text(
        "transformations_02: {rename: {functions: {'^api_': ''}}}\n"
    )
    for step in ([], ["parse"], ["transform"], ["generate"]):
        assert main(["configs", *step]) == 0
        if not step or step == ["generate"]:
            text = (project / "output/main.puml").read_text()
            assert "title main.c" in text and "-- Operations --" in text
            assert "+ int run(int id)" in text and "debug" not in text
            assert "VERSION" not in text and "api_run" not in text
    assert "debug" in (project / "output/raw.json").read_text()
    assert "debug" not in (project / "output/cooked.json").read_text()


@pytest.mark.parametrize(
    "settings,error",
    [
        ({"inline": "{{ missing }}"}, "missing"),
        ({"inline": "{{ root.no_such_field }}"}, "no_such_field"),
        ({"inline": "{% if %}"}, "line 1"),
        ({"inline": "{{ root.__class__ }}"}, "unsafe"),
        ({"inline": "{% include 'bad' %}"}, "loader"),
        ({"template": "missing.j2"}, "missing.j2"),
        ({"sections": ["globals", "functions", "globals"]}, "render.sections"),
        ({"section": ["functions"]}, "render.section"),
        ({"format": {"functons": "x"}}, "render.format.functons"),
        ({"format": {"function": "{{ item.naame }}"}}, "naame"),
        ({"kinds": "source"}, "render.kinds"),
        ({"filename": "../bad.puml"}, "filename"),
        ({"filename": "model.json"}, "filename"),
        ({"inline": "  "}, "empty"),
    ],
)
def test_render_errors_do_not_replace_outputs(project, capsys, settings, error):
    output = project / "output"
    output.mkdir()
    for name in ("model.json", "main.puml", "other.puml", "index.html", "image.png"):
        (output / name).write_bytes(b"untouched")
    (project / "config.json").write_text(
        json.dumps({"source_folders": ["src"], "render": settings})
    )
    assert main([]) == 1
    assert error in capsys.readouterr().out
    assert len(list(output.iterdir())) == 5
    assert all(p.read_bytes() == b"untouched" for p in output.iterdir())
    assert not (project / "bad.puml").exists()


def test_custom_layout_uses_filtered_dependency_graph(project, capsys):
    (project / "c2puml.yaml").write_text(
        "source_folders: [src]\ninclude_depth: 0\nrender:\n"
        "  inline: |\n"
        "    @startuml\n"
        "    {% for f in files %}\n"
        "    component {{ f.name | puml_id }}\n"
        "    {% endfor %}\n"
        "    @enduml\n"
    )
    assert main(["--stdout"]) == 0
    assert capsys.readouterr().out == "@startuml\ncomponent main_c\n@enduml\n"


def test_placeholder_content_hidden_and_template_relative_includes(project, capsys):
    (project / "c2puml.yaml").write_text(
        "source_folders: [src]\nalways_show_includes: true\n"
        "file_specific: {main.c: {include_filter: [other]}}\n"
        "render: {template: diagram.j2}\n"
    )
    (project / "diagram.j2").write_text("{% include 'body.j2' %}")
    (project / "body.j2").write_text(
        "{% for f in files %}{{ f.name }}={{ f.functions|length }} {% endfor %}"
        "{{ edges[0].depth }} {{ nodes[1].placeholder }}"
    )
    assert main(["--stdout"]) == 0
    assert capsys.readouterr().out == "api.h=0 main.c=2 1 True"


def test_filename_and_alias_collisions(project, capsys):
    (project / "src/main.h").write_text("void other(void);")
    (project / "config.json").write_text(
        json.dumps({"source_folders": ["src"], "render": {"roots": ["main.*"]}})
    )
    assert main([]) == 1
    assert "Multiple diagrams" in capsys.readouterr().out
    assert not (project / "output/main.puml").exists()
    files = {f.name: f for f in [FileModel("a-b.c"), FileModel("a_b.c")]}
    model = ProjectModel("a b", ".", files)
    diagrams = Generator(Config(render={"scope": "project"})).render_project(model)
    assert "as A_B " in diagrams["a_b.puml"] and "as A_B_2 " in diagrams["a_b.puml"]


def test_never_clear_unrelated_files_and_allow_template_override(project, capsys):
    assert main(["-s", "src"]) == 0
    output = project / "output"
    for name in ("other.puml", "image.png", "readme.html"):
        (output / name).write_bytes(b"mine")
    (project / "custom.j2").write_text("{{ default }}\n' Footer")
    assert main(["generate", "-s", "src", "--template", "custom.j2"]) == 0
    assert (output / "main.puml").read_text().endswith("@enduml\n' Footer")
    for name in ("other.puml", "image.png", "readme.html"):
        assert (output / name).read_bytes() == b"mine"


def test_parse_only_then_generate_ignores_stale_transformation(project):
    (project / "config.json").write_text(
        json.dumps(
            {
                "source_folders": ["src"],
                "transformations": {"remove": {"functions": ["debug"]}},
            }
        )
    )
    assert main([]) == 0
    output = project / "output"
    assert "debug" not in (output / "main.puml").read_text()
    os.utime(output / "model_transformed.json", (1000, 1000))
    assert main(["parse"]) == main(["generate"]) == 0
    assert "debug" in (output / "main.puml").read_text()


def test_repeated_renders_have_independent_options_and_stable_order():
    file = FileModel(
        "speed.c", macros=["#define SPEED 45"], functions=[Function("stop", "void")]
    )
    project = ProjectModel("test", ".", {"speed.c": file})
    styled = Generator(
        Config(
            hide_macro_values=True,
            render={
                "sections": ["functions", "macros"],
                "footer": "footer {{ stem }}",
                "format": {"macro": "{{ macro }}", "section": "== {{ label }} =="},
            },
        )
    )
    text = styled.generate_diagram(file, project)
    assert text.index("== Functions ==") < text.index("== Macros ==")
    assert "footer speed" in text and "SPEED 45" not in text
    assert "SPEED 45" in Generator().generate_diagram(file, project)
    assert styled.generate_diagram(file, project) == text


def test_starter_template_is_editable_and_never_overwritten(project, capsys):
    assert main(["init", "-s", "src", "--template", "team.j2"]) == 0
    assert main(["check"]) == 0
    template = project / "team.j2"
    assert "{% for node in nodes %}" in template.read_text()
    template.write_text("{{ root.name }} {{ nodes | length }}")
    assert main(["init", "-c", "second.yaml", "--template", "team.j2"]) == 1
    assert not (project / "second.yaml").exists()
    capsys.readouterr()
    assert main(["--stdout"]) == 0
    assert capsys.readouterr().out == "main.c 3"


def test_reorder_and_omit_node_kinds_without_dangling_relations(project, capsys):
    (project / "config.json").write_text(
        json.dumps(
            {
                "source_folders": ["src"],
                "render": {"kinds": ["header", "source"]},
            }
        )
    )
    assert main(["--stdout"]) == 0
    text = capsys.readouterr().out
    assert text.index("<<header>>") < text.index("<<source>>")
    assert "MAIN --> HEADER_API" in text
    assert "TYPEDEF_RESULT" not in text


@pytest.mark.parametrize("ext", ["yaml", "json"])
def test_nested_init_keeps_cli_paths_relative_to_invocation(project, capsys, ext):
    config = ["-c", f"settings/diagrams/project.{ext}"]
    paths = ["-s", "src", "-o", "docs/out", "--template", "styles/team.j2"]
    assert main(["init", *config, *paths]) == 0
    template = project / "styles/team.j2"
    assert template.is_file()
    template.write_text("{{ root.name }}")
    capsys.readouterr()
    assert main([*config, "--print-config", "--profile", "api"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["source_folders"] == [str(project / "src")]
    assert settings["output_dir"] == str(project / "docs/out/api")
    assert settings["render"]["template"] == str(template)
    assert main(config) == 0
    assert (project / "docs/out/main.puml").read_text() == "main.c"


def test_only_rendering_needs_template_file(project, capsys):
    (project / "config.json").write_text(
        json.dumps(
            {
                "source_folders": ["src"],
                "render": {"template": "missing.j2"},
            }
        )
    )
    assert main(["--print-config"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["render"]["template"] == str(project / "missing.j2")
    output = project / "output"
    assert not output.exists()
    assert main(["parse"]) == 0
    assert (output / "model.json").is_file()
    assert main(["transform"]) == 0
    assert (output / "model_transformed.json").is_file()
    assert main(["generate"]) == 1
    assert "missing.j2" in capsys.readouterr().out
    assert not (output / "main.puml").exists()


@pytest.mark.parametrize(
    "settings,error",
    [
        ({"render": {"roots": ["absent*.c"]}}, "render.roots"),
        ({"source_folders": ["src", "missing"]}, "missing"),
    ],
)
def test_check_fails_on_unusable_sources_without_writes(
    project, capsys, settings, error
):
    (project / "config.json").write_text(
        json.dumps({"source_folders": ["src"], **settings})
    )
    assert main(["check"]) == 1
    assert error in capsys.readouterr().out
    assert not (project / "output").exists()


@pytest.mark.parametrize("source", ["config", "parent", "template", "include"])
def test_check_and_run_protect_all_input_files(project, capsys, source):
    output = project / "output"
    output.mkdir()
    config = project / "config.json"
    settings = {"source_folders": ["src"]}
    if source in ("config", "parent"):
        target = output / "model.json"
        if source == "config":
            config = target
        else:
            settings["extends"] = "output/model.json"
            target.write_text('{"project_name": "Parent"}')
    else:
        target = output / "main.puml"
        target.write_text("title {{ root.name }}")
        template = target
        if source == "include":
            template = output / "wrapper.j2"
            template.write_text("{% include 'main.puml' %}")
        settings["render"] = {"template": str(template)}
    config.write_text(json.dumps(settings))
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    for command in (["check"], []):
        assert main(["-c", str(config), *command]) == 1
        message = capsys.readouterr().out
        assert "overwrite" in message and str(target) in message
        assert {p.name: p.read_bytes() for p in output.iterdir()} == before


def test_directory_collision_prevents_partial_replacement(project, capsys):
    output = project / "output"
    # This diagram sorts after main.puml and both JSON models.
    (project / "src/z.c").write_text("int last;")
    (output / "z.puml").mkdir(parents=True)
    (output / "main.puml").write_bytes(b"old")
    assert main(["-s", "src"]) == 1
    message = capsys.readouterr().out
    assert "directory" in message and "z.puml" in message
    assert (output / "main.puml").read_bytes() == b"old"
    assert {p.name for p in output.iterdir()} == {"main.puml", "z.puml"}


def test_skip_blank_parameters_and_format_callback_type_once(project, capsys):
    (project / "src/main.c").write_text(
        "void run(int id, void *ctx, void (*notify)(int)) {}\nvoid stop(void *ctx) {}\n"
    )
    formats = {
        "parameter": "{{ item.name ~ ': ' ~ type_name if item.name != 'ctx' else '  ' }}",
        "function": "{{ default }} | [{{ parameters }}]",
    }
    (project / "config.json").write_text(
        json.dumps({"source_folders": ["src"], "render": {"format": formats}})
    )
    assert main(["--stdout"]) == 0
    text = capsys.readouterr().out
    params = "id: int, notify: void ( * ) ( int )"
    assert f"- void run({params}) | [{params}]" in text
    assert "- void stop() | []" in text


def test_template_sees_sorted_includes_without_mutating_model():
    file = FileModel("main.c", includes={"z.h", "a.h", "m.h"})
    project = ProjectModel("example", ".", {file.name: file})
    template = (
        "{{ root.includes|tojson }} {{ roots[0].includes|tojson }} "
        "{{ files[0].includes|tojson }} {{ nodes[0].data.includes|tojson }}"
    )
    renderer = Generator(Config(render={"inline": template}))
    text = renderer.generate_diagram(file, project)
    assert text == " ".join(['["a.h", "m.h", "z.h"]'] * 4)
    assert file.includes == {"z.h", "a.h", "m.h"}


def test_dotted_filenames_let_plantuml_infer_distinct_output_names(project):
    (project / "src/main.test.c").write_text("void other(void) {}")
    assert main(["-s", "src"]) == 0
    output = project / "output"
    assert (output / "main.puml").read_text().splitlines()[0] == "@startuml main"
    assert (output / "main.test.puml").read_text().splitlines()[0] == "@startuml"


def test_source_global_definitions_preserve_the_model_and_initializer():
    from c2puml import Project

    sources = {
        "api.h": "extern int ready; extern int remote;",
        "main.c": """#include "api.h"
extern int ready;
int ready;
int ready = 1;
int ready;
extern int remote;
static int ticks;
static int ticks;
int read_remote(void) { return remote; }
""",
    }
    project = Project.load()
    result = project.render_sources(sources)
    assert len(result.model.files["main.c"].globals) == 7
    text = result.single()
    assert text.count("+ int ready") == text.count("- static int ticks") == 1
    assert text.count("extern int remote") == text.count("extern int ready") == 1
    project.config.render["format"] = {"global": "{{ item.name }}={{ item.value }}"}
    assert "ready=1" in project.render_sources(sources).single()


def test_source_globals_distinguish_storage_from_bounds_and_variants():
    from c2puml import Project

    sources = {
        "api.h": "extern void (*process)(int data[static 4]);",
        "main.c": """#include "api.h"
void (*process)(int data[static 4]);
int count;
extern int count = 2;
int flags[sizeof("extern")];
#if FAST
unsigned mode;
#endif
#if !FAST
int mode;
#endif
""",
    }
    text = Project.load().render_sources(sources).single()
    assert "+ void (*process)" in text
    assert text.count("count") == 1 and "extern int count" in text
    assert "flags" in text
    assert "unsigned mode" in text and "int mode" in text


def test_header_displays_each_full_signature_once():
    from c2puml import Project

    files = {
        "driver.h": """static inline unsigned status(unsigned reg);
            static inline unsigned status(unsigned reg) { return reg & 1u; }
            extern int poll(void);
            int poll(void);""",
        "bus.c": '#include "driver.h"\nint poll(void) { return status(1); }',
    }
    project = Project.load()
    result = project.render_sources(files)
    assert len(result.model.files["driver.h"].functions) == 4
    assert result.single().count("+ static inline unsigned status(") == 1
    assert result.single().count("+ int poll()") == 2  # Header and source
    project.config.render = {"format": {"function": "custom"}}
    assert project.render_sources(files).single().count("custom") == 5


def test_static_header_declarations_do_not_publish_unrelated_definitions():
    from c2puml import Project

    files = {
        "private.h": "static unsigned reset(void); static unsigned count;",
        "bridge.h": '#include "private.h"\nextern unsigned reset(void); extern unsigned count;',
        "sensor.c": '#include "bridge.h"\nunsigned reset(void){return ++count;}',
        "app.c": "unsigned count; unsigned reset(unsigned value){return value;}",
    }
    project = Project.load(roots=["app.c"])
    text = project.render_sources(files).single()
    assert "- unsigned count" in text and "- unsigned reset(" in text
    files["api.h"] = "extern unsigned count; extern unsigned reset(unsigned input);"
    text = project.render_sources(files).single()
    assert "+ unsigned count" in text and "+ unsigned reset(" in text
    sensor = Project.load(roots=["sensor.c"])
    sensor.config.include_depth = 0
    assert "- unsigned reset()" in sensor.render_sources(files).single()


def test_visible_static_prototype_wins_even_with_identical_external_signature():
    from c2puml import Project

    files = {
        "api.h": "int run(int input);",
        "main.c": "static int run(int); int run(int x){return x;}",
    }
    project = Project.load()
    assert "- int run(" in project.render_sources(files).single()
    files["main.c"] = "int run(int x){return x;}"
    assert "+ int run(" in project.render_sources(files).single()


def test_header_exports_depend_on_all_consumers_of_the_declaration():
    from c2puml import Project

    files = {
        "child.h": "extern unsigned reset(void); extern unsigned count;",
        "parent.h": 'static unsigned reset(void); static unsigned count;\n#include "child.h"',
        "sensor.c": '#include "parent.h"\nunsigned reset(void){return ++count;}',
        "app.c": "unsigned count; unsigned reset(void){return count;}",
        "other.c": "int unrelated(void){return 1;}",
    }
    project = Project.load(roots=["app.c"])
    text = project.render_sources(files).single()
    assert "- unsigned reset()" in text and "- unsigned count" in text

    files["private.h"] = "static unsigned reset(void); static unsigned count;"
    files["parent.h"] = '#include "private.h"\n#include "child.h"'
    assert project.render_sources(files).single() == text

    files["client.c"] = '#include "child.h"\nunsigned next(void){return reset()+count;}'
    text = project.render_sources(files).single()
    assert "+ unsigned reset()" in text and "+ unsigned count" in text
    assert (
        "- unsigned reset()"
        in Project.load(roots=["sensor.c"]).render_sources(files).single()
    )

    del files["client.c"]
    files["api.h"] = '#include "child.h"'
    assert project.render_sources(files).single() == text
