using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Assemblies, in FreeCAD's own Assembly workbench: saved parts as components, held in place by mates (FreeCAD's joints).</summary>
[McpServerToolType]
public sealed class AssemblyTools(FreeCadSession fc)
{
    const string Component = "Component name from list_components, e.g. Plate-1";

    const string Rotation = " Rotation is rotate_x, then rotate_y, then rotate_z, degrees about the assembly's axes.";

    /// <summary>"Pin-1 is under defined (2 degrees of freedom: slide along Z, turn about Z)".</summary>
    static string Placed(JsonElement c)
    {
        string name = c.Str("component") ?? c.Str("name") ?? "?";
        if (c.TryGetProperty("fixed", out var f) && f.ValueKind == JsonValueKind.True) return $"{name} is fixed in place";
        if (c.Str("definition") == "fully_defined") return $"{name} is fully defined";
        var free = c.Items("free").Select(x => x.GetString()).ToList();
        return $"{name} is under defined ({c.Num("degrees_of_freedom") ?? free.Count:0} degrees of freedom{(free.Count > 0 ? ": " + string.Join(", ", free) : "")})";
    }

    /// <summary>MCP tool <c>create_new_assembly</c>.</summary>
    [McpServerTool(Name = "create_new_assembly"), Description(
        "Create a new assembly document (FreeCAD's Assembly workbench) and make it active. FreeCAD links parts from other files only " +
        "into a saved assembly, so give path to save it straight away (or save it with save_document before insert_component). " +
        "Save each part with save_document before inserting it.")]
    public Task<string> NewAssembly(
        [Description("Document name (default \"Assembly\")")] string name = "Assembly",
        [Description("Absolute path to save the new assembly to (.FCStd is added if missing). Refused if a file is already there.")] string? path = null)
        => Reply.Do(async () =>
    {
        var r = await fc.Call("create_new_assembly", new { name, path });
        return ($"Created assembly '{r.Str("label")}'{(r.Str("file") is { } f ? $", saved to {f}" : "; save it (save_document with a path) before inserting parts")}.", r);
    });

    /// <summary>MCP tool <c>insert_component</c>.</summary>
    [McpServerTool(Name = "insert_component"), Description(
        "Insert a saved part (.FCStd, one body) or a saved assembly (a subassembly) into the active assembly as a component, with " +
        "its origin at (x, y, z) in the assembly." +
        Rotation + " The same part can be inserted several times (Pin-1, Pin-2...). The first component is fixed in place; later ones " +
        "float until mated (fixed_in_place overrides either). A subassembly is rigid: it moves as one, its parts held as its own " +
        "mates left them, and its faces and edges are numbered across its parts. The assembly must be saved first. Then place it with add_mate (preferred) " +
        "or move_component, and check with check_assembly. Insert only parts you trust: FreeCAD opens the part's file, and a FreeCAD " +
        "file can hold scripted objects that run when it opens.")]
    public Task<string> Insert(
        [Description("Absolute path of the saved part (.FCStd)")] string path,
        double x = 0, double y = 0, double z = 0,
        [Description("Turn about the assembly X axis, degrees (applied first)")] double rotate_x = 0,
        [Description("Turn about the assembly Y axis, degrees (applied second)")] double rotate_y = 0,
        [Description("Turn about the assembly Z axis, degrees (applied last)")] double rotate_z = 0,
        [Description("true to fix it in place, false to let it float. Default: the first component is fixed, the rest float")] bool? fixed_in_place = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("insert_component", new { path, x, y, z, rotate_x, rotate_y, rotate_z, fixed_in_place, document, unit });
        return ($"Inserted {(r.Str("kind") == "subassembly" ? "subassembly " : "")}{r.Str("component")} ({r.Num("faces"):0} faces).{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>move_component</c>.</summary>
    [McpServerTool(Name = "move_component"), Description(
        "Move or turn a component of the active assembly: its origin goes to (x, y, z)." + Rotation + " Omitted values keep the current " +
        "ones (from list_components). Also fixes it in place or frees it (fixed_in_place). Mates win over a move: a mated component goes " +
        "back where its mates hold it, so remove the mate or use add_mate to place it.")]
    public Task<string> Move(
        [Description(Component)] string component,
        double? x = null, double? y = null, double? z = null,
        [Description("Turn about the assembly X axis, degrees (applied first)")] double? rotate_x = null,
        [Description("Turn about the assembly Y axis, degrees (applied second)")] double? rotate_y = null,
        [Description("Turn about the assembly Z axis, degrees (applied last)")] double? rotate_z = null,
        [Description("true to fix it in place, false to let it float")] bool? fixed_in_place = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("move_component", new { component, x, y, z, rotate_x, rotate_y, rotate_z, fixed_in_place, document, unit });
        return ($"Moved {r.Str("component")}: {Placed(r)}.{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>list_components</c>.</summary>
    [McpServerTool(Name = "list_components"), Description(
        "List the components of the active assembly: name (use it in the other assembly tools), part and file, whether it is fixed in " +
        "place, definition (fully_defined, or under_defined with its degrees of freedom and the motions still free, such as \"turn about " +
        "Z\"), and pose: its origin in the assembly and rotation (degrees about X, then Y, then Z).")]
    public Task<string> List(
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("list_components", new { document, unit });
        var comps = r.Items("components").ToList();
        return ($"{comps.Count} component(s){(comps.Count > 0 ? ": " + string.Join("; ", comps.Select(Placed)) : "")}.", r);
    });

    /// <summary>MCP tool <c>get_component_faces</c>.</summary>
    [McpServerTool(Name = "get_component_faces"), Description(
        "List the faces of a component in the active assembly, numbered for add_mate (face: n), in assembly coordinates: type (plane, " +
        "cylinder, cone, sphere, torus, spline), area, a point on the face, the outward normal of a flat face, and the axis, a point on " +
        "the axis (center) and radius of a cylinder. With edges, also its edges, numbered for add_mate (edge: n): type (line, circle, " +
        "ellipse, spline), length, midpoint, a line's direction, a circle's center, axis and radius. In a subassembly, faces and edges " +
        "are numbered across its parts, and each names its part. Use it to pick, for example, the hole of one part and the shaft of " +
        "another for a concentric mate. Points change as components move; numbers do not.")]
    public Task<string> Faces(
        [Description(Component)] string component,
        [Description("Only faces of this type: plane | cylinder | cone | sphere | torus | spline. Omit for all")] string? face_type = null,
        [Description("Also list the edges (default false)")] bool edges = false,
        [Description("Only edges of this type: line | circle | ellipse | spline (lists edges)")] string? edge_type = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_component_faces", new { component, face_type, edges, edge_type, document, unit });
        string msg = $"{r.Num("count"):0} of {r.Num("total"):0} face(s) of {r.Str("component")}";
        if (r.Num("edge_count") is { } ec) msg += $"; {ec:0} of {r.Num("edge_total"):0} edge(s)";
        return (msg + ".", r);
    });

    /// <summary>MCP tool <c>add_mate</c>.</summary>
    [McpServerTool(Name = "add_mate"), Description(
        "Mate two components of the active assembly by a face of each (component and face number from get_component_faces, or a point " +
        "on the face), by an edge (edge number from get_component_faces with edges, or edge_point on it), or by a component's origin " +
        "planes (plane: XY, XZ, YZ) and axes (axis: X, Y, Z), for a part with no usable faces such as a swept spring. An origin plane " +
        "works like a flat face, an origin axis or a straight edge like a cylinder's axis, and a circular edge like either: its " +
        "plane for coincident and distance, its axis for concentric. Types: coincident (two flat faces flush), concentric (two cylinders on one axis: a shaft in a hole; " +
        "lock_rotation also stops it turning about the axis), tangent (a flat face against a cylinder), distance (two flat faces " +
        "distance apart; flip puts the second on the other side of the first), parallel and perpendicular (flat faces or cylinder " +
        "axes), angle (degrees between them). alignment is aligned (normals the same way), anti_aligned (opposed: two parts face to " +
        "face) or closest (default). The component not yet held moves. A mate FreeCAD cannot solve, or that does not hold with the " +
        "other mates, is undone and the call fails. A part is fully placed once it reports fully_defined: for a pin in a hole, " +
        "concentric with lock_rotation and a coincident face; for a block, three coincident faces.")]
    public Task<string> AddMate(
        [Description("coincident | concentric | parallel | perpendicular | tangent | distance | angle")] string type,
        [Description("The first side")] MateRef first,
        [Description("The second side")] MateRef second,
        [Description("distance: the gap between the two faces, in the length unit")] double? distance = null,
        [Description("angle: degrees between the two faces (or axes), 0-180")] double? angle = null,
        [Description("distance: put the second face on the other side of the first")] bool flip = false,
        [Description("aligned | anti_aligned | closest (default)")] string alignment = "closest",
        [Description("concentric: also stop it turning about the shared axis")] bool lock_rotation = false,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("add_mate", new { type, first, second, distance, angle, flip, alignment, lock_rotation, document, unit });
        var placed = r.Items("placement").Select(Placed).ToList();
        return ($"Added {r.Str("mate")} ({r.Str("freecad_joint")} joint) between {string.Join(" and ", r.Items("components").Select(c => c.GetString()))}. " +
                $"{string.Join("; ", placed)}.", r);
    });

    /// <summary>MCP tool <c>edit_mate</c>.</summary>
    [McpServerTool(Name = "edit_mate"), Description(
        "Change the distance of a distance mate or the angle of an angle mate in the active assembly (names from check_assembly). If the " +
        "new value does not hold with the other mates, the old value is put back and the call fails. To change the type, the faces or " +
        "the side, remove the mate (remove_from_assembly) and add it again.")]
    public Task<string> EditMate(
        [Description("Mate name, e.g. Distance1 or Angle1")] string name,
        [Description("distance mate: the new distance, in the length unit")] double? distance = null,
        [Description("angle mate: the new angle, degrees 0-180")] double? angle = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("edit_mate", new { name, distance, angle, document, unit });
        string shown = distance is not null ? $"{r.Num("distance"):0.####} {r.Unit()}" : $"{r.Num("angle"):0.####}°";
        return ($"{r.Str("mate")} set to {shown}. {string.Join("; ", r.Items("placement").Select(Placed))}.", r);
    });

    /// <summary>MCP tool <c>remove_from_assembly</c>.</summary>
    [McpServerTool(Name = "remove_from_assembly"), Description(
        "Remove components or mates from the active assembly by name (from list_components and check_assembly). Removing a component " +
        "also removes its mates; the part files are not touched.")]
    public Task<string> Remove(
        [Description("Component names (Pin-1) and mate names (Concentric1)")] string[] names,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("remove_from_assembly", new { names, document });
        int comps = r.Items("components").Count(), mates = r.Items("mates").Count(), with = r.Items("mates_removed_with_components").Count();
        return ($"Removed {comps} component(s) and {mates} mate(s){(with > 0 ? $"; {with} mate(s) of the removed components went with them" : "")}.", r);
    });

    /// <summary>MCP tool <c>check_assembly</c>.</summary>
    [McpServerTool(Name = "check_assembly"), Description(
        "One-call check of the active assembly: whether FreeCAD's solver succeeds; each component's definition (fully_defined, or " +
        "under_defined with the motions still free) and whether it is fixed; every mate with its components and faces and whether it " +
        "holds; interferences (pairs of components whose solids overlap, with the overlap volume); total volume, mass (when every part " +
        "has a material) and bounding box. A finished assembly has every component fully defined, every mate holding and no " +
        "interferences unless they are intended (a press fit).")]
    public Task<string> Check(
        [Description("Look for interferences (default true; slower on large assemblies)")] bool interference = true,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("check_assembly", new { interference, document, unit });
        string msg = $"{r.Num("component_count"):0} component(s): {r.Num("fully_defined"):0} fully defined, {r.Num("under_defined"):0} under defined; " +
                     $"{r.Items("mates").Count()} mate(s), {r.Num("mates_not_holding"):0} not holding";
        msg += r.Num("interference_count") is { } n ? $"; {n:0} interference(s)." : ".";
        if (r.Str("solver") is { } s && s != "ok") msg += $" Solver: {s}.";
        return (msg, r);
    });
}

/// <summary>One side of a mate: a face or an edge of a component (by number or by a point on it), or one of its origin planes or axes.</summary>
public sealed record MateRef(
    [property: Description("Component name from list_components, e.g. Plate-1")] string component,
    [property: Description("Face number from get_component_faces")] int? face = null,
    [property: Description("Or a point [x, y, z] on the face, in the length unit, within 0.5 mm of it")] double[]? point = null,
    [property: Description("Or an edge number from get_component_faces with edges: a straight edge (concentric, parallel, perpendicular, angle) or a circular one (those, coincident and distance)")] int? edge = null,
    [property: Description("Or a point [x, y, z] on the edge, in the length unit, within 0.5 mm of it")] double[]? edge_point = null,
    [property: Description("Or the component's origin plane: XY | XZ | YZ (coincident, distance, parallel, perpendicular, angle)")] string? plane = null,
    [property: Description("Or the component's origin axis: X | Y | Z (concentric, parallel, perpendicular, angle)")] string? axis = null);
