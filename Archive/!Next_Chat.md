# Next Chat

_Last updated: 2026-12-04_

## Start here
ProjectVault **v2.1.0** (formerly ProjectExporter) is a working Fusion add-in (HTML palette) that backs up cloud projects to a local folder, indexes them for search, and reads each design's Changelog Sidecar stats. Read `CLAUDE.md` (layout, fragile behaviors) and `Archive/!Dev_Notes.md` (API facts, benchmark, v2.1.0 notes, security model, competition, decisions) first. The repo is the private GitHub `edjohnson100/ProjectVault` (branch `main`); nothing is tagged or released. Commit and push only when Ed says so. At the end of the 2026-12-04 session the v2.1.0 work (and these docs) was NOT yet committed.

## What exists
- `ProjectVault.py` -> `commands/PaletteCommand.py` (palette, bridge, profiles, themes, batch runner, browser-view handlers) -> `lib/exporter.py` (export engine), `lib/catalog.py` (index + search), `lib/design_stats.py` (changelog stats), `lib/backup_history.py` (last backups, file paths per id), `lib/orphans.py` (renamed/moved copies), `lib/webview.py` (Open in browser server), `lib/report.py`.
- Palette tabs: **Search** (sticky filters, collapsible results, Open in Fusion, Show Backup, Open in browser, Index section), **Backup** (What to do: Back up | Index and scan only; Scope: one project | several whole projects; formats, options, Clean up renamed files, profiles), **Themes** (with Preview). Title and tabs are sticky.
- Local per-computer data (gitignored): `catalog.json`, `design_stats.json`, `backup_history.json`, `last_activity.txt` (crash breadcrumb), plus `*.json.save` manual copies.

## Session 2026-12-04 (v2.1.0)
Built one-pass backup+index+scan, Index and scan only, multi-project batches, backup history, duplicate-name suffixes, rename/move supersede (`!Superseded`), Show Backup / Open output folder, Open in browser, UI polish. Ed verified most of it in Fusion (duplicate-name and rename tests, browser view, Open in Fusion and Show Backup from the browser). The full-library stress test (wipe export folder + the three JSON files, back up every project) was started 2026-12-03 15:00; ask Ed how it went and check `last_activity.txt` if it crashed.

## Check first next session
1. Result of the full-library run: counts per project, failures, any Fusion crash (breadcrumb file), Search filters (Changelog, Backup) populated for every project.
2. Visual check of the polish in all eight themes, especially Hacker and Hot Pink (accent bars, pills, Theme Preview).
3. Search "Show Backup" for designs backed up before path tracking: needs one more backup pass to record paths.
4. Footer date is hardcoded "December 2026"; update on release.

## Ideas / next steps
- Per-export manifest (cloud id, `dateModified`, version, local path) to replace the mtime heuristic; Inventory and Health tabs; Verify/restore (roadmap in CLAUDE.md).
- "F3Z exported by hand" notes for linked assemblies so the Search list shrinks as Ed works through it.
- Status pill on the "Last backup" line (green current / amber cloud newer).
- Changelog Sidecar starter entries (first-saved date, version count, description) belong in the Sidecar itself or an explicit opt-in mode with a preview; writing into designs bumps `dateModified` and would make every export look stale.
- Reopen the palette automatically after a backup that opened drawings (drawings close the palette).
- Rename pass / icon / trademark footnote decisions are in Dev_Notes (name settled as ProjectVault).
- Timeline Exporter stays a separate add-in (`Archive/Fusion_Timeline_Exporter_Handoff_Prompt.md`).
- The Fusion_Addins template still needs the Theme Designer v1.6.1 update (separate session).

## Ed's preferences seen so far
- Wants clicks, not typing: dropdowns and buttons over free-text fields; clear labels, and controls that do not apply should be disabled, not just ignored.
- Wants full detail logged (Text Commands window and the log file) with capped previews in dialogs.
- Prefers a recommendation with a clear default over option surveys; keep replies short.
- Wants security concerns documented when a feature opens a new surface (as with Open in browser).
- Normal mesh export setting is High refinement; mesh exports apply to the whole design (all visible bodies, one file). Skip-up-to-date should be the normal way to avoid re-exports; nothing is ever deleted locally (old copies are moved to `!Superseded`).
