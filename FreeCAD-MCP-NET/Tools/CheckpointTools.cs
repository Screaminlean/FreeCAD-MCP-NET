using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Checkpoints: named points in a document's undo history, to roll back to when later steps go wrong.</summary>
[McpServerToolType]
public sealed class CheckpointTools(FreeCadSession fc)
{
    const string Limit =
        "FreeCAD keeps the last 20 undo steps unless 'Maximum Undo/Redo steps' is raised under Preferences > General > Document, " +
        "so a checkpoint can be rolled back to only while fewer steps than that follow it.";

    /// <summary>MCP tool <c>create_checkpoint</c>.</summary>
    [McpServerTool(Name = "create_checkpoint"), Description(
        "Record the document's current state under a name, so rollback_to_checkpoint can return to it if later steps go wrong. " +
        "Take one before a multi-step change (sketch, extrude, cut, fillet, edits, suppress_features...). Reusing a name replaces " +
        "that checkpoint. A checkpoint is a point in FreeCAD's undo history: it lasts until the document is closed or FreeCAD " +
        "stops. " + Limit)]
    public Task<string> Create(
        [Description("Checkpoint name, e.g. 'before-holes'")] string name = "checkpoint",
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("create_checkpoint", new { name, document, unit });
        return ($"Checkpoint '{r.Str("checkpoint")}' saved for {r.Str("document")}: {r.Num("features")} feature(s), " +
                $"volume {r.Num("volume"):0.###} {r.Unit()}³.{r.Notes()}", r);
    });

    /// <summary>MCP tool <c>list_checkpoints</c>.</summary>
    [McpServerTool(Name = "list_checkpoints"), Description(
        "List the document's checkpoints, oldest first, with how many undo steps have been made since each, and whether rollback " +
        "can still reach it.")]
    public Task<string> List([Description(Docs.Unit)] string? unit = null, [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("list_checkpoints", new { document, unit });
        var all = r.Items("checkpoints").ToList();
        var gone = all.Where(c => c.TryGetProperty("reachable", out var v) && !v.GetBoolean()).Select(c => c.Str("name")).ToList();
        return ($"{all.Count} checkpoint(s) for {r.Str("document")}." + (gone.Count > 0 ? $" No longer reachable: {string.Join(", ", gone)}." : ""), r);
    });

    /// <summary>MCP tool <c>rollback_to_checkpoint</c>.</summary>
    [McpServerTool(Name = "rollback_to_checkpoint"), Description(
        "Return the document to a checkpoint from create_checkpoint by undoing every step made since it, changes made in FreeCAD's " +
        "window included, so the part is exactly as it was. Checkpoints made after it are discarded; it is kept, so you can roll back " +
        "to it again. If the checkpoint has been undone past, or has dropped off FreeCAD's undo history, nothing is changed and the " +
        "reply says why. " + Limit)]
    public Task<string> Rollback(
        [Description("Name of the checkpoint to return to")] string name = "checkpoint",
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("rollback_to_checkpoint", new { name, document, unit });
        var undone = r.Items("undone").Select(s => s.GetString()).ToList();
        return ($"Rolled back to '{r.Str("checkpoint")}': undid {r.Num("steps_undone")} step(s)" +
                (undone.Count > 0 ? $" ({string.Join(", ", undone)})" : "") +
                $"; volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³.", r);
    });

    /// <summary>MCP tool <c>delete_checkpoint</c>.</summary>
    [McpServerTool(Name = "delete_checkpoint"), Description("Forget a checkpoint. The model is not changed.")]
    public Task<string> Delete(
        [Description("Name of the checkpoint to forget")] string name,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("delete_checkpoint", new { name, document });
        return ($"Checkpoint '{r.Str("deleted")}' deleted.", r);
    });
}
