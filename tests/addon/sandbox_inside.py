# SPDX-License-Identifier: MPL-2.0
"""Runs INSIDE a throwaway FreeCAD started by start_sandbox.py: puts the add-on on the path and starts its server on
the sandbox port, with a private user-data folder. Reads FC_PORT, FC_ADDON_DIR and FC_SANDBOX_DIR."""
import os
import sys

import FreeCAD

base = os.environ["FC_SANDBOX_DIR"]
os.makedirs(base, exist_ok=True)
FreeCAD.getUserAppDataDir = lambda: base + os.sep
sys.path.insert(0, os.environ["FC_ADDON_DIR"])
# An installed copy of the add-on (in FreeCAD's Mod folder) is imported while FreeCAD starts: drop it, so the sandbox
# runs the code under test.
for name in [m for m in sys.modules if m == "freecad_mcp_net" or m.startswith("freecad_mcp_net.")]:
    del sys.modules[name]
from freecad_mcp_net import server

if not os.path.abspath(server.__file__).startswith(os.path.abspath(os.environ["FC_ADDON_DIR"])):
    raise RuntimeError(f"The sandbox loaded the add-on from {server.__file__}, not from {os.environ['FC_ADDON_DIR']}")

FreeCAD.newDocument("SANDBOX_MARKER")
FreeCAD.Console.PrintMessage(server.start(int(os.environ["FC_PORT"]), os.environ.get("FC_TOKEN", "")) + "\n")
