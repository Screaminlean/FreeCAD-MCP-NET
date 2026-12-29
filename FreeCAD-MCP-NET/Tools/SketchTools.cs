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
        "counter-clockwise from the sketch's x axis; polygon {cx, cy, radius, sides, angle?}: a regular polygon of 3-100 sides, radius from " +
        "the centre to its corners, the first corner at angle degrees (default 0); slot {cx, cy, pitch, radius, orientation?}: two half circles " +
        "of radius whose centres are pitch apart, joined by straight sides, so it is pitch + 2 * radius long and 2 * radius wide, " +
        "orientation horizontal (default) or vertical, or angle in degrees instead; rounded_rectangle {x1, y1, x2, y2, radius}: opposite " +
        "corners, every corner rounded to radius, or radius_bl, radius_br, radius_tr, radius_tl for one corner each (0 leaves it sharp); " +
        "spline {points}: a smooth curve through 3-200 points [x, y], dimensioned by those points and the control points next to its ends. " +
        "Shapes that meet at a point are joined there automatically, so draw a closed outline " +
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

    /// <summary>MCP tool <c>edit_sketch</c>.</summary>
    [McpServerTool(Name = "edit_sketch"), Description(
        "Look into an existing sketch, or take shapes out of it. The reply lists its shapes numbered from 1 (type, construction, and " +
        "points in sketch coordinates: a line's start and end, a circle's center and radius, an arc's center, radius, start, end and " +
        "sweep), its dimensions (names for set_dimensions), what it is attached to, which features use it and how well defined it is. " +
        "With remove, those shapes are deleted along with their constraints; the shapes after them are numbered down, so use the new " +
        "reply's numbers next time. A spline's control points and through points are listed after it as construction shapes; they go with it, so remove the spline itself. Add shapes to it with draw_shapes and this sketch's name; change sizes with set_dimensions. " +
        "A removal that leaves a feature unable to build is undone and the call fails.")]
    public Task<string> Edit(
        [Description("Sketch name from list_features, e.g. Base Outline or Vent Sketch")] string sketch,
        [Description("Shape numbers to delete, from this tool's last reply, e.g. [3, 4]")] int[]? remove = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("edit_sketch", new { sketch, remove, document, unit });
        var count = r.Items("shapes").Count();
        var used = r.Items("used_by").Select(x => x.GetString()).ToList();
        var removed = r.Items("removed").Select(x => x.GetString()).ToList();
        var text = removed.Count > 0 ? $"Removed {string.Join(", ", removed)} from '{r.Str("sketch")}'. " : $"'{r.Str("sketch")}': ";
        text += $"{count} shape(s), {r.Items("dimensions").Count()} dimension(s), {r.Str("definition")?.Replace('_', ' ')}" +
                $"{(used.Count > 0 ? $"; used by {string.Join(", ", used)}" : "; not used by any feature")}.";
        if (removed.Count > 0)
            text += $" Volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³.";
        return (text + r.Notes(), r);
    });

    /// <summary>MCP tool <c>list_dimensions</c>.</summary>
    [McpServerTool(Name = "list_dimensions"), Description(
        "List the dimensions that size the part, or one feature's or sketch's. Each has a name to pass to set_dimensions, its kind " +
        "(horizontal, vertical, distance, diameter, radius, angle, depth), its value (lengths in the length unit, angles in degrees), " +
        "what it measures in words (\"horizontal distance from the sketch origin to the start of line 1\") and the sketch points it " +
        "measures between. Sketch dimensions are named D1@<sketch>, D2@<sketch> ... in order, or by the name given to them in FreeCAD's " +
        "sketcher. Feature dimensions are named after what they set: Depth@Pad 10mm, Angle@Revolve 360°, Radius@Fillet R2mm, " +
        "Distance@Chamfer 1mm. A feature also lists the dimensions of the sketches it is built from. Only driving dimensions can be changed.")]
    public Task<string> ListDimensions(
        [Description("Only this feature's or sketch's dimensions, e.g. Pad 10mm or Base Outline. Omit for all.")] string? feature = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("list_dimensions", new { feature, document, unit });
        var rows = r.Items("dimensions").Select(d => $"{d.Str("name")} = {d.Num("value"):0.######} {d.Str("unit")}").ToList();
        var head = $"{rows.Count} dimension(s){(feature is null ? "" : $" for {r.Str("feature")}")}";
        return (rows.Count == 0 ? head + "." : $"{head}: {string.Join("; ", rows)}.", r);
    });

    /// <summary>MCP tool <c>set_dimensions</c>.</summary>
    [McpServerTool(Name = "set_dimensions"), Description(
        "Change one or more dimensions by name (from list_dimensions or edit_sketch), then solve the sketches and rebuild the part once. " +
        "Lengths are in the length unit, angles in degrees. Every change is checked first: a reference (driven) dimension, a diameter, " +
        "radius, distance or depth of 0 or less, an arc sweep outside 0-360, or a name listed twice is refused before anything changes. " +
        "A horizontal or vertical distance measured from the sketch origin may be negative (the point is on the other side). If a sketch " +
        "cannot solve with the new sizes, or the rebuild puts any feature into error (a hole moved off the part, a fillet too big), " +
        "every change of the call is undone and the call fails. The reply has each value before and after, the sketches' definition and " +
        "the volume change." + EditTools.Renames)]
    public Task<string> SetDimensions(
        [Description("The changes, 1-100: each {\"name\": \"D2@Base Outline\", \"value\": 45}")] DimensionChange[] changes,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("set_dimensions", new { changes, document, unit });
        var done = r.Items("changed").Select(c => $"{c.Str("dimension")} {c.Num("before"):0.######} -> {c.Num("after"):0.######} {c.Str("unit")}").ToList();
        return ($"Changed {string.Join("; ", done)}; {EditTools.Volumes(r)}{r.Notes()}", r);
    });
}

/// <summary>One change for <c>set_dimensions</c>.</summary>
public sealed record DimensionChange(
    [property: Description("Dimension name from list_dimensions, e.g. D2@Base Outline or Depth@Pad 10mm")] string name,
    [property: Description("New value: a length in the length unit, or an angle in degrees")] double value);
