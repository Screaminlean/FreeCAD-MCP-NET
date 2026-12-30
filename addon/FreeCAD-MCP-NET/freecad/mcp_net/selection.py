# SPDX-License-Identifier: MPL-2.0
"""What the user has selected in FreeCAD's window, so they can point at a face, an edge or a dimension and describe a
change instead of putting it into words.

Each selected item is reported the way the other tools name it:

- a face, edge or corner of a part: its id and a point on it, as ``get_geometry`` gives them (to pass to fillet_edges,
  create_sketch_on_face, shell ...), with the features that built it (``built_by``: the newest last) and their sketches,
  for list_dimensions;
- a face or edge of an assembly's component: the component and the face or edge number ``get_component_faces`` gives,
  for add_mate;
- in a sketch open for editing: a shape by the number ``edit_sketch`` gives, or a dimension by the name
  ``list_dimensions`` and ``set_dimensions`` use;
- a whole object picked in the tree or the view: its name and kind.

Selection belongs to FreeCAD's window, so this needs the GUI. It changes nothing.
"""

from . import assembly, dimensions, documents, model
from .inspection import _edge, _face, _point_on
from .registry import OpError, op

_KINDS = {"PartDesign::Body": "body", "Sketcher::SketchObject": "sketch", "PartDesign::Plane": "datum plane",
          "Assembly::AssemblyObject": "assembly", "App::Link": "component", "App::Part": "part container",
          "App::Origin": "origin", "App::Plane": "origin plane", "App::Line": "origin axis"}


def _kind(obj):
    t = obj.TypeId
    if t in _KINDS:
        return _KINDS[t]
    if t.startswith("PartDesign::"):
        return "feature"
    return t


def _split(sub):
    """(object names along the path, element) of a subname such as 'Body.Pad.Face3' or 'Body.Pad.;g3;SKT.Face3'."""
    parts = [p for p in sub.split(".") if p and not p.startswith(";")]
    if sub and not sub.endswith(".") and parts:
        return parts[:-1], parts[-1]
    return parts, ""


def _path(top, names):
    """The objects a subname passes through, top first, following links into the documents they come from."""
    out, here = [top], top
    for n in names:
        nxt = None
        try:
            nxt = here.getSubObject(n + ".", 1)
        except Exception:
            pass
        if nxt is None:
            nxt = here.Document.getObject(n)
        if nxt is None:
            break
        out.append(nxt)
        here = nxt
    return out


def _sub_shape(top, sub):
    """The selected face, edge or vertex, placed as it is drawn (global coordinates)."""
    import Part

    try:
        s = Part.getShape(top, sub, needSubElement=True)
        return None if s is None or s.isNull() else s
    except Exception:
        return None


def _element_point(shape, picked):
    if picked is not None:
        return picked
    if shape is None:
        return None
    if shape.ShapeType == "Face":
        return _point_on(shape)
    if shape.ShapeType == "Edge":
        a, b = shape.ParameterRange
        return shape.valueAt((a + b) / 2)
    if shape.Vertexes:
        return shape.Vertexes[0].Point
    return None


def _built_by(body, p):
    """The features of the body whose own added or removed shape passes through p, oldest first, with their sketches."""
    import Part

    local = body.Placement.inverse().multVec(p) if not body.Placement.isIdentity() else p
    vertex = Part.Vertex(local)
    out = []
    for f in body.Group:
        tool = getattr(f, "AddSubShape", None)
        if tool is None or tool.isNull() or getattr(f, "Suppressed", False):
            continue
        try:
            if tool.distToShape(vertex)[0] > 1e-4:
                continue
        except Exception:
            continue
        sketches = [o.Label for o in f.OutList if o.TypeId == "Sketcher::SketchObject"]
        out.append({"feature": f.Label, "type": f.TypeId.split("::")[-1], "sketches": sketches})
    return out


def _part_element(entry, body, element, shape, p):
    """A face, edge or corner of a part's body, by its get_geometry id."""
    solid = model.solid(body)
    if solid is None or p is None:
        return
    kind = element.rstrip("0123456789")
    try:
        if kind == "Face":
            fid, face = model.face_at(solid, p)
            row = _face(int(fid[4:]) - 1, face)
            row["picked"] = model.vec(p)
            entry["face"] = row
        elif kind == "Edge":
            eid, edge = model.edge_at(solid, p)
            entry["edge"] = _edge(int(eid[4:]) - 1, edge)
        elif kind == "Vertex":
            entry["vertex"] = {"point": model.vec(shape.Vertexes[0].Point if shape is not None else p)}
    except OpError:
        entry["note"] = "It is not on the body's final shape: it may be on an earlier feature, or on a hidden one."
        return
    if kind == "Face":
        entry["built_by"] = _built_by(body, p)


def _component_element(entry, asm, comp, element, p):
    """A face or edge of an assembly's component, by the number get_component_faces gives it."""
    kind = element.rstrip("0123456789")
    if p is None or kind not in ("Face", "Edge"):
        return
    items = assembly._elements(comp, kind + "s")
    best, best_d = None, model.PICK_TOLERANCE
    import Part

    vertex = Part.Vertex(p)
    for i, (shape, _, _, part) in enumerate(items):
        d = shape.distToShape(vertex)[0]
        if d <= best_d:
            best, best_d = (i, shape, part), d
    if best is None:
        return
    i, shape, part = best
    if kind == "Face":
        row = assembly.face_entry(i, shape, part)
        row["picked"] = model.vec(p)
        entry["face"] = row
    else:
        entry["edge"] = assembly.edge_entry(i, shape, part)


def _sketch_element(entry, s, element):
    """A shape, point or dimension of a sketch open for editing: FreeCAD names them by the sketch's own numbering."""
    kind = element.rstrip("0123456789")
    number = element[len(kind):]
    n = int(number) if number else None
    if kind == "Constraint" and n is not None:
        dims = [d for d in dimensions._sketch_dims(s) if d.index == n - 1]
        if dims:
            entry["dimension"] = dims[0].row()
        else:
            c = s.Constraints[n - 1] if n <= len(s.Constraints) else None
            entry["constraint"] = {"number": n, "type": c.Type if c else None}
    elif kind == "Edge" and n is not None:
        rows = dimensions.shapes(s)
        if n <= len(rows):
            entry["shape"] = rows[n - 1]
    elif kind == "ExternalEdge":
        entry["shape"] = {"type": "external geometry", "number": n}
    elif kind == "Vertex" and n is not None:
        try:
            g, pos = s.getGeoVertexIndex(n - 1)
        except Exception:
            return
        what, point = dimensions._element(s, g, pos)
        entry["point_of"] = {"shape": g + 1 if g >= 0 else None, "what": what, "point": point}
    elif element == "RootPoint":
        entry["point_of"] = {"what": "the sketch origin", "point": [0.0, 0.0]}
    elif element in ("H_Axis", "V_Axis"):
        entry["point_of"] = {"what": "the sketch's horizontal axis" if element == "H_Axis" else "the sketch's vertical axis"}


def _editing(doc):
    """The sketch open for editing in doc's window, if any."""
    import FreeCADGui as Gui

    gui_doc = Gui.getDocument(doc.Name)
    vp = gui_doc.getInEdit() if gui_doc is not None else None
    obj = getattr(vp, "Object", None)
    return obj if getattr(obj, "TypeId", "") == "Sketcher::SketchObject" else None


def _item(doc, top, sub, picked, editing):
    names, element = _split(sub)
    path = _path(top, names)
    leaf = path[-1]
    if element and not any(element.startswith(k) for k in ("Face", "Edge", "Vertex", "Constraint", "ExternalEdge",
                                                          "RootPoint", "H_Axis", "V_Axis")):
        # The last part of the path is an object, not a face or edge.
        found = _path(leaf, [element])
        if len(found) > 1:
            leaf, element = found[-1], ""
            path.append(leaf)
    entry = {"object": leaf.Label, "kind": _kind(leaf)}
    if element:
        entry["element"] = element
    body = next((o for o in path if o.TypeId == "PartDesign::Body"), None)
    if body is not None and body is not leaf:
        entry["body"] = body.Label
    if leaf.TypeId == "Sketcher::SketchObject" and editing is leaf:
        entry["editing"] = True
        if element:
            _sketch_element(entry, leaf, element)
        return entry
    shape = _sub_shape(top, sub) if element else None
    p = _element_point(shape, picked) if element else None
    asm = next((o for o in path if o.TypeId == "Assembly::AssemblyObject"), None)
    if asm is not None:
        comps = assembly.components(asm)
        comp = next((o for o in path if o in comps), None)
        if comp is not None:
            entry["component"] = comp.Label
            if element:
                _component_element(entry, asm, comp, element, p)
        return entry
    if element and body is None and leaf.TypeId == "PartDesign::Body":
        body = leaf
    if element and body is not None:
        _part_element(entry, body, element, shape, p)
    elif element and p is not None:
        entry["point"] = model.vec(p)
    return entry


@op("get_selection")
def get_selection(document=None):
    """What is selected in FreeCAD's window, in the document: faces, edges and corners with the ids and points the
    other tools take, sketch shapes and dimensions while a sketch is being edited, and whole objects."""
    if not documents.gui_up():
        raise OpError("The selection belongs to FreeCAD's window: this FreeCAD runs without one.", "no_gui")
    import FreeCADGui as Gui

    doc = documents.find(document)
    editing = _editing(doc)
    items = []
    for sel in Gui.Selection.getSelectionEx(doc.Name, 0):
        subs = list(sel.SubElementNames) or [""]
        picked = list(getattr(sel, "PickedPoints", []) or [])
        for i, sub in enumerate(subs):
            p = picked[i] if i < len(picked) and sub and not sub.endswith(".") else None
            items.append(_item(doc, sel.Object, sub, p, editing))
    reply = {"document": doc.Label, "count": len(items), "selection": items}
    if editing is not None:
        reply["editing_sketch"] = editing.Label
    if not items:
        reply["hint"] = ("Nothing is selected in this document. Ask the user to click the face, edge or dimension they "
                         "mean in FreeCAD (Ctrl+click for more than one), then call get_selection again.")
    return reply
