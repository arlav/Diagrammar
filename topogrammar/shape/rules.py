"""
rules.py -- the shape face of a production
==========================================
Every production of a pack may carry a `shape:` block. It says what the rule does to the space cells
when the graph rule fires at a site, and it is run by `topologicpy.ShapeGrammar`:

    operation   slice | impose | merge | imprint      a ShapeGrammar rule (Boolean with exact history)
                axiom                                 the initial shape (or merged into the shape so far)
                relabel                               labels only: the cell is untouched, its id changes
    target      the LHS variables whose cells the rule rewrites
    frame       where the rule's local origin sits: `target` (the low corner of the target cells, the
                default) or a point [x, y, z]
    lhs         what the target must look like, in the local frame; checked with ShapeGrammar's
                matcher (Topology.IsSimilar) before the rule is applied
    output      the right-hand side / the tool, in the local frame
    labels      markers {var: {at: [x, y, z]}}: the result cell containing the marker gets the id of the
                graph node the variable names after the rewrite (Stiny's labelled points)
    faces       the dictionary the faces made by the tool receive; per item, `faces:` on the item

Solids and tools are lists of items, each one of

    box: [x0, x1, y0, y1, z0, z1]
    prism: {profile, args, axis, a0, a1}                  any profile of topogrammar.elements.geometry
    plane: x | y | z, at: v [, within: [x0, x1, y0, y1, z0, z1]]   a rectangle across the LHS box
    polygon: {profile, args, axis, at}                    a planar face
    fence: {path: [[x, y], ...], z0, z1}                  vertical faces along a polyline

and any item may be a family (`for: "i in range(1, n)"`). Values are literals or "=expr" over P, D, C,
the pack's helpers, the rule's parameters and the matched nodes as the graph saw them (`s.level`).

The match is orientation-preserving: once the graph has chosen the site, the transformation is the
translation that takes the local frame to the site. ShapeGrammar's matcher only confirms the target is
similar to the LHS; its matrix is not used, because a box is similar to itself under rotations that
would carry the labels to the wrong cells.
"""
import hashlib
import json

from ..elements import geometry
from ..graph.patterns import Expr, expand, expand_names

# `merge` (attach a right-hand side that overlaps nothing) runs as Impose: in TopologicPy 0.9.80
# Topology.Merge returns None when its first operand is a Cluster of cells, which is what a local
# operation passes. Impose is a merge in which the tool wins where volumes overlap; where they do not
# overlap the two are the same operation.
OPERATIONS = {"slice": "Slice", "impose": "Impose", "merge": "Impose", "imprint": "Imprint"}
KINDS = ("axiom", "relabel") + tuple(OPERATIONS)


def evaluate(spec, env):
    """Every "=expr" string in a nested spec, evaluated."""
    if isinstance(spec, str):
        if spec.startswith("="):
            return Expr(expand_names(spec[1:], env))(env)
        return spec
    if isinstance(spec, list):
        return [evaluate(s, env) for s in spec]
    if isinstance(spec, dict):
        return {k: evaluate(v, env) for k, v in spec.items()}
    return spec


class ShapeSpec:
    """The `shape:` block of one rule."""

    def __init__(self, rule_id, spec):
        self.rule = rule_id
        self.spec = dict(spec or {})
        self.operation = self.spec.get("operation")
        self.note = self.spec.get("note", "")
        if self.operation is not None and self.operation not in KINDS:
            raise ValueError(f"{rule_id}: shape operation '{self.operation}' is not one of {KINDS}")

    @property
    def defined(self):
        return self.operation is not None

    def instantiate(self, env):
        """The rule made concrete for one site: everything evaluated, nothing built yet."""
        s = expand(self.spec, env)
        s = evaluate(s, env)
        labels = {}
        for var, item in (s.get("labels") or {}).items():
            at = item["at"] if isinstance(item, dict) else item
            labels[var] = tuple(float(v) for v in at)
        out = dict(rule=self.rule, operation=self.operation, target=list(s.get("target") or []), frame=s.get("frame", "target"),
                   lhs=_items(s.get("lhs")), output=_items(s.get("output")), labels=labels,
                   faces=dict(s.get("faces") or {}))
        out["key"] = hashlib.sha256(json.dumps([self.rule, out["operation"], out["lhs"], out["output"],
                                                out["faces"]], sort_keys=True, default=str).encode()).hexdigest()[:16]
        return out


def _items(spec):
    if spec is None:
        return []
    return spec if isinstance(spec, list) else [spec]


# ---------------------------------------------------------------- building topologies
def _bounds(items):
    """The box around a list of solid items (boxes and prisms), for planes that span the LHS."""
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    for it in items:
        if "box" in it:
            x0, x1, y0, y1, z0, z1 = it["box"]
            pts = [(x0, y0, z0), (x1, y1, z1)]
        elif "prism" in it:
            p = it["prism"]
            prof = geometry.PROFILES[p["profile"]](*p["args"])
            pts = [geometry.lift(u, v, a, p["axis"]) for u, v in prof for a in (p["a0"], p["a1"])]
        else:
            continue
        for q in pts:
            for i in range(3):
                lo[i], hi[i] = min(lo[i], q[i]), max(hi[i], q[i])
    if lo[0] == float("inf"):
        return None
    return (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])


def _face(points):
    from topologicpy.Face import Face
    from topologicpy.Vertex import Vertex
    return Face.ByVertices([Vertex.ByCoordinates(*p) for p in points])


def _tag(topology, d):
    if d:
        from .state import set_pydict
        set_pydict(topology, d)
    return topology


def build_item(it, within=None, faces=None):
    """One item as a list of topologies (a fence is several faces)."""
    d = dict(faces or {})
    d.update(it.get("faces") or {})
    if "box" in it:
        x0, x1, y0, y1, z0, z1 = it["box"]
        return [geometry.box_cell(x0, x1, y0, y1, z0, z1)]
    if "prism" in it:
        p = it["prism"]
        return [geometry.prism_cell(geometry.PROFILES[p["profile"]](*p["args"]), p["axis"], p["a0"], p["a1"])]
    if "plane" in it:
        axis, at = it["plane"], float(it["at"])
        x0, x1, y0, y1, z0, z1 = it.get("within") or within
        corners = {"x": [(at, y0, z0), (at, y1, z0), (at, y1, z1), (at, y0, z1)],
                   "y": [(x0, at, z0), (x1, at, z0), (x1, at, z1), (x0, at, z1)],
                   "z": [(x0, y0, at), (x1, y0, at), (x1, y1, at), (x0, y1, at)]}[axis]
        return [_tag(_face(corners), d)]
    if "polygon" in it:
        p = it["polygon"]
        prof = geometry.clean(geometry.PROFILES[p["profile"]](*p["args"]))
        return [_tag(_face([geometry.lift(u, v, float(p["at"]), p["axis"]) for u, v in prof]), d)]
    if "face" in it:
        return [_tag(_face([tuple(q) for q in it["face"]]), d)]
    if "fence" in it:
        f = it["fence"]
        path, z0, z1 = [tuple(q) for q in f["path"]], float(f["z0"]), float(f["z1"])
        return [_tag(_face([(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1)]), d)
                for a, b in zip(path, path[1:])]
    raise ValueError(f"unknown shape item {sorted(it)}")


def build(items, within=None, faces=None):
    """A list of items as one topology: a single Cell or Face, or a Cluster of them."""
    from topologicpy.Cluster import Cluster
    parts = []
    for it in items:
        parts += build_item(it, within=within, faces=faces)
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else Cluster.ByTopologies(parts)


def lhs_bounds(inst):
    return _bounds(inst["lhs"]) or _bounds(inst["output"])
