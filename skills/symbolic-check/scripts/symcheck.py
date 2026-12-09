#!/usr/bin/env python3
"""Symbolic calculator for checking equations (sympy, loaded from ../vendor/*.whl).

Expressions use Python/sympy syntax (`^` also works for powers): `w*L**2/8`,
`sqrt(E/rho)`, `Eq(...)` or `lhs = rhs` for equations. Every name is a real
symbol (`--positive` makes them positive, which lets sqrt/abs simplify).

Commands (all print JSON):
  simplify EXPR                    simplified and factored forms
  equiv    EXPR1 EXPR2             are they identical? (symbolic + numeric spot check)
  solve    "LHS = RHS" VAR [VAR..] solve for the variable(s)
  eval     EXPR NAME=VALUE ...     numeric value after substitution
  residual "LHS = RHS" NAME=VALUE  plug numbers into an equation: lhs, rhs, difference
  diff     EXPR VAR [N]            N-th derivative
  integrate EXPR VAR [A B]         antiderivative, or definite integral from A to B
  series   EXPR VAR X0 N           Taylor series (limits and small-angle checks)

  --units NAME=UNIT ...  (any command with a symbolic result) also runs the
  SI unit check (../../si-units/scripts/units.py) on the result: its dimension,
  or the first place where terms of different dimensions are added.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for whl in sorted(glob.glob(os.path.join(HERE, "..", "vendor", "*.whl"))):
  sys.path.insert(0, os.path.abspath(whl))

import sympy as sp  # noqa: E402
from sympy.parsing.sympy_parser import (  # noqa: E402
    convert_xor, parse_expr, standard_transformations)

TRANSFORMS = standard_transformations + (convert_xor,)
RESERVED = {"E": "E_", "I": "I_", "S": "S_", "N": "N_", "Q": "Q_", "O": "O_", "beta": "beta",
            "gamma": "gamma", "lambda": "lambda_"}


class Ctx:
  def __init__(self, positive: bool):
    self.positive = positive
    self.syms: dict[str, sp.Symbol] = {}

  def parse(self, text: str):
    text = text.strip()
    if "=" in text and not any(op in text for op in ("==", "<=", ">=", "!=")) and not text.startswith("Eq("):
      lhs, rhs = text.split("=", 1)
      return sp.Eq(self.parse(lhs), self.parse(rhs), evaluate=False)
    local = dict(self.syms)
    for name in _names(text):
      if name not in local and not hasattr(sp, name):
        local[name] = self.sym(name)
    for name, alias in RESERVED.items():  # E, I, N, S, ... are sympy objects; here they are variables
      if _has_name(text, name):
        local[name] = self.sym(name)
    return parse_expr(text, local_dict=local, transformations=TRANSFORMS)

  def sym(self, name: str) -> sp.Symbol:
    if name not in self.syms:
      kw = {"positive": True} if self.positive else {"real": True}
      self.syms[name] = sp.Symbol(name, **kw)
    return self.syms[name]


def _names(text: str):
  import re
  return set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", text))


def _has_name(text: str, name: str) -> bool:
  import re
  return re.search(rf"(?<![A-Za-z_0-9]){name}(?![A-Za-z_0-9(])", text) is not None


def subs_map(ctx: Ctx, items) -> dict:
  out = {}
  for it in items or []:
    name, _, val = it.partition("=")
    out[ctx.sym(name.strip())] = ctx.parse(val)
  return out


def spot_check(a, b, syms, positive: bool, n: int = 6):
  """Compares a and b at random points; returns max relative difference."""
  free = sorted((a.free_symbols | b.free_symbols), key=str)
  worst = 0.0
  rng = random.Random(1)
  for _ in range(n):
    vals = {s: rng.uniform(0.3, 3.0) * (1 if positive or rng.random() < 0.7 else -1) for s in free}
    try:
      va, vb = complex(a.subs(vals).evalf()), complex(b.subs(vals).evalf())
    except (TypeError, ValueError, ZeroDivisionError):
      continue
    scale = max(abs(va), abs(vb), 1e-300)
    worst = max(worst, abs(va - vb) / scale)
  return worst


def unit_check(expr, units_args):
  if not units_args:
    return None
  sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "si-units", "scripts")))
  import units  # pylint: disable=import-outside-toplevel
  text = sp.sstr(expr.rhs - expr.lhs if isinstance(expr, sp.Equality) else expr)
  syms = units.parse_syms(units_args)
  # sympy writes E_, I_ for the renamed symbols; give them the same units
  for name in list(syms):
    if name in RESERVED:
      syms[RESERVED[name]] = syms[name]
  trace: list = []
  try:
    q = units.evaluate(text, syms, trace)
    return {"ok": True, "dimension": units.fmt_dim(q.d), "checked": text}
  except units.DimError as e:
    return {"ok": False, "error": str(e), "inconsistent_terms": trace, "checked": text}
  except NameError as e:
    return {"ok": False, "error": f"{e} (give every symbol a unit with --units)"}


def s(x) -> str:
  return sp.sstr(x)


def split_options(argv: list[str]) -> tuple[list[str], bool, list[str]]:
  """Takes --positive and --units NAME=UNIT... out of argv, wherever they were written."""
  rest, positive, units_args, i = [], False, [], 0
  while i < len(argv):
    if argv[i] == "--positive":
      positive = True; i += 1
    elif argv[i] == "--units":
      i += 1
      while i < len(argv) and not argv[i].startswith("--"):
        units_args.append(argv[i]); i += 1
    else:
      rest.append(argv[i]); i += 1
  return rest, positive, units_args


def main(argv=None) -> int:
  argv, positive, units_args = split_options(list(sys.argv[1:] if argv is None else argv))
  ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
  ap.epilog = "options anywhere: --positive (all symbols positive), --units NAME=UNIT ... (SI unit check)"
  sub = ap.add_subparsers(dest="cmd", required=True)
  sub.add_parser("simplify").add_argument("expr")
  p = sub.add_parser("equiv"); p.add_argument("a"); p.add_argument("b")
  p = sub.add_parser("solve"); p.add_argument("eq"); p.add_argument("vars", nargs="+")
  p = sub.add_parser("eval"); p.add_argument("expr"); p.add_argument("subs", nargs="*")
  p = sub.add_parser("residual"); p.add_argument("eq"); p.add_argument("subs", nargs="*")
  p = sub.add_parser("diff"); p.add_argument("expr"); p.add_argument("var"); p.add_argument("n", nargs="?", type=int, default=1)
  p = sub.add_parser("integrate"); p.add_argument("expr"); p.add_argument("var"); p.add_argument("bounds", nargs="*")
  p = sub.add_parser("series"); p.add_argument("expr"); p.add_argument("var"); p.add_argument("x0"); p.add_argument("n", type=int)
  a = ap.parse_args(argv)
  a.positive, a.units = positive, units_args
  ctx = Ctx(a.positive)
  out: dict = {"ok": True}
  result = None
  try:
    if a.cmd == "simplify":
      e = ctx.parse(a.expr)
      result = sp.simplify(e)
      out.update(simplified=s(result), factored=s(sp.factor(result)), expanded=s(sp.expand(result)))
    elif a.cmd == "equiv":
      x, y = ctx.parse(a.a), ctx.parse(a.b)
      diff = sp.simplify(x - y)
      worst = spot_check(x, y, ctx.syms, a.positive)
      out.update(symbolic_difference=s(diff), identical=diff == 0, numeric_max_rel_diff=worst,
                 numerically_equal=worst < 1e-9)
      if diff != 0:
        ratio = sp.simplify(x / y) if y != 0 else None
        out["ratio_a_over_b"] = s(ratio)
        out["hint"] = ("constant ratio: a factor is missing or extra" if ratio is not None and not ratio.free_symbols
                       else "expressions differ in form; check each term")
      result = x
    elif a.cmd == "solve":
      eq = ctx.parse(a.eq)
      vs = [ctx.sym(v) for v in a.vars]
      sol = sp.solve(eq, vs, dict=True)
      out["solutions"] = [{str(k): s(v) for k, v in d.items()} for d in sol]
      if len(sol) == 1 and len(vs) == 1:
        result = sol[0][vs[0]]
    elif a.cmd == "eval":
      e = ctx.parse(a.expr)
      v = e.subs(subs_map(ctx, a.subs))
      out.update(value=s(sp.N(v, 12)), remaining_symbols=sorted(map(str, v.free_symbols)))
      result = e
    elif a.cmd == "residual":
      eq = ctx.parse(a.eq)
      m = subs_map(ctx, a.subs)
      lv, rv = sp.N(eq.lhs.subs(m), 12), sp.N(eq.rhs.subs(m), 12)
      out.update(lhs=s(lv), rhs=s(rv), difference=s(sp.N(lv - rv, 12)))
      try:
        out["relative_difference"] = float(abs(lv - rv) / max(abs(lv), abs(rv), 1e-300))
      except TypeError:
        out["note"] = "not fully numeric: give values for all symbols"
      result = eq
    elif a.cmd == "diff":
      result = sp.diff(ctx.parse(a.expr), ctx.sym(a.var), a.n)
      out["derivative"] = s(sp.simplify(result))
    elif a.cmd == "integrate":
      e, v = ctx.parse(a.expr), ctx.sym(a.var)
      if len(a.bounds) == 2:
        result = sp.integrate(e, (v, ctx.parse(a.bounds[0]), ctx.parse(a.bounds[1])))
      else:
        result = sp.integrate(e, v)
      out["integral"] = s(sp.simplify(result))
    elif a.cmd == "series":
      e, v = ctx.parse(a.expr), ctx.sym(a.var)
      result = sp.series(e, v, ctx.parse(a.x0), a.n).removeO()
      out["series"] = s(result)
    uc = unit_check(result, a.units) if result is not None else None
    if uc is not None:
      out["units"] = uc
      if not uc["ok"]:
        out["ok"] = False
  except Exception as e:  # pylint: disable=broad-exception-caught
    out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
  print(json.dumps(out, indent=1, ensure_ascii=False))
  return 0 if out["ok"] else 1


if __name__ == "__main__":
  sys.exit(main())
