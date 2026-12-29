"""One project pipeline for the CLI and Python callers."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from glob import escape
from pathlib import Path

from .config import Config, ConfigError, Jobs, load_config_from_path
from .core import Generator, Parser, Transformer
from .core.parser import _SKIP_DIRS
from .core.transformer import resolve_includes
from .models import ProjectModel, _raw_digest
from .outputs import (
    plan_writes,
    safe_relative_path,
    validate_destinations,
    write_outputs,
)

STAGES = ("parse", "transform", "generate")


def _override_path(value: str | Path, key: str) -> Path:
    """Keep explicit paths relative to the caller, rejecting accidental empty inputs."""
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ConfigError(f"{key} must be a non-empty path")
    return Path.cwd() / value


def _latest_model(output: Path, raw: str, transformed: str) -> ProjectModel:
    # A later parse-only run supersedes a previous transformation.
    source, saved = output / raw, output / transformed
    if not saved.is_file():
        if not source.is_file():
            raise ValueError(f"No model in {output}. Run parse first.")
        return ProjectModel.load(source)
    paired = source.is_file()
    if paired and source.stat().st_mtime_ns > saved.stat().st_mtime_ns:
        return ProjectModel.load(source)
    model = ProjectModel.load(saved)
    if paired:
        if model.raw_sha256 is None:
            logging.getLogger(__name__).warning(
                "Cannot verify legacy model %s against %s. Run transform to refresh it.",
                saved,
                source,
            )
        elif _raw_digest(source) != model.raw_sha256:
            raise ValueError(
                f"Saved model {saved} does not match {source}. "
                "Run transform on the current raw model or rebuild from source."
            )
    # Provenance belongs to the saved pair, not the rendered declarations.
    model.raw_sha256 = None
    return model


def _root_pattern(root: str | Path, config: Config) -> tuple[str, Path | None]:
    """Map a path within an input directory to the model's logical path."""
    if not isinstance(root, (str, Path)):
        raise ConfigError(f"Invalid render.roots entry {root!r}")
    pattern = str(root).replace("\\", "/")
    if (
        config.source_folders
        and ("/" in pattern or "[" in pattern)
        and not any(c in pattern for c in "*?")
        and Path(pattern).is_file()
    ):
        path = Path(pattern)
        absolute = path.parent.resolve() / path.name
        # Discovery keeps the first *selected* path across overlapping folders.
        first = None
        for folder in config.source_folders:
            if not absolute.is_relative_to(folder):
                continue
            relative = absolute.relative_to(folder)
            if first is None:
                first = relative
            parents = relative.parts[:-1]
            if parents and (
                not config.recursive_search
                or any(part.startswith(".") or part in _SKIP_DIRS for part in parents)
            ):
                continue
            if config.includes_file(relative.as_posix()):
                return escape(relative.as_posix()), absolute
        # Keep the original literal selector for excluded paths and saved models.
        if first is not None:
            return escape(first.as_posix()), absolute
        # Keep the identity of an explicit working-directory file even when
        # only a same-named file inside the source folders can be selected.
        if pattern.startswith("./"):
            return escape(pattern[2:]), absolute
    return pattern.removeprefix("./"), None


@dataclass
class Result:
    model: ProjectModel
    diagrams: dict[str, str] = field(default_factory=dict)

    def outdated_diagrams(self, output: str | Path) -> dict[str, str]:
        """Compare expected UTF-8 diagrams without writing or scanning unrelated files.

        Return only mismatches, keyed by relative output path. Each value is
        "missing" or "changed". Invalid paths and read failures raise as usual.
        """
        folder = Path(output)
        existing = validate_destinations(folder, self.diagrams, ())
        differences = {}
        for name, text in self.diagrams.items():
            if name not in existing:
                differences[name] = "missing"
            elif (folder / name).read_bytes() != text.encode("utf-8"):
                differences[name] = "changed"
        return differences

    def single(self) -> str:
        """Return the sole diagram, or explain how to select one."""
        if len(self.diagrams) != 1:
            raise ValueError(
                f"Expected one diagram, got {len(self.diagrams)}. "
                "Select one file with --root or render.roots, or set render.scope to project."
            )
        return next(iter(self.diagrams.values()))


@dataclass
class Project:
    """Resolved paths, validated settings and the input files protected from writes."""

    config: Config
    inputs: set[Path] = field(default_factory=set)
    _explicit_roots: bool = field(default=False, repr=False)
    _explicit_sources: bool = field(default=False, repr=False)
    _root_paths: dict[Path, str] = field(default_factory=dict, init=False, repr=False)
    _generator: Generator | None = field(
        default=None, init=False, repr=False, compare=False
    )

    @classmethod
    def load(
        cls,
        path: str | Path | None = None,
        *,
        profile: str | None = None,
        sources: str | Path | Sequence[str | Path] = (),
        roots: str | Path | Sequence[str | Path] | None = None,
        jobs: Jobs | None = None,
        output: str | Path | None = None,
        template: str | Path | None = None,
        transformations: str | Path | None = None,
        defines: Mapping[str, str | int | bool] | None = None,
        variables: Mapping[str, object] | None = None,
    ) -> Project:
        """Resolve paths and override settings, including the files to diagram.

        Pass a filename, source-relative glob or sequence as roots. Other
        source files remain available for resolving includes and type links.
        For on-disk parsing, jobs="auto" chooses the worker count. Set jobs=1
        to run serially or pass a positive integer to limit parallel workers.
        A transformations file adds stages after the selected profile's rules.
        """
        for key, override in (("defines", defines), ("variables", variables)):
            if override is not None and not isinstance(override, Mapping):
                raise ConfigError(f"{key} must be a mapping")

        inputs: set[Path] = set()
        root_paths: dict[Path, str] = {}
        data: dict
        directory = base = Path.cwd()
        if path is None:
            if profile:
                raise ConfigError("--profile needs a configuration file")
            data = {"project_name": base.name or "project"}
        else:
            path = _override_path(path, "path").resolve()
            data = load_config_from_path(path, profile, inputs=inputs)
            directory = path if path.is_dir() else path.parent
            # Legacy JSON and fragment directories use working-directory paths.
            if path.is_file() and path.suffix.lower() in (".yaml", ".yml"):
                base = directory
        if isinstance(sources, (str, Path)):
            sources = [sources]
        if sources:
            data["source_folders"] = [
                str(_override_path(p, f"sources[{index}]"))
                for index, p in enumerate(sources)
            ]
        if jobs is not None:
            data["jobs"] = jobs
        if output is not None:
            data["output_dir"] = str(_override_path(output, "output"))

        try:
            config = Config(data)
            # YAML anchors can share a mapping with defines. Keep layout edits
            # local, including nested values supplied by the caller.
            config.render = config.render.copy()
            if variables or "variables" in config.render:
                config.render["variables"] = deepcopy(
                    {**config.render.get("variables", {}), **(variables or {})}
                )
            if path is None:
                config._implicit_name = config.project_name  # inferred from cwd
            config.source_folders = list(
                dict.fromkeys(str((base / p).resolve()) for p in config.source_folders)
            )
            if roots is not None:
                if isinstance(roots, (str, Path)):
                    roots = [roots]
                patterns = []
                for root in roots:
                    pattern, physical = _root_pattern(root, config)
                    patterns.append(pattern)
                    if physical is not None:
                        root_paths[physical] = pattern
                config.render["roots"] = list(dict.fromkeys(patterns))
            if defines is not None:
                config.defines = {**(config.defines or {}), **defines}
            if defines is not None or roots is not None:
                config.validate(require_sources=False)
        except ValueError as exc:
            if path is not None:
                raise ConfigError._in_file(path, exc) from exc
            raise ConfigError(f"configuration: {exc}") from exc
        if transformations is not None:
            rules = _override_path(transformations, "transformations").resolve()
            config._append_transformations(rules)
            inputs.add(rules)
        config.output_dir = str((base / config.output_dir).resolve())
        if template is not None:
            config.render.pop("inline", None)
            config.render["template"] = str(_override_path(template, "template"))
        if config.render.get("template"):
            target = (directory / config.render["template"]).resolve()
            config.render["template"] = str(target)
            inputs.add(target)
        config._inputs = frozenset(inputs)
        project = cls(
            config,
            inputs,
            _explicit_roots=roots is not None,
            _explicit_sources=bool(sources),
        )
        project._root_paths = root_paths
        return project

    def render_sources(self, sources: Mapping[str, str]) -> Result:
        """Build from logical filenames and C text. Do not read source directories or write outputs."""
        model = Parser().parse_sources(sources, self.config)
        self._transform(model)
        return self._render(model, set())

    def _transform(self, model: ProjectModel, *, check: bool = False) -> None:
        strict = self._explicit_roots or (check and "roots" in self.config.render)
        Transformer().transform_model(model, self.config, strict_roots=strict)

    def _verify_root_paths(self, model: ProjectModel) -> None:
        """A logical basename must not substitute another file on a fresh build."""
        selectors = set(self.config.render.get("roots", ()))
        for path, pattern in self._root_paths.items():
            if pattern not in selectors:
                continue
            file = model.files.get(path.name)
            if file is None or Path(file.file_path) != path:
                raise ValueError(
                    f"No file matches the requested root {path}. "
                    "Check source folders, file filters and renamed files."
                )

    def _render(self, model: ProjectModel, inputs: set[Path]) -> Result:
        generator = Generator(self.config, previous=self._generator)
        # Reuse inline compilation only. File templates may have edited includes.
        if generator.templates.compiled and not generator.options.template:
            self._generator = generator
        else:
            self._generator = None
        diagrams = generator.render_project(model)
        if not diagrams:
            if (
                "roots" not in self.config.render
                and model.files
                and all(file.name.endswith(".h") for file in model.files.values())
            ):
                raise ValueError(
                    "No diagrams. Only headers were selected. render.roots defaults to *.c. "
                    "Use --root '*.h' or Project.load(roots='*.h')."
                )
            raise ValueError(
                "No diagrams. Check source_folders, file_filters and render.roots."
            )
        inputs.update(generator.templates.inputs)
        return Result(model, diagrams)

    def run(
        self,
        stage: str = "build",
        *,
        write: bool = False,
        diagrams_only: bool = False,
        check_writable: bool = True,
    ) -> Result:
        """Run in memory by default. A single stage reads any prerequisite model from disk."""
        if stage not in ("build", "check", *STAGES):
            raise ValueError(f"Unknown stage {stage!r}")
        if diagrams_only and stage not in ("build", "check"):
            raise ValueError("diagrams_only requires a full run or check")
        if stage == "check" and write:
            raise ValueError("check is read-only")
        config = self.config
        output = Path(config.output_dir)
        raw = safe_relative_path(config.model_output_path, ".json")
        transformed = safe_relative_path(config.model_transformed_output_path, ".json")
        if raw.casefold() == transformed.casefold():
            raise ValueError("Raw and transformed models must have different filenames")

        files = {}
        save_models = write and not diagrams_only
        inputs = self.inputs | self.config._inputs
        if stage == "generate":
            model = _latest_model(output, raw, transformed)
            if write:
                inputs.update(
                    path.resolve()
                    for path in (output / raw, output / transformed)
                    if path.is_file()
                )
            model.project_name = config._name_override or model.project_name
            if config.has_include_overrides():
                # The saved graph may have been computed for different roots.
                # Preserve the saved declarations and never replay rename rules.
                resolve_includes(model, config, strict_roots=self._explicit_roots)
        elif stage == "transform":
            model = ProjectModel.load(output / raw, as_raw=save_models)
            if write:
                inputs.add((output / raw).resolve())
        else:
            model = Parser().parse_model(
                config.source_folders,
                config.recursive_search,
                config,
                require_all=self._explicit_sources or stage == "check",
            )
            if save_models:
                files[raw] = model.to_bytes()

        if stage in ("build", "check", "transform"):
            self._transform(model, check=stage == "check")
            if stage != "transform" and self._root_paths:
                self._verify_root_paths(model)
            if save_models:
                if raw in files:
                    model.raw_sha256 = _raw_digest(files[raw])
                files[transformed] = model.to_bytes()
                model.raw_sha256 = None

        result = (
            self._render(model, inputs)
            if stage in ("build", "check", "generate")
            else Result(model)
        )
        if stage == "check":
            models = () if diagrams_only else (raw, transformed)
            if check_writable:
                plan_writes(output, result.diagrams, inputs, models=models)
            else:
                validate_destinations(output, [*models, *result.diagrams], inputs)
        if write:
            files.update(
                {name: text.encode("utf-8") for name, text in result.diagrams.items()}
            )
            write_outputs(output, files, inputs)
        return result


def convert(
    source: str, *, filename: str = "main.c", config: Config | Mapping | None = None
) -> str:
    """Convert one C source or header into PlantUML text without creating files."""
    settings = Config(config.to_dict() if isinstance(config, Config) else config)
    settings.render.setdefault("roots", ["*"])
    return Project(settings).render_sources({filename: source}).single()
