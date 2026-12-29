using System.Text.Json;
using ModelContextProtocol;

namespace FreeCAD_MCP_NET.Services;

/// <summary>
/// The shape of every tool reply, as in the SolidWorks server: <c>[SUCCESS] message</c> and the details as JSON. A failure
/// becomes an MCP error (isError), with FreeCAD's own wording.
/// </summary>
public static class Reply
{
    static readonly JsonSerializerOptions Json = new() { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    /// <summary>Runs a tool body and formats its message and details; failures become MCP errors.</summary>
    public static async Task<string> Do(Func<Task<(string Message, object? Data)>> action)
    {
        try
        {
            var (message, data) = await action();
            return Ok(message, data);
        }
        catch (McpException) { throw; }
        catch (FreeCadException e) { throw new McpException(e.Message); }
        catch (Exception e) { throw new McpException($"{e.GetType().Name}: {e.Message}"); }
    }

    /// <summary>A success reply.</summary>
    public static string Ok(string message, object? data = null)
        => "[SUCCESS] " + message + (data is null ? "" : "\nDetails: " + JsonSerializer.Serialize(data, Json));
}

/// <summary>Reading fields from an add-on result.</summary>
public static class JsonFields
{
    /// <summary>A text field, or null.</summary>
    public static string? Str(this JsonElement e, string name)
        => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;

    /// <summary>A number field, or null.</summary>
    public static double? Num(this JsonElement e, string name)
        => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetDouble() : null;

    /// <summary>A true/false field, or null.</summary>
    public static bool? Bool(this JsonElement e, string name)
        => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind is JsonValueKind.True or JsonValueKind.False
            ? v.GetBoolean() : null;

    /// <summary>A list field's items (none when missing).</summary>
    public static IEnumerable<JsonElement> Items(this JsonElement e, string name)
        => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Array ? v.EnumerateArray() : [];

    /// <summary>The unit of a reply's lengths ("mm", "in" ...).</summary>
    public static string Unit(this JsonElement e) => e.Str("unit") ?? "mm";

    /// <summary>The add-on's notes, joined for a reply, or "".</summary>
    public static string Notes(this JsonElement e)
    {
        var notes = e.Items("notes").Select(n => n.GetString()).Where(n => !string.IsNullOrEmpty(n)).ToList();
        return notes.Count == 0 ? "" : " " + string.Join(" ", notes);
    }
}
