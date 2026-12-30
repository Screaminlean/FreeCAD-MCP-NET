# SPDX-License-Identifier: MPL-2.0
"""FreeCAD-MCP-NET add-on: lets the FreeCAD-MCP-NET server model parts in a running FreeCAD.

Importing the package registers every operation; ``server.start()`` begins listening.
"""

from . import registry  # noqa: F401  (first: the others register into it)
from . import documents, sketches, features, inspection, edits, holes, patterns, materials, planes, checkpoints, sweeps, dimensions, dxf, assembly, paths, sheetmetal, threads  # noqa: F401
from . import server  # noqa: F401
