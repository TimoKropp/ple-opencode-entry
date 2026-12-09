#!/usr/bin/env python3
"""Extracts every document under ROOT to plain text once, so the agent can grep
instead of parsing PDFs, spreadsheets, DXF and IFC files again and again.

Usage: extract_docs.py ROOT OUT_DIR

Writes OUT_DIR/<path relative to ROOT>.txt per document and OUT_DIR/INDEX.md
(one line per document: kind, size, pages/sheets/entities, extract file, or the
error). Each format is handled with the libraries the container has; a missing
library or a broken file is noted in the index and skipped. Generic: nothing
here knows about any particular task.
"""
from __future__ import annotations

import collections
import json
import os
import sys
import time
import traceback

MAX_FILE_BYTES = 80_000_000
MAX_ROWS = 5000  # per sheet
MAX_ITEMS = 6000  # DXF texts/blocks, IFC elements
KINDS = {
    ".pdf": "pdf", ".xlsx": "xlsx", ".xlsm": "xlsx", ".xls": "xls",
    ".docx": "docx", ".dxf": "dxf", ".ifc": "ifc",
}


def fmt(v):
  if isinstance(v, float):
    return f"{v:.6g}"
  return "" if v is None else str(v).replace("\t", " ").replace("\n", " / ")


def pdf(path, out):
  import pymupdf  # pylint: disable=import-outside-toplevel
  doc = pymupdf.open(path)
  empty = 0
  for i, page in enumerate(doc, 1):
    t = page.get_text("text", sort=True).strip()
    if not t:
      empty += 1
    out.write(f"\n=== page {i}/{doc.page_count} ===\n")
    out.write(t or "(no text layer on this page: render it to an image to read it)")
    out.write("\n")
  note = f", {empty} without text" if empty else ""
  return f"{doc.page_count} pages{note}"


def xlsx(path, out):
  import openpyxl  # pylint: disable=import-outside-toplevel
  wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
  try:
    wf = openpyxl.load_workbook(path, data_only=False, read_only=True)
  except Exception:  # pylint: disable=broad-exception-caught
    wf = None
  info = []
  for ws in wb.worksheets:
    out.write(f"\n=== sheet {ws.title!r} (max row {ws.max_row}, max col {ws.max_column}) ===\n")
    n = 0
    for r, row in enumerate(ws.iter_rows(values_only=True), 1):
      if all(v is None for v in row):
        continue
      n += 1
      if n > MAX_ROWS:
        out.write(f"... cut after {MAX_ROWS} rows\n")
        break
      cells = [fmt(v) for v in row]
      while cells and not cells[-1]:
        cells.pop()
      out.write(f"{r}\t" + "\t".join(cells) + "\n")
    formulas = 0
    if wf is not None:
      for row in wf[ws.title].iter_rows(values_only=True):
        formulas += sum(isinstance(v, str) and v.startswith("=") for v in row)
    if formulas:
      out.write(f"({formulas} formula cells; values above are the cached results,"
                " empty if the file was never calculated)\n")
    info.append(f"{ws.title}:{n}r")
  return f"{len(wb.worksheets)} sheets ({', '.join(info)}); rows prefixed by row number"


def xls(path, out):
  import xlrd  # pylint: disable=import-outside-toplevel
  book = xlrd.open_workbook(path)
  for sh in book.sheets():
    out.write(f"\n=== sheet {sh.name!r} ({sh.nrows} rows) ===\n")
    for r in range(min(sh.nrows, MAX_ROWS)):
      out.write(f"{r + 1}\t" + "\t".join(fmt(v) for v in sh.row_values(r)) + "\n")
  return f"{book.nsheets} sheets"


def docx(path, out):
  import docx as d  # pylint: disable=import-outside-toplevel
  doc = d.Document(path)
  for p in doc.paragraphs:
    if p.text.strip():
      style = p.style.name if p.style is not None else ""
      prefix = "# " if style.startswith("Heading") or style == "Title" else ""
      out.write(prefix + p.text + "\n")
  for i, t in enumerate(doc.tables, 1):
    out.write(f"\n=== table {i} ===\n")
    for row in t.rows:
      out.write("\t".join(fmt(c.text) for c in row.cells) + "\n")
  return f"{len(doc.paragraphs)} paragraphs, {len(doc.tables)} tables"


def dxf(path, out):
  import ezdxf  # pylint: disable=import-outside-toplevel
  doc = ezdxf.readfile(path)
  msp = doc.modelspace()
  units = doc.header.get("$INSUNITS", 0)
  out.write(f"$INSUNITS={units} (1 in, 2 ft, 4 mm, 5 cm, 6 m; 0 unitless)\n")
  layers = collections.defaultdict(collections.Counter)
  ext = {}
  texts, inserts, dims = [], [], []
  for e in msp:
    lay, typ = e.dxf.get("layer", "0"), e.dxftype()
    layers[lay][typ] += 1
    pts = []
    try:
      if typ == "LINE":
        pts = [e.dxf.start, e.dxf.end]
      elif typ == "LWPOLYLINE":
        pts = [(p[0], p[1]) for p in e.get_points()]
      elif typ in ("CIRCLE", "ARC"):
        pts = [e.dxf.center]
      elif typ in ("TEXT", "MTEXT", "INSERT"):
        pts = [e.dxf.insert]
    except Exception:  # pylint: disable=broad-exception-caught
      pts = []
    for p in pts:
      x, y = float(p[0]), float(p[1])
      a = ext.setdefault(lay, [x, y, x, y])
      a[0], a[1], a[2], a[3] = min(a[0], x), min(a[1], y), max(a[2], x), max(a[3], y)
    if typ == "TEXT" and len(texts) < MAX_ITEMS:
      texts.append((lay, e.dxf.insert, e.dxf.text, e.dxf.get("rotation", 0)))
    elif typ == "MTEXT" and len(texts) < MAX_ITEMS:
      texts.append((lay, e.dxf.insert, e.plain_text(), e.dxf.get("rotation", 0)))
    elif typ == "INSERT" and len(inserts) < MAX_ITEMS:
      attrs = {a.dxf.tag: a.dxf.text for a in getattr(e, "attribs", [])}
      inserts.append((lay, e.dxf.name, e.dxf.insert, e.dxf.get("rotation", 0), attrs))
    elif typ == "DIMENSION" and len(dims) < MAX_ITEMS:
      try:
        m = e.get_measurement()
      except Exception:  # pylint: disable=broad-exception-caught
        m = None
      dims.append((lay, e.dxf.get("text", ""), m))
  out.write("\n=== layers: entity counts and extents (xmin, ymin, xmax, ymax) ===\n")
  for lay in sorted(layers):
    e = ext.get(lay)
    box = f" extents {e[0]:.6g},{e[1]:.6g} .. {e[2]:.6g},{e[3]:.6g}" if e else ""
    out.write(f"{lay}: {dict(layers[lay])}{box}\n")
  out.write("\n=== texts: layer, x, y, rotation, text ===\n")
  for lay, p, t, rot in texts:
    out.write(f"{lay}\t{p[0]:.6g}\t{p[1]:.6g}\t{rot:g}\t{fmt(t)}\n")
  out.write("\n=== block inserts: layer, block, x, y, rotation, attributes ===\n")
  for lay, name, p, rot, attrs in inserts:
    out.write(f"{lay}\t{name}\t{p[0]:.6g}\t{p[1]:.6g}\t{rot:g}\t{json.dumps(attrs) if attrs else ''}\n")
  if dims:
    out.write("\n=== dimensions: layer, text override, measurement ===\n")
    for lay, t, m in dims:
      out.write(f"{lay}\t{fmt(t)}\t{fmt(m)}\n")
  n = sum(sum(c.values()) for c in layers.values())
  return f"{n} entities, {len(layers)} layers, {len(texts)} texts, {len(inserts)} inserts"


def ifc(path, out):
  import ifcopenshell  # pylint: disable=import-outside-toplevel
  import ifcopenshell.util.element as ue  # pylint: disable=import-outside-toplevel
  model = ifcopenshell.open(path)
  counts = collections.Counter(e.is_a() for e in model.by_type("IfcProduct"))
  out.write(f"schema {model.schema}\n\n=== product counts ===\n")
  for k, v in counts.most_common():
    out.write(f"{k}: {v}\n")
  out.write("\n=== elements (one JSON object per line: type, id, name, object type,"
            " container, property and quantity sets) ===\n")
  n = 0
  for e in model.by_type("IfcProduct"):
    if e.is_a("IfcSpatialStructureElement"):
      continue
    n += 1
    if n > MAX_ITEMS:
      out.write(f"... cut after {MAX_ITEMS} elements\n")
      break
    try:
      container = ue.get_container(e)
      psets = ue.get_psets(e)
    except Exception:  # pylint: disable=broad-exception-caught
      container, psets = None, {}
    for ps in psets.values():
      ps.pop("id", None)
    rec = {
        "type": e.is_a(), "id": e.GlobalId, "name": e.Name,
        "object_type": getattr(e, "ObjectType", None),
        "container": container.Name if container is not None else None,
        "psets": psets,
    }
    if e.is_a("IfcOpeningElement") and getattr(e, "VoidsElements", None):
      rec["host"] = e.VoidsElements[0].RelatingBuildingElement.Name
    out.write(json.dumps(rec, default=str) + "\n")
  storeys = [(s.Name, getattr(s, "Elevation", None)) for s in model.by_type("IfcBuildingStorey")]
  out.write(f"\n=== storeys (name, elevation) ===\n{storeys}\n")
  return f"{sum(counts.values())} products ({len(counts)} types)"


def main():
  root, dest = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
  os.makedirs(dest, exist_ok=True)
  t0 = time.time()
  rows = []
  for d, dirs, files in os.walk(root):
    dirs[:] = sorted(x for x in dirs if not x.startswith(".") and
                     os.path.abspath(os.path.join(d, x)) != dest)
    for f in sorted(files):
      kind = KINDS.get(os.path.splitext(f)[1].lower())
      if not kind:
        continue
      src = os.path.join(d, f)
      rel = os.path.relpath(src, root)
      size = os.path.getsize(src)
      tgt = os.path.join(dest, rel + ".txt")
      if size > MAX_FILE_BYTES:
        rows.append((rel, kind, size, "skipped: too large", ""))
        continue
      os.makedirs(os.path.dirname(tgt), exist_ok=True)
      try:
        with open(tgt, "w", encoding="utf-8") as out:
          out.write(f"# extracted from {src}\n")
          info = globals()[kind](src, out)
        rows.append((rel, kind, size, info, tgt))
      except Exception as e:  # pylint: disable=broad-exception-caught
        err = traceback.format_exception_only(type(e), e)[-1].strip()
        rows.append((rel, kind, size, f"FAILED: {err[:200]}", ""))
  with open(os.path.join(dest, "INDEX.md"), "w", encoding="utf-8") as idx:
    idx.write(f"# {len(rows)} documents under {root}, extracted in {time.time() - t0:.0f} s\n"
              f"Text of <source> is in {dest}/<source>.txt (paths relative to {root}).\n\n")
    idx.write("| source | kind | kB | content |\n|---|---|---|---|\n")
    for rel, kind, size, info, _ in rows:
      idx.write(f"| {rel} | {kind} | {size // 1000} | {info} |\n")
  sys.stdout.write(open(os.path.join(dest, "INDEX.md"), encoding="utf-8").read())


if __name__ == "__main__":
  main()
