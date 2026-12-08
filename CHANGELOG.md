# Changelog

All notable changes to **ProjectVault** are documented in this file.

## [2.4.0]

### Added
- **Each backup keeps its own data.** The search index, the changelog stats and the backup history now live in a `!ProjectVault_Data` folder inside each backup destination, so different backups never share or overwrite each other's catalog, and the data travels with the backup when you copy or move it. The first time a destination is used its folder is created and seeded from the data the add-in kept before (the history is limited to files that destination actually holds; nothing is moved or deleted).
- **Backup data section on the Search tab.** Shows which backup location Search is using, with a list of recent locations and a **Choose...** button. Search works on one backup at a time. **Open in browser** shows the location read-only.
- **Index and scan ask for a location the first time.** Index and "Index and scan only" need no destination field, so the first time you use them with no location chosen a folder dialog asks for one, then it is remembered.

### Changed
- The backup history stores file paths relative to the backup location, so moving the backup folder or the drive getting a new letter no longer breaks "where was this written".
- If the chosen location is not reachable (a drive that is not mounted), Search says **Backup location not available**. The add-in never silently re-creates the folder or falls back to old data.
- Until a location is chosen, an existing install keeps using the data files in the add-in folder, exactly as before. Those files stay where they are after the move and can be deleted once you are happy with the new setup.

## [2.3.0]

### Added
- **Drawings are processed last.** Opening a drawing makes Fusion close the palette, so drawings are now collected during the backup and handled as a final phase, after every other file. The palette stays available for the whole main backup. The progress panel announces the drawing phase and its count before the first drawing opens, and Stop works between drawings.
- **The palette comes back.** If Fusion closes the palette during the drawing phase it is shown again at the end, in the position it was in, with the final result (unless you closed it yourself before the drawings started). Progress, a pending Stop and the last result are kept in the add-in and shown again whenever the palette is recreated or reopened by hand.
- **Create ZIP after backup** (Backup tab, Options; off by default). After a backup finishes, an extra timestamped ZIP of the project folder is written next to it in the destination (for example `Project_20261207_174850.zip`). It includes files skipped as up to date, `!Superseded` and the log. It is written as a `.part` file and renamed only when complete, runs in steps so Stop works, and is not created if the run is stopped or fails. The backup folder itself is unchanged and is still what "Skip files that are already up to date" compares against.
- **A second toolbar entry** under **Utilities > Add-Ins** (same command as **Solid > Create**).

### Fixed
- Backing up to a new destination no longer reports hundreds of false "failed files". Older copies of the same designs in another destination folder are now left alone instead of being treated as renamed files (nothing was ever deleted).

## [2.2.0]

### Added
- **Track hand-exported F3Z files for linked assemblies.** A backup can only write a link-only archive (`Name.f3z.f3d`) for designs with linked external components. A new **Linked F3Z** filter on the Search tab (**Needs F3Z export** / **F3Z saved**) lists them. Open one in Fusion, export F3Z, and save it as `Name.f3z` in the **Show Backup** folder; the result card shows the exact name to use. Each search checks for that file, so there is nothing to re-index: the card shows **saved** (a readable zip newer than the cloud version), **out of date** (the cloud design changed after the export) or **not readable**. Nothing is stored or written into your designs, and the backup, skip check and **Clean up renamed files** leave the `.f3z` alone. The to-do card is an italic, colored callout with the file name in bold, in the theme's warning (to do) or success (done) colors. Works in Open in browser too. The backup report's linked-assembly list now points to this workflow.

### Changed
- The add-in icon images (`ProjectVaultAppIcon.png`, `toolClip.png`) are much smaller; the release zip is about half the size.

## [2.1.0]

### Added
- **One pass does everything.** Every backup now also refreshes the Search index for the files it walks and reads each design's Changelog Sidecar stats. A design skipped as up to date is still opened (without exporting anything) if it has never been scanned or has changed since its last scan, so a repeat backup fills in any missing stats.
- **"What to do" mode: Back up, or Index and scan only.** Index and scan only exports nothing, needs no destination folder or format, and only opens designs whose stats are missing or out of date. In this mode the Where to save it, Design formats and Options sections are greyed out so it is clear what applies. This replaces the old "Scan changelog attributes only" checkbox.
- **Several projects in one run.** A new **Scope** dropdown on the Backup tab lets you tick any number of whole projects (with a filter box and "Tick shown / Untick shown") and run a backup or an index-and-scan over them one after another. Each project saves its own index, stats, backup history and log as it finishes, so Stop or a Fusion crash only loses the project in progress. Stop also ends the whole batch.
- **Crash breadcrumb.** Every progress message is written to `last_activity.txt` (not synced) just before the work happens, so after a Fusion crash with no error message the file names the project and file being processed.
- **Local backup history.** Each backup records, per design, the date, the formats written, the cloud version and where the files went (`backup_history.json`, not synced). Search rows show "Last backup: date, formats (version)", a note when the cloud has a newer version, and "Not backed up yet". A new **Backup** filter (Any / Backed up / Never backed up) joins the Search filters. Nothing is written into your designs or the cloud, so backups never make designs look newer than their exports.
- **Duplicate names are safe.** Fusion allows several files with the same name in one folder, and they used to overwrite each other locally. Files that share a name are now saved with a short id suffix (for example `Name [3fa9c1]`), and the report lists each one with the name it was saved as.
- **Renamed or moved designs no longer leave stale copies.** Backups track each design by its cloud id. When a design is renamed or moved, the next backup writes it under its new name and moves the old file to a `!Superseded` folder inside the project's backup folder (nothing is deleted, and files another design still uses are left alone). A new **Clean up renamed files** section finds old files left over from earlier backups (local files that match no cloud file in the index) and moves them to `!Superseded` on request.
- **Open in browser.** An **Open in browser** button on the Search tab shows the same Search (query, filters, sorting, Open in Fusion, Show Backup, your current theme) in a normal browser window for a larger view. See Security below.
- **Show Backup** button on each search result opens your file manager with the backed-up file highlighted. **Open in Fusion** now sits above it, and the Design / Linked assembly / Drawing pill moved next to the name.
- **Open output folder** button on the Backup tab opens the backup location in Explorer or Finder.
- **Look and feel.** The title and tabs stay pinned while a tab scrolls (the Search filters stick just below them), the Search query and filters stay pinned while results scroll, and results are in their own collapsible section with a match count. Buttons use the theme's primary, secondary and danger colors, kind pills use the status colors, sections get an accent bar, and the Themes tab has a Preview of the current theme's controls.

### Changed
- Backup and index-and-scan runs report how many files were indexed, how many skipped designs were scanned, which files were saved with a duplicate-name suffix, and which old files were moved to `!Superseded`.
- The Font family dropdown on the Themes tab no longer shows blank when the saved value is not one of the choices; it falls back to the first one.

### Security (Open in browser)
Open in browser starts a small web server inside Fusion, so it is deliberately locked down:
- **Only on request, only on this computer.** The server starts when you click the button, listens on `127.0.0.1` (never on the network) on a random port, and stops when the add-in unloads or Fusion closes.
- **Random access key.** The link contains a random key that becomes an HttpOnly, SameSite=Strict cookie. Every request without the cookie is refused, and a new key is made each session, so old links stop working.
- **Rebinding protection.** Requests whose Host header is not this server (127.0.0.1 or localhost with the right port) are refused, which blocks DNS-rebinding attacks from other websites. No cross-origin (CORS) access is allowed.
- **Almost nothing is exposed.** Only the three page files are served (no directory listing, no path traversal, no data files), request bodies are capped at 100 KB, and only four actions are accepted: load the page's starting data, search, Show Backup and Open in Fusion. Starting backups, changing settings and reading the cloud are not available from the browser.
- **No Fusion API on server threads.** The server only reads local files. "Open in Fusion" is handed to Fusion's main thread through a custom event, and the theme data is gathered on the main thread when you click the button.
- **Paths never come from the page.** Show Backup looks the file up in the local backup history by cloud id; Open in Fusion looks the id up in the cloud before opening anything.
- **Limits to know about.** The connection is plain HTTP on your own machine. The link (with its key) appears in your browser's address bar and history, so do not share it, and anyone who has it can see your file, project and changelog names in Search until you restart Fusion. Another program on your computer cannot connect without the key.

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
