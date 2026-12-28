using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Reference planes (FreeCAD datum planes), for sketches where there is no standard plane or flat face.</summary>
[McpServerToolType]
public sealed class PlaneTools(FreeCadSession fc)
{
    const string RefDoc =
        "'Top', 'Front' or 'Right' (FreeCAD's XY, XZ and YZ), the name of another reference plane, or 'face:x,y,z' (the flat face " +
        "through that point, from get_geometry)";

    /// <summary>MCP tool <c>create_plane</c>.</summary>
    [McpServerTool(Name = "create_plane"), Description(
        "Create a reference plane, to sketch on where there is no standard plane or flat face: for angled features, sweep profiles " +
        "and loft sections. method: offset (parallel to reference at distance), angle (reference turned by angle about a straight " +
        "edge parallel to it, which lies in the new plane), mid (halfway between reference and second; it bisects two planes that " +
        "are not parallel), three_points (through three corners of the part), normal_to_edge (perpendicular to an edge at a corner " +
        "on it: the profile plane for a sweep along that edge), parallel_through_point (parallel to reference through a corner). " +
        "flip puts an offset on the other side, or turns an angle the other way. An offset from a face goes away from the part. " +
        "Edge and corner points come from get_geometry (corners are edge start/end points). The plane is attached to what it is " +
        "built from, so it follows changes to the part. The reply gives the plane's name, normal and a point on it; sketch on it " +
        "with create_sketch(plane=<name>), or mirror across it with mirror_features.")]
    public Task<string> CreatePlane(
        [Description("offset | angle | mid | three_points | normal_to_edge | parallel_through_point")] string method,
        [Description("The plane or face it is built from (offset, angle, mid, parallel_through_point): " + RefDoc)] string? reference = null,
        [Description("offset: distance in the length unit from the reference, along its normal (for a face, away from the part)")] double? distance = null,
        [Description("angle: degrees between the reference and the new plane, 0-180 exclusive")] double? angle = null,
        [Description("angle: a point [x, y, z] on the straight edge to turn about; normal_to_edge: a point on the edge")] double[]? edge = null,
        [Description("three_points: three corner points [x, y, z]; normal_to_edge and parallel_through_point: one corner point")] double[][]? points = null,
        [Description("mid: the other plane or face: " + RefDoc)] string? second = null,
        [Description("Offset to the other side of the reference, or turn the angle the other way (default false)")] bool flip = false,
        [Description("Optional name for the plane, e.g. 'Profile Plane'. Default: a descriptive name such as 'Offset Plane 10mm'. Must not already be used.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("create_plane", new { kind = method, reference, distance, angle, edge, points, second, flip, name, document, unit });
        var plane = r.Str("plane");
        return ($"Made plane '{plane}', {r.Str("description")}. Sketch on it with create_sketch(plane=\"{plane}\").", r);
    });
}
