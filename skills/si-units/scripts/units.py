#!/usr/bin/env python3
"""Unit and dimension checker (pure Python, no dependencies).

Every quantity is a value in SI base units plus a dimension vector over
(m, kg, s, A, K, mol, cd). Expressions use Python syntax with units as names:
`35 psf * 120 ft`, `0.6*q*L**2/8`, `sqrt(E/rho)`. A number directly followed by
a unit (`35psf`, `2.5 kN`) is multiplied.

Commands (all print JSON):
  eval  EXPR [--to UNIT] [--sym NAME=UNIT_EXPR ...]
        value in SI, its dimension, and (with --to) the value in UNIT, which
        must have the same dimension.
  check LHS RHS [--sym ...] [--rtol 1e-6]
        whether both sides have the same dimension and, when both are fully
        numeric, the same value.
  dims  EXPR --sym NAME=UNIT ...
        the dimension of a symbolic expression (e.g. a sympy result) when each
        symbol carries the given unit; reports where incompatible terms are
        added (the usual sign of a wrong formula).
  list  the known units.

Notes: `lb` is pound-force (structural use); use `lbm` for pound-mass.
Angles (`rad`, `deg`) are dimensionless. Temperatures are absolute (`K`);
`degC`/`degF` are temperature *differences*.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import operator
import re
import sys

BASE = ("m", "kg", "s", "A", "K", "mol", "cd")
ZERO = (0,) * 7


def _dim(**kw):
  return tuple(kw.get(b, 0) for b in BASE)


class Q:
  """A quantity: SI value and dimension exponents."""

  __slots__ = ("v", "d")

  def __init__(self, v: float, d=ZERO):
    self.v, self.d = float(v), tuple(d)

  def _same(self, o: "Q", op: str) -> None:
    if self.d != o.d:
      raise DimError(f"cannot {op} {fmt_dim(self.d)} and {fmt_dim(o.d)}")

  def __add__(self, o):
    o = as_q(o); self._same(o, "add"); return Q(self.v + o.v, self.d)

  def __radd__(self, o):
    return as_q(o) + self

  def __sub__(self, o):
    o = as_q(o); self._same(o, "subtract"); return Q(self.v - o.v, self.d)

  def __rsub__(self, o):
    return as_q(o) - self

  def __mul__(self, o):
    o = as_q(o); return Q(self.v * o.v, tuple(a + b for a, b in zip(self.d, o.d)))

  __rmul__ = __mul__

  def __truediv__(self, o):
    o = as_q(o); return Q(self.v / o.v, tuple(a - b for a, b in zip(self.d, o.d)))

  def __rtruediv__(self, o):
    return as_q(o) / self

  def __pow__(self, o):
    o = as_q(o)
    if o.d != ZERO:
      raise DimError("exponent must be dimensionless")
    p = o.v
    d = tuple(a * p for a in self.d)
    d = tuple(round(x) if abs(x - round(x)) < 1e-9 else x for x in d)
    return Q(self.v ** p, d)

  def __neg__(self):
    return Q(-self.v, self.d)

  def __pos__(self):
    return self


class DimError(ValueError):
  pass


def as_q(x) -> Q:
  return x if isinstance(x, Q) else Q(x)


def fmt_dim(d) -> str:
  if all(x == 0 for x in d):
    return "1 (dimensionless)"
  parts = []
  for b, x in zip(BASE, d):
    if x:
      parts.append(b if x == 1 else f"{b}^{x:g}")
  return "*".join(parts)


# ---- unit table -----------------------------------------------------------
G = 9.80665
LBM = 0.45359237
LBF = LBM * G
IN = 0.0254
FT = 0.3048

U: dict[str, Q] = {}


def unit(names, value, d):
  for n in names.split():
    U[n] = Q(value, d)


L, M, T, I, TH = _dim(m=1), _dim(kg=1), _dim(s=1), _dim(A=1), _dim(K=1)
F = _dim(kg=1, m=1, s=-2)
P = _dim(kg=1, m=-1, s=-2)
E = _dim(kg=1, m=2, s=-2)
POW = _dim(kg=1, m=2, s=-3)

unit("m", 1, L); unit("mm", 1e-3, L); unit("cm", 1e-2, L); unit("km", 1e3, L)
unit("um µm", 1e-6, L)
unit("in inch", IN, L); unit("ft foot feet", FT, L); unit("yd", 0.9144, L)
unit("mi mile", 1609.344, L)
unit("kg", 1, M); unit("g", 1e-3, M); unit("t tonne", 1e3, M); unit("lbm", LBM, M)
unit("slug", LBF / FT, M)
unit("s sec", 1, T); unit("ms", 1e-3, T); unit("min", 60, T); unit("h hr", 3600, T)
unit("d day", 86400, T); unit("yr year", 365.25 * 86400, T)
unit("A", 1, I); unit("mA", 1e-3, I); unit("kA", 1e3, I)
unit("K", 1, TH); unit("degC", 1, TH); unit("degF degR", 5 / 9, TH)
unit("mol", 1, _dim(mol=1)); unit("cd", 1, _dim(cd=1))
unit("N", 1, F); unit("kN", 1e3, F); unit("MN", 1e6, F); unit("daN", 10, F)
unit("lbf lb lbs", LBF, F); unit("kip kips k", 1e3 * LBF, F); unit("kgf", G, F)
unit("Pa", 1, P); unit("kPa", 1e3, P); unit("MPa N_mm2", 1e6, P); unit("GPa", 1e9, P)
unit("bar", 1e5, P); unit("psi", LBF / IN**2, P); unit("ksi", 1e3 * LBF / IN**2, P)
unit("psf", LBF / FT**2, P); unit("ksf", 1e3 * LBF / FT**2, P)
unit("J", 1, E); unit("kJ", 1e3, E); unit("MJ", 1e6, E); unit("kWh", 3.6e6, E)
unit("Wh", 3600, E); unit("BTU Btu", 1055.05585, E)
unit("W", 1, POW); unit("kW", 1e3, POW); unit("MW", 1e6, POW); unit("hp", 745.69987, POW)
unit("V", 1, _dim(kg=1, m=2, s=-3, A=-1)); unit("kV", 1e3, _dim(kg=1, m=2, s=-3, A=-1))
unit("ohm Ohm", 1, _dim(kg=1, m=2, s=-3, A=-2)); unit("C", 1, _dim(s=1, A=1))
unit("F_cap", 1, _dim(kg=-1, m=-2, s=4, A=2)); unit("H_ind", 1, _dim(kg=1, m=2, s=-2, A=-2))
unit("Hz", 1, _dim(s=-1)); unit("rpm", 1 / 60, _dim(s=-1))
unit("VA", 1, POW); unit("kVA", 1e3, POW); unit("var", 1, POW); unit("kvar", 1e3, POW)
unit("L l liter", 1e-3, _dim(m=3)); unit("gal", 3.785411784e-3, _dim(m=3))
unit("mph", 1609.344 / 3600, _dim(m=1, s=-1)); unit("kmh kph", 1 / 3.6, _dim(m=1, s=-1))
unit("knot kn", 1852 / 3600, _dim(m=1, s=-1))
unit("plf", LBF / FT, _dim(kg=1, s=-2)); unit("klf", 1e3 * LBF / FT, _dim(kg=1, s=-2))
unit("pcf", LBF / FT**3, _dim(kg=1, m=-2, s=-2))
unit("rad", 1, ZERO); unit("deg", math.pi / 180, ZERO); unit("percent pct", 0.01, ZERO)

FUNCS = {
    "sqrt": lambda x: as_q(x) ** 0.5,
    "abs": lambda x: Q(abs(as_q(x).v), as_q(x).d),
    "min": lambda *a: _minmax(min, a),
    "max": lambda *a: _minmax(max, a),
}
for _n in ("sin", "cos", "tan", "exp", "log", "log10", "asin", "acos", "atan", "sinh", "cosh", "tanh"):
  FUNCS[_n] = (lambda f: lambda x: _dimensionless(f, x))(getattr(math, _n))
CONST = {"pi": Q(math.pi), "e": Q(math.e), "g0": Q(G, _dim(m=1, s=-2))}


def _dimensionless(f, x):
  x = as_q(x)
  if x.d != ZERO:
    raise DimError(f"{f.__name__}() needs a dimensionless argument, got {fmt_dim(x.d)}")
  return Q(f(x.v))


def _minmax(f, args):
  qs = [as_q(a) for a in args]
  for q in qs[1:]:
    qs[0]._same(q, "compare")
  return Q(f(q.v for q in qs), qs[0].d)


# ---- parsing ----------------------------------------------------------------
NUM_UNIT = re.compile(r"(?<![\w.])(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)\s*([A-Za-zµ_])")
BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.Pow: operator.pow}


def prepare(expr: str) -> str:
  expr = expr.replace("^", "**").replace("·", "*").replace("×", "*").replace("µ", "u")
  expr = NUM_UNIT.sub(r"\1*\2", expr)
  # `in` (inch) is a Python keyword: rename the bare word
  return re.sub(r"(?<![\w.])in(?!\w)", "inch", expr)


def evaluate(expr: str, syms: dict[str, Q] | None = None, trace: list | None = None) -> Q:
  syms = syms or {}
  tree = ast.parse(prepare(expr), mode="eval")

  def ev(n):
    if isinstance(n, ast.Expression):
      return ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
      return Q(n.value)
    if isinstance(n, ast.Name):
      if n.id in syms:
        return syms[n.id]
      if n.id in U:
        return U[n.id]
      if n.id in CONST:
        return CONST[n.id]
      raise NameError(f"unknown name {n.id!r} (not a unit; pass it with --sym {n.id}=UNIT)")
    if isinstance(n, ast.BinOp) and type(n.op) in BINOPS:
      a, b = ev(n.left), ev(n.right)
      try:
        return BINOPS[type(n.op)](a, b)
      except DimError as e:
        if trace is not None:
          trace.append({"where": ast.unparse(n), "error": str(e)})
        raise
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
      v = ev(n.operand)
      return -v if isinstance(n.op, ast.USub) else v
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS:
      return FUNCS[n.func.id](*[ev(a) for a in n.args])
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("Rational", "Float", "Integer"):
      args = [ev(a).v for a in n.args]
      return Q(args[0] / args[1] if len(args) == 2 else args[0])
    raise ValueError(f"unsupported syntax: {ast.unparse(n)}")

  return as_q(ev(tree))


def parse_syms(items) -> dict[str, Q]:
  out = {}
  for it in items or []:
    name, _, u = it.partition("=")
    if not name or not u:
      raise ValueError(f"--sym needs NAME=UNIT, got {it!r}")
    out[name.strip()] = evaluate(u)
  return out


def describe(q: Q) -> dict:
  return {"si_value": q.v, "dimension": fmt_dim(q.d), "exponents": dict(zip(BASE, q.d))}


def to_unit(q: Q, target: str) -> dict:
  t = evaluate(target)
  if t.d != q.d:
    raise DimError(f"cannot express {fmt_dim(q.d)} in {target} ({fmt_dim(t.d)})")
  return {"value": q.v / t.v, "unit": target}


def main(argv=None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
  sub = ap.add_subparsers(dest="cmd", required=True)
  p = sub.add_parser("eval"); p.add_argument("expr"); p.add_argument("--to"); p.add_argument("--sym", nargs="*")
  p = sub.add_parser("check"); p.add_argument("lhs"); p.add_argument("rhs")
  p.add_argument("--sym", nargs="*"); p.add_argument("--rtol", type=float, default=1e-6)
  p = sub.add_parser("dims"); p.add_argument("expr"); p.add_argument("--sym", nargs="*", required=True)
  p.add_argument("--to")
  sub.add_parser("list")
  a = ap.parse_args(argv)
  out: dict
  try:
    if a.cmd == "list":
      groups: dict[str, list] = {}
      for n, q in U.items():
        groups.setdefault(fmt_dim(q.d), []).append(n)
      out = {"units_by_dimension": groups}
    elif a.cmd in ("eval", "dims"):
      trace: list = []
      try:
        q = evaluate(a.expr, parse_syms(a.sym), trace)
      except DimError as e:
        out = {"ok": False, "error": str(e), "inconsistent_terms": trace}
      else:
        out = {"ok": True, "expr": a.expr, **describe(q)}
        if a.cmd == "dims":
          out.pop("si_value")
        if a.to:
          out["converted"] = to_unit(q, a.to) if a.cmd == "eval" else {
              "same_dimension_as": a.to, "ok": evaluate(a.to).d == q.d}
    else:
      syms = parse_syms(a.sym)
      l, r = evaluate(a.lhs, syms), evaluate(a.rhs, syms)
      same = l.d == r.d
      out = {"same_dimension": same, "lhs": describe(l), "rhs": describe(r)}
      if same:
        diff = abs(l.v - r.v) / max(abs(l.v), abs(r.v), 1e-300)
        out["relative_difference"] = diff
        out["equal_within_rtol"] = diff <= a.rtol
  except (DimError, NameError, ValueError, SyntaxError, ZeroDivisionError) as e:
    out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
  print(json.dumps(out, indent=1, ensure_ascii=False))
  return 0 if out.get("ok", out.get("same_dimension", True)) is not False else 1


if __name__ == "__main__":
  sys.exit(main())
