---
name: orientation-check
description: Required check (run its script) - use before any calculation that depends on direction - wind or seismic load direction, windward/leeward/side walls, which face or wall is which (e.g. "Elevation 2", "north wall", "grid line A"), plan north vs drawing axes, elevation views, or reading arrows on plans, PDFs and images. Establishes one orientation table from the drawings and documents and checks every direction-dependent value against it.
---

# Orientation check

Wrong orientation is a silent error: the numbers look plausible and every later
check passes, but loads land on the wrong walls. Settle orientation **once, in
writing, from the sources**, then check each direction-dependent value against it.

## 1. Collect the definitions (sources, not assumptions)

- Read how the task documents define directions, faces and load cases: face or
  elevation names, "windward", "Case A/B", "load from north". Quote the definition and its
  source (document, page/section). **A document's own definition beats a code's
  convention and beats your intuition.** If two sources disagree, note it and use
  the one the task says governs.
- Find the north arrow on every plan; note whether it is plan/project north or
  true north, and the angle between them if both are shown.
- Find the grid: which way letters and numbers run.

Tools (script: `python3 <base directory>/scripts/orient.py ...`):

| Need | Command |
|---|---|
| DXF: units, north-arrow candidates, grid label direction | `orient.py dxf plan.dxf` |
| See a DXF plan | `orient.py render plan.dxf /tmp/plan.png` then read the PNG (texts in red, axes in drawing units) |
| PDF: page rotation, where "N"/grid labels are | `orient.py pdf drawings.pdf --page 3` |
| See a PDF page or a detail of it | `orient.py pdfpage drawings.pdf 3 /tmp/p3.png --zoom 2 [--clip x0,y0,x1,y1]` |
| Image orientation (EXIF), zoom into a region | `orient.py image photo.jpg`, `orient.py crop photo.jpg x0,y0,x1,y1 /tmp/zoom.png --scale 3` |
| Compass bearing of a plan vector | `orient.py bearing DX,DY --north +y` (or `-x`, or degrees from +x) |
| Which way a wall faces; windward for which wind | `orient.py facing NX,NY --north ...` (outward normal) |

Look at the rendered image yourself before trusting text positions: an "N" text
near an arrow does not tell you which way the arrow points; a block rotation does
only if you know how the block was drawn.

## 2. Write the orientation table (before calculating)

Write it to a scratch file (e.g. `/tmp/orientation.md`) and keep it current:

| Item | Value | Source |
|---|---|---|
| North in drawing coordinates | e.g. +y, or -x, or 30 deg from +x | plan S-101 north arrow |
| Grid letters run toward | e.g. north (+y) | DXF grid labels |
| Face/wall names | e.g. "Elevation 1" = west wall (grid 1) | spec, section where faces are defined |
| Load direction convention | e.g. "wind from west" acts toward +x | spec 4.1 |
| Windward / leeward per case | e.g. wind from west: windward W, leeward E, side N/S | derived |
| Sign convention for results | e.g. +x east, +y north, +z up, tension + | your choice, stated in the deliverable |

## 3. Pitfalls to check every time

- **Wind is named by where it comes from.** A north wind blows toward the south;
  the north face is windward (positive pressure), the south face leeward (suction).
- **PDF/image coordinates have y pointing down**; DXF has y up. A plan drawn with
  north to the left has north = -x.
- **Elevations:** "north elevation" usually shows the north face, seen from the
  north - so east is on the *left* of that view. Check with the plan.
- **Rotated plans:** apply the rotation to forces, not only to labels.
- **Mirrored or flipped details** ("opposite hand", "sim.") reverse left/right.
- **Same name, different meaning:** a face label in one document may be assigned
  differently in another. Use the task's governing definition, state it explicitly
  in the deliverable, and note the conflict.
- After calculating, re-read each direction-dependent number (pressures, shears,
  reactions, drifts) against the table; for force balance and signs use the
  `sign-check` skill.

State the orientation table (or its key lines) in the deliverable, so a reviewer
can see which convention the numbers follow.
