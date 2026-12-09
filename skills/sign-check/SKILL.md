---
name: sign-check
description: Required check (run its script) - use whenever results carry a sign or direction - pressures and suction, tension/compression, shear and moment signs, reactions, uplift, eccentricity, drift, load combinations with negative factors, or any force balance. Writes the sign convention down once and checks expected signs, force/moment equilibrium and that reactions oppose loads with a script.
---

# Sign check

Most wrong-but-plausible results are sign errors: a suction treated as pressure,
a reaction pointing with the load, a moment added where it should be subtracted,
a 0.6D load case that should reduce uplift resistance. Check signs explicitly.

## 1. State the convention (once, in writing)

Axes and their meaning (`+x = east`, `+y = north`, `+z = up` - take them from the
`orientation-check` table), and per quantity type:

| Quantity | Usual convention (confirm with the task's documents) |
|---|---|
| Surface pressure / Cp | + toward the surface (pressure), - away (suction) |
| Axial force | + tension, - compression (state it if you use the opposite) |
| Moment (plan) | + counter-clockwise seen from above (right-hand rule about +z) |
| Load combination factors | a factor < 1 on dead load (e.g. 0.6D) is there to make uplift/overturning *worse* |
| Reactions | always oppose the net applied load |

When the task's documents use another convention, theirs governs; write down the
mapping.

## 2. Check with the script

`python3 <base directory>/scripts/signcheck.py template > /tmp/signs.json`, edit,
then `python3 <base directory>/scripts/signcheck.py check /tmp/signs.json`.

- `signs`: each value with the sign it must have and why (`"expect": "+"`, `"-"`,
  `">=0"`). Put in every value whose sign you know physically: windward Cp,
  leeward/side Cp, uplift, chord forces, collector forces, drifts, deflections.
- `equilibrium`: forces with a magnitude and a direction word (`east`, `west`,
  `up`, `+x`, `N30E`, `30deg`) per free body; moments with `cw`/`ccw`. The script
  reports the resultant and, if a term is reversed, says so.
- `opposes`: load vs. reaction pairs.

The script exits 1 and lists `failures` if anything is off. Fix the cause, not the
expectation - unless the expectation itself was wrong, then say why.

## 3. Quick checks without the script

- Free body of the whole structure: sum of applied lateral loads = sum of base
  reactions, opposite direction, per direction and per load case.
- Overturning: restoring moment uses the *reduced* dead load factor.
- Envelope tables: max and min both listed when the sign can change; do not take
  absolute values before combining.
- A result whose sign differs between two load cases where physics says it should
  not, or matches where it should flip (e.g. wind from west vs. east), is a red flag.
