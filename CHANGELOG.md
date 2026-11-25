# Changelog

All notable changes to **ProjectVault** are documented in this file.

## [2.0.0]

### Added
- **Search tab and local catalog.** Index a project once (Index section: pick a project, click **Index this project**) and ProjectVault saves a list of its files on this computer (`catalog.json`, not synced). Then search by name, folder or project as you type, and filter by project, type (design, linked assembly, drawing, other), modified date and sort order. Results open in Fusion with one click. Re-indexing reports how many files are new, changed or removed. Indexing runs in small steps with a Stop button, and is only ever started by you.
- **Changelog Sidecar stats in Search.** Whenever a backup opens a design, it also counts that design's Changelog Sidecar entries, milestones and attributes (saved in `design_stats.json`, not synced). Search gets a **Changelog** filter (has entries / scanned with none / not scanned yet), a **Most changelog entries** sort, and result rows showing the counts and the latest entry. A new Backup option, **Scan changelog attributes only**, opens each design just to read these stats without exporting anything or needing a destination. Designs skipped as up to date keep their previous stats.

### Changed
- Converted from a one-shot script into a Fusion add-in with a dockable palette, built on the standard add-in template (header, Themes tab, footer, theme import/export).
- The old step-by-step prompts are now fields on the palette's **Backup** tab: project, folder, destination (with Browse), skip-if-up-to-date, include other files, and drawing handling.
- The project and folder fields are dropdowns filled from the cloud only when you click their **Load list** buttons (reading large hubs and projects can hang Fusion), with a **Use current** button for the project open in the Data Panel. The destination is labeled as the parent folder, with a live preview of the exact folder the backup will use.
- Updated to the Theme Designer Pro v1.6.1 theme standard: all 74 theme variables, the seven bundled themes (Default Light, Classic Dark, Ocean, Hacker, Gruvbox Light, Warm Sepia, Hot Pink) plus System, and the standard's element rules. Saved theme names from the old built-ins (Light, Dark, Midnight, Sandstone) are migrated automatically. Theme import and export follow the fleet contract (built-in names are rejected, fonts travel with a theme, style.css exports are self-contained).
- After loading a project's folder list, the hint shows the folder and design counts (for example, "42 folder(s), 313 design(s) loaded.").
- **Start Backup**, its progress bar and the footer are pinned to the bottom of the palette so they never scroll out of sight.
- Backup settings can be saved and loaded as named **profiles**.
- Progress shows in the palette (no separate Fusion progress dialog); the last result is shown in the palette.
- Live progress panel in the palette: Exported, Skipped, Failed and No bodies counters, plus a "Stop after next export" button. The panel appears the moment you click Start Backup, before the project is read and counted.
- Stop responds between files, including while the project is still being read and counted. The backup runs in small steps so Fusion can deliver the click.
- A stopped backup is recorded in the Text Commands window, the Last backup result box and `!Project_Export_Log.txt`: where Stop was clicked, where the run ended and how many files were left out.
- Reports list the files exported in each run, with the formats written (for example "Lucy Logo (F3D, STEP, STL, 3MF)").
- **Open log file** and **Open log folder** buttons under Last backup result open the log in its associated app, or its folder.
- The "Re-exported because the cloud file looked newer" list now shows only files that really were out of date.
- New **Design formats** section: besides the Fusion archive (.f3d), designs can be exported as STEP, STL and 3MF. Each exports the whole design (root component, all visible bodies) as one file. STL and 3MF use high mesh refinement. Designs with no visible bodies (such as sketch-only designs) skip STEP/STL/3MF and are listed in the report instead of failing. Skipping is per format, so adding a format later only creates the missing files. Formats are saved in backup profiles.
- The export logic moved into `lib/exporter.py` and `lib/report.py` with no change in behavior.

### Notes
- The add-in must now be installed in the **Add-Ins** list (`API\AddIns`), not Scripts.

## [1.0.0]

### Added
- Initial release.
- Recursively exports every Fusion design in a cloud project, or a chosen folder or subfolder, to a local directory.
- Recreates the cloud folder structure locally.
- Saves designs as `.f3d` files. Designs with linked external components are saved as `Name.f3z.f3d` so Fusion recognizes them on upload. These keep their links to the original designs but do not embed the referenced parts.
- Optional download of non-design files (txt, csv, zip, etc.) stored in the project, via a Yes/No prompt.
- Incremental export: when a previous export exists, optionally skip files that are already up to date (based on the cloud file's modified date) instead of overwriting everything.
- Elapsed time shown in the final summary.
- Drawings (which can't be downloaded) can be auto-exported as PDF, DXF and/or DWG, opened and left open in Fusion for manual export, or skipped, chosen via a prompt.
- Designs with linked external components are listed in the summary so they can be exported manually as true F3Z files.
- The same full report is appended, with a timestamp, to `!Project_Export_Log.txt` in the export folder. The "!" prefix sorts it to the top of the folder.
- The complete, uncapped report (counts, assemblies, re-exports, opened drawings, failures, elapsed time) is written to the Text Commands window. The summary dialog shows a capped preview.
- Progress dialog with a Cancel button, and a summary report listing any files that failed.
