"""Build the same ordered diagram for built-in layouts and user templates."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from itertools import chain
from pathlib import Path
from typing import Any

from ..models import Alias, FileModel, ProjectModel
from ..references import (
    IncludeGraph,
    TypeIndex,
    basename,
    forward_kind,
    record_tags,
)
from .parse_utils import LITERAL
from .rendering import (
    ARROWS,
    KINDS,
    DiagramFile,
    RenderOptions,
    TemplateFile,
    identifier,
)

# Match the identifier slot. Array bounds may themselves contain arbitrary
# expressions, so leave the suffix intact when inserting a name.
_QUALIFIER = (
    r"const|volatile|restrict|_Atomic|constexpr|_Noreturn|noreturn"
    r"|__restrict(?:__)?|__unaligned|_Nullable|_Nonnull|_Null_unspecified"
)
_DECLARATOR = re.compile(
    LITERAL + r"|[][)]|"
    rf"\(\s*(?P<ptr>\*(?:\s*(?:\*|(?:{_QUALIFIER})\b))*)"
    r"(?:\s*(?P<name>[A-Za-z_]\w*))?\s*(?=\[|\)\s*[\[(])"
)


def _declarator_tokens(spelling: str, offset: int = 0) -> Iterator[re.Match[str]]:
    """Skip literals and bounds such as sizeof(int (*)[3]) in an array."""
    depth = 0
    for token in _DECLARATOR.finditer(spelling, offset):
        if token[0] == "[":
            depth += 1
        elif token[0] == "]":
            depth -= 1
        elif not depth:
            yield token


def pointer_slot(spelling: str) -> re.Match[str] | None:
    """Find the innermost parenthesized pointer in a declaration."""
    if "(" not in spelling:
        return None
    return next((t for t in _declarator_tokens(spelling) if t["ptr"]), None)


def _is_callback(name: str, spelling: str) -> bool:
    """Distinguish a pointer to a function from one passed as an argument."""
    pointer = pointer_slot(spelling)
    if not pointer or pointer["name"] not in (None, name):
        return False
    if not pointer["name"] and name in re.findall(
        r"\b(\w+)\s*\(", spelling[: pointer.start()]
    ):
        # A function typedef can take an unnamed callback parameter.
        return False
    end = next(_declarator_tokens(spelling, pointer.end()), None)
    return bool(
        end and end[0] == ")" and spelling[end.end() :].lstrip().startswith("(")
    )


@dataclass
class Node:
    id: str
    name: str
    kind: str
    filename: str
    data: Any
    stereotype: str
    color: str
    placeholder: bool = False
    sections: dict[str, list[str]] = field(default_factory=dict)
    puml: str = ""


@dataclass
class Edge:
    kind: str
    source: str
    target: str
    arrow: str
    depth: int = 0
    puml: str = ""


def is_header(file: DiagramFile) -> bool:
    return file.name.lower().endswith((".h", ".hpp", ".hxx"))


def is_static_object(spelling: str) -> bool:
    return "static" in spelling.partition("[")[0].split()


class ProjectIndex:
    """Resolve filenames and header visibility once for the whole generation run."""

    def __init__(self, project: ProjectModel, *, templated=False):
        self.name = project.project_name
        self._project = project
        self.files: dict[str, DiagramFile] = {}
        self._stems: dict[str, str] = {}
        self.headers: set[str] = set()
        self.functions: set[str] = set()
        self.globals: set[str] = set()
        self._internal: defaultdict[str, set[str]] = defaultdict(set)
        for file in project.files.values():
            if file.name in self.files:
                raise ValueError(f"Ambiguous filename in model: {file.name}")
            self.files[file.name] = TemplateFile(file) if templated else file
            for function in file.functions:
                if function.is_static:
                    self._internal[function.name].add(file.name)
            for variable in file.globals:
                if is_static_object(variable.type):
                    self._internal[variable.name].add(file.name)
            if is_header(file):
                self.headers.add(file.name)

        for name in self.headers:
            header = self.files[name]
            functions = {
                f.name
                for f in header.functions
                if f.is_declaration and not self.internal(name, f.name)
            }
            objects = {
                g.name for g in header.globals if not self.internal(name, g.name)
            }
            contested = (functions | objects) & self._internal.keys()
            if contested:
                consumers = self._include_graph.consumers(name, self.headers) or {name}
                # In valid C a static declaration must precede a matching
                # extern. One consumer without it establishes an external API.
                for symbol in contested:
                    if all(self.internal(root, symbol) for root in consumers):
                        functions.discard(symbol)
                        objects.discard(symbol)
            self.functions.update(functions)
            self.globals.update(objects)

    @cached_property
    def contested(self):
        """Recover consumer-dependent tag references once per shared declaration."""
        types = TypeIndex(self._project.files)
        if not any(len(paths) > 1 for paths in types.tags.values()):
            return {}
        result = {}
        for file in self._project.files.values():
            if file.name not in self.headers:
                continue
            for item in chain(
                file.structs.values(), file.unions.values(), file.aliases.values()
            ):
                spellings = (
                    [item.original_type]
                    if isinstance(item, Alias)
                    else {member.type for member in item.fields}
                )
                conflicts: list[dict[str, str]] = []
                stable = types.dependencies(file.name, spellings, conflicts=conflicts)
                if conflicts:
                    # Older snapshots can contain a name from just one consumer.
                    stale = {
                        name for group in conflicts for name in group.values()
                    } - stable
                    result[id(item)] = (set(item.uses) - stale, conflicts)
        return result

    @cached_property
    def _include_graph(self) -> IncludeGraph:
        # Linkage is independent of the diagram's include depth and filters.
        return IncludeGraph(
            {
                name: {basename(path) for path in file.includes}
                for name, file in self.files.items()
            }
        )

    def internal(self, filename: str, symbol: str) -> bool:
        """A visible static declaration gives later extern declarations internal linkage."""
        sites = self._internal.get(symbol)
        return bool(
            sites
            and (filename in sites or self._include_graph.visible(filename, sites))
        )

    def stem(self, name: str) -> str:
        if name not in self._stems:
            self._stems[name] = Path(name).stem
        return self._stems[name]

    def _links(self, file):
        if file.include_relations or file.include_relations_resolved:
            for link in file.include_relations:
                source, target = link.source_file, link.included_file
                # Resolved edges already use canonical model names. Older
                # saved models may still contain full include paths.
                yield (
                    source if source in self.files else basename(source),
                    target if target in self.files else basename(target),
                    link.depth,
                )
        else:
            for name in file.includes:
                target = basename(name)
                if target != file.name:
                    yield file.name, target, 1

    def shared_includes(self, roots):
        counts = Counter(target for root in roots for _, target, _ in self._links(root))
        return (name for name, count in counts.items() if count > 1)

    def dependencies(self, roots):
        """Union each root's filtered closure, giving visible headers precedence."""
        root_names = {root.name for root in roots}
        visible = set(root_names)
        placeholders = set()
        relations = {}
        for root in roots:
            # TemplateFile provides a sorted list. Keep membership tests
            # constant-time even with thousands of filtered dependencies.
            hidden = set(root.placeholder_headers)
            for source, target, depth in self._links(root):
                if target not in self.files:
                    continue
                group = placeholders if target in hidden else visible
                group.add(target)
                pair = (source, target)
                relations[pair] = min(depth, relations.get(pair, depth))
        files = [
            self.files[key]
            if key in visible
            else TemplateFile(
                FileModel(
                    self.files[key].file_path,
                    name=key,
                    relative_path=self.files[key].relative_path,
                )
            )
            for key in sorted(visible | placeholders)
        ]
        # A C implementation may be textually included in another C file.
        # Preserve its direct edges between already visible nodes, without
        # pulling in additional headers beyond the configured closure.
        for file in files:
            if file.name in self.headers or file.name in root_names:
                continue
            for source, target, depth in self._links(file):
                if source == file.name and target in visible:
                    relations.setdefault((source, target), depth)
        return files, placeholders - visible, relations


class Diagram:
    def __init__(
        self, index: ProjectIndex, roots: list[DiagramFile], options: RenderOptions
    ):
        self.options = options
        self.files, self.placeholders, self.includes = index.dependencies(roots)
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        self._aliases: dict[str, int] = {}
        self._file_ids: dict[str, str] = {}
        self._types: defaultdict[str, dict[str, str | None]] = defaultdict(dict)
        self._opaque: dict[tuple[str, str], Collection[str]] = {}
        self._nodes(index, roots)
        # The default groups types by file. An explicit alternative order
        # can put e.g. enums before records or headers before sources.
        if options.kinds != list(KINDS):
            self.nodes.sort(key=lambda node: options.kinds.index(node.kind))
        if options.relationships:
            self._edges(index)

    def hide_empty_nodes(self):
        """A blank node hook also removes its edges from the layout context."""
        hidden = {node.id for node in self.nodes if not node.puml.strip()}
        if hidden:
            self.nodes[:] = [node for node in self.nodes if node.id not in hidden]
            self.edges[:] = [
                edge
                for edge in self.edges
                if edge.source not in hidden and edge.target not in hidden
            ]

    def _unique(self, value: str) -> str:
        # Resume at the last suffix for repeated file-local type names. A
        # literal name such as State_2 can also occupy a generated alias.
        base = identifier(value.upper())
        alias = base
        i = self._aliases.get(base, 1)
        while alias in self._aliases:
            i += 1
            alias = f"{base}_{i}"
        self._aliases[base] = i
        self._aliases[alias] = 1
        return alias

    def _forward_targets(
        self, index: ProjectIndex, roots: list[DiagramFile]
    ) -> dict[tuple[str, str], tuple[str, str]]:
        """Bind direct same-name tag aliases only within a selected translation unit."""
        if "alias" not in self.options.kinds:
            return {}
        forwards: dict[str, dict[str, str]] = defaultdict(dict)
        for file in self.files:
            for name, alias in file.aliases.items():
                kind = forward_kind(name, alias.original_type)
                if kind is not None and kind in self.options.kinds:
                    forwards[file.name][name] = kind
        if not forwards:
            return {}

        definitions: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        for file in self.files:
            for kind, tag, name in record_tags(file):
                if tag == name or name == f"{kind} {tag}":
                    definitions[kind, tag][file.name] = name

        # A shared opaque header can be completed differently by separate
        # roots. Never choose one implementation for the entire diagram.
        targets: dict[tuple[str, str], str | None] = {}
        for root in roots:
            hidden = set(root.placeholder_headers)
            visible = {root.name}
            visible.update(
                target for _, target, _ in index._links(root) if target not in hidden
            )
            for filename in visible & forwards.keys():
                for name, kind in forwards[filename].items():
                    matches = visible & definitions[kind, name].keys()
                    target = matches.pop() if len(matches) == 1 else None
                    key = (filename, name)
                    if targets.setdefault(key, target) != target:
                        targets[key] = None
        bound = {}
        for (filename, name), target in targets.items():
            records = definitions[forwards[filename][name], name]
            if target is None:
                self._opaque[filename, name] = records.keys()
            else:
                bound[filename, name] = target, records[target]
        return bound

    def _nodes(self, index: ProjectIndex, roots: list[DiagramFile]) -> None:
        for kind in ("source", "header"):
            if kind not in self.options.kinds:
                continue
            header = kind == "header"
            for file in self.files:
                if (file.name in index.headers) != header:
                    continue
                name = index.stem(file.name)
                alias = self._unique(("HEADER_" if header else "") + name)
                self._file_ids[file.name] = alias
                color = "#LightGreen" if header else "#LightBlue"
                self.nodes.append(
                    Node(
                        alias,
                        name,
                        kind,
                        file.name,
                        file,
                        kind,
                        self.options.colors.get(kind, color),
                        file.name in self.placeholders,
                    )
                )

        if set(self.options.kinds) <= {"source", "header"}:
            return
        forwards = self._forward_targets(index, roots)
        for file in self.files:
            if not (file.structs or file.enums or file.aliases or file.unions):
                continue
            for kind, collection in (
                ("struct", file.structs),
                ("enum", file.enums),
                ("alias", file.aliases),
                ("union", file.unions),
            ):
                if kind not in self.options.kinds:
                    continue
                for name, data in sorted(collection.items()):
                    if kind == "alias" and (file.name, name) in forwards:
                        continue
                    alias = self._unique("TYPEDEF_" + name)
                    # A tag and a typedef can legitimately share a name.
                    # Saved "uses" entries have no namespace, so keep both
                    # definitions but never silently prefer the first one.
                    candidates = self._types[name]
                    candidates[file.name] = None if file.name in candidates else alias
                    stereotype = "enumeration" if kind == "enum" else kind
                    if kind == "alias":
                        stereotype = (
                            "function pointer"
                            if _is_callback(name, data.original_type)
                            else "typedef"
                        )
                    self.nodes.append(
                        Node(
                            alias,
                            name,
                            kind,
                            file.name,
                            data,
                            stereotype,
                            self.options.colors.get(kind, "#LightYellow"),
                        )
                    )

        for (filename, name), (target, key) in forwards.items():
            self._types[name][filename] = self._types[key][target]

    @cached_property
    def _graph(self) -> IncludeGraph:
        graph: dict[str, set[str]] = {}
        for source, target in self.includes:
            graph.setdefault(source, set()).add(target)
        return IncludeGraph(graph)

    def _type_id(self, filename: str, name: str) -> str | None:
        candidates = self._types.get(name)
        if not candidates:
            return None
        if filename in candidates:
            return candidates[filename]
        if len(candidates) == 1:
            return next(iter(candidates.values()))
        # A project diagram may contain independent definitions with the same
        # spelling. Only walk selected includes for ambiguous names.
        matches = self._graph.type_sources(filename, candidates)
        # Keep an opaque alias for consumers that cannot see a completion.
        # Where both are visible, only the completed type is a candidate.
        targets = {
            candidates[path]
            for path in matches
            if matches.isdisjoint(self._opaque.get((path, name), ()))
        }
        return targets.pop() if len(targets) == 1 else None

    def _uses(self, node: Node, index: ProjectIndex) -> Collection[str]:
        binding = index.contested.get(id(node.data))
        if not binding:
            return getattr(node.data, "uses", ())
        stable, conflicts = binding
        uses = stable.copy()
        for candidates in conflicts:
            matches = self._graph.type_sources(node.filename, candidates)
            if len(matches) == 1:
                uses.add(candidates[matches.pop()])
        return uses

    def _edges(self, index: ProjectIndex):
        groups = defaultdict(list)
        seen = set()

        def add(kind, source, target, depth=0):
            key = (kind, source, target)
            if (
                source
                and target
                and key not in seen
                and kind in self.options.relationships
            ):
                seen.add(key)
                groups[kind].append(Edge(kind, source, target, ARROWS[kind], depth))

        if "include" in self.options.relationships:
            for (src, dst), depth in sorted(self.includes.items()):
                add("include", self._file_ids.get(src), self._file_ids.get(dst), depth)
        if not self._types or self.options.relationships == ["include"]:
            self.edges = groups["include"]
            return
        anonymous = set()
        for file in self.files:
            for parent, children in sorted(file.anonymous_relationships.items()):
                for child in sorted(children):
                    if child in ("__anonymous_struct__", "__anonymous_union__"):
                        continue
                    child_id = self._type_id(file.name, child)
                    if child_id:
                        anonymous.add(child_id)
                        add("contains", self._type_id(file.name, parent), child_id)
        for node in self.nodes:
            if node.kind in ("source", "header"):
                continue
            if node.id not in anonymous:
                add("declares", self._file_ids.get(node.filename), node.id)
            if "uses" in self.options.relationships and not node.name.startswith(
                "__anonymous_"
            ):
                for used in sorted(self._uses(node, index)):
                    target = self._type_id(node.filename, used)
                    if target not in anonymous:
                        add("uses", node.id, target)
        self.edges = [
            edge for kind in self.options.relationships for edge in groups[kind]
        ]
