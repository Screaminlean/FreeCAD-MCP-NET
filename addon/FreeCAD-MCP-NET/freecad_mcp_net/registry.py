"""The operations the add-on offers, and how one is run.

Every operation is a plain function registered with ``@op``. It is called on FreeCAD's GUI thread with the request's
``params`` as keyword arguments, and returns something JSON can encode. An operation that changes a document is
registered with ``modifies=True``: it runs inside an undo transaction, the document is recomputed afterwards, and if the
operation fails or leaves a feature in error the whole transaction is undone, so a failed call leaves the model as it was.
"""

import inspect

import FreeCAD as App

PROTOCOL_VERSION = 1
ADDON_VERSION = "0.1.0"


class OpError(Exception):
    """A failure the caller can act on: bad input, or a model that cannot take the change. The message is shown as is."""

    def __init__(self, message, code="bad_request"):
        super().__init__(message)
        self.code = code


_OPS = {}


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
    doc.openTransaction(method)
    try:
        result = fn(**params)
        doc.recompute()
        new = {k: v for k, v in _errors(doc).items() if k not in before}
        if new:
            what = "; ".join(f"{doc.getObject(k).Label}: {v}" for k, v in new.items())
            raise OpError(f"The change put features into error ({what}), so it was undone.", "feature_error")
    except BaseException:
        doc.abortTransaction()
        try:
            doc.recompute()
        except Exception:
            pass
        raise
    doc.commitTransaction()
    return result
