#!/usr/bin/env python3
"""Small helpers for writing tables and reports, so deliverable code stays short.

  import deliver
  deliver.xlsx(path, {"Sheet": rows})        # rows: DataFrame, list of dicts, or
                                              # list of lists (first row = header)
  deliver.pdf(path, "Title", blocks)          # report with headings, text, tables,
  deliver.docx(path, "Title", blocks)         # images; same blocks for both
  print(deliver.summary(path))                # what a written file holds (xlsx, pdf,
                                              # docx, csv, dxf, json): check it

Blocks (a list, in order):
  "text"                     paragraph; "# Heading" / "## Subheading" / "### ..."
  ("table", rows)            rows as for xlsx; optional 3rd item: {"caption": str,
                             "header": True, "widths": [relative widths]}
  ("image", path)            optional 3rd item: width in inches (default: full width)
  ("pre", text)              monospaced text (formulas, listings)
  ("pagebreak",)

xlsx options: widths={"Sheet": [chars per column]}, number_format="0.00" (applied
to float cells), freeze=True (header row stays visible), notes={"Sheet": [lines
written above the table]}. Every function returns a one-line summary string.
Generic: nothing here knows about any particular task. `python3 -m deliver`
prints this text.
"""
from __future__ import annotations

import json
import os
from typing import Any
from xml.sax.saxutils import escape


def _table(rows: Any) -> list[list[Any]]:
  """Returns rows as a list of lists with the header first."""
  if hasattr(rows, "columns") and hasattr(rows, "itertuples"):  # DataFrame
    return [[str(c) for c in rows.columns]] + [list(r) for r in rows.itertuples(index=False)]
  rows = list(rows)
  if rows and isinstance(rows[0], dict):
    keys = list(rows[0])
    for r in rows[1:]:
      keys += [k for k in r if k not in keys]
    return [keys] + [[r.get(k) for k in keys] for r in rows]
  return [list(r) for r in rows]


def _cell(v: Any) -> Any:
  """Converts numpy scalars and other values openpyxl cannot store."""
  if v is None or isinstance(v, (str, int, float, bool)):
    return v
  if hasattr(v, "item"):
    try:
      return v.item()
    except (ValueError, TypeError):
      pass
  return str(v)


def _fmt(v: Any) -> str:
  v = _cell(v)
  if v is None:
    return ""
  if isinstance(v, float):
    return f"{v:.6g}" if abs(v) < 1e6 else f"{v:,.0f}"
  return str(v)


def xlsx(path: str, sheets: dict[str, Any], *, widths: dict[str, list[float]] | None = None,
         number_format: str | None = None, freeze: bool = True,
         notes: dict[str, list[str]] | None = None) -> str:
  """Writes one sheet per entry of `sheets` (name -> rows); returns a summary."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  from openpyxl.styles import Font, PatternFill  # pylint: disable=import-outside-toplevel
  from openpyxl.utils import get_column_letter  # pylint: disable=import-outside-toplevel
  wb = openpyxl.Workbook()
  wb.remove(wb.active)
  info = []
  for name, rows in sheets.items():
    ws = wb.create_sheet(str(name)[:31])
    top = 1
    for line in (notes or {}).get(name, []):
      ws.cell(top, 1, line).font = Font(italic=True)
      top += 1
    data = _table(rows)
    for i, row in enumerate(data):
      for j, v in enumerate(row, 1):
        c = ws.cell(top + i, j, _cell(v))
        if i == 0:
          c.font = Font(bold=True)
          c.fill = PatternFill("solid", fgColor="DDDDDD")
        elif number_format and isinstance(c.value, float):
          c.number_format = number_format
    ncol = max((len(r) for r in data), default=0)
    w = (widths or {}).get(name)
    for j in range(ncol):
      width = w[j] if w and j < len(w) else min(60, max(
          8, *(len(_fmt(r[j])) + 2 for r in data[:500] if j < len(r))))
      ws.column_dimensions[get_column_letter(j + 1)].width = width
    if freeze and data:
      ws.freeze_panes = ws.cell(top + 1, 1)
    info.append(f"{ws.title}: {max(len(data) - 1, 0)} rows x {ncol} cols")
  os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
  wb.save(path)
  return f"wrote {path} ({'; '.join(info)})"


def _blocks(blocks: list[Any]):
  """Yields (kind, value, options) for every block."""
  for b in blocks:
    if isinstance(b, str):
      level = len(b) - len(b.lstrip("#"))
      if 0 < level <= 3 and b[level:level + 1] == " ":
        yield f"h{level}", b[level + 1:], {}
      else:
        yield "text", b, {}
    else:
      kind = b[0]
      value = b[1] if len(b) > 1 else None
      opt = b[2] if len(b) > 2 else {}
      if kind == "image" and not isinstance(opt, dict):
        opt = {"width": opt}
      yield kind, value, opt


def pdf(path: str, title: str, blocks: list[Any], *, landscape: bool = False,
        font_size: float = 9.5) -> str:
  """Writes a PDF report (A4/letter-neutral margins, page numbers); returns a summary."""
  # pylint: disable=import-outside-toplevel
  from reportlab.lib import colors
  from reportlab.lib.pagesizes import letter, landscape as land
  from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
  from reportlab.lib.units import inch
  from reportlab.platypus import (Image, PageBreak, Paragraph, Preformatted,
                                  SimpleDocTemplate, Spacer, Table, TableStyle)
  size = land(letter) if landscape else letter
  ss = getSampleStyleSheet()
  body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=font_size, leading=font_size * 1.3)
  cell = ParagraphStyle("c", parent=body, fontSize=font_size - 1.5, leading=(font_size - 1.5) * 1.2)
  head = ParagraphStyle("hc", parent=cell, fontName="Helvetica-Bold")
  pre = ParagraphStyle("p", parent=ss["Code"], fontSize=font_size - 1.5, leading=font_size * 1.1)
  doc = SimpleDocTemplate(path, pagesize=size, title=title, leftMargin=0.7 * inch,
                          rightMargin=0.7 * inch, topMargin=0.7 * inch, bottomMargin=0.7 * inch)
  width = size[0] - 1.4 * inch
  story: list[Any] = [Paragraph(escape(title), ss["Title"])]
  tables = images = 0
  for kind, value, opt in _blocks(blocks):
    if kind in ("h1", "h2", "h3"):
      story.append(Paragraph(escape(value), ss["Heading" + kind[1]]))
    elif kind == "text":
      story.append(Paragraph(escape(str(value)).replace("\n", "<br/>"), body))
    elif kind == "pre":
      story.append(Preformatted(str(value), pre))
    elif kind == "pagebreak":
      story.append(PageBreak())
    elif kind == "image":
      img = Image(value)
      w = (opt.get("width") or 0) * inch or width
      w = min(w, width)
      img.drawHeight, img.drawWidth = img.drawHeight * w / img.drawWidth, w
      story.append(img)
      images += 1
    elif kind == "table":
      data = _table(value)
      if not data:
        continue
      header = opt.get("header", True)
      ncol = max(len(r) for r in data)
      rel = opt.get("widths") or [
          max(3, min(40, max(len(_fmt(r[j])) for r in data[:300] if j < len(r))))
          for j in range(ncol)]
      cols = [width * x / sum(rel) for x in rel]
      cells = [[Paragraph(escape(_fmt(v)), head if header and i == 0 else cell)
                for v in row + [""] * (ncol - len(row))] for i, row in enumerate(data)]
      t = Table(cells, colWidths=cols, repeatRows=1 if header else 0)
      style = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
               ("VALIGN", (0, 0), (-1, -1), "TOP")]
      if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDDDDD")))
      t.setStyle(TableStyle(style))
      if opt.get("caption"):
        story.append(Paragraph("<i>" + escape(opt["caption"]) + "</i>", body))
      story.append(t)
      tables += 1
    else:
      raise ValueError(f"unknown block kind {kind!r}")
    story.append(Spacer(1, 6))

  def page_no(canvas, d):
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(size[0] - 0.7 * inch, 0.45 * inch, f"{title} - page {d.page}")

  os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
  doc.build(story, onFirstPage=page_no, onLaterPages=page_no)
  return f"wrote {path} ({doc.page} pages, {tables} tables, {images} images)"


def docx(path: str, title: str, blocks: list[Any]) -> str:
  """Writes a Word document from the same blocks as pdf(); returns a summary."""
  import docx as d  # pylint: disable=import-outside-toplevel
  from docx.shared import Inches  # pylint: disable=import-outside-toplevel
  doc = d.Document()
  doc.add_heading(title, 0)
  tables = 0
  for kind, value, opt in _blocks(blocks):
    if kind in ("h1", "h2", "h3"):
      doc.add_heading(value, int(kind[1]))
    elif kind == "text":
      doc.add_paragraph(str(value))
    elif kind == "pre":
      p = doc.add_paragraph()
      p.add_run(str(value)).font.name = "Courier New"
    elif kind == "pagebreak":
      doc.add_page_break()
    elif kind == "image":
      doc.add_picture(value, width=Inches(opt.get("width") or 6.0))
    elif kind == "table":
      data = _table(value)
      if not data:
        continue
      if opt.get("caption"):
        doc.add_paragraph(opt["caption"]).runs[0].italic = True
      ncol = max(len(r) for r in data)
      t = doc.add_table(rows=len(data), cols=ncol)
      t.style = "Table Grid"
      for i, row in enumerate(data):
        for j, v in enumerate(row):
          t.cell(i, j).text = _fmt(v)
          if i == 0 and opt.get("header", True):
            for r in t.cell(i, j).paragraphs[0].runs:
              r.bold = True
      tables += 1
    else:
      raise ValueError(f"unknown block kind {kind!r}")
  os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
  doc.save(path)
  return f"wrote {path} ({tables} tables)"


def summary(path: str, rows: int = 3) -> str:
  """Describes what a written file holds, to check a deliverable after writing it."""
  ext = os.path.splitext(path)[1].lower()
  size = os.path.getsize(path)
  out = [f"{path}: {size} bytes"]
  if ext in (".xlsx", ".xlsm"):
    import openpyxl  # pylint: disable=import-outside-toplevel
    wb = openpyxl.load_workbook(path, read_only=True)
    for ws in wb.worksheets:
      out.append(f"  sheet {ws.title!r}: {ws.max_row} rows x {ws.max_column} cols")
      for r in ws.iter_rows(max_row=rows + 1, values_only=True):
        out.append("    " + " | ".join(_fmt(v) for v in r))
  elif ext == ".pdf":
    import pymupdf  # pylint: disable=import-outside-toplevel
    doc = pymupdf.open(path)
    out.append(f"  {doc.page_count} pages")
    for i, page in enumerate(doc):
      first = " / ".join(page.get_text().strip().splitlines()[:2])
      out.append(f"    p{i + 1}: {first[:100]}")
      if i >= 9:
        out.append("    ...")
        break
  elif ext == ".docx":
    import docx as d  # pylint: disable=import-outside-toplevel
    doc = d.Document(path)
    heads = [p.text for p in doc.paragraphs if p.style is not None and p.style.name.startswith(("Heading", "Title"))]
    out.append(f"  {len(doc.paragraphs)} paragraphs, {len(doc.tables)} tables; headings: {heads[:15]}")
  elif ext == ".csv":
    with open(path, encoding="utf-8", errors="replace") as f:
      lines = f.read().splitlines()
    out.append(f"  {len(lines)} lines")
    out += ["    " + line[:150] for line in lines[:rows + 1]]
  elif ext == ".dxf":
    import collections  # pylint: disable=import-outside-toplevel
    import ezdxf  # pylint: disable=import-outside-toplevel
    msp = ezdxf.readfile(path).modelspace()
    by = collections.Counter((e.dxf.get("layer", "0"), e.dxftype()) for e in msp)
    out += [f"    {lay} {typ}: {n}" for (lay, typ), n in sorted(by.items())]
  elif ext == ".json":
    with open(path, encoding="utf-8") as f:
      data = json.load(f)
    keys = list(data)[:20] if isinstance(data, dict) else f"list of {len(data)}"
    out.append(f"  {type(data).__name__}: {keys}")
  return "\n".join(out)


if __name__ == "__main__":
  print(__doc__)
