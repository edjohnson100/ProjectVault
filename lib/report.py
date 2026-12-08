"""
End-of-run reports: a capped preview for message boxes / the palette, and the
full uncapped report for the Text Commands window and !Project_Export_Log.txt.
"""
import datetime
import os

from .exporter import format_elapsed

# The "!" prefix makes the log sort to the top of the export folder.
LOG_FILE_NAME = "!Project_Export_Log.txt"
PREVIEW_CAP = 10
SUPERSEDED_DIR = "!Superseded"  # mirrors orphans.SUPERSEDED_DIR


def build_reports(result):
    """Return (preview_text, full_text) for an ExportResult."""
    header = f"Exported {result.exported_count} of {result.total_files} files to:\n{result.root_export_dir}"
    if result.scan_only:
        header = (f"Index and scan: {result.scanned_count} design(s) scanned, {result.skipped_count} already "
                  f"had current stats, out of {result.total_files}. Nothing was exported.")
    elif result.stopped_before_start:
        header = f"Destination: {result.root_export_dir}"
    elif result.skip_mode_used:
        header += f"\nExported {result.exported_count}, skipped {result.skipped_count} already up to date."
        if result.scanned_count:
            header += f" {result.scanned_count} of the skipped designs were opened only to read their changelog stats."
    if result.indexed_count and not result.stopped_before_start:
        header += f"\nSearch index updated: {result.indexed_count} files."
    if result.zip_path:
        header += f"\nZIP created (an extra copy; the backup folder is unchanged):\n{result.zip_path}"
        if result.failed_files:
            header += f"\n{len(result.failed_files)} file(s) failed this run and are not in it."
    elif result.zip_error:
        header += f"\nZIP not created: {result.zip_error} The backup itself is not affected."
    if result.stop_clicked or result.cancelled:
        processed = result.exported_count + result.skipped_count + len(result.opened_drawings)
        if result.scan_only:
            processed += result.scanned_count
        lines = ["BACKUP STOPPED BY USER"]
        if result.stopped_before_start:
            lines.append("Stop was clicked while the project was still being read and counted, "
                         "before any file was processed. Nothing was backed up.")
        elif result.stop_clicked_at:
            lines.append(f"Stop was clicked at: {result.stop_clicked_at} ({result.stop_clicked_done} of {result.total_files} files processed).")
        else:
            lines.append("Stop was clicked.")
        if result.stopped_before_start:
            pass
        elif processed >= result.total_files:
            lines.append("All files had already been processed, so nothing was left out.")
        else:
            lines.append(f"The run ended after: {result.last_message or '(unknown)'} "
                         f"({processed} of {result.total_files} files processed).")
            lines.append(f"{result.total_files - processed} file(s) were not backed up.")
        header = "\n".join(lines) + "\n\n" + header

    # Each section is (title, items). The preview shows a capped list; the full report gets everything.
    sections = []
    if result.stats_error:
        sections.append(("Could not save the design stats (search will not show them):", [result.stats_error]))
    if result.history_error:
        sections.append(("Could not save the backup history (search will not show last-backup info):", [result.history_error]))
    if result.catalog_error:
        sections.append(("Could not update the search index:", [result.catalog_error]))
    if result.linked_designs:
        sections.append((
            f"{len(result.linked_designs)} assembly design(s) have linked external components and were exported "
            "as links only (referenced parts are not embedded). Export them manually as F3Z from the "
            "Fusion UI for a self-contained backup (Search tab: Linked F3Z = Needs F3Z export; Open in Fusion, "
            "export F3Z, save it as Name.f3z in the Show Backup folder):", result.linked_designs))
    if result.duplicate_names:
        sections.append((
            f"{len(result.duplicate_names)} file(s) share a name with another file in the same cloud folder, "
            "so they were saved with a short id suffix in the name (e.g. \"Name [3fa9c1]\") instead of "
            "overwriting each other:", result.duplicate_names))
    if result.superseded:
        sections.append((
            f"{len(result.superseded)} old file(s) from renamed or moved designs were moved to the "
            f"project's {SUPERSEDED_DIR} folder (nothing was deleted):", result.superseded))
    if result.exported_files:
        sections.append((f"Exported {len(result.exported_files)} file(s) this run:", result.exported_files))
    if result.no_body_designs:
        sections.append((
            f"{len(result.no_body_designs)} design(s) have no visible bodies (sketch-only?), so STEP/STL/3MF "
            "were not written (the Fusion archive was):", result.no_body_designs))
    if result.reexported:
        sections.append(("Re-exported because the cloud file looked newer:", result.reexported))
    if result.opened_drawings:
        sections.append((f"Opened {len(result.opened_drawings)} drawing(s) left open in Fusion for manual export:",
                         result.opened_drawings))
    if result.failed_files:
        sections.append((f"Failed files ({len(result.failed_files)}):", result.failed_files))

    footer = f"Elapsed time: {format_elapsed(result.elapsed)}"

    preview_parts = [header]
    for title, items in sections:
        text = title + "\n- " + "\n- ".join(items[:PREVIEW_CAP])
        if len(items) > PREVIEW_CAP:
            text += f"\n- ... and {len(items) - PREVIEW_CAP} more"
        preview_parts.append(text)
    preview_parts.append(footer)
    if sections:
        preview_parts.append(f"The complete report is in the Text Commands window and {LOG_FILE_NAME}.")

    full_parts = [header]
    for title, items in sections:
        full_parts.append(title + "\n  - " + "\n  - ".join(items))
    full_parts.append(footer)

    return "\n\n".join(preview_parts), "\n\n".join(full_parts)


def write_project_log(root_export_dir, full_report):
    """Append the full report, timestamped, to !Project_Export_Log.txt. Returns an error string or None."""
    try:
        log_path = os.path.join(root_export_dir, LOG_FILE_NAME)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(f"===== {stamp} =====\n{full_report}\n\n")
        return None
    except Exception as err:
        return str(err)
