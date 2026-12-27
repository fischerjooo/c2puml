# Configuration and CLI

[CI guide](ci.md) · [Python API](specification.md) · [Templates and formatting](puml_template.md) · [Example gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

**Start with one header** to preview a public API. The first examples
run directly on C files in an empty directory after installing `c2puml`.
Add YAML when you want to reuse settings. You can keep transformation
rules in a separate file and use the built-in layout throughout.

| Task | Where to start |
| --- | --- |
| Preview a single file | [Header roots](#start-a-diagram-at-a-header) or [stdin](#pipe-one-file) |
| Check for stale documentation | [CI checks and JSON reports](ci.md#read-a-check-report) |
| Save diagrams and reuse a model | [Commands](#choose-a-command) |
| Share one setup across teams | [Paths](#configuration-files-and-paths) and [profiles](#share-settings-and-select-a-profile) |
| Reduce a large tree to one module | [File and include filters](#select-files-and-includes) and [parallel parsing](#large-projects) |
| Filter or rename C symbols | [Optional rules file](#ordered-transformations) |
| Select a build | [Build profiles](#build-profiles) |

## Start a diagram at a header

Create these two files. The header declares a public operation and an optional
diagnostic function. The implementation uses a private helper.

**`include/pump.h`**

```c
void Pump_SetSpeed(unsigned int rpm);
#if TRACE
void Pump_Trace(void);
#endif
```

**`src/pump.c`**

```c
#include "pump.h"

static unsigned int speed;
static unsigned int clamp(unsigned int rpm) {
    return rpm > 3000 ? 3000 : rpm;
}
void Pump_SetSpeed(unsigned int rpm) {
    speed = clamp(rpm);
}
#if TRACE
void Pump_Trace(void) { /* send speed to the diagnostic port */ }
#endif
```

Preview the header with tracing disabled. `--stdout` prints one diagram
and writes no files.

```sh
c2puml --root include/pump.h -DTRACE=0 --stdout
```

The operation appears as a public member. `clamp` belongs to the source file.

```plantuml
+ void Pump_SetSpeed(unsigned int rpm)
```

To see the implementation and its header together, pass both source
directories. The second command writes `diagrams/pump.puml` and two JSON
models. The third uses those models to preview the header without parsing again.

```sh
c2puml check -s src -s include -DTRACE=0
c2puml -s src -s include -DTRACE=0 -o diagrams
c2puml generate -o diagrams --root pump.h --stdout
```

| Input | How c2puml resolves it |
| --- | --- |
| `--root include/pump.h` alone | With no configuration or `-s`, use an existing file. Its parent directory becomes a source folder. |
| `-s include --root pump.h` | Match the basename or a path relative to the source folder. Other files stay available for type links and includes. |
| `-s include --root '*.h'` | Match a case-sensitive glob. Quote it so your shell passes the pattern through. |
| `-s src -s include --root pump.c --root pump.h` | Both roots share the stem `pump`. Choose distinct filenames or combine them into a project view. |

Each explicit `--root` selector must match after filtering and renaming.
The CLI replaces the profile's roots for this run and draws overlapping
matches once. In Python, use `Project.load(sources=["src", "include"], roots="pump.h")`.

To keep both outputs, set `filename: "{{ root.name }}.puml"` under
`render`. That produces `pump.c.puml` and `pump.h.puml`. For one combined
diagram, set `scope: project` instead.

## Pipe one file

```sh
c2puml --stdin pump.h -DTRACE < include/pump.h
```

The logical filename `pump.h` selects header declarations. With `-DTRACE`,
the diagram also contains `+ void Pump_Trace()`. Use a `.c` name to show
definitions. The CLI reads one stream and sends the diagram to stdout and
errors to stderr. The selected configuration still applies, including any
`render.roots`. Use directory inputs to resolve included files.

## Choose a command

To save a starting configuration and editable Jinja layout, run the following
in the two-file example. Choose unused filenames because `init` never
overwrites an existing configuration or template.

```sh
c2puml init -c local.yaml -s src -s include -o diagrams --template layout.j2
c2puml -c local.yaml --list-profiles
c2puml -c local.yaml --profile api --print-config
c2puml -c local.yaml check --profile api
c2puml -c local.yaml --profile api
```

`init` defaults to `c2puml.yaml`. Use `-c project.json` for JSON. Its
`api` profile selects public operations while keeping the configured roots.
Pass `--root '*.h'` at initialization to start from headers by default.

| Command | What it reads | What it writes |
| --- | --- | --- |
| `c2puml` | Selected files and configuration | Both JSON models and all matching diagrams |
| `c2puml check` | Same inputs, checks all source directories and validates output paths | A summary and planned filenames on stdout |
| `c2puml parse` | Source files, filters and build definitions | Raw `model.json` |
| `c2puml transform` | Raw model and rules | `model_transformed.json` |
| `c2puml generate` | Most recently modified model, preferring the transformed model on a tie | Diagrams only |

`check` requires all source folders and every configured `render.roots` pattern
to match. Regular builds still allow optional patterns in configuration.
Explicit `--root` arguments always have to match. Add `--up-to-date` to
compare the expected diagram files and `--json` for machine-readable output.
See the [CI guide](ci.md) for examples and exit codes.

**After a change**, keep the output directory fixed and pick the shortest
run that can see the change.

- **Layout, roots or include settings** — run `generate`. Specifying roots
  or include options in the CLI, configuration or profile rebuilds the
  include graph. Otherwise the saved relationships carry over.
- **Rename or removal rules** — run `transform`, then `generate`. A render
  never reapplies transformation rules.
- **Sources, file filters or build flags** — run the full pipeline. A saved
  model cannot recover excluded declarations.

Use `--stdout` on a full run or `generate` for a single diagram. Use
`--diagrams-only` on a full run to leave any existing models untouched.
`--print-config` shows merged settings as JSON even before the template
file exists. `--var team=Firmware` sets `variables.team` to a string.
Repeat `--var` for more values. Use `-v` for diagnostic logs.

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
project_name: Pump controller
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

The base view starts at `pump.c`. The `api` profile writes
`diagrams/api/pump.puml` from `pump.h`. The
[controller example](../examples/controller/c2puml.yaml) adds an architecture
view over the same files.

Settings apply in this order.

1. Load `extends` parents in list order, then the current file. A single
   filename works too.
2. With `-c DIRECTORY`, merge JSON and YAML files in filename order, such
   as `10-base.yaml` followed by `20-team.json`.
3. Apply the selected profile, then CLI overrides.

Mappings merge recursively. Later scalar values and lists replace earlier
ones. A profile can replace an inherited `render.template` with `render.inline`
or vice versa. Setting both in one layer, duplicate keys within a mapping
and circular inheritance produce errors.

## Select files and includes

Use a **file filter** to skip reading files, a **root** to select the subject
of each diagram, and an **include filter** to control which dependencies
appear around that subject.

**`module.yaml`**

```yaml
extends: base.yaml
recursive_search: true
file_filters:
  include: ['\.(c|h)$']
  exclude: ['^generated/', '_test\.c$']
render:
  roots: ['pump.c']
include_depth: 1
file_specific:
  pump.c:
    include_depth: 2
    include_filter: ['^drivers/', '^pump\.h$']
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
| `file_specific` | An exact relative path wins over a basename. The root's `include_filter` regular expressions match included filenames or include paths throughout traversal. |
| `include_filter_local_only` | When true, adds the root's matching `.h` filename to the allowed include patterns. |
| `always_show_includes` | When true, filtered headers in the model remain visible as empty placeholders. Use `convert_empty_class_to_artifact: true` for a compact symbol. |

## Ordered transformations

Build a public API from the header above. Keep the driver's operations,
remove tracing and strip the library prefix. You can put these stages
directly in your configuration or profile. From version 2026.3.0 you can
also save them in a separate rules file and use `--transform` with C files alone.

**`rules.yaml`**

```yaml
transformations_01_select:
  file_selection: ['^pump\.h$']
  keep:
    functions: ['^Pump_']
  remove:
    functions: ['_Trace$']

transformations_02_label:
  file_selection: ['^pump\.h$']
  rename:
    functions: {'^Pump_': ''}
```

```sh
c2puml --root include/pump.h --transform rules.yaml -DTRACE --stdout
```

The first stage removes `Pump_Trace` even though the build enables tracing.
The second stage renames `Pump_SetSpeed` to `SetSpeed` in the model. The
return type and the `rpm` parameter still come from the C declaration.

```plantuml
+ void SetSpeed(unsigned int rpm)
```

Add `void Pump_Stop(void);` to `include/pump.h` and rerun the same command.
The new operation appears as `+ void Stop()` without any changes to the rules.
Use the [format hooks](puml_template.md#format-a-header-api) to change how
the signature reads while keeping the transformed names in the model.

To reuse the rules alongside the project settings and check the same
view in CI, run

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
- Categories are `functions`, `globals`, `macros`, `includes`, `typedef`,
  `structs`, `unions` and `enums`. Macro rules match the identifier.
  `rename.files` changes logical filenames and includes while preserving
  the original files. Use `file_filters` to exclude a file completely.

## Build profiles

The following profile enables the diagnostic branch in both files.

**`build.yaml`**

```yaml
extends: base.yaml
defines: {VERSION: 3}
profiles:
  trace:
    output_dir: diagrams/trace
    defines: {TRACE: true}
```

```sh
c2puml -c build.yaml --profile trace --root pump.h --stdout
c2puml -c build.yaml check -DTRACE -DVERSION=5
```

| Setting | `#if TRACE` | `#ifdef TRACE` |
| --- | --- | --- |
| `defines: {}` with no inherited macros | Inactive | Inactive |
| `defines: {TRACE: false}` | Inactive | Active |
| `defines: {TRACE: true}` or `-DTRACE` | Active | Active |

Omitting `defines` preserves the legacy overview of nested alternatives.
The scanner selects a top-level branch, including `#elif` and `#else`,
and tracks local definitions in active branches. Under a visible outer
guard it can display declarations from multiple nested alternatives.
For a specific build, use `defines: {}` to evaluate every level. CLI definitions override configured
values and also enable branch selection. Values can be integers, strings or
booleans. Leave the key out of the base settings to test its presence.

Each file starts with a fresh macro table. Active `#define` and `#undef`
directives take effect in source order. Includes do not import macro state.
Unknown identifiers evaluate to zero. Conditions accept integer literals,
object-like macro expansion, `defined`, parentheses, arithmetic, bitwise
operators, shifts, comparisons, logical operators and `?:`. The evaluator
uses 64-bit signed and unsigned integers with C precedence and short-circuiting.

Unsupported expressions include character literals, casts, function-like
macro calls and recursive expansion. Invalid conditions and active `#error`
directives report the source location. Expansion depth and expression size
are bounded.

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
c2puml -c views.yaml -j auto --root pump.h -o diagrams/review
c2puml -c views.yaml generate -o diagrams/review --root pump.c --stdout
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

## Format the output

Set `hide_macro_values: true` to hide object-like macro values. A positive
`max_function_signature_chars` shortens default signatures at parameter
boundaries. The default `0` keeps all parameters. Negative limits are invalid. Continue to
[Templates and formatting](puml_template.md) to customize signatures or
replace the entire diagram layout.
