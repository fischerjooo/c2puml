"""Generate PlantUML from parsed or transformed C models."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..config import Config
from ..models import FileModel, ProjectModel
from ..outputs import safe_relative_path, write_outputs
from .diagram import POINTER, Diagram, Node, ProjectIndex, is_header
from .parse_utils import normalize_type_and_name_for_arrays
from .rendering import (
    SECTIONS,
    RenderOptions,
    Templates,
    identifier,
    matches_root,
    quoted,
    relative_path,
)

COMMENTS = {
    "include": "Include relationships",
    "declares": "Declaration relationships",
    "uses": "Uses relationships",
    "contains": "Anonymous structure relationships (composition)",
}


def _declaration(type_name, name):
    """Return both the abstract type and the named C declaration.

    Parameters can retain the callback name in their type, whereas fields
    and globals carry it separately. The identifier precedes array bounds.
    """
    if name == "...":
        return type_name, type_name
    pointer = POINTER.search(type_name) if "*" in type_name else None
    if pointer:
        if pointer["name"] == name:
            bare = type_name[: pointer.end("ptr")] + type_name[pointer.end("name") :]
            return bare, type_name
        if not pointer["name"]:
            ptr = pointer["ptr"]
            space = "" if ptr.endswith("*") else " "
            named = f"({ptr}{space}{name}{pointer['dims'].strip()})"
            return type_name, type_name[: pointer.start()] + named + type_name[
                pointer.end() :
            ]
    return type_name, f"{type_name} {name}".strip()


def _signature(return_type, name, params, limit):
    def signature(parameters):
        return _declaration(return_type, f"{name}({', '.join(parameters)})")[1]

    full = signature(params)
    if not params or limit <= 0 or len(full) <= limit:
        return full
    # Shorten at parameter boundaries, including for callback return types.
    kept = []
    remaining = limit - len(signature(["..."]))
    for param in params:
        if len(param) + 2 > remaining:
            break
        kept.append(param)
        remaining -= len(param) + 2
    return signature(kept + ["..."])


class Generator:
    """Format diagrams with per-instance options and reusable templates."""

    def __init__(self, config: Config | None = None, template_dir: str | Path = "."):
        config = config or Config()
        self.options = RenderOptions.load(config.render)
        self.templates = Templates(self.options, Path(template_dir))
        self.max_function_signature_chars = config.max_function_signature_chars
        self.hide_macro_values = config.hide_macro_values
        self.convert_empty_class_to_artifact = config.convert_empty_class_to_artifact

    def generate(self, model_file: str, output_dir: str = "./output") -> str:
        """Write just the requested diagrams. Failed rendering leaves existing files alone."""
        outputs = self.render_project(ProjectModel.load(model_file))
        write_outputs(
            Path(output_dir),
            {name: content.encode("utf-8") for name, content in outputs.items()},
            self.templates.inputs | {Path(model_file).resolve()},
        )
        return output_dir

    def render_project(self, project: ProjectModel) -> dict[str, str]:
        index = ProjectIndex(project, templated=bool(self.templates.compiled))
        roots = [
            file
            for _, file in sorted(index.files.items())
            if matches_root(file, self.options.roots)
        ]
        if not roots:
            logging.getLogger(__name__).warning(
                "No files match render.roots %s", self.options.roots
            )
            return {}
        groups = (
            [roots] if self.options.scope == "project" else ([file] for file in roots)
        )
        outputs = {}
        seen = set()
        for group in groups:
            name, content = self._diagram(group, index)
            if name.casefold() in seen:
                raise ValueError(
                    f"Multiple diagrams target {name!r}. Use a unique render.filename."
                )
            seen.add(name.casefold())
            outputs[name] = content
        return outputs

    def generate_diagram(
        self, file_model: FileModel, project_model: ProjectModel
    ) -> str:
        """Render a single root without writing to disk."""
        index = ProjectIndex(project_model, templated=bool(self.templates.compiled))
        return self._diagram([index.files[file_model.name]], index)[1]

    def _diagram(self, roots, index):
        diagram = Diagram(index, roots, self.options)
        root = None if self.options.scope == "project" else roots[0]
        stem = identifier(index.name) if root is None else Path(root.name).stem
        path = relative_path(root) if root else ""
        context = {
            "project_name": index.name,
            "stem": stem,
            "relative_path": path,
            "source_dir": path[: path.rfind("/") + 1],
            "root": root,
            "roots": roots,
            "files": diagram.files,
            "nodes": diagram.nodes,
            "edges": diagram.edges,
        }
        render = self.templates.render
        name = render("filename", context, f"{stem}.puml")
        try:
            name = safe_relative_path(name, ".puml")
        except ValueError as exc:
            raise ValueError(f"render.filename for {stem}: {exc}") from exc
        # Let PlantUML infer a complex filename. An explicit dotted name loses
        # its final extension, which can overwrite the image for another source.
        title = Path(name).stem
        context["diagram_name"] = (
            title if re.fullmatch(r"[a-zA-Z0-9_-]+", title) else ""
        )
        for node in diagram.nodes:
            default = self._node(node, index, context)
            node.puml = render(
                "format.node", context, default, node=node, sections=node.sections
            )
        if "node" in self.options.format:
            diagram.hide_empty_nodes()

        lines = [f"@startuml {context['diagram_name']}".rstrip(), ""]
        header = render("header", context)
        if header:
            lines.extend([header.rstrip("\n"), ""])
        for node in diagram.nodes:
            lines.extend([node.puml, ""])
        lines.append("")
        for kind in self.options.relationships:
            group = [edge for edge in diagram.edges if edge.kind == kind]
            if kind == "contains" and not group:
                continue
            if kind == "contains":
                lines.append("")
            lines.append("' " + COMMENTS[kind])
            for edge in group:
                default = f"{edge.source} {edge.arrow} {edge.target} : <<{kind}>>"
                edge.puml = render("format.relationship", context, default, edge=edge)
                if edge.puml:
                    lines.append(edge.puml)
            if kind in ("include", "declares"):
                lines.append("")
        footer = render("footer", context)
        if footer:
            lines.extend(["", footer.rstrip("\n")])
        lines.extend(["", "@enduml"])
        content = render("inline", context, "\n".join(lines))
        if not content.strip():
            raise ValueError(f"Template rendered an empty diagram for {stem}")
        return name, content

    def _node(self, node: Node, index: ProjectIndex, context: dict) -> str:
        artifact = node.placeholder and self.convert_empty_class_to_artifact
        definition = f'{"()" if artifact else "class"} "{quoted(node.name)}" as {node.id} <<{node.stereotype}>>'
        if node.color:
            definition += " " + node.color
        if artifact:
            return definition
        lines = [definition, "{"]
        if node.kind in ("source", "header"):
            self._file_sections(node, index, context)
        elif node.kind in ("struct", "union"):
            fields = []
            for item in node.data.fields:
                type_name = " ".join(item.type.split())
                type_name, declaration = _declaration(type_name, item.name)
                default = "+ " + declaration
                if item.bit_width is not None:
                    default += f" : {item.bit_width}"
                fields.append(
                    self.templates.render(
                        "format.field",
                        context,
                        default,
                        node=node,
                        item=item,
                        type_name=type_name,
                    )
                )
            node.sections["fields"] = fields
        elif node.kind == "enum":
            values = []
            for item in node.data.values:
                default = (
                    item.name if item.value is None else f"{item.name} = {item.value}"
                )
                values.append(
                    self.templates.render(
                        "format.enum_value", context, default, node=node, item=item
                    )
                )
            node.sections["values"] = values
        else:
            default = "alias of " + " ".join(node.data.original_type.split())
            node.sections["alias"] = [
                self.templates.render(
                    "format.alias", context, default, node=node, item=node.data
                )
            ]

        for section, members in node.sections.items():
            if section in SECTIONS:
                label = self.options.labels.get(section, SECTIONS[section])
                heading = self.templates.render(
                    "format.section",
                    context,
                    f"-- {label} --" if label else "",
                    node=node,
                    section=section,
                    label=label,
                )
                if heading:
                    lines.append(self.options.indent + heading)
            for member in members:
                if member == "":
                    continue
                lines.extend(
                    self.options.indent + line if line else ""
                    for line in member.splitlines()
                )
        lines.append("}")
        return "\n".join(lines)

    def _file_sections(self, node, index, context):
        file = node.data
        header = is_header(file)
        for section in self.options.sections:
            items = []
            for item in getattr(file, section):
                if section == "functions":
                    if (header and not (item.is_declaration or item.is_inline)) or (
                        not header and item.is_declaration
                    ):
                        continue
                    exported = header or (
                        item.name in index.functions and not item.is_static
                    )
                elif section == "globals":
                    exported = header or (
                        item.name in index.globals
                        and not re.search(r"\bstatic\b", item.type)
                    )
                else:
                    exported = header
                if self.options.visibility == "all" or exported == (
                    self.options.visibility == "public"
                ):
                    items.append(("+" if exported else "-", item))

            if self.options.member_order == "name":
                items.sort(
                    key=lambda pair: pair[1] if section == "macros" else pair[1].name
                )
            if self.options.group_by_visibility:
                items.sort(key=lambda pair: pair[0])  # Stable, public first.

            members = []
            previous = None
            for visibility, item in items:
                line = self._member(section, item, node, visibility, context)
                if line.strip():
                    if (
                        self.options.group_by_visibility
                        and members
                        and visibility != previous
                    ):
                        members.append("\n")
                    members.append(line)
                    previous = visibility
            if members:
                node.sections[section] = members

    def _member(self, section, item, node, visibility, context):
        render = self.templates.render
        details = {"item": item, "node": node, "visibility": visibility}
        prefix = visibility + " "
        if section == "macros":
            macro = item.strip()
            match = re.match(r"#define\s+(\w+)(\([^)]*\))?", macro)
            if match and (self.hide_macro_values or match[2]):
                macro = match[0]
            return render(
                "format.macro", context, prefix + macro, macro=macro, **details
            )
        if section == "globals":
            type_name, name = normalize_type_and_name_for_arrays(item.type, item.name)
            type_name, declaration = _declaration(type_name, name)
            return render(
                "format.global",
                context,
                prefix + declaration,
                type_name=type_name,
                **details,
            )

        params = []
        for parameter in item.parameters:
            bare, declaration = _declaration(parameter.type, parameter.name)
            param = render(
                "format.parameter",
                context,
                declaration,
                node=node,
                item=parameter,
                function=item,
                type_name=bare,
            )
            if param.strip():
                params.append(param)
        return_type = re.sub(
            r"\b(?:extern|LOCAL_INLINE)\s+", "", item.return_type
        ).strip()
        limit = self.max_function_signature_chars
        if limit > 0:
            limit = max(1, limit - len(self.options.indent) - len(prefix))
        default = prefix + _signature(return_type, item.name, params, limit)
        return render(
            "format.function",
            context,
            default,
            parameters=", ".join(params),
            return_type=return_type,
            **details,
        )
