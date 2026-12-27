"""Common helpers for C declarators, initializer text and array shapes."""

from __future__ import annotations

import re

_PAIRS = {"(": ")", "[": "]", "{": "}"}
_LITERALS = re.compile(r"""("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""", re.DOTALL)


def clean_type_string(type_str: str) -> str:
    return " ".join(type_str.split()) if type_str else type_str


def clean_value_string(value_str: str) -> str:
    """Normalize spaces between tokens, leaving quoted bytes unchanged."""
    if not value_str:
        return value_str
    parts = _LITERALS.split(value_str)
    for i in range(0, len(parts), 2):
        text = re.sub(r"\s+", " ", parts[i])
        text = re.sub(r"\s*([{}&])\s*", r"\1", text)
        parts[i] = re.sub(r"\s*,\s*", ", ", text)
    return "".join(parts).strip()


def fix_array_bracket_spacing(type_str: str) -> str:
    return re.sub(r"\s*([\[\]])\s*", r"\1", clean_type_string(type_str))


def fix_pointer_spacing(type_str: str) -> str:
    return re.sub(r"(?<=\*)\s+(?=\*)", "", type_str)


def matching_delimiter(tokens, start: int) -> int | None:
    """Find a balanced token range without recursive calls."""
    if not 0 <= start < len(tokens):
        return None
    opening = tokens[start].value
    closing = _PAIRS.get(opening)
    if closing is None:
        return None
    depth = 1
    for i in range(start + 1, len(tokens)):
        if tokens[i].value == opening:
            depth += 1
        elif tokens[i].value == closing:
            depth -= 1
            if not depth:
                return i
    return None


def find_matching_brace(tokens, start_pos: int) -> int | None:
    if 0 <= start_pos < len(tokens) and tokens[start_pos].value == "{":
        return matching_delimiter(tokens, start_pos)
    return None


def collect_array_dimensions_from_tokens(
    tokens, start_index: int
) -> tuple[list[str], int]:
    """Read consecutive bounds, including nested array expressions."""
    dims: list[str] = []
    i = start_index
    while i < len(tokens) and tokens[i].value == "[":
        close = matching_delimiter(tokens, i)
        if close is None:
            return dims, len(tokens)
        dims.append(
            " ".join(
                t.value
                for t in tokens[i + 1 : close]
                if t.type.name not in ("WHITESPACE", "COMMENT", "NEWLINE")
            )
        )
        i = close + 1
    return dims, i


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
