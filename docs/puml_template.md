# Templates and formatting

Use `render` to choose what appears in a diagram. Change individual lines
with `render.format` or write the entire layout in Jinja. Both approaches
use the same transformed C model.

Try the two [controller profiles](../examples/controller/c2puml.yaml) from the
repository root. Each command prints one diagram without writing files.

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
c2puml -c examples/controller/c2puml.yaml --profile architecture --stdout
```

## Format a header API

Save this as `c2puml.yaml` next to a `src` directory containing `pump.h`.
Run `c2puml check` to preview the filename and `c2puml` to write
`output/pump-api.puml`.

```yaml
source_folders: [src]
project_name: Pump controller
render:
  roots: ["pump.h"]
  filename: "{{ stem }}-api.puml"
  header: |
    title {{ project_name | puml_quote }} / {{ root.name | puml_quote }}
    hide circle
  sections: [functions]
  labels: {functions: Operations}
  visibility: public
  indent: "  "
  colors: {header: "#E1F7EE"}
  relationships: [uses]
  format:
    parameter: "{{ item.name }}: {{ type_name }}"
    function: "{{ visibility }} {{ item.name }}({{ parameters }}) : {{ return_type }}"
    field: "+ {{ item.name }} : {{ item.type }}"
    relationship: "{{ edge.source }} --> {{ edge.target }} : {{ edge.kind }}"
```

With the [sample header](../examples/controller/src/pump.h), the parameter
hook formats `rpm` first. The function hook receives the formatted text in
`parameters` and produces `+ Pump_SetSpeed(rpm: unsigned int) : void`.
The `field` hook formats the members of `PumpState` separately.

## Choose content and order

All options below belong under `render`. Lists select entries and control
their order. An empty list hides that group, except `roots`, which requires
at least one pattern.

| Option | Default and behavior |
| --- | --- |
| `scope` | `file` creates one diagram per matching root. `project` combines the matching roots and their included files. |
| `roots` | `["*.c"]`. Case-sensitive globs match a basename or source-relative path after transformations. Use `["*.h"]` for header diagrams. |
| `kinds` | `[source, header, struct, enum, alias, union]`. The default groups types by file. A different list groups nodes in the specified order. |
| `sections` | `[macros, globals, functions]`. Applies to source and header nodes. Record fields and enum values belong to their own type nodes. |
| `relationships` | `[include, declares, uses, contains]`. These link files, file-to-type declarations, type dependencies and nested anonymous types. Both endpoints must be visible. |
| `visibility` | `all`, `public` or `private`. Filters file sections. Public members appear before private ones, sorted by name within each group. |
| `labels` | Override headings by section. The defaults are `Macros`, `Global Variables` and `Functions`. An empty label hides the default heading. |
| `colors` | Map node kinds to PlantUML colors. Quote values beginning with `#` in YAML. Defaults are `#LightBlue` for sources, `#LightGreen` for headers and `#LightYellow` for types. |
| `indent` | Four spaces. Use a string containing only spaces or tabs. |
| `header`, `footer` | Jinja text inside the built-in diagram, after `@startuml` and before `@enduml` respectively. |
| `variables` | A mapping of values available to templates as `variables`, for example `variables.team`. |

Header members are public. A source function or global is public when
a header in the model declares the same name and the definition is
non-static. Source macros are private. The built-in layout shows function
declarations and inline functions in headers and definitions in sources.

## Customize individual lines

Each `render.format` value is a Jinja string. Use `{{ default }}` to retain
the built-in text. Returning an empty string suppresses that line. For
example, `function: "{{ default if not item.is_inline else '' }}"` hides
inline functions in the built-in layout while preserving the original model.

| Hook | Local variables in addition to `default` |
| --- | --- |
| `parameter` | `node`, `function`, `item.name`, `item.type` and `type_name`. The latter removes the parameter name from a callback type. Blank results disappear before joining. |
| `function` | `node`, `visibility` (`+` or `-`), `item`, `return_type` and the comma-separated `parameters` string. `item.parameters` holds the original fields. |
| `global` | `node`, `visibility`, `item.name`, `item.type` and optional initializer `item.value`. |
| `macro` | `node`, `visibility`, the full definition string `item` and the display text `macro` after value hiding. |
| `section` | `node`, the section key `section` and its configured `label`. Runs for nonempty file sections. |
| `field` | `node`, `item.name`, `item.type` and `item.bit_width` for struct or union fields. |
| `enum_value` | `node`, `item.name` and `item.value`. An implicit value is `none`. |
| `alias` | `node`, `item.name` and `item.original_type`, including function pointer aliases. |
| `relationship` | `edge` with the source and target aliases, arrow, kind and depth. |

The top-level `max_function_signature_chars` setting shortens the built-in
function signature at parameter boundaries. A custom function hook can
choose `{{ default }}` for that behavior or `{{ parameters }}` for the
complete formatted parameter list.

## Write a complete layout

For a project diagram showing only file dependencies, save this configuration
beside `dependencies.puml.j2`. The output is `output/system.puml`.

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

Put the following Jinja in `dependencies.puml.j2`. The template supplies the
PlantUML opening and closing directives and reuses the generated aliases.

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

Use `render.template` for a file or `render.inline` for a string. Choose one.
Run `c2puml init -s src --template layout.j2` in a new project to create
a starter file and its configuration.

A complete template can use `{{ default }}` for the whole built-in diagram,
including `header` and `footer`. To arrange the formatted classes yourself,
use `node.puml` and `edge.puml` as in this inline layout.

```yaml
source_folders: [src]
render:
  roots: ["pump.h"]
  inline: |
    @startuml {{ diagram_name }}
    left to right direction
    {% for node in nodes %}
    {{ node.puml }}
    {% endfor %}
    {% for edge in edges %}
    {{ edge.puml }}
    {% endfor %}
    @enduml
```

## Template data

| Variable | Meaning |
| --- | --- |
| `project_name`, `stem` | Project name and the root filename without its extension. In project scope, `stem` is the project name converted to an identifier. |
| `root`, `roots` | The current file, or `none` in project scope, and the list of selected roots for this diagram. |
| `files` | Root and included file models. Each has `name`, `relative_path`, `functions`, `globals`, `macros`, `includes`, `structs`, `enums`, `unions` and `aliases`. Placeholder files have empty contents. |
| `nodes` | Diagram nodes with `id`, `kind`, `name`, `filename`, `stereotype`, `color`, `placeholder` and the underlying model object in `data`. |
| `edges` | Relationships with `kind`, `source`, `target`, `arrow` and `depth`. Depth starts at one for direct includes and is zero for other relationships. |
| `diagram_name` | Output filename stem for `@startuml`. Empty for complex names so PlantUML infers the image name. Available after filename evaluation. |

Use `nodes` and `edges` to respect the diagram selections. Iterating
`files` directly gives access to model members even when `sections` or
`visibility` hides them. The finished layout also has `node.sections`
(formatted lines by section), `node.puml` and `edge.puml`. These are still
being built while the formatting hooks run.

## Filenames and troubleshooting

- `render.filename` defaults to `{{ stem }}.puml`. Return one unique filename
  inside the output directory. When selecting both `pump.c` and `pump.h`,
  use `"{{ root.name }}.puml"` in file scope to keep their extensions.
  Filename collisions are checked without regard to case.
- Use `puml_quote` inside double quotes to escape quotes and line breaks.
  `puml_id` converts text to an identifier. Prefer `node.id` when linking
  nodes because the generator also resolves alias collisions.
- Jinja runs with strict undefined variables and no automatic escaping.
  Check missing keys with `is defined` and optional values with
  `is not none`. File templates can use
  `{% include 'legend.j2' %}` relative to the main template directory.
- Try `c2puml generate --template alternate.j2 --stdout` on a saved model
  that produces one diagram. Run `c2puml check` after changing roots or
  include filters. It checks generation without invoking PlantUML.
  See [Configuration and CLI](configuration.md) for paths and build profiles.
