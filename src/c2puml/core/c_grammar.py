"""Tree-sitter C grammar and the translation boundary for compiler extensions."""

import re

import tree_sitter_c
from tree_sitter import Language, Parser, Tree

_C = Language(tree_sitter_c.language())


def parse(source: bytes) -> Tree:
    """Share the immutable grammar, keep parse state local to a call."""
    return Parser(_C).parse(source)


# Supply a grammatical role and retain the original token spelling by offset.
_KEYWORDS = {
    b"LOCAL_INLINE": b"inline",
    b"local_inline": b"inline",
    b"_Complex": b"volatile",
}
_ATTRIBUTE = rb"__attribute__?|__declspec"
_TYPE = rb"_Atomic|typeof|__typeof__"
_WORD = rb"\b(?P<keyword>" + b"|".join(_KEYWORDS) + rb")\b"
_CALL = (
    rb"\b(?:(?P<attribute>"
    + _ATTRIBUTE
    + rb")|(?P<type>"
    + _TYPE
    + rb")|(?P<macro>[A-Z_][A-Z_0-9]+))\s*\("
)
_CANDIDATE = re.compile(_WORD + b"|" + _CALL)
# A type macro before a declarator can contain commas or nested macro calls.
# Comments and literals are opaque, including any parentheses inside them.
_EXTENSION = re.compile(
    rb'//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|'
    + _CANDIDATE.pattern
    + rb"|[()]",
    re.S,
)
_FOLLOW = re.compile(rb"\s*(?!(?:" + _ATTRIBUTE + rb")\b)(?=[a-zA-Z_*]|\(\s*\*)")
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
