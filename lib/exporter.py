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


_stop_requested = False
_active_result = None  # the ExportResult of the run in progress (so a Stop click can be recorded on it)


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


def local_file_name(data_file):
    """Sanitized local file name for a non-design file.

    Uploaded files already carry their real extension in the cloud name. Fusion's
    fileExtension property can report an internal type instead (e.g. 'bz' for a .zip,
    'art' for images), so it is deliberately NOT appended to the name.
    """
    return sanitize_name(data_file.name)


# ------------------------------------------------------------------------------
# Drawings (can't be downloaded: opened in the UI and exported instead)
# ------------------------------------------------------------------------------
def drawing_output_paths(local_dir, data_file, formats):
    """Map each requested drawing format to its local output path."""
    base = sanitize_name(data_file.name)
    return {fmt: os.path.join(local_dir, f"{base}.{fmt}") for fmt in formats}


def export_drawing(app, data_file, local_dir, formats):
    """Open a drawing in the UI and export it to each requested format.

    Returns (succeeded_formats, error_messages).
    """
    succeeded, errors = [], []
    if adsk.drawing is None:
        return succeeded, ["drawing API not available in this Fusion version"]
    paths = drawing_output_paths(local_dir, data_file, formats)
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
                 design_formats=None, scan_only=False):
        self.project_name = (project_name or "").strip()
        self.folder_path = (folder_path or "").strip()
        self.dest_dir = (dest_dir or "").strip()
        self.include_other_files = bool(include_other_files)
        self.drawing_mode = drawing_mode if drawing_mode in ("export", "open", "skip") else "skip"
        self.drawing_formats = [f for f in (drawing_formats or []) if f in DRAWING_FORMATS]
        if self.drawing_mode == "export" and not self.drawing_formats:
            self.drawing_mode = "skip"
        self.skip_up_to_date = bool(skip_up_to_date)
        # Scan-only: open every design just to read its changelog stats; nothing is exported,
        # so no destination is needed and skip-if-up-to-date / other files do not apply.
        self.scan_only = bool(scan_only)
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
        self.scanned_count = 0        # designs opened for a stats scan
        self.design_stats = {}        # {file_id: stats} gathered this run
        self.exported_files = []      # what was actually written: "Name (F3D, STEP, ...)"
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
    if options.scan_only:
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
        done = (result.exported_count + result.skipped_count + len(result.opened_drawings)
                + result.scanned_count)
        if on_progress:
            on_progress(message, done, result.total_files, {
                'exported': result.exported_count, 'skipped': result.skipped_count,
                'failed': len(result.failed_files), 'noBodies': len(result.no_body_designs),
            })
        adsk.doEvents()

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

    def handle_non_design(data_file, local_dir):
        download_path = os.path.join(local_dir, local_file_name(data_file))
        if skip_up_to_date and is_up_to_date(download_path, data_file):
            result.skipped_count += 1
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
            else:
                result.failed_files.append(f"{data_file.name} (download failed)")
        except Exception as e:
            if "not available for download" not in str(e):
                result.failed_files.append(f"{data_file.name} ({str(e)})")
            elif drawing_mode == "skip":
                result.failed_files.append(f"{data_file.name} (drawing skipped)")
            elif drawing_mode == "open":
                warn_palette_will_close()
                report(f"Opening drawing: {data_file.name}")
                try:
                    app.documents.open(data_file, True)  # intentionally left open
                    result.opened_drawings.append(data_file.name)
                except Exception as open_err:
                    result.failed_files.append(f"{data_file.name} ({open_err})")
            else:
                paths = drawing_output_paths(local_dir, data_file, drawing_formats)
                if skip_up_to_date and all(is_up_to_date(p, data_file) for p in paths.values()):
                    result.skipped_count += 1
                else:
                    warn_palette_will_close()
                    report(f"Exporting drawing: {data_file.name}")
                    done_formats, errs = export_drawing(app, data_file, local_dir, drawing_formats)
                    if done_formats:
                        result.exported_count += 1
                        result.exported_files.append(f"{data_file.name} ({', '.join(str(f).upper() for f in done_formats)})")
                    for err in errs:
                        result.failed_files.append(f"{data_file.name} ({err})")

    def record_stats(data_file, design):
        """Scrape the open design's changelog stats. Never fails the export."""
        try:
            if design and data_file.id:
                result.design_stats[data_file.id] = design_stats.scan_design(design)
        except Exception:
            pass

    def scan_design_only(data_file):
        report(f"Scanning: {data_file.name}")
        doc = None
        try:
            doc = app.documents.open(data_file, False)
            design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
            record_stats(data_file, design)
            result.scanned_count += 1
        except Exception as e:
            result.failed_files.append(f"{data_file.name} ({str(e)})")
        finally:
            if doc:
                doc.close(False)

    def handle_design(data_file, cloud_folder, local_dir):
        safe_file_name = sanitize_name(data_file.name)
        # Designs with linked external components are named ".f3z" so Fusion recognizes them
        # on upload. The archive export appends ".f3d" to any name that doesn't already end
        # in it, so the file that actually lands on disk is "Name.f3z.f3d".
        ext = ".f3z" if data_file.hasChildReferences else ".f3d"
        export_path = os.path.join(local_dir, f"{safe_file_name}{ext}")
        disk_path = export_path if export_path.endswith(".f3d") else export_path + ".f3d"
        # Every file this design should produce: {format: on-disk path}
        wanted = design_output_paths(local_dir, safe_file_name, disk_path, design_formats)

        # Track designs with linked external components (exported as links only)
        if data_file.hasChildReferences:
            folder_path = get_relative_folder_path(cloud_folder)
            result.linked_designs.append(f"{folder_path}/{data_file.name}" if folder_path else data_file.name)

        if scan_only:
            scan_design_only(data_file)
            return

        # Skip without opening the design if the local export is already current
        if skip_up_to_date and all(is_up_to_date(p, data_file) for p in wanted.values()):
            result.skipped_count += 1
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
                    result.exported_files.append(f"{data_file.name} ({', '.join(written)})")
        except Exception as e:
            result.failed_files.append(f"{data_file.name} ({str(e)})")
        finally:
            if doc:
                doc.close(False)

    def export_folder_recursive(cloud_folder, local_dir):
        if not scan_only:
            os.makedirs(local_dir, exist_ok=True)

        for data_file in cloud_folder.dataFiles:
            if cancelled():
                return
            if is_design(data_file):
                handle_design(data_file, cloud_folder, local_dir)
            elif include_other_files:
                handle_non_design(data_file, local_dir)
            report(f"Processed: {data_file.name}")
            yield  # back to Fusion: this is when a Stop click is delivered

        # Recursively process all child subfolders
        for sub_folder in cloud_folder.dataFolders:
            if cancelled():
                return
            yield from export_folder_recursive(sub_folder, os.path.join(local_dir, sanitize_name(sub_folder.name)))

    start_time = time.perf_counter()
    try:
        yield from export_folder_recursive(start_cloud_folder, root_export_dir)
    finally:
        result.elapsed = time.perf_counter() - start_time
        result.stats_error = design_stats.merge_and_save(result.design_stats)
        result.cancelled = cancelled()
        _active_result = None

    return result
