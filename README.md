# c2puml

**Generate editable PlantUML diagrams from C source files and headers.**
Start with C alone. The CLI and Python library extract declarations,
type relationships and includes. Add a configuration to select a build or
view, optional transformation rules to filter or rename symbols, and a
template if you want to customize the layout.

[![Tests](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml/badge.svg)](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml)
[![Python versions](https://img.shields.io/pypi/pyversions/c2puml)](https://pypi.org/project/c2puml/)

**[Open c2puml Studio 1.1.0](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.0)** ·
[PyPI 2026.3.0](https://pypi.org/project/c2puml/2026.3.0/) ·
[Documentation](https://fischerjooo.github.io/c2puml/) ·
[CLI and configuration](https://fischerjooo.github.io/c2puml/configuration.html) ·
[Python API](https://fischerjooo.github.io/c2puml/specification.html) ·
[Templates](https://fischerjooo.github.io/c2puml/puml_template.html) ·
[CI guide](https://fischerjooo.github.io/c2puml/ci.html) ·
[Gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

[![Packet contains a timestamp and a Sample. Each Sample references a Channel enum.](https://raw.githubusercontent.com/fischerjooo/c2puml/main/examples/controller/packet-time.svg)](https://fischerjooo.github.io/c2puml/examples.html#compare-two-build-variants)

This diagram comes from [one C header](https://github.com/fischerjooo/c2puml/blob/main/examples/controller/telemetry/packet.h).
The field `Sample sample` gives `Packet` its arrow to `Sample`. Remove that
field and the arrow disappears. Switch off `WITH_TIME` to drop the timestamp.
[Compare the builds](https://fischerjooo.github.io/c2puml/examples.html#compare-two-build-variants).

## Try it in your browser

[Run an editable example](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.0)
or start an empty project. Add C files, headers, YAML and Jinja templates at
any time by dropping files, a folder or a ZIP into Studio. The released Python
package and PlantUML run in your browser. Download the diagram or save the
project as a ZIP for a backup. Tap the versions in the footer to check for
updates and see the exact editor build and Python version.
[Studio guide and limits](https://github.com/fischerjooo/c2puml/blob/main/studio/README.md).

[Explore the AUTOSAR Crypto Stack](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.0&example=autosar).
Inspect the Csm, CryIf and Crypto Driver headers, explore the
[job structures](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.0&example=autosar&profile=types) or
[trace the standard types](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.0&example=autosar&profile=dependencies).
The [C example and build instructions](https://github.com/fischerjooo/c2puml/tree/main/examples/autosar)
include a runnable host test.

## Install

Use Python 3.9 or later.

```sh
python -m pip install --upgrade c2puml
c2puml --version
```

Pip installs the Tree-sitter runtime and C grammar. You can produce PlantUML
text without Java. To render that text as an image, install PlantUML separately.

## Try one header

Save a declaration as `motor.h`.

```c
int start(unsigned int rpm);
```

```sh
c2puml --root motor.h --stdout > motor.puml
plantuml -tsvg motor.puml
```

The first command writes a diagram containing `+ int start(unsigned int rpm)`.
The second creates `motor.svg`. To read just one file from a shell pipeline,
use `c2puml --stdin motor.h < motor.h`.

### From Python

```python
from c2puml import convert

diagram = convert("int start(unsigned int rpm);", filename="motor.h")
assert "+ int start(unsigned int rpm)" in diagram
print(diagram)
```

For several files, reuse a project. This example follows the include and
renders the implementation without reading or writing files.

```python
from c2puml import Project

project = Project.load(roots="motor.c")
result = project.render_sources({
    "motor.h": "void start(void);",
    "motor.c": '#include "motor.h"\nvoid start(void) {}',
})
assert result.model.files["motor.c"].includes == {"motor.h"}
print(result.single())
```

Want only the declarations? `Parser().parse_sources()` returns the raw
model before transformations or rendering.

```python
from c2puml import Parser

model = Parser().parse_sources({"motor.h": "void start(void);"})
assert model.files["motor.h"].functions[0].name == "start"
```

## Work with a codebase

Run these commands from a project containing `src/` and `include/`.
Quote patterns so the shell passes them to c2puml.

| Goal | Command |
| --- | --- |
| Preview a single API | `c2puml -s src -s include --root motor.h --stdout` |
| Diagram every public header | `c2puml -s include --root '*.h' -o diagrams --diagrams-only` |
| Write one diagram per C file and both JSON models | `c2puml -s src -s include -o diagrams` |
| Select a build configuration | `c2puml -s src -s include -DTRACE=1 -o debug` |
| Validate a project without writing files | `c2puml check -s src -s include` |

For the same operation in Python, call
`Project.load(sources=["src", "include"], roots="motor.h").run()`.
Set `write=True` on `run` to save output. Large projects automatically use
up to four workers. Use `-j 1` to force serial parsing or `-j 8` to allow
up to eight workers. See [large projects](https://fischerjooo.github.io/c2puml/configuration.html#large-projects).

### Filter or rename symbols

With c2puml 2026.3.0 or later, you can pass a
[separate rules file](https://fischerjooo.github.io/c2puml/configuration.html#ordered-transformations).
From a checkout or unpacked source distribution, save the following as
`rules.yaml` to keep the pump API and strip its prefix in the diagram.

```yaml
transformations:
  keep:
    functions: ['^Pump_']
  rename:
    functions: {'^Pump_': ''}
```

```sh
c2puml --root examples/controller/src/pump.h --transform rules.yaml --stdout
```

The command uses the built-in layout and needs no project configuration.
It displays `Pump_SetSpeed` as `SetSpeed` and leaves the C files intact. In Python,
pass `transformations="rules.yaml"` to `Project.load()`. If you also
supply a configuration, the file's rules run after its transformations.

## Keep documentation current

For projects that commit diagrams, check for drift before merging. With
`c2puml.yaml` in the project root, run the first command locally, review and
commit the diagrams, then run only the second command in CI.

```sh
c2puml -o docs/diagrams --diagrams-only
c2puml check -o docs/diagrams --diagrams-only --up-to-date --json
```

The check leaves the checkout untouched. A missing or changed diagram
produces exit code 1 and a list of relative paths. For projects that
publish build artifacts, generate into a clean output directory instead.
See the [GitHub Actions, Jenkins and Python recipes](https://fischerjooo.github.io/c2puml/ci.html)
for sample jobs, report fields and exit codes.

## One controller, two audiences

[![monitor.c and pump.c both include pump.h](https://raw.githubusercontent.com/fischerjooo/c2puml/main/examples/controller/system.svg)](https://fischerjooo.github.io/c2puml/examples.html#map-the-firmware)

An architecture review needs the shared headers. A user of the same
controller needs its public operations. From a checkout or unpacked source
distribution, switch profiles to see both.

```sh
c2puml -c examples/controller/c2puml.yaml --profile architecture --stdout
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
```

The [API profile](https://github.com/fischerjooo/c2puml/blob/main/examples/controller/c2puml.yaml)
removes the `Pump_` prefix and changes the signature format.
For example, `void Pump_SetSpeed(unsigned int rpm);` becomes
`+ SetSpeed(rpm: unsigned int) : void`.

[Explore the controller and telemetry views](https://fischerjooo.github.io/c2puml/examples.html)
or [write your own layout](https://fischerjooo.github.io/c2puml/puml_template.html#write-a-complete-layout).

## Customize the output

Create a starter file with `c2puml init -s src -o diagrams`, or save the
following as `c2puml.yaml` in a project with headers in `src/`.

```yaml
source_folders: [src]
output_dir: diagrams
render:
  roots: ["*.h"]
  sections: [functions]
  labels: {functions: Operations}
  member_order: source
  group_by_visibility: false
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
```

Run `c2puml check` and then `c2puml`. Edit the format and run
`c2puml generate` to reuse the saved model. Rerun the full build after
changing C files or preprocessor definitions.

## Scope and compatibility

The [C parser](https://fischerjooo.github.io/c2puml/specification.html#c-parser)
extracts declarations and static dependencies. It distinguishes functions
returning pointers from pointers to functions and follows nested records.
The model excludes local variables and function calls. An include arrow
shows a header dependency. It says nothing about call order or how often
a function runs.

Use `defines: {}` or set specific macros to select nested preprocessor branches and `file_filters` to choose
between files with the same basename. Full C++, general macro expansion and
compiler include paths are outside the parser’s scope. For generated APIs,
pass preprocessed C to `CParser.parse_source()` or `convert()`.

**Upgrading to 2026.2** — `check` now requires every configured root pattern
to match. Normal builds can keep optional patterns. Default scanning now
respects local macro changes and top-level fallback branches. Rebuild saved
models and review any changed diagrams.

Upgrading from 2025 requires Python 3.9 or later. YAML paths resolve from
the entry file. Legacy JSON and configuration directories keep working-directory
paths. Regenerate saved models to retain declaration order.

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
