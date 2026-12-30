# SPDX-License-Identifier: MPL-2.0
"""Visibility: what FreeCAD's 3D view draws.

In a part: bodies, features, sketches and datum planes by name, or every datum plane at once. In an assembly:
components and mates by name, or every mate's marker at once (the joints in the assembly's Joints group, and the group
itself). Visibility lives on view objects, which exist only while FreeCAD has its window, so this needs the GUI. It is
saved in the file, and undo takes it back.

Helper geometry is hidden by default: a datum plane once a feature is built from a sketch on it (model.hide_sketch),
and an assembly's mate markers as mates are made (assembly).
"""

from . import assembly, documents, model
from .registry import OpError, op

DATUM_PLANES = ("PartDesign::Plane",)


def visible_now(obj):
    view = getattr(obj, "ViewObject", None)
    return None if view is None else bool(view.Visibility)


def _set(obj, on):
    view = getattr(obj, "ViewObject", None)
    if view is not None and bool(view.Visibility) != on:
        view.Visibility = on


def _names(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise OpError("names must be a name or a list of names")
    return [v.strip() for v in value]


def _part_objects(doc):
    """What a part can show or hide by name: its bodies and what is in them, but not their origins."""
    out = []
    for b in model.bodies(doc):
        out.append(b)
        out.extend(o for o in b.Group if not o.isDerivedFrom("App::Origin"))
    return out


def _part(doc, names, datum_planes, mates):
    if mates:
        raise OpError(f"{doc.Label} is a part, not an assembly: it has no mates.")
    objects = _part_objects(doc)
    targets = []
    for n in names:
        found = model.by_name(objects, n)
        if found is None:
            raise OpError(f"No body, feature, sketch or plane named '{n}' in {doc.Label}. See list_features.", "not_found")
        targets.append(found)
    if datum_planes:
        targets += [o for o in objects if o.TypeId in DATUM_PLANES and o not in targets]
    return targets


def _assembly(doc, names, datum_planes, mates):
    if datum_planes:
        raise OpError(f"{doc.Label} is an assembly: hide a part's datum planes in the part's own file.")
    asm = assembly.assembly(doc)
    comps, joints = assembly.components(asm), assembly.mates(asm)
    targets = []
    for n in names:
        found = model.by_name(comps, n) or model.by_name(joints, n)
        if found is None:
            raise OpError(f"No component or mate named '{n}'. See list_components and check_assembly.", "not_found")
        targets.append(found)
    if mates:
        group = assembly._joint_group(asm)
        targets += [o for o in [group, *group.Group] if o not in targets]
    return targets


@op("set_visibility", modifies=True)
def set_visibility(visible=False, names=None, datum_planes=False, mates=False, document=None):
    """Shows (visible=True) or hides what ``names``, ``datum_planes`` and ``mates`` pick."""
    if not isinstance(visible, bool):
        raise OpError("visible must be true (show) or false (hide)")
    doc = documents.find(document)
    if not documents.gui_up():
        raise OpError("Showing and hiding needs FreeCAD's window: this FreeCAD runs without one.", "no_gui")
    wanted = _names(names)
    if not wanted and not datum_planes and not mates:
        raise OpError("Say what to show or hide: names, datum_planes=true (a part) or mates=true (an assembly).")
    is_asm = any(o.TypeId == "Assembly::AssemblyObject" for o in doc.Objects)
    targets = (_assembly if is_asm else _part)(doc, wanted, bool(datum_planes), bool(mates))
    # Showing or hiding a group shows or hides what is in it too, so compare each one's state before and after.
    before = {o.Name: visible_now(o) for o in targets}
    for o in targets:
        _set(o, visible)
    doc.recompute()
    changed = [o.Label for o in targets if visible_now(o) != before[o.Name]]
    return {"document": doc.Label, "kind": "assembly" if is_asm else "part", "visible": visible,
            "changed": changed, "unchanged": [o.Label for o in targets if o.Label not in changed]}
