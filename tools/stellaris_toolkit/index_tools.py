"""Incremental SQLite index of script definitions and RU/EN localisation.

The scanner preserves source slices and duplicate assignments; it does not
interpret scopes, inline scripts, or the engine's category-specific merge rules.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

SCHEMA = 1
PARSER_VERSION = 7
DATA_DIRS = ('common', 'events', 'prescripted_countries', 'localisation', 'localisation_synced')
MAX_FILE = 16 * 1024 * 1024
TOKEN = re.compile(r'#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}]|[=<>!]+|[^\s{}=<>!#"]+')
LOC = re.compile(r'^\s*([^\s:#]+):\s*\d*\s*"((?:\\.|[^"\\])*)"')


@dataclass
class Definition:
    key: str
    start: int
    end: int
    line: int


def definitions(text: str) -> list[Definition]:
    """Read top-level assignments, ignoring braces inside strings/comments."""
    result = []
    newlines = [m.start() for m in re.finditer('\n', text)]
    tokens = iter(TOKEN.finditer(text))
    pending = None
    equals = False
    depth = 0
    opened = None
    for token in tokens:
        value = token.group()
        if value.startswith('#'):
            continue
        if depth:
            if value == '{':
                depth += 1
            elif value == '}':
                depth -= 1
                if depth == 0 and opened is not None:
                    key, start = opened
                    result.append(Definition(key, start, token.end(), bisect_right(newlines, start) + 1))
                    opened = None
            continue
        if equals and pending is not None:
            key, start = pending
            if value == '{':
                depth = 1
                opened = pending
            elif value not in ('}', '=', '<', '>'):
                result.append(Definition(key, start, token.end(), bisect_right(newlines, start) + 1))
            pending = None
            equals = False
        elif value == '=' and pending is not None:
            equals = True
        elif value == '{':
            depth = 1
            pending = None
        elif value != '}':
            pending = (value.strip('"'), token.start())
    if depth or equals:
        raise ValueError('Unclosed block or incomplete assignment')
    return result


def read_text(path: Path) -> str:
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f'File exceeds {MAX_FILE} byte index limit')
    raw = path.read_bytes()
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('cp1252')


def definition_key(text: str, obj: Definition, relative: str) -> str | None:
    """Return a definition's identity, or None for a wrapper without a usable ID."""
    if relative.startswith('events/') and (obj.key == 'event' or obj.key.endswith('_event')):
        field_name = 'id'
    elif relative.startswith('common/component_templates/') and obj.key.endswith('_template'):
        field_name = 'key'
    else:
        return obj.key

    tokens = (m for m in TOKEN.finditer(text, obj.start, obj.end) if not m.group().startswith('#'))
    opening = next((m for m in tokens if m.group() == '{'), None)
    if opening is None:
        return None
    inner = text[opening.end():obj.end - 1]
    for field in definitions(inner):
        if field.key == field_name:
            parts = [m.group() for m in TOKEN.finditer(inner, field.start, field.end) if not m.group().startswith('#')]
            if len(parts) == 3:
                value = parts[2].strip('"')
                if re.fullmatch(r'[\w.-]+', value):
                    return value
            break
    return None


def sources(game: Path, user_data: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    roots = [('vanilla', game.resolve())]
    warnings = ['Index covers loose script files and RU/EN localisation; packed DLC/mod archives are not indexed.',
                'Source order is reported, not interpreted as category-specific engine merge rules.']
    config = user_data / 'dlc_load.json'
    if config.exists():
        enabled = json.loads(config.read_text(encoding='utf-8-sig')).get('enabled_mods', [])
        for registry in enabled:
            descriptor = Path(registry)
            if not descriptor.is_absolute():
                descriptor = user_data / descriptor
            try:
                content = read_text(descriptor)
                match = re.search(r'^\s*path\s*=\s*"([^"\r\n]+)"', content, re.M)
                if not match:
                    warnings.append(f'No loose path in descriptor: {registry}')
                    continue
                path = Path(match[1])
                if not path.is_absolute():
                    path = user_data / path
                if not path.is_dir():
                    warnings.append(f'Missing mod directory: {path}')
                    continue
                roots.append((str(registry), path.resolve()))
            except (OSError, ValueError) as exc:
                warnings.append(f'{registry}: {exc}')
    return roots, warnings


def connect(db: Path, create: bool = False) -> sqlite3.Connection:
    if create:
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db)
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,source TEXT,relative TEXT,mtime INTEGER,size INTEGER,sha256 TEXT,body TEXT,error TEXT);
        CREATE TABLE IF NOT EXISTS objects(file_id INTEGER,key TEXT,category TEXT,line INTEGER,start INTEGER,end INTEGER);
        CREATE INDEX IF NOT EXISTS objects_key ON objects(key);
        CREATE INDEX IF NOT EXISTS objects_file ON objects(file_id);
        CREATE TABLE IF NOT EXISTS localisation(file_id INTEGER,key TEXT,language TEXT,value TEXT,line INTEGER);
        CREATE INDEX IF NOT EXISTS loc_key ON localisation(key);
        CREATE INDEX IF NOT EXISTS loc_file ON localisation(file_id);
        CREATE VIRTUAL TABLE IF NOT EXISTS file_search USING fts5(body,tokenize="unicode61 tokenchars '_@$?.'");
        ''')
    else:
        if not db.exists():
            raise ValueError('Index missing; run index first')
        conn = sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    conn.create_function('casefold', 1, lambda text: text.casefold() if text else '', deterministic=True)
    try:
        version = conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    except sqlite3.Error:
        conn.close()
        raise
    if version and int(version[0]) != SCHEMA:
        conn.close()
        raise ValueError('Index schema changed; choose a new --db and rebuild')
    return conn


def build(game: Path, user_data: Path, db: Path, force: bool = False) -> dict:
    started = time.perf_counter()
    roots, warnings = sources(game, user_data)
    conn = connect(db, True)
    parser_version = conn.execute("SELECT value FROM meta WHERE key='parser'").fetchone()
    refresh_scripts = parser_version is None or int(parser_version[0]) != PARSER_VERSION
    seen = set()
    changed = skipped = 0
    errors = []
    with conn:
        for source, root in roots:
            for directory in DATA_DIRS:
                folder = root / directory
                if not folder.is_dir():
                    continue
                for path in sorted(folder.rglob('*')):
                    if path.suffix.lower() not in ('.txt', '.yml') or not path.is_file():
                        continue
                    if path.suffix.lower() == '.yml' and not any(x in path.name.lower() for x in ('l_russian', 'l_english')):
                        continue
                    absolute = str(path.resolve())
                    seen.add(absolute)
                    stat = path.stat()
                    previous = conn.execute('SELECT id,mtime,size,source,error FROM files WHERE path=?', (absolute,)).fetchone()
                    if previous and not force and not (refresh_scripts and path.suffix.lower() == '.txt') and (previous['mtime'], previous['size'], previous['source']) == (stat.st_mtime_ns, stat.st_size, source):
                        skipped += 1
                        if previous['error'] and len(errors) < 20:
                            errors.append({'file': absolute, 'error': previous['error']})
                        continue
                    relative = path.relative_to(root).as_posix()
                    error = None
                    body = ''
                    objs = []
                    locs = []
                    try:
                        body = read_text(path)
                        if path.suffix.lower() == '.txt':
                            category = '/'.join(Path(relative).parts[:-1])
                            for obj in definitions(body):
                                key = definition_key(body, obj, relative) or obj.key
                                objs.append((key, category, obj.line, obj.start, obj.end))
                        else:
                            language = 'russian' if 'l_russian' in path.name.lower() else 'english'
                            for line, text in enumerate(body.splitlines(), 1):
                                match = LOC.match(text)
                                if match:
                                    locs.append((match[1], language, match[2], line))
                    except (OSError, UnicodeError, ValueError) as exc:
                        error = str(exc)
                        if len(errors) < 20:
                            errors.append({'file': absolute, 'error': error})
                    digest = hashlib.sha256(body.encode('utf-8')).hexdigest()
                    if previous:
                        fid = previous['id']
                        conn.execute('DELETE FROM objects WHERE file_id=?', (fid,))
                        conn.execute('DELETE FROM localisation WHERE file_id=?', (fid,))
                        conn.execute('DELETE FROM file_search WHERE rowid=?', (fid,))
                        conn.execute('UPDATE files SET source=?,relative=?,mtime=?,size=?,sha256=?,body=?,error=? WHERE id=?',
                                     (source, relative, stat.st_mtime_ns, stat.st_size, digest, body, error, fid))
                    else:
                        fid = conn.execute('INSERT INTO files(path,source,relative,mtime,size,sha256,body,error) VALUES(?,?,?,?,?,?,?,?)',
                                           (absolute, source, relative, stat.st_mtime_ns, stat.st_size, digest, body, error)).lastrowid
                    conn.executemany('INSERT INTO objects VALUES(?,?,?,?,?,?)', [(fid, *o) for o in objs])
                    conn.executemany('INSERT INTO localisation VALUES(?,?,?,?,?)', [(fid, *loc) for loc in locs])
                    conn.execute('INSERT INTO file_search(rowid,body) VALUES(?,?)', (fid, body))
                    changed += 1
        removed = []
        for row in conn.execute('SELECT id,path FROM files').fetchall():
            if row['path'] not in seen:
                removed.append(row['id'])
        for fid in removed:
            for table in ('objects', 'localisation'):
                conn.execute(f'DELETE FROM {table} WHERE file_id=?', (fid,))
            conn.execute('DELETE FROM file_search WHERE rowid=?', (fid,))
            conn.execute('DELETE FROM files WHERE id=?', (fid,))
        settings = {'schema': str(SCHEMA), 'parser': str(PARSER_VERSION), 'built_at': str(time.time()), 'roots': json.dumps([(s, str(p)) for s, p in roots]),
                    'warnings': json.dumps(warnings), 'game_version': _version(game)}
        conn.executemany('INSERT OR REPLACE INTO meta VALUES(?,?)', settings.items())
    counts = {name: conn.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in ('files', 'objects', 'localisation')}
    error_count = conn.execute('SELECT count(*) FROM files WHERE error IS NOT NULL').fetchone()[0]
    conn.close()
    return {'database': str(db), 'counts': counts, 'updated_files': changed, 'unchanged_files': skipped,
            'removed_files': len(removed), 'error_count': error_count, 'errors': errors, 'warnings': warnings,
            'seconds': round(time.perf_counter() - started, 3)}


def _version(game: Path) -> str:
    path = game / 'launcher-settings.json'
    return json.loads(path.read_text(encoding='utf-8-sig')).get('rawVersion', 'unknown') if path.exists() else 'unknown'


def status(db: Path) -> dict:
    with closing(connect(db)) as conn:
        meta = dict(conn.execute('SELECT key,value FROM meta'))
        return {'database': str(db), 'game_version': meta.get('game_version'),
                'age_seconds': round(time.time() - float(meta.get('built_at', 0))),
                'counts': {t: conn.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('files', 'objects', 'localisation')},
                'error_count': conn.execute('SELECT count(*) FROM files WHERE error IS NOT NULL').fetchone()[0],
                'warnings': json.loads(meta.get('warnings', '[]')) + ['Run index to refresh changes before relying on results.']}


def search(db: Path, query: str, limit: int = 10, category: str | None = None) -> dict:
    pattern = '%' + query.casefold().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    # Prefer the job-specific key independently in each language.
    loc_match = '''l.key IN (o.key, o.job_key) AND
                  (o.job_key IS NULL OR l.key=o.job_key OR NOT EXISTS (
                       SELECT 1 FROM localisation p WHERE p.key=o.job_key AND p.language=l.language))'''
    sql = f'''WITH named_objects AS (
                 SELECT o.*,
                        CASE WHEN category='common/pop_jobs' THEN 'job_' || o.key END AS job_key
                 FROM objects o)
             SELECT o.key,o.category,o.line,f.path,f.source,
             (SELECT l.value FROM localisation l WHERE {loc_match} AND l.language='russian' ORDER BY l.file_id DESC LIMIT 1) AS russian,
             (SELECT l.value FROM localisation l WHERE {loc_match} AND l.language='english' ORDER BY l.file_id DESC LIMIT 1) AS english
             FROM named_objects o JOIN files f ON f.id=o.file_id
             WHERE (casefold(o.key) LIKE ? ESCAPE '\\' OR EXISTS(SELECT 1 FROM localisation l WHERE {loc_match} AND casefold(l.value) LIKE ? ESCAPE '\\'))'''
    args = [pattern, pattern]
    if category:
        sql += ' AND o.category=?'
        args.append(category)
    sql += ''' ORDER BY (o.key=?) DESC,
                        (casefold(russian)=? OR casefold(english)=?) DESC,
                        o.key,f.id LIMIT ?'''
    args.extend((query, query.casefold(), query.casefold(), limit + 1))
    with closing(connect(db)) as conn:
        rows = [dict(r) for r in conn.execute(sql, args)]
        result = {'query': query, 'results': rows[:limit], 'truncated': len(rows) > limit,
                'note': 'Definitions from all indexed sources; no effective override resolution.'}
        if not rows:
            meta = dict(conn.execute('SELECT key,value FROM meta'))
            result['coverage'] = {
                'game_version': meta.get('game_version'),
                'indexed_roots': json.loads(meta.get('roots', '[]')),
                'warnings': json.loads(meta.get('warnings', '[]')),
                'file_errors': conn.execute('SELECT count(*) FROM files WHERE error IS NOT NULL').fetchone()[0],
                'hint': 'Try loc for display text, then refs for its key. Check the mod descriptor or DLC archive if its files are outside the indexed roots.',
            }
        return result


def show(db: Path, key: str, limit: int = 3, chars: int = 3000) -> dict:
    with closing(connect(db)) as conn:
        rows = conn.execute('SELECT o.*,f.path,f.source,f.body,f.mtime,f.size FROM objects o JOIN files f ON f.id=o.file_id WHERE o.key=? ORDER BY f.id LIMIT ?', (key, limit + 1)).fetchall()
        results = []
        for row in rows[:limit]:
            text = row['body'][row['start']:row['end']]
            path = Path(row['path'])
            stat = path.stat() if path.exists() else None
            results.append({'key': key, 'category': row['category'], 'path': row['path'], 'source': row['source'],
                            'line': row['line'], 'text': text[:chars], 'text_truncated': len(text) > chars,
                            'stale': stat is None or (stat.st_mtime_ns, stat.st_size) != (row['mtime'], row['size'])})
        return {'key': key, 'results': results, 'truncated': len(rows) > limit}


def localise(db: Path, query: str, limit: int = 10, language: str | None = None) -> dict:
    pattern = '%' + query.casefold().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    sql = '''SELECT l.key,l.language,l.value,l.line,f.path,f.source FROM localisation l
             JOIN files f ON f.id=l.file_id WHERE (casefold(l.key) LIKE ? ESCAPE '\\' OR casefold(l.value) LIKE ? ESCAPE '\\')'''
    args = [pattern, pattern]
    if language:
        sql += ' AND l.language=?'
        args.append(language)
    sql += ' ORDER BY (l.key=?) DESC,l.key,f.id LIMIT ?'
    args.extend((query, limit + 1))
    with closing(connect(db)) as conn:
        rows = [dict(r) for r in conn.execute(sql, args)]
    return {'query': query, 'results': rows[:limit], 'truncated': len(rows) > limit,
            'note': 'Localisation text is raw; dollar references and dynamic substitutions are not expanded.'}


def references(db: Path, key: str, limit: int = 20) -> dict:
    if not re.fullmatch(r'[\w@$?.-]+', key, re.UNICODE):
        raise ValueError('Reference key must be a single script identifier')
    # FTS treats '$' as a token character, so adjacent substitutions can form a
    # single token. Include files with the literal placeholder in a localisation value.
    fts = '"' + key.replace('"', '""') + '"'
    placeholder = '$' + key + '$'
    boundary = re.compile(r'(?<![\w@$?.-])' + re.escape(key) + r'(?![\w@$?.-])')
    candidates = '''SELECT f.path,f.source,f.body FROM files f WHERE f.id IN (
                        SELECT rowid FROM file_search WHERE file_search MATCH ?
                        UNION
                        SELECT file_id FROM localisation WHERE instr(value, ?) > 0)
                    ORDER BY f.id'''
    results = []
    with closing(connect(db)) as conn:
        for row in conn.execute(candidates, (fts, placeholder)):
            is_localisation = row['path'].lower().endswith('.yml')
            for line, text in enumerate(row['body'].splitlines(), 1):
                if boundary.search(text) or (is_localisation and placeholder in text):
                    results.append({'path': row['path'], 'source': row['source'], 'line': line, 'text': text.strip()[:300]})
                    if len(results) > limit:
                        return {'key': key, 'results': results[:limit], 'truncated': True, 'note': 'Textual references include definitions, strings and comments.'}
    return {'key': key, 'results': results, 'truncated': False, 'note': 'Textual references include definitions, strings and comments.'}
