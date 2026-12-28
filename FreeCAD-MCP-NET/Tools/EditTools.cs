using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Changing features that exist: their settings, edges, and whether they are suppressed.</summary>
[McpServerToolType]
public sealed class EditTools(FreeCadSession fc)
{
    internal const string Renames =
        " A feature that still has its default name (\"Pad 10mm\") is renamed to match its new settings (\"Pad 25mm\"); a name you gave it is kept.";

    internal static string Volumes(JsonElement r)
        => $"volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³ ({r.Num("volume_change") ?? 0:+0.###;-0.###;0}).";

    /// <summary>MCP tool <c>get_feature_parameters</c>.</summary>
    [McpServerTool(Name = "get_feature_parameters"), Description(
        "Read an existing feature's settings. Extrudes and cuts: end_condition (blind, mid_plane, through_all, up_to_next, up_to_surface), " +
        "depth, reverse, the up_to_face point and the sketch. Fillets and chamfers: radius or distance, and their edges, each with a point " +
        "on the edge in the part as it is before the feature (pass these to edit_fillet_edges remove). Also whether it is suppressed or in error.")]
    public Task<string> Parameters(
        [Description("Feature name from list_features, e.g. Pad 10mm or Fillet R2mm")] string feature,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_feature_parameters", new { feature, document, unit });
        return ($"{r.Str("feature")} ({r.Str("type")}).", r);
    });

    /// <summary>MCP tool <c>edit_extrude</c>.</summary>
    [McpServerTool(Name = "edit_extrude"), Description(
        "Change an existing extrude or cut: end_condition blind or mid_plane (with depth; for mid_plane the depth is the total, half each " +
        "way), through_all (cuts only), up_to_next, or up_to_surface (with up_to_face, a point on the face to end at, found in the part as " +
        "it is before this feature); reverse to flip the direction. Only what you pass changes. A change FreeCAD cannot build, or one that " +
        "puts any feature into error, is undone and the call fails. The reply has the settings before and after and the volume change." + Renames)]
    public Task<string> EditExtrude(
        [Description("Feature name from list_features, e.g. Pad 10mm or Pocket Through All")] string feature,
        [Description("blind | mid_plane | through_all | up_to_next | up_to_surface")] string? end_condition = null,
        [Description("Depth in the length unit, for blind or mid_plane")] double? depth = null,
        [Description("For up_to_surface: a point [x, y, z] on the face to end at, from get_geometry")] double[]? up_to_face = null,
        [Description("true to extrude or cut the other way, false for the original way")] bool? reverse = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("edit_extrude", new { feature, end_condition, depth, up_to_face, reverse, document, unit });
        return ($"Changed '{r.Str("feature")}'; {Volumes(r)}{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>edit_fillet_edges</c>.</summary>
    [McpServerTool(Name = "edit_fillet_edges"), Description(
        "Change an existing fillet or chamfer: add or remove edges, each named by a point [x, y, z] on it, and change a fillet's radius or a " +
        "chamfer's distance. Edges are found in the part as it is before the feature, so an edge the fillet already rounds is named by a point " +
        "on the original sharp edge: get_feature_parameters lists them that way. A change that leaves no edge is refused; one FreeCAD cannot " +
        "build, or that puts any feature into error, is undone and the call fails." + Renames)]
    public Task<string> EditFillet(
        [Description("Feature name from list_features, e.g. Fillet R2mm or Chamfer 1mm")] string feature,
        [Description("Points [x, y, z] on edges to add")] double[][]? add = null,
        [Description("Points [x, y, z] on edges to remove (from get_feature_parameters)")] double[][]? remove = null,
        [Description("New radius in the length unit, for a fillet")] double? radius = null,
        [Description("New distance in the length unit, for a chamfer")] double? distance = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("edit_fillet_edges", new { feature, add, remove, radius, distance, document, unit });
        return ($"Changed '{r.Str("feature")}'; {Volumes(r)}{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>suppress_features</c>.</summary>
    [McpServerTool(Name = "suppress_features"), Description(
        "Suppress or unsuppress features by name (from list_features). A suppressed feature is skipped, as if it were not there. A feature " +
        "built on the geometry of one being suppressed (a fillet on its edges, a sketch on its face) would fail, so it is suppressed too and " +
        "listed in also_suppressed. Sketches cannot be suppressed: one whose features are all suppressed is inactive (inactive_sketches), " +
        "and is not an error even if the face it sits on is gone. Unsuppressing brings back only the features named: unsuppress those others " +
        "too if you want them back. " +
        "The reply lists every feature suppressed afterwards and the volume change.")]
    public Task<string> Suppress(
        [Description("Feature names, e.g. [\"Fillet R2mm\", \"Pocket 5mm\"]")] string[] features,
        [Description("true to suppress (default), false to unsuppress")] bool suppress = true,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("suppress_features", new { features, suppress, document, unit });
        var changed = r.Items("changed").Select(x => x.GetString()).ToList();
        var also = r.Items("also_suppressed").Select(x => x.GetString()).ToList();
        var verb = suppress ? "Suppressed" : "Unsuppressed";
        var text = changed.Count > 0 ? $"{verb} {string.Join(", ", changed)}" : "Nothing changed";
        if (also.Count > 0) text += $"; also suppressed {string.Join(", ", also)}, which depended on them";
        return ($"{text}; {Volumes(r)}{r.Notes()}", r);
    });
}
