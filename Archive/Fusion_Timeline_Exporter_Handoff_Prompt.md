# Project Brief: Autodesk Fusion Timeline Exporter (Human-Readable CAD Documentation)

## Objective
Create an Autodesk Fusion Python add-in or script that inspects the active 3D design and exports a clean, human-readable "build recipe" document in **Markdown (`.md`)** (with an optional toggle or clean structure suitable for HTML conversion). The primary target is non-organic, prismatic, and mechanical models. The goal is not programmatic model reconstruction, but rather clear, step-by-step documentation that enables a human engineer or maker to understand or manually recreate the parametric model in another CAD environment.

## Core Requirements & Architecture

### 1. Output & File Management
* Prompt the user via `adsk.core.UserInterface.createFileDialog` to choose an output directory/filename.
* Create a dedicated output folder containing the main Markdown report (e.g., `<DesignName>_Documentation.md`) and a subfolder (e.g., `images/`) for exported viewport screenshots.
* Format all numerical values cleanly using the document's active units (`design.unitsManager`), displaying both the **expression/formula** (if driven by a parameter or math) and the **evaluated value** (e.g., `width / 2 (25.0 mm)`).

### 2. Document Metadata & Parameters Table
At the top of the Markdown document, generate a summary header and parameter tables:
* **Metadata:** Document name, active units, total body count, component count, and export timestamp.
* **User Parameters (`design.userParameters`):** Generate a Markdown table with columns for `Name`, `Expression`, `Evaluated Value`, `Unit`, and `Comment`.
* **Model Parameters (`design.allParameters`):** Filter out user parameters to list non-user (auto-generated) parameters (`d1`, `d2`, etc.) that are actively referenced by features or equations, mapping them to their parent feature name (`param.createdBy.name`) so the reader knows where hardcoded values live.

### 3. Timeline Traversal (`design.timeline`)
Iterate sequentially through `design.timeline`:
* Handle timeline groups (`item.isGroup`) by grouping child features under nested Markdown headings or collapsible `<details>` blocks.
* Check `item.isSuppressed`: Either clearly tag suppressed steps as `[SUPPRESSED]` or provide a simple boolean config flag at the top of the script to skip them.
* Inspect `item.entity` to route each step to a dedicated formatter based on its Fusion API class type. Gracefully handle unrecognized/unsupported feature types by logging their timeline name, type string (`entity.objectType`), and suppression state without crashing.

### 4. Sketch Summaries & Automated Screenshots (`adsk.fusion.Sketch`)
For every `Sketch` in the timeline:
* **Context:** Report the sketch name, parent component, and the reference plane or planar face it is hosted on (`sketch.referencePlane`).
* **Driving Dimensions (`sketch.sketchDimensions`):** Extract all dimensions, reporting the dimension type (Linear, Diameter, Radial, Angular), parameter name, expression, and evaluated value.
* **Geometry Overview:** Summarize counts rather than raw coordinate dumps (e.g., closed profile count via `sketch.profiles.count`, point count, and any `sketch.sketchTexts` strings).
* **Viewport Screenshot Automation:**
  * Temporarily isolate/show the sketch, orient the camera normal to the sketch plane (`camera.target` and `camera.eye` aligned with `sketch.transform`), fit the view (`viewport.fit()`), and save a PNG to the `images/` folder using `app.activeViewport.saveAsImageFile()`.
  * Restore the original camera position and visibility states after capture.
  * Embed the relative image link (`![Sketch Name](images/sketch_01.png)`) directly in that timeline step's Markdown section.

### 5. Prismatic Feature Formatters
Implement dedicated inspection functions for standard mechanical features:
* **Extrude (`ExtrudeFeature`):** Operation type (`Join`, `Cut`, `Intersect`, `NewBody`, `NewComponent`), profile count, extent type (`Distance`, `ToObject`, `All`), distance/offset expressions & values, symmetric/two-sided flags, and taper angle.
* **Revolve (`RevolveFeature`):** Operation type, angle expression & value, and axis description.
* **Hole (`HoleFeature`):** Hole type (`Simple`, `Counterbore`, `Countersink`), diameter, depth, tip angle, and thread designation/size if tapped (`hole.isTapped`).
* **Fillet & Chamfer (`FilletFeature`, `ChamferFeature`):** Edge set count (`edgeSets.count`), radius or distance expressions/values, and chamfer type (Equal Distance, Two Distances, Distance and Angle).
* **Patterns & Mirrors (`RectangularPatternFeature`, `CircularPatternFeature`, `MirrorFeature`):** Pattern type, quantity/count, spacing or total angle, and direction/axis/mirror plane reference.
* **Shell, Draft, Combine, Construction Planes/Axes:** Extract primary scalar values (e.g., shell thickness, draft angle, combine operation, construction plane offset/angle).

## Technical Constraints & Best Practices
* **API Environment:** Target the standard Fusion 360 Python API (`adsk.core`, `adsk.fusion`, `adsk.cam`). Keep all dependencies strictly within Python's standard library (`os`, `math`, `datetime`, `re`) so the script runs out-of-the-box in Fusion's embedded Python environment without external `pip` installs.
* **Error Handling:** Wrap individual timeline feature parsers in `try...except` blocks so one complex or unexpected API property never aborts the entire export. Log a clean fallback note in the Markdown output if a specific property cannot be read.
* **Code Structure:** Modularize the code cleanly (e.g., `main.py` for entry/UI, `extractor.py` for Fusion API traversal, `formatters.py` for feature-specific parsing, `viewport.py` for camera/screenshot management, and `markdown_writer.py` for report assembly).
