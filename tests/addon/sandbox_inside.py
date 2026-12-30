# SPDX-License-Identifier: MPL-2.0
"""Runs INSIDE a throwaway FreeCAD started by start_sandbox.py: puts the add-on on the path and starts its server on
the sandbox port, with a private user-data folder. Reads FC_PORT, FC_ADDON_DIR and FC_SANDBOX_DIR."""
import os
import sys

import FreeCAD

base = os.environ["FC_SANDBOX_DIR"]
os.makedirs(base, exist_ok=True)
FreeCAD.getUserAppDataDir = lambda: base + os.sep
sys.path.insert(0, os.environ["FC_ADDON_DIR"])
# An installed copy of the add-on (in FreeCAD's Mod folder) is imported while FreeCAD starts: drop it, so the sandbox
# runs the code under test.
# (freecad_mcp_net is the package's name before 1.3.3.)
for name in [m for m in sys.modules if m.split(".")[:2] == ["freecad", "mcp_net"] or m.split(".")[0] == "freecad_mcp_net"]:
    del sys.modules[name]
import freecad  # noqa: E402  (FreeCAD fixes the namespace's folders as it starts: put the code under test first)

freecad.__path__.insert(0, os.path.join(os.environ["FC_ADDON_DIR"], "freecad"))
from freecad.mcp_net import server  # noqa: E402

if not os.path.abspath(server.__file__).startswith(os.path.abspath(os.environ["FC_ADDON_DIR"])):
    raise RuntimeError(f"The sandbox loaded the add-on from {server.__file__}, not from {os.environ['FC_ADDON_DIR']}")

FreeCAD.newDocument("SANDBOX_MARKER")
FreeCAD.Console.PrintMessage(server.start(int(os.environ["FC_PORT"]), os.environ.get("FC_TOKEN", "")) + "\n")

# Test-only operations, registered here and never shipped: they set what get_selection reads, as a user's clicks would.
from freecad.mcp_net import documents as _documents, model as _model  # noqa: E402
from freecad.mcp_net.registry import op as _op  # noqa: E402


@_op("sandbox_select")
def _sandbox_select(items=None, top=None, document=None):
    """Replaces the selection with ``items``: {"object": label, "sub": "Face3"} or {"object": label, "face_at" or
    "edge_at": [x, y, z]} (the element at that point, picked there). ``top`` selects through a parent such as a body or
    an assembly: the object's subname path is then "<object>.<element>"."""
    import FreeCADGui as Gui

    doc = _documents.find(document)
    Gui.Selection.clearSelection()
    for it in items or []:
        obj = _model.feature(doc, it["object"])
        sub, at = it.get("sub", ""), None
        for key, find in (("face_at", _model.face_at), ("edge_at", _model.edge_at)):
            if key in it:
                at = _model.point(it[key])
                sub = find(obj.Shape, at)[0]
        root = _model.feature(doc, top) if top else obj
        path = f"{obj.Name}.{sub}" if top else sub
        if at is None:
            Gui.Selection.addSelection(doc.Name, root.Name, path)
        else:
            Gui.Selection.addSelection(doc.Name, root.Name, path, at.x, at.y, at.z)
    return {"selected": len(Gui.Selection.getSelectionEx(doc.Name, 0))}


@_op("sandbox_edit")
def _sandbox_edit(sketch=None, document=None):
    """Opens ``sketch`` for editing, as double-clicking it would, or closes the one open (no sketch)."""
    import FreeCADGui as Gui

    doc = _documents.find(document)
    gui_doc = Gui.getDocument(doc.Name)
    if sketch:
        gui_doc.setEdit(_model.feature(doc, sketch).Name)
    else:
        gui_doc.resetEdit()
    return {"editing": sketch}
