"""Common helpers for C declarators, initializer text and array shapes."""

from __future__ import annotations

import re

from ..literals import CHARACTER as CHARACTER
from ..literals import LITERAL as LITERAL
from ..literals import LITERALS, sub_unquoted
from ..literals import SPLICE as SPLICE
from ..literals import STRING as STRING

# C joins continued lines before recognizing comments. Delimiters can straddle
# those joins, but the directive scanner still needs the original line numbers.
_GAP = rf"(?:{SPLICE})*"
# Skip directly to the first possible closing star, then allow spliced ends.
COMMENT = (
    rf"/{_GAP}/(?:[^\n]*{SPLICE})*[^\n]*"
    rf"|/{_GAP}\*[^*]*(?s:.*?)(?:\*{_GAP}/|\Z)"
)

_WHITESPACE = re.compile(r"\s+")
_PARENTHESES = re.compile(r" *([()]) *")
_BRACKETS = re.compile(r"\s*([\[\]])\s*")
_POINTER_SPACE = re.compile(r"(?<=\*)\s+(?=\*)")


def clean_type_string(type_str: str) -> str:
    if '"' not in type_str and "'" not in type_str:
        return " ".join(type_str.split())
    return sub_unquoted(_WHITESPACE, " ", type_str).strip()


def clean_alias_string(type_str: str) -> str:
    return sub_unquoted(_PARENTHESES, r"\1", type_str)


def clean_value_string(value_str: str) -> str:
    """Normalize spaces between tokens, leaving quoted bytes unchanged."""
    if not value_str:
        return value_str
    # Large generated numeric initializers have no literal boundaries to scan.
    parts = (
        LITERALS.split(value_str)
        if '"' in value_str or "'" in value_str
        else [value_str]
    )
    for i in range(0, len(parts), 2):
        text = re.sub(r"\s+", " ", parts[i])
        text = re.sub(r"\s*([{}&])\s*", r"\1", text)
        parts[i] = re.sub(r"\s*,\s*", ", ", text)
    return "".join(parts).strip()


def fix_array_bracket_spacing(type_str: str) -> str:
    return sub_unquoted(_BRACKETS, r"\1", clean_type_string(type_str))


def fix_pointer_spacing(type_str: str) -> str:
    return sub_unquoted(_POINTER_SPACE, "", type_str)


def join_type_with_dims(base_type: str, dims: list[str]) -> str:
    if not dims:
        return base_type
    return fix_array_bracket_spacing(base_type + "".join(f"[{d}]" for d in dims))


def normalize_dim_value(dim: str) -> str:
    """Strip integer suffixes only from literal bounds."""
    match = re.fullmatch(r"\s*(\d+)\s*[uUlL]*\s*", dim)
    return match[1] if match else dim


def normalize_type_and_name_for_arrays(base_type: str, name: str) -> tuple[str, str]:
    """Read older models that kept array bounds on the variable name."""
    if name and "[" in name:
        dims = [normalize_dim_value(d) for d in re.findall(r"\[(.*?)\]", name)]
        if dims:
            return join_type_with_dims(base_type, dims), name.partition("[")[0].strip()
    if name and re.fullmatch(r"[uUlL]+", name):
        # A legacy token stream could split "T data[2U]" at the U suffix.
        split = re.fullmatch(r"(.+?)\s+([A-Za-z_]\w*)\s*\[\s*(\d+)\s*", base_type)
        if split:
            return join_type_with_dims(split[1], [split[3]]), split[2]
    return base_type, name


_COMMENT = r"/\*(?:[^*]|\*(?!/))*\*/"
_DEFINE = re.compile(
    rf"\s*#\s*define(?:\s|{_COMMENT})+(?P<name>[A-Za-z_]\w*)"
    rf"(?P<params>\((?:[^/)]|{_COMMENT})*\))?"
)


def macro_definition(text: str) -> tuple[str, re.Match[str] | None]:
    """Match the logical directive, including names split across physical lines."""
    # The scanner preserves physical line breaks after removing backslashes.
    # They must not become separate PlantUML commands or split a C identifier.
    line = "".join(text.splitlines())
    return line, _DEFINE.match(line)
