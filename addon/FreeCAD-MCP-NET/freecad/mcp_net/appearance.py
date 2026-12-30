# SPDX-License-Identifier: MPL-2.0
"""Appearance: the colour and transparency a body, or an assembly component, is drawn in.

A body's colour is its view object's ShapeAppearance; it is saved in the part's file, so every assembly that uses the
part shows it. FreeCAD draws a body as its tip feature, and copies the body's colour only to the features it has when the
colour is set: a feature added later starts in the default grey. So the colour is set on the body and its features, every
change that adds features gives them the body's colour (carry_body_colours, which registry runs after each change), and
reports read the colour of what is drawn (drawn). A component (an App::Link) shows its part's colour until it is given its own:
then OverrideMaterial is on and the link's ShapeAppearance is drawn instead, in that assembly only. A subassembly's parts
are links of their own, each given the colour.

Colours live on view objects, which exist only while FreeCAD has its window, so these need the GUI. Materials do not
change them: set_material sets the density, and keeps the colour.
"""

import re

import FreeCAD as App

from . import assembly, documents, model
from .registry import OpError, op

NAMED = {
    "black": "#000000", "white": "#FFFFFF", "grey": "#808080", "gray": "#808080", "light grey": "#C0C0C0",
    "light gray": "#C0C0C0", "silver": "#C0C0C0", "dark grey": "#404040", "dark gray": "#404040", "red": "#D02020",
    "dark red": "#801010", "orange": "#F07818", "yellow": "#F0D020", "green": "#30A040", "dark green": "#1E6430",
    "blue": "#1F4FBF", "light blue": "#6EA8E8", "navy": "#14285A", "cyan": "#20B8D0", "purple": "#7030A0",
    "magenta": "#C03090", "pink": "#F090B0", "brown": "#7A4A24", "tan": "#C8A878", "steel": "#8C96A0",
}
_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def parse_color(color):
    """A colour as (r, g, b) in 0-1, from '#RRGGBB', '#RGB' or a name in NAMED."""
    if not isinstance(color, str) or not color.strip():
        raise OpError("color must be a hex colour such as '#1F4FBF', or a name: " + ", ".join(sorted(set(NAMED))) + ".")
    text = color.strip()
    text = NAMED.get(" ".join(text.casefold().replace("-", " ").replace("_", " ").split()), text)
    m = _HEX.match(text)
    if m is None:
        raise OpError(f"'{color}' is not a colour. Give a hex colour such as '#1F4FBF', or a name: "
                      + ", ".join(sorted(set(NAMED))) + ".")
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def hex_of(rgb):
    return "#" + "".join(f"{round(max(0.0, min(1.0, c)) * 255):02X}" for c in rgb[:3])


def _percent(transparency):
    if transparency is None:
        return None
    t = model.number(transparency, "transparency")
    if not 0 <= t <= 100:
        raise OpError("transparency must be 0 (opaque) to 100 (invisible), in percent")
    return t


def _material(current, rgb, transparency):
    """A copy of the appearance ``current`` (an App.Material, or None) in the new colour, its transparency as given or
    kept. Shininess and the other colours are kept, so a colour change does not make a part look like another finish."""
    m = App.Material()
    if current is not None:
        for name in ("AmbientColor", "SpecularColor", "EmissiveColor", "Shininess", "Transparency"):
            setattr(m, name, getattr(current, name))
    m.DiffuseColor = (*rgb, 1.0)
    if transparency is not None:
        m.Transparency = transparency / 100
    return m


def _first(appearance):
    return appearance[0] if appearance else None


def describe(view):
    """The colour and transparency an object's view object draws it in, or None without a view object."""
    m = _first(getattr(view, "ShapeAppearance", None)) if view is not None else None
    if m is None:
        return None
    return {"color": hex_of(m.DiffuseColor), "transparency": round(m.Transparency * 100, 1)}


def drawn(obj):
    """What FreeCAD draws for obj: a PartDesign body is drawn as its tip feature; anything else as itself."""
    if getattr(obj, "TypeId", "") == "PartDesign::Body":
        tip = getattr(obj, "Tip", None)
        if tip is not None and getattr(tip, "ViewObject", None) is not None:
            return tip
    return obj


def body_color(b):
    """The colour a body is drawn in (its tip's), as describe() gives it, or None without the GUI."""
    return describe(getattr(drawn(b), "ViewObject", None)) if documents.gui_up() else None


def _solid_features(b):
    """A body's features that are drawn with a colour: not its sketches, datum planes or origin."""
    return [o for o in b.Group if o.isDerivedFrom("Part::Feature") and not o.isDerivedFrom("Part::Part2DObject")
            and not o.isDerivedFrom("Part::Datum") and hasattr(getattr(o, "ViewObject", None), "ShapeAppearance")]


def _same(a, b):
    return a is not None and b is not None and tuple(a.DiffuseColor[:3]) == tuple(b.DiffuseColor[:3]) \
        and a.Transparency == b.Transparency


def carry_body_colours(doc, before):
    """Gives each feature added since ``before`` (the document's object names before a change) its body's colour, so a
    coloured part stays coloured as it is built on. A body never coloured is the same grey as a new feature: nothing
    changes. Needs the GUI; does nothing without it."""
    if not documents.gui_up():
        return
    for b in model.bodies(doc):
        colour = _first(getattr(getattr(b, "ViewObject", None), "ShapeAppearance", None))
        if colour is None:
            continue
        for o in _solid_features(b):
            if o.Name not in before and not _same(_first(o.ViewObject.ShapeAppearance), colour):
                o.ViewObject.ShapeAppearance = [_material(colour, colour.DiffuseColor[:3], None)]


def _paint_body(b, rgb, transparency):
    view = b.ViewObject
    view.ShapeAppearance = [_material(_first(view.ShapeAppearance), rgb, transparency)]
    # FreeCAD copies a body's colour to its features, but set them too: a part coloured before this release may have
    # features of another colour.
    for o in _solid_features(b):
        o.ViewObject.ShapeAppearance = [_material(_first(o.ViewObject.ShapeAppearance), rgb, transparency)]
    return {"body": b.Label, **body_color(b)}


def _paint_link(link, rgb, transparency):
    view = link.ViewObject
    current = _first(view.ShapeAppearance) if view.OverrideMaterial else None
    if current is None:
        target = drawn(link.getLinkedObject(True))
        current = _first(getattr(getattr(target, "ViewObject", None), "ShapeAppearance", None))
    view.ShapeAppearance = [_material(current, rgb, transparency)]
    view.OverrideMaterial = True
    return describe(view)


def _paint_component(asm, comp, rgb, transparency):
    if not assembly._is_sub(comp):
        return {"component": comp.Label, **_paint_link(comp, rgb, transparency)}
    parts = [label for link, _, _, label in assembly._leaves(comp) if _paint_link(link, rgb, transparency) is not None]
    return {"component": comp.Label, "parts": parts, **(describe(assembly._leaves(comp)[0][0].ViewObject) or {})}


def _names(value, label):
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise OpError(f"{label} must be a name or a list of names")
    return [v.strip() for v in value]


@op("set_appearance", modifies=True)
def set_appearance(color, transparency=None, body=None, components=None, document=None):
    """Colours every body of a part (or the one named), or components of an assembly (all of them, or those named)."""
    rgb = parse_color(color)
    t = _percent(transparency)
    doc = documents.find(document)
    if not documents.gui_up():
        raise OpError("Colours need FreeCAD's window: this FreeCAD runs without one.", "no_gui")
    names = _names(components, "components")
    asm = next((o for o in doc.Objects if o.TypeId == "Assembly::AssemblyObject"), None)
    if asm is not None:
        if body:
            raise OpError(f"{doc.Label} is an assembly: name components (from list_components), not a body. To colour a "
                          "part everywhere it is used, open its own file and colour its body there.")
        comps = assembly.components(asm)
        if names:
            comps = [assembly._component(asm, n) for n in names]
        if not comps:
            raise OpError("The assembly has no components yet. Place some with insert_component.", "no_component")
        out = [_paint_component(asm, c, rgb, t) for c in comps]
        return {"document": doc.Label, "kind": "assembly", "color": hex_of(rgb), "components": out}
    if names:
        raise OpError(f"{doc.Label} is a part, not an assembly: leave out components (or give body).")
    targets = model.bodies(doc)
    if body:
        found = model.by_name(targets, body)
        if found is None:
            raise OpError(f"No body named '{body}'. Bodies: {', '.join(b.Label for b in targets) or 'none'}.")
        targets = [found]
    if not targets:
        raise OpError("The document has no body yet. Start with create_sketch.", "no_body")
    out = [_paint_body(b, rgb, t) for b in targets]
    return {"document": doc.Label, "kind": "part", "color": hex_of(rgb), "bodies": out}
