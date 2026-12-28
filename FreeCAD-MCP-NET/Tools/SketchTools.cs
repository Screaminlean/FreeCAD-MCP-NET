using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Sketches: create them, draw dimensioned shapes and check they are fully defined.</summary>
[McpServerToolType]
public sealed class SketchTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>create_sketch</c>.</summary>
    [McpServerTool(Name = "create_sketch"), Description(
        "Create a sketch on a base plane of the part's body, XY (Top), XZ (Front) or YZ (Right), or on a reference plane made with " +
        "create_plane, by its name. Creates the body if the part has none. The reply gives the sketch's orientation (origin, x_axis, " +
        "y_axis, normal) in model space. Then draw into it with draw_shapes.")]
    public Task<string> Create(
        [Description("XY (Top), XZ (Front), YZ (Right), or the name of a reference plane from create_plane. Default XY.")] string plane = "XY",
        [Description(Docs.SketchName)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("create_sketch", new { plane, name, document, unit });
        return ($"Created sketch '{r.Str("sketch")}' on the {r.Str("plane")} plane of {r.Str("body")}.", r);
    });

    /// <summary>MCP tool <c>create_sketch_on_face</c>.</summary>
    [McpServerTool(Name = "create_sketch_on_face"), Description(
        "Create a sketch on a flat face of the part, picked by a point on it (a face 'point' from get_geometry). " +
        "The reply's orientation maps sketch coordinates to model space: a sketch point (x, y) is at origin + x * x_axis + y * y_axis.")]
    public Task<string> CreateOnFace(
        [Description("A point [x, y, z] in the length unit on the face, from get_geometry")] double[] point,
        [Description(Docs.SketchName)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("create_sketch_on_face", new { point, name, document, unit });
        return ($"Created sketch '{r.Str("sketch")}' on {r.Str("face")}.", r);
    });

    /// <summary>MCP tool <c>draw_shapes</c>.</summary>
    [McpServerTool(Name = "draw_shapes"), Description(
        "Draw a whole profile into a sketch in one call, dimensioned and constrained so it comes out fully defined. Coordinates are the " +
        "sketch's own, in the length unit. Shapes: point {x, y}; line {x1, y1, x2, y2}; centerline (same fields; construction geometry, not part of the profile); " +
        "circle {x, y, radius}; rectangle {x1, y1, x2, y2} (opposite corners); arc {cx, cy, radius, start_angle, end_angle} in degrees, " +
        "counter-clockwise from the sketch's x axis. Shapes that meet at a point are joined there automatically, so draw a closed outline " +
        "as lines and arcs that start where the last one ended. If the constraints would conflict, nothing is drawn. " +
        "Example: [{\"type\":\"rectangle\",\"x1\":0,\"y1\":0,\"x2\":40,\"y2\":20},{\"type\":\"circle\",\"x\":20,\"y\":10,\"radius\":3}]")]
    public Task<string> Draw(
        [Description("The shapes: a list of objects, each with a \"type\" and its fields")] JsonElement shapes,
        [Description("Sketch name (default: the newest sketch)")] string? sketch = null,
        [Description("Dimension and constrain what is drawn (default true). Leave it on: a part built on loose sketches cannot be edited reliably.")] bool constrain = true,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("draw_shapes", new { shapes, sketch, constrain, document, unit });
        return ($"Drew {r.Num("shapes_drawn")} shape(s) in '{r.Str("sketch")}'; it is {r.Str("definition")?.Replace('_', ' ')} " +
                $"({r.Num("degrees_of_freedom")} degrees of freedom left).", r);
    });

    /// <summary>MCP tool <c>check_sketches</c>.</summary>
    [McpServerTool(Name = "check_sketches"), Description(
        "Report how well defined every sketch is (fully_defined, under_defined or over_defined, with degrees of freedom left). " +
        "Every sketch should be fully_defined before you finish.")]
    public Task<string> Check([Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("check_sketches", new { document });
        var loose = r.Items("not_fully_defined").Select(s => s.GetString()).ToList();
        return (loose.Count == 0 ? "Every sketch is fully defined." : $"Not fully defined: {string.Join(", ", loose)}.", r);
    });
}
