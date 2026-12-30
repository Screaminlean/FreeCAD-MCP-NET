# SPDX-License-Identifier: MPL-2.0
"""Assemblies: saved parts placed in FreeCAD's own Assembly workbench and held by its joints (SolidWorks' mates).

A component is an App::Link to the Body of a saved part document, named after the part ("Plate-1", "Plate-2"). Mates are
FreeCAD joints between faces of two components: coincident, distance and tangent are Distance joints, concentric is a
Cylindrical joint (a Slider with lock_rotation), and parallel, perpendicular and angle are the joints of those names.
A side of a mate can also be one of the component's origin planes (XY, XZ, YZ) or axes (X, Y, Z), for parts with no
usable faces, such as a swept spring: an origin plane stands in for a flat face and an origin axis for a cylinder.

FreeCAD's solver silently drops a joint it finds redundant, and it counts a joint that contradicts the others as
redundant too, so every mate is checked on the faces themselves after solving: a mate that does not hold is undone.

FreeCAD reports no degrees of freedom per component, so they are measured: each component is nudged in turn along and
about the assembly's axes, the assembly is solved, and the motions the joints do not take back are its freedoms. The
placements are put back exactly afterwards.

Lengths are millimetres and angles degrees; component placements and face points are in assembly coordinates.
"""

import math
import os

import FreeCAD as App
import Part

from . import documents, materials, model
from .registry import OpError, op

KINDS = ("coincident", "concentric", "parallel", "perpendicular", "tangent", "distance", "angle")
ALIGNMENTS = ("aligned", "anti_aligned", "closest")
LENGTH_TOL = 1e-3   # mm: how far off a mate may be and still hold
ANGLE_TOL = 0.01   # degrees
NUDGE = 0.5   # mm, for measuring freedoms
TURN = 2.0   # degrees, for measuring freedoms
FREEDOMS = ("slide along X", "slide along Y", "slide along Z", "turn about X", "turn about Y", "turn about Z")
SURFACES = {"Plane": "plane", "Cylinder": "cylinder", "Cone": "cone", "Sphere": "sphere", "Toroid": "torus",
            "BSplineSurface": "spline", "BezierSurface": "spline", "SurfaceOfRevolution": "revolved",
            "SurfaceOfExtrusion": "extruded"}
CURVES = {"Line": "line", "Circle": "circle", "Ellipse": "ellipse", "BSplineCurve": "spline", "BezierCurve": "spline"}
SUBASSEMBLY = "Assembly::AssemblyLink"
FLAT = {"plane", "circle"}   # what a coincident or distance mate can use: a face's or origin plane's, or a circle's plane
ROUND = {"cylinder", "axis", "line", "circle"}   # what a concentric mate can use: an axis
KIND_WORDS = {"plane": "a plane", "cylinder": "a cylinder", "axis": "an axis", "line": "a straight edge",
              "circle": "a circular edge"}
SOLVER = {-1: "the solver did not converge", -2: "the mates are redundant", -3: "the mates conflict",
          -4: "the assembly is over defined", -5: "a mate is malformed"}


# ---- FreeCAD's Assembly modules ----

def _modules():
    """FreeCAD's Assembly Python modules, and its GUI module when the GUI is up (it draws assemblies and joints)."""
    try:
        import JointObject
        import UtilsAssembly
    except ImportError as e:
        raise OpError(f"FreeCAD's Assembly workbench is not available ({e}). The add-on needs FreeCAD 1.1 or newer.",
                      "no_assembly_workbench") from None
    if documents.gui_up():
        try:
            import AssemblyGui  # noqa: F401  (registers the view providers of assemblies)
        except ImportError:
            pass
    return JointObject, UtilsAssembly


def assembly(doc):
    for o in doc.Objects:
        if o.TypeId == "Assembly::AssemblyObject":
            return o
    raise OpError(f"{doc.Label} is not an assembly. Use create_new_assembly, or open_document on a saved assembly.",
                  "not_assembly")


def _joint_group(asm):
    for o in asm.Group:
        if o.TypeId == "Assembly::JointGroup":
            return o
    return _new_joint_group(asm)


def _new_joint_group(asm):
    """The group that holds an assembly's mates, hidden: mate markers clutter the view (set_visibility mates=true shows
    them)."""
    g = asm.newObject("Assembly::JointGroup", "Joints")
    model.hide(g)
    return g


def components(asm):
    return [o for o in asm.Group if o.TypeId in ("App::Link", SUBASSEMBLY)]


def _grounds(asm):
    return [j for j in _joint_group(asm).Group if hasattr(j, "ObjectToGround")]


def mates(asm):
    return [j for j in _joint_group(asm).Group if hasattr(j, "JointType")]


def _grounded(asm, comp):
    return any(g.ObjectToGround == comp for g in _grounds(asm))


def _component(asm, name):
    if not isinstance(name, str) or not name.strip():
        raise OpError("component must be a component name from list_components")
    found = model.by_name(components(asm), name.strip())
    if found is None:
        names = ", ".join(c.Label for c in components(asm)) or "none"
        raise OpError(f"No component '{name}'. Components: {names}.", "no_component")
    return found


def _view(obj, kind):
    """Gives a joint FreeCAD's view provider when the GUI is up, as its own commands do."""
    if not documents.gui_up() or getattr(obj, "ViewObject", None) is None:
        return
    JointObject, _ = _modules()
    try:
        getattr(JointObject, kind)(obj.ViewObject)
    except Exception:
        pass
    if not _joint_group_shown(obj):
        model.hide(obj)


def _joint_group_shown(joint):
    """Whether the mates' group is shown (set_visibility mates=true): a new mate's marker then shows too."""
    group = next((p for p in joint.InList if p.TypeId == "Assembly::JointGroup"), None)
    view = getattr(group, "ViewObject", None)
    return bool(view is not None and view.Visibility)


def _ground(asm, comp):
    JointObject, _ = _modules()
    g = _joint_group(asm).newObject("App::FeaturePython", "GroundedJoint")
    JointObject.GroundedJoint(g, comp)
    g.Label = f"Fixed {comp.Label}"
    _view(g, "ViewProviderGroundedJoint")
    return g


def _unground(asm, comp):
    for g in _grounds(asm):
        if g.ObjectToGround == comp:
            asm.Document.removeObject(g.Name)


def _solve(asm):
    """Solves the assembly; raises when FreeCAD's solver fails."""
    asm.Document.recompute()
    code = asm.solve()
    if code < 0:
        raise OpError(f"FreeCAD could not solve the assembly: {SOLVER.get(code, f'error {code}')}.", "solver_failed")
    asm.Document.recompute()
    return code


# ---- placements ----

def _rotation(rx, ry, rz):
    """Turned rx about X, then ry about Y, then rz about Z (the assembly's axes): FreeCAD's yaw, pitch, roll."""
    return App.Rotation(rz, ry, rx)


def pose(comp):
    p = comp.Placement
    yaw, pitch, roll = p.Rotation.toEuler()
    return {"origin": model.vec(p.Base), "rotation": [round(roll, 6) + 0.0, round(pitch, 6) + 0.0, round(yaw, 6) + 0.0]}


def _rank(rows, tol=0.3):
    m = [list(r) for r in rows]
    rank, cols = 0, len(m[0]) if m else 0
    for c in range(cols):
        pivot = max(range(rank, len(m)), key=lambda i: abs(m[i][c]), default=None)
        if pivot is None or abs(m[pivot][c]) < tol:
            continue
        m[rank], m[pivot] = m[pivot], m[rank]
        for i in range(len(m)):
            if i != rank:
                f = m[i][c] / m[rank][c]
                m[i] = [a - f * b for a, b in zip(m[i], m[rank])]
        rank += 1
    return rank


def freedom(asm, comp):
    """How well placed a component is: fixed (grounded), fully_defined, or under_defined with its degrees of freedom and
    the motions still free, measured by nudging it and solving. Every placement is put back exactly afterwards."""
    if _grounded(asm, comp):
        return {"definition": "fully_defined", "fixed": True, "degrees_of_freedom": 0, "free": []}
    if not mates(asm) or not asm.isPartConnected(comp):
        return {"definition": "under_defined", "fixed": False, "degrees_of_freedom": 6, "free": list(FREEDOMS)}
    saved = {c: App.Placement(c.Placement) for c in components(asm)}
    base = saved[comp]
    centre = shape(comp).BoundBox.Center
    rows = []
    try:
        for i in range(6):
            axis = App.Vector(*(1.0 if k == i % 3 else 0.0 for k in range(3)))
            nudge = (App.Placement(axis * NUDGE, App.Rotation()) if i < 3
                     else App.Placement(App.Vector(), App.Rotation(axis, TURN), centre))
            comp.Placement = nudge.multiply(base)
            try:
                asm.solve()
            except Exception:
                pass
            delta = comp.Placement.multiply(base.inverse())
            moved = delta.multVec(centre).sub(centre)
            r = delta.Rotation
            turned = r.Axis * (math.degrees(r.Angle) if r.Angle <= math.pi else math.degrees(r.Angle) - 360)
            rows.append([moved.x / NUDGE, moved.y / NUDGE, moved.z / NUDGE, turned.x / TURN, turned.y / TURN, turned.z / TURN])
            for c, p in saved.items():
                c.Placement = p
    finally:
        for c, p in saved.items():
            c.Placement = p
    dof = _rank(rows)
    free = [FREEDOMS[i] for i in range(6) if rows[i][i] > 0.5]
    return {"definition": "fully_defined" if dof == 0 else "under_defined", "fixed": False,
            "degrees_of_freedom": dof, "free": free}


# ---- a component's parts, faces and edges ----

def _is_sub(comp):
    return comp.TypeId == SUBASSEMBLY


def _leaves(comp, plc=None, prefix="", label=""):
    """The parts of a component as [(link, placement, subname prefix, label)]: the component itself, or each part of a
    subassembly, nested ones included. A subassembly's parts are links of their own, shaped in the subassembly's
    coordinates: placement takes them into the assembly's."""
    if not _is_sub(comp):
        return [(comp, App.Placement(), "", "")]
    plc = comp.Placement if plc is None else plc
    out = []
    for child in comp.Group:
        name = child.LinkedObject.Label if getattr(child, "LinkedObject", None) is not None else child.Label
        if child.TypeId == SUBASSEMBLY:
            out += _leaves(child, plc.multiply(child.Placement), f"{prefix}{child.Name}.", f"{label}{name}/")
        elif child.TypeId == "App::Link":
            out.append((child, plc, f"{prefix}{child.Name}.", f"{label}{name}"))
    return out


def _placed(link, plc):
    s = link.Shape.copy()
    if not plc.isIdentity():
        s.Placement = plc.multiply(s.Placement)
    return s


def _elements(comp, what):
    """A component's faces or edges ("Faces", "Edges") in assembly coordinates, numbered from 1 across all its parts, as
    [(element, subname prefix, number in its part, part label)]."""
    out = []
    for link, plc, prefix, label in _leaves(comp):
        for i, e in enumerate(getattr(_placed(link, plc), what)):
            out.append((e, prefix, i + 1, label))
    return out


def shape(comp):
    """A component's solid(s) in assembly coordinates: a subassembly's parts as one compound."""
    if not _is_sub(comp):
        return comp.Shape
    return Part.makeCompound([_placed(link, plc) for link, plc, _, _ in _leaves(comp)])


def bodies_of(comp):
    """(part label, body or solid feature, volume) for each part of a component."""
    out = []
    for link, plc, _, label in _leaves(comp):
        out.append((label or comp.Label, link.getLinkedObject(True), link.Shape.Volume))
    return out


def _kind(face):
    return SURFACES.get(type(face.Surface).__name__, "other")


def _edge_kind(edge):
    return CURVES.get(type(edge.Curve).__name__, "other")


def _axis_point(face, p):
    """The point of a cylinder's axis nearest p."""
    s = face.Surface
    a = App.Vector(s.Axis).normalize()
    return s.Center + a * (p - s.Center).dot(a)


def _mid(edge):
    return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)


def face_entry(i, f, part=""):
    from .inspection import _point_on

    p = _point_on(f)
    entry = {"face": i + 1, "type": _kind(f), "area": round(f.Area, 4), "point": model.vec(p)}
    u, v = f.Surface.parameter(p)
    if entry["type"] == "plane":
        entry["normal"] = model.vec(f.normalAt(u, v))
    elif entry["type"] == "cylinder":
        entry["axis"] = model.vec(App.Vector(f.Surface.Axis).normalize())
        entry["center"] = model.vec(_axis_point(f, p))
        entry["radius"] = round(f.Surface.Radius, 6)
    if part:
        entry["part"] = part
    return entry


def edge_entry(i, e, part=""):
    entry = {"edge": i + 1, "type": _edge_kind(e), "length": round(e.Length, 4), "point": model.vec(_mid(e))}
    if entry["type"] == "line":
        entry["direction"] = model.vec(App.Vector(e.Curve.Direction).normalize())
    elif entry["type"] == "circle":
        entry["center"] = model.vec(e.Curve.Center)
        entry["axis"] = model.vec(App.Vector(e.Curve.Axis).normalize())
        entry["radius"] = round(e.Curve.Radius, 6)
    if part:
        entry["part"] = part
    return entry


# A side of a mate is a face (its number, an int), an edge (("edge", number)), or an origin plane or axis ("XY", "Z").

def _is_edge(ref):
    return isinstance(ref, tuple)


def _datum(comp, ref):
    """(subname, datum object) of one of a component's origin planes ("XY", "XZ", "YZ") or axes ("X", "Y", "Z"): its
    body's, or a subassembly's own."""
    target = comp.LinkedObject
    origin = getattr(target, "Origin", None) if target is not None else None
    if target is None or target.TypeId not in ("PartDesign::Body", "Assembly::AssemblyObject") or origin is None:
        raise OpError(f"{comp.Label} is not a body, so it has no origin planes or axes: mate it by its faces or edges.",
                      "no_origin")
    role = ref + ("_Plane" if len(ref) == 2 else "_Axis")
    for o in origin.OriginFeatures:
        if getattr(o, "Role", "") == role:
            return f"{origin.Name}.{o.Name}.", o
    raise OpError(f"{comp.Label} has no {role}.", "no_origin")


def _sub(comp, ref):
    """The joint subname of one side: [part.]FaceN or [part.]EdgeN, or the path to an origin plane or axis."""
    if isinstance(ref, str):
        return _datum(comp, ref)[0]
    if _is_edge(ref):
        _, prefix, n, _ = _elements(comp, "Edges")[ref[1] - 1]
        return f"{prefix}Edge{n}"
    _, prefix, n, _ = _elements(comp, "Faces")[ref - 1]
    return f"{prefix}Face{n}"


def _ref_name(ref):
    """How a side is named in replies: its face number, or "edge 4", "XY plane", "Z axis"."""
    if _is_edge(ref):
        return f"edge {ref[1]}"
    return ref if isinstance(ref, int) else f"{ref} {'plane' if len(ref) == 2 else 'axis'}"


def _ref_label(comp, ref):
    return f"face {ref} of {comp.Label}" if isinstance(ref, int) else f"the {_ref_name(ref)} of {comp.Label}"


def _side(asm, ref, label):
    """(component, reference) for one side of a mate: a face (by number, or by a point on it), an edge (by number, or by
    a point on it), or one of the component's origin planes (XY, XZ, YZ) or axes (X, Y, Z)."""
    if not isinstance(ref, dict):
        raise OpError(f"{label} must be an object with component and one of face, point, edge, edge_point, plane or axis")
    comp = _component(asm, ref.get("component"))
    given = {k: ref.get(k) for k in ("face", "point", "edge", "edge_point", "plane", "axis") if ref.get(k) is not None}
    if len(given) != 1:
        raise OpError(f"{label}: give one of face (a number from get_component_faces), point (on the face), edge (a number "
                      "from get_component_faces with edges), edge_point (on the edge), plane (the component's origin plane "
                      "XY, XZ or YZ) or axis (its origin axis X, Y or Z)")
    if "plane" in given or "axis" in given:
        key = "plane" if "plane" in given else "axis"
        allowed = ("XY", "XZ", "YZ") if key == "plane" else ("X", "Y", "Z")
        name = str(given[key]).strip().upper()
        if name not in allowed:
            raise OpError(f"{label}: {key} must be {', '.join(allowed[:-1])} or {allowed[-1]}")
        _datum(comp, name)
        return comp, name
    edge = "edge" in given or "edge_point" in given
    items = [e for e, _, _, _ in _elements(comp, "Edges" if edge else "Faces")]
    what = "edge" if edge else "face"
    n = given.get(what)
    if n is not None:
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(items):
            raise OpError(f"{label}: {comp.Label} has {what}s 1 to {len(items)}; take the number from get_component_faces"
                          f"{' with edges' if edge else ''}")
        return comp, (("edge", n) if edge else n)
    key = "edge_point" if edge else "point"
    p = model.point(given[key], f"{label} {key}")
    found = model._nearest(items, "", p)
    if found is None:
        raise OpError(f"{label}: no {what} of {comp.Label} within {model.PICK_TOLERANCE} mm of {model.vec(p)}. Take points "
                      f"from get_component_faces{' with edges' if edge else ''}.")
    n = int(found[0])
    return comp, (("edge", n) if edge else n)


def _geometry(comp, n):
    if isinstance(n, str):
        # An origin plane's normal is its local Z; an origin axis runs along its local X.
        sub, _ = _datum(comp, n)
        plc = comp.getPlacementOf(sub)
        plane = len(n) == 2
        d = plc.Rotation.multVec(App.Vector(0, 0, 1) if plane else App.Vector(1, 0, 0)).normalize()
        return {"kind": "plane" if plane else "axis", "point": App.Vector(plc.Base), "dir": d}
    if _is_edge(n):
        e = _elements(comp, "Edges")[n[1] - 1][0]
        kind = _edge_kind(e)
        if kind == "line":
            return {"kind": kind, "point": _mid(e), "dir": App.Vector(e.Curve.Direction).normalize()}
        if kind == "circle":
            return {"kind": kind, "point": App.Vector(e.Curve.Center), "dir": App.Vector(e.Curve.Axis).normalize(),
                    "radius": e.Curve.Radius}
        return {"kind": kind}
    f = _elements(comp, "Faces")[n - 1][0]
    kind = _kind(f)
    from .inspection import _point_on

    p = _point_on(f)
    if kind == "plane":
        u, v = f.Surface.parameter(p)
        return {"kind": kind, "point": p, "dir": f.normalAt(u, v).normalize()}
    if kind == "cylinder":
        return {"kind": kind, "point": _axis_point(f, p), "dir": App.Vector(f.Surface.Axis).normalize(),
                "radius": f.Surface.Radius}
    return {"kind": kind}


def _angle(a, b):
    return math.degrees(a.getAngle(b))


def _measure(kind, g1, g2):
    """What a mate between these two faces measures now: the gap or angle, whether the faces point the same way."""
    if kind in ("coincident", "distance"):
        ang = _angle(g1["dir"], g2["dir"])
        return {"parallel": min(ang, 180 - ang) <= ANGLE_TOL, "aligned": ang < 90,
                "distance": (g2["point"] - g1["point"]).dot(g1["dir"])}
    if kind == "concentric":
        ang = _angle(g1["dir"], g2["dir"])
        off = (g2["point"] - g1["point"]).cross(g1["dir"]).Length
        return {"parallel": min(ang, 180 - ang) <= ANGLE_TOL, "aligned": ang < 90, "distance": off}
    if kind == "tangent":
        plane, cyl = (g1, g2) if g1["kind"] == "plane" else (g2, g1)
        return {"parallel": abs(plane["dir"].dot(cyl["dir"])) <= math.sin(math.radians(ANGLE_TOL)),
                "distance": abs((cyl["point"] - plane["point"]).dot(plane["dir"])) - cyl["radius"]}
    ang = _angle(g1["dir"], g2["dir"])
    return {"angle": ang, "aligned": ang < 90}


def _holds(spec, m):
    kind = spec["kind"]
    if kind == "coincident":
        ok = m["parallel"] and abs(m["distance"]) <= LENGTH_TOL
    elif kind == "distance":
        want = -spec["distance"] if spec.get("flip") else spec["distance"]
        ok = m["parallel"] and abs(m["distance"] - want) <= LENGTH_TOL
    elif kind == "concentric":
        ok = m["parallel"] and m["distance"] <= LENGTH_TOL
    elif kind == "tangent":
        ok = m["parallel"] and abs(m["distance"]) <= LENGTH_TOL
    elif kind == "parallel":
        ok = min(m["angle"], 180 - m["angle"]) <= ANGLE_TOL
    elif kind == "perpendicular":
        ok = abs(m["angle"] - 90) <= ANGLE_TOL
    else:   # angle: the faces' normals (or axes) at the angle, either way round
        a = spec["angle"]
        ok = abs(min(m["angle"], 180 - m["angle"]) - min(a, 180 - a)) <= ANGLE_TOL
    align = spec.get("alignment", "closest")
    if ok and align != "closest" and "aligned" in m and kind in ("coincident", "distance", "parallel"):
        ok = m["aligned"] == (align == "aligned")
    return ok


def _value(v, unit):
    """A length (mm) or angle (degrees) property's value as a number."""
    return float(v.getValueAs(unit)) if hasattr(v, "getValueAs") else float(v)


def _spec(joint):
    """What a mate asks for, from the properties the add-on stores on it (or its FreeCAD joint type)."""
    kind = getattr(joint, "MateType", "") or {
        "Distance": "distance", "Cylindrical": "concentric", "Slider": "concentric", "Parallel": "parallel",
        "Perpendicular": "perpendicular", "Angle": "angle"}.get(joint.JointType, "")
    spec = {"kind": kind, "alignment": getattr(joint, "Alignment", "") or "closest", "flip": bool(getattr(joint, "Flip", False))}
    if kind == "distance":
        spec["distance"] = abs(_value(joint.Distance, "mm"))
    if kind == "angle":
        spec["angle"] = _value(joint.Angle, "deg")
    return spec


def _faces_of(joint):
    """[(component, reference), (component, reference)] in the order the mate was asked for: FreeCAD may swap a joint's
    two sides so that the one it moves is second, and the add-on notes that in Swapped."""
    out = []
    for ref in (joint.Reference1, joint.Reference2):
        comp, subs = ref if ref else (None, [""])
        names = (subs[0] if subs else "").split(".")
        sub, which = names[-1], None
        prefix = ".".join(names[:-1]) + "." if len(names) > 1 else ""
        for what, word in (("Faces", "Face"), ("Edges", "Edge")):
            if comp is not None and sub.startswith(word) and sub[len(word):].isdigit():
                local = int(sub[len(word):])
                for i, (_, pre, n, _) in enumerate(_elements(comp, what)):
                    if pre == prefix and n == local:
                        which = i + 1 if what == "Faces" else ("edge", i + 1)
                        break
        if not sub and len(names) >= 2 and comp is not None and comp.LinkedObject is not None:
            # an origin plane or axis: "Origin.XY_Plane."
            datum = comp.LinkedObject.Document.getObject(names[-2])
            role = getattr(datum, "Role", "") if datum is not None else ""
            if role.endswith(("_Plane", "_Axis")):
                which = role.split("_")[0]
        out.append((comp, which))
    return out[::-1] if getattr(joint, "Swapped", False) else out


def check_mate(joint):
    """(holds, measured) for a mate; holds is None for a joint the add-on cannot measure."""
    spec = _spec(joint)
    (c1, n1), (c2, n2) = _faces_of(joint)
    if not spec["kind"] or None in (c1, n1, c2, n2):
        return None, {}
    g1, g2 = _geometry(c1, n1), _geometry(c2, n2)
    if "dir" not in g1 or "dir" not in g2:
        return None, {}
    m = _measure(spec["kind"], g1, g2)
    shown = {}
    if "distance" in m and spec["kind"] in ("distance", "coincident"):
        shown["distance"] = round(abs(m["distance"]), 6) + 0.0
    if "angle" in m:
        shown["angle"] = round(m["angle"], 4) + 0.0
    if "aligned" in m and spec["kind"] in ("coincident", "distance", "parallel"):
        shown["alignment"] = "aligned" if m["aligned"] else "anti_aligned"
    return _holds(spec, m), shown


def mate_entry(joint):
    holds, measured = check_mate(joint)
    (c1, n1), (c2, n2) = _faces_of(joint)
    spec = _spec(joint)
    entry = {"name": joint.Label, "type": spec["kind"] or joint.JointType.lower(), "freecad_joint": joint.JointType,
             "components": [c1.Label if c1 else None, c2.Label if c2 else None],
             "faces": [None if n is None else _ref_name(n) for n in (n1, n2)],
             "holds": holds, "suppressed": bool(getattr(joint, "Suppressed", False))}
    if spec["kind"] == "distance":
        entry["distance"] = spec["distance"]
    if spec["kind"] == "angle":
        entry["angle"] = round(spec["angle"], 6)
    entry["measured"] = measured
    return entry


def _check_all(asm, skip=()):
    """The mates that do not hold, other than those in skip."""
    return [j.Label for j in mates(asm) if j not in skip and not getattr(j, "Suppressed", False) and check_mate(j)[0] is False]


# ---- documents ----

def _check_new_path(path):
    if not isinstance(path, str) or not os.path.isabs(path):
        raise OpError("path must be an absolute path")
    if not path.lower().endswith(".fcstd"):
        path += ".FCStd"
    if not os.path.isdir(os.path.dirname(path)):
        raise OpError(f"The folder does not exist: {os.path.dirname(path)}")
    if os.path.exists(path):
        raise OpError(f"{path} already exists. Choose another name, or save over it later with save_document and overwrite.",
                      "file_exists")
    return path


def _open_part(path):
    if not isinstance(path, str) or not os.path.isabs(path):
        raise OpError("path must be the absolute path of a saved part (.FCStd)")
    if not path.lower().endswith(".fcstd"):
        raise OpError(f"Only FreeCAD parts (.FCStd) can be inserted: {os.path.basename(path)}. Import other formats into a "
                      "part first.")
    if not os.path.isfile(path):
        raise OpError(f"File not found: {path}")
    want = os.path.normcase(os.path.abspath(path))
    for d in App.listDocuments().values():
        if d.FileName and os.path.normcase(os.path.abspath(d.FileName)) == want:
            return d
    doc = App.openDocument(path)
    doc.UndoMode = 1
    return doc


def _linkable(part_doc):
    """The object a component links to: the part's only body or its only solid, or an assembly's assembly object."""
    for o in part_doc.Objects:
        if o.TypeId == "Assembly::AssemblyObject":
            if not components(o):
                raise OpError(f"{part_doc.Label} is an empty assembly: insert its parts first.", "no_solid")
            return o
    found = model.bodies(part_doc)
    if len(found) > 1:
        raise OpError(f"{part_doc.Label} has {len(found)} bodies ({', '.join(b.Label for b in found)}): a component must be "
                      "one body. Save each body as its own part.", "several_bodies")
    if not found:
        found = [o for o in part_doc.Objects if not o.InList and hasattr(o, "Shape") and not o.Shape.isNull()
                 and o.Shape.Solids and o.isDerivedFrom("Part::Feature")]
        if len(found) != 1:
            raise OpError(f"{part_doc.Label} has no body with a solid to insert.", "no_solid")
    target = found[0]
    if target.Shape.isNull() or not target.Shape.Solids:
        raise OpError(f"{part_doc.Label} has no solid yet: model it before inserting it.", "no_solid")
    return target


def _next_name(doc, base):
    taken = {o.Label for o in doc.Objects}
    n = 1
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _mate_name(asm, kind):
    taken = {o.Label for o in asm.Document.Objects}
    n = 1
    while f"{kind.capitalize()}{n}" in taken:
        n += 1
    return f"{kind.capitalize()}{n}"


def users_of(doc):
    """The other open documents with components linked to this one."""
    found = []
    for d in App.listDocuments().values():
        if d is doc:
            continue
        for o in d.Objects:
            linked = getattr(o, "LinkedObject", None)
            if o.TypeId in ("App::Link", SUBASSEMBLY) and linked is not None and linked.Document is doc:
                found.append(d.Label)
                break
    return found


def _component_entry(asm, comp, measure=True):
    linked = comp.LinkedObject
    entry = {"name": comp.Label, "file": linked.Document.FileName if linked else None,
             "part": linked.Document.Label if linked else None, "kind": "subassembly" if _is_sub(comp) else "part",
             "pose": pose(comp)}
    if _is_sub(comp):
        entry["parts"] = [label for _, _, _, label in _leaves(comp)]
    entry.update(freedom(asm, comp) if measure else {"fixed": _grounded(asm, comp)})
    return entry


def _summary(asm, comp):
    return {"component": comp.Label, "pose": pose(comp), **freedom(asm, comp)}


# ---- operations ----

@op("create_new_assembly")
def create_new_assembly(name="Assembly", path=None):
    if not isinstance(name, str) or not name.strip():
        raise OpError("name must be text")
    path = _check_new_path(path) if path is not None else None
    _modules()
    documents.new_document(name)
    doc = App.ActiveDocument
    asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
    asm.Type = "Assembly"
    _new_joint_group(asm)
    doc.recompute()
    if path:
        doc.saveAs(path)
    return dict(documents.info(doc), assembly=asm.Label, saved=bool(path))


@op("insert_component", modifies=True)
def insert_component(path, x=0, y=0, z=0, rotate_x=0, rotate_y=0, rotate_z=0, fixed_in_place=None, document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    if not doc.FileName:
        raise OpError(f"Save {doc.Label} first (save_document with a path): FreeCAD links parts from other files only into a "
                      "saved document.", "not_saved")
    if os.path.normcase(os.path.abspath(path if isinstance(path, str) else "")) == os.path.normcase(os.path.abspath(doc.FileName)):
        raise OpError("An assembly cannot be inserted into itself.")
    placement = App.Placement(App.Vector(model.number(x, "x"), model.number(y, "y"), model.number(z, "z")),
                              _rotation(model.number(rotate_x, "rotate_x"), model.number(rotate_y, "rotate_y"),
                                        model.number(rotate_z, "rotate_z")))
    if fixed_in_place is not None and not isinstance(fixed_in_place, bool):
        raise OpError("fixed_in_place must be true or false")
    _modules()
    part_doc = _open_part(path)
    documents.activate(doc)
    target = _linkable(part_doc)
    first = not _grounds(asm)
    sub = target.TypeId == "Assembly::AssemblyObject"
    comp = asm.newObject(SUBASSEMBLY if sub else "App::Link", "Component")
    comp.LinkedObject = target
    comp.Label = _next_name(doc, part_doc.Label)
    comp.Placement = placement
    if sub:
        # Rigid: it moves as one, held by the mates on it; its own mates are not solved again here.
        comp.Rigid = True
        comp.recompute()
    fix = first if fixed_in_place is None else fixed_in_place
    if fix:
        _ground(asm, comp)
    doc.recompute()
    solid = shape(comp)
    bb = solid.BoundBox
    notes = []
    if sub:
        notes.append(f"{comp.Label} is a rigid subassembly of {len(_leaves(comp))} parts: it moves as one. Its faces are "
                     "numbered across its parts (get_component_faces).")
    if fix and first and fixed_in_place is None:
        notes.append(f"{comp.Label} is fixed in place, as the first component; mate the others to it.")
    elif not fix:
        notes.append(f"{comp.Label} floats until you mate it (add_mate).")
    return {"component": comp.Label, "file": part_doc.FileName, "kind": "subassembly" if sub else "part", "fixed": fix,
            "pose": pose(comp), "faces": len(solid.Faces), "volume": round(solid.Volume, 6),
            "bounding_box": {"min": model.vec(App.Vector(bb.XMin, bb.YMin, bb.ZMin)),
                             "max": model.vec(App.Vector(bb.XMax, bb.YMax, bb.ZMax)),
                             "size": model.vec(App.Vector(bb.XLength, bb.YLength, bb.ZLength))},
            "components": len(components(asm)), "notes": notes}


@op("move_component", modifies=True)
def move_component(component, x=None, y=None, z=None, rotate_x=None, rotate_y=None, rotate_z=None, fixed_in_place=None,
                   document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    comp = _component(asm, component)
    given = {k: v for k, v in dict(x=x, y=y, z=z, rotate_x=rotate_x, rotate_y=rotate_y, rotate_z=rotate_z).items() if v is not None}
    if not given and fixed_in_place is None:
        raise OpError("Give a position (x, y, z), a rotation (rotate_x, rotate_y, rotate_z) or fixed_in_place.")
    if fixed_in_place is not None and not isinstance(fixed_in_place, bool):
        raise OpError("fixed_in_place must be true or false")
    _modules()
    before = pose(comp)
    if given:
        o, r = before["origin"], before["rotation"]
        want = App.Placement(
            App.Vector(*(model.number(given[k], k) if k in given else o[i] for i, k in enumerate(("x", "y", "z")))),
            _rotation(*(model.number(given[k], k) if k in given else r[i] for i, k in enumerate(("rotate_x", "rotate_y", "rotate_z")))))
        comp.Placement = want
    if fixed_in_place is True and not _grounded(asm, comp):
        _ground(asm, comp)
    elif fixed_in_place is False and _grounded(asm, comp):
        _unground(asm, comp)
    if mates(asm):
        _solve(asm)
    doc.recompute()
    notes = []
    if given and ((comp.Placement.Base - want.Base).Length > LENGTH_TOL or not comp.Placement.Rotation.isSame(want.Rotation, 1e-6)):
        notes.append("Its mates moved it back where they hold it: remove a mate (remove_from_assembly) to move it freely.")
    if not _grounds(asm):
        notes.append("No component is fixed in place now, so the whole assembly can move: fix one (move_component fixed_in_place).")
    return dict(_summary(asm, comp), before=before, notes=notes)


@op("list_components")
def list_components(document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    _modules()
    comps = [_component_entry(asm, c) for c in components(asm)]
    return {"assembly": doc.Label, "count": len(comps), "components": comps}


@op("get_component_faces")
def get_component_faces(component, face_type=None, edges=False, edge_type=None, document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    comp = _component(asm, component)
    if face_type is not None:
        if not isinstance(face_type, str) or face_type.strip().lower() not in set(SURFACES.values()) | {"other"}:
            raise OpError("face_type must be plane, cylinder, cone, sphere, torus or spline")
        face_type = face_type.strip().lower()
    if edge_type is not None:
        if not isinstance(edge_type, str) or edge_type.strip().lower() not in set(CURVES.values()) | {"other"}:
            raise OpError("edge_type must be line, circle, ellipse or spline")
        edge_type = edge_type.strip().lower()
        edges = True
    faces = [face_entry(i, f, part) for i, (f, _, _, part) in enumerate(_elements(comp, "Faces"))]
    shown = [f for f in faces if face_type is None or f["type"] == face_type]
    out = {"component": comp.Label, "kind": "subassembly" if _is_sub(comp) else "part", "count": len(shown),
           "total": len(faces), "faces": shown}
    if edges:
        all_edges = [edge_entry(i, e, part) for i, (e, _, _, part) in enumerate(_elements(comp, "Edges"))]
        out["edges"] = [e for e in all_edges if edge_type is None or e["type"] == edge_type]
        out["edge_count"], out["edge_total"] = len(out["edges"]), len(all_edges)
    return out


def _flip(comp, g):
    """Turns a component half a turn about a line through the face point, square to the face's direction."""
    d = g["dir"]
    perp = d.cross(App.Vector(1, 0, 0))
    if perp.Length < 1e-6:
        perp = d.cross(App.Vector(0, 1, 0))
    comp.Placement = App.Placement(App.Vector(), App.Rotation(perp.normalize(), 180), g["point"]).multiply(comp.Placement)


@op("add_mate", modifies=True)
def add_mate(type, first, second, distance=None, angle=None, flip=False, alignment="closest", lock_rotation=False,
             document=None):
    kind = str(type or "").strip().lower()
    if kind not in KINDS:
        raise OpError(f"Unknown mate type '{type}'. Use {', '.join(KINDS)}.")
    align = str(alignment or "closest").strip().lower()
    if align not in ALIGNMENTS:
        raise OpError("alignment must be aligned, anti_aligned or closest")
    doc = documents.find(document)
    asm = assembly(doc)
    JointObject, _ = _modules()
    c1, n1 = _side(asm, first, "first")
    c2, n2 = _side(asm, second, "second")
    if c1 == c2:
        raise OpError("A mate joins two different components.")
    g1, g2 = _geometry(c1, n1), _geometry(c2, n2)
    k1, k2 = g1["kind"], g2["kind"]
    what = f"{_ref_label(c1, n1)} is {KIND_WORDS.get(k1, k1)} and {_ref_label(c2, n2)} is {KIND_WORDS.get(k2, k2)}"
    if kind in ("coincident", "distance") and not {k1, k2} <= FLAT:
        raise OpError(f"A {kind} mate needs two flat faces, origin planes or circular edges; {what}.", "wrong_faces")
    if kind == "concentric" and not {k1, k2} <= ROUND:
        raise OpError(f"A concentric mate needs two cylinders, origin axes, straight edges or circular edges; {what}.",
                      "wrong_faces")
    if kind == "tangent" and sorted((k1, k2)) != ["cylinder", "plane"]:
        raise OpError(f"A tangent mate needs a flat face and a cylinder; {what}.", "wrong_faces")
    if kind in ("parallel", "perpendicular", "angle") and not {k1, k2} <= FLAT | ROUND:
        raise OpError(f"A {kind} mate needs flat faces, origin planes, cylinders, origin axes or edges that are straight or "
                      f"circular; {what}.", "wrong_faces")
    spec = {"kind": kind, "alignment": align, "flip": bool(flip)}
    if kind == "distance":
        if distance is None:
            raise OpError("A distance mate needs distance.")
        spec["distance"] = model.number(distance, "distance")
        if spec["distance"] < 0:
            raise OpError("distance must be 0 or more: use flip to put the face on the other side")
    if kind == "angle":
        if angle is None:
            raise OpError("An angle mate needs angle, in degrees.")
        spec["angle"] = model.number(angle, "angle")
        if not 0 <= spec["angle"] <= 180:
            raise OpError("angle must be 0 to 180 degrees")

    # Which side moves: the one not yet held by the fixed components (the second when both or neither are).
    def held(c):
        return _grounded(asm, c) or (bool(mates(asm)) and asm.isPartConnected(c))

    moving = c1 if held(c2) and not held(c1) else c2

    joint_type = {"coincident": "Distance", "distance": "Distance", "tangent": "Distance",
                  "concentric": "Slider" if lock_rotation else "Cylindrical", "parallel": "Parallel",
                  "perpendicular": "Perpendicular", "angle": "Angle"}[kind]
    j = _joint_group(asm).newObject("App::FeaturePython", "Joint")
    JointObject.Joint(j, JointObject.JointTypes.index(joint_type))
    _view(j, "ViewProviderJoint")
    j.Label = _mate_name(asm, kind)
    for prop, value in (("MateType", kind), ("Alignment", align)):
        j.addProperty("App::PropertyString", prop, "MCP", "How the FreeCAD-MCP-NET add-on made this mate")
        setattr(j, prop, value)
    j.addProperty("App::PropertyBool", "Flip", "MCP", "Distance measured to the other side of the first face")
    j.Flip = bool(flip)
    if kind == "distance":
        j.Distance = spec["distance"]
    elif joint_type == "Distance":
        j.Distance = 0
    if kind == "angle":
        j.Angle = spec["angle"]
    s1, s2 = _sub(c1, n1), _sub(c2, n2)
    j.Proxy.setJointConnectors(j, [(c1, [s1, s1]), (c2, [s2, s2])])
    _solve(asm)

    j.addProperty("App::PropertyBool", "Swapped", "MCP", "FreeCAD put the second side first")
    j.Swapped = j.Reference1[0] is not c1

    # The solver lands on whichever solution is nearest, so when the mate does not hold as solved (the wrong side or
    # the wrong way round), try the distance on the other side and the moving component turned over, then give up.
    tries = [(False, 1)]
    if kind == "distance" and spec["distance"] > 0:
        tries.append((False, -1))
    if kind in ("coincident", "distance", "parallel", "tangent", "angle"):
        tries.append((True, 1))
        if kind == "distance" and spec["distance"] > 0:
            tries.append((True, -1))
    solved = {c: App.Placement(c.Placement) for c in components(asm)}
    measured, first_broken = {}, None
    for turn, sign in tries:
        if turn or sign < 0:
            for c, p in solved.items():
                c.Placement = p
            if kind == "distance":
                j.Distance = sign * spec["distance"]
            if turn:
                _flip(moving, _geometry(moving, n1 if moving is c1 else n2))
            try:
                _solve(asm)
            except OpError:
                continue
        holds, measured = check_mate(j)
        broken = _check_all(asm, skip=(j,))
        if first_broken is None:
            first_broken = broken
        if holds and not broken:
            break
    else:
        broken = first_broken
        if broken:
            raise OpError(f"The {kind} mate conflicts with {', '.join(broken)}: FreeCAD could not keep them all, so it was "
                          "undone.", "mate_conflict")
        what = f" with alignment {align}" if align != "closest" else ""
        raise OpError(f"FreeCAD could not make the {kind} mate{what} hold together with the other mates (it measures "
                      f"{measured}), so it was undone. Check the faces with get_component_faces.", "mate_conflict")
    doc.recompute()
    return {"mate": j.Label, "type": kind, "freecad_joint": joint_type, "components": [c1.Label, c2.Label],
            "faces": [_ref_name(n1), _ref_name(n2)], "measured": measured, "moved": moving.Label,
            "placement": [_summary(asm, c) for c in (c1, c2)]}


@op("edit_mate", modifies=True)
def edit_mate(name, distance=None, angle=None, document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    _modules()
    j = model.by_name(mates(asm), str(name or "").strip())
    if j is None:
        raise OpError(f"No mate '{name}'. Mates: {', '.join(m.Label for m in mates(asm)) or 'none'}.", "no_mate")
    if (distance is None) == (angle is None):
        raise OpError("Give the new distance or the new angle.")
    spec = _spec(j)
    if distance is not None:
        if spec["kind"] != "distance":
            raise OpError(f"{j.Label} is a {spec['kind']} mate: only a distance mate has a distance.")
        d = model.number(distance, "distance")
        if d < 0:
            raise OpError("distance must be 0 or more")
        old = {"distance": spec["distance"]}
        now = _value(j.Distance, "mm")
        j.Distance = math.copysign(d, now if now != 0 else 1.0)
    else:
        if spec["kind"] != "angle":
            raise OpError(f"{j.Label} is a {spec['kind']} mate: only an angle mate has an angle.")
        a = model.number(angle, "angle")
        if not 0 <= a <= 180:
            raise OpError("angle must be 0 to 180 degrees")
        old = {"angle": spec["angle"]}
        j.Angle = a
    _solve(asm)
    holds, measured = check_mate(j)
    broken = _check_all(asm, skip=(j,))
    if not holds or broken:
        raise OpError(f"FreeCAD could not make {j.Label} hold at the new value"
                      f"{' together with ' + ', '.join(broken) if broken else ''}, so it was undone.", "mate_conflict")
    (c1, _), (c2, _) = _faces_of(j)
    new = {"distance": d} if distance is not None else {"angle": a}
    return {"mate": j.Label, **new, "old": old, "measured": measured, "placement": [_summary(asm, c) for c in (c1, c2) if c is not None]}


@op("remove_from_assembly", modifies=True)
def remove_from_assembly(names, document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    _modules()
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list) or not names:
        raise OpError("Name at least one component or mate.")
    comps, joints, missing = [], [], []
    for raw in names:
        n = str(raw or "").strip()
        hit = model.by_name(components(asm), n)
        if hit is not None:
            comps.append(hit)
            continue
        hit = model.by_name(mates(asm), n)
        (joints if hit is not None else missing).append(hit if hit is not None else n)
    if missing:
        raise OpError(f"Not found: {', '.join(missing)}. Nothing was removed. Components: "
                      f"{', '.join(c.Label for c in components(asm)) or 'none'}; mates: "
                      f"{', '.join(m.Label for m in mates(asm)) or 'none'}.", "not_found")
    removed_mates = [j.Label for j in joints]
    with_comps = []
    for j in list(mates(asm)):
        if j in joints:
            continue
        (a, _), (b, _) = _faces_of(j)
        if a in comps or b in comps:
            with_comps.append(j.Label)
            joints.append(j)
    for j in joints:
        doc.removeObject(j.Name)
    removed_comps = []
    for c in comps:
        _unground(asm, c)
        removed_comps.append(c.Label)
        inner = [o for o in c.OutListRecursive if o.Document is doc and o.TypeId in ("App::Link", SUBASSEMBLY)] if _is_sub(c) else []
        doc.removeObject(c.Name)
        for o in inner:   # a subassembly's own links of its parts
            if doc.getObject(o.Name) is not None:
                doc.removeObject(o.Name)
    if mates(asm):
        _solve(asm)
    return {"components": removed_comps, "mates": removed_mates, "mates_removed_with_components": with_comps,
            "components_left": len(components(asm)), "mates_left": len(mates(asm))}


@op("check_assembly")
def check_assembly(interference=True, document=None):
    doc = documents.find(document)
    asm = assembly(doc)
    _modules()
    status = "ok"
    if mates(asm):
        code = asm.solve()
        doc.recompute()
        if code < 0:
            status = SOLVER.get(code, f"error {code}")
    comps = [_component_entry(asm, c) for c in components(asm)]
    joint_list = [mate_entry(j) for j in mates(asm)]
    clashes = None
    if interference and len(comps) > 1:
        clashes = []
        parts = [(c, shape(c)) for c in components(asm)]
        for i, (a, sa) in enumerate(parts):
            for b, sb in parts[i + 1:]:
                if not sa.BoundBox.intersect(sb.BoundBox):
                    continue
                try:
                    v = sa.common(sb).Volume
                except Exception:
                    continue
                if v > 1e-6:
                    clashes.append({"components": [a.Label, b.Label], "volume": round(v, 6)})
    volume, mass, missing_material = 0.0, 0.0, []
    for c in components(asm):
        for label, body, v in bodies_of(c):
            volume += v
            _, density = materials.body_material(body) if body is not None else (None, None)
            if density is None:
                missing_material.append(c.Label if label == c.Label else f"{c.Label}/{label}")
            else:
                mass += materials.mass_kg(v, density)
    box = None
    if components(asm):
        bb = App.BoundBox()
        for c in components(asm):
            bb.add(shape(c).BoundBox)
        box = {"min": model.vec(App.Vector(bb.XMin, bb.YMin, bb.ZMin)), "max": model.vec(App.Vector(bb.XMax, bb.YMax, bb.ZMax)),
               "size": model.vec(App.Vector(bb.XLength, bb.YLength, bb.ZLength))}
    full = sum(1 for c in comps if c["definition"] == "fully_defined")
    return {"assembly": doc.Label, "solver": status, "component_count": len(comps), "fully_defined": full,
            "under_defined": len(comps) - full, "mates_not_holding": sum(1 for m in joint_list if m["holds"] is False),
            "interference_count": None if clashes is None else len(clashes),
            "total_volume": round(volume, 6), "mass_kg": round(mass, 6) if not missing_material else None,
            "without_material": missing_material, "bounding_box": box,
            "components": comps, "mates": joint_list, "interferences": clashes}
