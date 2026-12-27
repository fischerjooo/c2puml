"""Generate PlantUML from parsed or transformed C models."""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from ..config import Config
from ..models import FileModel, ProjectModel
from .diagram import Diagram, Node, ProjectIndex, is_header
from .parse_utils import normalize_type_and_name_for_arrays
from .rendering import (
    SECTIONS,
    RenderOptions,
    Templates,
    identifier,
    matches_root,
    quoted,
)

COMMENTS = {
    "include": "Include relationships",
    "declares": "Declaration relationships",
    "uses": "Uses relationships",
    "contains": "Anonymous structure relationships (composition)",
}


def validate_destinations(output, names, inputs):
    """Check all destinations before replacing the first file."""
    for name in names:
        target = output / name
        if target.resolve() in inputs:
            raise ValueError(f"Output would overwrite an input file: {target}")
        if target.is_dir():
            raise ValueError(f"Output filename is a directory: {target}")


def _parameter_type(parameter):
    """Remove a callback declarator name when formatting the type separately."""
    if "*" not in parameter.type:
        return parameter.type
    return re.sub(
        r"(\(\s*\*)\s*" + re.escape(parameter.name) + r"(?=\s*\))",
        r"\1",
        parameter.type,
        count=1,
    )


def _declaration(type_name, name):
    """The parser can retain the declarator inside function pointer types."""
    if name == "..." or re.search(
        r"\(\s*\*\s*" + re.escape(name) + r"\s*\)", type_name
    ):
        return type_name
    if "(" in type_name and "*" in type_name:
        type_name, count = re.subn(
            r"\(\s*\*\s*\)(?=\s*\()", lambda _: f"(*{name})", type_name, count=1
        )
        if count:
            return type_name
    return f"{type_name} {name}".strip()


def _signature(head, params, limit):
    result = head + ", ".join(params) + ")"
    if not params or limit <= 0 or len(result) <= limit:
        return result
    # Never split an identifier or a parameter just to meet the soft limit.
    kept = []
    remaining = limit - len(head) - len("...)")
    for param in params:
        if len(param) + 2 > remaining:
            break
        kept.append(param)
        remaining -= len(param) + 2
    return head + ", ".join(kept + ["..."]) + ")"


def _safe_filename(name: str) -> str:
    if (
        not name.endswith(".puml")
        or name == ".puml"
        or name.startswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
    ):
        raise ValueError(
            f"Expected a single .puml filename, got {name!r}. Check render.filename."
        )
    return name


class Generator:
    """Format diagrams with per-instance options and reusable templates."""

    max_function_signature_chars = 0
    hide_macro_values = False
    convert_empty_class_to_artifact = False

    def __init__(self, config: Config | None = None, template_dir: str | Path = "."):
        self.options = RenderOptions.load(config.render if config else {})
        self.templates = Templates(self.options, Path(template_dir))
        if config is not None:
            self.max_function_signature_chars = config.max_function_signature_chars
            self.hide_macro_values = config.hide_macro_values
            self.convert_empty_class_to_artifact = (
                config.convert_empty_class_to_artifact
            )

    def generate(self, model_file: str, output_dir: str = "./output") -> str:
        """Write just the requested diagrams. Failed rendering leaves existing files alone."""
        outputs = self.render_project(ProjectModel.load(model_file))
        destination = Path(output_dir)
        validate_destinations(
            destination, outputs, self.templates.inputs | {Path(model_file).resolve()}
        )
        destination.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination) as tmp:
            for name, content in outputs.items():
                (Path(tmp) / name).write_bytes(content.encode("utf-8"))
            for name in outputs:
                (Path(tmp) / name).replace(destination / name)
        return output_dir

    def render_project(self, project: ProjectModel) -> dict[str, str]:
        index = ProjectIndex(project)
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
        return self._diagram([file_model], ProjectIndex(project_model))[1]

    def _diagram(self, roots, index):
        diagram = Diagram(index, roots, self.options)
        if self.templates.compiled:
            # Expose stable sequences for template loops without mutating model sets.
            files = {
                f.name: replace(
                    f,
                    includes=sorted(f.includes),
                    placeholder_headers=sorted(f.placeholder_headers),
                )
                for f in diagram.files
            }
            diagram.files = list(files.values())
            roots = [files[f.name] for f in roots]
            for node in diagram.nodes:
                if node.kind in ("source", "header"):
                    node.data = files[node.filename]
        project = self.options.scope == "project"
        stem = identifier(index.name) if project else Path(roots[0].name).stem
        context = dict(
            project_name=index.name,
            stem=stem,
            root=None if project else roots[0],
            roots=roots,
            files=diagram.files,
            nodes=diagram.nodes,
            edges=diagram.edges,
        )
        render = self.templates.render
        name = _safe_filename(render("filename", context, f"{stem}.puml"))
        # Let PlantUML infer a complex filename. An explicit dotted name loses
        # its final extension, which can overwrite the image for another source.
        title = Path(name).stem
        context["diagram_name"] = (
            title if re.fullmatch(r"[a-zA-Z0-9_-]+", title) else ""
        )
        lines = [f"@startuml {context['diagram_name']}".rstrip(), ""]
        header = render("header", context)
        if header:
            lines.extend([header.rstrip("\n"), ""])
        for node in diagram.nodes:
            node.puml = self._node(node, index, context)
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
                default = "+ " + _declaration(type_name, item.name)
                if item.bit_width is not None:
                    default += f" : {item.bit_width}"
                fields.append(
                    self.templates.render(
                        "format.field", context, default, node=node, item=item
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
            public, private = [], []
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
                        and not item.type.startswith("static ")
                    )
                else:
                    exported = header
                if self.options.visibility != "all" and exported != (
                    self.options.visibility == "public"
                ):
                    continue
                (public if exported else private).append(item)
            members = []
            for group, visibility in ((public, "+"), (private, "-")):
                formatted = []
                for item in sorted(
                    group, key=lambda x: x if isinstance(x, str) else x.name
                ):
                    line = self._member(section, item, node, visibility, context)
                    if line:
                        formatted.append(line)
                if formatted and members:
                    members.append("\n")
                members.extend(formatted)
            if members:
                node.sections[section] = members

    def _member(self, section, item, node, visibility, context):
        render = self.templates.render
        details = dict(item=item, node=node, visibility=visibility)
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
            return render(
                "format.global",
                context,
                prefix + _declaration(type_name, name),
                **details,
            )

        params = [
            render(
                "format.parameter",
                context,
                _declaration(p.type, p.name),
                node=node,
                item=p,
                function=item,
                type_name=_parameter_type(p),
            )
            for p in item.parameters
        ]
        params = [param for param in params if param.strip()]
        return_type = re.sub(
            r"\b(?:extern|LOCAL_INLINE)\s+", "", item.return_type
        ).strip()
        head = f"{prefix}{return_type} {item.name}("
        limit = self.max_function_signature_chars
        if limit > 0:
            limit = max(1, limit - len(self.options.indent))
        default = _signature(head, params, limit)
        return render(
            "format.function",
            context,
            default,
            parameters=", ".join(params),
            return_type=return_type,
            **details,
        )
