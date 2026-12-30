# SPDX-License-Identifier: MPL-2.0
"""Names for the sketches and features the add-on makes, as they show in FreeCAD's tree (their Label).

A name that is asked for is checked before anything is built. With none, a feature gets a name built from its values,
such as "Pad 10mm", made unique with " (2)", " (3)"; FreeCAD would otherwise add "001" itself. A feature given a name
also names the sketch it is built from ("Vent" -> "Vent Sketch") if that sketch still has FreeCAD's own name.
"""

import re

from .registry import OpError

_DEFAULT_SKETCH = re.compile(r"^Sketch(\d{3})?$")


def clean(name):
    """The name to use, trimmed, or None for none. Raises OpError for one that cannot be used."""
    if name is None:
        return None
    if not isinstance(name, str):
        raise OpError("name must be text")
    n = name.strip()
    if not n:
        return None
    if any(ord(c) < 32 for c in n):
        raise OpError("A name cannot contain control characters such as line breaks.")
    if len(n) > 200:
        raise OpError("A name can be at most 200 characters.")
    return n


def taken(doc, skip=None):
    return {o.Label.casefold() for o in doc.Objects if o is not skip}


def check(doc, name):
    """An explicit name, checked to be free in the document, or None."""
    n = clean(name)
    if n is not None and n.casefold() in taken(doc):
        raise OpError(f"Something named '{n}' already exists. Choose another name.")
    return n


def unique(wanted, used):
    if wanted.casefold() not in used:
        return wanted
    i = 2
    while f"{wanted} ({i})".casefold() in used:
        i += 1
    return f"{wanted} ({i})"


def num(v):
    """A number for a name: at most 4 decimals, no trailing zeros."""
    text = f"{round(float(v), 4):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def length(v):
    """A length in mm as it reads in a name, in the unit of the call in progress: "10mm", "0.5in"."""
    from . import units

    return f"{num(units.from_mm(v))}{units.symbol()}"


def angle(v):
    return f"{num(v)}°"


def apply(doc, obj, name, fallback):
    """Gives a new object its Label: ``name`` (already checked) or ``fallback`` made unique; else FreeCAD's stays."""
    wanted = name or fallback
    if not wanted:
        return obj.Label
    obj.Label = wanted if name else unique(wanted, taken(doc, skip=obj))
    return obj.Label


def name_sketch(doc, sketch, feature_name, role, notes):
    """After a feature given a name, names its sketch after it if the sketch still has FreeCAD's name."""
    if not feature_name or sketch is None or not _DEFAULT_SKETCH.match(sketch.Label):
        return
    was = sketch.Label
    sketch.Label = unique(f"{feature_name} {role}", taken(doc, skip=sketch))
    notes.append(f"{was} renamed to '{sketch.Label}'.")


def follows(label, default):
    """Whether a Label is still the default name given (possibly made unique with " (2)" and so on)."""
    if default is None:
        return False
    return label == default or re.fullmatch(re.escape(default) + r" \(\d+\)", label) is not None
