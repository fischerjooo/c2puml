# c2puml

[![Tests](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml/badge.svg)](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml)

Generate PlantUML from C sources and headers. Use one profile for an API review,
another for implementation details, and a shared template for the architecture
diagram. The same parsed model contains declarations, definitions, macros, globals,
types, fields, and include relationships.

## Try it

From a checkout with Python 3.9 or newer, install the package and run the controller example.

```sh
python -m pip install -e .
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
c2puml -c examples/controller/c2puml.yaml --profile architecture
```

| Public API | Component dependencies |
| --- | --- |
| ![Pump operations, state and mode](examples/controller/pump-api.png) | ![Two components use the pump header](examples/controller/system.png) |

Both views come from [the same three C files](examples/controller/src).
The [API profile](examples/controller/c2puml.yaml) selects header functions,
strips a prefix and changes signature formatting. The [component template](examples/controller/architecture.puml.j2)
replaces the full layout. Omit the profile for detailed class diagrams.

## Run on your project

```sh
c2puml -s src -o diagrams       # no configuration file required
c2puml init -s src             # create c2puml.yaml without overwriting an existing file
c2puml --list-profiles         # discover named builds and layouts
c2puml --print-config          # review the effective settings
c2puml check                   # parse and render in memory
c2puml                         # write the models and diagrams
```

The default is one diagram per `.c` file with its direct includes. To change the
generated text, edit the `render` section. This example preserves declaration order within
each section and mirrors source directories under `api/`.

```yaml
source_folders: [src]
render:
  filename: "api/{{ source_dir }}{{ stem }}.puml"
  member_order: source
  group_by_visibility: false
  sections: [functions, globals]
  labels: {functions: Operations}
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
```

For example, a public `void start(int speed)` becomes `+ start(speed: int) : void`.
Use `c2puml generate` to try another layout from a saved model. Use a full run
after changing source filters, transformations or build definitions.

## Use it from Python

```python
from c2puml import Project

project = Project.load("examples/controller/c2puml.yaml", profile="architecture")
print(project.run().diagrams["system.puml"])
```

Use `project.run(write=True)` to save the model and diagrams. To save only
the PlantUML text, use `project.run(write=True, diagrams_only=True)` or
`c2puml --diagrams-only`.

## Reference

- [Configuration and profiles](docs/configuration.md) covers paths, selection rules, renaming, preprocessor conditions and CLI stages.
- [Templates and formatting](docs/puml_template.md) describes the template variables, format hooks and complete layouts.
- [Python API](docs/specification.md) shows how to generate diagrams in memory.
- [Controller example](examples/controller/) includes the editable project and two rendered previews.
- [Larger example](tests/example/config.json) exercises nested records, callbacks and ordered transformations.

PlantUML is only needed to render `.puml` text to images. For example, run
`plantuml -tsvg diagrams/*.puml` locally. The package does not upload source code.

## Limits

The parser extracts declarations from tokens. It does not evaluate arbitrary C
expressions, compile a translation unit or build a runtime call graph. Each file
must have a unique basename across the selected input folders. Use path filters
to choose between platform variants. See the [build profile limits](docs/configuration.md#build-profiles)
before relying on conditional compilation.

## Development

```sh
python -m pip install -e . -r requirements-dev.txt
python -m ruff check src tests scripts
python -m pytest -q
bash scripts/run_example.sh
```

The included VS Code tasks use the selected Python interpreter. Open the
repository folder and run **c2puml · Install development tools** first.
PlantUML previews use local rendering.

The tests compare both controller profiles to [exact PlantUML output](tests/golden/).
Pull request CI renders the examples to PNG and SVG. Open the **diagrams**
artifact for the gallery. See the [workflow guide](https://github.com/fischerjooo/c2puml/blob/main/.github/workflows/README.md)
for local coverage, Pages deployment and manual releases.
