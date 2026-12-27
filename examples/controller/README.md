# Generate different views from the same C sources

Choose a view by the question you need to answer. All diagrams below
come from C declarations, field types and includes. Profiles change which
code is active, which symbols are visible and how the output is formatted.

| Goal | Feature to use |
| --- | --- |
| [Map file dependencies](#map-the-firmware) | Project scope and include relationships |
| [Document public operations](#publish-the-header-api) | Header roots, transformation rules and signature formatting |
| [Inspect internal state](#inspect-the-implementation) | Implementation roots and private members |
| [Compare build variants](#compare-two-build-variants) | Preprocessor definitions and named profiles |
| [Check the result in Python](#check-the-difference-from-python) | The transformed model and generated PlantUML |

Run these commands from the repository root or the unpacked source distribution.
They need c2puml and Python 3.9 or later. To see the finished images without
installing PlantUML, open the [diagram gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html).

For a larger project, [open the AUTOSAR Crypto Stack in Studio](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar)
and switch between file dependencies, job structures and public APIs.

## Map the firmware

Set `render.scope: project` to show several files together and select
`relationships: [include]` to map direct header dependencies. Each arrow
comes from a C include directive. The [configuration](c2puml.yaml) selects
the files and the [layout](architecture.puml.j2) groups them.

```sh
c2puml -c examples/controller/c2puml.yaml --profile architecture
```

![The monitor and pump implementations both include pump.h](system.svg)

Here [monitor.c](src/monitor.c) and [pump.c](src/pump.c) both include
[pump.h](src/pump.h). The layout lists public operations for each file.
Use `--var group=Controls` to override the package label for one run.

Try changing the dependencies in memory. Give the monitor its own header
for a new component and include arrow. Keep the same YAML and
template for both renders.

```python
from pathlib import Path

from c2puml import Project

folder = Path("examples/controller")
project = Project.load(folder / "c2puml.yaml", profile="architecture")
sources = {
    p.name: p.read_text(encoding="utf-8")
    for p in (folder / "src").glob("*.[ch]")
}
before = project.render_sources(sources)
sources["monitor.h"] = "int Monitor_IsRunning(void);"
sources["monitor.c"] = '#include "monitor.h"\n' + sources["monitor.c"]
after = project.render_sources(sources)
link = "MONITOR --> HEADER_MONITOR : includes"
assert link not in before.single()
assert link in after.single()
```

## Publish the header API

Select header roots to show the exported declarations. The [API profile](c2puml.yaml)
keeps functions matching a prefix and removes that prefix in the model.
Format hooks change the signature in the diagram. The original C names
stay intact.

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
```

![Two public operations, PumpState and its PumpMode field](pump-api.svg)

Here `--stdout` prints one diagram without writing files. Drop it to save
`examples/controller/output/api/pump-api.puml` and both model snapshots.

## Inspect the implementation

Select C implementations as roots to show private functions, global state
and macros. This project uses the default `*.c` roots for that view.

```sh
c2puml -c examples/controller/c2puml.yaml --diagrams-only
```

This writes `pump.puml` and `monitor.puml` under `examples/controller/output/detail/`.

## Compare two build variants

Inject a preprocessor definition to include or exclude a conditional field
without changing the C source or template. The [configuration](telemetry.yaml)
sets a Boolean macro to false in the base build. The [header](telemetry/packet.h)
uses `#if` to test its value inside an include guard.

```sh
c2puml -c examples/controller/telemetry.yaml --stdout
```

![Packet contains a sequence number and sample. Sample uses Channel.](packet.svg)

Use a named profile to repeat a build or pass a one-off definition with
`-D`. Both commands below activate the same field.

```sh
c2puml -c examples/controller/telemetry.yaml --profile timestamped --stdout
c2puml -c examples/controller/telemetry.yaml -DWITH_TIME=1 --stdout
```

![Timestamped packet includes time_ms between sequence and sample](packet-time.svg)

The added member is `time_ms`. Its presence depends on the macro value.
A guard written as `#ifdef WITH_TIME` would include the field in both
builds because the macro is defined in both. See [build profiles](../../docs/configuration.md#build-profiles)
for branch selection and macro scope.

## Check the difference from Python

Compare the extracted fields for each profile and verify the corresponding
PlantUML output in the same test.

```python
from c2puml import Project

config = "examples/controller/telemetry.yaml"
for profile in (None, "timestamped"):
    result = Project.load(config, profile=profile).run()
    packet = result.model.files["packet.h"].structs["Packet"]
    print(profile, [field.name for field in packet.fields])
    assert ("time_ms" in result.single()) == (profile == "timestamped")
```

See the [Python API](../../docs/specification.md), [configuration guide](../../docs/configuration.md)
and [template reference](../../docs/puml_template.md) for adapting the examples.
