# SPDX-License-Identifier: MPL-2.0
"""Materials from FreeCAD's material library: list them, and set one on the part's bodies so their mass is known.

Only materials with a density are offered, because the point of setting one here is the mass. A body's material is
its ShapeMaterial; FreeCAD gives a body the placeholder material "Default" until one is set, which counts as none.
"""

import FreeCAD as App

from . import documents, model
from .registry import OpError, op

_NONE = "Default"


def _library():
    """Every material with a density above 0, one per name (FreeCAD's own library before the user's), sorted by name."""
    import Materials

    seen = {}
    for m in Materials.MaterialManager().Materials.values():
        if not (_density(m) or 0) > 0:   # also leaves out placeholders such as the fluid "None", whose density is 0
            continue
        current = seen.get(m.Name.casefold())
        if current is None or (current.LibraryName != "System" and m.LibraryName == "System"):
            seen[m.Name.casefold()] = m
    return sorted(seen.values(), key=lambda m: m.Name.casefold())


def _density(m):
    """A material's density in kg/m³, or None."""
    if m is None or m.Name == _NONE or not m.hasPhysicalProperty("Density"):
        return None
    value = m.getPhysicalValue("Density")
    q = value if isinstance(value, App.Units.Quantity) else App.Units.Quantity(str(value))
    return float(q.getValueAs("kg/m^3"))


def _class(m):
    return m.Directory.removeprefix("Standard/") if m.Directory else ""


def _entry(m):
    return {"name": m.Name, "class": _class(m), "density_kg_m3": round(_density(m), 3), "library": m.LibraryName}


def body_material(b):
    """The body's material name and density (kg/m³), or (None, None) while it has none."""
    m = getattr(b, "ShapeMaterial", None)
    d = _density(m)
    return (m.Name, d) if d is not None else (None, None)


def mass_kg(volume_mm3, density):
    return volume_mm3 * 1e-9 * density


@op("list_materials")
def list_materials(filter=None, limit=50, library=None):
    """Materials with a density, matched by ``filter`` against their name and class (e.g. 'Metal/Aluminum')."""
    n = int(model.number(limit, "limit"))
    n = min(max(n, 1), 300)
    found = _library()
    if library:
        found = [m for m in found if m.LibraryName.casefold() == str(library).strip().casefold()]
    if filter:
        f = str(filter).strip().casefold()
        found = [m for m in found if f in m.Name.casefold() or f in _class(m).casefold()]
    return {"total": len(found), "materials": [_entry(m) for m in found[:n]]}


def _close(name, pool):
    words = [w for w in name.replace("-", " ").replace("_", " ").split() if len(w) > 1]
    scored = [(sum(w.casefold() in m.Name.casefold() or w.casefold() in _class(m).casefold() for w in words), m.Name) for m in pool]
    return [n for s, n in sorted(scored, key=lambda x: -x[0]) if s > 0][:12]


@op("set_material", modifies=True)
def set_material(material, body=None, document=None):
    """Sets a material on every body of the document (or the one named), so its mass can be worked out."""
    doc = documents.find(document)
    if not isinstance(material, str) or not material.strip():
        raise OpError("Give a material name; use list_materials to find one.")
    pool = _library()
    m = next((x for x in pool if x.Name.casefold() == material.strip().casefold()), None)
    if m is None:
        close = _close(material, pool)
        raise OpError(f"No material named '{material}'." + (f" Close matches: {'; '.join(close)}." if close else "")
                      + " Use list_materials to search.", "not_found")
    targets = model.bodies(doc)
    if body:
        found = model.by_name(targets, body)
        if found is None:
            raise OpError(f"No body named '{body}'. Bodies: {', '.join(b.Label for b in targets) or 'none'}.")
        targets = [found]
    if not targets:
        raise OpError("The document has no body yet. Start with create_sketch.", "no_body")
    density = _density(m)
    out, total = [], 0.0
    for b in targets:
        b.ShapeMaterial = m
        s = model.solid(b)
        entry = {"body": b.Label}
        if s is not None:
            entry["volume"] = round(s.Volume, 3)
            entry["mass_kg"] = round(mass_kg(s.Volume, density), 6)
            total += entry["mass_kg"]
        out.append(entry)
    doc.recompute()
    e = _entry(m)
    return {"material": e.pop("name"), **e, "bodies": out, "mass_kg": round(total, 6)}
