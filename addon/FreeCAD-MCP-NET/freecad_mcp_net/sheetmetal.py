# SPDX-License-Identifier: MPL-2.0
"""Sheet metal, with the SheetMetal workbench (an add-on from FreeCAD's Addon Manager; FreeCAD has no sheet metal of its own).

A sheet metal part is a body that starts with a SheetMetal base wall (sheet_metal_base_flange). Its thickness, bend radius
and K-factor are the part's settings, kept on that first feature; flanges, hems and sketched bends made without their own
bend_radius use the part's, and follow it when sheet_metal_settings changes it. A tab is an ordinary pad of exactly the
sheet's thickness, into the sheet. The flat pattern is SheetMetal's Unfold, kept as one "Flat Pattern" object beside the
body and refreshed from the body's tip whenever it is asked for, so the folded part stays the one features are added to.

A closed hem is SheetMetal's open hem with a 0.01 mm gap: SheetMetal's own flat hem folds with no inside radius, so its
unfolder cannot flatten it. It cannot flatten teardrop and rolled hems either; a flat pattern with fewer bend lines than
the folded part has bends is reported as incomplete, and export_flat_pattern refuses it.

K-factors are ANSI's (SolidWorks' too): where the neutral axis lies in the thickness, 0 to 1. Only the Unfold's K-factor
changes the flat size; it is also set on every bend so FreeCAD's own panels show the same.

The positions of SolidWorks map onto SheetMetal's as follows. Edge flange: material_inside is "Material Inside" (the
flange within the part's outline), material_outside "Thickness Outside" (its inside face on the edge), bend_outside
"Material Outside" (the whole bend beyond the edge). Sketched bend: bend_centerline "middle", material_inside "backward",
material_outside "forward", bend_outside "intersection of planes".
"""

import os

import FreeCAD as App
import Part

from . import documents, dxf, model, naming
from .features import _finish, _profile
from .registry import OpError, op

K_DEFAULT = 0.5
LENGTH_MEASURED = {"outer_virtual_sharp": "Outer Sharp", "inner_virtual_sharp": "Inner Sharp", "tangent": "Tangential"}
FLANGE_POSITIONS = {"material_inside": "Material Inside", "material_outside": "Thickness Outside",
                    "bend_outside": "Material Outside"}
HEM_TYPES = {"closed": "Open", "open": "Open", "teardrop": "Teardrop", "rolled": "Rolled"}
CLOSED_GAP = 0.01   # mm: a closed hem is an open one this far from the sheet (SheetMetal cannot unfold its own flat hem)
HEM_POSITIONS = {"inside": "Material Inside", "outside": "Material Outside"}
BEND_POSITIONS = {"bend_centerline": "middle", "material_inside": "backward", "material_outside": "forward",
                  "bend_outside": "intersection of planes"}
BENDS = ("SMBendWall", "SMHem", "SMFoldWall")   # the SheetMetal features with a bend radius and K-factor of their own
TOL = 1e-4


class _Modules:
    pass


def _modules():
    """SheetMetal's Python modules, or an error saying how to install it."""
    try:
        import SheetMetalBaseCmd
        import SheetMetalCmd
        import SheetMetalFoldCmd
        import SheetMetalHem
        import SheetMetalUnfoldCmd
    except ImportError as e:
        raise OpError(f"Sheet metal needs the SheetMetal workbench, which is not installed ({e}). In FreeCAD, open Tools > "
                      "Addon Manager, install SheetMetal, restart FreeCAD and start the MCP server again.",
                      "no_sheetmetal") from None
    m = _Modules()
    m.base, m.wall, m.fold, m.hem, m.unfold = SheetMetalBaseCmd, SheetMetalCmd, SheetMetalFoldCmd, SheetMetalHem, SheetMetalUnfoldCmd
    return m


def _view(obj, module, name):
    """Gives a feature SheetMetal's own view provider when the GUI is up, as its commands do."""
    if not documents.gui_up() or getattr(obj, "ViewObject", None) is None:
        return
    cls = getattr(module, name, None)
    if cls is not None:
        try:
            cls(obj.ViewObject)
        except Exception:
            pass


def _mark(obj, **props):
    """Notes on a feature how the add-on made it (group MCP)."""
    kinds = {bool: "App::PropertyBool", float: "App::PropertyFloat", str: "App::PropertyString"}
    for name, value in props.items():
        if name not in obj.PropertiesList:
            obj.addProperty(kinds[type(value)], name, "MCP", "How the FreeCAD-MCP-NET add-on made this feature")
        setattr(obj, name, value)


def _proxy(obj):
    return type(getattr(obj, "Proxy", None)).__name__


def _add(doc, name):
    """A new SheetMetal feature, to go at the end of the body (_place)."""
    return doc.addObject("PartDesign::FeaturePython", name)


def _place(b, feat):
    b.addObject(feat)
    if b.Tip is not feat:
        b.Tip = feat


# ---- the part ----

def _part(doc):
    """(body, base wall) of the sheet metal part being worked on."""
    b = model.body(doc)
    for o in b.Group:
        if _proxy(o) == "SMBaseBend":
            if model.solid(b) is None:
                raise OpError(f"{b.Label} has no solid: its sheet metal features are in error.", "feature_error")
            return b, o
    raise OpError(f"{b.Label} is not sheet metal. Start it with sheet_metal_base_flange from its first sketch.",
                  "not_sheet_metal")


def _settings(base):
    return {"thickness": float(base.Thickness.Value), "bend_radius": float(base.Radius.Value),
            "k_factor": float(getattr(base, "MCPKFactor", K_DEFAULT))}


def _bend_count(shape, t):
    """Bends of the folded part: pairs of coaxial cylindrical faces whose radii differ by the thickness."""
    cyls = [f.Surface for f in shape.Faces if isinstance(f.Surface, Part.Cylinder)]
    found = []

    def coaxial(a, c):
        ax = App.Vector(a.Axis).normalize()
        return abs(abs(App.Vector(c.Axis).normalize().dot(ax)) - 1) < 1e-6 and (c.Center - a.Center).cross(ax).Length < TOL

    for s in cyls:
        if any(abs(o.Radius - s.Radius - t) < TOL and coaxial(s, o) for o in cyls):
            if not any(abs(f.Radius - s.Radius) < TOL and coaxial(f, s) for f in found):
                found.append(s)
    return len(found)


def _flat(doc, b, base):
    """The part's Flat Pattern (SheetMetal's Unfold), made or refreshed from the body's tip."""
    m = _modules()
    tip = b.Tip
    planes = [(i, f) for i, f in enumerate(tip.Shape.Faces) if isinstance(f.Surface, Part.Plane)]
    if not planes:
        raise OpError("The part has no flat face to unfold from.")
    i, _ = max(planes, key=lambda x: x[1].Area)
    un = next((o for o in doc.Objects if getattr(o, "MCPFlatPattern", False)), None)
    if un is None:
        un = doc.addObject("Part::FeaturePython", "FlatPattern")
        m.unfold.SMUnfold(un, tip, [f"Face{i + 1}"])
        _view(un, m.unfold, "SMUnfoldViewProvider")
        _mark(un, MCPFlatPattern=True, MCPFlattened=False)
        un.Label = "Flat Pattern"
    else:
        un.baseObject = (tip, [f"Face{i + 1}"])
    un.KFactorStandard = "ansi"
    un.KFactor = _settings(base)["k_factor"]
    un.GenerateSketch = True
    un.SeparateSketchLayers = True
    doc.recompute()
    if "Invalid" in un.State or un.Shape.isNull():
        raise OpError(f"SheetMetal could not unfold {b.Label}: {un.getStatusString()}", "unfold_failed")
    _show(doc, b, un, bool(getattr(un, "MCPFlattened", False)))
    return un


def _show(doc, b, un, flat):
    """Shows the flat pattern (and hides the folded part), or the other way round."""
    if not documents.gui_up():
        return
    for obj, on in ((un, flat), (b, not flat)):
        if getattr(obj, "ViewObject", None) is not None:
            obj.ViewObject.Visibility = on
    for n in un.UnfoldSketches:
        s = doc.getObject(n)
        if s is not None and getattr(s, "ViewObject", None) is not None:
            s.ViewObject.Visibility = False


def _sketches(doc, un):
    """(outline sketch, bend lines sketch or None) of the flat pattern."""
    found = [doc.getObject(n) for n in un.UnfoldSketches]
    found = [s for s in found if s is not None and not s.Shape.isNull() and s.Shape.Edges]
    bends = next((s for s in found if "Bends" in s.Name and "Label" not in s.Name), None)
    outline = next((s for s in found if s is not bends and "Label" not in s.Name), None)
    if outline is None:
        raise OpError("SheetMetal made no outline of the flat pattern.", "unfold_failed")
    return outline, bends


def _local(s):
    shape = s.Shape.copy()
    shape.transformShape(s.getGlobalPlacement().inverse().toMatrix())
    return shape


def _report(doc, b, base):
    """The part's settings, its bends and its flat size."""
    un = _flat(doc, b, base)
    out = _settings(base)
    out["bends"] = _bend_count(model.solid(b), out["thickness"])
    outline, bends = _sketches(doc, un)
    box = _local(outline).BoundBox
    out["flat_size"] = [round(box.XLength, 6) + 0.0, round(box.YLength, 6) + 0.0]
    out["flat_bend_lines"] = len(bends.Shape.Edges) if bends is not None else 0
    out["flat_pattern_complete"] = out["flat_bend_lines"] >= out["bends"]
    if not out["flat_pattern_complete"]:
        out["notes"] = [f"The flat pattern is incomplete: the part has {out['bends']} bends but SheetMetal unfolded only "
                        f"{out['flat_bend_lines']} (it cannot flatten teardrop and rolled hems). Do not cut from it."]
    out["state"] = "flat" if getattr(un, "MCPFlattened", False) else "folded"
    return out


def _edges(shape, points, label="edges"):
    if not isinstance(points, list) or not 1 <= len(points) <= 20:
        raise OpError(f"{label} must be a list of 1 to 20 points [x, y, z], one on each straight edge (from get_geometry)")
    names = []
    for i, p in enumerate(points):
        n, e = model.edge_at(shape, model.point(p, f"{label}[{i}]"), f"{label}[{i}]")
        if not isinstance(e.Curve, Part.Line):
            raise OpError(f"{label}[{i}] is on a curved edge: flanges and hems go on straight edges of the sheet.")
        if n in names:
            raise OpError(f"{label}[{i}] names the same edge as an earlier point.")
        names.append(n)
    return names


def _choice(value, choices, label):
    key = str(value or "").strip().lower()
    if key not in choices:
        raise OpError(f"{label} must be {', '.join(list(choices)[:-1])} or {list(choices)[-1]}")
    return key


def _angle(angle, low=0, high=180, label="angle"):
    a = model.number(angle, label)
    if not low < a <= high:
        raise OpError(f"{label} must be more than {low} and at most {high} degrees")
    return a


def _radius(bend_radius, base):
    if bend_radius is None:
        return float(base.Radius.Value), False
    return model.number(bend_radius, "bend_radius", positive=True), True


def _done(doc, b, base, reply, notes=()):
    rep = _report(doc, b, base)
    more = rep.pop("notes", [])
    reply.update(rep)
    if notes or more:
        reply.setdefault("notes", []).extend(list(notes) + more)
    return reply


# ---- operations ----

@op("sheet_metal_base_flange", modifies=True)
def base_flange(thickness, bend_radius, depth=None, k_factor=None, reverse_direction=False, reverse_thickness=False,
                sketch=None, name=None, document=None):
    """Starts a sheet metal part from a sketch: a closed profile is a flat plate, an open one a flange bent at its
    corners and extruded by ``depth``."""
    m = _modules()
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    t = model.number(thickness, "thickness", positive=True)
    r = model.number(bend_radius, "bend_radius", positive=True)
    notes = []
    if k_factor is None:
        k = K_DEFAULT
        notes.append(f"No K-factor was given, so {K_DEFAULT} was assumed: ask the fabricator for theirs and set it with "
                     "sheet_metal_settings.")
    else:
        k = model.number(k_factor, "k_factor")
        if not 0 <= k <= 1:
            raise OpError("k_factor must be 0 to 1")
    s, b = _profile(doc, sketch)
    if model.solid(b) is not None:
        raise OpError(f"{b.Label} already has a solid: a sheet metal part starts from its first sketch. Start a new part "
                      "(create_new_part).", "has_solid")
    wires = s.Shape.Wires
    if not wires:
        raise OpError(f"{s.Label} has nothing to make a sheet from (construction geometry is left out).")
    closed = all(w.isClosed() for w in wires)
    if not closed:
        if len(wires) != 1:
            raise OpError(f"{s.Label} must be one closed profile (a plate) or one open chain of lines and arcs (a bent flange).")
        if depth is None:
            raise OpError("An open profile needs depth: how far to extrude it.")
        d = model.number(depth, "depth", positive=True)
    v0 = model.volume(doc)
    feat = _add(doc, "BaseFlange")
    m.base.SMBaseBend(feat, s)
    _view(feat, m.base, "SMBaseViewProvider")
    _place(b, feat)
    feat.Thickness = t
    feat.Radius = r
    if closed:
        feat.Reverse = bool(reverse_thickness)
    else:
        feat.Length = d
        feat.Reverse = bool(reverse_direction)
        feat.BendSide = "Inside" if reverse_thickness else "Outside"
    _mark(feat, MCPKFactor=float(k))
    reply = _finish(doc, feat, s, wanted, f"Base Flange {naming.length(t)}", v0, "Base flange")
    reply["profile"] = "closed" if closed else "open"
    return _done(doc, b, feat, reply, notes)


@op("sheet_metal_edge_flange", modifies=True)
def edge_flange(edges, length, angle=90, bend_radius=None, flip=False, length_measured="outer_virtual_sharp",
                position="material_inside", name=None, document=None):
    """A wall bent up from straight edges of the sheet, one feature for all of them."""
    m = _modules()
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b, base = _part(doc)
    spec = LENGTH_MEASURED[_choice(length_measured, LENGTH_MEASURED, "length_measured")]
    side = FLANGE_POSITIONS[_choice(position, FLANGE_POSITIONS, "position")]
    L = model.number(length, "length", positive=True)
    a = _angle(angle)
    r, own = _radius(bend_radius, base)
    names = _edges(model.solid(b), edges)
    v0 = model.volume(doc)
    tip = b.Tip
    feat = _add(doc, "EdgeFlange")
    m.wall.SMBendWall(feat, tip, names)
    _view(feat, m.wall, "SMViewProviderFlat")
    _place(b, feat)
    feat.length = L
    feat.angle = a
    feat.radius = r
    feat.kfactor = _settings(base)["k_factor"]
    feat.invert = bool(flip)
    feat.LengthSpec = spec
    feat.BendType = side
    _mark(feat, MCPOwnRadius=own)
    reply = _finish(doc, feat, None, wanted, f"Edge Flange {naming.length(L)}", v0, "Edge flange")
    reply["edges"] = len(names)
    return _done(doc, b, base, reply)


@op("sheet_metal_hem", modifies=True)
def hem(edges, type="closed", length=None, gap=None, angle=None, radius=None, position="inside", reverse=False, name=None,
        document=None):
    """Folds straight edges of the sheet back on themselves."""
    m = _modules()
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b, base = _part(doc)
    kind = _choice(type, HEM_TYPES, "type")
    side = HEM_POSITIONS[_choice(position, HEM_POSITIONS, "position")]
    values = {}
    if kind in ("closed", "open"):
        if length is None:
            raise OpError(f"A {kind} hem needs length: how long the folded-back part is.")
        values["width"] = model.number(length, "length", positive=True)
        if kind == "open":
            if gap is None:
                raise OpError("An open hem needs gap: the space between the hem and the sheet.")
            values["opening"] = model.number(gap, "gap", positive=True)
        else:
            values["opening"] = CLOSED_GAP
        if radius is not None:
            raise OpError(f"A {kind} hem has no radius of its own (its bend is half its gap): radius is for teardrop and rolled hems.")
    else:
        if angle is None:
            raise OpError(f"A {kind} hem needs angle, in degrees ({'180 to 360' if kind == 'teardrop' else '0 to 360'}).")
        values["RollAngle"] = _angle(angle, 180 if kind == "teardrop" else 0, 360)
        if radius is None:
            raise OpError(f"A {kind} hem needs radius: its inside radius.")
        values["radius"] = model.number(radius, "radius", positive=True)
    names = _edges(model.solid(b), edges)
    v0 = model.volume(doc)
    tip = b.Tip
    feat = _add(doc, "Hem")
    m.hem.SMHem(feat, tip, names)
    _view(feat, m.hem, "SMViewProviderFlat")
    _place(b, feat)
    feat.HemType = HEM_TYPES[kind]
    for k, v in values.items():
        setattr(feat, k, v)
    feat.kfactor = _settings(base)["k_factor"]
    feat.BendType = side
    feat.invert = bool(reverse)
    _mark(feat, MCPOwnRadius=True, MCPHemType=kind)   # a hem's radius is its own: the part's bend radius does not change it
    reply = _finish(doc, feat, None, wanted, f"Hem {kind.capitalize()}", v0, "Hem")
    reply["edges"] = len(names)
    reply["type"] = kind
    return _done(doc, b, base, reply)


@op("sheet_metal_tab", modifies=True)
def tab(sketch=None, name=None, document=None):
    """A flat piece of sheet, the shape of a sketch on a face of the sheet: a pad of the sheet's thickness into it."""
    _modules()
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b, base = _part(doc)
    s, sb = _profile(doc, sketch)
    if sb is not b:
        raise OpError(f"{s.Label} is not in {b.Label}.")
    t = float(base.Thickness.Value)
    v0 = model.volume(doc)
    feat = b.newObject("PartDesign::Pad", "Tab")
    feat.Profile = s
    feat.Length = t
    feat.Reversed = True   # a sketch on a face of the sheet has the face's outward normal: into the sheet is reversed
    _mark(feat, MCPSheetMetalTab=True)
    reply = _finish(doc, feat, s, wanted, f"Tab {naming.length(t)}", v0, "Tab")
    if len(model.solid(b).Solids) != 1:
        raise OpError("The tab does not touch the sheet: sketch it on a flat face of the sheet, overlapping or touching "
                      "its edge.", "feature_error")
    if v0 - model.volume(doc) > -1e-6:
        raise OpError("The tab added no material: sketch it on a flat face of the sheet, reaching beyond its edge.",
                      "feature_error")
    return _done(doc, b, base, reply)


def _bend_face(shape, s):
    """The flat face of the sheet a bend sketch lies on."""
    plc = s.getGlobalPlacement()
    n = plc.Rotation.multVec(App.Vector(0, 0, 1))
    lines = [g for i, g in enumerate(s.Geometry) if isinstance(g, Part.LineSegment) and not s.getConstruction(i)]
    if not lines:
        raise OpError(f"{s.Label} has no line to bend along: draw one across a flat face of the sheet.")
    mids = [plc.multVec((g.StartPoint + g.EndPoint) * 0.5) for g in lines]
    for i, f in enumerate(shape.Faces):
        if not isinstance(f.Surface, Part.Plane):
            continue
        fn = f.normalAt(0, 0)
        if abs(abs(fn.dot(n)) - 1) > 1e-6 or abs((plc.Base - f.Surface.Position).dot(fn)) > TOL:
            continue
        if all(f.distToShape(Part.Vertex(p))[0] < TOL for p in mids):
            return f"Face{i + 1}", f
    raise OpError(f"{s.Label} is not on a flat face of the sheet, or its lines do not cross one: sketch the bend lines on a "
                  "face with create_sketch_on_face.")


@op("sheet_metal_sketched_bend", modifies=True)
def sketched_bend(fixed_face, angle=90, bend_radius=None, flip=False, position="bend_centerline", sketch=None, name=None,
                  document=None):
    """Bends the sheet along the lines of a sketch on one of its faces; the side with fixed_face stays put."""
    m = _modules()
    doc = documents.find(document)
    wanted = naming.check(doc, name)
    b, base = _part(doc)
    where = BEND_POSITIONS[_choice(position, BEND_POSITIONS, "position")]
    a = _angle(angle)
    r, own = _radius(bend_radius, base)
    s, sb = _profile(doc, sketch)
    if sb is not b:
        raise OpError(f"{s.Label} is not in {b.Label}.")
    shape = model.solid(b)
    face_name, face = _bend_face(shape, s)
    fixed = model.point(fixed_face, "fixed_face")
    if face.distToShape(Part.Vertex(fixed))[0] > model.PICK_TOLERANCE:
        raise OpError(f"fixed_face {model.vec(fixed)} is not on the face the bend lines are on ({face_name}): give a point on "
                      "that face, on the side that stays put.")
    v0 = model.volume(doc)
    tip = b.Tip
    feat = _add(doc, "SketchedBend")
    m.fold.SMFoldWall(feat, tip, [face_name], s)
    _view(feat, m.fold, "SMFoldViewProvider")
    _place(b, feat)
    feat.angle = a
    feat.radius = r
    feat.kfactor = _settings(base)["k_factor"]
    feat.invert = bool(flip)
    feat.Position = where
    _mark(feat, MCPOwnRadius=own)
    doc.recompute()
    if not feat.Shape.isNull() and feat.Shape.distToShape(Part.Vertex(fixed))[0] > TOL:
        feat.invertbend = True   # SheetMetal moved the side with the fixed point: move the other one
        doc.recompute()
        if not feat.Shape.isNull() and feat.Shape.distToShape(Part.Vertex(fixed))[0] > TOL:
            raise OpError("fixed_face is on neither side of the bend after bending: give a point well away from the bend lines.")
    reply = _finish(doc, feat, s, wanted, f"Sketched Bend {naming.angle(a)}", v0, "Sketched bend")
    return _done(doc, b, base, reply)


@op("sheet_metal_flat_pattern", modifies=True)
def flat_pattern(flatten=None, document=None):
    """Shows the flat pattern (flatten true) or the folded part (false), and reports the sheet metal settings."""
    _modules()
    doc = documents.find(document)
    b, base = _part(doc)
    if flatten is not None and not isinstance(flatten, bool):
        raise OpError("flatten must be true, false or left out")
    un = _flat(doc, b, base)
    if flatten is not None:
        _mark(un, MCPFlattened=flatten)
        _show(doc, b, un, flatten)
    reply = {"part": b.Label, "flat_pattern": un.Label}
    reply.update(_report(doc, b, base))
    if flatten:
        reply["notes"] = ["The flat pattern is shown. Features are still added to the folded part, which the flat pattern "
                          "follows; fold it back (flatten false) to see the part."]
    return reply


@op("sheet_metal_settings", modifies=True)
def settings(thickness=None, bend_radius=None, k_factor=None, document=None):
    """Changes the part's thickness, bend radius or K-factor; every bend using the part's radius follows."""
    _modules()
    doc = documents.find(document)
    b, base = _part(doc)
    if thickness is None and bend_radius is None and k_factor is None:
        raise OpError("Give thickness, bend_radius or k_factor.")
    before = _report(doc, b, base)
    if thickness is not None:
        base.Thickness = model.number(thickness, "thickness", positive=True)
    if bend_radius is not None:
        base.Radius = model.number(bend_radius, "bend_radius", positive=True)
    if k_factor is not None:
        k = model.number(k_factor, "k_factor")
        if not 0 <= k <= 1:
            raise OpError("k_factor must be 0 to 1")
        _mark(base, MCPKFactor=float(k))
    now = _settings(base)
    changed = []
    for o in b.Group:
        if _proxy(o) in BENDS:
            if bend_radius is not None and not getattr(o, "MCPOwnRadius", False):
                o.radius = now["bend_radius"]
            o.kfactor = now["k_factor"]
            changed.append(o.Label)
        elif getattr(o, "MCPSheetMetalTab", False) and thickness is not None:
            o.Length = now["thickness"]
            changed.append(o.Label)
    doc.recompute()
    broken = [o.Label for o in b.Group if hasattr(o, "Shape") and not model.inactive(o)
              and ("Invalid" in o.State or (o.isDerivedFrom("PartDesign::Feature") and o.Shape.isNull()))]
    if broken:
        raise OpError(f"FreeCAD could not rebuild {', '.join(broken)} with these settings, so nothing was changed.",
                      "feature_error")
    return {"part": b.Label, "before": before, "after": _report(doc, b, base), "features_updated": changed}


@op("export_flat_pattern", modifies=True)
def export_flat_pattern(filepath, bend_lines=True, overwrite=False, document=None):
    """Writes the flat pattern's outline (and bend lines) to a DXF file in millimetres."""
    _modules()
    doc = documents.find(document)
    path = filepath
    if not isinstance(path, str) or not os.path.isabs(path):
        raise OpError("filepath must be an absolute path ending in .dxf")
    if path.lower().endswith(".dwg"):
        raise OpError("FreeCAD writes the flat pattern as DXF only: give a path ending in .dxf.")
    if not path.lower().endswith(".dxf"):
        raise OpError("filepath must end in .dxf")
    if not os.path.isdir(os.path.dirname(path)):
        raise OpError(f"The folder does not exist: {os.path.dirname(path)}")
    if os.path.exists(path) and not overwrite:
        raise OpError(f"{path} already exists. Pass overwrite=true to replace it, or choose another name.", "file_exists")
    b, base = _part(doc)
    un = _flat(doc, b, base)
    rep = _report(doc, b, base)
    if not rep["flat_pattern_complete"]:
        raise OpError(rep["notes"][0], "unfold_incomplete")
    outline, bends = _sketches(doc, un)
    shapes = [(_local(outline), "OUTLINE")]
    if bend_lines and bends is not None:
        shapes.append((_local(bends), "BEND"))
    box = shapes[0][0].BoundBox
    shift = App.Vector(-box.XMin, -box.YMin, 0)
    entities, layers, counts = [], [], {}
    for shape, layer in shapes:
        shape.translate(shift)
        found = dxf._entities(shape)
        entities += found
        layers += [layer] * len(found)
        counts[layer] = len(found)
    dxf._write(path, entities, layers)
    reply = {"file": path, "bytes": os.path.getsize(path), "entities": len(entities), "layers": counts,
             "size_mm": [round(box.XLength, 6) + 0.0, round(box.YLength, 6) + 0.0], "dxf_units": "millimetres"}
    reply.update(rep)
    if bend_lines and bends is None:
        reply["notes"] = ["The part has no bends, so there are no bend lines."]
    return reply
