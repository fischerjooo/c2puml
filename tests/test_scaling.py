"""Large project graphs and long field values without timing assumptions."""

from c2puml import (
    Alias,
    Config,
    Field,
    FileModel,
    ModelVerifier,
    ProjectModel,
    Transformer,
)
from c2puml.core.diagram import ProjectIndex
from c2puml.core.transformer import resolve_includes


def project(*files: FileModel) -> ProjectModel:
    return ProjectModel("large", ".", {file.name: file for file in files})


def test_scoped_renames_resolve_many_independent_names_through_cycles():
    groups = []
    for i in range(128):
        name = f"Local{i}"
        source = FileModel(f"left{i}.h", aliases={name: Alias(name, "long")})
        other = FileModel(f"right{i}.h", aliases={name: Alias(name, "short")})
        bridge = FileModel(f"forward{i}.h", includes={source.name})
        source.includes.add(bridge.name)
        consumer = FileModel(
            f"use{i}.c", globals=[Field("a", name)], includes={bridge.name}
        )
        ambiguous = FileModel(
            f"ambiguous{i}.c",
            globals=[Field("b", name)],
            includes={bridge.name, other.name},
        )
        groups.append((source, other, bridge, consumer, ambiguous))
    model = project(*(file for group in groups for file in group))
    Transformer().transform_model(
        model,
        {
            "transformations": {
                "file_selection": ["^left"],
                "rename": {"typedef": {"^Local": "Public"}},
            }
        },
    )
    for i, (source, other, _, consumer, ambiguous) in enumerate(groups):
        assert set(source.aliases) == {f"Public{i}"}
        assert set(other.aliases) == {f"Local{i}"}
        assert consumer.globals[0].type == f"Public{i}"
        assert ambiguous.globals[0].type == f"Local{i}"


def test_many_placeholders_keep_template_order_and_respect_visible_roots():
    headers = [FileModel(f"internal{i}.h", includes={"private.h"}) for i in range(512)]
    api = FileModel("api.h", includes={f.name for f in headers})
    model = project(api, *headers, FileModel("private.h"))
    config = Config(
        render={"roots": ["api.h", "internal1.h"]},
        include_depth=2,
        file_specific={"api.h": {"include_filter": ["^internal0\\.h$"]}},
        always_show_includes=True,
    )
    resolve_includes(model, config)
    index = ProjectIndex(model, templated=True)
    root = index.files["api.h"]
    files, hidden, edges = index.dependencies([root, index.files["internal1.h"]])
    assert root.placeholder_headers == sorted(api.placeholder_headers)
    assert hidden == {h.name for h in headers[2:]}
    assert len(files) == len(headers) + 2
    assert edges["internal0.h", "private.h"] == 2
    assert edges["internal1.h", "private.h"] == 1
    assert len(edges) == len(headers) + 2


def test_long_initializer_verification_observes_quoted_brackets_and_trailing_errors():
    value = '{ "}" , ' + "1," * 20000 + "2}"
    file = FileModel(
        "data.c",
        globals=[
            Field("good", "int[]", value),
            Field("bad", "int[]", value + "]"),
            Field("empty", " () "),
        ],
    )
    valid, issues = ModelVerifier().verify_model(project(file))
    assert not valid and len(issues) == 2
    assert "global.bad" in issues[0] and "global.empty" in issues[1]
