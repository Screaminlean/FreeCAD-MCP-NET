using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>How parts and assembly components are drawn: their colour, and whether they are shown.</summary>
[McpServerToolType]
public sealed class AppearanceTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>set_appearance</c>.</summary>
    [McpServerTool(Name = "set_appearance"), Description(
        "Set the colour (and optionally the transparency) a part or assembly is drawn in. In a part: every body, or the one named; the " +
        "colour is saved in the part's file, so every assembly that uses the part shows it. In an assembly: every component, or those " +
        "named, in this assembly only (a component's own colour overrides its part's; a subassembly's parts all take it). Materials " +
        "do not change colours: set_material keeps them. Needs FreeCAD's window. Undo takes it back.")]
    public Task<string> Set(
        [Description("Hex colour such as '#1F4FBF' (or '#RGB'), or a name: black, white, grey, light grey, dark grey, silver, red, " +
                     "dark red, orange, yellow, green, dark green, blue, light blue, navy, cyan, purple, magenta, pink, brown, tan, steel")]
        string color,
        [Description("Optional transparency in percent, 0 (opaque) to 100 (invisible). Default: keep the current one")] double? transparency = null,
        [Description("Part only: optional body name (default: every body in the document)")] string? body = null,
        [Description("Assembly only: component names from list_components, e.g. [\"Frame-1\", \"Frame-2\"] (default: every component)")]
        string[]? components = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("set_appearance", new { color, transparency, body, components, document });
        var assembly = r.Str("kind") == "assembly";
        var targets = r.Items(assembly ? "components" : "bodies")
            .Select(t => t.Str(assembly ? "component" : "body")).ToList();
        return ($"Colour set to {r.Str("color")} on {targets.Count} {(assembly ? "component" : "body")}(s)" +
                $"{(transparency is not null ? $", {transparency:0.#}% transparent" : "")}: {string.Join(", ", targets)}.", r);
    });

    /// <summary>MCP tool <c>set_visibility</c>.</summary>
    [McpServerTool(Name = "set_visibility"), Description(
        "Show or hide things in FreeCAD's 3D view (and in get_view). In a part: bodies, features, sketches or datum planes by name " +
        "(from list_features), or every datum plane with datum_planes. In an assembly: components or mates by name (from " +
        "list_components and check_assembly), or every mate's marker with mates. Helper geometry starts hidden: a datum plane once " +
        "a feature is built from a sketch on it, and mate markers. Saved in the file; needs FreeCAD's window. Undo takes it back.")]
    public Task<string> Visibility(
        [Description("true to show, false to hide")] bool visible,
        [Description("Optional names: in a part, bodies, features, sketches or planes; in an assembly, components (Frame-1) or mates " +
                     "(Coincident1)")]
        string[]? names = null,
        [Description("Part only: every datum plane (create_plane) as well")] bool datum_planes = false,
        [Description("Assembly only: every mate's marker as well")] bool mates = false,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("set_visibility", new { visible, names, datum_planes, mates, document });
        var changed = r.Items("changed").Select(n => n.GetString()).ToList();
        var verb = visible ? "Shown" : "Hidden";
        var text = changed.Count == 0
            ? $"Nothing changed: {(!r.Items("unchanged").Any() ? "nothing matched" : $"already {(visible ? "shown" : "hidden")}")}."
            : $"{verb} {changed.Count} object(s): {string.Join(", ", changed)}.";
        return (text, r);
    });
}
