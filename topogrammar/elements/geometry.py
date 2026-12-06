"""
geometry.py -- profiles and prisms
==================================
Every element of the dictionary, and every cell a shape rule makes, is a PRISM: a closed planar
profile extruded along one axis. Profiles are plain lists of (u, v) pairs, so they can be written,
compared and hashed without a geometry kernel; `prism_cell` turns one into a Topologic Cell.

    axis "z"   profile in (x, y), extruded from z = a0 to z = a1      plans: slabs, columns, spaces
    axis "y"   profile in (x, z), extruded from y = a0 to y = a1      walls running along x
    axis "x"   profile in (y, z), extruded from x = a0 to x = a1      sections, walls running along y

Profiles are genus 0: an opening is a notch cut from an edge, never a hole (brief, section 7).
"""
import math


# ---------------------------------------------------------------- profiles
def rect(u0, u1, v0, v1):
    u0, u1 = sorted((u0, u1))
    v0, v1 = sorted((v0, v1))
    return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]


def notched(u0, u1, v0, v1, notches):
    """A rectangle with notches cut up from its bottom edge, each (u0, u1, height). Still one simple
    polygon, so the solid stays genus 0."""
    pts = [(u0, v0)]
    for nu0, nu1, nh in sorted(notches):
        pts += [(nu0, v0), (nu0, v0 + nh), (nu1, v0 + nh), (nu1, v0)]
    return pts + [(u1, v0), (u1, v1), (u0, v1)]


def circle(r, segments=24):
    return [(r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments))
            for i in range(segments)]


def disc(r, a0, a1, segments=24):
    """A circular sector from angle a0 to a1 (degrees), closed by its chord."""
    a0, a1 = math.radians(a0), math.radians(a1)
    return [(r * math.cos(a0 + (a1 - a0) * i / segments), r * math.sin(a0 + (a1 - a0) * i / segments))
            for i in range(segments + 1)]


def arc(r_in, r_out, a0, a1, segments=24):
    """A ring sector: the outer arc out, the inner arc back."""
    outer = disc(r_out, a0, a1, segments)
    inner = disc(r_in, a0, a1, segments)[::-1]
    return outer + inner


def flight(run, rise, thickness):
    """A straight stair flight in section: rises over `run`, underside cut parallel to the pitch."""
    d = thickness * run / rise
    return [(0.0, 0.0), (run, rise), (run, rise - thickness), (d, 0.0)]


def bitten(length, depth, bite_from, bite_depth, segments=20):
    """A rectangle whose far edge has an elliptical bite between u = bite_from and u = length:
    the gallery slab of the condenser."""
    mid, half = (length + bite_from) / 2, (length - bite_from) / 2
    pts = [(0.0, 0.0), (length, 0.0), (length, depth)]
    for i in range(1, segments):
        u = length - i * (length - bite_from) / segments
        pts.append((u, depth - bite_depth * math.sqrt(max(0.0, 1 - ((u - mid) / half) ** 2))))
    return pts + [(bite_from, depth), (0.0, depth)]


def section(levels, corridor_level, depth, corridor, storey, slab=0.0):
    """(y, z) section of a dwelling `levels` storeys high whose level `corridor_level` (0-based from the
    bottom) is pierced by the common corridor: the bay rectangle minus the corridor notch.

        street at the bottom -> L       in the middle -> U (3 levels) or Z       at the top -> Gamma

    With `slab` = 0 the section runs floor to floor, which is how space cells share faces in the
    shape grammar; the element dictionary passes the slab thickness to get the clear volume.
    A corridor level outside 0..levels-1 means no street pierces the cell: the plain rectangle."""
    top = levels * storey - slab
    if not 0 <= corridor_level < levels:
        return rect(0.0, depth, 0.0, top)
    z0 = corridor_level * storey
    z1 = (corridor_level + 1) * storey - slab
    if levels == 1:                                        # a flat beside the street
        return rect(corridor, depth, 0.0, top)
    if corridor_level == 0:
        return [(corridor, 0.0), (depth, 0.0), (depth, top), (0.0, top), (0.0, z1), (corridor, z1)]
    if corridor_level == levels - 1:
        return [(0.0, 0.0), (depth, 0.0), (depth, top), (corridor, top), (corridor, z0), (0.0, z0)]
    return [(0.0, 0.0), (depth, 0.0), (depth, top), (0.0, top), (0.0, z1), (corridor, z1), (corridor, z0),
            (0.0, z0)]


def section_kind(levels, corridor_level):
    if levels < 2:
        return "flat"
    if corridor_level == 0:
        return "L"
    if corridor_level == levels - 1:
        return "Gamma"
    return "U" if levels == 3 else "Z"


def polygon(points):
    """A profile given point by point."""
    return [tuple(float(c) for c in p) for p in points]


PROFILES = dict(polygon=polygon, rect=rect, notched=notched, circle=circle, disc=disc, arc=arc, flight=flight, bitten=bitten,
                section=section)


# ---------------------------------------------------------------- to 3D
def lift(u, v, a, axis):
    """A profile point and a position along the axis, as (x, y, z)."""
    if axis == "z":
        return (u, v, a)
    if axis == "y":
        return (u, a, v)
    if axis == "x":
        return (a, u, v)
    raise ValueError(f"axis must be x, y or z, not {axis!r}")


def signed_area(profile):
    return 0.5 * sum(u0 * v1 - u1 * v0 for (u0, v0), (u1, v1) in zip(profile, profile[1:] + profile[:1]))


def clean(profile, tolerance=1e-9):
    """Drop repeated and collinear points: a kernel face must not have zero-length edges."""
    pts = []
    for p in profile:
        if not pts or math.dist(p, pts[-1]) > tolerance:
            pts.append(tuple(float(c) for c in p))
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= tolerance:
        pts.pop()
    out = []
    n = len(pts)
    for i, p in enumerate(pts):
        a, b = pts[i - 1], pts[(i + 1) % n]
        cross = (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0])
        if abs(cross) > tolerance:
            out.append(p)
    return out


def prism_cell(profile, axis, a0, a1, tolerance=0.0001):
    """The Topologic Cell of a prism: bottom, top and one quad per profile edge."""
    from topologicpy.Cell import Cell
    from topologicpy.Face import Face
    from topologicpy.Vertex import Vertex

    profile = clean(profile)
    if len(profile) < 3:
        raise ValueError("a prism needs a profile of at least three distinct, non-collinear points")
    a0, a1 = sorted((float(a0), float(a1)))
    if a1 - a0 <= tolerance:
        raise ValueError("a prism needs a positive extent along its axis")
    if signed_area(profile) < 0:
        profile = profile[::-1]
    n = len(profile)
    v = {}

    def vertex(i, a):
        key = (i, a)
        if key not in v:
            v[key] = Vertex.ByCoordinates(*lift(*profile[i], a, axis))
        return v[key]

    faces = [Face.ByVertices([vertex(i, a0) for i in range(n)][::-1], tolerance=tolerance),
             Face.ByVertices([vertex(i, a1) for i in range(n)], tolerance=tolerance)]
    for i in range(n):
        j = (i + 1) % n
        faces.append(Face.ByVertices([vertex(i, a0), vertex(j, a0), vertex(j, a1), vertex(i, a1)],
                                     tolerance=tolerance))
    cell = Cell.ByFaces(faces, tolerance=tolerance, silent=True)
    if cell is None:
        raise ValueError("the prism's faces do not close into a cell")
    return cell


def box_cell(x0, x1, y0, y1, z0, z1):
    return prism_cell(rect(x0, x1, y0, y1), "z", z0, z1)
