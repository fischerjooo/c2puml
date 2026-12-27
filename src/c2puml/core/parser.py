"""Parse individual translation units and combine them into a project."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from ..models import FileModel, ProjectModel
from ..utils import read_source
from .declarations import extract_declarations
from .preprocessor import ConditionalError, PreprocessorManager
from .verifier import ModelVerifier

if TYPE_CHECKING:
    from ..config import Config


_EXTENSIONS = {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hxx"}
_logger = logging.getLogger(__name__)


class DuplicateFilenameError(RuntimeError):
    """Two distinct source files cannot share a model key."""


def _add_file(files, file):
    previous = files.setdefault(file.name, file)
    if previous.file_path != file.file_path:
        raise DuplicateFilenameError(
            f"Duplicate filename detected: '{file.name}' from '{file.file_path}' "
            f"and '{previous.file_path}'. Use file_filters to select one relative path."
        )


def finalize_model(model: ProjectModel) -> ProjectModel:
    """Resolve references and normalize mappings before exposing the model."""
    model.update_uses_fields()
    for file in model.files.values():
        # Match the order of dictionary keys in a saved and reloaded model.
        for key in (
            "structs",
            "enums",
            "unions",
            "aliases",
            "anonymous_relationships",
        ):
            setattr(file, key, dict(sorted(getattr(file, key).items())))
        for children in file.anonymous_relationships.values():
            children.sort()
    ModelVerifier().verify_model(model)
    return model


class CParser:
    """Extract file-scope declarations from C sources and headers."""

    def __init__(self):
        self.preprocessor = PreprocessorManager()

    def parse_project(
        self,
        source_folder: str,
        recursive_search: bool = True,
        config: Config | None = None,
    ) -> ProjectModel:
        """Read a single folder and resolve references across its files."""
        root = self._folder(source_folder)
        model = ProjectModel(root.name or "project", str(root))
        for file in self._parse_folders([root], recursive_search, config):
            _add_file(model.files, file)
        return finalize_model(model)

    @staticmethod
    def _folder(source):
        if not isinstance(source, str) or not source.strip():
            raise ValueError("Source folder must be a non-empty string")
        root = Path(source).resolve()
        if not root.exists():
            raise ValueError(f"Source folder not found: {root}")
        if not root.is_dir():
            raise ValueError(f"Source folder must be a directory, got: {root}")
        return root

    def _parse_folders(
        self, roots: list[Path], recursive: bool, config: Config | None
    ) -> Iterator[FileModel]:
        """Read each selected path once and preserve discovery order across workers."""

        def sources() -> Iterator[tuple[str, str]]:
            seen: set[str] = set()
            for root in roots:
                for path, relative in self._find_c_files(root, recursive):
                    if config is not None and not config._should_include_file(relative):
                        continue
                    if len(roots) > 1:
                        if path in seen:
                            continue
                        seen.add(path)
                    yield path, relative

        defines = config.defines if config else None
        jobs = config.jobs if config else 1
        workers = min(jobs, os.cpu_count() or 1) if jobs > 1 else 1
        if workers == 1:
            for source in sources():
                yield self._parse_input(source, defines)
            return

        # ProcessPoolExecutor.map queues its whole iterable on older Python.
        # Bound both queued paths and completed models waiting for earlier files.
        from concurrent.futures import ProcessPoolExecutor
        from itertools import islice, repeat

        if os.name == "nt":
            workers = min(workers, 61)  # ProcessPoolExecutor's Windows limit.
        paths = sources()
        batch = list(islice(paths, workers * 64))
        workers = min(workers, len(batch))
        if workers < 2:
            for source in batch:
                yield self._parse_input(source, defines)
            return
        with ProcessPoolExecutor(max_workers=workers) as pool:
            while batch:
                chunk = max(1, len(batch) // (workers * 4))
                yield from pool.map(
                    self._parse_input, batch, repeat(defines), chunksize=chunk
                )
                batch = list(islice(paths, workers * 64))

    def _parse_input(
        self, source: tuple[str, str], defines: dict[str, str | int | bool] | None
    ) -> FileModel:
        path, relative = source
        try:
            return self.parse_file(Path(path), relative, defines=defines)
        except ConditionalError:
            raise
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Failed to parse {path}: {exc}") from exc

    @staticmethod
    def _find_c_files(root: Path, recursive: bool) -> Iterator[tuple[str, str]]:
        """Stream sorted paths without a second stat or a global path sort."""
        pending = [(str(root), "", True)]
        while pending:
            path, relative, directory = pending.pop()
            if not directory:
                yield path, relative
                continue
            prefix = relative + "/" if relative else ""
            with os.scandir(path) as entries:
                for entry in sorted(
                    entries, key=lambda e: os.path.normcase(e.name), reverse=True
                ):
                    name = entry.name
                    if name.startswith("."):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if recursive and name not in ("__pycache__", "node_modules"):
                            pending.append((entry.path, prefix + name, True))
                    elif os.path.splitext(name)[1] in _EXTENSIONS and (
                        entry.is_file(follow_symlinks=False)
                        or (entry.is_symlink() and os.path.isfile(entry.path))
                    ):
                        pending.append((entry.path, prefix + name, False))

    def parse_file(
        self, file_path: Path, relative_path: str, defines=None
    ) -> FileModel:
        """Read a translation unit using the same parser as in-memory inputs."""
        path = file_path if isinstance(file_path, Path) else Path(file_path)
        model = self.parse_source(read_source(path), str(path), defines=defines)
        model.relative_path = relative_path
        return model

    def parse_source(
        self, source: str, filename: str = "main.c", *, defines=None
    ) -> FileModel:
        """Parse one in-memory C translation unit without reading any files."""
        if not isinstance(source, str):
            raise TypeError("source must be a string")
        name = Path(filename).name if isinstance(filename, str) else ""
        if not name or not filename.strip():
            raise ValueError("filename must be a non-empty filename")
        try:
            active, includes, macros = self.preprocessor.prepare(
                source.removeprefix("\ufeff"), defines
            )
        except ConditionalError as exc:
            raise ConditionalError(f"{filename}: {exc}") from exc
        model = FileModel(
            file_path=filename,
            name=name,
            relative_path=filename,
            includes=includes,
            macros=macros,
        )
        extract_declarations(active, model)
        return model


class Parser:
    """Parse one or more source folders, optionally saving the JSON model."""

    def __init__(self):
        self.c_parser = CParser()

    def parse(
        self,
        source_folders: list[str],
        output_file: str = "model.json",
        recursive_search: bool = True,
        config: Config | None = None,
    ) -> str:
        model = self.parse_model(source_folders, recursive_search, config)
        try:
            model.save(output_file)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Failed to save model to {output_file}: {exc}") from exc
        return output_file

    def parse_model(
        self,
        source_folders: list[str],
        recursive_search: bool = True,
        config: Config | None = None,
    ) -> ProjectModel:
        """Resolve types across all source folders before verifying the model."""
        if not isinstance(source_folders, list):
            raise TypeError("source_folders must be a list of strings")
        if not source_folders:
            raise ValueError("At least one source folder must be provided")
        if not all(isinstance(folder, str) for folder in source_folders):
            raise TypeError("All source folders must be strings")
        if not all(folder.strip() for folder in source_folders):
            raise ValueError("Source folders cannot be empty or whitespace")

        files: dict[str, FileModel] = {}
        errors = []
        roots = []
        for folder in source_folders:
            try:
                roots.append(self.c_parser._folder(folder))
            except (ValueError, OSError) as exc:
                if len(source_folders) == 1:
                    raise
                errors.append(str(exc))

        if len(errors) == len(source_folders):
            raise RuntimeError(
                "All source folders failed to parse:\n" + "\n".join(errors)
            )
        if errors:
            _logger.warning(
                "Failed to parse %d out of %d source folders:\n%s",
                len(errors),
                len(source_folders),
                "\n".join(errors),
            )

        for file in self.c_parser._parse_folders(roots, recursive_search, config):
            _add_file(files, file)
        model = ProjectModel(
            getattr(config, "project_name", "C_Project"),
            ",".join(source_folders),
            dict(sorted(files.items())),
        )
        _logger.info(
            "Parsed %d files in %d source folders", len(files), len(source_folders)
        )
        return finalize_model(model)
