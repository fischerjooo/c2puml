"""Generate a self-contained gallery with a local PlantUML executable."""

from __future__ import annotations

import argparse
import os
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.etree import ElementTree
from zlib import crc32

from jinja2 import Environment, FileSystemLoader

from c2puml import Project
from c2puml.core.workers import _cpu_count
from c2puml.outputs import write_outputs

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "examples/controller/c2puml.yaml"
TELEMETRY = "examples/controller/telemetry.yaml"
AUTOSAR = "examples/autosar/c2puml.yaml"
VIEWS = [
    ("api", "Public API", CONTROLLER, "api"),
    ("architecture", "Dependencies", CONTROLLER, "architecture"),
    ("detail", "Implementation", CONTROLLER, None),
    ("packet", "Packet types", TELEMETRY, None),
    ("timestamped", "Timestamped packet", TELEMETRY, "timestamped"),
    ("autosar", "AUTOSAR architecture", AUTOSAR, "architecture"),
    ("autosar", "AUTOSAR standard types", AUTOSAR, "dependencies"),
    ("autosar", "AUTOSAR job types", AUTOSAR, "types"),
    ("autosar", "AUTOSAR async hash", AUTOSAR, "sequence"),
    ("autosar", "AUTOSAR public APIs", AUTOSAR, "api"),
    ("autosar", "AUTOSAR includes", AUTOSAR, "includes"),
    ("", "Larger example", "tests/example/config.json", None),
]


def generate(stage: Path) -> dict[str, list[Path]]:
    groups = {}
    for folder, title, config, profile in VIEWS:
        project = Project.load(config, profile=profile, output=stage / folder)
        result = project.run(write=True, diagrams_only=True)
        groups[title] = sorted(Path(folder) / name for name in result.diagrams)
    return groups


def _batches(files: list[Path]) -> Iterator[list[Path]]:
    """Keep arguments below the Windows command line limit, even with spaces."""
    batch: list[Path] = []
    length = 0
    for path in files:
        size = len(str(path).encode("utf-16-le")) // 2 + 3
        if batch and (len(batch) == 128 or length + size > 24000):
            yield batch
            batch, length = [], 0
        batch.append(path)
        length += size
    if batch:
        yield batch


def render(files: list[Path], jar: Path | None, output: Path | None = None) -> None:
    """Render independent formats concurrently when each can use two cores."""
    command: list[str | Path] = (
        ["java", "-Djava.awt.headless=true", "-jar", jar] if jar else ["plantuml"]
    )
    if output:
        command.extend(["-o", output])
    command.extend(["-charset", "UTF-8", "-nbthread", "2"])

    def run(batch: list[Path], fmt: str) -> None:
        try:
            subprocess.run([*command, "-t" + fmt, *batch], check=True, timeout=180)
        except subprocess.SubprocessError as exc:
            reason = (
                "timed out" if isinstance(exc, subprocess.TimeoutExpired) else "failed"
            )
            raise ValueError(
                f"PlantUML {fmt} {reason} for batch starting at {batch[0].name}"
            ) from exc

    workers = 2 if _cpu_count() >= 4 else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for batch in _batches(files):
            list(pool.map(partial(run, batch), ("svg", "png")))


def _valid_png(data: bytes) -> bool:
    """Check chunk boundaries and checksums without decompressing the image."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
        return False
    offset = 8
    pixels = False
    view = memoryview(data)
    while offset + 12 <= len(data):
        size = unpack_from(">I", data, offset)[0]
        kind = data[offset + 4 : offset + 8]
        end = offset + size + 8
        if (
            end + 4 > len(data)
            or crc32(view[offset + 4 : end]) != unpack_from(">I", data, end)[0]
        ):
            return False
        offset = end + 4
        if kind == b"IEND":
            return pixels and not size and offset == len(data)
        if kind == b"IDAT" and size:
            pixels = True
    return False


def _images(source: Path) -> tuple[bytes, bytes]:
    try:
        svg = source.with_suffix(".svg").read_bytes()
        png = source.with_suffix(".png").read_bytes()
        root = ElementTree.fromstring(svg)
    except (OSError, LookupError, ElementTree.ParseError) as exc:
        raise ValueError(f"Invalid PlantUML output for {source.name}: {exc}") from exc
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError(f"Expected SVG for {source.name}")
    if not _valid_png(png):
        raise ValueError(f"Expected PNG for {source.name}")
    return svg, png


def gallery(groups: dict[str, list[Path]]) -> bytes:
    """Keep the gallery portable, including when opened directly from disk."""
    env = Environment(loader=FileSystemLoader(ROOT / "scripts"), autoescape=True)
    env.filters["stem_url"] = lambda path: quote(path.with_suffix("").as_posix())
    template = env.get_template("gallery.html.j2")
    return template.render(groups=groups, count=sum(map(len, groups.values()))).encode()


def build(base: Path, jar: Path | None, existing: bool) -> None:
    # Validate a fresh render before replacing anything in a previous gallery.
    with TemporaryDirectory() as work:
        stage = Path(work)
        if existing:
            groups = {
                "Diagrams": sorted(
                    p.relative_to(base) for p in base.glob("*.puml") if p.is_file()
                )
            }
        else:
            groups = generate(stage)
        sources = [path for group in groups.values() for path in group]
        if not sources:
            raise ValueError(f"No .puml files in {base}")
        root = base if existing else stage
        render([root / path for path in sources], jar, stage if existing else None)

        files = {"diagram_index.html": gallery(groups)}
        for path in sources:
            svg, png = _images(stage / path)
            files[path.with_suffix(".svg").as_posix()] = svg
            files[path.with_suffix(".png").as_posix()] = png
            if not existing:
                files[path.as_posix()] = (stage / path).read_bytes()
        write_outputs(base, files, set())
        count = len(sources)
        label = "diagram" if count == 1 else "diagrams"
        print(f"Rendered {count} {label} in {base / 'diagram_index.html'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--jar", type=Path, default=os.environ.get("PLANTUML_JAR") or None
    )
    parser.add_argument(
        "--existing", action="store_true", help="Render top-level .puml files in place"
    )
    args = parser.parse_args()
    base = args.output.resolve()
    jar = args.jar.resolve() if args.jar else None
    if jar and not jar.is_file():
        parser.error(f"PlantUML jar not found: {jar}")
    os.chdir(ROOT)  # The legacy JSON example uses repository-relative paths.
    try:
        build(base, jar, args.existing)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
