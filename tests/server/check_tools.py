# SPDX-License-Identifier: MPL-2.0
"""Starts the FreeCAD-MCP-NET server over stdio and checks it lists every tool and the prompt. Needs no FreeCAD, so CI
runs it on every push.

Usage: python check_tools.py PATH-TO-FreeCAD-MCP-NET.exe
"""
import json
import subprocess
import sys

EXPECTED = {
    "get_freecad_info", "create_new_part", "open_document", "save_document", "close_document", "list_open_documents",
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
            "shell", "thread",
}

proc = subprocess.Popen([sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding="utf-8")


def send(message):
    proc.stdin.write(json.dumps(message) + "\n")
    proc.stdin.flush()


def request(id_, method, params=None):
    send({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})
    while True:
        line = proc.stdout.readline()
        if not line:
            sys.exit(f"The server exited before answering {method}.")
        reply = json.loads(line)
        if reply.get("id") == id_:
            return reply["result"]


try:
    init = request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ci", "version": "1"}})
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    tools = {t["name"] for t in request(2, "tools/list")["tools"]}
    prompts = {p["name"] for p in request(3, "prompts/list")["prompts"]}
    guide = request(4, "prompts/get", {"name": "modeling_strategy"})["messages"][0]["content"]["text"] if "modeling_strategy" in prompts else ""
finally:
    proc.kill()

problems = []
if tools != EXPECTED:
    problems.append(f"tools differ: missing {sorted(EXPECTED - tools)}, unexpected {sorted(tools - EXPECTED)}")
if "modeling_strategy" not in prompts:
    problems.append("the modeling_strategy prompt is missing")
if not guide.startswith("# Modeling parts in FreeCAD") or "## Workflow" not in guide or "name: freecad-modeling" in guide:
    problems.append("the modeling_strategy prompt is not the plugin's SKILL.md without its front matter")
if "draw_shapes" not in init.get("instructions", ""):
    problems.append("the server instructions are missing")
if problems:
    sys.exit("FAIL " + "; ".join(problems))
print(f"PASS {len(tools)} tools, the prompt (from SKILL.md) and the instructions are listed.")
