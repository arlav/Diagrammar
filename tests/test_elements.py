"""
M1: the element dictionary as data (brief, section 6).

33 types load from the data file; every builder returns a single valid Cell; ports and parameters are
in the Cell's dictionary. The profile tests need no geometry kernel; the build tests need the OCC
backend.
"""
import os
from pathlib import Path

import pytest

from topogrammar.elements import geometry
from topogrammar.elements.dictionary import ElementDictionary, SchemaError

ROOT = Path(__file__).resolve().parents[1] / "examples" / "narkomfin" / "elements"
occ = pytest.mark.skipif(os.environ.get("TOPOLOGICPY_CORE_BACKEND") != "pythonocc",
                         reason="needs the pythonocc-core / OCCT 8 backend")


@pytest.fixture(scope="module")
def elements():
    return ElementDictionary(ROOT / "elements.yaml")


def test_33_types_load(elements):
    assert len(elements) == 33
    assert {elements.elements[s]["category"] for s in elements.symbols()} == set(elements.categories)


def test_same_alphabet_as_the_prototype(elements):
    import json
    proto = json.loads((ROOT / "prototype_elements.json").read_text())
    assert [e["symbol"] for e in proto["elements"]] == elements.symbols()
    for e in proto["elements"]:
        assert elements.elements[e["symbol"]]["ifc"] == e["ifc"]
        assert [p["name"] for p in elements.elements[e["symbol"]]["ports"]] == [p["name"] for p in e["ports"]]


def test_decisions_applied(elements):
    """PLAN section 11: the corridor is 1.80 deep; the K and F cells are sections, not cuboids."""
    assert elements.params("SP.CORRIDOR")["depth"] == 1.80
    assert geometry.section_kind(2, 0) == "L" and geometry.section_kind(3, 1) == "U"
    assert len(elements.resolve("SP.CELL.K")["profile"]) == 6          # L
    assert len(elements.resolve("SP.CELL.F")["profile"]) == 8          # U
    for s in elements.symbols():
        e = elements.elements[s]
        assert e.get("count") is None or isinstance(e["count"], int)


def test_counts_are_integers_or_explained(elements):
    for s in elements.symbols():
        e = elements.elements[s]
        assert isinstance(e.get("count"), int) or e.get("count_note"), s


def test_overrides_reach_the_geometry(elements):
    r = elements.resolve("SP.CELL.K", levels=4, corridor_level=1)
    assert geometry.section_kind(4, 1) == "Z"
    assert max(z for _, z in r["profile"]) == pytest.approx(4 * 2.8 - 0.3)
    with pytest.raises(KeyError):
        elements.params("SL.BAY", colour="red")


def test_schema_rejects_a_bad_file(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("elements:\n  - {symbol: X, name: x, category: C, ifc: IfcWall, params: {}, "
                   "geometry: {profile: blob, axis: w}, ports: [], where: '', grammar_role: '', count: -1}\n")
    with pytest.raises(SchemaError) as e:
        ElementDictionary(bad)
    assert "unknown profile" in str(e.value) and "axis" in str(e.value) and "count" in str(e.value)


def test_profiles_are_simple_polygons(elements):
    """Genus 0: every profile is one closed loop, with no repeated point."""
    for s in elements.symbols():
        prof = geometry.clean(elements.resolve(s)["profile"])
        assert len(prof) >= 3, s
        assert len(set(prof)) == len(prof), s
        assert abs(geometry.signed_area(prof)) > 1e-6, s


def test_section_family():
    d = dict(depth=9.9, corridor=1.8, storey=2.8)
    for levels, ci, kind in ((2, 0, "L"), (3, 1, "U"), (2, 1, "Gamma"), (4, 1, "Z"), (1, -1, "flat")):
        prof = geometry.section(levels, ci, **d)
        notch = d["corridor"] * d["storey"] if 0 <= ci < levels else 0.0
        assert abs(geometry.signed_area(prof)) == pytest.approx(levels * 2.8 * 9.9 - notch), kind
        assert geometry.section_kind(levels, ci) == kind


@occ
def test_every_builder_returns_one_valid_cell(elements):
    from topologicpy.Cell import Cell
    from topologicpy.Dictionary import Dictionary
    from topologicpy.Topology import Topology
    for s in elements.symbols():
        c = elements.build(s)
        assert Topology.IsInstance(c, "Cell"), s
        assert len(Topology.Cells(c)) == 1, s
        assert Cell.Volume(c) > 0, s
        d = Dictionary.PythonDictionary(Topology.Dictionary(c))
        assert d["Symbol"] == s and d["IfcClass"] == elements.elements[s]["ifc"]
        assert d["ports"] == [p["name"] for p in elements.elements[s]["ports"]]
        for p in d["ports"]:
            assert len(d[f"port_{p}"]) == 6
        for k in elements.elements[s]["params"]:
            assert f"p_{k}" in d


@occ
def test_cell_volumes_match_the_profiles(elements):
    from topologicpy.Cell import Cell
    for s in ("SL.BAY", "SP.CELL.K", "SP.CELL.F", "DV.WALL.CORE", "CI.FLIGHT"):
        r = elements.resolve(s)
        expected = abs(geometry.signed_area(r["profile"])) * (r["a1"] - r["a0"])
        assert Cell.Volume(elements.build(s)) == pytest.approx(expected, rel=1e-6), s
