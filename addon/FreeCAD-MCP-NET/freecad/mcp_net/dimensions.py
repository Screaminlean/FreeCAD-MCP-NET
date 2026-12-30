# SPDX-License-Identifier: MPL-2.0
"""Dimensions: list the sizes that drive the part, change them, and look into or trim an existing sketch.

A dimension is named ``<name>@<owner>``. In a sketch the name is the constraint's own name if it has one (set in
FreeCAD's sketcher), else ``D<n>``, n counting the sketch's dimensions in order, so ``D2@Base Outline``. A feature's
dimensions are named after what they set: ``Depth@Pad 10mm``, ``Angle@Revolve 360°``, ``Radius@Fillet R2mm``,
``Distance@Chamfer 1mm``. Numbering follows the sketch as it is: list again after removing shapes.

Lengths are in the call's unit and angles in degrees. Changes run in the call's undo transaction, so a change the sketch
cannot solve, or one that puts a feature into error, is undone and the call fails.
"""

import math

from . import documents, model, units
from . import features as feats
from .registry import OpError, op

GEO_UNDEF = -2000
_KINDS = {"DistanceX": "horizontal", "DistanceY": "vertical", "Distance": "distance", "Diameter": "diameter",
          "Radius": "radius", "Angle": "angle"}
_SHAPE_NAMES = {"LineSegment": "line", "Circle": "circle", "ArcOfCircle": "arc", "Point": "point",
                "BSplineCurve": "spline", "Ellipse": "ellipse", "ArcOfEllipse": "elliptical arc",
                "ArcOfHyperbola": "hyperbolic arc", "ArcOfParabola": "parabolic arc"}


class _Dim:
    def __init__(self, short, owner, kind, value, angle, measures, points=None, driving=True, index=None, prop=None,
                 from_origin=False):
        self.short, self.owner, self.kind, self.value, self.angle = short, owner, kind, value, angle
        self.measures, self.points, self.driving = measures, points, driving
        self.index, self.prop, self.from_origin = index, prop, from_origin

    @property
    def name(self):
        return f"{self.short}@{self.owner.Label}"

    def shown(self, v=None):
        v = self.value if v is None else v
        return round(v, 6) + 0.0 if self.angle else round(units.from_mm(v), 9) + 0.0

    def row(self):
        out = {"name": self.name, "owner": self.owner.Label, "kind": self.kind, "value": self.shown(),
               "unit": "deg" if self.angle else units.symbol(), "driving": self.driving, "measures": self.measures}
        if self.points:
            out["points"] = self.points
        return out


# --- shapes in a sketch ----------------------------------------------------------------------------------------------

def internal(s):
    """A spline's own construction geometry: {geometry: (spline, "control point" | "through point", number from 1)}."""
    out, counts = {}, {}
    for c in s.Constraints:
        if c.Type == "InternalAlignment" and 0 <= c.Second < len(s.Geometry) \
                and type(s.Geometry[c.Second]).__name__ == "BSplineCurve":
            role = "control point" if type(s.Geometry[c.First]).__name__ == "Circle" else "through point"
            n = counts[(c.Second, role)] = counts.get((c.Second, role), 0) + 1
            out[c.First] = (c.Second, role, n)
    return out


def shape_kind(s, g):
    name = _SHAPE_NAMES.get(type(s.Geometry[g]).__name__, type(s.Geometry[g]).__name__.lower())
    return "centerline" if name == "line" and s.getConstruction(g) else name


def _xy(v):
    return [round(v.x, 6) + 0.0, round(v.y, 6) + 0.0]


def _point(s, g, pos):
    if g == -1 and pos == 1:
        return [0.0, 0.0]
    if g < 0 or pos == 0:
        return None
    try:
        return _xy(s.getPoint(g, pos))
    except Exception:
        return None


def _element(s, g, pos):
    """What a constraint refers to, in words, and the sketch point it names (None for a whole edge or an axis)."""
    if g == -1 and pos == 1:
        return "the sketch origin", [0.0, 0.0]
    if g == -1:
        return "the sketch's horizontal axis", None
    if g == -2:
        return "the sketch's vertical axis", None
    if g < 0:
        return "external geometry", None
    part = internal(s).get(g)
    if part:
        spline, role, n = part
        pos = 3 if role == "control point" else 1
        return f"{role} {n} of spline {spline + 1}", _point(s, g, pos)
    base = f"{shape_kind(s, g)} {g + 1}"
    if pos == 0 or shape_kind(s, g) == "point":
        return base, _point(s, g, 1) if shape_kind(s, g) == "point" else None
    where = {1: "the start of", 2: "the end of", 3: "the centre of"}.get(pos, "a point of")
    return f"{where} {base}", _point(s, g, pos)


def shapes(s):
    """Every shape in the sketch, numbered from 1, with its points in sketch coordinates."""
    out = []
    parts = internal(s)
    for g, geo in enumerate(s.Geometry):
        kind = shape_kind(s, g)
        row = {"shape": g + 1, "type": kind, "construction": bool(s.getConstruction(g))}
        if g in parts:
            spline, role, n = parts[g]
            row.update(type=f"spline {role}", spline=spline + 1, number=n,
                       point=_point(s, g, 3 if role == "control point" else 1))
            out.append(row)
            continue
        if kind in ("line", "centerline"):
            row.update(start=_point(s, g, 1), end=_point(s, g, 2), length=round(geo.length(), 6))
        elif kind == "circle":
            row.update(center=_point(s, g, 3), radius=round(geo.Radius, 6))
        elif kind == "arc":
            a0, a1 = geo.FirstParameter, geo.LastParameter
            row.update(center=_point(s, g, 3), radius=round(geo.Radius, 6), start=_point(s, g, 1), end=_point(s, g, 2),
                       sweep_angle=round(math.degrees(a1 - a0), 6))
        elif kind == "point":
            row.update(point=_point(s, g, 1))
        elif kind == "spline":
            mine = sorted((n, h, role) for h, (sp, role, n) in parts.items() if sp == g)
            row.update(start=_point(s, g, 1), end=_point(s, g, 2), length=round(geo.length(), 6),
                       through=[_point(s, h, 1) for n, h, role in mine if role == "through point"],
                       control_points=[_point(s, h, 3) for n, h, role in mine if role == "control point"])
        out.append(row)
    return out


# --- dimensions ---------------------------------------------------------------------------------------------------------

def _measures(s, c, kind):
    a, pa = _element(s, c.First, c.FirstPos)
    one = c.Second == GEO_UNDEF
    if kind in ("diameter", "radius"):
        return f"{kind} of {a}", [_point(s, c.First, 3)]
    if kind == "angle":
        if one:
            k = shape_kind(s, c.First) if c.First >= 0 else ""
            return (f"sweep of {a}" if k == "arc" else f"angle of {a} to the horizontal"), None
        b, _ = _element(s, c.Second, c.SecondPos)
        return f"angle between {a} and {b}", None
    what = {"horizontal": "horizontal distance", "vertical": "vertical distance", "distance": "distance"}[kind]
    if one and c.FirstPos == 0:
        return f"{'length' if kind == 'distance' else what.replace('distance', 'length')} of {a}", \
            [p for p in (_point(s, c.First, 1), _point(s, c.First, 2)) if p]
    if one:
        return f"{what} from the sketch origin to {a}", [p for p in ([0.0, 0.0], pa) if p]
    b, pb = _element(s, c.Second, c.SecondPos)
    return f"{what} from {a} to {b}", [p for p in (pa, pb) if p] or None


def _sketch_dims(s):
    out, n = [], 0
    for i, c in enumerate(s.Constraints):
        kind = _KINDS.get(c.Type)
        if kind is None:
            continue
        n += 1
        measures, points = _measures(s, c, kind)
        angle = kind == "angle"
        value = math.degrees(c.Value) if angle else c.Value
        origin = c.Second == GEO_UNDEF and c.FirstPos != 0 or (c.First == -1 and c.FirstPos == 1)
        driving = bool(getattr(c, "Driving", True)) and bool(getattr(c, "IsActive", True))
        out.append(_Dim(c.Name or f"D{n}", s, kind, value, angle, measures, points, driving, index=i, from_origin=origin))
    return out


def _feature_dims(f):
    kind = f.TypeId.split("::")[-1]
    found = []
    if kind in ("Pad", "Pocket") and f.Type in ("Length", "TwoLengths"):
        both = " (the total, half each way)" if feats.symmetric(f) else ""
        found.append(("Depth", "Length", "depth", f"depth of {f.Label}{both}"))
        if f.Type == "TwoLengths":
            found.append(("Depth2", "Length2", "depth", f"depth of {f.Label} in its second direction"))
    elif kind in ("Revolution", "Groove") and getattr(f, "Type", "Angle") in ("Angle", "TwoAngles"):
        found.append(("Angle", "Angle", "angle", f"angle {f.Label} turns through"))
    elif kind == "Fillet":
        found.append(("Radius", "Radius", "radius", f"radius of {f.Label}"))
    elif kind == "Chamfer":
        found.append(("Distance", "Size", "distance", f"distance of {f.Label}"))
    out = []
    for short, prop, k, measures in found:
        angle = k == "angle"
        out.append(_Dim(short, f, k, getattr(f, prop).Value, angle, measures, prop=prop))
    return out


def _all(doc, only=None):
    dims = []
    for o in doc.Objects:
        if only is not None and o not in only:
            continue
        if o.TypeId == "Sketcher::SketchObject":
            dims += _sketch_dims(o)
        elif o.TypeId.startswith("PartDesign::"):
            dims += _feature_dims(o)
    return dims


def _find(dims, name, label):
    text = name.strip()
    found = [d for d in dims if d.name.lower() == text.lower()]
    if not found and "@" not in text:
        found = [d for d in dims if d.short.lower() == text.lower()]
        if len(found) > 1:
            raise OpError(f"{label}: '{text}' is in more than one place ({', '.join(d.name for d in found)}). Give the full name.")
    if not found:
        owner = text.partition("@")[2].strip().lower()
        near = [d.name for d in dims if owner and d.owner.Label.lower() == owner]
        raise OpError(f"{label}: no dimension named '{text}'." + (f" {near[0].partition('@')[2]} has: {', '.join(near)}." if near
                                                                  else " Use list_dimensions for the names."))
    return found[0]


@op("list_dimensions")
def list_dimensions(feature=None, document=None):
    """Every dimension of the part, or of one feature or sketch: a feature's own and those of the sketches it is built
    from. Each with its name (for set_dimensions), kind, value, what it measures and whether it is driving."""
    doc = documents.find(document)
    only = None
    if feature:
        obj = model.feature(doc, feature)
        only = [obj] + [o for o in obj.OutList if o.TypeId == "Sketcher::SketchObject"]
    rows = [d.row() for d in _all(doc, only)]
    return {"count": len(rows), "dimensions": rows, "feature": model.feature(doc, feature).Label if feature else None}


def _crossing(s):
    """Whether two of the sketch's closed outlines cross or touch. A feature builds a sketch's outlines
    into faces, one inside another making a hole; outlines that cross give a part nobody drew, without any error."""
    wires = [w for w in s.Shape.Wires if w.isClosed()]
    for i, a in enumerate(wires):
        for b in wires[i + 1:]:
            if a.distToShape(b)[0] < 1e-7:
                return True
    return False


def _checked(d, value, label):
    """The new value in mm or degrees, refused if it cannot make sense for this kind of dimension."""
    if not d.driving:
        raise OpError(f"{label}: {d.name} is a reference (driven) dimension; change the dimensions that drive it.")
    v = value if d.angle else units.to_mm(value)
    if d.kind in ("diameter", "radius", "distance", "depth") and v <= 0:
        raise OpError(f"{label}: {d.name} is a {d.kind}, so it must be more than 0.")
    if d.kind in ("horizontal", "vertical") and abs(v) < 1e-9 and not d.from_origin:
        raise OpError(f"{label}: {d.name} at 0 would put its two points on top of each other. Constrain them coincident in "
                      "FreeCAD's sketcher instead, or remove a shape with edit_sketch and draw it again.")
    if d.angle:
        if d.prop is not None and not 0 < v <= 360:
            raise OpError(f"{label}: {d.name} must be more than 0 and at most 360 degrees.")
        if d.prop is None and shape_kind(d.owner, d.owner.Constraints[d.index].First) == "arc" \
                and d.owner.Constraints[d.index].Second == GEO_UNDEF and not 0 < v < 360:
            raise OpError(f"{label}: {d.name} is an arc's sweep, so it must be more than 0 and less than 360 degrees.")
        if abs(v) < 1e-9:
            raise OpError(f"{label}: {d.name} cannot be 0 degrees.")
    return v


@op("set_dimensions", modifies=True)
def set_dimensions(changes, document=None):
    """Changes dimensions by name (from list_dimensions), each {"name", "value"}: lengths in the call's unit, angles in
    degrees. Every change is checked before any is made; then the sketches solve and the part rebuilds once."""
    from .edits import _rename_if_default

    doc = documents.find(document)
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        raise OpError("changes must be a list of 1 to 100 {\"name\", \"value\"} objects")
    dims = _all(doc)
    plan = []
    for i, ch in enumerate(changes):
        label = f"changes[{i}]"
        if not isinstance(ch, dict) or not isinstance(ch.get("name"), str) or "value" not in ch:
            raise OpError(f"{label} must be {{\"name\": ..., \"value\": ...}}")
        d = _find(dims, ch["name"], label)
        if any(p[0] is d for p in plan):
            raise OpError(f"{label}: {d.name} is listed twice.")
        plan.append((d, _checked(d, model.number(ch["value"], f"{label} value"), label)))

    v0 = model.volume(doc)
    defaults = {id(d.owner): feats.default_name(d.owner) for d, _ in plan if d.prop is not None}
    changed, touched = [], []
    for d, v in plan:
        if d.prop is not None:
            setattr(d.owner, d.prop, v)
        else:
            try:
                d.owner.setDatum(d.index, math.radians(v) if d.angle else v)
            except Exception as e:
                raise OpError(f"{d.owner.Label} cannot take {d.name} = {d.shown(v)}: {e}. Nothing was changed.", "over_defined") from None
            if d.owner not in touched:
                touched.append(d.owner)
        changed.append({"dimension": d.name, "kind": d.kind, "before": d.shown(), "after": d.shown(v),
                        "unit": "deg" if d.angle else units.symbol()})
    for s in touched:
        if s.solve() != 0:
            raise OpError(f"{s.Label} cannot be solved with those sizes, so nothing was changed.", "over_defined")
    doc.recompute()
    definitions = []
    for s in touched:
        info = model.definition(s)
        if info["definition"] == "over_defined":
            raise OpError(f"Those sizes leave {s.Label} over-defined, so nothing was changed.", "over_defined")
        if _crossing(s):
            raise OpError(f"Those sizes make outlines in {s.Label} cross or touch, which FreeCAD would build into "
                          "a wrong part, so nothing was changed.", "shapes_cross")
        definitions.append(info)
    notes = []
    for d, _ in plan:
        if d.prop is not None and id(d.owner) in defaults:
            _rename_if_default(doc, d.owner, defaults.pop(id(d.owner)), notes)
    v1 = model.volume(doc)
    reply = {"changed": changed, "sketches": definitions,
             "volume_before": round(v0, 3), "volume_after": round(v1, 3), "volume_change": round(v1 - v0, 3)}
    if notes:
        reply["notes"] = notes + ["A renamed feature's dimensions follow its new name: list_dimensions shows them."]
    return reply


@op("edit_sketch", modifies=True)
def edit_sketch(sketch, remove=None, document=None):
    """An existing sketch's shapes, numbered, with what it is attached to and which features use it; with ``remove``,
    the shapes of those numbers are taken out along with their constraints. Add shapes with draw_shapes."""
    doc = documents.find(document)
    s = model.sketch(doc, sketch)
    v0 = model.volume(doc)
    removed = []
    if remove is not None:
        if not isinstance(remove, list) or not remove:
            raise OpError("remove must be a list of shape numbers from edit_sketch")
        count = len(s.Geometry)
        picked = []
        for i, n in enumerate(remove):
            if isinstance(n, bool) or not isinstance(n, (int, float)) or n != int(n) or not 1 <= int(n) <= count:
                raise OpError(f"remove[{i}] must be a shape number from 1 to {count}.")
            if int(n) - 1 in picked:
                raise OpError(f"remove[{i}]: shape {int(n)} is listed twice.")
            picked.append(int(n) - 1)
        if len(picked) == count and model.users(s):
            raise OpError(f"That would empty {s.Label}, which {', '.join(u.Label for u in model.users(s))} use. "
                          "Delete or suppress those features instead.")
        parts = internal(s)
        for g in picked:
            if g in parts and parts[g][0] not in picked:
                spline, role, n = parts[g]
                raise OpError(f"Shape {g + 1} is {role} {n} of spline {spline + 1}, which goes with it: remove spline "
                              f"{spline + 1} instead.")
        removed = [f"{shape_kind(s, g)} {g + 1}" for g in sorted(picked) if g not in parts]
        picked += [g for g, (spline, _, _) in parts.items() if spline in picked and g not in picked]
        s.delGeometries(sorted(picked))
        s.solve()
        doc.recompute()
    support = []
    for obj, subs in (s.AttachmentSupport or []):
        support.append(obj.Label + (f" ({', '.join(subs)})" if subs and subs != ("",) and subs != [""] else ""))
    v1 = model.volume(doc)
    reply = dict(model.definition(s), shapes=shapes(s), attached_to=support or None,
                 used_by=[u.Label for u in model.users(s)], dimensions=[d.row() for d in _sketch_dims(s)])
    if removed:
        reply.update(removed=removed, volume_before=round(v0, 3), volume_after=round(v1, 3), volume_change=round(v1 - v0, 3),
                     notes=["Shapes after a removed one are numbered down: use this reply's numbers next time."])
    return reply
