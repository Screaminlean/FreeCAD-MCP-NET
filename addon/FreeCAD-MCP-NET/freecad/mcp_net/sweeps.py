# SPDX-License-Identifier: MPL-2.0
"""Sweeps and lofts (PartDesign AdditivePipe and SubtractivePipe, AdditiveLoft and SubtractiveLoft).

A sweep moves a closed profile sketch along a path: a sketch (lines and arcs end to end, open or closed), or a 3D sketch
or helix from ``paths``. Sharp corners in the path are mitred. With
``circle_diameter`` instead of a profile, the add-on draws the round profile itself: a fully defined circle in a sketch
attached at the start of the path, normal to it. A loft joins two or more closed profile sketches, each on its own plane,
in the order given. A feature that would leave the body as two separate solids is refused, as is a cut that removes
nothing; either way the call is undone.

SolidWorks' twist, guide curves and both-ways sweeps have no PartDesign equivalent (a pipe's auxiliary spine sets the
profile's orientation, not its size, and a loft takes no guides), so they are not offered.
"""

import FreeCAD as App
import Part
import Sketcher

from . import documents, model, naming, paths
from .registry import OpError, op


def _sketch(doc, name, label, taken):
    if not isinstance(name, str) or not name.strip():
        raise OpError(f"{label} is required: the name of a sketch, from list_features.")
    s = model.sketch(doc, name.strip())
    if s in taken:
        raise OpError(f"{s.Label} is named twice. Each input needs its own sketch.")
    used = model.users(s)
    if used:
        raise OpError(f"{s.Label} is already used by {', '.join(u.Label for u in used)}. Draw a new sketch.")
    taken.append(s)
    return s


def _path(doc, name, taken):
    """The path to sweep along: a sketch, a 3D sketch or a helix."""
    if isinstance(name, str) and name.strip():
        found = paths.find(doc, name.strip())
        if found is not None:
            used = model.users(found)
            if used:
                raise OpError(f"{found.Label} is already used by {', '.join(u.Label for u in used)}. Make a new one.")
            if not found.Shape.Edges:
                raise OpError(f"{found.Label} is empty: draw in it with draw_3d_shapes.")
            if not paths.chain(found.Shape.Edges)[0]:
                raise OpError(f"{found.Label}'s shapes do not join end to end into one chain, so there is no one path to sweep "
                              "along. Draw a new 3D sketch whose shapes each start where the last one ended.")
            taken.append(found)
            return found
    return _sketch(doc, name, "path", taken)


def _body(sketches):
    bodies = {s.getParentGeoFeatureGroup() for s in sketches}
    if len(bodies) != 1 or next(iter(bodies)) is None or next(iter(bodies)).TypeId != "PartDesign::Body":
        raise OpError("The sketches must all be in the same body.")
    return next(iter(bodies))


def _check_cut(b, cut, what):
    if cut and model.solid(b) is None:
        raise OpError(f"{b.Label} has no solid yet to cut. Make the {what} without cut first.")


def _finish(doc, b, feat, wanted, fallback, v0, what, hint, sketches, cut, made=None):
    """Checks and names a new sweep or loft. ``sketches`` are (sketch, role) pairs, named after a feature given a name;
    ``made`` is a sketch the add-on drew itself, always named after the feature."""
    doc.recompute()
    if "Invalid" in feat.State or feat.Shape.isNull():
        raise OpError(f"{what} failed: {feat.getStatusString()}. {hint}", "feature_error")
    if not feat.Shape.isValid():
        raise OpError(f"{what} made a broken solid, which usually means the path kinks or the profile folds into itself. {hint}",
                      "feature_error")
    shape = model.solid(b)
    if shape is not None and len(shape.Solids) > 1:
        raise OpError(f"The {what.lower()} does not meet the part, so the body would be two separate solids. {hint}", "feature_error")
    v1 = model.volume(doc)
    if cut and abs(v1 - v0) < 1e-9:
        raise OpError(f"The {what.lower()} cut nothing: it lies outside the part. {hint}", "no_change")
    added = getattr(feat, "AddSubShape", None)
    if not cut and v0 > 0 and v1 - v0 < 1e-9 and added is not None and not added.isNull() and added.Volume > 1e-6:
        raise OpError(f"The {what.lower()} added nothing: FreeCAD could not join it to the part, which happens where it meets "
                      "curved faces such as a spring's at a glancing angle. Make it overlap the part more, or make it in its own "
                      "part.", "no_change")
    notes = []
    label = naming.apply(doc, feat, wanted, fallback)
    for s, role in sketches:
        if s is made:
            s.Label = naming.unique(f"{label} {role}", naming.taken(doc, skip=s))
        else:
            naming.name_sketch(doc, s, wanted, role, notes)
        model.hide_sketch(s)
    reply = {"feature": label, "type": feat.TypeId.split("::")[-1], "volume_before": round(v0, 3), "volume_after": round(v1, 3),
             "volume_change": round(v1 - v0, 3), "sketch_definitions": {}}
    for s, _ in sketches:
        if s.TypeId != "Sketcher::SketchObject":
            continue   # a 3D sketch or helix: set by its points or values, nothing to dimension
        d = model.definition(s)["definition"]
        reply["sketch_definitions"][s.Label] = d
        if d != "fully_defined":
            notes.append(f"{s.Label} is {d.replace('_', ' ')}; dimension it so the part stays editable.")
    if notes:
        reply["notes"] = notes
    return reply


def _round_profile(doc, b, path, diameter):
    """A sketch at the start of the path, normal to it, holding a fully defined circle centred on the path."""
    if not path.Shape.Edges:
        raise OpError(f"{path.Label} has no edges to sweep along.")
    s = b.newObject("Sketcher::SketchObject", "Sketch")
    s.AttachmentSupport = [(path, "Edge1")]
    s.MapMode = "NormalToEdge"
    s.MapPathParameter = 0.0
    s.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), diameter / 2))
    s.addConstraint(Sketcher.Constraint("Coincident", 0, 3, -1, 1))
    s.addConstraint(Sketcher.Constraint("Diameter", 0, diameter))
    return s


@op("sweep", modifies=True)
def sweep(path, profile=None, circle_diameter=None, cut=False, name=None, document=None):
    """Sweeps a closed profile sketch (or a circle of ``circle_diameter``) along a path: a sketch, a 3D sketch or a helix,
    adding or cutting material."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    round_ = circle_diameter is not None
    if round_ == bool(profile):
        raise OpError("Give either profile or circle_diameter, not both." if round_ else "Give profile (a sketch name) or circle_diameter (a round profile).")
    d = model.number(circle_diameter, "circle_diameter", positive=True) if round_ else None
    taken = []
    p = _path(doc, path, taken)
    prof = None if round_ else _sketch(doc, profile, "profile", taken)
    b = _body(taken)
    _check_cut(b, cut, "sweep")
    v0 = model.volume(doc)
    if round_:
        prof = _round_profile(doc, b, p, d)
    kind = "SubtractivePipe" if cut else "AdditivePipe"
    feat = b.newObject(f"PartDesign::{kind}", "SweepCut" if cut else "Sweep")
    feat.Profile = prof
    feat.Spine = (p, [])
    # Mitre sharp corners: with FreeCAD's default ("Transformed") a path with a sharp corner is swept only up to it.
    feat.Transition = "Right corner"
    what = "Sweep cut" if cut else "Sweep"
    fallback = f"{'Sweep Cut' if cut else 'Sweep'}" + (f" Ø{naming.length(d)}" if round_ else "")
    hint = ("Check that the profile is a closed sketch that crosses the start of the path, that the path is one chain end to end "
            "(where a spline follows a polyline, start it in the direction the polyline ends), and that its bends are wider than "
            "the profile so it does not cut into itself"
            + (", and that the sweep overlaps the part." if cut else "."))
    reply = _finish(doc, b, feat, wanted, fallback, v0, what, hint, [(p, "Path"), (prof, "Profile")], cut,
                    made=prof if round_ else None)
    reply.update(path=p.Label, profile=prof.Label, path_length=round(p.Shape.Length, 6), circle_diameter=d)
    return reply


@op("loft", modifies=True)
def loft(profiles, cut=False, closed=False, ruled=False, name=None, document=None):
    """Lofts through two or more closed profile sketches, in order, adding or cutting material."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    if not isinstance(profiles, list) or len(profiles) < 2:
        raise OpError("profiles needs at least 2 sketch names, in order.")
    if len(profiles) > 50:
        raise OpError("At most 50 profiles.")
    if closed and len(profiles) < 3:
        raise OpError("closed needs at least 3 profiles.")
    taken = []
    sections = [_sketch(doc, s, f"profiles[{i}]", taken) for i, s in enumerate(profiles)]
    b = _body(sections)
    _check_cut(b, cut, "loft")
    v0 = model.volume(doc)
    kind = "SubtractiveLoft" if cut else "AdditiveLoft"
    feat = b.newObject(f"PartDesign::{kind}", "LoftCut" if cut else "Loft")
    feat.Profile = sections[0]
    feat.Sections = sections[1:]
    feat.Closed = bool(closed)
    feat.Ruled = bool(ruled)
    what = "Loft cut" if cut else "Loft"
    hint = ("Check that every profile is a closed sketch on its own plane, listed in order from one end to the other"
            + ("; the loft must overlap the part." if cut else "."))
    reply = _finish(doc, b, feat, wanted, "Loft Cut" if cut else "Loft", v0, what, hint,
                    [(s, f"Profile {i + 1}") for i, s in enumerate(sections)], cut)
    reply.update(profiles=[s.Label for s in sections], closed=bool(closed), ruled=bool(ruled))
    return reply
