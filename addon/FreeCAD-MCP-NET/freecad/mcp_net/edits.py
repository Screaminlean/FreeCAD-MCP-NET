# SPDX-License-Identifier: MPL-2.0
"""Changing features that exist: read their settings, change an extrude's end condition, a fillet's or chamfer's edges
and size, and suppress or unsuppress features.

A feature that still has the name the add-on gave it ("Pad 10mm") is renamed to match its new settings ("Pad 25mm");
a name chosen by the user is kept. Edges and faces are named by a point on them, found in the part as it is before the
feature (its base), because that is the shape a fillet's edges and an up-to-face's face belong to.
"""

from . import documents, model, naming
from . import features as feats
from .inspection import _point_on
from .registry import OpError, op

_EXTRUDES = ("PartDesign::Pad", "PartDesign::Pocket")
_DRESS_UPS = ("PartDesign::Fillet", "PartDesign::Chamfer")
_CONDITIONS = {"Length": "blind", "ThroughAll": "through_all", "UpToFirst": "up_to_next", "UpToLast": "up_to_last",
               "UpToFace": "up_to_surface", "TwoLengths": "two_lengths", "UpToShape": "up_to_shape"}


def _target(doc, name, kinds=None):
    obj = model.feature(doc, name)
    if kinds and obj.TypeId not in kinds:
        what = {_EXTRUDES: "an extrude or cut (Pad or Pocket)", _DRESS_UPS: "a fillet or chamfer"}.get(kinds, "a feature")
        raise OpError(f"{obj.Label} is a {obj.TypeId.split('::')[-1]}, not {what}.")
    return obj


def _base_shape(feat):
    base = feat.BaseFeature
    if base is None or base.Shape.isNull() or not base.Shape.Solids:
        return None, None
    return base, base.Shape


def _extrude_settings(feat):
    condition = _CONDITIONS.get(feat.Type, feat.Type)
    if condition == "blind" and feats.symmetric(feat):
        condition = "mid_plane"
    out = {"end_condition": condition, "reverse": bool(feat.Reversed),
           "sketch": feat.Profile[0].Label if feat.Profile else None}
    if feat.Type in ("Length", "TwoLengths"):
        out["depth"] = round(feat.Length.Value, 6)
    if feat.Type == "UpToFace" and feat.UpToFace:
        obj, subs = feat.UpToFace
        if subs:
            out["up_to_face"] = model.vec(_point_on(obj.Shape.getElement(subs[0])))
    return out


def _dress_up_settings(feat):
    base, names = feat.Base if feat.Base else (None, [])
    out = {"edges": [{"id": n, "point": model.vec(_mid(base.Shape.getElement(n)))} for n in names] if base else []}
    if feat.TypeId == "PartDesign::Fillet":
        out["radius"] = round(feat.Radius.Value, 6)
    else:
        out["distance"] = round(feat.Size.Value, 6)
    return out


def _mid(edge):
    a, b = edge.ParameterRange
    return edge.valueAt((a + b) / 2)


def _revolve_settings(feat):
    ref = feat.ReferenceAxis
    axis = None
    if ref:
        obj, subs = ref
        sub = subs[0] if subs else ""
        axis = {"H_Axis": "H", "V_Axis": "V"}.get(sub) or (f"centerline {int(sub[4:]) + 1}" if sub.startswith("Axis") else
                                                              getattr(obj, "Role", obj.Label).replace("_Axis", ""))
    return {"angle": round(feat.Angle.Value, 6), "axis": axis, "reverse": bool(feat.Reversed),
            "both_directions": feats.symmetric(feat), "sketch": feat.Profile[0].Label if feat.Profile else None}


def _settings(feat):
    if feat.TypeId == "PartDesign::Hole":
        from .holes import settings

        return settings(feat)
    if feat.TypeId in ("PartDesign::AdditivePipe", "PartDesign::SubtractivePipe"):
        return {"path": feat.Spine[0].Label if feat.Spine else None, "profile": feat.Profile[0].Label if feat.Profile else None,
                "cut": feat.TypeId.endswith("SubtractivePipe")}
    if feat.TypeId in ("PartDesign::AdditiveLoft", "PartDesign::SubtractiveLoft"):
        return {"profiles": ([feat.Profile[0].Label] if feat.Profile else []) + [s[0].Label if isinstance(s, tuple) else s.Label for s in feat.Sections],
                "closed": bool(feat.Closed), "ruled": bool(feat.Ruled), "cut": feat.TypeId.endswith("SubtractiveLoft")}
    if feat.TypeId == "PartDesign::Plane":
        from .planes import settings as plane_settings

        return plane_settings(feat)
    if feat.TypeId in ("PartDesign::LinearPattern", "PartDesign::PolarPattern", "PartDesign::Mirrored"):
        from .patterns import settings as pattern_settings

        return pattern_settings(feat)
    if feat.TypeId in ("PartDesign::Revolution", "PartDesign::Groove"):
        return _revolve_settings(feat)
    if feat.TypeId in _EXTRUDES:
        return _extrude_settings(feat)
    if feat.TypeId in _DRESS_UPS:
        return _dress_up_settings(feat)
    return {}


def _rename_if_default(doc, feat, old_default, notes):
    new = feats.default_name(feat)
    if new and old_default != new and naming.follows(feat.Label, old_default):
        was = feat.Label
        feat.Label = naming.unique(new, naming.taken(doc, skip=feat))
        notes.append(f"Renamed '{was}' to '{feat.Label}' to match its new settings.")


def _changed(doc, feat, before, old_default, v0, notes):
    doc.recompute()
    if "Invalid" in feat.State:
        raise OpError(f"FreeCAD cannot build {feat.Label} with those settings: {feat.getStatusString()}", "feature_error")
    _rename_if_default(doc, feat, old_default, notes)
    v1 = model.volume(doc)
    reply = {"feature": feat.Label, "before": before, "after": _settings(feat),
             "volume_before": round(v0, 3), "volume_after": round(v1, 3), "volume_change": round(v1 - v0, 3)}
    if notes:
        reply["notes"] = notes
    return reply


@op("get_feature_parameters")
def get_feature_parameters(feature, document=None):
    """A feature's settings: for extrudes the end condition, depth, reverse and face; for fillets and chamfers their
    size and edges (each with a point on the edge, in the part before the feature)."""
    doc = documents.find(document)
    feat = model.feature(doc, feature)
    return dict({"feature": feat.Label, "type": feat.TypeId.split("::")[-1],
                 "suppressed": bool(getattr(feat, "Suppressed", False)), "in_error": "Invalid" in feat.State},
                **_settings(feat))


@op("edit_extrude", modifies=True)
def edit_extrude(feature, end_condition=None, depth=None, up_to_face=None, reverse=None, document=None):
    """Changes an extrude's (Pad) or cut's (Pocket) end condition: blind, mid_plane (depth is the total), through_all
    (cuts only), up_to_next or up_to_surface (a face point ``up_to_face``); ``depth`` and ``reverse``. Only what is given
    changes."""
    doc = documents.find(document)
    feat = _target(doc, feature, _EXTRUDES)
    before, old_default, v0 = _extrude_settings(feat), feats.default_name(feat), model.volume(doc)
    if end_condition is None and depth is None and up_to_face is None and reverse is None:
        raise OpError("Nothing to change: give end_condition, depth, up_to_face or reverse.")
    notes = []
    condition = before["end_condition"] if end_condition is None else str(end_condition).strip().lower()
    allowed = ("blind", "mid_plane", "through_all", "up_to_next", "up_to_surface")
    if condition not in allowed:
        raise OpError(f"Unknown end_condition '{end_condition}'. Use {', '.join(allowed)}.")
    if condition == "through_all" and feat.TypeId == "PartDesign::Pad":
        raise OpError("through_all is for cuts. For an extrude use up_to_next, or blind with a depth.")
    if depth is not None:
        if condition not in ("blind", "mid_plane"):
            raise OpError(f"depth is used only with blind or mid_plane, not {condition}.")
        feat.Length = model.number(depth, "depth", positive=True)
    if up_to_face is not None and condition != "up_to_surface":
        raise OpError("up_to_face is used only with end_condition up_to_surface.")

    if condition in ("blind", "mid_plane"):
        feat.Type = "Length"
        feats.set_symmetric(feat, condition == "mid_plane")
    else:
        feats.set_symmetric(feat, False)
        feat.Type = {"through_all": "ThroughAll", "up_to_next": "UpToFirst", "up_to_surface": "UpToFace"}[condition]
        if condition == "up_to_surface":
            if up_to_face is None and before["end_condition"] != "up_to_surface":
                raise OpError("up_to_surface needs up_to_face: a point [x, y, z] on the face to end at (from get_geometry).")
            if up_to_face is not None:
                base, shape = _base_shape(feat)
                if shape is None:
                    raise OpError(f"{feat.Label} is the first solid feature, so there is no face for it to end at.")
                face_name, _ = model.face_at(shape, model.point(up_to_face, "up_to_face"), "up_to_face")
                feat.UpToFace = (base, [face_name])
    if reverse is not None:
        feat.Reversed = bool(reverse)
    return _changed(doc, feat, before, old_default, v0, notes)


@op("edit_fillet_edges", modifies=True)
def edit_fillet_edges(feature, add=None, remove=None, radius=None, distance=None, document=None):
    """Adds edges to or removes edges from a fillet or chamfer (points [x, y, z] on the edges, in the part before the
    feature, as get_feature_parameters lists them), and changes a fillet's radius or a chamfer's distance."""
    doc = documents.find(document)
    feat = _target(doc, feature, _DRESS_UPS)
    is_fillet = feat.TypeId == "PartDesign::Fillet"
    if not any(v is not None for v in (add, remove, radius, distance)):
        raise OpError("Nothing to change: give add, remove, " + ("radius." if is_fillet else "distance."))
    if radius is not None and not is_fillet:
        raise OpError(f"{feat.Label} is a chamfer: change its size with distance, not radius.")
    if distance is not None and is_fillet:
        raise OpError(f"{feat.Label} is a fillet: change its size with radius, not distance.")
    before, old_default, v0 = _dress_up_settings(feat), feats.default_name(feat), model.volume(doc)
    base, names = feat.Base
    names = list(names)
    shape = base.Shape
    for label, points in (("add", add), ("remove", remove)):
        if points is not None and (not isinstance(points, list) or not points):
            raise OpError(f"{label} must be a list of points [x, y, z]")
    for i, p in enumerate(remove or []):
        edge_name, _ = model.edge_at(shape, model.point(p, f"remove[{i}]"), f"remove[{i}]")
        if edge_name not in names:
            raise OpError(f"remove[{i}] is on an edge {feat.Label} does not use. Its edges are in get_feature_parameters.")
        names.remove(edge_name)
    for i, p in enumerate(add or []):
        edge_name, _ = model.edge_at(shape, model.point(p, f"add[{i}]"), f"add[{i}]")
        if edge_name in names:
            raise OpError(f"add[{i}] is on an edge {feat.Label} already uses.")
        names.append(edge_name)
    if not names:
        raise OpError(f"That would leave {feat.Label} with no edges. Suppress it instead, or keep at least one edge.")
    feat.Base = (base, names)
    if radius is not None:
        feat.Radius = model.number(radius, "radius", positive=True)
    if distance is not None:
        feat.Size = model.number(distance, "distance", positive=True)
    return _changed(doc, feat, before, old_default, v0, [])


@op("suppress_features", modifies=True)
def suppress_features(features, suppress=True, document=None):
    """Suppresses (or unsuppresses) features by name. A feature built on the geometry of one being suppressed (a fillet
    on its edges, say) would fail, so it is suppressed too, and the reply lists it."""
    doc = documents.find(document)
    if not isinstance(features, list) or not features:
        raise OpError("features must be a list of feature names")
    targets = []
    for name in features:
        obj = model.feature(doc, name)
        if not hasattr(obj, "Suppressed"):
            raise OpError(f"{obj.Label} ({obj.TypeId.split('::')[-1]}) cannot be suppressed.")
        if obj not in targets:
            targets.append(obj)
    v0 = model.volume(doc)
    changed = [o.Label for o in targets if bool(o.Suppressed) != bool(suppress)]
    for o in targets:
        o.Suppressed = bool(suppress)
    doc.recompute()
    also = []
    if suppress:
        for _ in range(len(doc.Objects)):   # suppress what breaks, until nothing more does
            broken = [o for o in doc.Objects if hasattr(o, "Suppressed") and not o.Suppressed and "Invalid" in o.State]
            # FreeCAD does not recompute the features of a sketch that failed (one on a face that is now gone), so they
            # are not marked invalid: suppress them too
            for sk in model.sketches(doc):
                if "Invalid" in sk.State:
                    broken += [u for u in model.users(sk) if hasattr(u, "Suppressed") and not u.Suppressed and u not in broken]
            if not broken:
                break
            for o in broken:
                o.Suppressed = True
                also.append(o.Label)
            doc.recompute()
    still = [o.Label for o in doc.Objects if getattr(o, "Suppressed", False)]
    idle = [o.Label for o in model.sketches(doc) if model.inactive(o)]
    v1 = model.volume(doc)
    reply = {"suppress": bool(suppress), "changed": changed, "also_suppressed": also, "suppressed_now": still,
             "inactive_sketches": idle,
             "volume_before": round(v0, 3), "volume_after": round(v1, 3), "volume_change": round(v1 - v0, 3)}
    if not changed and not also:
        reply["notes"] = ["Nothing changed: those features were already " + ("suppressed." if suppress else "unsuppressed.")]
    return reply
