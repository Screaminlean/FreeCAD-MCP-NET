using System.ComponentModel;
using System.Text;
using ModelContextProtocol.Protocol;
using ModelContextProtocol.Server;
using SkiaSharp;
using ModelContextProtocol;
using UglyToad.PdfPig;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>
/// Lets the model see PDF drawings (dimensions, views, notes) without needing poppler or any other external renderer.
/// Rendering uses PDFium (bundled via PDFtoImage); text uses PdfPig.
/// </summary>
[McpServerToolType]
public static class PdfTools
{
    private const int MaxPagesPerCall = 5;
    private const int MaxEdgePixels = 2000;
    private const long MaxFileBytes = 100L * 1024 * 1024;

    /// <summary>MCP tool <c>read_pdf</c>: text and rendered page images of a local PDF. See docs/tools.md.</summary>
    [McpServerTool(Name = "read_pdf"), Description("""
        Read a PDF from the machine running this MCP server: returns each page's text and a rendered image of the page.
        Use this to read engineering drawings, datasheets and specifications before modelling (dimensions, views and
        notes on a drawing are often only legible in the image).

        Args:
            path: Absolute path to a .pdf file.
            pages: Pages to read, 1-based: "1", "2-4", or "1,3,5" (default "1"). At most 5 pages per call.
            dpi: Render resolution (default 150, 50-300). Images are capped at 2000 px on the longest edge, so
                large drawing sheets are rendered at a lower effective dpi; split detail work over several calls
                or raise dpi only for small pages.
            include_images: Return rendered page images (default True). Set False for text only.
            include_text: Return extracted text (default True). Drawings often have little or no text layer.

        Returns:
            The page count, then for each requested page its text and a PNG image.
        """)]
    public static Task<CallToolResult> ReadPdf(
        string path, string pages = "1", int dpi = 150, bool include_images = true, bool include_text = true)
    {
        try
        {
            return Task.FromResult(Read(path, pages, dpi, include_images, include_text));
        }
        catch (McpException) { throw; }
        catch (Exception e)
        {
            Console.Error.WriteLine($"read_pdf failed: {e}");
            throw new McpException($"Failed to read PDF: {e.Message}");
        }
    }

    private static CallToolResult Read(string path, string pages, int dpi, bool images, bool text)
    {
        if (!Path.IsPathFullyQualified(path)) throw new McpException("path must be an absolute path.");
        if (!string.Equals(Path.GetExtension(path), ".pdf", StringComparison.OrdinalIgnoreCase))
            throw new McpException("path must point to a .pdf file.");
        var info = new FileInfo(path);
        if (!info.Exists) throw new McpException($"File not found: {path}");
        if (info.Length > MaxFileBytes) throw new McpException($"PDF is larger than {MaxFileBytes / 1024 / 1024} MB.");
        if (!images && !text) throw new McpException("Nothing to return: include_images and include_text are both false.");
        dpi = Math.Clamp(dpi, 50, 300);

        var bytes = File.ReadAllBytes(path);
        using var doc = PdfDocument.Open(bytes);
        var count = doc.NumberOfPages;
        var wanted = ParsePages(pages, count, out var error);
        if (error is not null) throw new McpException(error);

        var content = new List<ContentBlock>
        {
            new TextContentBlock { Text = $"{Path.GetFileName(path)}: {count} page(s); returning page(s) {string.Join(", ", wanted)}." }
        };
        foreach (var n in wanted)
        {
            var page = doc.GetPage(n);
            var sb = new StringBuilder($"--- Page {n} ({page.Width:0.#} x {page.Height:0.#} pt) ---");
            if (text)
            {
                var t = page.Text?.Trim();
                sb.Append('\n').Append(string.IsNullOrEmpty(t) ? "(no text layer on this page; use the image)" : t);
            }
            content.Add(new TextContentBlock { Text = sb.ToString() });

            if (!images) continue;
            // Cap the longest edge so a large drawing sheet doesn't produce an enormous image.
            var longestPt = Math.Max(page.Width, page.Height);
            var effectiveDpi = Math.Min(dpi, (int)Math.Floor(MaxEdgePixels * 72.0 / longestPt));
            effectiveDpi = Math.Max(effectiveDpi, 20);
            using var bmp = PDFtoImage.Conversion.ToImage(new MemoryStream(bytes), n - 1, leaveOpen: false,
                password: null, options: new PDFtoImage.RenderOptions(Dpi: effectiveDpi, WithAnnotations: true));
            using var data = bmp.Encode(SKEncodedImageFormat.Png, 100);
            content.Add(new ImageContentBlock { Data = Encoding.ASCII.GetBytes(Convert.ToBase64String(data.ToArray())), MimeType = "image/png" });
        }
        return new CallToolResult { Content = content };
    }

    /// <summary>"1", "2-4", "1,3,5" -> distinct ascending 1-based page numbers within range.</summary>
    internal static List<int> ParsePages(string spec, int pageCount, out string? error)
    {
        error = null;
        var set = new SortedSet<int>();
        foreach (var part in (spec ?? "1").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var bounds = part.Split('-', 2, StringSplitOptions.TrimEntries);
            if (!int.TryParse(bounds[0], out var a) || (bounds.Length == 2 && !int.TryParse(bounds[1], out _)))
            { error = $"Invalid pages value '{spec}'. Use e.g. \"1\", \"2-4\" or \"1,3,5\"."; return []; }
            var b = bounds.Length == 2 ? int.Parse(bounds[1]) : a;
            if (a < 1 || b < a || b > pageCount)
            { error = $"Pages '{part}' out of range; the document has {pageCount} page(s)."; return []; }
            for (var i = a; i <= b; i++) set.Add(i);
        }
        if (set.Count == 0) { error = "No pages requested."; return []; }
        if (set.Count > MaxPagesPerCall)
        { error = $"Too many pages ({set.Count}); at most {MaxPagesPerCall} per call."; return []; }
        return [.. set];
    }
}
