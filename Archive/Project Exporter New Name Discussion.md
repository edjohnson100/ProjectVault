# Project Exporter

(A new, unreleased, add-in Ed is developing)

## New Name Discussion

```
Note: This doc was composed by Claude AI
       and (barely) edited by Ed
```

### Background
This add-in started as a one-shot Fusion script (v1) that backs up a cloud project to a local drive. I turned it into a full add-in with its own palette (v2.0.0), and I'm looking for a better name before releasing it.

Backup tools for Fusion already exist, and I know that. Two worth mentioning:
- **Project-Archiver** (by Patrick Rainsberry, free and open source). It is well maintained and exports more formats than mine, including IGES, SAT/SMT and electronics, and can include all versions of a design.
- **ExportKit Pro** (paid, about $79).

I'm continuing with this one because it does several things differently, and I plan to add more:
- **Skips by date, not name.** Repeat backups only redo files that changed in the cloud. Project-Archiver skips by file name only, so a changed design isn't re-exported.
- **Backs up non-design files** (zip, txt, csv, images) stored in the project, and exports drawings.
- **Doesn't lock up Fusion.** It shows live progress with counters and has a Stop button.
- **Tells you what it couldn't fully back up,** such as linked assemblies and sketch-only designs, and keeps a running log in each backup folder.
- **Planned:** fast local search of the whole hub, a project inventory, backup health and history, and a check of a backup against the cloud. Fusion's built-in search is slow and buggy, and search is probably the biggest reason to keep building.

Because the competition already covers export well, I don't want to compete on formats. A name that signals "keeping and finding your projects" fits better than one about exporting.

### What it does (v2.0.0)
- Backs up a whole Fusion cloud project, or one folder, to your local drive, keeping the cloud folder structure.
- Exports each design as a Fusion archive (.f3d), with optional STEP, STL and 3MF, one file per format.
- Repeat backups are fast. Files already up to date are skipped, so only new or changed designs are exported.
- Downloads the other files stored in the project (zip, txt, csv, images), and can export drawings to PDF, DXF or DWG.
- Pick, don't type: dropdowns for the project and folder, and a Browse button for the destination.
- Live progress with counters for exported, skipped and failed files, and a **Stop** button.
- Flags designs that can't be fully backed up. These are assemblies with linked parts and sketch-only designs with no bodies.
- Keeps a running log in each backup folder, with buttons to open the log or its folder.
- Saves your settings as named backup profiles, and has seven themes plus System.

**Planned next:** a fast local search of your whole hub, a project inventory, backup health and history, and a check of a backup against the cloud.

### Not included (future consideration)
- **Electronics:** Fusion Electronics designs (schematics and PCB boards), and their outputs such as Gerber and drill files, Eagle-format files and a bill of materials. Cloud electronics libraries are separate. Project-Archiver exports these.
- **Manufacture (CAM):** setups and toolpaths live inside the design, so the `.f3d` backup already contains them. Not exported separately: G-code and NC program files, setup sheets, and tool libraries.
- **Simulation:** study setups are stored in the design, but result files aren't backed up on their own.
- **Drawings and visuals:** drawing tables can't be exported as CSV through the API. Renderings, animations and saved views aren't exported as separate files.
- **History and metadata:** only the latest version of each design is backed up, not earlier versions. Comments and markups, project members and permissions, and tags aren't saved.
- **Linked assemblies:** designs with linked parts are saved as links only, without the referenced parts embedded. They are flagged in the report. A true self-contained F3Z needs manual intervention using Fusion's own export.
- **Other CAD formats:** IGES, SAT/SMT and similar. Mesh and STEP exports cover the whole design as one file, not per body or component.
- **Hub-level items:** shared libraries such as materials, appearances and templates aren't project files, so they aren't in a project backup.

*Question for the class: does anyone use electronics or CAM and want those covered?*

### Autodesk trademark guidance (verified against the policy text)
Source: https://www.autodesk.com/company/legal-notices-trademarks/trademarks/guidelines-for-use (text read 2026-11-10; this is a summary, not legal advice).

**What the policy says for a product made for use with an Autodesk product**
- You **may** use the Autodesk trademark in a referential phrase such as "for", "for use with", "compatible with" or "runs on".
- **Use your own product name,** and make it distinct from, and more prominent than, the Autodesk trademark.
- **Don't incorporate Autodesk trademarks into your product name.** Don't use a name that is similar to, or a variation on, an Autodesk trademark. Don't use a name or statements that suggest it is an Autodesk product, or imply endorsement or sponsorship.
- **Include a trademark footnote.** The policy's wording: "Autodesk, (list additional trademarks in alphabetical order) are trademarks of the Autodesk group of companies. [Your business name] is not affiliated with Autodesk."
- **Use trademarks as adjectives,** placed before the product or service they describe: not as nouns or verbs, not possessive or plural, and **not abbreviated or made into acronyms.**
- **Logos and product icons** need permission and a specific agreement with Autodesk. Our icon must not use them.
- **Domain names** may not include Autodesk trademarks.
- **"Autodesk Fusion" is the trademark** (the policy lists it as a multi-word mark). **DWG** is also an Autodesk trademark: saying the add-in exports "DWG files" is fine, but DWG can't be part of a product name.
- The page has no section for add-ins or the App Store and no permission process for names.

**Corrections to my earlier summary**
- The rule is stricter than "don't lead with Fusion": **no Autodesk trademark anywhere in the product name.** That rules out names like "Vault for Fusion" as a *name*; use that form only as the tagline.
- "FusionTool" and "FusionAddon" came from the search result, not the page. The page's wording is "similar to or a variation on".
- Shortening "Autodesk Fusion" to just "Fusion" looks like the abbreviation the policy discourages. Safest is to write "Autodesk Fusion" in full in taglines, the README and release notes. (My reading; Autodesk's own materials say "Fusion" alone, but the policy applies the rule to third parties.)
- The disclaimer is not just a "sensible safeguard": for a product made for use with Autodesk products, the policy asks for the footnote above.

**What this means for us**
1. Keep "Fusion", "Autodesk" and "DWG" out of the add-in's name.
2. Use "for Autodesk Fusion" in the tagline and description, with the full name.
3. Put the footnote in the README and release notes, for example: "Autodesk and Autodesk Fusion are trademarks of the Autodesk group of companies. [Your name] is not affiliated with Autodesk."
4. No Autodesk logos or product icons in our icon.

### Name ideas
These all avoid "Fusion" (and "Autodesk" and "DWG") in the name. The ones I'd shortlist are Project Vault and Project Atlas.
(Ed's favs are bolded, but he's very undecided!)

**Keeping "Backup" or "Archive" in the name**
- **Project Vault**
- **Cloud Keeper**
- Vaultwise
- Lifeboat
- Archive Keeper
- Design Safe

**Signalling search and dashboard**
- **Project Atlas**
- Project Pilot
- Design Depot
- Design Finder
- Hub Keeper
- **Project Locker**
- Hub Atlas

**Short and brandable**
- Stashboard
- Keepsake
- Ark
- Cloudstash
- Depot

**Descriptive, but plain**
- Project Backup Manager
- **Cloud Project Manager**
- Backup & Search for Projects

**Ruled out by the trademark policy** (they incorporate the Autodesk trademark in the product name)
- Fusion Vault
- Fusion Lifeboat
- Fusion Safe
- Fusion Archive Keeper
- Fusion Project Hub
- Fusion Locker
- Fusion Project Manager
- Fusion Backup & Search

If you love one of these, the allowed form puts the Autodesk trademark in the tagline, not the name: for example the name "Lifeboat" with the tagline "Lifeboat for Autodesk Fusion".

### Tagline ideas
Keeping the trademark out of the name and using it in the tagline ("for Autodesk Fusion") follows Autodesk's policy above. Write "Autodesk Fusion" in full, as an adjective ("Autodesk Fusion cloud projects", "Autodesk Fusion hub"), not a bare "Fusion". The taglines below are updated to that form.

**Backup-focused**
- Back up your Autodesk Fusion cloud projects to your own drive.
- Your Autodesk Fusion projects, safe on your own drive.
- Local backups of your Autodesk Fusion cloud projects, only what changed.
- Keep a local copy of everything in your Autodesk Fusion hub.

**Backup plus search and dashboard**
- Back up, find and manage your Autodesk Fusion projects.
- Back up and search your Autodesk Fusion cloud projects.
- Your Autodesk Fusion cloud projects: backed up, searchable, under control.
- See, search and back up everything in your Autodesk Fusion hub.

**Short and punchy**
- Back up Autodesk Fusion projects to your drive. Fast.
- A safety net for your Autodesk Fusion cloud projects.
- Your Autodesk Fusion cloud projects, on your drive.
- Never lose a design.

**Format-focused**
- Autodesk Fusion archives, STEP, STL and 3MF, straight from the cloud to your drive.

**Suggested pairings**

| Name | Tagline |
|---|---|
| Project Vault | Back up, find and manage your Autodesk Fusion cloud projects. |
| Project Atlas | See, search and back up everything in your Autodesk Fusion hub. |
| Ark | A safety net for your Autodesk Fusion cloud projects. |
| Cloudstash | Your Autodesk Fusion cloud projects, on your drive. |

Search and the dashboard aren't built yet, so use a backup-focused tagline now and switch to the broader one when search ships.

### Notes for the discussion
- **"Fusion" in the name:** it would help people find the add-in, but Autodesk's policy says not to incorporate its trademarks in a product name (see the trademark section above). Put "for Autodesk Fusion" in the tagline and description instead, which also helps search.
- **Naming angle:** most competing tools are called "Exporter" or "Archiver". A name about keeping or finding things, such as Vault, Atlas or Depot, fits the search and dashboard plans better than the current name does.
- **Name already taken?** I haven't checked whether any of these names are in use. Do a quick search of the Autodesk App Store and GitHub for your favorites before choosing.

I'd put Project Vault and Project Atlas at the top of the list. They are short, clear and have room to grow. For a poll, 5 to 7 names is probably plenty.