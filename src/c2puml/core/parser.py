"""Parse individual translation units and combine them into a project."""

from __future__ import annotations

import logging
import os
import posixpath
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from copy import copy
from functools import partial
from pathlib import Path
from typing import Optional

from ..config import Config
from ..models import FileModel, Function, ProjectModel
from ..outputs import protect_inputs
from ..references import (
    IncludeGraph,
    include_paths,
    ordered_headers,
    qualify_shared_tags,
    typedef_names,
)
from ..utils import read_source
from .declarations import extract_declarations
from .parser_tokenizer import SourceError
from .preprocessor import (
    _MAX_INCLUDE_WARNINGS,
    ConditionalError,
    ParseWarning,
    PreprocessorManager,
    log_parse_warning,
    parse_warnings,
)
from .verifier import ModelVerifier
from .workers import Source, parse_files

_SKIP_DIRS = ("__pycache__", "node_modules")
_EXTENSIONS = {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hxx"}
_logger = logging.getLogger(__name__)


class DuplicateFilenameError(RuntimeError):
    """Two distinct source files cannot share a model key."""


def _warn_shadowed(
    file: FileModel, files: dict[str, FileModel], excluded: set[str]
) -> None:
    """Check only quoted paths known to have been filtered from these inputs."""
    if not file._quoted_includes:
        return
    parent = posixpath.dirname(file.file_path.replace("\\", "/"))
    count = 0
    for name, line in file._quoted_includes.items():
        spelling = name.replace("\\", "/")
        local = posixpath.normpath(posixpath.join(parent, spelling))
        if local not in excluded:
            continue
        target = files.get(posixpath.basename(spelling))
        if (
            target is None
            or target is file
            or posixpath.normpath(target.file_path.replace("\\", "/")) == local
        ):
            continue
        count += 1
        if count > _MAX_INCLUDE_WARNINGS:
            log_parse_warning(
                file.file_path,
                line,
                "Further local header conflicts in this file suppressed.",
            )
            break
        _logger.warning(
            "%s:%d: Model uses %s by basename. Local header %s is outside the "
            "selection. Check source folders and filters.",
            file.file_path,
            line,
            target.file_path,
            local,
            extra={"c2puml_location": (file.file_path, line), "c2puml_shadowed": True},
        )


def _resolve_handlers(files: dict[str, FileModel]) -> None:
    """A bare function typedef declares a function even across includes."""
    names = {name for file in files.values() for name in file._function_types}
    if not any(
        isinstance(t, Function)
        for f in files.values()
        for t in f._function_types.values()
    ):
        return
    owners: dict[str, set[str]] = {}
    for file in files.values():
        for name in typedef_names(file):
            if name in names:
                owners.setdefault(name, set()).add(file.name)
    graph = IncludeGraph({key: tuple(include_paths(key, files)) for key in files})

    order = ordered_headers(files.values())

    def resolve(source: str, name: str) -> Function | None:
        # Each bare alias binds in its own header, not in the final consumer.
        seen = set()
        while name in owners and (source, name) not in seen:
            seen.add((source, name))
            visible = graph.visible(source, owners[name])
            if not visible:
                visible = graph.common_predecessor(source, owners[name], order)
            if len(visible) != 1:
                return None
            source = visible.pop()
            target = files[source]._function_types.get(name)
            if not isinstance(target, str):
                return target
            name = target
        return None

    for file in files.values():
        handlers: dict[int, list[Function]] = defaultdict(list)
        prototypes: dict[str, Function | None] = {}
        converted = set()
        for index, (position, name) in file._possible_handlers.items():
            if name not in owners:
                continue
            item = file.globals[index]
            if item.type not in (name, f"extern {name}", f"static {name}"):
                continue
            if name not in prototypes:
                prototypes[name] = resolve(file.name, name)
            prototype = prototypes[name]
            if prototype is None:
                continue
            fn = copy(prototype)
            fn.parameters = [copy(arg) for arg in prototype.parameters]
            fn.name = item.name
            fn.return_type = item.type.removesuffix(name) + fn.return_type
            fn.is_static = item.type.startswith("static ")
            handlers[position].append(fn)
            converted.add(index)
        if handlers:
            functions = []
            for position, original in enumerate(file.functions):
                functions.extend(handlers.get(position, []))
                functions.append(original)
            functions.extend(handlers.get(len(file.functions), []))
            file.functions = functions
            file.globals = [
                item for i, item in enumerate(file.globals) if i not in converted
            ]


def _assemble(
    name: str,
    folder: str,
    files: Iterable[FileModel],
    excluded: set[str],
    *,
    sort: bool = True,
) -> ProjectModel:
    """Collect translation units and resolve references once across the project."""
    model = ProjectModel(name, folder)
    for file in files:
        previous = model.files.get(file.name)
        if previous is not None:
            advice = (
                "Both files have the same source-relative path. Select one source "
                "folder or use a common parent with file_filters.exclude."
                if previous.relative_path == file.relative_path
                else "Use file_filters.exclude to exclude one source-relative path."
            )
            raise DuplicateFilenameError(
                f"Duplicate filename detected: {file.name!r} from {previous.file_path!r} "
                f"and {file.file_path!r}. {advice} Diagram roots apply after parsing."
            )
        model.files[file.name] = file
    if sort:
        model.files = dict(sorted(model.files.items()))
    _resolve_handlers(model.files)
    qualify_shared_tags(model.files)
    model.update_uses_fields()
    for file in model.files.values():
        if excluded:
            _warn_shadowed(file, model.files, excluded)
        file._possible_handlers.clear()
        file._function_types.clear()
        file._quoted_includes = None
        # Match the order of dictionary keys in a saved and reloaded model.
        for key in (
            "structs",
            "enums",
            "unions",
            "aliases",
            "anonymous_relationships",
        ):
            records = getattr(file, key)
            if len(records) > 1:
                setattr(file, key, dict(sorted(records.items())))
        for children in file.anonymous_relationships.values():
            children.sort()
    ModelVerifier().verify_model(model)
    return model


def source_directory(source: str) -> Path:
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Source folder must be a non-empty string")
    root = Path(source).resolve()
    if not root.exists():
        raise ValueError(f"Source folder not found: {root}")
    if not root.is_dir():
        raise ValueError(f"Source folder must be a directory, got: {root}")
    return root


class CParser:
    """Extract file-scope declarations from C sources and headers."""

    def __init__(self):
        self.preprocessor = PreprocessorManager()

    def parse_project(
        self,
        source_folder: str,
        recursive_search: bool = True,
        config: Optional[Config] = None,
    ) -> ProjectModel:
        """Read a single folder and resolve references across its files."""
        root = source_directory(source_folder)
        excluded: set[str] = set()
        files = self._parse_folders([root], recursive_search, config, excluded)
        return _assemble(root.name or "project", str(root), files, excluded, sort=False)

    def _parse_folders(
        self,
        roots: list[Path],
        recursive: bool,
        config: Optional[Config],
        excluded: set[str] | None = None,
    ) -> Iterator[FileModel]:
        """Read each selected path once and preserve discovery order across workers."""

        def sources() -> Iterator[Source]:
            seen: set[str] = set()
            for root in roots:
                for path, relative in self._find_c_files(root, recursive):
                    if config is not None and not config.includes_file(relative):
                        if excluded is not None:
                            excluded.add(path.replace("\\", "/"))
                        continue
                    if len(roots) > 1:
                        if path in seen:
                            continue
                        seen.add(path)
                    yield path, relative

        defines = config.defines if config else None
        jobs = config.jobs if config else "auto"
        # Custom parsers may own non-picklable state or depend on local side effects.
        if jobs == "auto" and type(self) is not CParser:
            jobs = 1
        for model, notices in parse_files(
            partial(self._parse_input, defines=defines), sources(), jobs
        ):
            for notice in notices:
                log_parse_warning(*notice)
            yield model

    def _parse_input(
        self, source: Source, defines: dict[str, str | int | bool] | None
    ) -> tuple[FileModel, list[ParseWarning]]:
        path, relative = source
        notices: list[ParseWarning] = []
        token = parse_warnings.set(notices)
        try:
            return self.parse_file(path, relative, defines=defines), notices
        except SourceError:
            raise
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Failed to parse {path}: {exc}") from exc
        finally:
            parse_warnings.reset(token)

    @staticmethod
    def _find_c_files(root: Path, recursive: bool) -> Iterator[Source]:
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
                        if recursive and name not in _SKIP_DIRS:
                            pending.append((entry.path, prefix + name, True))
                    elif os.path.splitext(name)[1] in _EXTENSIONS and (
                        entry.is_file(follow_symlinks=False)
                        or (entry.is_symlink() and os.path.isfile(entry.path))
                    ):
                        pending.append((entry.path, prefix + name, False))

    def parse_file(
        self, file_path: str | Path, relative_path: str, defines=None
    ) -> FileModel:
        """Read a translation unit using the same parser as in-memory inputs."""
        path = os.fspath(file_path)
        model = self.parse_source(read_source(path), path, defines=defines)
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
        order: list[str] = []
        quoted: dict[str, int] = {}
        try:
            active, includes, macros = self.preprocessor.prepare(
                source.removeprefix("\ufeff"),
                defines,
                include_order=order,
                quoted=quoted,
                filename=filename,
            )
        except ConditionalError as exc:
            raise ConditionalError(f"{filename}: {exc}") from exc
        model = FileModel(
            file_path=filename,
            name=name,
            relative_path=filename,
            includes=includes,
            include_order=order if len(order) > 1 else [],
            macros=macros,
        )
        model._quoted_includes = quoted or None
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
        config: Optional[Config] = None,
    ) -> str:
        model = self.parse_model(source_folders, recursive_search, config)
        protect_inputs(
            Path(output_file),
            config._inputs if config else (),
            (file.file_path for file in model.files.values()),
        )
        try:
            model.save(output_file)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Failed to save model to {output_file}: {exc}") from exc
        return output_file

    def parse_model(
        self,
        source_folders: list[str],
        recursive_search: bool = True,
        config: Optional[Config] = None,
        *,
        require_all: bool = False,
    ) -> ProjectModel:
        """Resolve types across folders. Set require_all to reject partial input."""
        if not isinstance(source_folders, list):
            raise TypeError("source_folders must be a list of strings")
        if not source_folders:
            raise ValueError("At least one source folder must be provided")
        if not all(isinstance(folder, str) for folder in source_folders):
            raise TypeError("All source folders must be strings")
        if not all(folder.strip() for folder in source_folders):
            raise ValueError("Source folders cannot be empty or whitespace")

        errors = []
        roots = []
        for folder in source_folders:
            try:
                roots.append(source_directory(folder))
            except (ValueError, OSError) as exc:
                if len(source_folders) == 1:
                    raise
                errors.append(str(exc))

        if errors and require_all:
            raise ValueError("\n".join(errors))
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

        excluded: set[str] = set()
        files = self.c_parser._parse_folders(roots, recursive_search, config, excluded)
        name = config.project_name if config else "C_Project"
        model = _assemble(name, ",".join(source_folders), files, excluded)
        _logger.info(
            "Parsed %d files in %d source folders",
            len(model.files),
            len(source_folders),
        )
        return model

    def parse_sources(
        self, sources: Mapping[str, str], config: Optional[Config] = None
    ) -> ProjectModel:
        """Parse logical paths and C text into a raw model without file I/O.

        File filters and build definitions apply before type resolution.
        Transformations and rendering remain separate, as in parse_model().
        """
        if not isinstance(sources, Mapping):
            raise TypeError(
                "sources must map filenames to C text. Use convert() for a single string."
            )

        excluded: set[str] = set()

        def files() -> Iterator[FileModel]:
            defines = config.defines if config else None
            for path, text in sources.items():
                if not isinstance(path, str):
                    raise TypeError("Source filenames must be strings")
                path = path.replace("\\", "/")
                if config is None or config.includes_file(path):
                    yield self.c_parser.parse_source(text, path, defines=defines)
                else:
                    excluded.add(posixpath.normpath(path))

        return _assemble(
            config.project_name if config else "C_Project", ".", files(), excluded
        )
