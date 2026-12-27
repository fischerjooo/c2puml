# Two projects, five views

Run these commands from the repository root or the unpacked source distribution.
They need c2puml and Python 3.9 or later. To see the finished images without
installing PlantUML, open the [diagram gallery](https://fischerjooo.github.io/c2puml/artifacts/output_example/diagram_index.html).

For a larger project, [open the AUTOSAR Crypto Stack in Studio](https://fischerjooo.github.io/c2puml/playground/?example=autosar)
and switch between file dependencies, job structures and public APIs.

## Map the firmware

Which files depend on the pump header? Look at the include edges from
[monitor.c](src/monitor.c) and [pump.c](src/pump.c). Both end at
[pump.h](src/pump.h). Each arrow comes from an include directive.

```sh
c2puml -c examples/controller/c2puml.yaml --profile architecture
```

![The monitor and pump implementations both include pump.h](system.svg)

The [layout](architecture.puml.j2) draws one component for each file.
It iterates over `node.data.functions`, skipping private static helpers such as
`clamp`. Add `--var group=Controls` to change the package name from Firmware
to Controls. The result is `examples/controller/output/architecture/system.puml`.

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

Use the [API profile](c2puml.yaml) to keep `Pump_` functions and strip the
prefix in the diagram. The C identifiers stay intact. The formatting hooks
turn `void Pump_SetSpeed(unsigned int rpm);` into `+ SetSpeed(rpm: unsigned int) : void`.

```sh
c2puml -c examples/controller/c2puml.yaml --profile api --stdout
```

![Two public operations, PumpState and its PumpMode field](pump-api.svg)

Here `--stdout` prints one diagram without writing files. Drop it to save
`examples/controller/output/api/pump-api.puml` and both model snapshots.

## Inspect the implementation

Run the base configuration to see private functions, global state and
macros. Compare the `clamp` helper in `pump.puml` with the compact API view.

```sh
c2puml -c examples/controller/c2puml.yaml --diagrams-only
```

This writes `pump.puml` and `monitor.puml` under `examples/controller/output/detail/`.

## Compare two build variants

The [telemetry header](telemetry/packet.h) declares a packet containing a
sample. A channel enum identifies the measurement. The
[telemetry settings](telemetry.yaml) select just records and enums, so the
field types determine the arrows. Start with the compact packet.

```sh
c2puml -c examples/controller/telemetry.yaml --stdout
```

![Packet contains a sequence number and sample. Sample uses Channel.](packet.svg)

The `timestamped` profile sets `WITH_TIME` to one. The same source now yields
an extra `time_ms` field in `Packet`.

```sh
c2puml -c examples/controller/telemetry.yaml --profile timestamped --stdout
```

![Timestamped packet includes time_ms between sequence and sample](packet-time.svg)

For a one-off check, use `-DWITH_TIME=1` on the base configuration. The
profile also sets a separate output directory and filename. When the flag
changes, run the full conversion so the parser selects the correct branch.

## Check the difference from Python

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
