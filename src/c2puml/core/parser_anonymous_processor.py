"""Resolve records and direct containment without recursively parsing record bodies."""

from collections import deque
from functools import partial

from ..models import Enum, EnumValue, FileModel, Struct, Union
from .parse_utils import find_matching_brace
from .parser_tokenizer import (
    CTokenizer,
    Record,
    TokenType,
    find_enum_values,
    find_struct_members,
)


class AnonymousTypedefProcessor:
    """Assign stable, parent-qualified names, retaining named C tags."""

    def __init__(self):
        self.tokenizer = CTokenizer()

    def process_file_model(self, file_model: FileModel, tokens=(), records=()) -> None:
        pending = deque((tokens, record) for record in records)
        names = {r.name for r in records}
        for collection in (
            file_model.structs,
            file_model.enums,
            file_model.unions,
            file_model.aliases,
        ):
            names.update(collection)

        def register(parent, source, start, opening, end, field):
            kind = source[start]
            if opening == start + 2:
                tag = source[start + 1].value
                names.add(tag)
                pending.append((source, Record(kind.type, tag, "", start, end)))
                return f"{kind.value} {tag}"
            base = f"{parent}_{field}"
            name = base
            suffix = 2
            while name in names:
                name = f"{base}_{suffix}"
                suffix += 1
            names.add(name)
            pending.append((source, Record(kind.type, name, "", start, end)))
            file_model.anonymous_relationships.setdefault(parent, []).append(name)
            return name

        def resolve_signature(parent, text):
            """Callback types can contain anonymous records in their parameters."""
            if "{" not in text:
                return text
            text = text.replace("\n", " ")
            source = self.tokenizer.filter_tokens(self.tokenizer.tokenize(text))
            parts = []
            cursor = i = 0
            while i + 1 < len(source):
                if (
                    source[i].value not in ("struct", "union", "enum")
                    or source[i + 1].value != "{"
                ):
                    i += 1
                    continue
                end = find_matching_brace(source, i + 1)
                if end is None:
                    break
                field = f"arg_{i}"
                for j in range(end + 1, len(source)):
                    if source[j].value in (",", ")"):
                        break
                    if source[j].type == TokenType.IDENTIFIER:
                        field = source[j].value
                        break
                name = register(parent, source, i, i + 1, end, field)
                parts.extend([text[cursor : source[i].column], name])
                cursor = source[end].column + 1
                i = end + 1
            return "".join(parts) + text[cursor:]

        for alias in file_model.aliases.values():
            alias.original_type = resolve_signature(alias.name, alias.original_type)
        existing: list[Struct | Union] = [
            *file_model.structs.values(),
            *file_model.unions.values(),
        ]
        for item_type in existing:
            for member in item_type.fields:
                member.type = resolve_signature(item_type.name, member.type)

        while pending:
            source, record = pending.popleft()
            name = record.name
            if record.kind == TokenType.ENUM:
                values = []
                for item in find_enum_values(source, record.start, record.end):
                    key, _, value = item.partition("=")
                    if key.strip():
                        values.append(EnumValue(key.strip(), value.strip() or None))
                file_model.enums[name] = Enum(name, values, tag_name=record.tag)
                continue
            fields = find_struct_members(
                source,
                record.start,
                record.end,
                nested=partial(register, name),
            )
            for member in fields:
                if "{" in member.type:
                    member.type = resolve_signature(name, member.type)
            if record.kind == TokenType.STRUCT:
                file_model.structs[name] = Struct(name, fields, tag_name=record.tag)
            else:
                file_model.unions[name] = Union(name, fields, tag_name=record.tag)
