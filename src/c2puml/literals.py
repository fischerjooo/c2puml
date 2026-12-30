"""Common C string and character literal handling for all pipeline stages."""

from __future__ import annotations

import re
from collections.abc import Callable

# Consume ordinary text in runs, with one repetition per escape sequence.
# Repeating an alternation per character wastes memory on generated strings.
# A splice between an escape's backslash and its operand disappears
# before quote recognition. Never backtrack into a consumed splice.
SPLICE = r"\\[ \t]*\n"
_ESCAPE = rf"\\(?:{SPLICE})*(?!{SPLICE})[\s\S]"
STRING = rf'"[^"\\\n]*(?:{_ESCAPE}[^"\\\n]*)*"'
CHARACTER = rf"'[^'\\\n]*(?:{_ESCAPE}[^'\\\n]*)*'"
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
