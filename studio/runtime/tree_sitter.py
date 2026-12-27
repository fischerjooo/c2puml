"""The subset of py-tree-sitter used by c2puml, backed by web-tree-sitter.

Both bindings run the upstream Tree-sitter C grammar. The WebAssembly binding
addresses UTF-16 code units while py-tree-sitter addresses UTF-8 bytes.
"""

from array import array
from bisect import bisect_left
from dataclasses import dataclass

on_parse = None


@dataclass
class Language:
    parser: object


@dataclass
class Parser:
    language: Language

    def parse(self, source: bytes):
        text = source.decode()
        tree = Tree(self.language.parser.parse(text), text, source)
        if on_parse:
            on_parse(tree.root_node)
        return tree


class Tree:
    def __init__(self, tree, text, source):
        self._tree = tree
        self.source = source
        self.offsets = None
        if not text.isascii():
            offsets = array("I", [0])
            for char in text:
                offset = offsets[-1] + len(char.encode())
                offsets.append(offset)
                if ord(char) > 0xFFFF:
                    offsets.append(offset)
            self.offsets = offsets

    def __del__(self):
        # The JS binding requires explicit deletion. Each Node keeps its
        # owning tree alive, including when a caller retains just the root.
        self._tree.delete()

    def byte(self, index):
        return self.offsets[index] if self.offsets else index

    def index(self, byte):
        if not self.offsets:
            return byte
        # The second UTF-16 unit points to the same byte as the first.
        return bisect_left(self.offsets, byte + 1) - 1

    @property
    def root_node(self):
        return Node(self, self._tree.rootNode)


class Node:
    def __init__(self, tree, node):
        self.tree = tree
        self.node = node

    def __eq__(self, other):
        return (
            isinstance(other, Node)
            and self.tree is other.tree
            and self.node.equals(other.node)
        )

    def wrap(self, node):
        return Node(self.tree, node) if node else None

    def child_by_field_name(self, name):
        return self.wrap(self.node.childForFieldName(name))

    def children_by_field_name(self, name):
        return [self.wrap(n) for n in self.node.childrenForFieldName(name)]

    def descendant_for_byte_range(self, start, end):
        return self.wrap(
            self.node.descendantForIndex(self.tree.index(start), self.tree.index(end))
        )

    @property
    def start_point(self):
        start = self.node.startPosition
        return start.row, self.start_byte - self.tree.byte(
            self.node.startIndex - start.column
        )

    start_byte = property(lambda n: n.tree.byte(n.node.startIndex))
    end_byte = property(lambda n: n.tree.byte(n.node.endIndex))
    text = property(lambda n: n.tree.source[n.start_byte : n.end_byte])
    type = property(lambda n: n.node.type)
    child_count = property(lambda n: n.node.childCount)
    named_child_count = property(lambda n: n.node.namedChildCount)
    children = property(lambda n: [n.wrap(child) for child in n.node.children])
    named_children = property(
        lambda n: [n.wrap(child) for child in n.node.namedChildren]
    )
    parent = property(lambda n: n.wrap(n.node.parent))
    next_named_sibling = property(lambda n: n.wrap(n.node.nextNamedSibling))
    has_error = property(lambda n: n.node.hasError)
    is_error = property(lambda n: n.node.isError)
    is_missing = property(lambda n: n.node.isMissing)
