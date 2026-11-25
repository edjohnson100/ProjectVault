# Next Chat

_Last updated: 2026-11-24_

## Start here
ProjectVault v2.0.0 (formerly ProjectExporter) is a working Fusion add-in (HTML palette) that backs up cloud projects to a local folder. Read `CLAUDE.md` (layout, fragile behaviors) and `Archive/!Dev_Notes.md` (API facts, benchmark, design formats, competition, decisions) first. Work is committed and pushed to the private GitHub repo `edjohnson100/ProjectVault` (branch `main`); nothing is tagged or released. Commit and push only when Ed says so.

## What exists
- `ProjectExporter.py` -> `commands/PaletteCommand.py` (palette, bridge, profiles, themes) -> `lib/exporter.py` (export engine, `run_export`) and `lib/report.py` (reports, `!Project_Export_Log.txt`).
- Palette: Backup tab (project/folder dropdowns loaded only on "Load list", destination with live preview, **Design formats** (f3d/STEP/STL/3MF), skip-up-to-date, include other files, drawing handling, profiles) and Themes tab (Theme Designer Pro v1.6.1). Start Backup is pinned to the bottom.
- Docs are current as of 2026-11-10: README, CHANGELOG, Release Notes (v2.0.0 draft), Dev Notes, CLAUDE.md.

## Session 2026-11-24 (Search tested in Fusion; drawings + changelog stats added)
- **Phase 1 (catalog + Search) works in Fusion** per Ed; committed and pushed.
- **Drawings close the palette (verified live).** Opening a drawing makes Fusion close the palette; the backup keeps running. This used to crash `_finish_backup` (stale palette handle) before the report/log were written. Fixed: report and log are written first, sends go through `_try_send()` with a fresh lookup, and a message box shows the log path if the palette is gone. `run_export` also shows a one-time message box before the first drawing is processed (verified by Ed). Open idea: reopen the palette automatically when a backup finishes.
- **Changelog Sidecar stats (built, Ed says the workflow "works" but will take getting used to).** `lib/design_stats.py` scrapes entries/milestones/attributes from designs a backup opens; `design_stats.json` is separate from the catalog; Search has a Changelog filter, a "Most changelog entries" sort and stat lines on rows; Backup tab has "Scan changelog attributes only" (no export, no destination). Still unverified: scraped counts against a model with known entries, and that `DataFile.id` matches between catalog and backup. If stats do not show in Search, check the id join first. Ideas: make the scan-only workflow easier to discover (e.g. a Search-tab button), re-scan only designs whose version changed.
- Uncommitted at end of session: nothing (all pushed).

## Sketch-only detection (verified 2026-11-10)
`has_visible_bodies()` in `lib/exporter.py` skips STEP/STL/3MF for sketch-only designs ("3DP Nozzle", "Dinosaur 3D Puzzle 2.8mm") and lists them under "no visible bodies" in the report; the bogus stale list is gone. Optional follow-ups: a Low/Medium/High mesh refinement dropdown (default High); reuse the no-bodies check in Inventory/Health later.

## Palette progress panel and stepped backup (Stop verified 2026-11-10)
The backup now runs as a generator stepped by custom events (see Dev_Notes: Stop must be stepped), because palette messages are not delivered during a long handler. Test Stop during counting and during skipping; send the timestamped Text Commands lines if it still fails.
Counters (Exported/Skipped/Failed/No bodies) and a "Stop after next export" button in the pinned bar (`resources/*`, `exporter.request_stop`, `PaletteCommand` `stop_backup`). Test in Fusion: counters update, Stop ends the run after the current file and the report says cancelled, button resets for the next run. If Stop doesn't register (click only delivered during `adsk.doEvents()`), see Dev_Notes. The native Fusion progress dialog was removed (it blocked palette clicks, which is why Stop did not respond); re-test Stop without it. Ed chose an in-palette panel over a second palette window.

## Phase 1 built 2026-11-23 (UNTESTED in Fusion, not committed)
Search tab (first tab) + `lib/catalog.py` + catalog actions in `PaletteCommand` (`index_project`, `stop_index`, `remove_indexed`, `search`, `open_file`). Scope decision: the catalog is indexed **per project, on click** (not whole-hub) because cloud reads can hang Fusion; search spans all indexed projects. Offline test of search/save/classify passed with stubbed adsk. To verify in Fusion: index a project (the Text Commands log prints `extension=kind` counts: confirm drawings show as `f2d=drawing`), search/filters, Open button, re-index counts (new/changed/removed), Stop, Remove, empty-catalog state, all themes on the new tab. Repo: private GitHub `edjohnson100/ProjectVault`, first commit pushed; this phase's changes are uncommitted. **Tomorrow:** Ed tests this in Fusion first (re-add the add-in from `D:\GitHub\ProjectVault`, since the folder was renamed); fix whatever fails, then commit and push when Ed says so. Details: Dev_Notes "Catalog + Search". After that: backup manifest, then Inventory/Health.
Also fixed up this session: the "Start here" line below still says nothing is committed; the first commit now exists. Ed's backup profiles (`commandConfig/presets/`) are gitignored, so they exist only on his drive.

## Next phase (approved plan: `C:\Users\edjoh\.claude\plans\yes-that-folder-selection-reflective-babbage.md`)
1. **Catalog + Search tab** (biggest new value and Ed's main differentiator): crawl the hub once into a local JSON catalog (name, extension, project, cloud folder path, `dateModified`, version, `hasChildReferences`), refresh incrementally, search/filter locally. Cloud reads can hang Fusion on large hubs: keep every crawl user-triggered and chunked with `adsk.doEvents()`.
2. Backup polish: per-export manifest (cloud id, `dateModified`, version, local path) to replace the mtime heuristic.
3. Inventory and Health tabs, then Verify/restore.

## In flight / pending
- **Version:** stays 2.0.0 until the first release (decided 2026-11-10); nothing committed, tagged or pushed.
- **Renamed to ProjectVault (decided 2026-11-23):** files, README (with trademark footnote), CHANGELOG, CLAUDE.md, release notes updated; GUID kept. Ed must rename the folder `ProjectExporter` -> `ProjectVault` (Fusion needs folder = .py = .manifest name) and re-add it in Fusion. Old notes follow:
- **(old) Rename:** no "Fusion"/"Autodesk"/"DWG" in the name (Autodesk trademark policy, verified; see Dev_Notes and `Archive/New Name Discussion.md`); add the policy footnote to README/release notes; shortlist Project Vault / Project Atlas, with Fusion in the tagline. Original notes: Ed is working on the **app icon** and may **rename** the add-in. Name ideas given: ProjectVault (recommended), CloudKeeper, DesignDepot, FusionLifeboat, ProjectPilot, DesignFinder, ProjectAtlas. Since the competition (Project-Archiver) already covers export, a name signalling search/dashboard fits better. If renamed, do the full rename pass listed in `!Dev_Notes.md` (open items) and keep the GUID.
- **Timeline Exporter:** decided to be a separate add-in (see Dev_Notes). Handoff brief: `Archive/Fusion_Timeline_Exporter_Handoff_Prompt.md`. Not started.
- Still to test live: the live theme checklist (see Dev_Notes), the Open log file / folder buttons, and the "Exported N file(s)" list on a normal full run.
- README could get a short "Similar tools" note (Project-Archiver) once the positioning is settled.
- The Fusion_Addins **template** still needs the Theme Designer v1.6.1 theme update; Ed will do that in a separate session. This repo's `style.css` theme section, the theme section of `script.js`, and the migration code in `PaletteCommand.py` can be lifted.
- Footer date "November 2026" is hardcoded in the palette HTML (correct for now).

## Ed's preferences seen so far
- Wants clicks, not typing: dropdowns and buttons over free-text fields.
- Wants full detail logged (Text Commands window and the log file) with capped previews in dialogs.
- Prefers recommendations with a clear default over option surveys; keep replies short.
- Normal mesh export setting is High refinement; mesh exports apply to the whole design (all visible bodies, one file).
