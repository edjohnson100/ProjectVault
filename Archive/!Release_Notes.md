# Release Notes

*Scratchpad and archive for GitHub Releases. Copy the Release Title and Release Notes block directly into the GitHub Releases form.*

---

## How to cut a release zip

`git archive` builds a zip straight from a git ref, and its `--prefix` flag controls the folder name baked into the archive — this is how to get a `ScriptName/` root folder instead of the `ScriptName-main/` GitHub's own "Download ZIP" button produces (which is why the README's install instructions currently have to tell users to manually rename it).

```
git archive --format=zip --prefix=ProjectVault/ -o ProjectVault-v1.0.0.zip HEAD
```

- Swap `HEAD` for a tag (e.g. `v1.0.1`) once tags are actually being created, so the zip always matches the tagged release rather than whatever's currently checked out.
- Bump the output filename's version to match each release.
- Note: this only works once the v1.1.0 tag actually exists (git tag v1.1.0 on the commit you want, then git push origin v1.1.0 if you want it on GitHub too) — running it against a tag that doesn't exist yet fails with something like fatal: v1.1.0 is not a valid tree.

```
git archive --format=zip --prefix=ProjectVault/ -o ProjectVault-v1.1.0.zip v1.1.0
```

When publishing to GitHub Releases, upload the resulting zip as a release asset and add a line to the release body naming it, e.g.: *"📦 Download the current release (`ScriptName-v{version}.zip`) from the **Assets** section below."*

## GitHub Repo Link Syntax

Markdown link syntax is [link text](path#anchor). GitHub auto-generates anchors from headings by lowercasing the text, replacing spaces with hyphens, and stripping punctuation.

For your README's ## Installation heading, the anchor is #installation:

Same repo, another file (e.g. from this Release Notes file): [Installation Instructions](README.md#installation)
Full GitHub URL (e.g. to paste into a GitHub Release description): [Installation Instructions](https://github.com/edjohnson100/ScriptName#installation)
If you want to link to a more specific subsection instead, the slug follows the same rule:

### Manual Installation Options → #manual-installation-options
#### Option 1: Install in the Default Fusion Directory → #option-1-install-in-the-default-fusion-directory (the colon gets dropped)

# Release Note Archive Starts Here

---

## v2.0.0

**Release Title:** ProjectVault v2.0.0: now an add-in with a palette

**Release Notes:**
- ProjectVault is now a Fusion **add-in** with a dockable palette (install it under Add-Ins, not Scripts). The v1 prompts are fields on a **Backup** tab, with **Start Backup** and the progress bar pinned to the bottom.
- Pick instead of typing: dropdowns for the cloud project and folder (with **Use current** for the project open in the Data Panel). The lists load only when you click **Load list**, because reading a large hub can pause Fusion; the folder list also reports a design count.
- The destination is labeled as the parent folder, with a live preview of the exact folder that will be used.
- **Skip up-to-date files** makes repeat backups fast (313 designs: about 5 minutes versus 46 minutes for the first full export).
- Choose design formats: Fusion archive (.f3d), STEP, STL and 3MF (whole design as one file; STL/3MF at high refinement). Repeat runs only redo missing or outdated formats.
- Live progress panel with Exported / Skipped / Failed / No bodies counters and a **Stop after next export** button; a stopped run is recorded in the report and log. Designs with no visible bodies (sketch-only) are reported instead of failing.
- **Open log file** and **Open log folder** buttons, and a list of exactly which files were exported in each run.
- Optional download of non-design files (txt, csv, zip, images); drawings can be exported to PDF (DXF/DWG where the API allows) or opened for a manual export.
- Designs with linked external components are saved as `Name.f3z.f3d` and listed in the report, because the API export keeps their links but does not embed the referenced parts.
- Full report in the Text Commands window and a running `!Project_Export_Log.txt` in each export folder.
- Backup profiles, and the seven standard themes plus System (Theme Designer Pro v1.6.1), with theme import and export.

📦 Download the current release (`ProjectVault-v2.0.0.zip`) from the **Assets** section below.

---

## v1.0.0

**Release Title:** ProjectVault v1.0.0

**Release Notes:**
- Initial release: recursively exports every design in a Fusion cloud project (or a chosen folder) to a local directory, preserving folder structure.
- Designs with external references are saved as `Name.f3z.f3d`; all others as `.f3d`.

📦 Download the current release (`ProjectVault-v1.0.0.zip`) from the **Assets** section below.

---
