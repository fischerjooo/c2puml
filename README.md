# c2puml

[![Tests](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml/badge.svg)](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml)

Turn C source files and headers into PlantUML text. Generate a diagram for
each implementation file, document a header API, or show dependencies across
a project. Keep the same C sources and change the layout with a profile.

## Install

Use Python 3.9 or newer. To try the 2026 API before its PyPI release,
install the checkout with `python -m pip install .`. For a published version,
run `python -m pip install --upgrade c2puml`. Check with `c2puml --version`.
The examples below require the 2026 series.

Pip installs the Tree-sitter runtime and C grammar. On platforms with binary
wheels you can parse C without a compiler. To turn a `.puml` file into an
image, run PlantUML locally, for example
`plantuml -tsvg diagrams/*.puml`.

## From Python

```python
from c2puml import convert

diagram = convert("int start(unsigned int rpm);", filename="motor.h")
assert "+ int start(unsigned int rpm)" in diagram
print(diagram)
```

A header shows declarations and a source file shows implementations.
For several files, use a project. This example reads and writes no files.

```python
from c2puml import Project

project = Project.load(defines={"LOGGING": 1})
result = project.render_sources({
    "motor.h": "void start(void);",
    "motor.c": '#include "motor.h"\\nvoid start(void) {}',
})
print(result.diagrams["motor.puml"])
```

To read a directory, call `Project.load(sources="src").run()`. Pass
`write=True` to `run` to save the model and diagrams. Reuse a `Project`
when rendering many inputs with the same inline templates. For just the
raw declarations and type references, use the parser directly.

```python
from c2puml import Parser

model = Parser().parse_sources({"motor.h": "void start(void);"})
assert model.files["motor.h"].functions[0].name == "start"
```

The [Python guide](https://github.com/fischerjooo/c2puml/blob/main/docs/specification.md)
covers working with individual stages and handling errors.

## From the command line

To make a header the root of a diagram, point `--root` at the file.
Without a project configuration, c2puml searches its directory for includes.

```sh
c2puml --root include/motor.h --stdout
```

For a project with several source directories, choose a header by name or
quote a pattern to generate one diagram per matching file.

```sh
c2puml -s src -s include --root motor.h --stdout
c2puml -s src -s include --root '*.h' -o diagrams --diagrams-only
```

In Python, use `Project.load(sources=["src", "include"], roots="motor.h").run()`.
Omit the root selection for one diagram per `.c` file. By default each
diagram includes direct dependencies. Leave off `--diagrams-only` when
writing diagrams to save both JSON models for later use. For a standalone
file from a pipe, use `c2puml --stdin motor.h < include/motor.h`.

On large source trees, c2puml automatically uses up to four workers.
It checks file count and size so small projects and tiny files can stay
in one process. Use `-j 1` to force serial parsing or `-j 8` to request
up to eight workers. See
[large projects](https://github.com/fischerjooo/c2puml/blob/main/docs/configuration.md#large-projects)
for ways to limit work when generating a single diagram.

For a repeatable build, start in the project directory.

```sh
c2puml init -s src -o diagrams
c2puml --list-profiles
c2puml --print-config
c2puml check
c2puml
```

`init` creates a new `c2puml.yaml` and refuses to overwrite an existing one.
`check` renders in memory and checks the output paths. To give your team
control of the exact signature format, try this configuration.

```yaml
source_folders: [src]
render:
  roots: ["*.h"]
  filename: "api/{{ source_dir }}{{ stem }}.puml"
  member_order: source
  group_by_visibility: false
  sections: [functions]
  labels: {functions: Operations}
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
```

A header declaration `void start(int speed);` becomes
`+ start(speed: int) : void`. Use `c2puml generate` to try layout changes on
a saved model. Rerun the whole pipeline when sources or build flags change.

## Two views of one controller

These diagrams come from the same
[three files](https://github.com/fischerjooo/c2puml/tree/main/examples/controller/src).
The [API profile](https://github.com/fischerjooo/c2puml/blob/main/examples/controller/c2puml.yaml)
removes the `Pump_` prefix and formats the public operations.
The [architecture template](https://github.com/fischerjooo/c2puml/blob/main/examples/controller/architecture.puml.j2)
lists non-static functions on each component and connects includes.

| Public API | Component dependencies |
| --- | --- |
| ![Pump operations, state and mode](https://raw.githubusercontent.com/fischerjooo/c2puml/main/examples/controller/pump-api.svg) | ![Components and functions using pump.h](https://raw.githubusercontent.com/fischerjooo/c2puml/main/examples/controller/system.svg) |

From the repository root or the unpacked source distribution, run

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
c2puml -c examples/controller/c2puml.yaml --profile architecture --var group=Controls
```

- [Configuration and profiles](https://github.com/fischerjooo/c2puml/blob/main/docs/configuration.md) covers paths, selection rules, renaming and build conditions.
- [Templates and formatting](https://github.com/fischerjooo/c2puml/blob/main/docs/puml_template.md) describes the variables available to each hook and the full diagram template.
- [Example gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html) includes rendered diagrams and their PlantUML sources.

## Scope and compatibility

The [C parser](https://github.com/fischerjooo/c2puml/blob/main/docs/specification.md#c-parser)
walks the syntax tree of each file to extract declarations and static
dependencies. It distinguishes functions returning pointers from pointers
to functions and follows nested records. Function bodies add no local
variables or runtime call edges to the diagram.

Use `defines` to select preprocessor branches and `file_filters` to choose
between files with the same basename. Full C++, general macro expansion and
compiler include paths are outside the parser’s scope. For generated APIs,
pass preprocessed C to `CParser.parse_source()` or `convert()`.

Upgrading from 2025 requires Python 3.9 or later. YAML source and output
paths resolve from the entry file. Legacy JSON and configuration directories
keep working-directory paths. Regenerate saved models to retain declaration
order. Use `defines: {}` for explicit branch selection without initial macros.

## Development

```sh
python -m pip install -e . -r requirements-dev.txt
python -m ruff check src tests scripts
python -m pytest -q
python scripts/benchmark.py
```

See the [test guide](https://github.com/fischerjooo/c2puml/blob/main/tests/README.md)
and [GitHub Actions guide](https://github.com/fischerjooo/c2puml/blob/main/.github/workflows/README.md)
for package verification, coverage, gallery generation and manual releases.
