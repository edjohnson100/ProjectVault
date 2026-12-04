"""
Old local backup files: copies left behind when a cloud design was renamed or moved.

Two ways they are found:
  * automatically, by cloud file id: backup_history remembers which local file each format of
    each design was last written to, so when the same id lands on a new path the previous file
    is superseded (see exporter._run_export);
  * retroactively, by comparing a project's backup folder to the local index (catalog.json),
    for files left over from before ids were tracked.

Nothing is ever deleted. Old files are moved to <project export folder>/!Superseded/ keeping
their relative path, so a wrong guess is a drag-and-drop to undo. Pure of palette concerns.
"""
import os
import time

from . import exporter

SUPERSEDED_DIR = '!Superseded'
LOG_NAME = '!Project_Export_Log.txt'


def project_top(dest_dir, project_name):
    """The project's folder inside the backup destination (mirrors exporter's root_export_dir)."""
    return os.path.join(dest_dir, exporter.sanitize_name(project_name))


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def _acceptable_names(rec, base):
    """Every local file name a catalog record can legitimately have in its folder. `base` is its
    local base name (the plain name, or the id-suffixed one when the name is shared)."""
    kind = rec.get('kind')
    if kind in ('design', 'assembly'):
        names = {base, base + '.f3d', base + '.f3z', base + '.f3z.f3d'}
        names.update(base + ext for ext in exporter.FORMAT_FILE_EXT.values())
        return names
    if kind == 'drawing':
        return {base} | {f'{base}.{fmt}' for fmt in exporter.DRAWING_FORMATS}
    return {base}


def find_orphans(top, records):
    """Absolute paths under `top` that no catalog record accounts for."""
    expected = set()
    by_folder = {}
    for rec in records:
        by_folder.setdefault(rec.get('folder', ''), []).append(rec)
    for folder_path, recs in by_folder.items():
        folder = os.path.join(top, *[exporter.sanitize_name(p) for p in folder_path.split('/') if p])
        bases = exporter.dedupe_bases([(r.get('id'), r.get('name', ''), r.get('kind') in ('design', 'assembly'))
                                       for r in recs])
        for i, rec in enumerate(recs):
            base = bases.get(rec.get('id') or f'#{i}') or exporter.sanitize_name(rec.get('name', ''))
            for name in _acceptable_names(rec, base):
                expected.add(_key(os.path.join(folder, name)))
    found = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = [d for d in dirnames if d != SUPERSEDED_DIR]
        for fn in filenames:
            if fn == LOG_NAME and _key(dirpath) == _key(top):
                continue
            full = os.path.join(dirpath, fn)
            if _key(full) not in expected:
                found.append(full)
    return sorted(found, key=str.lower)


def move_to_superseded(top, paths):
    """Move files into <top>/!Superseded/<relative path>. Returns (moved_paths, error_strings)."""
    moved, errors = [], []
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for path in paths:
        try:
            if not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, top)
            if rel.startswith('..') or os.path.isabs(rel):
                errors.append(f'{path} (outside the project folder, left alone)')
                continue
            target = os.path.join(top, SUPERSEDED_DIR, rel)
            if os.path.exists(target):
                root, ext = os.path.splitext(target)
                target = f'{root}.{stamp}{ext}'
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(path, target)
            moved.append(os.path.relpath(path, top))
        except Exception as err:
            errors.append(f'{path} ({err})')
    return moved, errors
