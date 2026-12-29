"""Map the C grammar to the public declaration model.

Read a declarator from its identifier outwards. The first operator determines
what was declared. Remaining operators describe its type. This rule applies
unchanged to objects, parameters, members, aliases and function definitions.
"""

from __future__ import annotations

import logging
import re
from copy import copy
from dataclasses import dataclass

from tree_sitter import Node

from ..models import Alias, Enum, EnumValue, Field, FileModel, Function, Struct, Union
from .c_grammar import SourceMap, file_scope, parse, translation_unit
from .parse_utils import (
    clean_alias_string,
    clean_value_string,
    fix_array_bracket_spacing,
    fix_pointer_spacing,
    macro_definition,
    normalize_dim_value,
)
from .parser_tokenizer import SourceError, check_source_tokens
from .preprocessor import report_warning

_TYPE_KEYWORDS = frozenset(
    "void char short int long float double unsigned signed _Bool".split()
)
_RECORDS = {"struct_specifier", "union_specifier", "enum_specifier"}
_IDENTIFIERS = {"identifier", "field_identifier", "type_identifier", "primitive_type"}
_ATTRIBUTES = {
    "attribute_specifier",
    "attribute_declaration",
    "ms_declspec_modifier",
    "comment",
}
_INLINE = {"inline", "__inline", "__inline__", "LOCAL_INLINE", "local_inline"}


def _text(node: Node | None) -> str:
    return (node.text or b"").decode() if node else ""


def _operator(node: Node) -> str:
    return node.type.removeprefix("abstract_").removesuffix("_declarator")


@dataclass
class Declarator:
    name: str
    operators: list[Node]
    node: Node

    @property
    def function(self) -> bool:
        return bool(self.operators and _operator(self.operators[0]) == "function")

    @classmethod
    def read(cls, node: Node) -> Declarator:
        """Follow only declarator edges. Parameter names belong to other declarations."""
        if node.type in _IDENTIFIERS:
            return cls(_text(node), [], node)
        operators = []
        current: Node | None = node
        while current and current.type not in _IDENTIFIERS:
            kind = _operator(current)
            if kind in {"parenthesized", "attributed"}:
                current = next(
                    (
                        child
                        for child in current.named_children
                        if child.type not in _ATTRIBUTES
                    ),
                    None,
                )
            else:
                if kind in {"array", "pointer", "function"}:
                    operators.append(current)
                current = current.child_by_field_name("declarator")
        operators.reverse()
        return cls(_text(current), operators, node)


def _check_unclosed_record(node: Node, filename: str) -> None:
    """A lost closing brace can turn later prototypes into apparent fields."""
    parts = [child for child in node.children if child.type != "comment"]
    if parts and parts[0].type == "typedef":
        parts = parts[1:]
    if parts and parts[0].type in {"struct", "union"}:
        kind = parts[0].type
        if len(parts) > 1 and parts[1].type == "identifier":
            parts = parts[2:]
        else:
            parts = parts[1:]
    elif [child.type for child in parts[:3]] == [
        "extern",
        "string_literal",
        "{",
    ] and parts[-1].type in {"struct_specifier", "union_specifier"}:
        # Recovery can borrow the linkage block's closing brace for the record.
        body = parts[-1].child_by_field_name("body")
        if not body or body.has_error:
            return
        kind = parts[-1].type.removesuffix("_specifier")
        parts = [child for child in body.children[:-1] if child.type != "comment"]
    else:
        return
    if not parts or parts[0].type != "{":
        return
    opening, *members = parts
    if any(m.type != "field_declaration" or m.has_error for m in members):
        return
    for member in members:
        for child in member.children_by_field_name("declarator"):
            decl = Declarator.read(child)
            if decl.function:
                line = opening.start_point[0] + 1
                raise SourceError(
                    f"{filename}: line {line}: unclosed {kind}. "
                    f"Check for a missing '}};' before {decl.name}()."
                )


def _single_parameter(operator: Node) -> Node | None:
    params = operator.child_by_field_name("parameters")
    if not params:
        return None
    args = [n for n in params.named_children if n.type != "comment"]
    return args[0] if len(args) == 1 else None


class Declarations:
    """One translation unit. No typedefs or synthetic names escape its scope."""

    def __init__(self, model: FileModel, root: Node, source_map: SourceMap) -> None:
        self.unscanned_root: Node | None = root
        self.name_probes = 64
        self.warned_definition = False
        self.warned_signature = False
        self.warned_wrapper = False
        self.model = model
        self.source, self.spellings = source_map
        self.origin = 0
        # A function-type typedef carries its signature. Other typedefs only
        # need to be recognized as type names.
        self.typedefs: dict[str, Function | None] = {}
        self.record_names: dict[str, str] = {}
        self.signatures: dict[bytes, tuple[tuple[str, str], ...]] = {}
        self.names: set[str] = set()
        self.parameter_types: set[str] = set()
        self.numbering: dict[tuple[str, str], int] = {}
        self.pending: list[tuple[Node, Struct | Union]] = []

    def visit(self, scope: Node) -> None:
        """Walk file scopes depth first, never descending into function bodies."""
        for node in file_scope(scope):
            if node.type in {"declaration", "type_definition", "function_definition"}:
                self.declaration(node)
            elif node.type in _RECORDS:
                self.record(node)
            elif node.type == "expression_statement":
                if node.named_child_count:
                    self.typed_statement(node)
                elif not self.warned_wrapper and node.start_byte in self.spellings:
                    self.warned_wrapper = True
                    report_warning(
                        self.model.file_path,
                        node.start_point[0] + 1,
                        f"Skipped a declaration wrapped in {self.spellings[node.start_byte]!r}. "
                        "Preprocess this file with your compiler to expand declaration macros.",
                    )
            elif node.is_error:
                _check_unclosed_record(node, self.model.file_path)
                logging.getLogger(__name__).debug(
                    "%s:%d: skipping unrecognized C syntax",
                    self.model.file_path,
                    node.start_point[0] + 1,
                )

            # Model recursion with a work stack so nested records cannot exhaust
            # Python's call stack. Register tags before processing their fields.
            while self.pending:
                body, record = self.pending.pop()
                for member in body.named_children:
                    if member.type == "field_declaration":
                        record.fields.extend(self.declaration(member, record.name))

    def typed_statement(self, statement: Node) -> None:
        """Resolve C's typedef ambiguity in file scope, where calls are invalid.

        T (*fp)(int) can also look like two calls. Ask the same grammar for
        a declaration using an explicit storage class, then discard that prefix.
        A lone MACRO(x) is meaningful only if MACRO is a visible typedef.
        """
        prefix = b"extern "
        root = parse(prefix + (statement.text or b"")).root_node
        if root.has_error or root.named_child_count != 1:
            return
        node = root.named_children[0]
        spec = node.child_by_field_name("type")
        decl = node.child_by_field_name("declarator")
        if node.type != "declaration" or not spec or not decl:
            return
        if _text(spec) not in self.typedefs and _operator(decl) not in {
            "function",
            "array",
        }:
            return
        # The nested tree has its own byte coordinates but the same C scope.
        nested = copy(self)
        nested.origin = statement.start_byte - len(prefix)
        nested.declaration(node, base_type=_text(spec))

    def words(self, node: Node, owner: str = "") -> str:
        """Spell syntax leaves in source order without retokenizing reconstructed types."""
        # For plain integer tables, clean_value_string already normalizes
        # every separator. Avoid constructing a node per literal and comma.
        if node.type == "initializer_list" and not node.has_error:
            data = node.text or b""
            if re.fullmatch(rb"[0-9a-fA-FxXuUlL{},\s]+", data):
                return data.decode()
        if not node.child_count and not node.is_missing:
            return self.spellings.get(self.origin + node.start_byte) or _text(node)
        result = []
        stack = [node]
        while stack:
            part = stack.pop()
            if part.type in _ATTRIBUTES or part.is_missing:
                continue
            if part.type in _RECORDS and owner and part.child_by_field_name("body"):
                parent = part.parent
                nested = parent.child_by_field_name("declarator") if parent else None
                label = Declarator.read(nested).name if nested else "arg"
                result.append(self.record(part, owner, label))
            elif part.child_count and part.type not in {
                "string_literal",
                "char_literal",
            }:
                stack.extend(reversed(part.children))
            else:
                result.append(
                    self.spellings.get(self.origin + part.start_byte) or _text(part)
                )
        return " ".join(result)

    def _scan_names(self) -> None:
        """Collect file-local name evidence once, including later prototypes."""
        if self.unscanned_root is None:
            return
        stack = [self.unscanned_root]
        self.unscanned_root = None
        while stack:
            node = stack.pop()
            if node.type in {"type_identifier", "primitive_type"}:
                self.names.add(_text(node))
                continue
            if node.type == "parameter_declaration" and not node.has_error:
                spec = node.child_by_field_name("type")
                name = node.child_by_field_name("declarator")
                if (
                    spec
                    and spec.type in {"type_identifier", "primitive_type"}
                    and name
                    and name.type == "identifier"
                ):
                    self.parameter_types.add(_text(spec))
            if node.type not in {"compound_statement", "initializer_list"}:
                stack.extend(node.named_children)

        # A function-like macro can also appear as a parameter type.
        # That evidence alone cannot disambiguate API TYPE(name)(args).
        for macro in self.model.macros:
            _, match = macro_definition(macro)
            if match and match["params"]:
                self.parameter_types.discard(match["name"])

    def _known_return_type(self, name: str) -> bool:
        if name in _TYPE_KEYWORDS or name in self.typedefs:
            return True
        self._scan_names()
        return name in self.parameter_types

    def _reserve_family(self, base: str) -> None:
        # All numbered candidates contain the base. Ordinary identifiers
        # (e.g. a function of the same name) cannot reserve a type name.
        root = self.unscanned_root
        if root is None:
            return
        needle = base.encode()
        start = 0
        # Bound both source searches and tree lookups across all families.
        while self.name_probes:
            self.name_probes -= 1
            pos = self.source.find(needle, start)
            if pos < 0:
                return
            hit = root.descendant_for_byte_range(pos, pos + len(needle))
            if hit is None or hit.type != "identifier":
                break
            start = pos + 1
        self._scan_names()

    def anonymous_name(self, base: str, suffix: str = "") -> str:
        """Reserve explicit type names only when a collision is possible."""
        key = base, suffix
        if key not in self.numbering:
            self._reserve_family(base)
        # Resume at the next suffix instead of rescanning all previous siblings.
        index = self.numbering.get(key, 1)
        name = base + suffix if index == 1 else f"{base}_{index}{suffix}"
        while name in self.names:
            index += 1
            name = f"{base}_{index}{suffix}"
        self.numbering[key] = index + 1
        self.names.add(name)
        return name

    def record(
        self, spec: Node, owner: str = "", label: str = "", primary: str = ""
    ) -> str:
        """Give a definition one name, shared by every declarator in the group."""
        kind = spec.type.removesuffix("_specifier")
        tag = _text(spec.child_by_field_name("name"))
        body = spec.child_by_field_name("body")
        if not body:
            return f"{kind} {tag}".rstrip()

        name = primary or tag
        if not name:
            if owner:
                name = self.anonymous_name(f"{owner.split()[-1]}_{label}")
                self.model.anonymous_relationships.setdefault(owner, []).append(name)
            elif spec.parent and spec.parent.type == "type_definition":
                name = self.anonymous_name(f"{label}_target")
            else:
                name = self.anonymous_name(f"__anonymous_{kind}", "__")
        # Separate owners before visiting nested members. Tags share one
        # namespace across record kinds, distinct from typedef identifiers.
        if primary and primary != tag:
            previous = self.record_names.get(primary)
            if previous and previous != "typedef":
                self.model._qualify_tag(previous, primary)
            self.record_names[primary] = "typedef"
        elif tag and not primary:
            if self.record_names.get(tag) == "typedef":
                name = f"{kind} {tag}"
            else:
                self.record_names[tag] = kind
        tag_name = tag if primary or name != tag else ""
        anonymous = bool(primary and not tag)
        if kind == "enum":
            values = []
            for item in body.named_children:
                key = _text(item.child_by_field_name("name"))
                if item.type == "enumerator" and key:
                    value = item.child_by_field_name("value")
                    values.append(EnumValue(key, self.words(value) if value else None))
            self.model.enums[name] = Enum(
                name, values, tag_name=tag_name, is_anonymous_typedef=anonymous
            )
        else:
            record: Struct | Union
            if kind == "struct":
                record = self.model.structs[name] = Struct(
                    name, tag_name=tag_name, is_anonymous_typedef=anonymous
                )
            else:
                record = self.model.unions[name] = Union(
                    name, tag_name=tag_name, is_anonymous_typedef=anonymous
                )
            self.pending.append((body, record))
        return f"{kind} {tag}" if tag and not primary else name

    def specifiers(
        self, node: Node, spec: Node, owner: str, label: str, primary: str = ""
    ) -> str:
        parts = []
        for child in node.named_children:
            if child == spec and child.type in _RECORDS:
                parts.append(self.record(child, owner, label, primary))
            elif child == spec or child.type == "storage_class_specifier":
                parts.append(self.words(child))
            elif child.type == "type_qualifier" and not any(
                n.type == "alignas_qualifier" for n in child.named_children
            ):
                parts.append(self.words(child))
        return " ".join(parts)

    def after(self, node: Node, delimiter: str) -> str:
        """Keep all the syntax after a separator, including qualifiers and recovered nodes."""
        children = iter(node.children)
        next((child for child in children if child.type == delimiter), None)
        return " ".join(
            self.words(child)
            for child in children
            if child.type not in _ATTRIBUTES and child.type != "]"
        )

    def type_text(
        self, base: str, operators: list[Node], owner: str, name: str = ""
    ) -> str:
        """Reinsert parentheses only where a suffix binds across a pointer."""
        if not operators and not name:
            return base
        text = name
        pointer = False
        for operator in operators:
            kind = _operator(operator)
            if kind == "pointer":
                qualifiers = [
                    self.words(q)
                    for q in operator.named_children
                    if q.type in {"type_qualifier", "ms_pointer_modifier"}
                ]
                text = " ".join(["*", *qualifiers, text]).rstrip()
            else:
                if pointer:
                    text = f"( {text} )"
                if kind == "array":
                    bounds = self.after(operator, "[")
                    text += f"[{normalize_dim_value(bounds)}]"
                elif params := operator.child_by_field_name("parameters"):
                    text = f"{text} {self.words(params, owner)}".strip()
            pointer = kind == "pointer"
        result = f"{base} {text}".strip()
        return fix_array_bracket_spacing(result) if "[" in result else result

    def parameter_declarator(self, node: Node) -> Declarator:
        """Resolve the C ambiguity between a grouped name and an unnamed function.

        In 'int (T)', T designates a type only if it is already a typedef.
        Resolve this at the innermost operator, preserving all outer bindings.
        """
        child = node.child_by_field_name("declarator")
        if not child:
            return Declarator("", [], node)
        decl = Declarator.read(child)
        if decl.name or not decl.function:
            return decl
        argument = _single_parameter(decl.operators[0])
        if not argument:
            return decl
        typename = argument.child_by_field_name("type")
        if (
            not typename
            or typename.type != "type_identifier"
            or _text(typename) in self.typedefs
            or any(n.type == "type_qualifier" for n in argument.named_children)
        ):
            return decl
        suffix = argument.child_by_field_name("declarator")
        if suffix and suffix.type not in {
            "abstract_array_declarator",
            "abstract_function_declarator",
        }:
            return decl
        inner = Declarator.read(suffix).operators if suffix else []
        return Declarator(_text(typename), inner + decl.operators[1:], child)

    def parameter(self, base: str, decl: Declarator, owner: str) -> Field:
        operators = decl.operators
        if not operators:
            return Field(decl.name or "unnamed", base)
        if decl.function and decl.name:
            # A parameter declared as a function adjusts to a function pointer.
            name = f"( * {decl.name} )"
        else:
            # Embedded names are needed only inside a parenthesized pointer.
            grouped = any(
                _operator(left) == "pointer" and _operator(right) != "pointer"
                for left, right in zip(operators, operators[1:])
            )
            name = decl.name if grouped else ""
        text = self.type_text(base, operators, owner, name)
        return Field(decl.name or "unnamed", fix_pointer_spacing(text))

    def parameters(self, node: Node, decl: Declarator) -> list[Field]:
        params = decl.operators[0].child_by_field_name("parameters")
        if not params:
            return []
        # Different type macros can become identical grammar tokens. Key on
        # original spellings, with offsets adjusted for reparsed statements.
        key = None
        if not params.has_error and params.end_byte - params.start_byte <= 1024:
            text = self.source[
                self.origin + params.start_byte : self.origin + params.end_byte
            ]
            if text and b"{" not in text:
                key = text
                # Old-style definitions bind names outside the parameter list.
                if key in self.signatures and (
                    node.type == "declaration"
                    or not any(n.type == "identifier" for n in params.named_children)
                ):
                    return [Field(name, kind) for name, kind in self.signatures[key]]
        args = []
        for item in params.named_children:
            if item.type == "identifier":
                # A K&R definition lists names in the signature and declares the
                # corresponding types separately before the compound statement.
                declared = {
                    field.name: field
                    for child in node.named_children
                    if child.type == "declaration"
                    for field in self.declaration(child, decl.name)
                }
                return [
                    declared.get(_text(n)) or Field(_text(n), "int")
                    for n in params.named_children
                    if n.type == "identifier" and not n.is_missing
                ]
            if item.type == "variadic_parameter":
                args.append(Field("...", "..."))
            elif item.type == "parameter_declaration":
                spec = item.child_by_field_name("type")
                if not spec or spec.is_missing:
                    continue
                arg = self.parameter_declarator(item)
                base = self.specifiers(item, spec, decl.name, arg.name or "arg")
                if base:
                    args.append(self.parameter(base, arg, decl.name))
        if len(args) == 1 and args[0].type == "void" and args[0].name == "unnamed":
            args.clear()
        if key and len(self.signatures) < 128:
            self.signatures[key] = tuple((arg.name, arg.type) for arg in args)
        return args

    def _annotated_function(self, node: Node, decl: Declarator, base: str) -> None:
        # C functions cannot return functions. With an opaque annotation,
        # API int (read)(void) can be parsed as a function named "int".
        inner, outer = decl.operators
        arg = _single_parameter(inner)
        if (
            self._known_return_type(decl.name)
            and arg
            and not inner.has_error
            and arg.named_child_count == 1
        ):
            name = arg.child_by_field_name("type")
            if (
                name
                and name.type == "type_identifier"
                and _text(name) not in self.typedefs
            ):
                actual = Declarator(_text(name), [outer], decl.node)
                self.model.functions.append(
                    self.function(node, actual, f"{base} {decl.name}")
                )
                return
        if not self.warned_signature:
            self.warned_signature = True
            report_warning(
                self.model.file_path,
                node.start_point[0] + 1,
                f"Skipped ambiguous function declaration near {base[:100]!r}. "
                "Set declaration macros in defines or preprocess with your compiler.",
            )

    def function(
        self, node: Node, decl: Declarator, base: str, prototype: Function | None = None
    ) -> Function:
        modifiers = base.split()
        # An opaque prefix can occupy the type slot, leaving the actual
        # return type as a recovered identifier before the declarator.
        if node.has_error and prototype is None:
            spec = node.child_by_field_name("type")
            if spec and spec.type == "type_identifier":
                extra = spec.next_named_sibling
                if (
                    extra
                    and extra.is_error
                    and extra.next_named_sibling == decl.node
                    and _text(extra).isidentifier()
                ):
                    base += " " + _text(extra)
        if prototype is None:
            args = self.parameters(node, decl)
        else:
            # Keep the declaration's storage class and give each function its
            # own parameters so later transformations cannot affect siblings.
            alias = _text(node.child_by_field_name("type"))
            base = " ".join(
                prototype.return_type if part == alias else part for part in modifiers
            )
            args = [copy(arg) for arg in prototype.parameters]
        return Function(
            decl.name,
            self.type_text(base, decl.operators[1:], decl.name),
            args,
            is_static="static" in modifiers,
            is_inline=not _INLINE.isdisjoint(modifiers),
            is_declaration=node.type != "function_definition",
        )

    def declaration(
        self, node: Node, owner: str = "", *, base_type: str = ""
    ) -> list[Field]:
        """Resolve the shared specifier, then bind each comma-separated declarator."""
        typedef = node.type == "type_definition"
        decls = [
            Declarator.read(n)
            for n in node.children_by_field_name("declarator")
            if not n.is_missing
            # Recovery can parse an inserted type placeholder as an object
            # name after consecutive macros. Only accept source identifiers.
            and not (
                n.type == "identifier" and self.origin + n.start_byte in self.spellings
            )
        ]
        spec = node.child_by_field_name("type")
        if not spec or spec.is_missing:
            return []
        if (
            not decls
            and node.type == "function_definition"
            and spec.type == "macro_type_specifier"
            and not self.warned_definition
        ):
            self.warned_definition = True
            name = _text(spec.child_by_field_name("name"))[:100]
            report_warning(
                self.model.file_path,
                spec.start_point[0] + 1,
                f"Skipped a function definition near {name!r}. "
                "For macro-generated functions, preprocess this file with your compiler.",
            )
        # Recovery may put the opening and closing parts of an opaque
        # invocation in ERROR nodes and treat its arguments as globals.
        if node.has_error and not owner and node.type == "declaration" and decls:
            left = spec.next_named_sibling
            right = node.named_children[-1]
            if (
                left
                and left.is_error
                and _text(left).startswith("(")
                and right.is_error
                and _text(right) == ")"
            ):
                return []
        label = (
            decls[0].name
            if decls
            else "anonymous_" + spec.type.removesuffix("_specifier")
        )
        primary = ""
        if typedef:
            self.signatures.clear()  # A new typedef can change the meaning of (T).
        if typedef and spec.type in _RECORDS and spec.child_by_field_name("body"):
            primary = next((d.name for d in decls if not d.operators), "")
        base = base_type or self.specifiers(node, spec, owner, label, primary)
        if not base:
            return []
        if (
            not decls
            and owner
            and spec.type in _RECORDS
            and spec.child_by_field_name("body")
        ):
            return [Field(label, base)]
        fields = []
        for decl in decls:
            if not decl.name:
                continue
            # A bare function typedef declares a function. An intervening
            # pointer declarator instead declares a pointer object.
            prototype = None
            if not decl.operators and spec.type == "type_identifier":
                prototype = self.typedefs.get(_text(spec))
            if typedef:
                self.typedefs[decl.name] = (
                    self.function(node, decl, base) if decl.function else prototype
                )
                if (
                    not decl.operators
                    and spec.type == "type_identifier"
                    and prototype is None
                    and base == _text(spec)
                ):
                    self.model._function_types[decl.name] = base
                if decl.name != primary:
                    suffix = any(_operator(op) != "pointer" for op in decl.operators)
                    text = self.type_text(
                        base, decl.operators, decl.name, decl.name if suffix else ""
                    )
                    self.model.aliases[decl.name] = Alias(
                        decl.name, clean_alias_string(text)
                    )
            elif owner and node.type == "declaration":
                fields.append(self.parameter(base, decl, owner))
            elif not owner and (decl.function or prototype):
                if (
                    len(decl.operators) == 2
                    and _operator(decl.operators[1]) == "function"
                ):
                    self._annotated_function(node, decl, base)
                else:
                    self.model.functions.append(
                        self.function(node, decl, base, prototype)
                    )
            else:
                if (
                    not owner
                    and not decl.operators
                    and spec.type == "type_identifier"
                    and decl.node.type != "init_declarator"
                ):
                    self.model._possible_handlers[
                        len(self.model.globals) + len(fields)
                    ] = (len(self.model.functions), _text(spec))
                value = width = None
                if decl.node.type == "init_declarator":
                    value = clean_value_string(self.after(decl.node, "="))
                clause = decl.node.next_named_sibling if owner else None
                while clause and clause.type in _ATTRIBUTES:
                    clause = clause.next_named_sibling
                if clause and clause.type == "bitfield_clause":
                    width = self.words(clause).removeprefix(":").strip()
                fields.append(
                    Field(
                        decl.name,
                        self.type_text(base, decl.operators, owner or decl.name),
                        value,
                        width,
                    )
                )
        if not owner:
            self.model.globals.extend(fields)
        return fields


def extract_declarations(source: str, model: FileModel) -> None:
    root, source_map = translation_unit(source.encode())
    if root.has_error or "<<<<<<<" in source:
        check_source_tokens(source, model.file_path)
    declarations = Declarations(model, root, source_map)
    declarations.visit(root)
    model._function_types.update(
        {name: fn for name, fn in declarations.typedefs.items() if fn is not None}
    )
