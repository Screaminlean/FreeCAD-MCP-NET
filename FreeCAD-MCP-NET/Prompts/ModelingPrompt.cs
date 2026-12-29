using System.ComponentModel;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Prompts;

/// <summary>The <c>modeling_strategy</c> MCP prompt, and the short version sent to every client when it connects.</summary>
[McpServerPromptType]
public static class ModelingPrompt
{
    /// <summary>Short pointer sent to every client in the MCP initialize reply.</summary>
    public const string Instructions =
        "FreeCAD modeling tools. Call get_prompt modeling_strategy for the full workflow. Key rules: never guess model-space " +
        "coordinates (use get_geometry points); draw the whole profile in one sketch with draw_shapes, which also dimensions and " +
        "constrains it; every sketch must report fully_defined (check_sketches) before you finish; give features meaningful names; " +
        "verify with get_model_summary and one get_view; to rebuild from a PDF drawing use read_pdf with the absolute file path, from a DXF use read_dxf then dxf_to_sketch; " +
        "in an assembly (create_new_assembly with a path), place saved parts with insert_component and add_mate on faces from " +
        "get_component_faces until each is fully_defined, then check_assembly; for a path bent in 3D use create_3d_sketch and " +
        "draw_3d_shapes, for a spring or coil helix, then sweep along it.";

    /// <summary>The full workflow.</summary>
    public const string Strategy = """
        # Modeling parts in FreeCAD

        Lengths are millimetres unless `set_units` (or a tool's own `unit`) says otherwise; angles are always degrees. Replies say
        their unit when it matters.

        ## Workflow
        1. `get_freecad_info` to check the connection, then `create_new_part` (or `open_document`).
        2. `create_sketch` on XY (Top), XZ (Front) or YZ (Right) for the first profile. Later profiles usually go on a face of the
           part: take a face `point` from `get_geometry` and call `create_sketch_on_face`. Its reply gives the sketch's origin and axes;
           convert model coordinates to sketch coordinates with them.
        3. Draw the whole profile in one `draw_shapes` call. It dimensions every point from the sketch origin and joins shapes that meet,
           so the sketch comes out fully defined. A closed outline is lines and arcs that each start where the last ended.
           For a common outline use the shape for it rather than lines and arcs: `polygon` (hexagon nut, bolt head), `slot`,
           `rounded_rectangle`, and `spline` for a smooth curve through points.
        4. `extrude_sketch` to add material, `cut_extrude` to remove it (through_all for a hole through the part).
           Check volume_change in the reply: zero means the feature missed the part.
        5. `fillet_edges` / `chamfer_edges` with edge `point`s from `get_geometry`. Do these last: they change the edges.
        6. Finish with `check_sketches` (all fully_defined), `get_model_summary` and one `get_view`, then `save_document`
           and, if wanted, `export_model` (STEP for CAD, STL for printing).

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

        ## Assemblies
        Save each part first (`save_document` with a path), then `create_new_assembly` with a path: FreeCAD links parts only into
        a saved assembly. `insert_component` places a part (Plate-1, Pin-1...); the first is fixed in place and the rest float. Pick
        faces with `get_component_faces` (by number, or a point on the face) and `add_mate` them until every component reports
        fully_defined: a pin in a hole is `concentric` with `lock_rotation` plus a `coincident` face; a block is three
        `coincident` faces (`alignment` anti_aligned for face to face, aligned for flush side by side). Each reply says what a
        component can still do ("slide along Z", "turn about Z"), so add the mate that stops it. A mate that does not hold with
        the others is undone. Finish with `check_assembly`: every mate holding, no interferences unless intended.
        """;

    /// <summary>MCP prompt <c>modeling_strategy</c>.</summary>
    [McpServerPrompt(Name = "modeling_strategy"), Description("Recommended workflow for building and checking FreeCAD parts with these tools, including from a PDF drawing.")]
    public static string ModelingStrategy() => Strategy;
}
