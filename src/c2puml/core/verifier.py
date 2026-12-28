"""Non-fatal checks for declaration and relationship consistency."""

from __future__ import annotations

import logging
import re
from collections import Counter

from ..models import Enum, FileModel, ProjectModel, Struct, Union
from .parse_utils import LITERAL

_IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_TOKENS = re.compile(LITERAL + r"|[][(){}\\\n]")
_STRUCTURAL = re.compile(r"[(){}\[\]\\\n]")
_PAIRS = {")": "(", "]": "[", "}": "{"}


def _suspicious(text: str, *, value=False) -> bool:
    """Ignore delimiters inside C literals before balancing brackets."""
    if not text.strip("[]{}() \t\r\n\\"):
        return True
    if not _STRUCTURAL.search(text):
        return False
    if not value and re.search(r"}\s+\w+;\s*struct\s*\{", text):
        return True
    stack = []
    newlines = backslashes = 0
    for token in _TOKENS.finditer(text):
        char = text[token.start()]
        if char in "([{":
            stack.append(char)
        elif char in _PAIRS and (not stack or stack.pop() != _PAIRS[char]):
            return True
        elif char == "\n":
            newlines += 1
            if newlines > (3 if value else 5):
                return True
        elif char == "\\":
            backslashes += 1
            if backslashes > (5 if value else 10):
                return True
    return bool(stack)


def _members(fields, owner):
    for member in fields:
        if member.name == "..." and owner.startswith("function "):
            continue
        if not _IDENTIFIER.fullmatch(member.name):
            yield f"Invalid field name {member.name!r} in {owner}"
        if _suspicious(member.type):
            yield f"Suspicious field type {member.type!r} for {owner}.{member.name}"
        if member.value and _suspicious(str(member.value), value=True):
            yield f"Suspicious field value {member.value!r} for {owner}.{member.name}"


def _file_issues(file: FileModel):
    if not file.file_path.strip() or not file.name.strip():
        yield "Missing file name or path"
    for parent, children in file.anonymous_relationships.items():
        for name, count in Counter(children).items():
            if count > 1:
                yield f"Duplicate extracted anonymous entity {name!r} for parent {parent!r}"

    for kind, records in (
        ("struct", file.structs),
        ("union", file.unions),
        ("enum", file.enums),
        ("alias", file.aliases),
    ):
        for name, record in records.items():
            identifier = name
            if (
                isinstance(record, (Struct, Union, Enum))
                and name == f"{kind} {record.tag_name}"
            ):
                identifier = record.tag_name
            if not _IDENTIFIER.fullmatch(identifier) or not record.name.strip():
                yield f"Invalid {kind} name {name!r}"
            if isinstance(record, (Struct, Union)):
                yield from _members(record.fields, f"{kind} {name}")
            elif isinstance(record, Enum):
                for value in record.values:
                    if not _IDENTIFIER.fullmatch(value.name):
                        yield f"Invalid enum value name {value.name!r} in enum {name}"
            elif not record.original_type.strip():
                yield f"Alias original type is empty for {name!r}"

    for function in file.functions:
        if not _IDENTIFIER.fullmatch(function.name):
            yield f"Invalid function name {function.name!r}"
        if not function.return_type.strip():
            yield f"Function return type is empty for {function.name!r}"
        yield from _members(function.parameters, f"function {function.name}")
    yield from _members(file.globals, "global")


def _issues(model: ProjectModel):
    if not model.project_name.strip():
        yield "Project name is empty or whitespace"
    if not model.source_folder.strip():
        yield "Source folder is empty or whitespace"
    if not model.files:
        yield "No files found in project"
    for key, file in model.files.items():
        if key != file.name:
            yield f"Model.files key {key!r} does not match FileModel.name {file.name!r}"
        for edge in file.include_relations:
            for endpoint in (edge.source_file, edge.included_file):
                if endpoint not in model.files:
                    yield f"Unknown include endpoint {endpoint!r} in {key}"
        for issue in _file_issues(file):
            yield f"{issue} in {key}"


class ModelVerifier:
    """Report all problems in one pass. Header files can be diagram roots too."""

    def __init__(self):
        self.issues = []

    def verify_model(self, model: ProjectModel) -> tuple[bool, list[str]]:
        self.issues = list(_issues(model))
        for issue in self.issues:
            logging.getLogger(__name__).warning("%s", issue)
        return not self.issues, self.issues
