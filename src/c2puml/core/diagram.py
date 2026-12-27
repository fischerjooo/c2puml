"""Build the same ordered diagram for built-in layouts and user templates."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import FileModel, ProjectModel
from .rendering import (
    ARROWS,
    KINDS,
    DiagramFile,
    RenderOptions,
    TemplateFile,
    identifier,
)

# A callback declarator, including qualifiers, arrays and pointers to arrays.
POINTER = re.compile(
    r"\(\s*(?P<ptr>\*(?:\s*(?:\*|(?:const|volatile|restrict|_Atomic|__restrict__?)\b))*)"
    r"(?:\s*(?P<name>[A-Za-z_]\w*))?\s*(?P<dims>(?:\[[^\]]*\]\s*)*)\)(?=\s*[\[(])"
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


def basename(path: str) -> str:
    return path.strip('<>"').replace("\\", "/").rpartition("/")[2]


class ProjectIndex:
    """Resolve filenames and header visibility once for the whole generation run."""

    def __init__(self, project: ProjectModel, *, templated=False):
        self.name = project.project_name
        self.files: dict[str, DiagramFile] = {}
        self._stems: dict[str, str] = {}
        self.headers: set[str] = set()
        self.functions: set[str] = set()
        self.globals: set[str] = set()
        for file in project.files.values():
            if file.name in self.files:
                raise ValueError(f"Ambiguous filename in model: {file.name}")
            self.files[file.name] = TemplateFile(file) if templated else file
            if is_header(file):
                self.headers.add(file.name)
                self.functions.update(
                    f.name for f in file.functions if f.is_declaration
                )
                self.globals.update(g.name for g in file.globals)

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
        self._local_types: dict[tuple[str, str], str] = {}
        self._types: defaultdict[str, list[str]] = defaultdict(list)
        self._nodes(index)
        # The default groups types by file. An explicit alternative order
        # can put e.g. enums before records or headers before sources.
        if options.kinds != list(KINDS):
            self.nodes.sort(key=lambda node: options.kinds.index(node.kind))
        if options.relationships:
            self._edges()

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

    def _nodes(self, index: ProjectIndex) -> None:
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
        for file in self.files:
            if not (file.structs or file.enums or file.aliases or file.unions):
                continue
            callbacks = {
                name
                for name, a in file.aliases.items()
                if (ptr := POINTER.search(a.original_type))
                and a.original_type[ptr.end() :].lstrip().startswith("(")
            }
            for kind, collection in (
                ("struct", file.structs),
                ("enum", file.enums),
                ("alias", file.aliases),
                ("union", file.unions),
            ):
                if kind not in self.options.kinds:
                    continue
                for name, data in sorted(collection.items()):
                    if kind == "struct" and name in callbacks:
                        continue
                    alias = self._unique("TYPEDEF_" + name)
                    self._local_types.setdefault((file.name, name), alias)
                    self._types[name].append(alias)
                    stereotype = {
                        "enum": "enumeration",
                        "alias": "function pointer" if name in callbacks else "typedef",
                    }.get(kind, kind)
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

    def _type_id(self, filename, name):
        local = self._local_types.get((filename, name))
        if local:
            return local
        # A project-wide diagram may have two file-local types with the same spelling.
        # Avoid guessing the target of an ambiguous cross-file reference.
        candidates = self._types.get(name, [])
        return candidates[0] if len(candidates) == 1 else None

    def _edges(self):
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
            if not node.name.startswith("__anonymous_"):
                for used in sorted(getattr(node.data, "uses", ())):
                    target = self._type_id(node.filename, used)
                    if target not in anonymous:
                        add("uses", node.id, target)
        self.edges = [
            edge for kind in self.options.relationships for edge in groups[kind]
        ]
