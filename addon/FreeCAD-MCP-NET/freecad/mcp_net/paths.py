# SPDX-License-Identifier: MPL-2.0
"""3D sketches and helixes: paths that do not lie in one plane, for sweeps along bent paths, springs and coils.

FreeCAD's sketcher draws in a plane only, so a 3D sketch is made of FreeCAD's own wires and curves at the document's
top level: polylines and lines are Draft Wires (filleted corners and closing built in), an open spline a B-spline curve
kept as a shape with its points, a closed one a Draft BSpline; all reopen in any FreeCAD. They are gathered into the
body by a SubShapeBinder that carries the 3D sketch's name. An open spline that starts where the path so far ends
leaves in the direction it ends in, so a sweep along the path does not break on a kink there. A helix is a Part Helix attached to a circle in a sketch: centred on it, rising along the
sketch's normal, its radius following the circle's dimension. It is bound into the body the same way, under the helix's
name. Either can then be the ``path`` of ``sweep``.

Both live outside the body because a PartDesign body holds only its own features; the binder keeps the body's features
built from inside it. The wires and helix curves are hidden; the binder is what shows in the body.
"""

import math

import FreeCAD as App

from . import documents, model, naming, units
from .registry import OpError, op

MAX_SHAPES = 50
MAX_POINTS = 200
KIND = "McpPath"          # property on a binder this add-on made: "3d_sketch" or "helix"
JOIN = 1e-6


def binders(doc, kind=None):
    """The 3D sketches and helixes, oldest first."""
    return [o for o in doc.Objects if o.TypeId == "PartDesign::SubShapeBinder" and getattr(o, KIND, None)
            and (kind is None or getattr(o, KIND) == kind)]


def find(doc, name):
    """A 3D sketch or helix by Label or Name, or None."""
    return model.by_name(binders(doc), name)


def _mark(binder, kind):
    binder.addProperty("App::PropertyString", KIND, "FreeCAD-MCP-NET", "What the FreeCAD-MCP-NET add-on made this as")
    setattr(binder, KIND, kind)
    binder.setEditorMode(KIND, 1)


def _binder(doc, b, label, kind):
    sb = b.newObject("PartDesign::SubShapeBinder", "Path")
    _mark(sb, kind)
    sb.Label = label
    return sb


def _parts(sb):
    return [o for o, _ in (sb.Support or [])]


@op("create_3d_sketch", modifies=True)
def create_3d_sketch(name=None, document=None):
    """A new, empty 3D sketch in the part's body (made if the part has none). Draw in it with draw_3d_shapes."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b = model.body(doc, create=True)
    sb = _binder(doc, b, wanted or naming.unique("3D Sketch", naming.taken(doc)), "3d_sketch")
    doc.recompute()
    return {"sketch": sb.Label, "body": b.Label,
            "note": "Draw in model coordinates (x, y, z from the part origin) with draw_3d_shapes."}


def _points(sh, least, most, label):
    pts = sh.get("points")
    if not isinstance(pts, list) or not least <= len(pts) <= most:
        exact = f"exactly {least}" if least == most else f"{least}-{most}"
        raise OpError(f"{label} needs points: {exact}, as [x, y, z].")
    out = []
    for i, p in enumerate(pts):
        v = model.point(p, f"points[{i}]")
        if out and (v - out[-1]).Length < JOIN:
            raise OpError(f"points {i} and {i + 1} are the same.")
        out.append(v)
    return out


def _polyline(doc, sh, label, closed=None):
    import Draft

    closed = bool(sh.get("closed", False)) if closed is None else closed
    pts = _points(sh, 3 if closed else 2, MAX_POINTS, label)
    if closed and (pts[0] - pts[-1]).Length < JOIN:
        pts.pop()   # closing it joins the ends; the first point need not be given twice
    r = model.number(sh["fillet_radius"], "fillet_radius", positive=True) if sh.get("fillet_radius") is not None else 0.0
    w = Draft.make_wire(pts, closed=closed, face=False)
    corners = len(pts) - (0 if closed else 2)
    if r:
        w.FilletRadius = r
    doc.recompute()
    if r and corners and len(w.Shape.Edges) < len(pts) - (0 if closed else 1) + corners:
        raise OpError(f"fillet_radius {naming.length(r)} is too big for the shortest segment beside a corner; make it smaller.")
    return w, corners if not r else 0


def _spline(doc, sh, label, after=None):
    """A smooth curve through the points. An open one that starts where the path so far ends (``after``: that end and
    the direction it ends in) leaves in that direction, so the path has no kink there for a sweep to break on."""
    import Draft
    import Part

    closed = bool(sh.get("closed", False))
    pts = _points(sh, 3 if closed else 2, MAX_POINTS, label)
    if closed:
        w = Draft.make_bspline(pts, closed=True, face=False)
        doc.recompute()
        return w, 0
    curve = Part.BSplineCurve()
    smooth = after is not None and (pts[0] - after[0]).Length < JOIN
    if smooth:
        tangents = [after[1]] + [App.Vector()] * (len(pts) - 1)
        curve.interpolate(Points=pts, Tangents=tangents, TangentFlags=[True] + [False] * (len(pts) - 1))
    else:
        curve.interpolate(Points=pts)
    w = doc.addObject("Part::Feature", "Spline")
    w.Shape = curve.toShape()
    w.addProperty("App::PropertyVectorList", "Points", "FreeCAD-MCP-NET", "The points the spline passes through")
    w.Points = pts
    w.setEditorMode("Points", 1)
    return w, 0


def _end(obj):
    """Where a 3D sketch's shape ends and the direction it ends in, or None for a closed one."""
    e = obj.Shape.Edges
    if not e or getattr(obj, "Closed", False):
        return None
    pts = list(getattr(obj, "Points", []) or [])
    if obj.TypeId == "Part::Feature":
        edge = e[0]
        return edge.valueAt(edge.LastParameter), edge.tangentAt(edge.LastParameter)
    if len(pts) < 2:
        return None
    pl = obj.Placement
    a, b = pl.multVec(pts[-2]), pl.multVec(pts[-1])
    return b, (b - a).normalize()


def _line(doc, sh, label):
    if not isinstance(sh.get("points"), list) or len(sh["points"]) != 2:
        raise OpError("line needs points: exactly 2, as [x, y, z].")
    return _polyline(doc, dict(sh, fillet_radius=None), label, closed=False)


_SHAPES = {
    "polyline": lambda doc, sh, label: _polyline(doc, sh, label),
    "line": _line,
    "spline": lambda doc, sh, label: _spline(doc, sh, label),
}


def chain(edges):
    """Whether edges join end to end into one chain, and its ends (None if closed)."""
    import Part

    if not edges:
        return False, None, None
    wires = Part.sortEdges(list(edges))
    if len(wires) != 1:
        return False, None, None
    w = Part.Wire(wires[0])
    if w.isClosed():
        return True, None, None
    return True, w.OrderedVertexes[0].Point, w.OrderedVertexes[-1].Point


@op("draw_3d_shapes", modifies=True)
def draw_3d_shapes(shapes, sketch=None, document=None):
    """Draws polylines, lines and splines into a 3D sketch (default: the newest), in model coordinates."""
    doc = documents.find(document)
    if sketch:
        sb = find(doc, sketch)
        if sb is None or getattr(sb, KIND) != "3d_sketch":
            names = ", ".join(o.Label for o in binders(doc, "3d_sketch")) or "none"
            raise OpError(f"No 3D sketch named '{sketch}'. 3D sketches: {names}.")
    else:
        found = binders(doc, "3d_sketch")
        if not found:
            raise OpError("No 3D sketch. Make one with create_3d_sketch.")
        sb = found[-1]
    if model.users(sb):
        raise OpError(f"{sb.Label} is already used by {', '.join(u.Label for u in model.users(sb))}; make a new 3D sketch.")
    if not isinstance(shapes, list) or not shapes:
        raise OpError("shapes must be a list of at least one shape")
    if len(shapes) > MAX_SHAPES:
        raise OpError(f"At most {MAX_SHAPES} shapes per call.")
    made, sharp = [], 0
    n = len(_parts(sb))
    for i, sh in enumerate(shapes):
        if not isinstance(sh, dict) or not isinstance(sh.get("type"), str):
            raise OpError(f"Shape {i + 1} must be an object with a type")
        kind = sh["type"].strip().lower()
        draw = _SHAPES.get(kind)
        if draw is None:
            raise OpError(f"Shape {i + 1}: unknown type '{sh['type']}'. Use {', '.join(_SHAPES)}.")
        try:
            if kind == "spline":
                prior = (_parts(sb) + made)[-1:]
                obj, corners = _spline(doc, sh, kind, _end(prior[0]) if prior else None)
            else:
                obj, corners = draw(doc, sh, kind)
        except OpError as e:
            raise OpError(f"Shape {i + 1} ({kind}): {e}") from None
        n += 1
        obj.Label = naming.unique(f"{sb.Label} {kind.capitalize()} {n}", naming.taken(doc, skip=obj))
        model.hide(obj)
        made.append(obj)
        sharp += corners
    sb.Support = [(o, ("",)) for o in _parts(sb) + made]
    doc.recompute()
    if "Invalid" in sb.State or sb.Shape.isNull():
        raise OpError(f"{sb.Label} could not gather its shapes: {sb.getStatusString()}", "feature_error")
    one, start, end = chain(sb.Shape.Edges)
    notes = []
    if not one:
        notes.append("The shapes do not join end to end into one chain, so this is not yet a path for sweep: start each "
                     "shape where the last one ended.")
    if sharp:
        notes.append(f"{sharp} sharp corner(s): a sweep mitres them. Give fillet_radius to round them instead, which a sweep "
                     "with a profile wider than a sharp bend needs.")
    reply = {"sketch": sb.Label, "shapes_drawn": len(made), "shapes": len(_parts(sb)), "edges": len(sb.Shape.Edges),
             "length": round(sb.Shape.Length, 6), "one_chain": one, "closed": one and start is None,
             "start": model.vec(start) if start is not None else None, "end": model.vec(end) if end is not None else None}
    if notes:
        reply["notes"] = notes
    return reply


# --- helix ---------------------------------------------------------------------------------------------------------------

def _circle(s):
    """The sketch's one circle: (geometry index, edge name in its shape, radius, expression for the radius or None)."""
    import Part

    circles = [g for g, geo in enumerate(s.Geometry) if isinstance(geo, Part.Circle) and not s.getConstruction(g)]
    if len(circles) != 1 or len([g for g in range(len(s.Geometry)) if not s.getConstruction(g)]) != 1:
        raise OpError(f"{s.Label} must hold one circle and nothing else (construction geometry aside); draw it with draw_shapes.")
    g = circles[0]
    geo = s.Geometry[g]
    edge = next((f"Edge{i + 1}" for i, e in enumerate(s.Shape.Edges)
                 if hasattr(e.Curve, "Radius") and abs(e.Curve.Radius - geo.Radius) < 1e-9
                 and (e.Curve.Center - s.getGlobalPlacement().multVec(geo.Center)).Length < 1e-6), None)
    if edge is None:
        raise OpError(f"{s.Label}'s circle has no edge yet; recompute the document.")
    expr = None
    for i, c in enumerate(s.Constraints):
        if c.First == g and c.Type in ("Diameter", "Radius") and c.Driving:
            expr = f"{s.Name}.Constraints[{i}]" + (" / 2" if c.Type == "Diameter" else "")
            break
    return g, edge, geo.Radius, expr


def _sketch_angle(s, h):
    """The helix's start point as an angle in degrees around its circle, in the sketch's own coordinates."""
    local = s.getGlobalPlacement().inverse().multVec(h.Shape.Vertexes[0].Point)
    centre = s.getGlobalPlacement().inverse().multVec(h.Placement.Base)
    return math.degrees(math.atan2(local.y - centre.y, local.x - centre.x))


@op("helix", modifies=True)
def helix(sketch=None, pitch=None, revolutions=None, height=None, clockwise=False, reverse=False, start_angle=0.0,
          taper_angle=0.0, taper_outward=False, name=None, document=None):
    """A helix around the one circle in a sketch: give two of pitch, revolutions and height."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    if sketch:
        s = model.sketch(doc, sketch)
    else:
        pool = [x for x in model.sketches(doc) if not model.users(x) and not _helixes_on(x)]
        if not pool:
            raise OpError("No unused sketch. Draw a circle in a new sketch with create_sketch and draw_shapes.")
        s = pool[-1]
    if _helixes_on(s):
        raise OpError(f"{s.Label} already has the helix {_helixes_on(s)[0].Label}. Draw the circle in a new sketch.")
    g, edge, radius, expr = _circle(s)
    given = {k: v for k, v in (("pitch", pitch), ("revolutions", revolutions), ("height", height)) if v is not None}
    if len(given) != 2:
        raise OpError("Give two of pitch, revolutions and height" + (", not all three." if len(given) == 3 else "."))
    vals = {k: model.number(v, k, positive=True) for k, v in given.items()}
    if "height" in vals:   # "height" is not a length the registry converts (get_view's is in pixels)
        vals["height"] = units.to_mm(vals["height"])
    p = vals.get("pitch") or vals["height"] / vals["revolutions"]
    h = vals.get("height") or p * vals["revolutions"]
    turns = h / p
    taper = model.number(taper_angle, "taper_angle")
    if not 0 <= taper < 90:
        raise OpError("taper_angle must be from 0 up to 90 degrees.")
    if taper and not taper_outward and radius - h * math.tan(math.radians(taper)) <= 1e-6:
        raise OpError(f"A {naming.angle(taper)} taper inward narrows the {naming.length(radius)} radius to nothing within the "
                      f"{naming.length(h)} height; make the taper or the height smaller, or taper outward.")
    a = model.number(start_angle, "start_angle")

    curve = doc.addObject("Part::Helix", "Helix")
    curve.Pitch = p
    curve.Height = h
    curve.Radius = radius
    curve.Angle = taper if taper_outward else -taper
    curve.LocalCoord = "Left-handed" if clockwise else "Right-handed"
    curve.AttachmentSupport = [(s, edge)]
    curve.MapMode = "Concentric"
    if expr:
        curve.setExpression("Radius", expr)
    # The concentric frame's own start direction is FreeCAD's to choose: measure it, and which way it turns, then
    # turn the start to start_angle in the sketch's coordinates. A reverse flips the axis about the frame's X.
    flip = App.Rotation(App.Vector(1, 0, 0), 180 if reverse else 0)
    curve.AttachmentOffset = App.Placement(App.Vector(), flip)
    doc.recompute()
    a0 = _sketch_angle(s, curve)
    curve.AttachmentOffset = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), 10).multiply(flip))
    doc.recompute()
    sense = 1 if ((_sketch_angle(s, curve) - a0 + 180) % 360 - 180) > 0 else -1
    curve.AttachmentOffset = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), sense * (a - a0)).multiply(flip))
    doc.recompute()
    if "Invalid" in curve.State or curve.Shape.isNull():
        raise OpError(f"The helix could not be made: {curve.getStatusString()}", "feature_error")

    b = s.getParentGeoFeatureGroup()
    fallback = f"Helix {naming.num(turns)} Turns {naming.length(p)} Pitch"
    sb = _binder(doc, b, "Helix", "helix")
    label = naming.apply(doc, sb, wanted, fallback)
    curve.Label = naming.unique(f"{label} Curve", naming.taken(doc, skip=curve))
    sb.Support = [(curve, ("",))]
    doc.recompute()
    if "Invalid" in sb.State or sb.Shape.isNull():
        raise OpError(f"The helix could not be bound into {b.Label}: {sb.getStatusString()}", "feature_error")
    notes = []
    naming.name_sketch(doc, s, wanted, "Sketch", notes)
    model.hide(curve)
    model.hide_sketch(s)
    rise = curve.Placement.Rotation.multVec(App.Vector(0, 0, 1))
    if not expr:
        notes.append(f"{s.Label}'s circle has no diameter dimension, so the helix keeps the {naming.length(radius)} radius "
                     "if the circle changes.")
    reply = {"helix": label, "sketch": s.Label, "radius": round(radius, 6), "pitch": round(p, 6), "height": round(units.from_mm(h), 9),
             "revolutions": round(turns, 6), "handed": "left" if clockwise else "right", "taper_angle": taper,
             "taper_outward": bool(taper_outward) if taper else None, "center": model.vec(curve.Placement.Base),
             "axis": model.vec(rise), "start": model.vec(curve.Shape.Vertexes[0].Point),
             "end": model.vec(curve.Shape.Vertexes[-1].Point), "path_length": round(curve.Shape.Length, 6),
             "note": "Sweep along it: sweep(path = this helix, circle_diameter = the wire's diameter)."}
    if notes:
        reply["notes"] = notes
    return reply


def _helixes_on(s):
    return [o for o in s.InList if o.TypeId == "Part::Helix"]
