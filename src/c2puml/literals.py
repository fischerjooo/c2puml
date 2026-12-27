"""Common C string and character literal handling for all pipeline stages."""

from __future__ import annotations

import re
from collections.abc import Callable

# Consume ordinary text in runs, with one repetition per escape sequence.
# Repeating an alternation per character wastes memory on generated strings.
STRING = r'"[^"\\\n]*(?:\\[\s\S][^"\\\n]*)*"'
CHARACTER = r"'[^'\\\n]*(?:\\[\s\S][^'\\\n]*)*'"
LITERAL = f"{STRING}|{CHARACTER}"
LITERALS = re.compile(rf"((?:\b(?:u8|[LuU]))?(?:{LITERAL}))")


def sub_unquoted(
    pattern: re.Pattern[str],
    replacement: str | Callable[[re.Match[str]], str],
    text: str,
) -> str:
    """Keep literals unchanged even inside a declarator, e.g. sizeof("a  b")."""
    if '"' not in text and "'" not in text:
        return pattern.sub(replacement, text)
    parts = LITERALS.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = pattern.sub(replacement, parts[i])
    return "".join(parts)
