"""One write boundary for the CLI and the Python API."""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Collection, Iterable
from itertools import chain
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


def _exists(path: Path, *, directory: bool) -> bool:
    """Check one destination component without following links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or (
        hasattr(path, "is_junction") and path.is_junction()
    ):
        raise ValueError(f"Output path contains a symbolic link: {path}")
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode):
        raise ValueError(f"Output file and directory conflict: {path}")
    return True


def protect_inputs(
    target: Path,
    inputs: Collection[Path],
    sources: Iterable[str | Path] = (),
    *,
    replace: bool = False,
) -> None:
    """Direct saves follow links and truncate files. Staged writes replace entries."""
    if not replace:
        target = target.resolve()
    if target in inputs:
        raise ValueError(f"Output would overwrite an input file: {target}")
    if replace:
        return
    try:
        destination = target.stat()
    except FileNotFoundError:
        return
    for source in chain(inputs, sources):
        try:
            same = os.path.samestat(destination, os.stat(source))
        except FileNotFoundError:
            continue
        if same:
            raise ValueError(f"Output would overwrite an input file: {source}")


def validate_destinations(
    output: Path, names: Iterable[str], inputs: Collection[Path]
) -> set[str]:
    """Preflight a batch and return the names of existing regular files.

    Resolve the base once. Check each distinct subdirectory before its children,
    so no path below the output directory can redirect a write through a link.
    """
    base = output.resolve()
    for ancestor in (base, *base.parents):
        if ancestor.exists():
            if not ancestor.is_dir():
                raise ValueError(f"Output directory is a file: {ancestor}")
            break

    files: set[str] = set()
    folders: set[str] = set()
    checked: set[Path] = set()
    existing: set[str] = set()
    for name in names:
        key = safe_relative_path(name, "").casefold()
        if key in files or key in folders:
            raise ValueError(f"Multiple outputs target {name!r}")
        files.add(key)

        parent = base
        for part in name.split("/")[:-1]:
            parent /= part
            if parent in checked:
                continue
            folder = parent.relative_to(base).as_posix().casefold()
            if folder in files:
                raise ValueError(f"Output path conflicts with another file: {name}")
            folders.add(folder)
            _exists(parent, directory=True)
            checked.add(parent)

        target = base / name
        protect_inputs(target, inputs, replace=True)
        if _exists(target, directory=False):
            existing.add(name)
    return existing


def write_outputs(
    output: Path, contents: dict[str, bytes], inputs: Collection[Path]
) -> None:
    """Stage a complete batch. Restore prior files if a later replacement fails."""
    existing = validate_destinations(output, contents, inputs)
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
                and name in existing
                and target.read_bytes() == data
            ):
                continue
            staged = stage / str(i)
            staged.write_bytes(data)
            backup = None
            if name in existing:
                backup = stage / f"old-{i}"
                shutil.copy2(target, backup)
                shutil.copymode(target, staged)
            changes.append((staged, target, backup))

        applied = []
        created = {output}
        try:
            for staged, target, backup in changes:
                if target.parent not in created:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    created.add(target.parent)
                os.replace(staged, target)
                applied.append((target, backup))
        except OSError:
            for target, backup in reversed(applied):
                if backup is None:
                    target.unlink()
                else:
                    os.replace(backup, target)
            raise
