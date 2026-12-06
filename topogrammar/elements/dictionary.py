"""
dictionary.py -- the element dictionary as data
===============================================
An element dictionary is a YAML (or JSON) file: constants, and one entry per element type with its
parameters, its geometry as a prism, its ports and what it is for. `ElementDictionary` loads and
validates it; `build(symbol, **overrides)` evaluates the entry and returns one Topologic Cell whose
dictionary carries the element's semantics:

    Symbol, Name, Category, IfcClass       what it is
    p_<name>                                every parameter, after overrides
    <attribute>                             descriptive attributes
    ports                                   the port names
    port_<name>                             [x, y, z, dx, dy, dz]: where the port is and the way it faces

Values in the file are literals or "=expr" over the constants (C.*) and the element's parameters;
parameters are evaluated in the order written, so a parameter may use the ones before it.
"""
import hashlib
import json
from pathlib import Path

import yaml

from ..graph.patterns import Expr, Ns
from . import geometry

REQUIRED = ("symbol", "name", "category", "ifc", "params", "geometry", "ports", "where", "grammar_role")
AXES = ("x", "y", "z")


class SchemaError(ValueError):
    pass


def _eval(spec, env):
    if isinstance(spec, str) and spec.startswith("="):
        return Expr(spec[1:])(env)
    if isinstance(spec, list):
        return [_eval(s, env) for s in spec]
    if isinstance(spec, dict):
        return {k: _eval(v, env) for k, v in spec.items()}
    return spec


class ElementDictionary:
    def __init__(self, path):
        self.path = Path(path)
        text = self.path.read_text()
        data = json.loads(text) if self.path.suffix == ".json" else yaml.safe_load(text)
        self.data = data
        self.model = data.get("model", "")
        self.version = str(data.get("version", ""))
        self.constants = dict(data.get("constants") or {})
        self.categories = list(data.get("categories") or [])
        self.elements = {}
        problems = []
        for i, e in enumerate(data.get("elements") or []):
            problems += [f"element {e.get('symbol', i)}: {p}" for p in self._check(e)]
            self.elements[e.get("symbol", f"#{i}")] = e
        if len(self.elements) != len(data.get("elements") or []):
            problems.append("two elements share a symbol")
        if problems:
            raise SchemaError("; ".join(problems))

    # -- validation ----------------------------------------------------------
    def _check(self, e):
        out = [f"missing '{k}'" for k in REQUIRED if k not in e]
        if out:
            return out
        if self.categories and e["category"] not in self.categories:
            out.append(f"category '{e['category']}' is not one of {self.categories}")
        g = e["geometry"]
        if g.get("profile") not in geometry.PROFILES:
            out.append(f"unknown profile '{g.get('profile')}'")
        if g.get("axis") not in AXES:
            out.append(f"axis must be one of {AXES}")
        for k in ("args", "a0", "a1"):
            if k not in g:
                out.append(f"geometry needs '{k}'")
        names = set()
        for p in e["ports"]:
            if not {"name", "at", "faces"} <= set(p):
                out.append(f"port {p} needs name, at and faces")
            elif len(p["at"]) != 3 or len(p["faces"]) != 3:
                out.append(f"port {p['name']}: at and faces are 3-vectors")
            elif p["name"] in names:
                out.append(f"port {p['name']} is declared twice")
            names.add(p.get("name"))
        count = e.get("count")
        if count is not None and not (isinstance(count, int) and count >= 0):
            out.append("count is a non-negative integer or null")
        if count is None and not e.get("count_note"):
            out.append("a null count needs a count_note")
        return out

    # -- reading ---------------------------------------------------------------
    def __len__(self):
        return len(self.elements)

    def __contains__(self, symbol):
        return symbol in self.elements

    def symbols(self, category=None):
        return [s for s, e in self.elements.items() if category is None or e["category"] == category]

    def hash(self):
        canon = json.dumps(dict(constants=self.constants, elements=self.data.get("elements")), sort_keys=True)
        return hashlib.sha256(canon.encode()).hexdigest()[:16]

    def params(self, symbol, **overrides):
        """The element's parameters, evaluated in order, with overrides taking the place of defaults."""
        e = self.elements[symbol]
        unknown = set(overrides) - set(e["params"])
        if unknown:
            raise KeyError(f"{symbol} has no parameter {sorted(unknown)}")
        out = {}
        for k, spec in e["params"].items():
            out[k] = overrides[k] if k in overrides else _eval(spec, {"C": Ns(self.constants), **out})
        return out

    def resolve(self, symbol, **overrides):
        """Everything about one element with its values computed: params, profile, axis, extent, ports."""
        e = self.elements[symbol]
        p = self.params(symbol, **overrides)
        env = {"C": Ns(self.constants), **p}
        g = e["geometry"]
        args = _eval(g["args"], env)
        profile = geometry.PROFILES[g["profile"]](*args)
        ports = [dict(name=q["name"], at=[float(v) for v in _eval(q["at"], env)],
                      faces=[float(v) for v in _eval(q["faces"], env)]) for q in e["ports"]]
        return dict(symbol=symbol, name=e["name"], category=e["category"], ifc=e["ifc"], params=p,
                    attributes=dict(e.get("attributes") or {}), profile=profile, axis=g["axis"],
                    a0=float(_eval(g["a0"], env)), a1=float(_eval(g["a1"], env)), ports=ports,
                    count=e.get("count"), count_note=e.get("count_note"), where=e["where"],
                    grammar_role=e["grammar_role"])

    # -- building ----------------------------------------------------------------
    def dictionary(self, symbol, **overrides):
        """The keys and values written on the element's Cell."""
        r = self.resolve(symbol, **overrides)
        d = dict(Symbol=symbol, Name=r["name"], Category=r["category"], IfcClass=r["ifc"])
        d.update({f"p_{k}": v for k, v in r["params"].items()})
        d.update(r["attributes"])
        d["ports"] = [q["name"] for q in r["ports"]]
        for q in r["ports"]:
            d[f"port_{q['name']}"] = q["at"] + q["faces"]
        return d

    def build(self, symbol, **overrides):
        """One Topologic Cell for the element, in its canonical frame, with its dictionary."""
        from topologicpy.Dictionary import Dictionary
        from topologicpy.Topology import Topology

        r = self.resolve(symbol, **overrides)
        cell = geometry.prism_cell(r["profile"], r["axis"], r["a0"], r["a1"])
        d = self.dictionary(symbol, **overrides)
        return Topology.SetDictionary(cell, Dictionary.ByPythonDictionary(d))
