#!/usr/bin/env python3
"""Orientation helper for plans, PDFs and images (uses ezdxf, pymupdf, Pillow,
matplotlib when installed; each command says what it needs).

Commands (JSON output unless noted):
  dxf FILE.dxf               units, extents, angle settings, north-arrow candidates
                             (texts N/NORTH/PN/TN, blocks named *north*), grid labels
                             and which way their sequence runs (+x/-x/+y/-y)
  render FILE.dxf OUT.png [--layers L1,L2] [--dpi 150]
                             draws the plan (model space) to a PNG; open it with the
                             image-reading tool to look at it. Axes in drawing units.
  pdf FILE.pdf [--page N]    page size and rotation, north/grid text positions (PDF
                             points, origin top-left, y down)
  pdfpage FILE.pdf N OUT.png [--zoom 2] [--clip x0,y0,x1,y1]
                             renders a page (or part of it) to PNG for viewing
  image FILE                 size, mode, EXIF orientation (a rotated photo/scan)
  crop FILE x0,y0,x1,y1 OUT.png [--scale 2]
                             cuts out and enlarges a region (pixels) to read a north
                             arrow, a label or a dimension
  bearing DX,DY [--north +y|-x|DEG]
                             compass bearing of a plan vector, given where north
                             points in drawing coordinates (default +y; DEG = angle of
                             north from +x, counter-clockwise)
  facing DX,DY [--north ...] which way a wall faces from its outward normal, and the
                             wind directions for which it is windward / leeward
"""

from __future__ import annotations

import json
import math
import re
import sys

NORTH_WORDS = re.compile(r"^\s*(N|NORTH|PN|TN|PLAN NORTH|TRUE NORTH|PROJECT NORTH|NORD)\s*$", re.I)
GRID = re.compile(r"^\s*([A-Z]{1,2}(\.\d+)?|\d{1,3}(\.\d+)?)\s*$")
COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
INSUNITS = {0: "unitless", 1: "in", 2: "ft", 3: "mi", 4: "mm", 5: "cm", 6: "m", 7: "km", 14: "dm"}


def out(obj) -> None:
  print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def need(mod: str):
  try:
    if mod == "fitz":  # pymupdf; the old name prints a deprecation warning
      try:
        return __import__("pymupdf")
      except ImportError:
        pass
    return __import__(mod)
  except ImportError:
    out({"ok": False, "error": f"this command needs the Python package {mod!r}, which is not installed"})
    sys.exit(1)


# ---------------------------------------------------------------- bearings
def north_angle(spec: str | None) -> float:
  """Angle (deg, CCW from +x) in which north points in drawing coordinates."""
  if not spec:
    return 90.0
  s = spec.strip().lower()
  named = {"+y": 90.0, "y": 90.0, "-y": 270.0, "+x": 0.0, "x": 0.0, "-x": 180.0}
  return named[s] if s in named else float(s.replace("deg", ""))


def bearing_of(dx: float, dy: float, north: float) -> dict:
  ang = math.degrees(math.atan2(dy, dx))          # CCW from +x
  b = (north - ang) % 360                          # clockwise from north
  return {"bearing_deg": round(b, 3), "compass": COMPASS16[int((b + 11.25) // 22.5) % 16]}


def cmd_bearing(args) -> None:
  dx, dy = (float(v) for v in args[0].split(","))
  n = north_angle(_opt(args, "--north"))
  out({"vector": [dx, dy], "north_points_at_deg_from_+x": n, **bearing_of(dx, dy, n)})


def cmd_facing(args) -> None:
  dx, dy = (float(v) for v in args[0].split(","))
  n = north_angle(_opt(args, "--north"))
  face = bearing_of(dx, dy, n)
  b = face["bearing_deg"]
  out({"outward_normal": [dx, dy], "wall_faces": face,
       "windward_when_wind_blows_from": COMPASS16[int((b + 11.25) // 22.5) % 16] + f" ({b:.0f} deg)",
       "leeward_when_wind_blows_from": COMPASS16[int(((b + 180) % 360 + 11.25) // 22.5) % 16]
       + f" ({(b + 180) % 360:.0f} deg)",
       "note": "wind is named by where it comes FROM; a north wind acts toward the south"})


# ---------------------------------------------------------------- DXF
def cmd_dxf(args) -> None:
  ezdxf = need("ezdxf")
  doc = ezdxf.readfile(args[0])
  msp = doc.modelspace()
  hdr = doc.header
  res: dict = {"file": args[0], "insunits": INSUNITS.get(hdr.get("$INSUNITS", 0), hdr.get("$INSUNITS")),
               "measurement": "metric" if hdr.get("$MEASUREMENT", 0) else "imperial",
               "angbase_deg": hdr.get("$ANGBASE", 0.0), "angdir": "clockwise" if hdr.get("$ANGDIR", 0) else "ccw",
               "extmin": list(hdr.get("$EXTMIN", (0, 0, 0)))[:2], "extmax": list(hdr.get("$EXTMAX", (0, 0, 0)))[:2]}
  north, grid, layers = [], [], {}
  for e in msp:
    layers[e.dxf.layer] = layers.get(e.dxf.layer, 0) + 1
    t = e.dxftype()
    if t in ("TEXT", "MTEXT", "ATTRIB"):
      txt = e.plain_text() if t == "MTEXT" else e.dxf.text
      p = e.dxf.insert if e.dxf.hasattr("insert") else None
      if p is None:
        continue
      item = {"text": txt.strip(), "at": [round(p[0], 3), round(p[1], 3)], "layer": e.dxf.layer,
              "rotation": round(e.dxf.get("rotation", 0.0), 2)}
      if NORTH_WORDS.match(txt):
        north.append(item)
      elif GRID.match(txt) and len(txt.strip()) <= 5:
        grid.append(item)
    elif t == "INSERT" and "north" in e.dxf.name.lower():
      north.append({"block": e.dxf.name, "at": [round(e.dxf.insert[0], 3), round(e.dxf.insert[1], 3)],
                    "rotation": round(e.dxf.get("rotation", 0.0), 2), "layer": e.dxf.layer,
                    "note": "block rotation 0 usually means the arrow points as drawn in the block (often +y)"})
  res["north_candidates"] = north
  res["grid_labels"] = _grid_runs(grid)
  res["layers"] = dict(sorted(layers.items(), key=lambda kv: -kv[1])[:40])
  res["next"] = "render the plan and LOOK at the north arrow; confirm which drawing axis is north"
  out(res)


def _grid_runs(items):
  letters = [i for i in items if re.match(r"^[A-Z]", i["text"])]
  numbers = [i for i in items if re.match(r"^\d", i["text"])]
  res = {}
  for name, group, key in (("letters", letters, lambda t: t), ("numbers", numbers, lambda t: float(t))):
    if len(group) < 2:
      res[name] = {"count": len(group), "labels": group}
      continue
    uniq = {}
    for g in group:
      uniq.setdefault(g["text"], g)
    seq = sorted(uniq.values(), key=lambda g: key(g["text"]))
    dx = seq[-1]["at"][0] - seq[0]["at"][0]
    dy = seq[-1]["at"][1] - seq[0]["at"][1]
    axis = ("+x" if dx > 0 else "-x") if abs(dx) >= abs(dy) else ("+y" if dy > 0 else "-y")
    res[name] = {"count": len(uniq), "first": seq[0]["text"], "last": seq[-1]["text"],
                 "sequence_runs_toward": axis,
                 "positions": {g["text"]: g["at"] for g in seq[:30]}}
  return res


def _texts(space, depth=0):
  """(text, insert point, rotation, height) of TEXT/MTEXT, including inside blocks."""
  for e in space:
    t = e.dxftype()
    if t in ("TEXT", "MTEXT", "ATTRIB") and e.dxf.hasattr("insert"):
      txt = e.plain_text() if t == "MTEXT" else e.dxf.text
      if txt.strip():
        yield (txt.strip(), e.dxf.insert, e.dxf.get("rotation", 0.0), e.dxf.get("height", 1.0)), e.dxf.layer
    elif t == "INSERT" and depth < 4:
      try:
        yield from _texts(list(e.virtual_entities()), depth + 1)
        for a in e.attribs:
          yield (a.dxf.text, a.dxf.insert, a.dxf.get("rotation", 0.0), a.dxf.get("height", 1.0)), a.dxf.layer
      except Exception:  # pylint: disable=broad-exception-caught
        continue


def cmd_render(args) -> None:
  ezdxf = need("ezdxf")
  need("matplotlib")
  import matplotlib  # pylint: disable=import-outside-toplevel
  matplotlib.use("Agg")
  import matplotlib.pyplot as plt  # pylint: disable=import-outside-toplevel
  from ezdxf.addons.drawing import Frontend, RenderContext  # pylint: disable=import-outside-toplevel
  from ezdxf.addons.drawing.matplotlib import MatplotlibBackend  # pylint: disable=import-outside-toplevel
  src, dst = args[0], args[1]
  dpi = int(_opt(args, "--dpi") or 150)
  layers = _opt(args, "--layers")
  from ezdxf.addons.drawing.config import (  # pylint: disable=import-outside-toplevel
      BackgroundPolicy, ColorPolicy, Configuration, TextPolicy)
  doc = ezdxf.readfile(src)
  fig = plt.figure(figsize=(12, 9))
  ax = fig.add_axes([0.07, 0.06, 0.91, 0.9])
  ctx = RenderContext(doc)
  keep = {l.strip().lower() for l in layers.split(",")} if layers else None
  if keep:
    for name, layer in ctx.layers.items():
      layer.is_visible = name.lower() in keep
  # ezdxf finds no fonts in a bare container (texts become boxes): draw geometry
  # only, in black on white, and put the texts on with matplotlib's own font
  cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK,
                      text_policy=TextPolicy.IGNORE)
  Frontend(ctx, MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=True)
  n_text = 0
  for e, layer in _texts(doc.modelspace()):
    if keep and layer.lower() not in keep:
      continue
    txt, p, rot, h = e
    ax.text(p[0], p[1], txt, rotation=rot, color="red", fontsize=max(6, min(14, 7 + h * 0)),
            ha="left", va="bottom", rotation_mode="anchor")
    n_text += 1
  ax.set_axis_on()
  ax.xaxis.set_visible(True)
  ax.yaxis.set_visible(True)
  ax.tick_params(labelsize=7, colors="#333333")
  ax.grid(True, linewidth=0.3, color="#bbbbbb")
  ax.set_title(f"{src}  (+x right, +y up, drawing units)", fontsize=8)
  fig.savefig(dst, dpi=dpi)
  out({"ok": True, "png": dst, "texts_drawn": n_text,
       "hint": "read the PNG with the file-reading tool to see it; texts are drawn in red"})


# ---------------------------------------------------------------- PDF
def cmd_pdf(args) -> None:
  fitz = need("fitz")
  doc = fitz.open(args[0])
  pages = [int(_opt(args, "--page")) - 1] if _opt(args, "--page") else range(min(len(doc), 20))
  res = []
  for i in pages:
    p = doc[i]
    north, grid = [], []
    for x0, y0, x1, y1, w, *_ in p.get_text("words"):
      it = {"text": w, "at": [round((x0 + x1) / 2, 1), round((y0 + y1) / 2, 1)]}
      if NORTH_WORDS.match(w):
        north.append(it)
      elif GRID.match(w) and len(w) <= 3:
        grid.append(it)
    res.append({"page": i + 1, "size_pt": [round(p.rect.width, 1), round(p.rect.height, 1)],
                "rotation": p.rotation, "north_words": north[:20], "short_labels": grid[:60]})
  out({"file": args[0], "pages": len(doc), "detail": res,
       "note": "PDF coordinates: origin top-left, y grows DOWN; render the page to look at arrows"})


def cmd_pdfpage(args) -> None:
  fitz = need("fitz")
  doc = fitz.open(args[0])
  page = doc[int(args[1]) - 1]
  zoom = float(_opt(args, "--zoom") or 2)
  clip = _opt(args, "--clip")
  kw = {"matrix": fitz.Matrix(zoom, zoom)}
  if clip:
    kw["clip"] = fitz.Rect(*[float(v) for v in clip.split(",")])
  page.get_pixmap(**kw).save(args[2])
  out({"ok": True, "png": args[2], "page": int(args[1]), "zoom": zoom, "clip": clip})


# ---------------------------------------------------------------- images
def cmd_image(args) -> None:
  pil = need("PIL")
  from PIL import Image  # pylint: disable=import-outside-toplevel
  im = Image.open(args[0])
  exif = im.getexif() if hasattr(im, "getexif") else {}
  o = exif.get(274) if exif else None
  meaning = {1: "normal", 3: "rotated 180", 6: "rotated 90 CW (display turns it upright)",
             8: "rotated 90 CCW (display turns it upright)"}.get(o, "none/other")
  out({"file": args[0], "size_px": list(im.size), "mode": im.mode, "exif_orientation": o,
       "meaning": meaning, "pil": pil.__version__})


def cmd_crop(args) -> None:
  need("PIL")
  from PIL import Image  # pylint: disable=import-outside-toplevel
  im = Image.open(args[0])
  box = tuple(int(float(v)) for v in args[1].split(","))
  scale = float(_opt(args, "--scale") or 2)
  c = im.crop(box)
  c = c.resize((max(1, int(c.width * scale)), max(1, int(c.height * scale))))
  c.save(args[2])
  out({"ok": True, "png": args[2], "box": box, "scale": scale})


def _opt(args, name):
  if name in args:
    i = args.index(name)
    return args[i + 1] if i + 1 < len(args) else None
  return None


CMDS = {"dxf": cmd_dxf, "render": cmd_render, "pdf": cmd_pdf, "pdfpage": cmd_pdfpage, "image": cmd_image,
        "crop": cmd_crop, "bearing": cmd_bearing, "facing": cmd_facing}


def main(argv=None) -> int:
  argv = sys.argv[1:] if argv is None else argv
  if not argv or argv[0] not in CMDS:
    print(__doc__)
    return 2
  try:
    CMDS[argv[0]](argv[1:])
  except Exception as e:  # pylint: disable=broad-exception-caught
    out({"ok": False, "error": f"{type(e).__name__}: {e}"})
    return 1
  return 0


if __name__ == "__main__":
  sys.exit(main())
