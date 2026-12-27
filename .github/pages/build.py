"""Build the standalone guide pages from the same Markdown used on GitHub."""

from __future__ import annotations

import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from c2puml import __version__

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPO = "https://github.com/fischerjooo/c2puml"
GALLERY = "artifacts/output_example/"
GUIDES = {
    "docs/configuration.md": (
        "CLI & configuration",
        "Select roots, set macros and filter or rename symbols.",
    ),
    "docs/specification.md": (
        "Python API",
        "Extract declarations and generate diagrams in memory or from files.",
    ),
    "docs/puml_template.md": (
        "Templates",
        "Format signatures, choose relationships or supply a Jinja layout.",
    ),
    "examples/controller/README.md": (
        "Examples",
        "Compare build variants, API views and include graphs.",
    ),
    "docs/ci.md": ("CI guide", "Check diagrams in GitHub Actions, Jenkins or Python."),
}
PREVIEWS = {
    "system.svg": "architecture/system",
    "pump-api.svg": "api/pump-api",
    "packet.svg": "packet/packet",
    "packet-time.svg": "timestamped/packet-time",
}


def page(source: str) -> str:
    return (
        "examples.html" if source.endswith("README.md") else Path(source).stem + ".html"
    )


def code_block(code: str, language: str, _attrs: str = "") -> str:
    try:
        lexer = get_lexer_by_name(language)
    except ClassNotFound:
        return ""  # Fall back to the Markdown renderer's escaped text.
    return highlight(code, lexer, HtmlFormatter(nowrap=True))


def resolve(source: Path, url: str) -> str:
    """Map repository links to local guides, the rendered gallery or GitHub."""
    path, _, fragment = url.partition("#")
    if not path or urlsplit(url).scheme:
        return url
    target = (source.parent / unquote(path)).resolve()
    rel = target.relative_to(ROOT).as_posix()
    if not target.exists():
        raise ValueError(f"{source.name} links to missing {rel}")
    if rel in GUIDES:
        base = page(rel)
    elif rel.startswith("examples/controller/") and target.name in PREVIEWS:
        base = GALLERY + PREVIEWS[target.name] + ".svg"
    else:
        section = "tree" if target.is_dir() else "blob"
        base = f"{REPO}/{section}/main/{rel}"
    return base + ("#" + fragment if fragment else "")


def guide(source: Path) -> tuple[str, list[tuple[str, str]]]:
    markdown = MarkdownIt(
        "commonmark", {"html": False, "highlight": code_block}
    ).enable("table")
    tokens = markdown.parse(source.read_text(encoding="utf-8"))
    sections = []
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            title = tokens[i + 1].content
            slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
            token.attrSet("id", slug)
            if token.tag == "h2":
                sections.append((slug, title.replace("`", "")))
        for child in token.children or ():
            for attr in ("href", "src"):
                url = child.attrGet(attr)
                if isinstance(url, str):
                    child.attrSet(attr, resolve(source, url))
    return markdown.renderer.render(tokens, markdown.options, {}), sections


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.urls: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if value and name in ("href", "src"):
                self.urls.add(value)
            if name == "id" and value:
                if value in self.ids:
                    raise ValueError(f"Duplicate ID {value!r}")
                self.ids.add(value)


def check(pages: dict[str, str], gallery: Path) -> None:
    """Fail the diagram job before publishing broken pages or example links."""
    links = {}
    for name, html in pages.items():
        doc = Links()
        doc.feed(html)
        links[name] = doc
    for name, doc in links.items():
        for url in doc.urls:
            parts = urlsplit(url)
            if parts.scheme or parts.netloc:
                continue
            path = unquote(parts.path) or name
            if path.startswith(GALLERY):
                ok = (gallery / path.removeprefix(GALLERY)).is_file()
            elif path in (
                "artifacts/coverage/htmlcov/index.html",
                "artifacts/test_reports/test_summary.html",
            ):
                continue  # These two reports are verified when assembling Pages.
            else:
                ok = path in links and (
                    not parts.fragment or parts.fragment in links[path].ids
                )
            if not ok:
                raise ValueError(f"{name} has a broken link to {url}")


def build(output: Path, gallery: Path) -> None:
    env = Environment(
        loader=FileSystemLoader(HERE), autoescape=True, undefined=StrictUndefined
    )
    studio = json.loads((ROOT / "studio/package.json").read_text(encoding="utf-8"))
    env.globals.update(
        repo=REPO,
        studio_url=f"https://fischerjooo.github.io/c2puml/playground/?studio={studio['version']}",
        gallery=GALLERY,
        version=__version__,
        code_block=code_block,
        guides={page(path): details for path, details in GUIDES.items()},
    )
    pages = {"index.html": env.get_template("index.html").render(current="index.html")}
    for path, (label, _) in GUIDES.items():
        html, sections = guide(ROOT / path)
        pages[page(path)] = env.get_template("guide.html").render(
            current=page(path), label=label, source=path, html=html, sections=sections
        )
    check(pages, gallery)
    output.mkdir(parents=True, exist_ok=True)
    for name, html in pages.items():
        (output / name).write_text(html, encoding="utf-8")
    print(f"Checked {len(pages)} pages and their local links.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gallery", type=Path, default=ROOT / "artifacts/output_example"
    )
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.output, args.gallery)
