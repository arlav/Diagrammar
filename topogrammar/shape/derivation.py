"""
derivation.py -- the shape grammar following the graph grammar
==============================================================
The viewer drives from the graph (PLAN section 4): a choice is a graph rule at a site. The shape side
follows: for every site of every step on a graph derivation's path, the rule's `shape:` block runs as
a `topologicpy.ShapeGrammar` rule on the space cells the graph matched, with exact native history.

    graph step (rule, site, params)  ->  shape application on the cells named by the site
                                     ->  result cells labelled by the rule's markers with the node ids
                                     ->  every cell's dictionary set from its graph node

After each step the two sides are compared by id: every cell must stand for a node, and every node
that occupies space must have a cell. Differences are reported, not repaired. The full lockstep
(provenance-driven graph against the constructive one, VF2) is P4.

Every application is logged: the rule, the site, the ShapeGrammar application, its History() records
counted by relation, the labels given and the faces the tool made. The ledger proper, with the six
relations and the dictionary policy, is P3.
"""
import time
from collections import Counter
from dataclasses import dataclass, field

from .rules import OPERATIONS, ShapeSpec, build, lhs_bounds
from .state import ShapeState, bbox, key, pydict, set_pydict, union

TOOL_ROLES = {"tool", "ruleOutput", "other", "divideTool"}


@dataclass
class Application:
    step: int                       # graph step id
    rule: str
    site: str
    operation: str
    application: int = None         # ShapeGrammar application id
    matched: bool = None            # did the target look like the rule's LHS
    records: int = 0
    relations: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)       # var -> id
    tool_faces: int = 0
    operands: int = 0              # cells the local operation was given
    elapsed_ms: float = 0.0
    problems: list = field(default_factory=list)

    def as_dict(self):
        return dict(self.__dict__)


class ShapeDerivation:
    """The shape side of one graph derivation."""

    def __init__(self, pack, P, tolerance=0.0001):
        from topologicpy.ShapeGrammar import ShapeGrammar
        self.pack = pack
        self.P = P
        self.env = pack.env(P)
        self.tolerance = tolerance
        self.grammar = ShapeGrammar(title=pack.title, description=f"shape face of {pack.title} {pack.version}")
        self.specs = {rid: ShapeSpec(rid, r.shape) for rid, r in pack.rules.items()}
        self._rules = {}                 # instantiated key -> ShapeGrammar rule id
        self.state = ShapeState()
        self.applications = []
        self.followed = []               # graph step ids applied, in order
        self.checks = []                 # per step: the id comparison with the graph

    # -- following a graph derivation ------------------------------------------
    def follow(self, derivation, upto=None):
        """Apply the shape face of every step on the derivation's path not yet followed."""
        path = derivation.path(upto)[1:]
        if self.followed != path[:len(self.followed)]:
            raise ValueError("the graph derivation has left the path this shape derivation followed")
        for sid in path[len(self.followed):]:
            self.step(derivation, sid)
        return self

    def step(self, derivation, sid):
        step = derivation.steps[sid]
        spec = self.specs.get(step.rule)
        for site, record in zip(step.sites, step.results):
            if spec is None or not spec.defined:
                self.applications.append(Application(sid, step.rule, site.key, "none",
                                                     problems=["this rule has no shape face"]))
                continue
            self.apply(sid, spec, site, record)
        self.sync(step.state)
        self.followed.append(sid)
        self.checks.append(dict(step=sid, **self.compare(step.state)))

    # -- one site ----------------------------------------------------------------
    def apply(self, sid, spec, site, record):
        from topologicpy.Matrix import Matrix
        from topologicpy.Topology import Topology
        from ..graph.patterns import Ns

        t0 = time.perf_counter()
        names, seen = record["names"], record["seen"]
        env = {**self.env, **dict(site.params), **{v: Ns(d) for v, d in seen.items()}}
        inst = spec.instantiate(env)
        app = Application(sid, spec.rule, site.key, inst["operation"])
        bound = dict(site.binding)

        if inst["operation"] == "relabel":
            for var, old in bound.items():
                new = names.get(var)
                if old in self.state and new and new != old:
                    info = self.state.cells[old]
                    set_pydict(info.cell, {**info.dictionary, "id": new})
                    app.labels[var] = new
            self.state.reindex()
            app.elapsed_ms = (time.perf_counter() - t0) * 1000
            self.applications.append(app)
            return app

        targets = [bound[v] for v in inst["target"] if v in bound]
        missing = [t for t in targets if t not in self.state]
        if missing:
            app.problems.append(f"no cell for {missing}")
        target_cells = [self.state.cell(t) for t in targets if t in self.state]

        # the local frame: the low corner of the target, or a given point
        if inst["frame"] == "target":
            if not target_cells:
                app.problems.append("the frame is the target, and the target has no cells")
                self.applications.append(app)
                return app
            boxes = [self.state.box(t) for t in targets if t in self.state]
            frame = tuple(min(b[i] for b in boxes) for i in range(3))
        else:
            frame = tuple(float(v) for v in inst["frame"])
        matrix = Matrix.ByTranslation(*frame)

        rule_id, lhs, output = self._rule(inst)
        if lhs is not None and target_cells:
            app.matched = self._matches(lhs, frame, target_cells)
            if not app.matched:
                app.problems.append("the target is not similar to the rule's left-hand side")

        # the operands: the cells around the site, those touching the target or the placed tool
        o = bbox(output)
        tool_box = tuple(o[i] + frame[i % 3] for i in range(6))
        region = union([tool_box] + [self.state.box(t) for t in targets if t in self.state])
        local = [] if inst["operation"] == "axiom" else self.state.near(region, self.tolerance)
        if local:
            from topologicpy.Cluster import Cluster
            operand = local[0] if len(local) == 1 else Cluster.ByTopologies(local)
            result = self.grammar.ApplyRule(operand, rule_id, matrix=matrix, silent=True)
        else:                                   # nothing there: the right-hand side is placed as it is
            from topologicpy.Vertex import Vertex
            rid = rule_id if inst["operation"] == "axiom" else self._placement(inst, output)
            result = self.grammar.ApplyRule(Vertex.Origin(), rid, matrix=matrix, silent=True)
        if result is None:
            app.problems.append("ShapeGrammar returned no result")
            self.applications.append(app)
            return app
        a = self.grammar.Application()
        app.application = a["application"]
        history = self.grammar.History(application=app.application)
        app.records = len(history)
        app.relations = dict(Counter(r["relation"] for r in history))
        app.tool_faces = len({key(r["result"]) for r in history
                              if r.get("sourceRole") in TOOL_ROLES and r.get("resultType") == "Face"
                              and r.get("result") is not None})
        app.operands = len(local)

        # labels: the result cell holding each marker takes the id of the node its variable now names
        cells = Topology.Cells(result) or []
        for var, at in inst["labels"].items():
            nid = names.get(var)
            if nid is None:
                app.problems.append(f"label {var} names no node")
                continue
            p = tuple(at[i] + frame[i] for i in range(3))
            hit = self._containing(p, cells)
            if hit is None:
                app.problems.append(f"no cell holds the marker of {var} at {tuple(round(v, 3) for v in p)}")
                continue
            set_pydict(hit, {**pydict(hit), "id": nid})
            app.labels[var] = nid
        self.state = self.state.replace(local, cells)
        app.elapsed_ms = (time.perf_counter() - t0) * 1000
        self.applications.append(app)
        return app

    def _rule(self, inst):
        """The ShapeGrammar rule for an instantiated spec, added once and reused."""
        from topologicpy.Vertex import Vertex
        k = inst["key"]
        if k in self._rules:
            return self._rules[k]
        within = lhs_bounds(inst)
        lhs = build(inst["lhs"]) if inst["lhs"] else None
        output = build(inst["output"], within=within, faces=inst["faces"])
        op = "Replace" if inst["operation"] == "axiom" else OPERATIONS[inst["operation"]]
        rid = self.grammar.AddRule(lhs if lhs is not None else Vertex.Origin(), output,
                                   title=f"{inst['rule']} {k}", description=inst["operation"], operation=op,
                                   metadata=dict(rule=inst["rule"], key=k), silent=True)
        if rid is None:
            raise ValueError(f"ShapeGrammar refused the rule {inst['rule']} {k}")
        self._rules[k] = (rid, lhs, output)
        return self._rules[k]

    def _placement(self, inst, output):
        """A rule whose right-hand side meets nothing is a placement: the same output, replacing a port."""
        from topologicpy.Vertex import Vertex
        k = ("place", inst["key"])
        if k not in self._rules:
            self._rules[k] = self.grammar.AddRule(Vertex.Origin(), output, title=f"{inst['rule']} placed",
                                                  description="placement", operation="Replace",
                                                  metadata=dict(rule=inst["rule"], key=inst["key"]), silent=True)
        return self._rules[k]

    def _matches(self, lhs, frame, target_cells):
        """Is the target the rule's left-hand side, placed at the frame? Cell for cell, in order: the
        same box and the same volume, once the LHS is translated to the site.

        ShapeGrammar's own matcher (Topology.IsSimilar) is not used for this. It builds its frames from
        each face's 'third vertex', so the result depends on how the kernel happened to order a face's
        vertices: a storey cell cut out of the mass is reported as not similar to the box it is
        (docs/shape_grammar.md, findings)."""
        from topologicpy.Cell import Cell
        from topologicpy.Topology import Topology
        parts = Topology.Cells(lhs) if not Topology.IsInstance(lhs, "Cell") else [lhs]
        if len(parts) != len(target_cells):
            return False
        tol = 1e-3
        for part, cell in zip(parts, target_cells):
            a, b = bbox(part), bbox(cell)
            if any(abs(a[i] + frame[i % 3] - b[i]) > tol for i in range(6)):
                return False
            va, vb = Cell.Volume(part), Cell.Volume(cell)
            if abs(va - vb) > tol * max(1.0, va):
                return False
        return True

    def _containing(self, p, cells):
        from topologicpy.Vertex import Vertex
        tol = self.tolerance
        boxed = []
        for c in cells:
            b = bbox(c)
            if all(b[i] - tol <= p[i] <= b[i + 3] + tol for i in range(3)):
                boxed.append(c)
        if len(boxed) <= 1:
            return boxed[0] if boxed else None
        v = Vertex.ByCoordinates(*p)
        for c in boxed:
            if Vertex.IsInternal(v, c, tolerance=tol, silent=True):
                return c
        return None

    # -- the two sides by id ----------------------------------------------------------
    def sync(self, graph):
        """Every cell standing for a node takes the node's dictionary (graph drives, shape follows)."""
        nodes = graph.nodes()
        changed = False
        for nid, info in self.state.cells.items():
            n = nodes.get(nid)
            if n is None:
                continue
            want = {k: v for k, v in n.items() if k != "pos" and v is not None}
            want = {k: (list(v) if isinstance(v, tuple) else v) for k, v in want.items()}
            want["id"] = nid
            if {k: info.dictionary.get(k) for k in want} != want:
                set_pydict(info.cell, {**info.dictionary, **want})
                changed = True
        if changed:
            self.state.reindex()

    def compare(self, graph):
        """Cells against nodes, by id."""
        free = set(self.pack.data.get("cell_free") or ["interface"])
        spatial = {nid for nid in graph.ids() if graph.get(nid, "type") not in free}
        cells = set(self.state.ids())
        return dict(cells=len(self.state), nodes_without_cell=sorted(spatial - cells),
                    cells_without_node=sorted(cells - set(graph.ids())),
                    unlabelled=len(self.state.unlabelled), duplicates=dict(self.state.duplicates))

    # -- reports -----------------------------------------------------------------
    def summary(self):
        apps = [a for a in self.applications if a.operation not in ("none", "relabel")]
        return dict(state=self.state.summary(), applications=len(self.applications),
                    shape_grammar_applications=len(apps),
                    with_empty_history=[a.site for a in apps if a.records == 0],
                    unmatched=[a.site for a in apps if a.matched is False],
                    problems=[(a.site, p) for a in self.applications for p in a.problems],
                    elapsed_s=round(sum(a.elapsed_ms for a in self.applications) / 1000, 2),
                    last_check=self.checks[-1] if self.checks else None)
