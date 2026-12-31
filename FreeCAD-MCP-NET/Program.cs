using System.Reflection;
using FreeCAD_MCP_NET.Prompts;
using FreeCAD_MCP_NET.Services;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

// FreeCAD-MCP-NET: an MCP server (stdio) that models parts in a running FreeCAD through the FreeCAD-MCP-NET add-on.
// stdout carries the MCP protocol, so all logging goes to stderr.

string? Opt(string name)
{
    for (var i = 0; i < args.Length; i++)
    {
        if (args[i] == name) return i + 1 < args.Length ? args[i + 1] : Fail($"{name} needs a value");
        if (args[i].StartsWith(name + "=", StringComparison.Ordinal)) return args[i][(name.Length + 1)..];
    }
    return null;
}
static string? Fail(string message)
{
    Console.Error.WriteLine($"FreeCAD-MCP-NET: {message}");
    Environment.Exit(2);
    return null;
}

if (args.Contains("--help") || args.Contains("-h"))
{
    Console.Error.WriteLine($"""
        FreeCAD-MCP-NET {Assembly.GetExecutingAssembly().GetName().Version?.ToString(3)}
        usage: FreeCAD-MCP-NET [--port PORT] [--token TOKEN]

          --port PORT    Port the FreeCAD add-on listens on (default {FreeCadOptions.DefaultPort}, or FREECAD_MCP_NET_PORT)
          --token TOKEN  The add-on's token (or FREECAD_MCP_NET_TOKEN); by default it is read from the add-on's token file
        """);
    return;
}

var portText = Opt("--port") ?? Environment.GetEnvironmentVariable("FREECAD_MCP_NET_PORT");
var port = FreeCadOptions.DefaultPort;
if (portText is not null && (!int.TryParse(portText, out port) || port is < 1 or > 65535))
    Fail("--port must be a whole number from 1 to 65535");
var token = Opt("--token") ?? Environment.GetEnvironmentVariable("FREECAD_MCP_NET_TOKEN");

// No arguments to the host builder: our own options must not be read as host configuration.
var builder = Host.CreateApplicationBuilder([]);
builder.Logging.AddConsole(o => o.LogToStandardErrorThreshold = LogLevel.Trace);

builder.Services.AddSingleton(new FreeCadOptions(port, string.IsNullOrEmpty(token) ? null : token));
builder.Services.AddSingleton<FreeCadSession>();
builder.Services
    .AddMcpServer(o => o.ServerInstructions = ModelingPrompt.Instructions)
    .WithStdioServerTransport()
    .WithToolsFromAssembly()
    .WithPromptsFromAssembly()
    // shorter schemas in tools/list: optional parameters without the SDK's "null" type and null default
    .WithRequestFilters(f => f.AddListToolsFilter(next => async (context, cancellationToken) =>
    {
        var result = await next(context, cancellationToken);
        foreach (var tool in result.Tools)
            tool.InputSchema = SchemaTrim.Trim(tool.InputSchema);
        return result;
    }));

await builder.Build().RunAsync();
