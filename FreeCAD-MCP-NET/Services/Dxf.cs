using System.Globalization;

namespace FreeCAD_MCP_NET.Services;

/// <summary>One drawing entity as the file has it, for read_dxf's listing.</summary>
public sealed class DxfEntity
{
    /// <summary>LINE, ARC, CIRCLE, LWPOLYLINE or POLYLINE.</summary>
    public string Kind = "";
    /// <summary>The entity's layer.</summary>
    public string Layer = "0";
    /// <summary>Start (or centre, or a polyline's first point) and end (or last point).</summary>
    public double X1, Y1, X2, Y2;
    /// <summary>A circle's or arc's radius, and an arc's start and end angles in degrees, counter-clockwise.</summary>
    public double Radius, A0, A1;
}

/// <summary>A line or arc of the drawing, a polyline split into its pieces. Arcs run counter-clockwise from (X1, Y1) to (X2, Y2).</summary>
public sealed record DxfSegment(bool IsArc, double X1, double Y1, double X2, double Y2, double Cx, double Cy, double R, double A0, double A1,
    double MinX, double MinY, double MaxX, double MaxY, string Layer = "0");

/// <summary>Segments joined end to end: an outline when closed.</summary>
public sealed record DxfLoop(bool Closed, int Count, double MinX, double MinY, double MaxX, double MaxY, List<DxfSegment> Members);

/// <summary>What a DXF file holds, in its own units.</summary>
public sealed class DxfModel
{
    /// <summary>The DXF version, and the drawing's unit by name.</summary>
    public string Version = "unknown", UnitsName = "unitless";
    /// <summary>Millimetres in one drawing unit; null when the file does not say.</summary>
    public double? UnitsToMm;
    /// <summary>Layers in the file's table.</summary>
    public List<string> Layers = [];
    /// <summary>The lines, arcs, circles and polylines.</summary>
    public List<DxfEntity> Entities = [];
    /// <summary>How many of each entity type not read (splines, text, dimensions ...).</summary>
    public Dictionary<string, int> OtherCounts = [];
    /// <summary>Every line and arc, polylines split.</summary>
    public List<DxfSegment> Segments = [];
    /// <summary>The drawing's extent.</summary>
    public double MinX = double.MaxValue, MinY = double.MaxValue, MaxX = double.MinValue, MaxY = double.MinValue;
    /// <summary>Whether there is any geometry.</summary>
    public bool HasBox => MinX <= MaxX;
    /// <summary>Millimetres per drawing unit, taking a file without units as millimetres.</summary>
    public double Mm => UnitsToMm ?? 1.0;

    internal void Extend(double x, double y) { MinX = Math.Min(MinX, x); MaxX = Math.Max(MaxX, x); MinY = Math.Min(MinY, y); MaxY = Math.Max(MaxY, y); }
}

/// <summary>
/// A small ASCII DXF reader for 2D outlines: LINE, ARC, CIRCLE, LWPOLYLINE and POLYLINE (bulges become arcs). Arcs and circles
/// drawn with their extrusion direction reversed (mirrored, as some CAD programs write them) are turned the right way round.
/// Other entities are counted, not read.
/// </summary>
public static class DxfParser
{
    /// <summary>The largest file read.</summary>
    public const long MaxFileBytes = 50L * 1024 * 1024;

    static readonly Dictionary<int, (string Name, double Mm)> UnitTable = new()
    {
        [1] = ("inches", 25.4), [2] = ("feet", 304.8), [4] = ("millimetres", 1), [5] = ("centimetres", 10), [6] = ("metres", 1000),
        [10] = ("yards", 914.4), [13] = ("microns", 0.001), [14] = ("decimetres", 100),
    };

    static readonly Dictionary<string, string> Versions = new()
    {
        ["AC1006"] = "R10", ["AC1009"] = "R12", ["AC1012"] = "R13", ["AC1014"] = "R14", ["AC1015"] = "R2000", ["AC1018"] = "R2004",
        ["AC1021"] = "R2007", ["AC1024"] = "R2010", ["AC1027"] = "R2013", ["AC1032"] = "R2018",
    };

    /// <summary>Checks the path names a DXF file that can be read, with errors worded for the user.</summary>
    public static void CheckPath(string? path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path)) throw new FreeCadException("Give the absolute path of a .dxf file.", "bad_request");
        if (path.EndsWith(".dwg", StringComparison.OrdinalIgnoreCase))
            throw new FreeCadException("DWG is a closed binary format that cannot be read here. Save it as DXF (FreeCAD, LibreCAD, AutoCAD and most CAD programs can) and pass the .dxf.", "bad_request");
        if (!path.EndsWith(".dxf", StringComparison.OrdinalIgnoreCase)) throw new FreeCadException("The file must be a .dxf.", "bad_request");
        if (!File.Exists(path)) throw new FreeCadException($"File not found: {path}", "bad_request");
        if (new FileInfo(path).Length > MaxFileBytes) throw new FreeCadException("The DXF is larger than 50 MB.", "bad_request");
    }

    static double Num(string s) => double.TryParse(s.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v)
        ? v : throw new FreeCadException($"The DXF has a number that cannot be read: '{s.Trim()}'.", "bad_request");

    /// <summary>Reads the file.</summary>
    public static DxfModel Parse(string path)
    {
        string[] lines = File.ReadAllLines(path);
        if (lines.Length > 0 && lines[0].StartsWith("AutoCAD Binary DXF", StringComparison.Ordinal))
            throw new FreeCadException("This is a binary DXF; only ASCII DXF can be read. Save it again as ASCII DXF.", "bad_request");
        var pairs = new List<(int Code, string Value)>(lines.Length / 2);
        for (int i = 0; i + 1 < lines.Length; i += 2)
            if (int.TryParse(lines[i].Trim(), out int code)) pairs.Add((code, lines[i + 1].Trim()));
        if (pairs.Count == 0) throw new FreeCadException("This does not look like an ASCII DXF file.", "bad_request");

        var m = new DxfModel();
        string section = "";
        for (int i = 0; i < pairs.Count; i++)
        {
            var (code, val) = pairs[i];
            if (code == 0 && val == "SECTION" && i + 1 < pairs.Count) { section = pairs[i + 1].Value; i++; continue; }
            if (code == 0 && val == "ENDSEC") { section = ""; continue; }

            if (section == "HEADER" && code == 9)
            {
                string? v = i + 1 < pairs.Count ? pairs[i + 1].Value : null;
                if (val == "$ACADVER" && v is not null) m.Version = Versions.TryGetValue(v, out var n) ? $"{n} ({v})" : v;
                else if (val == "$INSUNITS" && int.TryParse(v, out int u) && UnitTable.TryGetValue(u, out var ut)) { m.UnitsName = ut.Name; m.UnitsToMm = ut.Mm; }
            }
            else if (section == "TABLES" && code == 0 && val == "LAYER")
            {
                for (int j = i + 1; j < pairs.Count && pairs[j].Code != 0; j++)
                    if (pairs[j].Code == 2 && !m.Layers.Contains(pairs[j].Value)) m.Layers.Add(pairs[j].Value);
            }
            else if (section == "ENTITIES" && code == 0)
            {
                int end = i + 1;
                while (end < pairs.Count && pairs[end].Code != 0) end++;
                int next = ReadEntity(m, val, pairs, i + 1, end);
                i = next - 1;
            }
        }
        return m;
    }

    /// <summary>Reads one entity from pairs [from, to); returns where the next entity starts.</summary>
    static int ReadEntity(DxfModel m, string kind, List<(int Code, string Value)> p, int from, int to)
    {
        double D(int code, double def = 0) { for (int i = from; i < to; i++) if (p[i].Code == code) return Num(p[i].Value); return def; }
        string layer = "0";
        for (int i = from; i < to; i++) if (p[i].Code == 8) { layer = p[i].Value; break; }
        bool mirrored = D(230, 1) < 0;   // extrusion (0, 0, -1): the entity's x runs the other way

        switch (kind)
        {
            case "LINE":
                AddLine(m, layer, D(10), D(20), D(11), D(21));
                return to;
            case "CIRCLE":
            {
                double cx = mirrored ? -D(10) : D(10), cy = D(20), r = D(40);
                if (r <= 0) return to;
                m.Entities.Add(new DxfEntity { Kind = kind, Layer = layer, X1 = cx, Y1 = cy, Radius = r });
                m.Extend(cx - r, cy - r); m.Extend(cx + r, cy + r);
                return to;
            }
            case "ARC":
            {
                double cx = D(10), cy = D(20), r = D(40), a0 = D(50), a1 = D(51);
                if (mirrored) (cx, a0, a1) = (-cx, 180 - a1, 180 - a0);
                if (r <= 0) return to;
                m.Entities.Add(new DxfEntity { Kind = kind, Layer = layer, X1 = cx, Y1 = cy, Radius = r, A0 = a0, A1 = a1 });
                AddArcSegment(m, layer, cx, cy, r, a0, a1);
                return to;
            }
            case "LWPOLYLINE":
            {
                var pts = new List<(double X, double Y, double Bulge)>();
                bool closed = false;
                for (int i = from; i < to; i++)
                {
                    if (p[i].Code == 70) closed = ((int)Num(p[i].Value) & 1) == 1;
                    else if (p[i].Code == 10) pts.Add((Num(p[i].Value), 0, 0));
                    else if (p[i].Code == 20 && pts.Count > 0) pts[^1] = (pts[^1].X, Num(p[i].Value), pts[^1].Bulge);
                    else if (p[i].Code == 42 && pts.Count > 0) pts[^1] = (pts[^1].X, pts[^1].Y, Num(p[i].Value));
                }
                if (mirrored) pts = pts.Select(q => (-q.X, q.Y, -q.Bulge)).ToList();
                AddPolyline(m, layer, "LWPOLYLINE", pts, closed);
                return to;
            }
            case "POLYLINE":
            {
                // old style: a POLYLINE header, then VERTEX entities, then SEQEND
                bool closed = false;
                for (int i = from; i < to; i++) if (p[i].Code == 70) closed = ((int)Num(p[i].Value) & 1) == 1;
                var pts = new List<(double X, double Y, double Bulge)>();
                int j = to;
                while (j < p.Count)
                {
                    if (p[j].Code == 0 && p[j].Value == "SEQEND") { j++; break; }
                    if (p[j].Code == 0 && p[j].Value == "VERTEX")
                    {
                        double x = 0, y = 0, b = 0; j++;
                        for (; j < p.Count && p[j].Code != 0; j++)
                        {
                            if (p[j].Code == 10) x = Num(p[j].Value); else if (p[j].Code == 20) y = Num(p[j].Value); else if (p[j].Code == 42) b = Num(p[j].Value);
                        }
                        pts.Add((x, y, b));
                    }
                    else if (p[j].Code == 0) break;   // a POLYLINE with no SEQEND: stop at the next entity
                    else j++;
                }
                if (mirrored) pts = pts.Select(q => (-q.X, q.Y, -q.Bulge)).ToList();
                AddPolyline(m, layer, "POLYLINE", pts, closed);
                while (j < p.Count && p[j].Code != 0) j++;
                return j;
            }
            case "VERTEX": case "SEQEND": return to;
            default:
                m.OtherCounts[kind] = m.OtherCounts.GetValueOrDefault(kind) + 1;
                return to;
        }
    }

    static void AddLine(DxfModel m, string layer, double x1, double y1, double x2, double y2)
    {
        m.Entities.Add(new DxfEntity { Kind = "LINE", Layer = layer, X1 = x1, Y1 = y1, X2 = x2, Y2 = y2 });
        m.Extend(x1, y1); m.Extend(x2, y2);
        if (Math.Abs(x2 - x1) + Math.Abs(y2 - y1) > 1e-12)
            m.Segments.Add(new DxfSegment(false, x1, y1, x2, y2, 0, 0, 0, 0, 0, Math.Min(x1, x2), Math.Min(y1, y2), Math.Max(x1, x2), Math.Max(y1, y2), layer));
    }

    static void AddArcSegment(DxfModel m, string layer, double cx, double cy, double r, double a0, double a1)
    {
        double s = a0 * Math.PI / 180, e = a1 * Math.PI / 180;
        while (e <= s) e += 2 * Math.PI;
        double x1 = cx + r * Math.Cos(s), y1 = cy + r * Math.Sin(s), x2 = cx + r * Math.Cos(e), y2 = cy + r * Math.Sin(e);
        double minX = Math.Min(x1, x2), maxX = Math.Max(x1, x2), minY = Math.Min(y1, y2), maxY = Math.Max(y1, y2);
        for (int q = 0; q < 4; q++)   // the quadrant extremes the arc passes through
        {
            double a = q * Math.PI / 2;
            double aa = a + Math.Ceiling((s - a) / (2 * Math.PI)) * 2 * Math.PI;
            if (aa <= e)
            {
                double px = cx + r * Math.Cos(a), py = cy + r * Math.Sin(a);
                minX = Math.Min(minX, px); maxX = Math.Max(maxX, px); minY = Math.Min(minY, py); maxY = Math.Max(maxY, py);
            }
        }
        m.Extend(minX, minY); m.Extend(maxX, maxY);
        m.Segments.Add(new DxfSegment(true, x1, y1, x2, y2, cx, cy, r, s * 180 / Math.PI, e * 180 / Math.PI, minX, minY, maxX, maxY, layer));
    }

    static void AddPolyline(DxfModel m, string layer, string kind, List<(double X, double Y, double Bulge)> pts, bool closed)
    {
        if (pts.Count == 0) return;
        m.Entities.Add(new DxfEntity { Kind = kind, Layer = layer, X1 = pts[0].X, Y1 = pts[0].Y, X2 = pts[^1].X, Y2 = pts[^1].Y });
        int n = closed ? pts.Count : pts.Count - 1;
        for (int i = 0; i < n; i++)
        {
            var a = pts[i]; var b = pts[(i + 1) % pts.Count];
            double chord = Math.Sqrt(Math.Pow(b.X - a.X, 2) + Math.Pow(b.Y - a.Y, 2));
            if (chord < 1e-12) continue;   // repeated vertex
            if (Math.Abs(a.Bulge) < 1e-12)
            {
                m.Extend(a.X, a.Y); m.Extend(b.X, b.Y);
                m.Segments.Add(new DxfSegment(false, a.X, a.Y, b.X, b.Y, 0, 0, 0, 0, 0, Math.Min(a.X, b.X), Math.Min(a.Y, b.Y), Math.Max(a.X, b.X), Math.Max(a.Y, b.Y), layer));
                continue;
            }
            // bulge = tan(sweep / 4); positive turns counter-clockwise
            double sweep = 4 * Math.Atan(a.Bulge);
            double r = chord / (2 * Math.Sin(Math.Abs(sweep) / 2));
            double mx = (a.X + b.X) / 2, my = (a.Y + b.Y) / 2;
            double h = r * Math.Cos(Math.Abs(sweep) / 2) * Math.Sign(a.Bulge) * (Math.Abs(sweep) > Math.PI ? -1 : 1);
            double dx = (b.X - a.X) / chord, dy = (b.Y - a.Y) / chord;
            double cx = mx - dy * h, cy = my + dx * h;
            double a0 = Math.Atan2(a.Y - cy, a.X - cx) * 180 / Math.PI, a1 = Math.Atan2(b.Y - cy, b.X - cx) * 180 / Math.PI;
            if (a.Bulge < 0) (a0, a1) = (a1, a0);
            AddArcSegment(m, layer, cx, cy, r, a0, a1);
        }
    }

    /// <summary>Groups segments that share end points (within 0.001 drawing units) into contours, each closed when every end
    /// point is shared, with its members in drawing order.</summary>
    public static List<DxfLoop> Loops(List<DxfSegment> segs)
    {
        var parent = Enumerable.Range(0, segs.Count).ToArray();
        int Find(int a) { while (parent[a] != a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; }
        var nodes = new Dictionary<(long, long), List<int>>();
        static (long, long) Key(double x, double y) => ((long)Math.Round(x * 1000), (long)Math.Round(y * 1000));
        for (int i = 0; i < segs.Count; i++)
            foreach (var key in new[] { Key(segs[i].X1, segs[i].Y1), Key(segs[i].X2, segs[i].Y2) })
            {
                if (!nodes.TryGetValue(key, out var l)) nodes[key] = l = [];
                l.Add(i);
                if (l.Count > 1) parent[Find(i)] = Find(l[0]);
            }
        var result = new List<DxfLoop>();
        foreach (var grp in Enumerable.Range(0, segs.Count).GroupBy(Find))
        {
            var members = grp.ToList();
            var set = members.ToHashSet();
            bool closed = nodes.Values.Where(l => set.Contains(l[0])).All(l => l.Count % 2 == 0);
            result.Add(new DxfLoop(closed, members.Count, members.Min(i => segs[i].MinX), members.Min(i => segs[i].MinY),
                members.Max(i => segs[i].MaxX), members.Max(i => segs[i].MaxY), members.Select(i => segs[i]).ToList()));
        }
        return result;
    }
}
