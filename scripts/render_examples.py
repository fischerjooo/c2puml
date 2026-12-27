"""Generate a self-contained gallery with a local PlantUML executable."""

from __future__ import annotations

import argparse
import os
import subprocess
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.etree import ElementTree

from c2puml import Project
from c2puml.outputs import write_outputs

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "examples/controller/c2puml.yaml"
VIEWS = [
    ("api", "Public API", CONTROLLER, "api"),
    ("architecture", "Dependencies", CONTROLLER, "architecture"),
    ("detail", "Implementation", CONTROLLER, None),
    ("", "Larger example", "tests/example/config.json", None),
]


def generate(stage: Path) -> dict[str, list[Path]]:
    groups = {}
    for folder, title, config, profile in VIEWS:
        project = Project.load(config, profile=profile, output=stage / folder)
        result = project.run(write=True, diagrams_only=True)
        groups[title] = sorted(Path(folder) / name for name in result.diagrams)
    return groups


def render(files: list[Path], jar: Path | None, output: Path | None = None) -> None:
    command = ["java", "-Djava.awt.headless=true", "-jar", jar] if jar else ["plantuml"]
    if output:
        command.extend(["-o", output])
    for fmt in ("svg", "png"):
        subprocess.run(
            [*command, "-charset", "UTF-8", "-nbthread", "2", "-t" + fmt, *files],
            check=True,
        )


def gallery(groups: dict[str, list[Path]]) -> bytes:
    html = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>c2puml diagrams</title>",
        "<style>body{font:1rem/1.6 system-ui;margin:2rem auto;max-width:62rem;"
        "padding:0 1rem;color:#15304a}a{color:#006550}img{max-width:100%;"
        "max-height:24rem;display:block;margin:1rem auto}article{padding:1rem;"
        "border:1px solid #ccd9de;border-radius:.6rem;margin:1rem 0}"
        "h3{margin:0}a{margin-right:1rem}</style>",
        "<h1>c2puml diagrams</h1>",
        '<nav aria-label="Views">',
    ]
    for index, (title, files) in enumerate(groups.items()):
        html.append(f'<a href="#view-{index}">{escape(title)} ({len(files)})</a>')
    html.append("</nav>")
    for index, (title, files) in enumerate(groups.items()):
        html.append(f'<h2 id="view-{index}">{escape(title)}</h2>')
        for path in files:
            name = escape(path.stem)
            url = quote(path.with_suffix("").as_posix())
            html.append(
                f'<article><h3>{name}</h3><a href="{url}.svg">'
                f'<img loading="lazy" src="{url}.png" alt="{name} diagram"></a>'
                f'<a href="{url}.puml">PlantUML source</a>'
                f'<a href="{url}.svg">SVG</a><a href="{url}.png">PNG</a></article>'
            )
    html.append("</html>")
    return ("\n".join(html) + "\n").encode()


def build(base: Path, jar: Path | None, existing: bool) -> None:
    # Validate a fresh render before replacing anything in a previous gallery.
    with TemporaryDirectory() as work:
        stage = Path(work)
        if existing:
            groups = {
                "Diagrams": sorted(p.relative_to(base) for p in base.glob("*.puml"))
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
            svg = (stage / path.with_suffix(".svg")).read_bytes()
            png = (stage / path.with_suffix(".png")).read_bytes()
            if ElementTree.fromstring(svg).tag != "{http://www.w3.org/2000/svg}svg":
                raise ValueError(f"Expected SVG for {path}")
            if not (
                png.startswith(b"\x89PNG\r\n\x1a\n") and png.endswith(b"IEND\xaeB`\x82")
            ):
                raise ValueError(f"Expected PNG for {path}")
            files[path.with_suffix(".svg").as_posix()] = svg
            files[path.with_suffix(".png").as_posix()] = png
            if not existing:
                files[path.as_posix()] = (stage / path).read_bytes()
        write_outputs(base, files, set())
        print(f"Rendered {len(sources)} diagrams in {base / 'diagram_index.html'}")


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
    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        ElementTree.ParseError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
