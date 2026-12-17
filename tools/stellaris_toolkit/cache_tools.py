"""Stat-keyed caches for expensive read-only structural save summaries."""
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

VERSION = 1
SAVE_META_VERSION = 1


def save_metadata_cache(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS save_meta (
            root TEXT NOT NULL, path TEXT NOT NULL, version INTEGER NOT NULL,
            size INTEGER NOT NULL, mtime INTEGER NOT NULL, ctime INTEGER NOT NULL,
            date TEXT NOT NULL, name TEXT, PRIMARY KEY (root, path)
        )''')
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def summary(path: Path, cache_dir: Path) -> dict:
    from . import save_tools
    path = path.resolve()
    stat = path.stat()
    identity = [VERSION, str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    dest = cache_dir / (key + '.json')
    try:
        if dest.stat().st_size <= 2 * 1024 * 1024:
            cached = json.loads(dest.read_text(encoding='utf-8'))
            if isinstance(cached, dict) and isinstance(cached.get('result'), dict) and cached.get('identity') == identity:
                return {**cached['result'], 'cache': 'hit', 'cache_validation': 'path, size, mtime_ns, ctime_ns; not a content hash'}
    except (OSError, ValueError, KeyError):
        pass
    result = save_tools.summary(path)
    after = path.stat()
    if (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError('Save changed during scan; retry after saving completes')
    cache_dir.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=cache_dir, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump({'identity': identity, 'result': result}, output, ensure_ascii=False)
        os.replace(temp_path, dest)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return {**result, 'cache': 'miss', 'cache_validation': 'path, size, mtime_ns, ctime_ns; not a content hash'}
