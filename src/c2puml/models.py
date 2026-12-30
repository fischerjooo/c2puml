"""C declarations and the JSON format shared by the three processing stages."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field, fields
from functools import cache
from itertools import chain
from pathlib import Path, PureWindowsPath
from typing import Any

from .outputs import write_model
from .references import TypeIndex
from .utils import unique_mapping


def _raw_digest(source: bytes | Path) -> str:
    """Load hashing support only for paired snapshots. Reuse staged bytes."""
    from hashlib import sha256

    if isinstance(source, bytes):
        return sha256(source).hexdigest()
    digest = sha256()
    with source.open("rb") as stream:
        while block := stream.read(128 * 1024):
            digest.update(block)
    return digest.hexdigest()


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
        if not isinstance(self.parameters, list) or not all(
            isinstance(item, Field) for item in self.parameters
        ):
            self.parameters = _items(self.parameters, Field, "parameters")
        for flag in ("is_static", "is_declaration", "is_inline"):
            if type(getattr(self, flag)) is not bool:
                raise ValueError(f"{flag} must be a boolean")


@dataclass
class Struct(_Named):
    fields: list[Field] = field(default_factory=list)
    methods: list[Function] = field(default_factory=list)
    tag_name: str = ""
    uses: list[str] = field(default_factory=list)
    is_anonymous_typedef: bool = False


@dataclass
class EnumValue(_Named):
    value: str | None = None


@dataclass
class Enum(_Named):
    values: list[EnumValue] = field(default_factory=list)
    tag_name: str = ""
    is_anonymous_typedef: bool = False

    def __post_init__(self):
        super().__post_init__()
        self.values = _items(self.values, EnumValue, "values")


@dataclass
class Union(_Named):
    fields: list[Field] = field(default_factory=list)
    tag_name: str = ""
    uses: list[str] = field(default_factory=list)
    is_anonymous_typedef: bool = False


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
        if model is Field or model is EnumValue:
            for key in ("value", "bit_width") if model is Field else ("value",):
                if entry.get(key) is not None and not isinstance(entry[key], str):
                    raise ValueError(f"{location}.{key} must be a string or null")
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
        if entry.get("name", name) != name:
            raise ValueError(f"{location}.name does not match the type key")
        fields = {"name": name}
        if model is Alias:
            fields["original_type"] = entry.get("original_type", "")
        else:
            fields["is_anonymous_typedef"] = entry.get("is_anonymous_typedef", False)
            if type(fields["is_anonymous_typedef"]) is not bool:
                raise ValueError(f"{location}.is_anonymous_typedef must be a boolean")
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
    include_order: list[str] = field(default_factory=list)

    def __post_init__(self):
        # Transient parser evidence, outside the saved model fields.
        self._possible_handlers: dict[int, tuple[int, str]] = {}
        self._function_types: dict[str, Function | str] = {}
        self._quoted_includes: dict[str, int] | None = None
        if not self.name:
            self.name = PureWindowsPath(self.file_path).name

    def _qualify_tag(self, kind: str, name: str) -> None:
        """Keep the ordinary identifier free for a distinct typedef."""
        records = getattr(self, kind + "s")
        qualified = f"{kind} {name}"
        if qualified in records:
            raise ValueError(f"{self.name}: cannot overwrite existing {qualified!r}")
        record = records.pop(name)
        record.tag_name = name
        record.name = qualified
        records[record.name] = record
        children = self.anonymous_relationships
        if name in children:
            children[record.name] = children.pop(name)

    def to_dict(self) -> dict:
        """Return a detached copy in the same form as the saved JSON."""
        return json.loads(_dumps(self))

    @classmethod
    def from_dict(cls, data: dict) -> FileModel:
        result = _object(data, "file").copy()
        _text(data.get("file_path"), "file_path")
        for key in ("name", "relative_path"):
            if not isinstance(data.get(key, ""), str):
                raise ValueError(f"{key} must be a string")
        if type(data.get("include_relations_resolved", False)) is not bool:
            raise ValueError("include_relations_resolved must be a boolean")
        for key in ("includes", "placeholder_headers"):
            result[key] = set(_items(data.get(key, []), str, key))
        if isinstance(data.get("macros"), dict):
            result["macros"] = list(data["macros"])
        for key, model in (
            ("include_order", str),
            ("macros", str),
            ("globals", Field),
            ("functions", Function),
            ("include_relations", IncludeRelation),
        ):
            result[key] = _items(result.get(key, []), model, key)
        for key, record in _TYPES.items():
            result[key] = _named_types(data.get(key, {}), record, key)
        key = "anonymous_relationships"
        result[key] = {
            name: _items(children, str, f"{key}[{name!r}]")
            for name, children in _object(data.get(key, {}), key).items()
        }
        return cls(**result)


@cache
def _field_names(model: type) -> tuple[str, ...]:
    # The JSON encoder can reuse the same order for every record of this type.
    return tuple(sorted(f.name for f in fields(model)))


def _encode_record(record: Any) -> dict:
    """Expose just the wire fields, without recursively copying the whole model."""
    names = _field_names(record.__class__)
    data = {name: getattr(record, name) for name in names}
    if isinstance(record, FileModel):
        if not record.include_order:
            del data["include_order"]
        data["includes"] = sorted(record.includes)
        data["placeholder_headers"] = sorted(record.placeholder_headers)
        data["include_relations"] = sorted(
            record.include_relations,
            key=lambda edge: (edge.source_file, edge.included_file),
        )
        data["anonymous_relationships"] = {
            key: sorted(children)
            for key, children in sorted(record.anonymous_relationships.items())
        }
        for key in _TYPES:
            if len(data[key]) > 1:
                data[key] = dict(sorted(data[key].items()))
    elif isinstance(record, ProjectModel):
        if record.raw_sha256 is None:
            del data["raw_sha256"]
        data["files"] = dict(sorted(record.files.items()))
    elif isinstance(record, (Struct, Union, Alias)):
        data["uses"] = sorted(record.uses)
    if isinstance(record, (Struct, Union, Enum)) and not record.is_anonymous_typedef:
        del data["is_anonymous_typedef"]
    return data


def _dumps(model, indent=None):
    return json.dumps(
        model,
        default=_encode_record,
        ensure_ascii=False,
        indent=indent,
        separators=(",", ":") if indent is None else None,
    )


@dataclass
class ProjectModel:
    project_name: str
    source_folder: str
    files: dict[str, FileModel] = field(default_factory=dict)
    raw_sha256: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        _text(self.project_name, "Project name")
        _text(self.source_folder, "Source folder")

    def to_bytes(self, *, indent: int | None = None) -> bytes:
        """Serialize deterministic UTF-8 JSON. Use indent=2 for human review."""
        return _dumps(self, indent).encode("utf-8")

    def save(self, file_path: str | Path, *, indent: int | None = None) -> None:
        write_model(Path(file_path), self.to_bytes(indent=indent))

    @classmethod
    def from_dict(cls, data: dict) -> ProjectModel:
        _object(data, "model")
        digest = data.get("raw_sha256")
        if "raw_sha256" in data and (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
        ):
            raise ValueError("Invalid raw_sha256 in transformed model")
        files = {}
        for path, file_data in _object(data.get("files", {}), "files").items():
            try:
                _text(path, "key")
                file = FileModel.from_dict(file_data)
                if file.name != path and file.name != PureWindowsPath(path).name:
                    raise ValueError(f"name {file.name!r} does not match the file key")
                files[path] = file
            except (TypeError, ValueError) as exc:
                raise ValueError(f"files[{path!r}].{exc}") from exc
        return cls(
            project_name=data.get("project_name", "Unknown"),
            source_folder=data.get("source_folder", data.get("project_root", "")),
            files=files,
            raw_sha256=digest,
        )

    @classmethod
    def load(cls, file_path: str | Path, *, as_raw: bool = False) -> ProjectModel:
        """Load a snapshot. For transformation, fingerprint exactly the bytes parsed."""
        try:
            path = Path(file_path)
            if as_raw:
                content = path.read_bytes()
                digest = _raw_digest(content)
                text = content.decode("utf-8-sig")
                del content
            else:
                text = path.read_text(encoding="utf-8-sig")
            data = json.loads(text, object_pairs_hook=unique_mapping)
            del text
            model = cls.from_dict(data)
            if as_raw:
                model.raw_sha256 = digest
            return model
        except (OSError, ValueError, RecursionError) as exc:
            raise ValueError(f"Failed to load model from {file_path}: {exc}") from exc

    def update_uses_fields(self) -> None:
        """Link field and alias type identifiers to known project types."""
        types = TypeIndex(self.files)
        for file in self.files.values():
            records: Iterable[Struct | Union] = chain(
                file.structs.values(), file.unions.values()
            )
            for record in records:
                record.uses = sorted(
                    types.dependencies(
                        file.name, (member.type for member in record.fields)
                    )
                )
            for alias in file.aliases.values():
                names = types.dependencies(file.name, (alias.original_type,))
                names.discard(alias.name)
                alias.uses = sorted(names)
