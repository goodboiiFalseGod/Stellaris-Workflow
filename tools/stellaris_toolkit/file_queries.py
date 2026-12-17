"""Read save metadata and workbook headings without loading game state or data rows."""
from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib

from .save_tools import _scan
from .cache_tools import SAVE_META_VERSION, save_metadata_cache


_DATE = re.compile(r'[0-9]{4,}\.[0-9]{2}\.[0-9]{2}')
_META_BYTES = 1024 * 1024
_HEADER_ROWS = 12
_HEADER_BYTES = 4 * 1024 * 1024
_WORKBOOK_PART_BYTES = 32 * 1024 * 1024
_OOXML_ERRORS = (OSError, ValueError, RuntimeError, NotImplementedError, KeyError,
                 zipfile.BadZipFile, ET.ParseError, zlib.error)


def _date(value):
    if not _DATE.fullmatch(value):
        raise ValueError(f'Expected a Stellaris date YYYY.MM.DD: {value!r}')
    year, month, day = map(int, value.split('.'))
    if year < 1 or not 1 <= month <= 12 or not 1 <= day <= 30:
        raise ValueError(f'Invalid Stellaris date: {value!r}')
    return year, month, day


def _save_meta(path):
    with zipfile.ZipFile(path) as archive:
        members = [member for member in archive.infolist() if member.filename == 'meta']
        if len(members) != 1 or members[0].file_size > _META_BYTES:
            raise ValueError('Expected exactly one meta ZIP member up to 1 MiB')
        with archive.open(members[0]) as stream:
            entries = _scan(stream)
    date_fields = [e for e in entries if e['key'] == 'date']
    if len(date_fields) != 1 or date_fields[0]['block'] or date_fields[0]['truncated']:
        raise ValueError('Missing or ambiguous scalar meta:date')
    date = date_fields[0]['text'].strip('"')
    names = [e['text'].strip('"') for e in entries if e['key'] == 'name'
             and not e['block'] and not e['truncated']]
    return _date(date), date, names[0] if len(names) == 1 else None


def _file_identity(path):
    stat = path.stat()
    return SAVE_META_VERSION, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _normalized_path(path):
    return os.path.normcase(os.path.abspath(path))


def _save_inventory(root, cache_path, stack):
    cached = {}
    conn = None
    warnings = []
    root_key = _normalized_path(root)
    if cache_path is not None:
        try:
            conn = save_metadata_cache(cache_path)
            stack.callback(conn.close)
            cached = {row[0]: row[1:] for row in conn.execute(
                'SELECT path, version, size, mtime, ctime, date, name FROM save_meta WHERE root=?',
                (root_key,))}
        except (OSError, sqlite3.Error) as exc:
            conn = None
            warnings.append(f'Save metadata cache unavailable: {exc}')
    return conn, root_key, cached, warnings


def _update_save_inventory(conn, root_key, cached, seen, updates, *, complete):
    with conn:
        conn.executemany('INSERT OR REPLACE INTO save_meta VALUES (?, ?, ?, ?, ?, ?, ?, ?)', updates)
        if complete:
            conn.executemany('''DELETE FROM save_meta WHERE root=? AND path=?
                             AND version=? AND size=? AND mtime=? AND ctime=?''',
                             ((root_key, path, *cached[path][:4]) for path in cached.keys() - seen))


def _save_paths(root, errors):
    return sorted(Path(directory) / filename
                  for directory, _, filenames in os.walk(root, onerror=errors.append)
                  for filename in filenames if Path(filename).match('*.sav'))


def save_find(user_data, query_date, campaign=None, *, cache_path=None):
    """Find exact or closest dates in each matching save directory."""
    target = _date(query_date)
    root = Path(user_data) / 'save games'
    if not root.is_dir():
        raise ValueError(f'Save directory not found: {root}')
    term = campaign.strip().casefold() if campaign is not None else ''
    if campaign is not None and not term:
        raise ValueError('Campaign filter cannot be empty')
    groups = defaultdict(list)
    errors = []
    scanned = 0
    hits = reads = 0
    seen = set()
    updates = []
    with ExitStack() as stack:
        conn, root_key, cached, warnings = _save_inventory(root, cache_path, stack)
        walk_errors = []
        for path in _save_paths(root, walk_errors):
            relative = path.relative_to(root)
            folder = relative.parts[0] if len(relative.parts) > 1 else ''
            scanned += 1
            try:
                key = _normalized_path(path)
                seen.add(key)
                identity = _file_identity(path)
                previous = cached.get(key)
                date_key = None
                if previous and previous[:4] == identity:
                    date, name = previous[4:]
                    try:
                        date_key = _date(date)
                    except (TypeError, ValueError):
                        pass
                if date_key is not None:
                    hits += 1
                else:
                    reads += 1
                    date_key, date, name = _save_meta(path)
                    if _file_identity(path) != identity:
                        raise ValueError('Save changed during metadata read')
                    if conn is not None:
                        updates.append((root_key, key, *identity, date, name))
            except _OOXML_ERRORS as exc:
                errors.append({'path': str(path), 'folder': folder or None, 'error': str(exc)})
                continue
            group = ('folder', folder) if folder else ('meta:name', name or relative.as_posix())
            groups[group].append((date_key, {'date': date, 'name': name, 'path': str(path)}))
        warnings.extend(f'Save inventory incomplete: {error}' for error in walk_errors)
        if conn is not None:
            try:
                _update_save_inventory(conn, root_key, cached, seen, updates, complete=not walk_errors)
            except sqlite3.Error as exc:
                warnings.append(f'Save metadata cache update failed: {exc}')

    results = []
    for (group_type, group), saves in groups.items():
        names = sorted({save['name'] for _, save in saves if save['name']}, key=str.casefold)
        if term and not any(term in value.casefold() for value in (group, *names)):
            continue
        exact = [save for date_key, save in saves if date_key == target]
        result = {'campaign': group, 'grouped_by': group_type, 'names': names, 'exact': exact}
        if not exact:
            prior = max((key for key, _ in saves if key < target), default=None)
            later = min((key for key, _ in saves if key > target), default=None)
            result.update(before=[save for key, save in saves if key == prior],
                          after=[save for key, save in saves if key == later])
        results.append(result)
    results.sort(key=lambda result: (not result['exact'], result['campaign'].casefold()))
    return {'date': query_date, 'campaign_filter': campaign, 'root': str(root),
            'scanned': scanned, 'matches': results, 'errors': errors,
            'cache_hits': hits, 'cache_misses': scanned - hits,
            'metadata_reads': reads, 'warnings': warnings,
            'note': 'Dates come from ZIP meta. Errors cover the save directory because damaged metadata can hide the campaign name.'}


def _tag(element):
    return element.tag.rsplit('}', 1)[-1]


def _part(archive, path):
    member = archive.getinfo(path)
    if member.file_size > _WORKBOOK_PART_BYTES:
        raise ValueError(f'Workbook part exceeds 32 MiB: {path}')
    return archive.open(member)


def _text(element):
    # A rich string can have phonetic guides as well as display text.
    return ''.join(child.text or '' for node in element
                   for child in ([node] if _tag(node) == 't' else
                                 list(node) if _tag(node) == 'r' else [])
                   if _tag(child) == 't')


def _shared_strings(archive, path, indices):
    strings = {}
    with _part(archive, path) as stream:
        parser = ET.iterparse(stream, events=('start', 'end'))
        _, root = next(parser)
        index = 0
        for event, element in parser:
            if event == 'end' and _tag(element) == 'si':
                if index in indices:
                    strings[index] = _text(element)
                    if len(strings) == len(indices):
                        break
                index += 1
                root.remove(element)
    if len(strings) != len(indices):
        raise ValueError(f'Missing shared string entries in {path}')
    return strings


class _HeaderReader:
    def __init__(self, stream):
        self.stream = stream
        self.remaining = _HEADER_BYTES

    def read(self, size):
        chunk = self.stream.read(min(size, self.remaining + 1))
        self.remaining -= len(chunk)
        if self.remaining < 0:
            raise ValueError('Worksheet heading XML exceeds 4 MiB')
        return chunk


def _headings(archive, path):
    headings = []
    # Stream at most the initial rows. Large worksheet parts are normal.
    with archive.open(path) as stream:
        row = 0
        for event, element in ET.iterparse(_HeaderReader(stream), events=('start', 'end')):
            tag = _tag(element)
            if event == 'start' and tag == 'row':
                row = int(element.get('r', row + 1))
                if row > _HEADER_ROWS:
                    break
            if event != 'end' or tag != 'c' or not row:
                continue
            data_type = element.get('t')
            value = next((child for child in element if _tag(child) in ('v', 'is')), None)
            if value is not None and data_type in ('s', 'inlineStr', 'str'):
                data = _text(value) if data_type == 'inlineStr' else value.text
                if data:
                    headings.append((element.get('r'), int(data) if data_type == 's' else data))
            element.clear()
    return headings


def _target(workbook, relation):
    value = relation['Target']
    if relation.get('TargetMode') == 'External':
        return None
    target = posixpath.normpath(value.lstrip('/') if value.startswith('/') else
                                posixpath.join(posixpath.dirname(workbook), value))
    if target.startswith('../'):
        raise ValueError('Invalid workbook part path')
    return target


def _xml(archive, path):
    with _part(archive, path) as stream:
        return ET.parse(stream).getroot()


def _workbook(archive):
    package = _xml(archive, '_rels/.rels')
    office = next((rel.attrib for rel in package
                   if rel.get('Type', '').endswith('/officeDocument')), None)
    if not office or not (workbook := _target('', office)):
        raise ValueError('Workbook relationship missing')
    folder, name = posixpath.split(workbook)
    rels = _xml(archive, posixpath.join(folder, '_rels', name + '.rels'))
    names = {rel.get('Id'): rel.attrib for rel in rels}
    shared = next((_target(workbook, rel) for rel in names.values()
                   if rel.get('Type', '').endswith('/sharedStrings')), None)
    sheets = []
    for sheet in _xml(archive, workbook).iter():
        if _tag(sheet) != 'sheet':
            continue
        rel_id = next((value for key, value in sheet.attrib.items() if key.endswith('}id')), None)
        relation = names.get(rel_id, {})
        target = (_target(workbook, relation)
                  if relation.get('Type', '').endswith('/worksheet') else None)
        sheets.append((sheet.get('name', ''), _headings(archive, target) if target else []))
    indices = {value for _, headings in sheets for _, value in headings if isinstance(value, int)}
    strings = _shared_strings(archive, shared, indices) if indices and shared else {}
    if indices and not shared:
        raise ValueError('Workbook shared string relationship missing')
    return [(name, [(cell, strings[value] if isinstance(value, int) else value)
                    for cell, value in headings]) for name, headings in sheets]


def _words(text):
    words = re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold())
    return ['upkeep' if word in ('апкип', 'апкипа', 'апкипу', 'апкипом', 'апкипе')
            else word for word in words]


def report_find(game, query):
    """Find workbooks by path, sheet names and string cells in early rows."""
    query_words = _words(query)
    terms = set(query_words)
    if not terms:
        raise ValueError('Report query needs at least one word')
    root = Path(game) / 'outputs'
    if not root.is_dir():
        raise ValueError(f'Report directory not found: {root}')

    def matched_terms(value):
        words = _words(value)
        return {term for term in terms if any(term in word for word in words)}

    def priority(path, matches):
        names = [_words(path.stem)]
        names.extend(_words(match['text']) for match in matches if match['kind'] == 'sheet')
        headings = [_words(match['text']) for match in matches if match['kind'] == 'heading']
        if query_words in names + headings:
            return 0
        if any(terms <= set(name) for name in names):
            return 1
        if any(terms <= set(heading) for heading in headings):
            return 2
        return 3

    results = []
    errors = []
    scanned = 0
    for path in sorted(root.rglob('*.xlsx')):
        if path.name.startswith('~$'):
            continue
        scanned += 1
        relative = path.relative_to(root).as_posix()
        matches = []
        matched = matched_terms(relative)
        if matched:
            matches.append({'kind': 'path', 'text': relative, 'terms': sorted(matched)})
        try:
            with zipfile.ZipFile(path) as archive:
                for sheet, headings in _workbook(archive):
                    if sheet_matches := matched_terms(sheet):
                        matched.update(sheet_matches)
                        matches.append({'kind': 'sheet', 'text': sheet, 'terms': sorted(sheet_matches)})
                    for cell, heading in headings:
                        if heading_matches := matched_terms(heading):
                            matched.update(heading_matches)
                            matches.append({'kind': 'heading', 'sheet': sheet, 'cell': cell,
                                            'text': heading, 'terms': sorted(heading_matches)})
        except _OOXML_ERRORS as exc:
            errors.append({'path': str(path), 'error': str(exc)})
        if matched == terms:
            matches.sort(key=lambda match: (set(match['terms']) != terms,
                                             _words(match['text']) != query_words))
            results.append((priority(path, matches), path, matches))
    results = [{'path': str(path), 'matches': matches[:12], 'match_count': len(matches)}
               for _, path, matches in sorted(results, key=lambda result: (result[0], result[1]))]
    return {'query': query, 'root': str(root), 'scanned': scanned, 'results': results, 'errors': errors,
            'header_rows': _HEADER_ROWS,
            'note': 'All query terms must match within a workbook. Heading matches are candidates from the first rows and may include data cells.'}
