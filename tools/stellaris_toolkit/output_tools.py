"""Keep JSON valid while enforcing an explicit output character budget."""
import json


def compact(result: dict, budget: int = 16000) -> str:
    text = json.dumps(result, ensure_ascii=False)
    if len(text) <= budget:
        return text
    result = json.loads(text)
    cuts = set()
    original_length = len(text)
    while len(json.dumps(result, ensure_ascii=False)) > budget - 400:
        candidates = []

        def visit(parent, key, value, path):
            if isinstance(value, str) and len(value) > 256:
                candidates.append((len(value), parent, key, value, path))
            elif isinstance(value, list):
                if len(value) > 1:
                    candidates.append((len(json.dumps(value, ensure_ascii=False)), parent, key, value, path))
                for i, item in enumerate(value):
                    visit(value, i, item, path + f'[{i}]')
            elif isinstance(value, dict):
                for k, item in value.items():
                    visit(value, k, item, path + '.' + k)

        visit(None, None, result, '$')
        if not candidates:
            break
        _, parent, key, value, path = max(candidates, key=lambda item: item[0])
        parent[key] = value[:max(1, len(value) // 2)] if isinstance(value, list) else value[:max(256, len(value) // 2)]
        cuts.add(path)
    result['_output'] = {'truncated': True, 'original_characters': original_length,
                         'trimmed_fields': sorted(cuts)[:8],
                         'hint': 'Narrow the query or raise --max-output-chars to inspect omitted data.'}
    text = json.dumps(result, ensure_ascii=False)
    if len(text) > budget:
        # Unusual schemas with thousands of short dictionary keys still stay bounded.
        text = json.dumps({'_output': {'truncated': True, 'original_characters': original_length,
                                     'hint': 'Result exceeds budget; narrow the query or raise --max-output-chars.'}}, ensure_ascii=False)
    return text
