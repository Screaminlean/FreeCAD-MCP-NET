# SPDX-License-Identifier: MPL-2.0
"""Sketches: make them on a plane or a flat face, draw dimensioned shapes in them, and check how well defined they are.

``draw_shapes`` with ``constrain`` (the default) leaves what it draws fully defined: each new point is dimensioned from
the sketch origin (DistanceX and DistanceY), a point that lands on one already in the sketch is made coincident with it
instead, and sizes are dimensioned (a circle's diameter, a rectangle's width and height, an arc's radius or sweep). A
call whose constraints would conflict draws nothing: the whole call is undone.
"""

import math

import FreeCAD as App
import Part
import Sketcher

from . import documents, model, naming
from .registry import OpError, op

# Sketch planes. FreeCAD's front view looks along +Y, so Front is the XZ plane, Top the XY plane and Right the YZ plane.
_PLANES = {"xy": "XY_Plane", "top": "XY_Plane", "xz": "XZ_Plane", "front": "XZ_Plane", "yz": "YZ_Plane", "right": "YZ_Plane"}
MAX_SHAPES = 2000   # per draw_shapes call: dxf_to_sketch draws a whole drawing in one call, so it is undone as one
ROOT = (-1, 1)   # the sketch origin, as a constraint reference
H_AXIS, V_AXIS = -1, -2   # the sketch's own horizontal and vertical axes, as geometry indices


def _orientation(s):
    pl = s.getGlobalPlacement()
    r = pl.Rotation
    return {"origin": model.vec(pl.Base), "x_axis": model.vec(r.multVec(App.Vector(1, 0, 0))),
            "y_axis": model.vec(r.multVec(App.Vector(0, 1, 0))), "normal": model.vec(r.multVec(App.Vector(0, 0, 1)))}


def _new_sketch(doc, b, name):
    s = b.newObject("Sketcher::SketchObject", "Sketch")
    naming.apply(doc, s, name, None)
    return s


@op("create_sketch", modifies=True)
def create_sketch(plane="XY", name=None, document=None):
    """A new sketch on a plane of the body's origin, XY (Top), XZ (Front) or YZ (Right), or on a reference plane made
    with create_plane, by its name."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    key = plane.strip().lower().removesuffix(" plane").replace("_", "") if isinstance(plane, str) else None
    datums = [o for o in doc.Objects if o.TypeId == "PartDesign::Plane"]
    datum = model.by_name(datums, plane.strip()) if isinstance(plane, str) and key not in _PLANES else None
    if key not in _PLANES and datum is None:
        planes = ", ".join(d.Label for d in datums)
        raise OpError(f"Unknown plane '{plane}'. Use XY (Top), XZ (Front) or YZ (Right)"
                      + (f", or a reference plane: {planes}." if planes else ", or make a reference plane with create_plane."))
    if datum is not None:
        b = datum.getParentGeoFeatureGroup()
        support, shown = datum, datum.Label
    else:
        role = _PLANES[key]
        b = model.body(doc, create=True)
        support = next((f for f in b.Origin.OriginFeatures if getattr(f, "Role", None) == role), None)
        if support is None:
            raise OpError(f"The body has no {role}.")
        shown = role.replace("_Plane", "")
    s = _new_sketch(doc, b, wanted)
    s.AttachmentSupport = [(support, "")]
    s.MapMode = "FlatFace"
    doc.recompute()
    return {"sketch": s.Label, "body": b.Label, "plane": shown, "orientation": _orientation(s)}


@op("create_sketch_on_face", modifies=True)
def create_sketch_on_face(point, name=None, document=None):
    """A new sketch on the flat face of the body that ``point`` [x, y, z] lies on."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    p = model.point(point)
    b = model.body(doc)
    shape = model.solid(b)
    if shape is None:
        raise OpError(f"{b.Label} has no solid yet to sketch on. Use create_sketch on a plane.")
    face_name, face = model.face_at(shape, p)
    if not isinstance(face.Surface, Part.Plane):
        raise OpError(f"The face at {model.vec(p)} is not flat ({type(face.Surface).__name__}). Sketches need a flat face.")
    s = _new_sketch(doc, b, wanted)
    s.AttachmentSupport = [(b.Tip, face_name)]
    s.MapMode = "FlatFace"
    doc.recompute()
    return {"sketch": s.Label, "body": b.Label, "face": f"{b.Tip.Label}.{face_name}", "orientation": _orientation(s),
            "note": "Draw in sketch coordinates: a sketch point (x, y) is at origin + x * x_axis + y * y_axis."}


class _Points:
    """The points in the sketch, so a shape that starts where another ends is joined to it instead of dimensioned twice."""

    def __init__(self, s):
        self.s = s
        self.known = {(0.0, 0.0): ROOT}
        for g in range(len(s.Geometry)):
            for pos in (1, 2, 3):
                try:
                    p = s.getPoint(g, pos)
                except Exception:
                    continue
                self.known.setdefault(self.key(p.x, p.y), (g, pos))

    JOIN = 1e-5   # mm: points closer than this are the same point (arc ends computed from angles differ by rounding)

    @staticmethod
    def key(x, y):
        return (round(x, 6) + 0.0, round(y, 6) + 0.0)

    def find(self, x, y):
        """The known point at (x, y), allowing for rounding, or None."""
        k = self.key(x, y)
        if k in self.known:
            return k
        return next((q for q in self.known if abs(q[0] - x) <= self.JOIN and abs(q[1] - y) <= self.JOIN), None)

    def has(self, x, y):
        return self.find(x, y) is not None

    def note(self, g, pos, x, y):
        if self.find(x, y) is None:
            self.known[self.key(x, y)] = (g, pos)

    def tie(self, g, pos, x, y, out):
        """Joins the point to a known one, or dimensions it from the origin and remembers it. A point on the sketch's
        own X or Y axis is held on that axis instead of getting a dimension of 0."""
        k = self.find(x, y)
        if k is not None:
            out.append(Sketcher.Constraint("Coincident", *self.known[k], g, pos))
            return
        k = self.key(x, y)
        self.known[k] = (g, pos)
        if abs(x) < 1e-9:
            out.append(Sketcher.Constraint("PointOnObject", g, pos, V_AXIS))
        else:
            out.append(Sketcher.Constraint("DistanceX", *ROOT, g, pos, x))
        if abs(y) < 1e-9:
            out.append(Sketcher.Constraint("PointOnObject", g, pos, H_AXIS))
        else:
            out.append(Sketcher.Constraint("DistanceY", *ROOT, g, pos, y))


def _v(x, y):
    return App.Vector(x, y, 0)


def _f(shape, key, default=None, positive=False):
    if key not in shape:
        if default is None:
            raise OpError(f"{shape.get('type')} needs {key}")
        return default
    return model.number(shape[key], key, positive)


def _line(s, pts, sh, constrain, out, construction=False):
    x1, y1, x2, y2 = (_f(sh, k) for k in ("x1", "y1", "x2", "y2"))
    if math.hypot(x2 - x1, y2 - y1) < 1e-6:
        raise OpError("A line needs two different points.")
    g = s.addGeometry(Part.LineSegment(_v(x1, y1), _v(x2, y2)), construction)
    if constrain:
        pts.tie(g, 1, x1, y1, out)
        pts.tie(g, 2, x2, y2, out)
    else:
        pts.note(g, 1, x1, y1)
        pts.note(g, 2, x2, y2)


def _point(s, pts, sh, constrain, out):
    x, y = _f(sh, "x"), _f(sh, "y")
    g = s.addGeometry(Part.Point(_v(x, y)))
    if constrain:
        pts.tie(g, 1, x, y, out)
    else:
        pts.note(g, 1, x, y)


def _circle(s, pts, sh, constrain, out):
    x, y, r = _f(sh, "x", 0.0), _f(sh, "y", 0.0), _f(sh, "radius", positive=True)
    g = s.addGeometry(Part.Circle(_v(x, y), App.Vector(0, 0, 1), r), False)
    if constrain:
        pts.tie(g, 3, x, y, out)
        out.append(Sketcher.Constraint("Diameter", g, 2 * r))
    else:
        pts.note(g, 3, x, y)


def _rectangle(s, pts, sh, constrain, out):
    x1, y1, x2, y2 = (_f(sh, k) for k in ("x1", "y1", "x2", "y2"))
    if abs(x2 - x1) < 1e-6 or abs(y2 - y1) < 1e-6:
        raise OpError("A rectangle needs a width and a height.")
    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    g = [s.addGeometry(Part.LineSegment(_v(*corners[i]), _v(*corners[(i + 1) % 4])), False) for i in range(4)]
    # the outline holds together even unconstrained: corners joined, sides horizontal and vertical
    for i in range(4):
        out.append(Sketcher.Constraint("Coincident", g[i], 2, g[(i + 1) % 4], 1))
    out += [Sketcher.Constraint("Horizontal", g[0]), Sketcher.Constraint("Horizontal", g[2]),
            Sketcher.Constraint("Vertical", g[1]), Sketcher.Constraint("Vertical", g[3])]
    if constrain:
        pts.tie(g[0], 1, x1, y1, out)
        out.append(Sketcher.Constraint("DistanceX", g[0], 1, g[0], 2, x2 - x1))
        out.append(Sketcher.Constraint("DistanceY", g[1], 1, g[1], 2, y2 - y1))
    else:
        pts.note(g[0], 1, x1, y1)
    for i in (1, 2, 3):
        pts.note(g[i], 1, *corners[i])


def _arc(s, pts, sh, constrain, out):
    cx, cy, r = _f(sh, "cx", 0.0), _f(sh, "cy", 0.0), _f(sh, "radius", positive=True)
    a0, a1 = math.radians(_f(sh, "start_angle", 0.0)), math.radians(_f(sh, "end_angle", 90.0))
    while a1 <= a0:
        a1 += 2 * math.pi
    if a1 - a0 >= 2 * math.pi - 1e-9:
        raise OpError("An arc must turn less than 360 degrees; draw a circle instead.")
    g = s.addGeometry(Part.ArcOfCircle(Part.Circle(_v(cx, cy), App.Vector(0, 0, 1), r), a0, a1), False)
    start = (cx + r * math.cos(a0), cy + r * math.sin(a0))
    end = (cx + r * math.cos(a1), cy + r * math.sin(a1))
    if not constrain:
        pts.note(g, 1, *start)
        pts.note(g, 2, *end)
        pts.note(g, 3, cx, cy)
        return
    # An arc has five degrees of freedom: centre (2), radius, start and end angle.
    on_start, on_end = pts.has(*start), pts.has(*end)
    if on_start and on_end:              # both ends join existing points (2 + 2); one centre coordinate fixes the rest
        pts.tie(g, 1, *start, out)
        pts.tie(g, 2, *end, out)
        # The centre lies on the chord's perpendicular bisector. Dimension the centre along whichever axis is closer to
        # that bisector: a radius would be degenerate for a half circle, where the chord is the diameter.
        bx, by = -(end[1] - start[1]), end[0] - start[0]
        if abs(bx) >= abs(by):
            out.append(Sketcher.Constraint("DistanceX", *ROOT, g, 3, cx))
        else:
            out.append(Sketcher.Constraint("DistanceY", *ROOT, g, 3, cy))
    elif on_start or on_end:             # one end joins (2), the centre is placed (2), the sweep sets the other end
        pos, at, other_pos, other = (1, start, 2, end) if on_start else (2, end, 1, start)
        pts.tie(g, pos, *at, out)
        pts.tie(g, 3, cx, cy, out)
        out.append(Sketcher.Constraint("Angle", g, a1 - a0))
        pts.note(g, other_pos, *other)
    else:                                # centre (2) and start (2) placed, the sweep sets the end
        pts.tie(g, 3, cx, cy, out)
        pts.tie(g, 1, *start, out)
        out.append(Sketcher.Constraint("Angle", g, a1 - a0))
        pts.note(g, 2, *end)


def _tangent_chain(s, ring, out):
    """Joins a closed ring of (geometry, kind) end to end: lines meeting lines share a corner, anything meeting an arc is
    tangent to it there. Each item runs from its start (1) to its end (2)."""
    for i, (g, kind) in enumerate(ring):
        h, other = ring[(i + 1) % len(ring)]
        smooth = kind == "arc" or other == "arc"
        out.append(Sketcher.Constraint("Tangent" if smooth else "Coincident", g, 2, h, 1))


def _polygon(s, pts, sh, constrain, out):
    cx, cy, r = _f(sh, "cx", 0.0), _f(sh, "cy", 0.0), _f(sh, "radius", positive=True)
    if "sides" not in sh:
        raise OpError("polygon needs sides")
    n = model.number(sh["sides"], "sides")
    if n != int(n) or not 3 <= n <= 100:
        raise OpError("sides must be a whole number from 3 to 100.")
    n = int(n)
    a0 = math.radians(_f(sh, "angle", 0.0))
    corners = [(cx + r * math.cos(a0 + 2 * math.pi * i / n), cy + r * math.sin(a0 + 2 * math.pi * i / n)) for i in range(n)]
    sides = [s.addGeometry(Part.LineSegment(_v(*corners[i]), _v(*corners[(i + 1) % n])), False) for i in range(n)]
    ring = s.addGeometry(Part.Circle(_v(cx, cy), App.Vector(0, 0, 1), r), True)
    # the outline holds together even unconstrained: a regular polygon in its construction circle
    for i in range(n):
        out.append(Sketcher.Constraint("Coincident", sides[i], 2, sides[(i + 1) % n], 1))
        out.append(Sketcher.Constraint("PointOnObject", sides[i], 1, ring))
    out += [Sketcher.Constraint("Equal", sides[0], sides[i]) for i in range(1, n)]
    if constrain:
        pts.tie(ring, 3, cx, cy, out)
        out.append(Sketcher.Constraint("Diameter", ring, 2 * r))
        # the turn: a side lying level or upright is held so; otherwise the first side's angle is dimensioned
        for i in range(n):
            (x1, y1), (x2, y2) = corners[i], corners[(i + 1) % n]
            if abs(y2 - y1) < 1e-9:
                out.append(Sketcher.Constraint("Horizontal", sides[i]))
                break
            if abs(x2 - x1) < 1e-9:
                out.append(Sketcher.Constraint("Vertical", sides[i]))
                break
        else:
            (x1, y1), (x2, y2) = corners[0], corners[1]
            out.append(Sketcher.Constraint("Angle", sides[0], math.atan2(y2 - y1, x2 - x1)))
    else:
        pts.note(ring, 3, cx, cy)
    for i in range(n):
        pts.note(sides[i], 1, *corners[i])


def _slot(s, pts, sh, constrain, out):
    cx, cy = _f(sh, "cx", 0.0), _f(sh, "cy", 0.0)
    pitch, r = _f(sh, "pitch", positive=True), _f(sh, "radius", positive=True)
    orientation = str(sh.get("orientation", "horizontal")).strip().lower()
    if orientation not in ("horizontal", "vertical"):
        raise OpError("orientation must be horizontal or vertical (or give angle instead).")
    a = math.radians(_f(sh, "angle", 90.0 if orientation == "vertical" else 0.0))
    ux, uy, nx, ny = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
    c1 = (cx - ux * pitch / 2, cy - uy * pitch / 2)
    c2 = (cx + ux * pitch / 2, cy + uy * pitch / 2)
    at = lambda c, sign: (c[0] + sign * nx * r, c[1] + sign * ny * r)
    end2 = s.addGeometry(Part.ArcOfCircle(Part.Circle(_v(*c2), App.Vector(0, 0, 1), r), a - math.pi / 2, a + math.pi / 2), False)
    side1 = s.addGeometry(Part.LineSegment(_v(*at(c2, 1)), _v(*at(c1, 1))), False)
    end1 = s.addGeometry(Part.ArcOfCircle(Part.Circle(_v(*c1), App.Vector(0, 0, 1), r), a + math.pi / 2, a + 3 * math.pi / 2), False)
    side2 = s.addGeometry(Part.LineSegment(_v(*at(c1, -1)), _v(*at(c2, -1))), False)
    _tangent_chain(s, [(end2, "arc"), (side1, "line"), (end1, "arc"), (side2, "line")], out)
    out.append(Sketcher.Constraint("Equal", end1, end2))
    level = abs(uy) < 1e-9
    upright = abs(ux) < 1e-9
    if constrain:
        if pts.has(cx, cy):          # centred on a point already there, such as the origin: held symmetric about it
            out.append(Sketcher.Constraint("Symmetric", end1, 3, end2, 3, *pts.known[pts.find(cx, cy)]))
        else:
            pts.tie(end1, 3, *c1, out)
        out.append(Sketcher.Constraint("Radius", end1, r))
        out.append(Sketcher.Constraint("Distance", end1, 3, end2, 3, pitch))
        if level:
            out.append(Sketcher.Constraint("Horizontal", side1))
        elif upright:
            out.append(Sketcher.Constraint("Vertical", side1))
        else:
            out.append(Sketcher.Constraint("Angle", side2, a))
    else:
        pts.note(end1, 3, *c1)
    pts.note(end2, 3, *c2)
    for g, (p, q) in ((side1, (at(c2, 1), at(c1, 1))), (side2, (at(c1, -1), at(c2, -1)))):
        pts.note(g, 1, *p)
        pts.note(g, 2, *q)


def _rounded_rectangle(s, pts, sh, constrain, out):
    x1, y1, x2, y2 = (_f(sh, k) for k in ("x1", "y1", "x2", "y2"))
    x1, x2 = sorted((x1, x2))
    y1, y2 = sorted((y1, y2))
    w, h = x2 - x1, y2 - y1
    if w < 1e-6 or h < 1e-6:
        raise OpError("A rounded rectangle needs a width and a height.")
    shared = _f(sh, "radius", 0.0)
    if shared < 0:
        raise OpError("radius must be 0 or more.")
    radii = {}
    for k in ("bl", "br", "tr", "tl"):
        radii[k] = _f(sh, f"radius_{k}", shared)
        if radii[k] < 0:
            raise OpError(f"radius_{k} must be 0 or more.")
    if not any(radii.values()):
        raise OpError("A rounded rectangle needs a radius above 0; draw a rectangle for sharp corners.")
    for (p, q), along, what in (((radii["bl"], radii["br"]), w, "bottom"), ((radii["tl"], radii["tr"]), w, "top"),
                                ((radii["bl"], radii["tl"]), h, "left"), ((radii["br"], radii["tr"]), h, "right")):
        if p + q > along - 1e-6:
            raise OpError(f"The {what} corners' radii ({p:g} + {q:g}) leave no straight {what} edge of the {along:g} side; make them smaller.")
    rbl, rbr, rtr, rtl = radii["bl"], radii["br"], radii["tr"], radii["tl"]
    line = lambda p, q: s.addGeometry(Part.LineSegment(_v(*p), _v(*q)), False)

    def corner(c, r, a0):
        return s.addGeometry(Part.ArcOfCircle(Part.Circle(_v(*c), App.Vector(0, 0, 1), r), a0, a0 + math.pi / 2), False)

    bottom = line((x1 + rbl, y1), (x2 - rbr, y1))
    ring = [(bottom, "line")]
    arcs = []
    if rbr:
        arcs.append((corner((x2 - rbr, y1 + rbr), rbr, -math.pi / 2), "br"))
        ring.append((arcs[-1][0], "arc"))
    right = line((x2, y1 + rbr), (x2, y2 - rtr))
    ring.append((right, "line"))
    if rtr:
        arcs.append((corner((x2 - rtr, y2 - rtr), rtr, 0.0), "tr"))
        ring.append((arcs[-1][0], "arc"))
    top = line((x2 - rtr, y2), (x1 + rtl, y2))
    ring.append((top, "line"))
    if rtl:
        arcs.append((corner((x1 + rtl, y2 - rtl), rtl, math.pi / 2), "tl"))
        ring.append((arcs[-1][0], "arc"))
    left = line((x1, y2 - rtl), (x1, y1 + rbl))
    ring.append((left, "line"))
    if rbl:
        arcs.append((corner((x1 + rbl, y1 + rbl), rbl, math.pi), "bl"))
        ring.append((arcs[-1][0], "arc"))
    _tangent_chain(s, ring, out)
    out += [Sketcher.Constraint("Horizontal", bottom), Sketcher.Constraint("Horizontal", top),
            Sketcher.Constraint("Vertical", right), Sketcher.Constraint("Vertical", left)]
    if constrain:
        # the outline's place: its left edge from the origin across, its bottom edge up; then its size and each radius
        out.append(Sketcher.Constraint("PointOnObject", left, 1, V_AXIS) if abs(x1) < 1e-9
                   else Sketcher.Constraint("DistanceX", *ROOT, left, 1, x1))
        out.append(Sketcher.Constraint("PointOnObject", bottom, 1, H_AXIS) if abs(y1) < 1e-9
                   else Sketcher.Constraint("DistanceY", *ROOT, bottom, 1, y1))
        out.append(Sketcher.Constraint("DistanceX", left, 1, right, 1, w))
        out.append(Sketcher.Constraint("DistanceY", bottom, 1, top, 1, h))
        # corners given one shared radius keep one dimension, the rest held equal to it
        first_shared = None
        for g, k in arcs:
            if f"radius_{k}" not in sh:
                if first_shared is None:
                    first_shared = g
                    out.append(Sketcher.Constraint("Radius", g, radii[k]))
                else:
                    out.append(Sketcher.Constraint("Equal", first_shared, g))
            else:
                out.append(Sketcher.Constraint("Radius", g, radii[k]))
    ends = {bottom: ((x1 + rbl, y1), (x2 - rbr, y1)), right: ((x2, y1 + rbr), (x2, y2 - rtr)),
            top: ((x2 - rtr, y2), (x1 + rtl, y2)), left: ((x1, y2 - rtl), (x1, y1 + rbl))}
    for g, (p, q) in ends.items():
        pts.note(g, 1, *p)
        pts.note(g, 2, *q)


MAX_SPLINE_POINTS = 200


def _spline(s, pts, sh, constrain, out):
    given = sh.get("points")
    if not isinstance(given, list) or len(given) < 3:
        raise OpError("spline needs points: at least 3, as [x, y] (draw a line through two points).")
    if len(given) > MAX_SPLINE_POINTS:
        raise OpError(f"spline takes at most {MAX_SPLINE_POINTS} points.")
    through = []
    for i, p in enumerate(given):
        if not isinstance(p, list) or len(p) != 2:
            raise OpError(f"point {i + 1} must be [x, y].")
        through.append((model.number(p[0], f"points[{i}] x"), model.number(p[1], f"points[{i}] y")))
        if i and math.hypot(through[i][0] - through[i - 1][0], through[i][1] - through[i - 1][1]) < 1e-6:
            raise OpError(f"points {i} and {i + 1} are the same.")
    vs = [_v(*p) for p in through]
    curve = Part.BSplineCurve()
    if len(vs) == 3:   # three points alone make a parabola; a cubic, like the longer splines, needs its end directions
        curve.interpolate(Points=vs, InitialTangent=vs[1] - vs[0], FinalTangent=vs[2] - vs[1])
    else:
        curve.interpolate(Points=vs)
    g = s.addGeometry(curve, False)
    s.exposeInternalGeometry(g)
    poles, knots = spline_parts(s, g)
    # The spline is held by the points it passes through (its knots) and the control points next to its ends, which set
    # the direction it leaves and arrives in. The rest of its control points follow, weights held equal.
    if constrain:
        pts.tie(g, 1, *through[0], out)
        for k in knots[1:-1]:
            p = s.getPoint(k, 1)
            pts.tie(k, 1, p.x, p.y, out)
        pts.tie(g, 2, *through[-1], out)
        for k in (poles[1], poles[-2]):
            p = s.getPoint(k, 3)
            pts.tie(k, 3, p.x, p.y, out)
    else:
        pts.note(g, 1, *through[0])
        pts.note(g, 2, *through[-1])


def spline_parts(s, g):
    """A spline's control-point circles and knot points, in order, from its internal-alignment constraints."""
    poles, knots = [], []
    for c in s.Constraints:
        if c.Type == "InternalAlignment" and c.Second == g:
            (poles if isinstance(s.Geometry[c.First], Part.Circle) else knots).append(c.First)
    return poles, knots


_SHAPES = {
    "point": _point,
    "line": lambda s, p, sh, c, o: _line(s, p, sh, c, o),
    "centerline": lambda s, p, sh, c, o: _line(s, p, sh, c, o, construction=True),
    "circle": _circle,
    "rectangle": _rectangle,
    "arc": _arc,
    "polygon": _polygon,
    "slot": _slot,
    "rounded_rectangle": _rounded_rectangle,
    "spline": _spline,
}


@op("draw_shapes", modifies=True)
def draw_shapes(shapes, sketch=None, constrain=True, document=None):
    """Draws shapes into a sketch (default: the newest one). Each shape is {"type": ..., fields}: point (x, y), line (x1, y1, x2, y2),
    centerline (same, construction geometry), circle (x, y, radius), rectangle (x1, y1, x2, y2), arc (cx, cy, radius,
    start_angle, end_angle in degrees, counter-clockwise), polygon (cx, cy, radius to the corners, sides, angle of the
    first corner), slot (cx, cy, pitch between the end centres, radius, orientation or angle), rounded_rectangle (x1, y1,
    x2, y2, radius, or radius_bl/br/tr/tl per corner) and spline (points it passes through, [x, y], 3-200).
    Coordinates are the sketch's own, in mm."""
    doc = documents.find(document)
    s = model.sketch(doc, sketch)
    if not isinstance(shapes, list) or not shapes:
        raise OpError("shapes must be a list of at least one shape")
    if len(shapes) > MAX_SHAPES:
        raise OpError(f"At most {MAX_SHAPES} shapes per call.")
    pts = _Points(s)
    constraints = []
    for i, sh in enumerate(shapes):
        if not isinstance(sh, dict) or not isinstance(sh.get("type"), str):
            raise OpError(f"Shape {i + 1} must be an object with a type")
        draw = _SHAPES.get(sh["type"].strip().lower())
        if draw is None:
            raise OpError(f"Shape {i + 1}: unknown type '{sh['type']}'. Use {', '.join(_SHAPES)}.")
        try:
            draw(s, pts, sh, bool(constrain), constraints)
        except OpError as e:
            raise OpError(f"Shape {i + 1} ({sh['type']}): {e}") from None
    if constraints:
        s.addConstraint(constraints)
    s.solve()
    doc.recompute()
    d = model.definition(s)
    if d["definition"] == "over_defined":
        raise OpError(f"The shapes' constraints conflict in {s.Label} (constraints {d['conflicting'] or d['redundant']}), so nothing was drawn. "
                      "Shapes that share a point are joined automatically; do not draw the same edge twice.", "over_defined")
    return dict(d, shapes_drawn=len(shapes))


@op("check_sketches")
def check_sketches(document=None):
    """Every sketch with how well defined it is."""
    doc = documents.find(document)
    found = [model.definition(s) for s in model.sketches(doc)]
    loose = [d["sketch"] for d in found if d["definition"] != "fully_defined"]
    return {"sketches": found, "not_fully_defined": loose}
