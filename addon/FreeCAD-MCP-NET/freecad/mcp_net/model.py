# SPDX-License-Identifier: MPL-2.0
"""Shared helpers for the part operations: bodies, sketches, points and picking faces and edges by a point on them.

Lengths are millimetres and angles degrees throughout, FreeCAD's own units.
"""

import math

import FreeCAD as App

from .registry import OpError

PICK_TOLERANCE = 0.5   # mm: how far a point may be from the face or edge it names


def number(value, label, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OpError(f"{label} must be a number")
    if positive and value <= 0:
        raise OpError(f"{label} must be more than 0")
    return float(value)


def point(value, label="point"):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise OpError(f"{label} must be [x, y, z]")
    return App.Vector(*(number(v, label) for v in value))


def vec(v):
    return [round(v.x, 6) + 0.0, round(v.y, 6) + 0.0, round(v.z, 6) + 0.0]


def bodies(doc):
    return [o for o in doc.Objects if o.TypeId == "PartDesign::Body"]


def body(doc, create=False):
    """The body to work in: the active body in the GUI, else the only one, else (with ``create``) a new one."""
    if getattr(App, "GuiUp", False):
        try:
            import FreeCADGui as Gui

            view = Gui.getDocument(doc.Name).ActiveView
            active = view.getActiveObject("pdbody") if hasattr(view, "getActiveObject") else None
            if active is not None:
                return active
        except Exception:
            pass
    found = bodies(doc)
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        return found[-1]
    if not create:
        raise OpError("The document has no body yet. Start with create_sketch.", "no_body")
    b = doc.addObject("PartDesign::Body", "Body")
    if getattr(App, "GuiUp", False):
        try:
            import FreeCADGui as Gui

            Gui.getDocument(doc.Name).ActiveView.setActiveObject("pdbody", b)
        except Exception:
            pass
    return b


def solid(b):
    """The body's current shape, or None while it has none."""
    tip = b.Tip
    if tip is None or tip.Shape.isNull() or not tip.Shape.Solids:
        return None
    return tip.Shape


def sketches(doc):
    """The document's sketches, less those a sheet metal flat pattern (SheetMetal's Unfold) draws for itself."""
    flat = set()
    for o in doc.Objects:
        for n in getattr(o, "UnfoldSketches", None) or []:
            flat.add(n)
        if "Unfold" in type(getattr(o, "Proxy", None)).__name__ or getattr(o, "MCPFlatPattern", False):
            flat.update(x.Name for x in o.OutList if x.TypeId == "Sketcher::SketchObject")
            flat.update(x.Name for x in o.InList if x.TypeId == "Sketcher::SketchObject" and x.getParentGeoFeatureGroup() is None)
    return [o for o in doc.Objects if o.TypeId == "Sketcher::SketchObject" and o.Name not in flat]


def users(sketch):
    """The features built from a sketch."""
    return [o for o in sketch.InList if o.TypeId.startswith("PartDesign::") and o.TypeId != "PartDesign::Body"]


def inactive(obj):
    """Whether an object is out of use: suppressed, or a sketch whose every feature is suppressed. Such an object may be
    in error (a sketch on a face of a suppressed feature loses its face) without the part being broken."""
    if getattr(obj, "Suppressed", False):
        return True
    if obj.TypeId == "Sketcher::SketchObject":
        used = users(obj)
        return bool(used) and all(getattr(u, "Suppressed", False) for u in used)
    return False


def sketch(doc, name=None, unused=False):
    """A sketch by Label or Name, else the newest one (the newest not yet used by a feature, with ``unused``)."""
    if name:
        found = by_name(sketches(doc), name)
        if found is not None:
            return found
        raise OpError(f"No sketch named '{name}'. Sketches: {', '.join(s.Label for s in sketches(doc)) or 'none'}.")
    pool = [s for s in sketches(doc) if not (unused and users(s))]
    if not pool:
        raise OpError("No unused sketch. Make one with create_sketch or create_sketch_on_face." if unused else "No sketch. Make one with create_sketch.")
    return pool[-1]


def by_name(objects, name):
    """The object with this Label; failing that, the one with this internal Name. A Label wins, because FreeCAD may give
    a new object a Label ("Sketch") that is another object's internal Name."""
    objects = list(objects)
    return next((o for o in objects if o.Label == name), None) or next((o for o in objects if o.Name == name), None)


def feature(doc, name):
    found = by_name(doc.Objects, name)
    if found is not None:
        return found
    raise OpError(f"No feature named '{name}'.")


def definition(s):
    """How well defined a sketch is, as the replies report it."""
    conflicting = list(getattr(s, "ConflictingConstraints", []) or [])
    redundant = list(getattr(s, "RedundantConstraints", []) or [])
    if conflicting or redundant:
        state = "over_defined"
    elif s.FullyConstrained:
        state = "fully_defined"
    else:
        state = "under_defined"
    return {"sketch": s.Label, "definition": state, "degrees_of_freedom": int(getattr(s, "DoF", -1)),
            "constraints": len(s.Constraints), "conflicting": conflicting or None, "redundant": redundant or None}


def _nearest(items, prefix, p):
    import Part

    vertex = Part.Vertex(p)
    best, best_d = None, PICK_TOLERANCE
    for i, item in enumerate(items):
        d = item.distToShape(vertex)[0]
        if d <= best_d:
            best, best_d = (f"{prefix}{i + 1}", item), d
    return best


def face_at(shape, p, label="point"):
    found = _nearest(shape.Faces, "Face", p)
    if found is None:
        raise OpError(f"No face within {PICK_TOLERANCE} mm of {vec(p)} ({label}). Take points from get_geometry.")
    return found


def edge_at(shape, p, label="point"):
    found = _nearest(shape.Edges, "Edge", p)
    if found is None:
        raise OpError(f"No edge within {PICK_TOLERANCE} mm of {vec(p)} ({label}). Take points from get_geometry.")
    return found


def volume(doc):
    total = 0.0
    for b in bodies(doc):
        s = solid(b)
        if s is not None:
            total += s.Volume
    return total


def hide(obj):
    if getattr(App, "GuiUp", False) and getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.Visibility = False


def hide_sketch(s):
    """Hides a sketch a feature was just built from, and the datum planes it is drawn on: once used, they would only
    clutter the view (set_visibility shows them again)."""
    hide(s)
    for ref in getattr(s, "AttachmentSupport", None) or []:
        target = ref[0] if isinstance(ref, (tuple, list)) else ref
        if getattr(target, "TypeId", "") == "PartDesign::Plane":
            hide(target)
