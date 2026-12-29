# c2puml

**Generate editable PlantUML diagrams from C source files and headers.**
Use the CLI or Python API to document public interfaces, trace type
relationships and map header dependencies. Start with C alone. Supply
preprocessor definitions to select a build. Optional configuration and
transformation files control what the diagram shows without editing your C code.

[![Tests](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml/badge.svg)](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml)
[![Python versions](https://img.shields.io/pypi/pyversions/c2puml)](https://pypi.org/project/c2puml/)

**[Open c2puml Studio 1.1.2](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.2)** ·
[PyPI 2026.3.0](https://pypi.org/project/c2puml/2026.3.0/) ·
[Documentation](https://fischerjooo.github.io/c2puml/) ·
[CLI and configuration](https://fischerjooo.github.io/c2puml/configuration.html) ·
[Python API](https://fischerjooo.github.io/c2puml/specification.html) ·
[Templates](https://fischerjooo.github.io/c2puml/puml_template.html) ·
[CI guide](https://fischerjooo.github.io/c2puml/ci.html) ·
[Gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

[![Generated type diagram showing two C structs and the enum they reference](https://raw.githubusercontent.com/fischerjooo/c2puml/main/examples/controller/packet-time.svg)](https://fischerjooo.github.io/c2puml/examples.html#compare-two-build-variants)

c2puml derives type relationships from declarations and file dependencies
from `#include` directives. Build flags control which declarations and
includes appear, even inside nested conditional blocks.

## Quick start

Install with Python 3.9 or later. You can generate your first diagram
from standard input without creating any files.

```sh
python -m pip install --upgrade c2puml
echo 'int Api_Init(void);' | c2puml --stdin api.h
```

Use UTF-8 for piped input with 2026.3.0. The development version also
accepts UTF-16 and UTF-32 with a byte order mark and falls back to
Windows-1252 or Latin-1, just like file input.

For a project with headers in `include/` and implementations in `src/`,
pass both directories so the parser can resolve references between files.

```sh
c2puml -s src -s include -o diagrams
```

By default, each `.c` file starts a diagram. The output directory contains
editable `.puml` files and two JSON models, one before and one after
transformations. Use `--diagrams-only` to skip the models. PlantUML is
only needed locally to render images, for example with
`plantuml -tsvg "diagrams/*.puml"`.

| Goal | Command |
| --- | --- |
| Read one header in isolation | `c2puml --stdin api.h < include/api.h` |
| Preview a header with access to related files | `c2puml -s include --root api.h --stdout` |
| Generate a diagram for every header | `c2puml -s include --root '*.h' -o diagrams --diagrams-only` |
| Select a build variant | `c2puml -s src -s include -DFEATURE=1 -DAPI_LEVEL=2 -o diagrams/v2` |
| Validate inputs and output paths without writing files | `c2puml check -s src -s include` |

**In the browser**, [open Studio](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.2)
and choose **New project** or **Examples**. Add individual files, folders or
a ZIP at any time. Edit the sources, inspect the model and download the
diagram or project. Processing stays in your browser.
[Studio guide and limits](https://github.com/fischerjooo/c2puml/blob/main/studio/README.md)

## Select a build with preprocessor definitions

Pass `-DNAME` or `-DNAME=value` for each macro, set `defines` in YAML or
JSON, or pass a dictionary to `Project.load()`. Explicit definitions
select the active branches of nested `#if`, `#ifdef`, `#ifndef`, `#elif`
and `#else` directives before c2puml extracts declarations and includes.

| Supplied definitions | `#if FEATURE` | `#ifdef FEATURE` |
| --- | --- | --- |
| `defines: {}` with no inherited definitions | Excluded | Excluded |
| `-DFEATURE=0` | Excluded | Included |
| `-DFEATURE` or `-DFEATURE=1` | Included | Included |

Omitting `defines` gives an overview that can include multiple nested
alternatives. Use an explicit empty mapping to evaluate every level with
no additional macros. Each file tracks its own active `#define` and
`#undef` directives. Included headers do not supply macro values to other
files.
[Preprocessor support and limits](https://fischerjooo.github.io/c2puml/configuration.html#build-profiles)

## Use the Python API

Use `convert()` for a single string. Use `Project.load()` to select
roots, apply build settings and retrieve both the model and the diagrams.

```python
from c2puml import Project, convert

header = """void Api_Init(void);
#if FEATURE
void Api_Enable(void);
#endif
"""
base = convert(header, filename="api.h", config={"defines": {"FEATURE": 0}})
assert "Api_Enable" not in base

project = Project.load(roots="*.h", defines={"FEATURE": 1})
result = project.render_sources({"api.h": header})
assert "Api_Enable" in result.single()
print(result.diagrams["api.puml"])
```

For files on disk, use `Project.load(sources=["src", "include"]).run()`.
Pass `write=True` to `run()` to save the outputs. To extract declarations
without rendering, use `Parser().parse_sources()` or `Parser().parse_model()`.
See the [Python API](https://fischerjooo.github.io/c2puml/specification.html).

## Configure, transform and format

Each step is optional. Choose the one that matches what you want to change.

| To change | Use |
| --- | --- |
| Which files and dependencies are included | [Source filters, diagram roots and include depth](https://fischerjooo.github.io/c2puml/configuration.html#select-files-and-includes) |
| Which build or view to generate | [Named profiles](https://fischerjooo.github.io/c2puml/configuration.html#share-settings-and-select-a-profile) with `--profile NAME` |
| Which symbols remain and what they are called | [Ordered transformations](https://fischerjooo.github.io/c2puml/configuration.html#ordered-transformations) in the configuration or a separate rules file |
| How declarations and relationships look | [Visibility, sections, signature formats and Jinja layouts](https://fischerjooo.github.io/c2puml/puml_template.html) |

Create a reusable configuration with `c2puml init -s src -s include`.
You can also apply a rules file directly to your C files. For example,
save the following as `rules.yaml` to keep functions with a common prefix
and remove that prefix from their displayed names.

```yaml
transformations:
  keep:
    functions: ['^Api_']
  rename:
    functions: {'^Api_': ''}
```

```sh
c2puml -s include --root '*.h' --transform rules.yaml -o diagrams
```

In Python, pass `transformations="rules.yaml"` to `Project.load()`. The
separate file runs after any rules in the active configuration and profile.
After editing only a layout, use `c2puml generate` with the same settings
and output directory to reuse the saved model. Rerun the full build after
changing C files or macro definitions.

## Keep documentation current

Generate diagrams locally and commit the reviewed files. In CI, run the
second command with the same inputs to detect missing or changed diagrams.

```sh
c2puml -s src -s include -o docs/diagrams --diagrams-only
c2puml check -s src -s include -o docs/diagrams --diagrams-only --up-to-date --json
```

The check leaves the checkout untouched and exits with code 1 on drift.
See the [CI guide](https://fischerjooo.github.io/c2puml/ci.html) for
GitHub Actions, Jenkins and Python integration, and the
[large project guide](https://fischerjooo.github.io/c2puml/configuration.html#large-projects)
for parallel parsing and file selection.

## Examples

- [Compare build variants and API views](https://fischerjooo.github.io/c2puml/examples.html) with the same C sources.
- [Explore a multi-module AUTOSAR project](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.2&example=autosar) in Studio. Switch to [type relationships](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.2&example=autosar&profile=types) or [shared dependencies](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.2&example=autosar&profile=dependencies).
- [Browse generated diagrams](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html) and download the PlantUML source.

## Real-project benchmarks

[Latest results and diagrams](https://fischerjooo.github.io/c2puml/benchmarks/)
compare selected C declarations and dependencies with GCC and report end-to-end
speed and memory. Explore the [Lua API](https://fischerjooo.github.io/c2puml/benchmarks/lua.svg),
[SQLite statements](https://fischerjooo.github.io/c2puml/benchmarks/sqlite.svg),
[Bosch BME280 types](https://fischerjooo.github.io/c2puml/benchmarks/bosch.svg) and
[nanopb includes](https://fischerjooo.github.io/c2puml/benchmarks/nanopb.svg).
[Reproduce the checks](https://github.com/fischerjooo/c2puml/blob/main/docs/benchmarks.md)
or [inspect main CI](https://github.com/fischerjooo/c2puml/actions/workflows/01-test-and-coverage.yml).

## Scope and compatibility

The [C parser](https://fischerjooo.github.io/c2puml/specification.html#c-parser)
extracts declarations and static dependencies. It distinguishes functions
returning pointers from pointers to functions and follows nested records.
The model excludes local variables, function calls and runtime behavior.
For general macro expansion or compiler-specific include resolution,
preprocess the C code with your compiler before parsing. Full C++ parsing
is outside the scope of the library.

When upgrading from a version before 2026.2, rebuild saved models to
account for local macro changes and top-level fallback branches. `check`
requires every configured root pattern to match. Regular builds still
allow optional patterns.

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
