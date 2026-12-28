# Build and verify diagrams in CI

Run c2puml against the same source folders and preprocessor definitions as
the build you document. You can validate generation, check committed
PlantUML for changes or publish fresh diagrams on every build. These tasks
need only the Python package. Rendering images is a separate step.

| CI task | Command for a project with `src/` and `include/` |
| --- | --- |
| Validate inputs and render in memory | `c2puml check -s src -s include --json` |
| Detect stale diagrams in version control | `c2puml check -s src -s include -o docs/diagrams --diagrams-only --up-to-date --json` |
| Write only PlantUML for publishing | `c2puml -s src -s include -o build/diagrams --diagrams-only` |

These commands use C files as diagram roots by default. Add `--root '*.h'`
to document header APIs. For conditional code, pass the same `-D` values
to generation and verification. To reuse settings, replace the source
arguments with `-c c2puml.yaml` and optionally select a [build profile](configuration.md#build-profiles).
Include the same `--transform rules.yaml` in both runs if you keep
[transformation rules](configuration.md#ordered-transformations) separately.

## Verify committed diagrams

1. **Locally**, run `c2puml -c c2puml.yaml -o docs/diagrams --diagrams-only`
   and commit the reviewed files. To keep line endings consistent across
   platforms, add `*.puml text eol=lf` to `.gitattributes`.
2. **In CI**, run `c2puml check -c c2puml.yaml -o docs/diagrams --diagrams-only --up-to-date --json`
   on the checkout. Generating files in this directory before checking them
   would overwrite any differences.

`check` reads every configured source directory and requires each root
pattern to match after filters and renames. It renders in memory and checks
for conflicting destinations and permission to write changed diagrams and
requested models. File locks, ACLs and disk space can still prevent a build.
`--up-to-date` skips write permission checks for read-only checkouts and compares the
expected diagrams byte for byte with their UTF-8 output. It ignores JSON
models and unrelated files, including old diagrams whose roots have been
removed. Use an empty build directory when publishing an exact file set.

Use `check --up-to-date` after restoring artifacts. It reads current source
contents even when timestamps match. A successful `generate` only renders
saved declarations, so two matching JSON files can still describe old C.
In Python, reload `Project.load(...)` after editing configuration or rules.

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
with `--verbose`. Check the exit status even when consuming JSON.

| Exit | Meaning | Report |
| --- | --- | --- |
| 0 | All requested checks passed | `ok: true`, file count and sorted diagram paths |
| 1 | Missing or different expected diagram | `ok: false`, with `missing` or `changed` for each mismatch |
| 1 | Input, configuration, rendering or filesystem error | `ok: false` and an `error` message |
| 2 | Invalid CLI usage | Usage information on stderr, no JSON |

Paths are relative to the output directory. Without `--up-to-date`,
`outdated` is `null`. With it, `{}` means every expected diagram matched.
A rendering check cannot diagnose all C syntax errors. Keep the compiler
step in the same build.

### Reproduce a changed diagram

In an empty directory, create one header and generate a diagram. The
second command checks it without writing any files.

**`include/api.h`**

```c
int Api_Init(void);
```

```sh
c2puml -s include --root '*.h' -o build/api --diagrams-only
c2puml check -s include --root '*.h' -o build/api --diagrams-only --up-to-date --json
```

Change the function signature in the header and run only the check again.
The report identifies the diagram that needs to be regenerated.

```json
{
  "schema_version": 1,
  "ok": false,
  "files": 1,
  "diagrams": ["api.puml"],
  "outdated": {"api.puml": "changed"}
}
```

## Publish from Python

Use `Project.run("check")` for an in-memory build with strict source and
root validation. Feed `result.diagrams` to a documentation builder, or
compare with a directory using `result.outdated_diagrams(path)`. This
self-contained example selects every header in a temporary source folder.
In your build, pass your own source and output directories to `Project.load`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from c2puml import Project

with TemporaryDirectory() as workspace:
    sources = Path(workspace) / "include"
    sources.mkdir()
    (sources / "api.h").write_text("int init(void);", encoding="utf-8")
    output = Path(workspace) / "diagrams"

    project = Project.load(sources=sources, roots="*.h", output=output)
    result = project.run("check", diagrams_only=True)
    assert result.outdated_diagrams(output) == {"api.puml": "missing"}
    project.run(write=True, diagrams_only=True)
    assert result.outdated_diagrams(output) == {}
```

For a build that only publishes artifacts, one call to
`project.run(write=True, diagrams_only=True)` is enough. Give parallel
builds separate output directories. Render the resulting PlantUML with
a local renderer such as `plantuml -charset UTF-8 -tsvg build/diagrams/api.puml`.
A Markdown site can reference the generated SVG with a relative image link.
Keep configuration and Jinja layouts under review and run external renderers
in an isolated job when processing contributions from outside your team.

## Choose a repeatable build

- Keep each variant's build definitions and output directory together in
  a profile. A macro set to zero is still defined for `#ifdef`. To test the
  undefined case, omit that name from the active definitions. With no
  inherited macros, `defines: {}` starts each file with an empty macro set.
- For large repositories, filter vendor and generated files before parsing.
  Use `-j 1` inside a pool of parallel builds to avoid nested worker pools.
- Save the two JSON models when experimenting with layouts. Use
  [generate](configuration.md#choose-a-command) to render them again.
  Rebuild from source whenever inputs, filters or compiler flags change.
