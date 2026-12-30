# SPDX-License-Identifier: MPL-2.0
"""Modelled threads on cylindrical faces: on a shaft (external) or in a hole (internal).

FreeCAD's PartDesign has no thread feature for shafts, so a thread is a PartDesign SubtractiveHelix: a groove of the
basic ISO 68-1 / Unified profile (60° flanks, depth 5/8 H) swept along a helix about the face's axis. The groove's sketch
lies on the axis, placed rather than attached, so the thread follows the face wherever it is. The thread starts at the end
of the face nearest the given point and runs into the part.

Sizes: ISO metric "M8" (coarse pitch) or "M8x1" (any pitch), and Unified inch "1/4-20", "#10-24" or "0.25-28" (the
threads per inch are always given). The face's diameter must suit the size: about the major diameter for a shaft, about
the minor diameter or the tap drill for a hole.
"""

import math
import re

import FreeCAD as App
import Part
import Sketcher

from . import documents, model, naming
from .features import _finish
from .registry import OpError, op

# ISO 261 coarse pitches, mm.
COARSE = {1: 0.25, 1.2: 0.25, 1.4: 0.3, 1.6: 0.35, 1.8: 0.35, 2: 0.4, 2.2: 0.45, 2.5: 0.45, 3: 0.5, 3.5: 0.6, 4: 0.7,
          4.5: 0.75, 5: 0.8, 6: 1.0, 7: 1.0, 8: 1.25, 9: 1.25, 10: 1.5, 11: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 18: 2.5,
          20: 2.5, 22: 2.5, 24: 3.0, 27: 3.0, 30: 3.5, 33: 3.5, 36: 4.0, 39: 4.0, 42: 4.5, 45: 4.5, 48: 5.0, 52: 5.0,
          56: 5.5, 60: 5.5, 64: 6.0}
_METRIC = re.compile(r"^M(\d+(?:\.\d+)?)(?:\s*[x×]\s*(\d+(?:\.\d+)?))?$", re.IGNORECASE)
_INCH = re.compile(r"^(#\d+|\d+/\d+|\d+(?:\.\d+)?|\d+\s+\d+/\d+)\s*-\s*(\d+(?:\.\d+)?)(?:\s*(UNC|UNF|UNEF|UN))?$", re.IGNORECASE)


def parse_size(size):
    """(label, major diameter mm, pitch mm) for a thread size as people write it."""
    text = str(size or "").strip()
    m = _METRIC.match(text)
    if m:
        d = float(m.group(1))
        if m.group(2):
            p = float(m.group(2))
        else:
            p = COARSE.get(int(d) if d == int(d) else d)
            if p is None:
                raise OpError(f"M{m.group(1)} has no ISO coarse pitch: give the pitch, as in M{m.group(1)}x1.")
        if not 0 < p < d / 2:
            raise OpError(f"{text}: the pitch must be more than 0 and less than half the diameter.")
        return f"M{m.group(1)}x{p:g}", d, p
    m = _INCH.match(text)
    if m:
        s, tpi = m.group(1), float(m.group(2))
        if s.startswith("#"):
            n = int(s[1:])
            if n > 12:
                raise OpError(f"{s} is not a numbered screw size (#0 to #12).")
            inch = 0.060 + 0.013 * n
        elif "/" in s:
            whole, _, frac = s.rpartition(" ")
            a, b = frac.split("/")
            inch = (float(whole) if whole else 0) + float(a) / float(b)
        else:
            inch = float(s)
        d, p = inch * 25.4, 25.4 / tpi
        if not 0 < p < d / 2:
            raise OpError(f"{text}: too few threads per inch for that diameter.")
        return f"{s}-{m.group(2)}", d, p
    raise OpError(f"size '{text}' is not a thread size: give ISO metric as M8 or M8x1, or Unified inch with threads per inch as "
                  "1/4-20, #10-24 or 0.25-28.")


def _ends(face, axis, centre):
    """Positions along the axis of the face's two ends (from its edges' points)."""
    ts = [(v.Point - centre).dot(axis) for v in face.Vertexes]
    for e in face.Edges:
        a, b = e.ParameterRange
        ts += [(e.valueAt(a + (b - a) * k / 8) - centre).dot(axis) for k in range(9)]
    return min(ts), max(ts)


@op("thread", modifies=True)
def thread(face, size, length=None, left_handed=False, name=None, document=None):
    """Cuts a modelled thread into the cylindrical face the point [x, y, z] lies on, from its end nearest the point."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    label, d, p = parse_size(size)
    b = model.body(doc)
    shape = model.solid(b)
    if shape is None:
        raise OpError(f"{b.Label} has no solid yet.")
    pick = model.point(face, "face")
    face_name, f = model.face_at(shape, pick, "face")
    if not isinstance(f.Surface, Part.Cylinder):
        raise OpError(f"face {model.vec(pick)} is on a {type(f.Surface).__name__.lower()} face: a thread goes on a cylindrical "
                      "face (a shaft or the wall of a hole).")
    u0, u1, _, _ = f.ParameterRange
    if u1 - u0 < 2 * math.pi - 1e-6:
        raise OpError("The face is only part of a cylinder: a thread goes on a full round shaft or hole.")
    cyl = f.Surface
    axis = App.Vector(cyl.Axis).normalize()
    centre = App.Vector(cyl.Center)
    r = cyl.Radius
    on = f.Surface.value(*f.Surface.parameter(pick))
    radial = on - centre - axis * (on - centre).dot(axis)
    if radial.Length < 1e-9:
        radial = axis.cross(App.Vector(1, 0, 0) if abs(axis.x) < 0.9 else App.Vector(0, 1, 0))
    radial.normalize()
    u, v = f.Surface.parameter(on)
    internal = f.normalAt(u, v).dot(radial) < 0
    H = math.sqrt(3) / 2 * p
    minor = d - 2 * 5 / 8 * H   # basic minor diameter
    dia = 2 * r
    if internal:
        if not minor - 0.05 * p <= dia <= minor + 0.3 * p:
            raise OpError(f"The hole is {dia:g} mm across; a {label} thread needs a hole of about {minor:.3f} to "
                          f"{minor + 0.3 * p:.3f} mm (its minor diameter or tap drill), so it is not that size.")
    elif not d - 0.25 * p <= dia <= d + 0.05 * p:
        raise OpError(f"The shaft is {dia:g} mm across; a {label} thread needs about {d:g} mm (its major diameter).")
    lo, hi = _ends(f, axis, centre)
    t = (pick - centre).dot(axis)
    if t - lo <= hi - t:
        start, direction = centre + axis * lo, axis
    else:
        start, direction = centre + axis * hi, -axis
    span = hi - lo
    if length is None:
        L = span
    else:
        L = model.number(length, "length", positive=True)
        if L > span + 1e-6:
            raise OpError(f"length {naming.length(L)} is longer than the face ({naming.length(span)}).")
    if L < p:
        raise OpError(f"The thread must be at least one pitch ({naming.length(p)}) long.")

    # The groove, in a sketch whose X axis is radial and Y axis runs along the thread from its start.
    e = 0.05 * p   # the groove starts this far outside the face, to cut it cleanly
    if internal:
        r0, r1, w1 = r - e, d / 2, p / 8         # from inside the hole's wall out to the major diameter (root)
    else:
        r0, r1, w1 = r + e, minor / 2, p / 4     # from outside the shaft in to the minor diameter (root)
    w0 = w1 + 2 * abs(r1 - r0) * math.tan(math.radians(30))
    if w0 >= p:
        raise OpError(f"The face is too far from the {label} thread's size for a clean thread.")
    v0 = model.volume(doc)
    prof = b.newObject("Sketcher::SketchObject", "ThreadProfile")
    prof.MapMode = "Deactivated"
    prof.Placement = App.Placement(start, App.Rotation(radial, direction, radial.cross(direction), "ZXY"))
    pts = [App.Vector(r0, -w0 / 2, 0), App.Vector(r1, -w1 / 2, 0), App.Vector(r1, w1 / 2, 0), App.Vector(r0, w0 / 2, 0)]
    for i in range(4):
        prof.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
    for i in range(4):   # closed, and each corner dimensioned from the sketch origin: fully defined
        prof.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        prof.addConstraint(Sketcher.Constraint("DistanceX", -1, 1, i, 1, pts[i].x))
        prof.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, i, 1, pts[i].y))
    feat = b.newObject("PartDesign::SubtractiveHelix", "Thread")
    feat.Profile = prof
    feat.ReferenceAxis = (prof, ["V_Axis"])
    feat.Mode = "pitch-height-angle"
    feat.Pitch = p
    feat.Height = L
    feat.LeftHanded = bool(left_handed)
    reply = _finish(doc, feat, prof, wanted, f"Thread {label}", v0, "Thread", role="Profile")
    if reply["volume_change"] > -1e-6:
        raise OpError("The thread cut nothing: the face may be hidden inside the part.", "feature_error")
    reply.update({"size": label, "kind": "internal" if internal else "external", "major_diameter": round(d, 4),
                  "minor_diameter": round(minor, 4), "pitch": round(p, 6), "length": round(L, 6),
                  "hand": "left" if left_handed else "right", "face": face_name})
    return reply
