---
name: si-units
description: Required check (run its script) - use to check units and dimensions - after a symbolic calculation, when converting between SI and US customary units (psf, ksf, psi, ksi, kip, plf, klf, ft, in, mph), when mixing kN/m vs kN/m2, or when a result's magnitude looks off by a factor of 12, 144, 1000 or 4.45. Script evaluates expressions with units, converts, checks that both sides of an equation have the same dimension, and finds dimensionally inconsistent terms.
---

# SI unit check

Script: `python3 <base directory>/scripts/units.py COMMAND ...` (pure Python, no
dependencies). JSON output; exit code 1 on a dimension error.

| Purpose | Command |
|---|---|
| Value with units, converted | `units.py eval "35 psf * 120 ft" --to klf` -> 4.2 klf |
| Same quantity two ways? | `units.py check "1 ksi" "6.894757 MPa"` -> `same_dimension`, `relative_difference` |
| Dimension of a formula (after `symcheck`) | `units.py dims "q*L**2/8 + P*L/4" --sym q=klf L=ft P=kip --to "kip*ft"` |
| Find the inconsistent term | same `dims` call; on failure `inconsistent_terms` shows where it breaks |
| Known units | `units.py list` |

Syntax: Python expressions; a number may be followed directly by a unit
(`35psf`, `2.5 kN`); `^` works for powers; `sqrt`, `min`, `max`, trig/log need
dimensionless arguments (angles: `30 deg`). Symbols that are not units are given
with `--sym NAME=UNIT_EXPRESSION`.

Units: SI and prefixed (m, mm, kN, MN, Pa, kPa, MPa, GPa, J, kWh, W, V, A, ...),
US customary (in, ft, yd, mi, lbf, kip, psi, ksi, psf, ksf, plf, klf, pcf, mph),
`lb` = pound-force (structural use), `lbm` = pound-mass, `degC`/`degF` are
temperature differences, `pct` = 0.01.

Workflow after a symbolic calculation:
1. Get the formula (from the reference or `symcheck.py`), give every symbol its
   unit: `units.py dims "<formula>" --sym ... --to <expected unit>`.
   `converted.ok: true` means the formula yields the expected kind of quantity.
2. Compute the number with units attached, convert to the unit the deliverable
   asks for: `units.py eval "<numbers with units>" --to <unit>`.
3. Report values in the units the task specifies; state the unit in every table
   header and cell where a reader could doubt it.

Typical slips this catches: psf times ft gives plf (a line load), not psf;
kip-ft vs kip-in (factor 12); in^2 vs ft^2 (144); kN/m vs kN/m^2; mass vs force
(kg vs N, factor g); MPa = N/mm^2.
