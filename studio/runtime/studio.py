"""Run each request in a fresh in-memory project using the released Python API."""

import json
import logging
import os
import posixpath
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

import tree_sitter

import c2puml
from c2puml.core.parser_tokenizer import TokenType, source_regions
from c2puml.core.preprocessor import _INCLUDE, PreprocessorManager

# Never resolve Python imports relative to an uploaded project.
sys.path[:] = [p for p in sys.path if os.path.isabs(p)]
WORKSPACE = Path("/project")
SOURCE = {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hxx"}
MAX_WARNINGS = 50


def workspace_path(path):
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(WORKSPACE):
        raise ValueError(f"Outside the project: {path}")
    return resolved


def ambiguous_field(node):
    """Recognize two parser recoveries for a field like IO Word CTRL;."""
    field = node.parent
    if not field or field.type != "field_declaration":
        return None
    prefix = field.child_by_field_name("type")
    if not prefix or prefix.type != "type_identifier":
        return None
    if node.is_missing and node.type == ";" and field.child_count == 3:
        # The last word can become a separate, type-only field. A following
        # declaration with its own declarator is a real semicolon candidate.
        tail = field.next_named_sibling
        if (
            tail
            and tail.type == "field_declaration"
            and not tail.has_error
            and tail.named_child_count == 1
            and tail.named_children[0].type == "type_identifier"
            and tail.start_point[0] == node.start_point[0]
        ):
            return prefix
    elif (
        node.is_error
        and field.child_count == 4
        and node.child_count == 1
        and node.children[0].type in ("identifier", "field_identifier")
    ):
        return prefix
    return None


class Diagnostics(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.reset()
        self.active = False

    def reset(self):
        self.truncated = False
        self.items = []
        self.shadowed = set()
        self.source = None

    def audit(self, event, args):
        # Extend paths are read by Project.load before the effective config
        # can be inspected. Guard those reads as well as direct user paths.
        if self.active and event == "open" and isinstance(args[0], str):
            path = Path(args[0])
            if path.suffix.lower() in {".yaml", ".yml", ".json"}:
                workspace_path(path)
            if path.suffix in SOURCE:
                self.source = workspace_path(path).relative_to(WORKSPACE).as_posix()

    def check_includes(self, model, files, defines):
        # Only replay active quoted includes with missing or conflicting targets.
        names = Counter(p.rsplit("/", 1)[-1] for p in files)
        for file in model.files.values():
            if self.truncated:
                break
            pending = {}
            for name in file.includes:
                key = name.replace("\\", "/").rsplit("/", 1)[-1]
                if key not in model.files or names[key] > 1:
                    pending[name] = key
            if not pending:
                continue
            path = Path(file.file_path).relative_to(WORKSPACE).as_posix()
            source = files.get(path, "")
            # Even an empty explicit profile can stringify a local header name.
            if '"' not in source and defines is None:
                continue
            source = source.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
            tokens = PreprocessorManager().process_file(source_regions(source), defines)
            for token in tokens:
                if token.type is not TokenType.INCLUDE:
                    continue
                match = _INCLUDE.match(token.value.replace("\n", ""))
                if not match or match[1] not in pending:
                    continue
                name = match[1]
                key = pending.pop(name)
                if key in model.files:
                    if key == file.name:
                        continue
                    if (path, token.line) in self.shadowed:
                        continue
                    spelling = name.replace("\\", "/")
                    local = posixpath.normpath(posixpath.join(posixpath.dirname(path), spelling))
                    selected = Path(model.files[key].file_path).relative_to(WORKSPACE).as_posix()
                    if local not in files or local == selected:
                        continue
                    message = (
                        f"Model uses {selected} by basename. Local header {local} "
                        "is outside the selection. Check source folders and filters."
                    )
                elif names[key]:
                    message = f"{name} not in model. Check source folders and filters."
                else:
                    message = f"{name} not found in project. Import it if your compiler does not supply it."
                self.add(message, path, token.line)
                if not pending or self.truncated:
                    break

    def emit(self, record):
        if not self.truncated:
            path, line = getattr(record, "c2puml_location", ("", 1))
            message = record.getMessage().removeprefix(f"{path}:{line}: ")
            path = path.removeprefix("/project/")
            if getattr(record, "c2puml_shadowed", False):
                self.shadowed.add((path, line))
                message = message.replace(" /project/", " ", 2)
            self.add(message, path, line)

    def add(self, message, path="", line=1, severity="warning", column=None):
        # Stop only after observing an extra warning. Errors always survive.
        if severity == "warning" and len(self.items) >= MAX_WARNINGS:
            self.truncated = True
            return
        item = dict(message=message, path=path, line=line, severity=severity)
        if column is not None:
            item["column"] = column
        self.items.append(item)

    def parsed(self, root):
        # Only the first parse after opening a source file represents a complete
        # translation unit. c2puml may later parse individual declarators.
        path, self.source = self.source, None
        if not path or not root.has_error:
            return
        stack = [root]
        while stack and not self.truncated:
            node = stack.pop()
            if node.is_error or node.is_missing:
                prefix = ambiguous_field(node)
                if prefix:
                    name = prefix.text.decode("utf-8")
                    self.add(
                        f"Check the field declaration and semicolon near '{name}'. "
                        "For a qualifier macro, check defines or use expanded C.",
                        path,
                        prefix.start_point[0] + 1,
                    )
                    continue
                message = (
                    f"Missing {node.type}"
                    if node.is_missing
                    else "Unrecognized C syntax"
                )
                self.add(message, path, node.start_point[0] + 1)
            elif node.has_error:
                stack.extend(reversed(node.children))


diagnostics = Diagnostics()
sys.addaudithook(diagnostics.audit)
tree_sitter.on_parse = diagnostics.parsed
logging.getLogger("c2puml").addHandler(diagnostics)


def has_c_root(config):
    """Use the parser's discovery rules, including source-relative filters."""
    return any(
        relative.endswith(".c") and config.includes_file(relative)
        for folder in config.source_folders
        if Path(folder).is_dir()
        for _, relative in c2puml.CParser._find_c_files(
            Path(folder), config.recursive_search
        )
    )


def run(files, config, root, template, profile, transformations):
    for name, text in files.items():
        path = workspace_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if root:
        workspace_path(root)
    project = c2puml.Project.load(
        workspace_path(config) if config else None,
        sources=() if config else ".",
        profile=profile or None,
        jobs=1,
        roots=root or None,
        template=workspace_path(template) if template else None,
        transformations=workspace_path(transformations) if transformations else None,
    )
    for folder in project.config.source_folders:
        workspace_path(folder)
    options = project.config.render
    if options.get("template"):
        workspace_path(options["template"])

    # c2puml normally renders *.c. A project containing only headers should
    # produce a diagram as well, unless the user chose a different selector.
    auto_roots = []
    if not root and "roots" not in options and not has_c_root(project.config):
        auto_roots = ["*"]
        options["roots"] = auto_roots

    result = project.run()
    diagnostics.check_includes(result.model, files, project.config.defines)
    return dict(
        diagrams=result.diagrams,
        model_json=result.model.to_bytes().decode("utf-8"),
        roots=auto_roots,
    )


def failure(error, request):
    message = str(error).replace("/project/", "")
    if isinstance(error, c2puml.DuplicateFilenameError):
        # The released wheel assumes filters can always distinguish the paths.
        old_hint = " Use file_filters to select one relative path."
        if message.endswith(old_hint):
            message = message.removesuffix(old_hint) + (
                " Select one source folder or use a common parent with "
                "file_filters.exclude. Diagram roots apply after parsing."
            )
        diagnostics.add(message, request.get("config") or "", 1, "error")
        return {"error": message}
    # A parser excerpt can mention another workspace file.
    header = message.partition("\n")[0]
    path = max(
        (name for name in request["files"] if name in header), key=len, default=None
    )
    if not path:
        hint = "template" if "template" in message.lower() else "config"
        path = request.get(hint) or request.get("config") or request.get("root") or ""
    line_match = re.search(r"line (\d+)", message)
    line = int(line_match[1]) if line_match else 1
    column = None
    while error:
        filename = getattr(error, "filename", None)
        if filename and filename.removeprefix("/project/") in request["files"]:
            path = filename.removeprefix("/project/")
        if getattr(error, "lineno", None):
            line = error.lineno
        if isinstance(error, json.JSONDecodeError):
            column = error.colno
            message = f"Invalid JSON: {error.msg}"
            break
        mark = getattr(error, "problem_mark", None)
        if mark is not None:
            line, column = mark.line + 1, mark.column + 1
            message = f"Invalid YAML: {error.problem or error.context}"
            break
        error = error.__cause__
    diagnostics.add(message, path, line, "error", column)
    return {"error": message}


def generate(data):
    request = json.loads(data)
    diagnostics.reset()
    WORKSPACE.mkdir()
    original = Path.cwd()
    os.chdir(WORKSPACE)
    try:
        diagnostics.active = True
        result = run(
            request["files"],
            *(
                request.get(key, "")
                for key in ("config", "root", "template", "profile", "transformations")
            ),
        )
    except Exception as error:
        result = failure(error, request)
    finally:
        diagnostics.active = False
        os.chdir(original)
        shutil.rmtree(WORKSPACE)
    model_json = result.pop("model_json", None)
    response = json.dumps(
        {
            **result,
            "diagnostics": diagnostics.items,
            "warningsTruncated": diagnostics.truncated,
            "version": c2puml.__version__,
        }
    )
    if model_json is None:
        return response
    # Only ProjectModel.to_bytes() supplies this complete JSON value. Append it
    # to the nonempty response object without rebuilding the model in Python.
    return response[:-1] + ',"model":' + model_json + "}"
