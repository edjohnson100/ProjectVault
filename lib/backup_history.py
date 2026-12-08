"""
Local backup history, per cloud file: when a backup last wrote it, which formats, and which
cloud version it was. Stored in backup_history.json (per machine, gitignored), keyed by
DataFile id, separate from the catalog so re-indexing never wipes it.

Nothing here touches the designs or the cloud; it is the "last backup" record that would
otherwise have needed a changelog entry saved into each model.

Shape per file: {'checked': epoch, 'runs': [{'when': epoch, 'formats': ['F3D', ...],
'version': n, 'dest': folder}, ...]} (newest last, capped at MAX_RUNS).
'files' is {format: local path} as of the latest run (used to spot a renamed or moved design: the
same id arriving at a new path means the old file is superseded, see orphans.py).
'checked' is the last time a backup confirmed the local files were current, even if it
exported nothing.
"""
import json
import os

from . import datastore

HISTORY_NAME = 'backup_history.json'  # lives in the active data folder (see datastore.py)
HISTORY_VERSION = 1
MAX_RUNS = 10


def load():
    """{file_id: history dict}. Missing or unreadable file -> empty."""
    try:
        with open(datastore.path(HISTORY_NAME), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict) or data.get('version') != HISTORY_VERSION:
        return {}
    files = data.get('files')
    if not isinstance(files, dict):
        return {}
    # Stored paths under the destination are relative to it; callers always see absolute ones
    for entry in files.values():
        if isinstance(entry.get('files'), dict):
            entry['files'] = {k: datastore.from_stored(v) for k, v in entry['files'].items()}
        for run in entry.get('runs') or []:
            run['dest'] = datastore.from_stored(run.get('dest'))
    return files


def save(files):
    """Write atomically. `files` holds absolute paths; those under the destination are stored
    relative to it, so the folder can be moved or re-mounted. Raises datastore.DataUnavailable."""
    datastore.prepare_write()
    out = {}
    for fid, entry in files.items():
        copy = dict(entry)
        if isinstance(entry.get('files'), dict):
            copy['files'] = {k: datastore.to_stored(v) for k, v in entry['files'].items()}
        copy['runs'] = [dict(run, dest=datastore.to_stored(run.get('dest'))) for run in entry.get('runs') or []]
        out[fid] = copy
    target = datastore.path(HISTORY_NAME)
    tmp = target + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'version': HISTORY_VERSION, 'files': out}, f, separators=(',', ':'))
    os.replace(tmp, target)


def merge_and_save(exports, checked):
    """Fold one run in. `exports` is {file_id: run dict (with a 'paths' {format: path})},
    `checked` is {file_id: {'when': epoch, 'paths': {...}}}.
    Returns (error string or None, the merged history); never raises."""
    files = load()
    if not exports and not checked:
        return None, files
    try:
        for fid, run in exports.items():
            run = dict(run)
            paths = run.pop('paths', {})
            entry = files.setdefault(fid, {'checked': 0, 'runs': []})
            entry['runs'] = (entry.get('runs', []) + [run])[-MAX_RUNS:]
            entry['checked'] = max(entry.get('checked', 0), run['when'])
            entry.setdefault('files', {}).update(paths)
        for fid, item in checked.items():
            entry = files.setdefault(fid, {'checked': 0, 'runs': []})
            entry['checked'] = max(entry.get('checked', 0), item['when'])
            entry.setdefault('files', {}).update(item.get('paths', {}))
        save(files)
        return None, files
    except Exception as err:
        return str(err), files


def last_run(entry):
    runs = (entry or {}).get('runs') or []
    return runs[-1] if runs else None
