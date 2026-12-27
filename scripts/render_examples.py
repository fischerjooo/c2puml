"""Generate and validate the PlantUML gallery with a local PlantUML executable."""

import argparse
import os
import subprocess
import sys
from html import escape
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "examples/controller/c2puml.yaml"
VIEWS = [
    ("api", "Public API", CONTROLLER, "api"),
    ("architecture", "Dependencies", CONTROLLER, "architecture"),
    ("detail", "Implementation", CONTROLLER, None),
    ("", "Larger example", "tests/example/config.json", None),
]


def generate(folder, config, profile):
    cmd = [sys.executable, "-m", "c2puml", "-c", config, "-o", str(folder)]
    if profile:
        cmd.extend(["--profile", profile])
    subprocess.run(cmd, check=True, cwd=ROOT)
    files = sorted(folder.glob("*.puml"))
    if not files:
        raise ValueError(f"No diagrams generated for {folder}")
    return files


def render(files, jar):
    command = ["java", "-Djava.awt.headless=true", "-jar", jar] if jar else ["plantuml"]
    for fmt in ("svg", "png"):
        subprocess.run(
            [*command, "-charset", "UTF-8", "-t" + fmt, *files], check=True
        )
    for source in files:
        svg = ElementTree.parse(source.with_suffix(".svg")).getroot()
        if not svg.tag.endswith("}svg"):
            raise ValueError(f"Expected SVG for {source}")
        with source.with_suffix(".png").open("rb") as image:
            if image.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"Expected PNG for {source}")


def gallery(base, groups):
    html = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>c2puml diagrams</title>",
        "<style>body{font:1rem/1.6 system-ui;margin:2rem auto;max-width:62rem;"
        "padding:0 1rem;color:#15304a}a{color:#006550}img{max-width:100%;"
        "max-height:24rem;display:block;margin:1rem auto}article{padding:1rem;"
        "border:1px solid #ccd9de;border-radius:.6rem;margin:1rem 0}"
        "h3{margin:0}article a{margin-right:1rem}</style>",
        "<h1>c2puml diagrams</h1>",
    ]
    for title, files in groups:
        html.append(f"<h2>{escape(title)}</h2>")
        for path in files:
            name = escape(path.stem)
            url = quote(path.relative_to(base).with_suffix("").as_posix())
            html.append(
                f'<article><h3>{name}</h3><a href="{url}.svg">'
                f'<img loading="lazy" src="{url}.png" alt="{name} diagram"></a>'
                f'<a href="{url}.puml">PlantUML source</a>'
                f'<a href="{url}.svg">SVG</a><a href="{url}.png">PNG</a></article>'
            )
    html.append("</html>")
    index = base / "diagram_index.html"
    index.write_text("\n".join(html) + "\n", encoding="utf-8")
    print(f"Rendered {sum(len(files) for _, files in groups)} diagrams in {index}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jar", default=os.environ.get("PLANTUML_JAR"))
    parser.add_argument("--existing", action="store_true", help="Render existing .puml files only")
    args = parser.parse_args()
    base = args.output.resolve()
    if args.existing:
        groups = [("Diagrams", sorted(base.glob("*.puml")))]
    else:
        groups = [
            (title, generate(base / folder, config, profile))
            for folder, title, config, profile in VIEWS
        ]
    files = [source for _, group in groups for source in group]
    if not files:
        parser.error(f"No .puml files in {base}")
    render(files, args.jar)
    gallery(base, groups)


if __name__ == "__main__":
    main()
