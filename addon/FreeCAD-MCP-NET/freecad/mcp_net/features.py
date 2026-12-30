# SPDX-License-Identifier: MPL-2.0
"""PartDesign features: pad, pocket, fillet, chamfer and shell, plus listing, renaming and undo.

Each feature reply gives the feature's name and the part's volume before and after, so a feature that changed nothing
(a pocket that misses the part, say) shows. A feature that comes out in error is undone with the rest of the call.
"""

import FreeCAD as App
import Part

from . import documents, model, naming
from .registry import OpError, op, step_label


def symmetric(feat):
    """Whether a pad or pocket runs half each way from its sketch."""
    if "SideType" in feat.PropertiesList:   # FreeCAD 26.x replaced Midplane with SideType
        return feat.SideType == "Symmetric"
    return bool(getattr(feat, "Midplane", False))


def set_symmetric(feat, on):
    if "SideType" in feat.PropertiesList:
        feat.SideType = "Symmetric" if on else "One side"
    else:
        feat.Midplane = bool(on)


def default_name(feat):
    """The name the add-on gives a feature made without one, from its current settings ("Pad 10mm", "Fillet R2mm"),
    or None for a kind of feature it does not name."""
    kind = feat.TypeId.split("::")[-1]
    if kind in ("Pad", "Pocket"):
        size = {"ThroughAll": "Through All", "UpToFirst": "Up To Next", "UpToLast": "Up To Last",
                "UpToFace": "Up To Face"}.get(feat.Type)
        if size is not None:
            return f"{kind} {size}"
        return f"{kind} {naming.length(feat.Length.Value)}{' Mid-Plane' if symmetric(feat) else ''}"
    if kind in ("Revolution", "Groove"):
        return f"{'Revolve' if kind == 'Revolution' else 'Revolve Cut'} {naming.angle(feat.Angle.Value)}"
    if kind == "Hole":
        from .holes import default_name as hole_name   # holes imports this module

        return hole_name(feat)
    if kind in ("LinearPattern", "PolarPattern", "Mirrored"):
        from .patterns import default_name as pattern_name

        return pattern_name(feat)
    if kind == "Fillet":
        return f"Fillet R{naming.length(feat.Radius.Value)}"
    if kind == "Chamfer":
        return f"Chamfer {naming.length(feat.Size.Value)}"
    return None


def _profile(doc, sketch):
    s = model.sketch(doc, sketch, unused=sketch is None)
    used = model.users(s)
    if used:
        raise OpError(f"{s.Label} is already used by {', '.join(u.Label for u in used)}. Draw a new sketch.")
    b = s.getParentGeoFeatureGroup()
    if b is None or b.TypeId != "PartDesign::Body":
        raise OpError(f"{s.Label} is not in a body.")
    return s, b


_HINTS = {"Pocket": " that overlaps the part.", "Revolution": " on one side of the axis (it may touch it).",
          "Groove": " on one side of the axis (it may touch it), that overlaps the part."}


def _finish(doc, feat, s, wanted, fallback, v0, what, role="Sketch"):
    doc.recompute()
    if "Invalid" in feat.State or feat.Shape.isNull():
        raise OpError(f"{what} failed: {feat.getStatusString()}. Check that the sketch is a closed profile"
                      + _HINTS.get(what, "."), "feature_error")
    notes = []
    label = naming.apply(doc, feat, wanted, fallback)
    naming.name_sketch(doc, s, wanted, role, notes)
    if s is not None:
        model.hide_sketch(s)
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
    else:
        feat.Length = model.number(depth, "depth", positive=True)
    set_symmetric(feat, both_directions)
    feat.Reversed = bool(reverse)
    return _finish(doc, feat, s, wanted, default_name(feat), v0, kind)


@op("pad", modifies=True)
def pad(depth=10, both_directions=False, reverse=False, sketch=None, name=None, document=None):
    """Extrudes a sketch (default: the newest unused one) into a solid, ``depth`` mm along its normal (half each way
    with ``both_directions``)."""
    return _extrude("Pad", depth, False, both_directions, reverse, sketch, name, document)


@op("pocket", modifies=True)
def pocket(depth=10, through_all=False, both_directions=False, reverse=False, sketch=None, name=None, document=None):
    """Cuts a sketch (default: the newest unused one) into the solid, ``depth`` mm deep or through all."""
    return _extrude("Pocket", depth, bool(through_all), both_directions, reverse, sketch, name, document)


_ORIGIN_AXES = {"x": "X_Axis", "y": "Y_Axis", "z": "Z_Axis"}


def _revolve_axis(s, b, axis):
    """The axis a revolve turns around: a centerline of its sketch (the only one by default, or "centerline N"), the
    sketch's own horizontal or vertical axis ("H", "V"), or an axis of the part's origin ("X", "Y", "Z")."""
    lines = [i for i, g in enumerate(s.Geometry) if s.getConstruction(i) and isinstance(g, Part.LineSegment)]
    key = None if axis is None else str(axis).strip().lower().replace("_axis", "").replace(" ", "")
    if key in (None, "", "centerline"):
        if len(lines) == 1:
            return (s, ["Axis0"]), "the sketch's centerline"
        if not lines:
            raise OpError(f"{s.Label} has no centerline to revolve around. Draw one with draw_shapes (type centerline), "
                          "or give axis: H or V (the sketch's own axes), or X, Y or Z (the part's).")
        raise OpError(f"{s.Label} has {len(lines)} centerlines: give axis \"centerline 1\" to \"centerline {len(lines)}\", in the order drawn.")
    if key.startswith("centerline") and key[10:].isdigit():
        n = int(key[10:])
        if not 1 <= n <= len(lines):
            raise OpError(f"{s.Label} has {len(lines)} centerline(s); there is no centerline {n}.")
        return (s, [f"Axis{n - 1}"]), f"centerline {n}"
    if key in ("h", "horizontal"):
        return (s, ["H_Axis"]), "the sketch's horizontal axis"
    if key in ("v", "vertical"):
        return (s, ["V_Axis"]), "the sketch's vertical axis"
    if key in _ORIGIN_AXES:
        role = _ORIGIN_AXES[key]
        return (next(f for f in b.Origin.OriginFeatures if getattr(f, "Role", None) == role), [""]), f"the part's {role.replace('_', ' ')}"
    raise OpError(f"Unknown axis '{axis}'. Use centerline (default), centerline N, H, V, X, Y or Z.")


@op("revolve", modifies=True)
def revolve(angle=360, cut=False, reverse=False, both_directions=False, axis=None, sketch=None, name=None, document=None):
    """Revolves a closed sketch profile around an axis, adding material (Revolution) or cutting it (Groove)."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    a = model.number(angle, "angle", positive=True)
    if a > 360:
        raise OpError("angle must be more than 0 and at most 360 degrees")
    s, b = _profile(doc, sketch)
    kind = "Groove" if cut else "Revolution"
    if cut and model.solid(b) is None:
        raise OpError(f"{b.Label} has no solid yet to cut. Revolve without cut first.")
    ref, about = _revolve_axis(s, b, axis)
    v0 = model.volume(doc)
    feat = b.newObject(f"PartDesign::{kind}", "RevolveCut" if cut else "Revolve")
    feat.Profile = s
    feat.ReferenceAxis = ref
    feat.Angle = a
    set_symmetric(feat, both_directions and a < 360)
    feat.Reversed = bool(reverse)
    reply = _finish(doc, feat, s, wanted, default_name(feat), v0, kind)
    reply["axis"] = about
    reply["angle"] = a
    return reply


def _dress_up(kind, edges, size_prop, size, name, document):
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
    reply = _finish(doc, feat, None, wanted, default_name(feat), v0, kind)
    reply["edges"] = len(names)
    return reply


@op("fillet", modifies=True)
def fillet(edges, radius=2, name=None, document=None):
    """Rounds the edges that the points [x, y, z] lie on."""
    r = model.number(radius, "radius", positive=True)
    return _dress_up("Fillet", edges, "Radius", r, name, document)


@op("chamfer", modifies=True)
def chamfer(edges, distance=2, name=None, document=None):
    """Bevels the edges that the points [x, y, z] lie on, ``distance`` mm each way."""
    d = model.number(distance, "distance", positive=True)
    return _dress_up("Chamfer", edges, "Size", d, name, document)


@op("shell", modifies=True)
def shell(thickness, faces=None, outward=False, name=None, document=None):
    """Hollows the part to walls ``thickness`` thick (sharp corners), as SolidWorks' Shell does. With ``faces``, points
    [x, y, z] on faces to leave open, it is PartDesign Thickness; without, the part becomes a closed hollow body: a
    PartDesign Boolean cutting out a copy of the part offset by the thickness (Part Offset). Walls are inside the part's
    faces, or outside them with ``outward``."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    t = model.number(thickness, "thickness", positive=True)
    b = model.body(doc)
    shape = model.solid(b)
    if shape is None:
        raise OpError(f"{b.Label} has no solid yet.")
    if faces is None:
        faces = []
    if not isinstance(faces, list) or len(faces) > 20:
        raise OpError("faces must be a list of up to 20 points [x, y, z], one on each face to leave open (from get_geometry); "
                      "leave it out for a closed hollow body.")
    names = []
    for i, p in enumerate(faces):
        n, _ = model.face_at(shape, model.point(p, f"faces[{i}]"), f"faces[{i}]")
        if n in names:
            raise OpError(f"faces[{i}] names the same face as an earlier point.")
        names.append(n)
    v0 = model.volume(doc)
    base = b.Tip
    fallback = f"Shell {naming.length(t)}"
    if names:
        feat = b.newObject("PartDesign::Thickness", "Shell")
        feat.Base = (base, names)
        feat.Value = t
        feat.Mode = "Skin"
        feat.Join = "Intersection"
        feat.Reversed = not outward   # FreeCAD's Reversed puts the walls inside the faces
        reply = _finish(doc, feat, None, wanted, fallback, v0, "Shell")
    else:
        helpers = []
        if outward:   # grow the part by the thickness, then cut out the part as it was
            grown = doc.addObject("Part::Offset", "ShellOuter")
            grown.Source, grown.Value, grown.Mode, grown.Join, grown.Fill = base, t, "Skin", "Intersection", False
            fuse = b.newObject("PartDesign::Boolean", "ShellGrow")
            fuse.Type = "Fuse"
            fuse.Group = [grown]
            cavity = doc.addObject("Part::Refine", "ShellCavity")
            cavity.Source = base
            helpers += [grown, cavity, fuse]
        else:
            cavity = doc.addObject("Part::Offset", "ShellCavity")
            cavity.Source, cavity.Value, cavity.Mode, cavity.Join, cavity.Fill = base, -t, "Skin", "Intersection", False
            helpers.append(cavity)
        feat = b.newObject("PartDesign::Boolean", "Shell")
        feat.Type = "Cut"
        feat.Group = [cavity]
        doc.recompute()
        for h in helpers:
            if "Invalid" in h.State or h.Shape.isNull() or (h.isDerivedFrom("Part::Offset") and not h.Shape.Solids):
                raise OpError(f"FreeCAD could not offset {b.Label} by {naming.length(t)}: walls that thick may not fit "
                              "(try thinner).", "feature_error")
            model.hide(h)
        _mark_shell(helpers)
        reply = _finish(doc, feat, None, wanted, fallback, v0, "Shell")
    s = model.solid(b)
    if s is None or len(s.Solids) != 1 or abs(reply["volume_change"]) < 1e-6:
        raise OpError(f"FreeCAD could not shell {b.Label} to {naming.length(t)}: walls that thick may not fit (try thinner), "
                      "or the open faces leave nothing to hollow.", "feature_error")
    reply["faces_removed"] = len(names)
    reply["closed"] = not names
    reply["thickness"] = t
    reply["outward"] = bool(outward)
    return reply


def _mark_shell(objs):
    """Notes on a closed shell's helper objects that they belong to it (so a reader of the tree knows)."""
    for o in objs:
        if "MCPShellPart" not in o.PropertiesList:
            o.addProperty("App::PropertyBool", "MCPShellPart", "MCP", "Part of a closed shell made by the FreeCAD-MCP-NET add-on")
        o.MCPShellPart = True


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
                     "in_error": "Invalid" in o.State and not model.inactive(o),
                     "suppressed": bool(getattr(o, "Suppressed", False)), "tip": o is b.Tip}
            if o.TypeId == "Sketcher::SketchObject" and model.inactive(o):
                entry["inactive"] = True   # every feature using it is suppressed
            if o.TypeId == "Sketcher::SketchObject":
                entry["definition"] = model.definition(o)["definition"]
            if documents.gui_up() and getattr(o, "ViewObject", None) is not None:
                entry["visible"] = bool(o.ViewObject.Visibility)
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
    step = step_label(doc.UndoNames[0]) if doc.UndoNames else None
    doc.undo()
    doc.recompute()
    return {"undone": step, "volume": round(model.volume(doc), 3)}
