# SPDX-License-Identifier: MPL-2.0
"""Importing this module registers every operation. server.start() imports it, so FreeCAD loads the modelling code only
when the server is started, not at every FreeCAD start."""

from . import registry  # noqa: F401  (first: the others register into it)
from . import documents, sketches, features, inspection, edits, holes, patterns, materials, planes, checkpoints, sweeps, dimensions, dxf, assembly, paths, sheetmetal, threads, appearance, visibility, selection  # noqa: F401
