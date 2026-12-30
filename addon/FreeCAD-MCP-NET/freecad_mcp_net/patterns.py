# SPDX-License-Identifier: MPL-2.0
"""Linear and circular patterns and mirrors of features (PartDesign LinearPattern, PolarPattern and Mirrored).

The features to copy are named as list_features gives them, and must be ones that add or remove material (pads,
pockets, holes, revolves). Directions, axes and planes are named the same way for all three: a plane of the part's
origin (Top, Front, Right, or XY, XZ, YZ), an origin axis (X, Y, Z), a datum plane or line by name, or 'edge:x,y,z' or
'face:x,y,z' for the edge or face of the part through that point. Copies that change nothing at all are an error, and
the call is undone; copies that change less than the originals did are reported in the notes.
"""

import Part

from . import documents, model, naming
from .registry import OpError, op

MAX_INSTANCES = 2000

_PLANES = {"top": "XY_Plane", "xy": "XY_Plane", "front": "XZ_Plane", "xz": "XZ_Plane", "right": "YZ_Plane", "yz": "YZ_Plane"}
_PLANE_NAMES = {"XY_Plane": "Top", "XZ_Plane": "Front", "YZ_Plane": "Right"}
_PLANE_NORMALS = {"XY_Plane": "Z_Axis", "XZ_Plane": "Y_Axis", "YZ_Plane": "X_Axis"}
_AXES = {"x": "X_Axis", "y": "Y_Axis", "z": "Z_Axis"}
_KINDS = {"PartDesign::LinearPattern": "Linear Pattern", "PartDesign::PolarPattern": "Circular Pattern",
          "PartDesign::Mirrored": "Mirror"}


def _local(obj, v):
    return obj.Placement.Rotation.multVec(v)


def _origin(b, role):
    return next(f for f in b.Origin.OriginFeatures if getattr(f, "Role", None) == role)


def _at(text, label):
    try:
        parts = [float(p) for p in text.split(",")]
    except ValueError:
        parts = []
    if len(parts) != 3:
        raise OpError(f"{label}: '{text}' needs a point x,y,z, for example 'face:10,0,5'.")
    return model.point(parts, label)


def resolve(doc, b, text, use, label):
    """A reference for a pattern or mirror: (link, description, vector), where ``use`` is "direction" (a line or a
    plane's normal), "axis" (a line to turn around) or "plane" (to mirror across). The vector is the direction FreeCAD
    copies along or turns about (None for a plane)."""
    import FreeCAD as App

    if not isinstance(text, str) or not text.strip():
        raise OpError(f"{label} is required.")
    raw = text.strip()
    key = raw.lower().replace(" ", "").replace("_", "").replace("plane", "").replace("axis", "")
    z, x = App.Vector(0, 0, 1), App.Vector(1, 0, 0)
    if key in _PLANES:
        role = _PLANES[key]
        if use == "axis":   # the axis through the origin normal to the plane, as in SolidWorks
            axis = _origin(b, _PLANE_NORMALS[role])
            return (axis, [""]), f"the {_PLANE_NORMALS[role][0]} axis (normal to {_PLANE_NAMES[role]})", _local(axis, x)
        plane = _origin(b, role)
        return (plane, [""]), f"the {_PLANE_NAMES[role]} plane", _local(plane, z) if use == "direction" else None
    if key in _AXES:
        if use == "plane":
            raise OpError(f"{label}: {raw} is an axis; mirror across a plane (Top, Front, Right, a datum plane or 'face:x,y,z').")
        axis = _origin(b, _AXES[key])
        return (axis, [""]), f"the {key.upper()} axis", _local(axis, x)
    lower = raw.lower()
    if lower.startswith(("edge:", "face:")):
        shape = model.solid(b)
        if shape is None:
            raise OpError(f"{b.Label} has no solid yet.")
        p = _at(raw[5:], label)
        if lower.startswith("edge:"):
            if use == "plane":
                raise OpError(f"{label}: mirror across a plane or a flat face, not an edge.")
            name, edge = model.edge_at(shape, p, label)
            if isinstance(edge.Curve, Part.Line):
                return (b.Tip, [name]), f"the straight edge through {model.vec(p)}", edge.Curve.Direction
            if use == "axis" and isinstance(edge.Curve, Part.Circle):
                return (b.Tip, [name]), f"the axis of the circular edge through {model.vec(p)}", edge.Curve.Axis
            raise OpError(f"{label}: the edge through {model.vec(p)} is not straight" + (" or circular." if use == "axis" else "."))
        name, face = model.face_at(shape, p, label)
        if use == "axis":
            if not isinstance(face.Surface, (Part.Cylinder, Part.Cone)):
                raise OpError(f"{label}: the face through {model.vec(p)} is not cylindrical or conical, so it has no axis.")
            circle = next((e for e in face.Edges if isinstance(e.Curve, Part.Circle)), None)
            index = next((i for i, e in enumerate(shape.Edges) if circle is not None and e.isSame(circle)), None)
            if index is None:
                raise OpError(f"{label}: could not find the axis of the face through {model.vec(p)}; name one of its circular edges instead.")
            return (b.Tip, [f"Edge{index + 1}"]), f"the axis of the round face through {model.vec(p)}", circle.Curve.Axis
        if not isinstance(face.Surface, Part.Plane):
            raise OpError(f"{label}: the face through {model.vec(p)} is not flat.")
        return (b.Tip, [name]), f"the flat face through {model.vec(p)}", face.Surface.Axis if use == "direction" else None
    found = model.by_name([o for o in doc.Objects if o.TypeId in ("PartDesign::Plane", "PartDesign::Line", "App::Plane", "App::Line")], raw)
    if found is None:
        raise OpError(f"{label}: unknown reference '{raw}'. Use Top, Front or Right, X, Y or Z, a datum plane or line by name, "
                      "or 'edge:x,y,z' or 'face:x,y,z' with a point from get_geometry.")
    is_plane = found.TypeId.endswith("Plane")
    if use == "axis" and is_plane:
        raise OpError(f"{label}: {found.Label} is a plane; turn around an axis, an edge or a round face.")
    if use == "plane" and not is_plane:
        raise OpError(f"{label}: {found.Label} is a line; mirror across a plane.")
    vector = None if use == "plane" else _local(found, z if found.TypeId.startswith("PartDesign") or is_plane else x)
    return (found, [""]), f"{'plane' if is_plane else 'line'} {found.Label}", vector


def _seeds(doc, b, features):
    if isinstance(features, str):
        features = [features]
    if not isinstance(features, list) or not features:
        raise OpError("features must be a list of feature names from list_features, e.g. [\"Pocket 5mm\"].")
    found = []
    for name in features:
        f = model.feature(doc, name)
        if f.getParentGeoFeatureGroup() is not b:
            raise OpError(f"{f.Label} is not in {b.Label}.")
        if not f.isDerivedFrom("PartDesign::FeatureAddSub"):
            hint = " Pattern the feature built from it." if f.TypeId == "Sketcher::SketchObject" else ""
            if f.TypeId in _KINDS:
                hint = (" FreeCAD cannot copy a pattern or mirror again; copy its originals instead ("
                        + ", ".join(o.Label for o in f.Originals) + ").")
            raise OpError(f"{f.Label} is a {f.TypeId.split('::')[-1]}; only features that add or remove material (pads, pockets, "
                          f"holes, revolves) can be copied.{hint}")
        if getattr(f, "Suppressed", False):
            raise OpError(f"{f.Label} is suppressed.")
        if f in found:
            raise OpError(f"{f.Label} is named twice.")
        found.append(f)
    order = {o: i for i, o in enumerate(b.Group)}
    return sorted(found, key=lambda f: order[f])


def _seed_change(seeds):
    """How much the originals changed the part's volume, for comparing with the copies."""
    total = 0.0
    for f in seeds:
        base = f.BaseFeature
        before = base.Shape.Volume if base is not None and not base.Shape.isNull() else 0.0
        total += abs(f.Shape.Volume - before)
    return total


def default_name(feat):
    kind = _KINDS.get(feat.TypeId)
    if feat.TypeId == "PartDesign::LinearPattern":
        n1, n2 = feat.Occurrences, feat.Occurrences2 if feat.Direction2 else 1
        s1 = feat.Length.Value / (n1 - 1) if n1 > 1 else 0
        name = f"{kind} {n1} x {naming.length(s1)}"
        if n2 > 1:
            name += f" by {n2} x {naming.length(feat.Length2.Value / (n2 - 1))}"
        return name
    if feat.TypeId == "PartDesign::PolarPattern":
        return f"{kind} {feat.Occurrences} over {naming.angle(feat.Angle.Value)}"
    if feat.TypeId == "PartDesign::Mirrored":
        return f"Mirror of {feat.Originals[0].Label}" if len(feat.Originals) == 1 else None
    return None


def _ref_text(link):
    if not link:
        return None
    obj, subs = link
    sub = subs[0] if subs else ""
    if sub:
        return f"{sub} of {obj.Label}"
    role = getattr(obj, "Role", None)
    return {"XY_Plane": "Top", "XZ_Plane": "Front", "YZ_Plane": "Right"}.get(role) or (role or obj.Label).replace("_Axis", "")


def settings(feat):
    out = {"seeds": [o.Label for o in feat.Originals]}
    if feat.TypeId == "PartDesign::LinearPattern":
        n1 = feat.Occurrences
        out["direction1"] = {"reference": _ref_text(feat.Direction), "count": n1, "reverse": bool(feat.Reversed),
                             "spacing": round(feat.Length.Value / (n1 - 1), 6) if n1 > 1 else 0}
        n2 = feat.Occurrences2 if feat.Direction2 else 1
        if n2 > 1:
            out["direction2"] = {"reference": _ref_text(feat.Direction2), "count": n2, "reverse": bool(feat.Reversed2),
                                 "spacing": round(feat.Length2.Value / (n2 - 1), 6)}
        out["instances"] = n1 * n2
    elif feat.TypeId == "PartDesign::PolarPattern":
        out.update({"axis": _ref_text(feat.Axis), "count": feat.Occurrences, "angle": round(feat.Angle.Value, 6),
                    "reverse": bool(feat.Reversed), "instances": feat.Occurrences})
    elif feat.TypeId == "PartDesign::Mirrored":
        out["plane"] = _ref_text(feat.MirrorPlane)
    return out


def _finish(doc, b, feat, seeds, copies, wanted, v0, what, hint):
    b.Tip = feat   # a pattern made empty is taken for part of a MultiTransform, so the body does not move its tip to it
    doc.recompute()
    if "Invalid" in feat.State or feat.Shape.isNull():
        raise OpError(f"{what} failed: {feat.getStatusString()}. {hint}", "feature_error")
    label = naming.apply(doc, feat, wanted, default_name(feat))
    v1 = model.volume(doc)
    change = v1 - v0
    if abs(change) < 1e-6:
        raise OpError(f"{what} changed nothing: the copies may lie outside the part, on top of one another, or on material "
                      f"already added or removed. {hint}", "no_change")
    notes = []
    expected = _seed_change(seeds) * copies
    if expected > 1e-6 and abs(change) < expected * (1 - 1e-6):
        notes.append(f"The copies changed the volume by {abs(change):.3f} mm³, less than the {expected:.3f} mm³ the originals "
                     "would give at full size: some copies are partly off the part or overlap. Check with get_view.")
    reply = {"feature": label, "type": feat.TypeId.split("::")[-1], "seeds": [f.Label for f in seeds],
             "volume_before": round(v0, 3), "volume_after": round(v1, 3), "volume_change": round(change, 3)}
    if notes:
        reply["notes"] = notes
    return reply


def _start(document, name, features):
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b = model.body(doc)
    if model.solid(b) is None:
        raise OpError(f"{b.Label} has no solid yet.")
    seeds = _seeds(doc, b, features)
    return doc, wanted, b, seeds, model.volume(doc)


def _count(value, label, low):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or not low <= value <= 1000:
        raise OpError(f"{label} must be a whole number from {low} to 1000.")
    return int(value)


@op("linear_pattern", modifies=True)
def linear_pattern(features, direction, count, spacing=None, reverse=False, direction2=None, count2=1, spacing2=None,
                   reverse2=False, name=None, document=None):
    """Copies features in a line or, with a second direction, a grid; ``count`` includes the original and ``spacing``
    is the distance between neighbours."""
    n1, n2 = _count(count, "count", 1), _count(count2, "count2", 1)
    if n2 > 1 and not direction2:
        raise OpError("count2 above 1 needs direction2.")
    two = bool(direction2) and n2 > 1
    if n1 * (n2 if two else 1) < 2:
        raise OpError("The pattern needs at least 2 instances: count, or count2 with direction2, must be at least 2.")
    if n1 * n2 > MAX_INSTANCES:
        raise OpError(f"At most {MAX_INSTANCES} instances.")
    s1 = model.number(spacing, "spacing", positive=True) if n1 > 1 else 0.0
    s2 = model.number(spacing2, "spacing2", positive=True) if two else 0.0
    doc, wanted, b, seeds, v0 = _start(document, name, features)
    d1, about1, v1 = resolve(doc, b, direction, "direction", "direction")
    d2, about2, v2 = resolve(doc, b, direction2, "direction", "direction2") if two else (None, None, None)
    feat = b.newObject("PartDesign::LinearPattern", "LinearPattern")
    feat.Originals = seeds
    # Extent mode: FreeCAD 26.3's Spacing mode ignores the second direction's spacing, so give the overall length
    feat.Direction, feat.Mode, feat.Occurrences, feat.Reversed = d1, "Extent", n1, bool(reverse)
    feat.Length = s1 * (n1 - 1) if n1 > 1 else 1.0
    if two:
        feat.Direction2, feat.Mode2, feat.Occurrences2, feat.Reversed2 = d2, "Extent", n2, bool(reverse2)
        feat.Length2 = s2 * (n2 - 1)
    total = n1 * (n2 if two else 1)
    reply = _finish(doc, b, feat, seeds, total - 1, wanted, v0, "Linear pattern",
                    "Check the direction, count and spacing: the copies must reach the part, and must not land on each other.")

    def side(v, rev):
        return model.vec(-v if rev else v)

    reply["instances"] = total
    reply["direction1"] = {"reference": about1, "vector": side(v1, reverse), "count": n1, "spacing": s1, "reverse": bool(reverse)}
    if two:
        reply["direction2"] = {"reference": about2, "vector": side(v2, reverse2), "count": n2, "spacing": s2, "reverse": bool(reverse2)}
    return reply


@op("circular_pattern", modifies=True)
def circular_pattern(features, axis, count, angle=360, reverse=False, name=None, document=None):
    """Copies features around an axis, spread equally over ``angle`` degrees (360 = all the way round)."""
    n = _count(count, "count", 2)
    a = model.number(angle, "angle", positive=True)
    if a > 360:
        raise OpError("angle must be more than 0 and at most 360 degrees.")
    doc, wanted, b, seeds, v0 = _start(document, name, features)
    ref, about, vector = resolve(doc, b, axis, "axis", "axis")
    feat = b.newObject("PartDesign::PolarPattern", "PolarPattern")
    feat.Originals = seeds
    feat.Axis, feat.Mode, feat.Angle, feat.Occurrences, feat.Reversed = ref, "Extent", a, n, bool(reverse)
    reply = _finish(doc, b, feat, seeds, n - 1, wanted, v0, "Circular pattern",
                    "Check the axis, count and angle: the copies must reach the part, and must not land on each other.")
    reply.update({"instances": n, "axis": about, "axis_vector": model.vec(-vector if reverse else vector), "angle": a,
                  "angle_between": round(a / n if a >= 360 - 1e-9 else a / (n - 1), 6), "reverse": bool(reverse)})
    return reply


@op("mirror_features", modifies=True)
def mirror_features(features, plane, name=None, document=None):
    """Mirrors features across a plane or a flat face of the part."""
    doc, wanted, b, seeds, v0 = _start(document, name, features)
    ref, about, _ = resolve(doc, b, plane, "plane", "plane")
    feat = b.newObject("PartDesign::Mirrored", "Mirrored")
    feat.Originals = seeds
    feat.MirrorPlane = ref
    reply = _finish(doc, b, feat, seeds, 1, wanted, v0, "Mirror", "Check the plane: the mirrored copy must meet the part.")
    reply["plane"] = about
    return reply
