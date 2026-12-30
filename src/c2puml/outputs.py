"""One write boundary for the CLI and the Python API."""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Collection, Iterable, Mapping
from itertools import chain
from pathlib import Path
from tempfile import mkdtemp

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
    """Standalone paths follow links. Batch destinations already exclude symlinks."""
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


def output_directory(output: Path, planned_files: Collection[Path] = ()) -> Path:
    """Resolve a directory and reject file ancestors without creating it."""
    base = output.resolve()
    for ancestor in (base, *base.parents):
        if ancestor in planned_files:
            raise ValueError(
                f"Output directory conflicts with an input file: {ancestor}"
            )
        if ancestor.exists():
            if not ancestor.is_dir():
                raise ValueError(f"Output directory is a file: {ancestor}")
            break
    return base


def validate_destinations(
    output: Path, names: Iterable[str], inputs: Collection[Path]
) -> set[str]:
    """Preflight a batch and return the names of existing regular files.

    Resolve the base once. Check each distinct subdirectory before its children,
    so no path below the output directory can redirect a write through a link.
    """
    base = output_directory(output, inputs)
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


def _require_writable(path: Path, *, directory: bool = False) -> None:
    # POSIX rename can replace a read-only file in a writable directory.
    if directory:
        while not path.exists() and path != path.parent:
            path = path.parent
        # Windows directory read-only attributes do not prohibit creating files.
        if os.name != "nt" and not os.access(path, os.W_OK | os.X_OK):
            raise PermissionError(f"Output directory is not writable: {path}")
    elif not path.stat().st_mode & 0o222 or not os.access(path, os.W_OK):
        raise PermissionError(f"Output is read-only: {path}")


def plan_writes(
    output: Path,
    contents: Mapping[str, str | bytes],
    inputs: Collection[Path],
    *,
    models: tuple[str, ...] = (),
) -> tuple[set[str], set[str]]:
    """Preflight replacements and skip unchanged diagrams, even on read-only media."""
    names = (*models, *contents) if models else contents
    existing = validate_destinations(output, names, inputs)
    unchanged = set()
    directories = set()
    for name in names:
        target = output / name
        if name in existing:
            if name.endswith(".puml"):
                data = contents[name]
                if target.read_bytes() == (
                    data.encode("utf-8") if isinstance(data, str) else data
                ):
                    unchanged.add(name)
                    continue
            _require_writable(target)
        directories.add(target.parent)
    if directories:
        directories.add(output)  # Staging also needs a writable base.
        for directory in sorted(directories):
            _require_writable(directory, directory=True)
    return existing, unchanged


def write_model(path: Path, data: bytes) -> None:
    """Replace one model at its resolved path, retaining custom output names."""
    target = path.resolve()
    existing = _exists(target, directory=False)
    if existing:
        _require_writable(target)
    _commit(target.parent, {target.name: data}, {target.name} if existing else set())


def write_outputs(
    output: Path, contents: dict[str, bytes], inputs: Collection[Path]
) -> None:
    """Stage a complete batch. Restore prior files if a later replacement fails."""
    existing, unchanged = plan_writes(output, contents, inputs)
    if unchanged:
        contents = {
            name: data for name, data in contents.items() if name not in unchanged
        }
    if not contents:
        return
    output.mkdir(parents=True, exist_ok=True)
    _commit(output, contents, existing)


def _commit(output: Path, contents: dict[str, bytes], existing: set[str]) -> None:
    """Stage on the destination filesystem and close files before replacement."""
    stage = Path(mkdtemp(dir=output))
    keep_backups = False
    try:
        changes = []
        for i, (name, data) in enumerate(contents.items()):
            target = output / name
            staged = stage / str(i)
            if staged.write_bytes(data) != len(data):
                raise OSError(f"Incomplete write for {target}")
            backup = None
            if name in existing:
                if len(contents) > 1:
                    backup = stage / f"old-{i}"
                    shutil.copy2(target, backup)
                staged.chmod(target.stat().st_mode & 0o777)
            changes.append((staged, target, backup))

        created = {output}
        attempted = 0
        try:
            for staged, target, _backup in changes:
                if target.parent not in created:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    created.add(target.parent)
                attempted += 1
                os.replace(staged, target)
        except BaseException as failure:
            if len(changes) == 1:
                # One replacement leaves a complete file and has no backup.
                raise
            keep_backups = True
            errors = []
            for index in reversed(range(attempted)):
                staged, target, backup = changes[index]
                try:
                    # An interrupt can arrive just after replace moved the file.
                    if staged.exists():
                        continue
                    if backup is None:
                        target.unlink(missing_ok=True)
                    else:
                        os.replace(backup, target)
                except OSError as exc:
                    action = (
                        f"restore {target} from {backup}"
                        if backup
                        else f"remove {target}"
                    )
                    errors.append(f"{action}: {exc}")
            if errors:
                raise OSError(
                    f"Output update failed ({failure!r}). Incomplete rollback. "
                    f"Staging directory: {stage}. " + "; ".join(errors)
                ) from failure
            keep_backups = False
            raise
    finally:
        if not keep_backups:
            shutil.rmtree(stage)
