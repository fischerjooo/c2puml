"""Preprocessor source regions and a compatibility token interface."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from .parse_utils import CHARACTER, COMMENT, SPLICE, STRING


class TokenType(Enum):
    """Token types for C/C++ lexical analysis"""

    # Keywords
    STRUCT = "STRUCT"
    ENUM = "ENUM"
    UNION = "UNION"
    TYPEDEF = "TYPEDEF"
    STATIC = "STATIC"
    EXTERN = "EXTERN"
    INLINE = "INLINE"
    LOCAL_INLINE = "LOCAL_INLINE"
    CONST = "CONST"
    VOID = "VOID"

    # Data types
    CHAR = "CHAR"
    INT = "INT"
    FLOAT = "FLOAT"
    DOUBLE = "DOUBLE"
    LONG = "LONG"
    SHORT = "SHORT"
    UNSIGNED = "UNSIGNED"
    SIGNED = "SIGNED"

    # Operators and punctuation
    LBRACE = "LBRACE"  # {
    RBRACE = "RBRACE"  # }
    LPAREN = "LPAREN"  # (
    RPAREN = "RPAREN"  # )
    LBRACKET = "LBRACKET"  # [
    RBRACKET = "RBRACKET"  # ]
    SEMICOLON = "SEMICOLON"  # ;
    COMMA = "COMMA"  # ,
    ASSIGN = "ASSIGN"  # =
    ASTERISK = "ASTERISK"  # *
    AMPERSAND = "AMPERSAND"  # &
    ARROW = "ARROW"  # ->

    # Literals and identifiers
    IDENTIFIER = "IDENTIFIER"
    NUMBER = "NUMBER"
    STRING = "STRING"
    CHAR_LITERAL = "CHAR_LITERAL"

    # Preprocessor
    INCLUDE = "INCLUDE"
    DEFINE = "DEFINE"
    PREPROCESSOR = "PREPROCESSOR"

    # Special
    COMMENT = "COMMENT"
    WHITESPACE = "WHITESPACE"
    NEWLINE = "NEWLINE"
    EOF = "EOF"
    UNKNOWN = "UNKNOWN"
    CODE = "CODE"


@dataclass
class Token:
    """Represents a single token in C/C++ code"""

    __slots__ = ("type", "value", "line", "column")

    type: TokenType
    value: str
    line: int
    column: int

    def __repr__(self) -> str:
        return f"Token({self.type.name}, '{self.value}', {self.line}:{self.column})"


_PROTECTED = (
    rf"(?P<COMMENT>{COMMENT})"
    rf"|(?P<STRING>(?:u8|[LuU])?{STRING}?)"
    rf"|(?P<CHAR_LITERAL>(?:u8|[LuU])?{CHARACTER}?)"
)
CODE_WORDS = re.compile(_PROTECTED + rf"|\b\w+(?:(?:{SPLICE})+\w+)*")

# A simple wrapped return followed by a function name. Look ahead across
# whitespace without consuming newlines or moving the function name.
WRAPPED_RETURN = re.compile(
    _PROTECTED + r"|(?<!\\\n)^[ \t]*(?P<wrapper>[A-Za-z_]\w*)[ \t]*"
    r"\((?P<result>[ \t]*[A-Za-z_]\w*(?:[ \t]+[A-Za-z_]\w*)*[ \t*]*)\)"
    r"(?=\s*[A-Za-z_]\w*\s*\()",
    re.MULTILINE,
)

# C permits %: in place of #, even across physical line splices.
_DIGRAPH = rf"%(?:{SPLICE})*:"
_HASH = rf"(?:#|{_DIGRAPH})"


def has_directive_marker(source: str) -> bool:
    # Expanded sources can still contain hashes in format strings. A
    # directive can only follow whitespace, a line boundary or a comment.
    # Leave possible comment endings, splices and digraphs to the scanner.
    pos = source.find("#")
    while pos >= 0:
        before = pos - 1
        while before >= 0 and source[before] != "\n" and source[before].isspace():
            before -= 1
        if before < 0 or source[before] in "\n/":
            return True
        pos = source.find("#", pos + 1)
    return "%:" in source or "%\\" in source


# Consume complete runs of ordinary lines in bounded chunks. A slash, quote,
# splice, percent or hash always returns control to the lexical scanner.
# Start each alternative with a literal so the regex engine can skip ordinary
# text. The first character identifies the marker, including both comment forms.
_MARKERS = re.compile(
    rf"{COMMENT}|{STRING}?|{CHARACTER}?"
    rf"|{SPLICE}|#|{_DIGRAPH}"
    r"""|\n(?:[^/"'\\#%\n]{0,256}\n){0,128}"""
)
_SPLICE = re.compile(SPLICE)
_COMMAND = re.compile(r"#(?:\s|/\n*\*(?:[^*]|\*(?!\n*/))*\*\n*/)*([a-zA-Z_](?:\n*\w)*)")
_KINDS = {"define": TokenType.DEFINE, "include": TokenType.INCLUDE}


class SourceError(ValueError):
    """A source diagnostic with its own file and line context."""


def _physical_line(source: str, offset: int) -> int:
    """Map an offset in joined text back to the original source line."""
    for splice in _SPLICE.finditer(source):
        if splice.start() > offset:
            break
        offset += splice.end() - splice.start()
    return source.count("\n", 0, offset) + 1


# Match complete tokens first. C23 number separators are not character quotes.
_TOKEN_CHECK = re.compile(
    r'\b(?:u8|[LuU])?R"(?P<delimiter>[^\s()\\]{0,16})\([\s\S]*?\)(?P=delimiter)"|'
    r"(?P<conflict>(?m:^<{7,}(?=\s|$)))|"
    rf"""{COMMENT}|{STRING}|{CHARACTER}|\b[0-9][\w.']*|(?P<opening>["'])"""
    # Skip ordinary runs without retrying every alternative at each character.
    # Stop at every possible token start, including raw string prefixes.
    r"""|[^uULR</0-9"']{2,}"""
)


def check_source_tokens(source: str, filename: str) -> None:
    """Locate unmatched quotes and conflict markers outside complete tokens."""
    joined = _SPLICE.sub("", source) if "\\" in source else source
    for match in _TOKEN_CHECK.finditer(joined):
        if match.lastgroup == "conflict":
            line = _physical_line(source, match.start())
            raise SourceError(f"{filename}: line {line}: unresolved merge conflict")
        if match.lastgroup == "opening":
            kind = "string" if match[0] == '"' else "character"
            line = _physical_line(source, match.start())
            raise SourceError(f"{filename}: line {line}: unterminated {kind} literal")


def check_block_comments(source: str, filename: str) -> None:
    """Reject a comment reaching EOF before it can hide declarations."""
    # Only a final opener can be unmatched. Allow overlap (/*/) and
    # delimiters joined across physical lines before consulting the lexer.
    if "/\\" not in source and source.find("/*", max(0, source.rfind("*/") - 1)) < 0:
        return
    # C joins physical lines before recognizing escapes inside literals.
    joined = _SPLICE.sub("", source) if "\\" in source else source
    for match in _MARKERS.finditer(joined):
        if match.end() == len(joined) and joined[match.start()] == "/":
            text = match[0]
            if text.startswith("/*") and not text[2:].endswith("*/"):
                line = _physical_line(source, match.start())
                raise SourceError(
                    f"{filename}: line {line}: unterminated block comment"
                )


def _directive_token(text: str, line: int, column: int) -> Token:
    # Preserve line breaks in displayed macros. Evaluation removes splices.
    value = _SPLICE.sub("\n", text) if "\\" in text else text
    if value.startswith("%"):
        value = "#" + value[value.index(":") + 1 :]
    command = _COMMAND.match(value)
    kind = TokenType.PREPROCESSOR
    if command:
        name = command[1].replace("\n", "")
        kind = _KINDS.get(name, kind)
        if command.end() != len(name) + 1:
            value = "#" + name + value[command.end() :]
    return Token(kind, value, line, column)


def normalize_splice_spaces(source: str) -> str:
    """Accept GCC's spaces and tabs after a continuation without losing lines."""
    if "\\ " in source or "\\\t" in source:
        return re.sub(r"\\[ \t]+(?=\n)", r"\\", source)
    return source


def source_regions(source: str) -> list[Token]:
    """Separate logical directive lines, keeping all other C in opaque spans."""
    source = normalize_splice_spaces(source)
    regions = []
    pos = start = 0
    line = first = 1
    leading = True
    last_hash = max(source.rfind("#"), source.rfind("%:"), source.rfind("%\\"))
    directive = None
    for match in _MARKERS.finditer(source):
        marker = source[match.start()]
        if marker == "\n":
            if directive is not None:
                regions.append(
                    _directive_token(source[directive : match.start()], first, 0)
                )
                # The next span's physical line restores this newline. Avoid
                # one empty code region for every pair of adjacent directives.
                start, first = match.start() + 1, line + 1
                directive = None
            if match.start() > last_hash:
                break
            leading = True
        elif leading and source[pos : match.start()].strip():
            leading = False
        elif marker not in "/\\":
            if leading and marker in "#%":
                directive = match.start()
                if start < directive:
                    regions.append(
                        Token(TokenType.CODE, source[start:directive], first, 0)
                    )
                first = line
            leading = False
        pos = match.end()
        line += source.count("\n", match.start(), pos)
    if directive is not None:
        regions.append(_directive_token(source[directive:], first, 0))
    elif start < len(source):
        regions.append(Token(TokenType.CODE, source[start:], first, 0))
    return regions


def _mask_bodies(source: str) -> str:
    """Honor the compact token API using the grammar's function-body ranges."""
    from .c_grammar import parse

    data = source.encode()
    stack = [parse(data).root_node]
    parts = []
    start = 0
    while stack:
        node = stack.pop()
        if node.type != "function_definition":
            stack.extend(reversed(node.named_children))
            continue
        body = node.child_by_field_name("body")
        if body is None or body.has_error:
            continue
        left, right = body.start_byte + 1, body.end_byte - 1
        content = data[left:right].decode()
        # A local #define can still affect declarations after this function.
        if has_directive_marker(content) and any(
            t.type is not TokenType.CODE for t in source_regions(content)
        ):
            continue
        parts.append(data[start:left].decode())
        parts.append(re.sub(r"[^\n]", " ", content))
        start = right
    return "".join(parts) + data[start:].decode() if parts else source


class CTokenizer:
    """Tokenizer for C/C++ source code"""

    # Keywords mapping
    KEYWORDS = {
        "struct": TokenType.STRUCT,
        "enum": TokenType.ENUM,
        "union": TokenType.UNION,
        "typedef": TokenType.TYPEDEF,
        "static": TokenType.STATIC,
        "extern": TokenType.EXTERN,
        "inline": TokenType.INLINE,
        "LOCAL_INLINE": TokenType.LOCAL_INLINE,
        "local_inline": TokenType.LOCAL_INLINE,
        "const": TokenType.CONST,
        "void": TokenType.VOID,
        "char": TokenType.CHAR,
        "int": TokenType.INT,
        "float": TokenType.FLOAT,
        "double": TokenType.DOUBLE,
        "long": TokenType.LONG,
        "short": TokenType.SHORT,
        "unsigned": TokenType.UNSIGNED,
        "signed": TokenType.SIGNED,
    }

    # Single character tokens
    SINGLE_CHAR_TOKENS = {
        "{": TokenType.LBRACE,
        "}": TokenType.RBRACE,
        "(": TokenType.LPAREN,
        ")": TokenType.RPAREN,
        "[": TokenType.LBRACKET,
        "]": TokenType.RBRACKET,
        ";": TokenType.SEMICOLON,
        ",": TokenType.COMMA,
        "=": TokenType.ASSIGN,
        "*": TokenType.ASTERISK,
        "&": TokenType.AMPERSAND,
    }

    KEYWORDS.update({"__inline": TokenType.INLINE, "__inline__": TokenType.INLINE})

    # Shared comment and literal patterns protect directive-like text in code.
    _scanner = re.compile(
        _PROTECTED + r"|(?P<WHITESPACE>[ \t\f\v]+|\\\n)"
        r"|(?P<NEWLINE>\n)"
        rf"|(?P<PREPROCESSOR>{_HASH}[ \t]*[a-zA-Z_]\w*(?:[^\n]*\\[ \t]*\n)*[^\n]*)"
        r"|(?P<IDENTIFIER>[a-zA-Z_]\w*)"
        r"|(?P<NUMBER>0[xX][\da-fA-F]+[uUlL]*|0[bB][01]+[uUlL]*|"
        r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[uUlLfF]*)"
        r"|(?P<ARROW>->)|(?P<UNKNOWN><<|>>|==|!=|>=|<=|&&|\|\||\.\.\.|.)"
    )
    _ignored = frozenset(
        {TokenType.WHITESPACE, TokenType.COMMENT, TokenType.NEWLINE, TokenType.EOF}
    )
    _kinds = dict(TokenType.__members__)

    def tokenize(self, content: str, *, compact: bool = False) -> list[Token]:
        """Retain physical positions. Compact mode skips trivia and function bodies."""
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        if compact and "{" in content:
            content = _mask_bodies(content)
        tokens = []
        line, line_start = 1, 0
        for match in self._scanner.finditer(content):
            group = match.lastgroup
            assert group is not None
            value = match[0]
            column = match.start() - line_start
            start_line = line
            if "\n" in value:
                line += value.count("\n")
                line_start = match.start() + value.rindex("\n") + 1
            kind = self._kinds[group]
            if compact and kind in self._ignored:
                continue
            if kind is TokenType.PREPROCESSOR:
                tokens.append(_directive_token(value, start_line, column))
                continue
            if kind is TokenType.IDENTIFIER:
                kind = self.KEYWORDS.get(value, kind)
            elif kind is TokenType.UNKNOWN:
                kind = self.SINGLE_CHAR_TOKENS.get(value, kind)
            tokens.append(Token(kind, value, start_line, column))
        if not compact:
            tokens.append(Token(TokenType.EOF, "", line, len(content) - line_start))
        return tokens

    def filter_tokens(
        self, tokens: list[Token], exclude_types: list[TokenType] | None = None
    ) -> list[Token]:
        exclude = self._ignored if exclude_types is None else set(exclude_types)
        return [t for t in tokens if t.type not in exclude]
