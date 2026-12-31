# SPDX-License-Identifier: MPL-2.0
"""Looking at the part: a summary (volume, size, sketches), its faces and edges with a point on each, and a screenshot."""

import base64
import os
import tempfile

import FreeCAD as App
import Part

from . import appearance, documents, materials, model
from .registry import OpError, op


def _box(bb):
    return {"min": [round(bb.XMin, 6) + 0.0, round(bb.YMin, 6) + 0.0, round(bb.ZMin, 6) + 0.0],
            "max": [round(bb.XMax, 6) + 0.0, round(bb.YMax, 6) + 0.0, round(bb.ZMax, 6) + 0.0],
            "size": [round(bb.XLength, 6) + 0.0, round(bb.YLength, 6) + 0.0, round(bb.ZLength, 6) + 0.0]}


@op("get_model_summary")
def get_model_summary(document=None):
    """Each body's volume, area, size, validity, material and mass, and how well defined every sketch is."""
    doc = documents.find(document)
    out, mass, unset = [], 0.0, []
    for b in model.bodies(doc):
        s = model.solid(b)
        entry = {"body": b.Label, "tip": b.Tip.Label if b.Tip else None,
                 "features": len([o for o in b.Group if not o.TypeId.startswith("App::Origin")])}
        name, density = materials.body_material(b)
        entry["material"] = name
        if density is not None:
            entry["density_kg_m3"] = round(density, 3)
        look = appearance.body_color(b)
        if look is not None:
            entry["appearance"] = look
        if s is not None:
            entry.update(volume=round(s.Volume, 3), area=round(s.Area, 3), solids=len(s.Solids),
                         valid=bool(s.isValid()), bounding_box=_box(s.BoundBox))
            if density is None:
                unset.append(b.Label)
            else:
                entry["mass_kg"] = round(materials.mass_kg(s.Volume, density), 6)
                mass += entry["mass_kg"]
        out.append(entry)
    sk = [model.definition(x) for x in model.sketches(doc)]
    reply = {"document": doc.Label, "unit": "mm", "bodies": out, "total_volume": round(model.volume(doc), 3),
             "total_mass_kg": round(mass, 6) if not unset and any("mass_kg" in e for e in out) else None,
             "sketches": sk, "sketches_not_fully_defined": [d["sketch"] for d in sk if d["definition"] != "fully_defined"]}
    if unset:
        reply["no_material"] = unset
    return reply


@op("get_document_info")
def get_document_info(document=None):
    """The document's file, dates and history, and each body with its material, volume and mass, with counts of what is in it."""
    from . import checkpoints

    doc = documents.find(document)
    path = doc.FileName or None
    bodies, mass, unset, names = [], 0.0, [], []
    for b in model.bodies(doc):
        s = model.solid(b)
        name, density = materials.body_material(b)
        entry = {"body": b.Label, "material": name, "tip": b.Tip.Label if b.Tip else None,
                 "features": len([o for o in b.Group if not o.TypeId.startswith("App::Origin")])}
        if density is not None:
            entry["density_kg_m3"] = round(density, 3)
            if name not in names:
                names.append(name)
        if s is not None:
            entry["volume"] = round(s.Volume, 3)
            if density is None:
                unset.append(b.Label)
            else:
                entry["mass_kg"] = round(materials.mass_kg(s.Volume, density), 6)
                mass += entry["mass_kg"]
        bodies.append(entry)
    objs = [o for o in doc.Objects if not o.TypeId.startswith("App::") or o.TypeId == "App::Part"]
    count = lambda pred: sum(1 for o in objs if pred(o))
    reply = {
        "document": doc.Label, "internal_name": doc.Name, "file": path,
        "saved": bool(path) and os.path.isfile(path), "file_bytes": os.path.getsize(path) if path and os.path.isfile(path) else None,
        "modified": bool(getattr(doc, "Modified", False)), "active": App.ActiveDocument is doc,
        "created": doc.CreationDate if doc.CreationDate not in ("", "Unknown") else None,
        "last_saved": doc.LastModifiedDate if doc.LastModifiedDate not in ("", "Unknown") else None,
        "bodies": bodies, "materials": names,
        "total_volume": round(model.volume(doc), 3),
        "total_mass_kg": round(mass, 6) if not unset and any("mass_kg" in e for e in bodies) else None,
        "sketches": count(lambda o: o.TypeId == "Sketcher::SketchObject"),
        "reference_planes": [o.Label for o in objs if o.TypeId == "PartDesign::Plane"],
        "features": count(lambda o: o.TypeId.startswith("PartDesign::") and o.TypeId not in ("PartDesign::Body", "PartDesign::Plane")),
        "undo_steps": len(doc.UndoNames), "checkpoints": [c["name"] for c in checkpoints._list(doc)],
    }
    if unset:
        reply["no_material"] = unset
    from . import resources

    reply["freecad_process"], warning = resources.usage()
    if warning:
        reply["warning"] = warning
    return reply


def _point_on(face):
    """A point that is on the face itself (a face's centre of mass can be in a hole)."""
    c = face.CenterOfMass
    if face.isInside(c, 1e-6, True):
        return c
    u0, u1, v0, v1 = face.ParameterRange
    for i in range(1, 8):
        for j in range(1, 8):
            p = face.valueAt(u0 + (u1 - u0) * i / 8, v0 + (v1 - v0) * j / 8)
            if face.isInside(p, 1e-6, True):
                return p
    return face.Vertexes[0].Point


def _face(i, f):
    p = _point_on(f)
    entry = {"id": f"Face{i + 1}", "type": type(f.Surface).__name__, "area": round(f.Area, 4), "point": model.vec(p)}
    try:
        u, v = f.Surface.parameter(p)
        entry["normal"] = model.vec(f.normalAt(u, v))
    except Exception:
        pass
    if isinstance(f.Surface, Part.Cylinder):
        entry["radius"] = round(f.Surface.Radius, 6)
        entry["axis"] = model.vec(f.Surface.Axis)
    return entry


def _edge(i, e):
    a, b = e.ParameterRange
    entry = {"id": f"Edge{i + 1}", "type": type(e.Curve).__name__, "length": round(e.Length, 4),
             "point": model.vec(e.valueAt((a + b) / 2)),
             "start": model.vec(e.Vertexes[0].Point), "end": model.vec(e.Vertexes[-1].Point)}
    if isinstance(e.Curve, Part.Circle):
        entry["center"] = model.vec(e.Curve.Center)
        entry["radius"] = round(e.Curve.Radius, 6)
        entry["closed"] = e.isClosed()
    return entry


GEOMETRY_LIMIT = 100  # faces, and edges, listed by default: a large part can have hundreds, at some 50 tokens each


def _pick(shapes, entry_of, kinds, near, distance, limit):
    """The entries for the shapes that pass the filters, nearest first when there is a point, at most limit of them."""
    found = []
    for i, sh in enumerate(shapes):
        if kinds and type(sh.Surface if isinstance(sh, Part.Face) else sh.Curve).__name__.lower() not in kinds:
            continue
        gap = None
        if near is not None:
            gap = sh.distToShape(Part.Vertex(near))[0]
            if distance is not None and gap > distance + 1e-9:
                continue
        found.append((gap, i, sh))
    if near is not None:
        found.sort(key=lambda f: f[0])
    listed = []
    for gap, i, sh in found[:limit]:
        entry = entry_of(i, sh)
        if gap is not None:
            entry["distance"] = round(gap, 6) + 0.0
        listed.append(entry)
    return listed, len(found)


@op("get_geometry")
def get_geometry(include_faces=True, include_edges=True, types=None, point=None, distance=None, limit=None, document=None):
    """The faces and edges of the body's solid, each with a point on it, to pick them by in other calls.

    types keeps only those surface or curve types (Plane, Cylinder, Line, Circle ...); point keeps what lies within distance
    of it, nearest first (all of them by nearness when distance is left out); limit caps each list (default GEOMETRY_LIMIT).
    Ids stay the solid's own (Face12), whatever is left out."""
    doc = documents.find(document)
    b = model.body(doc)
    s = model.solid(b)
    if s is None:
        raise OpError(f"{b.Label} has no solid yet.")
    if types is not None and (not isinstance(types, list) or not all(isinstance(t, str) and t.strip() for t in types)):
        raise OpError("types must be a list of type names, e.g. [\"Plane\", \"Circle\"]")
    kinds = {t.strip().lower() for t in types} if types else None
    near = model.point(point, "point") if point is not None else None
    if distance is not None:
        if near is None:
            raise OpError("distance needs a point to measure from")
        distance = model.number(distance, "distance")
        if distance < 0:
            raise OpError("distance must not be negative")
    cap = GEOMETRY_LIMIT if limit is None else int(model.number(limit, "limit", True))
    out = {"body": b.Label, "unit": "mm", "bounding_box": _box(s.BoundBox),
           "face_count": len(s.Faces), "edge_count": len(s.Edges)}
    left_out = []
    for key, on, shapes, entry_of in (("faces", include_faces, s.Faces, _face), ("edges", include_edges, s.Edges, _edge)):
        if not on:
            continue
        out[key], matched = _pick(shapes, entry_of, kinds, near, distance, cap)
        if matched > len(out[key]):
            left_out.append(f"{matched - len(out[key])} more {key} match; raise limit or narrow with types or point and distance")
    if left_out:
        out["notes"] = left_out
    return out


_VIEWS = {"iso": "viewIsometric", "isometric": "viewIsometric", "front": "viewFront", "top": "viewTop",
          "right": "viewRight", "back": "viewRear", "left": "viewLeft", "bottom": "viewBottom"}


@op("get_view")
def get_view(view="iso", width=800, height=600, document=None):
    """A PNG of the document's 3D view, as base64."""
    if not documents.gui_up():
        raise OpError("FreeCAD is running without its window, so there is no view to capture.", "no_gui")
    import FreeCADGui as Gui

    doc = documents.find(document)
    key = str(view).strip().lower()
    if key not in _VIEWS:
        raise OpError(f"Unknown view '{view}'. Use {', '.join(_VIEWS)}.")
    w, h = int(model.number(width, "width", True)), int(model.number(height, "height", True))
    if not (16 <= w <= 4096 and 16 <= h <= 4096):
        raise OpError("width and height must be 16 to 4096 pixels")
    gui_doc = Gui.getDocument(doc.Name)
    view_obj = gui_doc.ActiveView if gui_doc else None
    if view_obj is None or not hasattr(view_obj, "saveImage"):
        raise OpError(f"{doc.Label} has no 3D view open.", "no_view")
    getattr(view_obj, _VIEWS[key])()
    view_obj.fitAll()
    fd, path = tempfile.mkstemp(suffix=".png", prefix="fcmcpnet-")
    os.close(fd)
    try:
        view_obj.saveImage(path, w, h, "Current")
        with open(path, "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return {"view": key, "width": w, "height": h, "mime_type": "image/png", "data": data}


_FORMATS = {".step": "step", ".stp": "step", ".stl": "stl", ".iges": "iges", ".igs": "iges", ".brep": "brep"}


@op("export_model")
def export_model(path, overwrite=False, document=None):
    """Writes the document's solids to a STEP, STL, IGES or BREP file (the format comes from the extension), then reads
    the file back to check it."""
    doc = documents.find(document)
    if not isinstance(path, str) or not os.path.isabs(path):
        raise OpError("path must be an absolute path ending in .step, .stp, .stl, .iges, .igs or .brep")
    fmt = _FORMATS.get(os.path.splitext(path)[1].lower())
    if fmt is None:
        raise OpError("The extension must be .step, .stp, .stl, .iges, .igs or .brep.")
    if not os.path.isdir(os.path.dirname(path)):
        raise OpError(f"The folder does not exist: {os.path.dirname(path)}")
    if os.path.exists(path) and not overwrite:
        raise OpError(f"{path} already exists. Pass overwrite=true to replace it.")
    shapes = [s for s in (model.solid(b) for b in model.bodies(doc)) if s is not None]
    if not shapes:
        raise OpError(f"{doc.Label} has no solid to export.")
    shape = shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)
    if fmt == "stl":
        import Mesh
        import MeshPart

        mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.05, AngularDeflection=0.2618, Relative=False)
        mesh.write(path)
        back = Mesh.Mesh(path)
        check = {"triangles": back.CountFacets, "bounding_box": _box(back.BoundBox)}
    else:
        getattr(shape, {"step": "exportStep", "iges": "exportIges", "brep": "exportBrep"}[fmt])(path)
        back = Part.read(path)
        check = {"solids": len(back.Solids), "volume": round(back.Volume, 3), "bounding_box": _box(back.BoundBox)}
    return {"file": path, "format": fmt, "bytes": os.path.getsize(path), "bodies": len(shapes),
            "model_volume": round(sum(s.Volume for s in shapes), 3), "read_back": check}
