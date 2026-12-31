using System.Text.Json;
using System.Text.Json.Nodes;

namespace FreeCAD_MCP_NET.Services;

/// <summary>
/// Makes the tool schemas sent in tools/list shorter. The SDK writes every optional C# parameter (<c>string? x = null</c>) as
/// <c>"type":["string","null"],"default":null</c>; leaving it out of <c>required</c> already says it is optional, so this turns it
/// into <c>"type":"string"</c>. Over about 220 parameters that is some 1,500 tokens a client pays on every request. Arguments
/// are read as before: a missing one still takes its C# default.
/// </summary>
public static class SchemaTrim
{
    /// <summary>The schema without null types and null defaults.</summary>
    public static JsonElement Trim(JsonElement schema)
    {
        var node = JsonNode.Parse(schema.GetRawText());
        Visit(node);
        return JsonSerializer.SerializeToElement(node);
    }

    static void Visit(JsonNode? node)
    {
        switch (node)
        {
            case JsonObject obj:
                if (obj["type"] is JsonArray types)
                {
                    var rest = types.Where(t => t?.GetValue<string>() != "null").Select(t => t!.GetValue<string>()).ToList();
                    if (rest.Count != types.Count)
                        obj["type"] = rest.Count == 1 ? JsonValue.Create(rest[0]) : new JsonArray([.. rest.Select(t => (JsonNode)JsonValue.Create(t)!)]);
                }
                if (obj.TryGetPropertyValue("default", out var d) && d is null)
                    obj.Remove("default");
                foreach (var (_, child) in obj.ToList())
                    Visit(child);
                break;
            case JsonArray array:
                foreach (var child in array)
                    Visit(child);
                break;
        }
    }
}
