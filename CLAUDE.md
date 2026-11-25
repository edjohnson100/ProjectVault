# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

ProjectVault is a Fusion add-in (Python) that backs up Fusion cloud projects to a local drive and, over time, grows into a management dashboard (search, inventory, health, verify). It started as a one-shot script (v1.x) and was converted in place to the palette add-in template in `D:\GitHub\_Templates\Fusion_Addins` (v2.0.0). Follow that template's `CLAUDE.md` and `Archive/!Fleet_Standardization_Prompt.md` for palette conventions (header, Themes tab, footer, CSS variable schema, retry-looped startup request, Python-owned state, no `localStorage`).

There is no build system or test suite. `adsk.*` only exists inside Fusion, so verify by loading the add-in (Shift+S -> Add-Ins -> "+") and using the palette.

## Layout

- `ProjectVault.py` - template entry (`run`/`stop` -> `commands.start()/stop()`).
- `config.py` - IDs and constants; `ADDIN_VERSION` is read from the manifest (never hardcode a version).
- `commands/PaletteCommand.py` - palette lifecycle, Python<->HTML bridge (`PaletteHtmlEventHandler`), backup profiles (the template's config manager), theme + geometry persistence. The template's preview/generate/grouped-undo code was removed on purpose: backups never modify the model.
- `lib/exporter.py` - the export engine. `run_export(app, ui, ExportOptions, on_progress)` -> `ExportResult`. Pure of palette concerns; progress goes through the `on_progress` callback.
- `lib/catalog.py` - local catalog (`catalog.json`, gitignored): `crawl_project` is a stepped generator (one yield per folder, driven by `PaletteCommand._catalog_step` on its own custom event, same reason as the backup); `search()` runs in Python and returns at most 200 capped results, so no big payloads cross the bridge. Records: id, name, ext, kind (design/assembly/drawing/other), folder, modified, version, links. Optional DataFile properties are read through `_prop()` so a missing one never fails a crawl. Drawing detection (`ext == 'f2d'`) and `app.data.findFileById` (Open button) are UNVERIFIED in Fusion; the crawl logs `extension=kind` counts to Text Commands to check.
- `lib/design_stats.py` - per-design Changelog Sidecar stats (`design_stats.json`, gitignored, keyed by DataFile id, separate from the catalog so re-indexing never wipes it). `scan_design(design)` reads the root component attributes (group `EdJ_ChangelogSidecar_Group`, name `EdJ_ChangelogSidecar_Data` = JSON list of {timestamp, user, note}; milestones are `archive_<timestamp>` attributes in the same group; names mirror `D:\GitHub\ChangelogSidecar\config.py`). Called from `exporter.handle_design` for every design it opens (skipped-as-current designs keep old stats) and by scan-only mode (`ExportOptions.scan_only`: opens designs, exports nothing, no destination). `catalog.search` joins the stats (changelog filter, `entries` sort). UNVERIFIED in Fusion: that DataFile.id matches between catalog and backup, and the scraped counts on a real model.
- `lib/report.py` - `build_reports(result)` (capped preview + full text) and `write_project_log()` (appends to `!Project_Export_Log.txt` in the project's export folder).
- `resources/` - `ProjectVault_Index.html`, `style.css`, `script.js`, `themes/`.

## Behaviors that are easy to break (learned the hard way)

- `fileExtension` on non-design files returns Fusion's internal type (zip -> `bz`, txt -> `sql`, images -> `art`). Never append it to a file name; the cloud name already carries the real extension.
- `createFusionArchiveExportOptions` appends `.f3d` to any name not ending in it. Linked designs are passed a `.f3z` name so they land as `Name.f3z.f3d` (Fusion recognizes that on upload); the skip check must look for the on-disk name (`disk_path`). These files keep links but do not embed referenced parts. A true F3Z needs the UI export, so linked designs are listed in the report.
- Design formats (f3d, STEP, STL, 3MF) are exported from one open document per design, whole design (root component) only; the skip check is per format via `design_output_paths`. STL/3MF use high refinement. Verified live. Sketch-only designs (no visible bodies) skip STEP/STL/3MF via `has_visible_bodies` and are reported separately (STEP would otherwise write an empty file; STL/3MF fail). See `Archive/!Dev_Notes.md`. Keep module-level constant names unique in `lib/exporter.py` (`DESIGN_EXTENSIONS` is the f3d/f3z tuple used by `is_design`; the format map is `FORMAT_FILE_EXT`).
- Drawings cannot be downloaded (`download()` raises "not available for download"); they are opened and exported through `Drawing.exportManager` (PDF reliable; DXF/DWG are preview features; no CSV API). Product lookup needs the fallbacks in `export_drawing`.
- Opening a drawing makes Fusion close the palette (verified live), and the backup keeps running. Palette handles captured at run start go stale, so `_finish_backup` writes the report and log first and sends through `_try_send()` (fresh lookup, failures swallowed); if the palette is gone it shows a message box with the log path. `run_export` shows a one-time message box before the first drawing is processed (`warn_palette_will_close`).
- Skip-if-up-to-date compares local mtime to the cloud file's `dateModified`.
- Long-running work stays on the main thread but is a generator (`run_export` yields after each file) driven one step per custom event by `PaletteCommand` (`_backup_step`). Fusion does NOT deliver palette messages (Stop) to Python while any Python handler is running, even with `adsk.doEvents()`; a single long handler made Stop arrive only after the run finished. `adsk.doEvents()` is still used so the palette repaints; progress and Stop live in the palette. Do not add a native progress dialog: it swallows palette clicks.

## Roadmap

See the approved plan: catalog + Search tab, then Backup polish (manifest per export), Inventory/Health, Verify/restore. Version 2.0.0 is Phase 0: the template conversion with a Backup tab at parity with v1.

## Theming

Follows Theme Designer Pro v1.6.1 (`D:\GitHub\ThemeDesigner`): 74 variables in `:root`, 72 per `:root[data-theme]` block (the two font variables are global settings), built-ins are Default Light, Classic Dark, Ocean, Hacker, Gruvbox Light, Warm Sepia, Hot Pink plus System (follows the OS). `THEME_VAR_NAMES`/`BUILT_IN_THEMES` in `script.js` and the theme blocks in `style.css` must stay in sync with the Designer's `Theme_Designer_Pro_Bundled_Themes.css`. Legacy theme names are migrated in `commands/PaletteCommand.py` (`LEGACY_THEME_MAP`). The Designer's audit script can check parity: add a `ProjectVault` entry to a copy of `Archive/audit_addins.js` and run it.
