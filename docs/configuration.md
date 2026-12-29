# Configuration and CLI

[CI guide](ci.md) · [Python API](specification.md) · [Templates and formatting](puml_template.md) · [Example gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

Use `-s` to choose which directories to parse and `--root` to choose which
files to diagram. Supply `-D` to evaluate conditional compilation for a
specific build. These options work directly on C files. Save settings in
YAML or JSON to reuse them across runs.

| Task | Where to start |
| --- | --- |
| Preview a single file | [Header roots](#start-a-diagram-at-a-header) or [stdin](#pipe-one-file) |
| Select active declarations and includes | [Preprocessor definitions and build profiles](#build-profiles) |
| Save diagrams and reuse a model | [Commands](#choose-a-command) |
| Share one setup across teams | [Paths](#configuration-files-and-paths) and [profiles](#share-settings-and-select-a-profile) |
| Reduce a large tree to one module | [File and include filters](#select-files-and-includes) and [parallel parsing](#large-projects) |
| Filter or rename C symbols | [Optional rules file](#ordered-transformations) |
| Check for stale documentation | [CI checks and JSON reports](ci.md#read-a-check-report) |

## Start a diagram at a header

Use `--root` with an existing header path to preview its declarations.
`--stdout` requires exactly one diagram and writes no files.

```sh
c2puml --root include/api.h --stdout
```

With a source tree, pass the implementation and header directories together.
The default roots are `*.c`. Select `'*.h'` for one diagram per header.
Quote patterns so your shell passes them to c2puml.

```sh
c2puml check -s src -s include
c2puml -s src -s include -o diagrams
c2puml -s src -s include --root '*.h' -o diagrams/api --diagrams-only
```

| Input | How c2puml resolves it |
| --- | --- |
| `--root include/api.h` alone | With no configuration or `-s`, the file's parent directory becomes a source folder. |
| `-s include --root api.h` | Match the basename or a path relative to the source folder. Other files stay available for type links and includes. |
| `-s include --root '*.h'` | Match a case-sensitive glob. |
| `-s src -s include --root api.c --root api.h` | By default these outputs would share the same filename. Set `render.filename` to `"{{ root.name }}.puml"` to keep the C extensions, or use `render.scope: project` for one combined diagram. |

Explicit `--root` arguments replace the profile's roots for this run.
Every selector must match after filtering and renaming. Overlapping matches
appear once. With overlapping source folders, an existing file path uses
the first folder that selects it after recursion and file filters apply.
For a fresh build, `--root ./api.h` identifies an existing file in the
working directory. Use `--root api.h` to match by basename instead.

### Minimal inputs for the commands in this guide

Substitute your own paths and macro names, or save these files in an empty
project to run the commands as written.

**`include/api.h`**

```c
void Api_Init(void);
#if TRACE
void Api_Trace(void);
#endif
```

**`src/api.c`**

```c
#include "api.h"
void Api_Init(void) {}
#if TRACE
void Api_Trace(void) {}
#endif
```

## Pipe one file

Use `--stdin` to read one file from a pipeline. The logical filename
selects header declarations (`.h`) or implementation definitions (`.c`).
The CLI sends PlantUML to stdout and errors to stderr. In the development
version, redirected `--stdin` and `--stdout` diagrams use the same UTF-8
bytes as generated files, regardless of the console encoding.
For C input, use UTF-8 or include a byte-order mark with UTF-16 or UTF-32.

```sh
c2puml --stdin api.h -DTRACE < include/api.h
```

The selected configuration still applies, including any `render.roots`.
Use directory inputs to resolve included files.

## Build profiles

**Pass the macros that control your build** to select active declarations,
type members and includes before parsing. Repeat `-DNAME` or `-DNAME=VALUE`
for each definition. A bare `-DNAME` sets the value to `1`. The same C
files can produce different diagrams without edits to the source or layout.

```sh
c2puml --root include/api.h -DTRACE=0 --stdout
c2puml --root include/api.h -DTRACE=1 --stdout
```

`#if` tests a value. `#ifdef` and `defined(...)` test whether a name exists.
C directives can also start with `%:`. For example, `%:if TRACE` selects the
same branch as `#if TRACE`.
Setting a macro to zero still defines it.

| Initial definitions | `#if TRACE` | `#ifdef TRACE` | `#ifndef TRACE` |
| --- | --- | --- | --- |
| `defines: {}` with no inherited macros | Inactive | Inactive | Active |
| `defines: {TRACE: false}` or `-DTRACE=0` | Inactive | Active | Inactive |
| `defines: {TRACE: true}` or `-DTRACE` | Active | Active | Inactive |

Choose how c2puml evaluates conditional directives.

- **Explicit build.** Pass at least one `-D` or supply a `defines` mapping,
  even an empty one. c2puml evaluates nested conditions, including guards
  inside headers, and selects the active `#if`, `#elif` or `#else` branch.
  Unknown identifiers in integer expressions evaluate to zero.
- **Default overview.** With no definitions supplied, the scanner selects
  top-level branches and can keep multiple nested alternatives inside a
  visible guard. A top-level `#if FEATURE` with an unknown name can remain
  visible. In development builds, an active `#undef FEATURE` makes that
  test false until a new definition. Use an explicit build for a variant.

### Save and override definitions

Store shared definitions in the project configuration and add variant-specific
ones in a profile. Omit a macro from the base if a profile needs it to be
undefined. Mappings merge, so an empty profile mapping preserves inherited
definitions. CLI values take precedence over profile and base values.

**`build.yaml`**

```yaml
source_folders: [src, include]
output_dir: diagrams/default
defines: {}
profiles:
  debug:
    output_dir: diagrams/debug
    defines: {TRACE: true}
```

```sh
c2puml -c build.yaml
c2puml -c build.yaml --profile debug
c2puml -c build.yaml --profile debug -DTRACE=0 -DVERSION=5 --print-config
```

Use `--print-config` to inspect the effective settings before running.
See [Select a build in Python](specification.md#select-a-build) for the
equivalent library calls.

### Preprocessing scope

Each file starts with a fresh copy of the supplied definitions. Active
`#define` and `#undef` directives change that file's macro table in source
order. An `#include` records a dependency without importing the header's
macros. Supply shared feature flags explicitly, for example `-DENABLE=1`.
If targets use different values in a shared header, diagram each target
separately with its own definitions and source selection.

Use literal include paths with 2026.3.0. In the development version,
an explicit build also accepts an object-like include macro that expands
to one quoted or angle-bracketed header name. For example, this records
a dependency on `driver.h` when `FEATURE` is enabled.

```c
#define DRIVER "driver.h"
#if FEATURE
#include DRIVER
#endif
```

Aliases follow the definitions in effect at the include, up to 64 levels.
Explicit builds also recognize two-step stringification of a whole unquoted
path such as `-DCONFIG=board.h` with these definitions in the same file.
Object-like aliases can name either wrapper or the whole `STR(CONFIG)` call.

```c
#define STR(x) RAW(x)
#define RAW(x) #x
#include STR(CONFIG)
```

In development builds, an explicit profile warns when an active include
cannot be expanded. The diagram omits that dependency. For `#include DRIVER`,
set `defines: {DRIVER: '"driver.h"'}`. For unsupported function-like macros,
use a literal include path or preprocess with your compiler.
Use a whole header name. Macro substitution inside an angle-bracketed
replacement such as `#define DRIVER <NAME.h>` is unsupported when `NAME`
is itself a macro.

In development builds, explicit profiles expand object-like macros into
up to three declaration specifiers. Combine `const`, `volatile`, `restrict`,
`inline` (also `__inline` or `__inline__`) and `_Noreturn` with at most one
storage class (`extern` or `static`). For example, `#define LOCAL static inline`
keeps source helpers private. With `defines: {API: extern}`, source diagrams
omit `API int remote;` and retain initialized definitions. An empty annotation
such as `#define API` or `defines: {API: ""}` leaves the return type intact.

If a declaration such as `API Result (read)(void);` is ambiguous, supply
the export annotation from your build, for example `-DAPI=extern`.
This lets the parser distinguish the return type from the function name.

An explicit profile also unwraps simple return types such as `API(Node *) make(void);`
when the same file defines `#define API(T) T`. Start the wrapper on its
own line. The function name can follow on the next line.
Wrappers from other files or with extra attributes retain their spelling.

Integer macros also resolve in callback signatures and fields. Override
a guarded `#define STATUS int8_t` with `defines: {STATUS: "signed char"}`
or `-DSTATUS=int16_t`. Supply the type in every build that needs it across
files. Arbitrary typedef names remain opaque.

For register fields, `defines: {__IO: volatile}` turns `__IO uint32_t CTRL;` into
`volatile uint32_t CTRL;`. Lists such as `#define READ __IO const`
use the definitions active at each use, including local changes after `#undef`.
Each file starts with the configured definitions. Includes add dependencies
without importing macros. If a platform header supplies `__IO`, set it as
above and run separate profiles for targets with different definitions.

Definitions accept integers, strings and booleans. In explicit builds,
conditions support integer literals, object-like macro expansion, `defined`,
parentheses, arithmetic, bitwise operators, shifts, comparisons, logical
operators and `?:`. Evaluation uses 64-bit signed and unsigned integers with
C precedence and short-circuiting. Expansion depth and expression size are
bounded. Invalid conditions and active `#error` directives report the source
location. If a version check fails, verify the source and header match.
For a value supplied by a header, pass the same value in the build profile
(e.g. `defines: {API_VERSION: 3}`) and rerun `c2puml check`.

Development builds evaluate ordinary single ASCII characters such as
`'A' == 65`, simple C escapes and `\0`. For other character constants,
non-ASCII targets, casts or function-like calls, preprocess with your compiler.
Recursive expansion is unsupported.

### Inspect macro-generated functions

Macros can hide a declaration such as `DECLARE(int count;)` or a definition
such as `static TASK(Idle, argument) { ... }`. Development builds warn once
per file for each recognized form they skip. Other forms can go undetected.
A macro sharing a typedef name can make an argument look like a function
name. To expand wrappers, use your compiler with the same build flags.
This example uses GCC and Bash.

```bash
set -o pipefail
gcc -E -P -Iinclude -DFEATURE=1 src/main.c | c2puml --stdin main.c
```

Use original sources and headers for include diagrams and API visibility.
Expanded input folds header helpers into the source and can mark exported
functions private because their prototypes no longer belong to a header.
Use `gcc -MM` with the same flags to check project header dependencies. See [parser limits](specification.md#limits).

## Choose a command

Use `init` to save a starter configuration. Add `--template` if you also
want an editable Jinja layout. Choose unused filenames because `init`
never overwrites an existing configuration or template. Give `-o` a
directory path. It can be new, and the build creates it when writing outputs.

```sh
c2puml init -c local.yaml -s src -s include -o diagrams --template layout.j2
c2puml -c local.yaml --list-profiles
c2puml -c local.yaml --profile api --print-config
c2puml -c local.yaml check --profile api
c2puml -c local.yaml --profile api
```

`init` defaults to `c2puml.yaml`. Use `-c project.json` for JSON. Its
`api` profile selects public operations while keeping the configured roots.
Use `-s` for an existing directory and `--root` to select files within it.
For one header, run `c2puml init -s include --root api.h`. Use `--root '*.h'`
to start from all headers.

| Command | What it reads | What it writes |
| --- | --- | --- |
| `c2puml` | Selected files and configuration | Both JSON models and all matching diagrams |
| `c2puml check` | Same inputs, checks all source directories and validates output paths | A summary and planned filenames on stdout |
| `c2puml parse` | Source files, filters and build definitions | Raw `model.json` |
| `c2puml transform` | Raw model and rules | `model_transformed.json` |
| `c2puml generate` | Most recently modified model, preferring the transformed model on a tie | Diagrams only |

`check` requires every source directory and every configured `render.roots`
pattern to match. Regular builds can skip missing directories from configuration
with a warning. In the development version, every explicit `-s` directory
must exist for builds and parsing.
Explicit `--root` arguments always have to match. Add `--up-to-date` to
compare the expected diagram files and `--json` for machine-readable output.
See the [CI guide](ci.md) for examples and exit codes.

When restoring CI artifacts, keep both JSON files from the same build.
Include the c2puml version in cache keys. After a downgrade, rebuild from
source because older versions may reject newer model fields.
In the development version, `generate` checks the raw file against the
fingerprint in the transformed model when that model wins. A mismatch
stops generation, even on tied timestamps. Run `transform` if the raw
model is current, or rebuild if inputs changed. Legacy pairs warn and
keep the timestamp rule.

**After a change**, keep the output directory fixed and pick the shortest
run that can see the change.

- **Layout, roots or include settings** — run `generate`. Specifying roots
  or include options in the CLI, configuration or profile rebuilds the
  include graph. Otherwise the saved relationships carry over.
- **Rename or removal rules** — run `transform`, then `generate`. A render
  never reapplies transformation rules.
- **Project name** — in the development version, `generate` uses an explicit
  `project_name` without rewriting either model. Omit it to keep the saved
  name. Run `transform` to persist the name in the transformed model.
- **Sources, file filters or build flags** — run the full pipeline. A saved
  model cannot recover excluded declarations. In Python, use `Project.run()`
  to apply changed build flags.

For separate stages, use the `local.yaml` created above and the
[rules file](#ordered-transformations) below. Pass each override to the stage that applies it.
The development CLI rejects misplaced stage options. A single configuration
file can still supply settings for all stages.

```sh
c2puml parse -c local.yaml -DTRACE -j 2
c2puml transform -c local.yaml --transform rules.yaml
c2puml generate -c local.yaml --template layout.j2 --var team=Firmware
```

Use `--stdout` on a full run or `generate` for a single diagram. Use
`--diagrams-only` on a full run to leave any existing models untouched.
`--print-config` shows merged settings as JSON even before the template
file exists. `--var team=Firmware` sets `variables.team` to a string.
Repeat `--var` for more layout values. Use `-D` to change C preprocessing
and `-v` for diagnostic logs.

## Configuration files and paths

Pass a file or directory with `-c`. Without it, the CLI searches the working
directory for `c2puml.yaml`, `c2puml.yml`, `c2puml.json` and `config.json`,
in that order. A positional path such as `c2puml project.yaml check` also works.

| Relative path | Resolved from |
| --- | --- |
| `-c`, `-s`, `-o`, `--template`, `--transform` | Working directory |
| YAML `source_folders` and `output_dir` | Entry file's directory |
| JSON or fragment directory `source_folders` and `output_dir` | Working directory |
| `render.template` | Entry file's directory or the selected fragment directory |
| Each `extends` entry | Directory of the file that declares it |
| `render.filename`, `model_output_path`, `model_transformed_output_path` | `output_dir`, which defaults to `./output` |

The entry file determines how inherited source, output and template paths
resolve. Repeated `-s` arguments replace `source_folders` together. `-o`
overrides `output_dir` and `--template` overrides both layout options.
Names such as `render.template` refer to nested settings. In YAML, put
`template` inside the `render` mapping.
Use distinct relative `.json` paths for the models, such as `models/raw.json`
and `models/view.json`. Use forward slashes and avoid `..` components.

## Share settings and select a profile

Keep source discovery in one file. Give profiles separate output directories
so that one team's diagrams and saved models cannot replace another's.

**`base.yaml`**

```yaml
source_folders: [src, include]
output_dir: diagrams/detail
include_depth: 2
defines: {TRACE: false}
render:
  sections: [macros, globals, functions]
```

**`views.yaml`**

```yaml
extends: base.yaml
profiles:
  api:
    output_dir: diagrams/api
    include_depth: 0
    render:
      roots: ["*.h"]
      sections: [functions]
      visibility: public
```

```sh
c2puml -c views.yaml check
c2puml -c views.yaml --profile api
```

Profiles can change the diagram's subject, visibility, content and output
directory together. Here the default view starts at implementations and
follows includes. The `api` profile selects public functions in headers
and hides dependencies. See the [complete configuration](../examples/controller/c2puml.yaml)
for a project-wide dependency view.

Settings apply in this order.

1. Load `extends` parents in list order, then the current file. A single
   filename works too.
2. With `-c DIRECTORY`, merge JSON and YAML files in filename order, such
   as `10-base.yaml` followed by `20-team.json`.
3. Apply the selected profile, then CLI overrides.

Mappings merge recursively. Later scalar values and lists replace earlier
ones. A profile can replace an inherited `render.template` with `render.inline`
or vice versa. Setting both in one layer, duplicate keys within a mapping
and circular inheritance produce errors. For a duplicate YAML key, the
location points to the repeated key. In Python, catch `ConfigError` and
check `filename`, `lineno` and `colno`. Positions start at 1. Unavailable
fields are `None`. Duplicate JSON keys are rejected by name. Python's JSON
decoder supplies no line or column for duplicates.

## Select files and includes

Use a **file filter** to skip reading files, a **root** to select the subject
of each diagram, and an **include filter** to control which dependencies
appear around that subject.

c2puml links literal `#include "path/name.h"` and `#include <name.h>`
directives to selected files by basename. Add the header directory to
`source_folders` or pass it with `-s` to make the file available.
Diagram roots apply after parsing. To distinguish two files named `api.h`,
use their common parent as the source folder and exclude one relative path,
for example `file_filters: {exclude: ['^vendor/api[.]h$']}`.

Check that each active include refers to the selected copy. An excluded
header can still bind by basename to a different file. Development builds
warn when a quoted include resolves locally to a filtered file and the model
selects another copy. Compiler search paths are not inferred. Use separate builds
when two components require different copies.

Check every include pattern. Version 2026.3.0 can skip an invalid expression
when another one is valid. The development version rejects the whole list
and reports each invalid index, so a typo cannot silently drop a component.

**`module.yaml`**

```yaml
extends: base.yaml
recursive_search: true
file_filters:
  include: ['\.(c|h)$']
  exclude: ['^generated/', '_test\.c$']
render:
  roots: ['api.c']
include_depth: 1
file_specific:
  api.c:
    include_depth: 2
    include_filter: ['^drivers/', '^api\.h$']
always_show_includes: true
```

```sh
c2puml -c module.yaml --stdout
```

| Setting | Pattern and effect |
| --- | --- |
| `file_filters` | Python regular expressions search the basename and source-relative path, using `/`. An empty include list admits all candidates. Exclusions win. Each selected file needs a unique basename. |
| `recursive_search` | Defaults to `true`. Set `false` to skip subdirectories. |
| `render.roots` | Case-sensitive globs match a basename or source-relative path after renaming. The default `["*.c"]` selects implementations. |
| `include_depth` | `0` shows only the root. `1`, the default, adds direct includes. `2` also follows includes from those files. |
| `file_specific` | An exact relative path wins over a basename. Both `/` and `\` separate directories. Use one spelling per layer. `./main.c` targets only the top level, while `main.c` matches any directory. The root's `include_filter` regular expressions match included filenames or include paths throughout traversal. |
| `include_filter_local_only` | When true, adds the root's matching `.h` filename to the allowed include patterns. |
| `always_show_includes` | When true, filtered headers in the model remain visible as empty placeholders. Use `convert_empty_class_to_artifact: true` for a compact symbol. |

## Ordered transformations

Filter or rename declarations in the model without changing the source.
Use `keep` to select public names, `remove` to exclude matching exceptions,
and `rename` to drop common prefixes. A separate YAML or JSON file works
with C files alone from version 2026.3.0. You can also put the stages
directly in a project configuration or profile.

**`rules.yaml`**

```yaml
transformations_01_select:
  file_selection: ['^api\.h$']
  keep:
    functions: ['^Api_']
  remove:
    functions: ['_Trace$']

transformations_02_label:
  file_selection: ['^api\.h$']
  rename:
    functions: {'^Api_': ''}
```

```sh
c2puml --root include/api.h --transform rules.yaml -DTRACE --stdout
```

Selection runs before renaming. A matching declaration keeps its return
type and parameters. The built-in layout renders the resulting operation
as follows.

```plantuml
+ void Init()
```

Use [format hooks](puml_template.md#format-a-header-api) for presentation
changes that should leave the model intact. To apply the same rules to a
configured profile and validate it in CI, pass both files.

```sh
c2puml -c views.yaml --profile api --transform rules.yaml -DTRACE --stdout
c2puml check -c views.yaml --profile api --transform rules.yaml -DTRACE
```

Pass one YAML or JSON file to `--transform` (also spelled
`--transformations`). It accepts only `transformations` and named
`transformations_*` stages. Keep `extends`, `profiles` and `render` in
the project configuration. The CLI resolves the rules file from the
working directory, even when the configuration is in another folder.

The merged configuration and profile stages run first, followed by
the separate file's stages. In each group, `transformations` runs first,
then `transformations_*` in alphabetical order. Zero-pad numbers so
`02` sorts before `10`. Each stage sees the previous stage's results.

- An omitted or empty `file_selection` targets every file.
- `keep` and `remove` match names at the start of the stage. An omitted
  category keeps everything. An empty `keep` list drops that category.
  Removal wins over retention.
- `rename` uses the first regex substitution that changes a name. Use single
  quotes in YAML for backreferences like `'\1'`. In JSON, write `"\\1"`.
  Merging distinct declarations in the same file and category fails.
  A function prototype and its definition can share a name.
  In development builds, merging distinct typedef names in one translation unit or
  renaming distinct includes to one header also
  fails. Use `remove.includes` to drop unwanted dependencies explicitly.
  Renaming a qualified tag such as `struct X` to `Y` keeps `struct Y` in
  C type references and leaves a separate typedef named `X` alone.
- Categories are `functions`, `globals`, `macros`, `includes`, `typedef`,
  `structs`, `unions` and `enums`. Macro rules match the identifier.
  `rename.files` changes logical filenames and includes while preserving
  the original files. Use `file_filters` to exclude a file completely.

## Large projects

1. Limit `source_folders` and exclude generated or third-party files with
   `file_filters`. Selecting a root cuts rendering work, but the parser still
   needs the other selected files to resolve types and includes.
2. Use `--diagrams-only` to skip JSON writes, or save the models once and
   use `generate` while designing a template.
3. Start with `jobs: auto`. Use `-j 1` to limit memory, or `-j 4` to request
   up to four workers regardless of the input size. `--jobs auto` overrides
   a fixed profile limit. Add `--verbose` to see when a pool starts.

```sh
c2puml -c views.yaml -j auto --root api.h -o diagrams/review
c2puml -c views.yaml generate -o diagrams/review --root api.c --stdout
```

Automatic mode samples sizes after filtering in groups of up to 512 paths.
A group needs at least 64 files and an estimated 192 KiB of input to start
up to four workers. Each sampled file contributes at most 8 KiB. If the
first group contains tiny files, later groups still get checked.

The parser caps workers at the available CPUs, submits bounded batches and
assembles results in discovery order. A single file stays in one process.
Inside a daemonic process, even explicit worker requests run serially.
If worker startup fails or a pool breaks, parsing resumes serially at the
first outstanding file. Source errors still identify the failing path.

In development builds, successful folder parses report skipped includes
through the caller's `c2puml` logger in file discovery and source order.
Each file reports up to 50 locations, then one suppression notice. A failed
batch may stop before all warnings are delivered.

## Format the output

Set `hide_macro_values: true` to hide object-like macro values. A positive
`max_function_signature_chars` shortens default signatures at parameter
boundaries. The default `0` keeps all parameters. Negative limits are invalid. Continue to
[Templates and formatting](puml_template.md) to customize signatures or
replace the entire diagram layout.
