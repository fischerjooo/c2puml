"""Resolve C type names and include spellings independently of diagram layout."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from functools import cached_property
from itertools import chain
from typing import TYPE_CHECKING

from .literals import LITERALS

if TYPE_CHECKING:
    from .models import FileModel


def basename(path: str) -> str:
    return path.strip('<>"').replace("\\", "/").rpartition("/")[2]


def include_paths(source: str, files: dict[str, FileModel]) -> dict[str, list[str]]:
    """Group alternate spellings of each include under its unique filename."""
    paths: dict[str, list[str]] = {}
    for include in sorted(files[source].includes):
        path = include.strip('<>"').replace("\\", "/")
        target = path.rsplit("/", 1)[-1]
        if target != source and target in files:
            paths.setdefault(target, []).append(path)
    return paths


def ordered_headers(files: Iterable[FileModel]) -> dict[str, dict[str, int]]:
    """Rank recorded first occurrences only, never a sorted legacy set."""
    order: dict[str, dict[str, int]] = {}
    for file in files:
        if file.include_order:
            ranks = order[file.name] = {}
            for position, path in enumerate(file.include_order):
                if path in file.includes:
                    key = basename(path)
                    ranks.setdefault(key, position)
    return order


def reachable_files(source: str, adjacency: Mapping[str, Collection[str]]) -> set[str]:
    """Return the source and all files reachable through the supplied edges."""
    return _closure({source}, adjacency)


def _closure(seen: set[str], adjacency: Mapping[str, Collection[str]]) -> set[str]:
    pending = list(seen)
    while pending:
        for target in adjacency.get(pending.pop(), ()):
            if target not in seen:
                seen.add(target)
                pending.append(target)
    return seen


_CACHED_HEADERS = 8


class IncludeGraph:
    """Resolve visible definitions on a fixed include graph for one pass."""

    def __init__(self, adjacency: Mapping[str, Collection[str]]) -> None:
        self._includes = adjacency
        self._consumers: dict[str, set[str]] = {}
        self._peer_source: str | None = None
        self._last_source: str | None = None
        self._reachable: set[str] = set()

    @cached_property
    def _reverse(self) -> dict[str, list[str]]:
        reverse: dict[str, list[str]] = {}
        for source, headers in self._includes.items():
            for header in headers:
                reverse.setdefault(header, []).append(source)
        return reverse

    def earlier(
        self,
        source: str,
        candidates: Collection[str],
        order: Mapping[str, dict[str, int]],
    ) -> set[str]:
        """Find declarations in earlier sibling subtrees of actual consumers."""
        if not order:
            return set()
        # Walk upwards on both sides. Scanning every preceding sibling for
        # every reference becomes quadratic for wide umbrella headers.
        positions: dict[str, int] = {}
        for child in reachable_files(source, self._reverse):
            for parent in self._reverse.get(child, ()):
                if parent in order and child in order[parent]:
                    rank = order[parent][child]
                    positions[parent] = min(rank, positions.get(parent, rank))
        matches = set()
        if positions:
            for candidate in candidates:
                for child in reachable_files(candidate, self._reverse):
                    if any(
                        parent in positions
                        and order[parent].get(child, positions[parent])
                        < positions[parent]
                        for parent in self._reverse.get(child, ())
                    ):
                        matches.add(candidate)
                        break
        return matches

    def common_predecessor(
        self,
        source: str,
        candidates: Collection[str],
        order: Mapping[str, dict[str, int]],
    ) -> set[str]:
        """Require the same direct provider before this header in every parent."""
        parents = self._reverse.get(source)
        if not parents:
            return set()
        matches = self.peers(source).intersection(candidates)
        if len(matches) != 1:
            return set()
        provider = next(iter(matches))
        for parent in parents:
            ranks = order.get(parent, {})
            if provider not in ranks or ranks[provider] >= ranks.get(source, -1):
                return set()
        return matches

    def consumers(self, header: str, headers: Collection[str]) -> set[str]:
        """Find source consumers and standalone header roots, including through cycles."""
        return {
            name
            for name in reachable_files(header, self._reverse)
            if name not in headers or name not in self._reverse
        }

    def co_visible(self, source: str) -> set[str]:
        """Files sharing at least one translation unit with source."""
        return _closure(reachable_files(source, self._reverse), self._includes)

    def peers(self, path: str) -> set[str]:
        if path != self._peer_source:
            self._peers = self.co_visible(path)
            self._peer_source = path
        return self._peers

    def type_sources(self, source: str, candidates: Collection[str]) -> set[str]:
        """A consumer can complete an opaque tag before or after the shared header."""
        return self.visible(source, candidates) or self._matches(
            self.peers(source), candidates
        )

    def visible(self, source: str, candidates: Collection[str]) -> set[str]:
        """Keep exactly the candidate filenames reachable from this source."""
        # Bound reverse walks across the entire pass. Evicting a header could
        # force a full traversal for each source with the same set of tags.
        if source != self._last_source and len(candidates) <= _CACHED_HEADERS:
            missing = set(candidates).difference(self._consumers)
            if len(self._consumers) + len(missing) <= _CACHED_HEADERS:
                for name in missing:
                    self._consumers[name] = reachable_files(name, self._reverse)
                return {name for name in candidates if source in self._consumers[name]}
        # Beyond the shared budget use one forward walk per source.
        if source != self._last_source:
            self._reachable = reachable_files(source, self._includes)
            self._last_source = source
        return self._matches(self._reachable, candidates)

    @staticmethod
    def _matches(files: set[str], candidates: Collection[str]) -> set[str]:
        # A widely reused tag may have thousands of unrelated definitions.
        if len(files) < len(candidates):
            return {name for name in files if name in candidates}
        return files.intersection(candidates)


TYPE_REFERENCE = re.compile(r"\b(?:(struct|union|enum)\s+)?([A-Za-z_]\w*)\b")
_BUILTINS = set(
    """
    void char short int long float double signed unsigned const volatile static extern
    auto register inline restrict size_t ptrdiff_t intptr_t uintptr_t bool true false NULL nullptr
    int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t
""".split()
)


def is_bare_tag(record) -> bool:
    """The model name itself is the tag, not a typedef or a qualified key."""
    return not record.tag_name and not record.is_anonymous_typedef


def _records(file):
    for kind, records in (
        ("struct", file.structs),
        ("union", file.unions),
        ("enum", file.enums),
    ):
        for name, record in records.items():
            yield kind, name, record


def is_record_typedef(kind: str, name: str, record) -> bool:
    return not is_bare_tag(record) and name != f"{kind} {record.tag_name}"


def typedef_names(file: FileModel) -> Iterable[str]:
    """Yield ordinary type names, including typedefs stored as records."""
    yield from file.aliases
    for kind, name, record in _records(file):
        if is_record_typedef(kind, name, record):
            yield name


def record_tags(file) -> Iterable[tuple[str, str, str]]:
    """Yield the C tag and model name for each record in a file."""
    for kind, name, record in _records(file):
        if not record.is_anonymous_typedef:
            yield kind, record.tag_name or name, name


def forward_kind(name: str, spelling: str) -> str | None:
    """Return the tag kind only for direct aliases such as typedef struct T T."""
    kind, _, tag = spelling.partition(" ")
    return kind if tag == name and kind in ("struct", "union", "enum") else None


def qualify_shared_tags(files: dict[str, FileModel]) -> bool:
    """Qualify bare tags that share a translation unit with a distinct typedef."""
    ordinary: dict[str, set[str]] = {}
    for file in files.values():
        for _, name, record in _records(file):
            if record.is_anonymous_typedef or (
                record.tag_name and record.tag_name != name
            ):
                ordinary.setdefault(name, set()).add(file.name)
        for name, alias in file.aliases.items():
            if forward_kind(name, alias.original_type) is None:
                ordinary.setdefault(name, set()).add(file.name)
    if not ordinary:
        return False
    changed = False
    graph = None
    for file in files.values():
        conflicts = [
            (kind, name)
            for kind, name, record in _records(file)
            if name in ordinary and is_bare_tag(record)
        ]
        if not conflicts:
            continue
        if graph is None:
            graph = IncludeGraph(
                {name: tuple(include_paths(name, files)) for name in files}
            )
        visible = graph.co_visible(file.name)
        for kind, name in conflicts:
            if not visible.isdisjoint(ordinary[name]):
                file._qualify_tag(kind, name)
                changed = True
    return changed


class TypeIndex:
    """C tag names and ordinary identifiers occupy separate namespaces."""

    def __init__(self, files: dict[str, FileModel]) -> None:
        self.files = files
        self._units: dict[str, set[str]] = {}
        self.names = {
            name
            for file in files.values()
            for collection in (file.structs, file.unions, file.enums, file.aliases)
            for name in collection
        }
        self.names.difference_update(_BUILTINS)
        # Snapshot before transformations can remove enum definitions.
        self._values: dict[str, set[str]] = {}
        for file in files.values():
            constants = (
                item.name for enum in file.enums.values() for item in enum.values
            )
            for name in chain(
                constants,
                (item.name for item in file.globals),
                (fn.name for fn in file.functions),
            ):
                if name in self.names:
                    self._values.setdefault(name, set()).add(file.name)

    def check_typedef_renames(self, destinations: dict[str, dict[str, str]]) -> None:
        """Check surviving ordinary names after all moves and removals."""
        owners: dict[str, set[str]] = {}
        for file in self.files.values():
            for name in typedef_names(file):
                if name not in destinations:
                    continue
                paths = owners.setdefault(name, set())
                if file.name in paths and file.name in destinations[name]:
                    raise ValueError(
                        f"{file.name}: rename would merge typedefs into {name!r}"
                    )
                paths.add(file.name)

        for name, paths in owners.items():
            if len(paths) < 2:
                continue
            origins = destinations[name]
            if paths == origins.keys() and len(set(origins.values())) == 1:
                continue
            for path, original in origins.items():
                for other in sorted(paths & self._graph.co_visible(path)):
                    if origins.get(other, name) != original:
                        raise ValueError(
                            f"{path} and {other}: rename would merge typedefs into {name!r}"
                        )

    def is_value(self, path: str, name: str) -> bool:
        """An ordinary value can share a tag name, but not a typedef."""
        sources = self._values.get(name)
        if not sources:
            return False
        return (
            path in sources
            or bool(self._graph.visible(path, sources))
            or bool(self._graph.earlier(path, sources, self._order))
        )

    @cached_property
    def _order(self) -> dict[str, dict[str, int]]:
        return ordered_headers(self.files.values())

    @cached_property
    def tags(self) -> dict[tuple[str, str], dict[str, str]]:
        """Build the tag index only when a spelling actually uses a C tag."""
        tags: dict[tuple[str, str], dict[str, str]] = {}
        for file in self.files.values():
            for kind, tag, name in record_tags(file):
                tags.setdefault((kind, tag), {})[file.name] = name
        return tags

    @cached_property
    def _graph(self) -> IncludeGraph:
        """Resolve cross-file references within their include context."""
        files = {file.name: file for file in self.files.values()}
        return IncludeGraph(
            {
                name: tuple(include_paths(name, files))
                for name, file in files.items()
                if file.includes
            }
        )

    def _shares_unit(self, path: str, target: str) -> bool:
        # Co-visibility is symmetric. Reuse common definitions across files,
        # then walk once per consuming file when the header budget is full.
        if target not in self._units and len(self._units) < _CACHED_HEADERS:
            self._units[target] = self._graph.co_visible(target)
        if target in self._units:
            return path in self._units[target]
        return target in self._graph.peers(path)

    def dependencies(
        self,
        path: str,
        spellings: Iterable[str],
        *,
        conflicts: list[dict[str, str]] | None = None,
    ) -> set[str]:
        found: set[str] = set()
        for spelling in spellings:
            if spelling.isidentifier():
                if spelling in self.names and not self.is_value(path, spelling):
                    found.add(spelling)
                continue
            if "(" in spelling:
                from .core.c_grammar import declarator_parts

                spelling = " ".join(declarator_parts(spelling)[::2])
            if '"' in spelling or "'" in spelling:
                spelling = LITERALS.sub(" ", spelling)
            for kind, name in TYPE_REFERENCE.findall(spelling):
                if not kind:
                    if name in self.names and not self.is_value(path, name):
                        found.add(name)
                    continue
                candidates = self.tags.get((kind, name), {})
                if path in candidates:
                    found.add(candidates[path])
                elif len(candidates) == 1:
                    # An opaque tag may be completed later by a consumer,
                    # but never by a disconnected translation unit.
                    target = next(iter(candidates))
                    if self._shares_unit(path, target):
                        found.add(candidates[target])
                elif candidates:
                    visible = self._graph.type_sources(path, candidates)
                    if len(visible) == 1:
                        found.add(candidates[visible.pop()])
                    elif visible and conflicts is not None:
                        conflicts.append({file: candidates[file] for file in visible})
        return found
