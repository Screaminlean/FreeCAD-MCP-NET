# SPDX-License-Identifier: MPL-2.0
"""FreeCAD-MCP-NET add-on: a small workbench with commands to start and stop the server, and auto-start if set."""

import importlib.util
import os

import FreeCAD as App
import FreeCADGui as Gui


def _icon():
    """The workbench icon, found next to the add-on's package without importing it (nothing heavy at start-up)."""
    spec = importlib.util.find_spec("freecad_mcp_net")
    if spec is None or not spec.origin:
        return ""
    return os.path.join(os.path.dirname(os.path.dirname(spec.origin)), "Resources", "icons", "FreeCAD-MCP-NET.svg")


class _StartServer:
    def GetResources(self):
        return {"MenuText": "Start MCP server", "ToolTip": "Let the FreeCAD-MCP-NET server drive this FreeCAD (localhost only)."}

    def IsActive(self):
        from freecad_mcp_net import server

        return not server.is_running()

    def Activated(self):
        from freecad_mcp_net import server

        App.Console.PrintMessage(server.start() + "\n")


class _StopServer:
    def GetResources(self):
        return {"MenuText": "Stop MCP server", "ToolTip": "Stop accepting requests from the FreeCAD-MCP-NET server."}

    def IsActive(self):
        from freecad_mcp_net import server

        return server.is_running()

    def Activated(self):
        from freecad_mcp_net import server

        App.Console.PrintMessage(server.stop() + "\n")


class _AutoStart:
    def GetResources(self):
        from freecad_mcp_net import server

        on = server.settings()["auto_start"]
        return {"MenuText": "Start server with FreeCAD", "ToolTip": "Start the MCP server every time FreeCAD starts.", "Checkable": on}

    def IsActive(self):
        return True

    def Activated(self, checked=None):
        from freecad_mcp_net import server

        p = App.ParamGet(server.PARAMS)
        p.SetBool("AutoStart", bool(checked) if checked is not None else not p.GetBool("AutoStart", False))
        App.Console.PrintMessage(f"FreeCAD-MCP-NET auto-start {'on' if p.GetBool('AutoStart') else 'off'}.\n")


class FreeCADMCPNETWorkbench(Gui.Workbench):
    MenuText = "MCP (.NET)"
    ToolTip = "Start and stop the FreeCAD-MCP-NET server"
    Icon = _icon()

    def Initialize(self):
        commands = ["FCMCPNET_Start", "FCMCPNET_Stop", "FCMCPNET_AutoStart"]
        self.appendToolbar("MCP", commands[:2])
        self.appendMenu("MCP", commands)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addCommand("FCMCPNET_Start", _StartServer())
Gui.addCommand("FCMCPNET_Stop", _StopServer())
Gui.addCommand("FCMCPNET_AutoStart", _AutoStart())
Gui.addWorkbench(FreeCADMCPNETWorkbench())


def _auto_start():
    try:
        from freecad_mcp_net import server

        if server.settings()["auto_start"] and not server.is_running():
            App.Console.PrintMessage(server.start() + "\n")
    except Exception as e:
        App.Console.PrintError(f"FreeCAD-MCP-NET could not auto-start: {e}\n")


try:
    from PySide import QtCore
except ImportError:
    from PySide6 import QtCore
QtCore.QTimer.singleShot(0, _auto_start)   # once the main window is up
