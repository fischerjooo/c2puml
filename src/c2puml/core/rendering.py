"""Rendering options and reusable, strictly evaluated Jinja templates."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import translate
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, Union

from ..models import FileModel

if TYPE_CHECKING:
    from jinja2 import BaseLoader, Environment, Template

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

_COMMENT = r"/\*(?:[^*]|\*(?!/))*\*/"
_DEFINE = re.compile(
    rf"\s*#\s*define(?:\s|{_COMMENT})+(?P<name>[A-Za-z_]\w*)"
    rf"(?P<params>\((?:[^/)]|{_COMMENT})*\))?"
)


def macro_definition(text: str) -> tuple[str, re.Match[str] | None]:
    """Match the logical directive, including names split across physical lines."""
    # The scanner preserves physical line breaks after removing backslashes.
    # They must not become separate PlantUML commands or split a C identifier.
    line = "".join(text.splitlines())
    return line, _DEFINE.match(line)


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
    # A leading star followed by literal text is a suffix test. This covers
    # the default source and header selectors without per-file regexes.
    if not strict and all(re.fullmatch(r"\*[^*?\[]*", p) for p in patterns):
        suffixes = tuple(p[1:] for p in patterns)
        return [
            file
            for file in files
            if file.name.endswith(suffixes) or relative_path(file).endswith(suffixes)
        ]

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
        matched = file.name in names
        if matched and strict:
            missing.discard(file.name)
        if path in names:
            matched = True
            missing.discard(path)
        for pattern, match in globs.items():
            if match(file.name) or (file.name != path and match(path)):
                matched = True
                if not strict:
                    break
                missing.discard(pattern)
        if matched:
            selected.append(file)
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


def _template_loader(directory: Path, inputs: set[Path]) -> BaseLoader:
    """Track every file Jinja opens, including nested layout includes."""
    from jinja2 import FileSystemLoader, TemplateError
    from jinja2.loaders import split_template_path

    class TrackingLoader(FileSystemLoader):
        def get_source(self, environment: Environment, template: str):
            # Jinja rejects ".." but follows symlinks in the template directory.
            target = directory.joinpath(*split_template_path(template)).resolve()
            if not target.is_relative_to(directory):
                raise TemplateError(f"Include outside template directory: {template}")
            source = super().get_source(environment, template)
            inputs.add(target)
            return source

    return TrackingLoader(str(directory))


class Templates:
    """Keep live inputs and variables separate from reusable inline templates."""

    def __init__(
        self,
        options: RenderOptions,
        directory: Path,
        *,
        previous: Templates | None = None,
    ) -> None:
        self.inputs: set[Path] = set()
        self.compiled: dict[str, Template] = {}
        self.template_error: type[Exception]
        self.variables = options.variables
        sources = {f"format.{k}": v for k, v in options.format.items()}
        for name in ("header", "footer", "filename", "inline"):
            if getattr(options, name):
                sources[name] = getattr(options, name)
        # Literal hooks include empty strings, which deliberately hide members.
        # Normalize newlines just as Jinja does with keep_trailing_newline.
        self._literals = {
            key: text.replace("\r\n", "\n").replace("\r", "\n")
            for key, text in sources.items()
            if not any(marker in text for marker in ("{{", "{%", "{#"))
        }
        self._sources = None if options.template else sources
        self.template_name = options.template or "inline"
        if not options.template:
            if len(self._literals) == len(sources):
                return
            # A file loader owns its input tracking and may observe changed
            # includes. Only reuse snippets compiled without a loader.
            if previous is not None and previous._sources == sources:
                self.compiled = previous.compiled.copy()
                self.template_error = previous.template_error
                return

        from jinja2 import StrictUndefined, TemplateError
        from jinja2.sandbox import ImmutableSandboxedEnvironment

        path = (directory / options.template).resolve() if options.template else None
        self.template_error = TemplateError
        env = ImmutableSandboxedEnvironment(
            undefined=StrictUndefined,
            keep_trailing_newline=True,
            trim_blocks=True,
            lstrip_blocks=True,
            autoescape=False,
            loader=_template_loader(path.parent, self.inputs) if path else None,
        )
        env.filters.update(puml_id=identifier, puml_quote=quoted)
        try:
            for name, source in sources.items():
                if name in self._literals:
                    continue
                template = env.from_string(source)
                # Globals are fixed here. Flatten Jinja's ChainMap once instead
                # of traversing it for each member in every diagram.
                template.globals = dict(template.globals)
                self.compiled[name] = template
            if path:
                name = str(path)
                self.compiled["inline"] = env.get_template(path.name)
        except TemplateError as exc:
            line = getattr(exc, "lineno", "?")
            raise ValueError(f"render.{name}, line {line}: {exc}") from exc

    def render(self, key: str, context: dict, default: str = "", **kwargs) -> str:
        template = self.compiled.get(key)
        if template is None:
            return self._literals.get(key, default)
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
