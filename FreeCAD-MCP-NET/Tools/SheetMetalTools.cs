using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Sheet metal, with FreeCAD's SheetMetal workbench (from the Addon Manager): the same tools as SolidWorks-MCP-NET.</summary>
[McpServerToolType]
public sealed class SheetMetalTools(FreeCadSession fc)
{
    const string Needs = " Needs the SheetMetal workbench (Tools > Addon Manager > SheetMetal); without it the call says so.";

    /// <summary>"2 mm thick, bend radius 2 mm, K-factor 0.5, 1 bend, flat 100 × 66.712 mm".</summary>
    static string Sheet(JsonElement r, string? unit = null)
    {
        string u = unit ?? r.Unit();
        var flat = r.Items("flat_size").Select(x => x.GetDouble()).ToList();
        string size = flat.Count == 2 ? $", flat {flat[0]:0.###} × {flat[1]:0.###} {u}" : "";
        return $"{r.Num("thickness"):0.####} {u} thick, bend radius {r.Num("bend_radius"):0.####} {u}, K-factor {r.Num("k_factor"):0.###}, " +
               $"{r.Num("bends"):0} bend(s){size}";
    }

    static string Made(JsonElement r, string what) =>
        $"{what} {r.Str("feature")} (volume {r.Num("volume_change"):+0.###;-0.###;0} {r.Unit()}³). {Sheet(r)}.{r.Notes()}";

    /// <summary>MCP tool <c>sheet_metal_base_flange</c>.</summary>
    [McpServerTool(Name = "sheet_metal_base_flange"), Description(
        "Start a sheet metal part from the most recent sketch: a closed profile makes a flat plate (a tab), an open profile of lines " +
        "and arcs makes a bent flange extruded by depth, with a bend of bend_radius at every corner. thickness and bend_radius are " +
        "required: ask the user for them, and for the material and K-factor, if they were not given. The sketch lines are one face " +
        "of the sheet; reverse_thickness puts the material on the other side. The part must not have a solid yet. The reply has the " +
        "thickness, radius, K-factor, the number of bends and the flat size. Never model a bent part as an extrude plus shell." + Needs)]
    public Task<string> BaseFlange(
        [Description("Sheet thickness")] double thickness,
        [Description("Inside bend radius")] double bend_radius,
        [Description("For an open profile: how far to extrude it. Not used for a closed profile.")] double? depth = null,
        [Description("K-factor of the bends, 0-1 (ANSI: where the neutral axis lies in the thickness). Ask the user (it depends on " +
                     "the material, thickness, radius and the fabricator's tooling). If omitted, 0.5 is used and the reply says it was assumed.")]
        double? k_factor = null,
        [Description("Extrude an open profile the other way (default false)")] bool reverse_direction = false,
        [Description("Put the thickness on the other side of the sketch (default false)")] bool reverse_thickness = false,
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_base_flange", new { thickness, bend_radius, depth, k_factor, reverse_direction, reverse_thickness, sketch, name, document, unit });
        return (Made(r, $"Made the {r.Str("profile")} base flange"), r);
    });

    /// <summary>MCP tool <c>sheet_metal_edge_flange</c>.</summary>
    [McpServerTool(Name = "sheet_metal_edge_flange"), Description(
        "Add an edge flange to a sheet metal part: a wall bent up from one or more straight edges of the sheet, each picked by a point " +
        "on it (edge points from get_geometry); all of them are one feature with the same settings. length is measured as " +
        "length_measured says (outer_virtual_sharp by default: to where the outer faces would meet without the bend). position says " +
        "where the flange sits against the edge: material_inside (default: within the part's outline), material_outside (its inside " +
        "face on the edge) or bend_outside (the whole bend beyond the edge). flip bends it to the other side of the sheet. The bend " +
        "radius is the part's unless bend_radius is given. A flange that comes out in error is undone. The reply has the volume " +
        "change and the new flat size." + Needs)]
    public Task<string> EdgeFlange(
        [Description(Docs.Edges + " Straight edges of the sheet, 1-20.")] double[][] edges,
        [Description("Flange length")] double length,
        [Description("Bend angle in degrees, 0-180 (default 90)")] double angle = 90,
        [Description("Bend radius for this flange; omit to use the part's")] double? bend_radius = null,
        [Description("Bend the flange to the other side of the sheet (default false)")] bool flip = false,
        [Description("outer_virtual_sharp (default) | inner_virtual_sharp | tangent")] string length_measured = "outer_virtual_sharp",
        [Description("material_inside (default) | material_outside | bend_outside")] string position = "material_inside",
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_edge_flange", new { edges, length, angle, bend_radius, flip, length_measured, position, name, document, unit });
        return (Made(r, $"Flanged {r.Num("edges"):0} edge(s) as"), r);
    });

    /// <summary>MCP tool <c>sheet_metal_hem</c>.</summary>
    [McpServerTool(Name = "sheet_metal_hem"), Description(
        "Fold the edge of a sheet back on itself (a hem), to stiffen it or take off a sharp edge. Edges are points on straight outer " +
        "edges of the sheet's faces, from get_geometry. type: closed (flat against the sheet, length), open (length and gap), " +
        "teardrop or rolled (angle and radius). position inside (default) puts the hem within the sheet's outline, outside beyond " +
        "the edge. reverse folds it to the other side. A hem keeps its own size when the part's settings change. A hem that fails " +
        "is undone. SheetMetal cannot unfold teardrop and rolled hems: the flat pattern then says it is incomplete." + Needs)]
    public Task<string> Hem(
        [Description(Docs.Edges + " Straight edges of the sheet, 1-20.")] double[][] edges,
        [Description("closed (default) | open | teardrop | rolled")] string type = "closed",
        [Description("closed and open: length of the folded-back part")] double? length = null,
        [Description("open: gap between the hem and the sheet")] double? gap = null,
        [Description("teardrop and rolled: angle in degrees (teardrop 180-360, rolled 0-360)")] double? angle = null,
        [Description("teardrop and rolled: inside radius of the curl")] double? radius = null,
        [Description("inside (default) | outside")] string position = "inside",
        [Description("Fold to the other side of the sheet (default false)")] bool reverse = false,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_hem", new { edges, type, length, gap, angle, radius, position, reverse, name, document, unit });
        return (Made(r, $"Hemmed {r.Num("edges"):0} edge(s) ({r.Str("type")}) as"), r);
    });

    /// <summary>MCP tool <c>sheet_metal_tab</c>.</summary>
    [McpServerTool(Name = "sheet_metal_tab"), Description(
        "Add a tab to a sheet metal part: a flat piece of sheet, the shape of the most recent sketch, joined to the part. Sketch a " +
        "closed profile on a flat face of the sheet (create_sketch_on_face) that overlaps or touches the sheet's edge, then call " +
        "this. The tab takes the part's thickness and lies in the sheet (it follows a thickness change); edge flanges and hems can " +
        "be added to it afterwards." + Needs)]
    public Task<string> Tab(
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_tab", new { sketch, name, document, unit });
        return (Made(r, "Added the tab"), r);
    });

    /// <summary>MCP tool <c>sheet_metal_sketched_bend</c>.</summary>
    [McpServerTool(Name = "sheet_metal_sketched_bend"), Description(
        "Bend a sheet metal part along a line: sketch one or more lines across a flat face of the sheet (create_sketch_on_face and " +
        "draw_shapes, edge to edge), then call this with a point on the side of the face that stays put (fixed_face). position says " +
        "where the bend sits relative to the line: bend_centerline (default), material_inside, material_outside or bend_outside. " +
        "flip bends the other way. The bend radius is the part's unless bend_radius is given." + Needs)]
    public Task<string> SketchedBend(
        [Description("A point [x, y, z] on the face, on the side of the bend line that does not move (from get_geometry)")] double[] fixed_face,
        [Description("Bend angle in degrees, 0-180 (default 90)")] double angle = 90,
        [Description("Bend radius for this bend; omit to use the part's")] double? bend_radius = null,
        [Description("Bend the other way (default false)")] bool flip = false,
        [Description("bend_centerline (default) | material_inside | material_outside | bend_outside")] string position = "bend_centerline",
        [Description(Docs.Sketch)] string? sketch = null,
        [Description(Docs.Name)] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_sketched_bend", new { fixed_face, angle, bend_radius, flip, position, sketch, name, document, unit });
        return (Made(r, "Bent the sheet with"), r);
    });

    /// <summary>MCP tool <c>sheet_metal_flat_pattern</c>.</summary>
    [McpServerTool(Name = "sheet_metal_flat_pattern"), Description(
        "Show the flat pattern of a sheet metal part (flatten=true) or the folded part (false), and report its sheet metal settings: " +
        "thickness, bend radius, K-factor, number of bends and the flat size. Omit flatten to only read them. The flat pattern " +
        "follows the folded part, which features are always added to." + Needs)]
    public Task<string> FlatPattern(
        [Description("true to show it flat, false folded; omit to only report")] bool? flatten = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_flat_pattern", new { flatten, document, unit });
        return ($"{r.Str("part")} is shown {r.Str("state")}: {Sheet(r)}.{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>sheet_metal_settings</c>.</summary>
    [McpServerTool(Name = "sheet_metal_settings"), Description(
        "Change the thickness, bend radius or K-factor of an existing sheet metal part, for example when the fabricator gives a " +
        "different K-factor or the gauge changes. Every bend that uses the part's radius follows; a flange or hem given its own " +
        "radius keeps it. Tabs follow the thickness. Give at least one value. A change that puts a feature into error is undone. " +
        "The reply has the settings and the flat size before and after." + Needs)]
    public Task<string> Settings(
        [Description("New sheet thickness")] double? thickness = null,
        [Description("New inside bend radius")] double? bend_radius = null,
        [Description("New K-factor, 0-1")] double? k_factor = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("sheet_metal_settings", new { thickness, bend_radius, k_factor, document, unit });
        return ($"Was {Sheet(r.GetProperty("before"), r.Unit())}; now {Sheet(r.GetProperty("after"), r.Unit())}.", r);
    });

    /// <summary>MCP tool <c>export_flat_pattern</c>.</summary>
    [McpServerTool(Name = "export_flat_pattern"), Description(
        "Export the flat pattern of the active sheet metal part to a .dxf file for laser, punch or waterjet cutting: the outline and " +
        "holes on layer OUTLINE, plus the bend lines on layer BEND unless bend_lines is false. Works whether the part is shown " +
        "folded or flat. The DXF is in millimetres; the reply gives its size together with the thickness and K-factor it was " +
        "unfolded with. Never overwrites a file unless overwrite=true." + Needs)]
    public Task<string> ExportFlatPattern(
        [Description("Absolute output path ending in .dxf")] string filepath,
        [Description("Include the bend lines (default true)")] bool bend_lines = true,
        [Description("Replace the file if it already exists (default false)")] bool overwrite = false,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("export_flat_pattern", new { filepath, bend_lines, overwrite, document });
        var size = r.Items("size_mm").Select(x => x.GetDouble()).ToList();
        return ($"Wrote {r.Str("file")}: {r.Num("entities"):0} entities, {size[0]:0.###} × {size[1]:0.###} mm. {Sheet(r)}.{r.Notes()}", r);
    });
}
