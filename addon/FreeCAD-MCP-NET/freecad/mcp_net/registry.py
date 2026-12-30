# SPDX-License-Identifier: MPL-2.0
"""The operations the add-on offers, and how one is run.

Every operation is a plain function registered with ``@op``. It is called on FreeCAD's GUI thread with the request's
``params`` as keyword arguments, and returns something JSON can encode. An operation that changes a document is
registered with ``modifies=True``: it runs inside an undo transaction, the document is recomputed afterwards, and if the
operation fails or leaves a feature in error the whole transaction is undone, so a failed call leaves the model as it was.
"""

import inspect
import os
import re

import FreeCAD as App

PROTOCOL_VERSION = 1


def _version():
    """The project's version, from the package.xml that FreeCAD loaded the add-on through: the repository's or the
    release's top folder, above this package (addon/FreeCAD-MCP-NET/freecad/mcp_net). The one source of the version."""
    folder = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        folder = os.path.dirname(folder)
        try:
            with open(os.path.join(folder, "package.xml"), encoding="utf-8") as f:
                m = re.search(r"<version>\s*([^<\s]+)\s*</version>", f.read())
        except OSError:
            continue
        if m:
            return m.group(1)
    return "unknown"


ADDON_VERSION = _version()


class OpError(Exception):
    """A failure the caller can act on: bad input, or a model that cannot take the change. The message is shown as is."""

    def __init__(self, message, code="bad_request"):
        super().__init__(message)
        self.code = code


_OPS = {}
_STEPS = {}   # (document Name, id) -> the number of the last undo step the add-on made in it
_RECORDED = {}   # (document Name, id) -> the names of the add-on's steps FreeCAD recorded (a change of nothing is not)

TAG = " #"   # an undo step the add-on makes is named "<operation> #<n>", n counting up in each document


def _key(doc):
    return doc.Name, id(doc)


_PER_DOCUMENT = [_STEPS, _RECORDED]   # tables keyed by _key; checkpoints.py adds its own


def remembered():
    """How many documents the add-on holds undo steps or checkpoints for: the open ones at most."""
    return len({k for table in _PER_DOCUMENT for k in table})


def forget_closed():
    """Drops what the add-on remembers about documents that are no longer open, however they were closed. A closed
    document's key could otherwise be reused by a new document with the same name at the same address, which would then
    inherit its undo steps and checkpoints."""
    import FreeCAD as App

    open_keys = {_key(d) for d in App.listDocuments().values()}
    for table in _PER_DOCUMENT:
        for k in [k for k in table if k not in open_keys]:
            del table[k]


def last_step(doc):
    """The number of the last undo step the add-on made in this document (0 for none)."""
    return _STEPS.get(_key(doc), 0)


def recorded_after(doc, step):
    """The name of the first undo step the add-on recorded in this document after step number ``step``, or None."""
    return next((n for n in _RECORDED.get(_key(doc), []) if step_number(n) > step), None)


def step_number(name):
    """The number in an undo step's name, or None for a step the add-on did not make (one made in FreeCAD's window)."""
    head, sep, n = (name or "").rpartition(TAG)
    return int(n) if sep and head and n.isdigit() else None


def step_label(name):
    """An undo step's name without the add-on's number: "fillet #12" -> "fillet"."""
    return name.rpartition(TAG)[0] if step_number(name) is not None else name


def op(name, modifies=False):
    """Registers an operation under ``name``."""

    def register(fn):
        if name in _OPS:
            raise ValueError(f"operation {name} is registered twice")
        _OPS[name] = (fn, modifies)
        return fn

    return register


def names():
    return sorted(_OPS)


def describe():
    """Each operation with its parameters, for the status reply."""
    out = {}
    for name, (fn, modifies) in sorted(_OPS.items()):
        out[name] = {"modifies": modifies, "params": list(inspect.signature(fn).parameters)}
    return out


def _errors(doc):
    """Names of the objects in the document that are in error, with their messages; objects out of use (suppressed, or a
    sketch whose features are all suppressed) do not count."""
    from .model import inactive

    found = {}
    for o in doc.Objects:
        try:
            if ("Invalid" in o.State or "Error" in o.State) and not inactive(o):
                found[o.Name] = o.getStatusString() if hasattr(o, "getStatusString") else "error"
        except Exception:
            pass
    return found


def _document_for(params):
    """The document a modifying operation works on: the one it names, or the active one (None when there is none)."""
    from . import documents

    return documents.find(params.get("document"), required=False)


def run(method, params):
    """Runs one operation. Must be called on the GUI thread."""
    entry = _OPS.get(method)
    if entry is None:
        raise OpError(f"Unknown operation '{method}'. Call status for the list.", "unknown_method")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise OpError("params must be an object of named values")
    from . import units

    forget_closed()
    params = dict(params)
    unit = units.parse(params.pop("unit", None))
    try:
        result = _run(method, entry, units.call(method, params, unit))
    except BaseException:
        units.reset()
        raise
    return units.reply(result)


def _carry_colours(doc, names):
    """New features take their body's colour (appearance.carry_body_colours), inside the change's transaction so undo
    takes both back. Colour is only looks: a failure here must not fail the change."""
    from . import appearance

    try:
        appearance.carry_body_colours(doc, names)
    except Exception as e:   # noqa: BLE001
        App.Console.PrintWarning(f"FreeCAD-MCP-NET: could not carry a body's colour to its new features: {e}\n")


def _run(method, entry, params):
    fn, modifies = entry
    try:
        inspect.signature(fn).bind(**params)
    except TypeError as e:
        raise OpError(f"{method}: {e}") from None

    if not modifies:
        return fn(**params)

    doc = _document_for(params)
    if doc is None:
        return fn(**params)   # no document to protect: the operation reports that itself
    before = _errors(doc)
    names = {o.Name for o in doc.Objects}
    step = last_step(doc) + 1
    doc.openTransaction(f"{method}{TAG}{step}")
    try:
        result = fn(**params)
        doc.recompute()
        new = {k: v for k, v in _errors(doc).items() if k not in before}
        if new:
            what = "; ".join(f"{doc.getObject(k).Label}: {v}" for k, v in new.items())
            raise OpError(f"The change put features into error ({what}), so it was undone.", "feature_error")
        _carry_colours(doc, names)
    except BaseException:
        doc.abortTransaction()
        try:
            doc.recompute()
        except Exception:
            pass
        raise
    doc.commitTransaction()
    _STEPS[_key(doc)] = step
    name = f"{method}{TAG}{step}"
    if doc.UndoNames and doc.UndoNames[0] == name:
        _RECORDED.setdefault(_key(doc), []).append(name)
    return result
