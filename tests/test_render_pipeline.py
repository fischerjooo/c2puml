"""Renderer contracts shared by direct API calls and saved project models."""

from c2puml import Config, Field, FileModel, Function, Generator, ProjectModel


def _model() -> ProjectModel:
    file = FileModel(
        "motor.c",
        functions=[
            Function("run", "int", [Field("a", "int"), Field("b", "float")]),
            Function("stop", "void"),
        ],
    )
    return ProjectModel("Motor", ".", {file.name: file})


def test_literal_overrides_skip_template_compilation_and_keep_empty_hooks() -> None:
    config = Config(
        render={
            "header": "title Motor\r\nhide circle\r",
            "footer": "footer Release {A}",
            "format": {"parameter": "", "section": "== API =="},
        }
    )
    renderer = Generator(config)
    assert not renderer.templates.compiled
    text = renderer.render_project(_model())["motor.puml"]
    assert "title Motor\nhide circle\n\n" in text
    assert "== API ==\n    - int run()" in text
    assert "footer Release {A}" in text


def test_literal_and_dynamic_hooks_share_the_same_context() -> None:
    settings = Config(
        render={
            "header": "{# ignore me #}title {{ stem }}",
            "format": {
                "parameter": "...",
                "function": "{% if parameters %}{{ default }}{% endif %}",
            },
        }
    )
    renderer = Generator(settings)
    model = _model()
    text = renderer.render_project(model)["motor.puml"]
    assert "title motor" in text and "run(..., ...)" in text and "stop" not in text
    assert text == renderer.generate_diagram(model.files["motor.c"], model)


def test_raw_model_ignores_self_include_like_the_resolved_graph() -> None:
    model = _model()
    model.files["motor.c"].includes = {"motor.h", "src/motor.c"}
    model.files["motor.h"] = FileModel("motor.h")
    text = Generator().render_project(model)["motor.puml"]
    assert "MOTOR --> MOTOR " not in text
    assert "MOTOR --> HEADER_MOTOR " in text


def test_shortened_callback_return_preserves_name_and_full_hook_parameters() -> None:
    file = FileModel(
        "motor.c",
        functions=[
            Function(
                "lookup",
                "extern void ( * ) ( int )",
                [Field("a", "int"), Field("name", "const char *")],
            )
        ],
    )
    renderer = Generator(
        Config(
            max_function_signature_chars=42,
            render={"format": {"function": "{{ default }} | {{ parameters }}"}},
        )
    )
    text = renderer.generate_diagram(
        file, ProjectModel("Motor", ".", {file.name: file})
    )
    assert "- void (*lookup(int a, ...)) ( int ) | int a, const char * name" in text


def test_pointer_escapes_preserve_types_and_custom_markup() -> None:
    model = _model()
    function = model.files["motor.c"].functions[0]
    function.parameters = [Field("a", "int **"), Field("b", "char ***")]
    raw = model.to_bytes()
    output = Generator().render_project(model)["motor.puml"]
    assert "run(int ~** a, char ~*** b)" in output
    assert model.to_bytes() == raw
    custom = Config(render={"format": {"parameter": "**{{ item.name }}**"}})
    assert "run(**a**, **b**)" in Generator(custom).render_project(model)["motor.puml"]
    function.parameters.pop()
    assert "run(int ** a)" in Generator().render_project(model)["motor.puml"]
