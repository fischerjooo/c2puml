# Python API and processing stages

[Configuration and CLI](configuration.md) · [Templates and formatting](puml_template.md) · [C parser](#c-parser)

Install with `python -m pip install --upgrade c2puml`. Import the public
API directly from `c2puml`. Choose `convert` for one diagram, `Project`
to build a set of diagrams, or `Parser` to inspect C declarations directly.
Configuration, transformation rules and templates are optional.

| I have | I need | Call | Returns |
| --- | --- | --- | --- |
| One C string | [One diagram](#convert-a-string) | `convert(text, filename="api.h")` | `str` |
| Named sources including `.c` files | [Diagrams and declarations](#render-a-set-of-strings) | `Project.load().render_sources(sources)` | `Result` |
| Named `.h` files only | [One diagram per header](#render-a-set-of-strings) | `Project.load(roots="*.h").render_sources(sources)` | `Result` |
| C with conditional declarations | [One build variant](#select-a-build) | `Project.load(defines={"FEATURE": 1}).render_sources(sources)` | `Result` |
| Expected diagrams and a folder | [Missing or changed files](ci.md#publish-from-python) | `result.outdated_diagrams("docs/diagrams")` | `dict[str, str]` |
| Files or a configuration | [A project build](#run-a-project) | `Project.load("c2puml.yaml").run()` | `Result` |
| Files or strings | [Original declarations and type links](#work-with-individual-stages) | `Parser().parse_model(["src"])` or `Parser().parse_sources(sources)` | `ProjectModel` |
| One C file | [Declarations in one file](#c-parser) | `CParser().parse_source(text, "api.h")` | `FileModel` |

## Convert a string

The filename tells the renderer how to interpret the code. Use a header
for declarations and a source file for function bodies. The default name
is `main.c`. The result is PlantUML text ready to save as a `.puml` file.

```python
from c2puml import convert

source = "int Api_Read(unsigned int index);"
diagram = convert(source, filename="api.h")
assert "+ int Api_Read(unsigned int index)" in diagram
print(diagram)
```

Pass a `Config` or a mapping to customize the output. Use a transformation
to rename symbols in the model and a format hook to control the order of
names and types in the diagram.

```python
from c2puml import Config, convert

options = Config(
    transformations={"rename": {"functions": {"^Api_": ""}}},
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
source = "int Api_Read(unsigned int index);"
diagram = convert(source, filename="api.h", config=options)
assert "+ Read(index: unsigned int) : int" in diagram
```

`convert` leaves the caller's configuration unchanged. Its default root
matches the supplied filename. Explicit `render.roots` and `file_filters`
still apply. See [format hooks](puml_template.md#customize-individual-lines)
for fields, enum values, callbacks and relationships.

## Select a build

Pass `defines` to select active C declarations and includes before parsing.
Use `Project.load(defines=flags)` for a project, `config={"defines": flags}` with
`convert`, or `defines=flags` with `CParser.parse_source`.
These options correspond to the [CLI build flags](configuration.md#build-profiles).

```python
from c2puml import Project

sources = {"api.h": """
void init(void);
#ifdef FEATURE
#if FEATURE >= 2
void configure(void);
#endif
#endif
"""}

def function_names(defines):
    project = Project.load(roots="*.h", defines=defines)
    result = project.render_sources(sources)
    return [fn.name for fn in result.model.files["api.h"].functions]

assert function_names({}) == ["init"]
assert function_names({"FEATURE": 2}) == ["init", "configure"]
```

Even `defines={}` enables nested conditional evaluation. It adds no macros
and retains definitions inherited from configuration. Omitting `defines`
everywhere allows the default scan to show multiple nested alternatives.
A value of `0` is false in `#if FEATURE` and still present for `#ifdef FEATURE`.

Each file receives the same initial definitions. Local `#define` and
`#undef` affect that file alone. Use your compiler's preprocessor first if
you need macro state shared through includes or macro-generated declarations.
See [preprocessing scope](configuration.md#preprocessing-scope).

## Render a set of strings

Use a mapping of logical paths to C text for editors and other in-memory
inputs. Supply both sources and headers so c2puml can resolve includes and
identify public functions. Selecting a source root keeps the headers
available for [dependency resolution](configuration.md#select-files-and-includes).

```python
from c2puml import Project

sources = {
    "include/api.h": "void Api_Init(void);",
    "src/api.c": (
        '#include "api.h"\n'
        "static void helper(void) {}\n"
        "void Api_Init(void) { helper(); }"
    ),
}
project = Project.load(roots="api.c")
result = project.render_sources(sources)

assert result.model.files["api.c"].includes == {"api.h"}
assert result.single() == result.diagrams["api.puml"]
assert "+ void Api_Init()" in result.single()
assert "- static void helper()" in result.single()
```

- `result.model` holds the transformed declarations. File keys are unique
  basenames. File filters apply before duplicate detection. In the development
  version, edits to `project.config.file_filters` take effect on the next
  parse. Reparse to restore files excluded from a saved model.
- `result.diagrams` maps relative output names to PlantUML strings. Use
  `result.single()` when you expect exactly one diagram. It raises
  `ValueError` for zero or multiple diagrams.
- `render_sources` ignores configured source directories, reads any required
  template files and writes nothing. Reuse a `Project` to keep compiled
  inline templates across calls. Each run uses fresh input, current variables
  and the latest contents of file templates and partials.

## Trace a type dependency

Read `uses` to inspect the type dependencies inferred from declarations.
A type rename updates references in the model. A relationship format
hook changes how the diagram displays those references.

```python
from c2puml import Config, Project

config = Config(
    transformations={"rename": {"enums": {"^Api_": ""}}},
    render={
        "roots": ["*.h"],
        "kinds": ["struct", "enum"],
        "relationships": ["uses"],
        "format": {"relationship": "{{ edge.source }} --> {{ edge.target }}"},
    },
)
header = """
typedef enum { STOP, RUN } Api_Mode;
typedef struct { Api_Mode mode; } State;
"""
project = Project(config)
result = project.render_sources({"types.h": header})
state = result.model.files["types.h"].structs["State"]
assert state.fields[0].type == "Mode"
assert state.uses == ["Mode"]
assert "TYPEDEF_STATE --> TYPEDEF_MODE" in result.single()

# The same rules and format follow a change in the field type.
edited = header.replace("Api_Mode mode", "int mode")
updated = project.render_sources({"types.h": edited})
assert updated.model.files["types.h"].structs["State"].uses == []
assert "TYPEDEF_STATE --> TYPEDEF_MODE" not in updated.single()
```

## Run a project

Use `sources` to select directories and `roots` to choose which files to
diagram. The default roots are C implementation files. Pass `roots="*.h"`
for one diagram per header, or supply a list of patterns. The other
selected files still contribute to type and include resolution.

| Task | Call from your project directory |
| --- | --- |
| Diagram all headers | `Project.load(sources=["src", "include"], roots="*.h").run()` |
| Select a saved profile | `Project.load("c2puml.yaml", profile="api").run()` |
| Preview one build without writing files | `Project.load(sources="src", defines={"TRACE": 1}).run()` |
| Save only the diagrams | `Project.load(sources="src", output="diagrams").run(write=True, diagrams_only=True)` |

In scripts that may start worker processes, place the call inside an
`if __name__ == "__main__":` guard.

### Apply a separate transformation file

Pass `transformations="rules.yaml"` to apply a separate YAML or JSON
[rules file](configuration.md#ordered-transformations) with or without a
project configuration. This option is available from version 2026.3.0.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as directory:
    rules = Path(directory) / "rules.yaml"
    rules.write_text(
        "transformations:\n  rename:\n    functions: {'^Api_': ''}\n",
        encoding="utf-8",
    )
    project = Project.load(roots="*.h", transformations=rules)
    result = project.render_sources({"api.h": "void Api_Init(void);"})
    assert result.model.files["api.h"].functions[0].name == "Init"
    assert "+ void Init()" in result.single()
```

The configuration and active profile's transformation stages run first.
Each subsequent stage receives the previous stage's output. Inspect
`result.model` to see the transformed names and `result.diagrams` to get
the PlantUML text.

### Load settings

`Project.load()` uses only the arguments supplied to it. Pass a configuration
path explicitly to load a file. The CLI also supports
[automatic discovery](configuration.md#configuration-files-and-paths).
Inspect the resolved settings on `project.config`. Both `Project.load(path)`
and `Project(Config.load(path))` protect the loaded configuration files,
including inherited files and fragments, from output writes. Rebuilding
a configuration from `to_dict()` keeps settings only.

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
For fresh builds, an existing path such as `./api.h` or `src/api.h` under a source folder
must select that file. Use a bare name such as `api.h` to match by basename.
Worker processes apply to [large on-disk inputs](configuration.md#large-projects).
Automatic mode stays serial in interactive sessions, nested workers and
multithreaded hosts. In-memory inputs stay in the calling process.

### Save and reuse a model

The default `run()` returns the result in memory. Use `write=True` to
save the model and diagrams. To change only the roots or presentation,
read the saved model with `run("generate")` and use the same output directory.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as directory:
    source = Path(directory)
    (source / "api.h").write_text("void init(void);", encoding="utf-8")
    (source / "api.c").write_text('#include "api.h"\nvoid init(void) {}', encoding="utf-8")
    output = source / "diagrams"
    Project.load(sources=source, output=output).run(write=True)

    headers = Project.load(output=output, roots="*.h")
    assert "+ void init()" in headers.run("generate").single()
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

In the development version, a transformed snapshot records `raw_sha256`
for the exact raw JSON bytes, including formatting. When both files exist
and the transformed one is at least as new, `generate` rejects a mismatched
pair. A strictly newer raw file still selects the parse-only view. A single
saved file works offline. This check does not track source or rule changes.
Run `transform` after editing rules and a full build after editing C inputs.

For a build gate, `project.run("check", diagrams_only=True)` requires every
configured source directory and root selector, renders the diagrams and
checks paths and write permissions without creating files. For comparison
in a read-only checkout, pass `check_writable=False` to `run("check", ...)`.
Call `result.outdated_diagrams`
with the output directory to compare the expected files. An empty mapping
means all expected diagrams match. See the [CI guide](ci.md).

Each write checks destinations and stages a batch before replacing files.
Unchanged diagrams keep their timestamps. Each replacement is atomic. If
a replacement fails or you interrupt a batch, the writer attempts to
restore every changed file. If recovery fails, the error identifies the
remaining backups for manual recovery. A process or machine failure can
interrupt a multi-file update. Unrelated files stay in place.

## Work with individual stages

To collect declarations without rendering, use `Parser`. Both `parse_model`
and `parse_sources` apply build definitions and file filters, resolve types
across the project and run consistency checks. They keep the original C names.

```python
from c2puml import Config, ModelVerifier, Parser

config = Config(defines={"FEATURE": 1})
model = Parser().parse_sources(
    {
        "include/api.h": "#if FEATURE\nvoid start(void);\n#endif",
        "src/api.c": '#include "api.h"\nvoid start(void) {}',
    },
    config=config,
)
valid, issues = ModelVerifier().verify_model(model)
assert valid, issues
assert model.files["api.h"].functions[0].is_declaration
assert model.files["api.c"].includes == {"api.h"}
```

To reuse a parsed model for several independent views, copy it before each
transformation. `transform_model` **edits its argument in place**.

```python
from copy import deepcopy

from c2puml import Config, Generator, Parser, Transformer

raw = Parser().parse_sources({"api.h": "void Api_Init(void);"})
options = Config(
    transformations={"rename": {"functions": {"^Api_": ""}}},
    render={"roots": ["api.h"]},
)
view = Transformer().transform_model(deepcopy(raw), options)
outputs = Generator(options).render_project(view)
assert "Init(" in outputs["api.puml"]
assert any(f.name == "Api_Init" for f in raw.files["api.h"].functions)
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
- `Parser.parse()` and `Transformer.transform()` reject outputs that alias
  loaded configuration files. Parsing also protects the C files it reads.
  Omit `output_file` to transform a saved model in place.
- `model.save("review.json", indent=2)` and `ProjectModel.load("review.json")`
  round-trip the model. `model.to_bytes()` returns compact UTF-8 JSON.
  Saving stages one file in the destination directory, which must be
  writable. Replacement follows symlinks and preserves permission bits.
  Other hard links keep the old contents. Ownership and ACLs may change.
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

With multiple configured folders, a regular build can log a warning and
continue with valid folders. Use `run("check")` to require all of them.
The development version also requires every explicit `Project.load(sources=...)`
directory when building or parsing. Rendering in-memory sources and reading
saved models do not require those directories. The CLI checks directories
explicitly passed with `-s` even for `transform` and `generate`. Omit `-s`
to use a snapshot offline. Neither command reparses C files.

## C parser

Use `CParser` to inspect a single C file. The order of operators around the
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
| `typedef void ISR(void); extern ISR tick;` | Function declared through a type defined earlier in the same file |
| `typedef void ISR(void); extern ISR *vector;` | Object holding a pointer to that function type |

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

For `typedef struct Node Node;` followed by `struct Node { Node *next; };`,
the diagram shows a single `Node` with a self-reference. The model retains
the typedef. A combined diagram keeps it separate if some selected sources
see only the opaque type or complete it differently.

When a tag and a distinct typedef share a name, the model keeps
both. For example, `struct Node { int raw; };` and
`typedef struct { float value; } Node;` use keys `struct Node` and `Node`.
The optional JSON field `is_anonymous_typedef` marks the second record.
Reparse older inputs to recover any declaration missing from saved JSON.

When several files define the same tag, a local definition wins. Otherwise
the parser follows the includes in the model. It omits ambiguous links
when multiple definitions are reachable. If consumers complete a shared header's
opaque tag differently, the model leaves that link unresolved. Individual
diagrams can show the completion selected by their includes. A combined
view omits the edge when both definitions are present.

For a callback such as `typedef void (*Action)(struct Action *);`, define
or forward-declare `struct Action` first. With the definition in scope,
the diagram links the callback to the tag. A field of type `Action` links
to the callback. Reparse the C source if older JSON has only one ambiguous
`uses` entry for both types.

Parameter names do not create type links. For example, after
`typedef int Status;`, a callback taking `int Status` has no dependency
on the typedef. A callback taking `Status code` does.

In array bounds, the resolver checks values declared in the file or its
transitive includes, then earlier sibling headers supplied by its consumers.
With `enum { State = 3 };`,
`int slots[State]` creates no link to `struct State`. An explicit
`sizeof(struct State)` still links to the tag.

Include dependencies directly when possible. The optional JSON field
`include_order` records first occurrences of active includes when there
are multiple paths. Older models without it cannot establish sibling order.
A shared header has one model. If a name denotes a value in one consumer
and a typedef in another, the resolver preserves the spelling and omits
the ambiguous ordinary link. Select one consumer **before parsing** with
`file_filters`. Setting `render.roots` alone only selects output.

```python
from c2puml import Config, Project

sources = {
    "type.c": '#include "types.h"\n#include "shared.h"',
    "value.c": '#include "values.h"\n#include "shared.h"',
    "types.h": "typedef int State;",
    "values.h": "enum { State = 3 };",
    "shared.h": "typedef int Row[sizeof(State)];",
}
config = Config(file_filters={"include": [r"^type\.c$", r"\.h$"]}, include_depth=1)
diagram = Project(config).render_sources(sources).single()
assert "TYPEDEF_ROW ..> TYPEDEF_STATE" in diagram
```

### Limits

The parser recovers recognizable declarations from incomplete input.
In development builds, a Git conflict opener at the start of an active logical line
stops generation so the diagram cannot combine both alternatives.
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
