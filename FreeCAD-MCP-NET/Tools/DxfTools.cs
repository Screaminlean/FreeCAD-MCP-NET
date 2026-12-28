using System.ComponentModel;
using System.Text.Json;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>DXF files: read their exact geometry, turn their outlines into fully defined sketches, and export faces and sketches.</summary>
[McpServerToolType]
public sealed class DxfTools(FreeCadSession fc)
{
    const int MaxContours = 500;
    const int MaxShapes = 2000;

    /// <summary>MCP tool <c>read_dxf</c>.</summary>
    [McpServerTool(Name = "read_dxf"), Description(
        "Read a DXF file and return its exact geometry: DXF version and units, layers, size, entity counts, the contours it forms " +
        "(closed outlines and open chains, with their size and place), and each entity with its coordinates (LINE, ARC, CIRCLE, " +
        "LWPOLYLINE, POLYLINE; other types such as SPLINE, TEXT and DIMENSION are only counted). Far more exact than reading a drawing " +
        "image. Needs no FreeCAD. Then dxf_to_sketch draws it. ASCII DXF only; save a DWG as DXF first.")]
    public Task<string> Read(
        [Description("Absolute path to a .dxf file")] string path,
        [Description(Docs.Unit)] string? unit = null,
        [Description("Most entities to list (default 300; counts, contours and size always cover everything)")] int max_entities = 300)
        => Reply.Do(() =>
    {
        DxfParser.CheckPath(path);
        var m = DxfParser.Parse(path);
        string u = unit is null ? Units.Default : Units.Parse(unit);
        double k = m.Mm / Units.Mm(u);
        double R(double v) => Math.Round(v * k, 6) + 0.0;
        double[] P(double x, double y) => [R(x), R(y)];

        var counts = m.Entities.GroupBy(e => e.Kind).ToDictionary(g => g.Key, g => g.Count());
        foreach (var kv in m.OtherCounts) counts[kv.Key] = counts.GetValueOrDefault(kv.Key) + kv.Value;
        var listed = m.Entities.Take(Math.Clamp(max_entities, 0, 5000)).Select(e =>
        {
            var d = new Dictionary<string, object?> { ["type"] = e.Kind, ["layer"] = e.Layer };
            switch (e.Kind)
            {
                case "LINE": d["start"] = P(e.X1, e.Y1); d["end"] = P(e.X2, e.Y2); break;
                case "CIRCLE": d["center"] = P(e.X1, e.Y1); d["radius"] = R(e.Radius); break;
                case "ARC": d["center"] = P(e.X1, e.Y1); d["radius"] = R(e.Radius); d["start_angle"] = Math.Round(e.A0, 6); d["end_angle"] = Math.Round(e.A1, 6); break;
                default: d["first_point"] = P(e.X1, e.Y1); d["last_point"] = P(e.X2, e.Y2); break;
            }
            return d;
        }).ToList();

        var contours = DxfParser.Loops(m.Segments).Select(l => new
        {
            closed = l.Closed, segments = l.Count, min = P(l.MinX, l.MinY), max = P(l.MaxX, l.MaxY),
            size = new[] { R(l.MaxX - l.MinX), R(l.MaxY - l.MinY) },
        }).ToList();
        contours.AddRange(m.Entities.Where(e => e.Kind == "CIRCLE").Select(e => new
        {
            closed = true, segments = 1, min = P(e.X1 - e.Radius, e.Y1 - e.Radius), max = P(e.X1 + e.Radius, e.Y1 + e.Radius),
            size = new[] { R(2 * e.Radius), R(2 * e.Radius) },
        }));
        int open = contours.Count(c => !c.closed);
        var data = new
        {
            file = Path.GetFileName(path), dxf_version = m.Version, dxf_units = m.UnitsName, unit = Units.Symbol(u),
            units_note = m.UnitsToMm is null ? "The file does not say its units; its numbers are taken as millimetres." : null,
            layers = m.Layers, entity_counts = counts,
            min = m.HasBox ? P(m.MinX, m.MinY) : null, max = m.HasBox ? P(m.MaxX, m.MaxY) : null,
            size = m.HasBox ? new[] { R(m.MaxX - m.MinX), R(m.MaxY - m.MinY) } : null,
            contours, open_contours = open,
            not_read = m.OtherCounts.Count > 0 ? m.OtherCounts : null,
            entities_listed = listed.Count, entities_total = m.Entities.Count, entities = listed,
            angles = "ARC start_angle and end_angle are degrees counter-clockwise from +X",
        };
        string size = m.HasBox ? $" {R(m.MaxX - m.MinX):0.###} x {R(m.MaxY - m.MinY):0.###} {Units.Symbol(u)}," : "";
        string text = $"{Path.GetFileName(path)}:{size} {m.Entities.Count} entit(ies), {contours.Count} contour(s)" +
                      $"{(open > 0 ? $" ({open} open)" : "")}, DXF {m.Version}, units {m.UnitsName}." +
                      (m.OtherCounts.Count > 0 ? $" Not read: {string.Join(", ", m.OtherCounts.Select(kv => $"{kv.Value} {kv.Key}"))}." : "");
        return Task.FromResult((text, (object?)data));
    });

    /// <summary>MCP tool <c>dxf_to_sketch</c>.</summary>
    [McpServerTool(Name = "dxf_to_sketch"), Description(
        "Draw a DXF file's outlines into a sketch (create_sketch or create_sketch_on_face first), fully defined, in one undoable step. " +
        "Rectangles are drawn as rectangles (width and height dimensioned), circles as circles (diameter), and every other contour as " +
        "its lines and arcs joined end to end, each point dimensioned from the sketch origin, so the sketch comes out fully defined. " +
        "DXF units are converted (a file with none is taken as millimetres); DXF x and y become sketch x and y. Then extrude_sketch the " +
        "outline (outlines inside it become holes) or cut_extrude. Use read_dxf first to see what is in the file and on which layers. " +
        "SPLINE, ELLIPSE, TEXT and other entities are not drawn: the reply lists them. If the result would conflict, nothing is drawn.")]
    public Task<string> ToSketch(
        [Description("Absolute path to an ASCII .dxf file")] string path,
        [Description("Sketch name (default: the newest sketch)")] string? sketch = null,
        [Description("Where the sketch origin goes: corner (default: the drawing's lower-left, so sizes read from a corner), center (the drawing's centre) or dxf (the DXF's own origin)")] string origin = "corner",
        [Description("Only the entities on these layers, e.g. [\"0\", \"CUT\"] (default: every layer)")] string[]? layers = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        DxfParser.CheckPath(path);
        var m = DxfParser.Parse(path);
        var wanted = layers is { Length: > 0 } ? layers.Select(l => l.Trim()).ToHashSet(StringComparer.OrdinalIgnoreCase) : null;
        if (wanted is not null && wanted.FirstOrDefault(l => !m.Layers.Contains(l, StringComparer.OrdinalIgnoreCase)) is { } missing
                               && !m.Entities.Any(e => string.Equals(e.Layer, missing, StringComparison.OrdinalIgnoreCase)))
            throw new FreeCadException($"The DXF has no layer '{missing}'. Its layers: {string.Join(", ", m.Layers.DefaultIfEmpty("0"))}.", "bad_request");
        bool Keep(string layer) => wanted is null || wanted.Contains(layer);

        var segments = m.Segments.Where(s => Keep(s.Layer)).ToList();
        var circles = m.Entities.Where(e => e.Kind == "CIRCLE" && Keep(e.Layer)).ToList();
        var loops = DxfParser.Loops(segments);
        if (loops.Count + circles.Count == 0)
            throw new FreeCadException("The DXF has no lines, arcs or circles to draw" + (wanted is null ? "." : " on those layers."), "bad_request");
        if (loops.Count + circles.Count > MaxContours) throw new FreeCadException($"The DXF has more than {MaxContours} contours; split it first.", "bad_request");

        double minX = segments.Select(s => s.MinX).Concat(circles.Select(c => c.X1 - c.Radius)).Min();
        double minY = segments.Select(s => s.MinY).Concat(circles.Select(c => c.Y1 - c.Radius)).Min();
        double maxX = segments.Select(s => s.MaxX).Concat(circles.Select(c => c.X1 + c.Radius)).Max();
        double maxY = segments.Select(s => s.MaxY).Concat(circles.Select(c => c.Y1 + c.Radius)).Max();
        (double ox, double oy) = (origin ?? "corner").Trim().ToLowerInvariant() switch
        {
            "dxf" => (0.0, 0.0),
            "center" or "centre" => ((minX + maxX) / 2, (minY + maxY) / 2),
            "corner" => (minX, minY),
            _ => throw new FreeCadException("origin must be corner, center or dxf.", "bad_request"),
        };
        double mm = m.Mm, tol = 0.001 / mm;   // a micrometre, in drawing units
        double X(double v) => Math.Round((v - ox) * mm, 6) + 0.0;
        double Y(double v) => Math.Round((v - oy) * mm, 6) + 0.0;

        var shapes = new List<Dictionary<string, object>>();
        int rectangles = 0, outlines = 0, chains = 0;
        foreach (var loop in loops)
        {
            if (loop.Closed && IsRectangle(loop, tol))
            {
                shapes.Add(new() { ["type"] = "rectangle", ["x1"] = X(loop.MinX), ["y1"] = Y(loop.MinY), ["x2"] = X(loop.MaxX), ["y2"] = Y(loop.MaxY) });
                rectangles++;
                continue;
            }
            if (loop.Closed) outlines++; else chains++;
            foreach (var s in loop.Members)
                shapes.Add(s.IsArc
                    ? new() { ["type"] = "arc", ["cx"] = X(s.Cx), ["cy"] = Y(s.Cy), ["radius"] = Math.Round(s.R * mm, 6), ["start_angle"] = s.A0, ["end_angle"] = s.A1 }
                    : new() { ["type"] = "line", ["x1"] = X(s.X1), ["y1"] = Y(s.Y1), ["x2"] = X(s.X2), ["y2"] = Y(s.Y2) });
        }
        foreach (var c in circles)
            shapes.Add(new() { ["type"] = "circle", ["x"] = X(c.X1), ["y"] = Y(c.Y1), ["radius"] = Math.Round(c.Radius * mm, 6) });
        if (shapes.Count > MaxShapes) throw new FreeCadException($"The DXF has {shapes.Count} lines, arcs and circles; at most {MaxShapes} can be drawn at once. Split it first.", "bad_request");

        var r = await fc.Call("draw_shapes", new { shapes, sketch, constrain = true, document, unit = "mm" });
        var drawn = new Dictionary<string, int>();
        if (rectangles > 0) drawn["rectangles"] = rectangles;
        if (circles.Count > 0) drawn["circles"] = circles.Count;
        if (outlines > 0) drawn["other_closed_outlines"] = outlines;
        if (chains > 0) drawn["open_chains"] = chains;
        var notes = new List<string>();
        if (m.UnitsToMm is null) notes.Add("The file does not say its units; its numbers were taken as millimetres.");
        if (chains > 0) notes.Add($"{chains} contour(s) are open (their ends do not meet), so they cannot make a solid on their own.");
        if (m.OtherCounts.Count > 0)
            notes.Add($"Not drawn: {string.Join(", ", m.OtherCounts.Select(kv => $"{kv.Value} {kv.Key}"))}. Convert splines and ellipses to arcs or polylines in your CAD program if they are part of the outline.");
        double u = Units.Mm();
        var size = new[] { Math.Round((maxX - minX) * mm / u, 6), Math.Round((maxY - minY) * mm / u, 6) };
        var data = new
        {
            file = Path.GetFileName(path), sketch = r.Str("sketch"), definition = r.Str("definition"),
            degrees_of_freedom = r.Num("degrees_of_freedom"), dxf_units = m.UnitsName, origin, drawn, shapes_drawn = shapes.Count,
            size, unit = Units.Symbol(Units.Default), notes = notes.Count > 0 ? notes : null,
        };
        string what = string.Join(", ", drawn.Select(kv => $"{kv.Value} {kv.Key.Replace('_', ' ')}"));
        return ($"Drew {Path.GetFileName(path)} ({size[0]:0.###} x {size[1]:0.###} {Units.Symbol(Units.Default)}: {what}) into '{r.Str("sketch")}'; " +
                $"it is {r.Str("definition")?.Replace('_', ' ')}.{(notes.Count > 0 ? " " + string.Join(" ", notes) : "")}", data);
    });

    /// <summary>A closed contour of four lines along the axes and nothing else.</summary>
    static bool IsRectangle(DxfLoop loop, double tol)
        => loop.Members.Count == 4 && loop.Members.All(s => !s.IsArc && (Math.Abs(s.X1 - s.X2) <= tol || Math.Abs(s.Y1 - s.Y2) <= tol))
           && loop.MaxX - loop.MinX > tol && loop.MaxY - loop.MinY > tol;

    /// <summary>MCP tool <c>export_dxf</c>.</summary>
    [McpServerTool(Name = "export_dxf"), Description(
        "Export a flat outline to a DXF file (in millimetres), for laser, water-jet or plasma cutting or CAM. By default the largest " +
        "flat face of the part; or the flat face at point (a face 'point' from get_geometry); or a sketch by name. A face is drawn in its " +
        "own plane, seen from outside the part, with its lower-left corner at 0,0; a sketch in its own coordinates. Holes in the face " +
        "come out as their own outlines. Lines, arcs and circles stay exact; other curves become fine polylines. The file is read back " +
        "and summarised so you can check it. An existing file is not replaced unless overwrite is true.")]
    public Task<string> Export(
        [Description("Absolute output path ending in .dxf")] string path,
        [Description("A point [x, y, z] in the length unit on the flat face to export (default: the largest flat face)")] double[]? point = null,
        [Description("Export this sketch instead of a face")] string? sketch = null,
        [Description("Replace the file if it already exists (default false)")] bool overwrite = false,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("export_dxf", new { path, point, sketch, overwrite, document, unit });
        object? readback = null;
        try
        {
            var m = DxfParser.Parse(path);
            var counts = m.Entities.GroupBy(e => e.Kind).ToDictionary(g => g.Key, g => g.Count());
            var loops = DxfParser.Loops(m.Segments);
            readback = new
            {
                dxf_units = m.UnitsName, entity_counts = counts,
                closed_contours = loops.Count(l => l.Closed) + counts.GetValueOrDefault("CIRCLE"), open_contours = loops.Count(l => !l.Closed),
                size_mm = m.HasBox ? new[] { Math.Round(m.MaxX - m.MinX, 6), Math.Round(m.MaxY - m.MinY, 6) } : null,
            };
        }
        catch (Exception e) when (e is FreeCadException or IOException) { readback = new { error = e.Message }; }
        var data = JsonSerializer.Deserialize<Dictionary<string, object?>>(r.GetRawText()) ?? [];
        data["read_back"] = readback;
        return ($"Exported {r.Str("exported")} to {r.Str("file")} ({r.Num("entities")} entities, {r.Items("size_mm").Select(v => v.GetDouble().ToString("0.###")).DefaultIfEmpty("?").Aggregate((a, b) => $"{a} x {b}")} mm).", data);
    });
}
