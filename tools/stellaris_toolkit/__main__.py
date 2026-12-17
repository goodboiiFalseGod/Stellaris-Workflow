"""Bounded JSON CLI. No game, save, mod, or Launcher data is modified."""
from __future__ import annotations

import argparse
import json
import sys
import sqlite3
import zipfile
from pathlib import Path

from . import index_tools
from .script_queries import EMPIRES, JOBS, MINING_VARIANTS


def bounded(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError('Choose a limit from 1 to 100')
    return number


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, default=root)
    parser.add_argument('--user-data', type=Path)
    parser.add_argument('--db', type=Path)
    parser.add_argument('--pretty', action='store_true')
    parser.add_argument('--max-output-chars', type=int, default=16000)
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('index', help='Build/refresh index of loose vanilla data and enabled mods')
    build.add_argument('--force', action='store_true')
    sub.add_parser('status')
    search = sub.add_parser('search', help='Find definitions by ID or RU/EN name')
    search.add_argument('query')
    search.add_argument('--category')
    search.add_argument('--limit', type=bounded, default=10)
    loc = sub.add_parser('loc', help='Find raw RU/EN localisation by ID or text')
    loc.add_argument('query')
    loc.add_argument('--language', choices=['russian', 'english'])
    loc.add_argument('--limit', type=bounded, default=10)
    show = sub.add_parser('show', help='Read only one indexed object, with source location')
    show.add_argument('key')
    show.add_argument('--limit', type=bounded, default=3)
    show.add_argument('--chars', type=int, default=3000)
    refs = sub.add_parser('refs')
    refs.add_argument('key')
    refs.add_argument('--limit', type=bounded, default=20)
    job = sub.add_parser('job-output', help='Inspect direct production for technician, mining and alloy jobs')
    job.add_argument('job', choices=JOBS)
    job.add_argument('--empire', required=True, choices=EMPIRES)
    job.add_argument('--nomadic', action='store_true')
    job.add_argument('--compare-nomadic', action='store_true')
    job.add_argument('--energy-requisitorium', choices=['yes', 'no'])
    job.add_argument('--material-requisitorium', choices=['yes', 'no'])
    job.add_argument('--catalytic', choices=['yes', 'no'])
    job.add_argument('--mining-variant', choices=MINING_VARIANTS)
    job.add_argument('--resource', choices=['energy', 'minerals', 'alloys', 'food'])
    job.add_argument('--source', help='Select a source with the path:line selector from an ambiguous result')
    event = sub.add_parser('event-options', help='Inspect all immediate choices and static transitions')
    event.add_argument('event')
    event.add_argument('--source', help='Select a source with the path:line selector from an ambiguous result')
    conflict = sub.add_parser('conflicts')
    conflict.add_argument('--limit', type=bounded, default=20)
    diff = sub.add_parser('diff-mod')
    diff.add_argument('mod', type=Path)
    diff.add_argument('--limit', type=bounded, default=20)
    logs = sub.add_parser('logs')
    logs.add_argument('--limit', type=bounded, default=20)
    log_cursor = logs.add_mutually_exclusive_group()
    log_cursor.add_argument('--since', type=int, default=0, help='Byte offset for new records')
    log_cursor.add_argument('--page', help='Next page token from the preceding result')
    save = sub.add_parser('save-summary')
    save.add_argument('save', type=Path)
    extract = sub.add_parser('save-extract')
    extract.add_argument('save', type=Path)
    extract.add_argument('section')
    extract.add_argument('--chars', type=int, default=2000)
    compare = sub.add_parser('save-compare')
    compare.add_argument('before', type=Path)
    compare.add_argument('after', type=Path)
    find_save = sub.add_parser('save-find', help='Find saves by ZIP metadata date')
    find_save.add_argument('date')
    find_save.add_argument('--campaign', help='Match a campaign directory or metadata name')
    report = sub.add_parser('report-find', help='Find XLSX reports by path, sheet names or headings')
    report.add_argument('query')
    args = parser.parse_args(argv)
    try:
        if not 2000 <= args.max_output_chars <= 200000:
            raise ValueError('--max-output-chars must be between 2000 and 200000')
        if hasattr(args, 'chars') and not 1 <= args.chars <= 20000:
            raise ValueError('--chars must be between 1 and 20000')
        if hasattr(args, 'since') and args.since < 0:
            raise ValueError('--since cannot be negative')
        game = args.game.resolve()
        user_data = args.user_data
        if user_data is None:
            userdir = game / 'userdir.txt'
            user_data = Path(userdir.read_text(encoding='utf-8-sig').strip()) if userdir.exists() else Path.home() / 'Documents/Paradox Interactive/Stellaris'
            if not user_data.is_absolute():
                user_data = game / user_data
        db = args.db or game / '.tools/stellaris-toolkit/index.sqlite'
        command = args.command
        if command == 'index':
            result = index_tools.build(game, user_data, db, args.force)
        elif command == 'status':
            result = index_tools.status(db)
        elif command == 'search':
            result = index_tools.search(db, args.query, args.limit, args.category)
        elif command == 'loc':
            result = index_tools.localise(db, args.query, args.limit, args.language)
        elif command == 'show':
            result = index_tools.show(db, args.key, args.limit, args.chars)
        elif command == 'refs':
            result = index_tools.references(db, args.key, args.limit)
        elif command in ('job-output', 'event-options'):
            from . import script_queries
            if command == 'job-output':
                result = script_queries.job_output(db, args.job, args.empire, args.nomadic,
                                                   args.compare_nomadic, args.source,
                                                   args.energy_requisitorium,
                                                   material_requisitorium=args.material_requisitorium,
                                                   catalytic=args.catalytic,
                                                   mining_variant=args.mining_variant,
                                                   resource=args.resource)
            else:
                result = script_queries.event_options(db, args.event, args.source)
        elif command in ('save-find', 'report-find'):
            from . import file_queries
            result = (file_queries.save_find(
                user_data, args.date, args.campaign,
                cache_path=game / '.tools/stellaris-toolkit/save-meta.sqlite')
                      if command == 'save-find' else file_queries.report_find(game, args.query))
        elif command.startswith('save-'):
            from . import save_tools
            if command == 'save-summary':
                from . import cache_tools
                result = cache_tools.summary(args.save, game / '.tools/stellaris-toolkit/save-cache')
            elif command == 'save-extract':
                result = save_tools.extract(args.save, args.section, args.chars)
            else:
                result = save_tools.compare(args.before, args.after)
        else:
            from . import mod_tools
            if command == 'conflicts':
                result = mod_tools.conflicts(game, user_data, args.limit)
            elif command == 'diff-mod':
                result = mod_tools.diff_mod(game, args.mod, args.limit)
            else:
                result = mod_tools.logs(user_data, args.limit, args.since, page=args.page,
                                        budget=args.max_output_chars)
        from .output_tools import compact
        output = compact(result, args.max_output_chars)
        if args.pretty:
            pretty = json.dumps(json.loads(output), ensure_ascii=False, indent=2)
            if len(pretty) <= args.max_output_chars:
                output = pretty
        print(output)
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, zipfile.BadZipFile) as exc:
        print(json.dumps({'error': str(exc), 'command': args.command}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
