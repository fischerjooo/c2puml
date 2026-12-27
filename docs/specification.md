# Python API and processing stages

[Configuration and CLI](configuration.md) · [Templates and formatting](puml_template.md) · [C parser](#c-parser)

Install with `python -m pip install --upgrade c2puml`. Import the public
API directly from `c2puml`. Pick an entry point by the result you need.

| I have | I need | Call | Returns |
| --- | --- | --- | --- |
| One C string | [One diagram](#convert-a-string) | `convert(text, filename="pump.h")` | `str` |
| Named source strings | [Diagrams and declarations](#render-a-set-of-strings) | `Project.load().render_sources(sources)` | `Result` |
| Expected diagrams and a folder | [Missing or changed files](ci.md#publish-from-python) | `result.outdated_diagrams("docs/diagrams")` | `dict[str, str]` |
| Files or a configuration | [A project build](#run-a-project) | `Project.load("c2puml.yaml").run()` | `Result` |
| Files or strings | [Original declarations and type links](#work-with-individual-stages) | `Parser().parse_model(["src"])` or `Parser().parse_sources(sources)` | `ProjectModel` |
| One translation unit | [Declarations in one file](#c-parser) | `CParser().parse_source(text, "pump.h")` | `FileModel` |

## Convert a string

The filename tells the renderer how to interpret the code. Use a header
for declarations and a source file for function bodies. The default name
is `main.c`. The result is PlantUML text ready to save as a `.puml` file.

```python
from c2puml import convert

source = "void Pump_SetSpeed(unsigned int rpm);"
diagram = convert(source, filename="pump.h")
assert "+ void Pump_SetSpeed(unsigned int rpm)" in diagram
print(diagram)
```

Pass a `Config` or a mapping to change the output. This example removes
a prefix and moves each type after its name.

```python
from c2puml import Config, convert

options = Config(
    transformations={"rename": {"functions": {"^Pump_": ""}}},
    render={
        "format": {
            "parameter": "{{ item.name }}: {{ type_name }}",
            "function": (
                "{{ visibility }} {{ item.name }}"
                "({{ parameters }}) : {{ return_type }}"
            ),
        }
    },
)
source = "void Pump_SetSpeed(unsigned int rpm);"
diagram = convert(source, filename="pump.h", config=options)
assert "+ SetSpeed(rpm: unsigned int) : void" in diagram
```

`convert` leaves the caller's configuration unchanged. Its default root
matches the supplied filename. Explicit `render.roots` and `file_filters`
still apply. See [format hooks](puml_template.md#customize-individual-lines)
for fields, enum values, callbacks and relationships.

## Render a set of strings

Use a mapping of logical paths to C text when the files are already in
memory. The example uses a header to mark a public source function and
a `static` helper to show the difference in visibility.

```python
from c2puml import Project

sources = {
    "include/pump.h": "void Pump_Start(void);",
    "src/pump.c": (
        '#include "pump.h"\n'
        "static void prime(void) {}\n"
        "void Pump_Start(void) { prime(); }"
    ),
}
project = Project.load(roots="pump.c")
result = project.render_sources(sources)

assert result.model.files["pump.c"].includes == {"pump.h"}
assert result.single() == result.diagrams["pump.puml"]
assert "+ void Pump_Start()" in result.single()
assert "- static void prime()" in result.single()
```

- `result.model` holds the transformed declarations. File keys are unique
  basenames. File filters apply before duplicate detection.
- `result.diagrams` maps relative output names to PlantUML strings. Use
  `result.single()` when you expect exactly one diagram. It raises
  `ValueError` for zero or multiple diagrams.
- `render_sources` ignores configured source directories, reads any required
  template files and writes nothing. Reuse a `Project` to keep compiled
  inline templates across calls. Each run uses fresh input, current variables
  and the latest contents of file templates and partials.

## Trace a type dependency

The field `Pump_Mode mode` links `State` to the enum. The rename rule
shortens `Pump_Mode` to `Mode` in both the field and the dependency.
The relationship hook only changes how the arrow looks.

```python
from c2puml import Config, Project

config = Config(
    transformations={"rename": {"enums": {"^Pump_": ""}}},
    render={
        "roots": ["*.h"],
        "kinds": ["struct", "enum"],
        "relationships": ["uses"],
        "format": {"relationship": "{{ edge.source }} --> {{ edge.target }}"},
    },
)
project = Project(config)
header = """
typedef enum { STOP, RUN } Pump_Mode;
typedef struct { Pump_Mode mode; } State;
"""
before = project.render_sources({"pump.h": header})
state = before.model.files["pump.h"].structs["State"]
assert state.fields[0].type == "Mode"
assert state.uses == ["Mode"]
assert "TYPEDEF_STATE --> TYPEDEF_MODE" in before.single()

edited = header.replace("Pump_Mode mode", "int mode")
after = project.render_sources({"pump.h": edited})
assert after.model.files["pump.h"].structs["State"].uses == []
assert "TYPEDEF_STATE --> TYPEDEF_MODE" not in after.single()
```

The enum still exists in the second header. Only the field type changed,
so both types remain visible and the link disappears.

## Run a project

Run these examples from the repository root or the unpacked source
distribution. They use the [controller project](../examples/controller/c2puml.yaml).

```python
from c2puml import Project

project = Project.load("examples/controller/c2puml.yaml", profile="api")
result = project.run()
assert list(result.diagrams) == ["pump-api.puml"]
assert "+ SetSpeed(rpm: unsigned int) : void" in result.single()
print(result.single())
```

For the same sources without a configuration file, select the directory and
root explicitly. Use the main guard in scripts that may start worker processes.

```python
from c2puml import Project

if __name__ == "__main__":
    project = Project.load(
        sources="examples/controller/src", roots="pump.h", jobs="auto"
    )
    result = project.run("check")
    assert "Pump_SetSpeed" in result.single()
    print(*result.diagrams)
```

### Apply a separate transformation file

From version 2026.3.0, `Project.load()` accepts the same
[rules file](configuration.md#ordered-transformations) as the CLI. This
example writes one temporary file, changes the model in memory and checks
the resulting function name.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as directory:
    rules = Path(directory) / "rules.yaml"
    rules.write_text(
        "transformations:\n  rename:\n    functions: {'^Pump_': ''}\n",
        encoding="utf-8",
    )
    project = Project.load(roots="pump.h", transformations=rules)
    result = project.render_sources({"pump.h": "void Pump_Stop(void);"})
    assert result.model.files["pump.h"].functions[0].name == "Stop"
    assert "+ void Stop()" in result.single()
```

The rules file is optional. When you supply a project configuration as
well, its active transformations run first. Each stage receives the
previous stage's output.

### Load settings

`Project.load()` uses only the arguments supplied to it. Pass a configuration
path explicitly to load a file. The CLI also supports
[automatic discovery](configuration.md#configuration-files-and-paths).
Inspect the resolved settings on `project.config`.

| Keyword | Example | Effect |
| --- | --- | --- |
| `profile` | `"api"` | Apply one named profile from the configuration. |
| `sources` | `["src", "include"]` | Override the source folders. One string or `Path` works too. |
| `roots` | `["api/*.h", "driver.h"]` | Select subjects after renaming. Every explicit pattern must match. |
| `defines` | `{"TRACE": True}` | Select a preprocessor build. Use `{}` to enable selection with no additional macros. |
| `transformations` | `"rules.yaml"` | Apply an additional YAML or JSON file of transformation stages. |
| `variables` | `{"team": "Controls"}` | Set layout data such as `variables.team`. |
| `template` | `"layout.j2"` | Override the selected full layout. |
| `output` | `"diagrams"` | Select the directory for diagrams and saved models. |
| `jobs` | `"auto"`, `1` or `4` | Automatically choose up to four workers, force serial parsing or set a limit. |

`sources`, `output`, `template` and `transformations` keyword paths use the working directory.
Worker processes apply to [large on-disk inputs](configuration.md#large-projects).
Automatic mode stays serial in interactive sessions, nested workers and
multithreaded hosts. In-memory inputs stay in the calling process.

### Save and reuse a model

The default `run()` returns the result in memory. To try several layouts
against one build, write the models once, then call `run("generate")`.

```python
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as output:
    config = "examples/controller/c2puml.yaml"
    project = Project.load(config, profile="architecture", output=output)
    project.run(write=True)

    preview = Project.load(
        config, profile="architecture", output=output, variables={"group": "Drives"}
    )
    assert 'package "Drives"' in preview.run("generate").single()
```

| Call | Effect |
| --- | --- |
| `project.run()` | Parse, transform and render. |
| `project.run("check")` | Also require every source directory and validate proposed output paths. Always read-only. |
| `project.run(write=True)` | Save both models and all diagrams. |
| `project.run(write=True, diagrams_only=True)` | Write diagrams and leave models untouched. |
| `project.run("parse", write=True)` | Write the raw model to `model.json`. |
| `project.run("transform", write=True)` | Read the raw model and write `model_transformed.json`. |
| `project.run("generate", write=True)` | Render the most recently modified model. The transformed model wins a tie. |

A partial run reads its prerequisite model even with `write=False`.
Selecting roots or supplying include settings rebuilds the include graph
without applying rename rules again. With no override, saved relationships
carry over. Rebuild fully after changing sources, file filters or definitions.
Keep separate output directories for different builds.

For a build gate, `project.run("check", diagrams_only=True)` requires every
configured source directory and root selector, renders the diagrams and
validates their paths without writing files. Call `result.outdated_diagrams`
with the output directory to compare the expected files. An empty mapping
means all expected diagrams match. See the [CI guide](ci.md).

Each write checks destinations and stages a batch before replacing files.
Unchanged diagrams keep their timestamps. Each replacement is atomic. If
one fails, the writer attempts to restore earlier files. A process or machine
failure can interrupt a multi-file update. Unrelated files stay in place.

## Work with individual stages

To collect declarations without rendering, use `Parser`. Both `parse_model`
and `parse_sources` apply build definitions and file filters, resolve types
across the project and run consistency checks. They keep the original C names.

```python
from c2puml import Config, ModelVerifier, Parser

config = Config(defines={"MOTOR": 1})
model = Parser().parse_sources(
    {
        "api/motor.h": "#if MOTOR\nvoid start(void);\n#endif",
        "src/motor.c": '#include "motor.h"\nvoid start(void) {}',
    },
    config=config,
)
valid, issues = ModelVerifier().verify_model(model)
assert valid, issues
assert model.files["motor.h"].functions[0].is_declaration
assert model.files["motor.c"].includes == {"motor.h"}
```

To reuse a parsed model for several independent views, copy it before each
transformation. `transform_model` **edits its argument in place**.

```python
from copy import deepcopy

from c2puml import Config, Generator, Parser, Transformer

raw = Parser().parse_model(["examples/controller/src"])
options = Config(
    transformations={"rename": {"functions": {"^Pump_": ""}}},
    render={"roots": ["pump.h"]},
)
view = Transformer().transform_model(deepcopy(raw), options)
outputs = Generator(options).render_project(view)
assert "SetSpeed(" in outputs["pump.puml"]
assert any(f.name == "Pump_SetSpeed" for f in raw.files["pump.h"].functions)
```

- `ModelVerifier().verify_model(model)` returns `(valid, issues)`. The
  parser logs these issues as warnings. Applications can reject a model
  with issues before rendering it.
- `Transformer` resolves includes separately for each root, respecting
  cycles, filters and depth limits.
- `Generator` snapshots settings at construction. Build a new one after
  changing them. `render_project` returns an empty mapping for no matching
  roots. `generate(model_file, output_dir)` raises `ValueError` in that
  case and writes nothing.
- `model.save("review.json", indent=2)` and `ProjectModel.load("review.json")`
  round-trip the model. `model.to_bytes()` returns compact UTF-8 JSON.
  Lists keep their existing order, including in older saved models. Use
  `member_order: source` under `render` to show declaration order in a new build.

## Errors

The library leaves logging configuration to its caller. Catch `ConfigError`
before its parent `ValueError` when you need separate diagnostics.

| Exception | What to inspect |
| --- | --- |
| `ConditionalError` | Invalid conditions and active `#error` in explicit build mode. Subclass of `ValueError`. |
| `DuplicateFilenameError` | Two files share a basename. Subclass of `RuntimeError`. |
| `ConfigError` | Unknown options, profile names, invalid patterns and values |
| `ValueError` | Invalid models, templates, explicit preprocessor conditions, missing roots or output collisions |
| `OSError` | Missing files, unreadable directories or permissions |
| `RuntimeError` | Duplicate basenames, failures while parsing files or no usable source folders |

Import these exceptions directly from `c2puml`. Saved model loading
rejects duplicate JSON keys, mismatched names and malformed field values.
When a model fails validation, regenerate it with the original build flags.

With multiple source folders, a regular build can log a warning and
continue with valid folders. Use `run("check")` to require all of them.

## C parser

Use `CParser` for one translation unit. The order of operators around the
name determines whether a declaration represents a function or an object.

```python
from c2puml import CParser

file = CParser().parse_source("int *lookup(int id); int (*notify)(int id);", "api.h")
assert file.functions[0].name == "lookup"
assert file.functions[0].return_type == "int *"
assert file.globals[0].name == "notify"
```

| C declaration | Model |
| --- | --- |
| `int *lookup(int id);` | Function returning a pointer to `int` |
| `int (*lookup)(int id);` | Object holding a function pointer |
| `int (*lookup(int id))[4];` | Function returning a pointer to an array of four integers |
| `int (*table[4])(int id);` | Array of four function pointers |

### From source to model

`CParser().parse_file(path, relative_path)` and `parse_source(text, filename)`
share the same pipeline. Pip installs Tree-sitter and the C grammar. Parsing
does not invoke a compiler or execute the input.

1. Select the active text using the [build profile](configuration.md#build-profiles).
   Record includes and macros separately. A directive inside a function can
   still affect later declarations.
2. Parse with Tree-sitter. The adapter retains type macro spellings such as
   `FUNC(Status, CODE)` and skips compiler attributes when forming a type.
   For large inputs it may omit balanced block interiors. If any omitted
   span fails the function-body check, the parser reparses the full input,
   preserving initializers and compound literals.
3. Visit file declarations and recursively follow member declarations.
   Grouped declarators share a base type. Each name has its own chain of
   pointer, array and function operators.

A direct typedef gives an anonymous record its name. For
`typedef struct { int n; } *Handle;`, `Handle` remains a pointer alias and
`Handle_target` is the record. A nested anonymous field receives an
owner-qualified name. A self-reference such as `struct Node *next` points
back to the tag without expanding the record again.

For `typedef struct Impl { int id; } Device;`, a field of type
`struct Impl *` links to `Device` even if another typedef is called `Impl`.
When several files define the same tag, a local definition wins. Otherwise
the parser follows the includes in the model. It omits ambiguous links
when multiple definitions are reachable. Combined diagrams use the selected
include graph to distinguish repeated type names. If a tag and a callback
typedef share a spelling in one file, both declarations are shown. A saved
`uses` entry that contains only the ambiguous name cannot select a target.

### Limits

The parser recovers recognizable declarations from incomplete input.
Use a compiler for C diagnostics. A successful parse cannot guarantee
every declaration was recovered. The parser skips local variables and
function calls. A function pointer describes a signature. It gives no
evidence that a callback ran. Include and type links describe static
dependencies, so they cannot establish a sequence of calls.

Typedefs and preprocessor state are local to each file. A declaration
that depends on a typedef from another header can remain ambiguous, for
example `int (T)` in a parameter list. For full macro expansion or
compiler-specific includes, preprocess with the project's flags before
calling c2puml. This flattens includes and loses the original file boundaries.
The grammar accepts some linkage syntax such as `extern "C"` and targets C.
Full C++ is outside its scope.

See the [test guide](../tests/README.md) to run the suite or add a
regression case.
