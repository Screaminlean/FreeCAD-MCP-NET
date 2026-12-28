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
        "type, length and ends, and for circles the centre and radius. Use this instead of guessing coordinates.")]
    public Task<string> Geometry(
        [Description("Include faces (default true)")] bool include_faces = true,
        [Description("Include edges (default true)")] bool include_edges = true,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_geometry", new { include_faces, include_edges, document, unit });
        return ($"{r.Items("faces").Count()} face(s), {r.Items("edges").Count()} edge(s) on {r.Str("body")}.", r);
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
