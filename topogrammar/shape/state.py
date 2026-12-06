"""
state.py -- the shape under rewriting
=====================================
The shape grammar rewrites SPACE CELLS WITH SHARED FACES (brief, section 4). The state is a set of
Topologic cells in which neighbours share their common face: the same kernel face, not two coincident
copies. That is a CellComplex in all but the container; it is held as a list of cells so that a rule
can be applied to the few cells around its site and the result put back, instead of running a Boolean
over the whole building at every step (OCCT's general fuse costs grow with every cell it is given:
15 s for one merge at 173 cells, 0.1 s on the 9 cells around the site). Faces the local operation
does not touch keep their kernel identity, so they stay shared with the cells outside it.

Cells are addressed by semantic id: the id lives in each cell's dictionary under `id` and is the id
the graph grammar gives the node the cell stands for (axis A3).
"""
from dataclasses import dataclass


def pydict(topology):
    from topologicpy.Dictionary import Dictionary
    from topologicpy.Topology import Topology
    d = Topology.Dictionary(topology)
    return Dictionary.PythonDictionary(d) if d else {}


def set_pydict(topology, d):
    from topologicpy.Dictionary import Dictionary
    from topologicpy.Topology import Topology
    return Topology.SetDictionary(topology, Dictionary.ByPythonDictionary(dict(d)))


def key(topology):
    """Kernel identity: two wrappers of the same shape have the same key."""
    shape = getattr(topology, "shape", None)
    return hash(shape) if shape is not None else id(topology)


def bbox(topology):
    """(x0, y0, z0, x1, y1, z1). Not cached by kernel hash: the hash is an address, and the kernel
    reuses the addresses of freed shapes."""
    from topologicpy.Topology import Topology
    from topologicpy.Vertex import Vertex
    pts = [Vertex.Coordinates(v) for v in Topology.Vertices(topology)]
    return tuple(min(p[i] for p in pts) for i in range(3)) + tuple(max(p[i] for p in pts) for i in range(3))


def overlaps(a, b, tolerance=1e-4):
    return all(a[i] <= b[i + 3] + tolerance and a[i + 3] >= b[i] - tolerance for i in range(3))


def union(boxes):
    boxes = list(boxes)
    return tuple(min(b[i] for b in boxes) for i in range(3)) + tuple(max(b[i + 3] for b in boxes) for i in range(3))


@dataclass
class CellInfo:
    id: str
    cell: object
    box: tuple
    dictionary: dict


class ShapeState:
    def __init__(self, cells=(), boxes=None):
        self.all = list(cells)                   # every cell, labelled or not
        known = boxes or {}                      # id(cell) -> box, for cells carried over from a state
        self.boxes = {id(c): known.get(id(c)) or bbox(c) for c in self.all}
        self.cells = {}                          # id -> CellInfo
        self.unlabelled = []
        self.duplicates = {}                     # id -> number of cells carrying it
        self.reindex()

    def reindex(self):
        self.cells, self.unlabelled, self.duplicates = {}, [], {}
        for c in self.all:
            d = pydict(c)
            nid = d.get("id")
            info = CellInfo(nid, c, self.boxes[id(c)], d)
            if nid is None:
                self.unlabelled.append(info)
            elif nid in self.cells:
                self.duplicates[nid] = self.duplicates.get(nid, 1) + 1
            else:
                self.cells[nid] = info

    def __contains__(self, nid):
        return nid in self.cells

    def __len__(self):
        return len(self.all)

    def ids(self):
        return sorted(self.cells)

    def cell(self, nid):
        return self.cells[nid].cell

    def near(self, box, tolerance=1e-4):
        """The cells whose bounding boxes touch a box: the operands of a local operation."""
        return [c for c in self.all if overlaps(self.boxes[id(c)], box, tolerance)]

    def replace(self, old, new):
        """A new state: `old` cells taken out, `new` ones put in."""
        gone = {key(c) for c in old}
        keep = [c for c in self.all if key(c) not in gone]
        return ShapeState(keep + list(new), boxes={id(c): self.boxes[id(c)] for c in keep})

    def box(self, nid):
        return self.cells[nid].box

    @property
    def topology(self):
        """The whole shape as one Topologic Cluster (cells sharing faces), or None."""
        from topologicpy.Cluster import Cluster
        if not self.all:
            return None
        return Cluster.ByTopologies(self.all)

    # -- faces ------------------------------------------------------------
    def face_cells(self):
        """Every face, by kernel identity, with the ids of the cells it bounds."""
        from topologicpy.Topology import Topology
        out = {}
        for c in self.all:
            nid = pydict(c).get("id")
            for f in Topology.Faces(c) or []:
                k = key(f)
                if k not in out:
                    out[k] = (f, [])
                out[k][1].append(nid)
        return out

    def summary(self):
        faces = self.face_cells()
        return dict(cells=len(self.all), labelled=len(self.cells), unlabelled=len(self.unlabelled),
                    duplicates=dict(self.duplicates), faces=len(faces),
                    shared_faces=sum(1 for _, ids in faces.values() if len(ids) == 2),
                    overshared_faces=sum(1 for _, ids in faces.values() if len(ids) > 2))
