"""
Where ProjectVault keeps its local data files (catalog.json, design_stats.json,
backup_history.json): one data folder per backup destination, at
<destination>/!ProjectVault_Data/, so a backup, its search index and its history travel
together and different backups never mix.

Until a destination is chosen the files stay where v2.3 and earlier kept them (the add-in
folder), so nothing changes for an existing install until the user picks a location.

Pure of palette and Fusion concerns. Only plain reads of module state happen on server
threads (the browser Search view); the state is only changed from the main thread.
"""
import json
import os
import shutil
import time

DATA_DIR_NAME = '!ProjectVault_Data'
META_NAME = 'meta.json'
DATA_FORMAT = 1
DATA_FILES = ('catalog.json', 'design_stats.json', 'backup_history.json')
LEGACY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DataUnavailable(Exception):
    """The chosen backup location is not reachable (drive not mounted, folder deleted)."""


_state = {'dest': ''}


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def set_destination(dest):
    """Make `dest` the active backup location ('' = none chosen: use the legacy add-in folder)."""
    _state['dest'] = os.path.normpath(dest) if (dest or '').strip() else ''


def destination():
    return _state['dest']


def is_chosen():
    return bool(_state['dest'])


def is_available():
    """True when a location is chosen and reachable, or when none is chosen (legacy mode)."""
    return (not _state['dest']) or os.path.isdir(_state['dest'])


def data_dir():
    return os.path.join(_state['dest'], DATA_DIR_NAME) if _state['dest'] else LEGACY_DIR


def path(name):
    """Full path of one data file in the active location."""
    return os.path.join(data_dir(), name)


def prepare_write():
    """Make sure the active data folder can be written. Never creates the destination itself
    (a stale or unmounted location must not be silently re-created); only the data folder."""
    if not _state['dest']:
        return
    if not os.path.isdir(_state['dest']):
        raise DataUnavailable(f"The backup location is not available: {_state['dest']}")
    os.makedirs(data_dir(), exist_ok=True)


def is_under(child, parent):
    """True when `child` is `parent` or inside it (case-insensitive on Windows, no exceptions)."""
    if not child or not parent:
        return False
    try:
        c, p = _key(child), _key(parent)
    except Exception:
        return False
    return c == p or c.startswith(p.rstrip('\\/') + os.sep)


# ------------------------------------------------------------------------------
# Relative paths: history stores paths under the destination relative to it, so moving or
# re-mounting the backup folder (new drive letter) does not break "where was this written".
# ------------------------------------------------------------------------------
def to_stored(p):
    if not p or not _state['dest'] or not os.path.isabs(p) or not is_under(p, _state['dest']):
        return p
    return os.path.relpath(p, _state['dest']).replace('\\', '/')


def from_stored(p):
    if not p or not _state['dest'] or os.path.isabs(p):
        return p
    return os.path.normpath(os.path.join(_state['dest'], p))


# ------------------------------------------------------------------------------
# First use of a location: seed it from the old add-in-folder files
# ------------------------------------------------------------------------------
def _read_json(file_path):
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(file_path, data):
    tmp = file_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, separators=(',', ':'))
    os.replace(tmp, file_path)


def _history_entry_belongs(entry, dest):
    for run in (entry or {}).get('runs') or []:
        if is_under(run.get('dest'), dest):
            return True
    return any(is_under(p, dest) for p in ((entry or {}).get('files') or {}).values())


def initialize(dest, first_ever=False):
    """Create the data folder for `dest` if it has none yet, seeding it from the legacy files.

    The history is filtered to files this destination actually holds. The catalog and stats are
    cloud-derived, so they are seeded only when the old add-in backed up to this destination, or
    on the very first location ever chosen (so an existing index is not lost). Legacy files are
    copied, never moved. Returns {'created': bool, 'seeded': [names]}; raises DataUnavailable."""
    if not dest or not os.path.isdir(dest):
        raise DataUnavailable(f'The backup location is not available: {dest}')
    folder = os.path.join(dest, DATA_DIR_NAME)
    meta_path = os.path.join(folder, META_NAME)
    if os.path.isfile(meta_path):
        return {'created': False, 'seeded': []}
    os.makedirs(folder, exist_ok=True)
    seeded = []

    legacy_history = _read_json(os.path.join(LEGACY_DIR, 'backup_history.json'))
    kept = {}
    if isinstance(legacy_history, dict) and isinstance(legacy_history.get('files'), dict):
        kept = {fid: entry for fid, entry in legacy_history['files'].items() if _history_entry_belongs(entry, dest)}
        if kept:
            # Same relative-path form the history module writes
            for entry in kept.values():
                entry['files'] = {k: _rel_to(dest, v) for k, v in (entry.get('files') or {}).items()}
                for run in entry.get('runs') or []:
                    run['dest'] = _rel_to(dest, run.get('dest'))
            _write_json(os.path.join(folder, 'backup_history.json'),
                        {'version': legacy_history.get('version', 1), 'files': kept})
            seeded.append('backup_history.json')
    if kept or first_ever:
        for name in ('catalog.json', 'design_stats.json'):
            source = os.path.join(LEGACY_DIR, name)
            if os.path.isfile(source):
                shutil.copyfile(source, os.path.join(folder, name))
                seeded.append(name)
    _write_json(meta_path, {'format': DATA_FORMAT, 'created': int(time.time()), 'seeded': seeded})
    return {'created': True, 'seeded': seeded}


def _rel_to(dest, p):
    if not p or not os.path.isabs(p) or not is_under(p, dest):
        return p
    return os.path.relpath(p, dest).replace('\\', '/')
