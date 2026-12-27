# Python API and processing stages

## Convert a string

`convert` returns the PlantUML text for one logical file. Use a header name
for function declarations and a source name for function bodies. The default
filename is `main.c`. No source tree or temporary output directory is needed.

```python
from c2puml import Config, convert

options = Config(
    defines={"TRACE": True},
    transformations={"rename": {"functions": {"^Pump_": ""}}},
    render={"format": {"function": "{{ item.name }}({{ parameters }})"}},
)
print(convert("void Pump_Start(int rpm);", filename="pump.h", config=options))
```

`config` can also be a mapping. The caller's configuration stays unchanged.
The default root for this one-file operation matches any name. Explicit
`render.roots` and `file_filters` still apply.

## Render a set of strings

Use `Project.render_sources` with a mapping of logical paths to C text.
This uses the project's profiles, templates, include rules and transformations.
It ignores source directories and writes nothing. Template files are read
when the selected layout uses them.

```python
from c2puml import Project

project = Project.load(defines={})
result = project.render_sources({
    "src/pump.c": '#include "pump.h"\nvoid start(void) {}',
    "include/pump.h": "void start(void);",
})
assert result.model.files["pump.c"].includes == {"pump.h"}
assert result.single() == result.diagrams["pump.puml"]
```

Reusing a project keeps compiled inline templates while their source is
unchanged. Each call uses fresh data and current variables. Templates
loaded from files, including their partials, are read again on each run.

Supply unique basenames. File filters apply before duplicate detection.
`Result.single()` raises `ValueError` unless one diagram was generated. For
more than one, iterate over `result.diagrams.items()`. To inspect a source
without rendering it, call `CParser().parse_source(text, "pump.h")`.

## Run a project

Use the same [settings](configuration.md) as the CLI. This example returns
a transformed model and a mapping of relative filenames to PlantUML text.
It runs from the repository root and writes nothing.

```python
from c2puml import Project

project = Project.load("examples/controller/c2puml.yaml", profile="api")
result = project.run()
assert list(result.diagrams) == ["pump-api.puml"]
print(result.diagrams["pump-api.puml"])
```

`Project.load(sources="src")` works without a configuration file. A list of
folders works too. Keyword arguments `sources`, `output` and `template` use the
working directory. Use `defines={"TRACE": True}` to select a build and
`variables={"team": "Controls"}` to supply template values. The resolved
configuration is available as `project.config`.

For a header diagram from a large checkout, use `roots` to select one or
more files and `jobs` to parse source files in parallel. For portable
multiprocessing, put the call to `run()` inside the main guard of a script.

```python
from c2puml import Project

if __name__ == "__main__":
    project = Project.load(sources=["src", "include"], roots="motor.h", jobs="auto")
    print(project.run().single())
```

`jobs` defaults to `"auto"` and applies to files read from disk. Large
projects can use up to four workers automatically. Pass `jobs=1` for serial
parsing or a higher positive integer to set the worker limit directly.
Automatic mode stays serial in interactive sessions, nested workers and
multithreaded hosts. The in-memory `render_sources()` API always stays in
the calling process. Explicit roots apply
after renaming. Passing `roots=["api/*.h", "driver.h"]` requires each
pattern to match. When you select roots or supply include settings,
`run("generate")` rebuilds the include graph from the saved model without
reapplying transformations. Otherwise it keeps the saved relationships.

| Call | What it does |
| --- | --- |
| `project.run()` | Parse, transform and render in memory. |
| `project.run("check")` | Also verify that every source directory exists and the proposed output paths are usable. |
| `project.run(write=True)` | Write the raw model, transformed model and diagrams. |
| `project.run(write=True, diagrams_only=True)` | Write diagrams and leave model files alone. |
| `project.run("parse", write=True)` | Write the raw model to `model.json`. |
| `project.run("transform", write=True)` | Read the raw model and write `model_transformed.json`. |
| `project.run("generate", write=True)` | Render the most recently modified model. The transformed model wins a tie. |

A partial run reads its prerequisite model even when `write=False`. Run the full
pipeline after changing inputs or build definitions. Keep model directories
separate across profiles to avoid reusing a model from a different build.

## Work with individual stages

To inspect several sources without generating diagrams, pass a mapping of
logical paths to C text. Both parser methods apply file filters and build
definitions before resolving types. They preserve the original C names.

```python
from c2puml import Config, Parser

config = Config(defines={"MOTOR": 1})
model = Parser().parse_sources({
    "api/motor.h": "#if MOTOR\nvoid start(void);\n#endif",
    "src/motor.c": '#include "motor.h"\nvoid start(void) {}',
}, config=config)
assert model.files["motor.h"].functions[0].is_declaration
assert model.files["motor.c"].includes == {"motor.h"}
```

- `Parser.parse_model` reads each file, resolves type references across the
  project and runs `ModelVerifier`. For stricter checks, inspect the
  `(valid, issues)` pair from `ModelVerifier().verify_model(model)`.
- `Transformer.transform_model` edits the supplied model in place. Copy the
  model before applying independent rule sets. It resolves include cycles,
  filters and depth limits separately for each root.
- `Generator.render_project` builds an ordered graph, then formats members,
  nodes and edges for the [layout](puml_template.md). It returns an empty
  mapping when no roots match. The CLI and `Project.run` treat this as an error.
- `Generator.generate` raises `ValueError` if no roots match. It writes no
  output in that case. A generator snapshots its settings on construction.
  Create a new one when you change the configuration.
- `ProjectModel.save` and `ProjectModel.load` round-trip the JSON model. The
  default is compact UTF-8. Use `model.save("review.json", indent=2)` or
  `model.to_bytes(indent=2)` for a readable copy. File keys are basenames. Member lists keep declaration order. The default renderer
  sorts file members by name. Older saved models retain whatever order they
  already contain.

The output writer preflights every destination and stages a batch before
replacing files. It skips unchanged diagrams and attempts to restore earlier
files if a replacement fails. Each replacement is atomic. A process or machine
failure can interrupt a multi-file update. Unrelated files are never cleaned
out of the destination.

## Errors

Use `from c2puml import ConfigError` to catch invalid project settings.
`ValueError` covers invalid models, template errors, unsupported explicit
preprocessor conditions and output collisions. A missing input file may
raise `OSError`. Duplicate filenames and other source parsing failures can
raise `RuntimeError`. The library leaves logging configuration to its caller.

## C parser

`CParser.parse_file()` and `CParser.parse_source()` share a translation-unit
pipeline. Pip installs `tree-sitter` and `tree-sitter-c` with compatible
grammar versions. Parsing never invokes a compiler or runs source code.

1. Select the active text using the file’s [build profile](configuration.md#build-profiles).
   Record includes and macros separately. A directive inside a function can
   still affect the declarations that follow it.
2. Parse declarations with Tree-sitter’s C grammar. The adapter retains
   the spelling of type macros such as `FUNC(Status, CODE)` and ignores
   compiler attributes when forming a type. For large inputs, the parser
   can omit the interiors of balanced blocks. It checks every omitted span
   against a function body in the syntax tree. If any span fails that check,
   it parses the full input, preserving initializers and compound literals.
3. Visit file declarations and recursively follow member declarations.
   Grouped declarators share the same base type. Each name has its own chain
   of pointer, array and function operators. The first operator encountered
   from the name determines what was declared.

| C declaration | Model |
| --- | --- |
| `int *lookup(int id);` | Function returning a pointer to `int` |
| `int (*lookup)(int id);` | Object holding a function pointer |
| `int (*lookup(int id))[4];` | Function returning a pointer to four integers |
| `int (*table[4])(int id);` | Array of four function pointers |

An anonymous record with a direct typedef takes the typedef name. When
only an indirect alias exists, as in `typedef struct { int n; } *Handle;`,
`Handle` remains an alias and `Handle_target` is the record. Regenerate
saved models if an earlier run collapsed a pointer, array or callback
typedef into its target record. A nested anonymous field receives an
owner-qualified name. A self-reference such as `struct Node *next` refers
to the tag without expanding the record again.

For `typedef struct Impl { int id; } Device;`, a field of type
`struct Impl *` links to `Device`, even if a separate typedef is called
`Impl`. When several files define the same tag, a local definition wins.
Otherwise the parser follows the includes in the model. If multiple
definitions are reachable, it omits the ambiguous link.

### Limits

The parser recovers recognizable declarations from incomplete input.
A successful parse does not check C validity or guarantee that every
declaration was recovered. Use your compiler for diagnostics. Local
declarations inside functions are excluded from the model. Include and
type links describe static dependencies.

Typedefs and preprocessor state are local to each file. A declaration
that depends on a typedef from another header can remain ambiguous, for
example `int (T)` in a parameter list. For full macro expansion or
compiler-specific includes, preprocess the translation unit with the
project’s compiler flags before passing it to c2puml. This flattens
includes, so the resulting diagram loses the original include boundaries.
The grammar targets C and accepts some linkage syntax such as `extern "C"`.
It does not implement full C++.

See the [test guide](../tests/README.md) for running the suite or adding a
regression case.
