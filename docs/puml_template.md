# Templates and formatting

[Configuration and CLI](configuration.md) · [Python API](specification.md) · [Example gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html)

Start with the C files and select the symbols and relationships in YAML.
Use hooks to change how those results appear. When you need a full layout,
iterate over `nodes` and `edges` so edits to the source change the drawing.

| Goal | Setting | Example |
| --- | --- | --- |
| Show only the public functions | [Content and order](#choose-content-and-order) | `sections: [functions]` and `visibility: public` |
| Change how a signature reads | [Line hooks](#format-a-header-api) | `+ SetSpeed(rpm: unsigned int) : void` |
| Add a count to a class | [Node hook](#customize-individual-lines) | `note right of HEADER_PUMP : 2 operations` |
| Show include dependencies as components | [Full layout](#write-a-complete-layout) | A package showing which files include `pump.h` |

## Format a header API

The [controller header](../examples/controller/src/pump.h) declares
`void Pump_SetSpeed(unsigned int rpm);` and `PumpState Pump_Read(void);`.
The shipped `api` profile strips the `Pump_` prefix, formats the parameters
and puts the return type last.

![The pump API exposes Read and SetSpeed. PumpState uses PumpMode.](../examples/controller/pump-api.svg)

Run the command from the repository root or unpacked source distribution
to see the [profile](../examples/controller/c2puml.yaml) in action.

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
```

To keep the C names and follow the order in the header, save this recipe
at the same root.

**`api.yaml`**

```yaml
source_folders: [examples/controller/src]
project_name: Pump controller
render:
  roots: ["pump.h"]
  filename: "api/{{ source_dir }}{{ stem }}.puml"
  header: |
    title {{ project_name | puml_quote }} / {{ relative_path | puml_quote }}
    hide circle
  sections: [functions]
  labels: {functions: Operations}
  visibility: public
  member_order: source
  group_by_visibility: false
  indent: "  "
  colors: {header: "#D4F5EE"}
  relationships: [uses]
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
    field: "+ {{ item.name }} : {{ type_name }}"
    relationship: "{{ edge.source }} --> {{ edge.target }} : {{ edge.kind }}"
    node: |-
      {{ default }}
      {% if node.kind == "header" and sections.functions is defined %}
      note right of {{ node.id }} : {{ sections.functions | length }} operations
      {% endif %}
```

```sh
c2puml -c api.yaml check
c2puml -c api.yaml --stdout
c2puml -c api.yaml
```

Open `output/api/pump.puml`. The operations section should read as follows.

```plantuml
  -- Operations --
  + Pump_SetSpeed(rpm: unsigned int) : void
  + Pump_Read() : PumpState
```

The `parameter` hook formats `rpm` first. The `function` hook receives
the joined parameter list, including any custom formatting. The `node`
hook keeps the class with `{{ default }}` and counts the formatted lines
in its functions section. Add a prototype to `pump.h` and run the full
conversion again. Both the operations list and its count update.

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
declares the same function or global. Source macros are private. Headers
show declarations and inline functions. Sources show definitions.

**Choose relationships by the question you want to answer.** Both
endpoints need to be visible. For instance, setting `kinds: [struct, enum]`
shows the type graph and leaves out the files that declare those types.

| Relationship | Default arrow | Example |
| --- | --- | --- |
| `include` | `-->` | `pump.c` includes `pump.h`. |
| `declares` | `..>` | `pump.h` declares `PumpState`. |
| `uses` | `..>` | The `mode` field of `PumpState` has type `PumpMode`. |
| `contains` | `*--` | A record owns a nested anonymous record. |

The arrow shape is a display choice. For example, changing `..>` to
`-->` for `uses` leaves the dependency unchanged. To find its origin,
inspect the field or alias in the transformed model. The
[Python example](specification.md#trace-a-type-dependency) shows how a
field edit removes an arrow.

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

For a callback such as `void (*done)(int)`, use `type_name` to omit the
embedded name when displaying `item.name` separately. Use `{{ default }}`
to preserve C's placement of the identifier. The top-level
`max_function_signature_chars` setting shortens default signatures at
parameter boundaries. `{{ parameters }}` still contains the full formatted list.

## Write a complete layout

The [architecture template](../examples/controller/architecture.puml.j2)
draws each file as a component. It uses `node.data.functions` to display
non-static functions and connects components with include arrows.

![monitor.c and pump.c both include pump.h in the controller.](../examples/controller/system.svg)

```sh
c2puml -c examples/controller/c2puml.yaml --profile architecture --var group=Drives --stdout
```

To see only filenames and dependencies, save the following two files
together at the repository root. The configuration chooses the graph.
The layout supplies the opening and closing directives, draws components
and links them by their generated aliases.

**`dependencies.yaml`**

```yaml
source_folders: [examples/controller/src]
project_name: Pump controller
render:
  scope: project
  kinds: [source, header]
  relationships: [include]
  filename: system.puml
  template: dependencies.puml.j2
  variables: {team: Firmware}
```

**`dependencies.puml.j2`**

```jinja
@startuml {{ diagram_name }}
title {{ project_name | puml_quote }}
left to right direction
package "{{ variables.team | puml_quote }}" {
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
c2puml -c dependencies.yaml generate --var team=Controls --stdout
```

The first command writes `output/system.puml` and the models. The second
previews a different team label using the saved model. Both produce the
same two arrows.

```plantuml
MONITOR ..> HEADER_PUMP : includes
PUMP ..> HEADER_PUMP : includes
```

Each arrow corresponds to a `#include "pump.h"` directive. The package
name is a label supplied by the configuration. To check a new layout,
try a source edit that removes a dependency and rebuild. A literal arrow
written into a template would survive that edit and could mislead readers.

Choose `render.template` for a file or `render.inline` for a string. Both
receive `{{ default }}` for the full built-in diagram. To edit a starter
layout, run `c2puml init -s src --template layout.j2` in a new project.

## Template data

| Variable | Meaning |
| --- | --- |
| `project_name`, `stem` | Project name and root filename without its extension. In project scope, `stem` is the project name converted to an identifier. |
| `relative_path`, `source_dir` | Root path relative to its source folder, such as `hal/pump.h`, and its folder prefix `hal/`. Top-level files have an empty prefix. Both values are empty in project scope. |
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
| Both `pump.c` and `pump.h` target `pump.puml` | The default is `{{ stem }}.puml`. Use `{{ source_dir }}{{ root.name }}.puml` to keep the extension or choose project scope. |
| A filename is rejected | Use relative paths with `/` separators under `output_dir`. Avoid `..`, hidden components and symbolic links. Collisions are checked without regard to case. |
| A label contains quotes or line breaks | Apply `puml_quote` inside double quotes. Use `puml_id` for identifiers and `node.id` for links. Jinja applies no automatic escaping. |
| A variable is undefined | Check optional values with `is defined` or `is not none`. Jinja uses strict undefined variables. File templates may include partials like `{% include 'legend.j2' %}` inside the main template directory. |
| The output looks stale | Use `generate --template alternate.j2 --stdout` with one diagram. After changing sources or build flags, rerun the full pipeline. |
| PlantUML rejects the text | `c2puml check` validates generation and filenames. Render the `.puml` file with PlantUML separately to check its syntax. |
