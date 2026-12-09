---
name: symbolic-check
description: Required check (run its script) - use to verify equations and formulas symbolically - check a hand-derived or code formula against the reference form, solve an equation for a variable, plug numbers into an equation to check a calculated value, differentiate/integrate (beam shear, moment, deflection), or find a missing factor. Runs sympy (bundled) via a script; combine with --units for the SI dimension check.
---

# Symbolic check

Use it to check, not to replace, the calculation: before relying on a formula,
confirm it is the one the reference gives; after computing, confirm the numbers
satisfy the governing equation.

Script: `python3 <base directory>/scripts/symcheck.py COMMAND ...` (sympy is
loaded from `../vendor/`; nothing to install). Output is JSON.

| Purpose | Command |
|---|---|
| Is my formula the reference one? | `symcheck.py equiv "w*L^2/8" "w*L*L/8"` -> `identical`; if not, `ratio_a_over_b` shows a missing factor |
| Rearrange | `symcheck.py solve "M = w*L^2/8" L --positive` |
| Value after substitution | `symcheck.py eval "P*L^3/(48*E*I)" P=10e3 L=3 E=200e9 I=8e-6` |
| Does a computed value satisfy the equation? | `symcheck.py residual "V = 0.6*q*h*L" V=12.6 q=35 h=10 L=60` -> `relative_difference` |
| Shear/moment/slope from load | `symcheck.py integrate "w*x*(L-x)/2" x 0 L`, `symcheck.py diff "w*x*(L-x)/2" x` |
| Small-angle / limit behaviour | `symcheck.py series "sin(t)/t" t 0 4` |
| Simplify / factor | `symcheck.py simplify "..."` |

Options (anywhere on the line):
- `--positive`: all symbols positive (lengths, loads) so `sqrt(a^2)` becomes `a`.
  Leave it off when a sign matters.
- `--units NAME=UNIT ...`: run the SI unit check on the result, e.g.
  `--units w=klf L=ft x=ft` or `--units P=N L=m E=Pa I=m**4`. A failed unit check
  makes `ok` false and shows the first place where terms of different dimensions
  are added - usually a wrong or misremembered formula.

Syntax: Python/sympy (`*` explicit, `^` or `**` for powers, `sqrt`, `sin`, `pi`).
`E`, `I`, `N`, `S`, `Q` are treated as ordinary variables (Young's modulus,
inertia, ...), not sympy constants. Equations as `"lhs = rhs"`.

Good practice:
- Check each formula once in symbolic form (`equiv` against the source's form,
  then `--units`), then each key number with `residual`.
- When a value disagrees with a reference by a constant ratio (2, 8/9, 0.6,
  1.3), look for a missing load factor, a 1/2 from integration, or a unit
  conversion, not for a new formula.
- Record the checked formula and its source next to the result in the deliverable.
