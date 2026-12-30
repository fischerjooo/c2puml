"""Load composable project configuration and validate the effective settings."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from copy import copy, deepcopy
from dataclasses import dataclass, field, fields
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Literal, Union

from .utils import unique_mapping

Jobs = Union[int, Literal["auto"]]

logger = logging.getLogger(__name__)
_FORMATS = {".json", ".yaml", ".yml"}
_ELEMENTS = {
    "typedef",
    "functions",
    "macros",
    "globals",
    "includes",
    "structs",
    "enums",
    "unions",
}


class ConfigError(ValueError):
    """Invalid settings. File errors carry a filename and optional 1-based position."""

    filename: str | None = None
    lineno: int | None = None
    colno: int | None = None

    @classmethod
    def _in_file(cls, path, error):
        result = cls(f"{path}: {error}")
        result.filename = str(path)
        cause = error.__cause__
        if isinstance(cause, json.JSONDecodeError):
            result.lineno, result.colno = cause.lineno, cause.colno
        elif (mark := getattr(cause, "problem_mark", None)) is not None:
            result.lineno, result.colno = mark.line + 1, mark.column + 1
        return result


def _mapping(value, key, allowed=None):
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a mapping")
    for name in value:
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{key} requires non-empty string keys, got {name!r}")
        if allowed is not None and name not in allowed:
            similar = get_close_matches(name, sorted(allowed), n=1)
            hint = f". Did you mean '{similar[0]}'?" if similar else ""
            raise ConfigError(f"Unknown key '{name}' in {key}{hint}")
    return value


def _strings(value, key):
    if not isinstance(value, list):
        raise ConfigError(f"{key} must be a list of strings")
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"{key}[{i}] must be a non-empty string")
    return value


def _merge(base, overrides, path=()):
    """Update a private copy of the base. Lists and scalars replace whole values."""
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            # A YAML anchor may reuse the same settings for multiple files.
            previous = base[key].copy()
            if key == "render" and (not path or path[:-1] == ("profiles",)):
                # Layouts are alternatives. A profile can replace an inherited layout.
                if "inline" in value and "template" not in value:
                    previous.pop("template", None)
                if "template" in value and "inline" not in value:
                    previous.pop("inline", None)
            base[key] = _merge(previous, value, (*path, key))
        else:
            base[key] = value
    return base


def _read_file(path):
    if path.suffix.lower() not in _FORMATS:
        raise ConfigError(f"Expected a .json, .yaml or .yml configuration file: {path}")
    content = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(content, object_pairs_hook=unique_mapping)
            json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            return data
        except (ValueError, RecursionError) as exc:
            raise ConfigError(f"Invalid JSON: {exc}") from exc

    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

    class ConfigLoader(loader, yaml.composer.Composer):
        def get_single_node(self):
            # LibYAML normally resolves aliases before exposing nodes. Keep
            # its parser, but compose potential aliases from its events so
            # key occurrences retain their own marks.
            if "&" in content and "*" in content:
                yaml.composer.Composer.__init__(self)
                return yaml.composer.Composer.get_single_node(self)
            return super().get_single_node()

        def compose_node(self, parent, index):
            if (
                isinstance(parent, yaml.MappingNode)
                and index is None
                and self.check_event(yaml.AliasEvent)
            ):
                mark = self.peek_event().start_mark
                key = copy(super().compose_node(parent, index))
                key.start_mark = mark
                return key
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            # In YAML 1.1 plain keys like ON and OFF are booleans. Keep C
            # identifiers intact while decoding values with the safe loader.
            mapping = {}
            for key_node, value_node in node.value:
                key = self.construct_scalar(key_node)
                if key in mapping:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"Duplicate key {key!r}", key_node.start_mark
                    )
                mapping[key] = self.construct_object(value_node, deep=deep)
            return mapping

    try:
        # Keep YAML settings compatible with JSON model exports and reject cycles.
        data = yaml.load(content, Loader=ConfigLoader)
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return data
    except yaml.MarkedYAMLError as exc:
        if exc.problem_mark is None:
            raise ConfigError(f"Invalid YAML: {exc}") from exc
        mark = exc.problem_mark
        raise ConfigError(
            f"Invalid YAML: {exc.problem or exc.context} "
            f"(line {mark.line + 1}, column {mark.column + 1})"
        ) from exc
    # PyYAML's scalar constructors can raise built-in exceptions for malformed
    # explicitly tagged values (for example !!bool maybe or !!int "").
    except (
        yaml.YAMLError,
        TypeError,
        ValueError,
        RecursionError,
        LookupError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise ConfigError(f"Invalid YAML: {exc}") from exc


def _exact_file_key(path: str) -> str:
    """Keep a top-level path distinct from a basename fallback."""
    if path.startswith("./"):
        path = re.sub(r"^(?:\./)+", "", path)
    return path if "/" in path else "./" + path


def _file_settings(settings):
    """Match source-relative separators without treating names as patterns."""
    entries = _mapping(settings, "file_specific")
    if not any("\\" in name or name.startswith("./") for name in entries):
        return entries

    def key(name):
        path = name.replace("\\", "/")
        return _exact_file_key(path) if "/" in path else path

    try:
        return unique_mapping((key(name), value) for name, value in entries.items())
    except ValueError as exc:
        raise ConfigError(f"file_specific: {exc}") from exc


def _normalize(data):
    """Normalize keys before merging so layer precedence is preserved."""
    if "file_specific" in data:
        data["file_specific"] = _file_settings(data["file_specific"])
    for old, new in (
        ("project_roots", "source_folders"),
        ("include_depth_limit", "include_depth"),
    ):
        if old in data:
            data.setdefault(new, data.pop(old))
    # An unselected profile may share these sections through YAML anchors.
    # Apply legacy defaults locally, keeping explicit nested values.
    if "group_by_visibility" in data:
        data["render"] = {
            "group_by_visibility": data.pop("group_by_visibility"),
            **_mapping(data.get("render", {}), "render"),
        }
    if "filters" in data:
        filters = _mapping(data.pop("filters"), "filters", {"remove_files"})
        if "remove_files" in filters:
            data["file_filters"] = {
                "exclude": filters["remove_files"],
                **_mapping(data.get("file_filters", {}), "file_filters"),
            }
    return data


def _load_layer(path, cache, stack=()):
    path = path.resolve()
    if path in cache:
        return cache[path]
    if path in stack:
        chain = " -> ".join(p.name for p in (*stack, path))
        raise ConfigError(f"Circular configuration inheritance: {chain}")
    try:
        data = _normalize(_mapping(_read_file(path), "configuration"))
        parents = data.pop("extends", [])
        if isinstance(parents, str):
            parents = [parents]
        _strings(parents, "extends")
        profiles = _mapping(data.get("profiles", {}), "profiles")
        for name, profile in profiles.items():
            _normalize(_mapping(profile, f"profiles.{name}"))
    except ValueError as exc:
        raise ConfigError._in_file(path, exc) from exc

    result = {}
    for parent in parents:
        _merge(result, _load_layer(path.parent / parent, cache, (*stack, path)))
    cache[path] = _merge(result, data)
    return cache[path]


def read_config(config_path, *, inputs=None) -> dict:
    """Read the entry point and its parents. Keep profiles for discovery."""
    path = Path(config_path)
    if path.is_dir():
        files = sorted(
            (p for p in path.iterdir() if p.is_file() and p.suffix.lower() in _FORMATS),
            key=lambda p: p.name,
        )
        if not files:
            raise FileNotFoundError(f"No JSON or YAML configuration files in {path}")
    elif path.is_file():
        files = [path]
    else:
        raise FileNotFoundError(f"Configuration file not found: {path}")

    data: dict = {}
    cache: dict[Path, dict] = {}
    for file in files:
        _merge(data, _load_layer(file, cache))
    if inputs is not None:
        inputs.update(cache)
    return data


def load_config_from_path(config_path, profile=None, *, inputs=None) -> dict:
    """Select a profile after merging all layers."""
    path = Path(config_path)
    data = read_config(path, inputs=inputs)
    profiles = data.pop("profiles", {})
    if profile is not None:
        if profile not in profiles:
            choices = ", ".join(sorted(profiles)) or "(none)"
            raise ConfigError(
                f"{path}: Unknown profile {profile!r}. Available profiles: {choices}"
            )
        _merge(data, profiles[profile])
    return data


def _nonnegative(value, key):
    if type(value) is not int or value < 0:
        raise ConfigError(f"{key} must be a non-negative integer")


def _patterns(patterns, key, *, file_filter=False):
    """Compile regular expressions, retaining support for *.c and *.h file globs."""
    compiled = []
    errors = []
    for i, pattern in enumerate(_strings(patterns, key)):
        if file_filter and re.fullmatch(r"\*\.\w+", pattern):
            pattern = re.escape(pattern[1:]) + "$"
        try:
            compiled.append(re.compile(pattern))
        except (re.error, OverflowError) as exc:
            errors.append(f"{key}[{i}]: Invalid regex {pattern!r}: {exc}")
    if errors:
        raise ConfigError("; ".join(errors))
    return compiled


def _validate_stage(stage, key):
    obsolete = {"file_filters", "include_depth", "include_filters"}
    _mapping(
        stage, key, {"file_selection", "rename", "remove", "keep", "add"} | obsolete
    )
    for name in sorted(obsolete.intersection(stage)):
        del stage[name]
        logger.warning(
            "Ignoring legacy %s.%s. Set filters and depth at project level.", key, name
        )
    if _mapping(stage.get("add", {}), f"{key}.add"):
        raise ConfigError(f"{key}.add is unsupported")
    selection = stage.get("file_selection", [])
    if isinstance(selection, dict) and set(selection) == {"selected_files"}:
        selection = stage["file_selection"] = selection["selected_files"]
    _patterns(selection, f"{key}.file_selection")
    for action in ("keep", "remove"):
        scope = f"{key}.{action}"
        for element, patterns in _mapping(
            stage.get(action, {}), scope, _ELEMENTS
        ).items():
            _patterns(patterns, f"{scope}.{element}")
    for element, renames in _mapping(
        stage.get("rename", {}), f"{key}.rename", _ELEMENTS | {"files"}
    ).items():
        scope = f"{key}.rename.{element}"
        for pattern, replacement in _mapping(renames, scope).items():
            if not isinstance(replacement, str):
                raise ConfigError(f"{scope}[{pattern!r}] must be a replacement string")
            try:
                # Check both pattern syntax and group references before parsing any C.
                re.compile(pattern).sub(replacement, "")
            except (re.error, IndexError, OverflowError) as exc:
                raise ConfigError(
                    f"{scope}[{pattern!r}]: Invalid regex or replacement: {exc}"
                ) from exc


@dataclass
class _Options:
    project_name: str = "Unknown_Project"
    source_folders: list[str] = field(default_factory=list)
    output_dir: str = "./output"
    model_output_path: str = "model.json"
    model_transformed_output_path: str = "model_transformed.json"
    recursive_search: bool = True
    jobs: Jobs = "auto"
    defines: dict[str, str | int | bool] | None = None
    include_depth: int = 1
    include_filter_local_only: bool = False
    always_show_includes: bool = False
    convert_empty_class_to_artifact: bool = False
    max_function_signature_chars: int = 0
    hide_macro_values: bool = False
    file_filters: dict[str, list[str]] = field(default_factory=dict)
    file_specific: dict[str, dict[str, Any]] = field(default_factory=dict)
    transformations: dict[str, Any] = field(default_factory=dict)
    render: dict[str, Any] = field(default_factory=dict)
    _stages: dict = field(init=False, default_factory=dict, repr=False)


@dataclass(init=False)
class Config(_Options):
    """Effective settings for one invocation. Accepts a mapping or keyword arguments."""

    file_include_patterns: list[re.Pattern[str]] = field(init=False, repr=False)
    file_exclude_patterns: list[re.Pattern[str]] = field(init=False, repr=False)

    def __init__(self, data: Mapping | None = None, **kwargs: Any) -> None:
        if data is not None and not isinstance(data, Mapping):
            raise ConfigError("configuration must be a mapping")
        options = _normalize(deepcopy(dict(data or {})))
        options.update(_normalize(deepcopy(kwargs)))
        _mapping(options, "configuration")
        for key in ("use_short_names", "plantuml_jar_path"):
            if key in options:
                logger.warning("Ignoring obsolete configuration key %r", key)
                del options[key]
        stages = {
            k: options.pop(k) for k in list(options) if k.startswith("transformations_")
        }
        allowed = {f.name for f in fields(_Options) if f.init}
        super().__init__(**_mapping(options, "configuration", allowed))
        # File provenance belongs to this instance, outside serializable settings.
        self._inputs: frozenset[Path] = frozenset()
        self._stages = stages
        self._implicit_name = None if "project_name" in options else self.project_name
        # A saved model can carry an include graph without the original settings.
        # An explicitly supplied default (e.g. depth 1) still overrides that graph.
        self._include_overrides = not {
            "include_depth",
            "include_filter_local_only",
            "always_show_includes",
            "file_specific",
        }.isdisjoint(options)
        self.validate(require_sources=False)

    def _require_sources(self):
        if not self.source_folders:
            raise ConfigError(
                "At least one source folder must be provided in 'source_folders'"
            )

    def validate(self, require_sources=True) -> None:
        """Check types and patterns, optionally requiring parse inputs."""
        _strings(self.source_folders, "source_folders")
        if require_sources:
            self._require_sources()
        for option in fields(_Options):
            value = getattr(self, option.name)
            if option.name == "jobs":
                if value != "auto" and (type(value) is not int or value < 1):
                    raise ConfigError("jobs must be a positive integer or 'auto'")
                continue
            if isinstance(option.default, str) and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ConfigError(f"{option.name} must be a non-empty string")
            if isinstance(option.default, bool) and type(value) is not bool:
                raise ConfigError(f"{option.name} must be a boolean")
        _nonnegative(self.include_depth, "include_depth")
        _nonnegative(self.max_function_signature_chars, "max_function_signature_chars")
        if self.defines is not None:
            for name, value in _mapping(self.defines, "defines").items():
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", name):
                    raise ConfigError(f"defines: {name!r} is not a valid C identifier")
                if not isinstance(value, (str, int, bool)):
                    raise ConfigError(
                        f"defines.{name} must be a string, integer or boolean"
                    )
        from .core.rendering import RenderOptions

        try:
            RenderOptions.load(_mapping(self.render, "render"))
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        self._compile_file_filters(normalize=True)
        for name, settings in _mapping(self.file_specific, "file_specific").items():
            key = f"file_specific.{name}"
            _mapping(settings, key, {"include_depth", "include_filter"})
            _nonnegative(
                settings.get("include_depth", self.include_depth),
                f"{key}.include_depth",
            )
            _patterns(settings.get("include_filter", []), f"{key}.include_filter")
        _validate_stage(self.transformations, "transformations")
        for name, stage in self._stages.items():
            _validate_stage(stage, name)

    @classmethod
    def load(cls, config_file: str | Path, profile: str | None = None) -> Config:
        inputs: set[Path] = set()
        data = load_config_from_path(config_file, profile, inputs=inputs)
        try:
            config = cls(data)
            config._inputs = frozenset(inputs)
            config._require_sources()
            return config
        except ValueError as exc:
            raise ConfigError._in_file(config_file, exc) from exc

    def stages(self):
        """Iterate in rule order without copying unrelated configuration data."""
        if self.transformations:
            yield "transformations", self.transformations
        for key in sorted(self._stages):
            if self._stages[key]:
                yield key, self._stages[key]

    def _append_transformations(self, path: Path) -> None:
        """Validate one standalone rule file before changing the effective settings."""
        try:
            stages = _mapping(_read_file(path), "transformation file")
            if not stages:
                raise ConfigError("Expected transformations or transformations_<name>")
            for key, stage in stages.items():
                if key != "transformations" and not (
                    key.startswith("transformations_")
                    and key.removeprefix("transformations_").strip()
                ):
                    raise ConfigError(f"Unknown key {key!r} in transformation file")
                _validate_stage(stage, key)
        except ValueError as exc:
            raise ConfigError._in_file(path, exc) from exc

        if not self.transformations and not self._stages:
            self.transformations = stages.pop("transformations", {})
            self._stages.update(stages)
            return
        # A suffix on the last key sorts after every existing stage. Preserve
        # that order even when names collide or the settings are saved again.
        prefix = max(self._stages, default="transformations") + "_external"
        for key, stage in stages.items():
            self._stages[prefix + key.removeprefix("transformations")] = stage

    def to_dict(self) -> dict:
        """Return independent, serializable settings including ordered transformations."""
        options = {f.name: getattr(self, f.name) for f in fields(_Options) if f.init}
        return deepcopy({**options, **self._stages})

    def save(self, config_file: str | Path) -> None:
        """Save the resolved configuration as a standalone file."""
        path = Path(config_file)
        if path.suffix.lower() in {".yaml", ".yml"}:
            import yaml

            content = yaml.safe_dump(
                self.to_dict(), sort_keys=False, allow_unicode=True
            )
        else:
            content = json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"
        path.write_text(content, encoding="utf-8")

    @property
    def _name_override(self) -> str | None:
        """Only an explicit or subsequently edited name supersedes saved metadata."""
        return self.project_name if self.project_name != self._implicit_name else None

    def has_include_overrides(self) -> bool:
        """Whether to recompute the saved include graph for the requested view."""
        return (
            self._include_overrides
            or "roots" in self.render
            or self.include_depth != _Options.include_depth
            or self.include_filter_local_only
            or self.always_show_includes
            or bool(self.file_specific)
        )

    def has_filters(self) -> bool:
        return bool(
            self.file_filters
            or any(cfg.get("include_filter") for cfg in self.file_specific.values())
        )

    def _compile_file_filters(self, *, normalize: bool = False) -> None:
        # Validate both lists before replacing either compiled matcher. A failed
        # edit must leave the previous pair usable when the caller reverts it.
        filters = _mapping(self.file_filters, "file_filters", {"include", "exclude"})
        compiled = {
            key: _patterns(
                filters.get(key, []), f"file_filters.{key}", file_filter=True
            )
            for key in ("include", "exclude")
        }
        self.file_include_patterns = compiled["include"]
        self.file_exclude_patterns = compiled["exclude"]
        if normalize:
            for key in filters:
                filters[key] = [p.pattern for p in compiled[key]]
        self._compiled_filters = {key: values.copy() for key, values in filters.items()}

    def includes_file(self, file_path: str) -> bool:
        """Match a source-relative path or basename against the compiled file filters."""
        if self.file_filters != self._compiled_filters:
            self._compile_file_filters()
        if not self.file_include_patterns and not self.file_exclude_patterns:
            return True
        file_path = file_path.replace("\\", "/")
        name = file_path.rpartition("/")[2]

        def matches(patterns):
            return any(
                p.search(name) or (file_path != name and p.search(file_path))
                for p in patterns
            )

        return not matches(self.file_exclude_patterns) and (
            not self.file_include_patterns or matches(self.file_include_patterns)
        )

    _should_include_file = includes_file  # Compatibility with older callers.
