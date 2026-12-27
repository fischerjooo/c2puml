# Developer reference

c2puml parses declarations into a project model, applies selection and naming
rules, then renders PlantUML text. Start with the [command line](../README.md).
The [configuration guide](configuration.md) covers profiles, paths and rules.
The [template guide](puml_template.md) describes the rendering context and format hooks.

## Use the Python API

Run this from the repository root after installing the package. The example
reads the controller sources and keeps the model and diagrams in memory.

```python
from pathlib import Path

from c2puml import Config, Generator, Parser, Transformer

base = Path("examples/controller")
settings = Config.load(str(base / "c2puml.yaml"), profile="api")
sources = [str(base / folder) for folder in settings.source_folders]

model = Parser().parse_model(sources, settings.recursive_search, settings)
Transformer().transform_model(model, settings)
diagrams = Generator(settings, template_dir=base).render_project(model)

assert set(diagrams) == {"pump-api.puml"}
print(diagrams["pump-api.puml"])
```

The Python caller resolves source paths and supplies the template directory.
To try the whole-project layout, change the profile to `architecture` and both
output names to `system.puml`.

- `Parser.parse_model` combines the input directories into one `ProjectModel`.
  It logs warnings for suspicious declarations. To enforce a stricter policy,
  inspect the `(valid, issues)` pair from `ModelVerifier().verify_model(model)`.
- `Transformer.transform_model` edits and returns the same object. It applies
  transformation stages in sorted key order and resolves include relationships.
  Use `copy.deepcopy(model)` before transforming to keep an independent raw model.
- `Generator.render_project` returns a mapping of output filenames to text.
  No matching roots produce an empty mapping. Duplicate output names raise
  `ValueError`, including names that differ only by case.

## Stage artifacts

The CLI uses these default filenames inside `output_dir`. Running without a
stage command performs all three stages.

| Command | Input | Files written |
| --- | --- | --- |
| `parse` | Selected source files and build settings | `model.json` |
| `transform` | `model.json` and transformation rules | `model_transformed.json` |
| `generate` | Most recently modified model, preferring the transformed model on a tie | One `.puml` per selected root or one project diagram |

Both JSON files use `ProjectModel.save` and `ProjectModel.load`. The top-level
keys are `project_name`, `source_folder` and `files`. Each file is keyed by its
basename. Its `FileModel` holds declarations, type definitions, macros,
includes and relationships. Record fields and function parameters retain
declaration order. Functions and globals are sorted by name.

A newer raw model takes precedence after a parse-only run. Run `transform`
again before `generate` to apply the rules. A template-only change needs just
`generate`. Use separate output directories for profiles with different inputs
or transformations.

The CLI stages outputs in a temporary directory, then replaces each destination
individually. A template error leaves existing outputs intact. A run does not
remove files left by earlier layouts. Use `check` to run the pipeline without
writing artifacts. It fails if no diagrams match. Use `--stdout` with a full
run or `generate` to emit exactly one diagram without writing files.

## Scope and tests

The tokenizer recognizes common C declarations, including callbacks,
arrays and nested records. C++ files are scanned using the same rules.
Compiler extensions and complex C++ syntax can yield incomplete models.
Build conditions are evaluated per file when `defines` is set. Includes
describe dependencies and do not import a header's macro state. Type references
describe static dependencies. They cannot establish a runtime call graph.

Selected basenames must be unique across all source folders. Use
`file_filters` to choose between platform variants before parsing.

Run `python -m pytest -q` from the repository root. Add parser cases to
[the declaration tests](../tests/test_c_regressions.py) and check template
changes against the [golden diagrams](../tests/golden/). Run
`bash scripts/run_example.sh` to exercise the controller profiles through
the CLI. Rendering images requires PlantUML separately.
