# SPDX-License-Identifier: MPL-2.0
"""Checkpoints: named points in a document's undo history, to roll back to when later steps go wrong.

Every change the add-on makes is one undo step, named "<operation> #<n>" (see registry). A checkpoint records the
newest step in the history when it is made; rolling back undoes every step above it, changes made in FreeCAD's window
included, so the part is exactly as it was. FreeCAD keeps a limited number of undo steps (20 unless raised under
Preferences > General > Document), and a checkpoint whose step has dropped off the history, or has been undone, can no
longer be reached: rollback then refuses before changing anything. Checkpoints live in memory: they end when the
document is closed or FreeCAD stops, as the undo history does.
"""

import datetime

from . import documents, model
from . import registry
from .registry import OpError, op

_CHECKPOINTS = {}   # (document Name, id) -> checkpoints in the order they were made
registry._PER_DOCUMENT.append(_CHECKPOINTS)


def _list(doc):
    return _CHECKPOINTS.setdefault((doc.Name, id(doc)), [])


def _name(name):
    if not isinstance(name, str) or not name.strip():
        raise OpError("Give the checkpoint a name, e.g. 'before-holes'.")
    return name.strip()


def _find(doc, name):
    n = _name(name)
    cp = next((c for c in _list(doc) if c["name"].casefold() == n.casefold()), None)
    if cp is None:
        saved = ", ".join(c["name"] for c in _list(doc))
        raise OpError(f"No checkpoint named '{n}' for {doc.Label}." + (f" Saved: {saved}." if saved else " None are saved for this document."),
                      "not_found")
    return cp


def _steps_since(doc, cp):
    """How many undo steps lie above the checkpoint, or (None, why) when it can no longer be reached."""
    names = list(doc.UndoNames)
    gone = ("FreeCAD's undo history no longer reaches it: it keeps the last 20 steps unless 'Maximum Undo/Redo steps' is raised "
            "under Preferences > General > Document.")
    if cp["marker"] is not None:
        if cp["marker"] in names:
            return names.index(cp["marker"]), None
        return None, "it was undone past, or " + gone
    # the history was empty when the checkpoint was made: every step now in it came after
    first = registry.recorded_after(doc, cp["step"])
    if first is not None and first not in names:
        return None, "it was undone past, or " + gone
    return len(names), None


def _summary(doc, cp):
    n, why = _steps_since(doc, cp)
    return {"name": cp["name"], "created": cp["created"], "steps_since": n, "reachable": n is not None,
            **({"why_not": f"Rollback cannot reach it: {why}"} if why else {}),
            "volume": cp["volume"], "features": cp["features"]}


def _objects(doc):
    """The document's objects that make the part: bodies and what is in them, origins aside."""
    return [o.Label for o in doc.Objects if not o.TypeId.startswith("App::Origin") and o.TypeId not in ("App::Line", "App::Plane")]


def _features(doc):
    return sum(len([o for o in b.Group if not o.TypeId.startswith("App::Origin")]) for b in model.bodies(doc))


@op("create_checkpoint")
def create_checkpoint(name="checkpoint", document=None):
    """Records the document's place in its undo history under ``name`` (replacing a checkpoint of that name)."""
    doc = documents.find(document)
    n = _name(name)
    cps = _list(doc)
    cps[:] = [c for c in cps if c["name"].casefold() != n.casefold()]
    names = list(doc.UndoNames)
    cp = {"name": n, "marker": names[0] if names else None, "step": registry.last_step(doc),
          "created": datetime.datetime.now().strftime("%H:%M:%S"), "volume": round(model.volume(doc), 3), "features": _features(doc),
          "objects": _objects(doc)}
    cps.append(cp)
    reply = {"checkpoint": n, "document": doc.Label, "volume": cp["volume"], "features": cp["features"],
             "undo_steps_in_history": len(names)}
    if len(names) >= 15:
        reply["notes"] = ["FreeCAD keeps the last 20 undo steps unless 'Maximum Undo/Redo steps' is raised under Preferences > "
                          "General > Document, so a checkpoint can be rolled back to only while fewer steps than that follow it."]
    return reply


@op("list_checkpoints")
def list_checkpoints(document=None):
    """The document's checkpoints, oldest first, each with how many undo steps follow it and whether it can be reached."""
    doc = documents.find(document)
    return {"document": doc.Label, "checkpoints": [_summary(doc, c) for c in _list(doc)]}


@op("rollback_to_checkpoint")
def rollback_to_checkpoint(name="checkpoint", document=None):
    """Undoes every step made since the checkpoint. Checkpoints made after it are forgotten; it is kept."""
    doc = documents.find(document)
    cp = _find(doc, name)
    n, why = _steps_since(doc, cp)
    if n is None:
        raise OpError(f"Cannot roll back to '{cp['name']}': {why} Nothing was changed.", "unreachable")
    v0 = model.volume(doc)
    undone = [registry.step_label(s) for s in list(doc.UndoNames)[:n]]
    for _ in range(n):
        doc.undo()
    doc.recompute()
    cps = _list(doc)
    dropped = [c["name"] for c in cps[cps.index(cp) + 1:]]
    del cps[cps.index(cp) + 1:]
    v1 = model.volume(doc)
    reply = {"checkpoint": cp["name"], "steps_undone": n, "undone": undone, "volume_before": round(v0, 3),
             "volume_after": round(v1, 3), "features": _features(doc),
             "matches_checkpoint": abs(v1 - cp["volume"]) < 1e-3 and _objects(doc) == cp["objects"]}
    if not reply["matches_checkpoint"]:
        now = _objects(doc)
        reply["differences"] = {"extra": [o for o in now if o not in cp["objects"]], "missing": [o for o in cp["objects"] if o not in now],
                                "volume_at_checkpoint": cp["volume"]}
    if dropped:
        reply["discarded_newer_checkpoints"] = dropped
    return reply


@op("delete_checkpoint")
def delete_checkpoint(name, document=None):
    """Forgets a checkpoint. The model is not changed."""
    doc = documents.find(document)
    cp = _find(doc, name)
    _list(doc).remove(cp)
    return {"deleted": cp["name"], "document": doc.Label}
