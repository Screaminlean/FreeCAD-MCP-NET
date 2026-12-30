# SPDX-License-Identifier: MPL-2.0
"""Units other than millimetres.

Every operation takes an optional ``unit`` (mm, cm, m, inch or ft; default mm). The registry turns the call's lengths into
millimetres before the operation runs, and its reply's lengths, areas and volumes back into the unit afterwards, so the
operations themselves work in millimetres throughout. Which values are lengths is known by their names, listed below; a
reference such as 'face:x,y,z' has its point converted wherever it appears. Angles, counts, densities (kg/m³) and masses
(kg) are never converted. Feature names follow the unit too ("Pad 0.5in"), through ``naming.length``.
"""

import re

from .registry import OpError

_FACTOR = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4, "ft": 304.8}
_ALIASES = {"millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm",
            "centimetre": "cm", "centimetres": "cm", "centimeter": "cm", "centimeters": "cm",
            "metre": "m", "metres": "m", "meter": "m", "meters": "m",
            "in": "inch", "inches": "inch", '"': "inch", "feet": "ft", "foot": "ft", "'": "ft"}
SYMBOL = {"mm": "mm", "cm": "cm", "m": "m", "inch": "in", "ft": "ft"}
NAMES = tuple(_FACTOR)

# A single value that is a length, in a call or a reply.
LENGTHS = {"depth", "distance", "radius", "diameter", "spacing", "spacing2", "length", "path_length", "circle_diameter",
           "thread_depth", "thread_diameter", "counterbore_depth", "counterbore_diameter", "countersink_diameter",
           "x", "y", "z", "x1", "y1", "x2", "y2", "cx", "cy", "pitch", "fillet_radius", "radius_bl", "radius_br", "radius_tr", "radius_tl",
           "thickness", "bend_radius", "gap", "major_diameter", "minor_diameter"}
# A point [x, y, z], or a list of them.
POINTS = {"point", "points", "center", "start", "end", "origin", "point_on_plane", "min", "max", "size", "positions",
          "up_to_face", "edges", "add", "remove", "edge", "edge_point", "through", "control_points", "flat_size", "fixed_face", "faces", "face", "picked"}
_REFERENCE = re.compile(r"^\s*(face|edge|vertex)\s*:(.*)$", re.IGNORECASE)

_current = "mm"


def parse(unit):
    """The unit's name in NAMES, from what people write ("in", "inches", "mm" ...); None means mm."""
    if unit is None:
        return "mm"
    text = str(unit).strip().lower()
    name = text if text in _FACTOR else _ALIASES.get(text)
    if name is None:
        raise OpError(f"Unknown unit '{unit}'. Use mm, cm, m, inch or ft.")
    return name


def current():
    return _current


def symbol():
    return SYMBOL[_current]


def from_mm(v):
    """A length in mm, in the unit of the call in progress."""
    return v / _FACTOR[_current]


def to_mm(v):
    """A length in the unit of the call in progress, in mm: for values whose kind only the operation knows."""
    return v * _FACTOR[_current]


def _round(v):
    return float(f"{v:.12g}") + 0.0


def _scale_points(x, k, power):
    """Every number in a point or list of points scaled; a dict in the list (an edge with its point) is walked by name."""
    if isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return x * k if power is None else _round(x * k)
    if isinstance(x, list):
        return [_scale_points(v, k, power) for v in x]
    if isinstance(x, dict):
        return _walk(x, k, power)
    if isinstance(x, str) and power is None:
        return _reference(x, k)
    return x


def _reference(text, k):
    m = _REFERENCE.match(text)
    if not m:
        return text
    try:
        nums = [float(v) * k for v in m.group(2).split(",")]
    except ValueError:
        return text   # malformed: the operation reports it
    return f"{m.group(1)}:" + ",".join(repr(_round(v)) for v in nums)


def _walk(x, k, power):
    """``x`` with its lengths multiplied by ``k``; ``power`` is unused for calls (None) and counts the walk in replies."""
    if isinstance(x, dict):
        out = {}
        for key, v in x.items():
            if isinstance(v, bool) or v is None:
                out[key] = v
            elif isinstance(v, (int, float)) and power is not None and "volume" in key:
                out[key] = _round(v * k ** 3)
                power.append(key)
            elif isinstance(v, (int, float)) and power is not None and key == "area":
                out[key] = _round(v * k ** 2)
                power.append(key)
            elif isinstance(v, (int, float)) and key in LENGTHS:
                out[key] = _round(v * k) if power is not None else v * k
                if power is not None:
                    power.append(key)
            elif isinstance(v, list) and key in POINTS:
                out[key] = _scale_points(v, k, power)
                if power is not None:
                    power.append(key)
            else:
                out[key] = _walk(v, k, power)
        return out
    if isinstance(x, list):
        return [_walk(v, k, power) for v in x]
    if isinstance(x, str) and power is None:
        return _reference(x, k)
    return x


def call(method, params, unit):
    """Sets the call's unit and returns ``params`` with its lengths in mm."""
    global _current
    _current = unit
    if unit == "mm":
        return params
    k = _FACTOR[unit]
    out = _walk(params, k, None)
    if method == "edit_sketch" and "remove" in params:
        out["remove"] = params["remove"]   # shape numbers, not points
    if method == "hole" and str(params.get("type", "")).strip().lower() == "hole":
        try:   # a plain hole's size is its diameter
            out["size"] = repr(_round(float(str(params.get("size")).strip()) * k))
        except ValueError:
            pass
    return out


def reply(result):
    """The reply with its lengths, areas and volumes in the call's unit, and the unit named when it holds any."""
    global _current
    unit, _current = _current, "mm"
    if not isinstance(result, dict):
        return result
    found = []
    out = _walk(result, 1 / _FACTOR[unit], found)
    if found:
        out["unit"] = SYMBOL[unit]
    return out


def reset():
    global _current
    _current = "mm"
