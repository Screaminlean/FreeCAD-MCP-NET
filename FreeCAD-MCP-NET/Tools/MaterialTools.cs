using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Materials from FreeCAD's material library, so the part's mass is known.</summary>
[McpServerToolType]
public sealed class MaterialTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>list_materials</c>.</summary>
    [McpServerTool(Name = "list_materials"), Description(
        "List materials in FreeCAD's material library that have a density: name, class (such as Metal/Aluminum, Metal/Steel or Thermoplast), " +
        "density in kg/m³ and library (System, or User for your own). Use filter (case-insensitive text matched against the name and class) to " +
        "narrow it, then pass an exact name to set_material.")]
    public Task<string> List(
        [Description("Text to match, e.g. 'aluminum', '6061', 'steel', 'PLA'")] string? filter = null,
        [Description("Maximum results (default 50, max 300)")] int limit = 50,
        [Description("Optional library: System (FreeCAD's own) or User")] string? library = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("list_materials", new { filter, limit, library });
        var shown = r.Items("materials").Count();
        var total = r.Num("total") ?? 0;
        return ($"{total} material(s) found" + (total > shown ? $", showing {shown}" : "") + ".", r);
    });

    /// <summary>MCP tool <c>set_material</c>.</summary>
    [McpServerTool(Name = "set_material"), Description(
        "Assign a material to the part's bodies (every body in the document, or the one named), which sets their density so get_model_summary " +
        "reports mass. Use an exact name from list_materials, e.g. 'Aluminum-6061-T6', 'Steel-Generic', 'Steel-X5CrNi18-10' (304 stainless), " +
        "'PLA-Generic'. A name that does not match is an error that lists close matches.")]
    public Task<string> Set(
        [Description("Exact material name from list_materials")] string material,
        [Description("Optional body name (default: every body in the document)")] string? body = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("set_material", new { material, body, document, unit });
        return ($"Material set to {r.Str("material")} ({r.Num("density_kg_m3"):0.###} kg/m³) on {r.Items("bodies").Count()} body(ies); " +
                $"mass {r.Num("mass_kg"):0.######} kg.", r);
    });
}
