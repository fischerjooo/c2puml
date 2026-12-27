"""One project pipeline for the CLI and Python callers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .config import Config, ConfigError, load_config_from_path
from .core import Generator, Parser, Transformer
from .models import ProjectModel
from .outputs import safe_relative_path, validate_destinations, write_outputs

STAGES = ("parse", "transform", "generate")


def _latest_model(output, raw, transformed):
    # A later parse-only run supersedes a previous transformation.
    candidates = [p for p in (output / transformed, output / raw) if p.is_file()]
    if not candidates:
        raise ValueError(f"No model in {output}. Run parse first.")
    return max(candidates, key=lambda p: p.stat().st_mtime_ns)


@dataclass
class Result:
    model: ProjectModel
    diagrams: dict[str, str] = field(default_factory=dict)


@dataclass
class Project:
    """Resolved paths, validated settings and the input files protected from writes."""

    config: Config
    inputs: set[Path] = field(default_factory=set)

    @classmethod
    def load(
        cls,
        path=None,
        *,
        profile=None,
        sources=(),
        output=None,
        template=None,
        defines=None,
        variables=None,
    ) -> Project:
        """Resolve configuration paths once. Explicit overrides use the caller's directory."""
        inputs = set()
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
        if output:
            data["output_dir"] = str(Path(output).resolve())

        try:
            config = Config(data)
            if defines:
                config.defines = {**(config.defines or {}), **defines}
                config.validate(require_sources=False)
            if variables:
                config.render.setdefault("variables", {}).update(variables)
        except ValueError as exc:
            raise ConfigError(f"{path or 'configuration'}: {exc}") from exc
        config.source_folders = list(
            dict.fromkeys(str((base / p).resolve()) for p in config.source_folders)
        )
        config.output_dir = str((base / config.output_dir).resolve())
        if template:
            config.render.pop("inline", None)
            config.render["template"] = str(Path(template).resolve())
        if config.render.get("template"):
            target = (directory / config.render["template"]).resolve()
            config.render["template"] = str(target)
            inputs.add(target)
        return cls(config, inputs)

    def run(self, stage="build", *, write=False, diagrams_only=False) -> Result:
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
        elif stage == "transform":
            model = ProjectModel.load(output / raw)
        else:
            model = Parser().parse_model(
                config.source_folders, config.recursive_search, config
            )
            if save_models:
                files[raw] = model.to_bytes()

        if stage in ("build", "check", "transform"):
            Transformer().transform_model(model, config)
            if save_models:
                files[transformed] = model.to_bytes()

        result = Result(model)
        if stage in ("build", "check", "generate"):
            generator = Generator(config)
            result.diagrams = generator.render_project(model)
            if not result.diagrams:
                raise ValueError(
                    "No diagrams. Check source_folders, file_filters and render.roots."
                )
            inputs.update(generator.templates.inputs)
        if stage == "check":
            names = [] if diagrams_only else [raw, transformed]
            validate_destinations(output, [*names, *result.diagrams], inputs)
        if write:
            files.update(
                {name: text.encode("utf-8") for name, text in result.diagrams.items()}
            )
            write_outputs(output, files, inputs)
        return result
