"""Parse indexed Paradox Script fragments while preserving offsets and repeated keys."""
from __future__ import annotations

from dataclasses import dataclass
import re


TOKEN = re.compile(r'#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}]|[=<>!]+|[^\s{}=<>!#"]+')
EVENT_CALLS = {'country_event', 'planet_event', 'fleet_event', 'ship_event', 'pop_event',
               'pop_faction_event', 'leader_event', 'system_event', 'starbase_event',
               'observer_event', 'random_event', 'event'}


@dataclass
class Entry:
    key: str | None
    value: str | list
    start: int
    end: int
    op: str = '='


def _unquote(value):
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1].replace('\\"', '"')
    return value


def parse(text: str) -> list[Entry]:
    ts = [(m.group(), m.start(), m.end()) for m in TOKEN.finditer(text) if not m.group().startswith('#')]
    pos = 0

    def block(depth=0, nested=False):
        nonlocal pos
        if depth > 200:
            raise ValueError('Script nesting exceeds static analysis limit')
        items = []
        while pos < len(ts):
            token, start, end = ts[pos]
            if token == '}':
                if not nested:
                    raise ValueError('Unexpected closing brace')
                pos += 1
                return items
            if pos + 1 < len(ts) and ts[pos + 1][0] in ('=', '!=', '<', '>', '<=', '>='):
                key = _unquote(token)
                op = ts[pos + 1][0]
                pos += 2
                if pos >= len(ts):
                    raise ValueError('Missing assignment value')
                value, _, end = ts[pos]
                pos += 1
                if value == '{':
                    children = block(depth + 1, True)
                    end = ts[pos - 1][2]
                    items.append(Entry(key, children, start, end, op))
                elif value in ('}', '='):
                    raise ValueError('Invalid assignment value')
                else:
                    items.append(Entry(key, _unquote(value), start, end, op))
            elif token == '{':
                pos += 1
                children = block(depth + 1, True)
                items.append(Entry(None, children, start, ts[pos - 1][2]))
            else:
                pos += 1
                items.append(Entry(None, _unquote(token), start, end))
        if nested:
            raise ValueError('Unclosed script block')
        return items

    return block()


def scalar(entries, key):
    for item in entries:
        if item.key == key and isinstance(item.value, str):
            return item.value
    return None
