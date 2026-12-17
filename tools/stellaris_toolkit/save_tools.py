"""Bounded, read-only structural inspection of text/ZIP Stellaris saves.

This intentionally does not implement empire economics or the full game schema.
No third-party source is vendored. See the toolkit research notes for alternatives.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import zipfile

MAX_BYTES = 512 * 1024 * 1024
MAX_TOKEN = 16 * 1024 * 1024
MAX_SECTIONS = 10000
MAX_OUTPUT_SECTIONS = 200
CHUNK_SIZE = 256 * 1024
TOKEN = re.compile(rb'\s+|\#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}=]|[^\s{}="#]+', re.DOTALL)
METADATA = {'version', 'date', 'name', 'player', 'player_name', 'required_dlcs', 'ironman', 'galaxy', 'save_name'}
LIMITATIONS = ['Structural text scan only; no economic or game-schema interpretation.',
               'Hashes compare tokens, ignoring whitespace and comments; repeated sections keep occurrence order.',
               'ZIP must contain exactly one gamestate and at most one meta member. Binary saves are unsupported.']


@contextmanager
def _members(path):
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            states = [i for i in infos if i.filename == 'gamestate']
            metas = [i for i in infos if i.filename == 'meta']
            if len(states) != 1 or len(metas) > 1:
                raise ValueError('ZIP needs one gamestate and at most one meta; duplicate members are ambiguous')
            selected = metas + states
            if sum(i.file_size for i in selected) > MAX_BYTES:
                raise ValueError('Decompressed save exceeds byte limit')
            yield [(i.filename, lambda i=i: archive.open(i)) for i in selected]
    else:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError('Save exceeds byte limit')
        yield [('gamestate', lambda: path.open('rb'))]


def _tokens(stream):
    """Yield token bytes and uncompressed offsets without loading the save tree."""
    buffer = b''
    offset = total = 0
    eof = False
    while True:
        if not eof:
            chunk = stream.read(CHUNK_SIZE)
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError('Decompressed save exceeds byte limit')
            eof = not chunk
            buffer += chunk
        pos = 0
        while pos < len(buffer):
            # A BOM is permitted only at the beginning of a member.
            if offset + pos == 0 and buffer.startswith(b'\xef\xbb\xbf'):
                pos += 3
                continue
            match = TOKEN.match(buffer, pos)
            if match is None:
                if not eof and buffer[pos:pos + 1] == b'"':
                    break  # quoted token crosses the chunk boundary
                raise ValueError(f'Invalid or unterminated token at byte {offset + pos}')
            if match.end() == len(buffer) and not eof:
                break
            token = match.group()
            if len(token) > MAX_TOKEN:
                raise ValueError('Token exceeds length limit')
            if token[:1] != b'#' and not token.isspace():
                yield token, offset + pos, offset + match.end()
            pos = match.end()
        offset += pos
        buffer = buffer[pos:]
        if len(buffer) > MAX_TOKEN:
            raise ValueError('Token exceeds length limit')
        if eof:
            return


def _scan(stream, preview_limit=0, wanted=None):
    tokens = iter(_tokens(stream))
    entries = []
    for key, start, _ in tokens:
        if key in (b'{', b'}', b'='):
            raise ValueError(f'Expected top-level key at byte {start}')
        try:
            operator, _, _ = next(tokens)
            value, _, end = next(tokens)
        except StopIteration:
            raise ValueError('Incomplete top-level assignment') from None
        if operator != b'=' or value in (b'=', b'}'):
            raise ValueError(f'Expected assignment after {key[:80]!r}')
        name = key.decode('utf-8', errors='replace').strip('"')
        digest = hashlib.sha256()
        preview = bytearray()
        preview_cap = preview_limit * 4 if name == wanted else (2048 if name in METADATA else 0)
        truncated = False
        token_count = 0

        def consume(token):
            nonlocal truncated, token_count
            token_count += 1
            digest.update(len(token).to_bytes(8, 'little'))
            digest.update(token)
            if preview_cap:
                raw = (b' ' if preview else b'') + token
                room = max(0, preview_cap - len(preview))
                preview.extend(raw[:room])
                truncated |= len(raw) > room

        consume(value)
        depth = int(value == b'{')
        children = 0
        while depth:
            try:
                token, _, end = next(tokens)
            except StopIteration:
                raise ValueError(f'Unclosed block {name!r}') from None
            if depth == 1 and token == b'=':
                children += 1
            consume(token)
            if token == b'{':
                depth += 1
            elif token == b'}':
                depth -= 1
        entry = {'key': name, 'bytes': end - start, 'token_sha256': digest.hexdigest(),
                 'tokens': token_count, 'child_assignments': children, 'block': value == b'{'}
        if preview_cap:
            text = preview.decode('utf-8', errors='replace')
            cap = preview_limit if name == wanted else 512
            entry['text'] = text[:cap]
            entry['truncated'] = truncated or len(text) > cap
        entries.append(entry)
        if len(entries) > MAX_SECTIONS:
            raise ValueError('Too many top-level sections')
    return entries


def _inspect(path, preview_limit=0, wanted=None, member_filter=None):
    path = Path(path).resolve()
    result = {'source': str(path), 'format': 'zip' if zipfile.is_zipfile(path) else 'text',
              'compressed_bytes': path.stat().st_size, 'limitations': LIMITATIONS.copy()}
    sections = []
    metadata = {}
    with _members(path) as members:
        for member, opener in members:
            if member_filter is not None and member != member_filter:
                continue
            with opener() as stream:
                scanned = _scan(stream, preview_limit, wanted)
            occurrences = {}
            for entry in scanned:
                name = entry['key']
                occurrences[name] = occurrences.get(name, 0) + 1
                entry['occurrence'] = occurrences[name]
                entry['member'] = member
                if name in METADATA and 'text' in entry:
                    values = metadata.setdefault(name, [])
                    if len(values) < 8:
                        values.append({'member': member, 'value': entry['text'],
                                       'truncated': entry['truncated']})
                sections.append(entry)
    result['metadata'] = metadata
    result['metadata_occurrence_limit'] = 8
    result['sections'] = sections
    return result


def summary(path: Path) -> dict:
    """Return bounded metadata and a structural section inventory."""
    result = _inspect(path)
    sections = result['sections']
    result['section_count'] = len(sections)
    result['duplicate_sections'] = [f"{s['member']}:{s['key']}#{s['occurrence']}" for s in sections if s['occurrence'] > 1][:MAX_OUTPUT_SECTIONS]
    result['sections'] = [{k: v for k, v in s.items() if k not in ('text', 'truncated')} for s in sections[:MAX_OUTPUT_SECTIONS]]
    result['omitted_sections'] = max(0, len(sections) - MAX_OUTPUT_SECTIONS)
    return result


def extract(path: Path, section: str, limit: int = 2000) -> dict:
    """Extract token-normalized previews of every occurrence of a top-level key.

    ``meta:name`` and ``gamestate:name`` restrict the ZIP member. The total
    returned preview length, across duplicate sections, never exceeds limit.
    """
    if not 1 <= limit <= 100000:
        raise ValueError('limit must be between 1 and 100000 characters')
    member, sep, key = section.partition(':')
    if not sep:
        key, member = section, None
    elif member not in ('meta', 'gamestate'):
        raise ValueError('Member prefix must be meta: or gamestate:')
    result = _inspect(path, limit, key, member)
    matches = [s for s in result.pop('sections') if s['key'] == key and (member is None or s['member'] == member)]
    remaining = limit
    for entry in matches:
        text = entry.get('text', '')
        entry['text'] = text[:remaining]
        entry['truncated'] = entry.get('truncated', False) or len(text) > remaining
        remaining -= len(entry['text'])
    result.update(section=section, matches=matches[:MAX_OUTPUT_SECTIONS], match_count=len(matches),
                  omitted_matches=max(0, len(matches) - MAX_OUTPUT_SECTIONS), text_format='tokens joined by spaces; comments omitted')
    return result


def compare(before: Path, after: Path) -> dict:
    """Compare metadata and ordered duplicate section hashes, without loading ASTs."""
    left, right = _inspect(before), _inspect(after)
    def inventory(result):
        return {(s['member'], s['key'], s['occurrence']): s for s in result['sections']}
    a, b = inventory(left), inventory(right)
    changes = []
    for ident in sorted(a.keys() | b.keys()):
        old, new = a.get(ident), b.get(ident)
        if old and new and old['token_sha256'] == new['token_sha256']:
            continue
        changes.append({'member': ident[0], 'key': ident[1], 'occurrence': ident[2],
                        'status': 'added' if old is None else 'removed' if new is None else 'changed',
                        'before_bytes': old['bytes'] if old else None, 'after_bytes': new['bytes'] if new else None,
                        'before_sha256': old['token_sha256'] if old else None,
                        'after_sha256': new['token_sha256'] if new else None})
    return {'source': {'before': left['source'], 'after': right['source']},
            'metadata': {'before': left['metadata'], 'after': right['metadata']},
            'changed_sections': changes[:MAX_OUTPUT_SECTIONS], 'change_count': len(changes),
            'omitted_changes': max(0, len(changes) - MAX_OUTPUT_SECTIONS), 'limitations': LIMITATIONS.copy()}
