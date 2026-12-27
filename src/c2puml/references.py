"""Resolve C type names and include spellings independently of diagram layout."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import cached_property
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import FileModel


def include_paths(source: str, files: dict[str, FileModel]) -> dict[str, list[str]]:
    """Group alternate spellings of each include under its unique filename."""
    paths: dict[str, list[str]] = {}
    for include in sorted(files[source].includes):
        path = include.strip('<>"').replace("\\", "/")
        target = path.rsplit("/", 1)[-1]
        if target != source and target in files:
            paths.setdefault(target, []).append(path)
    return paths


TYPE_REFERENCE = re.compile(r"\b(?:(struct|union|enum)\s+)?([A-Za-z_]\w*)\b")
_BUILTINS = set(
    """
    void char short int long float double signed unsigned const volatile static extern
    auto register inline restrict size_t ptrdiff_t intptr_t uintptr_t bool true false NULL nullptr
    int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t
""".split()
)


class TypeIndex:
    """C tag names and ordinary identifiers occupy separate namespaces."""

    def __init__(self, files: dict[str, FileModel]) -> None:
        self.files = files
        self._last_source = ""
        self._reachable: set[str] = set()
        self.names = {
            name
            for file in files.values()
            for collection in (file.structs, file.unions, file.enums, file.aliases)
            for name in collection
        }
        self.names.difference_update(_BUILTINS)

    @cached_property
    def tags(self) -> dict[tuple[str, str], dict[str, str]]:
        """Build the tag index only when a spelling actually uses a C tag."""
        tags: dict[tuple[str, str], dict[str, str]] = {}
        for file in self.files.values():
            for kind, records in (
                ("struct", file.structs),
                ("union", file.unions),
                ("enum", file.enums),
            ):
                for name, record in records.items():
                    tag = record.tag_name or name
                    tags.setdefault((kind, tag), {})[file.name] = name
        return tags

    @cached_property
    def by_name(self) -> dict[str, FileModel]:
        return {file.name: file for file in self.files.values()}

    def _visible_from(self, source: str) -> set[str]:
        # Only ambiguous tags require walking includes. Resolve one source at
        # a time so long include chains do not retain a quadratic set of paths.
        if source != self._last_source:
            seen = {source}
            pending = [source]
            while pending:
                for header in include_paths(pending.pop(), self.by_name):
                    if header not in seen:
                        seen.add(header)
                        pending.append(header)
            self._last_source, self._reachable = source, seen
        return self._reachable

    def dependencies(self, path: str, spellings: Iterable[str]) -> set[str]:
        found: set[str] = set()
        for spelling in spellings:
            if spelling.isidentifier():
                if spelling in self.names:
                    found.add(spelling)
                continue
            for kind, name in TYPE_REFERENCE.findall(spelling):
                if not kind:
                    if name in self.names:
                        found.add(name)
                    continue
                candidates = self.tags.get((kind, name), {})
                if path in candidates:
                    found.add(candidates[path])
                elif len(candidates) == 1:
                    found.update(candidates.values())
                elif candidates:
                    visible = self._visible_from(path).intersection(candidates)
                    if len(visible) == 1:
                        found.add(candidates[visible.pop()])
        return found
