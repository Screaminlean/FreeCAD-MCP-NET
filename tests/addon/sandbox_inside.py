"""Runs INSIDE a throwaway FreeCAD started by start_sandbox.py: puts the add-on on the path and starts its server on
the sandbox port, with a private user-data folder. Reads FC_PORT, FC_ADDON_DIR and FC_SANDBOX_DIR."""
import os
import sys

import FreeCAD

base = os.environ["FC_SANDBOX_DIR"]
os.makedirs(base, exist_ok=True)
FreeCAD.getUserAppDataDir = lambda: base + os.sep
sys.path.insert(0, os.environ["FC_ADDON_DIR"])
from freecad_mcp_net import server

FreeCAD.newDocument("SANDBOX_MARKER")
FreeCAD.Console.PrintMessage(server.start(int(os.environ["FC_PORT"]), os.environ.get("FC_TOKEN", "")) + "\n")
