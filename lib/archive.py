"""
Optional ZIP of a finished backup tree ("Create ZIP after backup").

The ZIP is an extra copy for the user to move or share. The backup folder stays the real
backup and the source for "skip files that are already up to date"; nothing here changes it.
The ZIP is written beside the project folder (in the destination), never inside the tree, so
the orphan finder and the skip logic never see it.
"""
import datetime
import os
import zipfile

# Already compressed: deflating them again costs time and saves nothing.
STORED_SUFFIXES = ('.f3d', '.f3z', '.zip', '.7z', '.png', '.jpg', '.jpeg', '.3mf')
PART_SUFFIX = '.part'


def unique_zip_path(dest_dir, root_dir):
    """<dest>/<Project[_Folder...]>_<YYYYmmdd_HHMMSS>.zip, never an existing file."""
    rel = os.path.relpath(root_dir, dest_dir)
    parts = [p for p in rel.replace('\\', '/').split('/') if p and p != '.']
    base = '_'.join(parts) or os.path.basename(os.path.normpath(root_dir)) or 'backup'
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    path = os.path.join(dest_dir, f'{base}_{stamp}.zip')
    n = 2
    while os.path.exists(path) or os.path.exists(path + PART_SUFFIX):
        path = os.path.join(dest_dir, f'{base}_{stamp}_{n}.zip')
        n += 1
    return path


def _list_files(root_dir):
    found = []
    for folder, dirs, files in os.walk(root_dir):
        dirs.sort()
        for name in sorted(files):
            found.append(os.path.join(folder, name))
    return found


def zip_tree(dest_dir, root_dir, zip_path, should_stop, on_step):
    """Generator: zip every file under root_dir (relative to dest_dir, so the project folder is
    the top folder inside the ZIP), one file per step.

    Writes `<zip_path>.part` and renames it only after a clean close, so a stopped or failed run
    never leaves something that looks like a finished ZIP. Returns (path, error): the final path
    and '' on success, ('', message) otherwise. on_step(done, total, name) reports progress."""
    part_path = zip_path + PART_SUFFIX

    def discard():
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass

    try:
        files = _list_files(root_dir)
        if not files:
            return '', 'the backup folder has no files.'
        stopped = False
        with zipfile.ZipFile(part_path, 'w', allowZip64=True, strict_timestamps=False) as archive:
            for index, path in enumerate(files, 1):
                if should_stop():
                    stopped = True
                    break
                method = zipfile.ZIP_STORED if path.lower().endswith(STORED_SUFFIXES) else zipfile.ZIP_DEFLATED
                archive.write(path, os.path.relpath(path, dest_dir), compress_type=method)
                on_step(index, len(files), os.path.basename(path))
                yield
        if stopped:
            discard()
            return '', 'it was stopped before it finished, so no ZIP was written.'
        os.replace(part_path, zip_path)
        return zip_path, ''
    except GeneratorExit:  # the run was abandoned mid-ZIP
        discard()
        raise
    except Exception as err:
        discard()
        return '', str(err)
