# Fusion Script Template — User Guide

How to start a new script from this template. Two phases: a mechanical rename pass (do this yourself, or hand it to the assistant as a checklist — no discussion needed), then the actual feature conversation (don't get interviewed for this, just explain the project).

## Phase 1 — Copy and rename

1. Copy the template folder, rename it to the real script name (PascalCase, no spaces) — Fusion requires the folder name to match the script's main `.py` file name exactly.
2. Rename:
   - `ScriptName.py` → `<Name>.py`
   - `ScriptName.manifest` → `<Name>.manifest`
   - `ScriptNameAppIcon.png` → `<Name>AppIcon.png` (and update `iconFilename` in the manifest to match)

   Fusion accepts both PNG and SVG for the app icon; this template uses PNG.
3. In `<Name>.manifest`, drop in a fresh GUID for `id` and fill in `description`.
4. Load it in Fusion once: press `Shift + S` to open the **Scripts and Add-Ins** dialog, click the **"+"** icon next to the search box and choose **Script or add-in from device**, then select this folder. Confirm it still runs before writing any feature code. Cheap sanity check that the rename didn't break a path.

This part is mechanical. Do it yourself or hand the assistant the checklist above — no interview needed.

## Phase 2 — The feature conversation

Don't make the assistant interview you. Explain the project like you would to a person: what it does, roughly how (sketch it, extrude it, whatever the actual operation is), and any Fusion-specific constraints you already know (needs Hybrid design intent, needs a specific workspace, etc.).

Unlike the add-in template, there's no toolbar placement or tab layout to decide up front — a script has no persistent UI. It runs once from `run(context)` and exits. If it needs input, that's a one-shot `ui.createFileDialog()`, `ui.inputBox()`, or a single `adsk.core.CommandCreatedEventArgs` dialog you build for the occasion — not a config manager or theme system, since those only make sense for something that stays open across sessions.

Everything else — error handling shape, whether to log to the Text Command window via `app.log(...)`, how much of the operation to wrap in one undo-friendly transaction — is a judgment call the assistant can make from your description. It doesn't need a formal Q&A pass for that; just push back if something looks wrong once you see the plan.
