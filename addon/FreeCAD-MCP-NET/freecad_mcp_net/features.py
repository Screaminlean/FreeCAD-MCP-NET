"""PartDesign features: pad, pocket, fillet and chamfer, plus listing, renaming and undo.

Each feature reply gives the feature's name and the part's volume before and after, so a feature that changed nothing
(a pocket that misses the part, say) shows. A feature that comes out in error is undone with the rest of the call.
"""

import FreeCAD as App

from . import documents, model, naming
from .registry import OpError, op


def _profile(doc, sketch):
    s = model.sketch(doc, sketch, unused=sketch is None)
    used = model.users(s)
    if used:
        raise OpError(f"{s.Label} is already used by {', '.join(u.Label for u in used)}. Draw a new sketch.")
    b = s.getParentGeoFeatureGroup()
    if b is None or b.TypeId != "PartDesign::Body":
        raise OpError(f"{s.Label} is not in a body.")
    return s, b


def _finish(doc, feat, s, wanted, fallback, v0, what):
    doc.recompute()
    if "Invalid" in feat.State or feat.Shape.isNull():
        raise OpError(f"{what} failed: {feat.getStatusString()}. Check that the sketch is a closed profile"
                      + (" that overlaps the part." if what == "Pocket" else "."), "feature_error")
    notes = []
    label = naming.apply(doc, feat, wanted, fallback)
    naming.name_sketch(doc, s, wanted, "Sketch", notes)
    if s is not None:
        model.hide(s)
    v1 = model.volume(doc)
    if abs(v1 - v0) < 1e-9:
        notes.append("The part's volume did not change, so the feature may lie outside the part; check with get_view.")
    reply = {"feature": label, "type": feat.TypeId.split("::")[-1],
             "volume_before": round(v0, 3), "volume_after": round(v1, 3), "volume_change": round(v1 - v0, 3)}
    if s is not None:
        reply["sketch"] = s.Label
        reply["sketch_definition"] = model.definition(s)["definition"]
        if reply["sketch_definition"] != "fully_defined":
            notes.append(f"{s.Label} is {reply['sketch_definition'].replace('_', ' ')}; dimension it so the part stays editable.")
    if notes:
        reply["notes"] = notes
    return reply


def _extrude(kind, depth, through_all, both_directions, reverse, sketch, name, document):
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    s, b = _profile(doc, sketch)
    v0 = model.volume(doc)
    feat = b.newObject(f"PartDesign::{kind}", kind)
    feat.Profile = s
    if through_all:
        feat.Type = "ThroughAll"
        size = "Through All"
    else:
        feat.Length = model.number(depth, "depth", positive=True)
        size = naming.length(depth)
    if "SideType" in feat.PropertiesList:   # FreeCAD 26.x replaced Midplane with SideType
        feat.SideType = "Symmetric" if both_directions else "One side"
    else:
        feat.Midplane = bool(both_directions)
    feat.Reversed = bool(reverse)
    fallback = f"{kind} {size}{' Mid-Plane' if both_directions and not through_all else ''}"
    return _finish(doc, feat, s, wanted, fallback, v0, kind)


@op("pad", modifies=True)
def pad(depth=10, both_directions=False, reverse=False, sketch=None, name=None, document=None):
    """Extrudes a sketch (default: the newest unused one) into a solid, ``depth`` mm along its normal (half each way
    with ``both_directions``)."""
    return _extrude("Pad", depth, False, both_directions, reverse, sketch, name, document)


@op("pocket", modifies=True)
def pocket(depth=10, through_all=False, both_directions=False, reverse=False, sketch=None, name=None, document=None):
    """Cuts a sketch (default: the newest unused one) into the solid, ``depth`` mm deep or through all."""
    return _extrude("Pocket", depth, bool(through_all), both_directions, reverse, sketch, name, document)


def _dress_up(kind, edges, size_prop, size, fallback, name, document):
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b = model.body(doc)
    shape = model.solid(b)
    if shape is None:
        raise OpError(f"{b.Label} has no solid yet.")
    if not isinstance(edges, list) or not edges:
        raise OpError("edges must be a list of points [x, y, z], one on each edge (from get_geometry)")
    names = []
    for i, p in enumerate(edges):
        edge_name, _ = model.edge_at(shape, model.point(p, f"edges[{i}]"), f"edges[{i}]")
        if edge_name in names:
            raise OpError(f"edges[{i}] names the same edge as an earlier point.")
        names.append(edge_name)
    v0 = model.volume(doc)
    base = b.Tip   # the edges were found on this shape; the new feature becomes the tip
    feat = b.newObject(f"PartDesign::{kind}", kind)
    feat.Base = (base, names)
    setattr(feat, size_prop, size)
    reply = _finish(doc, feat, None, wanted, fallback, v0, kind)
    reply["edges"] = len(names)
    return reply


@op("fillet", modifies=True)
def fillet(edges, radius=2, name=None, document=None):
    """Rounds the edges that the points [x, y, z] lie on."""
    r = model.number(radius, "radius", positive=True)
    return _dress_up("Fillet", edges, "Radius", r, f"Fillet R{naming.length(r)}", name, document)


@op("chamfer", modifies=True)
def chamfer(edges, distance=2, name=None, document=None):
    """Bevels the edges that the points [x, y, z] lie on, ``distance`` mm each way."""
    d = model.number(distance, "distance", positive=True)
    return _dress_up("Chamfer", edges, "Size", d, f"Chamfer {naming.length(d)}", name, document)


@op("list_features")
def list_features(document=None):
    """The features of every body, in order, with their state."""
    doc = documents.find(document)
    out = []
    for b in model.bodies(doc):
        for o in b.Group:
            if o.TypeId.startswith("App::Origin"):
                continue
            entry = {"name": o.Label, "internal_name": o.Name, "type": o.TypeId.split("::")[-1], "body": b.Label,
                     "in_error": "Invalid" in o.State, "tip": o is b.Tip}
            if o.TypeId == "Sketcher::SketchObject":
                entry["definition"] = model.definition(o)["definition"]
            out.append(entry)
    return {"features": out}


@op("rename_feature", modifies=True)
def rename_feature(feature, name, document=None):
    """Renames a sketch or feature (its Label)."""
    doc = documents.find(document)
    obj = model.feature(doc, feature)
    n = naming.clean(name)
    if n is None:
        raise OpError("name is required")
    if n.casefold() != obj.Label.casefold() and n.casefold() in naming.taken(doc, skip=obj):
        raise OpError(f"Something named '{n}' already exists.")
    was = obj.Label
    obj.Label = n
    return {"renamed": was, "name": obj.Label}


@op("undo")
def undo(document=None):
    """Undoes the last change (one add-on call is one step)."""
    doc = documents.find(document)
    if not doc.UndoCount:
        raise OpError("Nothing to undo.")
    step = doc.UndoNames[0] if doc.UndoNames else None
    doc.undo()
    doc.recompute()
    return {"undone": step, "volume": round(model.volume(doc), 3)}
