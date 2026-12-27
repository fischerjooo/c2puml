"""Resolve anonymous C records in members and callback signatures."""

import re
from collections import deque

from ..models import FileModel, Struct, Union
from .parse_utils import find_matching_brace
from .parser_tokenizer import CTokenizer, find_struct_members


class AnonymousTypedefProcessor:
    """Assign stable, parent-qualified names and preserve direct containment."""

    def __init__(self):
        self.tokenizer = CTokenizer()

    def process_file_model(self, file_model: FileModel) -> None:
        # Visit each record once. Nested records enter the queue when their
        # parent is parsed, so arbitrary levels do not require repeated scans.
        pending = deque([*file_model.structs.values(), *file_model.unions.values()])
        names = (
            set(file_model.structs)
            | set(file_model.enums)
            | set(file_model.unions)
            | set(file_model.aliases)
        )

        def resolve(parent: str, text: str, member: str = "") -> str:
            if "{" not in text:
                return text
            # Token positions below refer to a single logical line.
            text = text.replace("\n", " ")
            tokens = self.tokenizer.filter_tokens(self.tokenizer.tokenize(text))
            parts = []
            cursor = 0
            i = 0
            while i + 1 < len(tokens):
                kind = tokens[i].value
                if kind not in ("struct", "union") or tokens[i + 1].value != "{":
                    i += 1
                    continue
                end = find_matching_brace(tokens, i + 1)
                if end is None:
                    break
                after = tokens[end].column + 1
                field = member
                if not field:
                    match = re.match(r"[\s*]*([A-Za-z_]\w*)", text[after:])
                    field = match[1] if match else f"arg_{i}"
                base = f"{parent}_{field}"
                name = base
                suffix = 2
                while name in names:
                    name = f"{base}_{suffix}"
                    suffix += 1
                names.add(name)
                fields = find_struct_members(tokens, i, end)
                if kind == "struct":
                    child = Struct(name, fields)
                    file_model.structs[name] = child
                else:
                    child = Union(name, fields)
                    file_model.unions[name] = child
                pending.append(child)
                file_model.anonymous_relationships.setdefault(parent, []).append(name)
                parts.extend([text[cursor : tokens[i].column], name])
                cursor = after
                i = end + 1
            return "".join(parts) + text[cursor:]

        for alias in file_model.aliases.values():
            alias.original_type = resolve(alias.name, alias.original_type)
        while pending:
            record = pending.popleft()
            for field in record.fields:
                field.type = resolve(record.name, field.type, field.name)
