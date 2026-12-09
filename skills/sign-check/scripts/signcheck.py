#!/usr/bin/env python3
"""Sign checker: expected signs, directions and equilibrium (no dependencies).

Write down the sign convention once, then let this script check every result
against it. Input is a JSON file (or `-` for stdin):

{
  "convention": {"+x": "east", "+y": "north", "+z": "up"},   # what + means on each axis
  "signs": [                                                   # values with an expected sign
    {"name": "Cp windward wall", "value": 0.8,  "expect": "+"},
    {"name": "Cp leeward wall",  "value": -0.5, "expect": "-"},
    {"name": "chord force (tension +)", "value": -12.3, "expect": "+", "why": "tension chord"}
  ],
  "equilibrium": [                                             # forces that must sum to zero
    {"name": "level 2, E-W",
     "forces": [
       {"name": "wind (from west)", "value": 120, "dir": "east"},
       {"name": "wall A reaction", "value": 60, "dir": "west"},
       {"name": "wall B reaction", "value": 60, "dir": "west"}],
     "rtol": 0.01},
    {"name": "beam moments about A", "moments": [
       {"name": "load", "value": 50, "dir": "cw"}, {"name": "R_B * L", "value": 50, "dir": "ccw"}]}
  ],
  "opposes": [                                                 # a reaction must push back
    {"load": {"value": 120, "dir": "east"}, "reaction": {"value": 120, "dir": "west"}, "name": "base shear"}
  ]
}

Directions: +x/-x/+y/-y/+z/-z, east/west/north/south/up/down, left/right/in/out
(only if the convention maps them), compass bearings like "N30E", or an angle in
degrees from +x counter-clockwise ("30deg"). A force given with a negative value
and a direction points the opposite way. Moments: "cw"/"ccw" (plan view from
above unless the convention says otherwise) or "+"/"-".

Commands:
  signcheck.py check SPEC.json     run every check, print JSON, exit 1 on any failure
  signcheck.py template            print a starter spec
"""

from __future__ import annotations

import json
import math
import re
import sys

WORDS = {"east": (1, 0, 0), "west": (-1, 0, 0), "north": (0, 1, 0), "south": (0, -1, 0),
         "up": (0, 0, 1), "down": (0, 0, -1)}
AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0),
        "+z": (0, 0, 1), "-z": (0, 0, -1)}
COMPASS = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}


class Frame:
  """Maps direction words to unit vectors in the (x, y, z) of the convention."""

  def __init__(self, convention: dict):
    self.conv = {k.lower(): str(v).lower() for k, v in (convention or {}).items()}
    # world word -> axis vector, from the convention ("+x": "east")
    self.world: dict[str, tuple] = {}
    for axis, word in self.conv.items():
      if axis in AXES and word:
        v = AXES[axis]
        self.world[word] = v
        opp = {"east": "west", "west": "east", "north": "south", "south": "north", "up": "down",
               "down": "up", "left": "right", "right": "left", "in": "out", "out": "in"}.get(word)
        if opp:
          self.world.setdefault(opp, tuple(-c for c in v))
    self.moment_positive = self.conv.get("moment+", "ccw")

  def vec(self, d: str) -> tuple:
    d = str(d).strip().lower()
    if d in AXES:
      return AXES[d]
    if d in self.world:
      return self.world[d]
    if d in WORDS and not self.conv:
      return WORDS[d]
    m = re.fullmatch(r"([ns])\s*(\d+(?:\.\d+)?)\s*([ew])", d)
    if m:  # bearing: N30E = 30 deg from north toward east
      ns, ang, ew = m.group(1).upper(), math.radians(float(m.group(2))), m.group(3).upper()
      n, e = COMPASS[ns], COMPASS[ew]
      east_north = (n[0] * math.cos(ang) + e[0] * math.sin(ang), n[1] * math.cos(ang) + e[1] * math.sin(ang))
      return self._from_world_en(east_north)
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*deg", d)
    if m:
      a = math.radians(float(m.group(1)))
      return (math.cos(a), math.sin(a), 0)
    if d in WORDS:
      raise ValueError(f"direction {d!r}: the convention does not say which axis points {d}")
    raise ValueError(f"unknown direction {d!r}")

  def _from_world_en(self, en):
    east, north = self.vec("east") if ("east" in self.world or not self.conv) else None, None
    north = self.vec("north") if ("north" in self.world or not self.conv) else None
    if east is None or north is None:
      raise ValueError("bearings need the convention to map east and north")
    return tuple(en[0] * a + en[1] * b for a, b in zip(east, north))


def sign_of(x: float, tol: float = 0.0) -> str:
  return "0" if abs(x) <= tol else ("+" if x > 0 else "-")


def check_signs(items):
  out = []
  for it in items or []:
    v = float(it["value"])
    exp = str(it.get("expect", "")).strip()
    got = sign_of(v, float(it.get("tol", 0)))
    ok = exp in ("", "any") or got == exp or (exp in ("+0", ">=0") and got in "+0") or (
        exp in ("-0", "<=0") and got in "-0")
    out.append({"name": it.get("name"), "value": v, "expect": exp, "got": got, "ok": ok,
                **({"why": it["why"]} if "why" in it else {})})
  return out


def check_equilibrium(groups, frame: Frame):
  out = []
  for g in groups or []:
    rtol = float(g.get("rtol", 0.01))
    if "moments" in g:
      total, scale = 0.0, 0.0
      for m in g["moments"]:
        v = float(m["value"])
        d = str(m.get("dir", "+")).lower()
        s = {"+": 1, "-": -1, frame.moment_positive: 1}.get(d, -1 if d in ("cw", "ccw") else 1)
        total += s * v
        scale = max(scale, abs(v))
      ok = abs(total) <= rtol * max(scale, 1e-300)
      out.append({"name": g.get("name"), "kind": "moment", "sum": total, "largest_term": scale, "ok": ok,
                  "positive": frame.moment_positive})
      continue
    total = [0.0, 0.0, 0.0]
    scale = 0.0
    terms = []
    for f in g.get("forces", []):
      v = float(f["value"])
      u = frame.vec(f.get("dir", "+x"))
      for i in range(3):
        total[i] += v * u[i]
      scale = max(scale, abs(v))
      terms.append({"name": f.get("name"), "vector": [round(v * c, 9) for c in u]})
    resid = math.sqrt(sum(c * c for c in total))
    ok = resid <= rtol * max(scale, 1e-300)
    res = {"name": g.get("name"), "kind": "force", "resultant_xyz": [round(c, 9) for c in total],
           "largest_term": scale, "ok": ok, "terms": terms}
    if not ok:
      res["hint"] = ("resultant about twice a term: a reaction or load probably has the wrong direction"
                     if any(abs(resid - 2 * abs(t["vector"][i])) < rtol * scale
                            for t in terms for i in range(3) if t["vector"][i]) else
                     "forces do not balance: check magnitudes and directions")
    out.append(res)
  return out


def check_opposes(items, frame: Frame):
  out = []
  for it in items or []:
    lv = [float(it["load"]["value"]) * c for c in frame.vec(it["load"]["dir"])]
    rv = [float(it["reaction"]["value"]) * c for c in frame.vec(it["reaction"]["dir"])]
    dot = sum(a * b for a, b in zip(lv, rv))
    out.append({"name": it.get("name"), "ok": dot < 0, "load_xyz": lv, "reaction_xyz": rv,
                "note": "reaction points against the load" if dot < 0 else
                "reaction does NOT oppose the load (same direction or perpendicular)"})
  return out


TEMPLATE = __doc__.split("Input is a JSON file (or `-` for stdin):\n\n", 1)[1].split("\n\nDirections:", 1)[0]


def main(argv=None) -> int:
  argv = sys.argv[1:] if argv is None else argv
  if not argv or argv[0] not in ("check", "template"):
    print(__doc__)
    return 2
  if argv[0] == "template":
    print(re.sub(r"\s+#.*", "", TEMPLATE))
    return 0
  src = argv[1] if len(argv) > 1 else "-"
  try:
    spec = json.load(sys.stdin if src == "-" else open(src))
    frame = Frame(spec.get("convention", {}))
    res = {"convention": spec.get("convention", {}),
           "signs": check_signs(spec.get("signs")),
           "equilibrium": check_equilibrium(spec.get("equilibrium"), frame),
           "opposes": check_opposes(spec.get("opposes"), frame)}
  except (ValueError, KeyError, TypeError, OSError) as e:
    print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, indent=1))
    return 1
  failures = [f"{k}: {r.get('name')}" for k in ("signs", "equilibrium", "opposes") for r in res[k] if not r["ok"]]
  res["ok"] = not failures
  res["failures"] = failures
  print(json.dumps(res, indent=1, ensure_ascii=False))
  return 0 if res["ok"] else 1


if __name__ == "__main__":
  sys.exit(main())
