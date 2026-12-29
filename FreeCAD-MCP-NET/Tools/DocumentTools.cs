using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Connecting to FreeCAD and working with documents.</summary>
[McpServerToolType]
public sealed class DocumentTools(FreeCadSession fc)
{
    /// <summary>This server's version, set from package.xml at build time, as the add-on reports its own.</summary>
    public static readonly string ServerVersion = typeof(DocumentTools).Assembly.GetName().Version?.ToString(3) ?? "unknown";

    /// <summary>MCP tool <c>get_freecad_info</c>.</summary>
    [McpServerTool(Name = "get_freecad_info"), Description(
        "Check the connection: FreeCAD's version, the add-on's and this server's versions (with a warning if they differ), the open documents and how much of the computer's memory " +
        "FreeCAD is using, with a warning to save and restart when it is more than half. Call this first if anything fails to connect.")]
    public Task<string> Info() => Reply.Do(async () =>
    {
        var r = await fc.Call("status");
        var docs = r.Items("documents").Select(d => new { name = d.Str("label"), document = d.Str("document"), file = d.Str("file"),
                                                         active = d.GetProperty("active").GetBoolean() }).ToList();
        var proc = r.TryGetProperty("freecad_process", out var p) ? p : default;
        var memory = proc.Num("memory_mb") is { } mb ? $" FreeCAD is using {mb / 1024:0.0} GB of {proc.Num("computer_memory_mb") / 1024:0.0} GB." : "";
        var warning = r.Str("warning") is { } w ? " WARNING: " + w : "";
        var addon = r.Str("addon_version");
        var mismatch = addon != ServerVersion
            ? $" WARNING: the add-on is version {addon} but this server is {ServerVersion}; install both from the same release, or tools may fail."
            : "";
        return ($"Connected to FreeCAD {r.Str("freecad_version")} (add-on {addon}, server {ServerVersion}, port {fc.Options.Port}). " +
                $"{docs.Count} document(s) open.{memory}{warning}{mismatch}", new { freecad = r.Str("freecad_version"), addon, server = ServerVersion,
                                                        versions_match = mismatch.Length == 0,
                                                        gui = r.GetProperty("gui").GetBoolean(), documents = docs,
                                                        freecad_process = proc.ValueKind == JsonValueKind.Object ? (object)proc : null,
                                                        warning = r.Str("warning") });
    });

    /// <summary>MCP tool <c>create_new_part</c>.</summary>
    [McpServerTool(Name = "create_new_part"), Description("Create a new, empty part document and make it active. Sketches and features go into its body, which the first sketch creates.")]
    public Task<string> NewPart([Description("Document name (default \"Part\")")] string name = "Part") => Reply.Do(async () =>
    {
        var r = await fc.Call("new_document", new { name });
        return ($"Created part '{r.Str("label")}'.", r);
    });

    /// <summary>MCP tool <c>open_document</c>.</summary>
    [McpServerTool(Name = "open_document"), Description(
        "Open a FreeCAD file (.FCStd only) and make it active. A file already open is just made active. Open only files you trust: " +
        "a FreeCAD file can hold scripted objects that run when it opens.")]
    public Task<string> Open([Description("Absolute path to the .FCStd file")] string path) => Reply.Do(async () =>
    {
        var r = await fc.Call("open_document", new { path });
        return (r.GetProperty("already_open").GetBoolean() ? $"'{r.Str("label")}' was already open; it is now active." : $"Opened '{r.Str("label")}'.", r);
    });

    /// <summary>MCP tool <c>save_document</c>.</summary>
    [McpServerTool(Name = "save_document"), Description(
        "Save the document. Give path to save it somewhere new (Save As); a document never saved needs one. A different file " +
        "already at path is not replaced unless overwrite is true: ask the user before overwriting.")]
    public Task<string> Save(
        [Description("Absolute path to save to; .FCStd is added if missing. Omit to save in place.")] string? path = null,
        [Description("Replace a different file already at path (default false)")] bool overwrite = false,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("save_document", new { path, overwrite, document });
        return ($"Saved '{r.Str("label")}' to {r.Str("file")}.", r);
    });

    /// <summary>MCP tool <c>close_document</c>.</summary>
    [McpServerTool(Name = "close_document"), Description("Close a document. Unsaved changes are lost unless save=true (which needs a document saved before).")]
    public Task<string> Close([Description(Docs.Document)] string? document = null, [Description("Save first (default false)")] bool save = false) => Reply.Do(async () =>
    {
        var r = await fc.Call("close_document", new { document, save });
        return ($"Closed '{r.Str("closed")}'." + (r.Str("active") is { } a ? $" '{a}' is now active." : ""), r);
    });

    /// <summary>MCP tool <c>list_open_documents</c>.</summary>
    [McpServerTool(Name = "list_open_documents"), Description("List the open documents: each one's file, whether it is a part or an assembly, and which one is active.")]
    public Task<string> List() => Reply.Do(async () =>
    {
        var r = await fc.Call("list_documents");
        var n = r.ValueKind == JsonValueKind.Array ? r.GetArrayLength() : 0;
        return ($"{n} document(s) open.", r);
    });

    /// <summary>MCP tool <c>set_active_document</c>.</summary>
    [McpServerTool(Name = "set_active_document"), Description("Make an open document the active one; tools without a document name work on it.")]
    public Task<string> Activate([Description("Document name")] string document) => Reply.Do(async () =>
    {
        var r = await fc.Call("set_active_document", new { document });
        return ($"'{r.Str("label")}' is now active.", r);
    });

    /// <summary>MCP tool <c>get_document_info</c>.</summary>
    [McpServerTool(Name = "get_document_info"), Description(
        "Details of a document: its file (and whether it is saved and modified), when it was created and last saved, each body with " +
        "its material, volume and mass, the materials used, and how many sketches, features, reference planes, undo steps and " +
        "checkpoints it has. Also reports the session's length unit, and how much of the computer's memory FreeCAD is using, with a " +
        "warning to save and restart when it is more than half. For the part's size and sketch definitions use get_model_summary.")]
    public Task<string> DocInfo(
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("get_document_info", new { document, unit });
        var bodies = r.Items("bodies").Select(b =>
            $"{b.Str("body")} ({b.Str("material") ?? "no material"}" + (b.Num("mass_kg") is { } m ? $", {m:0.######} kg)" : ")")).ToList();
        var file = r.Str("file") is { } f ? $"saved as {f}" + (r.TryGetProperty("modified", out var mod) && mod.GetBoolean() ? ", with unsaved changes" : "") : "not saved yet";
        var data = System.Text.Json.Nodes.JsonNode.Parse(r.GetRawText())!.AsObject();
        data["session_unit"] = Units.Default;
        return ($"'{r.Str("document")}', {file}. {bodies.Count} body(ies){(bodies.Count > 0 ? ": " + string.Join(", ", bodies) : "")}; " +
                $"{r.Num("features")} feature(s), {r.Num("sketches")} sketch(es). Session unit: {Units.Default}." +
                (r.Str("warning") is { } w ? " WARNING: " + w : ""), (object?)data);
    });

    /// <summary>MCP tool <c>set_units</c>.</summary>
    [McpServerTool(Name = "set_units"), Description(
        "Set the length unit for this session: mm (the default), cm, m, inch or ft. Every tool then takes and reports lengths and points " +
        "in it, areas and volumes in its square and cube, and names features in it (\"Pad 0.5in\"). Angles stay degrees, mass kg and " +
        "density kg/m³. Any tool's own unit overrides it for that call. The model itself is unchanged: FreeCAD keeps it in mm.")]
    public Task<string> SetUnits([Description("mm, cm, m, inch or ft")] string unit) => Reply.Do(() =>
    {
        var name = Units.SetDefault(unit);
        return Task.FromResult(($"Lengths are now in {name} ({Units.Symbol(name)}).", (object?)new { unit = name, symbol = Units.Symbol(name) }));
    });
}
