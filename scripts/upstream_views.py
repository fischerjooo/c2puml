"""Render focused views of the same source snapshots used by the benchmark."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from jinja2 import Template
from markdown_it import MarkdownIt
from render_examples import _images, render

from c2puml import Project
from c2puml.outputs import write_outputs

ROOTS = {
    "lua": "lualib.h",
    "sqlite": "sqlite3.h",
    "nanopb": "*.c",
    "bosch": "bme280_defs.h",
}


def view(name, request, stage):
    files = request["files"]
    config = yaml.safe_load(files[request["config"]])
    includes = name == "nanopb"
    config["include_depth"] = 2 if includes else 0
    config["render"] = {
        "scope": "project",
        "filename": f"{name}.puml",
        "roots": [ROOTS[name]],
        "sections": [] if includes else ["functions"],
        "kinds": ["source", "header"],
        "relationships": ["include"],
        "header": "hide circle\nskinparam shadowing false\nskinparam roundcorner 12",
        "colors": {"source": "#E6EBFF", "header": "#DDF5EF"},
    }
    if includes:
        config["render"]["format"] = {
            "node": 'class "{{ node.filename | puml_quote }}" as {{ node.id }} {{ node.color }}',
            "relationship": "{{ edge.source }} --> {{ edge.target }}",
        }
    if name == "bosch":
        config["render"].update(kinds=["struct", "enum"], relationships=["uses"])
        config["transformations_01_device"] = {
            "keep": {
                "structs": ["^bme280_(dev|calib_data)$"],
                "enums": ["^bme280_intf$"],
            }
        }
    if name == "sqlite":
        config["render"]["format"] = {
            "parameter": "{{ type_name | replace('**', '~**') }}"
        }
        config["transformations_01_statement"] = {
            "file_selection": [r"^sqlite3\.h$"],
            "keep": {
                "functions": [
                    "^sqlite3_(prepare_v2|bind_int|step|column_int|reset|finalize)$"
                ]
            },
        }
    path = stage / "view.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    sources = {k[4:]: v for k, v in files.items() if k.startswith("src/")}
    result = Project.load(path).render_sources(sources)
    target = stage / f"{name}.puml"
    target.write_bytes(result.diagrams[target.name].encode())
    return target


def main(corpus, output, jar):
    cases = {request["name"]: request for request, _ in json.loads(corpus.read_bytes())}
    with TemporaryDirectory() as temp:
        paths = [view(name, cases[name], Path(temp)) for name in ROOTS]
        render(paths, jar)
        files = {}
        for path in paths:
            svg, png = _images(path)
            marker = {
                "lua": b"luaL_openlibs",
                "bosch": b"bme280_dev",
                "sqlite": b"sqlite3_prepare_v2",
                "nanopb": b'class="link"',
            }[path.stem]
            if path.stem == "bosch" and svg.count(b'class="link"') != 2:
                raise ValueError(
                    "Expected device links to the interface and calibration types"
                )
            if marker not in svg:
                raise ValueError(f"Missing expected content in {path.stem}.svg")
            files[path.name] = path.read_bytes()
            files[path.with_suffix(".svg").name] = svg
            files[path.with_suffix(".png").name] = png
        report = json.loads((output / "results.json").read_bytes())
        if not report["chromium"]["exact"]:
            raise ValueError("Unverified candidate browser output")
        template = Path(__file__).with_name("benchmarks.html.j2").read_text()
        html = Template(template, autoescape=True).render(
            summary=MarkdownIt("commonmark", {"html": False})
            .enable("table")
            .render(corpus.with_suffix(".md").read_text()),
            views={
                "lua": "Lua standard library entry points",
                "bosch": "Bosch BME280 device, interface and calibration data",
                "sqlite": "SQLite prepared statements",
                "nanopb": "nanopb header dependencies",
            },
            notices=corpus.with_suffix(".txt").read_text(),
        )
        files["index.html"] = html.encode()
        write_outputs(output, files, set())


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
