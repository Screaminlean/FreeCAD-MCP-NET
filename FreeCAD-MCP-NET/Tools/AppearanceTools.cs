using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>The colour parts and assembly components are drawn in.</summary>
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
}
