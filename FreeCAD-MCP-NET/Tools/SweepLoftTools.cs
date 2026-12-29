using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Sweeps and lofts.</summary>
[McpServerToolType]
public sealed class SweepLoftTools(FreeCadSession fc)
{
    static string Made(JsonElement r, string verb)
    {
        var change = r.Num("volume_change") ?? 0;
        return $"{verb} '{r.Str("feature")}'; volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³ ({change:+0.###;-0.###;0}).{r.Notes()}";
    }

    /// <summary>MCP tool <c>sweep</c>.</summary>
    [McpServerTool(Name = "sweep"), Description(
        "Sweep a profile along a path, as a boss or a cut: a pipe, handle, rail, groove, spring or coil. The path is its own sketch: lines and " +
        "arcs end to end (e.g. draw_shapes lines plus a tangent arc), open or closed, on any plane; or a 3D sketch (create_3d_sketch) for a " +
        "path that bends in several directions; or a helix (helix) for a spring or coil. Sharp corners in the path are mitred. The profile is a closed sketch on a plane that " +
        "crosses the path at its start, normally normal to it (create_plane with normal_to_edge, or an offset plane), or leave profile " +
        "empty and give circle_diameter for a round profile centred on the path: the tool then draws that profile itself, fully defined. " +
        "The path's bends must be wider than the profile's half-width, so the profile does not cut into itself. A sweep that does not meet " +
        "the part, or a cut that removes nothing, is an error and the part is left as it was. FreeCAD has no twist, guide curves or " +
        "both-ways sweep. Verify with the reply's volume_change: a circle of diameter d swept along a path of length L (path_length) " +
        "adds pi*d²/4*L.")]
    public Task<string> Sweep(
        [Description("The path's name, from list_features: a sketch, a 3D sketch or a helix")] string path,
        [Description("The profile sketch's name. Leave empty and give circle_diameter for a round profile")] string? profile = null,
        [Description("Diameter in the length unit of a round profile centred on the path, instead of a profile sketch")] double? circle_diameter = null,
        [Description("Cut material instead of adding it (default false)")] bool cut = false,
        [Description("Optional name for the sweep, e.g. 'Handle'; its path and profile sketches are then named after it ('Handle Path', " +
                     "'Handle Profile') if they still have FreeCAD's names. Default: 'Sweep Ø6mm' for a round profile, else 'Sweep'. " +
                     "Must not already be used.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sweep", new { path, profile, circle_diameter, cut, name, document, unit });
        return (Made(r, cut ? "Cut" : "Swept") + $" Path: '{r.Str("path")}', {r.Num("path_length"):0.###} {r.Unit()} long; profile '{r.Str("profile")}'.", r);
    });

    /// <summary>MCP tool <c>loft</c>.</summary>
    [McpServerTool(Name = "loft"), Description(
        "Loft between two or more profiles, as a boss or a cut: a transition from a square to a circle, a tapered nozzle, a hull. Each " +
        "profile is its own closed sketch on its own plane (make the planes with create_plane, e.g. offsets of Top), listed in order from " +
        "one end to the other. closed joins the last profile back to the first, for a ring; ruled makes flat sides between profiles " +
        "instead of smooth ones. A loft that does not meet the part, or a cut that removes nothing, is an error and the part is left as " +
        "it was. Verify with the reply's volume_change: a loft between similar parallel profiles of areas A1 and A2 a distance h apart " +
        "has volume h/3*(A1 + A2 + sqrt(A1*A2)) (a frustum).")]
    public Task<string> Loft(
        [Description("The profile sketches' names in order, at least 2, from list_features")] string[] profiles,
        [Description("Cut material instead of adding it (default false)")] bool cut = false,
        [Description("Join the last profile back to the first (at least 3 profiles; default false)")] bool closed = false,
        [Description("Flat (ruled) sides between profiles instead of smooth ones (default false)")] bool ruled = false,
        [Description("Optional name for the loft, e.g. 'Nozzle'; its profile sketches are then named after it ('Nozzle Profile 1', ...) " +
                     "if they still have FreeCAD's names. Default: 'Loft'. Must not already be used.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("loft", new { profiles, cut, closed, ruled, name, document, unit });
        return (Made(r, cut ? "Cut" : "Lofted") + $" Profiles: {string.Join(", ", r.Items("profiles").Select(p => p.GetString()))}.", r);
    });
}
