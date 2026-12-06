"""
M2: the shape rule packs on topologicpy.ShapeGrammar (brief, section 6).

The as-built derivation completes on the shape side; History() is non-empty for every application;
R_BAY yields bay cells and the cut faces between them. The shape side follows the graph derivation
cell for node. These tests need the OCC backend; the as-built shape derivation takes about 90 s and is
run once for the module.
"""
import os
from collections import Counter
from pathlib import Path

import pytest

from topogrammar.graph.derivation import Derivation
from topogrammar.graph.pack import Pack
from topogrammar.shape.rules import ShapeSpec

ROOT = Path(__file__).resolve().parents[1] / "examples"
occ = pytest.mark.skipif(os.environ.get("TOPOLOGICPY_CORE_BACKEND") != "pythonocc",
                         reason="needs the pythonocc-core / OCCT 8 backend")


@pytest.fixture(scope="module")
def pack():
    return Pack(ROOT / "narkomfin" / "graph")


@pytest.fixture(scope="module")
def graph(pack):
    d = Derivation(pack, params=pack.params("V1_as_built"), preset="V1_as_built")
    d.run(pack.strategies["as_built"])
    return d


@pytest.fixture(scope="module")
def shape(pack, graph):
    from topogrammar.shape.derivation import ShapeDerivation
    return ShapeDerivation(pack, graph.P).follow(graph)


# ---------------------------------------------------------------- the specs, without a kernel
def test_every_choice_has_a_shape_face(pack):
    """Consequences are supplied by provenance (P4); every rule an architect chooses has a shape face."""
    for r in pack.rules.values():
        spec = ShapeSpec(r.id, r.shape)
        assert spec.defined != r.auto, r.id


def test_bay_spec_instantiates(pack):
    from topogrammar.graph.patterns import Ns
    env = {**pack.env(pack.params()), "n": 22, "s": Ns({"level": 3})}
    inst = ShapeSpec("bay", pack.rules["bay"].shape).instantiate(env)
    assert inst["operation"] == "slice" and inst["target"] == ["s"]
    assert len(inst["output"]) == 21                      # 21 cutting planes
    assert len(inst["labels"]) == 22 and inst["labels"]["b0"][0] == pytest.approx(3.66 / 2)
    assert inst["faces"]["Symbol"] == "DV.WALL.PARTY"


def test_cell_spec_is_the_section_rule(pack):
    env = {**pack.env(pack.params()), "k": 3, "ci": 1}
    inst = ShapeSpec("cell", pack.rules["cell"].shape).instantiate(env)
    assert inst["target"] == ["b0", "b1", "b2"]
    assert inst["output"][0]["prism"]["profile"] == "section"
    assert inst["lhs"][1]["box"][2] == pytest.approx(1.80)   # the pierced band starts behind the corridor


# ---------------------------------------------------------------- the as-built derivation
@occ
def test_as_built_shape_derivation_completes(shape):
    s = shape.summary()
    assert s["problems"] == []
    assert s["unmatched"] == []
    assert s["last_check"]["nodes_without_cell"] == []
    assert s["last_check"]["cells_without_node"] == []
    assert s["state"]["unlabelled"] == 0 and s["state"]["duplicates"] == {}


@occ
def test_history_is_never_empty(shape):
    apps = [a for a in shape.applications if a.operation not in ("relabel", "none")]
    assert len(apps) == 90
    assert all(a.records > 0 for a in apps)
    assert all(a.application is not None for a in apps)


@occ
def test_bay_yields_bay_cells_and_cut_faces(shape):
    bays = [a for a in shape.applications if a.rule == "bay"]
    assert len(bays) == 6
    for a in bays:
        assert len(a.labels) == 22
        assert a.tool_faces == 21                          # one cut face per plane
        assert a.relations.get("modified", 0) > 0


@occ
def test_party_walls_carry_the_rules_dictionary(shape):
    """The cut faces of R_BAY take their dictionary from the rule, not from the storey (axis C3)."""
    from topogrammar.shape.state import pydict
    faces = shape.state.face_cells()
    party = [(f, ids) for f, ids in faces.values() if pydict(f).get("Symbol") == "DV.WALL.PARTY"]
    assert party and all(len(ids) == 2 for _, ids in party)
    assert all(pydict(f).get("access") == "none" for f, _ in party)


@occ
def test_cells_share_faces(shape):
    s = shape.state.summary()
    assert s["overshared_faces"] == 0
    assert s["shared_faces"] > 400


@occ
def test_dwellings_are_sections(shape, pack):
    from topologicpy.Cell import Cell
    d = pack.dimensions
    types = Counter(c.dictionary.get("type") for c in shape.state.cells.values())
    assert types["dwelling"] == 53 and types["corridor"] == 40 and types["stairwell"] == 17
    notch = d["corridor"] * d["storey"]
    assert Cell.Volume(shape.state.cell("K05_L1")) == pytest.approx((2 * d["storey"] * d["depth"] - notch) * d["bay"])
    assert Cell.Volume(shape.state.cell("F05_L3")) == pytest.approx((3 * d["storey"] * d["depth"] - notch) * d["bay"])


@occ
def test_facade_split_cuts_no_cell(shape):
    """The facade rule is an identity on the graph: it imprints faces and leaves the cells as they were."""
    before = [c for c in shape.checks if c["step"] < [a.step for a in shape.applications if a.rule == "facade"][0]][-1]
    after = next(c for c in shape.checks if c["step"] == [a.step for a in shape.applications if a.rule == "facade"][0])
    assert before["cells"] == after["cells"]
    from topogrammar.shape.state import pydict
    symbols = Counter(pydict(f).get("Symbol") for f, _ in shape.state.face_cells().values())
    assert symbols["EN.SPAND"] > 0 and symbols["EN.WIN.RIBBON"] > 0


@occ
def test_cells_carry_their_nodes(shape, graph):
    nodes = graph.state.nodes()
    for nid, info in shape.state.cells.items():
        assert info.dictionary["type"] == nodes[nid]["type"], nid
