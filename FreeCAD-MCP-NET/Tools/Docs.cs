namespace FreeCAD_MCP_NET.Tools;

/// <summary>Parameter descriptions that several tools share.</summary>
static class Docs
{
    public const string Name =
        "Optional name for the new feature, as it shows in FreeCAD's model tree. Without one it gets a descriptive " +
        "name from its values (for example \"Pad 10mm\"). A feature given a name also names its sketch (\"Vent\" -> \"Vent Sketch\"). " +
        "Must not already be used in the document.";

    public const string SketchName =
        "Optional name for the new sketch, as it shows in FreeCAD's model tree. Must not already be used in the document.";

    public const string Unit =
        "Length unit for this call: mm, cm, m, inch or ft. Lengths and points given and returned are in it, areas and volumes in " +
        "its square and cube (mass stays kg, density kg/m³, angles degrees). Default: the session's unit from set_units, mm to start with.";

    public const string Document = "Document name (default: the active document).";

    public const string Sketch = "Sketch name (default: the newest sketch that no feature uses yet).";

    public const string Edges =
        "One point [x, y, z] in the length unit on each edge, taken from get_geometry (each edge's 'point'). A point must be within 0.5 mm of its edge.";
}
