using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Features built from sketches and on edges, plus listing, renaming and undo.</summary>
[McpServerToolType]
public sealed class FeatureTools(FreeCadSession fc)
{
    static string Made(JsonElement r, string verb)
    {
        var change = r.Num("volume_change") ?? 0;
        return $"{verb} '{r.Str("feature")}'" + (r.Str("sketch") is { } s ? $" from '{s}'" : "") +
               $"; volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³ ({change:+0.###;-0.###;0}).{r.Notes()}";
    }

    /// <summary>MCP tool <c>extrude_sketch</c>.</summary>
    [McpServerTool(Name = "extrude_sketch"), Description(
        "Extrude a closed sketch profile into solid (a FreeCAD Pad), along the sketch's normal. If the call fails, the part is left as it was.")]
    public Task<string> Extrude(
        [Description("Depth in the length unit (default 10)")] double depth = 10,
        [Description("Extrude half the depth each way (default false)")] bool both_directions = false,
        [Description("Extrude the other way, against the sketch's normal (default false)")] bool reverse = false,
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("pad", new { depth, both_directions, reverse, sketch, name, document, unit });
        return (Made(r, "Extruded"), r);
    });

    /// <summary>MCP tool <c>cut_extrude</c>.</summary>
    [McpServerTool(Name = "cut_extrude"), Description(
        "Cut a closed sketch profile into the solid (a FreeCAD Pocket), into the material from the sketch's plane. " +
        "A sketch on a face cuts into the part by default. Check volume_change: zero means the cut missed. If the call fails, the part is left as it was.")]
    public Task<string> Cut(
        [Description("Depth in the length unit (default 10); ignored with through_all")] double depth = 10,
        [Description("Cut through the whole part (default false)")] bool through_all = false,
        [Description("Cut half the depth each way, or through all both ways (default false)")] bool both_directions = false,
        [Description("Cut the other way (default false)")] bool reverse = false,
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("pocket", new { depth, through_all, both_directions, reverse, sketch, name, document, unit });
        return (Made(r, "Cut"), r);
    });

    /// <summary>MCP tool <c>revolve_sketch</c>.</summary>
    [McpServerTool(Name = "revolve_sketch"), Description(
        "Revolve a closed sketch profile around an axis, adding material (a FreeCAD Revolution) or cutting it (a Groove). Default axis: " +
        "the one centerline in the sketch (draw it with draw_shapes type 'centerline'). The profile must lie on one side of the axis; it may " +
        "touch it. Verify with get_model_summary: a full revolve of a rectangle from radius r1 to r2 and height h has volume pi*(r2²-r1²)*h. " +
        "If the call fails, the part is left as it was.")]
    public Task<string> Revolve(
        [Description("Angle in degrees, 0 < angle <= 360 (default 360)")] double angle = 360,
        [Description("Cut material instead of adding it (default false)")] bool cut = false,
        [Description("Revolve the other way round (only matters below 360)")] bool reverse = false,
        [Description("Revolve angle/2 to each side of the sketch plane (only matters below 360)")] bool both_directions = false,
        [Description("The axis: centerline (default: the sketch's only centerline), \"centerline N\" when it has several (in the order drawn), " +
                     "H or V (the sketch's own horizontal or vertical axis), or X, Y or Z (the part's axes)")] string? axis = null,
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("revolve", new { angle, cut, reverse, both_directions, axis, sketch, name, document, unit });
        return (Made(r, cut ? "Cut" : "Revolved") + $" Axis: {r.Str("axis")}.", r);
    });

    /// <summary>MCP tool <c>fillet_edges</c>.</summary>
    [McpServerTool(Name = "fillet_edges"), Description("Round edges of the part, picked by a point on each (edge 'point's from get_geometry).")]
    public Task<string> Fillet(
        [Description(Docs.Edges)] double[][] edges,
        [Description("Radius in the length unit (default 2)")] double radius = 2,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("fillet", new { edges, radius, name, document, unit });
        return (Made(r, $"Filleted {r.Num("edges")} edge(s) as"), r);
    });

    /// <summary>MCP tool <c>shell</c>.</summary>
    [McpServerTool(Name = "shell"), Description(
        "Hollow the part to a wall thickness (sharp corners). Give faces, a point on each face to leave open (face 'point's from " +
        "get_geometry), for an open shell such as a box with no lid; leave faces out for a closed hollow body. The walls are inside " +
        "the part's faces, or outside them with outward=true. Walls too thick to fit are an error and the shell is undone. The reply " +
        "has the change in volume.")]
    public Task<string> Shell(
        [Description("Wall thickness in the length unit")] double thickness,
        [Description("One point [x, y, z] on each face to leave open, from get_geometry; omit for a closed hollow body")] double[][]? faces = null,
        [Description("Put the walls outside the part's faces (default false: inside)")] bool outward = false,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("shell", new { thickness, faces, outward, name, document, unit });
        string how = r.Bool("closed") == true ? "a closed hollow body" : $"{r.Num("faces_removed"):0} open face(s)";
        return (Made(r, $"Shelled {r.Num("thickness"):0.####} {r.Unit()} {(r.Bool("outward") == true ? "outward" : "inward")}, {how}, as"), r);
    });

    /// <summary>MCP tool <c>thread</c>.</summary>
    [McpServerTool(Name = "thread"), Description(
        "Cut a modelled screw thread (60° ISO / Unified profile) into a cylindrical face: on a shaft (external) or in a hole " +
        "(internal), picked by a point on the face (face 'point's from get_geometry). It starts at the end of the face nearest the " +
        "point and runs into the part, for length or the whole face. size: ISO metric 'M8' (coarse pitch) or 'M8x1', or Unified " +
        "inch with threads per inch '1/4-20', '#10-24'. Model the shaft at the major diameter (8 mm for M8) and the hole at the " +
        "tap drill or minor diameter (hole_wizard type tapped makes one); a face of the wrong size is refused. Modelled threads " +
        "are heavy: add them last.")]
    public Task<string> Thread(
        [Description("A point [x, y, z] on the cylindrical face, near the end the thread starts at")] double[] face,
        [Description("Thread size: 'M8', 'M8x1', '1/4-20', '#10-24'")] string size,
        [Description("Thread length in the length unit (default: the whole face)")] double? length = null,
        [Description("Left-hand thread (default false: right-hand)")] bool left_handed = false,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("thread", new { face, size, length, left_handed, name, document, unit });
        return (Made(r, $"Cut an {r.Str("kind")} {r.Str("hand")}-hand {r.Str("size")} thread, {r.Num("length"):0.####} {r.Unit()} long, as"), r);
    });

    /// <summary>MCP tool <c>chamfer_edges</c>.</summary>
    [McpServerTool(Name = "chamfer_edges"), Description("Bevel edges of the part by an equal distance each way, picked by a point on each (edge 'point's from get_geometry).")]
    public Task<string> Chamfer(
        [Description(Docs.Edges)] double[][] edges,
        [Description("Distance in the length unit along each face (default 2)")] double distance = 2,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("chamfer", new { edges, distance, name, document, unit });
        return (Made(r, $"Chamfered {r.Num("edges")} edge(s) as"), r);
    });

    /// <summary>MCP tool <c>list_features</c>.</summary>
    [McpServerTool(Name = "list_features"), Description("List the sketches and features of each body in order, with their type, whether they are in error, and each sketch's definition.")]
    public Task<string> List([Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("list_features", new { document });
        var all = r.Items("features").ToList();
        var bad = all.Where(f => f.GetProperty("in_error").GetBoolean()).Select(f => f.Str("name")).ToList();
        return ($"{all.Count} feature(s)." + (bad.Count > 0 ? $" In error: {string.Join(", ", bad)}." : ""), r);
    });

    /// <summary>MCP tool <c>rename_feature</c>.</summary>
    [McpServerTool(Name = "rename_feature"), Description("Rename a sketch or feature, as it shows in the model tree. The new name must not already be used.")]
    public Task<string> Rename(
        [Description("Current name")] string feature,
        [Description("New name")] string name,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("rename_feature", new { feature, name, document });
        return ($"Renamed '{r.Str("renamed")}' to '{r.Str("name")}'.", r);
    });

    /// <summary>MCP tool <c>undo</c>.</summary>
    [McpServerTool(Name = "undo"), Description("Undo the last change. Each tool call that changed the part is one step.")]
    public Task<string> Undo([Description(Docs.Unit)] string? unit = null, [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("undo", new { document, unit });
        return ($"Undid {r.Str("undone") ?? "the last step"}; volume is now {r.Num("volume"):0.###} {r.Unit()}³.", r);
    });
}
