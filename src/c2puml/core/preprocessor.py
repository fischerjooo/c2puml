"""Select C declarations by build profile or scan legacy project guards."""

from __future__ import annotations

import logging
import operator
import re
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum

from ..literals import CHARACTER, LITERAL
from .parse_utils import SPLICE
from .parser_tokenizer import (
    CODE_WORDS,
    WRAPPED_RETURN,
    SourceError,
    Token,
    TokenType,
    check_block_comments,
    has_directive_marker,
    normalize_splice_spaces,
    source_regions,
)


class ConditionalError(SourceError):
    """Malformed or unsupported directive during explicit branch selection."""


_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_PLAIN_WORDS = re.compile(r"\w+")
_EXPRESSION = re.compile(
    r"defined\b(?:\s*\(\s*([A-Za-z_]\w*)\s*\)|\s+([A-Za-z_]\w*))"
    rf"|(?:u8|[LuU])?{CHARACTER}"
    r"|[A-Za-z_]\w*|[0-9]\w*|&&|\|\||==|!=|>=|<=|<<|>>|\+\+|--|\S"
)
_ESCAPES = {
    "\\" + key: ord(value)
    for key, value in zip("abfnrtv0'\"\\?", "\a\b\f\n\r\t\v\0'\"\\?")
}
_LITERAL = re.compile(
    r"(0[xX][a-fA-F0-9]+|0[bB][01]+|[0-9]+)"
    r"([uU](?:ll|LL|[lL])?|(?:ll|LL|[lL])[uU]?)?"
)
# Only the two-stage include idiom: STR(x) RAW(x), RAW(y) #y.
_STRINGIZER = re.compile(
    r"\(\s*([A-Za-z_]\w*)\s*\)\s*(?:#\s*\1|([A-Za-z_]\w*)\s*\(\s*\1\s*\))"
)
_IDENTITY = re.compile(r"\(\s*([A-Za-z_]\w*)\s*\)\s*\1")
_INCLUDE_CALL = re.compile(r"([A-Za-z_]\w*)\s*\(\s*([A-Za-z_]\w*)\s*\)")
_HEADER_PATH = re.compile(r"[A-Za-z0-9_./-]+")
_MAX_MACRO_DEPTH = 64
_SPECIFIER = (
    r"(?:const|volatile|restrict|extern|static|inline|__inline|__inline__|_Noreturn"
    r"|u?int(?:8|16|32|64)_t)"
)
_SPECIFIERS = re.compile(rf"{_SPECIFIER}(?:\s+{_SPECIFIER}){{0,2}}")
# Whole integer types only. Do not guess typedef names or combine partial types.
_INTEGER_TYPE = re.compile(
    r"(?:signed|unsigned|_Bool|(?:(?:signed|unsigned)\s+)?"
    r"(?:char|int|(?:short|long(?:\s+long)?)(?:\s+int)?))"
)
# C preprocessing evaluates integer expressions as intmax_t or uintmax_t.
_BITS = 64
_MASK = (1 << _BITS) - 1
_MAX_SIGNED = _MASK >> 1
_PRECEDENCE = {
    op: level
    for level, operators in enumerate(
        ("||", "&&", "|", "^", "&", "== !=", "< <= > >=", "<< >>", "+ -", "* / %"),
        start=1,
    )
    for op in operators.split()
}
_UNARY_PRECEDENCE = max(_PRECEDENCE.values()) + 1
_UNARY = {"+": operator.pos, "-": operator.neg, "~": operator.invert}
_ARITHMETIC = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "&": operator.and_,
    "|": operator.or_,
    "^": operator.xor,
}
_COMPARISON = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


@dataclass
class _Integer:
    """Track the type even in a skipped ?: arm, which affects the result type."""

    value: int
    unsigned: bool = False

    def __post_init__(self):
        self.value &= _MASK
        if not self.unsigned and self.value > _MAX_SIGNED:
            self.value -= 1 << _BITS


def _literal(word):
    match = _LITERAL.fullmatch(word)
    if not match:
        raise ConditionalError(f"invalid integer {word!r}")
    digits, suffix = match.groups("")
    # Bound conversion before passing potentially very long literals to int().
    if len(digits) > _BITS + 2:
        raise ConditionalError("integer literal exceeds 64 bits")
    base = 8 if digits.startswith("0") and digits.isdecimal() else 0
    try:
        value = int(digits, base)
    except ValueError as exc:
        raise ConditionalError(f"invalid integer {word!r}") from exc
    if value > _MASK:
        raise ConditionalError("integer literal exceeds 64 bits")
    return _Integer(value, "u" in suffix.lower() or value > _MAX_SIGNED)


def _expand(expression, macros):
    """Expand object-like macros as tokens, leaving C operator precedence intact."""
    remaining = 65536

    def expand(source, ancestors):
        nonlocal remaining
        for match in _EXPRESSION.finditer(source):
            # Also charge macro invocations that yield no tokens. A chain of
            # doubling substitutions can otherwise exhaust time in empty macros.
            if not remaining:
                raise ConditionalError("expanded condition exceeds 65536 tokens")
            remaining -= 1
            word = match[0]
            if match[1] or match[2]:
                yield _Integer(int((match[1] or match[2]) in macros))
            elif word.endswith("'"):
                # Assume ASCII execution characters. Reject target-dependent
                # prefixes, multi-character constants and other numeric escapes.
                value = word[1:-1]
                if word.startswith("'") and len(value) == 1 and value.isascii():
                    yield _Integer(ord(value))
                elif word.startswith("'") and value in _ESCAPES:
                    yield _Integer(_ESCAPES[value])
                else:
                    raise ConditionalError(f"unsupported character constant {word!r}")
            elif word == "defined":
                raise ConditionalError("expected an identifier after defined")
            elif _NAME.fullmatch(word):
                if word in ancestors or len(ancestors) >= _MAX_MACRO_DEPTH:
                    raise ConditionalError(
                        f"recursive or too deeply nested macro {word}"
                    )
                if macros.get(word) is None:
                    # Unknown names and uninvoked function-like macros evaluate to zero.
                    yield _Integer(0)
                else:
                    yield from expand(macros[word], (*ancestors, word))
            elif word[0].isdigit():
                yield _literal(word)
            else:
                yield word

    return expand(expression, ())


def _binary(op, left, right, active):
    a, b = left.value, right.value
    if op in ("&&", "||"):
        return _Integer(int(bool((a and b) if op == "&&" else (a or b))))
    if op in ("<<", ">>"):
        # Unlike the other arithmetic operators, only the left type matters.
        if not active:
            return _Integer(0, left.unsigned)
        if not 0 <= b < _BITS:
            raise ConditionalError(f"shift count {b} outside 0..{_BITS - 1}")
        return _Integer(a << b if op == "<<" else a >> b, left.unsigned)
    unsigned = left.unsigned or right.unsigned
    if unsigned:
        a, b = a & _MASK, b & _MASK
    if op in _COMPARISON:
        return _Integer(int(_COMPARISON[op](a, b)))
    if not active:
        return _Integer(0, unsigned)
    if op in ("/", "%"):
        if not b:
            raise ConditionalError(
                "division by zero" if op == "/" else "remainder by zero"
            )
        # C truncates toward zero. Avoid floats for exact 64-bit quotients.
        quotient = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            quotient = -quotient
        return _Integer(quotient if op == "/" else a - quotient * b, unsigned)
    return _Integer(_ARITHMETIC[op](a, b), unsigned)


def _evaluate(expression: str, macros: dict) -> bool:
    """Parse a C integer condition. Skipped operands still need valid syntax."""
    tokens = _expand(expression, macros)
    current = next(tokens, None)

    def advance():
        nonlocal current
        previous = current
        current = next(tokens, None)
        return previous

    def parse(active=True, minimum=1, depth=0):
        if depth > 256:
            raise ConditionalError("condition nesting exceeds 256 levels")
        token = advance()
        if isinstance(token, _Integer):
            value = token
        elif token == "(":
            value = parse(active, depth=depth + 1)
            if advance() != ")":
                raise ConditionalError("expected closing parenthesis")
        elif token == "!" or token in _UNARY:
            operand = parse(active, _UNARY_PRECEDENCE, depth + 1)
            if token == "!":
                value = _Integer(int(not operand.value))
            else:
                value = _Integer(_UNARY[token](operand.value), operand.unsigned)
        else:
            raise ConditionalError(f"expected integer, got {token!r}")

        while isinstance(current, str) and _PRECEDENCE.get(current, 0) >= minimum:
            op = advance()
            short_circuit = (op == "&&" and not value.value) or (
                op == "||" and value.value
            )
            right = parse(active and not short_circuit, _PRECEDENCE[op] + 1, depth + 1)
            value = _binary(op, value, right, active)

        if minimum == 1 and current == "?":
            advance()
            yes = parse(active and bool(value.value), depth=depth + 1)
            if advance() != ":":
                raise ConditionalError("expected ':' after '?' expression")
            no = parse(active and not value.value, depth=depth + 1)
            return _Integer(
                yes.value if value.value else no.value, yes.unsigned or no.unsigned
            )
        return value

    value = parse()
    if current is not None:
        if current == "(":
            raise ConditionalError("function-like macro calls are unsupported")
        raise ConditionalError(f"unsupported operator or extra token {current!r}")
    return bool(value.value)


class _MacroTable:
    """Macros and the conditions they determine within one translation unit."""

    def __init__(self, defines: dict[str, str | int | bool]) -> None:
        self._values: dict[str, str | None] = {}
        self._conditions: dict[str, bool] = {}
        self._candidates: set[str] = set()
        self._identities: set[str] = set()
        self._stringizers: dict[str, str] = {}
        self._has_specifiers = False
        for name, value in defines.items():
            if isinstance(value, str):
                self._define(name, value.strip())
            else:
                self._values[name] = str(int(value))

    def _define(self, name: str, value: str | None) -> None:
        self._values[name] = value
        # Empty export annotations disappear in explicit builds.
        # Calls like UINT8_C(1) cannot be a list of specifier names.
        if value is not None and (
            not value or (_NAME.match(value) and "(" not in value)
        ):
            self._candidates.add(name)
            if not self._has_specifiers and (
                not value
                or _SPECIFIERS.fullmatch(value)
                or _INTEGER_TYPE.fullmatch(value)
            ):
                self._has_specifiers = True
        else:
            self._candidates.discard(name)

    def condition(self, directive: str, body: str) -> bool:
        if directive.endswith("def"):
            if not _NAME.fullmatch(body):
                raise ConditionalError("expected a single macro name")
            return (body in self._values) != directive.endswith("ndef")
        # Generated headers often repeat a small set of feature guards.
        if body in self._conditions:
            return self._conditions[body]
        result = _evaluate(body, self._values)
        if len(self._conditions) < 128 and len(body) <= 1024:
            self._conditions[body] = result
        return result

    def _replacement(self, name: str) -> str | None:
        """Follow whole object-like aliases only, bounded even for cycles."""
        for _ in range(_MAX_MACRO_DEPTH):
            value = self._values.get(name)
            if value is None:
                return None
            name = value.strip()
            # Function-like macros end an object-like alias chain.
            if self._values.get(name) is None:
                return name
        return None

    def _specifiers(self, name: str, depth: int = 0) -> str | None:
        """Resolve at most three specifiers, including aliases within lists."""
        if depth >= _MAX_MACRO_DEPTH:
            return None
        value = self._values.get(name)
        if not value:
            return value
        if _INTEGER_TYPE.fullmatch(value):
            parts = value.split()
            if not any(part in self._values for part in parts):
                return " ".join(parts)
        words = value.split(None, 3)
        if not 1 <= len(words) <= 3:
            return None
        result: list[str] = []
        for word in words:
            if word in self._values:
                nested = self._specifiers(word, depth + 1)
                if not nested or _INTEGER_TYPE.fullmatch(nested):
                    # Empty annotations and integer types require a whole alias.
                    return nested if len(words) == 1 else None
                result.extend(nested.split())
            elif _SPECIFIERS.fullmatch(word):
                result.append(word)
            else:
                return None
            if len(result) > 3:
                return None
        if result.count("extern") + result.count("static") > 1:
            return None
        # Only fixed-width names can appear in a composed specifier list.
        if len(result) > 1 and sum(word.endswith("_t") for word in result) > 1:
            return None
        return " ".join(result)

    def expand_specifiers(self, source: str) -> str:
        """Expand simple return wrappers and declaration specifiers."""
        if self._identities:

            def unwrap(match: re.Match[str]) -> str:
                if match["wrapper"] not in self._identities:
                    return match[0]
                # Keep the function name at its original offset.
                return match["result"].rjust(len(match[0]) - 1) + " "

            source = WRAPPED_RETURN.sub(unwrap, source)
        if not self._has_specifiers:
            return source

        # Bound substring probes for large macro tables. A line splice can
        # hide a name, and any alias in the table may expand to a specifier.
        if (
            len(self._candidates) <= 16
            and ("\\" not in source or not re.search(SPLICE, source))
            and not any(name in source for name in self._candidates)
        ):
            return source

        # A code region cannot contain a directive that changes a definition.
        resolved: dict[str, str] = {}

        def replace(match: re.Match[str]) -> str:
            raw = match[0]
            if match.lastgroup:
                return raw
            # C joins continued identifiers before looking up macro names.
            word = re.sub(SPLICE, "", raw) if "\\" in raw else raw
            if word not in self._values:
                return raw
            if word not in resolved:
                replacement = self._specifiers(word)
                # Keep adjacent tokens separate when an annotation disappears.
                resolved[word] = word if replacement is None else replacement or " "
            if raw != word and resolved[word] != word:
                return resolved[word] + "\n" * raw.count("\n")
            return raw if raw != word else resolved[word]

        # Without comments, quotes or splices, CODE_WORDS reduces to word runs.
        # Keep numeric runs intact, including suffixes that look like macros.
        if not any(c in source for c in ("/", '"', "'", "\\")):
            return _PLAIN_WORDS.sub(replace, source)
        return CODE_WORDS.sub(replace, source)

    def _stringizer(self, name: str) -> str | None:
        return self._stringizers.get(self._replacement(name) or name)

    def _stringized_header(self, operand: str) -> str | None:
        call = _INCLUDE_CALL.fullmatch(operand)
        if not call:
            return None
        inner = self._stringizer(call[1])
        if not inner or self._stringizer(inner) != "#":
            return None
        # The outer call expands its argument before the inner # operator.
        # Reject partial substitutions, quoting and token manipulation.
        path = self._replacement(call[2])
        if not path or not _HEADER_PATH.fullmatch(path) or "//" in path:
            return None
        if any(word[0] in self._values for word in _NAME.finditer(path)):
            return None
        return f'"{path}"'

    def resolve_include(self, token: Token) -> Token:
        """Resolve only whole header names, using definitions at this include."""
        if token.value.startswith(('#include "', "#include <")):
            return token
        command = _directive(token)
        if not command:
            return token
        # A whole alias can itself name a two-stage stringification call.
        operand = self._replacement(command[1])
        if not operand or not operand.startswith(('"', "<")):
            operand = self._stringized_header(operand or command[1])
        if not operand:
            return token
        expanded = "#include " + operand
        if not _INCLUDE.fullmatch(expanded):
            return token
        # Unlike a direct <header>, angle tokens in a replacement list
        # undergo further expansion. Don't invent an edge for a partial name.
        if operand.startswith("<") and any(
            word[0] in self._values for word in _NAME.finditer(operand)
        ):
            return token
        return Token(TokenType.INCLUDE, expanded, token.line, token.column)

    def update(self, directive: str, body: str) -> str:
        """Apply an active #define or #undef and invalidate dependent guards."""
        identifier = _NAME.match(body)
        if not identifier:
            raise ConditionalError("missing macro name")
        name = identifier[0]
        rest = body[identifier.end() :]
        self._identities.discard(name)
        self._stringizers.pop(name, None)
        if directive == "undef":
            if rest.strip():
                raise ConditionalError("expected a single macro name")
            self._values.pop(name, None)
            self._candidates.discard(name)
        else:
            value = None if rest.startswith("(") else rest.strip()
            self._define(name, value)
            if value is None and _IDENTITY.fullmatch(rest):
                self._identities.add(name)
            elif (
                value is None
                and (match := _STRINGIZER.fullmatch(rest))
                and match[1] != match[2]
            ):
                self._stringizers[name] = match[2] or "#"
        self._conditions.clear()
        return name


@dataclass
class _Branch:
    line: int
    parent_active: bool
    taken: bool
    saw_else: bool = False


class PreprocessorDirective(Enum):
    """Types of preprocessor directives."""

    IF = "if"
    ELIF = "elif"
    ELIFDEF = "elifdef"
    ELIFNDEF = "elifndef"
    ELSE = "else"
    ENDIF = "endif"
    IFDEF = "ifdef"
    IFNDEF = "ifndef"
    DEFINE = "define"
    UNDEF = "undef"


@dataclass
class PreprocessorBlock:
    """Represents a preprocessor conditional block."""

    directive: PreprocessorDirective
    condition: str
    start_token: int
    end_token: int
    is_active: bool
    children: list[PreprocessorBlock]
    parent: PreprocessorBlock | None = None


class PreprocessorEvaluator:
    """Compatibility mode without a build profile.

    Select a top-level branch, but keep alternatives inside visible header
    guards. Use explicit defines to select individual nested branches too.
    """

    def __init__(self, macros: dict[str, str] | None = None) -> None:
        self.macro_values = dict(macros or {})
        self.defined_macros = set(self.macro_values)
        self._undefined: set[str] = set()

    def add_define(self, name: str, value: str = ""):
        self._undefined.discard(name)
        self.defined_macros.add(name)
        self.macro_values[name] = value

    def add_undef(self, name: str):
        self._undefined.add(name)
        self.defined_macros.discard(name)
        self.macro_values.pop(name, None)

    def is_defined(self, name: str) -> bool:
        return name in self.defined_macros

    def get_macro_value(self, name: str) -> str:
        return self.macro_values.get(name, "")

    def evaluate_condition(self, condition: str) -> bool:
        condition = condition.strip()
        if _NAME.fullmatch(condition) and not self.is_defined(condition):
            return condition not in self._undefined and condition.lower() not in (
                "false",
                "no",
            )
        try:
            return _evaluate(condition, self.macro_values)
        except ConditionalError:
            # Unknown or unsupported guards stay visible without a build profile.
            return True

    def parse_preprocessor_blocks(self, tokens: list[Token]) -> list[PreprocessorBlock]:
        """Group sibling arms without letting nested guards choose their parent."""
        blocks: list[PreprocessorBlock] = []
        stack: list[tuple[PreprocessorBlock, bool]] = []
        for i, token in enumerate(tokens):
            if token.type not in (TokenType.PREPROCESSOR, TokenType.DEFINE):
                continue
            command = _directive(token)
            if not command:
                continue
            op, body = command
            parent = stack[-1][0] if stack else None
            if op in ("if", "ifdef", "ifndef"):
                taken = False
            elif stack and op in ("elif", "elifdef", "elifndef", "else"):
                previous, taken = stack.pop()
                previous.end_token = i - 1
                parent = previous.parent
            else:
                if stack and op == "endif":
                    stack.pop()[0].end_token = i
                elif parent is None or parent.is_active:
                    if op == "define":
                        self._record_define(body)
                    elif op == "undef":
                        self.add_undef(body)
                continue

            active = not taken and (parent is None or parent.is_active)
            if active and op.endswith("def"):
                active = self.is_defined(body) != op.endswith("ndef")
            elif active and op != "else":
                active = self.evaluate_condition(body)
            block = PreprocessorBlock(
                PreprocessorDirective(op), body, i, -1, active, [], parent
            )
            (parent.children if parent else blocks).append(block)
            stack.append((block, taken or active))
        return blocks

    def _record_define(self, body):
        name = _NAME.match(body)
        if name:
            self.add_define(name[0], body[name.end() :].strip())

    def filter_tokens(self, tokens: list[Token]) -> list[Token]:
        # Each top-level region is disjoint. Skip it once instead of looking
        # through all conditional blocks for every token.
        skip = {
            block.start_token: block.end_token + 1
            for block in self.parse_preprocessor_blocks(tokens)
            if not block.is_active and block.end_token >= 0
        }
        output = []
        i = 0
        while i < len(tokens):
            if i in skip:
                i = skip[i]
                continue
            if tokens[i].type != TokenType.PREPROCESSOR:
                output.append(tokens[i])
            i += 1
        return output


_INCLUDE = re.compile(
    r'#include\s*(?:/\*(?:[^*]|\*(?!/))*\*/\s*)*(?:"([^"]+)"|<([^>]+)>)'
)
_COMMENTS = re.compile(rf"({LITERAL})|/\*.*?\*/|//.*")
_COMMAND = re.compile(r"#\s*(\w+)(.*)")


def _directive(token):
    # Token values retain continued lines for display. In expressions C splices
    # them before recognizing comments, including a continued // comment.
    text = token.value.replace("\n", "")
    command = _COMMAND.match(
        _COMMENTS.sub(lambda m: m[1] or " ", text) if "/" in text else text
    )
    return (command[1], command[2].strip()) if command else None


# Folder parsing returns these small notices alongside each file. Direct
# parsing has no collector and reports to the caller immediately.
_MAX_INCLUDE_WARNINGS = 50
ParseWarning = tuple[str, int, str]
parse_warnings: ContextVar[list[ParseWarning] | None] = ContextVar(
    "parse_warnings", default=None
)


def report_warning(filename: str, line: int, message: str) -> None:
    notices = parse_warnings.get()
    if notices is None:
        log_parse_warning(filename, line, message)
    else:
        notices.append((filename, line, message))


def log_parse_warning(filename: str, line: int, message: str) -> None:
    logging.getLogger(__name__).warning(
        "%s:%d: %s",
        filename,
        line,
        message,
        extra={"c2puml_location": (filename, line)},
    )


class PreprocessorManager:
    """Choose compatibility scanning or source-order conditional evaluation."""

    def __init__(self):
        self.evaluator = PreprocessorEvaluator()

    def prepare(
        self,
        source: str,
        defines: dict[str, str | int | bool] | None = None,
        *,
        include_order: list[str] | None = None,
        quoted: dict[str, int] | None = None,
        filename: str = "<source>",
    ) -> tuple[str, set[str], list[str]]:
        """Select active text, includes and macros before parsing any declarations."""
        source = source.replace("\r\n", "\n").replace("\r", "\n")
        if (nul := source.find("\0")) != -1:
            line = source.count("\n", 0, nul) + 1
            raise SourceError(
                f"{filename}: line {line}: NUL character in C source. "
                "Check the file encoding or save as UTF-8."
            )
        check_block_comments(source, filename)
        if not has_directive_marker(source):
            source = normalize_splice_spaces(source)
            if defines:
                source = _MacroTable(defines).expand_specifiers(source)
            return source, set(), []
        regions = source_regions(source)
        includes: set[str] = set()
        macros: dict[str, None] = {}
        parts = []
        line = 1
        skipped = 0
        for region in self.process_file(regions, defines):
            if region.type is TokenType.CODE:
                # Restore physical line numbers across excluded text for diagnostics.
                parts.append("\n" * (region.line - line))
                parts.append(region.value)
                line = region.line + region.value.count("\n")
            elif region.type is TokenType.INCLUDE:
                match = _INCLUDE.match(region.value.replace("\n", ""))
                if match:
                    path = match[1] or match[2]
                    if quoted is not None and match[1]:
                        quoted.setdefault(path, region.line)
                    if include_order is not None and path not in includes:
                        include_order.append(path)
                    includes.add(path)
                elif defines is not None:
                    # Only explicit builds select active nested branches.
                    skipped += 1
                    if skipped > _MAX_INCLUDE_WARNINGS + 1:
                        continue
                    message = (
                        f"Skipped {region.value[:160]!r} (cannot determine header name). "
                        "Check defines or use a literal include path."
                        if skipped <= _MAX_INCLUDE_WARNINGS
                        else "Further skipped includes in this file suppressed."
                    )
                    report_warning(filename, region.line, message)
            elif region.type is TokenType.DEFINE:
                macros[region.value.strip()] = None
        parts.append("\n" * (source.count("\n") + 1 - line))
        return "".join(parts), includes, list(macros)

    @staticmethod
    def process_conditional(
        tokens: list[Token], defines: dict[str, str | int | bool]
    ) -> list[Token]:
        """Resolve branches in source order using a fresh macro table for each file."""
        macros = _MacroTable(defines)
        active = True
        stack: list[_Branch] = []
        output: list[Token | None] = []
        definitions: dict[str, int] = {}
        for token in tokens:
            if token.type not in (TokenType.PREPROCESSOR, TokenType.DEFINE):
                if active:
                    if token.type is TokenType.INCLUDE:
                        token = macros.resolve_include(token)
                    elif token.type is TokenType.CODE:
                        text = macros.expand_specifiers(token.value)
                        if text is not token.value:
                            token = Token(token.type, text, token.line, token.column)
                    output.append(token)
                continue

            command = _directive(token)
            if not command:
                continue
            directive, body = command
            if active and directive == "error":
                message = (
                    f"line {token.line}: #error {body or 'active error directive'}"
                )
                if stack and any(
                    t is not None and t.type is TokenType.INCLUDE for t in output
                ):
                    message += " (Check defines for this build. Includes do not import macros.)"
                raise ConditionalError(message)
            try:
                if directive in ("if", "ifdef", "ifndef"):
                    selected = active and macros.condition(directive, body)
                    stack.append(_Branch(token.line, active, selected))
                    active = selected
                elif directive in ("elif", "elifdef", "elifndef", "else", "endif"):
                    if not stack:
                        raise ConditionalError("missing opening #if")
                    if directive in ("else", "endif") and body:
                        raise ConditionalError("unexpected text after directive")
                    branch = stack[-1]
                    if directive == "endif":
                        active = stack.pop().parent_active
                        continue
                    if branch.saw_else:
                        raise ConditionalError("branch after #else")
                    branch.saw_else = directive == "else"
                    active = (
                        branch.parent_active
                        and not branch.taken
                        and (branch.saw_else or macros.condition(directive, body))
                    )
                    branch.taken |= active
                elif active and directive in ("define", "undef"):
                    name = macros.update(directive, body)
                    if name in definitions:
                        output[definitions.pop(name)] = None
                    if directive == "define":
                        definitions[name] = len(output)
                        output.append(token)
            except (ConditionalError, RecursionError) as exc:
                raise ConditionalError(
                    f"line {token.line}: {token.value}: {exc}"
                ) from exc

        if stack:
            raise ConditionalError(f"line {stack[-1].line}: missing #endif")
        return [token for token in output if token is not None]

    def process_file(
        self, tokens: list[Token], defines: dict[str, str | int | bool] | None = None
    ) -> list[Token]:
        """Process a file's tokens through the preprocessor."""
        if defines is not None:
            return self.process_conditional(tokens, defines)

        # A file containing only includes and definitions needs no guard table.
        if not any(token.type is TokenType.PREPROCESSOR for token in tokens):
            return tokens.copy()
        # Legacy macro changes apply only to the current translation unit.
        return PreprocessorEvaluator(self.evaluator.macro_values).filter_tokens(tokens)

    def add_defines_from_content(self, tokens: list[Token]):
        """Read definitions from older token streams with generic directives."""
        for token in tokens:
            if token.type == TokenType.PREPROCESSOR and token.value.startswith(
                "#define"
            ):
                self.evaluator._record_define(token.value[7:].strip())
