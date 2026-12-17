"""Read job production and event choices from exact indexed script blocks."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path, PurePosixPath

from . import index_tools
from .script_parser import EVENT_CALLS, parse as _parse, scalar as _scalar


EMPIRES = ('regular', 'machine', 'hive', 'machine-intelligence')
_JOB_DATA = {
    'technician': ('energy', False),
    'technician_drone': ('energy', True),
    'miner': ('minerals', False),
    'mining_drone': ('minerals', True),
    'foundry': ('alloys', False),
    'fabricator': ('alloys', True),
}
_JOB_ALIASES = {'tech_drone': 'technician_drone', 'metallurgist': 'foundry'}
JOBS = (*_JOB_DATA, *_JOB_ALIASES)
MINING_VARIANTS = ('standard', 'scrap', 'cave-cleaner', 'turtle', 'volcanic')
_MINING_TRIGGERS = ('miner_is_scrap_miner_trigger', 'miner_is_cave_cleaner_trigger',
                    'miner_is_turtle_miner_trigger', 'miner_is_thermoforger_trigger')
_MINING_DEPOSITS = {'d_space_ship_graveyard': None, 'd_fallen_orbital_shipyard': None,
                    'd_cave_shroom_veins': 'cave-cleaner', 'd_turtle_miner': 'turtle'}
_MINING_CLASSES = {'pc_shattered_ring_habitable': 'scrap', 'pc_volcanic': 'volcanic'}
_CONDITION_FLAGS = {
    ('has_carrier_flag', 'has_energy_requisitorium'): '--energy-requisitorium',
    ('has_carrier_flag', 'has_material_requisitorium'): '--material-requisitorium',
}
_YES_NO = {'yes': True, 'no': False}
DEFINITIONS = '''
    SELECT o.key,o.category,o.line,f.path,f.source,f.mtime,f.size,
           substr(f.body,o.start+1,o.end-o.start) AS text
    FROM objects o JOIN files f ON f.id=o.file_id
    WHERE o.key=? AND o.category=?
    ORDER BY f.path,o.line
'''


def _source(row):
    return {key: row[key] for key in ('path', 'line', 'source')}


def _stale(row):
    try:
        stat = Path(row['path']).stat()
    except FileNotFoundError:
        return True
    return (stat.st_mtime_ns, stat.st_size) != (row['mtime'], row['size'])


def _choices(conn, key, category, source):
    rows = list(conn.execute(DEFINITIONS, (key, category)))
    if source and rows:
        rows = [row for row in rows
                if f"{row['path']}:{row['line']}".casefold() == source.casefold()]
    if not rows:
        raise ValueError(f'No indexed definition for {key!r} in {category} for the selected source')
    return rows


def _ambiguity(key, rows):
    return {
        'key': key, 'ambiguous': True,
        'choices': [dict(_source(row), selector=f"{row['path']}:{row['line']}") for row in rows],
        'hint': 'Pass the selector to --source. Engine override rules are not evaluated.',
    }


def _children(entry):
    return entry.value if isinstance(entry.value, list) else []


def _code(row, entry):
    return {'line': row['line'] + row['text'].count('\n', 0, entry.start),
            'script': row['text'][entry.start:entry.end]}


def _inline_call(row, entry):
    fields = _children(entry)
    paths = [field.value for field in fields if field.key == 'script']
    path = entry.value if isinstance(entry.value, str) else (
        paths[0] if len(paths) == 1 and isinstance(paths[0], str) else None
    )
    location = _code(row, entry)
    return dict(location, source=dict(_source(row), line=location['line']), template=path,
                parameters=[(field.key, field.value if isinstance(field.value, str)
                             else _code(row, field)['script'])
                            for field in fields if field.key != 'script'])


def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def _production_variable(conn, scopes, key):
    local = [candidate for row in scopes for candidate in conn.execute(DEFINITIONS, (key, row['category']))
             if candidate['path'] == row['path']]
    variables = local or list(conn.execute(DEFINITIONS, (key, 'common/scripted_variables')))
    if len(variables) != 1:
        return None, None
    variable = variables[0]
    parsed = _parse(variable['text'])
    amount = _number(parsed[0].value) if parsed and not _stale(variable) else None
    return amount, _source(variable)


@dataclass(frozen=True)
class _JobContext:
    empire: str
    nomadic: bool
    energy_requisitorium: bool | None = None
    material_requisitorium: bool | None = None
    catalytic: bool | None = None
    mining_variant: str | None = None
    scripted_triggers: dict = field(default_factory=dict)


def _job_test(entry, context, scope='job'):
    if entry.op != '=':
        return None
    key, value = entry.key, entry.value
    if isinstance(value, list):
        if scope == 'job' and key in ('owner', 'owner?', 'colony', 'colony?'):
            return _all(_job_test(child, context, key.rstrip('?')) for child in value)
        if key in ('AND', 'OR', 'NOR', 'NOT') and value:
            results = [_job_test(child, context, scope) for child in value]
            if key == 'AND':
                return _all(results)
            if key == 'OR':
                return _any(results)
            if key == 'NOR':
                return _inverse(_any(results))
            if len(results) == 1:
                return _inverse(results[0])
        return None
    if scope == 'job' and key == 'has_carrier_flag':
        return {'has_energy_requisitorium': context.energy_requisitorium,
                'has_material_requisitorium': context.material_requisitorium}.get(value)
    if scope == 'job' and key == 'exists' and value == 'owner':
        return True
    if scope == 'colony' and context.mining_variant is not None:
        if key in _MINING_TRIGGERS and value in _YES_NO:
            result = context.scripted_triggers.get(key)
            return result if value == 'yes' else _inverse(result)
        if key == 'has_deposit' and value in _MINING_DEPOSITS:
            return context.mining_variant == _MINING_DEPOSITS[value]
        if key == 'is_planet_class' and value in _MINING_CLASSES:
            return context.mining_variant == _MINING_CLASSES[value]
    values = {}
    if scope == 'owner':
        empire = context.empire
        values = {'is_robot_empire': empire in ('machine', 'machine-intelligence'),
                  'is_gestalt': empire in ('hive', 'machine-intelligence'),
                  'is_hive_empire': empire == 'hive',
                  'is_machine_empire': empire == 'machine-intelligence',
                  'is_nomadic': context.nomadic,
                  'is_catalytic_empire': context.catalytic}
    elif scope == 'job':
        values = {'industrial_jobs_are_catalytic_trigger': context.catalytic}
    if value in _YES_NO and values.get(key) is not None:
        return values[key] == _YES_NO[value]
    return None


def _all(values):
    values = list(values)
    if False in values:
        return False
    return None if None in values else True


def _any(values):
    if True in values:
        return True
    return None if None in values else False


def _inverse(value):
    return None if value is None else not value


def _production_scenario(terms, context):
    known = 0
    statuses = []
    for gates, amount, supported in terms:
        applies = _all(_job_test(gate, context)
                       for _, block in gates for gate in _children(block))
        if applies is False:
            statuses.append('excluded')
        elif applies is None or amount is None or not supported:
            statuses.append('unknown')
        else:
            known += amount
            statuses.append('applied')
    return {'nomadic': context.nomadic, 'known_subtotal': known,
            'total': None if 'unknown' in statuses else known, 'term_statuses': statuses}


def _inline_resources(conn, entry):
    if not isinstance(entry.value, str) or not entry.value or '\\' in entry.value:
        return None, 'unsupported_call'
    script = PurePosixPath(entry.value)
    if script.is_absolute() or '..' in script.parts:
        return None, 'unsupported_path'
    relative = 'common/inline_scripts/' + script.as_posix() + '.txt'
    rows = list(conn.execute('''
        SELECT path,source,mtime,size,body AS text,error,1 AS line
        FROM files WHERE relative=? ORDER BY path
    ''', (relative,)))
    if not rows:
        return None, 'template_missing'
    if len(rows) != 1:
        return None, 'template_ambiguous'
    if rows[0]['error']:
        return None, 'template_index_error'
    if _stale(rows[0]):
        return None, 'template_stale'
    return dict(rows[0], category=relative.rpartition('/')[0]), None


def _mining_triggers(conn, empire, variant):
    results = {}
    context = _JobContext(empire, False, mining_variant=variant)
    if variant:
        for key in _MINING_TRIGGERS:
            rows = list(conn.execute(DEFINITIONS, (key, 'common/scripted_triggers')))
            if len(rows) == 1 and not _stale(rows[0]):
                body = _children(_parse(rows[0]['text'])[0])
                if body:
                    results[key] = _all(_job_test(entry, context, 'colony') for entry in body)
    return results


def _production_terms(conn, row, resource, job_body):
    blocks, terms = [], []
    unresolved = []

    def resolve_inline(source, entry, callers, gates):
        scopes = (*callers, source)
        inline, reason = (_inline_resources(conn, entry) if len(scopes) < 20
                          else (None, 'depth_limit'))
        if inline and all(inline['path'] != scope['path'] for scope in scopes):
            return inline
        unresolved.append(dict(_inline_call(source, entry), reason='cycle' if inline else reason))
        add(source, entry, gates, None, False)
        return None

    def add(source, entry, gates, amount, supported, **details):
        conditions = [dict(_code(gate_source, gate), **(
            {'path': gate_source['path']} if gate_source['path'] != row['path'] else {}
        )) for gate_source, gate in gates]
        block = dict(_code(source, entry), **{resource: amount}, conditions=conditions, **details)
        if source['path'] != row['path']:
            block['source'] = dict(_source(source), line=block['line'])
        inputs = set()
        for _, gate in gates:
            stack = _children(gate).copy()
            while stack:
                test = stack.pop()
                if isinstance(test.value, str):
                    if (parameter := _CONDITION_FLAGS.get((test.key, test.value))):
                        inputs.add(parameter)
                    if test.key in ('is_catalytic_empire', 'industrial_jobs_are_catalytic_trigger'):
                        inputs.add('--catalytic')
                    if (test.key in _MINING_TRIGGERS
                            or test.key == 'has_deposit' and test.value in _MINING_DEPOSITS
                            or test.key == 'is_planet_class' and test.value in _MINING_CLASSES):
                        inputs.add('--mining-variant')
                else:
                    stack.extend(test.value)
        if len(inputs) == 1:
            block['condition_input'] = next(iter(inputs))
        elif inputs:
            block['condition_inputs'] = sorted(inputs)
        terms.append((gates, amount, supported))
        blocks.append(block)

    def resources(source, entries, inherited=(), callers=()):
        gates = [*inherited, *((source, e) for e in entries if e.key == 'trigger')]
        for entry in entries:
            if entry.key in ('trigger', 'category', 'upkeep', 'cost'):
                continue
            if entry.key == 'inline_script':
                inline = resolve_inline(source, entry, callers, gates)
                if inline:
                    resources(inline, _parse(inline['text']), gates, (*callers, source))
            elif entry.key != 'produces':
                add(source, entry, gates, None, False)
        for production in (e for e in entries if e.key == 'produces'):
            children = _children(production)
            unresolved.extend(dict(_inline_call(source, entry), reason='unsupported_produces_inline')
                              for entry in children if entry.key == 'inline_script')
            production_gates = [*gates, *((source, e) for e in children if e.key == 'trigger')]
            modifiers = [e for e in children if e.key not in ('trigger', resource) and
                         (e.key is None or isinstance(e.value, list)
                          or e.key in ('mult', 'factor', 'inline_script'))]
            if not isinstance(production.value, list) or any(
                e.key == 'inline_script' or isinstance(e.value, list) for e in modifiers
            ):
                add(source, production, production_gates, None, False, unexpanded_production=True)
            for entry in (e for e in children if e.key == resource):
                amount = _number(entry.value)
                variable = None
                if isinstance(entry.value, str) and entry.value.startswith('@'):
                    amount, variable = _production_variable(conn, (*callers, source), entry.value)
                supported = not modifiers and entry.op == '=' and all(
                    isinstance(gate.value, list) and gate.op == '=' for _, gate in production_gates)
                details = {'variable_source': variable} if variable else {}
                if not supported:
                    details['uninterpreted_production'] = _code(source, production)
                add(source, entry, production_gates, amount, supported, **details)

    def job_entries(source, entries, callers=()):
        for entry in entries:
            if entry.key == 'resources':
                if isinstance(entry.value, list) and entry.op == '=':
                    resources(source, entry.value, callers=callers)
                else:
                    add(source, entry, (), None, False)
            elif entry.key == 'inline_script':
                inline = resolve_inline(source, entry, callers, ())
                if inline:
                    job_entries(inline, _parse(inline['text']), (*callers, source))

    job_entries(row, job_body)
    return terms, blocks, unresolved


def job_output(db, job, empire, nomadic=False, compare=False, source=None, requisitorium=None,
               *, material_requisitorium=None, catalytic=None, mining_variant=None, resource=None):
    """Evaluate direct production under explicitly selected owner and colony conditions."""
    key = _JOB_ALIASES.get(job, job)
    default_resource, gestalt = _JOB_DATA[key]
    allowed_resources = ('minerals', 'alloys', 'food') if default_resource == 'minerals' else (default_resource,)
    resource = resource or default_resource
    if resource not in allowed_resources:
        raise ValueError(f'{key} supports these resources: {", ".join(allowed_resources)}')
    if mining_variant and default_resource != 'minerals':
        raise ValueError('--mining-variant requires miner or mining_drone')
    if mining_variant in ('cave-cleaner', 'turtle') and key == 'mining_drone':
        raise ValueError(f'The {mining_variant} profile requires miner')
    with closing(index_tools.connect(db)) as conn:
        rows = _choices(conn, key, 'common/pop_jobs', source)
        if len(rows) > 1:
            return _ambiguity(key, rows)
        row = rows[0]
        body = _children(_parse(row['text'])[0])
        terms, blocks, unresolved = _production_terms(conn, row, resource, body)
        mining_triggers = _mining_triggers(conn, empire, mining_variant)
    stale = _stale(row)
    matches_empire = gestalt == (empire in ('hive', 'machine-intelligence'))
    scenarios = [
        _production_scenario(terms, _JobContext(
            empire, flag, _YES_NO.get(requisitorium), _YES_NO.get(material_requisitorium),
            _YES_NO.get(catalytic), mining_variant, mining_triggers,
        ))
        for flag in ((False, True) if compare else (nomadic,))
    ]
    if stale or not matches_empire:
        for scenario in scenarios:
            scenario['total'] = None
    base = _production_scenario([term for term in terms if not term[0]], _JobContext(empire, False))['total']
    if default_resource == 'energy':
        inputs = {'energy_requisitorium': requisitorium or 'unknown'}
    elif default_resource == 'minerals':
        inputs = {'resource': resource, 'mining_variant': mining_variant or 'unknown',
                  'material_requisitorium': material_requisitorium or 'unknown'}
        if mining_variant == 'scrap':
            inputs['mining_variant_assumption'] = 'Shattered Ring colony; other mining variants disabled.'
    else:
        inputs = {'resource': resource, 'catalytic': catalytic or 'unknown',
                  'material_requisitorium': material_requisitorium or 'unknown'}
    return {'job': job, 'key': key, 'empire': empire, 'source': _source(row), 'stale': stale,
            'job_matches_empire': matches_empire, **inputs,
            f'base_{resource}': base, f'{resource}_terms': blocks, 'scenarios': scenarios,
            'unresolved_production_sources': unresolved,
            'note': 'Direct gross job production. Base counts unconditional terms. Known subtotal counts terms whose conditions can be evaluated; eligibility, upkeep and external modifiers require game context.'}


_EVENT_CONDITIONS = {'trigger', 'allow', 'potential', 'show_trigger', 'possible',
                     'visible', 'is_valid', 'limit', 'text', 'name', 'desc',
                     'custom_tooltip', 'ai_chance', 'exclusive_trigger', 'tooltip'}
_OPTION_METADATA = _EVENT_CONDITIONS | {'default', 'exclusive', 'response_text', 'sound'}
_BRANCHES = {'if', 'else_if', 'else', 'switch', 'trigger_switch', 'while', 'random',
             'random_list', 'weighted_random_list'}
_PROJECT_CALLS = {'enable_special_project', 'abort_special_project', 'complete_special_project'}
_OPAQUE_CALLS = {'inline_script', 'fire_on_action', 'activate_on_action', 'on_action'}
_DELAY_KEYS = ('days', 'hours', 'months', 'years', 'random', 'random_days', 'random_hours')


def _localisation(conn, key):
    rows = list(conn.execute('''
        SELECT l.language,l.value,l.line,f.path,f.source FROM localisation l
        JOIN files f ON f.id=l.file_id WHERE l.key=? ORDER BY l.language,f.path,l.line
    ''', (key,)))
    return {language: [dict(row) for row in rows if row['language'] == language]
            for language in ('russian', 'english')}


def _project_sources(conn, key):
    if not key or not all(char.isalnum() or char == '_' for char in key):
        return []
    files = conn.execute('''
        SELECT f.path,f.source,f.body FROM file_search
        JOIN files f ON f.id=file_search.rowid
        WHERE file_search MATCH ? AND f.relative LIKE 'common/special_projects/%'
        ORDER BY path
    ''', (f'"{key}"',))
    return [dict(path=file['path'], source=file['source'],
                 line=file['body'].count('\n', 0, entry.start) + 1)
            for file in files for entry in _parse(file['body'])
            if entry.key == 'special_project' and _scalar(_children(entry), 'key') == key]


def _transitions(conn, row, effects, option_conditions=()):
    result = []

    def walk(entries, ancestors=()):
        for item in entries:
            key = item.key
            if key in _EVENT_CONDITIONS:
                # Tooltip blocks may contain controls/preview effects. Their text
                # does not establish that the nested commands execute.
                continue
            children = _children(item)
            kind = None
            targets = []
            if key in EVENT_CALLS or (key and key.endswith('_event') and _scalar(children, 'id')):
                kind = 'event'
                target = _scalar(children, 'id') if children else item.value
                if isinstance(target, str):
                    targets = [_source(r) for r in conn.execute(DEFINITIONS, (target, 'events'))]
            elif key in _PROJECT_CALLS:
                kind = 'special_project'
                target = (_scalar(children, 'name') or _scalar(children, 'key')) if children else item.value
                if isinstance(target, str):
                    targets = _project_sources(conn, target)
            elif key in _OPAQUE_CALLS:
                kind = 'unexpanded_dispatch'
                target = (_scalar(children, 'script') or _scalar(children, 'on_action')) if children else item.value
            elif key and conn.execute(
                "SELECT 1 FROM objects WHERE key=? AND category LIKE 'common/scripted_effects%' LIMIT 1",
                (key,),
            ).fetchone():
                kind, target = 'unexpanded_scripted_effect', key
            if kind:
                delay = {k: v for k in _DELAY_KEYS if (v := _scalar(children, k)) is not None}
                context = [{'scope': parent.key, 'line': _code(row, parent)['line'],
                            'conditions': [_code(row, gate) for gate in _children(parent)
                                           if gate.key in ('limit', 'trigger', 'triggered_weight')]}
                           for parent in ancestors]
                random = any((p.key or '').startswith(('random', 'weighted_random'))
                             for p in (*ancestors, item)) or any(k.startswith('random') for k in delay)
                conditional = bool(option_conditions) or any(
                    c['conditions'] or c['scope'] in _BRANCHES or
                    (c['scope'] or '').startswith('random_') for c in context)
                result.append(dict(_code(row, item), kind=kind, command=key,
                                   target=target if isinstance(target, str) else None, delay=delay,
                                   conditional=conditional, random=random, context=context,
                                   resolution=('indexed' if len(targets) == 1 else 'ambiguous' if targets else 'unresolved'),
                                   target_sources=targets))
            elif children:
                walk(children, (*ancestors, item))

    walk(effects)
    return result


def _labels(conn, row, entries, field):
    labels = []
    for item in (e for e in entries if e.key == field):
        key = item.value if isinstance(item.value, str) else _scalar(item.value, 'text')
        labels.append(dict(_code(row, item), key=key, text=_localisation(conn, key) if key else {},
                           conditions=[_code(row, gate) for gate in _children(item) if gate.key != 'text']))
    return labels


def event_options(db, key, source=None):
    """List immediate options and their static outgoing dispatches."""
    with closing(index_tools.connect(db)) as conn:
        rows = _choices(conn, key, 'events', source)
        if len(rows) > 1:
            return _ambiguity(key, rows)
        row = rows[0]
        body = _children(_parse(row['text'])[0])
        options = []
        unresolved = [_inline_call(row, item) for item in body if item.key == 'inline_script']
        for item in (e for e in body if e.key == 'option'):
            entries = _children(item)
            effects = [e for e in entries if e.key not in _OPTION_METADATA]
            conditions = [e for e in entries if e.key in _EVENT_CONDITIONS - {
                'name', 'text', 'desc', 'custom_tooltip', 'tooltip', 'ai_chance'}]
            options.append({
                'line': _code(row, item)['line'], 'labels': _labels(conn, row, entries, 'name'),
                'conditions': [_code(row, e) for e in conditions],
                'effects': [_code(row, e) for e in effects],
                'presentational_script': [_code(row, e) for e in entries
                                          if e.key in _OPTION_METADATA and e not in conditions
                                          and e.key != 'name'],
                'transitions': _transitions(conn, row, effects, conditions),
            })
        shared = [dict(_code(row, item), phase=item.key,
                       transitions=_transitions(conn, row, _children(item)))
                  for item in body if item.key in ('immediate', 'after')]
        return {'key': key, 'source': _source(row), 'stale': _stale(row),
                'title': _labels(conn, row, body, 'title'),
                'conditions': [_code(row, item) for item in body if item.key == 'trigger'],
                'options': options, 'shared': shared,
                'options_complete': not unresolved,
                'direct_option_count': len(options),
                'unresolved_option_source_count': len(unresolved),
                'unresolved_option_sources': unresolved,
                'note': 'Static transitions describe visible calls. Scripted effects, inline scripts and on-actions are not expanded. Scope, conditions, random branches and engine overrides are not evaluated.'}
