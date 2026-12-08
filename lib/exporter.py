"""
Export engine: crawls a Fusion cloud project/folder and exports it to a local
directory. UI-free (progress goes through the on_progress callback), so the palette (or
anything else) can drive it with an ExportOptions object and read back an
ExportResult.
"""
import adsk.core
import adsk.fusion
import os
import time

from . import design_stats
from . import backup_history

try:
    import adsk.drawing
except ImportError:  # older Fusion builds without the drawing API
    adsk.drawing = None

DRAWING_FORMATS = ("pdf", "dxf", "dwg")
# Design outputs: f3d (Fusion archive), step, stl and 3mf (whole design, visible bodies, one file)
DESIGN_FORMATS = ("f3d", "step", "stl", "3mf")
FORMAT_FILE_EXT = {"step": ".step", "stl": ".stl", "3mf": ".3mf"}


def design_output_paths(local_dir, safe_name, f3d_disk_path, formats):
    """{format: on-disk path} for one design."""
    paths = {}
    for fmt in formats:
        if fmt == "f3d":
            paths[fmt] = f3d_disk_path
        else:
            paths[fmt] = os.path.join(local_dir, safe_name + FORMAT_FILE_EXT[fmt])
    return paths


def export_design_format(design, export_mgr, fmt, path):
    """Export the whole design (root component) in one format."""
    root = design.rootComponent
    if fmt == "f3d":
        opts = export_mgr.createFusionArchiveExportOptions(path)
    elif fmt == "step":
        opts = export_mgr.createSTEPExportOptions(path, root)
    elif fmt == "stl":
        opts = export_mgr.createSTLExportOptions(root, path)
        opts.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
        opts.sendToPrintUtility = False
        try:
            opts.isOneFilePerBody = False
        except Exception:
            pass
    elif fmt == "3mf":
        opts = export_mgr.createC3MFExportOptions(root, path)
        opts.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
        try:
            opts.sendToPrintUtility = False
        except Exception:
            pass
    else:
        raise ValueError(f"Unknown format {fmt}")
    export_mgr.execute(opts)
DESIGN_EXTENSIONS = ("f3d", "f3z")
DRAWING_NAME_EXT = ".f2d"  # cloud drawings; also recognised by the "not available for download" fallback


def is_drawing_file(data_file):
    """True when the cloud file is a drawing (by name). Drawings are processed in a final phase."""
    try:
        return (data_file.name or "").lower().endswith(DRAWING_NAME_EXT)
    except Exception:
        return False


_stop_requested = False
_active_result = None  # the ExportResult of the run in progress (so a Stop click can be recorded on it)


_drawing_phase_started = False  # True from the first drawing opening until the next run starts


def drawing_phase_started():
    """True once the final drawing phase has begun (Fusion may then close the palette by itself)."""
    return _drawing_phase_started


def reset_drawing_phase():
    """Called once when a whole run (single project or batch) starts."""
    global _drawing_phase_started
    _drawing_phase_started = False


def clear_run_state():
    """Forget any stop request / active run (used when a run is abandoned after an error)."""
    global _stop_requested, _active_result
    _stop_requested = False
    _active_result = None


def stop_is_requested():
    return _stop_requested


def request_stop():
    """Ask the running export to stop after the next export (called from the palette).

    Returns the progress message at the moment of the click, or None if no run is active.
    """
    global _stop_requested
    _stop_requested = True
    res = _active_result
    if res is None:
        _stop_requested = False  # nothing running: do not leave a stale stop for the next run
        return None
    if not res.stop_clicked:
        res.stop_clicked = True
        res.stop_clicked_at = res.last_message
        res.stop_clicked_done = res.exported_count + res.skipped_count + len(res.opened_drawings)
    return res.stop_clicked_at


def has_visible_bodies(design):
    """True if the design has at least one visible solid/surface or mesh body.

    Sketch-only designs (e.g. made just to output a DXF) have none; STEP then writes an
    empty file and STL/3MF fail. If the check itself errors, assume bodies exist so a
    real export is never suppressed by a bad probe.
    """
    try:
        root = design.rootComponent
        bodies = list(root.bRepBodies) + list(root.meshBodies)
        for occ in root.allOccurrences:
            if not occ.isLightBulbOn:
                continue
            bodies.extend(occ.bRepBodies)
            bodies.extend(occ.meshBodies)
        return any(b.isVisible for b in bodies)
    except Exception:
        return True


# ------------------------------------------------------------------------------
# Name / path helpers
# ------------------------------------------------------------------------------
def sanitize_name(name):
    """Strip characters that are illegal in Windows/macOS file or folder names."""
    return "".join(c for c in name if c not in r'\/:*?"<>|').strip()


def get_relative_folder_path(folder):
    """Build a slash-separated path string from the project root to the given DataFolder."""
    parts = []
    curr = folder
    while curr and not curr.isRoot:
        parts.insert(0, curr.name)
        curr = curr.parentFolder
    return "/".join(parts)


def find_subfolder_by_path(root_folder, folder_path_str):
    """Resolve a single folder name or slash-separated path ('FolderA/SubfolderB')."""
    cleaned = (folder_path_str or "").strip().replace("\\", "/").strip("/")
    if not cleaned:
        return root_folder

    curr = root_folder
    for part in cleaned.split("/"):
        part = part.strip()
        if not part:
            continue
        next_folder = curr.dataFolders.itemByName(part)
        if not next_folder:
            return None
        curr = next_folder
    return curr


def find_project(app, project_name):
    for proj in app.data.dataProjects:
        if proj.name.lower() == project_name.lower():
            return proj
    return None


def list_project_names(app):
    """Names of every project in the active hub, sorted case-insensitively."""
    return sorted((p.name for p in app.data.dataProjects), key=str.lower)


def list_folder_paths(project):
    """Every folder in a project as 'Folder/Subfolder' paths, sorted, plus the number of Fusion
    designs (.f3d/.f3z) in the whole project. Returns (paths, design_count).

    Counting designs means reading every folder's file list, so this is slower than listing
    folders alone; it only runs when the user clicks "Load list".
    """
    paths = []
    design_count = 0

    def collect(folder, prefix):
        nonlocal design_count
        for data_file in folder.dataFiles:
            if is_design(data_file):
                design_count += 1
        for sub in folder.dataFolders:
            path = f"{prefix}/{sub.name}" if prefix else sub.name
            paths.append(path)
            collect(sub, path)

    collect(project.rootFolder, "")
    return sorted(paths, key=str.lower), design_count


def format_elapsed(seconds):
    """Format a duration in seconds as H:MM:SS (or M:SS under an hour)."""
    seconds = int(round(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


# ------------------------------------------------------------------------------
# File classification and skip logic
# ------------------------------------------------------------------------------
def is_design(data_file):
    """True for Fusion designs, which are exported via the design export manager."""
    return (data_file.fileExtension or "").lower() in DESIGN_EXTENSIONS


def iter_count_exportable_files(data_folder, include_other_files, box):
    """Generator: pre-count the files to export (running total in box[0]) for the progress bar.

    Yields once per folder so the caller can return to Fusion between steps (which is when
    Fusion delivers palette clicks such as Stop), and stops early if a stop was requested.
    """
    for df in data_folder.dataFiles:
        if is_design(df) or include_other_files:
            box[0] += 1
    yield
    if _stop_requested:
        return
    for sub in data_folder.dataFolders:
        yield from iter_count_exportable_files(sub, include_other_files, box)
        if _stop_requested:
            return


def is_up_to_date(local_path, data_file):
    """True if a local copy exists and was written after the cloud file was last modified."""
    try:
        cloud_modified = data_file.dateModified  # UNIX epoch seconds
        if not cloud_modified or not os.path.isfile(local_path):
            return False
        return os.path.getmtime(local_path) > cloud_modified
    except Exception:
        return False


def stale_note(local_path, data_file):
    """For diagnostics: describe why an existing local file was not considered up to date."""
    try:
        if not os.path.isfile(local_path):
            return None  # nothing local yet; a normal first export
        cloud_modified = data_file.dateModified
        delta = int(cloud_modified - os.path.getmtime(local_path))
        return f"{data_file.name} (cloud newer than local by {delta}s)"
    except Exception:
        return None


def dedupe_bases(entries):
    """Local base names for the files of ONE cloud folder: {file_id: base}.

    Fusion lets several files in a folder share a name, but local files are named from the cloud
    name, so the later one would silently overwrite the earlier. Every file in a name clash gets
    a short, stable suffix from its cloud id (" [3fa9c1]") so none is lost, and the suffix
    disappears again if the others are renamed (the old copy is then retired as superseded).

    `entries` is [(file_id, cloud_name, is_design)]. A clash is the same sanitized name (case-
    insensitive) among designs, or among non-design files; a design and a same-named drawing
    never clash because they export to different file names. Designs get the suffix at the end
    of the name; other files get it before the extension.
    """
    import hashlib
    groups = {}
    for index, (fid, name, design) in enumerate(entries):
        clean = sanitize_name(name)
        groups.setdefault((bool(design), clean.lower()), []).append((fid or f"#{index}", clean, bool(design)))
    bases = {}
    for members in groups.values():
        for fid, clean, design in members:
            if len(members) == 1:
                bases[fid] = clean
                continue
            tag = " [" + hashlib.sha1(str(fid).encode("utf-8")).hexdigest()[:6] + "]"
            stem, ext = (clean, "") if design else os.path.splitext(clean)
            bases[fid] = stem + tag + ext
    return bases


def local_file_name(data_file, base=None):
    """Sanitized local file name for a non-design file.

    Uploaded files already carry their real extension in the cloud name. Fusion's
    fileExtension property can report an internal type instead (e.g. 'bz' for a .zip,
    'art' for images), so it is deliberately NOT appended to the name.
    """
    return base or sanitize_name(data_file.name)


# ------------------------------------------------------------------------------
# Drawings (can't be downloaded: opened in the UI and exported instead)
# ------------------------------------------------------------------------------
def drawing_output_paths(local_dir, data_file, formats, base=None):
    """Map each requested drawing format to its local output path."""
    base = base or sanitize_name(data_file.name)
    return {fmt: os.path.join(local_dir, f"{base}.{fmt}") for fmt in formats}


def export_drawing(app, data_file, local_dir, formats, base=None):
    """Open a drawing in the UI and export it to each requested format.

    Returns (succeeded_formats, error_messages).
    """
    succeeded, errors = [], []
    if adsk.drawing is None:
        return succeeded, ["drawing API not available in this Fusion version"]
    paths = drawing_output_paths(local_dir, data_file, formats, base)
    doc = None
    try:
        doc = app.documents.open(data_file, True)  # drawings are opened visibly
        adsk.doEvents()
        drawing = None
        try:
            drawing = adsk.drawing.Drawing.cast(doc.products.itemByProductType("DrawingProductType"))
        except Exception:
            pass
        if not drawing:
            # Fallbacks: scan the document's products, then the active product
            for i in range(doc.products.count):
                drawing = adsk.drawing.Drawing.cast(doc.products.item(i))
                if drawing:
                    break
        if not drawing:
            drawing = adsk.drawing.Drawing.cast(app.activeProduct)
        if not drawing:
            kinds = []
            try:
                kinds = [doc.products.item(i).objectType for i in range(doc.products.count)]
            except Exception:
                pass
            return succeeded, [f"could not find drawing product (products: {kinds or 'none'})"]
        mgr = drawing.exportManager
        for fmt, path in paths.items():
            try:
                if fmt == "pdf":
                    opts = mgr.createPDFExportOptions(path)
                elif fmt == "dxf":
                    opts = mgr.createDXFExportOptions(path)
                else:
                    opts = mgr.createDWGExportOptions(path)
                mgr.execute(opts)
                adsk.doEvents()
                if os.path.isfile(path):
                    succeeded.append(fmt)
                else:
                    errors.append(f"{fmt.upper()}: no file was created")
            except Exception as e:
                errors.append(f"{fmt.upper()}: {e}")
    except Exception as e:
        errors.append(str(e))
    finally:
        if doc:
            try:
                doc.close(False)
            except Exception:
                pass
    return succeeded, errors


# ------------------------------------------------------------------------------
# Options / result containers
# ------------------------------------------------------------------------------
class ExportOptions:
    """Everything the engine needs. Built from the palette's Backup tab form."""

    def __init__(self, project_name, folder_path="", dest_dir="", include_other_files=False,
                 drawing_mode="skip", drawing_formats=None, skip_up_to_date=False,
                 design_formats=None, scan_only=False, create_zip=False):
        self.project_name = (project_name or "").strip()
        self.folder_path = (folder_path or "").strip()
        self.dest_dir = (dest_dir or "").strip()
        self.include_other_files = bool(include_other_files)
        self.drawing_mode = drawing_mode if drawing_mode in ("export", "open", "skip") else "skip"
        self.drawing_formats = [f for f in (drawing_formats or []) if f in DRAWING_FORMATS]
        if self.drawing_mode == "export" and not self.drawing_formats:
            self.drawing_mode = "skip"
        self.skip_up_to_date = bool(skip_up_to_date)
        # Index-and-scan mode: refresh the search index and read changelog stats, export nothing.
        # No destination is needed; designs whose stats are already current are not reopened.
        self.scan_only = bool(scan_only)
        # Optional ZIP of the finished backup tree (extra copy; the on-disk tree stays the source)
        self.create_zip = bool(create_zip) and not self.scan_only
        if self.scan_only:
            self.skip_up_to_date = False
            self.include_other_files = False
        self.design_formats = [f for f in (design_formats or ["f3d"]) if f in DESIGN_FORMATS] or ["f3d"]

    @staticmethod
    def parse_formats(text):
        """'pdf, DXF' -> ['pdf', 'dxf'] (valid formats only, no duplicates)."""
        return [f for f in dict.fromkeys(p.strip().lower() for p in (text or "").split(","))
                if f in DRAWING_FORMATS]


class ExportResult:
    def __init__(self):
        self.error = None             # set when the run could not start (bad project, folder, etc.)
        self.root_export_dir = ""
        self.total_files = 0
        self.exported_count = 0
        self.skipped_count = 0
        self.skip_mode_used = False
        self.failed_files = []
        self.opened_drawings = []
        self.reexported = []
        self.linked_designs = []
        self.no_body_designs = []  # sketch-only / no visible bodies: STEP/STL/3MF skipped
        self.elapsed = 0.0
        self.cancelled = False
        self.stopped_before_start = False  # Stop clicked while reading/counting, before any export
        self.scan_only = False
        self.stats_error = None
        self.catalog_error = None
        self.history_error = None
        self.duplicate_names = []     # saved with an id suffix because another file in the folder shares the name
        self.superseded = []          # old local copies moved to !Superseded (design renamed/moved)
        self.indexed_count = 0        # files recorded in the search catalog this run
        self.scanned_count = 0        # skipped designs opened only to read their changelog stats
        self.design_stats = {}        # {file_id: stats} gathered this run
        self.exported_files = []      # what was actually written: "Name (F3D, STEP, ...)"
        self.zip_path = ""            # the finished ZIP (Create ZIP after backup)
        self.zip_error = ""           # why there is no ZIP, when one was requested
        self.stop_clicked = False
        self.stop_clicked_at = ""     # progress message when Stop was clicked
        self.stop_clicked_done = 0    # files processed when Stop was clicked
        self.last_message = ""        # last progress message (shows where a stopped run ended)


# ------------------------------------------------------------------------------
# The export run
# ------------------------------------------------------------------------------
def stopped_before_start(result):
    """Finish a run that was stopped while the project was still being read/counted."""
    global _active_result
    result.cancelled = True
    result.stopped_before_start = True
    result.total_files = 0
    _active_result = None
    return result


def run_export(app, ui, options, on_progress=None):
    """Generator that runs a backup in small steps and returns an ExportResult.

    Fusion only delivers palette messages (Stop) to Python when no Python handler is running,
    so the caller drives this generator one step at a time (see PaletteCommand): each `yield`
    is a point where control goes back to Fusion. Always clears the stop flag and active-run
    marker on exit, so a stale Stop never affects later calls such as find_project.
    """
    global _stop_requested, _active_result
    try:
        return (yield from _run_export(app, ui, options, on_progress))
    finally:
        _stop_requested = False
        _active_result = None


def _run_export(app, ui, options, on_progress=None):
    """Crawl a cloud project/folder and export it locally. Returns an ExportResult.

    on_progress(message, done, total, stats) is called as work proceeds (optional).
    """
    global _stop_requested, _active_result
    _stop_requested = False
    result = ExportResult()
    _active_result = result

    if not options.project_name:
        result.error = "Enter a cloud project name."
        return result
    result.scan_only = options.scan_only
    if not options.scan_only and (not options.dest_dir or not os.path.isdir(options.dest_dir)):
        result.error = "Choose an existing local destination folder."
        return result

    if on_progress:
        # Announce first: looking up the project and counting files can take 10+ seconds on a big hub
        on_progress("Reading the project and counting files...", 0, 0, {})
        adsk.doEvents()
    yield  # back to Fusion so the palette can repaint and deliver clicks

    target_project = find_project(app, options.project_name)
    yield
    if _stop_requested:
        return stopped_before_start(result)
    if not target_project:
        result.error = f"Project '{options.project_name}' was not found in the active Hub."
        return result

    start_cloud_folder = find_subfolder_by_path(target_project.rootFolder, options.folder_path)
    if not start_cloud_folder:
        result.error = f"Folder '{options.folder_path}' was not found inside '{target_project.name}'."
        return result

    include_other_files = options.include_other_files
    drawing_mode = options.drawing_mode
    drawing_formats = options.drawing_formats
    design_formats = options.design_formats
    scan_only = options.scan_only

    # Top-level folder named after the project (or chosen subfolder)
    if scan_only:
        root_export_dir = ""  # nothing is written
    elif start_cloud_folder.isRoot:
        root_export_dir = os.path.join(options.dest_dir, sanitize_name(target_project.name))
    else:
        root_export_dir = os.path.join(
            options.dest_dir,
            sanitize_name(target_project.name),
            *[sanitize_name(p) for p in get_relative_folder_path(start_cloud_folder).split("/")]
        )
    result.root_export_dir = root_export_dir

    # Skip-if-up-to-date only means something when a previous export already exists
    skip_up_to_date = (options.skip_up_to_date and os.path.isdir(root_export_dir)
                       and bool(os.listdir(root_export_dir)))
    result.skip_mode_used = skip_up_to_date

    count_box = [0]
    yield from iter_count_exportable_files(start_cloud_folder, include_other_files, count_box)
    result.total_files = count_box[0]
    if _stop_requested:
        return stopped_before_start(result)
    if result.total_files == 0:
        result.error = "No exportable files found in the selected folder tree."
        return result

    # No native progress dialog: it is modal-like and swallows palette clicks (Stop).
    # Progress and Stop live in the palette.

    def cancelled():
        return _stop_requested

    def report(message):
        result.last_message = message
        done = result.exported_count + result.skipped_count + len(result.opened_drawings)
        if scan_only:
            done += result.scanned_count  # in a backup run scanned designs are already counted as skipped
        if on_progress:
            on_progress(message, done, result.total_files, {
                'exported': result.exported_count, 'skipped': result.skipped_count,
                'failed': len(result.failed_files), 'noBodies': len(result.no_body_designs),
            })
        adsk.doEvents()

    from . import catalog  # lazy: catalog imports this module
    known_stats = design_stats.load()
    catalog_records = []
    visited_folders = set()
    local_bases = {}       # {file_id: local base name}, filled per folder (see dedupe_bases)
    history_runs = {}      # {file_id: run} written this run (backup_history.py)
    history_checked = {}   # {file_id: {'when', 'paths'}} confirmed current without exporting
    known_history = backup_history.load()  # as of before this run: where each id's files used to be

    def existing(paths):
        return {fmt: p for fmt, p in paths.items() if os.path.isfile(p)}

    def note_export(data_file, formats, paths):
        if scan_only or not data_file.id or not formats:
            return
        try:
            version = int(data_file.versionNumber)
        except Exception:
            version = 0
        history_runs[data_file.id] = {'when': int(time.time()), 'formats': list(formats),
                                      'version': version, 'dest': root_export_dir,
                                      'paths': existing(paths)}

    def note_checked(data_file, paths):
        if not scan_only and data_file.id:
            history_checked[data_file.id] = {'when': int(time.time()), 'paths': existing(paths)}

    drawing_warned = [False]

    def warn_palette_will_close():
        """Opening a drawing makes Fusion close the palette. Say so once per batch, just before
        the first drawing opens (only when one is really about to be processed)."""
        if drawing_warned[0]:
            return
        drawing_warned[0] = True
        try:
            ui.messageBox(
                "This backup includes drawings. When the first drawing opens, Fusion will close "
                "the ProjectVault palette.\n\nThe backup will keep running. The report is written "
                "to the Text Commands window and to the export folder's log file when it finishes.",
                "ProjectVault")
        except Exception:
            pass

    drawing_queue = []  # [(data_file, local_dir)]: processed last, after every other file

    def queue_drawing(data_file, local_dir):
        drawing_queue.append((data_file, local_dir))
        report(f"Drawing queued for the end of the run: {data_file.name}")

    def process_drawing(data_file, local_dir, tag):
        """Open one queued drawing in the UI (this is what makes Fusion close the palette)."""
        if drawing_mode == "open":
            warn_palette_will_close()
            report(f"Opening drawing {tag}: {data_file.name}")
            try:
                app.documents.open(data_file, True)  # intentionally left open
                result.opened_drawings.append(data_file.name)
            except Exception as open_err:
                result.failed_files.append(f"{data_file.name} ({open_err})")
            return
        paths = drawing_output_paths(local_dir, data_file, drawing_formats, local_bases.get(data_file.id))
        if skip_up_to_date and all(is_up_to_date(p, data_file) for p in paths.values()):
            result.skipped_count += 1
            note_checked(data_file, paths)
            report(f"Skipped drawing {tag}: {data_file.name}")
            return
        warn_palette_will_close()
        report(f"Exporting drawing {tag}: {data_file.name}")
        done_formats, errs = export_drawing(app, data_file, local_dir, drawing_formats,
                                            local_bases.get(data_file.id))
        if done_formats:
            result.exported_count += 1
            result.exported_files.append(f"{data_file.name} ({', '.join(str(f).upper() for f in done_formats)})")
            note_export(data_file, [str(f).upper() for f in done_formats], paths)
        for err in errs:
            result.failed_files.append(f"{data_file.name} ({err})")

    def process_drawings():
        """Final phase: the palette may close when the first drawing opens, so every other file is
        already done. Announce the phase and let the palette repaint before the first open."""
        global _drawing_phase_started
        if not drawing_queue or cancelled():
            return
        _drawing_phase_started = True
        total = len(drawing_queue)
        report(f"Drawings: {total} to process. Fusion may close this palette when the first one opens; "
               "the backup keeps running.")
        yield
        for index, (data_file, local_dir) in enumerate(drawing_queue, 1):
            if cancelled():
                return
            process_drawing(data_file, local_dir, f"{index} of {total}")
            yield

    def handle_non_design(data_file, local_dir):
        """Download a non-design file. Returns True when it was a drawing queued for the final phase."""
        if drawing_mode != "skip" and is_drawing_file(data_file):
            queue_drawing(data_file, local_dir)
            return True
        download_path = os.path.join(local_dir, local_file_name(data_file, local_bases.get(data_file.id)))
        if skip_up_to_date and is_up_to_date(download_path, data_file):
            result.skipped_count += 1
            note_checked(data_file, {'file': download_path})
            report(f"Skipped: {data_file.name}")
            return
        if skip_up_to_date:
            note = stale_note(download_path, data_file)
            if note:
                result.reexported.append(note)

        # Non-design file: download directly (synchronous call)
        report(f"Downloading: {data_file.name}")
        try:
            if data_file.download(download_path, None):
                result.exported_count += 1
                result.exported_files.append(data_file.name)
                note_export(data_file, [os.path.splitext(data_file.name)[1].lstrip('.').upper() or 'FILE'],
                            {'file': download_path})
            else:
                result.failed_files.append(f"{data_file.name} (download failed)")
        except Exception as e:
            if "not available for download" not in str(e):
                result.failed_files.append(f"{data_file.name} ({str(e)})")
            elif drawing_mode == "skip":
                result.failed_files.append(f"{data_file.name} (drawing skipped)")
            else:
                # A drawing that the name check missed: the download refused it, so queue it too
                queue_drawing(data_file, local_dir)
                return True
        return False

    def record_stats(data_file, design):
        """Scrape the open design's changelog stats. Never fails the export."""
        try:
            if design and data_file.id:
                result.design_stats[data_file.id] = design_stats.scan_design(design)
        except Exception:
            pass

    def needs_scan(data_file):
        """A skipped design still needs opening when it was never scanned or changed since."""
        known = known_stats.get(data_file.id)
        if not known:
            return True
        try:
            return int(known.get('scanned', 0)) < int(data_file.dateModified)
        except Exception:
            return True

    def scan_skipped_design(data_file):
        """Open an up-to-date (skipped) design only to read its changelog stats; exports nothing."""
        report(f"Scanning changelog: {data_file.name}")
        doc = None
        try:
            doc = app.documents.open(data_file, False)
            design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
            record_stats(data_file, design)
            result.scanned_count += 1
        except Exception as e:
            result.failed_files.append(f"{data_file.name} (changelog scan: {str(e)})")
        finally:
            if doc:
                doc.close(False)

    def handle_design(data_file, cloud_folder, local_dir):
        safe_file_name = local_bases.get(data_file.id) or sanitize_name(data_file.name)
        # Designs with linked external components are named ".f3z" so Fusion recognizes them
        # on upload. The archive export appends ".f3d" to any name that doesn't already end
        # in it, so the file that actually lands on disk is "Name.f3z.f3d".
        ext = ".f3z" if data_file.hasChildReferences else ".f3d"
        export_path = os.path.join(local_dir, f"{safe_file_name}{ext}")
        disk_path = export_path if export_path.endswith(".f3d") else export_path + ".f3d"
        # Every file this design should produce: {format: on-disk path}
        wanted = design_output_paths(local_dir, safe_file_name, disk_path, design_formats)

        # Track designs with linked external components (exported as links only)
        if data_file.hasChildReferences and not scan_only:
            folder_path = get_relative_folder_path(cloud_folder)
            result.linked_designs.append(f"{folder_path}/{data_file.name}" if folder_path else data_file.name)

        if scan_only:
            if needs_scan(data_file):
                scan_skipped_design(data_file)
            else:
                result.skipped_count += 1
                report(f"Already scanned: {data_file.name}")
            return

        # Skip the export if the local files are already current. The design is only opened
        # when its changelog stats are missing or older than the cloud version.
        if skip_up_to_date and all(is_up_to_date(p, data_file) for p in wanted.values()):
            result.skipped_count += 1
            note_checked(data_file, wanted)
            if needs_scan(data_file):
                scan_skipped_design(data_file)
            else:
                report(f"Skipped: {data_file.name}")
            return
        if skip_up_to_date:
            for p in wanted.values():
                if is_up_to_date(p, data_file):
                    continue  # only files that are actually stale belong in the report
                note = stale_note(p, data_file)
                if note:
                    result.reexported.append(note)

        report(f"Exporting: {data_file.name}")
        doc = None
        try:
            doc = app.documents.open(data_file, False)
            design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
            record_stats(data_file, design)
            if design:
                export_mgr = design.exportManager
                done_any = False
                written = []
                bodies_ok = has_visible_bodies(design)
                no_body_noted = False
                for fmt, path in wanted.items():
                    # With skip on, only redo the formats that are missing or stale
                    if skip_up_to_date and is_up_to_date(path, data_file):
                        continue
                    if fmt != "f3d" and not bodies_ok:
                        # Sketch-only design: nothing to put in STEP/STL/3MF
                        if not no_body_noted:
                            folder_path = get_relative_folder_path(cloud_folder)
                            result.no_body_designs.append(
                                f"{folder_path}/{data_file.name}" if folder_path else data_file.name)
                            no_body_noted = True
                        continue
                    try:
                        export_design_format(design, export_mgr, fmt, export_path if fmt == "f3d" else path)
                        done_any = True
                        written.append(fmt.upper())
                    except Exception as fmt_err:
                        result.failed_files.append(f"{data_file.name} ({fmt.upper()}: {fmt_err})")
                if done_any:
                    result.exported_count += 1
                    result.exported_files.append(f"{local_bases.get(data_file.id) or data_file.name} ({', '.join(written)})")
                    note_export(data_file, written, wanted)
        except Exception as e:
            result.failed_files.append(f"{data_file.name} ({str(e)})")
        finally:
            if doc:
                doc.close(False)

    def export_folder_recursive(cloud_folder, local_dir):
        if not scan_only:
            os.makedirs(local_dir, exist_ok=True)
        folder_path = get_relative_folder_path(cloud_folder)

        # Files that share a name in this folder get an id suffix so they cannot overwrite each other
        folder_files = list(cloud_folder.dataFiles)
        local_bases.update(dedupe_bases([(df.id, df.name, is_design(df)) for df in folder_files]))
        for df in folder_files:
            if local_bases.get(df.id) not in (None, sanitize_name(df.name)):
                shown = f"{df.name}  ->  saved as {local_bases[df.id]}"
                result.duplicate_names.append(f"{folder_path}/{shown}" if folder_path else shown)

        for data_file in folder_files:
            if cancelled():
                return
            try:
                catalog_records.append(catalog.make_record(data_file, folder_path))  # free: already in hand
            except Exception:
                pass
            if is_design(data_file):
                handle_design(data_file, cloud_folder, local_dir)
                report(f"Processed: {data_file.name}")
            elif include_other_files:
                if not handle_non_design(data_file, local_dir):
                    report(f"Processed: {data_file.name}")
            else:
                report(f"Processed: {data_file.name}")
            yield  # back to Fusion: this is when a Stop click is delivered
        visited_folders.add(folder_path)

        # Recursively process all child subfolders
        for sub_folder in cloud_folder.dataFolders:
            if cancelled():
                return
            yield from export_folder_recursive(sub_folder, os.path.join(local_dir, sanitize_name(sub_folder.name)))

    def retire_superseded(merged_history):
        """Files this run wrote under a new name/path for an id we already backed up (the design
        was renamed or moved): move the old copy to !Superseded. Never deletes, and never touches
        a path any file's current record still claims (e.g. two designs that swapped names)."""
        from . import orphans
        key = lambda p: os.path.normcase(os.path.normpath(p))
        claimed = {key(p) for entry in merged_history.values() for p in (entry.get('files') or {}).values()}
        old_paths = []
        for fid, item in list(history_runs.items()) + list(history_checked.items()):
            before = (known_history.get(fid) or {}).get('files') or {}
            for fmt, new_path in item.get('paths', {}).items():
                old = before.get(fmt)
                if old and key(old) != key(new_path) and key(old) not in claimed and os.path.isfile(old):
                    old_paths.append(old)
        top = orphans.project_top(options.dest_dir, target_project.name)
        # Only copies inside THIS destination can be a rename/move. An old copy elsewhere is just the
        # same file backed up to a different folder (e.g. a new destination): not ours to touch.
        old_paths = [p for p in old_paths
                     if os.path.splitdrive(p)[0].lower() == os.path.splitdrive(top)[0].lower()
                     and not os.path.relpath(p, top).startswith('..')]
        if old_paths:
            moved, errors = orphans.move_to_superseded(top, old_paths)
            result.superseded = moved
            result.failed_files.extend(f"{e} (could not move old copy)" for e in errors)

    def create_zip_phase():
        """Zip the finished backup tree beside it (in the destination folder), one file per step so
        the palette stays responsive and Stop works. Needs the history/supersede work above to be
        done, so it runs after the try/finally."""
        global _active_result
        from . import archive
        _active_result = result  # the finally above cleared it; keep Stop working during the ZIP
        try:
            def zip_progress(done, total, name):
                result.last_message = f"Zipping {done} of {total}: {name}"
                if on_progress:
                    on_progress(result.last_message, done, total, {
                        'exported': result.exported_count, 'skipped': result.skipped_count,
                        'failed': len(result.failed_files), 'noBodies': len(result.no_body_designs)})
                adsk.doEvents()

            if on_progress:
                on_progress("Creating the ZIP...", 0, 0, {})
                adsk.doEvents()
            yield
            zip_path = archive.unique_zip_path(options.dest_dir, root_export_dir)
            path, err = yield from archive.zip_tree(options.dest_dir, root_export_dir, zip_path,
                                                    cancelled, zip_progress)
            result.zip_path = path or ""
            result.zip_error = err or ""
        except Exception as zip_err:
            result.zip_error = str(zip_err)
        finally:
            _active_result = None

    start_time = time.perf_counter()
    walked_all = False
    try:
        yield from export_folder_recursive(start_cloud_folder, root_export_dir)
        walked_all = not cancelled()  # about the folder walk: drawings below do not affect the index
        yield from process_drawings()
    finally:
        result.elapsed = time.perf_counter() - start_time
        result.stats_error = design_stats.merge_and_save(result.design_stats)
        result.history_error, merged_history = backup_history.merge_and_save(history_runs, history_checked)
        if not result.history_error and not scan_only:
            retire_superseded(merged_history)
        result.cancelled = cancelled()
        # The backup already read every file's metadata: keep the search index in step with it
        hub_name = ""
        try:
            hub_name = app.data.activeHub.name
        except Exception:
            pass
        result.catalog_error = catalog.merge_folder_records(
            target_project, hub_name, get_relative_folder_path(start_cloud_folder),
            catalog_records, visited_folders, complete=walked_all)
        result.indexed_count = len(catalog_records)
        _active_result = None

    if options.create_zip and not scan_only:
        if result.cancelled:
            result.zip_error = "the run was stopped."
        else:
            yield from create_zip_phase()

    return result
