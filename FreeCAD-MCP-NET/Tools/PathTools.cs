using System.ComponentModel;
using System.Text.Json;
using System.Text.Json.Serialization;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>3D sketches and helixes: paths for sweeps that do not lie in one plane.</summary>
[McpServerToolType]
public sealed class PathTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>create_3d_sketch</c>.</summary>
    [McpServerTool(Name = "create_3d_sketch"), Description(
        "Make a new, empty 3D sketch in the part's body, for a path that does not lie in one plane: a pipe that turns in several " +
        "directions, a wire, a frame. Its points are model coordinates from the part origin (x, y, z), so no plane is picked. Draw in it " +
        "with draw_3d_shapes, then sweep along it (path = its name, circle_diameter for a round section). For a spring or coil use helix " +
        "instead. FreeCAD's sketcher draws in a plane only, so a 3D sketch is FreeCAD's own wires and curves gathered into the body under " +
        "this name.")]
    public Task<string> Create(
        [Description("Optional name, e.g. 'Pipe Route' (default '3D Sketch'). Must not already be used.")] string? name = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("create_3d_sketch", new { name, document });
        return ($"Created 3D sketch '{r.Str("sketch")}' in {r.Str("body")}. Draw in it with draw_3d_shapes (model coordinates).", r);
    });

    /// <summary>MCP tool <c>draw_3d_shapes</c>.</summary>
    [McpServerTool(Name = "draw_3d_shapes"), Description(
        "Draw into a 3D sketch (create_3d_sketch), in model coordinates from the part origin. Shapes: polyline (straight segments " +
        "through points; fillet_radius rounds every corner; closed joins the last point to the first), line (two points) and spline (a " +
        "smooth curve through points; closed for a loop). Each lists points as [x, y, z]. A path for sweep must be one chain end to end: " +
        "start each shape where the last one ended. A spline that starts where the path so far ends leaves in the direction it ends in, " +
        "so there is no kink for a sweep to break on; a polyline after a spline does not bend to match, so put splines last or round the " +
        "join. Sharp polyline corners are mitred by a sweep; give fillet_radius when the profile is wide. The points are set by their " +
        "values, so there is nothing to dimension. The reply says whether the shapes form one chain, its ends and its length. If any " +
        "shape is refused, nothing is drawn.")]
    public Task<string> Draw(
        [Description("The shapes, 1-50: each {\"type\": \"polyline\" | \"line\" | \"spline\", \"points\": [[x, y, z], ...], \"fillet_radius\"?, \"closed\"?}")] Shape3D[] shapes,
        [Description("3D sketch name (default: the newest)")] string? sketch = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("draw_3d_shapes", new { shapes, sketch, document, unit });
        var chain = r.Bool("one_chain") == true
            ? (r.Bool("closed") == true ? "one closed chain" : "one chain")
            : "not one chain";
        return ($"Drew {r.Num("shapes_drawn")} shape(s) in '{r.Str("sketch")}': {r.Num("edges")} edge(s), {chain}, " +
                $"{r.Num("length"):0.###} {r.Unit()} long.{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>helix</c>.</summary>
    [McpServerTool(Name = "helix"), Description(
        "Make a helix from a sketch holding one circle: centred on the circle, starting on it, rising along the sketch's normal " +
        "(reverse for the other way). Its radius follows the circle's diameter dimension, so changing that later resizes the helix and " +
        "anything swept along it. Give any two of pitch, revolutions and height. Then sweep along it for a spring or coil: sweep(path = " +
        "the helix's name, circle_diameter = the wire diameter), or a cut sweep for a groove. Draw the circle first with create_sketch " +
        "(XY for an upright spring) and draw_shapes. Verify with the sweep's volume_change: a round wire of diameter d along a helix of " +
        "radius r, pitch p and n revolutions has volume pi*d²/4 * n*sqrt((2*pi*r)² + p²).")]
    public Task<string> Helix(
        [Description("The sketch holding one circle. Default: the newest sketch that no feature or helix uses yet")] string? sketch = null,
        [Description("Distance between turns, in the length unit")] double? pitch = null,
        [Description("Number of turns (may be fractional)")] double? revolutions = null,
        [Description("Overall height, in the length unit")] double? height = null,
        [Description("Left-handed: turn clockwise as it rises, seen from above looking down the rise (default false: right-handed, like most springs and threads)")] bool clockwise = false,
        [Description("Rise the other way from the sketch plane (default false)")] bool reverse = false,
        [Description("Where the helix starts on the circle, degrees counter-clockwise from the sketch's x axis (default 0)")] double start_angle = 0,
        [Description("Taper angle in degrees, 0 for a straight helix (default 0)")] double taper_angle = 0,
        [Description("With a taper, widen as it rises instead of narrowing (default false)")] bool taper_outward = false,
        [Description("Optional name, e.g. 'Spring Path'; its sketch is then named after it. Default: from the values, e.g. 'Helix 5 Turns 10mm Pitch'. Must not already be used.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("helix", new { sketch, pitch, revolutions, height, clockwise, reverse, start_angle, taper_angle, taper_outward, name, document, unit });
        return ($"Made helix '{r.Str("helix")}' on '{r.Str("sketch")}': radius {r.Num("radius"):0.###}, pitch {r.Num("pitch"):0.###}, " +
                $"{r.Num("revolutions"):0.###} turns, {r.Num("height"):0.###} {r.Unit()} high, {r.Str("handed")}-handed, " +
                $"{r.Num("path_length"):0.###} {r.Unit()} long.{r.Notes()}", r);
    });
}

/// <summary>One shape for <c>draw_3d_shapes</c>.</summary>
public sealed record Shape3D(
    [property: JsonPropertyName("type"), Description("polyline | line | spline")] string type,
    [property: JsonPropertyName("points"), Description("Points as [x, y, z] in model coordinates, in the length unit: polyline 2-200 (3 if closed), line exactly 2, spline 2-200 (3 if closed)")] double[][] points,
    [property: JsonPropertyName("fillet_radius"), Description("polyline: round every corner with this radius")] double? fillet_radius = null,
    [property: JsonPropertyName("closed"), Description("polyline or spline: join the last point back to the first")] bool? closed = null);
