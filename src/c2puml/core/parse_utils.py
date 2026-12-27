"""Common helpers for C declarators, initializer text and array shapes."""

from __future__ import annotations

import re

# C joins continued lines before recognizing comments. Delimiters can straddle
# those joins, but the directive scanner still needs the original line numbers.
SPLICE = r"\\[ \t]*\n"
_GAP = rf"(?:{SPLICE})*"
COMMENT = (
    rf"/{_GAP}/(?:[^\n]*{SPLICE})*[^\n]*"
    rf"|/{_GAP}\*[\s\S]*?(?:\*{_GAP}/|\Z)"
)

# Consume ordinary text in runs, with one repetition per escape sequence.
# Repeating an alternation per character wastes memory on generated strings.
STRING = r'"[^"\\\n]*(?:\\[\s\S][^"\\\n]*)*"'
CHARACTER = r"'[^'\\\n]*(?:\\[\s\S][^'\\\n]*)*'"
LITERAL = f"{STRING}|{CHARACTER}"
_LITERALS = re.compile(f"({LITERAL})")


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
