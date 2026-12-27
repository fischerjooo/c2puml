"""Offline gallery checks with a stand-in renderer. CI also runs PlantUML."""

from base64 import b64decode
from pathlib import Path

import pytest

from scripts import render_examples

PIXEL = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"/>'


def test_gallery_only_publishes_this_run(tmp_path, monkeypatch):
    def render(files, jar, output):
        assert not output
        for path in files:
            path.with_suffix(".svg").write_bytes(SVG)
            path.with_suffix(".png").write_bytes(PIXEL)

    monkeypatch.setattr(render_examples, "render", render)
    monkeypatch.chdir(render_examples.ROOT)
    (tmp_path / "leftover.puml").write_text("keep")
    render_examples.build(tmp_path, None, False)

    html = (tmp_path / "diagram_index.html").read_text()
    assert "leftover" not in html
    assert (tmp_path / "leftover.puml").read_text() == "keep"
    assert not list(tmp_path.rglob("*.json"))
    for name in ("api/pump-api", "architecture/system"):
        for suffix in (".puml", ".svg", ".png"):
            assert f'href="{name}{suffix}"' in html
            assert (tmp_path / (name + suffix)).is_file()


def test_broken_render_preserves_previous_gallery(tmp_path, monkeypatch):
    def render(files, jar, output):
        (output / "sample.svg").write_bytes(SVG)
        (output / "sample.png").write_bytes(PIXEL[:-2])

    monkeypatch.setattr(render_examples, "render", render)
    (tmp_path / "sample.puml").write_text("@startuml\n@enduml\n")
    (tmp_path / "sample.png").write_bytes(PIXEL)
    (tmp_path / "diagram_index.html").write_text("keep")
    with pytest.raises(ValueError, match="Expected PNG"):
        render_examples.build(tmp_path, None, True)
    assert (tmp_path / "sample.png").read_bytes() == PIXEL
    assert (tmp_path / "diagram_index.html").read_text() == "keep"
    assert not (tmp_path / "sample.svg").exists()


def test_gallery_escapes_titles_and_nested_source_paths():
    html = render_examples.gallery({"I/O & <API>": [Path("nested/A & B#1.puml")]})
    assert b"I/O &amp; &lt;API&gt;" in html
    assert b"A &amp; B#1" in html
    assert b'href="nested/A%20%26%20B%231.puml"' in html
