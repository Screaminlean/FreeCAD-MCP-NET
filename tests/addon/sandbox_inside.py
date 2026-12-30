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
# (freecad_mcp_net is the package's name before 1.3.3.)
for name in [m for m in sys.modules if m.split(".")[:2] == ["freecad", "mcp_net"] or m.split(".")[0] == "freecad_mcp_net"]:
    del sys.modules[name]
import freecad  # noqa: E402  (FreeCAD fixes the namespace's folders as it starts: put the code under test first)

freecad.__path__.insert(0, os.path.join(os.environ["FC_ADDON_DIR"], "freecad"))
from freecad.mcp_net import server  # noqa: E402

if not os.path.abspath(server.__file__).startswith(os.path.abspath(os.environ["FC_ADDON_DIR"])):
    raise RuntimeError(f"The sandbox loaded the add-on from {server.__file__}, not from {os.environ['FC_ADDON_DIR']}")

FreeCAD.newDocument("SANDBOX_MARKER")
FreeCAD.Console.PrintMessage(server.start(int(os.environ["FC_PORT"]), os.environ.get("FC_TOKEN", "")) + "\n")
