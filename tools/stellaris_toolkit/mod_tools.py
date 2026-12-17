"""Read-only, bounded mod diagnostics; reports candidates, not engine semantics."""
from __future__ import annotations

from collections import Counter, defaultdict
import difflib
import hashlib
import itertools
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from . import index_tools

MAX_TEXT = 8 * 1024 * 1024
MAX_LOG_READ = 8 * 1024 * 1024
MAX_FILES = 100_000
MAX_HASH_BYTES = 256 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
_TOKENS = re.compile(r'#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}=]|[^\s{}="#]+')
_CONTENT_ROOTS = {'common', 'events', 'localisation', 'localisation_synced', 'interface',
                  'gfx', 'flags', 'fonts', 'map', 'music', 'sound', 'prescripted_countries'}


def _limit(value: int) -> int:
    return max(1, min(int(value), 100))


def _tokens(text: str):
    return [m.group() for m in _TOKENS.finditer(text) if not m.group().startswith('#')]


def _value(token: str) -> str:
    # Paradox paths use backslashes too: avoid Python/JSON escape interpretation.
    return token[1:-1].replace('\\"', '"') if token.startswith('"') else token


def _descriptor(path: Path) -> dict:
    if path.stat().st_size > MAX_TEXT:
        raise ValueError('Descriptor exceeds 8 MiB limit')
    ts = _tokens(path.read_text(encoding='utf-8-sig', errors='replace'))
    result = defaultdict(list)
    depth = 0
    for i, token in enumerate(ts):
        if token == '{':
            depth += 1
        elif token == '}':
            depth -= 1
        elif depth == 0 and i + 2 < len(ts) and ts[i + 1] == '=':
            if ts[i + 2] != '{':
                result[token].append(_value(ts[i + 2]))
    return dict(result)


def _resolve(value: str, user_data: Path) -> Path:
    path = Path(value.replace('\\', '/'))
    return path if path.is_absolute() else user_data / path


class _Budget:
    """Shared inventory and decompressed-read limits for one diagnostic command."""
    def __init__(self):
        self.used = 0
        self.inventory_entries = 0

    def count_entries(self, count):
        self.inventory_entries += count
        if self.inventory_entries > MAX_FILES:
            raise ValueError(f'Mod inventory exceeds entry limit ({MAX_FILES})')

    def check(self, declared: int, cap: int):
        if declared > cap:
            raise ValueError(f'File exceeds per-file read limit ({cap} bytes)')
        if declared > MAX_TOTAL_BYTES - self.used:
            raise ValueError(f'Aggregate read budget exhausted ({MAX_TOTAL_BYTES} bytes)')

    def chunks(self, stream, declared: int, cap: int):
        self.check(declared, cap)
        actual = 0
        while True:
            # The extra byte detects a growing file or misleading archive metadata.
            request = min(1024 * 1024, cap - actual + 1, MAX_TOTAL_BYTES - self.used + 1)
            chunk = stream.read(max(1, request))
            if not chunk:
                break
            actual += len(chunk)
            self.used += len(chunk)
            if actual > cap:
                raise ValueError(f'Actual file read exceeds per-file limit ({cap} bytes)')
            if self.used > MAX_TOTAL_BYTES:
                raise ValueError(f'Actual read exceeds aggregate budget ({MAX_TOTAL_BYTES} bytes)')
            yield chunk


def _hash_stream(stream, declared: int, budget: _Budget) -> str:
    h = hashlib.sha256()
    for chunk in budget.chunks(stream, declared, MAX_HASH_BYTES):
        h.update(chunk)
    return h.hexdigest()


class _ModFiles:
    def __init__(self, path: Path, archive: bool = False, budget: _Budget | None = None):
        self.root = path
        self.budget = budget if budget is not None else _Budget()
        if path.is_symlink() or path.is_junction():
            raise ValueError(f'Mod source is a link: {path}')
        if not path.exists():
            raise FileNotFoundError(path)
        self.zip = zipfile.ZipFile(path) if archive else None
        self.files = {}
        self.skipped_roots = Counter()
        if self.zip:
            try:
                self._inventory_zip()
            except BaseException:
                self.zip.close()
                raise
        else:
            self._inventory_directory()

    def _inventory_zip(self):
        members = self.zip.infolist()
        self.budget.count_entries(len(members))
        seen = set()
        for info in members:
            name = info.filename.replace('\\', '/')
            if '..' in PurePosixPath(name).parts or name.startswith('/'):
                raise ValueError('Unsafe archive member')
            if name in seen:
                raise ValueError(f'Duplicate ZIP member: {name}')
            seen.add(name)
            root, separator, _ = name.partition('/')
            if not separator or stat.S_ISLNK(info.external_attr >> 16):
                continue
            if root not in _CONTENT_ROOTS:
                self.skipped_roots[root] += int(not info.is_dir())
            elif not info.is_dir():
                self.files[name] = info

    def _inventory_directory(self):
        pending = [(self.root, None)]
        while pending:
            folder, root = pending.pop()
            with os.scandir(folder) as entries:
                for entry in entries:
                    self.budget.count_entries(1)
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        child_root = root or entry.name
                        pending.append((entry.path, child_root))
                        if root is None and child_root not in _CONTENT_ROOTS:
                            self.skipped_roots[child_root] = 0
                    elif root and entry.is_file(follow_symlinks=False):
                        if root in _CONTENT_ROOTS:
                            file = Path(entry.path)
                            self.files[file.relative_to(self.root).as_posix()] = file
                        else:
                            self.skipped_roots[root] += 1

    def coverage(self, limit):
        roots = sorted(self.skipped_roots)[:limit]
        return {'skipped_root_count': len(self.skipped_roots),
                'skipped_roots': [{'root': root, 'file_count': self.skipped_roots[root]} for root in roots]}

    def close(self):
        if self.zip:
            self.zip.close()

    def size(self, name):
        item = self.files[name]
        return item.file_size if self.zip else item.stat().st_size

    def read(self, name):
        size = self.size(name)
        self.budget.check(size, MAX_TEXT)
        with self.open(name) as stream:
            data = b''.join(self.budget.chunks(stream, size, MAX_TEXT))
        return data

    def open(self, name):
        return self.zip.open(self.files[name]) if self.zip else self.files[name].open('rb')

    def digest(self, name):
        size = self.size(name)
        self.budget.check(size, MAX_HASH_BYTES)
        with self.open(name) as stream:
            return _hash_stream(stream, size, self.budget)


def conflicts(game: Path, user_data: Path, limit: int = 20) -> dict:
    """Inspect enabled mods in dlc_load order without altering launcher or mods."""
    game, user_data = Path(game), Path(user_data)
    limit = _limit(limit)
    enabled = json.loads((user_data / 'dlc_load.json').read_text(encoding='utf-8-sig')).get('enabled_mods', [])
    inventories, mods, warnings = [], [], []
    by_file, by_object = defaultdict(list), defaultdict(list)
    replacements = []
    budget = _Budget()
    try:
        for order, name in enumerate(enabled):
            try:
                descriptor = _descriptor(_resolve(name, user_data))
                if not descriptor.get('path') and not descriptor.get('archive'):
                    raise ValueError('Descriptor has no path or archive')
                is_archive = not descriptor.get('path')
                value = descriptor['archive' if is_archive else 'path'][-1]
                path = _resolve(value, user_data)
                if not path.exists():
                    raise ValueError(f'Mod source missing: {path}')
                inventory = _ModFiles(path, archive=is_archive, budget=budget)
                inventories.append(inventory)
                label = descriptor.get('name', [name])[-1]
                mods.append({'descriptor': name, 'name': label, 'order': order, 'file_count': len(inventory.files),
                             **inventory.coverage(limit)})
                for replaced in descriptor.get('replace_path', []):
                    replacements.append({'mod': name, 'path': replaced, 'order': order})
                for relative in sorted(inventory.files):
                    try:
                        digest = inventory.digest(relative)
                    except (OSError, ValueError, zipfile.BadZipFile) as error:
                        warnings.append(f'{name}/{relative}: skipped: {error}')
                        continue
                    record = {'mod': name, 'order': order, 'file': relative,
                              'sha256': digest}
                    by_file[relative.casefold()].append(record)
                    # Heuristic only: many categories (events, defines, on_actions) have
                    # specialised identities/merging. Restrict to common leaf categories.
                    parts = relative.split('/')
                    if len(parts) >= 3 and parts[0] == 'common' and relative.endswith('.txt'):
                        if parts[1] in {'defines', 'on_actions', 'scripted_variables', 'inline_scripts'}:
                            continue
                        try:
                            body = inventory.read(relative).decode('utf-8-sig', errors='replace')
                            keys = set()
                            for obj in index_tools.definitions(body):
                                if body[obj.end - 1] != '}':
                                    continue
                                key = index_tools.definition_key(body, obj, relative)
                                if key is None:
                                    warnings.append(f'{name}/{relative}:{obj.line}: missing or unsupported definition key')
                                else:
                                    keys.add(key)
                            for key in keys:
                                by_object[(str(PurePosixPath(relative).parent), key)].append(record)
                        except ValueError as error:
                            warnings.append(f'{name}/{relative}: {error}')
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                warnings.append(f'{name}: {error}')
        file_collisions = []
        for key, entries in sorted(by_file.items()):
            if len({x['mod'] for x in entries}) < 2:
                continue
            identical = len({x['sha256'] for x in entries}) == 1
            file_collisions.append({'file': entries[0]['file'], 'kind': 'identical' if identical else 'different',
                                    'mods': [x['mod'] for x in entries][:limit],
                                    'last_in_load_order': entries[-1]['mod'],
                                    'winner_is_unverified': True})
        object_collisions = []
        for (category, key), entries in sorted(by_object.items()):
            if len({x['mod'] for x in entries}) > 1 and len({x['file'] for x in entries}) > 1:
                object_collisions.append({'category': category, 'id': key,
                                          'definitions': [{k: x[k] for k in ('mod', 'file')} for x in entries][:limit]})
        return {'enabled_count': len(enabled), 'scanned_count': len(mods), 'mods': mods[:limit],
                'file_collision_count': len(file_collisions), 'file_collisions': file_collisions[:limit],
                'object_collision_count': len(object_collisions), 'object_collisions': object_collisions[:limit],
                'replace_path_count': len(replacements), 'replace_paths': replacements[:limit],
                'warning_count': len(warnings), 'warnings': warnings[:limit], 'game': str(game),
                'read_bytes': budget.used, 'max_file_bytes': MAX_HASH_BYTES, 'max_total_bytes': MAX_TOTAL_BYTES,
                'limitations': ['Potential overlaps only; engine merge rules and winner are not simulated.',
                                'Object IDs use the exact common subdirectory and the indexed identity for each block; events/localisation are not indexed.',
                                'Descriptor support covers scalar path/archive/replace_path; DLC archives are not inspected.',
                                'replace_path declarations are listed; folder overlap effects are not simulated.',
                                'Oversized files or exhausted aggregate read budget are skipped with warnings.']}
    finally:
        for inventory in inventories:
            inventory.close()


def diff_mod(game: Path, mod: Path, limit: int = 20) -> dict:
    """Compare mod content to installed vanilla, with at most 60 diff lines per file."""
    game, mod, limit = Path(game), Path(mod), _limit(limit)
    inventory = _ModFiles(mod, archive=mod.is_file())
    counts = Counter()
    details = []
    warnings = []
    try:
        for relative in sorted(inventory.files):
            vanilla = game / relative
            try:
                sha = inventory.digest(relative)
                base_sha = None
                if vanilla.is_file():
                    size = vanilla.stat().st_size
                    inventory.budget.check(size, MAX_HASH_BYTES)
                    with vanilla.open('rb') as stream:
                        base_sha = _hash_stream(stream, size, inventory.budget)
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                counts['skipped'] += 1
                if len(warnings) < limit:
                    warnings.append(f'{relative}: skipped: {error}')
                continue
            status = 'added' if base_sha is None else 'identical' if sha == base_sha else 'changed'
            counts[status] += 1
            if status == 'identical' or len(details) >= limit:
                continue
            item = {'file': relative, 'status': status, 'sha256': sha, 'vanilla_sha256': base_sha}
            if status == 'changed' and Path(relative).suffix.lower() in {'.txt', '.yml', '.gui', '.gfx', '.asset', '.mod'}:
                try:
                    size = vanilla.stat().st_size
                    inventory.budget.check(size, MAX_TEXT)
                    with vanilla.open('rb') as stream:
                        before = b''.join(inventory.budget.chunks(stream, size, MAX_TEXT)).decode('utf-8-sig').splitlines()
                    after = inventory.read(relative).decode('utf-8-sig').splitlines()
                    lines = list(itertools.islice(difflib.unified_diff(before, after, fromfile='vanilla/' + relative, tofile='mod/' + relative, n=2), 61))
                    # Bound each line too: generated script can have a megabyte-long line.
                    item['diff'] = [line[:300] for line in lines[:60]]
                    item['diff_truncated'] = len(lines) > 60 or any(len(line) > 300 for line in lines[:60])
                    if not lines:
                        item['note'] = 'Byte difference only (for example BOM or line endings).'
                except (ValueError, UnicodeDecodeError) as error:
                    item['note'] = str(error)
            details.append(item)
        return {'mod': str(mod), 'game': str(game), 'file_count': len(inventory.files),
                **inventory.coverage(limit),
                'counts': dict(counts), 'files': details, 'details_truncated': counts['added'] + counts['changed'] > len(details),
                'warnings': warnings, 'read_bytes': inventory.budget.used,
                'max_file_bytes': MAX_HASH_BYTES, 'max_total_bytes': MAX_TOTAL_BYTES,
                'limitations': ['Comparison is against current installed vanilla, not the mod original baseline.',
                                'Content outside known game content directories is ignored.']}
    finally:
        inventory.close()


def logs(user_data: Path, limit: int = 20, since: int = 0, *,
         page: str | None = None, budget: int = 16000) -> dict:
    """Group error.log records after a byte offset; return next_offset for polling."""
    path, limit = Path(user_data) / 'logs' / 'error.log', _limit(limit)
    if since < 0:
        raise ValueError('since must be a non-negative byte offset')
    if not path.is_file() and page is None:
        return {'path': str(path), 'missing': True, 'next_offset': 0, 'groups': [],
                'next_page': None, 'remaining_groups': 0}
    size = path.stat().st_size
    rotated = since > size
    start = 0 if rotated else since
    skipped = max(0, size - start - MAX_LOG_READ)
    start += skipped
    position = 0
    expected_hash = None
    if page is not None:
        match = re.fullmatch(r'1:(\d{1,20}):(\d{1,20}):(\d{1,20}):([a-f0-9]{64})', page)
        if not match:
            raise ValueError('Invalid log page token')
        start, end, position = map(int, match.groups()[:3])
        expected_hash = match[4]
        if not 0 <= start < end <= size or end - start > MAX_LOG_READ:
            raise ValueError('Log page range is unavailable. Restart with --since 0.')
    else:
        end = size
    with path.open('rb') as stream:
        # If caller supplies a mid-line offset, skip that partial record.
        if page is not None:
            stream.seek(start)
        elif start:
            stream.seek(start - 1)
            previous = stream.read(1)
            stream.seek(start)
            if previous != b'\n':
                stream.readline(min(MAX_LOG_READ, end - start))
        start = stream.tell()
        data = stream.read(max(0, min(MAX_LOG_READ, end - start)))
        next_offset = stream.tell()
    digest = hashlib.sha256(data).hexdigest() if page is not None else None
    if page is not None and (next_offset != end or digest != expected_hash):
        raise ValueError('Log page contents changed. Restart with --since 0.')
    # Keep a trailing unfinished record for the next invocation.
    if data and not data.endswith(b'\n'):
        split = data.rfind(b'\n') + 1
        next_offset -= len(data) - split
        data = data[:split]
    counts, samples = Counter(), {}
    records = []
    pending = []
    lines = data.decode('utf-8-sig', errors='replace').splitlines()
    has_headers = any(re.match(r'^\[\d{2}:\d{2}:\d{2}\]', line) for line in lines)
    for line in lines:
        if not line.strip():
            continue
        if pending and (not has_headers or re.match(r'^\[\d{2}:\d{2}:\d{2}\]', line)):
            records.append(pending)
            pending = []
        pending.append(line)
    if pending:
        records.append(pending)
    for record in records:
        # Group by header, with bounded multiline context. Dumped braces are not errors.
        message = re.sub(r'^\[\d{2}:\d{2}:\d{2}\]\s*', '', record[0]).strip()
        key = hashlib.sha256(message.encode('utf-8')).hexdigest()
        counts[key] += 1
        samples[key] = (message + ('\n' + '\n'.join(record[1:]) if len(record) > 1 else ''))[:1000]
    result = {'path': str(path), 'size_bytes': size, 'since': since, 'next_offset': next_offset,
            'rotation_or_truncation_detected': rotated, 'skipped_bytes': skipped,
            'line_count': len(lines), 'record_count': sum(counts.values()), 'group_count': len(counts),
            'groups': [],
            'limitations': ['Byte offset detects truncation only when the file became smaller; same-size replacement is not detectable.',
                            'Trailing incomplete lines are retained for the next offset query; continuation-only reads cannot recover a previous record header.',
                            'At most the latest 8 MiB is read; timestamps HH:MM:SS are removed for grouping.']}
    if page is not None and not 0 < position < len(counts):
        raise ValueError('Invalid log page position')
    digest = digest or hashlib.sha256(data).hexdigest()

    def set_cursor(consumed):
        remaining = len(counts) - consumed
        result['remaining_groups'] = remaining
        result['next_page'] = (
            f'1:{start}:{next_offset}:{consumed}:{digest}' if remaining else None
        )

    set_cursor(position)
    for key, count in counts.most_common()[position:position + limit]:
        group = {'count': count, 'message': samples[key]}
        result['groups'].append(group)
        set_cursor(position + len(result['groups']))
        if len(json.dumps(result, ensure_ascii=False)) <= budget:
            continue
        if len(result['groups']) > 1:
            result['groups'].pop()
            set_cursor(position + len(result['groups']))
            break
        group['message_truncated'] = True
        while group['message'] and len(json.dumps(result, ensure_ascii=False)) > budget:
            group['message'] = group['message'][:len(group['message']) // 2]
    if len(json.dumps(result, ensure_ascii=False)) > budget:
        raise ValueError('Log metadata exceeds output budget')
    return result
