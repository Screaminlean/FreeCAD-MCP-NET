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
            "cut_extrude", "fillet_edges", "chamfer_edges", "list_features", "rename_feature", "undo", "get_geometry",
            "get_model_summary", "get_view", "export_model", "read_pdf",
            "get_feature_parameters", "edit_extrude", "edit_fillet_edges", "suppress_features", "revolve_sketch", "hole_wizard",
            "linear_pattern", "circular_pattern", "mirror_features",
            "list_materials", "set_material", "create_plane",
            "create_checkpoint", "list_checkpoints", "rollback_to_checkpoint", "delete_checkpoint",
            "sweep", "loft", "set_units", "get_document_info", "edit_sketch", "list_dimensions", "set_dimensions"}
check("all 46 tools are listed", set(names) == expected, set(names) ^ expected)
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
proc.stdin.close()
proc.wait(10)
print(f"\n{'All checks passed' if not failures else f'{len(failures)} failed: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
