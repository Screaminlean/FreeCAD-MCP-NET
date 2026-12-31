---
name: freecad-modeling
description: Model parts and assemblies in a running FreeCAD through the freecad MCP tools (FreeCAD-MCP-NET). Use when the user asks to create, sketch, extrude, cut, revolve, sweep, loft, fillet, chamfer, shell or thread a part in FreeCAD (a bracket, plate, pipe, bent tube, handle, spring, coil, nozzle or transition between shapes), to add holes, patterns, materials or colours, to make a sheet metal part (a bent or folded bracket, enclosure, cover or channel, a flat pattern or blank to laser cut), to put parts together in a FreeCAD assembly (insert components, mate them, check for interference), to rebuild a part from a PDF or DXF drawing, to export STEP, STL or DXF, or to inspect an open FreeCAD model.
---

# Modeling parts in FreeCAD

Drives FreeCAD 1.1 or newer, with the FreeCAD-MCP-NET add-on's server started in it (**MCP > Start MCP server**), through the `freecad` MCP server. This guide is also served by the server itself as the `modeling_strategy` prompt, so it applies with or without the plugin.

Lengths are millimetres unless `set_units` (or a tool's own `unit`) says otherwise; angles are always degrees. Replies say
their unit when it matters.

## Workflow
1. `get_freecad_info` to check the connection (if it warns that the add-on's and the server's versions differ, tell the user
   to install both from the same release), then `create_new_part` (or `open_document`).
2. `create_sketch` on XY (Top), XZ (Front) or YZ (Right) for the first profile. Later profiles usually go on a face of the
   part: take a face `point` from `get_geometry` and call `create_sketch_on_face`. Its reply gives the sketch's origin and axes;
   convert model coordinates to sketch coordinates with them.
3. Draw the whole profile in one `draw_shapes` call. It dimensions every point from the sketch origin and joins shapes that meet,
   so the sketch comes out fully defined. A closed outline is lines and arcs that each start where the last ended.
   For a common outline use the shape for it rather than lines and arcs: `polygon` (hexagon nut, bolt head), `slot`,
   `rounded_rectangle`, and `spline` for a smooth curve through points.
4. `extrude_sketch` to add material, `cut_extrude` to remove it (through_all for a hole through the part).
   Check volume_change in the reply: zero means the feature missed the part.
5. `fillet_edges` / `chamfer_edges` with edge `point`s from `get_geometry` (on a large part, ask it only for what you need:
   `types` such as `["Line"]`, or `point` and `distance` for what is near a spot). Do these last: they change the edges.
   A hollow part (a box, housing or cup) is `shell` with a wall `thickness` and the `faces` to leave open (face `point`s);
   fillet the outside edges first if they should be round inside too.
6. Threads: model a shaft at the thread's major diameter (8 mm for M8) and a hole as a `hole_wizard` tapped hole, then
   `thread` with a face `point` near the end it starts at and the `size` ('M8', 'M8x1', '1/4-20'). Add them last: they are
   heavy, and a fillet or chamfer after them may fail. A tapped hole alone already records its thread.
7. Finish with `check_sketches` (all fully_defined), `get_model_summary` and one `get_view`, then `save_document`
   and, if wanted, `export_model` (STEP for CAD, STL for printing).
8. When the look matters (a render, a video, telling parts apart), `set_appearance` with a `color` (hex or a name):
   on a part, before saving it, so every assembly that uses it shows the colour; in an assembly, on `components`, to
   colour them there only. A material does not change the colour. A datum plane hides once a feature is built on it,
   and mate markers start hidden; `set_visibility` shows or hides anything else by name (a body, sketch, plane,
   component or mate), every `datum_planes` of a part, or every `mates` marker of an assembly.

## Names
Give each feature a meaningful `name` ("Mounting Hole", "Vent Slot"): it shows in FreeCAD's model tree, and the feature's
sketch is named after it. Without a name a feature is named from its values ("Pad 10mm", "Fillet R2mm").
Names must be unique; `rename_feature` changes one later.

## When something fails
A tool call that fails leaves the part as it was: nothing half-built is left behind. Read the error, fix the input and retry.
`undo` takes back the last successful change.

## Changing sizes
To change a size, do not rebuild: `list_dimensions` (for the feature or sketch) names every dimension and says what it
measures, then `set_dimensions` changes one or more at once. `edit_sketch` shows a sketch's shapes, numbered, and removes
shapes; add to an existing sketch with `draw_shapes` and its name.

When the user points at something ("this face", "the edge I selected", "make this 1mm smaller"), call `get_selection`
rather than guessing which one they mean. A face comes with its `point` and `built_by`, the features that made it (the
newest last) and their sketches: `list_dimensions` on that feature, then `set_dimensions` (or `edit_extrude` for a depth).
In a sketch open for editing, a selected dimension comes with its `set_dimensions` name. If nothing is selected, ask the
user to click what they mean in FreeCAD (Ctrl+click for several) and call it again. Say which dimension you will change
and its new value before changing it when the request could mean more than one.

## From a PDF drawing
`read_pdf` with the absolute path returns each page's text and image. Read every dimension before modelling; ask the
user about anything the drawing leaves unclear rather than guessing.

## From a DXF, and to DXF
`read_dxf` shows a DXF's size, units, layers and outlines; `dxf_to_sketch` draws it into a sketch, fully defined, in one
call (pick `layers` to leave out dimension or note layers). Then `extrude_sketch`. For laser or water-jet cutting,
`export_dxf` writes the largest flat face, the face at a point, or a sketch, in millimetres.

## Bent paths, springs and coils
For a pipe or wire that turns in several directions: `create_3d_sketch`, then `draw_3d_shapes` with points in model
coordinates, each shape starting where the last ended (`fillet_radius` on a polyline rounds its corners), then
`sweep(path = the 3D sketch, circle_diameter = ...)`. For a spring: a circle of the coil's diameter in a sketch (XY for an
upright spring), `helix` with two of pitch, revolutions and height, then `sweep(path = the helix, circle_diameter = the
wire)`. Check volume_change: pi*d²/4 times the path_length.

## Sheet metal
A part bent or folded from sheet (a bracket, enclosure, cover, channel, a flat pattern or blank to cut) is built with the
`sheet_metal_*` tools, never as an extrude plus shell. They need the SheetMetal workbench; if a tool says it is missing,
tell the user to install it from FreeCAD's Addon Manager. Before starting, ask for the material, thickness, inside bend
radius and K-factor if they were not given (the K-factor depends on the material and the fabricator's tooling; 0.5 is
assumed otherwise, and the reply says so). Then:
1. `create_sketch` and `draw_shapes`: a closed profile for a flat blank, or an open chain of lines for a bent section.
2. `sheet_metal_base_flange` with `thickness` and `bend_radius` (and `depth` for an open profile).
3. `sheet_metal_edge_flange` on straight edges of the sheet (points from `get_geometry`), `sheet_metal_hem` to fold an
   edge back, `sheet_metal_tab` for a flat piece from a sketch on a face of the sheet, `sheet_metal_sketched_bend` to bend
   along lines sketched on a face (give `fixed_face`, a point on the side that stays put).
4. Holes and cut-outs: `cut_extrude` through all from a sketch on a face of the sheet.
5. `sheet_metal_flat_pattern` to check the bend count and flat size, `export_flat_pattern` for the DXF to cut.
`sheet_metal_settings` changes the thickness, radius or K-factor later; every bend using the part's radius follows.

## Assemblies
Save each part first (`save_document` with a path), then `create_new_assembly` with a path: FreeCAD links parts only into
a saved assembly. `insert_component` places a part (Plate-1, Pin-1...); the first is fixed in place and the rest float. Pick
faces with `get_component_faces` (by number, or a point on the face) and `add_mate` them until every component reports
fully_defined: a pin in a hole is `concentric` with `lock_rotation` plus a `coincident` face; a block is three
`coincident` faces (`alignment` anti_aligned for face to face, aligned for flush side by side). Each reply says what a
component can still do ("slide along Z", "turn about Z"), so add the mate that stops it. A mate that does not hold with
the others is undone. Finish with `check_assembly`: every mate holding, no interferences unless intended.

A part with no usable faces (a swept spring: a spline coil and two small tilted end caps) is mated by its origin planes
and axes instead: `{component, plane: "XY" | "XZ" | "YZ"}` works like a flat face and `{component, axis: "X" | "Y" | "Z"}`
like a cylinder. A spring on a bore: `concentric` from its Z axis to the bore (or its XZ and YZ planes `coincident` with
the base's), and a `distance` from its XY plane to the face it sits on. Don't ground such a part with `move_component`:
it would not follow when the base changes.

Edges work too: `get_component_faces` with `edges` lists them, numbered, and `{component, edge: n}` (or `edge_point`) uses
one. A straight edge acts as an axis (concentric, parallel, perpendicular, angle); a circular edge as its plane for
`coincident` and `distance` (a hole's rim seated on a face) and as its axis for `concentric`.

A saved assembly can be inserted into another with `insert_component`: it comes in as a rigid subassembly that moves as
one. Mate it like a part: its faces and edges are numbered across its parts (each says which part), and its own origin
planes and axes are the subassembly's. Build and check each subassembly in its own file first.
