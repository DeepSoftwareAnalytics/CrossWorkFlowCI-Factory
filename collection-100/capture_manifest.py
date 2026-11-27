"""Read both stored formats of Actions capture manifests without changing the archive."""
import json
import re


def read_entries(manifest):
    rows = json.loads(manifest.read_bytes())
    if not isinstance(rows, list):
        raise ValueError('Expected a list of run records')
    normalized = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f'Run record {i} is not an object')
        path = row.get('path') or row.get('workflow')
        if (not isinstance(path, str) or not path.strip()
                or (row.get('workflow') and row['workflow'] != path)
                or row.get('side') not in ('fault', 'repair')
                or not re.fullmatch('[0-9a-f]{40}', str(row.get('head', '')))):
            raise ValueError(f'Invalid workflow path, side or head in run record {i}')
        normalized.append(dict(row, path=path))
    return normalized
