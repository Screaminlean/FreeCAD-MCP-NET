# SPDX-License-Identifier: MPL-2.0
"""Standard holes: drilled, clearance, counterbored, countersunk and tapped, sized from FreeCAD's thread tables.

The holes are placed at points on one flat face of the part. The add-on makes the placement sketch itself, on that face,
with one point per hole, each dimensioned from the sketch origin, so the sketch is fully defined. Sizes come from
FreeCAD's own tables: a clearance hole's diameter from the fit, a counterbore or countersink from the screw it is for
(ISO 4762 socket cap screws and ISO 10642 countersunk screws for metric sizes), a tapped hole's drill from the thread.
"""

import re

import FreeCAD as App
import Part
import Sketcher

from . import documents, model, naming
from . import features as feats
from .registry import OpError, op
from .sketches import H_AXIS, ROOT, V_AXIS

_TYPES = ("hole", "clearance", "counterbore", "countersink", "tapped")
# FreeCAD names the metric fits Fine, Medium and Coarse, and the inch fits Close, Normal and Loose.
_FITS = {"close": "Fine", "normal": "Medium", "loose": "Coarse"}
_FIT_NAMES = {**{v: k for k, v in _FITS.items()}, "Close": "close", "Normal": "normal", "Loose": "loose"}
_STANDARDS = {"iso": "ISOMetricProfile", "ansi metric": "ISOMetricProfile", "ansi inch": "UNC"}
# The screw a metric counterbore or countersink is sized for; inch sizes use FreeCAD's generic ones.
_METRIC_CUTS = {"counterbore": "ISO 4762", "countersink": "ISO 10642"}


def _size(hole, standard, size):
    """FreeCAD's ThreadSize for a size as people write it: "M6" -> "M6x1.0" (coarse pitch), "M6x0.75" as is (fine
    pitch), "1/4" or "#10" for ANSI Inch (UNC)."""
    text = str(size).strip()
    sizes = list(hole.getEnumerationsOfProperty("ThreadSize"))
    if text in sizes:
        return text
    if standard == "ISOMetricProfile":
        m = re.fullmatch(r"[Mm](\d+(?:\.\d+)?)", text)
        if m:
            found = [s for s in sizes if s.split("x")[0] == f"M{m.group(1)}"]
            if found:
                return found[0]
        m = re.fullmatch(r"[Mm](\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", text)
        if m:   # a fine pitch, from FreeCAD's fine-thread table
            hole.ThreadType = "ISOMetricFineProfile"
            fine = list(hole.getEnumerationsOfProperty("ThreadSize"))
            want = f"M{m.group(1)}x{m.group(2)}"
            if want in fine:
                return want
            hole.ThreadType = standard
        sample = ", ".join(s.split("x")[0] for s in sizes[9:20])
        raise OpError(f"Unknown metric size '{size}'. Use a size such as {sample} (coarse pitch), or M6x0.75 for a fine pitch.")
    if re.search(r"-\d+$", text):
        raise OpError(f"Give the ANSI Inch size without threads per inch ('{text.split('-')[0]}'): these are UNC (coarse) threads.")
    raise OpError(f"Unknown ANSI Inch size '{size}'. Use one of {', '.join(sizes[:20])}, ...")


def _label(hole):
    """How a hole's size reads in its name: M6, M6x0.75 for a fine pitch, 1/4" or #10, or Ø6 for a plain hole."""
    if hole.ThreadType == "None":
        return f"Ø{naming.length(hole.Diameter.Value)}"
    size = hole.ThreadSize
    if hole.ThreadType == "ISOMetricProfile":
        return size.split("x")[0]
    if hole.ThreadType == "ISOMetricFineProfile":
        return size
    return size if size.startswith("#") else f'{size}"'


def kind(hole):
    if hole.ThreadType == "None":
        return "hole"
    if hole.Threaded:
        return "tapped"
    cut = hole.HoleCutType
    if cut in ("Counterbore", "ISO 4762", "ISO 4762 + 7089", "DIN 7984"):
        return "counterbore"
    if cut in ("Countersink", "ISO 10642", "ISO 2009", "ISO 7046", "ISO 14583", "ISO 14583 (partial)"):
        return "countersink"
    return "clearance"


def default_name(hole):
    return f"{_label(hole)} " + {"hole": "Hole", "clearance": "Clearance Hole", "counterbore": "Counterbore",
                                 "countersink": "Countersink", "tapped": "Tapped Hole"}[kind(hole)]


def settings(hole):
    out = {"hole_type": kind(hole), "diameter": round(hole.Diameter.Value, 4),
           "through_all": hole.DepthType == "ThroughAll", "positions": None}
    if hole.ThreadType != "None":
        out["size"] = hole.ThreadSize
        out["standard"] = "ANSI Inch" if hole.ThreadType in ("UNC", "UNF", "UNEF") else "ISO"
    if hole.DepthType != "ThroughAll":
        out["depth"] = round(hole.Depth.Value, 4)
    if out["hole_type"] == "clearance" or out["hole_type"] in ("counterbore", "countersink"):
        out["fit"] = _FIT_NAMES.get(hole.ThreadFit, hole.ThreadFit)
    if out["hole_type"] == "counterbore":
        out.update(counterbore_diameter=round(hole.HoleCutDiameter.Value, 4), counterbore_depth=round(hole.HoleCutDepth.Value, 4))
    if out["hole_type"] == "countersink":
        out.update(countersink_diameter=round(hole.HoleCutDiameter.Value, 4), countersink_angle=round(hole.HoleCutCountersinkAngle.Value, 4))
    if out["hole_type"] == "tapped":
        out["thread_diameter"] = round(hole.ThreadDiameter.Value, 4)
        if hole.ThreadDepthType == "Dimension":
            out["thread_depth"] = round(hole.ThreadDepth.Value, 4)
    sk = hole.Profile[0] if hole.Profile else None
    if sk is not None:
        pl = sk.getGlobalPlacement()
        out["positions"] = [model.vec(pl.multVec(App.Vector(g.X, g.Y, g.Z) if isinstance(g, Part.Point) else g.Center))
                            for i, g in enumerate(sk.Geometry) if isinstance(g, (Part.Point, Part.Circle)) and not sk.getConstruction(i)]
        out["sketch"] = sk.Label
    return out


def _placement_sketch(doc, b, positions):
    """A sketch on the one flat face all the positions lie on, with a dimensioned point at each."""
    shape = model.solid(b)
    if shape is None:
        raise OpError(f"{b.Label} has no solid yet to put holes in.")
    if not isinstance(positions, list) or not 1 <= len(positions) <= 200:
        raise OpError("positions must be a list of 1 to 200 points [x, y, z] on one flat face (from get_geometry)")
    pts = [model.point(p, f"positions[{i}]") for i, p in enumerate(positions)]
    face_name, face = model.face_at(shape, pts[0], "positions[0]")
    if not isinstance(face.Surface, Part.Plane):
        raise OpError(f"positions[0] is on a curved face ({type(face.Surface).__name__}). Holes go on a flat face.")
    for i, p in enumerate(pts[1:], 1):
        other, _ = model.face_at(shape, p, f"positions[{i}]")
        if other != face_name:
            raise OpError(f"positions[{i}] is on a different face from positions[0]. All holes in one call go on one face; "
                          "make a second hole_wizard call for the other face.")
    seen = set()
    for i, p in enumerate(pts):
        k = (round(p.x, 6), round(p.y, 6), round(p.z, 6))
        if k in seen:
            raise OpError(f"positions[{i}] is the same point as an earlier one.")
        seen.add(k)
    s = b.newObject("Sketcher::SketchObject", "Sketch")
    s.AttachmentSupport = [(b.Tip, face_name)]
    s.MapMode = "FlatFace"
    doc.recompute()
    inv = s.getGlobalPlacement().inverse()
    cons = []
    for p in pts:
        local = inv.multVec(p)
        x, y = round(local.x, 9) + 0.0, round(local.y, 9) + 0.0
        g = s.addGeometry(Part.Point(App.Vector(x, y, 0)))
        if abs(x) < 1e-9 and abs(y) < 1e-9:
            cons.append(Sketcher.Constraint("Coincident", *ROOT, g, 1))
            continue
        cons.append(Sketcher.Constraint("PointOnObject", g, 1, V_AXIS) if abs(x) < 1e-9 else Sketcher.Constraint("DistanceX", *ROOT, g, 1, x))
        cons.append(Sketcher.Constraint("PointOnObject", g, 1, H_AXIS) if abs(y) < 1e-9 else Sketcher.Constraint("DistanceY", *ROOT, g, 1, y))
    s.addConstraint(cons)
    doc.recompute()
    return s, f"{b.Tip.Label}.{face_name}"


@op("hole", modifies=True)
def hole(positions, type, size, depth=None, through_all=False, standard="ISO", fit=None, thread_depth=None,
         counterbore_diameter=None, counterbore_depth=None, countersink_diameter=None, countersink_angle=None,
         name=None, document=None):
    """Standard holes at points on one flat face, into the part, normal to the face."""
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    t = str(type).strip().lower()
    if t not in _TYPES:
        raise OpError(f"Unknown hole type '{type}'. Use {', '.join(_TYPES)}.")
    std_key = str(standard).strip().lower()
    if std_key not in _STANDARDS:
        raise OpError(f"Unknown standard '{standard}'. Use ISO, ANSI Metric or ANSI Inch.")
    if through_all and depth is not None:
        raise OpError("Give depth for a blind hole or through_all, not both.")
    if not through_all and depth is None:
        raise OpError("Give depth (mm) for a blind hole, or through_all=true.")
    if fit is not None and t not in ("clearance", "counterbore", "countersink"):
        raise OpError("fit is for clearance, counterbore and countersink holes.")
    for value, allowed, label in ((thread_depth, ("tapped",), "thread_depth"),
                                  (counterbore_diameter, ("counterbore",), "counterbore_diameter"),
                                  (counterbore_depth, ("counterbore",), "counterbore_depth"),
                                  (countersink_diameter, ("countersink",), "countersink_diameter"),
                                  (countersink_angle, ("countersink",), "countersink_angle")):
        if value is not None and t not in allowed:
            raise OpError(f"{label} is for {allowed[0]} holes only.")
    b = model.body(doc)
    v0 = model.volume(doc)
    s, face = _placement_sketch(doc, b, positions)
    h = b.newObject("PartDesign::Hole", "Hole")
    h.Profile = s
    if t == "hole":
        if std_key == "ansi inch":
            raise OpError("A plain hole's size is its diameter in mm, for example '6.5'. For an inch screw use clearance.")
        try:
            d = float(str(size).strip().lstrip("Øø"))
        except ValueError:
            raise OpError(f"A plain hole's size is its diameter in mm, for example '6.5', not '{size}'.") from None
        h.ThreadType = "None"
        h.Diameter = model.number(d, "size", positive=True)
    else:
        std = _STANDARDS[std_key]
        h.ThreadType = std
        h.ThreadSize = _size(h, std, size)
        h.Threaded = t == "tapped"
        h.ModelThread = False   # the hole is the tap drill; the thread is recorded, not modelled
        if t != "tapped":
            key = str(fit or "normal").strip().lower()
            if key not in _FITS:
                _bad_fit(fit)
            h.ThreadFit = _FITS[key] if "Medium" in h.getEnumerationsOfProperty("ThreadFit") else key.capitalize()
        if t in ("counterbore", "countersink"):
            metric = h.ThreadType.startswith("ISOMetric")
            h.HoleCutType = _METRIC_CUTS[t] if metric and h.ThreadType == "ISOMetricProfile" else t.capitalize()
            custom = {"counterbore": (counterbore_diameter, counterbore_depth, None),
                      "countersink": (countersink_diameter, None, countersink_angle)}[t]
            if any(v is not None for v in custom):
                h.HoleCutCustomValues = True
                if custom[0] is not None:
                    h.HoleCutDiameter = model.number(custom[0], f"{t}_diameter", positive=True)
                if custom[1] is not None:
                    h.HoleCutDepth = model.number(custom[1], "counterbore_depth", positive=True)
                if custom[2] is not None:
                    a = model.number(custom[2], "countersink_angle", positive=True)
                    if not 30 <= a <= 150:
                        raise OpError("countersink_angle must be 30 to 150 degrees (82 and 90 are usual)")
                    h.HoleCutCountersinkAngle = a
    if through_all:
        h.DepthType = "ThroughAll"
    else:
        h.DepthType = "Dimension"
        h.Depth = model.number(depth, "depth", positive=True)
    if t == "tapped":
        if thread_depth is not None:
            td = model.number(thread_depth, "thread_depth", positive=True)
            if not through_all and td >= h.Depth.Value:
                raise OpError(f"thread_depth must be less than depth ({h.Depth.Value:g} mm).")
            h.ThreadDepthType = "Dimension"
            h.ThreadDepth = td
        elif not through_all:   # as in SolidWorks: twice the diameter, or 80% of the depth if that is not less
            d2 = 2 * h.ThreadDiameter.Value
            h.ThreadDepthType = "Dimension"
            h.ThreadDepth = d2 if d2 < h.Depth.Value else 0.8 * h.Depth.Value
    reply = feats._finish(doc, h, s, wanted, default_name(h), v0, "Hole", role="Placement")
    if reply["volume_change"] >= 0:
        raise OpError("The holes removed no material: check that the positions are on the part's surface.", "feature_error")
    reply.update(face=face, holes=len(positions), **{k: v for k, v in settings(h).items() if k not in ("positions", "sketch")})
    reply["sketch"] = s.Label
    return reply


def _bad_fit(fit):
    raise OpError(f"Unknown fit '{fit}'. Use close, normal or loose.")
