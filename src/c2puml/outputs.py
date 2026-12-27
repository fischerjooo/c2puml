"""One write boundary for the CLI and the Python API."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)
_INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f]')


def safe_relative_path(name: str, suffix: str) -> str:
    """Use portable paths, even when diagrams are generated on Linux for Windows."""
    for part in name.split("/"):
        if (
            not part
            or part.startswith(".")
            or part.endswith((" ", "."))
            or _INVALID.search(part)
            or _RESERVED.match(part)
        ):
            raise ValueError(f"Invalid output filename {name!r}")
    if not name.endswith(suffix):
        raise ValueError(f"Expected a {suffix} filename, got {name!r}")
    return name


def validate_destinations(output: Path, names, inputs) -> None:
    """Reject conflicts, including a file used as another output's directory."""
    for ancestor in (output, *output.parents):
        if ancestor.exists():
            if not ancestor.is_dir():
                raise ValueError(f"Output directory is a file: {ancestor}")
            break
    files = set()
    folders = set()
    for name in names:
        key = safe_relative_path(name, "").casefold()
        for parent in Path(key).parents:
            if parent.as_posix() in files:
                raise ValueError(f"Output path conflicts with another file: {name}")
            folders.add(parent.as_posix())
        if key in files or key in folders:
            raise ValueError(f"Multiple outputs target {name!r}")
        files.add(key)
        target = output / name
        if target.resolve() in inputs:
            raise ValueError(f"Output would overwrite an input file: {target}")
        for path in (target, *target.parents):
            if path == output:
                break
            if path.is_symlink() or (
                hasattr(path, "is_junction") and path.is_junction()
            ):
                raise ValueError(f"Output path contains a symbolic link: {path}")
            if path.exists() and not (
                path.is_file() if path == target else path.is_dir()
            ):
                raise ValueError(f"Output file and directory conflict: {path}")


def write_outputs(output: Path, contents: dict[str, bytes], inputs) -> None:
    """Stage a complete batch. Restore prior files if a later replacement fails."""
    validate_destinations(output, contents, inputs)
    if not contents:
        return
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        changes = []
        for i, (name, data) in enumerate(contents.items()):
            target = output / name
            if (
                name.endswith(".puml")
                and target.is_file()
                and target.read_bytes() == data
            ):
                continue
            staged = stage / str(i)
            staged.write_bytes(data)
            backup = None
            if target.is_file():
                backup = stage / f"old-{i}"
                shutil.copy2(target, backup)
                shutil.copymode(target, staged)
            changes.append((staged, target, backup))

        applied = []
        try:
            for staged, target, backup in changes:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, target)
                applied.append((target, backup))
        except OSError:
            for target, backup in reversed(applied):
                if backup is None:
                    target.unlink()
                else:
                    os.replace(backup, target)
            raise
