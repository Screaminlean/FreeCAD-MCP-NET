# SPDX-License-Identifier: MPL-2.0
"""The add-on's server: JSON over HTTP on the local machine only.

A request is ``POST /rpc`` with a JSON body ``{"method": "...", "params": {...}, "timeout": seconds}``. The reply is
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {"code": "...", "message": "..."}}``, always with HTTP 200
once the request was read; other statuses mean the request itself was refused (bad path, size, origin or token).

Safety: the server listens on 127.0.0.1 only; it refuses requests that carry an ``Origin`` header or a ``Host`` other
than the loopback address, so a web page in a browser cannot drive FreeCAD; and every request must carry
``Authorization: Bearer <token>``. The token is FreeCAD's parameter Mod/FreeCAD-MCP-NET/Token, made at random the first time
the server starts, and is written to a file in the user's settings folder (``token_file``) where the FreeCAD-MCP-NET
server reads it, so nothing needs copying. Each connection may idle for SOCKET_TIMEOUT seconds, and at most
MAX_CONNECTIONS are served at once.
"""

import hmac
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import FreeCAD as App

from . import registry
from .dispatch import GuiDispatcher, GuiTimeout

DEFAULT_PORT = 9890
DEFAULT_TIMEOUT = 120.0
MAX_TIMEOUT = 3600.0
MAX_BODY = 32 * 1024 * 1024
SOCKET_TIMEOUT = 30.0   # seconds a connection may send nothing (while FreeCAD works on a request, it is not reading)
MAX_CONNECTIONS = 16
PARAMS = "User parameter:BaseApp/Preferences/Mod/FreeCAD-MCP-NET"
WARNING = ("FreeCAD-MCP-NET: the MCP server is on. A connected AI agent (MCP client) can create, change, save and export "
           "documents and read and write files, with your permissions. Connect only agents you trust, keep their tool "
           "approval prompts on, and choose Stop MCP server when you are done.")


def _json_default(value):
    if isinstance(value, App.Vector):
        return [round(value.x, 6) + 0.0, round(value.y, 6) + 0.0, round(value.z, 6) + 0.0]
    raise TypeError(f"{type(value).__name__} is not JSON serialisable")


class _Handler(BaseHTTPRequestHandler):
    server_version = "FreeCAD-MCP-NET"
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT   # a connection that sends nothing for this long is closed, so it cannot hold a thread

    def log_message(self, fmt, *args):   # keep FreeCAD's report view quiet
        pass

    def _reply(self, status, payload, close=False):
        body = json.dumps(payload, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _refuse(self, status, code, message):
        # The request's body is left unread, so the connection is closed: otherwise the body would be read as the next
        # request and answered, perhaps after the client has gone.
        self._reply(status, {"ok": False, "error": {"code": code, "message": message}}, close=True)

    def do_GET(self):
        self._refuse(405, "method_not_allowed", "Use POST /rpc.")

    def do_POST(self):
        srv = self.server
        if self.path != "/rpc":
            return self._refuse(404, "not_found", "Use POST /rpc.")
        if self.headers.get("Origin") is not None:
            return self._refuse(403, "forbidden", "Requests from web pages are refused.")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "localhost", "::1"):
            return self._refuse(403, "forbidden", "Only requests to the loopback address are accepted.")
        given = self.headers.get("Authorization") or ""   # always required: there is no way to run without a token
        if not srv.token or not hmac.compare_digest(given.encode("utf-8"), f"Bearer {srv.token}".encode("utf-8")):
            return self._refuse(401, "unauthorized", "Missing or wrong token.")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._refuse(400, "bad_request", "Bad Content-Length.")
        if length <= 0 or length > MAX_BODY:
            return self._refuse(413, "too_large", f"The body must be 1 byte to {MAX_BODY} bytes.")
        try:
            request = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return self._refuse(400, "bad_request", f"The body is not JSON: {e}")
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            return self._refuse(400, "bad_request", 'The body must be {"method": "...", "params": {...}}.')

        method, params = request["method"], request.get("params") or {}
        try:
            timeout = min(max(float(request.get("timeout", DEFAULT_TIMEOUT)), 1.0), MAX_TIMEOUT)
        except (TypeError, ValueError):
            return self._refuse(400, "bad_request", "timeout must be a number of seconds.")
        try:
            result = srv.dispatcher.call(lambda: registry.run(method, params), timeout)
            payload = {"ok": True, "result": result}
        except registry.OpError as e:
            payload = {"ok": False, "error": {"code": e.code, "message": str(e)}}
        except GuiTimeout as e:
            payload = {"ok": False, "error": {"code": "timeout",
                                              "message": f"{method} did not finish within {timeout:g} s: {e}."
                                                         + (" It may still change the model; check before retrying." if e.started else "")}}
        except Exception as e:
            payload = {"ok": False, "error": {"code": "internal", "message": f"{type(e).__name__}: {e}"}}
        try:
            self._reply(200, payload)
        except TypeError as e:   # an operation returned something JSON cannot hold: a bug in the add-on
            self._reply(200, {"ok": False, "error": {"code": "internal", "message": f"Bad reply from {method}: {e}"}})


class _Server(ThreadingHTTPServer):
    """Serves each connection on its own thread, at most MAX_CONNECTIONS at once: one more is closed straight away."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


_running = None


def settings():
    """Port, token and auto-start from FreeCAD's preferences (Tools > Edit parameters > Mod/FreeCAD-MCP-NET)."""
    p = App.ParamGet(PARAMS)
    return {"port": p.GetInt("Port", DEFAULT_PORT), "token": p.GetString("Token", ""), "auto_start": p.GetBool("AutoStart", False)}


def token_file(port):
    """Where the token for ``port`` is shared with the FreeCAD-MCP-NET server: in the user's own settings folder
    (%APPDATA% on Windows, $XDG_CONFIG_HOME or ~/.config elsewhere), the folder .NET calls ApplicationData."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "FreeCAD-MCP-NET", f"token-{port}")


def _share_token(port, token):
    """Writes the token where the server finds it, readable by this user only. A failure is reported, not fatal: the
    token can still be given to the server with --token."""
    path = token_file(port)
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token)
        if os.name != "nt":
            os.chmod(path, 0o600)
        return None
    except OSError as e:
        return f" Could not write the token file {path} ({e}): pass the token to the server with --token."


def _token_from_settings():
    """The token set in FreeCAD's parameters; the first time there is none, a new random one, kept there."""
    p = App.ParamGet(PARAMS)
    token = p.GetString("Token", "")
    if not token:
        token = secrets.token_urlsafe(32)
        p.SetString("Token", token)
    return token


def _ignore_sigpipe():
    """On Linux and macOS, writing to a connection the client has closed raises SIGPIPE, which ends a process that does
    not ignore it: FreeCAD, with the user's unsaved work. Ignored, the write fails with an error the handler drops."""
    try:
        import signal

        if hasattr(signal, "SIGPIPE") and threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    except (ValueError, OSError):
        pass


def is_running():
    return _running is not None


def start(port=None, token=None):
    """Starts the server; call on the GUI thread. Returns a message for the report view."""
    global _running
    if _running is not None:
        return f"FreeCAD-MCP-NET is already running on port {_running.server_address[1]}."
    _ignore_sigpipe()
    cfg = settings()
    port = cfg["port"] if port is None else int(port)
    shared = token is None   # a token passed in (the test sandbox's) is not written to the user's settings folder
    token = _token_from_settings() if shared else token
    if not token:
        return "FreeCAD-MCP-NET did not start: it always requires a token, and was given an empty one."
    from . import operations  # noqa: F401  (registers every operation, the first time the server starts)

    dispatcher = GuiDispatcher()
    try:
        srv = _Server(("127.0.0.1", port), _Handler)
    except OSError as e:
        dispatcher.stop()
        return f"FreeCAD-MCP-NET could not listen on port {port}: {e}"
    srv.dispatcher = dispatcher
    srv.token = token
    problem = _share_token(port, token) if shared else None
    threading.Thread(target=srv.serve_forever, name="FreeCAD-MCP-NET", daemon=True).start()
    _running = srv
    App.Console.PrintWarning(WARNING + "\n")
    return (f"FreeCAD-MCP-NET {registry.ADDON_VERSION} listening on 127.0.0.1:{port} (token required)." + (problem or ""))


def stop():
    global _running
    if _running is None:
        return "FreeCAD-MCP-NET is not running."
    srv, _running = _running, None
    srv.dispatcher.stop()
    srv.shutdown()
    srv.server_close()
    return "FreeCAD-MCP-NET stopped."
