using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace FreeCAD_MCP_NET.Services;

/// <summary>A failure FreeCAD or the add-on reported, worded for the user. Tools turn it into an MCP error.</summary>
public sealed class FreeCadException(string message, string code = "error") : Exception(message)
{
    /// <summary>The add-on's error code, for example <c>bad_request</c>, <c>feature_error</c> or <c>timeout</c>.</summary>
    public string Code { get; } = code;
}

/// <summary>Where the add-on listens and the token it wants, from the command line or the environment.</summary>
public sealed record FreeCadOptions(int Port, string? Token)
{
    /// <summary>The add-on's default port.</summary>
    public const int DefaultPort = 9890;

    /// <summary>
    /// The file the add-on writes its token to for <paramref name="port"/>, in the user's own settings folder
    /// (%APPDATA% on Windows, $XDG_CONFIG_HOME or ~/.config elsewhere). Used when no token is given.
    /// </summary>
    public static string TokenFile(int port)
    {
        // As the add-on finds it: %APPDATA% on Windows (.NET's ApplicationData asks Windows and ignores the variable)
        var appData = OperatingSystem.IsWindows() ? Environment.GetEnvironmentVariable("APPDATA") : null;
        if (string.IsNullOrEmpty(appData)) appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        return Path.Combine(appData, "FreeCAD-MCP-NET", $"token-{port}");
    }

    /// <summary>The token to send: the one given, else the add-on's token file (read each time, so a FreeCAD started
    /// after this server, or a new token, is picked up), else none.</summary>
    public string? CurrentToken()
    {
        if (!string.IsNullOrEmpty(Token)) return Token;
        try
        {
            var text = File.ReadAllText(TokenFile(Port)).Trim();
            return text.Length > 0 ? text : null;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }
}

/// <summary>
/// Talks to the FreeCAD-MCP-NET add-on running inside FreeCAD: one JSON request per call to
/// <c>POST http://127.0.0.1:{port}/rpc</c>. The first call checks the add-on speaks the same protocol version.
/// </summary>
public sealed class FreeCadSession : IDisposable
{
    /// <summary>The protocol version this server and the add-on must share.</summary>
    public const int ProtocolVersion = 1;

    static readonly JsonSerializerOptions Json = new() { DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull };

    readonly HttpClient http;
    readonly Uri endpoint;
    readonly SemaphoreSlim checkLock = new(1, 1);
    bool checkedProtocol;

    /// <summary>Creates the session; nothing is sent until the first call.</summary>
    public FreeCadSession(FreeCadOptions options)
    {
        Options = options;
        endpoint = new Uri($"http://127.0.0.1:{options.Port}/rpc");
        // No overall client timeout: each call sets its own, a little longer than the add-on's. Idle connections are
        // dropped well before the add-on closes them (30 s), so a request never goes out on a connection it has closed.
        http = new HttpClient(new SocketsHttpHandler { PooledConnectionIdleTimeout = TimeSpan.FromSeconds(10) })
        {
            Timeout = Timeout.InfiniteTimeSpan,
        };
    }

    /// <summary>The port and token in use.</summary>
    public FreeCadOptions Options { get; }

    /// <summary>Runs one add-on operation and returns its result. Throws <see cref="FreeCadException"/> on any failure.</summary>
    public async Task<JsonElement> Call(string method, object? parameters = null, double timeoutSeconds = 120, CancellationToken ct = default)
    {
        await EnsureProtocol(ct);
        return await Send(method, WithUnit(parameters), timeoutSeconds, ct);
    }

    /// <summary>The call's parameters with the session's unit added, unless the tool was given its own.</summary>
    static System.Text.Json.Nodes.JsonObject WithUnit(object? parameters)
    {
        var node = parameters is null ? new System.Text.Json.Nodes.JsonObject() : JsonSerializer.SerializeToNode(parameters, Json)?.AsObject() ?? [];
        if (node["unit"] is null) node["unit"] = Units.Default;
        return node;
    }

    async Task EnsureProtocol(CancellationToken ct)
    {
        if (checkedProtocol) return;
        await checkLock.WaitAsync(ct);
        try
        {
            if (checkedProtocol) return;
            var status = await Send("ping", null, 15, ct);
            var theirs = status.TryGetProperty("protocol", out var p) ? p.GetInt32() : 0;
            if (theirs != ProtocolVersion)
                throw new FreeCadException(
                    $"The FreeCAD add-on speaks protocol {theirs}, but this server needs {ProtocolVersion}. " +
                    "Install the add-on from the same release as this server, then restart FreeCAD.", "protocol");
            checkedProtocol = true;
        }
        finally { checkLock.Release(); }
    }

    async Task<JsonElement> Send(string method, object? parameters, double timeoutSeconds, CancellationToken ct)
    {
        var body = JsonSerializer.Serialize(new { method, @params = parameters ?? new { }, timeout = timeoutSeconds }, Json);
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(TimeSpan.FromSeconds(timeoutSeconds + 15));
        HttpResponseMessage response;
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, endpoint)
            {
                Content = new StringContent(body, Encoding.UTF8, "application/json"),
            };
            if (Options.CurrentToken() is { } token)
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            response = await http.SendAsync(request, cts.Token);
        }
        catch (HttpRequestException e) when (e.InnerException is SocketException || e.HttpRequestError == HttpRequestError.ConnectionError)
        {
            checkedProtocol = false;
            throw new FreeCadException(
                $"FreeCAD is not answering on port {Options.Port}. Open FreeCAD, switch to the MCP (.NET) workbench and choose " +
                "Start MCP server (or turn on \"Start server with FreeCAD\"), then try again.", "not_connected");
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new FreeCadException($"FreeCAD did not reply to {method} within {timeoutSeconds + 15:0} s. It may be busy or showing a dialog.", "timeout");
        }

        using (response)
        {
            var text = await response.Content.ReadAsStringAsync(ct);
            JsonElement reply;
            try { reply = JsonDocument.Parse(text).RootElement.Clone(); }
            catch (JsonException)
            {
                throw new FreeCadException($"Port {Options.Port} answered, but not like the FreeCAD-MCP-NET add-on (HTTP {(int)response.StatusCode}). " +
                                           "Check that --port matches the add-on's port.", "not_addon");
            }
            if (reply.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.True)
                return reply.TryGetProperty("result", out var result) ? result : default;
            var (code, message) = reply.TryGetProperty("error", out var err)
                ? (err.TryGetProperty("code", out var c) ? c.GetString() ?? "error" : "error",
                   err.TryGetProperty("message", out var m) ? m.GetString() ?? "" : "")
                : ("error", $"HTTP {(int)response.StatusCode}");
            if (code == "unauthorized")
                message = string.IsNullOrEmpty(Options.Token)
                    ? $"The FreeCAD add-on wants a token, and its token file ({FreeCadOptions.TokenFile(Options.Port)}) is missing or " +
                      "out of date. Stop and start the MCP server in FreeCAD to write it again, or pass FreeCAD's parameter " +
                      "Mod/FreeCAD-MCP-NET/Token with --token (or FREECAD_MCP_NET_TOKEN)."
                    : "The FreeCAD add-on wants a token, and the one given with --token (or FREECAD_MCP_NET_TOKEN) is different. " +
                      "It must match FreeCAD's parameter Mod/FreeCAD-MCP-NET/Token; or leave it out to use the add-on's token file.";
            throw new FreeCadException(message, code);
        }
    }

    /// <inheritdoc />
    public void Dispose()
    {
        http.Dispose();
        checkLock.Dispose();
    }
}
