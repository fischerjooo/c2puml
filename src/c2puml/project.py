"""One project pipeline for the CLI and Python callers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from glob import escape
from pathlib import Path

from .config import Config, ConfigError, Jobs, load_config_from_path
from .core import CParser, Generator, Parser, Transformer
from .core.parser import DuplicateFilenameError, finalize_model
from .core.transformer import resolve_includes
from .models import ProjectModel
from .outputs import safe_relative_path, validate_destinations, write_outputs

STAGES = ("parse", "transform", "generate")


def _latest_model(output, raw, transformed):
    # A later parse-only run supersedes a previous transformation.
    candidates = [p for p in (output / transformed, output / raw) if p.is_file()]
    if not candidates:
        raise ValueError(f"No model in {output}. Run parse first.")
    return max(candidates, key=lambda p: p.stat().st_mtime_ns)


def _root_pattern(root: str | Path, folders: list[str]) -> str:
    """Map a path within an input directory to the model's logical path."""
    if not isinstance(root, (str, Path)):
        raise ConfigError(f"Invalid render.roots entry {root!r}")
    pattern = str(root).replace("\\", "/").removeprefix("./")
    if (
        folders
        and ("/" in pattern or "[" in pattern)
        and not any(c in pattern for c in "*?")
        and Path(pattern).is_file()
    ):
        path = Path(pattern)
        absolute = path.parent.resolve() / path.name
        for folder in folders:
            if absolute.is_relative_to(folder):
                return escape(absolute.relative_to(folder).as_posix())
    return pattern


@dataclass
class Result:
    model: ProjectModel
    diagrams: dict[str, str] = field(default_factory=dict)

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
        defines: Mapping[str, str | int | bool] | None = None,
        variables: Mapping[str, object] | None = None,
    ) -> Project:
        """Resolve paths and override settings, including the files to diagram.

        Pass a filename, source-relative glob or sequence as roots. Other
        source files remain available for resolving includes and type links.
        For on-disk parsing, jobs="auto" chooses the worker count. Set jobs=1
        to run serially or pass a positive integer to limit parallel workers.
        """
        inputs: set[Path] = set()
        data: dict
        directory = base = Path.cwd()
        if path is None:
            if profile:
                raise ConfigError("--profile needs a configuration file")
            data = {"project_name": base.name or "project"}
        else:
            path = Path(path).resolve()
            data = load_config_from_path(path, profile, inputs=inputs)
            directory = path if path.is_dir() else path.parent
            # Legacy JSON and fragment directories use working-directory paths.
            if path.is_file() and path.suffix.lower() in (".yaml", ".yml"):
                base = directory
        if isinstance(sources, (str, Path)):
            sources = [sources]
        if sources:
            data["source_folders"] = [str(Path(p).resolve()) for p in sources]
        if jobs is not None:
            data["jobs"] = jobs
        if output:
            data["output_dir"] = str(Path(output).resolve())

        try:
            config = Config(data)
            config.source_folders = list(
                dict.fromkeys(str((base / p).resolve()) for p in config.source_folders)
            )
            if roots is not None:
                if isinstance(roots, (str, Path)):
                    roots = [roots]
                config.render["roots"] = list(
                    dict.fromkeys(
                        _root_pattern(p, config.source_folders) for p in roots
                    )
                )
            if defines is not None:
                config.defines = {**(config.defines or {}), **defines}
            if defines is not None or roots is not None:
                config.validate(require_sources=False)
            if variables:
                config.render.setdefault("variables", {}).update(variables)
        except ValueError as exc:
            raise ConfigError(f"{path or 'configuration'}: {exc}") from exc
        config.output_dir = str((base / config.output_dir).resolve())
        if template:
            config.render.pop("inline", None)
            config.render["template"] = str(Path(template).resolve())
        if config.render.get("template"):
            target = (directory / config.render["template"]).resolve()
            config.render["template"] = str(target)
            inputs.add(target)
        return cls(config, inputs, _explicit_roots=roots is not None)

    def render_sources(self, sources: Mapping[str, str]) -> Result:
        """Build from logical filenames and C text. Do not read source directories or write outputs."""
        if not isinstance(sources, Mapping):
            raise TypeError(
                "sources must map filenames to C text. Use convert() for a single string."
            )
        parser = CParser()
        files = {}
        for path, text in sources.items():
            if not isinstance(path, str):
                raise TypeError("Source filenames must be strings")
            name = path.replace("\\", "/")
            if not self.config._should_include_file(name):
                continue
            file = parser.parse_source(text, name, defines=self.config.defines)
            if file.name in files:
                raise DuplicateFilenameError(
                    f"Duplicate filename detected: {file.name!r}"
                )
            files[file.name] = file
        model = ProjectModel(self.config.project_name, ".", dict(sorted(files.items())))
        Transformer().transform_model(
            finalize_model(model), self.config, strict_roots=self._explicit_roots
        )
        return self._render(model, set())

    def _render(self, model: ProjectModel, inputs: set[Path]) -> Result:
        generator = Generator(self.config)
        diagrams = generator.render_project(model)
        if not diagrams:
            raise ValueError(
                "No diagrams. Check source_folders, file_filters and render.roots."
            )
        inputs.update(generator.templates.inputs)
        return Result(model, diagrams)

    def run(
        self, stage: str = "build", *, write: bool = False, diagrams_only: bool = False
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
        if stage == "check":
            missing = [p for p in config.source_folders if not Path(p).is_dir()]
            if missing:
                raise ValueError(f"Source folder not found: {', '.join(missing)}")

        files = {}
        save_models = write and not diagrams_only
        inputs = self.inputs.copy()
        if stage == "generate":
            model = ProjectModel.load(_latest_model(output, raw, transformed))
            if self._explicit_roots:
                # The saved graph may have been computed for different roots.
                # Preserve the saved declarations and never replay rename rules.
                resolve_includes(model, config, strict_roots=True)
        elif stage == "transform":
            model = ProjectModel.load(output / raw)
        else:
            model = Parser().parse_model(
                config.source_folders, config.recursive_search, config
            )
            if save_models:
                files[raw] = model.to_bytes()

        if stage in ("build", "check", "transform"):
            Transformer().transform_model(
                model, config, strict_roots=self._explicit_roots
            )
            if save_models:
                files[transformed] = model.to_bytes()

        result = (
            self._render(model, inputs)
            if stage in ("build", "check", "generate")
            else Result(model)
        )
        if stage == "check":
            names = [] if diagrams_only else [raw, transformed]
            validate_destinations(output, [*names, *result.diagrams], inputs)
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
