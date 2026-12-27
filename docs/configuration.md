# Configuration and CLI

For a first diagram, run `c2puml -s src -o diagrams` in the project directory.
For repeatable runs, create a configuration and preview it before writing output.

```sh
c2puml init -s src -o diagrams
c2puml --print-config
c2puml check --profile api
c2puml --profile api
```

`init` creates `c2puml.yaml` with a default view and an `api` profile. Add
`--template layout.puml.j2` to create and link an editable layout. Both paths
must be new. Use `-c project.json` to create JSON instead.

## Start a diagram at a header

```sh
c2puml --root include/motor.h --stdout
c2puml check -s src -s include --root motor.h --root brake.h
c2puml -s include --root '*.h' -o diagrams --diagrams-only
c2puml init -s include --root '*.h'
```

Without a configuration or `-s`, supply an existing file path. Its parent
directory becomes a source folder, so nearby headers can supply declarations
to the diagram. Use `-s` for dependencies outside that directory. To keep
the root selection in a new configuration, pass `--root` to `init`.

With source folders, select a filename, a path inside a source folder or a
case-sensitive glob relative to a source folder. Quote globs so the shell
passes them through. Repeat `--root` to select more files. These choices
replace the profile’s `render.roots` for this invocation. Each explicit
selector must match a file after filtering and renaming. Overlapping
selectors produce one diagram per matching file. To diagram both `motor.c`
and `motor.h`, avoid a filename collision by setting
`render.filename` to `"{{ root.name }}.puml"` or combine them with
`render.scope: project`.

In Python, pass `roots="motor.h"` or `roots=["motor.h", "brake.h"]`
to `Project.load()`. The same selectors work with `render_sources()`.
The project keeps other files available for resolving includes. Use
`file_filters` to limit the files parsed.

## Large projects

The default `jobs: auto` chooses between serial parsing and up to four
worker processes. It counts files after filtering and samples sizes in
groups of up to 512 paths. A group needs at least 64 files and an estimated
192 KiB of input to start workers. Each sampled file contributes at most
8 KiB to the estimate. One very large file cannot be split across workers.
If the first group contains only tiny files, later groups still get checked.

Use `-j 1` for serial parsing or `-j 4` to request up to four workers
regardless of input size. Use `--jobs auto` to override a fixed limit in
a profile. Pass `--verbose` to see when the parser starts a pool.

```sh
c2puml -s src -s include -j 4 --root motor.h -o diagrams
c2puml generate -o diagrams --root brake.h --stdout
```

The first command stores the project models and writes the motor diagram.
The second changes the root and uses the saved model without parsing again.
Keep the same configuration to reuse any custom include filters or depth.

- Use `file_filters` to exclude generated or third-party files before they
  are read. Root selection limits the diagrams, so other selected files
  can still supply types and includes.
- Use `--diagrams-only` if you do not need the JSON models. Use `--stdout`
  to print a single diagram without writing any files.
- Worker counts are limited by the available CPUs. The parser submits
  bounded batches and assembles results in discovery order. More workers
  can increase peak memory usage.
- If the operating system prevents worker startup or the pool breaks,
  parsing resumes serially at the first outstanding file. Source errors
  still report the failing path.

## Pipe one file

```sh
c2puml --stdin motor.h < include/motor.h
c2puml --stdin motor.c -DTRACE --profile debug < src/motor.c > motor.puml
```

`--stdin NAME` uses the logical filename to decide whether to show
declarations or implementations. It reads one text stream, prints a single
diagram to stdout and sends errors to stderr. It uses the selected project
settings, including explicit root patterns. No source directory is required.
The second example assumes a `debug` profile. Use directory inputs for
diagrams that also need the contents of included files.

## Choose a command

| Command | Inputs and results |
| --- | --- |
| `c2puml` | Parse C, apply transformations and write both JSON models and the diagrams. |
| `c2puml check` | Run the pipeline in memory and list the planned diagrams. Report all missing source directories and fail if no diagrams match. |
| `c2puml parse` | Write the raw model, by default `model.json`. |
| `c2puml transform` | Read the raw model and write `model_transformed.json`. |
| `c2puml generate` | Render the most recently modified model in the output directory. The transformed model wins a tie. |

Use `--list-profiles` to see the profile names after inheritance. Use
`--diagrams-only` for a full run that leaves JSON models untouched. Use
`--var team=Firmware` to set the string `variables.team` for one run. Repeat
`--var` for additional values.

Use `--print-config` to inspect merged settings as JSON before the template
file exists. Use `--stdout` on a full run or `generate` to preview exactly one
diagram without writing files. Set `render.roots` to one file or use
`render.scope: project` to combine roots. Add `-v` for detailed logs.

When iterating on a layout, reuse the saved model with `generate`. To switch
roots on a saved model, run `c2puml generate --root motor.h --stdout`. The
command recalculates the include graph when the CLI, configuration or
profile supplies roots or include settings. It preserves saved names and
leaves both JSON files untouched. Without those settings it keeps the saved
relationships. After editing transformations, run `transform` and then
`generate`. After changing sources, file filters or build definitions, run
the full pipeline. Keep the same output directory across stages.

## Configuration files and paths

Pass a file or directory with `-c`. Without it, the CLI looks in the working
directory for `c2puml.yaml`, `c2puml.yml`, `c2puml.json` and `config.json`, in
that order. A positional path such as `c2puml project.yaml check` also works.

| Relative path | Resolved from |
| --- | --- |
| `-s`, `-o`, `--template` and `-c` | Working directory, including during `init` |
| `source_folders` and `output_dir` in a YAML entry file | Directory containing the entry file |
| `source_folders` and `output_dir` in JSON or a directory of fragments | Working directory |
| `render.template` | Directory containing the entry file, or the selected fragment directory |
| Each `extends` entry | Directory containing the file that declares it |

The entry file determines how inherited source, output and template paths
resolve. Repeating `-s` replaces `source_folders` with all the specified
directories. `-o` overrides `output_dir` (default `./output`). `--template`
overrides both `render.template` and `render.inline` for that run.

Set `model_output_path` and `model_transformed_output_path` to two distinct
`.json` paths relative to `output_dir`. A path can include folders, for
example `models/raw.json`. Use forward slashes and avoid `..` components. Give each profile its own output directory to keep its models
and diagrams together.

## Share settings and select a profile

Save shared settings in `base.yaml` alongside the project configuration.

```yaml
source_folders: [src, include]
output_dir: diagrams/detail
include_depth: 2
render:
  sections: [macros, globals, functions]
```

In `c2puml.yaml`, inherit the base and add a view for header declarations.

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

Run `c2puml check` for the base view or `c2puml check --profile api` for the
header view. The [controller example](../examples/controller/c2puml.yaml)
includes an API view and a project-wide architecture view.

The loader merges mappings recursively. Later lists and scalar values replace
earlier values. A profile can replace an inherited `render.template` with
`render.inline` or the reverse. Defining both in one layer is an error.
Duplicate keys within one mapping and circular inheritance
produce errors. Settings apply in this order.

1. Load each `extends` parent in list order, then the current file. A single
   filename also works.
2. For `-c DIRECTORY`, merge the directory's JSON and YAML files in filename
   order, for example `10-base.yaml` then `20-team.json`.
3. Apply the one profile selected by `--profile`, then CLI overrides.

## Select files and includes

```yaml
source_folders: [src]
recursive_search: true
file_filters:
  include: ['\.(c|h)$']
  exclude: ['^generated/', '_test\.c$']
render:
  roots: ['app/*.c']
include_depth: 1
file_specific:
  app/main.c:
    include_depth: 2
    include_filter: ['^drivers/', '^main\.h$']
always_show_includes: true
```

- `file_filters` controls which files enter the model. Patterns are Python
  regular expressions searched against the basename and the path relative to
  each source folder, using `/` separators. An empty include list admits all
  candidates. Exclusions win. Each selected file needs a unique basename.
  Set `recursive_search: false` to skip subdirectories.
- `render.roots` uses case-sensitive **glob** patterns on those names and
  paths after renaming. The default `["*.c"]` makes one diagram per C source.
  Keep headers in the model so the diagrams can show their contents.
- `include_depth` defaults to `1` for direct includes. Set it to `0` for just
  the root. `file_specific` uses an exact relative path first, then a basename.
  Its `include_filter` regular expressions match the included filename or
  include path throughout that root's traversal.
- `include_filter_local_only: true` adds the root's matching `.h` name to the
  allowed patterns. `always_show_includes: true` keeps filtered headers that
  exist in the model as placeholders without expanding them. Set
  `convert_empty_class_to_artifact: true` to draw placeholders as artifacts.

## Ordered transformations

The `transformations` stage runs first, followed by `transformations_*` keys
in alphabetical order. Zero-pad numbers so `02` sorts before `10`. Each stage
sees the previous stage's results.

```yaml
transformations_01_select:
  file_selection: ['^api/']
  keep:
    functions: ['^Pump_']
  remove:
    functions: ['_debug$']
    macros: ['^INTERNAL_']
  rename:
    functions: {'^Pump_(.*)$': 'public_\1'}
    typedef: {'^pump_id_t$': 'PumpId'}

transformations_02_label:
  file_selection: ['^api/']
  rename:
    functions: {'^public_': ''}
```

In `api/pump.h`, `Pump_start` becomes `public_start` and then `start`.
`Pump_start_debug` is removed before renaming. An omitted or empty
`file_selection` targets every file.

- `keep` and `remove` test the original name within that stage. An omitted
  category keeps everything. An empty `keep` list drops that entire category.
  Removal wins over retention.
- `rename` uses the first regex substitution that changes a name. Use single
  quotes in YAML for backreferences like `'\1'`. In JSON, write `"\\1"`.
  A rename that merges distinct declarations in the same file and category
  fails. A function prototype and its definition can share a name.
- Categories are `functions`, `globals`, `macros`, `includes`, `typedef`,
  `structs`, `unions` and `enums`. Macro rules match the identifier.
  `rename.files` changes logical names and include references while preserving
  the original source files. Use `file_filters` to exclude files.

## Build profiles

Choose branches at parse time with a `defines` mapping. In this example,
`#if TRACE` selects the diagnostic branch only in the `trace` profile.

```yaml
source_folders: [src]
defines: {VERSION: 3, TRACE: false}
profiles:
  trace:
    output_dir: output/trace
    defines: {TRACE: true}
```

Omitting `defines` uses the legacy preprocessor. Use `defines: {}` to enable
explicit branch selection without initial macros. Values can be integers,
strings or booleans. `false` defines a macro with value `0`, so `#ifdef TRACE`
still succeeds. To test presence, leave the name out of the base settings and
define it only in the profile that needs it.

CLI definitions override configured values. For example, run
`c2puml check -DTRACE -DVERSION=5` to set `TRACE` to one and `VERSION` to
five. This also activates build selection in a project without `defines`.

Each file starts with a fresh macro table. Active `#define` and `#undef`
directives take effect in source order. Included files do not import macro
state. Unknown identifiers evaluate to zero. Conditions accept integer
literals, object-like macro expansion, `defined`, parentheses, arithmetic,
bitwise operators, shifts, comparisons, logical operators and `?:`. The
evaluator uses 64-bit signed and unsigned integers with C operator precedence
and short-circuit evaluation.

Character literals, casts, function-like macro calls and recursive expansion
are unsupported in evaluated conditions. Invalid expressions and active
`#error` directives report the source location. The evaluator bounds expansion
depth and expression size.

## Format the output

Set `hide_macro_values: true` to hide object-like macro values. A positive
`max_function_signature_chars` shortens long default signatures at parameter
boundaries. The default `0` keeps all parameters. See
[Templates and formatting](puml_template.md) for section order, labels,
visibility, per-member formats, filenames and complete custom layouts.
