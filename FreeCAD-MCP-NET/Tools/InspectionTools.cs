using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol;
using ModelContextProtocol.Protocol;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Looking at the part: geometry with points to pick by, a summary, a picture, and export.</summary>
[McpServerToolType]
public sealed class InspectionTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>get_geometry</c>.</summary>
    [McpServerTool(Name = "get_geometry"), Description(
        "Report the part's faces and edges in model space, in the length unit. Every face and edge has a 'point' that lies ON it: pass a face point to " +
        "create_sketch_on_face and edge points to fillet_edges or chamfer_edges. Faces also give their type, area and normal; edges their " +
        "type, length and ends, and for circles the centre and radius. Use this instead of guessing coordinates. Lists at most 100 faces and " +
        "100 edges unless limit says otherwise; on a large part narrow it with types, or with point and distance to get what is near a spot " +
        "(nearest first). face_count and edge_count give the totals; ids stay the part's own.")]
    public Task<string> Geometry(
        [Description("Include faces (default true)")] bool include_faces = true,
        [Description("Include edges (default true)")] bool include_edges = true,
        [Description("Only these face or edge types, e.g. [\"Plane\", \"Cylinder\", \"Line\", \"Circle\"]")] string[]? types = null,
        [Description("Only faces and edges near this point [x, y, z], nearest first, each with its distance")] double[]? point = null,
        [Description("With point: only those within this distance of it")] double? distance = null,
        [Description("Most faces, and most edges, to list (default 100)")] int? limit = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_geometry", new { include_faces, include_edges, types, point, distance, limit, document, unit });
        return ($"{r.Items("faces").Count()} of {r.Num("face_count")} face(s), {r.Items("edges").Count()} of {r.Num("edge_count")} edge(s) " +
                $"on {r.Str("body")}.{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>get_selection</c>.</summary>
    [McpServerTool(Name = "get_selection"), Description(
        "What the user has selected in FreeCAD's window (Ctrl+click for several), so they can point at what they mean: \"make this face " +
        "1mm smaller\". A part's face, edge or corner comes with its get_geometry id and a 'point' on it to pass to other tools; a face " +
        "also with 'built_by', the features whose shape made it (the newest last) and their sketches: look there with list_dimensions, " +
        "then change it with set_dimensions or edit_extrude. An assembly's face or edge comes with its component and the number " +
        "get_component_faces gives it, for add_mate. In a sketch open for editing, a dimension comes with its set_dimensions name and a " +
        "line, arc or point with its edit_sketch shape number. Changes nothing; needs FreeCAD's window. If nothing is selected, ask the " +
        "user to click what they mean, then call it again.")]
    public Task<string> Selection(
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_selection", new { document, unit });
        var items = r.Items("selection").ToList();
        if (items.Count == 0)
            return ($"Nothing is selected in {r.Str("document")}: ask the user to click what they mean in FreeCAD, then call get_selection again.", r);
        var named = items.Select(i =>
        {
            var element = i.Str("element");
            return element is null ? i.Str("object") : $"{i.Str("component") ?? i.Str("object")}.{element}";
        });
        return ($"{items.Count} selected in {r.Str("document")}: {string.Join(", ", named)}.", r);
    });

    /// <summary>MCP tool <c>get_model_summary</c>.</summary>
    [McpServerTool(Name = "get_model_summary"), Description(
        "Summarise the part: each body's volume, surface area, size, validity, material and mass (once set_material has given it a " +
        "material), and how well defined every sketch is. Use it to check the result.")]
    public Task<string> Summary([Description(Docs.Unit)] string? unit = null, [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_model_summary", new { document, unit });
        var loose = r.Items("sketches_not_fully_defined").Select(s => s.GetString()).ToList();
        var mass = r.Num("total_mass_kg");
        var unset = r.Items("no_material").Select(s => s.GetString()).ToList();
        return ($"'{r.Str("document")}': volume {r.Num("total_volume"):0.###} {r.Unit()}³" +
                (mass is { } m ? $", mass {m:0.######} kg." : unset.Count > 0 ? $"; no material on {string.Join(", ", unset)}, so no mass (use set_material)." : ".") +
                (loose.Count > 0 ? $" Sketches not fully defined: {string.Join(", ", loose)}." : " Every sketch is fully defined."), r);
    });

    /// <summary>MCP tool <c>get_view</c>.</summary>
    [McpServerTool(Name = "get_view"), Description("A picture of the part in FreeCAD's 3D view, zoomed to fit. One look is usually enough to confirm the shape.")]
    public async Task<CallToolResult> View(
        [Description("iso (default), front, top, right, back, left or bottom")] string view = "iso",
        [Description("Width in pixels (default 800)")] int width = 800,
        [Description("Height in pixels (default 600)")] int height = 600,
        [Description(Docs.Document)] string? document = null)
    {
        try
        {
            var r = await fc.Call("get_view", new { view, width, height, document });
            return new CallToolResult
            {
                Content =
                [
                    new TextContentBlock { Text = $"{r.Str("view")} view, {width} x {height}." },
                    new ImageContentBlock { Data = System.Text.Encoding.ASCII.GetBytes(r.Str("data")!), MimeType = "image/png" }, // Data is the base64 text, as the SDK wants
                ],
            };
        }
        catch (FreeCadException e) { throw new McpException(e.Message); }
    }

    /// <summary>MCP tool <c>export_model</c>.</summary>
    [McpServerTool(Name = "export_model"), Description(
        "Export the part's solids: STEP (.step or .stp) for CAD exchange, STL (.stl) for 3D printing, or IGES / BREP. The format comes from the " +
        "extension. The file is read back to check it: STEP reports its solids and volume, STL its triangle count and size. Never overwrites an " +
        "existing file unless overwrite=true. Give an absolute path.")]
    public Task<string> Export(
        [Description("Absolute output path ending in .step, .stp, .stl, .iges, .igs or .brep")] string filepath,
        [Description("Replace an existing file (default false)")] bool overwrite = false,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("export_model", new { path = filepath, overwrite, document, unit }, timeoutSeconds: 300);
        return ($"Exported {r.Str("format")?.ToUpperInvariant()} to {r.Str("file")} ({r.Num("bytes"):0} bytes).", r);
    });
}
