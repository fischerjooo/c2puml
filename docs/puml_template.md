# Templates and formatting

Use `render.format` to change individual lines or entire nodes. Use a Jinja
layout to place the nodes and draw relationships yourself. Try both with
the [controller example](../examples/controller/c2puml.yaml).

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
c2puml -c examples/controller/c2puml.yaml --profile architecture --var group=Drives --stdout
```

The [dependency template](../examples/controller/architecture.puml.j2)
uses `node.data.functions` for source and header nodes, skips static functions,
and formats each filename and function name with `puml_quote`. Change
`--var group=Drives` to rename the package without editing the template.

![Controller dependencies](../examples/controller/system.svg)

## Format a header API

Save this as `c2puml.yaml` beside a `src` directory containing the
[sample header](../examples/controller/src/pump.h). Run `c2puml check`
to preview the path, then `c2puml` to write `output/api/pump.puml`.

```yaml
source_folders: [src]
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
  colors: {header: "#E1F7EE"}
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

The parameter hook formats `rpm` before the function hook assembles
`+ Pump_SetSpeed(rpm: unsigned int) : void`. The node hook keeps the
generated class and adds a note counting its two public operations.

## Choose content and order

Lists under `render` select entries and set their order. Empty lists hide
a group. Only `roots` requires at least one entry.

| Option | Default and behavior |
| --- | --- |
| `scope` | `file` creates one diagram per matching root. `project` combines roots and included files. |
| `roots` | `["*.c"]`. Case-sensitive globs match a basename or source-relative path after transformations. Use `["*.h"]` for header diagrams. |
| `kinds` | `[source, header, struct, enum, alias, union]`. The default groups types by file. A different list groups nodes by kind. |
| `sections` | `[macros, globals, functions]` for source and header nodes. Record fields and enum values belong to their own type nodes. |
| `relationships` | `[include, declares, uses, contains]` for file dependencies, type declarations, type dependencies and nested anonymous types. |
| `visibility` | `all`, `public` or `private`. Filters file members. |
| `member_order` | `name` sorts each file section alphabetically. `source` preserves model order. Fields and enum values always keep declaration order. |
| `group_by_visibility` | `true` places public members first in each section. Set `false` with `member_order: source` for declaration order across visibility groups. |
| `labels` | Section headings default to `Macros`, `Global Variables` and `Functions`. An empty label hides the heading. |
| `colors` | Map kinds to PlantUML colors. Quote values beginning with `#` in YAML. Defaults are `#LightBlue` for sources, `#LightGreen` for headers and `#LightYellow` for types. |
| `indent` | Four spaces. Use only spaces or tabs. |
| `header`, `footer` | Jinja text just inside `@startuml` and `@enduml`. |
| `variables` | Named values such as `variables.team`. Use `--var team=Firmware` to override a value for one run. |

Header members are public. A source function or global is public when
a header in the model declares the same name and the definition is
non-static. Source macros are private. Headers show function declarations
and inline functions. Sources show definitions.

## Customize individual lines

Each hook receives `default`, the built-in text at that point. An empty
string hides the line. For example, `function: "{{ default if not item.is_inline else '' }}"`
hides inline functions. For callbacks, `type_name` omits the embedded
declarator name so a template can display it separately.

| Hook | Local variables in addition to `default` |
| --- | --- |
| `parameter` | `node`, `function`, `item.name`, `item.type`, `type_name`. Blank results disappear before joining. |
| `function` | `node`, `visibility` (`+` or `-`), `item`, `return_type`, `parameters` (joined text). `item.parameters` holds the original fields. |
| `global` | `node`, `visibility`, `item.name`, `item.type`, `type_name`, `item.value` (optional initializer). |
| `macro` | `node`, `visibility`, the full definition `item` and display text `macro` after value hiding. |
| `section` | `node`, the section key `section` and its configured `label`. Runs for nonempty file sections. |
| `field` | `node`, `item.name`, `item.type`, `type_name`, `item.bit_width` for struct or union fields. |
| `enum_value` | `node`, `item.name`, `item.value`. An implicit value is `none`. |
| `alias` | `node`, `item.name`, `item.original_type`, including function pointer aliases. |
| `node` | `node` and `sections` (formatted lines in `node.sections`). Blank output removes the node and its edges from the final layout. |
| `relationship` | `edge` with source and target aliases, arrow, kind and depth. |

The top-level `max_function_signature_chars` shortens the built-in signature
at parameter boundaries. Use `{{ parameters }}` for the full list.

## Write a complete layout

Save this configuration beside `dependencies.puml.j2` to generate
`output/system.puml`.

```yaml
source_folders: [src]
project_name: Pump controller
render:
  scope: project
  kinds: [source, header]
  relationships: [include]
  filename: system.puml
  template: dependencies.puml.j2
  variables: {team: Firmware}
```

Put this in `dependencies.puml.j2`. A full layout supplies the PlantUML
opening and closing directives and reuses the generated aliases.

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

Choose `render.template` for a file or `render.inline` for a string. Both
receive `{{ default }}` for the whole built-in diagram. To start from an
editable layout, run `c2puml init -s src --template layout.j2` in a new project.

## Template data

| Variable | Meaning |
| --- | --- |
| `project_name`, `stem` | Project name and root filename without its extension. In project scope, `stem` is the project name converted to an identifier. |
| `relative_path`, `source_dir` | Root path relative to its source folder, such as `hal/pump.h`, and its folder prefix `hal/`. Top-level files use an empty prefix. Both values are empty in project scope. |
| `root`, `roots` | Current file or `none` in project scope, and the selected roots for this diagram. |
| `files` | Root and included file models. Members hidden by display settings remain accessible. Placeholder files have empty contents. |
| `nodes` | Nodes with `id`, `kind`, `name`, `filename`, `stereotype`, `color`, `placeholder` and the model object `data`. |
| `edges` | Relationships with `kind`, `source`, `target`, `arrow`, `depth`. Direct includes start at depth one. Other relationship kinds use zero. |
| `diagram_name` | Output stem for `@startuml`. Empty for complex names so PlantUML infers the image name. Available after filename evaluation. |

Use `node.puml`, `node.sections` and `edge.puml` in the finished layout to
reuse formatted content. Hooks run while these values are being built.

## Filenames and troubleshooting

- `render.filename` defaults to `{{ stem }}.puml`. Use relative paths with
  `/` separators under `output_dir`. The first example maps `src/hal/pump.h`
  to `output/api/hal/pump.puml`. Use `{{ source_dir }}{{ root.name }}.puml`
  to distinguish `pump.c` from `pump.h`. Paths cannot contain `..`, hidden
  components or symbolic links. Collisions are checked without regard to case.
- Use `puml_quote` inside double quotes to escape quotes and line breaks.
  `puml_id` converts text to an identifier. Prefer `node.id` for links.
- Jinja uses strict undefined variables and no automatic escaping. Check
  optional values with `is defined` or `is not none`. File templates can
  use `{% include 'legend.j2' %}` within the main template directory.
- Try `c2puml generate --template alternate.j2 --stdout` on a saved model
  that produces one diagram. Run `c2puml check` after changing roots or
  include filters. It checks generation without invoking PlantUML.
  See [Configuration and CLI](configuration.md) for paths and build profiles.
