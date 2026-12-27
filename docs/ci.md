# Build and verify diagrams in CI

Choose how your documentation gets its diagrams. When you commit PlantUML,
have CI compare it with a fresh render. When you publish diagrams as build
artifacts, generate them in a clean directory for each build. Both workflows
use the same configuration.

## Verify committed diagrams

Run this example from a checkout or unpacked source distribution. It writes
the controller's public header view to `build/api/pump-api.puml` and verifies
the result. Java is optional for both commands.

```sh
c2puml -c examples/controller/c2puml.yaml --profile api -o build/api --diagrams-only
c2puml check -c examples/controller/c2puml.yaml --profile api -o build/api --up-to-date --json
```

For a repository that tracks generated diagrams, run the **first** command
locally when the public API changes. Commit the reviewed files. Run **only
the second** command in CI so a build cannot overwrite the evidence of a change.
Use a tracked folder such as `docs/diagrams` in your project. To keep Git from
converting newlines on Windows, add `*.puml text eol=lf` to `.gitattributes`.

`check` reads every configured source directory and requires each root
pattern to match after filters and renames. It renders in memory and checks
for conflicting destinations. `--up-to-date` additionally compares the
expected diagrams byte for byte with their UTF-8 output. It ignores JSON
models and unrelated files, including old diagrams whose roots have been
removed. Use an empty build directory when publishing an exact file set.

**Test the template against a source change, too.** A constant diagram can
pass a byte comparison even after its dependencies change. For each custom
layout, render a small fixture twice with the same settings. Change one
declaration or include between runs and assert that the affected link
appears or disappears. The [type example](specification.md#trace-a-type-dependency)
checks both the transformed model and the resulting PlantUML in memory.

### GitHub Actions

For a project with `c2puml.yaml` in the repository root and diagrams tracked
in `docs/diagrams`, save the following as `.github/workflows/diagrams.yml`.
Pin the c2puml version used by CI and the team together.

```yaml
name: Verify diagrams
on: [pull_request, push]
permissions:
  contents: read
jobs:
  diagrams:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: "3.12"
      - run: python -m pip install c2puml==2026.3.0
      - run: c2puml check -c c2puml.yaml -o docs/diagrams --diagrams-only --up-to-date --json
```

### Jenkins

On a Linux agent with c2puml installed in the build environment, put the
check inside a declarative pipeline's `stages` block. Jenkins propagates
the nonzero status and archives the report even when a diagram has changed.

```groovy
stage('Verify diagrams') {
    steps {
        sh 'c2puml check -c c2puml.yaml -o docs/diagrams --diagrams-only --up-to-date --json > diagrams.json'
    }
    post {
        always {
            archiveArtifacts artifacts: 'diagrams.json'
        }
    }
}
```

## Read a check report

`--json` writes one object to stdout. Log messages go to stderr, including
with `--verbose`. This example shows a stale file.

```json
{
  "schema_version": 1,
  "ok": false,
  "files": 3,
  "diagrams": ["pump-api.puml"],
  "outdated": {"pump-api.puml": "changed"}
}
```

| Exit | Meaning | Report |
| --- | --- | --- |
| 0 | All requested checks passed | `ok: true`, file count and sorted diagram paths |
| 1 | Missing or different expected diagram | `ok: false`, with `missing` or `changed` for each mismatch |
| 1 | Input, configuration, rendering or filesystem error | `ok: false` and an `error` message |
| 2 | Invalid CLI usage | Usage information on stderr, no JSON |

Paths are relative to the output directory. Without `--up-to-date`,
`outdated` is `null`. With it, `{}` means every expected diagram matched.
Check the exit status even when consuming JSON. A rendering check cannot
diagnose all C syntax errors. Keep the compiler step in the same build.

## Publish from Python

Use `Project.run("check")` for an in-memory build with strict source and
root validation. Feed `result.diagrams` to a documentation builder, or
compare with a directory using `result.outdated_diagrams(path)`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as output:
    project = Project.load(
        "examples/controller/c2puml.yaml", profile="api", output=output
    )
    result = project.run("check", diagrams_only=True)
    assert result.outdated_diagrams(output) == {"pump-api.puml": "missing"}
    project.run(write=True, diagrams_only=True)
    assert result.outdated_diagrams(Path(output)) == {}
```

For a build that only publishes artifacts, one call to
`project.run(write=True, diagrams_only=True)` is enough. Give parallel
builds separate output directories. Render the resulting PlantUML with
a local renderer such as `plantuml -charset UTF-8 -tsvg build/api/pump-api.puml`.
A Markdown site can reference the generated SVG with a relative image link.
Keep configuration and Jinja layouts under review and run external renderers
in an isolated job when processing contributions from outside your team.

## Choose a repeatable build

- Set `defines: {}` or specify build flags explicitly for conditional C.
  Use a separate [profile](configuration.md#build-profiles) per variant.
- For large repositories, filter vendor and generated files before parsing.
  Use `-j 1` inside a pool of parallel builds to avoid nested worker pools.
- Save the two JSON models when experimenting with layouts. Use
  [generate](configuration.md#choose-a-command) to render them again.
  Rebuild from source whenever inputs, filters or compiler flags change.
