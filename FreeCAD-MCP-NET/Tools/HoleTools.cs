using System.ComponentModel;
using FreeCAD_MCP_NET.Services;
using ModelContextProtocol.Server;

namespace FreeCAD_MCP_NET.Tools;

/// <summary>Standard holes, sized from FreeCAD's thread and screw tables.</summary>
[McpServerToolType]
public sealed class HoleTools(FreeCadSession fc)
{
    /// <summary>MCP tool <c>hole_wizard</c>.</summary>
    [McpServerTool(Name = "hole_wizard"), Description(
        "Add standard holes: a drilled hole, a screw clearance hole, a counterbore or countersink for a screw, or a tapped hole, sized from " +
        "FreeCAD's tables. All positions must lie on one flat face of the part (points from get_geometry); the holes go into the part, normal " +
        "to the face, and form one feature with a fully defined placement sketch. Sizes: hole '6.5' (the diameter, in the length unit); ISO clearance, " +
        "counterbore, countersink and tapped 'M6' (coarse pitch) or 'M6x0.75' (fine pitch); ANSI Inch '#10' or '1/4' (UNC). Metric " +
        "counterbores fit ISO 4762 socket cap screws and countersinks ISO 10642 countersunk screws. A tapped hole is the tap drill, with the " +
        "thread recorded on the feature rather than modelled. Verify with the reply's volume_change: a through hole of diameter d in a plate " +
        "of thickness t removes pi*d²/4*t each. If the call fails, the part is left as it was.")]
    public Task<string> HoleWizard(
        [Description("Hole positions: points [x, y, z] in the length unit on one flat face, e.g. [[10, 5, 20], [30, 5, 20]] (1 to 200)")] double[][] positions,
        [Description("hole, clearance, counterbore, countersink or tapped")] string type,
        [Description("Size, e.g. 'M6' (see the tool description)")] string size,
        [Description("Depth in the length unit for a blind hole (the drill depth for a tapped hole). Leave out with through_all.")] double? depth = null,
        [Description("Go through the whole part (default false)")] bool through_all = false,
        [Description("ISO (default), ANSI Metric (the same as ISO) or ANSI Inch")] string standard = "ISO",
        [Description("Clearance, counterbore and countersink only: close, normal (default) or loose")] string? fit = null,
        [Description("Tapped, blind only: thread depth in the length unit, less than depth. Default: twice the diameter, or 80% of depth if that is not less")] double? thread_depth = null,
        [Description("Counterbore only: override the counterbore diameter (length unit)")] double? counterbore_diameter = null,
        [Description("Counterbore only: override the counterbore depth (length unit)")] double? counterbore_depth = null,
        [Description("Countersink only: override the countersink diameter (length unit)")] double? countersink_diameter = null,
        [Description("Countersink only: override the countersink angle in degrees (e.g. 82 or 90)")] double? countersink_angle = null,
        [Description("Optional name for the hole feature, e.g. 'Mounting Holes'; its placement sketch is then named after it ('Mounting Holes Placement'). " +
                     "Default: a descriptive name such as 'M6 Tapped Hole'. Must not already be used.")] string? name = null,
        [Description(Docs.Unit)] string? unit = null,
        [Description(Docs.Document)] string? document = null) => Reply.Do(async () =>
    {
        var r = await fc.Call("hole", new
        {
            positions, type, size, depth, through_all, standard, fit, thread_depth,
            counterbore_diameter, counterbore_depth, countersink_diameter, countersink_angle, name, document, unit,
        });
        var change = r.Num("volume_change") ?? 0;
        return ($"Made {r.Num("holes")} hole(s) as '{r.Str("feature")}' on {r.Str("face")}, Ø{r.Num("diameter"):0.###} {r.Unit()}; " +
                $"volume {r.Num("volume_before"):0.###} -> {r.Num("volume_after"):0.###} {r.Unit()}³ ({change:+0.###;-0.###;0}).{r.Notes()}", r);
    });
}
