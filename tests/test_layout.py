"""Public rendering behavior shared by CLI and standalone generator."""

from pathlib import Path

import pytest

from c2puml import Config, FileModel, Function, Generator, Parser, ProjectModel
from c2puml.main import main


def project(*files):
    return ProjectModel("Motor control", ".", {file.name: file for file in files})


def layout(**render):
    return Generator(Config(render=render))


def test_node_hook_wraps_default_and_can_hide_nodes_and_their_edges():
    model = project(
        FileModel("main.c", includes={"internal.h", "public.h"}),
        FileModel("internal.h"),
        FileModel(
            "public.h", functions=[Function("start", "void", is_declaration=True)]
        ),
    )
    renderer = layout(
        format={
            "function": "{{ item.name }}()",
            "node": (
                "{% if node.filename != 'internal.h' %}{{ default }}"
                "{% if sections.functions is defined %}\n"
                "note right of {{ node.id }} : {{ sections.functions | join }}{% endif %}"
                "{% endif %}"
            ),
        },
        inline="{{ default }}\n' {{ nodes | length }} nodes, {{ edges | length }} edges",
    )
    text = renderer.render_project(model)["main.puml"]
    assert "internal" not in text.lower()
    assert "note right of HEADER_PUBLIC : start()" in text
    assert "MAIN --> HEADER_PUBLIC" in text
    assert text.endswith("' 2 nodes, 1 edges")


@pytest.mark.parametrize(
    "order, grouped, expected",
    [
        ("source", False, "-z,+b,-a,+y"),
        ("name", False, "-a,+b,+y,-z"),
        ("source", True, "+b,+y,\n,-z,-a"),
        ("name", True, "+b,+y,\n,-a,-z"),
    ],
)
def test_order_is_independent_of_visibility_and_does_not_mutate_model(
    order, grouped, expected
):
    source = FileModel("motor.c", functions=[Function(n, "void") for n in "zbay"])
    header = FileModel(
        "motor.h", functions=[Function(n, "void", is_declaration=True) for n in "yb"]
    )
    renderer = layout(
        member_order=order,
        group_by_visibility=grouped,
        format={"function": "{{ visibility }}{{ item.name }}"},
        inline="{{ nodes[0].sections.functions | join(',') }}",
    )
    assert renderer.render_project(project(source, header))["motor.puml"] == expected
    assert [f.name for f in source.functions] == list("zbay")


def test_nested_outputs_keep_source_order_across_saved_stages(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = Path("src/hal/devices")
    src.mkdir(parents=True)
    (src / "motor.c").write_text(
        "#define Z 2\n#define A 3\nint z; int a;\nvoid api_run(void) {}\nvoid api_init(void) {}\n"
    )
    Path("c2puml.yaml").write_text(
        "source_folders: [src]\n"
        "transformations: {rename: {functions: {'^api_': ''}}}\n"
        "render:\n"
        "  member_order: source\n"
        "  filename: 'api/{{ source_dir }}{{ stem }}.puml'\n"
        "  header: 'title {{ relative_path }}'\n"
    )
    assert main(["check"]) == 0
    assert not Path("output").exists()
    assert main([]) == 0
    path = Path("output/api/hal/devices/motor.puml")
    text = path.read_text()
    assert text.startswith("@startuml motor\n\ntitle hal/devices/motor.c")
    for first, last in [
        ("define Z", "define A"),
        ("int z", "int a"),
        ("run()", "init()"),
    ]:
        assert text.index(first) < text.index(last)
    path.unlink()
    for step in ("parse", "transform", "generate"):
        assert main([step]) == 0
    assert path.read_text() == text


def test_project_and_top_level_paths_and_windows_separators():
    model = project(
        FileModel("motor.c", relative_path=r"hal\motor.c"),
        FileModel("run.c"),
    )
    opts = {
        "filename": "{{ source_dir }}{{ stem }}.puml",
        "inline": "{{ stem }} [{{ relative_path }}]",
    }
    assert layout(**opts).render_project(model) == {
        "hal/motor.puml": "motor [hal/motor.c]",
        "run.puml": "run [run.c]",
    }
    assert list(layout(roots=["hal/*.c"], **opts).render_project(model)) == [
        "hal/motor.puml"
    ]
    assert layout(scope="project", **opts).render_project(model) == {
        "Motor_control.puml": "Motor_control []"
    }


def test_generator_rejects_directory_symlink(tmp_path):
    model = project(FileModel("calc.c"))
    model.save(tmp_path / "model.json")
    destination = tmp_path / "diagrams"
    destination.mkdir()
    try:
        (destination / "project").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("This platform requires privileges to create symlinks")
    with pytest.raises(ValueError, match="symbolic link"):
        layout(filename="project/calc.puml").generate(
            tmp_path / "model.json", destination
        )
    assert not (tmp_path / "calc.puml").exists()

    (destination / "layout.j2").write_text("{% include 'project/model.json' %}")
    generator = Generator(Config(render={"template": "layout.j2"}), destination)
    with pytest.raises(ValueError, match="outside template directory"):
        generator.render_project(model)


@pytest.mark.parametrize(
    "settings",
    [
        {"filename": "folder/../../escape.puml"},
        {"filename": "C:/escape.puml"},
        {"group_by_visibility": "false"},
        {"member_order": "arbitrary"},
    ],
)
def test_invalid_layout_options(settings):
    with pytest.raises(ValueError, match="render\\."):
        layout(**settings).render_project(project(FileModel("test.c")))


def test_complex_callback_names_stay_in_the_declarator_once(tmp_path):
    (tmp_path / "driver.c").write_text(
        "struct Ops { int (*read)(int); };\n"
        "void (* const dispatch[4])(int);\n"
        "int (*make(int size))(char) { return 0; }\n"
        "void set(void (*const cb)(int)) {}\n"
    )
    model = Parser().parse_model([str(tmp_path)])
    text = layout().render_project(model)["driver.puml"]
    assert "- void (* const dispatch[4]) ( int )" in text
    assert "+ int (*read) ( int )" in text
    assert "- int (*make(int size)) ( char )" in text
    assert "- void set(void ( * const cb ) ( int ))" in text
    hooks = {
        key: "{{ item.name }}: {{ type_name }}"
        for key in ("field", "global", "parameter")
    }
    custom = layout(format=hooks).render_project(model)["driver.puml"]
    assert "dispatch: void ( * const[4]) ( int )" in custom
    assert "read: int ( * ) ( int )" in custom
    assert "set(cb: void ( * const ) ( int ))" in custom
