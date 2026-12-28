namespace FreeCAD_MCP_NET.Services;

/// <summary>
/// The session's length unit: every call to the add-on carries it, unless the tool was given its own <c>unit</c>. The add-on
/// converts the call's lengths to millimetres and its reply's lengths, areas and volumes back. It starts as mm for each session.
/// </summary>
public static class Units
{
    static readonly Dictionary<string, string> Names = new(StringComparer.OrdinalIgnoreCase)
    {
        ["mm"] = "mm", ["millimetre"] = "mm", ["millimetres"] = "mm", ["millimeter"] = "mm", ["millimeters"] = "mm",
        ["cm"] = "cm", ["centimetre"] = "cm", ["centimetres"] = "cm", ["centimeter"] = "cm", ["centimeters"] = "cm",
        ["m"] = "m", ["metre"] = "m", ["metres"] = "m", ["meter"] = "m", ["meters"] = "m",
        ["inch"] = "inch", ["in"] = "inch", ["inches"] = "inch", ["\""] = "inch",
        ["ft"] = "ft", ["feet"] = "ft", ["foot"] = "ft", ["'"] = "ft",
    };

    /// <summary>The unit's short symbol, as replies and feature names use it.</summary>
    public static string Symbol(string unit) => unit == "inch" ? "in" : unit;

    static readonly Dictionary<string, double> MmPer = new() { ["mm"] = 1, ["cm"] = 10, ["m"] = 1000, ["inch"] = 25.4, ["ft"] = 304.8 };

    /// <summary>Millimetres in one of <paramref name="unit"/> (null: the session's unit).</summary>
    public static double Mm(string? unit = null) => MmPer[unit is null ? Default : Parse(unit)];

    /// <summary>The session's unit: mm, cm, m, inch or ft.</summary>
    public static string Default { get; private set; } = "mm";

    /// <summary>The unit's name from what people write ("in", "inches", "Millimetres"), or an error naming the choices.</summary>
    public static string Parse(string? unit)
        => unit is not null && Names.TryGetValue(unit.Trim(), out var name)
            ? name
            : throw new FreeCadException($"Unknown unit '{unit}'. Use mm, cm, m, inch or ft.", "bad_request");

    /// <summary>Makes <paramref name="unit"/> the session's unit and returns its name.</summary>
    public static string SetDefault(string? unit) => Default = Parse(unit);
}
