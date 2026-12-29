# Templates and formatting

[Configuration and CLI](configuration.md) · [Python API](specification.md) · [Example gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

The built-in layout renders declarations and dependencies extracted from C.
Use `render` settings to choose what appears in each diagram. A Jinja
template is optional. It can format a single signature or arrange the
entire graph without listing any C symbols by hand.

| What you want to change | Where to change it |
| --- | --- |
| Which conditional declarations are parsed | Set [build definitions](configuration.md#build-profiles) with `-D` or `defines` before parsing. |
| Which symbols the model contains and what they are called | Apply [transformation rules](configuration.md#ordered-transformations) to filter or rename symbols. |
| Which files, types, members and links the diagram shows | Set [content and order](#choose-content-and-order) under `render`. |
| How a signature or relationship reads | Override a [format hook](#customize-individual-lines) and keep the rest of the built-in layout. |
| How to group and connect the results | Use a [complete layout](#write-a-complete-layout) that iterates over `nodes` and `edges`. |

## Format a header API

To document public functions, select header roots and format the parameter
and return types. The following configuration works with headers under
`include/`. To try it in an empty directory, create this small header.

**`include/public.h`**

```c
int configure(unsigned int flags);
void reset(void);
```

Save the configuration next to the `include/` directory.

**`api.yaml`**

```yaml
source_folders: [include]
render:
  roots: ["*.h"]
  kinds: [header]
  filename: "api/{{ source_dir }}{{ stem }}.puml"
  sections: [functions]
  labels: {functions: Operations}
  member_order: source
  indent: "  "
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
```

Validate all roots, preview one header, then generate one file per header.

```sh
c2puml -c api.yaml check
c2puml -c api.yaml --root public.h --stdout
c2puml -c api.yaml
```

The `parameter` hook formats each argument. The `function` hook receives
the joined argument list and places the return type last. The result in
`output/api/public.puml` preserves declaration order and the original C names.

```plantuml
  -- Operations --
  + configure(flags: unsigned int) : int
  + reset() : void
```

To include the types declared by each header, add the relevant type kinds
to `kinds`. See the [rendered API example](../examples/controller/pump-api.svg)
for a view that combines operations and type relationships.

## Choose content and order

Put these options inside `render`. Lists select entries and usually set
their order. An empty list hides that group. Only `roots` requires at
least one entry.

| Option | Default | What to change |
| --- | --- | --- |
| `scope` | `file` | Use `project` for a single diagram combining roots and included files. |
| `roots` | `["*.c"]` | Use `["*.h"]` for headers. Case-sensitive globs match a basename or source-relative path after transformations. |
| `kinds` | `[source, header, struct, enum, alias, union]` | The default groups types by file. A different list groups nodes by kind. |
| `sections` | `[macros, globals, functions]` | Select file members. Fields and enum values belong to separate type nodes. |
| `relationships` | `[include, declares, uses, contains]` | Choose file dependencies, type declarations, type dependencies or nested anonymous types. |
| `visibility` | `all` | Use `public` or `private` to restrict file members. |
| `member_order` | `name` | Use `source` to keep declaration order. Record fields and enum values always keep declaration order. |
| `group_by_visibility` | `true` | Set `false` with `member_order: source` to avoid putting all public members first. |
| `labels` | `Macros`, `Global Variables`, `Functions` | Use `labels: {functions: ""}` to hide the functions heading. |
| `colors` | `#LightBlue` sources, `#LightGreen` headers, `#LightYellow` types | Map node kinds to PlantUML colors. Quote values beginning with `#` in YAML. |
| `indent` | Four spaces | Use spaces or tabs. |
| `header`, `footer` | Empty | Add Jinja text just inside the default `@startuml` and `@enduml` lines. |
| `variables` | `{}` | Supply data like `variables.team`. Override it with `--var team=Firmware` for one run. |

**Visibility follows the project model.** Header members are public.
A non-static source definition is public when a header in the model
declares the same function or global. In development builds, static declarations
never export names. A function retains internal linkage from a static prototype
in its source or included headers. A shared declaration can export a name
if any source or standalone header includes it without that static declaration.
This assumes valid C and complete active includes. Set `defines` for conditional
builds. Source macros are private. Headers
show declarations and inline functions. Sources show definitions. The development
version omits declaration-only `extern` objects from source sections and
combines matching tentative definitions. By default each header shows
identical full function signatures once. The model retains all declarations.
Record diagrams omit unnamed bit-fields, so they cannot establish memory layout.

**Choose relationships by the question you want to answer.** Both
endpoints need to be visible. For instance, setting `kinds: [struct, enum]`
shows the type graph and leaves out the files that declare those types.

| Relationship | Default arrow | What the link represents |
| --- | --- | --- |
| `include` | `-->` | A source file or header includes another file. |
| `declares` | `..>` | A file declares a type. |
| `uses` | `..>` | A struct field, union field or type alias references another type. |
| `contains` | `*--` | A record contains an anonymous struct or union. |

The arrow shape is a display choice. For example, changing `..>` to
`-->` for `uses` leaves the dependency unchanged. To find its origin,
inspect the field or alias in the transformed model. The
[Python example](specification.md#trace-a-type-dependency) shows how to
trace a link back to its declaration.

## Customize individual lines

Under `render.format`, each hook receives `default`, the built-in text at
that stage, plus the [diagram context](#template-data). Returning an empty
string hides the line. For example, `function: "{{ default if not item.is_inline else '' }}"`
hides inline functions.

| Hook | Additional local variables |
| --- | --- |
| `parameter` | `node`, the enclosing `function`, `item.name`, `item.type`, `type_name`. Blank parameters disappear before joining. |
| `function` | `node`, `visibility` (`+` or `-`), `item`, `return_type` and joined `parameters`. `item.parameters` keeps the original fields. |
| `global` | `node`, `visibility`, `item.name`, `item.type`, `type_name` and optional initializer `item.value`. |
| `macro` | `node`, `visibility`, the complete definition `item` and the display text `macro` after value hiding. |
| `section` | `node`, section key `section` and configured `label`. Runs for nonempty file sections. |
| `field` | `node`, `item.name`, `item.type`, `type_name` and `item.bit_width` for struct or union fields. |
| `enum_value` | `node`, `item.name` and `item.value`. An implicit value is `none`. |
| `alias` | `node`, `item.name` and `item.original_type`, including function pointer aliases. |
| `node` | `node` and `sections`, the formatted lines in `node.sections`. Blank output removes the node and its edges. |
| `relationship` | `edge` with source and target aliases, arrow, kind and depth. |

To append information to a node, keep its existing text with `{{ default }}`.
For example, add this hook under `render.format` to count the functions
that remain visible after filtering and formatting.

```yaml
node: |-
  {{ default }}
  {% if node.kind == "header" and sections.functions is defined %}
  note right of {{ node.id }} : {{ sections.functions | length }} operations
  {% endif %}
```

For a callback such as `void (*done)(int)`, use `type_name` to omit the
embedded name when displaying `item.name` separately. Use `{{ default }}`
to preserve C's placement of the identifier. The top-level
`max_function_signature_chars` setting shortens default signatures at
parameter boundaries. `{{ parameters }}` still contains the full formatted list.

Default declarations escape repeated `**` as `~**` so PlantUML displays both
pointers. Signature limits apply before escaping.
Custom parameter formats control their own markup. For example,
`{{ type_name | replace('**', '~**') }}` displays pointer types literally.

## Write a complete layout

Use a project layout to draw a single dependency map across source files.
Select the file kinds and `include` relationships in the configuration.
The template then draws one component per file and one link per selected
include. These links describe static header dependencies.

Use your own `src/` and `include/` folders or pair the earlier header with
a source file containing just the include directive.

**`src/module.c`**

```c
#include "public.h"
```

Save the configuration and template in the project root.

**`dependencies.yaml`**

```yaml
source_folders: [src, include]
project_name: File dependencies
render:
  scope: project
  kinds: [source, header]
  relationships: [include]
  filename: system.puml
  template: dependencies.puml.j2
  variables: {group: Sources}
```

**`dependencies.puml.j2`**

```jinja
@startuml {{ diagram_name }}
title {{ project_name | puml_quote }}
left to right direction
package "{{ variables.group | puml_quote }}" {
{% for node in nodes %}
  component "{{ node.filename | puml_quote }}" as {{ node.id }} {{ node.color }}
{% endfor %}
}
{% for edge in edges %}
{{ edge.source }} ..> {{ edge.target }} : includes
{% endfor %}
@enduml
```

```sh
c2puml -c dependencies.yaml
c2puml -c dependencies.yaml generate --var group=Library --stdout
```

The first command writes `output/system.puml` and the JSON models. The
second reuses the saved model to change a label. Both runs derive the
same include relationship from the C files.

```plantuml
MODULE ..> HEADER_PUBLIC : includes
```

Use `node.id`, `edge.source` and `edge.target` for connections. The renderer
assigns unique aliases even when a header and source share a filename stem.
For a [layout that also lists functions](../examples/controller/architecture.puml.j2),
see the [rendered component view](../examples/controller/system.svg).

Choose `render.template` for a file or `render.inline` for a string. Both
receive `{{ default }}` for the full built-in diagram. To edit a starter
layout, run `c2puml init -s src --template layout.j2` in a new project.

## Template data

| Variable | Meaning |
| --- | --- |
| `project_name`, `stem` | Project name and root filename without its extension. In project scope, `stem` is the project name converted to an identifier. |
| `relative_path`, `source_dir` | Root path relative to its source folder, such as `lib/public.h`, and its folder prefix `lib/`. Top-level files have an empty prefix. Both values are empty in project scope. |
| `root`, `roots` | Current file or `none` in project scope, and the selected roots for this diagram. |
| `files` | Root and included file models. Members hidden by display settings remain accessible. Placeholder files have empty contents. |
| `nodes` | Each node has `id`, `kind`, `name`, `filename`, `stereotype`, `color`, `placeholder` and the model object `data`. |
| `edges` | Each edge has `kind`, `source`, `target`, `arrow` and `depth`. Direct includes start at depth one. Other relationship kinds use zero. |
| `diagram_name` | Output stem for `@startuml`. Empty for complex names so PlantUML infers the image name. Available after filename evaluation. |

The full layout can reuse `node.puml`, `node.sections` and `edge.puml`.
Individual hooks run while these values are being built. A layout that
draws from `node.data` directly controls its own filtering.

## Filenames and troubleshooting

| Symptom | What to check |
| --- | --- |
| A header and source file target the same output | The default is `{{ stem }}.puml`. Use `{{ source_dir }}{{ root.name }}.puml` to keep the extension or choose project scope. |
| A filename is rejected | Use relative paths with `/` separators under `output_dir`. Avoid `..`, hidden components and symbolic links. Collisions are checked without regard to case. |
| A label contains quotes or line breaks | Apply `puml_quote` inside double quotes. Use `puml_id` for identifiers and `node.id` for links. Jinja applies no automatic escaping. |
| A variable is undefined | Check optional values with `is defined` or `is not none`. Jinja uses strict undefined variables. File templates may include partials like `{% include 'legend.j2' %}` inside the main template directory. |
| The output looks stale | Use `generate --template alternate.j2 --stdout` with one diagram. After changing sources or build flags, rerun the full pipeline. |
| PlantUML rejects the text | `c2puml check` validates generation and filenames. Render the `.puml` file with PlantUML separately to check its syntax. |
