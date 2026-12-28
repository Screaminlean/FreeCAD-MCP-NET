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


_SHAPES = {
    "point": _point,
    "line": lambda s, p, sh, c, o: _line(s, p, sh, c, o),
    "centerline": lambda s, p, sh, c, o: _line(s, p, sh, c, o, construction=True),
    "circle": _circle,
    "rectangle": _rectangle,
    "arc": _arc,
}


@op("draw_shapes", modifies=True)
def draw_shapes(shapes, sketch=None, constrain=True, document=None):
    """Draws shapes into a sketch (default: the newest one). Each shape is {"type": ..., fields}: point (x, y), line (x1, y1, x2, y2),
    centerline (same, construction geometry), circle (x, y, radius), rectangle (x1, y1, x2, y2) and arc (cx, cy, radius,
    start_angle, end_angle in degrees, counter-clockwise). Coordinates are the sketch's own, in mm."""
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
