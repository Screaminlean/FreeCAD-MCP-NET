# SPDX-License-Identifier: MPL-2.0
"""Documents: create, open, save, close, list and pick the active one."""

import os
import sys

import FreeCAD as App

from .registry import ADDON_VERSION, PROTOCOL_VERSION, OpError, describe, op, remembered


def gui_up():
    return bool(getattr(App, "GuiUp", False))


def find(document=None, required=True):
    """A document by its Name or Label, or the active one when none is named."""
    if document is None or (isinstance(document, str) and not document.strip()):
        doc = App.ActiveDocument
        if doc is None and required:
            raise OpError("No document is open. Call new_document or open_document first.", "no_document")
        return doc
    if not isinstance(document, str):
        raise OpError("document must be a document name")
    docs = App.listDocuments()
    if document in docs:
        return docs[document]
    for d in docs.values():
        if d.Label == document:
            return d
    raise OpError(f"No document named '{document}'. Open: {', '.join(d.Label for d in docs.values()) or 'none'}.", "no_document")


def activate(doc):
    App.setActiveDocument(doc.Name)
    if gui_up():
        import FreeCADGui as Gui

        if Gui.getDocument(doc.Name) is not None:
            Gui.setActiveDocument(doc.Name)


def info(doc):
    kind = "assembly" if any(o.TypeId == "Assembly::AssemblyObject" for o in doc.Objects) else "part"
    return {"document": doc.Name, "label": doc.Label, "kind": kind, "file": doc.FileName or None,
            "modified": bool(getattr(doc, "Modified", False)), "active": App.ActiveDocument is doc}


@op("ping")
def ping():
    return {"pong": True, "protocol": PROTOCOL_VERSION}


@op("status")
def status():
    from . import resources

    process, warning = resources.usage()
    return {"freecad_process": process, "warning": warning,
        "addon": "FreeCAD-MCP-NET", "addon_version": ADDON_VERSION, "protocol": PROTOCOL_VERSION,
        "freecad_version": ".".join(App.Version()[:3]), "python": sys.version.split()[0], "gui": gui_up(),
        "documents": [info(d) for d in App.listDocuments().values()], "remembered_documents": remembered(),
        "operations": describe(),
    }


@op("new_document")
def new_document(name="Part"):
    if not isinstance(name, str) or not name.strip():
        raise OpError("name must be text")
    doc = App.newDocument(name.strip())   # FreeCAD makes the internal Name a valid identifier; the Label keeps the text
    doc.Label = name.strip()
    doc.UndoMode = 1
    activate(doc)
    return info(doc)


@op("list_documents")
def list_documents():
    return [info(d) for d in App.listDocuments().values()]


@op("set_active_document")
def set_active_document(document):
    doc = find(document)
    activate(doc)
    return info(doc)


@op("open_document")
def open_document(path):
    if not isinstance(path, str) or not os.path.isabs(path):
        raise OpError("path must be the absolute path of a .FCStd file")
    if not path.lower().endswith(".fcstd"):
        raise OpError(f"Only FreeCAD files (.FCStd) can be opened: {os.path.basename(path)}")
    if not os.path.isfile(path):
        raise OpError(f"File not found: {path}")
    for d in App.listDocuments().values():
        if d.FileName and os.path.normcase(os.path.abspath(d.FileName)) == os.path.normcase(os.path.abspath(path)):
            activate(d)
            return dict(info(d), already_open=True)
    doc = App.openDocument(path)
    doc.UndoMode = 1
    activate(doc)
    return dict(info(doc), already_open=False)


@op("save_document")
def save_document(document=None, path=None, overwrite=False):
    """Saves in place, or to ``path`` (Save As). A file already at ``path`` is replaced only with ``overwrite``, unless it
    is the document's own file."""
    doc = find(document)
    if path is not None:
        if not isinstance(path, str) or not os.path.isabs(path):
            raise OpError("path must be an absolute path")
        if not path.lower().endswith(".fcstd"):
            path += ".FCStd"
        folder = os.path.dirname(path)
        if not os.path.isdir(folder):
            raise OpError(f"The folder does not exist: {folder}")
        own = bool(doc.FileName) and os.path.normcase(os.path.abspath(doc.FileName)) == os.path.normcase(os.path.abspath(path))
        if os.path.exists(path) and not own and not overwrite:
            raise OpError(f"{path} already exists. Pass overwrite=true to replace it, or choose another name.", "file_exists")
        doc.saveAs(path)
    elif not doc.FileName:
        raise OpError(f"{doc.Label} has never been saved: give path.")
    else:
        doc.save()
    return info(doc)


@op("close_document")
def close_document(document=None, save=False):
    doc = find(document)
    from .assembly import users_of

    used = users_of(doc)
    if used:
        raise OpError(f"{doc.Label} is used by the open assembly {', '.join(used)}: close the assembly first, or its "
                      "components would lose their part.", "in_use")
    if save:
        if not doc.FileName:
            raise OpError(f"{doc.Label} has never been saved: save it with save_document and a path first.")
        doc.save()
    label = doc.Label
    App.closeDocument(doc.Name)
    return {"closed": label, "active": App.ActiveDocument.Label if App.ActiveDocument else None}
