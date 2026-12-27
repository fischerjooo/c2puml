"""Renderer command bounds and all-or-nothing publication, without a JVM."""

from __future__ import annotations

import subprocess
from collections import defaultdict
from pathlib import Path
from threading import Barrier

import pytest

from scripts import render_examples as gallery
from tests.test_tooling import PIXEL, SVG


def test_parallel_formats_use_bounded_ordered_commands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(gallery, "_cpu_count", lambda: 4)
    commands: dict[str, list[Path]] = defaultdict(list)
    first_call = Barrier(2, timeout=5)

    def invoke(command: list, *, check: bool, timeout: int) -> None:
        assert check and 0 < timeout <= 300
        assert command[command.index("-o") + 1] == tmp_path
        fmt = next(arg for arg in ("-tpng", "-tsvg") if arg in command)
        batch = command[command.index(fmt) + 1 :]
        assert 1 <= len(batch) <= 128
        assert len(subprocess.list2cmdline(command).encode("utf-16-le")) < 65536
        if fmt not in commands:
            first_call.wait()
        commands[fmt].extend(batch)

    monkeypatch.setattr(gallery.subprocess, "run", invoke)
    paths = [tmp_path / f"{'a' * 195} {i}.puml" for i in range(400)]
    gallery.render(paths, tmp_path / "my renderer.jar", tmp_path)
    assert commands == {"-tpng": paths, "-tsvg": paths}


@pytest.mark.parametrize("reason", ["timeout", "exit"])
def test_renderer_error_identifies_affected_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    def fail(command: list, **kwargs: object) -> None:
        assert command[-1].name == "example.puml"
        if reason == "timeout":
            raise subprocess.TimeoutExpired(command, 180)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(gallery, "_cpu_count", lambda: 1)
    monkeypatch.setattr(gallery.subprocess, "run", fail)
    paths = [tmp_path / "example.puml"] * 128 + [tmp_path / "never.puml"]
    with pytest.raises(ValueError, match=r"PlantUML.*example.puml"):
        gallery.render(paths, None)


@pytest.mark.parametrize(
    ("svg", "png"),
    [
        (b"<svg>", PIXEL),
        (b'<?xml version="1.0" encoding="unknown"?><svg/>', PIXEL),
        (b"<html />", PIXEL),
        (SVG, PIXEL[:8] + PIXEL[-12:]),
        (SVG, PIXEL[:44] + b"\x00" + PIXEL[45:]),
        (SVG, None),
    ],
    ids=["malformed-xml", "encoding", "wrong-root", "empty-png", "checksum", "missing"],
)
def test_missing_or_corrupt_image_rejects_the_whole_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, svg: bytes, png: bytes | None
) -> None:
    for name in ("a", "b"):
        (tmp_path / f"{name}.puml").write_text("@startuml\n@enduml\n")
    (tmp_path / "diagram_index.html").write_text("last good build")

    def render(files: list[Path], jar: Path | None, output: Path) -> None:
        (output / "a.svg").write_bytes(SVG)
        (output / "a.png").write_bytes(PIXEL)
        (output / "b.svg").write_bytes(svg)
        if png is not None:
            (output / "b.png").write_bytes(png)

    monkeypatch.setattr(gallery, "render", render)
    with pytest.raises(ValueError, match="b.puml"):
        gallery.build(tmp_path, None, True)
    assert (tmp_path / "diagram_index.html").read_text() == "last good build"
    assert not list(tmp_path.glob("*.svg"))
    assert not list(tmp_path.glob("*.png"))


def test_existing_uses_only_top_level_files_and_preserves_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "device.v2.puml"
    source.write_bytes(b"@startuml\n@enduml\n")
    nested = tmp_path / "ignored.puml"
    nested.mkdir()
    (nested / "child.puml").touch()

    def render(files: list[Path], jar: Path | None, output: Path) -> None:
        assert files == [source]
        assert output != tmp_path
        (output / "device.v2.svg").write_bytes(SVG)
        (output / "device.v2.png").write_bytes(PIXEL)

    monkeypatch.setattr(gallery, "render", render)
    gallery.build(tmp_path, None, True)
    assert source.read_bytes() == b"@startuml\n@enduml\n"
    assert source.with_suffix(".svg").read_bytes() == SVG
    assert source.with_suffix(".png").read_bytes() == PIXEL
    assert b"device.v2.svg" in (tmp_path / "diagram_index.html").read_bytes()
