"""Read Stellaris scripts into pyradox trees without expanding game macros."""

import re
from pathlib import Path

from pyradox import Color, Tree, token
from pyradox.error import ParseError
from pyradox.filetype.txt import game_encodings, readlines


_TOKEN = re.compile(
    r'(?P<space>\s+)|(?P<comment>#[^\r\n]*)'
    r'|(?P<condition>\[\[[^\]\s]+\])'
    r'|(?P<expression>@\\?\[[^\]]*\])'
    r'|(?P<quoted>"(?:\\.|[^"\\])*")'
    r'|(?P<operator>!=|<=|>=|==|[=<>])'
    r'|(?P<delimiter>[{}\]])'
    r'|(?P<atom>(?:[^\s{}\[\]=<>!#"]|!(?!=))+)'
    r'|(?P<invalid>.)'
)
_COLOR_TAGS = {"rgb", "hsv", "hsv360"}


class _Parser:
    def __init__(self, source, filename):
        self.filename = filename
        self.tokens = []
        line = 1
        for match in _TOKEN.finditer(source):
            kind, raw = match.lastgroup, match[0]
            if kind != "space":
                self.tokens.append((kind, raw, line))
            line += raw.count("\n")
        self.tokens.append(("eof", "", line))
        self.position = 0

    def peek(self):
        return self.tokens[self.position]

    def take(self):
        item = self.peek()
        self.position += 1
        return item

    def fail(self, item, expected):
        _, raw, line = item
        found = repr(raw) if raw else "end of file"
        raise ParseError(f"{self.filename}:{line}: expected {expected}, found {found}")

    def comments(self):
        result = []
        while self.peek()[0] == "comment":
            result.append(self.take()[1][1:])
        return result

    def scalar(self, item, *, key=False):
        kind, raw, _ = item
        if kind == "quoted":
            return raw[1:-1]
        if kind == "expression":
            return raw
        if kind != "atom":
            self.fail(item, "a script token")
        primitive = token.primitive_type_of(raw)
        if key and not token.is_primitive_key_token_type(primitive):
            return raw
        return token.make_primitive(raw, primitive, default_token_type="str")

    def value(self):
        item = self.take()
        if item[1] == "{":
            return self.block("}")
        value = self.scalar(item)
        if item[0] == "atom" and item[1].lower() in _COLOR_TAGS and self.peek()[1] == "{":
            return self.color(value)
        return value

    def color(self, tag):
        self.take()
        channels = self.block("}")
        values = list(channels.find_all(None))
        if (
            len(values) == len(channels) == 3
            and tag.lower() in Color.COLORSPACES
            and all(type(channel) in (int, float) for channel in values)
            and (tag.lower() != "rgb" or all(type(channel) is int for channel in values))
        ):
            return Color(values, tag)
        tagged = Tree()
        tagged.append(tag, channels, operator="")
        return tagged

    def block(self, closing=None):
        tree = Tree()
        while True:
            comments = self.comments()
            item = self.peek()
            kind, raw, _ = item
            if raw == closing or (closing is None and kind == "eof"):
                self.take()
                return tree
            if kind == "condition":
                self.take()
                tree.append(raw, self.block("]"), operator="", pre_comments=comments)
                self.line_comment(tree, self.tokens[self.position - 1])
                continue
            if raw == "{":
                tree.append(None, self.value(), operator="", pre_comments=comments)
                self.line_comment(tree, self.tokens[self.position - 1])
                continue
            self.take()
            if kind not in {"atom", "quoted", "expression"}:
                self.fail(item, "an entry" if closing is None else f"an entry or {closing!r}")
            following_comments = self.comments()
            next_kind, next_raw, next_line = self.peek()
            if kind == "atom" and next_raw == "{" and raw.lower() in _COLOR_TAGS:
                tree.append(None, self.color(raw), operator="",
                            pre_comments=comments + following_comments)
                self.line_comment(tree, self.tokens[self.position - 1])
                continue
            if next_raw == "{" and item[2] == next_line:
                tree.append(self.scalar(item, key=True), self.value(), operator="",
                            pre_comments=comments + following_comments)
                self.line_comment(tree, self.tokens[self.position - 1])
                continue
            if next_kind != "operator":
                tree.append(None, self.scalar(item), operator="", pre_comments=comments)
                self.position -= len(following_comments)
                self.line_comment(tree, item)
                continue
            operator = self.take()[1]
            comments.extend(following_comments)
            comments.extend(self.comments())
            key = self.scalar(item, key=True)
            value = self.value()
            if isinstance(value, Tree) and len(value) and all(
                child_key is None
                and not (
                    isinstance(child, str)
                    and (child.startswith("$") or child == "optimize_memory")
                )
                for child_key, child in value.items()
            ):
                for index, (_, child) in enumerate(value.items()):
                    entry_comments = value.get_pre_comments_at(index)
                    if index == 0:
                        entry_comments = comments + entry_comments
                    tree.append(
                        key, child, operator=operator, in_group=True,
                        pre_comments=entry_comments,
                        line_comment=value.get_line_comment_at(index),
                    )
            else:
                tree.append(key, value, operator=operator, pre_comments=comments)
            self.line_comment(tree, self.tokens[self.position - 1])

    def line_comment(self, tree, item):
        _, raw, line = item
        if self.peek()[0] == "comment" and self.peek()[2] == line + raw.count("\n"):
            tree.set_line_comment_at(-1, self.take()[1][1:])


def parse(source, filename="<string>"):
    """Parse script text, retaining source order and duplicate keys in a Tree."""
    return _Parser(source.removeprefix("\ufeff"), str(filename)).block()


def parse_file(path):
    """Read a Stellaris script file using the pyradox encoding fallback."""
    filename = str(Path(path))
    return parse("".join(readlines(filename, game_encodings["Stellaris"])), filename)
