# SPDX-License-Identifier: MPL-2.0
"""Reference planes (PartDesign datum planes), to sketch on where there is no standard plane or flat face.

Each plane is attached to what it is built from, so it moves when they change: an offset plane to its plane or face
(FreeCAD's FlatFace mode puts a face's normal outward, so a positive offset from a face goes away from the part), a mid
plane between two (MidPlane mode; it bisects two planes that are not parallel), a plane through three corners
(ThreePointsPlane) and a plane normal to an edge at a corner on it (NormalToEdge). An angled plane and a plane parallel
to another through a corner are attached to their reference plane or face with the turn or distance worked out from
the edge or corner when they are made.
"""

import math

import FreeCAD as App
import Part

from . import documents, model, naming
from .patterns import resolve
from .registry import OpError, op

METHODS = ("offset", "angle", "mid", "three_points", "normal_to_edge", "parallel_through_point")


def _vertex(shape, p, label):
    best, best_d = None, model.PICK_TOLERANCE
    for i, v in enumerate(shape.Vertexes):
        d = v.Point.distanceToPoint(p)
        if d <= best_d:
            best, best_d = (f"Vertex{i + 1}", v.Point), d
    if best is None:
        raise OpError(f"No corner (vertex) within {model.PICK_TOLERANCE} mm of {model.vec(p)} ({label}). Use the start or end "
                      "point of an edge from get_geometry.")
    return best


def _attached(doc, pl, refs, mode, offset=None):
    pl.AttachmentSupport = refs
    pl.MapMode = mode
    pl.AttachmentOffset = offset or App.Placement()
    doc.recompute()


def _unused(m, **given):
    applies = {"distance": ("offset",), "angle": ("angle",), "edge": ("angle", "normal_to_edge"),
               "points": ("three_points", "normal_to_edge", "parallel_through_point"), "second": ("mid",),
               "reference": ("offset", "angle", "mid", "parallel_through_point"), "flip": ("offset", "angle")}
    for k, v in given.items():
        if v not in (None, False, []) and m not in applies[k]:
            raise OpError(f"{k} does not apply to method {m}.")


def _points(points, n, what):
    if not isinstance(points, list) or len(points) != n:
        raise OpError(f"{what} needs {'exactly three corner points' if n == 3 else 'one corner point'} in points.")
    return [model.point(p, f"points[{i}]") for i, p in enumerate(points)]


@op("create_plane", modifies=True)
def create_plane(kind, reference=None, distance=None, angle=None, edge=None, points=None, second=None, flip=False,
                 name=None, document=None):
    """A reference plane made by ``kind``, one of METHODS (see the module notes). The MCP tool calls it method."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    m = str(kind or "").strip().lower()
    if m not in METHODS:
        raise OpError(f"Unknown method '{kind}'. Use {', '.join(METHODS)}.")
    _unused(m, distance=distance, angle=angle, edge=edge, points=points, second=second, reference=reference, flip=flip)
    b = model.body(doc)
    shape = model.solid(b)

    def need_shape():
        if shape is None:
            raise OpError(f"{b.Label} has no solid yet, so it has no corners or edges.")
        return shape

    pl = b.newObject("PartDesign::Plane", "DatumPlane")
    refs_used = []
    if m == "offset":
        d = model.number(distance, "distance", positive=True)
        ref, about, _ = resolve(doc, b, reference, "plane", "reference")
        _attached(doc, pl, [ref], "FlatFace", App.Placement(App.Vector(0, 0, -d if flip else d), App.Rotation()))
        what, fallback = f"{naming.length(d)} from {about}{' (flipped)' if flip else ''}", f"Offset Plane {naming.length(d)}"
        refs_used = [about]
    elif m == "angle":
        a = model.number(angle, "angle", positive=True)
        if a >= 180:
            raise OpError("angle must be between 0 and 180 degrees (use flip to turn the other way).")
        ref, about, _ = resolve(doc, b, reference, "plane", "reference")
        e_name, e = model.edge_at(need_shape(), model.point(edge, "edge"), "edge")
        if not isinstance(e.Curve, Part.Line):
            raise OpError("The edge is not straight; a plane can only turn about a straight edge.")
        _attached(doc, pl, [ref], "FlatFace")
        base = pl.Placement
        normal = base.Rotation.multVec(App.Vector(0, 0, 1))
        direction = e.Curve.Direction
        if abs(direction.dot(normal)) > 1e-6:
            raise OpError("The edge must be parallel to the reference: the plane turns about it, starting from the reference's direction.")
        through = e.Curve.value(e.Curve.parameter(base.Base))   # the point of the edge's line nearest the plane's origin
        turn = App.Rotation(direction, -a if flip else a)
        target = App.Placement(through, turn.multiply(base.Rotation))
        pl.AttachmentOffset = base.inverse().multiply(target)
        doc.recompute()
        what, fallback = f"{naming.angle(a)} from {about} about the edge through {model.vec(model.point(edge))}{' (flipped)' if flip else ''}", f"Angle Plane {naming.angle(a)}"
        refs_used = [about, f"edge {e_name}"]
    elif m == "mid":
        r1, about1, _ = resolve(doc, b, reference, "plane", "reference")
        r2, about2, _ = resolve(doc, b, second, "plane", "second")
        if about1 == about2:
            raise OpError("reference and second are the same; a mid plane needs two different planes or faces.")
        _attached(doc, pl, [r1, r2], "MidPlane")
        what, fallback = f"midway between {about1} and {about2}", "Mid Plane"
        refs_used = [about1, about2]
    elif m == "three_points":
        ps = _points(points, 3, "three_points")
        vs = [_vertex(need_shape(), p, f"points[{i}]") for i, p in enumerate(ps)]
        if len({v[0] for v in vs}) < 3:
            raise OpError("The three points must be three different corners.")
        if (vs[1][1] - vs[0][1]).cross(vs[2][1] - vs[0][1]).Length < 1e-6:
            raise OpError("The three corners are in a line, so they do not set a plane.")
        _attached(doc, pl, [(b.Tip, v[0]) for v in vs], "ThreePointsPlane")
        what, fallback = "through the corners " + ", ".join(str(model.vec(v[1])) for v in vs), "Plane Through 3 Points"
        refs_used = [v[0] for v in vs]
    elif m == "normal_to_edge":
        (p,) = _points(points, 1, "normal_to_edge")
        e_name, e = model.edge_at(need_shape(), model.point(edge, "edge"), "edge")
        v_name, v = _vertex(shape, p, "points[0]")
        if e.distToShape(Part.Vertex(v))[0] > 1e-6:
            raise OpError(f"The corner {model.vec(v)} is not on the edge. Use one of the edge's end points (its start or end in get_geometry).")
        _attached(doc, pl, [(b.Tip, e_name), (b.Tip, v_name)], "NormalToEdge")
        what, fallback = f"normal to the edge through {model.vec(model.point(edge))} at the corner {model.vec(v)}", "Plane Normal to Edge"
        refs_used = [f"edge {e_name}", v_name]
    else:   # parallel_through_point
        (p,) = _points(points, 1, "parallel_through_point")
        ref, about, _ = resolve(doc, b, reference, "plane", "reference")
        v_name, v = _vertex(need_shape(), p, "points[0]")
        _attached(doc, pl, [ref], "FlatFace")
        normal = pl.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        _attached(doc, pl, [ref], "FlatFace", App.Placement(App.Vector(0, 0, (v - pl.Placement.Base).dot(normal)), App.Rotation()))
        what, fallback = f"parallel to {about} through the corner {model.vec(v)}", "Parallel Plane"
        refs_used = [about, v_name]

    if "Invalid" in pl.State:
        raise OpError(f"FreeCAD could not make the plane: {pl.getStatusString()}", "feature_error")
    label = naming.apply(doc, pl, wanted, fallback)
    g = pl.Placement
    return {"plane": label, "method": m, "description": what, "references": refs_used,
            "normal": model.vec(g.Rotation.multVec(App.Vector(0, 0, 1))), "point_on_plane": model.vec(g.Base),
            "x_axis": model.vec(g.Rotation.multVec(App.Vector(1, 0, 0))), "flip": bool(flip)}


def settings(pl):
    g = pl.Placement
    return {"map_mode": pl.MapMode, "normal": model.vec(g.Rotation.multVec(App.Vector(0, 0, 1))),
            "point_on_plane": model.vec(g.Base)}
