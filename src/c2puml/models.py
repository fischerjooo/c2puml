"""C declarations and the JSON format shared by the three processing stages."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from itertools import chain
from pathlib import Path


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")


@dataclass
class _Named:
    name: str

    def __post_init__(self):
        _text(self.name, f"{type(self).__name__} name")


@dataclass
class Field(_Named):
    type: str
    value: str | None = None
    bit_width: str | None = None

    def __post_init__(self):
        super().__post_init__()
        _text(self.type, "Field type")


@dataclass
class IncludeRelation:
    source_file: str
    included_file: str
    depth: int

    def __post_init__(self):
        _text(self.source_file, "Source file")
        _text(self.included_file, "Included file")
        if type(self.depth) is not int or self.depth < 0:
            raise ValueError("Depth must be a non-negative integer")


@dataclass
class Function(_Named):
    return_type: str
    parameters: list[Field] = field(default_factory=list)
    is_static: bool = False
    is_declaration: bool = False
    is_inline: bool = False

    def __post_init__(self):
        super().__post_init__()
        _text(self.return_type, "Function return type")
        if self.parameters:
            self.parameters = _items(self.parameters, Field, "parameters")


@dataclass
class Struct(_Named):
    fields: list[Field] = field(default_factory=list)
    methods: list[Function] = field(default_factory=list)
    tag_name: str = ""
    uses: list[str] = field(default_factory=list)


@dataclass
class EnumValue(_Named):
    value: str | None = None


@dataclass
class Enum(_Named):
    values: list[EnumValue] = field(default_factory=list)
    tag_name: str = ""

    def __post_init__(self):
        super().__post_init__()
        self.values = _items(self.values, EnumValue, "values")


@dataclass
class Union(_Named):
    fields: list[Field] = field(default_factory=list)
    tag_name: str = ""
    uses: list[str] = field(default_factory=list)


@dataclass
class Alias(_Named):
    original_type: str
    uses: list[str] = field(default_factory=list)

    def __post_init__(self):
        super().__post_init__()
        _text(self.original_type, "Original type")


def _object(value, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    return value


def _items(values, model, path):
    """Report the full JSON location, even inside a callback parameter list."""
    if not isinstance(values, (list, tuple, set)):
        raise ValueError(f"{path} must be an array")
    result = []
    for index, value in enumerate(values):
        if isinstance(value, model):
            result.append(value)
            continue
        location = f"{path}[{index}]"
        if model is str:
            raise ValueError(f"{location} must be a string")
        if model is EnumValue and isinstance(value, str):
            value = {"name": value}
        entry = _object(value, location)
        if model is Function:
            entry = dict(
                entry,
                parameters=_items(
                    entry.get("parameters", []), Field, f"{location}.parameters"
                ),
            )
        try:
            result.append(model(**entry))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{location}: {exc}") from exc
    return result


def _named_types(values, model, path):
    result = {}
    for name, value in _object(values, path).items():
        if isinstance(value, model):
            result[name] = value
            continue
        location = f"{path}[{name!r}]"
        if model is Alias and isinstance(value, str):
            value = {"original_type": value}
        entry = _object(value, location)
        fields = {"name": entry.get("name", name)}
        if model is Alias:
            fields["original_type"] = entry.get("original_type", "")
        else:
            fields["tag_name"] = entry.get("tag_name", "")
            if not isinstance(fields["tag_name"], str):
                raise ValueError(f"{location}.tag_name must be a string")
        for key, child in _MEMBERS[model].items():
            fields[key] = _items(entry.get(key, []), child, f"{location}.{key}")
        try:
            result[name] = model(**fields)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{location}: {exc}") from exc
    return result


_MEMBERS = {
    Alias: {"uses": str},
    Enum: {"values": EnumValue},
    Struct: {"fields": Field, "methods": Function, "uses": str},
    Union: {"fields": Field, "uses": str},
}
_TYPES = {"aliases": Alias, "enums": Enum, "structs": Struct, "unions": Union}


@dataclass
class FileModel:
    file_path: str
    name: str = ""
    structs: dict[str, Struct] = field(default_factory=dict)
    enums: dict[str, Enum] = field(default_factory=dict)
    functions: list[Function] = field(default_factory=list)
    globals: list[Field] = field(default_factory=list)
    includes: set[str] = field(default_factory=set)
    macros: list[str] = field(default_factory=list)
    aliases: dict[str, Alias] = field(default_factory=dict)
    unions: dict[str, Union] = field(default_factory=dict)
    include_relations: list[IncludeRelation] = field(default_factory=list)
    anonymous_relationships: dict[str, list[str]] = field(default_factory=dict)
    placeholder_headers: set[str] = field(default_factory=set)
    include_relations_resolved: bool = False
    relative_path: str = ""

    def __post_init__(self):
        if not self.name:
            self.name = Path(self.file_path).name

    def to_dict(self) -> dict:
        """Keep declaration order. Sort only unordered sets and relationships."""
        data = asdict(self)
        for key in ("includes", "placeholder_headers"):
            data[key] = sorted(data[key])
        data["include_relations"].sort(
            key=lambda edge: (edge["source_file"], edge["included_file"])
        )
        for children in data["anonymous_relationships"].values():
            children.sort()
        for key in ("structs", "unions", "aliases"):
            for record in data[key].values():
                record["uses"].sort()
        return data

    @classmethod
    def from_dict(cls, data: dict) -> FileModel:
        result = _object(data, "file").copy()
        _text(data.get("file_path"), "file_path")
        for key in ("name", "relative_path"):
            if not isinstance(data.get(key, ""), str):
                raise ValueError(f"{key} must be a string")
        for key in ("includes", "placeholder_headers"):
            result[key] = set(_items(data.get(key, []), str, key))
        if isinstance(data.get("macros"), dict):
            result["macros"] = list(data["macros"])
        for key, model in (
            ("macros", str),
            ("globals", Field),
            ("functions", Function),
            ("include_relations", IncludeRelation),
        ):
            result[key] = _items(result.get(key, []), model, key)
        for key, model in _TYPES.items():
            result[key] = _named_types(data.get(key, {}), model, key)
        key = "anonymous_relationships"
        result[key] = {
            name: _items(children, str, f"{key}[{name!r}]")
            for name, children in _object(data.get(key, {}), key).items()
        }
        return cls(**result)


_IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b")
_BUILTINS = set(
    """
    void char short int long float double signed unsigned const volatile static extern
    auto register inline restrict size_t ptrdiff_t intptr_t uintptr_t bool true false NULL nullptr
    int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t
""".split()
)


@dataclass
class ProjectModel:
    project_name: str
    source_folder: str
    files: dict[str, FileModel] = field(default_factory=dict)

    def __post_init__(self):
        _text(self.project_name, "Project name")
        _text(self.source_folder, "Source folder")

    def to_bytes(self) -> bytes:
        data = {
            "project_name": self.project_name,
            "source_folder": self.source_folder,
            "files": {name: file.to_dict() for name, file in self.files.items()},
        }
        return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True).encode(
            "utf-8"
        )

    def save(self, file_path: str | Path) -> None:
        Path(file_path).write_bytes(self.to_bytes())

    @classmethod
    def from_dict(cls, data: dict) -> ProjectModel:
        _object(data, "model")
        files = {}
        for path, file_data in _object(data.get("files", {}), "files").items():
            try:
                files[path] = FileModel.from_dict(file_data)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"files[{path!r}].{exc}") from exc
        return cls(
            project_name=data.get("project_name", "Unknown"),
            source_folder=data.get("source_folder", data.get("project_root", "")),
            files=files,
        )

    @classmethod
    def load(cls, file_path: str | Path) -> ProjectModel:
        try:
            return cls.from_dict(
                json.loads(Path(file_path).read_text(encoding="utf-8-sig"))
            )
        except (OSError, ValueError) as exc:
            raise ValueError(f"Failed to load model from {file_path}: {exc}") from exc

    def update_uses_fields(self):
        """Link field and alias type identifiers to known project types."""
        types = {
            name
            for file in self.files.values()
            for key in _TYPES
            for name in getattr(file, key)
        }
        types.difference_update(_BUILTINS)
        for file in self.files.values():
            for record in chain(file.structs.values(), file.unions.values()):
                names = {
                    name
                    for member in record.fields
                    for name in _IDENTIFIER.findall(member.type)
                }
                record.uses = sorted(types.intersection(names))
            for alias in file.aliases.values():
                names = _IDENTIFIER.findall(alias.original_type)
                alias.uses = sorted(types.intersection(names) - {alias.name})
