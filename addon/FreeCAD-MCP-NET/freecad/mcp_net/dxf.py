# SPDX-License-Identifier: MPL-2.0
"""Exporting flat outlines to DXF: a flat face of the part, or a sketch, for laser, water-jet or plasma cutting.

The file is written here rather than with FreeCAD's DXF exporter, which may show dialogs and depends on preferences. It is
an R12 ASCII DXF in millimetres, which every CAD and CAM program reads: lines, arcs and circles stay exact, and any other
curve (a spline, an ellipse) becomes a polyline within 0.01 mm of it. It is written to a temporary file first and moved
into place, so a failed export never leaves half a file.
"""

import math
import os
import tempfile

import FreeCAD as App
import Part

from . import documents, model
from .registry import OpError, op

DEFLECTION = 0.01   # mm: how far a polyline standing in for a curve may stray from it


def _frame(face):
    """A placement for the face's plane: z along its outward normal, x along the model's X where it can be (else Y)."""
    u0, u1, v0, v1 = face.ParameterRange
    n = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2).normalize()
    x = App.Vector(1, 0, 0) if abs(n.z) > 0.9 else App.Vector(0, 0, 1).cross(n)
    if x.Length < 1e-9:
        x = App.Vector(0, 1, 0)
    x.normalize()
    y = n.cross(x).normalize()
    m = App.Matrix(x.x, y.x, n.x, 0, x.y, y.y, n.y, 0, x.z, y.z, n.z, 0, 0, 0, 0, 1)
    return App.Placement(m), n, x, y


def _largest_flat_face(doc):
    best = None
    for b in model.bodies(doc):
        shape = model.solid(b)
        if shape is None:
            continue
        for i, f in enumerate(shape.Faces):
            if isinstance(f.Surface, Part.Plane) and (best is None or f.Area > best[2].Area):
                best = (b, f"Face{i + 1}", f)
    if best is None:
        raise OpError("The part has no flat face to export.")
    return best


def _angle(p, c):
    return math.degrees(math.atan2(p.y - c.y, p.x - c.x))


def _entities(shape):
    """The shape's edges, lying in z = 0, as DXF entities: ("LINE", ...), ("ARC", ...), ("CIRCLE", ...), ("POLYLINE", ...)."""
    out = []
    for e in shape.Edges:
        c = e.Curve
        p0, p1 = e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)
        if isinstance(c, Part.Line):
            out.append(("LINE", p0, p1))
        elif isinstance(c, Part.Circle):
            if e.isClosed():
                out.append(("CIRCLE", c.Center, c.Radius))
            else:   # the edge runs counter-clockwise about the circle's axis; in the plane that is clockwise if the axis points down
                a, b = (p0, p1) if c.Axis.z > 0 else (p1, p0)
                out.append(("ARC", c.Center, c.Radius, _angle(a, c.Center), _angle(b, c.Center)))
        else:
            pts = e.discretize(Deflection=DEFLECTION)
            out.append(("POLYLINE", pts, e.isClosed()))
    return out


def _num(v):
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _write(path, entities, layers=None):
    """Writes the entities to path, each on its layer (layers, one name per entity; default all on layer 0)."""
    lines = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4",
             "9", "$MEASUREMENT", "70", "1", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for i, ent in enumerate(entities):
        kind = ent[0]
        layer = layers[i] if layers else "0"
        lines += ["0", kind, "8", layer]
        if kind == "LINE":
            _, a, b = ent
            lines += ["10", _num(a.x), "20", _num(a.y), "30", "0", "11", _num(b.x), "21", _num(b.y), "31", "0"]
        elif kind == "CIRCLE":
            _, c, r = ent
            lines += ["10", _num(c.x), "20", _num(c.y), "30", "0", "40", _num(r)]
        elif kind == "ARC":
            _, c, r, a0, a1 = ent
            lines += ["10", _num(c.x), "20", _num(c.y), "30", "0", "40", _num(r), "50", _num(a0), "51", _num(a1)]
        else:
            _, pts, closed = ent
            if closed and len(pts) > 1 and (pts[0] - pts[-1]).Length < 1e-9:
                pts = pts[:-1]
            lines += ["66", "1", "70", "1" if closed else "0"]
            for p in pts:
                lines += ["0", "VERTEX", "8", layer, "10", _num(p.x), "20", _num(p.y), "30", "0"]
            lines += ["0", "SEQEND", "8", layer]
    lines += ["0", "ENDSEC", "0", "EOF"]
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(suffix=".dxf", prefix=".fcmcpnet-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


@op("export_dxf")
def export_dxf(path, point=None, sketch=None, overwrite=False, document=None):
    """Writes a flat face (the largest, or the one at ``point``) or a sketch to a DXF file in millimetres."""
    doc = documents.find(document)
    if not isinstance(path, str) or not os.path.isabs(path) or not path.lower().endswith(".dxf"):
        raise OpError("path must be an absolute path ending in .dxf")
    if not os.path.isdir(os.path.dirname(path)):
        raise OpError(f"The folder does not exist: {os.path.dirname(path)}")
    if os.path.exists(path) and not overwrite:
        raise OpError(f"{path} already exists. Pass overwrite=true to replace it, or choose another name.", "file_exists")
    if point is not None and sketch is not None:
        raise OpError("Give point (a face) or sketch, not both.")

    if sketch is not None:
        s = model.sketch(doc, sketch)
        if s.Shape.isNull() or not s.Shape.Edges:
            raise OpError(f"{s.Label} has nothing to export (construction geometry is left out).")
        local = s.Shape.copy()
        local.transformShape(s.getGlobalPlacement().inverse().toMatrix())
        what, frame = f"sketch {s.Label}", {"sketch": s.Label}
    else:
        if point is not None:
            b = model.body(doc)
            shape = model.solid(b)
            if shape is None:
                raise OpError(f"{b.Label} has no solid yet.")
            face_name, face = model.face_at(shape, model.point(point))
            if not isinstance(face.Surface, Part.Plane):
                raise OpError(f"The face at {model.vec(model.point(point))} is not flat ({type(face.Surface).__name__}). Only flat faces can be exported to DXF.")
        else:
            b, face_name, face = _largest_flat_face(doc)
        pl, n, x, y = _frame(face)
        local = face.copy()
        local.transformShape(pl.inverse().toMatrix())
        box = local.BoundBox
        local.translate(App.Vector(-box.XMin, -box.YMin, -box.ZMin))
        corner = pl.multVec(App.Vector(box.XMin, box.YMin, box.ZMin))
        what = f"face {face_name} of {b.Label} ({round(face.Area, 3)} mm²)"
        frame = {"face": face_name, "normal": model.vec(n), "x_axis": model.vec(x), "y_axis": model.vec(y), "origin": model.vec(corner),
                 "note": "The DXF's x and y run along x_axis and y_axis from origin (the face's lower-left corner) in the model."}
    if local.BoundBox.ZLength > 1e-6:
        raise OpError("That outline is not flat, so it cannot be drawn in a DXF.")
    entities = _entities(local)
    if not entities:
        raise OpError("There is nothing to export.")
    _write(path, entities)
    kinds = {}
    for e in entities:
        kinds[e[0]] = kinds.get(e[0], 0) + 1
    box = local.BoundBox
    return dict(frame, file=path, exported=what, entities=len(entities), entity_counts=kinds, bytes=os.path.getsize(path),
                size_mm=[round(box.XLength, 6) + 0.0, round(box.YLength, 6) + 0.0], dxf_units="millimetres")
