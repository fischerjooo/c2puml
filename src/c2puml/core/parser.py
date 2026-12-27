"""Parse individual translation units and combine them into a project."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ..models import Alias, FileModel, ProjectModel
from ..utils import read_source
from .parser_anonymous_processor import AnonymousTypedefProcessor
from .parser_tokenizer import (
    CTokenizer,
    StructureFinder,
    TokenType,
    declaration_tokens,
)
from .preprocessor import ConditionalError, PreprocessorManager
from .verifier import ModelVerifier

if TYPE_CHECKING:
    from ..config import Config


INCLUDE_FILENAME_RE = re.compile(
    r'#include\s*(?:/\*(?:[^*]|\*(?!/))*\*/\s*)*(?:"([^"]+)"|<([^>]+)>)'
)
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
        self.tokenizer = CTokenizer()
        self.preprocessor = PreprocessorManager()
        self.anonymous = AnonymousTypedefProcessor()

    def parse_project(
        self,
        source_folder: str,
        recursive_search: bool = True,
        config: Config | None = None,
    ) -> ProjectModel:
        """Read a single folder and resolve references across its files."""
        root = self._folder(source_folder)
        model = ProjectModel(root.name or "project", str(root))
        for file in self._parse_folder(root, recursive_search, config):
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

    def _parse_folder(self, root, recursive, config):
        for path in self._find_c_files(root, recursive):
            relative = path.relative_to(root).as_posix()
            if config is not None and not config._should_include_file(relative):
                continue
            try:
                yield self.parse_file(
                    path, relative, defines=getattr(config, "defines", None)
                )
            except ConditionalError:
                raise
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"Failed to parse {path}: {exc}") from exc

    def _find_c_files(
        self, source_folder_path: Path, recursive_search: bool
    ) -> list[Path]:
        """Prune hidden directories before walking through their contents."""

        def search_error(error):
            raise error

        files = []
        for directory, children, names in os.walk(
            source_folder_path, onerror=search_error
        ):
            children[:] = [
                name
                for name in children
                if recursive_search
                and not name.startswith(".")
                and name not in ("__pycache__", "node_modules")
            ]
            for name in names:
                if name.startswith(".") or Path(name).suffix not in _EXTENSIONS:
                    continue
                path = Path(directory) / name
                if path.is_file():
                    files.append(path)
        return sorted(files)

    def parse_file(
        self, file_path: Path, relative_path: str, defines=None
    ) -> FileModel:
        """Tokenize once and retain the original declaration order for templates."""
        path = Path(file_path)
        model = self.parse_source(read_source(path), str(path), defines=defines)
        model.relative_path = relative_path
        return model

    def parse_source(
        self, source: str, filename: str = "main.c", *, defines=None
    ) -> FileModel:
        """Parse one in-memory C translation unit without reading any files."""
        if not isinstance(source, str):
            raise TypeError("source must be a string")
        if (
            not isinstance(filename, str)
            or not filename.strip()
            or not Path(filename).name
        ):
            raise ValueError("filename must be a non-empty filename")
        tokens = self.tokenizer.tokenize(source.removeprefix("\ufeff"), compact=True)
        includes: set[str] = set()
        macros: dict[str, None] = {}
        if "#" in source:
            try:
                tokens = self.preprocessor.process_file(tokens, defines)
            except ConditionalError as exc:
                raise ConditionalError(f"{filename}: {exc}") from exc
            for token in tokens:
                if token.type is TokenType.INCLUDE:
                    match = INCLUDE_FILENAME_RE.match(token.value.replace("\n", ""))
                    if match:
                        includes.add(match[1] or match[2])
                elif token.type is TokenType.DEFINE:
                    macros[token.value.strip()] = None
        declarations = list(declaration_tokens(tokens))
        finder = StructureFinder(declarations)
        model = FileModel(
            file_path=filename,
            relative_path=filename,
            functions=finder.functions,
            globals=finder.globals,
            includes=includes,
            macros=list(macros),
            aliases={f.name: Alias(f.name, f.type) for f in finder.aliases},
        )
        self.anonymous.process_file_model(model, declarations, finder.records)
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
        for folder in source_folders:
            try:
                root = self.c_parser._folder(folder)
            except (ValueError, OSError) as exc:
                if len(source_folders) == 1:
                    raise
                errors.append(str(exc))
                continue
            for file in self.c_parser._parse_folder(root, recursive_search, config):
                _add_file(files, file)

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

        model = ProjectModel(
            getattr(config, "project_name", "C_Project"),
            ",".join(source_folders),
            dict(sorted(files.items())),
        )
        _logger.info(
            "Parsed %d files in %d source folders", len(files), len(source_folders)
        )
        return finalize_model(model)
