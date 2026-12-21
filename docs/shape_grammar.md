# P2: the element dictionary and the shape grammar

Status: M1 and M2 done, 2026-10-16 (committed `f38c833`). Branch `variants`. Next: M3, see `docs/PLAN.md` §15.

P2 asked for two things (PLAN section 8): the 33 element types load from data and each builder returns
one valid Cell (M1); the shape rule packs run on `topologicpy.ShapeGrammar`, the as-built derivation
completes, `History()` is non-empty for every application, and R_BAY yields bay cells and generated cut
faces (M2). Both hold. This note records how they were built, what they show, and what they found.

## 1. M1: elements as data

`examples/narkomfin/elements/elements.yaml` holds the dictionary: constants, then one entry per element
with its parameters, its geometry as a prism (a profile extruded along an axis), its ports, its count
and its role in the grammar. Values are literals or `=expr` over the constants and the element's own
parameters, so `build("SP.CELL.K", levels=4, corridor_level=1)` is a Z section without new code.

| Module | Does |
|---|---|
| `topogrammar/elements/geometry.py` | Profiles as plain point lists (`rect`, `notched`, `circle`, `disc`, `arc`, `flight`, `bitten`, `section`, `polygon`) and `prism_cell`, the one place a profile becomes a Topologic Cell |
| `topogrammar/elements/dictionary.py` | `ElementDictionary`: load, validate, `resolve` (values computed), `dictionary` (the keys written on the cell), `build` (the Cell) |

A built Cell carries `Symbol`, `Name`, `Category`, `IfcClass`, every parameter as `p_<name>`, the
descriptive attributes, `ports` (the names) and `port_<name>` = `[x, y, z, dx, dy, dz]`.

Corrections from the prototype, as decided in PLAN section 11: `SP.CORRIDOR` is 1.80 deep; `SP.CELL.K`
and `SP.CELL.F` are built by the section rule from `(levels, corridor_level)` (an L and a U, not
cuboids, finding 6), with their entrance ports moved onto the corridor face; counts are integers or
null with a `count_note` (finding 8). The section rule lives in the library
(`geometry.section`) and is the same function the shape grammar's cell rule uses.

## 2. M2: the shape face of each production

### The model

The shape grammar rewrites space cells with shared faces (brief, section 4). Storeys run floor to
floor and bays wall line to wall line, so that a storey and the one above share a face, and so do two
bays; walls and slabs are realised from those faces later (M6). Every cell carries the semantic id of
the graph node it stands for (axis A3), so the two sides of a derivation can be compared cell for node.

### Rules

Every production in a pack's `rules.yaml` now has a `shape:` block next to its graph left- and
right-hand sides. The schema is documented in `topogrammar/shape/rules.py`; in short:

```yaml
- id: bay
  ...
  shape:
    operation: slice                 # slice | impose | merge | imprint | axiom | relabel
    target: [s]                      # the LHS variables whose cells are rewritten
    lhs: {box: [0, "=n * D.bay", 0, "=D.depth", 0, "=D.storey"]}
    output:
      - {plane: x, at: "=i * D.bay", for: "i in range(1, n)"}
    faces: {rel: party, access: none, Symbol: DV.WALL.PARTY}
    labels:
      b[i]: {at: ["=(i + 0.5) * D.bay", "=D.depth / 2", "=D.storey / 2"], for: "i in range(n)"}
```

The `lhs` is what the target must look like in the rule's frame; the `output` is the right-hand side,
or the tool of a Boolean; `labels` are markers in the right-hand side (Stiny's labelled points): the
result cell holding a marker takes the id of the graph node the variable names after the rewrite.
`faces` is the dictionary the faces made by the tool carry, which is how the rule, not the storey,
says what a cut face is (axis C3).

| Kind | Narkomfin rules |
|---|---|
| axiom | `axiom_block`, `axiom_condenser` |
| slice | `lift`, `stack`, `bay`, `street`, `stack_condenser`, `gallery` |
| impose | `cell` (the stacked bands become one cell of the section `(k, ci)`), `merge`, `merge_more` |
| merge (attach) | `penthouse`, `core_condenser`, `bridge` |
| imprint | `facade`, `facade_condenser`: faces are split, no cell is cut |
| relabel | `core`, `end_unit`, `roof`: labels only |

The nine `auto` rules (consequences) have no shape face: they are the adjacencies that provenance
supplies on the shape side (a shared face is an edge), which is what P4 will use. The Unité pack has
shape faces for the three rules it changes or adds: `street` (two cuts, the corridor in the middle),
`cell_up` and `cell_down`.

### Following the graph

`topogrammar/shape/derivation.py`: `ShapeDerivation(pack, P).follow(graph_derivation)`. For every site
of every step on the graph derivation's path, the rule's shape block is instantiated with the site's
parameters and the matched nodes as the graph saw them, and applied as a `ShapeGrammar` rule. To make
that possible the graph side now records, per site, the matched nodes' attributes and each variable's
node id after the rewrite (`Step.results`).

Three decisions in the driver:

1. **The match is orientation-preserving.** Once the graph has chosen the site, the transformation is
   the translation that takes the rule's frame to the low corner of the target. A box is similar to
   itself under rotations that would carry the labels to the wrong cells.
2. **The match is checked, cell for cell.** The target must be the rule's LHS placed at the frame:
   same box and same volume, cell by cell. ShapeGrammar's matcher is not used for this (finding S1).
3. **Rules apply locally.** A rule is applied to the cells whose boxes touch the target or the placed
   tool, and the result is put back. Faces the operation does not touch keep their kernel identity,
   so they stay shared with the cells outside it. Applied to the whole building instead, one merge
   cost 15 s at 173 cells; locally it costs about 0.1 s in the kernel (finding S3).

## 3. Results

As built, Narkomfin (`tests/test_shape.py`):

| | |
|---|---|
| Graph steps followed | 19 |
| Applications | 142, of which 90 are ShapeGrammar applications and 52 relabels |
| Empty `History()` | none |
| LHS not matched | none |
| Cells | 136, all labelled, no duplicates: the 137 nodes of the composed graph less the interface node |
| Cells without node / nodes without cell | none / none |
| Faces / shared by two cells / by more | 1038 / 419 / 0 |
| R_BAY | 6 applications, each 22 bay cells and 21 cut faces |
| Party walls | 168 shared faces with `Symbol = DV.WALL.PARTY`, `access = none`, from the rule |
| K cell / F cell | L section, 184.46 m³ / U section, 285.92 m³: exactly the section area times the bay |
| Facade split | no cell cut; 264 spandrel faces and 264 ribbon faces imprinted |
| Time | about 87 s, of which about 30 s is OCCT's Boolean and about 8 s TopologicPy's lineage capture |

The Unité derivation completes the same way: 134 cells, every one standing for a node, in about 190 s.

**Shape against graph, as a preview of P4.** Reading adjacency from the shared faces of the final
shape and comparing it with the graph's edges: 228 of the 242 graph edges have a shared face. The 14
that do not are worth knowing now:

| Graph edges with no shared face | Why |
|---|---|
| 10 `core_door` from a stairwell to an end unit two bays away | The lobby door rule reaches two bays (finding 10 in PLAN); the shape has a dwelling between them. The as-built plan must have a passage the grammar does not model |
| `S6_02` - `PH_02`, `stair` | The penthouse (0.18 to 0.55 of the block's length, from the prototype) does not touch the core it is reached from |
| `GALLERY` - `CBS2`, `core_door` | The gallery sits on the south 7.52 m of the hall; the core is on the north face, across the void |
| two edges of the interface node | It has no cell, by design |

And 76 shared faces have no graph edge: mostly the ground under the first floor and corridors under
end units, adjacencies the graph does not record because they carry no access. P4 decides which of
these the provenance-driven graph keeps.

## 4. Findings

| # | Finding | Handling |
|---|---|---|
| S1 | **`Topology.IsSimilar` gives false negatives.** It builds its frames from each face's "third vertex", so the answer depends on how the kernel ordered a face's vertices: the MASS cell cut from the block, an 80.52 × 9.90 × 16.80 box, is reported as not similar to an 80.52 × 9.90 × 16.80 box. Same family as the prototype's `Graph.IsIsomorphic` false negatives | The driver checks the match itself (box and volume, cell for cell, under the orientation-preserving translation). For Wassim |
| S2 | **`Topology.Merge` returns None when its first operand is a Cluster of cells**, which is what a local operation passes. `Impose` on the same operands works | Attach rules (`merge`) run as Impose: where volumes do not overlap the two are the same operation. For Wassim |
| S3 | **The general fuse costs grow with every cell it is given**: one Impose at 173 cells took 15 s in `BOPAlgo_Algo_Perform`, and every whole-building operation returns about 3000 history records, mostly `unchanged` | Local operations. Even so, about 0.46 s per Boolean remains, and lineage capture adds about 25 % on top |
| S4 | **A kernel shape's hash is its address**, and freed shapes give their addresses to new ones. A cache keyed by it handed new cells the boxes of dead ones, and the Unité derivation silently lost 21 cells | Boxes are held by the state, per live cell. Nothing that outlives an operation is keyed by kernel hash, which is the brief's rule for `NodeId` too |
| S5 | **An imprint reports every cell it touches as `modified`**, although no cell is cut: the facade split, which the brief lists as the UNCHANGED case | For the M3 classifier: a cell whose volume is unchanged and whose only changes are split boundary faces is UNCHANGED at the cell level |
| S6 | **A face keeps the dictionary of the rule that made it after a later rule divides it.** The party walls cut by R_BAY are later divided by the street; the part between two corridor segments is still `party`, while the graph calls that relation `corridor` (open) | A policy question for M3: the street rule should restate the faces it divides within the corridor (C3 on MODIFIED faces) |
| S7 | **The cut face is `unchanged` from the tool**, not `generated` from the cell, when the tool face fits the cut exactly (a plane bounded to the target), and `modified` from the tool when it does not (the M0 probe) | Both are the tool role, which is what the driver uses to find them; for the M3 classifier and question 4 for Wassim |

## 5. Not done in P2

- The viewer still draws the interpreter's prisms. The scene contract does not change when the cells
  come from the shape side, but at about 0.5 s per application the shape side is too slow to follow
  every click; it wants the local operation cheaper first (S3), or a background follower.
- The ledger with the six relations and the dictionary policy engine is M3. P2 counts the relations
  per application and lets the rule's tool carry the face dictionary; it does not classify.
- Graph from provenance (D3) is M4. The preview above is a comparison, not the rewrite.
