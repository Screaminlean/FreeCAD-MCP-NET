# SPDX-License-Identifier: MPL-2.0
"""FreeCAD-MCP-NET add-on: lets the FreeCAD-MCP-NET server model parts in a running FreeCAD.

FreeCAD imports this package at every start, with or without its window, so it loads nothing here. ``server.start()``
loads the operations (see operations.py) and begins listening; init_gui.py adds the workbench.
"""
