# Python API and processing stages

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

- `Parser.parse_model` reads each file, resolves type references across the
  project and runs `ModelVerifier`. For stricter checks, inspect the
  `(valid, issues)` pair from `ModelVerifier().verify_model(model)`.
- `Transformer.transform_model` edits the supplied model in place. Copy the
  model before applying independent rule sets. It resolves include cycles,
  filters and depth limits separately for each root.
- `Generator.render_project` builds an ordered graph, then formats members,
  nodes and edges for the [layout](puml_template.md). It returns an empty
  mapping when no roots match. The CLI and `Project.run` treat this as an error.
- `ProjectModel.save` and `ProjectModel.load` round-trip the JSON model. File
  keys are basenames. Member lists keep declaration order. The default renderer
  sorts file members by name. Older saved models retain whatever order they
  already contain.

The output writer preflights every destination and stages a batch before
replacing files. It skips unchanged diagrams and attempts to restore earlier
files if a replacement fails. Each replacement is atomic. A process or machine
failure can interrupt a multi-file update. Unrelated files are never cleaned
out of the destination.

## Scope

The parser handles common C declarations, including callbacks, grouped
declarators, arrays, attributes and nested records. It preserves declaration
macros such as `FUNC(Status, CODE)` as text. It cannot expand arbitrary
declaration macros or interpret full C++ syntax. Each file has an independent
[preprocessor state](configuration.md#build-profiles). Type and include links
represent static dependencies.

See the [test guide](../tests/README.md) for running the suite or adding a
regression case.
