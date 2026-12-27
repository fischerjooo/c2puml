"""Rendering options and reusable, strictly evaluated Jinja templates."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import translate
from pathlib import Path
from typing import Any, TypeVar, Union

from ..models import FileModel

KINDS = ("source", "header", "struct", "enum", "alias", "union")
SECTIONS = {"macros": "Macros", "globals": "Global Variables", "functions": "Functions"}
ARROWS = {"include": "-->", "declares": "..>", "uses": "..>", "contains": "*--"}
FORMATS = (
    "node",
    "function",
    "parameter",
    "global",
    "macro",
    "field",
    "enum_value",
    "alias",
    "relationship",
    "section",
)


class TemplateFile:
    """Expose sorted include lists without changing the model's set fields."""

    def __init__(self, file: FileModel):
        self._file = file
        self.includes = sorted(file.includes)
        self.placeholder_headers = sorted(file.placeholder_headers)

    def __getattr__(self, name: str):
        return getattr(self._file, name)

    def __repr__(self) -> str:
        return repr(self._file.to_dict())


DiagramFile = Union[FileModel, TemplateFile]
_File = TypeVar("_File", bound=DiagramFile)


def relative_path(file: DiagramFile) -> str:
    return (file.relative_path or file.name).replace("\\", "/")


def select_roots(
    files: Iterable[_File], patterns: list[str], *, strict: bool = False
) -> list[_File]:
    """Match literal names in constant time per file. Compile only wildcard patterns."""
    globs = {
        p: re.compile(translate(p)).match
        for p in patterns
        if any(c in p for c in "*?[")
    }
    names = set(patterns) - globs.keys()
    missing = set(patterns)
    selected = []
    for file in files:
        path = relative_path(file)
        matches = names.intersection((file.name, path))
        for pattern, match in globs.items():
            if match(file.name) or (file.name != path and match(path)):
                matches.add(pattern)
        if matches:
            selected.append(file)
            missing.difference_update(matches)
    if strict and missing:
        raise ValueError(
            f"No file matches {', '.join(sorted(missing))} in render.roots. "
            "Check source folders, file filters and renamed files."
        )
    return selected


def identifier(value: str) -> str:
    """Make an unquoted PlantUML alias from a C name or a filename."""
    name = re.sub(r"[^a-zA-Z0-9_]", "_", value)
    return name if name and not name[0].isdigit() else "_" + name


def quoted(value: str) -> str:
    """Escape a single-line PlantUML label for use between double quotes."""
    return str(value).replace("\r", "").replace("\n", r"\n").replace('"', "<U+0022>")


@dataclass
class RenderOptions:
    scope: str = "file"
    roots: list[str] = field(default_factory=lambda: ["*.c"])
    kinds: list[str] = field(default_factory=lambda: list(KINDS))
    sections: list[str] = field(default_factory=lambda: list(SECTIONS))
    relationships: list[str] = field(default_factory=lambda: list(ARROWS))
    visibility: str = "all"
    member_order: str = "name"
    group_by_visibility: bool = True
    indent: str = "    "
    colors: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    variables: dict[str, Any] = field(default_factory=dict)
    format: dict[str, str] = field(default_factory=dict)
    header: str = ""
    footer: str = ""
    filename: str = ""
    template: str = ""
    inline: str = ""

    @classmethod
    def load(cls, data: dict) -> RenderOptions:
        for key in data:
            if key not in cls.__dataclass_fields__:
                raise ValueError(f"Unknown option render.{key}")
        options = cls(**data)
        defaults = cls()
        for key, value in vars(options).items():
            if isinstance(value, type(getattr(defaults, key))):
                continue
            raise ValueError(
                f"render.{key} must be a {type(getattr(defaults, key)).__name__}"
            )
        for key, choices in (
            ("scope", ("file", "project")),
            ("visibility", ("all", "public", "private")),
            ("member_order", ("name", "source")),
        ):
            if getattr(options, key) not in choices:
                raise ValueError(f"render.{key} must be one of {', '.join(choices)}")
        for key, entries in (
            ("kinds", KINDS),
            ("sections", SECTIONS),
            ("relationships", ARROWS),
            ("roots", None),
        ):
            values = getattr(options, key)
            for value in values:
                if (
                    not isinstance(value, str)
                    or not value.strip()
                    or (entries and value not in entries)
                ):
                    raise ValueError(f"Invalid render.{key} entry {value!r}")
            if len(values) != len(set(values)):
                raise ValueError(f"Duplicate entry in render.{key}")
        if not options.roots:
            raise ValueError("render.roots must contain at least one filename pattern")
        for key, keys in (
            ("colors", KINDS),
            ("labels", SECTIONS),
            ("format", FORMATS),
        ):
            for name, value in getattr(options, key).items():
                if name not in keys or not isinstance(value, str):
                    raise ValueError(
                        f"Invalid render.{key}.{name} (expected a string for one of {', '.join(keys)})"
                    )
        if options.indent.strip(" \t"):
            raise ValueError("render.indent must contain only spaces or tabs")
        if options.inline and options.template:
            raise ValueError("Use only one of render.template and render.inline")
        return options


class Templates:
    """Compile snippets once per run. Default diagrams do not need a Jinja import."""

    def __init__(self, options: RenderOptions, directory: Path):
        self.inputs: set[Path] = set()
        self.compiled = {}
        self.variables = options.variables
        sources = {f"format.{k}": v for k, v in options.format.items()}
        for name in ("header", "footer", "filename", "inline"):
            if getattr(options, name):
                sources[name] = getattr(options, name)
        if not sources and not options.template:
            return

        from jinja2 import FileSystemLoader, StrictUndefined, TemplateError
        from jinja2.loaders import split_template_path
        from jinja2.sandbox import ImmutableSandboxedEnvironment

        inputs = self.inputs
        path = (directory / options.template).resolve()

        class TrackingLoader(FileSystemLoader):
            def get_source(self, environment, template):
                # Jinja rejects ".." but follows symlinks in the template directory.
                target = path.parent.joinpath(*split_template_path(template)).resolve()
                if not target.is_relative_to(path.parent):
                    raise TemplateError(
                        f"Include outside template directory: {template}"
                    )
                source, filename, fresh = super().get_source(environment, template)
                inputs.add(target)
                return source, filename, fresh

        self.template_error = TemplateError
        self.template_name = options.template or "inline"
        env = ImmutableSandboxedEnvironment(
            undefined=StrictUndefined,
            keep_trailing_newline=True,
            trim_blocks=True,
            lstrip_blocks=True,
            autoescape=False,
            loader=TrackingLoader(str(path.parent)) if options.template else None,
        )
        env.filters.update(puml_id=identifier, puml_quote=quoted)
        try:
            for name, source in sources.items():
                template = env.from_string(source)
                # Globals are fixed here. Flatten Jinja's ChainMap once instead
                # of traversing it for each member in every diagram.
                template.globals = dict(template.globals)
                self.compiled[name] = template
            if options.template:
                name = str(path)
                self.compiled["inline"] = env.get_template(path.name)
        except TemplateError as exc:
            line = getattr(exc, "lineno", "?")
            raise ValueError(f"render.{name}, line {line}: {exc}") from exc

    def render(self, key: str, context: dict, default: str = "", **kwargs) -> str:
        template = self.compiled.get(key)
        if template is None:
            return default
        try:
            return template.render(
                context, variables=self.variables, default=default, **kwargs
            )
        except (
            self.template_error,
            TypeError,
            ValueError,
            LookupError,
            ArithmeticError,
            RuntimeError,
        ) as exc:
            name = self.template_name if key == "inline" else key
            # Jinja parses {% include %} files lazily, during rendering.
            line = getattr(exc, "lineno", None)
            source = getattr(exc, "name", None)
            if line and source:
                name = f"{name} ({source}, line {line})"
            raise ValueError(f"render.{name} for {context['stem']}: {exc}") from exc
