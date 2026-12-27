#!/usr/bin/env python3
"""
Tokenizer module for C to PlantUML converter - Helper library for tokenizing C/C++ code
"""

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple

from ..models import Field
from .parse_utils import (
    clean_value_string,
    collect_array_dimensions_from_tokens,
    fix_array_bracket_spacing,
    join_type_with_dims,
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

    # Two character tokens
    TWO_CHAR_TOKENS = {
        "->": TokenType.ARROW,
    }

    def __init__(self):
        self.logger = logging.getLogger(__name__)

        # Compiled regex patterns for efficiency
        self.patterns = {
            "identifier": re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*"),
            "number": re.compile(
                r"0[xX][0-9a-fA-F]+[uUlL]*|0[bB][01]+[uUlL]*|0[0-7]+[uUlL]*|"
                r"\d+\.\d*([eE][+-]?\d+)?[fFlL]*|\d+[eE][+-]?\d+[fFlL]*|\d+[uUlLfF]*"
            ),
            "string": re.compile(r'"([^"\\]|\\.)*"'),
            "char": re.compile(r"'([^'\\]|\\.)'"),
            "comment_single": re.compile(r"//.*"),
            "comment_multi": re.compile(r"/\*.*?\*/", re.DOTALL),
            "preprocessor": re.compile(
                r"#\s*(include|define|undef|ifdef|ifndef|if|endif|elif|elifdef|elifndef|else|pragma|error|warning)\b.*"
            ),
            "whitespace": re.compile(r"[ \t]+"),
            "newline": re.compile(r"\n"),
        }

    def tokenize(self, content: str) -> List[Token]:
        """Tokenize C/C++ source code content"""
        tokens = []
        lines = content.splitlines()
        total_lines = len(lines)
        pending = None
        fragments = []

        for line_num, line in enumerate(lines, start=1):
            offset = 0
            if pending is not None:
                # A line can close one comment or string and open another.
                # Resume at the original column to keep source positions intact.
                if pending.type == TokenType.COMMENT:
                    end = line.find("*/")
                    offset = len(line) if end < 0 else end + 2
                else:
                    end = 0
                    while end < len(line) and line[end] != '"':
                        end += 2 if line[end] == "\\" else 1
                    if end >= len(line):
                        end = -1
                    offset = len(line) if end < 0 else end + 1
                fragments.append(line[:offset])
                if end >= 0:
                    pending.value = "\n".join(fragments)
                    pending = None
                    fragments.clear()

            if offset < len(line):
                line_tokens = self._tokenize_line(line, line_num, offset)
                tokens.extend(line_tokens)
                last = line_tokens[-1]
                if (
                    last.type == TokenType.STRING and not last.value.endswith('"')
                ) or (
                    last.type == TokenType.COMMENT
                    and last.value.startswith("/*")
                    and not last.value.endswith("*/")
                ):
                    pending = last
                    fragments.append(last.value)
            if line_num < total_lines:
                tokens.append(Token(TokenType.NEWLINE, "\n", line_num, len(line)))

        if pending is not None:
            pending.value = "\n".join(fragments)

        # Post-process tokens to merge multi-line macros
        tokens = self._merge_multiline_macros(tokens, lines)

        tokens.append(
            Token(TokenType.EOF, "", total_lines, len(lines[-1]) if lines else 0)
        )

        return tokens

    def _tokenize_line(self, line: str, line_num: int, pos: int = 0) -> List[Token]:
        """Tokenize a single line of code"""
        tokens = []

        while pos < len(line):
            # Skip whitespace but track it
            if match := self.patterns["whitespace"].match(line, pos):
                tokens.append(Token(TokenType.WHITESPACE, match.group(), line_num, pos))
                pos = match.end()
                continue

            # Comments
            if match := self.patterns["comment_single"].match(line, pos):
                tokens.append(Token(TokenType.COMMENT, match.group(), line_num, pos))
                pos = len(line)  # Rest of line is comment
                continue

            # Multi-line comments - check for /* at start of line or after whitespace
            if line.startswith("/*", pos):
                # Find the end of the comment
                comment_end = line.find("*/", pos + 2)
                if comment_end != -1:
                    # Comment ends on this line
                    comment_text = line[pos : comment_end + 2]
                    tokens.append(Token(TokenType.COMMENT, comment_text, line_num, pos))
                    pos = comment_end + 2
                    continue
                else:
                    # Comment continues to next line - create a partial comment token
                    comment_text = line[pos:]
                    tokens.append(Token(TokenType.COMMENT, comment_text, line_num, pos))
                    pos = len(line)
                    continue

            # Preprocessor directives
            if match := self.patterns["preprocessor"].match(line, pos):
                value = "#" + match.group()[1:].lstrip()
                if value.startswith("#include"):
                    tokens.append(Token(TokenType.INCLUDE, value, line_num, pos))
                elif value.startswith("#define"):
                    tokens.append(Token(TokenType.DEFINE, value, line_num, pos))
                else:
                    tokens.append(Token(TokenType.PREPROCESSOR, value, line_num, pos))
                pos = len(line)  # Rest of line is preprocessor
                continue

            # String literals
            if (
                line[pos] == '"'
                or (
                    pos > 0
                    and line[pos - 1] in ["L", "u", "U", "R"]
                    and line[pos] == '"'
                )
                or (pos > 1 and line[pos - 2 : pos] == "u8" and line[pos] == '"')
            ):
                # Handle string literals with possible prefixes
                string_start = pos
                if line[pos - 2 : pos] == "u8":
                    string_start -= 2
                elif line[pos - 1] in ["L", "u", "U", "R"]:
                    string_start -= 1
                pos += 1  # Skip opening quote
                while pos < len(line):
                    if line[pos] == '"':
                        # Found closing quote
                        string_text = line[string_start : pos + 1]
                        tokens.append(
                            Token(TokenType.STRING, string_text, line_num, string_start)
                        )
                        pos += 1
                        break
                    elif line[pos] == "\\":
                        pos += 2
                    else:
                        pos += 1
                else:
                    string_text = line[string_start:]
                    tokens.append(
                        Token(TokenType.STRING, string_text, line_num, string_start)
                    )
                    pos = len(line)
                continue

            # Character literals
            if match := self.patterns["char"].match(line, pos):
                tokens.append(
                    Token(TokenType.CHAR_LITERAL, match.group(), line_num, pos)
                )
                pos = match.end()
                continue

            # Numbers
            if match := self.patterns["number"].match(line, pos):
                tokens.append(Token(TokenType.NUMBER, match.group(), line_num, pos))
                pos = match.end()
                continue

            # Single character tokens
            if line[pos] in self.SINGLE_CHAR_TOKENS:
                token_type = self.SINGLE_CHAR_TOKENS[line[pos]]
                tokens.append(Token(token_type, line[pos], line_num, pos))
                pos += 1
                continue

            # Multi-character operators (<<, >>, ->)
            if line[pos : pos + 2] in ["<<", ">>", "->"]:
                op = line[pos : pos + 2]
                if op == "->":
                    tokens.append(Token(TokenType.ARROW, op, line_num, pos))
                else:
                    tokens.append(
                        Token(
                            (
                                TokenType.OPERATOR
                                if hasattr(TokenType, "OPERATOR")
                                else TokenType.UNKNOWN
                            ),
                            op,
                            line_num,
                            pos,
                        )
                    )
                pos += 2
                continue

            # Identifiers and keywords
            if match := self.patterns["identifier"].match(line, pos):
                value = match.group()
                token_type = self.KEYWORDS.get(value, TokenType.IDENTIFIER)
                tokens.append(Token(token_type, value, line_num, pos))
                pos = match.end()
                continue

            # Unknown character (always one at a time)
            tokens.append(Token(TokenType.UNKNOWN, line[pos], line_num, pos))
            pos += 1

        return tokens

    def filter_tokens(
        self, tokens: List[Token], exclude_types: Optional[List[TokenType]] = None
    ) -> List[Token]:
        """Filter tokens by type"""
        if exclude_types is None:
            exclude_types = [
                TokenType.WHITESPACE,
                TokenType.COMMENT,
                TokenType.NEWLINE,
                TokenType.EOF,
            ]

        return [token for token in tokens if token.type not in exclude_types]

    def _merge_multiline_macros(
        self, tokens: List[Token], lines: List[str]
    ) -> List[Token]:
        """Merge multi-line macro tokens that span multiple lines with backslashes"""
        merged_tokens = []
        i = 0

        while i < len(tokens):
            token = tokens[i]

            if token.type in (TokenType.DEFINE, TokenType.PREPROCESSOR) and token.value.rstrip().endswith("\\"):
                # Found a multi-line macro, merge with subsequent lines
                macro_content = token.value
                current_line = token.line

                # Continue merging lines until we find one that doesn't end with backslash
                while macro_content.rstrip().endswith("\\"):
                    # Remove the backslash and add a newline
                    macro_content = macro_content.rstrip()[:-1] + "\n"
                    current_line += 1

                    # Find the next line content
                    if current_line <= len(lines):
                        next_line = lines[current_line - 1]
                        macro_content += next_line
                    else:
                        break

                # Create a new token with the merged content
                merged_tokens.append(
                    Token(token.type, macro_content, token.line, token.column)
                )
                # Continuation lines have already been folded into the macro.
                while i + 1 < len(tokens) and tokens[i + 1].line <= current_line:
                    i += 1
            else:
                merged_tokens.append(token)

            i += 1

        return merged_tokens


_RETURN_TYPE_TOKENS = frozenset({
    TokenType.IDENTIFIER, TokenType.INT, TokenType.VOID, TokenType.CHAR,
    TokenType.FLOAT, TokenType.DOUBLE, TokenType.LONG, TokenType.SHORT,
    TokenType.UNSIGNED, TokenType.SIGNED, TokenType.ASTERISK, TokenType.CONST,
    TokenType.STATIC, TokenType.EXTERN, TokenType.INLINE, TokenType.LOCAL_INLINE,
    TokenType.STRUCT, TokenType.UNION, TokenType.ENUM,
})


class StructureFinder:
    """Helper class to find C/C++ structures in token streams"""

    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0
        self.logger = logging.getLogger(__name__)

    def _skip_whitespace(self) -> None:
        """Advance self.pos over consecutive WHITESPACE tokens."""
        while self.pos < len(self.tokens) and self._current_token_is(TokenType.WHITESPACE):
            self.pos += 1

    def _find_records(self, keyword, parse_record, parse_typedef):
        """Nested members and callback parameters belong to their parent."""
        records = []
        self.pos = 0
        while self.pos < len(self.tokens):
            if self._current_token_is(keyword):
                record = parse_record()
            elif self._current_token_is(TokenType.TYPEDEF):
                record = parse_typedef()
            elif self._current_token_is(TokenType.LBRACE):
                end = self._find_matching_brace(self.pos)
                self.pos = (end if end is not None else self.pos) + 1
                continue
            elif self._current_token_is(TokenType.LPAREN):
                depth = 1
                self.pos += 1
                while self.pos < len(self.tokens) and depth:
                    kind = self._advance().type
                    if kind == TokenType.LPAREN:
                        depth += 1
                    elif kind == TokenType.RPAREN:
                        depth -= 1
                continue
            else:
                self.pos += 1
                continue
            if record:
                records.append(record)
                self.pos = record[1] + 1
        return records

    def find_structs(self) -> List[Tuple[int, int, str]]:
        return self._find_records(TokenType.STRUCT, self._parse_struct, self._parse_typedef_struct)

    def find_enums(self) -> List[Tuple[int, int, str]]:
        return self._find_records(TokenType.ENUM, self._parse_enum, self._parse_typedef_enum)

    def find_functions(self) -> List[Tuple[int, int, str, str, bool, bool]]:
        """Find all function declarations and definitions in the token stream

        Returns:
            List of tuples (start_pos, end_pos, func_name, return_type, is_declaration, is_inline)
        """
        functions = []
        self.pos = 0

        while self.pos < len(self.tokens):
            if self._current_token_is(TokenType.LPAREN):
                result = self._parse_function()
                if result:
                    functions.append(result)
                    continue
            self.pos += 1

        return functions

    def find_unions(self) -> List[Tuple[int, int, str]]:
        return self._find_records(TokenType.UNION, self._parse_union, self._parse_typedef_union)

    def _current_token_is(self, token_type: TokenType) -> bool:
        """Check if current token is of specified type"""
        return self.pos < len(self.tokens) and self.tokens[self.pos].type == token_type

    def _peek_token(self, offset: int = 1) -> Optional[Token]:
        """Peek at token at current position + offset"""
        peek_pos = self.pos + offset
        return self.tokens[peek_pos] if peek_pos < len(self.tokens) else None

    def _advance(self) -> Optional[Token]:
        """Advance to next token and return current"""
        if self.pos < len(self.tokens):
            token = self.tokens[self.pos]
            self.pos += 1
            return token
        return None

    def _find_matching_brace(self, start_pos: int) -> Optional[int]:
        """Find matching closing brace starting from open brace position.

        Delegates to shared parse_utils implementation to ensure one source of
        truth for balanced scanning across components.
        """
        from .parse_utils import find_matching_brace as _find_brace

        return _find_brace(self.tokens, start_pos)

    def _parse_struct(self) -> Optional[Tuple[int, int, str]]:
        """Parse struct definition starting at current position"""
        start_pos = self.pos

        # Consume 'struct' keyword
        if not self._current_token_is(TokenType.STRUCT):
            return None
        self._advance()

        # Check if this struct is inside a cast expression by looking backwards
        check_pos = start_pos - 1
        while check_pos >= 0:
            if self.tokens[check_pos].type == TokenType.LPAREN:
                # Found opening parenthesis before struct - this is likely a cast expression
                return None
            elif self.tokens[check_pos].type in [TokenType.STRUCT, TokenType.TYPEDEF]:
                # Found another struct or typedef - this is not a cast expression
                break
            elif self.tokens[check_pos].type not in [TokenType.WHITESPACE, TokenType.COMMENT, TokenType.NEWLINE]:
                # Found some other token - this is not a cast expression
                break
            check_pos -= 1

        # Skip whitespace
        self._skip_whitespace()

        # Check if this is a cast expression: (struct type*)
        if self._current_token_is(TokenType.LPAREN):
            # Look ahead to see if this is a cast expression
            check_pos = self.pos + 1
            while check_pos < len(self.tokens):
                if self.tokens[check_pos].type == TokenType.RPAREN:
                    # Found closing parenthesis - this is likely a cast expression
                    return None
                elif self.tokens[check_pos].type == TokenType.LBRACE:
                    # Found opening brace - this is a struct definition
                    break
                elif self.tokens[check_pos].type == TokenType.SEMICOLON:
                    # Found semicolon - this is a variable declaration
                    return None
                check_pos += 1

        # Get struct tag name (optional for anonymous structs)
        struct_tag = ""
        if self._current_token_is(TokenType.IDENTIFIER):
            struct_tag = self._advance().value

        # A reference, e.g. "struct S *get(void) { ... }", must not
        # consume the following function body as a record definition.
        self._skip_whitespace()
        if not self._current_token_is(TokenType.LBRACE):
            return None

        # Find matching closing brace
        brace_pos = self.pos
        end_brace_pos = self._find_matching_brace(brace_pos)

        if end_brace_pos is None:
            return None

        # Trailing declarators are objects. Typedefs have their own parser.
        # Find semicolon (for struct definitions)
        self.pos = end_brace_pos + 1
        while self.pos < len(self.tokens) and not self._current_token_is(
            TokenType.SEMICOLON
        ):
            self.pos += 1

        end_pos = self.pos
        return (start_pos, end_pos, struct_tag)

    def _parse_typedef_struct(self) -> Optional[Tuple[int, int, str]]:
        """Parse typedef struct definition"""
        start_pos = self.pos

        # Consume 'typedef'
        if not self._current_token_is(TokenType.TYPEDEF):
            return None
        self._advance()

        # Look for 'struct'
        if not self._current_token_is(TokenType.STRUCT):
            # Not a typedef struct, reset position
            self.pos = start_pos + 1
            return None

        # Skip 'struct'
        self._advance()

        # Skip whitespace
        self._skip_whitespace()

        # Get struct tag name (optional)
        if self._current_token_is(TokenType.IDENTIFIER):
            self._advance()

        # Skip whitespace
        self._skip_whitespace()

        # Check if this is a forward declaration (no braces)
        if not self._current_token_is(TokenType.LBRACE):
            # This is a forward declaration, skip it
            self.pos = start_pos + 1
            return None

        # Find matching closing brace
        end_brace_pos = self._find_matching_brace(self.pos)
        if end_brace_pos is None:
            self.pos = start_pos + 1
            return None

        # Look for typedef name after closing brace
        typedef_name = ""
        name_pos = end_brace_pos + 1
        while name_pos < len(self.tokens):
            if self.tokens[name_pos].type == TokenType.IDENTIFIER:
                typedef_name = self.tokens[name_pos].value
                break
            elif self.tokens[name_pos].type == TokenType.SEMICOLON:
                break
            name_pos += 1

        # Find semicolon
        while (
            name_pos < len(self.tokens)
            and not self.tokens[name_pos].type == TokenType.SEMICOLON
        ):
            name_pos += 1

        end_pos = name_pos
        return (start_pos, end_pos, typedef_name)

    def _parse_enum(self) -> Optional[Tuple[int, int, str]]:
        """Parse enum definition starting at current position"""
        start_pos = self.pos

        # Consume 'enum' keyword
        if not self._current_token_is(TokenType.ENUM):
            return None
        self._advance()

        # Skip whitespace
        self._skip_whitespace()

        # Get enum tag name (optional for anonymous enums)
        enum_tag = ""
        if self._current_token_is(TokenType.IDENTIFIER):
            enum_tag = self._advance().value

        self._skip_whitespace()
        if not self._current_token_is(TokenType.LBRACE):
            return None

        # Find matching closing brace
        brace_pos = self.pos
        end_brace_pos = self._find_matching_brace(brace_pos)

        if end_brace_pos is None:
            return None

        enum_name = enum_tag
        if start_pos and self.tokens[start_pos - 1].type == TokenType.TYPEDEF:
            for index in range(end_brace_pos + 1, len(self.tokens)):
                token = self.tokens[index]
                if token.type == TokenType.IDENTIFIER:
                    enum_name = token.value
                    break
                if token.type == TokenType.SEMICOLON:
                    break

        # Find semicolon
        self.pos = end_brace_pos + 1
        while self.pos < len(self.tokens) and not self._current_token_is(
            TokenType.SEMICOLON
        ):
            self.pos += 1

        end_pos = self.pos
        return (start_pos, end_pos, enum_name)

    def _parse_typedef_enum(self) -> Optional[Tuple[int, int, str]]:
        """Parse typedef enum definition"""
        start_pos = self.pos

        # Consume 'typedef'
        if not self._current_token_is(TokenType.TYPEDEF):
            return None
        self._advance()

        # Look for 'enum'
        if not self._current_token_is(TokenType.ENUM):
            # Not a typedef enum, reset position
            self.pos = start_pos + 1
            return None

        return self._parse_enum()

    def _parse_function(self) -> Optional[Tuple[int, int, str, str, bool, bool]]:
        """Recognize a function at a candidate opening parenthesis."""
        name_pos = self.pos - 1
        if name_pos < 1 or self.tokens[name_pos].type != TokenType.IDENTIFIER:
            return None
        if self.pos + 1 < len(self.tokens) and self.tokens[self.pos + 1].type == TokenType.ASTERISK:
            return None  # T (*callback)(...) is an object declaration.
        start = name_pos
        while start and self.tokens[start - 1].type in _RETURN_TYPE_TOKENS:
            start -= 1
        if start == name_pos or (start and self.tokens[start - 1].type == TokenType.TYPEDEF):
            return None
        end = self._find_function_end(self.pos)
        if end is None:
            return None
        modifiers = self.tokens[start:name_pos]
        is_inline = any(t.type in (TokenType.INLINE, TokenType.LOCAL_INLINE) for t in modifiers)
        self.pos = end + 1
        return (
            start,
            end,
            self.tokens[name_pos].value,
            _text(modifiers),
            self.tokens[end].type == TokenType.SEMICOLON,
            is_inline,
        )

    def _find_function_end(self, start_pos: int) -> Optional[int]:
        """Find end of function declaration or definition"""
        pos = start_pos

        # Find matching closing parenthesis
        if pos >= len(self.tokens) or self.tokens[pos].type != TokenType.LPAREN:
            return None

        depth = 1
        pos += 1

        while pos < len(self.tokens) and depth > 0:
            if self.tokens[pos].type == TokenType.LPAREN:
                depth += 1
            elif self.tokens[pos].type == TokenType.RPAREN:
                depth -= 1
            pos += 1

        if depth > 0:
            return None

        # Look for either ; (declaration) or { (definition)
        while pos < len(self.tokens):
            if self.tokens[pos].type == TokenType.SEMICOLON:
                return pos
            elif self.tokens[pos].type == TokenType.LBRACE:
                # Function definition - find matching brace (delegate)
                end_brace = self._find_matching_brace(pos)
                return end_brace if end_brace else pos
            pos += 1

        return None

    def _parse_union(self) -> Optional[Tuple[int, int, str]]:
        """Parse union definition"""
        if not self._current_token_is(TokenType.UNION):
            return None

        start_pos = self.pos
        self._advance()  # Consumes 'union'

        # Skip whitespace
        while self.pos < len(self.tokens) and self._current_token_is(
            TokenType.WHITESPACE
        ):
            self.pos += 1

        # Get union tag name (optional for anonymous unions)
        union_tag = ""
        if self._current_token_is(TokenType.IDENTIFIER):
            union_tag = self._advance().value

        self._skip_whitespace()
        if not self._current_token_is(TokenType.LBRACE):
            return None

        # Find matching closing brace
        end_pos = self._find_matching_brace(self.pos)
        if end_pos is None:
            return None

        return (start_pos, end_pos, union_tag)

    def _parse_typedef_union(self) -> Optional[Tuple[int, int, str]]:
        """Parse typedef union definition"""
        if not self._current_token_is(TokenType.TYPEDEF):
            return None

        start_pos = self.pos
        self._advance()  # Consumes 'typedef'

        # Skip whitespace
        while self.pos < len(self.tokens) and self._current_token_is(
            TokenType.WHITESPACE
        ):
            self.pos += 1

        # Check if next token is 'union'
        if not self._current_token_is(TokenType.UNION):
            return None

        self._advance()  # Consumes 'union'

        # Skip whitespace
        while self.pos < len(self.tokens) and self._current_token_is(
            TokenType.WHITESPACE
        ):
            self.pos += 1

        # Get union tag name (optional)
        if self._current_token_is(TokenType.IDENTIFIER):
            self._advance()

        self._skip_whitespace()
        if not self._current_token_is(TokenType.LBRACE):
            return None

        # Find matching closing brace
        end_pos = self._find_matching_brace(self.pos)
        if end_pos is None:
            return None

        # Look for typedef name after closing brace
        typedef_name = ""
        self.pos = end_pos + 1
        while self.pos < len(self.tokens) and not self._current_token_is(
            TokenType.SEMICOLON
        ):
            if self._current_token_is(TokenType.IDENTIFIER):
                typedef_name = self._advance().value
                break
            self.pos += 1

        return (start_pos, end_pos, typedef_name)


def extract_token_range(tokens: List[Token], start: int, end: int) -> str:
    """Extract raw text from token range, excluding whitespace, comments, and newlines"""
    if start >= len(tokens) or end >= len(tokens) or start > end:
        return ""
    return " ".join(
        token.value
        for token in tokens[start : end + 1]
        if token.type
        not in [TokenType.WHITESPACE, TokenType.COMMENT, TokenType.NEWLINE]
    )


def split_top_level(tokens, delimiter):
    """Split a token sequence outside array dimensions, calls and initializers."""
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


def _text(tokens):
    return " ".join(t.value for t in tokens).strip()


def _alias_signature(tokens):
    """Keep the original callback name and conventional compact parentheses."""
    return re.sub(r" *(\(|\)) *", r"\1", _text(tokens))


def parse_declaration(
    tokens: List[Token], *, parameter: bool = False, typedef: bool = False
) -> List[Field]:
    """Parse file-scope objects or record members from one declaration."""
    fields = []
    shared_type = []
    for part in split_top_level(tokens, ","):
        if not part:
            continue
        decl = shared_type + part
        value = bit_width = None
        for i, token in enumerate(decl):
            if token.type == TokenType.ASSIGN:
                value = clean_value_string(_text(decl[i + 1 :]))
                decl = decl[:i]
                break
        for i, token in enumerate(decl):
            if token.value == ":" and not any(t.value in ("[", "(") for t in decl[:i]):
                bit_width = _text(decl[i + 1 :])
                decl = decl[:i]
                break

        # The first '[' begins the dimensions. Identifiers inside them
        # describe the bounds and cannot be the field name.
        end = next((i for i, t in enumerate(decl) if t.value in ("[", "(")), len(decl))
        if not end:
            continue
        if end < len(decl) and decl[end].value == "(":
            # Distinguish callbacks from ordinary function declarations.
            if end + 1 >= len(decl):
                continue
            if decl[end + 1].type != TokenType.ASTERISK:
                # A function type can be named directly, e.g. typedef int Fn(int).
                if typedef and end >= 2 and decl[end - 1].type == TokenType.IDENTIFIER:
                    shared_type = decl[:end - 1]
                    fields.append(Field(decl[end - 1].value, _alias_signature(decl)))
                continue
            index = end + 2
            # A callback may itself return a callback, e.g. (*(*factory)(int))(void).
            while index < len(decl) and decl[index].value in ("(", "*", "const", "volatile"):
                index += 1
            if index >= len(decl) or decl[index].type != TokenType.IDENTIFIER:
                continue
            name = decl[index].value
            # For callback parameters the default formatter expects the identifier
            # inside the type. Object and member types store it separately.
            type_tokens = decl if parameter else decl[:index] + decl[index + 1 :]
            field_type = (
                _alias_signature(decl) if typedef else fix_array_bracket_spacing(_text(type_tokens))
            )
            shared_type = decl[:end]
        else:
            if end < 2 or decl[end - 1].type != TokenType.IDENTIFIER:
                continue
            base = decl[:end - 1]
            if base[-1].type in (TokenType.STRUCT, TokenType.UNION, TokenType.ENUM):
                continue  # Forward declaration.
            if parameter and all(t.value in ("const", "volatile", "restrict") for t in base):
                continue  # Unnamed, qualified typedef.
            name = decl[end - 1].value
            dims, _ = collect_array_dimensions_from_tokens(decl, end)
            field_type = join_type_with_dims(_text(base), [normalize_dim_value(d) for d in dims])
            if typedef and dims:
                field_type = fix_array_bracket_spacing(_text(decl))
            # Only the declaration specifiers are shared in "T *a, b".
            shared_type = base[:next((i for i, t in enumerate(base) if t.value == "*"), len(base))]
        if name and field_type:
            fields.append(Field(name, field_type, value=value, bit_width=bit_width))
    return fields


def find_struct_fields(
    tokens: List[Token], struct_start: int, struct_end: int
) -> List[Tuple[str, str]]:
    """Keep the original name/type pair interface for callers."""
    return [(f.name, f.type) for f in find_struct_members(tokens, struct_start, struct_end)]


def find_struct_members(tokens: List[Token], struct_start: int, struct_end: int) -> List[Field]:
    """Extract members and their declaration metadata, preserving source order."""
    from .parse_utils import find_matching_brace

    fields = []
    start = next((i for i in range(struct_start, struct_end) if tokens[i].value == "{"), None)
    if start is None:
        return fields
    end = find_matching_brace(tokens, start)
    if end is None:
        return fields
    body = [
        t for t in tokens[start + 1:end]
        if t.type not in (TokenType.WHITESPACE, TokenType.NEWLINE, TokenType.COMMENT)
    ]
    for part in split_top_level(body, ";"):
        if len(part) < 2:
            continue
        if part[0].type in (TokenType.STRUCT, TokenType.UNION) and part[1].type == TokenType.LBRACE:
            close = find_matching_brace(part, 1)
            if close is None:
                continue
            # Keep the entire nested definition intact until its parent is
            # known. Array dimensions belong to the member, not the typedef.
            field_type = _text(part[:close + 1])
            tail = part[close + 1:]
            if not tail:
                name = f"anonymous_{part[0].value}"
                fields.append(Field(name, field_type))
            else:
                # The type token is a stand-in for the nested definition.
                tag = Token(TokenType.IDENTIFIER, part[0].value, part[0].line, part[0].column)
                for field in parse_declaration([tag, *tail]):
                    field.type = field_type + field.type[len(tag.value):]
                    fields.append(field)
        else:
            fields.extend(parse_declaration(part))
    return fields


def find_enum_values(tokens: List[Token], enum_start: int, enum_end: int) -> List[str]:
    """Extract enum values from enum token range"""
    values = []
    pos = enum_start
    while pos <= enum_end and tokens[pos].type != TokenType.LBRACE:
        pos += 1
    if pos > enum_end:
        return values
    pos += 1  # Skip opening brace
    end = pos
    while end <= enum_end and tokens[end].type != TokenType.RBRACE:
        end += 1
    content = [
        t for t in tokens[pos:end]
        if t.type not in (TokenType.WHITESPACE, TokenType.COMMENT, TokenType.NEWLINE)
    ]
    return [_text(item) for item in split_top_level(content, ",") if item]
