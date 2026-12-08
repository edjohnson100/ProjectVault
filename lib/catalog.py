"""
Local catalog of cloud files: crawl a project once, store one record per file in
catalog.json (per machine, gitignored), then search it locally and instantly.

Pure of palette concerns, like exporter.py. The crawl is a generator (one yield per folder)
so PaletteCommand can step it and let Fusion deliver a Stop click between steps. Every
cloud read is user-triggered; nothing here runs on startup.
"""
import os
import time
import json
import zipfile
import datetime

from . import exporter
from . import design_stats
from . import datastore
from . import backup_history

CATALOG_NAME = 'catalog.json'  # lives in the active data folder (see datastore.py)
CATALOG_VERSION = 1
MAX_RESULTS = 200

KINDS = ('design', 'assembly', 'drawing', 'other')
DRAWING_EXTENSIONS = ('f2d',)

_stop_requested = False


def request_stop():
    global _stop_requested
    _stop_requested = True


def clear_run_state():
    global _stop_requested
    _stop_requested = False


# ------------------------------------------------------------------------------
# Storage
# ------------------------------------------------------------------------------
def load():
    try:
        with open(datastore.path(CATALOG_NAME), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = None
    if not isinstance(data, dict) or data.get('version') != CATALOG_VERSION:
        return {'version': CATALOG_VERSION, 'projects': {}}
    data.setdefault('projects', {})
    return data


def save(data):
    """Compact JSON, written to a temp file first so a crash never leaves a half-written catalog."""
    datastore.prepare_write()
    target = datastore.path(CATALOG_NAME)
    tmp = target + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, separators=(',', ':'))
    os.replace(tmp, target)


def summary(data=None):
    """Per-project rows for the palette: name, file count, when it was indexed."""
    data = data or load()
    rows = []
    for pid, proj in data['projects'].items():
        rows.append({'id': pid, 'name': proj.get('name', ''), 'hub': proj.get('hub', ''),
                     'count': len(proj.get('files', [])), 'indexedAt': proj.get('indexedAt', 0)})
    rows.sort(key=lambda r: r['name'].lower())
    return rows


def remove_project(project_id):
    data = load()
    if project_id in data['projects']:
        del data['projects'][project_id]
        save(data)


# ------------------------------------------------------------------------------
# Crawl
# ------------------------------------------------------------------------------
def _prop(obj, name, default=None):
    """Read an optional DataFile property; one missing on this Fusion build must not fail the crawl."""
    try:
        value = getattr(obj, name)
        return default if value is None else value
    except Exception:
        return default


def classify(ext, name, has_links):
    ext = (ext or '').lower()
    if ext in exporter.DESIGN_EXTENSIONS:
        return 'assembly' if has_links else 'design'
    if ext in DRAWING_EXTENSIONS or name.lower().endswith('.f2d'):
        return 'drawing'
    return 'other'


def make_record(data_file, folder_path):
    name = data_file.name or ''
    ext = (_prop(data_file, 'fileExtension', '') or '').lower()
    has_links = bool(_prop(data_file, 'hasChildReferences', False))
    return {
        'id': _prop(data_file, 'id', ''),
        'name': name,
        'ext': ext,
        'kind': classify(ext, name, has_links),
        'folder': folder_path,
        'modified': int(_prop(data_file, 'dateModified', 0) or 0),
        'version': _prop(data_file, 'versionNumber', 0),
        'links': has_links,
    }


def crawl_project(app, project_name, on_progress=None):
    """Generator: index one project and store it. Returns a dict summary (or {'error': ...}).

    Replaces the project's previous records, and reports how many files are new, changed
    (cloud dateModified differs) or gone since the last index.
    """
    global _stop_requested
    _stop_requested = False
    try:
        if on_progress:
            on_progress('Reading the project...', 0, {})
        yield
        project = exporter.find_project(app, project_name)
        yield
        if _stop_requested:
            return {'cancelled': True, 'count': 0}
        if not project:
            return {'error': f"Project '{project_name}' was not found in the active Hub."}

        records = []
        ext_seen = {}
        started = time.perf_counter()

        def walk(folder, path):
            for data_file in folder.dataFiles:
                try:
                    rec = make_record(data_file, path)
                except Exception as e:
                    rec = None
                    ext_seen['(error: %s)' % e] = ext_seen.get('(error: %s)' % e, 0) + 1
                if rec:
                    records.append(rec)
                    key = f"{rec['ext'] or '(none)'}={rec['kind']}"
                    ext_seen[key] = ext_seen.get(key, 0) + 1
            if on_progress:
                on_progress(f"Indexing: {path or '(project root)'}", len(records), {})
            yield
            for sub in folder.dataFolders:
                if _stop_requested:
                    return
                yield from walk(sub, f"{path}/{sub.name}" if path else sub.name)
                if _stop_requested:
                    return

        yield from walk(project.rootFolder, '')
        if _stop_requested:
            return {'cancelled': True, 'count': len(records)}

        data = load()
        pid = _prop(project, 'id', project.name)
        old = {r['id']: r for r in data['projects'].get(pid, {}).get('files', [])}
        new_ids = {r['id'] for r in records}
        added = sum(1 for r in records if r['id'] not in old)
        changed = sum(1 for r in records if r['id'] in old and old[r['id']].get('modified') != r['modified'])
        removed = sum(1 for i in old if i not in new_ids)

        hub = ''
        try:
            hub = app.data.activeHub.name
        except Exception:
            pass
        data['projects'][pid] = {'name': project.name, 'hub': hub, 'indexedAt': int(time.time()),
                                 'files': records}
        save(data)
        return {'name': project.name, 'count': len(records), 'added': added, 'changed': changed,
                'removed': removed, 'first': not old, 'elapsed': time.perf_counter() - started,
                'types': ext_seen}
    finally:
        _stop_requested = False


def merge_folder_records(project, hub, start_path, records, visited, complete):
    """Fold the records a backup collected into the catalog (no extra cloud reads).

    A finished run replaces everything under `start_path` (the folder the backup started
    from; '' = whole project), so deleted files drop out. A stopped run only replaces the
    folders it fully walked (`visited`), leaving the rest of the old index alone.
    Returns an error string or None; never raises.
    """
    try:
        data = load()
        pid = _prop(project, 'id', project.name)
        proj = data['projects'].get(pid) or {'name': project.name, 'hub': hub, 'indexedAt': 0, 'files': []}

        def under_start(folder):
            return not start_path or folder == start_path or folder.startswith(start_path + '/')

        if complete:
            keep = [r for r in proj.get('files', []) if not under_start(r.get('folder', ''))]
        else:
            keep = [r for r in proj.get('files', []) if r.get('folder', '') not in visited]
        proj['files'] = keep + records
        proj['name'] = project.name
        proj['hub'] = hub or proj.get('hub', '')
        if (not start_path and complete) or not proj.get('indexedAt'):
            proj['indexedAt'] = int(time.time())
        data['projects'][pid] = proj
        save(data)
        return None
    except Exception as err:
        return str(err)


# ------------------------------------------------------------------------------
# Search
# ------------------------------------------------------------------------------
def search(query='', project_id='', kind='', max_age_days=0, sort='name', limit=MAX_RESULTS, changelog='', backup='', f3z=''):
    """Filter the stored records. Every word in `query` must appear in the name, folder or
    project name (case-insensitive). `changelog` filters on the scraped design stats: 'has' (entries or
    milestones), 'none' (scanned, no changelog), 'unscanned'. `f3z` filters linked designs by their
    manual self-contained export: 'needed' (missing, out of date or unreadable) or 'done'. Returns {'total': n, 'results': [...]}."""
    data = load()
    stats_by_id = design_stats.load()
    history_by_id = backup_history.load()
    words = [w for w in (query or '').lower().split() if w]
    cutoff = time.time() - max_age_days * 86400 if max_age_days else 0
    hits = []
    for pid, proj in data['projects'].items():
        if project_id and pid != project_id:
            continue
        pname = proj.get('name', '')
        for rec in proj.get('files', []):
            if kind and rec.get('kind') != kind:
                continue
            if cutoff and rec.get('modified', 0) < cutoff:
                continue
            if changelog:
                stats = stats_by_id.get(rec.get('id'))
                if changelog == 'has' and not design_stats.has_changelog(stats):
                    continue
                if changelog == 'none' and (stats is None or design_stats.has_changelog(stats)):
                    continue
                if changelog == 'unscanned' and (stats is not None or rec.get('kind') != 'design'):
                    continue
            if backup:
                last = backup_history.last_run(history_by_id.get(rec.get('id')))
                if backup == 'done' and not last:
                    continue
                if backup == 'never' and last:
                    continue
            if f3z:
                st = f3z_status(history_by_id.get(rec.get('id')), rec)
                if st is None or (f3z == 'done') != (st['state'] == 'done'):
                    continue
            if words:
                hay = f"{rec.get('name', '')} {rec.get('folder', '')} {pname}".lower()
                if not all(w in hay for w in words):
                    continue
            hits.append((pname, rec))

    if sort == 'modified':
        hits.sort(key=lambda h: h[1].get('modified', 0), reverse=True)
    elif sort == 'entries':
        hits.sort(key=lambda h: (-design_stats.total_entries(stats_by_id.get(h[1].get('id'))),
                                 h[1].get('name', '').lower()))
    else:
        hits.sort(key=lambda h: (h[1].get('name', '').lower(), h[0].lower()))

    results = []
    for pname, rec in hits[:limit]:
        results.append({
            'id': rec.get('id', ''), 'name': rec.get('name', ''), 'kind': rec.get('kind', 'other'),
            'project': pname, 'folder': rec.get('folder', ''), 'links': rec.get('links', False),
            'modified': format_date(rec.get('modified', 0)), 'version': rec.get('version', 0),
            'stats': stats_by_id.get(rec.get('id')),
            'backup': _backup_summary(history_by_id.get(rec.get('id')), rec),
            'f3z': f3z_status(history_by_id.get(rec.get('id')), rec),
        })
    return {'total': len(hits), 'results': results}


def f3z_status(entry, rec):
    """Status of the manual, self-contained F3Z export of a linked design (None for other items).

    The backup can only write a link-only archive (`Name.f3z.f3d`). The user opens the design in
    Fusion, exports a true F3Z and saves it as `Name.f3z` in that same folder. Nothing is stored:
    the state is derived from the file itself each time. 'done' = a readable zip that is newer than
    the cloud version; 'stale' = the cloud changed since; 'invalid' = not a zip; 'needed' = missing
    (or not backed up yet, so the folder is unknown, name is None)."""
    if rec.get('kind') != 'assembly' or not rec.get('links'):
        return None
    linkonly = ((entry or {}).get('files') or {}).get('f3d') or ''
    if not linkonly.lower().endswith('.f3z.f3d'):
        return {'state': 'needed', 'name': None, 'when': ''}
    path = linkonly[:-4]
    name = os.path.basename(path)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {'state': 'needed', 'name': name, 'when': ''}
    when = format_date(mtime)
    if not zipfile.is_zipfile(path):
        state = 'invalid'
    elif mtime + 60 < rec.get('modified', 0):
        state = 'stale'
    else:
        state = 'done'
    return {'state': state, 'name': name, 'when': when}


def _backup_summary(entry, rec):
    """What the palette shows for a file's local backup: last run, and whether the cloud moved on."""
    last = backup_history.last_run(entry)
    if not last:
        return None
    return {'when': format_date(last.get('when', 0)), 'formats': last.get('formats', []),
            'version': last.get('version', 0), 'runs': len(entry.get('runs', [])),
            'checked': format_date(entry.get('checked', 0)),
            'newer': bool(last.get('version')) and bool(rec.get('version')) and rec['version'] > last['version']}


def format_date(epoch):
    if not epoch:
        return ''
    try:
        return datetime.datetime.fromtimestamp(epoch).strftime('%Y-%m-%d')
    except Exception:
        return ''
