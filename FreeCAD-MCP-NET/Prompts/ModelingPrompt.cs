using System.Reflection;
using System.ComponentModel;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Prompts;

/// <summary>The <c>modeling_strategy</c> MCP prompt, and the short version sent to every client when it connects.</summary>
[McpServerPromptType]
public static class ModelingPrompt
{
    /// <summary>Short pointer sent to every client in the MCP initialize reply.</summary>
    public const string Instructions =
        "FreeCAD modeling tools. Call get_prompt modeling_strategy for the full workflow. Lengths and points are in the session unit " +
        "(set_units, mm to start) or a call's own unit, areas and volumes in its square and cube; angles are degrees, mass kg. Key rules: never guess model-space " +
        "coordinates (use get_geometry points); draw the whole profile in one sketch with draw_shapes, which also dimensions and " +
        "constrains it; every sketch must report fully_defined (check_sketches) before you finish; give features meaningful names; when the user points at something (\"this face\", \"what I selected\"), call get_selection; " +
        "verify with get_model_summary and one get_view; to rebuild from a PDF drawing use read_pdf with the absolute file path, from a DXF use read_dxf then dxf_to_sketch; " +
        "in an assembly (create_new_assembly with a path), place saved parts (or saved assemblies, as rigid subassemblies) with insert_component and add_mate on faces or " +
        "edges from get_component_faces (or a component's origin plane or axis, for a part such as a spring with no usable faces) until each is fully_defined, then check_assembly; a part bent or folded from sheet is built with the sheet_metal_* tools (SheetMetal workbench), never extrude plus shell, after asking for the material, thickness, bend radius and K-factor; a hollow part is shell (faces to leave open, or none for a closed hollow body), and a screw thread is thread on a shaft at the major diameter or a hole_wizard tapped hole, added last; for a path bent in 3D use create_3d_sketch and " +
        "draw_3d_shapes, for a spring or coil helix, then sweep along it.";

    /// <summary>The full workflow: the plugin's skill file, embedded in the exe, so one text serves both.</summary>
    public static string Strategy => Guide.Value;

    private static readonly Lazy<string> Guide = new(Load);

    private static string Load()
    {
        using var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("modeling-guide.md")
            ?? throw new InvalidOperationException("The embedded modeling guide is missing from the exe.");
        using var reader = new StreamReader(stream);
        var text = reader.ReadToEnd().Replace("\r\n", "\n");
        // drop the YAML front matter (--- ... ---) that Claude plugins need but a prompt does not
        if (text.StartsWith("---\n") && text.IndexOf("\n---\n", 4, StringComparison.Ordinal) is var end and > 0)
            text = text[(end + 5)..];
        return text.Trim();
    }

    /// <summary>MCP prompt <c>modeling_strategy</c>.</summary>
    [McpServerPrompt(Name = "modeling_strategy"), Description("Recommended workflow for building and checking FreeCAD parts with these tools, including from a PDF drawing.")]
    public static string ModelingStrategy() => Strategy;
}
