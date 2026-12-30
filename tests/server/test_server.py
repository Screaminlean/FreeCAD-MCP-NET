# SPDX-License-Identifier: MPL-2.0
"""End-to-end test of the FreeCAD-MCP-NET server over MCP (stdio), against the sandbox FreeCAD from
tests/addon/start_sandbox.py (port 9891, its token).

Usage: python test_server.py PATH-TO-FreeCAD-MCP-NET.exe
Lists the tools, then builds a part with them as Claude would. Exits 0 when every check passes.
"""
import base64
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

exe = sys.argv[1]
failures = []
proc = subprocess.Popen([exe, "--port", "9891", "--token", "sandbox-test-token"], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
next_id = 0


def rpc(method, params=None):
    global next_id
    next_id += 1
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": next_id, "method": method, "params": params or {}}) + "\n")
    proc.stdin.flush()
    while True:
        msg = json.loads(proc.stdout.readline())
        if msg.get("id") == next_id:
            if "error" in msg:
                raise AssertionError(f"{method}: {msg['error']}")
            return msg["result"]


def tool(_tool, **args):
    r = rpc("tools/call", {"name": _tool, "arguments": args})
    return r.get("isError", False), r["content"]


def ok(_tool, **args):
    err, content = tool(_tool, **args)
    text = content[0]["text"]
    if err:
        raise AssertionError(f"{_tool} failed: {text}")
    details = json.loads(text.split("\nDetails: ", 1)[1]) if "\nDetails: " in text else None
    return text, details


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if not cond and detail else ""))
    if not cond:
        failures.append(label)


init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
proc.stdin.flush()
check("server sends its instructions", "draw_shapes" in init.get("instructions", ""))
names = sorted(t["name"] for t in rpc("tools/list")["tools"])
print("tools:", ", ".join(names))
expected = {"get_freecad_info", "create_new_part", "open_document", "save_document", "close_document", "list_open_documents",
            "set_active_document", "create_sketch", "create_sketch_on_face", "draw_shapes", "check_sketches", "extrude_sketch",
            "cut_extrude", "fillet_edges", "chamfer_edges", "list_features", "rename_feature", "undo", "get_geometry", "get_selection",
            "get_model_summary", "get_view", "export_model", "read_pdf",
            "get_feature_parameters", "edit_extrude", "edit_fillet_edges", "suppress_features", "revolve_sketch", "hole_wizard",
            "linear_pattern", "circular_pattern", "mirror_features",
            "list_materials", "set_material", "set_appearance", "set_visibility", "create_plane",
            "create_checkpoint", "list_checkpoints", "rollback_to_checkpoint", "delete_checkpoint",
            "sweep", "loft", "create_3d_sketch", "draw_3d_shapes", "helix", "set_units", "get_document_info", "edit_sketch", "list_dimensions", "set_dimensions", "read_dxf", "dxf_to_sketch", "export_dxf",
            "create_new_assembly", "insert_component", "move_component", "list_components", "get_component_faces", "add_mate", "edit_mate", "remove_from_assembly", "check_assembly",
            "sheet_metal_base_flange", "sheet_metal_edge_flange", "sheet_metal_hem", "sheet_metal_tab", "sheet_metal_sketched_bend", "sheet_metal_flat_pattern", "sheet_metal_settings", "export_flat_pattern",
            "shell", "thread"}
check("all 74 tools are listed", set(names) == expected, set(names) ^ expected)
check("the modelling prompt is listed", any(p["name"] == "modeling_strategy" for p in rpc("prompts/list")["prompts"]))

def no_token_server(token_text):
    """Starts another server with no --token, its settings folder a fresh one holding the add-on's token file."""
    home = tempfile.mkdtemp(prefix="fcmcpnet-home-")
    folder = os.path.join(home, "FreeCAD-MCP-NET")
    os.makedirs(folder)
    if token_text is not None:
        with open(os.path.join(folder, "token-9891"), "w", encoding="utf-8") as f:
            f.write(token_text)
    env = dict(os.environ, APPDATA=home, XDG_CONFIG_HOME=home)
    env.pop("FREECAD_MCP_NET_TOKEN", None)
    p = subprocess.Popen([exe, "--port", "9891"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                            "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_freecad_info", "arguments": {}}}]
    for m in msgs:
        p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()
    while True:
        msg = json.loads(p.stdout.readline())
        if msg.get("id") == 2:
            p.kill()
            p.wait()
            shutil.rmtree(home, ignore_errors=True)
            return msg["result"]["content"][0]["text"]


text = no_token_server("sandbox-test-token\n")
check("with no --token the server reads the add-on's token file", text.startswith("[SUCCESS] Connected"), text)
text = no_token_server("stale-token")
check("a stale token file is explained", "token file" in text and "Stop and start" in text, text)

text, info = ok("get_freecad_info")
check("get_freecad_info reports FreeCAD's memory", info["freecad_process"]["memory_mb"] > 50 and " GB of " in text, text)
check("connects to FreeCAD", text.startswith("[SUCCESS] Connected to FreeCAD 26.3"), text)
import re
_version = re.search(r"<version>\s*([^<\s]+)\s*</version>", open(os.path.join(os.path.dirname(__file__), "..", "..", "package.xml"), encoding="utf-8").read()).group(1)
check("the add-on and the server both have package.xml's version", info["addon"] == info["server"] == _version
      and info["versions_match"] and "WARNING" not in text, (info["addon"], info["server"], _version))
ok("create_new_part", name="Bracket")
_, sk = ok("create_sketch", plane="XY", name="Base Profile")
_, d = ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 60, "y2": 30}])
check("draw_shapes: fully defined", d["definition"] == "fully_defined", d)
text, p = ok("extrude_sketch", depth=8, name="Plate")
check("extrude_sketch takes the name and reports volume", p["feature"] == "Plate" and abs(p["volume_after"] - 14400) < 1e-6, p)
check("an explicitly named sketch keeps its name", p["sketch"] == "Base Profile", p)
_, sk = ok("create_sketch_on_face", point=[30, 15, 8])
o, xa, ya = sk["orientation"]["origin"], sk["orientation"]["x_axis"], sk["orientation"]["y_axis"]
def to_sketch(w):
    v = [w[i] - o[i] for i in range(3)]
    return sum(v[i] * xa[i] for i in range(3)), sum(v[i] * ya[i] for i in range(3))
holes = []
for wx, wy in ((10, 15), (50, 15)):
    x, y = to_sketch([wx, wy, 8])
    holes.append({"type": "circle", "x": x, "y": y, "radius": 2.5})
ok("draw_shapes", shapes=holes)
text, c = ok("cut_extrude", through_all=True, name="Mounting Holes")
check("cut_extrude names the feature and its sketch", c["feature"] == "Mounting Holes" and c["sketch"] == "Mounting Holes Sketch", c)
check("cut removed two holes", abs(c["volume_change"] + 2 * math.pi * 2.5 ** 2 * 8) < 1e-3, c)
err, content = tool("cut_extrude", depth=5)
check("a cut with no unused sketch is an MCP error", err and "No unused sketch" in content[0]["text"], content)
text, e = ok("edit_extrude", feature="Plate", depth=10)
check("edit_extrude over MCP keeps a given name", e["feature"] == "Plate" and abs(e["volume_after"] - (18000 - 2 * math.pi * 6.25 * 10)) < 1e-3, e)
_, fp = ok("get_feature_parameters", feature="Mounting Holes")
check("get_feature_parameters over MCP", fp["end_condition"] == "through_all", fp)
text, s = ok("suppress_features", features=["Mounting Holes"])
check("suppress_features over MCP", text.startswith("[SUCCESS] Suppressed Mounting Holes") and abs(s["volume_after"] - 18000) < 1e-6, text)
ok("suppress_features", features=["Mounting Holes"], suppress=False)
text, ld = ok("list_dimensions", feature="Base Profile")
width = next(d["name"] for d in ld["dimensions"] if d["kind"] == "horizontal" and d["value"] == 60)
check("list_dimensions over MCP", f"{width} = 60 mm" in text, text)
text, sd = ok("set_dimensions", changes=[{"name": width, "value": 70}])
check("set_dimensions over MCP", "60 -> 70 mm" in text and abs(sd["volume_after"] - (21000 - 2 * math.pi * 6.25 * 10)) < 1e-3, text)
text, es = ok("edit_sketch", sketch="Base Profile")
check("edit_sketch over MCP", "4 shape(s), 2 dimension(s), fully defined; used by Plate" in text, text)
ok("set_dimensions", changes=[{"name": width, "value": 60}])
ok("edit_extrude", feature="Plate", depth=8)   # back to 8 mm: the fillet below picks the edges at z = 8
_, g = ok("get_geometry", include_faces=False)
top = [e["point"] for e in g["edges"] if e["type"] == "Line" and e["start"][2] == 8 and e["end"][2] == 8 and e["length"] == 60]
text, f = ok("fillet_edges", edges=top, radius=1)
check("fillet_edges on the two long top edges", f["feature"] == "Fillet R1mm" and f["edges"] == 2, f)
_, s = ok("check_sketches")
check("check_sketches: all fully defined", s["not_fully_defined"] == [], s)
text, summ = ok("get_model_summary")
check("get_model_summary", "Every sketch is fully defined" in text and summ["bodies"][0]["valid"], text)
err, content = tool("get_view", view="iso", width=400, height=300)
img = next((c for c in content if c["type"] == "image"), None)
check("get_view returns a PNG image", not err and img and base64.b64decode(img["data"])[:4] == b"\x89PNG", content[0])
out = os.path.join(tempfile.gettempdir(), "fcmcpnet_server_test.step")
if os.path.exists(out):
    os.remove(out)
text, e = ok("export_model", filepath=out)
check("export_model STEP reads back one solid", e["read_back"]["solids"] == 1, e)
os.remove(out)
text, u = ok("undo")
check("undo takes back the fillet", u["undone"] == "fillet", u)
ok("close_document")
ok("create_new_part", name="Bushing")
ok("create_sketch", plane="XZ")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 4, "y1": 0, "x2": 8, "y2": 12},
                          {"type": "centerline", "x1": 0, "y1": 0, "x2": 0, "y2": 12}])
text, rv = ok("revolve_sketch", name="Bushing Body")
check("revolve_sketch over MCP", rv["feature"] == "Bushing Body" and rv["sketch"] == "Bushing Body Sketch"
      and abs(rv["volume_after"] - math.pi * 48 * 12) < 1e-3, text)
_, g = ok("get_geometry", include_edges=False)
top = next(f for f in g["faces"] if f["type"] == "Plane" and f["normal"] == [0, 0, 1])
text, hw = ok("hole_wizard", positions=[top["point"]], type="tapped", size="M3", depth=6)
check("hole_wizard over MCP", hw["feature"] == "M3 Tapped Hole" and hw["diameter"] == 2.5 and hw["volume_change"] < 0, text)
text, cp = ok("circular_pattern", features=["M3 Tapped Hole"], axis="Z", count=3)
check("circular_pattern over MCP", cp["feature"] == "Circular Pattern 3 over 360°" and abs(cp["volume_change"] - 2 * hw["volume_change"]) < 1e-3
      and "120° apart" in text, text)
plane = "Right" if abs(top["point"][0]) > 1e-6 else "Front"   # a plane the hole is not on
text, mi = ok("mirror_features", features=["M3 Tapped Hole"], plane=plane)
check("mirror_features over MCP", mi["feature"] == "Mirror of M3 Tapped Hole" and mi["volume_change"] < 0, text)
err, content = tool("linear_pattern", features=["M3 Tapped Hole"], direction="X", count=2, spacing=100)
check("a linear_pattern off the part is an MCP error", err and "changed nothing" in content[0]["text"], content)
text, _ = ok("get_model_summary")
check("get_model_summary says when there is no material", "no material on Body" in text, text)
text, lm = ok("list_materials", filter="Steel-Generic")
check("list_materials over MCP", any(m["name"] == "Steel-Generic" for m in lm["materials"]) and "material(s) found" in text, text)
text, cp = ok("create_checkpoint", name="before-cap")
check("create_checkpoint over MCP", text.startswith("[SUCCESS] Checkpoint 'before-cap' saved"), text)
text, pl = ok("create_plane", method="offset", reference="Top", distance=20, name="Cap Plane")
check("create_plane over MCP", pl["plane"] == "Cap Plane" and 'create_sketch(plane="Cap Plane")' in text and pl["point_on_plane"][2] == 20, text)
_, sk = ok("create_sketch", plane="Cap Plane")
check("create_sketch on it over MCP", sk["plane"] == "Cap Plane" and sk["orientation"]["origin"][2] == 20, sk)
text, lc = ok("list_checkpoints")
check("list_checkpoints over MCP", lc["checkpoints"][0]["steps_since"] == 2, text)
text, rb = ok("rollback_to_checkpoint", name="before-cap")
check("rollback_to_checkpoint over MCP", "undid 2 step(s) (create_sketch, create_plane)" in text and rb["matches_checkpoint"], text)
text, _ = ok("delete_checkpoint", name="before-cap")
check("delete_checkpoint over MCP", text == "[SUCCESS] Checkpoint 'before-cap' deleted." or text.startswith("[SUCCESS] Checkpoint 'before-cap' deleted."), text)
ok("create_sketch", plane="XZ", name="Handle Track")
ok("draw_shapes", shapes=[{"type": "line", "x1": 6, "y1": 12, "x2": 6, "y2": 30}])
text, swp = ok("sweep", path="Handle Track", circle_diameter=3)
check("sweep over MCP", swp["feature"] == "Sweep Ø3mm" and abs(swp["volume_change"] - math.pi * 2.25 * 18) < 1e-3 and "18 mm long" in text, text)
ok("create_plane", method="offset", reference="Top", distance=30, name="Knob Base")
ok("create_plane", method="offset", reference="Top", distance=34, name="Knob Top")
ok("create_sketch", plane="Knob Base")
ok("draw_shapes", shapes=[{"type": "circle", "x": 6, "y": 0, "radius": 3}])
ok("create_sketch", plane="Knob Top")
ok("draw_shapes", shapes=[{"type": "circle", "x": 6, "y": 0, "radius": 1}])
names_now = [f["name"] for f in ok("list_features")[1]["features"] if f["type"] == "SketchObject"]
text, lo = ok("loft", profiles=names_now[-2:], name="Knob")
check("loft over MCP", lo["feature"] == "Knob" and lo["volume_change"] > 0 and text.startswith("[SUCCESS] Lofted 'Knob'"), text)
text, sm = ok("set_material", material="Steel-Generic")
text2, summ = ok("get_model_summary")
check("set_material over MCP, and the mass in get_model_summary", sm["density_kg_m3"] == 7900 and summ["total_mass_kg"] > 0
      and abs(summ["total_mass_kg"] - summ["total_volume"] * 7.9e-6) < 1e-6 and ", mass " in text2 and " kg." in text2, (text, text2))
text, ap = ok("set_appearance", color="steel", transparency=25)
check("set_appearance over MCP", ap["color"] == "#8C96A0" and text.startswith("[SUCCESS] Colour set to #8C96A0 on 1 body(s), 25% transparent: Body."), text)
text, sv = ok("set_visibility", visible=False, names=["Knob"])
check("set_visibility over MCP", sv["changed"] == ["Knob"] and text.startswith("[SUCCESS] Hidden 1 object(s): Knob."), text)
text, sv = ok("set_visibility", visible=False, names=["Knob"])
check("set_visibility over MCP, nothing to change", sv["changed"] == [] and text.startswith("[SUCCESS] Nothing changed: already hidden."), text)
text, gs = ok("get_selection")
check("get_selection over MCP, nothing selected", gs["count"] == 0 and "ask the user to click" in text, text)
ok("close_document")

# 3D sketches and helixes
ok("create_new_part", name="Spring")
ok("create_sketch", plane="XY", name="Coil")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 10}])
text, hx = ok("helix", pitch=6, revolutions=4)
check("helix over MCP", hx["helix"] == "Helix 4 Turns 6mm Pitch" and hx["height"] == 24 and hx["axis"] == [0, 0, 1]
      and "right-handed" in text, text)
text, sw = ok("sweep", path=hx["helix"], circle_diameter=2)
check("sweep along a helix over MCP", abs(sw["volume_change"] - math.pi * 4 * math.hypot(2 * math.pi * 10, 6)) < 0.5, text)
ok("close_document")
ok("create_new_part", name="Pipe")
text, s3 = ok("create_3d_sketch", name="Pipe Route")
check("create_3d_sketch over MCP", s3["sketch"] == "Pipe Route" and "draw_3d_shapes" in text, text)
text, d3 = ok("draw_3d_shapes", shapes=[{"type": "polyline", "points": [[10, 0, 0], [10, -20, 0], [30, -20, 15]], "fillet_radius": 4}])
check("draw_3d_shapes over MCP", d3["one_chain"] and d3["edges"] == 3 and "one chain" in text, text)
text, sp = ok("sweep", path="Pipe Route", circle_diameter=2)
check("sweep along a 3D sketch over MCP", abs(sp["volume_change"] - math.pi * d3["length"]) < 1e-3, text)
ok("close_document")

# units: the session's unit, and a tool's own unit
text, u = ok("set_units", unit="inches")
check("set_units", u == {"unit": "inch", "symbol": "in"} and "inch" in text, text)
ok("create_new_part", name="Inch Block")
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 2, "y2": 1}])
text, p = ok("extrude_sketch", depth=0.5)
check("the session's unit reaches the add-on", p["feature"] == "Pad 0.5in" and abs(p["volume_change"] - 1) < 1e-9 and "in³" in text, text)
text, sm = ok("get_model_summary", unit="mm")
dtext, di = ok("get_document_info")
check("get_document_info over MCP", di["session_unit"] == "inch" and di["unit"] == "in" and abs(di["total_volume"] - 1) < 1e-9
      and "not saved yet" in dtext and "Session unit: inch" in dtext and "Body (no material)" in dtext, dtext)
check("a tool's own unit overrides it", abs(sm["total_volume"] - 25.4 ** 3) < 1e-3 and "mm³" in text, text)
err, content = tool("set_units", unit="furlong")
check("set_units refuses an unknown unit", err and "Unknown unit 'furlong'" in content[0]["text"], content)
text, u = ok("set_units", unit="mm")
text, sm = ok("get_model_summary")
check("back to mm", abs(sm["total_volume"] - 25.4 ** 3) < 1e-3 and sm["unit"] == "mm", text)
ok("close_document")

# DXF: read a drawing, draw it into a sketch fully defined, export a face and read it back
def dxf(entities, insunits=4):
    rows = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1015", "9", "$INSUNITS", "70", str(insunits), "0", "ENDSEC",
            "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER"]
    for layer in ("0", "HOLES", "NOTES"):
        rows += ["0", "LAYER", "2", layer, "70", "0"]
    rows += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for e in entities:
        rows += e
    rows += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(rows) + "\n"


def line(x1, y1, x2, y2, layer="0"):
    return ["0", "LINE", "8", layer, "10", str(x1), "20", str(y1), "11", str(x2), "21", str(y2)]


def arc(cx, cy, r, a0, a1, layer="0"):
    return ["0", "ARC", "8", layer, "10", str(cx), "20", str(cy), "40", str(r), "50", str(a0), "51", str(a1)]


tmp = tempfile.mkdtemp(prefix="fcmcpnet-dxf-")
plate_dxf = os.path.join(tmp, "plate.dxf")
bulge = math.tan(math.radians(90) / 4)   # a quarter turn counter-clockwise
with open(plate_dxf, "w") as f:
    f.write(dxf([
        # a 100 x 60 plate, its lower-right corner rounded R10, as one closed polyline
        ["0", "LWPOLYLINE", "8", "0", "90", "5", "70", "1", "10", "0", "20", "0", "10", "90", "20", "0", "42", repr(bulge),
         "10", "100", "20", "10", "10", "100", "20", "60", "10", "0", "20", "60"],
        ["0", "CIRCLE", "8", "HOLES", "10", "20", "20", "20", "40", "5"],
        line(50, 36, 70, 36), arc(70, 40, 4, -90, 90), line(70, 44, 50, 44), arc(50, 40, 4, 90, 270),   # a slot
        ["0", "SPLINE", "8", "NOTES"], ["0", "TEXT", "8", "NOTES", "10", "5", "20", "5", "40", "3", "1", "PLATE"],
    ]))
corner = 100 - 25 * math.pi
plate_area = 6000 - corner - 25 * math.pi - (160 + 16 * math.pi)
text, rd = ok("read_dxf", path=plate_dxf)
check("read_dxf: size, units, layers and contours", rd["size"] == [100, 60] and rd["dxf_units"] == "millimetres"
      and set(rd["layers"]) == {"0", "HOLES", "NOTES"} and len(rd["contours"]) == 3 and all(c["closed"] for c in rd["contours"])
      and rd["not_read"] == {"SPLINE": 1, "TEXT": 1}, rd)
check("read_dxf says what it did not read", "Not read: 1 SPLINE, 1 TEXT" in text and "100 x 60 mm" in text, text)
_, rdi = ok("read_dxf", path=plate_dxf, unit="inch")
check("read_dxf in inches", abs(rdi["size"][0] - 100 / 25.4) < 1e-6 and rdi["unit"] == "in", rdi)
err, content = tool("read_dxf", path=os.path.join(tmp, "plate.dwg"))
check("read_dxf explains DWG", err and "DWG" in content[0]["text"], content)

ok("create_new_part", name="DXF Plate")
ok("create_sketch", plane="XY", name="Plate Outline")
text, ds = ok("dxf_to_sketch", path=plate_dxf)
check("dxf_to_sketch: fully defined, in one call", ds["definition"] == "fully_defined" and ds["drawn"]["circles"] == 1
      and ds["drawn"]["other_closed_outlines"] == 2 and ds["sketch"] == "Plate Outline" and "fully defined" in text, text)
check("dxf_to_sketch lists what it could not draw", any("SPLINE" in n for n in ds["notes"]), ds)
_, p = ok("extrude_sketch", depth=5)
check("the DXF plate pads to the right volume (rounded corner, hole, slot)", abs(p["volume_after"] - 5 * plate_area) < 1e-3, p)

out_dxf = os.path.join(tmp, "top.dxf")
text, ex = ok("export_dxf", path=out_dxf, point=[50, 30, 5])
check("export_dxf a face: three outlines, the plate's size, read back", ex["read_back"]["closed_contours"] == 3
      and ex["read_back"]["open_contours"] == 0 and ex["read_back"]["size_mm"] == [100, 60] and ex["read_back"]["dxf_units"] == "millimetres"
      and ex["entity_counts"].get("CIRCLE") == 1, ex)
err, content = tool("export_dxf", path=out_dxf)
check("export_dxf will not replace a file", err and "already exists" in content[0]["text"], content)
_, ex2 = ok("export_dxf", path=os.path.join(tmp, "largest.dxf"))
check("export_dxf picks the largest flat face by default", ex2["read_back"]["size_mm"] == [100, 60], ex2)
_, ex3 = ok("export_dxf", path=os.path.join(tmp, "sketch.dxf"), sketch="Plate Outline")
check("export_dxf a sketch", ex3["read_back"]["closed_contours"] == 3 and ex3["exported"] == "sketch Plate Outline", ex3)
err, content = tool("export_dxf", path=os.path.join(tmp, "side.dxf"), point=[100, 30, 2.5])
check("export_dxf a side face works too", not err, content)
ok("close_document")

ok("create_new_part", name="DXF Round Trip")
ok("create_sketch", plane="XY")
_, ds = ok("dxf_to_sketch", path=out_dxf)
_, p = ok("extrude_sketch", depth=5)
check("an exported face imports back to the same part", ds["definition"] == "fully_defined" and abs(p["volume_after"] - 5 * plate_area) < 1e-3, p)
ok("close_document")

ok("create_new_part", name="DXF Layers")
ok("create_sketch", plane="XY")
_, ds = ok("dxf_to_sketch", path=plate_dxf, layers=["0"], origin="center")
_, p = ok("extrude_sketch", depth=5)
check("dxf_to_sketch with layers leaves the others out", "circles" not in ds["drawn"] and abs(p["volume_after"] - 5 * (plate_area + 25 * math.pi)) < 1e-3, p)
_, bb = ok("get_model_summary")
check("origin=center centres the drawing", bb["bodies"][0]["bounding_box"]["min"][:2] == [-50, -30], bb["bodies"][0])
err, content = tool("dxf_to_sketch", path=plate_dxf, layers=["NOPE"])
check("dxf_to_sketch names the layers when one is missing", err and "HOLES" in content[0]["text"], content)
ok("close_document")

inch_dxf = os.path.join(tmp, "inch.dxf")
with open(inch_dxf, "w") as f:
    f.write(dxf([["0", "LWPOLYLINE", "8", "0", "90", "4", "70", "1", "10", "0", "20", "0", "10", "2", "20", "0", "10", "2", "20", "1", "10", "0", "20", "1"]], insunits=1))
ok("create_new_part", name="DXF Inch")
ok("create_sketch", plane="XY")
text, ds = ok("dxf_to_sketch", path=inch_dxf)
_, p = ok("extrude_sketch", depth=10)
check("an inch DXF is converted (a rectangle, 50.8 x 25.4 mm)", ds["drawn"] == {"rectangles": 1} and abs(p["volume_after"] - 50.8 * 25.4 * 10) < 1e-6, (ds, p))
ok("close_document")

# --- an assembly: a pin in a plate, fully defined ------------------------------------------------------------------------------
for name, shapes, depth in [("MCP Plate", [{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 40}, {"type": "circle", "x": 20, "y": 20, "radius": 4}], 10),
                            ("MCP Pin", [{"type": "circle", "x": 0, "y": 0, "radius": 4}], 25)]:
    ok("create_new_part", name=name)
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=shapes)
    ok("extrude_sketch", depth=depth)
    ok("save_document", path=os.path.join(tmp, name + ".FCStd"))
    ok("close_document")
text, a = ok("create_new_assembly", name="MCP Assembly", path=os.path.join(tmp, "MCP Assembly.FCStd"))
check("create_new_assembly says where it saved", "saved to" in text and a["kind"] == "assembly", text)
text, c = ok("insert_component", path=os.path.join(tmp, "MCP Plate.FCStd"))
check("insert_component: the first is fixed", "fixed in place" in text and c["fixed"], text)
text, c = ok("insert_component", path=os.path.join(tmp, "MCP Pin.FCStd"), x=2, y=2, z=1, unit="inch")
check("insert_component in inches", c["pose"]["origin"] == [2, 2, 1] and c["unit"] == "in" and "floats" in text, c)
_, pf = ok("get_component_faces", component="MCP Plate-1")
_, qf = ok("get_component_faces", component="MCP Pin-1")
hole = next(f["face"] for f in pf["faces"] if f["type"] == "cylinder")
shaft = next(f["face"] for f in qf["faces"] if f["type"] == "cylinder")
top = next(f["face"] for f in pf["faces"] if f["type"] == "plane" and f["normal"] == [0, 0, 1])
end = min((f for f in qf["faces"] if f["type"] == "plane"), key=lambda f: f["point"][2])["face"]
text, m = ok("add_mate", type="concentric", first={"component": "MCP Plate-1", "face": hole}, second={"component": "MCP Pin-1", "face": shaft}, lock_rotation=True)
check("concentric with lock_rotation leaves only the slide", "Concentric1 (Slider joint)" in text and "1 degrees of freedom: slide along Z" in text, text)
text, m = ok("add_mate", type="coincident", first={"component": "MCP Plate-1", "face": top}, second={"component": "MCP Pin-1", "face": end})
check("a coincident face makes the pin fully defined", "MCP Pin-1 is fully defined" in text, text)
err, content = tool("add_mate", type="angle", first={"component": "MCP Plate-1", "face": top}, second={"component": "MCP Pin-1", "face": end})
check("an angle mate needs its angle", err and "needs angle" in content[0]["text"], content)
err, content = tool("add_mate", type="coincident", first={"component": "MCP Plate-1", "plane": "XY"}, second={"component": "MCP Pin-1", "axis": "Z"})
check("add_mate passes origin planes and axes through", err and "the XY plane of MCP Plate-1 is a plane and the Z axis of MCP Pin-1 is an axis"
      in content[0]["text"], content)
text, ce = ok("get_component_faces", component="MCP Pin-1", edge_type="circle")
check("get_component_faces lists edges", "; 2 of" in text and "edge(s)" in text and len(ce["edges"]) == 2, text)
err, content = tool("add_mate", type="concentric", first={"component": "MCP Plate-1", "edge": 999}, second={"component": "MCP Pin-1", "edge": ce["edges"][0]["edge"]})
check("add_mate passes edges through", err and "edges 1 to" in content[0]["text"], content)
text, ck = ok("check_assembly")
check("check_assembly sums it up", text.startswith("[SUCCESS] 2 component(s): 2 fully defined, 0 under defined; 2 mate(s), 0 not holding; 0 interference(s)"), text)
text, lc = ok("list_components")
check("list_components says how each is placed", "MCP Plate-1 is fixed in place; MCP Pin-1 is fully defined" in text, text)
err, content = tool("close_document", document="MCP Plate")
check("close_document refuses a part the assembly uses", err and "used by the open assembly" in content[0]["text"], content)
ok("close_document")
_, docs = ok("list_open_documents")
for d in (docs if isinstance(docs, list) else docs.get("documents", [])):
    if d.get("label") in ("MCP Plate", "MCP Pin"):
        ok("close_document", document=d["document"])

ok("create_new_part", name="MCP Shell")
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 30}])
ok("extrude_sketch", depth=20)
text, sh = ok("shell", thickness=2, faces=[[20, 15, 20]])
check("shell says how it hollowed the part", "Shelled 2 mm inward, 1 open face(s), as 'Shell 2mm'" in text and "(-16848)" in text, text)
ok("close_document")
ok("create_new_part", name="MCP Thread")
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "circle", "x": 0, "y": 0, "radius": 4}])
ok("extrude_sketch", depth=30)
text, th = ok("thread", face=[4, 0, 25], size="M8", length=20)
check("thread says what it cut", "Cut an external right-hand M8x1.25 thread, 20 mm long, as 'Thread M8x1.25'" in text, text)
ok("close_document")

# sheet metal through the server (needs the SheetMetal workbench in the sandbox FreeCAD)
ok("create_new_part", name="MCP Sheet")
ok("create_sketch", plane="XY")
ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 100, "y2": 50}])
text, bf = ok("sheet_metal_base_flange", thickness=2, bend_radius=2)
check("sheet_metal_base_flange sums up the sheet and says the K-factor was assumed",
      "2 mm thick, bend radius 2 mm, K-factor 0.5, 0 bend(s), flat 100 × 50 mm" in text and "assumed" in text, text)
text, ef = ok("sheet_metal_edge_flange", edges=[[50, 50, 2]], length=20)
check("sheet_metal_edge_flange reports the bend and the flat size", "Flanged 1 edge(s) as Edge Flange" in text and "1 bend(s), flat 100 × 66.712 mm" in text, text)
text, st = ok("sheet_metal_settings", k_factor=0.4, unit="in")
check("sheet_metal_settings says before and after, in the unit", "K-factor 0.5" in text and "K-factor 0.4" in text and " in thick" in text, text)
text, fp = ok("sheet_metal_flat_pattern")
check("sheet_metal_flat_pattern reports without flattening", "Body is shown folded:" in text, text)
flat_dxf = os.path.join(tmp, "flat.dxf")
text, ex = ok("export_flat_pattern", filepath=flat_dxf)
check("export_flat_pattern writes the DXF", os.path.isfile(flat_dxf) and f"Wrote {flat_dxf}" in text and ex["layers"]["BEND"] == 1, text)
ok("close_document")

shutil.rmtree(tmp, ignore_errors=True)
proc.stdin.close()
proc.wait(10)
print(f"\n{'All checks passed' if not failures else f'{len(failures)} failed: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
