# SPDX-License-Identifier: MPL-2.0
"""End-to-end test of the FreeCAD-MCP-NET add-on against the sandbox FreeCAD from start_sandbox.py (port 9891).

Usage: python test_addon.py      (any Python 3.10+; uses only the standard library)
Builds a small part, checks names, volumes, sketch definition, rollback on failure, undo and the server's refusals.
Exits 0 when every check passes.
"""
import json
import math
import os
import sys
import tempfile
import urllib.error
import urllib.request

PORT = 9891
TOKEN = "sandbox-test-token"
URL = f"http://127.0.0.1:{PORT}/rpc"
failures = []


def raw(body, headers=None, path="/rpc"):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}
    h.update(headers or {})
    h = {k: v for k, v in h.items() if v is not None}
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def call(method, **params):
    status, reply = raw({"method": method, "params": params})
    assert status == 200, (method, status, reply)
    return reply


def ok(method, **params):
    reply = call(method, **params)
    if not reply["ok"]:
        raise AssertionError(f"{method} failed: {reply['error']}")
    return reply["result"]


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(label)


def sketch_xy(orientation, world):
    """World point -> sketch (x, y), from a sketch's orientation."""
    o, xa, ya = orientation["origin"], orientation["x_axis"], orientation["y_axis"]
    d = [world[i] - o[i] for i in range(3)]
    return sum(d[i] * xa[i] for i in range(3)), sum(d[i] * ya[i] for i in range(3))


# --- the server's refusals -------------------------------------------------------------------------------
check("refuses a missing token", raw({"method": "ping"}, {"Authorization": None})[0] == 401)
check("refuses a wrong token", raw({"method": "ping"}, {"Authorization": "Bearer nope"})[0] == 401)
check("refuses a web page (Origin header)", raw({"method": "ping"}, {"Origin": "http://evil.example"})[0] == 403)
check("refuses another path", raw({"method": "ping"}, path="/other")[0] == 404)
import http.client

conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
conn.request("POST", "/rpc", body=json.dumps({"method": "ping"}), headers={"Content-Type": "application/json"})
resp = conn.getresponse()
resp.read()
check("a refused request closes its connection", resp.status == 401 and resp.getheader("Connection", "").lower() == "close", resp.status)
conn.close()
r = call("no_such_op")
check("reports an unknown operation", not r["ok"] and r["error"]["code"] == "unknown_method")
r = call("pad", dpeth=5)
check("reports a misspelt parameter", not r["ok"] and "dpeth" in r["error"]["message"], r)

import socket
import time

idle = [socket.create_connection(("127.0.0.1", PORT)) for _ in range(16)]   # the most served at once, sending nothing
time.sleep(0.5)
try:
    raw({"method": "ping"})
    refused = False
except (urllib.error.URLError, ConnectionError, OSError):
    refused = True
check("a connection past the 16th is closed at once", refused)
for s_ in idle:
    s_.close()
time.sleep(0.5)
check("once idle connections close, requests are served again", raw({"method": "ping"})[0] == 200)

# --- status ----------------------------------------------------------------------------------------------
st = ok("status")
check("status reports FreeCAD, the GUI and the operations", st["gui"] and "pad" in st["operations"] and st["protocol"] == 1)
check("this is the sandbox", any(d["label"] == "SANDBOX_MARKER" for d in st["documents"]))

# --- a plate with a named base sketch ----------------------------------------------------------------------
doc = ok("new_document", name="Addon Test")["document"]
sk = ok("create_sketch", plane="XY", name="Base Outline")
check("sketch takes its name", sk["sketch"] == "Base Outline")
d = ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
check("rectangle is fully defined", d["definition"] == "fully_defined", d)
p = ok("pad", depth=10)
check("pad gets a descriptive default name", p["feature"] == "Pad 10mm", p)
check("pad volume is 40 x 20 x 10", abs(p["volume_after"] - 8000) < 1e-6, p)
check("explicitly named sketch keeps its name", p["sketch"] == "Base Outline", p)

r = call("create_sketch", plane="XY", name="base outline")
check("a name already used is refused (any case)", not r["ok"] and "already exists" in r["error"]["message"], r)

# --- a hole through the top, named ----------------------------------------------------------------------------
sk = ok("create_sketch_on_face", point=[20, 10, 10])
x, y = sketch_xy(sk["orientation"], [20, 10, 10])
d = ok("draw_shapes", shapes=[{"type": "circle", "x": x, "y": y, "radius": 3}])
check("circle is fully defined", d["definition"] == "fully_defined", d)
c = ok("pocket", through_all=True, name="Vent")
check("pocket takes its name", c["feature"] == "Vent", c)
check("pocket's sketch is named after it", c["sketch"] == "Vent Sketch", c)
check("pocket removed the hole's volume", abs(c["volume_change"] + math.pi * 9 * 10) < 1e-3, c)

# --- an arc and lines sharing points: a slot outline, fully defined -------------------------------------------------
sk = ok("create_sketch", plane="XZ")
d = ok("draw_shapes", sketch=sk["sketch"], shapes=[
    {"type": "line", "x1": 5, "y1": 2, "x2": 15, "y2": 2},
    {"type": "arc", "cx": 15, "cy": 4, "radius": 2, "start_angle": -90, "end_angle": 90},
    {"type": "line", "x1": 15, "y1": 6, "x2": 5, "y2": 6},
    {"type": "arc", "cx": 5, "cy": 4, "radius": 2, "start_angle": 90, "end_angle": 270}])
check("slot outline (lines and arcs) is fully defined", d["definition"] == "fully_defined", d)
slot = ok("pocket", through_all=True, both_directions=True, sketch=sk["sketch"])
check("through-all pocket default name", slot["feature"] == "Pocket Through All", slot)
check("slot cut material", slot["volume_change"] < -1, slot)

# --- fillet and chamfer, picked by points from get_geometry ------------------------------------------------------
g = ok("get_geometry")
vertical = [e for e in g["edges"] if e["type"] == "Line" and abs(e["start"][2] - e["end"][2]) > 9
            and e["point"][0] in (0, 40) and e["point"][1] in (0, 20)]   # the plate's corners, not the hole's seam
check("get_geometry lists the four vertical corner edges", len(vertical) == 4, len(vertical))
check("get_geometry gives the totals", g["face_count"] == len(g["faces"]) and g["edge_count"] == len(g["edges"]), g)
lines = ok("get_geometry", include_faces=False, types=["line"])
check("get_geometry types keeps only those edges", lines["edges"] and all(e["type"] == "Line" for e in lines["edges"])
      and len(lines["edges"]) < len(g["edges"]), lines)
near = ok("get_geometry", point=[0, 0, 5], distance=0.5)
check("get_geometry point and distance keep what is near, nearest first",
      near["edges"] and all(e["distance"] <= 0.5 for e in near["edges"]) and near["faces"]
      and [e["distance"] for e in near["edges"]] == sorted(e["distance"] for e in near["edges"]), near)
two = ok("get_geometry", include_faces=False, limit=2)
check("get_geometry limit caps the list and says how many were left out",
      len(two["edges"]) == 2 and any("more edges" in n for n in two.get("notes", [])), two)
r = call("get_geometry", distance=1)
check("get_geometry distance without a point is refused", not r["ok"] and "needs a point" in r["error"]["message"], r)
f = ok("fillet", edges=[vertical[0]["point"], vertical[1]["point"]], radius=2)
check("fillet default name", f["feature"] == "Fillet R2mm" and f["edges"] == 2, f)
r = call("chamfer", edges=[[999, 999, 999]], distance=1)
check("an edge point that misses is refused", not r["ok"] and "No edge" in r["error"]["message"], r)
r = call("chamfer", edges=[vertical[2]["point"]], distance=1, name="Vent")
check("a feature name already used is refused", not r["ok"] and "already exists" in r["error"]["message"], r)
ch = ok("chamfer", edges=[vertical[2]["point"]], distance=1)
check("chamfer default name", ch["feature"] == "Chamfer 1mm", ch)

# --- failures leave the model as it was ------------------------------------------------------------------------
before = ok("list_features")["features"]
r = call("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 1}, {"type": "hexagon"}], sketch="Base Outline")
check("a bad shape is refused", not r["ok"] and "hexagon" in r["error"]["message"], r)
check("...and nothing was drawn", ok("list_features")["features"] == before)
sk = ok("create_sketch", plane="XY", name="Too Big")
ok("draw_shapes", constrain=False, shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 2}, {"type": "line", "x1": -5, "y1": 0, "x2": 5, "y2": 0}])
r = call("pad", depth=5)
check("pad of an open profile fails", not r["ok"], r)
after = ok("list_features")["features"]
check("...and leaves no feature behind", [x["name"] for x in after if x["type"] == "Pad"] == ["Pad 10mm"], after)
check("no feature is in error", not any(x["in_error"] for x in after), [x for x in after if x["in_error"]])

# --- rename, undo, summary, view, save, close --------------------------------------------------------------------
rn = ok("rename_feature", feature="Pad 10mm", name="Plate")
check("rename_feature", rn["name"] == "Plate")
u = ok("undo")
check("undo reverts the last step", u["undone"] == "rename_feature" and any(x["name"] == "Pad 10mm" for x in ok("list_features")["features"]), u)
s = ok("get_model_summary")
check("summary: one valid solid", s["bodies"][0]["solids"] == 1 and s["bodies"][0]["valid"], s["bodies"])
check("summary lists the open sketch as not fully defined", s["sketches_not_fully_defined"] == ["Too Big"], s["sketches_not_fully_defined"])
v = ok("get_view", view="iso", width=320, height=240)
check("get_view returns a PNG", v["mime_type"] == "image/png" and v["data"].startswith("iVBOR"))
path = os.path.join(tempfile.gettempdir(), "fcmcpnet_addon_test.FCStd")
if os.path.exists(path):
    os.remove(path)
sv = ok("save_document", path=path)
check("save_document writes the file", os.path.isfile(path) and sv["file"].lower() == path.lower(), sv)
check("save_document saves again to its own file", ok("save_document", path=path)["file"].lower() == path.lower())
other = ok("new_document", name="Overwrite Test")["document"]
r = call("save_document", document=other, path=path)
check("save_document will not replace another file", not r["ok"] and r["error"]["code"] == "file_exists", r)
ok("close_document", document=other)
ok("set_active_document", document=doc)
r = call("open_document", path=os.path.join(tempfile.gettempdir(), "fcmcpnet_not_freecad.txt"))
check("open_document refuses a file that is not .FCStd", not r["ok"] and ".FCStd" in r["error"]["message"], r)
for ext in (".step", ".stl"):
    out = os.path.join(tempfile.gettempdir(), "fcmcpnet_addon_test" + ext)
    if os.path.exists(out):
        os.remove(out)
    e = ok("export_model", path=out)
    good = e["read_back"].get("solids") == 1 if ext == ".step" else e["read_back"]["triangles"] > 100
    check(f"export_model writes {ext} and reads it back", good and os.path.isfile(out), e)
    r = call("export_model", path=out)
    check(f"export_model will not overwrite {ext} unasked", not r["ok"] and "overwrite" in r["error"]["message"], r)
    os.remove(out)
ok("close_document", document=doc)

# --- both_directions: symmetric about the sketch plane -------------------------------------------------------------
sym = ok("new_document", name="Symmetric Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 10}])
p = ok("pad", depth=20, both_directions=True)
check("both-ways pad default name", p["feature"] == "Pad 20mm Mid-Plane", p)
bb = ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]
check("both-ways pad runs 10 mm each side of the sketch", bb["min"][2] == -10 and bb["max"][2] == 10 and abs(p["volume_after"] - 2000) < 1e-6, bb)
ok("create_sketch", plane="XZ")   # cuts across the pad, centred on y = 0
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 2, "y1": -2, "x2": 8, "y2": 2}])
c = ok("pocket", depth=4, both_directions=True)
check("both-ways pocket default name", c["feature"] == "Pocket 4mm Mid-Plane", c)
# The XZ sketch is at y = 0, below the pad's 0..10 in y, so a 4 mm both-ways cut reaches y = 2: 6 x 4 x 2 removed
check("both-ways pocket cuts 2 mm each side of its sketch", abs(c["volume_change"] + 6 * 4 * 2) < 1e-6, c)
ok("close_document", document=sym)

# --- editing and suppressing features ---------------------------------------------------------------------------------
ed = ok("new_document", name="Edit Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 30, "y2": 20}])
ok("pad", depth=10)
e = ok("edit_extrude", feature="Pad 10mm", depth=25)
check("edit_extrude depth: volume and default name follow", e["feature"] == "Pad 25mm" and abs(e["volume_after"] - 15000) < 1e-6, e)
e = ok("edit_extrude", feature="Pad 25mm", end_condition="mid_plane")
bb = ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]
check("edit_extrude mid_plane runs half each way", e["feature"] == "Pad 25mm Mid-Plane" and bb["min"][2] == -12.5 and bb["max"][2] == 12.5, (e, bb))
e = ok("edit_extrude", feature="Pad 25mm Mid-Plane", end_condition="blind", depth=10)
check("edit_extrude back to blind", e["feature"] == "Pad 10mm" and e["before"]["end_condition"] == "mid_plane" and e["after"]["end_condition"] == "blind", e)
ok("rename_feature", feature="Pad 10mm", name="Base")
e = ok("edit_extrude", feature="Base", depth=12)
check("a name you gave is kept on edit", e["feature"] == "Base" and abs(e["volume_after"] - 7200) < 1e-6, e)
r = call("edit_extrude", feature="Base", end_condition="through_all")
check("through_all is refused for an extrude", not r["ok"] and "cuts" in r["error"]["message"], r)
r = call("edit_extrude", feature="Base", depth=-3)
check("a bad depth is refused and leaves the pad alone", not r["ok"] and ok("get_feature_parameters", feature="Base")["depth"] == 12, r)

sk = ok("create_sketch_on_face", point=[15, 10, 12])
x, y = sketch_xy(sk["orientation"], [15, 10, 12])
ok("draw_shapes", shapes=[{"type": "circle", "x": x, "y": y, "radius": 3}])
c = ok("pocket", depth=4)
hole = math.pi * 9
check("pocket default name", c["feature"] == "Pocket 4mm" and abs(c["volume_change"] + hole * 4) < 1e-3, c)
e = ok("edit_extrude", feature="Pocket 4mm", end_condition="through_all")
check("edit_extrude to through_all", e["feature"] == "Pocket Through All" and abs(e["volume_after"] - (7200 - hole * 12)) < 1e-3, e)
e = ok("edit_extrude", feature="Pocket Through All", end_condition="up_to_surface", up_to_face=[5, 5, 0])
check("edit_extrude up_to_surface (the bottom face)", e["feature"] == "Pocket Up To Face" and abs(e["volume_after"] - (7200 - hole * 12)) < 1e-3
      and e["after"]["up_to_face"][2] == 0, e)
r = call("edit_extrude", feature="Pocket Up To Face", end_condition="up_to_surface", up_to_face=[500, 5, 0])
check("an up_to_face point off the part is refused", not r["ok"] and "No face" in r["error"]["message"], r)

g = ok("get_geometry", include_faces=False)
corners = [e["point"] for e in g["edges"] if e["type"] == "Line" and abs(e["start"][2] - e["end"][2]) > 11
           and e["point"][0] in (0, 30) and e["point"][1] in (0, 20)]
f = ok("fillet", edges=corners[:2], radius=2)
fp = ok("get_feature_parameters", feature=f["feature"])
check("get_feature_parameters lists the fillet's edges and radius", len(fp["edges"]) == 2 and fp["radius"] == 2, fp)
e = ok("edit_fillet_edges", feature="Fillet R2mm", remove=[fp["edges"][0]["point"]], radius=3)
check("edit_fillet_edges remove + radius", e["feature"] == "Fillet R3mm" and len(e["after"]["edges"]) == 1, e)
r = call("edit_fillet_edges", feature="Fillet R3mm", remove=[e["after"]["edges"][0]["point"]])
check("removing the last edge is refused", not r["ok"] and "no edges" in r["error"]["message"], r)
e = ok("edit_fillet_edges", feature="Fillet R3mm", add=[corners[2]])
check("edit_fillet_edges add", len(e["after"]["edges"]) == 2 and e["volume_change"] < 0, e)
r = call("edit_fillet_edges", feature="Fillet R3mm", distance=1)
check("distance is refused for a fillet", not r["ok"] and "radius" in r["error"]["message"], r)

full = ok("get_model_summary")["total_volume"]
s = ok("suppress_features", features=["Fillet R3mm"])
check("suppress a fillet", s["changed"] == ["Fillet R3mm"] and s["volume_change"] > 0 and not s["also_suppressed"], s)
check("list_features shows it suppressed", any(x["name"] == "Fillet R3mm" and x["suppressed"] for x in ok("list_features")["features"]))
ok("suppress_features", features=["Fillet R3mm"], suppress=False)
check("unsuppress restores the volume", abs(ok("get_model_summary")["total_volume"] - full) < 1e-6)
s = ok("suppress_features", features=["Base"])
check("suppressing the base also suppresses what is built on it", "Base" in s["changed"] and "Pocket Up To Face" in s["also_suppressed"], s)
check("...and nothing is left in error", not any(x["in_error"] for x in ok("list_features")["features"]))
s = ok("suppress_features", features=["Base"] + s["also_suppressed"], suppress=False)
check("unsuppressing them all brings the part back", abs(s["volume_after"] - full) < 1e-6 and s["suppressed_now"] == [], s)
ok("close_document", document=ed)

# --- revolve ------------------------------------------------------------------------------------------------------------
rv = ok("new_document", name="Revolve Test")["document"]
ok("create_sketch", plane="XZ")   # sketch x is the part's X, sketch y the part's Z
d = ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 5, "y1": 0, "x2": 10, "y2": 20},
                              {"type": "centerline", "x1": 0, "y1": -5, "x2": 0, "y2": 25}])
check("revolve profile with its centerline is fully defined", d["definition"] == "fully_defined", d)
r = ok("revolve")
check("revolve: a tube around the centerline", r["feature"] == "Revolve 360°" and abs(r["volume_after"] - math.pi * 75 * 20) < 1e-3
      and r["axis"] == "the sketch's centerline", r)
ok("create_sketch", plane="XZ")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 8, "y1": 18, "x2": 10, "y2": 20}])
r = ok("revolve", cut=True, axis="V")
check("revolve cut: a groove round the outside", r["feature"] == "Revolve Cut 360°" and abs(r["volume_change"] + math.pi * 36 * 2) < 1e-3, r)
ok("create_sketch", plane="XZ")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 9, "y1": 0, "x2": 15, "y2": 5}])   # overlaps the tube: one solid
r = ok("revolve", angle=90, both_directions=True, axis="Z")
# the tube already fills radius 9 to 10, so the new material is radius 10 to 15 over a quarter turn
check("revolve 90° both ways around Z", r["feature"] == "Revolve 90°" and abs(r["volume_change"] - math.pi * 125 * 5 / 4) < 1e-3, r)
fp = ok("get_feature_parameters", feature="Revolve 90°")
check("get_feature_parameters for a revolve", fp["angle"] == 90 and fp["axis"] == "Z" and fp["both_directions"], fp)

before = [x["name"] for x in ok("list_features")["features"]]
ok("create_sketch", plane="XZ", name="Crossing")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": -2, "y1": 30, "x2": 2, "y2": 32}])
r = call("revolve", axis="V")
check("a profile crossing the axis fails", not r["ok"] and "one side of the axis" in r["error"]["message"], r)
check("...and leaves no feature behind", [x["name"] for x in ok("list_features")["features"]] == before + ["Crossing"])
ok("close_document", document=rv)
rv = ok("new_document", name="Two Centerlines")["document"]
ok("create_sketch", plane="XZ")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 20, "y1": 0, "x2": 22, "y2": 2},
                          {"type": "centerline", "x1": 0, "y1": 0, "x2": 0, "y2": 5},
                          {"type": "centerline", "x1": 30, "y1": 0, "x2": 30, "y2": 5}])
r = call("revolve")
check("two centerlines: asks which", not r["ok"] and "centerline 1" in r["error"]["message"], r)
r = call("revolve", angle=400, axis="centerline 1")
check("an angle over 360 is refused", not r["ok"] and "360" in r["error"]["message"], r)
r = ok("revolve", angle=180, axis="centerline 1")
check("revolve around centerline 1 of 2", r["axis"] == "centerline 1" and abs(r["volume_after"] - math.pi * (484 - 400) * 2 / 2) < 1e-3, r)
ok("close_document", document=rv)

# --- points in sketches, and holes ---------------------------------------------------------------------------------------
hl = ok("new_document", name="Hole Test")["document"]
ok("create_sketch", plane="XY")
d = ok("draw_shapes", shapes=[{"type": "point", "x": 0, "y": 5}, {"type": "point", "x": 5, "y": 0}, {"type": "point", "x": 3, "y": 4}])
check("points on and off the sketch axes are fully defined", d["definition"] == "fully_defined", d)
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 60, "y2": 40}])
ok("pad", depth=10, name="Plate")
T = 10


def cyl(dia, h):
    return math.pi * dia * dia / 4 * h


h = ok("hole", positions=[[10, 10, T]], type="hole", size="6", through_all=True)
check("plain hole: name, size and volume", h["feature"] == "Ø6mm Hole" and h["diameter"] == 6 and abs(h["volume_change"] + cyl(6, T)) < 1e-3, h)
check("the placement sketch is fully defined", h["sketch_definition"] == "fully_defined", h)
h = ok("hole", positions=[[20, 10, T], [30, 10, T]], type="clearance", size="M6", through_all=True, name="Mounting Holes")
check("M6 clearance (normal fit) is 6.6 mm", h["feature"] == "Mounting Holes" and h["diameter"] == 6.6 and h["fit"] == "normal"
      and abs(h["volume_change"] + 2 * cyl(6.6, T)) < 1e-3, h)
check("a named hole's sketch is its Placement", h["sketch"] == "Mounting Holes Placement", h)
fp = ok("get_feature_parameters", feature="Mounting Holes")
check("get_feature_parameters gives a hole's positions", sorted(map(tuple, fp["positions"])) == [(20, 10, T), (30, 10, T)], fp)
h = ok("hole", positions=[[40, 10, T]], type="counterbore", size="M5", through_all=True)
cb = cyl(h["counterbore_diameter"], h["counterbore_depth"]) + cyl(h["diameter"], T - h["counterbore_depth"])
check("M5 counterbore: ISO 4762 sizes and volume", h["feature"] == "M5 Counterbore" and h["counterbore_diameter"] > h["diameter"]
      and abs(h["volume_change"] + cb) < 1e-3, h)
h = ok("hole", positions=[[50, 10, T]], type="countersink", size="M4", through_all=True)
D, dd, ang = h["countersink_diameter"], h["diameter"], math.radians(h["countersink_angle"])
hc = (D - dd) / 2 / math.tan(ang / 2)
cs = math.pi * hc / 3 * ((D / 2) ** 2 + D / 2 * dd / 2 + (dd / 2) ** 2) + cyl(dd, T - hc)
check("M4 countersink: ISO 10642 sizes and volume", h["feature"] == "M4 Countersink" and abs(h["volume_change"] + cs) < 1e-2, (h, cs))
h = ok("hole", positions=[[10, 30, T]], type="tapped", size="M6", depth=8)
r_ = h["diameter"] / 2
tip = math.pi * r_ * r_ * (r_ / math.tan(math.radians(59))) / 3   # 118° drill point
check("M6 tapped blind: 5 mm tap drill, thread 6.4 (80% of 8)", h["feature"] == "M6 Tapped Hole" and h["diameter"] == 5
      and h["thread_depth"] == 6.4 and h["thread_diameter"] == 6, h)
check("tapped hole volume: drill to 8 mm plus its 118° point", abs(h["volume_change"] + cyl(5, 8) + tip) < 1e-2, (h["volume_change"], -(cyl(5, 8) + tip)))
h = ok("hole", positions=[[30, 30, T]], type="clearance", size="1/4", standard="ANSI Inch", through_all=True)
check("ANSI Inch clearance", h["feature"] == '1/4" Clearance Hole' and h["standard"] == "ANSI Inch" and h["fit"] == "normal"
      and abs(h["volume_change"] + cyl(h["diameter"], T)) < 1e-3, h)
h = ok("hole", positions=[[45, 30, T]], type="clearance", size="M3", fit="close", through_all=True)
check("M3 close fit is 3.2 mm", h["diameter"] == 3.2 and h["fit"] == "close", h)

before = [x["name"] for x in ok("list_features")["features"]]
for label, kw, words in (
        ("positions on two faces", dict(positions=[[52, 30, T], [0, 20, 5]], type="hole", size="5", through_all=True), "different face"),
        ("an unknown metric size", dict(positions=[[52, 30, T]], type="clearance", size="M7.5", through_all=True), "Unknown metric size"),
        ("threads per inch", dict(positions=[[52, 30, T]], type="tapped", size="1/4-20", standard="ANSI Inch", through_all=True), "without threads per inch"),
        ("depth and through_all", dict(positions=[[52, 30, T]], type="hole", size="5", depth=3, through_all=True), "not both"),
        ("no depth", dict(positions=[[52, 30, T]], type="hole", size="5"), "Give depth"),
        ("a point off the part", dict(positions=[[52, 30, 50]], type="hole", size="5", through_all=True), "No face"),
        ("an unknown type", dict(positions=[[52, 30, T]], type="slot", size="5", through_all=True), "Unknown hole type"),
        ("a thread depth not less than the depth", dict(positions=[[52, 30, T]], type="tapped", size="M4", depth=5, thread_depth=5), "less than depth"),
        ("fit on a tapped hole", dict(positions=[[52, 30, T]], type="tapped", size="M4", depth=5, fit="close"), "fit is for")):
    r = call("hole", **kw)
    check(f"hole refuses {label}", not r["ok"] and words in r["error"]["message"], r)
check("...and the refusals left nothing behind", [x["name"] for x in ok("list_features")["features"]] == before)
ok("close_document", document=hl)

# --- linear and circular patterns, and mirrors ----------------------------------------------------------------------------
pt = ok("new_document", name="Pattern Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": -50, "y1": -25, "x2": 50, "y2": 25}])
ok("pad", depth=10)


def cut_circle(at, radius, name):
    sk = ok("create_sketch_on_face", point=[at[0], at[1], 10])
    x, y = sketch_xy(sk["orientation"], [at[0], at[1], 10])
    ok("draw_shapes", shapes=[{"type": "circle", "x": x, "y": y, "radius": radius}])
    return ok("pocket", through_all=True, name=name)


cut_circle((-40, -15), 3, "Vent")
cut_circle((0, 0), 5, "Bore")
H = math.pi * 9 * 10   # one vent
names = lambda: [x["name"] for x in ok("list_features")["features"]]   # noqa: E731

lp = ok("linear_pattern", features=["Vent"], direction="X", count=3, spacing=20)
check("linear pattern: 3 along X, 20 apart", lp["feature"] == "Linear Pattern 3 x 20mm" and lp["instances"] == 3
      and lp["direction1"]["vector"] == [1, 0, 0] and abs(lp["volume_change"] + 2 * H) < 1e-3 and "notes" not in lp, lp)
ok("undo")
lp = ok("linear_pattern", features=["Vent"], direction="X", count=3, spacing=15, direction2="Y", count2=2, spacing2=15)
check("linear pattern grid: 3 x 15 by 2 x 15", lp["feature"] == "Linear Pattern 3 x 15mm by 2 x 15mm" and lp["instances"] == 6
      and abs(lp["volume_change"] + 5 * H) < 1e-3, lp)
fp = ok("get_feature_parameters", feature=lp["feature"])
check("get_feature_parameters for a grid", fp["direction1"]["spacing"] == 15 and fp["direction2"]["count"] == 2
      and fp["direction2"]["spacing"] == 15 and fp["direction2"]["reference"] == "Y" and fp["seeds"] == ["Vent"], fp)
ok("undo")
before = names()
r = call("linear_pattern", features=["Vent"], direction="X", count=3, spacing=20, reverse=True)
check("copies off the part are an error", not r["ok"] and "changed nothing" in r["error"]["message"], r)
check("...and leave nothing behind", names() == before)
# a flat face's direction is its normal, whichever way FreeCAD takes it: the reply's vector must say which
r = call("linear_pattern", features=["Vent"], direction="face:0,-25,5", count=2, spacing=15)
if not r["ok"]:
    r = call("linear_pattern", features=["Vent"], direction="face:0,-25,5", count=2, spacing=15, reverse=True)
check("a face direction reports the way the copies went", r["ok"] and r["result"]["direction1"]["vector"] == [0, 1, 0]
      and abs(r["result"]["volume_change"] + H) < 1e-3, r)
ok("undo")

cp = ok("circular_pattern", features=["Vent"], axis="face:5,0,5", count=2)
check("circular pattern about a bore: 2 over 360°", cp["feature"] == "Circular Pattern 2 over 360°" and cp["angle_between"] == 180
      and abs(cp["volume_change"] + H) < 1e-3, cp)
ok("undo")
cp = ok("circular_pattern", features=["Vent"], axis="Top", count=4)
check("circular pattern of 4 about Top's normal: two copies miss, and a note says so", "Z axis" in cp["axis"]
      and abs(cp["volume_change"] + H) < 1e-3 and any("less than" in n for n in cp.get("notes", [])), cp)
fp = ok("get_feature_parameters", feature=cp["feature"])
check("get_feature_parameters for a circular pattern", fp["count"] == 4 and fp["angle"] == 360 and fp["axis"] == "Z", fp)
ok("undo")

mi = ok("mirror_features", features=["Vent"], plane="Right")
check("mirror across Right", mi["feature"] == "Mirror of Vent" and mi["plane"] == "the Right plane" and abs(mi["volume_change"] + H) < 1e-3, mi)
mi = ok("mirror_features", features=["Bore", "Vent"], plane="Front", name="Upper Vent")
check("mirror two features across Front, named: the bore maps onto itself", mi["feature"] == "Upper Vent" and mi["seeds"] == ["Vent", "Bore"]
      and abs(mi["volume_change"] + H) < 1e-3 and "notes" in mi, mi)
before = names()
for label, method, kw, words in (
        ("a mirror off the part", "mirror_features", dict(features=["Vent"], plane="face:50,0,5"), "changed nothing"),
        ("an axis as a mirror plane", "mirror_features", dict(features=["Vent"], plane="X"), "is an axis"),
        ("a flat face as an axis", "circular_pattern", dict(features=["Vent"], axis="face:20,0,10", count=3), "not cylindrical"),
        ("a mirror as a seed", "linear_pattern", dict(features=["Mirror of Vent"], direction="X", count=2, spacing=5), "copy its originals instead (Vent)"),
        ("a sketch as a seed", "linear_pattern", dict(features=["Vent Sketch"], direction="X", count=2, spacing=5), "feature built from it"),
        ("an unknown reference", "linear_pattern", dict(features=["Vent"], direction="Diagonal", count=2, spacing=5), "unknown reference"),
        ("a missing spacing", "linear_pattern", dict(features=["Vent"], direction="X", count=2), "spacing"),
        ("count2 without direction2", "linear_pattern", dict(features=["Vent"], direction="X", count=2, spacing=5, count2=2), "needs direction2"),
        ("a single instance", "circular_pattern", dict(features=["Vent"], axis="Z", count=1), "count")):
    r = call(method, **kw)
    check(f"patterns refuse {label}", not r["ok"] and words in r["error"]["message"], r)
check("...and the refusals left nothing behind", names() == before)
ok("close_document", document=pt)

# --- materials and mass -------------------------------------------------------------------------------------------------------
mt = ok("new_document", name="Material Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
ok("pad", depth=10)
s = ok("get_model_summary")
check("no material: no mass, and the summary says which body", s["total_mass_kg"] is None and s["no_material"] == ["Body"]
      and s["bodies"][0]["material"] is None, s)
lm = ok("list_materials", filter="6061")
al = next((m for m in lm["materials"] if m["name"] == "Aluminum-6061-T6"), None)
check("list_materials finds 6061 aluminium with its density", al is not None and al["density_kg_m3"] == 2700 and "Aluminum" in al["class"], lm)
lm = ok("list_materials", filter="steel", limit=5)
check("list_materials limits its results", lm["total"] > 5 and len(lm["materials"]) == 5, lm)
check("every listed material has a density", all(m["density_kg_m3"] > 0 for m in ok("list_materials", limit=300)["materials"]))
sm = ok("set_material", material="aluminum-6061-t6")
check("set_material: any case, mass of 8000 mm³ of aluminium", sm["material"] == "Aluminum-6061-T6" and abs(sm["mass_kg"] - 0.0216) < 1e-9
      and sm["bodies"][0]["body"] == "Body", sm)
sk = ok("create_sketch_on_face", point=[20, 10, 10])
x, y = sketch_xy(sk["orientation"], [20, 10, 10])
ok("draw_shapes", shapes=[{"type": "circle", "x": x, "y": y, "radius": 3}])
ok("pocket", through_all=True)
s = ok("get_model_summary")
want = (8000 - math.pi * 9 * 10) * 2.7e-6
check("the mass follows features added after the material", abs(s["total_mass_kg"] - want) < 1e-6
      and s["bodies"][0]["material"] == "Aluminum-6061-T6" and s["bodies"][0]["density_kg_m3"] == 2700, s)
for label, kw, words in (("an unknown material", dict(material="Unobtainium"), "No material named"),
                         ("a near miss, with close matches", dict(material="Aluminium 6061"), "Aluminum-6061-T6"),
                         ("an unknown body", dict(material="Steel-Generic", body="Wing"), "No body named")):
    r = call("set_material", **kw)
    check(f"set_material refuses {label}", not r["ok"] and words in r["error"]["message"], r)
di = ok("get_document_info")
check("get_document_info before saving", di["file"] is None and not di["saved"] and di["file_bytes"] is None and di["created"]
      and di["last_saved"] is None and di["active"], di)
check("get_document_info's bodies, materials and mass", di["materials"] == ["Aluminum-6061-T6"] and len(di["bodies"]) == 1
      and di["bodies"][0]["material"] == "Aluminum-6061-T6" and abs(di["total_mass_kg"] - want) < 1e-6
      and abs(di["bodies"][0]["volume"] - (8000 - math.pi * 90)) < 1e-3 and di["unit"] == "mm", di)
check("get_document_info's counts", di["sketches"] == 2 and di["features"] == 2 and di["reference_planes"] == []
      and di["undo_steps"] >= 4 and di["checkpoints"] == [], di)
check("get_document_info in cm", abs(ok("get_document_info", unit="cm")["total_volume"] - (8000 - math.pi * 90) / 1000) < 1e-6)
mpath = os.path.join(tempfile.gettempdir(), "fcmcpnet_material_test.FCStd")
ok("save_document", path=mpath, overwrite=True)
di = ok("get_document_info")
check("get_document_info after saving", di["saved"] and os.path.samefile(di["file"], mpath) and di["file_bytes"] == os.path.getsize(mpath)
      and di["last_saved"] and not di["modified"], di)
ok("close_document", document=mt)
o = ok("open_document", path=mpath)
s = ok("get_model_summary", document=o["document"])
check("the material is saved with the part", s["bodies"][0]["material"] == "Aluminum-6061-T6" and abs(s["total_mass_kg"] - want) < 1e-6, s)
ok("set_material", material="Steel-Generic", document=o["document"])
ok("undo", document=o["document"])
s = ok("get_model_summary", document=o["document"])
check("undo takes back set_material", s["bodies"][0]["material"] == "Aluminum-6061-T6", s)
# --- colours ---
ap = ok("set_appearance", color="blue", document=o["document"])
check("set_appearance by name colours every body of a part", ap["kind"] == "part" and ap["color"] == "#1F4FBF"
      and ap["bodies"] == [{"body": "Body", "color": "#1F4FBF", "transparency": 0}], ap)
ap = ok("set_appearance", color="#c33", transparency=40, body="Body", document=o["document"])
check("set_appearance by short hex, with transparency", ap["bodies"][0]["color"] == "#CC3333"
      and ap["bodies"][0]["transparency"] == 40, ap)
ok("set_material", material="Steel-Generic", document=o["document"])
s = ok("get_model_summary", document=o["document"])
check("a material keeps the colour, and the summary shows it", s["bodies"][0]["appearance"] == {"color": "#CC3333", "transparency": 40}, s)
ok("set_appearance", color="#1F4FBF", document=o["document"])
check("a colour change keeps the transparency", ok("get_model_summary", document=o["document"])["bodies"][0]["appearance"]
      == {"color": "#1F4FBF", "transparency": 40})
ok("undo", document=o["document"])
check("undo takes back set_appearance", ok("get_model_summary", document=o["document"])["bodies"][0]["appearance"]["color"] == "#CC3333")
look = {"color": "#CC3333", "transparency": 40}
ok("create_sketch", plane="XY", document=o["document"])
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 2}], document=o["document"])
ok("pad", depth=3, reverse=True, name="Colour Peg", document=o["document"])
s = ok("get_model_summary", document=o["document"])
check("a feature added to a coloured part takes the part's colour", s["bodies"][0]["appearance"] == look, s)
ok("fillet", edges=[[2, 0, -3]], radius=0.5, document=o["document"])
check("and the next one too", ok("get_model_summary", document=o["document"])["bodies"][0]["appearance"] == look)
ok("undo", document=o["document"])
ok("undo", document=o["document"])
check("undo takes the new features back, and the colour stays", ok("get_model_summary", document=o["document"])["bodies"][0]["appearance"] == look)
for label, kw, words in (("a word that is no colour", dict(color="sky"), "is not a colour"),
                         ("a bad hex colour", dict(color="#12345"), "is not a colour"),
                         ("transparency over 100", dict(color="red", transparency=120), "transparency must be"),
                         ("an unknown body", dict(color="red", body="Wing"), "No body named"),
                         ("components in a part", dict(color="red", components=["Plate-1"]), "is a part")):
    r = call("set_appearance", document=o["document"], **kw)
    check(f"set_appearance refuses {label}", not r["ok"] and words in r["error"]["message"], r)
ok("save_document", document=o["document"])
ok("close_document", document=o["document"])
o = ok("open_document", path=mpath)
check("the colour is saved with the part", ok("get_model_summary", document=o["document"])["bodies"][0]["appearance"]
      == {"color": "#CC3333", "transparency": 40})
ok("close_document", document=o["document"])
os.remove(mpath)

# --- showing and hiding ---
vd = ok("new_document", name="Visibility Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 20, "y2": 10}])
ok("pad", depth=5)
ok("create_plane", kind="offset", reference="Top", distance=10, name="High")
shown = lambda: {f["name"]: f.get("visible") for f in ok("list_features")["features"]}
check("a new datum plane shows until it is used", shown()["High"] is True, shown())
ok("create_sketch", plane="High")
ok("draw_shapes", shapes=[{"type": "circle", "x": 10, "y": 5, "radius": 3}])
ok("pad", depth=5, name="Boss")
v = shown()
check("a feature built on a datum plane hides the plane and its sketch", v["High"] is False and v["Boss Sketch"] is False
      and v["Boss"] is True, v)
sv = ok("set_visibility", visible=True, datum_planes=True)
check("set_visibility shows every datum plane", sv["kind"] == "part" and sv["changed"] == ["High"] and shown()["High"] is True, sv)
ok("undo")
check("undo takes back set_visibility", shown()["High"] is False)
sv = ok("set_visibility", visible=True, names=["Boss Sketch", "Boss"])
check("set_visibility by name says what changed and what already was", sv["changed"] == ["Boss Sketch"]
      and sv["unchanged"] == ["Boss"] and shown()["Boss Sketch"] is True, sv)
for label, kw, words in (("nothing to change", dict(visible=False), "Say what to show or hide"),
                         ("mates in a part", dict(visible=False, mates=True), "is a part"),
                         ("an unknown name", dict(visible=False, names=["Wing"]), "No body, feature, sketch or plane named 'Wing'")):
    r = call("set_visibility", **kw)
    check(f"set_visibility refuses {label}", not r["ok"] and words in r["error"]["message"], r)
ok("close_document", document=vd)

# --- what the user has selected (set here by the sandbox's own sandbox_select, as clicks would) ---
sd = ok("new_document", name="Selection Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
ok("pad", depth=10, name="Block")
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "circle", "x": 20, "y": 10, "radius": 3}])
ok("pocket", through_all=True, both_directions=True, name="Bore")
ok("sandbox_select", items=[])
gs = ok("get_selection")
check("get_selection with nothing selected says so", gs["count"] == 0 and gs["selection"] == [] and "click" in gs["hint"], gs)
ok("sandbox_select", top="Body", items=[{"object": "Bore", "face_at": [40, 10, 5]}])
gs = ok("get_selection")
item = gs["selection"][0] if gs["selection"] else {}
face = item.get("face", {})
right = next(f for f in ok("get_geometry", include_edges=False)["faces"] if f["normal"] == [1, 0, 0])
check("get_selection: a face, by its get_geometry id and point", gs["count"] == 1 and item["object"] == "Bore"
      and item["body"] == "Body" and face.get("id") == right["id"] and face.get("normal") == [1, 0, 0]
      and abs(face["picked"][0] - 40) < 1e-6, gs)
built = item.get("built_by", [])
check("...with the feature that made it and its sketch", [b["feature"] for b in built] == ["Block"]
      and built[0]["sketches"] == ["Block Sketch"], built)
ok("sandbox_select", top="Body", items=[{"object": "Bore", "face_at": [23, 10, 5]}])
item = ok("get_selection")["selection"][0]
check("get_selection: the bore's face, made by the pocket", item["face"]["type"] == "Cylinder"
      and abs(item["face"]["radius"] - 3) < 1e-6 and item["built_by"][-1]["feature"] == "Bore", item)
ok("sandbox_select", top="Body", items=[{"object": "Bore", "edge_at": [40, 0, 5]}, {"object": "Block Sketch"}])
gs = ok("get_selection")
check("get_selection: an edge and a whole sketch together", gs["count"] == 2
      and abs(gs["selection"][0]["edge"]["length"] - 10) < 1e-6 and gs["selection"][1]["kind"] == "sketch"
      and "element" not in gs["selection"][1], gs)
ok("sandbox_select", top="Body", items=[{"object": "Bore", "face_at": [40, 10, 5]}])
gi = ok("get_selection", unit="inch")
check("get_selection in inches", gi["unit"] == "in" and abs(gi["selection"][0]["face"]["point"][0] - 40 / 25.4) < 1e-6, gi)
ok("sandbox_edit", sketch="Block Sketch")
names_ = {d["name"] for d in ok("list_dimensions", feature="Block")["dimensions"]}
found = None
for n in range(1, 30):
    ok("sandbox_select", top="Body", items=[{"object": "Block Sketch", "sub": f"Constraint{n}"}])
    sel = ok("get_selection")["selection"]
    if sel and "dimension" in sel[0]:
        found = sel[0]
        break
check("get_selection in a sketch being edited: a dimension by its set_dimensions name", found is not None
      and found["editing"] and found["dimension"]["name"] in names_, found)
ok("sandbox_select", top="Body", items=[{"object": "Block Sketch", "sub": "Edge1"}])
sel = ok("get_selection")
check("...and a line by its shape number", sel["editing_sketch"] == "Block Sketch"
      and sel["selection"][0]["shape"]["shape"] == 1 and sel["selection"][0]["shape"]["type"] == "line", sel)
ok("sandbox_edit")
ok("sandbox_select", items=[])
ok("close_document", document=sd)

ed = ok("new_document", name="Empty Info")["document"]
di = ok("get_document_info")
check("get_document_info on an empty document", di["bodies"] == [] and di["total_volume"] == 0 and di["total_mass_kg"] is None
      and di["features"] == 0 and di["document"] == "Empty Info", di)
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 10}])
ok("pad", depth=1)
ok("create_checkpoint", name="first")
di = ok("get_document_info")
check("get_document_info: a body with no material, and a checkpoint", di["no_material"] == ["Body"] and di["total_mass_kg"] is None
      and di["bodies"][0]["material"] is None and di["checkpoints"] == ["first"], di)
proc = di["freecad_process"]
check("get_document_info reports FreeCAD's memory", proc["memory_mb"] > 50 and proc["computer_memory_mb"] > proc["memory_mb"]
      and 0 < proc["memory_share"] < 1 and proc["handles"] > 0, proc)
st = ok("status")
check("status reports FreeCAD's memory, with no warning at this level", st["freecad_process"]["memory_mb"] > 50
      and (st["warning"] is None) == (st["freecad_process"]["memory_share"] <= 0.5), st["freecad_process"])
open_now = len(ok("list_documents"))
check("the add-on remembers steps for open documents only", ok("status")["remembered_documents"] <= open_now)
r = call("get_document_info", document="Nowhere")
check("get_document_info refuses an unknown document", not r["ok"] and "No document named" in r["error"]["message"], r)
ok("close_document", document=ed)
check("...and forgets a document once it is closed", ok("status")["remembered_documents"] <= open_now - 1)
re_ = ok("new_document", name="Empty Info")["document"]
check("a new document with a closed one's name starts with no checkpoints", ok("list_checkpoints")["checkpoints"] == [])
ok("close_document", document=re_)

# --- reference planes -------------------------------------------------------------------------------------------------------
rp = ok("new_document", name="Plane Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
ok("pad", depth=10)


def near(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


pl = ok("create_plane", kind="offset", reference="Top", distance=15)
check("offset plane from Top", pl["plane"] == "Offset Plane 15mm" and near(pl["normal"], [0, 0, 1]) and abs(pl["point_on_plane"][2] - 15) < 1e-6, pl)
sk = ok("create_sketch", plane="Offset Plane 15mm", name="High Sketch")
check("create_sketch on a reference plane", sk["plane"] == "Offset Plane 15mm" and near(sk["orientation"]["normal"], [0, 0, 1])
      and abs(sk["orientation"]["origin"][2] - 15) < 1e-6, sk)
pl = ok("create_plane", kind="offset", reference="face:20,10,10", distance=5)
check("offset from the top face goes away from the part", pl["plane"] == "Offset Plane 5mm" and abs(pl["point_on_plane"][2] - 15) < 1e-6, pl)
pl = ok("create_plane", kind="offset", reference="face:20,10,10", distance=5, flip=True)
check("flip puts it into the part, with a unique name", pl["plane"] == "Offset Plane 5mm (2)" and abs(pl["point_on_plane"][2] - 5) < 1e-6, pl)
pl = ok("create_plane", kind="offset", reference="face:20,10,0", distance=5)
check("offset from the bottom face goes down", near(pl["normal"], [0, 0, -1]) and abs(pl["point_on_plane"][2] + 5) < 1e-6, pl)
pl = ok("create_plane", kind="mid", reference="face:0,10,5", second="face:40,10,5", name="Mid X")
check("mid plane between the end faces", pl["plane"] == "Mid X" and abs(abs(pl["normal"][0]) - 1) < 1e-6 and abs(pl["point_on_plane"][0] - 20) < 1e-6, pl)
pl = ok("create_plane", kind="angle", reference="face:20,10,10", edge=[20, 0, 10], angle=90)
check("90° about the top front edge", pl["plane"] == "Angle Plane 90°" and abs(abs(pl["normal"][1]) - 1) < 1e-6
      and abs(pl["point_on_plane"][1]) < 1e-6 and abs(pl["point_on_plane"][2] - 10) < 1e-6, pl)
pl = ok("create_plane", kind="angle", reference="face:20,10,10", edge=[20, 0, 10], angle=45)
check("45° about the top front edge", abs(abs(pl["normal"][1]) - math.sqrt(0.5)) < 1e-6 and abs(abs(pl["normal"][2]) - math.sqrt(0.5)) < 1e-6, pl)
pl = ok("create_plane", kind="three_points", points=[[0, 0, 0], [40, 0, 10], [0, 20, 10]])
n = pl["normal"]
check("plane through three corners", abs(n[0] * 40 + n[2] * 10) < 1e-6 and abs(n[1] * 20 + n[2] * 10) < 1e-6, pl)
pl = ok("create_plane", kind="normal_to_edge", edge=[0, 0, 5], points=[[0, 0, 10]])
check("normal to an upright edge at its top", abs(abs(pl["normal"][2]) - 1) < 1e-6 and near(pl["point_on_plane"], [0, 0, 10]), pl)
pl = ok("create_plane", kind="parallel_through_point", reference="Front", points=[[40, 20, 10]])
check("parallel to Front through the back corner", abs(abs(pl["normal"][1]) - 1) < 1e-6 and abs(pl["point_on_plane"][1] - 20) < 1e-6, pl)
fp = ok("get_feature_parameters", feature="Mid X")
check("get_feature_parameters for a plane", fp["type"] == "Plane" and fp["map_mode"] == "MidPlane" and abs(fp["point_on_plane"][0] - 20) < 1e-6, fp)
cut_circle((10, 10), 3, "Side Vent")
mi = ok("mirror_features", features=["Side Vent"], plane="Mid X")
check("mirror across a reference plane", abs(mi["volume_change"] + math.pi * 9 * 10) < 1e-3 and mi["plane"] == "plane Mid X", mi)
before = names()
for label, kw, words in (
        ("an unknown method", dict(kind="tangent", reference="Top"), "Unknown method"),
        ("a setting that does not apply", dict(kind="mid", reference="Top", second="face:20,10,10", distance=5), "does not apply"),
        ("an edge not parallel to the reference", dict(kind="angle", reference="Top", edge=[0, 0, 5], angle=30), "parallel to the reference"),
        ("the same corner twice", dict(kind="three_points", points=[[0, 0, 0], [0, 0, 0], [40, 0, 0]]), "three different corners"),
        ("a corner off the edge", dict(kind="normal_to_edge", edge=[0, 0, 5], points=[[40, 20, 10]]), "not on the edge"),
        ("a point that is not a corner", dict(kind="parallel_through_point", reference="Top", points=[[5, 5, 5]]), "No corner"),
        ("the same plane twice", dict(kind="mid", reference="Top", second="XY"), "the same"),
        ("an angle of 180", dict(kind="angle", reference="face:20,10,10", edge=[20, 0, 10], angle=180), "between 0 and 180")):
    r = call("create_plane", **kw)
    check(f"create_plane refuses {label}", not r["ok"] and words in r["error"]["message"], r)
r = call("create_sketch", plane="Wing")
check("create_sketch lists the reference planes for an unknown plane", not r["ok"] and "Mid X" in r["error"]["message"], r)
check("...and the refusals left nothing behind", names() == before)
ok("close_document", document=rp)

# --- checkpoints ----------------------------------------------------------------------------------------------------------------
ck = ok("new_document", name="Checkpoint Test")["document"]
c = ok("create_checkpoint", name="empty")
check("a checkpoint on an empty document", c["checkpoint"] == "empty" and c["features"] == 0 and c["undo_steps_in_history"] == 0, c)
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
ok("pad", depth=10)
c = ok("create_checkpoint", name="base")
check("a checkpoint after the pad", c["volume"] == 8000 and c["features"] == 2, c)
cut_circle((10, 10), 3, "Hole A")
ok("create_checkpoint", name="one hole")
cut_circle((30, 10), 3, "Hole B")
lc = ok("list_checkpoints")["checkpoints"]
check("list_checkpoints: oldest first, steps since each", [x["name"] for x in lc] == ["empty", "base", "one hole"]
      and lc[1]["steps_since"] == 6 and lc[2]["steps_since"] == 3 and all(x["reachable"] for x in lc), lc)
rb = ok("rollback_to_checkpoint", name="Base")
check("rollback to base undoes both holes, any case", rb["checkpoint"] == "base" and rb["steps_undone"] == 6 and rb["volume_after"] == 8000
      and rb["matches_checkpoint"] and rb["discarded_newer_checkpoints"] == ["one hole"] and rb["undone"][0] == "pocket", rb)
check("...and the holes are gone", names() == ["Sketch", "Pad 10mm"], names())
rb = ok("rollback_to_checkpoint", name="base")
check("rolling back again changes nothing", rb["steps_undone"] == 0 and rb["matches_checkpoint"], rb)
ok("rename_feature", feature="Pad 10mm", name="Block")
u = ok("undo")
check("undo names the step without the add-on's number", u["undone"] == "rename_feature", u)
check("a step undone above a checkpoint keeps it reachable", ok("list_checkpoints")["checkpoints"][1]["steps_since"] == 0)
ok("undo")   # takes back the pad itself: below the checkpoint
r = call("rollback_to_checkpoint", name="base")
check("a checkpoint undone past is refused", not r["ok"] and "undone past" in r["error"]["message"] and "Nothing was changed" in r["error"]["message"], r)
check("...and the list says it cannot be reached", not ok("list_checkpoints")["checkpoints"][1]["reachable"])
rb = ok("rollback_to_checkpoint", name="empty")
check("rollback to the empty document", rb["steps_undone"] == 2 and rb["features"] == 0 and rb["matches_checkpoint"], rb)
for label, method, kw, words in (("an unknown checkpoint", "rollback_to_checkpoint", dict(name="nope"), "Saved: empty."),
                                 ("an empty name", "create_checkpoint", dict(name=" "), "Give the checkpoint a name"),
                                 ("deleting an unknown one", "delete_checkpoint", dict(name="nope"), "No checkpoint named")):
    r = call(method, **kw)
    check(f"checkpoints refuse {label}", not r["ok"] and words in r["error"]["message"], r)
check("rolling back to empty discarded the newer base", [x["name"] for x in ok("list_checkpoints")["checkpoints"]] == ["empty"])
check("delete_checkpoint", ok("delete_checkpoint", name="empty")["deleted"] == "empty" and ok("list_checkpoints")["checkpoints"] == [])
ok("close_document", document=ck)

lh = ok("new_document", name="Long History")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 10}])
ok("pad", depth=10)
ok("create_checkpoint", name="start")
for i in range(21):   # FreeCAD keeps 20 undo steps by default
    ok("rename_feature", feature="Pad 10mm" if i == 0 else f"Block {i - 1}", name=f"Block {i}")
c = ok("create_checkpoint", name="late")
check("a checkpoint with a long history notes the undo limit", any("20 undo steps" in n for n in c.get("notes", [])), c)
lc = ok("list_checkpoints")["checkpoints"]
check("a checkpoint past the undo limit is unreachable", not lc[0]["reachable"] and "Maximum Undo/Redo steps" in lc[0]["why_not"], lc)
r = call("rollback_to_checkpoint", name="start")
check("...rolling back to it is refused", not r["ok"] and "no longer reaches it" in r["error"]["message"], r)
check("...and nothing was changed", "Block 20" in names())
ok("close_document", document=lh)

# --- units other than millimetres ------------------------------------------------------------------------------------------------
IN = 25.4
un = ok("new_document", name="Unit Test")["document"]
ok("create_sketch", plane="XY", unit="inch")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 2, "y2": 1}], unit="inch")
p = ok("pad", depth=0.5, unit="inch")
check("a pad in inches is named in inches", p["feature"] == "Pad 0.5in" and p["unit"] == "in", p)
check("...and its volume is in cubic inches", abs(p["volume_change"] - 1.0) < 1e-9 and abs(p["volume_after"] - 1.0) < 1e-9, p)
sm = ok("get_model_summary")
check("the same part in mm by default", abs(sm["total_volume"] - IN ** 3) < 1e-3 and sm["unit"] == "mm", sm)
sm = ok("get_model_summary", unit="cm")
bb = sm["bodies"][0]["bounding_box"]
check("get_model_summary in cm", abs(sm["total_volume"] - 2.54 ** 3) < 1e-9 and abs(bb["size"][0] - 5.08) < 1e-9
      and abs(sm["bodies"][0]["area"] - 7 * 2.54 ** 2) < 1e-9 and sm["unit"] == "cm", sm)
g = ok("get_geometry", unit="inch")
top = next(f for f in g["faces"] if f.get("normal") == [0, 0, 1])
check("get_geometry in inches", abs(top["point"][2] - 0.5) < 1e-9 and abs(top["area"] - 2) < 1e-9, top)
edge = next(e for e in g["edges"] if abs(e["point"][2] - 0.5) < 1e-9 and abs(e["length"] - 2) < 1e-9)
f = ok("fillet", edges=[edge["point"]], radius=0.125, unit="inch")
check("a fillet at a point and radius in inches", f["feature"] == "Fillet R0.125in" and f["volume_change"] < 0
      and abs(f["volume_change"] + (1 - math.pi / 4) * 0.125 ** 2 * 2) < 1e-6, f)
fp = ok("get_feature_parameters", feature="Pad 0.5in", unit="ft")
check("get_feature_parameters in feet", abs(fp["depth"] - 0.5 / 12) < 1e-12, fp)
s = ok("create_sketch_on_face", point=[1, 0.5, 0], unit="inch")
check("a sketch on a face picked in inches", abs(s["orientation"]["origin"][2] - 0) < 1e-9 and s["unit"] == "in", s)
ok("draw_shapes", shapes=[{"type": "circle", "x": 1, "y": -0.5, "radius": 0.1}], unit="inch")
c = ok("pocket", through_all=True, unit="inch")
check("a through cut from a face in inches", abs(c["volume_change"] + math.pi * 0.01 * 0.5) < 1e-6, c)
pl = ok("create_plane", kind="offset", reference="face:0.25,0.25,0.5", distance=1, unit="inch")
check("a plane from a face reference in inches", pl["plane"] == "Offset Plane 1in" and abs(pl["point_on_plane"][2] - 1.5) < 1e-9, pl)
h = ok("hole", positions=[[1.5, 0.5, 0.5]], type="hole", size="0.25", depth=0.25, unit="inch")
check("a plain hole sized and placed in inches", abs(h["diameter"] - 0.25) < 1e-9 and abs(h["depth"] - 0.25) < 1e-9, h)
ok("undo")
r = call("pad", depth=1, unit="furlong")
check("an unknown unit is refused", not r["ok"] and "Unknown unit 'furlong'" in r["error"]["message"], r)
check("a unit name people write is understood", abs(ok("get_model_summary", unit="Inches")["total_volume"] - (1 - math.pi * 0.005 - (1 - math.pi / 4) * 0.125 ** 2 * 2)) < 1e-6)
ok("close_document", document=un)

# --- sweeps and lofts ------------------------------------------------------------------------------------------------------------
RAIL = [{"type": "line", "x1": 0, "y1": 0, "x2": 0, "y2": 50},
        {"type": "arc", "cx": 20, "cy": 50, "radius": 20, "start_angle": 90, "end_angle": 180},
        {"type": "line", "x1": 20, "y1": 70, "x2": 60, "y2": 70}]
L = 50 + math.pi * 20 / 2 + 40
sw = ok("new_document", name="Sweep Test")["document"]
ok("create_sketch", plane="XZ")
d = ok("draw_shapes", shapes=RAIL)
check("the sweep path is fully defined", d["definition"] == "fully_defined", d)
s = ok("sweep", path="Sketch", circle_diameter=10)
check("a round sweep along lines and an arc", s["feature"] == "Sweep Ø10mm" and abs(s["path_length"] - L) < 1e-6
      and abs(s["volume_change"] - math.pi * 25 * L) < 1e-3, s)
check("the round profile is drawn, named and fully defined", s["profile"] == "Sweep Ø10mm Profile"
      and s["sketch_definitions"]["Sweep Ø10mm Profile"] == "fully_defined", s)
second = ok("create_sketch", plane="XZ")["sketch"]
ok("draw_shapes", shapes=RAIL)
s = ok("sweep", path=second, circle_diameter=4, cut=True, name="Bore")
check("a round sweep cut, named, names its sketches", s["feature"] == "Bore" and s["path"] == "Bore Path" and s["profile"] == "Bore Profile"
      and abs(s["volume_change"] + math.pi * 4 * L) < 1e-3, s)
fp = ok("get_feature_parameters", feature="Bore")
check("get_feature_parameters for a sweep", fp["path"] == "Bore Path" and fp["profile"] == "Bore Profile" and fp["cut"], fp)
before = names()
ok("create_sketch", plane="XZ", name="Far Path")
ok("draw_shapes", shapes=[{"type": "line", "x1": 200, "y1": 0, "x2": 200, "y2": 10}])
for label, kw, words in (("a sweep off the part", dict(path="Far Path", circle_diameter=2), "two separate solids"),
                         ("a cut off the part", dict(path="Far Path", circle_diameter=2, cut=True), "cut nothing"),
                         ("both a profile and a diameter", dict(path="Far Path", profile="Bore Profile", circle_diameter=2), "not both"),
                         ("neither a profile nor a diameter", dict(path="Far Path"), "Give profile"),
                         ("a used path", dict(path="Bore Path", circle_diameter=2), "already used"),
                         ("an unknown sketch", dict(path="Nowhere", circle_diameter=2), "No sketch named")):
    r = call("sweep", **kw)
    check(f"sweep refuses {label}", not r["ok"] and words in r["error"]["message"], r)
check("...and the refusals left nothing behind", names() == before + ["Far Path"])
ok("close_document", document=sw)

sw = ok("new_document", name="Sweep Profile")["document"]
ok("create_sketch", plane="XZ")
ok("draw_shapes", shapes=[{"type": "line", "x1": 0, "y1": 0, "x2": 0, "y2": 30}])
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": -3, "y1": -2, "x2": 3, "y2": 2}])
s = ok("sweep", path="Sketch", profile="Sketch001", name="Rail")
check("a sweep of a profile sketch, named", s["feature"] == "Rail" and s["path"] == "Rail Path" and s["profile"] == "Rail Profile"
      and abs(s["volume_change"] - 6 * 4 * 30) < 1e-6, s)
ok("close_document", document=sw)

lf = ok("new_document", name="Loft Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": -10, "y1": -10, "x2": 10, "y2": 10}])
ok("create_plane", kind="offset", reference="Top", distance=30, name="Top Section")
ok("create_sketch", plane="Top Section")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": -5, "y1": -5, "x2": 5, "y2": 5}])
lo = ok("loft", profiles=["Sketch", "Sketch001"])
check("a loft between squares is a frustum", lo["feature"] == "Loft" and abs(lo["volume_change"] - 30 / 3 * (400 + 100 + 200)) < 1e-3
      and lo["profiles"] == ["Sketch", "Sketch001"], lo)
fp = ok("get_feature_parameters", feature="Loft")
check("get_feature_parameters for a loft", fp["profiles"] == ["Sketch", "Sketch001"] and not fp["closed"] and not fp["ruled"], fp)
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 3}])
ok("create_plane", kind="offset", reference="Top", distance=20, name="Mid Section")
ok("create_sketch", plane="Mid Section")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 2}])
lo = ok("loft", profiles=["Sketch002", "Sketch003"], cut=True, ruled=True, name="Taper Bore")
check("a ruled loft cut, named", lo["feature"] == "Taper Bore" and lo["ruled"] and lo["volume_change"] < 0
      and abs(lo["volume_change"] + math.pi * 20 / 3 * (9 + 4 + 6)) < 1e-3, lo)
r = call("loft", profiles=["Sketch002"])
check("loft refuses a single profile", not r["ok"] and "at least 2" in r["error"]["message"], r)
r = call("loft", profiles=["Sketch002", "Sketch003"], closed=True)
check("loft refuses closed with 2 profiles", not r["ok"] and "at least 3" in r["error"]["message"], r)
ok("close_document", document=lf)

# --- editing sketches and dimensions ---------------------------------------------------------------------------------------------
dm = ok("new_document", name="Dimension Test")["document"]
ok("create_sketch", plane="XY", name="Plate Sketch")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}, {"type": "circle", "x": 10, "y": 10, "radius": 3}])
ok("pad", depth=10)
hole = math.pi * 9 * 10
ld = ok("list_dimensions", feature="Pad 10mm")
by = {(d["kind"], d["value"]): d for d in ld["dimensions"]}
width, height, dia = by.get(("horizontal", 40)), by.get(("vertical", 20)), by.get(("diameter", 6))
check("list_dimensions for a pad: its depth and its sketch's sizes", ld["count"] == 6 and ("depth", 10) in by
      and width and height and dia and by[("depth", 10)]["name"] == "Depth@Pad 10mm", ld)
check("a dimension names its sketch and says what it measures", width and width["name"].endswith("@Plate Sketch")
      and width["measures"].startswith("horizontal") and width["unit"] == "mm" and width["driving"], width)
check("the circle's diameter is measured at its centre", dia and dia["points"] == [[10, 10]], dia)
check("list_dimensions with no feature lists them all", ok("list_dimensions")["count"] == 6)

sd = ok("set_dimensions", changes=[{"name": width["name"], "value": 50}])
check("set_dimensions changes the sketch and the part follows", abs(sd["volume_after"] - (10000 - hole)) < 1e-3
      and sd["changed"][0]["before"] == 40 and sd["changed"][0]["after"] == 50 and sd["sketches"][0]["definition"] == "fully_defined", sd)
sd = ok("set_dimensions", changes=[{"name": "Depth@Pad 10mm", "value": 12}])
check("a feature dimension renames its default-named feature", abs(sd["volume_after"] - (12000 - hole * 1.2)) < 1e-3
      and any("Pad 12mm" in n for n in sd.get("notes", [])) and any(f["name"] == "Pad 12mm" for f in ok("list_features")["features"]), sd)
sd = ok("set_dimensions", changes=[{"name": width["name"], "value": 4.5}, {"name": height["name"], "value": 2.5}], unit="cm")
check("set_dimensions in cm, two at once", abs(sd["volume_after"] - (45 * 25 * 12 - hole * 1.2) / 1000) < 1e-6 and sd["unit"] == "cm", sd)
inch = {d["name"]: d for d in ok("list_dimensions", feature="Plate Sketch", unit="inch")["dimensions"]}
check("list_dimensions in inches", abs(inch[width["name"]]["value"] - 45 / 25.4) < 1e-6 and inch[width["name"]]["unit"] == "in", inch)

before = ok("get_model_summary")["total_volume"]
r = call("set_dimensions", changes=[{"name": dia["name"], "value": 0}])
check("a diameter of 0 is refused", not r["ok"] and "more than 0" in r["error"]["message"], r)
r = call("set_dimensions", changes=[{"name": "D99@Plate Sketch", "value": 5}])
check("an unknown dimension is refused, naming the sketch's", not r["ok"] and width["name"] in r["error"]["message"], r)
r = call("set_dimensions", changes=[{"name": width["name"], "value": 30}, {"name": width["name"], "value": 31}])
check("a dimension listed twice is refused", not r["ok"] and "twice" in r["error"]["message"], r)
r = call("set_dimensions", changes=[{"name": width["name"], "value": 30}, {"name": dia["name"], "value": 40}])
check("a change that makes outlines cross is undone, all of it", not r["ok"] and "cross" in r["error"]["message"] and abs(ok("get_model_summary")["total_volume"] - before) < 1e-6
      and {d["name"]: d["value"] for d in ok("list_dimensions")["dimensions"]}[width["name"]] == 45, r)

es = ok("edit_sketch", sketch="Plate Sketch")
check("edit_sketch lists the shapes, dimensions and users", len(es["shapes"]) == 5 and es["shapes"][4]["type"] == "circle"
      and es["shapes"][4]["center"] == [10, 10] and es["shapes"][0]["type"] == "line" and es["used_by"] == ["Pad 12mm"]
      and len(es["dimensions"]) == 5 and es["attached_to"], es)
r = call("edit_sketch", sketch="Plate Sketch", remove=[1])
check("removing a side of the profile is undone", not r["ok"] and len(ok("edit_sketch", sketch="Plate Sketch")["shapes"]) == 5, r)
r = call("edit_sketch", sketch="Plate Sketch", remove=[1, 2, 3, 4, 5])
check("emptying a used sketch is refused", not r["ok"] and "empty" in r["error"]["message"], r)
r = call("edit_sketch", sketch="Plate Sketch", remove=[9])
check("a shape number out of range is refused", not r["ok"] and "1 to 5" in r["error"]["message"], r)
es = ok("edit_sketch", sketch="Plate Sketch", remove=[5])
check("removing the circle fills the hole", es["removed"] == ["circle 5"] and len(es["shapes"]) == 4
      and abs(es["volume_change"] - hole * 1.2) < 1e-3 and es["definition"] == "fully_defined", es)
ok("draw_shapes", sketch="Plate Sketch", shapes=[{"type": "circle", "x": 30, "y": 12, "radius": 2}])
check("draw_shapes adds to an existing sketch", abs(ok("get_model_summary")["total_volume"] - (45 * 25 * 12 - math.pi * 4 * 12)) < 1e-3)

ok("create_sketch", plane="XZ", name="Arc Sketch")
ok("draw_shapes", shapes=[{"type": "arc", "cx": 0, "cy": 0, "radius": 5, "start_angle": 0, "end_angle": 90}])
sweep = next(d for d in ok("list_dimensions", feature="Arc Sketch")["dimensions"] if d["kind"] == "angle")
check("an arc's sweep is an angle in degrees", abs(sweep["value"] - 90) < 1e-6 and sweep["unit"] == "deg"
      and sweep["measures"].startswith("sweep"), sweep)
r = call("set_dimensions", changes=[{"name": sweep["name"], "value": 400}])
check("an arc sweep over 360 is refused", not r["ok"] and "360" in r["error"]["message"], r)
sd = ok("set_dimensions", changes=[{"name": sweep["name"], "value": 120}])
check("an arc sweep changes", sd["changed"][0]["after"] == 120 and sd["changed"][0]["unit"] == "deg", sd)
ok("close_document", document=dm)

# --- more shapes: polygons, slots, rounded rectangles and splines ------------------------------------------------------------------
ms = ok("new_document", name="Shapes Test")["document"]


def shape_pad(name, shapes, **kw):
    """Draws the shapes in a new sketch on XY, pads it 5 mm and returns (draw reply, volume added); the pad is undone."""
    ok("create_sketch", plane="XY", name=name)
    dr = ok("draw_shapes", shapes=shapes, **kw)
    p = ok("pad", depth=5, sketch=name)
    ok("undo")
    return dr, p["volume_change"]


def full(dr):
    return dr["definition"] == "fully_defined" and dr["degrees_of_freedom"] == 0


dr, v = shape_pad("Hexagon", [{"type": "polygon", "cx": 0, "cy": 0, "radius": 10, "sides": 6}])
check("a hexagon is fully defined and pads to its area", full(dr) and abs(v - 6 * math.sqrt(3) / 4 * 100 * 5) < 1e-3, (dr, v))
dr, v = shape_pad("Pentagon", [{"type": "polygon", "cx": 30, "cy": 5, "radius": 6, "sides": 5, "angle": 17}])
check("a pentagon off the origin, turned 17 degrees, is fully defined", full(dr) and abs(v - 2.5 * 36 * math.sin(2 * math.pi / 5) * 5) < 1e-3, (dr, v))
hexdims = ok("list_dimensions", feature="Hexagon")["dimensions"]
check("a polygon is sized by its circle's diameter", [x["value"] for x in hexdims if x["kind"] == "diameter"] == [20], hexdims)

dr, v = shape_pad("Slot", [{"type": "slot", "cx": 0, "cy": 0, "pitch": 20, "radius": 4}])
check("a slot on the origin is fully defined and pads to its area", full(dr) and abs(v - (20 * 8 + math.pi * 16) * 5) < 1e-3, (dr, v))
dr, v = shape_pad("Upright Slot", [{"type": "slot", "cx": 40, "cy": 10, "pitch": 12, "radius": 3, "orientation": "vertical"}])
check("a vertical slot off the origin is fully defined", full(dr) and abs(v - (12 * 6 + math.pi * 9) * 5) < 1e-3, (dr, v))
dr, v = shape_pad("Angled Slot", [{"type": "slot", "cx": -40, "cy": 20, "pitch": 15, "radius": 2, "angle": 30}])
check("a slot at 30 degrees is fully defined", full(dr) and abs(v - (15 * 4 + math.pi * 4) * 5) < 1e-3, (dr, v))
sl = {x["kind"]: x["value"] for x in ok("list_dimensions", feature="Slot")["dimensions"]}
check("a slot is dimensioned by its radius and pitch", sl.get("radius") == 4 and sl.get("distance") == 20, sl)

dr, v = shape_pad("Rounded", [{"type": "rounded_rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20, "radius": 3}])
check("a rounded rectangle is fully defined and pads to its area", full(dr) and abs(v - (800 - (4 - math.pi) * 9) * 5) < 1e-3, (dr, v))
radii = [x for x in ok("list_dimensions", feature="Rounded")["dimensions"] if x["kind"] == "radius"]
check("one shared radius is one dimension", len(radii) == 1 and radii[0]["value"] == 3, radii)
dr, v = shape_pad("Two Corners", [{"type": "rounded_rectangle", "x1": -10, "y1": 5, "x2": 30, "y2": 25, "radius_bl": 2, "radius_tr": 5}])
check("a rounded rectangle with two corners rounded, two sharp", full(dr)
      and abs(v - (800 - (4 - math.pi) * 4 / 4 - (4 - math.pi) * 25 / 4) * 5) < 1e-3, (dr, v))

PROFILE = [{"type": "line", "x1": 0, "y1": 0, "x2": 30, "y2": 0}, {"type": "line", "x1": 30, "y1": 0, "x2": 30, "y2": 10},
           {"type": "spline", "points": [[30, 10], [20, 15], [10, 8], [0, 12]]}, {"type": "line", "x1": 0, "y1": 12, "x2": 0, "y2": 0}]
dr, v = shape_pad("Wave", PROFILE)
check("a spline joined into a closed outline is fully defined and pads", full(dr) and 1000 < v < 2000, (dr, v))
dr, _ = shape_pad("Three Points", [{"type": "spline", "points": [[5, 5], [10, 15], [20, 5]]},
                                  {"type": "line", "x1": 20, "y1": 5, "x2": 5, "y2": 5}])
check("a spline through three points is fully defined", full(dr), dr)
es = ok("edit_sketch", sketch="Wave")
spline = es["shapes"][2]
parts = [x for x in es["shapes"] if x.get("spline") == 3]
check("edit_sketch lists a spline with the points it passes through and its control points", spline["type"] == "spline"
      and spline["through"] == [[30, 10], [20, 15], [10, 8], [0, 12]] and len(spline["control_points"]) == 6
      and len(parts) == 10 and all(x["construction"] for x in parts), es["shapes"][:4])
through = [x for x in es["dimensions"] if "through point 2 of spline 3" in x["measures"]]
check("a spline's through points are its dimensions, in words", len(through) == 2, [x["measures"] for x in es["dimensions"]])
sd = ok("set_dimensions", changes=[{"name": next(x["name"] for x in through if x["kind"] == "vertical"), "value": 18}])
check("moving a spline's through point keeps the sketch fully defined",
      ok("edit_sketch", sketch="Wave")["shapes"][2]["through"][1] == [20, 18] and sd["sketches"][0]["definition"] == "fully_defined", sd)
r = call("edit_sketch", sketch="Wave", remove=[parts[0]["shape"]])
check("a spline's control point cannot be removed alone", not r["ok"] and "remove spline 3" in r["error"]["message"], r)
es = ok("edit_sketch", sketch="Wave", remove=[3])
check("removing a spline takes its control points with it", es["removed"] == ["spline 3"] and len(es["shapes"]) == 3, es)

dr = ok("draw_shapes", sketch="Slot", unit="inch", shapes=[{"type": "slot", "cx": 3, "cy": 3, "pitch": 1, "radius": 0.25}])
inch = {x["kind"]: x["value"] for x in ok("list_dimensions", feature="Slot", unit="inch")["dimensions"][-5:]}
check("a slot in inches", full(dr) and abs(inch.get("radius", 0) - 0.25) < 1e-9 and abs(inch.get("distance", 0) - 1) < 1e-9, inch)
es = call("edit_sketch", sketch="Slot", remove=[5, 6, 7, 8], unit="inch")
check("edit_sketch's shape numbers are not converted to inches", es["ok"] and len(es["result"]["shapes"]) == 4, es)

for bad, says in (({"type": "polygon", "radius": 5, "sides": 2}, "3 to 100"),
                  ({"type": "slot", "pitch": 0, "radius": 2}, "more than 0"),
                  ({"type": "slot", "pitch": 5, "radius": 2, "orientation": "diagonal"}, "horizontal or vertical"),
                  ({"type": "rounded_rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 5, "radius": 3}, "no straight left edge"),
                  ({"type": "rounded_rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 5}, "radius above 0"),
                  ({"type": "spline", "points": [[0, 0], [1, 1]]}, "at least 3"),
                  ({"type": "spline", "points": [[0, 0], [1, 1], [1, 1]]}, "the same")):
    r = call("draw_shapes", sketch="Hexagon", shapes=[bad])
    check(f"draw_shapes refuses a bad {bad['type']}: {says}", not r["ok"] and says in r["error"]["message"], r)
check("the refusals drew nothing", len(ok("edit_sketch", sketch="Hexagon")["shapes"]) == 7)
ok("close_document", document=ms)

# --- 3D sketches and helixes ------------------------------------------------------------------------------------------------
pd = ok("new_document", name="Paths Test")["document"]
s3 = ok("create_3d_sketch", name="Pipe Route")
check("create_3d_sketch makes a named, empty 3D sketch in a new body", s3["sketch"] == "Pipe Route" and s3["body"], s3)
r = call("sweep", path="Pipe Route", circle_diameter=4)
check("an empty 3D sketch cannot be swept along", not r["ok"] and "empty" in r["error"]["message"], r)
dr = ok("draw_3d_shapes", shapes=[{"type": "polyline", "points": [[0, 0, 0], [50, 0, 0], [50, 40, 0], [50, 40, 30]], "fillet_radius": 8}])
check("a filleted polyline: three segments and two corner arcs in one chain", dr["edges"] == 5 and dr["one_chain"] and not dr["closed"]
      and dr["start"] == [0, 0, 0] and dr["end"] == [50, 40, 30] and abs(dr["length"] - (120 - 4 * 8 + 2 * math.pi * 8 / 4 * 2) / 1) < 1e-6
      and "notes" not in dr, dr)
sw = ok("sweep", path="Pipe Route", circle_diameter=4)
check("sweep along a 3D sketch: the volume is the section times the length", abs(sw["volume_change"] - math.pi * 4 * dr["length"]) < 1e-3
      and sw["path"] == "Pipe Route" and sw["path_length"] == dr["length"], sw)
r = call("draw_3d_shapes", sketch="Pipe Route", shapes=[{"type": "line", "points": [[0, 0, 0], [0, 0, 10]]}])
check("a used 3D sketch cannot be drawn in", not r["ok"] and "already used" in r["error"]["message"], r)
ok("close_document", document=pd)

pd = ok("new_document", name="Sharp Path")["document"]
ok("create_3d_sketch")
dr = ok("draw_3d_shapes", shapes=[{"type": "polyline", "points": [[0, 0, 0], [30, 0, 0], [30, 30, 0], [30, 30, 30]]}])
check("sharp corners are counted in a note", dr["edges"] == 3 and any("2 sharp corner" in n for n in dr.get("notes", [])), dr)
sw = ok("sweep", path="3D Sketch", circle_diameter=4)
check("a sweep mitres sharp corners and runs the whole path", abs(sw["volume_change"] - math.pi * 4 * 90) < 1e-3, sw)
ok("close_document", document=pd)

pd = ok("new_document", name="Mixed Path")["document"]
ok("create_3d_sketch", name="Route")
dr = ok("draw_3d_shapes", shapes=[{"type": "line", "points": [[0, 0, 0], [30, 0, 0]]},
                                  {"type": "spline", "points": [[30, 0, 0], [45, 0, 5], [55, 10, 15], [60, 25, 20]]}])
check("a line and a spline from its end are one chain", dr["one_chain"] and dr["edges"] == 2 and dr["end"] == [60, 25, 20], dr)
sw = ok("sweep", path="Route", circle_diameter=2)
check("a spline joined to a line leaves in its direction, so the sweep does not kink", abs(sw["volume_change"] - math.pi * dr["length"]) < 1e-3, sw)
ok("create_3d_sketch", name="Gappy")
dr = ok("draw_3d_shapes", shapes=[{"type": "line", "points": [[0, 0, 50], [30, 0, 50]]}, {"type": "line", "points": [[40, 0, 50], [50, 0, 50]]}])
check("shapes that do not join are not one chain, with a note", not dr["one_chain"] and any("end to end" in n for n in dr["notes"]), dr)
r = call("sweep", path="Gappy", circle_diameter=2)
check("sweep refuses a path that is not one chain", not r["ok"] and "one chain" in r["error"]["message"], r)
ok("create_3d_sketch", name="Loop")
dr = ok("draw_3d_shapes", shapes=[{"type": "polyline", "closed": True, "points": [[0, 0, 100], [40, 0, 100], [40, 40, 120], [0, 40, 120]], "fillet_radius": 5}])
check("a closed polyline is one closed chain", dr["one_chain"] and dr["closed"] and dr["edges"] == 8, dr)
dr = ok("draw_3d_shapes", sketch="Loop", unit="inch", shapes=[{"type": "spline", "closed": True, "points": [[0, 0, 6], [1, 0, 6], [1, 1, 6.5]]}])
check("draw_3d_shapes in inches", dr["unit"] == "in" and dr["shapes"] == 2, dr)
for bad, says in (({"type": "polyline", "points": [[0, 0, 0]]}, "2-200"),
                  ({"type": "line", "points": [[0, 0, 0], [1, 1, 1], [2, 2, 2]]}, "exactly 2"),
                  ({"type": "polyline", "points": [[0, 0, 0], [2, 0, 0], [2, 2, 0]], "fillet_radius": 5}, "too big"),
                  ({"type": "spline", "points": [[0, 0, 0], [0, 0, 0]]}, "the same"),
                  ({"type": "polyline", "closed": True, "points": [[0, 0, 0], [1, 0, 0]]}, "3-200"),
                  ({"type": "arc", "points": []}, "unknown type")):
    r = call("draw_3d_shapes", sketch="Gappy", shapes=[bad])
    check(f"draw_3d_shapes refuses a bad {bad['type']}: {says}", not r["ok"] and says in r["error"]["message"], r)
r = call("draw_3d_shapes", sketch="Nowhere", shapes=[{"type": "line", "points": [[0, 0, 0], [1, 0, 0]]}])
check("an unknown 3D sketch is refused, naming those there are", not r["ok"] and "Route" in r["error"]["message"], r)
ok("close_document", document=pd)

pd = ok("new_document", name="Spring Test")["document"]
ok("create_sketch", plane="XY", name="Spring Circle")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 15}])
hx = ok("helix", pitch=10, revolutions=5)
check("helix from two of pitch, revolutions and height, named from its values", hx["helix"] == "Helix 5 Turns 10mm Pitch"
      and hx["height"] == 50 and hx["radius"] == 15 and hx["axis"] == [0, 0, 1] and hx["start"] == [15, 0, 0]
      and hx["handed"] == "right" and abs(hx["path_length"] - 5 * math.hypot(2 * math.pi * 15, 10)) < 1e-3, hx)
r = call("helix", sketch="Spring Circle", pitch=10, revolutions=5)
check("a sketch already holding a helix is refused", not r["ok"] and "already has the helix" in r["error"]["message"], r)
sw = ok("sweep", path=hx["helix"], circle_diameter=3)
spring = math.pi * 2.25 * 5 * math.hypot(2 * math.pi * 15, 10)
check("a spring: a round wire swept along the helix", abs(sw["volume_change"] - spring) < 1e-3, sw)
dia = next(x for x in ok("list_dimensions", feature="Spring Circle")["dimensions"] if x["kind"] == "diameter")
sd = ok("set_dimensions", changes=[{"name": dia["name"], "value": 40}])
check("the helix follows its circle's diameter, and the spring with it", abs(sd["volume_after"] - math.pi * 2.25 * 5 * math.hypot(2 * math.pi * 20, 10)) < 1e-3, sd)
kinds = {f["name"]: f["type"] for f in ok("list_features")["features"]}
check("the helix shows in the body under its name", kinds.get("Helix 5 Turns 10mm Pitch") == "SubShapeBinder", kinds)
ok("create_sketch", plane="XZ", name="Coil Circle")
ok("draw_shapes", shapes=[{"type": "circle", "x": 100, "y": 20, "radius": 10}])
hx = ok("helix", height=30, revolutions=3, clockwise=True, reverse=True, start_angle=90, taper_angle=5, taper_outward=True, name="Coil Path")
check("a named, left-handed, reversed, tapered helix starting at 90 degrees", hx["helix"] == "Coil Path" and hx["handed"] == "left"
      and hx["pitch"] == 10 and hx["start"] == [100, 0, 30] and hx["center"] == [100, 0, 20] and hx["taper_angle"] == 5, hx)
check("a named helix names its sketch only if it still has FreeCAD's name", any(s["sketch"] == "Coil Circle" for s in ok("check_sketches")["sketches"]))
ok("create_sketch", plane="XY", name="Inch Circle")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 8, "radius": 0.5}], unit="inch")
hi = ok("helix", pitch=0.25, height=1, unit="inch")
check("a helix in inches", abs(hi["height"] - 1) < 1e-9 and abs(hi["pitch"] - 0.25) < 1e-9 and abs(hi["radius"] - 0.5) < 1e-9
      and hi["revolutions"] == 4 and hi["helix"] == "Helix 4 Turns 0.25in Pitch", hi)
for bad, says in ((dict(pitch=1), "two of"), (dict(pitch=1, revolutions=2, height=3), "not all three"),
                  (dict(height=100, pitch=5, taper_angle=10), "narrows"), (dict(pitch=1, revolutions=2, taper_angle=95), "90")):
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 300, "radius": 5}])
    r = call("helix", **bad)
    check(f"helix refuses: {says}", not r["ok"] and says in r["error"]["message"], r)
ok("create_sketch", plane="XY", name="Two Circles")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 400, "radius": 5}, {"type": "circle", "x": 0, "y": 420, "radius": 5}])
r = call("helix", pitch=1, revolutions=2)
check("helix needs a sketch with one circle", not r["ok"] and "one circle" in r["error"]["message"], r)
hpath = os.path.join(tempfile.gettempdir(), "fcmcpnet_spring.FCStd")
ok("save_document", path=hpath)
ok("close_document", document=pd)
o = ok("open_document", path=hpath)
again = {f["name"]: f["type"] for f in ok("list_features", document=o["document"])["features"]}
check("a saved spring opens again with its helix", again.get("Helix 5 Turns 10mm Pitch") == "SubShapeBinder"
      and abs(ok("get_model_summary", document=o["document"])["total_volume"] - math.pi * 2.25 * 5 * math.hypot(2 * math.pi * 20, 10)) < 1e-3, again)
ok("close_document", document=o["document"])
os.remove(hpath)

o = ok("open_document", path=path)
check("the saved file opens again with its names", any(x["name"] == "Vent" for x in ok("list_features", document=o["document"])["features"]))
ok("close_document", document=o["document"])
os.remove(path)

# --- assemblies ---------------------------------------------------------------------------------------------------------------
folder = os.path.join(tempfile.gettempdir(), "fcmcpnet_assembly_test")
os.makedirs(folder, exist_ok=True)
for f in os.listdir(folder):
    os.remove(os.path.join(folder, f))


def save_part(name, shapes, depth):
    d = ok("new_document", name=name)["document"]
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=shapes)
    ok("pad", depth=depth)
    ok("save_document", path=os.path.join(folder, name + ".FCStd"))
    ok("close_document", document=d)
    return os.path.join(folder, name + ".FCStd")


plate = save_part("Plate", [{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 40}, {"type": "circle", "x": 20, "y": 20, "radius": 5}], 10)
pin = save_part("Pin", [{"type": "circle", "x": 0, "y": 0, "radius": 5}], 30)
block = save_part("Block", [{"type": "rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 10}], 10)

a = ok("create_new_assembly", name="Unsaved Assembly")
r = call("insert_component", path=plate)
check("insert_component into an unsaved assembly is refused", not r["ok"] and r["error"]["code"] == "not_saved", r)
ok("close_document", document=a["document"])
apath = os.path.join(folder, "Test Assembly.FCStd")
a = ok("create_new_assembly", name="Test Assembly", path=apath)
check("create_new_assembly saves to its path", a["kind"] == "assembly" and a["saved"] and os.path.isfile(apath), a)
r = call("create_new_assembly", name="Again", path=apath)
check("create_new_assembly will not replace a file", not r["ok"] and r["error"]["code"] == "file_exists", r)
r = call("pad", depth=5)
check("part tools refuse an assembly", not r["ok"], r)

c = ok("insert_component", path=plate)
check("the first component is fixed in place", c["component"] == "Plate-1" and c["fixed"] and c["pose"]["origin"] == [0, 0, 0], c)
c = ok("insert_component", path=pin, x=60, y=10, z=5, rotate_x=10, rotate_y=20, rotate_z=30)
check("a later component floats where it was put", c["component"] == "Pin-1" and not c["fixed"]
      and c["pose"]["origin"] == [60, 10, 5] and c["pose"]["rotation"] == [10, 20, 30], c)
c = ok("insert_component", path=block, x=-30, y=5, z=3, rotate_z=10)
check("an inserted component reports its size", c["component"] == "Block-1" and abs(c["volume"] - 1000) < 1e-6, c)
r = call("insert_component", path=apath)
check("an assembly cannot go into itself", not r["ok"], r)

pf = ok("get_component_faces", component="Plate-1")["faces"]
hole = next(f for f in pf if f["type"] == "cylinder")
top = next(f for f in pf if f["type"] == "plane" and f["normal"] == [0, 0, 1])
side = next(f for f in pf if f["type"] == "plane" and f["normal"] == [-1, 0, 0])
front = next(f for f in pf if f["type"] == "plane" and f["normal"] == [0, -1, 0])
check("get_component_faces: a cylinder's axis, centre and radius", hole["radius"] == 5 and hole["center"][:2] == [20, 20], hole)
pinf = ok("get_component_faces", component="Pin-1", face_type="cylinder")
check("get_component_faces filters by type", pinf["count"] == 1 and pinf["total"] == 3, pinf)

m = ok("add_mate", type="concentric", first={"component": "Plate-1", "face": hole["face"]}, second={"component": "Pin-1", "face": pinf["faces"][0]["face"]})
pin_state = m["placement"][1]
check("concentric: the pin can still slide and turn", m["mate"] == "Concentric1" and pin_state["degrees_of_freedom"] == 2
      and set(pin_state["free"]) == {"slide along Z", "turn about Z"}, m)
pin_bottom = min((f for f in ok("get_component_faces", component="Pin-1", face_type="plane")["faces"]), key=lambda f: f["point"][2])
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "point": top["point"]}, second={"component": "Pin-1", "face": pin_bottom["face"]})
check("coincident by a point on the face: the pin stands on the plate and can only turn", m["placement"][1]["free"] == ["turn about Z"]
      and m["measured"]["distance"] == 0 and m["placement"][1]["pose"]["origin"][2] == 10, m)
undone = ok("undo")
check("undo takes back the last mate", ok("list_components")["components"][1]["degrees_of_freedom"] == 2, undone)
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Pin-1", "face": pin_bottom["face"]})
r = call("add_mate", type="coincident", first={"component": "Plate-1", "face": hole["face"]}, second={"component": "Pin-1", "face": pin_bottom["face"]})
check("coincident needs two flat faces", not r["ok"] and r["error"]["code"] == "wrong_faces", r)

bf = ok("get_component_faces", component="Block-1", face_type="plane")["faces"]
bface = lambda n: min(bf, key=lambda f: sum((a - b) ** 2 for a, b in zip(f["normal"], n)))["face"]
ok("add_mate", type="coincident", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Block-1", "face": bface([0, 0, -1])}, alignment="anti_aligned")
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "face": side["face"]}, second={"component": "Block-1", "face": bface([-1, 0, 0])}, alignment="aligned")
check("coincident, aligned: flush side by side", m["measured"]["alignment"] == "aligned" and m["placement"][1]["free"] == ["slide along Y"], m)
m = ok("add_mate", type="distance", first={"component": "Plate-1", "face": front["face"]}, second={"component": "Block-1", "face": bface([0, -1, 0])}, distance=5, alignment="aligned")
check("distance: the block is fully defined, 5 mm out", m["placement"][1]["definition"] == "fully_defined"
      and m["measured"]["distance"] == 5 and m["placement"][1]["pose"]["origin"] == [0, -5, 10], m)
before = ok("list_components")["components"]
r = call("add_mate", type="distance", first={"component": "Plate-1", "face": front["face"]}, second={"component": "Block-1", "face": bface([0, -1, 0])}, distance=8)
check("a mate that contradicts the others is undone", not r["ok"] and r["error"]["code"] == "mate_conflict"
      and ok("list_components")["components"] == before, r)

e = ok("edit_mate", name="Distance1", distance=0.5, unit="inch")
check("edit_mate in inches", e["distance"] == 0.5 and abs(e["old"]["distance"] - 5 / 25.4) < 1e-9
      and abs(e["placement"][1]["pose"]["origin"][1] + 0.5) < 1e-9, e)
r = call("edit_mate", name="Coincident1", distance=3)
check("edit_mate refuses a distance on a coincident mate", not r["ok"], r)

mv = ok("move_component", component="Block-1", x=100)
check("mates hold a component that is moved", mv["pose"]["origin"][0] == 0 and any("moved it back" in n for n in mv["notes"]), mv)
c = ok("insert_component", path=block, x=5, y=5, z=2)
check("the same part again is Block-2", c["component"] == "Block-2", c)
sv = ok("set_visibility", visible=False, mates=True)
check("mate markers start hidden", sv["kind"] == "assembly" and sv["changed"] == [] and "Joints" in sv["unchanged"]
      and "Concentric1" in sv["unchanged"], sv)
sv = ok("set_visibility", visible=True, mates=True)
check("set_visibility shows the mate markers", "Joints" in sv["changed"] and "Distance1" in sv["changed"], sv)
sv = ok("set_visibility", visible=False, names=["Concentric1", "Block-2"])
check("set_visibility hides a mate and a component by name", sv["changed"] == ["Concentric1", "Block-2"], sv)
sv = ok("set_visibility", visible=False, mates=True)
check("hiding the markers again leaves the one already hidden", "Concentric1" in sv["unchanged"] and "Joints" in sv["changed"], sv)
ok("set_visibility", visible=True, names=["Block-2"])
cf = ok("get_component_faces", component="Block-2")["faces"][2]
ok("sandbox_select", top="Assembly", items=[{"object": "Block-2", "face_at": cf["point"]}])
item = ok("get_selection")["selection"][0]
check("get_selection in an assembly: the component and its face number", item.get("component") == "Block-2"
      and item.get("face", {}).get("face") == cf["face"], (item, cf))
ok("sandbox_select", items=[])
for label, kw, words in (("datum planes in an assembly", dict(visible=False, datum_planes=True), "is an assembly"),
                         ("an unknown component", dict(visible=False, names=["Wing-1"]), "No component or mate named 'Wing-1'")):
    r = call("set_visibility", **kw)
    check(f"set_visibility refuses {label}", not r["ok"] and words in r["error"]["message"], r)
ck = ok("check_assembly")
check("check_assembly: definitions, mates holding, an interference", ck["solver"] == "ok" and ck["component_count"] == 4
      and ck["fully_defined"] == 2 and ck["under_defined"] == 2 and ck["mates_not_holding"] == 0 and len(ck["mates"]) == 5
      and ck["interference_count"] == 1 and ck["interferences"][0]["components"] == ["Plate-1", "Block-2"]
      and abs(ck["interferences"][0]["volume"] - 10 * 10 * 8) < 1e-3, ck)
mv = ok("move_component", component="Block-2", x=60, y=0, z=0, fixed_in_place=True)
check("move_component moves a free component and fixes it", mv["pose"]["origin"] == [60, 0, 0] and mv["fixed"], mv)
check("no interference once it is moved away", ok("check_assembly")["interference_count"] == 0)

r = call("close_document", document="Plate")
check("a part an open assembly uses cannot be closed", not r["ok"] and r["error"]["code"] == "in_use", r)
rm = ok("remove_from_assembly", names=["Pin-1", "Distance1"])
check("remove_from_assembly: a component takes its mates with it", rm["components"] == ["Pin-1"] and rm["mates"] == ["Distance1"]
      and sorted(rm["mates_removed_with_components"]) == ["Coincident1", "Concentric1"] and rm["components_left"] == 3, rm)
r = call("remove_from_assembly", names=["Pin-9"])
check("removing an unknown name removes nothing", not r["ok"] and ok("list_components")["count"] == 3, r)
check("the block can slide again", ok("list_components")["components"][1]["free"] == ["slide along Y"])
check("an assembly has a view", ok("get_view", view="iso")["width"] > 0)
ok("save_document")
ok("close_document")
for d in ok("list_documents"):
    if d["label"] in ("Plate", "Pin", "Block"):
        r = call("close_document", document=d["document"])   # one may have closed with another
        assert r["ok"] or r["error"]["code"] == "no_document", r
o = ok("open_document", path=apath)
re = ok("list_components", document=o["document"])
check("a saved assembly opens with its components and mates", [c["name"] for c in re["components"]] == ["Plate-1", "Block-1", "Block-2"]
      and re["components"][1]["free"] == ["slide along Y"] and o["kind"] == "assembly", re)
ok("close_document", document=o["document"])

# --- mates to a component's origin planes and axes (a swept spring has no usable faces) -------------------------------------
sd = ok("new_document", name="Spring")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 4}])
ok("helix", pitch=6, revolutions=4)
ok("sweep", path="Helix 4 Turns 6mm Pitch", circle_diameter=2)
spring = os.path.join(folder, "Spring.FCStd")
ok("save_document", path=spring)
ok("close_document", document=sd)
spath = os.path.join(folder, "Spring Assembly.FCStd")
ok("create_new_assembly", name="Spring Assembly", path=spath)
ok("insert_component", path=plate)
ok("insert_component", path=spring, x=50, y=-10, z=30, rotate_x=15)
ok("insert_component", path=block, x=-30, y=5, z=3, rotate_z=10)
sf = ok("get_component_faces", component="Spring-1")
check("a swept spring has no faces to mate by", not any(f["type"] in ("plane", "cylinder") and f["area"] > 10 for f in sf["faces"]), sf)
pf = ok("get_component_faces", component="Plate-1")["faces"]
hole = next(f for f in pf if f["type"] == "cylinder")
top = next(f for f in pf if f["type"] == "plane" and f["normal"] == [0, 0, 1])
m = ok("add_mate", type="concentric", first={"component": "Plate-1", "face": hole["face"]}, second={"component": "Spring-1", "axis": "z"},
       lock_rotation=True)
check("concentric: a spring's Z axis on the bore", m["faces"] == [hole["face"], "Z axis"] and m["placement"][1]["free"] == ["slide along Z"], m)
m = ok("add_mate", type="distance", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Spring-1", "plane": "XY"},
       distance=2.1)
check("distance from a face to a spring's XY plane: fully defined", m["placement"][1]["definition"] == "fully_defined"
      and m["measured"]["distance"] == 2.1 and m["placement"][1]["pose"]["origin"] == [20, 20, 12.1], m)
ok("add_mate", type="distance", first={"component": "Plate-1", "plane": "XY"}, second={"component": "Block-1", "plane": "XY"}, distance=10,
   alignment="aligned")
ok("add_mate", type="coincident", first={"component": "Plate-1", "plane": "XZ"}, second={"component": "Block-1", "plane": "XZ"}, alignment="aligned")
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "plane": "YZ"}, second={"component": "Block-1", "plane": "YZ"}, alignment="aligned")
check("three origin planes place a block exactly", m["placement"][1]["definition"] == "fully_defined"
      and m["placement"][1]["pose"]["origin"] == [0, 0, 10] and m["placement"][1]["pose"]["rotation"] == [0, 0, 0], m)
for label, kw, words in (
        ("an axis for a coincident mate", dict(type="coincident", first={"component": "Plate-1", "face": top["face"]},
                                               second={"component": "Spring-1", "axis": "Z"}), "flat faces, origin planes"),
        ("an unknown plane", dict(type="coincident", first={"component": "Plate-1", "face": top["face"]},
                                  second={"component": "Spring-1", "plane": "XX"}), "XY, XZ or YZ"),
        ("a face and a plane together", dict(type="coincident", first={"component": "Plate-1", "face": top["face"], "plane": "XY"},
                                             second={"component": "Spring-1", "plane": "XY"}), "give one of")):
    r = call("add_mate", **kw)
    check(f"add_mate refuses {label}", not r["ok"] and words in r["error"]["message"], r)
ck = ok("check_assembly")
check("check_assembly: origin-plane mates hold, every part placed", ck["fully_defined"] == 3 and ck["mates_not_holding"] == 0
      and ck["interference_count"] == 0 and ck["mates"][0]["faces"] == [hole["face"], "Z axis"]
      and ck["mates"][1]["faces"] == [top["face"], "XY plane"], ck)
ok("save_document")
ok("close_document")
for d in ok("list_documents"):
    if d["label"] in ("Plate", "Spring", "Block"):
        r = call("close_document", document=d["document"])
        assert r["ok"] or r["error"]["code"] == "no_document", r
o = ok("open_document", path=spath)
ck = ok("check_assembly", document=o["document"])
check("origin-plane mates survive saving", ck["fully_defined"] == 3 and ck["mates_not_holding"] == 0
      and ck["mates"][4]["faces"] == ["YZ plane", "YZ plane"], ck)
ok("close_document", document=o["document"])

# --- mates to edges ---------------------------------------------------------------------------------------------------------
ok("create_new_assembly", name="Edge Assembly", path=os.path.join(folder, "Edge Assembly.FCStd"))
ok("insert_component", path=plate)
ok("insert_component", path=pin, x=60, y=10, z=5, rotate_x=10)
ok("insert_component", path=block, x=-30, y=5, z=3, rotate_z=10)
pe = ok("get_component_faces", component="Plate-1", edges=True)
check("get_component_faces lists edges with edges", pe["edge_total"] > 0 and pe["edge_count"] == pe["edge_total"]
      and all("edge" in e and "length" in e for e in pe["edges"]), pe)
rim = next(e for e in pe["edges"] if e["type"] == "circle" and e["center"][2] == 10)
corner = next(e for e in pe["edges"] if e["type"] == "line" and e["direction"] in ([0, 0, 1], [0, 0, -1])
              and e["point"][:2] == [0, 0])
along_x = next(e for e in pe["edges"] if e["type"] == "line" and e["direction"] in ([1, 0, 0], [-1, 0, 0]))
top = next(f for f in pe["faces"] if f["type"] == "plane" and f["normal"] == [0, 0, 1])
qe = ok("get_component_faces", component="Pin-1", edge_type="circle")
check("edge_type filters the edges", qe["edge_count"] == 2 and all(e["type"] == "circle" and e["radius"] == 5 for e in qe["edges"]), qe)
check("edges in inches", abs(ok("get_component_faces", component="Pin-1", edge_type="circle", unit="inch")["edges"][0]["radius"]
                             - 5 / 25.4) < 1e-9)
pin_rim = min(qe["edges"], key=lambda e: e["center"][2])
m = ok("add_mate", type="concentric", first={"component": "Plate-1", "edge": rim["edge"]}, second={"component": "Pin-1", "edge": pin_rim["edge"]})
check("concentric between two circular edges", m["faces"] == [f"edge {rim['edge']}", f"edge {pin_rim['edge']}"]
      and m["placement"][1]["degrees_of_freedom"] == 2, m)
pin_rim = next(e for e in ok("get_component_faces", component="Pin-1", edge_type="circle")["edges"] if e["edge"] == pin_rim["edge"])
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Pin-1", "edge_point": pin_rim["point"]})
check("coincident: a circular edge seated on a face, picked by a point", m["placement"][1]["free"] == ["turn about Z"]
      and m["placement"][1]["pose"]["origin"][2] == 10, m)
be = ok("get_component_faces", component="Block-1", edge_type="line")["edges"]
b_corner = next(e for e in be if e["direction"] in ([0, 0, 1], [0, 0, -1]))
b_along = next(e for e in be if abs(e["direction"][2]) < 1e-6)
bf = ok("get_component_faces", component="Block-1", face_type="plane")["faces"]
b_bottom = min(bf, key=lambda f: f["point"][2])
ok("add_mate", type="concentric", first={"component": "Plate-1", "edge": corner["edge"]}, second={"component": "Block-1", "edge": b_corner["edge"]})
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Block-1", "face": b_bottom["face"]},
       alignment="anti_aligned")
check("a block on a corner edge can still turn about it", m["placement"][1]["free"] == ["turn about Z"], m)
m = ok("add_mate", type="parallel", first={"component": "Plate-1", "edge": along_x["edge"]}, second={"component": "Block-1", "edge": b_along["edge"]})
check("parallel straight edges: the block is fully defined", m["placement"][1]["definition"] == "fully_defined", m)
for label, kw, words in (
        ("a straight edge for a coincident mate", dict(type="coincident", first={"component": "Plate-1", "face": top["face"]},
                                                       second={"component": "Pin-1", "edge": b_corner["edge"]}), "a straight edge"),
        ("an edge number out of range", dict(type="concentric", first={"component": "Plate-1", "edge": 999},
                                            second={"component": "Pin-1", "edge": pin_rim["edge"]}), "edges 1 to")):
    r = call("add_mate", **kw)
    check(f"add_mate refuses {label}", not r["ok"] and words in r["error"]["message"], r)
ck = ok("check_assembly")
check("check_assembly: edge mates hold", ck["mates_not_holding"] == 0 and ck["fully_defined"] == 2 and len(ck["mates"]) == 5
      and ck["mates"][0]["faces"] == [f"edge {rim['edge']}", f"edge {pin_rim['edge']}"], ck)
ok("save_document")
ok("close_document")

# --- subassemblies ----------------------------------------------------------------------------------------------------------
tpath = os.path.join(folder, "Top Assembly.FCStd")
ok("create_new_assembly", name="Top Assembly", path=tpath)
ok("insert_component", path=plate)
c = ok("insert_component", path=spath, z=50, rotate_z=20)
lc = ok("list_components")
sub = lc["components"][1]
check("a saved assembly goes in as a subassembly of its parts", c["kind"] == "subassembly" and c["component"] == "Spring Assembly-1"
      and sub["kind"] == "subassembly" and sub["parts"] == ["Plate-1", "Spring-1", "Block-1"] and not c["fixed"]
      and c["volume"] > 40 * 40 * 10, (c, sub))
sf = ok("get_component_faces", component="Spring Assembly-1", face_type="plane")
check("a subassembly's faces are numbered across its parts, each with its part", sf["kind"] == "subassembly"
      and {f["part"] for f in sf["faces"]} >= {"Plate-1", "Block-1"}, sf)
sub_bottom = min((f for f in sf["faces"] if f["part"] == "Plate-1" and f["normal"][2] < -0.99), key=lambda f: f["point"][2])
top = next(f for f in ok("get_component_faces", component="Plate-1", face_type="plane")["faces"] if f["normal"] == [0, 0, 1])
ok("add_mate", type="coincident", first={"component": "Plate-1", "face": top["face"]}, second={"component": "Spring Assembly-1", "face": sub_bottom["face"]},
   alignment="anti_aligned")
ok("add_mate", type="coincident", first={"component": "Plate-1", "plane": "XZ"}, second={"component": "Spring Assembly-1", "plane": "XZ"}, alignment="aligned")
m = ok("add_mate", type="coincident", first={"component": "Plate-1", "plane": "YZ"}, second={"component": "Spring Assembly-1", "plane": "YZ"}, alignment="aligned")
check("a subassembly mated by a face and its own origin planes is fully defined", m["placement"][1]["definition"] == "fully_defined"
      and m["placement"][1]["pose"]["origin"] == [0, 0, 10] and m["placement"][1]["pose"]["rotation"] == [0, 0, 0], m)
sf = ok("get_component_faces", component="Spring Assembly-1", face_type="plane")
check("the subassembly's parts moved with it", min(f["point"][2] for f in sf["faces"] if f["part"] == "Plate-1") == 10, sf)
ck = ok("check_assembly")
check("check_assembly with a subassembly: placed, mates holding, no interference, every part without material listed",
      ck["fully_defined"] == 2 and ck["mates_not_holding"] == 0 and ck["interference_count"] == 0 and ck["mass_kg"] is None
      and "Spring Assembly-1/Spring-1" in ck["without_material"] and ck["bounding_box"]["max"][2] > 20, ck)
ap = ok("set_appearance", color="red", components=["Plate-1"])
check("set_appearance colours a named component", ap["kind"] == "assembly" and ap["components"] == [
      {"component": "Plate-1", "color": "#D02020", "transparency": 0}], ap)
ap = ok("set_appearance", color="#336699")
sub_ap = next(c for c in ap["components"] if c["component"] == "Spring Assembly-1")
check("set_appearance with no components colours them all, a subassembly's parts too", len(ap["components"]) == 2
      and sub_ap["parts"] == ["Plate-1", "Spring-1", "Block-1"] and sub_ap["color"] == "#336699", ap)
for label, kw, words in (("a body in an assembly", dict(color="red", body="Body"), "is an assembly"),
                         ("an unknown component", dict(color="red", components=["Wheel-1"]), "No component")):
    r = call("set_appearance", **kw)
    check(f"set_appearance refuses {label}", not r["ok"] and words in r["error"]["message"], r)
r = call("close_document", document="Spring Assembly")
check("a subassembly an open assembly uses cannot be closed", not r["ok"] and r["error"]["code"] == "in_use", r)
ok("save_document")
ok("close_document")
for d in ok("list_documents"):
    if d["label"] in ("Plate", "Spring", "Block", "Spring Assembly"):
        r = call("close_document", document=d["document"])
        assert r["ok"] or r["error"]["code"] in ("no_document", "in_use"), r
o = ok("open_document", path=tpath)
ck = ok("check_assembly", document=o["document"])
check("a saved assembly with a subassembly opens with its mates holding", ck["fully_defined"] == 2 and ck["mates_not_holding"] == 0
      and ck["mates"][0]["faces"] == [top["face"], sub_bottom["face"]], ck)
rm = ok("remove_from_assembly", names=["Spring Assembly-1"], document=o["document"])
check("removing a subassembly takes its mates and its parts' links", rm["components"] == ["Spring Assembly-1"]
      and len(rm["mates_removed_with_components"]) == 3 and rm["components_left"] == 1
      and ok("check_assembly", document=o["document"])["component_count"] == 1, rm)
ok("close_document", document=o["document"])
for d in sorted(ok("list_documents"), key=lambda d: d["kind"] != "assembly"):   # assemblies first: they hold the parts
    if d["label"] in ("Spring Assembly", "Plate", "Pin", "Block", "Spring"):
        r = call("close_document", document=d["document"])   # one may have closed with another
        assert r["ok"] or r["error"]["code"] == "no_document", r
for f in os.listdir(folder):
    os.remove(os.path.join(folder, f))
os.rmdir(folder)

# --- sheet metal (needs the SheetMetal workbench) -----------------------------------------------------------------------
BA = lambda r, k, t=2: math.pi / 2 * (r + k * t)   # bend allowance of a 90° bend
smdir = tempfile.mkdtemp(prefix="fcmcpnet_sheet_")
sd = ok("new_document", name="Sheet Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 100, "y2": 50}])
bf = ok("sheet_metal_base_flange", thickness=2, bend_radius=2)
check("base flange from a closed profile: a flat plate, K-factor assumed and said so", bf["profile"] == "closed"
      and abs(bf["volume_after"] - 100 * 50 * 2) < 1e-3 and bf["bends"] == 0 and sorted(bf["flat_size"]) == [50, 100]
      and bf["k_factor"] == 0.5 and any("assumed" in n for n in bf.get("notes", [])), bf)
r = call("sheet_metal_base_flange", thickness=2, bend_radius=2)
check("a second base flange is refused", not r["ok"], r)
ef = ok("sheet_metal_edge_flange", edges=[[50, 50, 2]], length=20)
want = 50 - 4 + BA(2, 0.5) + 20 - 4
check("edge flange, outer virtual sharp, material inside: one bend, flat size by hand", ef["bends"] == 1
      and abs(max(ef["flat_size"]) - 100) < 1e-3 and abs(min(ef["flat_size"]) - want) < 1e-3, (want, ef))
st = ok("sheet_metal_settings", k_factor=0.3)
check("sheet_metal_settings: the K-factor changes the flat size", abs(min(st["after"]["flat_size"]) - (46 + BA(2, 0.3) + 16)) < 1e-3
      and abs(min(st["before"]["flat_size"]) - want) < 1e-3, st)
st = ok("sheet_metal_settings", bend_radius=3)
check("sheet_metal_settings: the flange follows the part's bend radius", abs(min(st["after"]["flat_size"]) - (45 + BA(3, 0.3) + 15)) < 1e-3, st)
geo = ok("get_geometry")
top_edge = max((e for e in geo["edges"] if e["type"] == "Line" and abs(e["length"] - 100) < 1e-6), key=lambda e: e["point"][2])
hm = ok("sheet_metal_hem", edges=[top_edge["point"]], type="closed", length=8)
check("closed hem on the flange's top edge: another bend, and it unfolds", hm["bends"] == 2 and hm["volume_change"] > 0
      and hm["type"] == "closed" and hm["flat_pattern_complete"] and hm["flat_bend_lines"] == 2, hm)
for label, kw, words in (("an open hem with no gap", dict(edges=[top_edge["point"]], type="open", length=5), "needs gap"),
                         ("a teardrop hem at 90 degrees", dict(edges=[top_edge["point"]], type="teardrop", angle=90), "180"),
                         ("a teardrop hem with no radius", dict(edges=[top_edge["point"]], type="teardrop", angle=270), "needs radius"),
                         ("a closed hem with a radius", dict(edges=[top_edge["point"]], type="closed", length=5, radius=1), "no radius"),
                         ("an unknown hem type", dict(edges=[top_edge["point"]], type="crimped", length=5), "closed, open, teardrop or rolled")):
    r = call("sheet_metal_hem", **kw)
    check(f"sheet_metal_hem refuses {label}", not r["ok"] and words in r["error"]["message"], r)
sk = ok("create_sketch_on_face", point=[50, 25, 2])
a, b = sketch_xy(sk["orientation"], [90, 10, 2]), sketch_xy(sk["orientation"], [120, 40, 2])
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}])
tb = ok("sheet_metal_tab")
check("tab: a piece of sheet in the plate's plane", abs(tb["volume_change"] - 20 * 30 * 2) < 1e-3
      and ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]["max"][0] == 120, tb)
st = ok("sheet_metal_settings", thickness=3)
check("sheet_metal_settings: the tab follows the thickness", st["after"]["thickness"] == 3 and "Tab 2mm" in st["features_updated"]
      and abs(ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]["min"][2]) < 1e-6, st)
fp = ok("sheet_metal_flat_pattern", flatten=True)
check("sheet_metal_flat_pattern flattens", fp["state"] == "flat" and fp["bends"] == 2 and fp["thickness"] == 3, fp)
check("...and folds it back", ok("sheet_metal_flat_pattern", flatten=False)["state"] == "folded")
check("sheet metal sizes in inches", abs(ok("sheet_metal_flat_pattern", unit="inch")["thickness"] - 3 / 25.4) < 1e-9)
dxf_path = os.path.join(smdir, "flat.dxf")
ex = ok("export_flat_pattern", filepath=dxf_path)
text = open(dxf_path, encoding="ascii").read()
check("export_flat_pattern: outline and bend lines on their layers", os.path.isfile(dxf_path) and ex["layers"].get("BEND", 0) >= 2
      and ex["layers"]["OUTLINE"] > 4 and "\nBEND\n" in text and "\nOUTLINE\n" in text, ex)
check("the DXF is the flat size", sorted(ex["size_mm"]) == sorted(round(v, 6) for v in ex["flat_size"]), ex)
r = call("export_flat_pattern", filepath=dxf_path)
check("export_flat_pattern will not overwrite", not r["ok"] and r["error"]["code"] == "file_exists", r)
ex = ok("export_flat_pattern", filepath=dxf_path, bend_lines=False, overwrite=True)
check("export_flat_pattern without bend lines", "BEND" not in ex["layers"], ex)
r = call("export_flat_pattern", filepath=os.path.join(smdir, "flat.dwg"))
check("export_flat_pattern refuses DWG", not r["ok"] and "DXF" in r["error"]["message"], r)
ok("close_document", document=sd)

sd = ok("new_document", name="Open Profile")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", constrain=False, shapes=[{"type": "line", "x1": 0, "y1": 30, "x2": 0, "y2": 0}, {"type": "line", "x1": 0, "y1": 0, "x2": 50, "y2": 0}])
r = call("sheet_metal_base_flange", thickness=2, bend_radius=2, k_factor=0.5)
check("an open profile needs depth", not r["ok"] and "depth" in r["error"]["message"], r)
bf = ok("sheet_metal_base_flange", thickness=2, bend_radius=2, k_factor=0.5, depth=40)
check("base flange from an open profile: one bend, 40 deep", bf["profile"] == "open" and bf["bends"] == 1
      and abs(max(bf["flat_size"]) - (28 + 48 + BA(2, 0.5))) < 1e-3 and abs(min(bf["flat_size"]) - 40) < 1e-3, bf)
geo = ok("get_geometry")
free = max((e for e in geo["edges"] if e["type"] == "Line" and abs(e["length"] - 40) < 1e-6), key=lambda e: e["point"][1])
hm = ok("sheet_metal_hem", edges=[free["point"]], type="teardrop", angle=270, radius=2)
check("a teardrop hem: SheetMetal cannot unfold it, and says so", hm["bends"] == 2 and not hm["flat_pattern_complete"]
      and any("incomplete" in n for n in hm.get("notes", [])), hm)
r = call("export_flat_pattern", filepath=os.path.join(smdir, "teardrop.dxf"))
check("export_flat_pattern refuses an incomplete flat pattern", not r["ok"] and r["error"]["code"] == "unfold_incomplete", r)
ok("close_document", document=sd)

sd = ok("new_document", name="Bend Test")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 100, "y2": 50}])
ok("sheet_metal_base_flange", thickness=2, bend_radius=2, k_factor=0.5)
sk = ok("create_sketch_on_face", point=[50, 25, 2], name="Bend Line")
a, b = sketch_xy(sk["orientation"], [30, 0, 2]), sketch_xy(sk["orientation"], [30, 50, 2])
ok("draw_shapes", constrain=False, shapes=[{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}])
r = call("sheet_metal_sketched_bend", fixed_face=[50, 25, 10])
check("sketched bend refuses a fixed_face off the face", not r["ok"] and "fixed_face" in r["error"]["message"], r)
sb = ok("sheet_metal_sketched_bend", fixed_face=[80, 25, 2])
bb = ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]
check("sketched bend: the side with fixed_face stays put", sb["bends"] == 1 and bb["max"][0] == 100 and bb["max"][2] > 25, (sb, bb))
ok("undo")
sb = ok("sheet_metal_sketched_bend", fixed_face=[10, 25, 2], sketch="Bend Line")
bb = ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]
check("...or the other side", bb["min"][0] == 0 and bb["max"][0] < 40 and bb["max"][2] > 60, bb)
ok("close_document", document=sd)

# --- shell ----------------------------------------------------------------------------------------------------------
for label, kw, want in (("inward, top face open", dict(faces=[[20, 15, 20]]), 24000 - 36 * 26 * 18),
                        ("outward, top face open", dict(faces=[[20, 15, 20]], outward=True), 44 * 34 * 22 - 24000),
                        ("closed, inward", dict(), 24000 - 36 * 26 * 16),
                        ("closed, outward", dict(outward=True), 44 * 34 * 24 - 24000)):
    sd = ok("new_document", name="Shell Test")["document"]
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 30}])
    ok("pad", depth=20)
    sh = ok("shell", thickness=2, **kw)
    check(f"shell {label}: the walls' volume by hand", abs(sh["volume_after"] - want) < 1e-3 and sh["closed"] == (not kw.get("faces")), (want, sh))
    ok("close_document", document=sd)
sd = ok("new_document", name="Shell Errors")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 30}])
ok("pad", depth=20)
r = call("shell", thickness=20, faces=[[20, 15, 20]])
check("shell refuses walls too thick to fit, and leaves the part as it was", not r["ok"] and abs(ok("get_model_summary")["total_volume"] - 24000) < 1e-6, r)
r = call("shell", thickness=2, faces=[[20, 15, 20], [20, 15, 20]])
check("shell refuses the same face twice", not r["ok"] and "same face" in r["error"]["message"], r)
check("shell in inches", abs(ok("shell", thickness=0.1, faces=[[20 / 25.4, 15 / 25.4, 20 / 25.4]], unit="inch")["thickness"] - 0.1) < 1e-9)
ok("close_document", document=sd)

# --- threads -----------------------------------------------------------------------------------------------------------
def groove_volume(P, r_face, r_root, w_root, L):
    """Pappus estimate of a 60° thread groove's volume inside the material, over L (plus one pitch for the run-out)."""
    h = abs(r_face - r_root)
    w_face = w_root + 2 * h * math.tan(math.radians(30))
    area = h * (w_face + w_root) / 2
    rbar = r_root + (r_face - r_root) * (w_root + 2 * w_face) / (3 * (w_root + w_face))
    return area * 2 * math.pi * rbar * L / P


def shaft(d, length=30):
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": d / 2}])
    return ok("pad", depth=length)


H8 = math.sqrt(3) / 2 * 1.25
sd = ok("new_document", name="Thread Shaft")["document"]
shaft(8)
r = call("thread", face=[4, 0, 25], size="M10")
check("thread refuses a size that does not suit the shaft", not r["ok"] and "major diameter" in r["error"]["message"], r)
r = call("thread", face=[4, 0, 25], size="M8", length=40)
check("thread refuses a length beyond the face", not r["ok"] and "longer than the face" in r["error"]["message"], r)
r = call("thread", face=[0, 0, 30], size="M8")
check("thread refuses a flat face", not r["ok"] and "cylindrical" in r["error"]["message"], r)
r = call("thread", face=[4, 0, 25], size="M8 fine")
check("thread refuses a size it cannot read", not r["ok"] and "not a thread size" in r["error"]["message"], r)
th = ok("thread", face=[4, 0, 25], size="M8", length=20)
est = groove_volume(1.25, 4, 4 - 5 / 8 * H8, 1.25 / 4, 20)
check("external M8 thread, 20 long: right size, pitch and volume", th["kind"] == "external" and th["size"] == "M8x1.25"
      and th["pitch"] == 1.25 and th["length"] == 20 and th["hand"] == "right" and 0.95 * est < -th["volume_change"] < 1.1 * est, (est, th))
check("...its profile sketch is fully defined", th["sketch_definition"] == "fully_defined" and not th.get("notes"), th)
geo = ok("get_geometry", include_faces=False, include_edges=False)["bounding_box"]
check("...it keeps the shaft's size", abs(geo["max"][2] - 30) < 1e-6 and abs(geo["min"][2]) < 1e-6)
summary = ok("get_model_summary")
check("...and the part is one valid solid", len(summary["bodies"]) == 1, summary)
ok("close_document", document=sd)

sd = ok("new_document", name="Thread Bottom")["document"]
shaft(8)
a = ok("thread", face=[4, 0, 5], size="M8x1", length=10, left_handed=True)
check("a fine, left-hand thread from the other end", a["size"] == "M8x1" and a["pitch"] == 1 and a["hand"] == "left" and a["volume_change"] < 0, a)
geo = ok("get_geometry")
grooved = [f for f in geo["faces"] if f["type"] not in ("Plane", "Cylinder")]
check("...cut near the bottom end, not the top", grooved and all(f["point"][2] < 12 for f in grooved), grooved)
ok("close_document", document=sd)

sd = ok("new_document", name="Thread Inch")["document"]
shaft(6.35)
a = ok("thread", face=[3.175, 0, 20], size="1/4-20")
check("a Unified inch thread over the whole face", a["size"] == "1/4-20" and abs(a["pitch"] - 1.27) < 1e-9 and a["length"] == 30 and a["volume_change"] < 0, a)
r = call("thread", face=[3.175, 0, 20], size="#10-24")
check("thread refuses #10-24 on a 1/4 inch shaft", not r["ok"], r)
ok("close_document", document=sd)

sd = ok("new_document", name="Thread Hole")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 20, "y2": 20}])
ok("pad", depth=15)
ok("hole", positions=[[10, 10, 15]], type="tapped", size="M8", through_all=True)
r = call("thread", face=[13.4, 10, 14], size="M10")
check("thread refuses a size that does not suit the hole", not r["ok"] and "tap drill" in r["error"]["message"], r)
th = ok("thread", face=[13.4, 10, 14], size="M8", length=10)
est = groove_volume(1.25, 3.4, 4, 1.25 / 8, 10)
check("internal M8 thread in a tapped hole, 10 deep", th["sketch_definition"] == "fully_defined" and th["kind"] == "internal" and th["length"] == 10 and 0.9 * est < -th["volume_change"] < 1.4 * est, (est, th))
geo = ok("get_geometry")
grooved = [f for f in geo["faces"] if f["type"] not in ("Plane", "Cylinder")]
check("...from the top of the hole down", grooved and all(f["point"][2] > 3 for f in grooved), grooved)
ok("close_document", document=sd)

sd = ok("new_document", name="Thread Fillet")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 20, "y2": 20}])
ok("pad", depth=10)
ok("fillet", edges=[[20, 20, 5]], radius=4)
fil = next(f for f in ok("get_geometry")["faces"] if f["type"] == "Cylinder")
r = call("thread", face=fil["point"], size="M8")
check("thread refuses part of a cylinder (a fillet)", not r["ok"] and "only part of a cylinder" in r["error"]["message"], r)
ok("close_document", document=sd)

sd = ok("new_document", name="Not Sheet")["document"]
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 10, "y2": 10}])
ok("pad", depth=5)
r = call("sheet_metal_edge_flange", edges=[[5, 10, 5]], length=10)
check("sheet metal tools refuse a part that is not sheet metal", not r["ok"] and r["error"]["code"] == "not_sheet_metal", r)
ok("close_document", document=sd)
__import__("shutil").rmtree(smdir, ignore_errors=True)

print(f"\n{'All checks passed' if not failures else f'{len(failures)} failed: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
