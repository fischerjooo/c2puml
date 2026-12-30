"""Tree-sitter C grammar and the translation boundary for compiler extensions."""

from __future__ import annotations

import re
from typing import Iterator, NamedTuple

import tree_sitter_c
from tree_sitter import Language, Node, Parser, Tree

from .parse_utils import CHARACTER, COMMENT, SPLICE, STRING

_C = Language(tree_sitter_c.language())


def parse(source: bytes | bytearray) -> Tree:
    """Share the immutable grammar, keep parse state local to a call."""
    return Parser(_C).parse(source)


def declarator_parts(text: str, *, alias: bool = False) -> list[str]:
    """Split a model spelling into type fragments and protected names (odd slots).

    A parameter context accepts both named and abstract declarators, including
    those restored from JSON. An alias's outer name participates in renames.
    """
    if "(" not in text:
        return [text]
    prefix = b"void f("
    source = prefix + text.encode() + b");"
    root = parse(source).root_node
    parts = []
    start = len(prefix)
    stack: list[tuple[Node, dict[bytes, int], int]] = [(root, {}, 0)]
    while stack:
        node, names, scope_start = stack.pop()
        if node.type == "parameter_list":
            names = names.copy()
        if node.type == "identifier":
            name = source[node.start_byte : node.end_byte]
            parent = node.parent
            declared = (
                scope_start
                and parent
                and (
                    parent.type == "parenthesized_declarator"
                    or parent.child_by_field_name("declarator") == node
                )
            )
            if declared:
                # In int T[sizeof(T)], the parameter hides T only after ']'.
                first = names.get(name, scope_start)
                names[name] = min(first, scope_start)
            if declared or (name in names and node.start_byte >= names[name]):
                parts.append(source[start : node.start_byte].decode())
                parts.append(name.decode())
                start = node.end_byte
            continue
        if node.type == "parameter_declaration":
            # The wrapper's first parameter contains the entire spelling.
            if not alias or node.start_byte > len(prefix):
                scope_start = node.end_byte
        stack.extend(
            (child, names, scope_start) for child in reversed(node.named_children)
        )
    parts.append(source[start:-2].decode())
    return parts


# The declaration adapter and block scanner share C lexical boundaries.
# A block comment ends at its first terminator, even when a following
# declaration does not match. This avoids backtracking across comments.
_BLOCK_COMMENT = rb"/\*[^*]*\*+(?:[^*/][^*]*\*+)*/"
_LINE_COMMENT = rb"//(?:[^\n]*\\\n)*[^\n]*(?:(?<!\\)\n|\Z)"
_COMMENT = _BLOCK_COMMENT + b"|" + _LINE_COMMENT
_TRIVIA = rb"\s*(?:(?:" + _COMMENT + rb")\s*)*"
_OPAQUE = _COMMENT + f"|{STRING}?|{CHARACTER}?".encode("ascii")
_JOIN = re.compile(SPLICE.encode("ascii"))
# Only even runs leave an escape pending after the final slash is removed.
_SPLIT_ESCAPE = re.compile(rb"(?<!\\)(?:\\\\)*\\" + _JOIN.pattern)
_SPLICES = re.compile(
    rf"{STRING}?|{CHARACTER}?|(?P<comment>{COMMENT})|(?P<splice>{SPLICE})".encode(
        "ascii"
    )
)
# Start each alternative with a literal so the regex engine can skip
# ordinary bytes. Keep the two braces separate for the same reason.
_BLOCKS = re.compile(_OPAQUE + rb"|\)(?P<body>" + _TRIVIA + rb"\{)|\{|\}", re.S)


def _compact(source: bytes) -> tuple[bytes, list[tuple[int, int]]]:
    """Propose empty bodies for large, balanced, file-scope blocks.

    A closing parenthesis is only a way to find candidates cheaply. The
    grammar decides whether each candidate is actually a function body.
    """
    if len(source) < 1024 or b"{" not in source:
        return source, []
    output = bytearray()
    ranges = []
    depth = cursor = 0
    start = 0
    for match in _BLOCKS.finditer(source):
        if match.lastgroup or match[0] == b"{":
            if match.lastgroup and not depth:
                start = match.end()
            if start:
                depth += 1
        elif match[0] == b"}" and depth:
            depth -= 1
            if depth:
                continue
            # Validating a range costs more than parsing a trivial getter.
            if match.start() - start >= 32:
                output.extend(source[cursor:start])
                left = len(output) - 1
                cursor = match.start()
                output.extend(b"\n" * source.count(b"\n", start, cursor))
                ranges.append((left, len(output) + 1))
            start = 0
    if not ranges:
        return source, []
    output.extend(source[cursor:])
    return bytes(output), ranges


class SourceMap(NamedTuple):
    """Bytes before extension substitution, aligned with the final syntax tree."""

    source: bytes
    spellings: dict[int, str]


def _splice(match: re.Match[bytes]) -> bytes:
    """Join code, preserve literals and blank continued comments in place."""
    if match.lastgroup == "splice":
        return b""
    text = match[0]
    if match.lastgroup == "comment" and _JOIN.search(text):
        # Removing just the splice can leave another backslash at end of line,
        # causing the grammar to consume the following line a second time.
        return b"\n" * text.count(b"\n")
    if match.lastgroup is None and b"\\\\" in text and _SPLIT_ESCAPE.search(text):
        # Tree-sitter pairs backslashes before joining lines. Give it the
        # logical literal and keep later diagnostics on their physical lines.
        return _JOIN.sub(b"", text) + b"\n" * text.count(b"\n")
    return text


# Recovery costs depend on byte lengths. An opaque annotation can split
# API Type *fn(...) into a global and a call in UTF-16 but not UTF-8.
_ANNOTATED = re.compile(
    rb"[A-Z_][A-Z_0-9]+[ \t]+(?:const[ \t]+)?"
    rb"(?:(?:unsigned|signed)[ \t]+(?:char|int|short|long)|[A-Za-z_]\w*)"
    rb"(?=(?:[ \t]+[A-Za-z_]\w*|[ \t]*\*[ \t]*(?:[A-Za-z_]\w*|\([A-Za-z_]\w*\)))[ \t]*\()"
)


def file_scope(scope: Node) -> Iterator[Node]:
    """Visit declarations inside linkage blocks without entering function bodies."""
    nodes = list(reversed(scope.named_children))
    while nodes:
        node = nodes.pop()
        if node.type in {"linkage_specification", "declaration_list"}:
            nodes.extend(reversed(node.named_children))
        else:
            yield node


def _parse_unit(source: bytes) -> tuple[Node, SourceMap]:
    data, spellings = prepare(source)
    root = parse(data).root_node
    if root.has_error:
        output = None
        for node in file_scope(root):
            if not node.has_error or node.type not in {
                "declaration",
                "function_definition",
            }:
                continue
            match = _ANNOTATED.match(source, node.start_byte)
            if match and node.start_byte not in spellings:
                if output is None:
                    output = bytearray(data)
                start, end = match.span()
                spellings[start] = " ".join(match[0].decode().split())
                output[start:end] = b"int".ljust(end - start)
        if output is not None:
            # Both nodes retain the first syntax tree. Release it before reparsing.
            del root, node
            root = parse(output).root_node
    return root, SourceMap(source, spellings)


def translation_unit(source: bytes) -> tuple[Node, SourceMap]:
    """Parse declarations, restoring the original input on any ambiguous block."""
    if b"\\" in source and _JOIN.search(source):
        source = _SPLICES.sub(_splice, source)
    compact, ranges = _compact(source)
    root, source_map = _parse_unit(compact)
    for start, end in ranges:
        block = root.descendant_for_byte_range(start, end)
        if not (
            block
            and block.type == "compound_statement"
            and block.start_byte == start
            and block.end_byte == end
            and block.parent
            and block.parent.type == "function_definition"
        ):
            return _parse_unit(source)
    return root, source_map


# Supply a grammatical role and retain the original token spelling by offset.
_KEYWORDS = {
    b"LOCAL_INLINE": b"inline",
    b"local_inline": b"inline",
    b"_Complex": b"volatile",
    b"_Imaginary": b"volatile",
    b"_Thread_local": b"__thread",
    b"_Nullable": b"const",
    b"_Null_unspecified": b"const",
}
_ATTRIBUTE = rb"__attribute(?:__)?|__declspec"
_TYPE = rb"_Atomic|_BitInt|typeof|typeof_unqual|__typeof|__typeof__"
_WORD = rb"(?P<keyword>" + b"|".join(_KEYWORDS) + rb")\b"
_CALL = (
    rb"(?:(?P<attribute>"
    + _ATTRIBUTE
    + rb")|(?P<type>"
    + _TYPE
    + rb")|(?P<macro>[A-Z_][A-Z_0-9]+))"
    + _TRIVIA
    + rb"\("
)
_CANDIDATE = re.compile(rb"\b(?:" + _WORD + b"|" + _CALL + rb")")
# A type macro before a declarator can contain commas or nested macro calls.
# Comments and literals are opaque, including any parentheses inside them.
_EXTENSION = re.compile(_OPAQUE + b"|" + _CANDIDATE.pattern + rb"|[()]", re.S)
# A typedef starts its own declaration. Treating a preceding standalone
# macro as its type can turn both "typedef" and the alias into globals.
_FOLLOW = re.compile(
    _TRIVIA + rb"(?!(?:typedef|" + _ATTRIBUTE + rb")\b)(?=[a-zA-Z_*]|\(\s*\*)"
)
_STATEMENT_END = re.compile(rb";" + _TRIVIA + rb"\Z", re.S)
_STANDALONE = re.compile(rb"[ \t\r]*(?:\n|;|$)")
_BLANK = bytes(c if c in (10, 13) else 32 for c in range(256))


def prepare(source: bytes) -> tuple[bytes, dict[int, str]]:
    """Adapt declaration extensions without changing byte offsets or line numbers."""
    spellings: dict[int, str] = {}
    if not _CANDIDATE.search(source):
        return source, spellings
    output = bytearray(source)
    stack = []
    for token in _EXTENSION.finditer(source):
        start, end = token.span()
        if token["keyword"]:
            spellings[start] = token[0].decode()
            output[start:end] = _KEYWORDS[token[0]].ljust(end - start)
        elif token.lastgroup or token[0] == b"(":
            stack.append(token)
        elif token[0] == b")" and stack:
            opening = stack.pop()
            start = opening.start()
            if opening["attribute"]:
                output[start:end] = source[start:end].translate(_BLANK)
            elif (
                opening["macro"]
                and not stack
                and _STANDALONE.match(source, end)
                and _STATEMENT_END.search(source, opening.end(), end - 1)
            ):
                # A complete statement inside a wrapper cannot serve as the
                # type of the next declaration. Keep a file-scope marker.
                spellings[start] = opening["macro"].decode()
                output[start:end] = b";" + source[start + 1 : end].translate(_BLANK)
            elif opening["type"] or (opening["macro"] and _FOLLOW.match(source, end)):
                args = source[opening.end() : end - 1].decode().strip()
                macro = (opening["type"] or opening["macro"]).decode()
                # A pointer declarator can follow the _Atomic qualifier. Its
                # leading * cannot begin a type name in an atomic specifier.
                if macro == "_Atomic" and args.startswith("*"):
                    continue
                spellings[start] = f"{macro}({args})"
                output[start:end] = b"int" + source[start + 3 : end].translate(_BLANK)
    return bytes(output), spellings
