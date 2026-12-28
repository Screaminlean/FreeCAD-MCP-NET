using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Linear and circular patterns and mirrors of features.</summary>
[McpServerToolType]
public sealed class PatternTools(FreeCadSession fc)
{
    const string FeaturesDoc =
        "Names of the features to copy, from list_features, e.g. [\"Pocket 5mm\"]. They must add or remove material: pads, pockets, holes, revolves.";

    const string RefDoc =
        "'Top', 'Front' or 'Right' (a plane of the part's origin; FreeCAD's Top is XY, Front XZ, Right YZ), 'X', 'Y' or 'Z' (an origin axis), " +
        "a datum plane or line by name, 'edge:x,y,z' (the part's edge through that point) or 'face:x,y,z' (the part's face through that point), " +
        "in mm. Take points from get_geometry; never guess them.";

    const string Name =
        "Optional name for the new feature, as it shows in FreeCAD's model tree. Must not already be used. Default: a descriptive name such as ";

    static string Made(JsonElement r, string verb)
    {
        var change = r.Num("volume_change") ?? 0;
        return $"{verb} '{r.Str("feature")}'; volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³ ({change:+0.###;-0.###;0}).{r.Notes()}";
    }

    /// <summary>MCP tool <c>linear_pattern</c>.</summary>
    [McpServerTool(Name = "linear_pattern"), Description(
        "Copy features in a line (direction) or a grid (direction and direction2), e.g. a row of holes. count includes the original; spacing is " +
        "the distance between neighbouring copies. A direction is a straight edge or axis (copies go along it) or a plane or flat face (copies go " +
        "along its normal); the reply gives each direction's vector. If the copies go the wrong way the volume change shows it (copies off the " +
        "part change nothing): use reverse. Copies that change nothing at all make it an error, and the part is left as it was. References: " + RefDoc)]
    public Task<string> LinearPattern(
        [Description(FeaturesDoc)] string[] features,
        [Description("Direction 1: " + RefDoc)] string direction,
        [Description("Instances along direction 1, including the original (1-1000)")] int count,
        [Description("Distance in the length unit between instances along direction 1")] double? spacing = null,
        [Description("Reverse direction 1")] bool reverse = false,
        [Description("Optional direction 2 for a grid, in the same forms as direction")] string? direction2 = null,
        [Description("Instances along direction 2, including the original (default 1)")] int count2 = 1,
        [Description("Distance in the length unit between instances along direction 2")] double? spacing2 = null,
        [Description("Reverse direction 2")] bool reverse2 = false,
        [Description(Name + "'Linear Pattern 3 x 20mm'.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("linear_pattern", new { features, direction, count, spacing, reverse, direction2, count2, spacing2, reverse2, name, document, unit });
        return (Made(r, $"Patterned {r.Num("instances")} instance(s) as"), r);
    });

    /// <summary>MCP tool <c>circular_pattern</c>.</summary>
    [McpServerTool(Name = "circular_pattern"), Description(
        "Copy features around an axis, e.g. a bolt circle. count includes the original; the copies are spaced equally over angle (360 = all the " +
        "way round). The axis is 'X', 'Y' or 'Z', 'Top', 'Front' or 'Right' for the origin axis normal to that plane, a datum line by name, a " +
        "straight or circular edge ('edge:x,y,z'), or a cylindrical or conical face ('face:x,y,z', e.g. a bore). Copies that change nothing make " +
        "it an error, and the part is left as it was. Take points from get_geometry.")]
    public Task<string> CircularPattern(
        [Description(FeaturesDoc)] string[] features,
        [Description("The axis to copy around (see the tool description)")] string axis,
        [Description("Number of instances including the original (2-1000)")] int count,
        [Description("Total angle the instances are spread over, in degrees (default 360)")] double angle = 360,
        [Description("Go round the other way (only matters below 360)")] bool reverse = false,
        [Description(Name + "'Circular Pattern 6 over 360°'.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("circular_pattern", new { features, axis, count, angle, reverse, name, document, unit });
        return (Made(r, $"Patterned {r.Num("instances")} instance(s), {r.Num("angle_between"):0.###}° apart, as") + $" Axis: {r.Str("axis")}.", r);
    });

    /// <summary>MCP tool <c>mirror_features</c>.</summary>
    [McpServerTool(Name = "mirror_features"), Description(
        "Mirror features across a plane or a flat face, e.g. a boss onto the other side of a symmetric part. The plane is 'Top', 'Front' or " +
        "'Right' (FreeCAD's XY, XZ and YZ), a datum plane by name, or 'face:x,y,z' for a flat face of the part (a point from get_geometry). A " +
        "mirror that changes nothing (a copy that misses the part) is an error, and the part is left as it was.")]
    public Task<string> Mirror(
        [Description(FeaturesDoc)] string[] features,
        [Description("The mirror plane: 'Top', 'Front', 'Right', a datum plane name, or 'face:x,y,z'")] string plane,
        [Description(Name + "'Mirror of <feature>' for one feature (else FreeCAD's name).")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("mirror_features", new { features, plane, name, document, unit });
        return (Made(r, "Mirrored as") + $" Plane: {r.Str("plane")}.", r);
    });
}
