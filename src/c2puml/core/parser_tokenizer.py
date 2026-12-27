"""C lexical analysis and file-scope declarators shared by every model stage."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum

from ..models import Field, Function
from .parse_utils import (
    clean_value_string,
    collect_array_dimensions_from_tokens,
    fix_array_bracket_spacing,
    fix_pointer_spacing,
    join_type_with_dims,
    matching_delimiter,
    normalize_dim_value,
)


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

    # Consume comments, literals and continued directives as whole tokens so
    # their contents never leak into a later declaration.
    _scanner = re.compile(
        r"(?P<WHITESPACE>[ \t\f\v]+|\\\r?\n)"
        r"|(?P<NEWLINE>\r?\n)"
        r"|(?P<COMMENT>//(?:[^\n]*\\\n)*[^\n]*|/\*[\s\S]*?(?:\*/|\Z))"
        r"|(?P<PREPROCESSOR>\#[ \t]*[a-zA-Z_]\w*(?:[^\n]*\\[ \t]*\n)*[^\n]*)"
        r'|(?P<STRING>(?:u8|[LuU])?"(?:[^"\\\n]|\\[\s\S])*"?)'
        r"|(?P<CHAR_LITERAL>(?:u8|[LuU])?'(?:[^'\\\n]|\\[\s\S])*'?)"
        r"|(?P<IDENTIFIER>[a-zA-Z_]\w*)"
        r"|(?P<NUMBER>0[xX][\da-fA-F]+[uUlL]*|0[bB][01]+[uUlL]*|"
        r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[uUlLfF]*)"
        r"|(?P<ARROW>->)|(?P<UNKNOWN><<|>>|==|!=|>=|<=|&&|\|\||\.\.\.|.)"
    )
    _ignored = frozenset(
        {TokenType.WHITESPACE, TokenType.COMMENT, TokenType.NEWLINE, TokenType.EOF}
    )

    _kinds = dict(TokenType.__members__)
    _body_marker = re.compile(r"""[{}#"']|/[/*]""")

    def _body_boundary(self, content: str, position: int) -> int:
        """Find the closing brace or the first directive that requires full scanning."""
        depth = 1
        while marker := self._body_marker.search(content, position):
            char = marker[0]
            position = marker.end()
            if char == "#":
                return marker.start()
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if not depth:
                    return marker.start()
            else:
                # Comments and literals may contain any number of braces.
                literal = self._scanner.match(content, marker.start())
                assert literal is not None  # The scanner includes a catch-all.
                position = literal.end()
        return len(content)

    def tokenize(self, content: str, *, compact: bool = False) -> list[Token]:
        """Retain physical positions. Compact mode skips trivia and function bodies."""
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        tokens: list[Token] = []
        line, line_start = 1, 0
        scanned_until = 0
        initializer = False
        matches = self._scanner.finditer(content)
        while match := next(matches, None):
            group = match.lastgroup
            assert group is not None  # Every scanner alternative is named.
            value = match[0]
            column = match.start() - line_start
            start_line = line
            if "\n" in value:
                line += value.count("\n")
                line_start = match.start() + value.rindex("\n") + 1
            if compact and group in ("COMMENT", "NEWLINE", "WHITESPACE"):
                continue
            kind = self._kinds[group]
            if group == "IDENTIFIER":
                kind = self.KEYWORDS.get(value, kind)
            elif group == "UNKNOWN":
                kind = self.SINGLE_CHAR_TOKENS.get(value, kind)
                # A macro such as LIT(T){...} can introduce a compound literal.
                if value in ("=", ";"):
                    initializer = value == "="
                # Never rescan nested blocks in an unfinished or conditional body.
                if (
                    compact
                    and value == "{"
                    and not initializer
                    and match.start() >= scanned_until
                    and _function_prefix(tokens)
                ):
                    end = scanned_until = self._body_boundary(content, match.end())
                    if end < len(content) and content[end] == "}":
                        newlines = content.count("\n", match.end(), end)
                        if newlines:
                            line += newlines
                            line_start = content.rfind("\n", match.end(), end) + 1
                        matches = self._scanner.finditer(content, end)
            elif group == "PREPROCESSOR":
                value = "#" + re.sub(r"\\[ \t]*\n", "\n", value[1:].lstrip())
                if re.match(r"#include\b", value):
                    kind = TokenType.INCLUDE
                elif re.match(r"#define\b", value):
                    kind = TokenType.DEFINE
            tokens.append(Token(kind, value, start_line, column))
        if not compact:
            tokens.append(Token(TokenType.EOF, "", line, len(content) - line_start))
        return tokens

    def filter_tokens(
        self, tokens: list[Token], exclude_types: list[TokenType] | None = None
    ) -> list[Token]:
        exclude = self._ignored if exclude_types is None else set(exclude_types)
        return [t for t in tokens if t.type not in exclude]


_INLINE = {
    word
    for word, kind in CTokenizer.KEYWORDS.items()
    if kind in (TokenType.INLINE, TokenType.LOCAL_INLINE)
}
_RECORDS = {TokenType.STRUCT, TokenType.UNION, TokenType.ENUM}
_DIRECTIVES = (TokenType.INCLUDE, TokenType.DEFINE, TokenType.PREPROCESSOR)
_ATTRIBUTES = {
    "__attribute__",
    "__attribute",
    "__declspec",
    "_Alignas",
    "alignas",
    "_Pragma",
    "__asm__",
    "__asm",
}
_QUALIFIERS = {"const", "volatile", "restrict", "__restrict", "__restrict__", "_Atomic"}
_MODIFIERS = (
    _QUALIFIERS | _INLINE | {"static", "extern", "register", "auto", "_Noreturn"}
)


def _function_prefix(tokens):
    """Only skip bodies after a direct function name, never a cast or attribute."""
    if not tokens or tokens[-1].value != ")":
        return False
    depth = 1
    for i in range(len(tokens) - 2, 1, -1):
        value = tokens[i].value
        if value in (";", "{", "}"):
            break
        if value == ")":
            depth += 1
        elif value == "(":
            depth -= 1
            if depth == 0:
                name = tokens[i - 1]
                return (
                    name.type == TokenType.IDENTIFIER and name.value not in _ATTRIBUTES
                )
    return False


def declaration_tokens(tokens):
    """Remove compiler annotations and directives before identifying C symbols."""
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if token.value == "__extension__" or token.type in _DIRECTIVES:
            continue
        if i < len(tokens):
            annotation = token.value in _ATTRIBUTES and tokens[i].value == "("
            attribute = token.value == "[" and tokens[i].value == "["
            if annotation or attribute:
                end = matching_delimiter(tokens, i if annotation else i - 1)
                # Avoid rescanning every nested opener in a truncated declaration.
                if end is None:
                    return
                i = end + 1
                continue
        yield token


def _text(tokens):
    return " ".join(t.value for t in tokens).strip()


def extract_token_range(tokens: list[Token], start: int, end: int) -> str:
    """Extract text from an inclusive token range."""
    if start < 0 or end >= len(tokens) or start > end:
        return ""
    return _text(
        t for t in tokens[start : end + 1] if t.type not in CTokenizer._ignored
    )


def split_top_level(tokens, delimiter):
    """Split outside array dimensions, calls and initializers."""
    start = depth = 0
    for i, token in enumerate(tokens):
        if token.value in ("(", "[", "{"):
            depth += 1
        elif token.value in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and token.value == delimiter:
            yield tokens[start:i]
            start = i + 1
    if start < len(tokens):
        yield tokens[start:]


def _signature(tokens):
    return re.sub(r" *(\(|\)) *", r"\1", _text(tokens))


def _named_type(text, at):
    return Token(TokenType.IDENTIFIER, text, at.line, at.column)


def _collapse_type_macro(tokens):
    """Keep FUNC(T, SECTION) or typeof(x) as one specifier, without executing it."""
    for i, token in enumerate(tokens):
        if token.value in _MODIFIERS and token.value != "_Atomic":
            continue
        if (
            token.type == TokenType.IDENTIFIER
            and i + 1 < len(tokens)
            and tokens[i + 1].value == "("
        ):
            end = matching_delimiter(tokens, i + 1)
            if (
                end is not None
                and end + 1 < len(tokens)
                and tokens[i + 2].value != "*"
                and tokens[end + 1].value != "("
            ):
                text = (
                    token.value
                    + "("
                    + _text(tokens[i + 2 : end]).replace(" ,", ",")
                    + ")"
                )
                return [*tokens[:i], _named_type(text, token), *tokens[end + 1 :]]
        break
    return tokens


def _declaration_head(part, shared, parameter_types):
    """Separate initialization or width and locate the first declarator suffix."""
    decl = shared + part if shared else part
    value = bit_width = None
    for i, token in enumerate(decl):
        if token.value == "=":
            value = clean_value_string(_text(decl[i + 1 :]))
            decl = decl[:i]
            break
        if token.value == ":" and not any(t.value in ("[", "(") for t in decl[:i]):
            bit_width = _text(decl[i + 1 :])
            decl = decl[:i]
            break
    if not shared:
        decl = _collapse_type_macro(decl)
    end = 0
    while end < len(decl) and decl[end].value not in ("[", "("):
        end += 1
    # In int (reset)(void) the parentheses prevent macro expansion. Leave
    # ordinary parameter lists such as int reset(Handle) untouched.
    if (
        0 < end < len(decl) - 2
        and decl[end].value == "("
        and decl[end + 1].type == TokenType.IDENTIFIER
        and decl[end + 2].value == ")"
        # In a parameter list, int (T) is an abstract function type if T is a typedef.
        and (parameter_types is None or decl[end + 1].value not in parameter_types)
        and (
            decl[end - 1].type != TokenType.IDENTIFIER
            or (end + 3 < len(decl) and decl[end + 3].value in ("(", "["))
        )
    ):
        decl = [*decl[:end], decl[end + 1], *decl[end + 3 :]]
        end += 1
    return decl, end, value, bit_width


def _declarators(tokens, *, parameter_types=None, typedef=False):
    """Yield (field, parameter tokens) for each declarator sharing a base type.

    A parameter token list (including an empty one) marks a function. Pointers
    to functions instead belong to objects, fields or aliases.
    """
    shared = []
    parameter = parameter_types is not None
    parts = (tokens,) if parameter else split_top_level(tokens, ",")
    for part in parts:
        if not part:
            continue
        decl, end, value, bit_width = _declaration_head(part, shared, parameter_types)
        if not end:
            continue
        paren = end < len(decl) and decl[end].value == "("
        pointer = paren and end + 1 < len(decl) and decl[end + 1].value in ("*", "(")
        if pointer:
            index = end + 1
            while index < len(decl) and (
                decl[index].value in ("(", "*") or decl[index].value in _QUALIFIERS
            ):
                index += 1
            base = decl[:end]
        else:
            index, base = end - 1, decl[: end - 1]
        if (
            not base
            or index >= len(decl)
            or decl[index].type != TokenType.IDENTIFIER
            or base[-1].type in _RECORDS
            or decl[index].value in _QUALIFIERS
            or ((parameter or bit_width) and all(t.value in _MODIFIERS for t in base))
        ):
            # Unnamed padding may precede the first named bit-field.
            if bit_width and not shared:
                shared = decl
            continue
        name = decl[index].value
        if not shared and len(part) < len(tokens):
            shared = base[
                : next((i for i, t in enumerate(base) if t.value == "*"), len(base))
            ]
        params = None
        if typedef and end < len(decl):
            field_type = (
                _signature(decl) if paren else fix_array_bracket_spacing(_text(decl))
            )
        elif index + 1 < len(decl) and decl[index + 1].value == "(":
            close = matching_delimiter(decl, index + 1)
            if close is None:
                continue
            params = decl[index + 2 : close]
            field_type = (
                _text(decl[:index] + decl[close + 1 :]) if pointer else _text(base)
            )
        elif pointer:
            type_tokens = decl if parameter else decl[:index] + decl[index + 1 :]
            field_type = fix_array_bracket_spacing(_text(type_tokens))
        elif end == len(decl):
            field_type = _text(base)
        else:
            dims, _ = collect_array_dimensions_from_tokens(decl, end)
            field_type = join_type_with_dims(
                _text(base), [normalize_dim_value(d) for d in dims]
            )
        yield Field(name, field_type, value=value, bit_width=bit_width), params


def parse_declaration(
    tokens: list[Token], *, parameter=False, typedef=False
) -> list[Field]:
    """Parse objects or members from a single declaration."""
    return [
        field
        for field, params in _declarators(
            tokens, parameter_types=() if parameter else None, typedef=typedef
        )
        if params is None
    ]


def _parameters(tokens, typedefs):
    if not tokens or (len(tokens) == 1 and tokens[0].value == "void"):
        return []
    parameters = []
    for part in split_top_level(tokens, ","):
        if not part:
            continue
        if part[0].value == "...":
            parameters.append(Field("...", "..."))
            continue
        parsed = next(_declarators(part, parameter_types=typedefs), None)
        if parsed is None:
            field = Field("unnamed", fix_array_bracket_spacing(_text(part)))
        else:
            field, signature = parsed
            if signature is not None:
                # A function parameter declared as T cb(args) decays to T (*cb)(args).
                field.type += f" ( * {field.name} ) ( {_text(signature)} )"
        if "* *" in field.type:
            field.type = fix_pointer_spacing(field.type)
        parameters.append(field)
    return parameters


def _record_keyword(tokens, opening):
    """Look immediately left of a body for a struct, union or enum specifier."""
    i = opening - 1
    if i >= 0 and tokens[i].type == TokenType.IDENTIFIER:
        i -= 1
    return i if i >= 0 and tokens[i].type in _RECORDS else None


def _primary_typedef(tail, tag):
    """Prefer a direct alias, or a callback name for its anonymous return record."""
    for part in split_top_level(tail, ","):
        if len(part) == 1 and part[0].type == TokenType.IDENTIFIER:
            return part[0].value
    if not tag and len(tail) > 2 and tail[0].value == "(" and tail[1].value == "*":
        for t in tail:
            if t.type == TokenType.IDENTIFIER and t.value not in _QUALIFIERS:
                return t.value
    return ""


@dataclass
class Record:
    kind: TokenType
    name: str
    tag: str
    start: int
    end: int


class StructureFinder:
    """Index complete file-scope declarations once, skipping all function bodies."""

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.records: list[Record] = []
        self.globals: list[Field] = []
        self.aliases: list[Field] = []
        self._typedefs: set[str] = set()
        self.functions: list[Function] = []
        self._locations: list[tuple[int, int]] = []
        self._anonymous: defaultdict[TokenType, int] = defaultdict(int)
        self._scan()

    def _scan(self):
        tokens = self.tokens
        start = i = 0
        record = None
        initializer = False
        while i < len(tokens):
            token = tokens[i]
            if token.value in ("(", "["):
                end = matching_delimiter(tokens, i)
                if end is None:
                    break
                i = end + 1
                continue
            if token.value == "=":
                initializer = True
            if token.value == "{":
                if (
                    i == start + 2
                    and tokens[start].value == "extern"
                    and tokens[i - 1].value == '"C"'
                ):
                    i = start = i + 1
                    continue
                close = matching_delimiter(tokens, i)
                if close is None:
                    break
                keyword = _record_keyword(tokens, i)
                if keyword is not None:
                    record = (keyword, i, close)
                elif not initializer:
                    self._parse(start, i, close, record)
                    start = close + 1
                    record = None
                i = close + 1
                continue
            if token.value in (";", "}"):
                if token.value == ";" and start != i:
                    self._parse(start, i, i, record)
                start, record, initializer = i + 1, None, False
            i += 1

    def _record(self, first, stop, record, typedef):
        """Assign a model name and reuse the ordinary declarator parser for the tail."""
        keyword, opening, close = record
        token = self.tokens[keyword]
        tag = self.tokens[opening - 1].value if opening == keyword + 2 else ""
        tail = self.tokens[close + 1 : stop]
        primary = _primary_typedef(tail, tag) if typedef else ""
        if primary:
            self._typedefs.add(primary)
        name = primary or tag
        if not name:
            self._anonymous[token.type] += 1
            count = self._anonymous[token.type]
            suffix = "" if count == 1 else f"_{count}"
            name = f"__anonymous_{token.value}{suffix}__"
        self.records.append(
            Record(token.type, name, tag if typedef else "", keyword, close)
        )
        if not tail:
            return [], primary
        specifier = (
            self.tokens[keyword:opening]
            if tag and not primary
            else [_named_type(name, token)]
        )
        return [*self.tokens[first:keyword], *specifier, *tail], primary

    def _parse(self, start, stop, end, record):
        typedef = self.tokens[start].type == TokenType.TYPEDEF
        first = start + int(typedef)
        if record:
            declaration, primary = self._record(first, stop, record, typedef)
        else:
            declaration, primary = self.tokens[first:stop], ""
        for field, params in _declarators(declaration, typedef=typedef):
            if typedef:
                self._typedefs.add(field.name)
                if field.name != primary:
                    self.aliases.append(field)
            elif params is not None:
                modifiers = field.type.split()
                self.functions.append(
                    Function(
                        field.name,
                        field.type,
                        _parameters(params, self._typedefs),
                        is_static="static" in modifiers,
                        is_declaration=stop == end,
                        is_inline=not _INLINE.isdisjoint(modifiers),
                    )
                )
                self._locations.append((start, end))
            elif stop == end:
                self.globals.append(field)

    def _records(self, kind):
        return [(r.start, r.end, r.name) for r in self.records if r.kind == kind]

    def find_structs(self) -> list[tuple[int, int, str]]:
        return self._records(TokenType.STRUCT)

    def find_enums(self) -> list[tuple[int, int, str]]:
        return self._records(TokenType.ENUM)

    def find_unions(self) -> list[tuple[int, int, str]]:
        return self._records(TokenType.UNION)

    def find_functions(self) -> list[tuple[int, int, str, str, bool, bool]]:
        return [
            (start, end, f.name, f.return_type, f.is_declaration, f.is_inline)
            for (start, end), f in zip(self._locations, self.functions)
        ]


def find_struct_fields(tokens, struct_start, struct_end):
    """Keep the original name/type pair interface for callers."""
    return [
        (f.name, f.type) for f in find_struct_members(tokens, struct_start, struct_end)
    ]


def _body(tokens, start, end):
    opening = next(
        (i for i in range(start, min(end, len(tokens))) if tokens[i].value == "{"), None
    )
    if opening is None:
        return []
    close = matching_delimiter(tokens, opening)
    if close is None:
        return []
    return [t for t in tokens[opening + 1 : close] if t.type not in CTokenizer._ignored]


def find_struct_members(tokens, struct_start, struct_end, *, nested=None):
    """Keep nested definitions intact until the parent record name is known."""
    fields = []
    for part in split_top_level(_body(tokens, struct_start, struct_end), ";"):
        opening = next((i for i, t in enumerate(part) if t.value == "{"), None)
        keyword = _record_keyword(part, opening) if opening is not None else None
        if keyword is None or any(t.value == "(" for t in part[:keyword]):
            fields.extend(parse_declaration(part))
            continue
        close = matching_delimiter(part, opening)
        if close is None:
            continue
        token = part[keyword]
        tail = part[close + 1 :]
        marker = _named_type(token.value, token)
        if not tail:
            tail = [_named_type("anonymous_" + token.value, token)]
        members = parse_declaration([marker, *tail])
        if not members:
            continue
        # A single inline definition can declare several objects sharing the type.
        name = (
            _text(part[keyword : close + 1])
            if nested is None
            else nested(part, keyword, opening, close, members[0].name)
        )
        specifier = _text([*part[:keyword], _named_type(name, token)])
        for member in members:
            member.type = specifier + member.type[len(token.value) :]
        fields.extend(members)
    return fields


def find_enum_values(tokens, enum_start, enum_end):
    """Extract individual enumerators without splitting argument lists."""
    return [
        _text(t) for t in split_top_level(_body(tokens, enum_start, enum_end), ",") if t
    ]
