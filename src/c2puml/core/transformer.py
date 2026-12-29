"""Apply ordered selection and naming rules, then resolve each diagram's includes."""

from __future__ import annotations

import logging
import re
from collections import ChainMap, deque
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from ..config import Config, _exact_file_key, _file_settings, load_config_from_path
from ..literals import sub_unquoted
from ..models import FileModel, IncludeRelation, ProjectModel
from ..outputs import protect_inputs
from ..references import (
    TYPE_REFERENCE,
    TypeIndex,
    basename,
    include_paths,
    is_bare_tag,
    qualify_shared_tags,
    typedef_names,
)
from .c_grammar import declarator_parts
from .rendering import RenderOptions, macro_definition, relative_path, select_roots

logger = logging.getLogger(__name__)

_TYPES = {
    "typedef": "aliases",
    "structs": "structs",
    "unions": "unions",
    "enums": "enums",
}


def _matches(patterns, name: str, path: str = "") -> bool:
    return any(p.search(name) or (path and p.search(path)) for p in patterns)


class _Rule:
    """Compile each category once. Keep and remove match the original name."""

    def __init__(self, stage: dict, category: str):
        self.category = category
        keep = stage.get("keep", {}).get(category)
        self.keep = None if keep is None else list(map(re.compile, keep))
        self.remove = list(map(re.compile, stage.get("remove", {}).get(category, [])))
        renames = stage.get("rename", {}).get(category, {})
        self.rename = [(re.compile(key), value) for key, value in renames.items()]

    def apply(self, name: str) -> str | None:
        if self.keep is not None and not _matches(self.keep, name):
            return None
        if _matches(self.remove, name):
            return None
        return self.renamed(name)

    def renamed(self, name: str) -> str:
        for pattern, replacement in self.rename:
            new_name = pattern.sub(replacement, name)
            if not new_name.strip():
                raise ValueError(
                    f"Pattern {pattern.pattern!r} gives {name!r} an empty name"
                )
            if new_name != name:
                return new_name
        return name

    def apply_unique(self, name, origins, filename):
        new_name = self.apply(name)
        if new_name is not None:
            # Alternate include spellings already identify one model file.
            include = self.category == "includes"
            target = basename(new_name) if include else new_name
            previous = origins.setdefault(target, name)
            if previous != name and not (
                include and basename(previous) == basename(name)
            ):
                raise ValueError(
                    f"{filename}: rename.{self.category} would merge "
                    f"{previous!r} and {name!r} into {target!r}"
                )
        return new_name


def _filter_list(items, rule: _Rule, filename: str) -> list:
    """Preserve both a declaration and a definition, even when renaming them."""
    result = []
    origins: dict[str, str] = {}
    macros = rule.category == "macros"
    for item in items:
        if macros:
            line, match = macro_definition(item)
            name = match["name"] if match else item
        else:
            name = item.name
        new_name = rule.apply_unique(name, origins, filename)
        if new_name is None:
            continue
        if new_name != name:
            if macros:
                if match:
                    start, end = match.span("name")
                    item = line[:start] + new_name + line[end:]
                else:
                    item = new_name
            else:
                item.name = new_name
        result.append(item)
    return result


def _rewrite_types(
    file: FileModel,
    changes: Mapping[str, str | None],
    removed_aliases: set[str],
    renamed_tags: set[tuple[str, str]],
    types: TypeIndex,
) -> None:
    """Substitute whole identifiers once, including callbacks and nested members."""

    def replace_identifier(match):
        kind, name = match.groups()
        if kind:
            qualified = changes.get(f"{kind} {name}")
            # Renaming a typedef cannot rename an unrelated C tag.
            if not qualified and (kind, name) in renamed_tags:
                qualified = changes.get(name)
            if qualified:
                return f"{kind} " + qualified.removeprefix(f"{kind} ")
            return match[0]
        if types.is_value(file.name, name):
            return name
        # A filtered record can still be named in signatures. Only removed
        # typedef aliases have the documented fallback to void.
        return changes.get(name, name) or ("void" if name in removed_aliases else name)

    def substitute(text, *, alias=False):
        parts = declarator_parts(text, alias=alias)
        for i in range(0, len(parts), 2):
            parts[i] = sub_unquoted(TYPE_REFERENCE, replace_identifier, parts[i])
        return "".join(parts)

    def dependencies(names):
        return sorted(
            changes.get(name, name) for name in names if changes.get(name, name)
        )

    def rewrite_function(function):
        function.return_type = substitute(function.return_type)
        for parameter in function.parameters:
            parameter.type = substitute(parameter.type)

    for function in file.functions:
        rewrite_function(function)
    for field in file.globals:
        field.type = substitute(field.type)
    for struct in file.structs.values():
        for method in struct.methods:
            rewrite_function(method)
    for collection in (file.structs, file.unions):
        for item in collection.values():
            item.uses = dependencies(item.uses)
            for field in item.fields:
                field.type = substitute(field.type)
    for alias in file.aliases.values():
        alias.original_type = substitute(alias.original_type, alias=True)
        alias.uses = dependencies(alias.uses)
    anonymous = {
        updated: dependencies(children)
        for parent, children in file.anonymous_relationships.items()
        if (updated := changes.get(parent, parent))
    }
    file.anonymous_relationships = dict(sorted(anonymous.items()))


def _propagate_scoped_changes(files, local, conflicts):
    """Follow actual includes when unrelated headers define the same type."""
    by_name = {file.name: file for file in files.values()}
    keys = {file.name: key for key, file in files.items()}
    consumers = {key: set() for key in files}
    # Index conflicting definitions in one pass. Each name may be local to
    # many unrelated headers, so scanning every file per name is quadratic.
    changed = {name: set() for name in conflicts}
    retained = {name: set() for name in conflicts}
    for key, file in files.items():
        for header in include_paths(file.name, by_name):
            consumers[keys[header]].add(key)
        for name in local.get(key, ()):
            if name in conflicts:
                changed[name].add(key)
        for attr in _TYPES.values():
            for name in getattr(file, attr):
                if name in conflicts:
                    retained[name].add(key)

    def reachable(sources):
        seen = set(sources)
        pending = list(seen)
        while pending:
            for consumer in consumers[pending.pop()] - seen:
                pending.append(consumer)
                seen.add(consumer)
        return seen

    for name, sources in changed.items():
        # A consumer that includes both definitions has no unique binding.
        replacements = {local[key][name] for key in sources}
        if len(replacements) == 1:
            replacement = replacements.pop()
            for key in reachable(sources) - reachable(retained[name]):
                local.setdefault(key, {})[name] = replacement


def _update_types(files: dict[str, FileModel], targets: set[str], rules: dict) -> None:
    """Apply definition changes and propagate references across the model."""
    types = TypeIndex(files)
    updates = {}
    local: dict[str, dict[str, str | None]] = {}
    unchanged = set()
    removed_aliases = set()
    renamed_tags: set[tuple[str, str]] = set()
    for key, file in files.items():
        for category, attr in _TYPES.items():
            elements = getattr(file, attr)
            if key not in targets or category not in rules:
                unchanged.update(elements)
                continue
            result = {}
            origins: dict[str, str] = {}
            for name, element in elements.items():
                new_name = rules[category].apply_unique(name, origins, file.name)
                if new_name == name:
                    unchanged.add(name)
                else:
                    updates[name] = new_name
                    local.setdefault(key, {})[name] = new_name
                    if category == "typedef" and new_name is None:
                        removed_aliases.add(name)
                    if category != "typedef" and new_name:
                        kind = category.removesuffix("s")
                        prefix = f"{kind} "
                        bare = is_bare_tag(element)
                        if bare:
                            renamed_tags.add((kind, name))
                        if bare or name == prefix + element.tag_name:
                            element.tag_name = (
                                new_name[len(prefix) :]
                                if new_name.startswith(prefix)
                                else ""
                            )
                if new_name is not None:
                    element.name = new_name
                    result[new_name] = element
            setattr(file, attr, dict(sorted(result.items())))

        # Check surviving names after all categories have applied moves and removals.
        if key in local:
            destinations = set(local[key].values())
            seen: set[str] = set()
            for target in typedef_names(file):
                if target in seen and target in destinations:
                    raise ValueError(
                        f"{file.name}: rename would merge typedefs into {target!r}"
                    )
                seen.add(target)

    # A name may have independent definitions in different translation units.
    # Avoid changing unrelated references when a definition retained its name.
    if conflicts := updates.keys() & unchanged:
        _propagate_scoped_changes(files, local, conflicts)
    shared = {old: new for old, new in updates.items() if old not in unchanged}
    for key, file in files.items():
        changes = ChainMap(local[key], shared) if key in local else shared
        if changes:
            _rewrite_types(file, changes, removed_aliases, renamed_tags, types)


def _rename_files(model: ProjectModel, targets: set[str], rule: _Rule) -> None:
    """Rename logical files and references. Keep file_path as source provenance."""
    updated = {}
    moves = {}
    filenames = set()
    for key, file in model.files.items():
        new_key = key
        path = PurePosixPath(relative_path(file))
        new_path = path
        if key in targets:
            new_name = rule.renamed(file.name)
            if new_name == file.name:
                new_path = PurePosixPath(rule.renamed(path.as_posix()))
            else:
                new_path = path.parent / new_name
            if new_path != path:
                new_key = new_path.name
                moves[file.name] = (path.as_posix(), new_path)
        if new_key in updated or new_path.name in filenames:
            raise ValueError(f"File rename would overwrite {new_path.name!r}")
        if new_path.name in ("", ".."):
            raise ValueError(f"Invalid file rename for {file.name!r}: {new_path}")
        filenames.add(new_path.name)
        updated[new_key] = file
    model.files = dict(sorted(updated.items()))

    def redirect(include):
        path = include.strip('<>"').replace("\\", "/")
        prefix, separator, basename = path.rpartition("/")
        if basename not in moves:
            return include
        old, new = moves[basename]
        # Replace the whole known suffix when moving directories. If only
        # the basename matches, retain the original include-search prefix.
        if path == old or path.endswith("/" + old):
            result = path[: -len(old)] + new.as_posix()
        else:
            result = prefix + separator + new.name
        if include.startswith(('"', "<")):
            return include[0] + result + include[-1]
        return result

    # Apply renames only after validating every destination, allowing swaps.
    if moves:
        for file in model.files.values():
            if file.name in moves:
                _, new_path = moves[file.name]
                file.name = new_path.name
                file.relative_path = new_path.as_posix()
            file.includes = {redirect(inc) for inc in file.includes}
            file.include_order = [redirect(inc) for inc in file.include_order]


def _apply_stage(model: ProjectModel, stage: dict) -> None:
    patterns = list(map(re.compile, stage.get("file_selection", [])))
    targets = {
        key
        for key, file in model.files.items()
        if not patterns or _matches(patterns, file.name, relative_path(file))
    }
    categories = {
        name
        for action in ("keep", "remove", "rename")
        for name in stage.get(action, {})
    }
    rules = {name: _Rule(stage, name) for name in categories}
    # Bind against this stage's input before filtering values or include edges.
    if categories.intersection(_TYPES):
        _update_types(model.files, targets, rules)
        # A rename can make distinct C namespaces share a spelling. Rebind
        # from declarations before the next stage reads those dependencies.
        if qualify_shared_tags(model.files):
            model.update_uses_fields()
    for key in sorted(targets):
        file = model.files[key]
        for attr in ("functions", "globals", "macros"):
            if attr in rules:
                values = _filter_list(getattr(file, attr), rules[attr], file.name)
                setattr(file, attr, values)
        if "includes" in rules:
            origins: dict[str, str] = {}
            renamed = {
                item: rules["includes"].apply_unique(item, origins, file.name)
                for item in sorted(file.includes)
            }
            file.includes = {name for name in renamed.values() if name is not None}
            file.include_order = list(
                dict.fromkeys(
                    name
                    for item in file.include_order
                    if (name := renamed.get(item)) is not None
                )
            )
    if "files" in rules:
        _rename_files(model, targets, rules["files"])


def resolve_includes(
    model: ProjectModel, config: Config, *, strict_roots: bool = False
) -> None:
    """Build a bounded breadth-first graph per selected root, including empty graphs."""
    roots = RenderOptions.load(config.render).roots
    overrides = _file_settings(config.file_specific)
    files = {}
    for file in model.files.values():
        if file.name in files:
            raise ValueError(f"Ambiguous filename in model: {file.name}")
        files[file.name] = file
    for file in files.values():
        file.include_relations = []
        file.include_relations_resolved = False
        file.placeholder_headers.clear()

    adjacency = {}
    for root in select_roots(files.values(), roots, strict=strict_roots):
        root.include_relations_resolved = True
        settings = {}
        if overrides:
            path = _exact_file_key(relative_path(root))
            settings = overrides.get(path, overrides.get(root.name, {}))
        limit = settings.get("include_depth", config.include_depth)
        if not limit or not root.includes:
            continue
        patterns = list(map(re.compile, settings.get("include_filter", [])))
        if config.include_filter_local_only:
            local = PurePosixPath(root.name).with_suffix(".h").name
            patterns.append(re.compile("^" + re.escape(local) + "$"))

        queue = deque([(root.name, 0)])
        visited = {root.name}
        while queue:
            source, depth = queue.popleft()
            if source not in adjacency:
                adjacency[source] = include_paths(source, files)
            for target, paths in adjacency[source].items():
                visible = not patterns or any(
                    _matches(patterns, target, path) for path in paths
                )
                if not visible and not config.always_show_includes:
                    continue
                root.include_relations.append(
                    IncludeRelation(source, target, depth + 1)
                )
                if target in visited:
                    continue
                if not visible:
                    root.placeholder_headers.add(target)
                    continue
                # A second path may admit an earlier placeholder.
                root.placeholder_headers.discard(target)
                visited.add(target)
                if depth + 1 < limit and files[target].includes:
                    queue.append((target, depth + 1))

        # FileModel.to_dict uses this order too. Template loops should see
        # identical input in a full run and in a separate generate command.
        root.include_relations.sort(key=lambda r: (r.source_file, r.included_file))


class Transformer:
    """Transform a parsed model using a file, a merged mapping, or validated settings."""

    def transform(
        self,
        model_file: str | Path,
        config_file: str | Path | Mapping | Config,
        output_file: str | Path | None = None,
    ) -> str | Path:
        logger.info("Step 2: Transforming model: %s", model_file)
        inputs: set[Path] = set()
        if isinstance(config_file, Config):
            inputs.update(config_file._inputs)
        elif not isinstance(config_file, Mapping):
            config_file = load_config_from_path(config_file, inputs=inputs)
        output_path = model_file if output_file is None else output_file
        if output_path == "":
            raise ValueError("Expected a non-empty output path")
        protect_inputs(Path(output_path), inputs)
        model = self.transform_model(
            ProjectModel.load(model_file, as_raw=True), config_file
        )
        model.save(output_path)
        logger.info("Step 2 complete! Transformed model saved to: %s", output_path)
        return output_path

    def transform_model(
        self,
        model: ProjectModel,
        config: Mapping | Config,
        *,
        strict_roots: bool = False,
    ) -> ProjectModel:
        """Apply validated rules to the supplied model in place and return it."""
        settings = config if isinstance(config, Config) else Config(dict(config))
        model.project_name = settings._name_override or model.project_name
        if settings.file_filters:
            model.files = {
                key: file
                for key, file in model.files.items()
                if settings.includes_file(relative_path(file))
            }
        for key, stage in settings.stages():
            logger.info("Applying transformation stage: %s", key)
            try:
                _apply_stage(model, stage)
            except ValueError as exc:
                raise ValueError(f"{key}: {exc}") from exc
        resolve_includes(model, settings, strict_roots=strict_roots)
        return model
