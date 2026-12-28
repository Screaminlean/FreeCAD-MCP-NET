"""The add-on's server: JSON over HTTP on the local machine only.

A request is ``POST /rpc`` with a JSON body ``{"method": "...", "params": {...}, "timeout": seconds}``. The reply is
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": {"code": "...", "message": "..."}}``, always with HTTP 200
once the request was read; other statuses mean the request itself was refused (bad path, size, origin or token).

Safety: the server listens on 127.0.0.1 only; it refuses requests that carry an ``Origin`` header or a ``Host`` other
than the loopback address, so a web page in a browser cannot drive FreeCAD; and when a token is set, every request must
carry ``Authorization: Bearer <token>``.
"""

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import FreeCAD as App

from . import registry
from .dispatch import GuiDispatcher, GuiTimeout

DEFAULT_PORT = 9890
DEFAULT_TIMEOUT = 120.0
MAX_TIMEOUT = 3600.0
MAX_BODY = 32 * 1024 * 1024
PARAMS = "User parameter:BaseApp/Preferences/Mod/FreeCAD-MCP-NET"


def _json_default(value):
    if isinstance(value, App.Vector):
        return [round(value.x, 6) + 0.0, round(value.y, 6) + 0.0, round(value.z, 6) + 0.0]
    raise TypeError(f"{type(value).__name__} is not JSON serialisable")


class _Handler(BaseHTTPRequestHandler):
    server_version = "FreeCAD-MCP-NET"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # keep FreeCAD's report view quiet
        pass

    def _reply(self, status, payload):
        body = json.dumps(payload, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _refuse(self, status, code, message):
        self._reply(status, {"ok": False, "error": {"code": code, "message": message}})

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
        if srv.token:
            given = self.headers.get("Authorization") or ""
            if not hmac.compare_digest(given.encode("utf-8"), f"Bearer {srv.token}".encode("utf-8")):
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
    daemon_threads = True
    allow_reuse_address = False


_running = None


def settings():
    """Port, token and auto-start from FreeCAD's preferences (Tools > Edit parameters > Mod/FreeCAD-MCP-NET)."""
    p = App.ParamGet(PARAMS)
    return {"port": p.GetInt("Port", DEFAULT_PORT), "token": p.GetString("Token", ""), "auto_start": p.GetBool("AutoStart", False)}


def is_running():
    return _running is not None


def start(port=None, token=None):
    """Starts the server; call on the GUI thread. Returns a message for the report view."""
    global _running
    if _running is not None:
        return f"FreeCAD-MCP-NET is already running on port {_running.server_address[1]}."
    cfg = settings()
    port = cfg["port"] if port is None else int(port)
    token = cfg["token"] if token is None else token
    dispatcher = GuiDispatcher()
    try:
        srv = _Server(("127.0.0.1", port), _Handler)
    except OSError as e:
        dispatcher.stop()
        return f"FreeCAD-MCP-NET could not listen on port {port}: {e}"
    srv.dispatcher = dispatcher
    srv.token = token or None
    threading.Thread(target=srv.serve_forever, name="FreeCAD-MCP-NET", daemon=True).start()
    _running = srv
    return f"FreeCAD-MCP-NET {registry.ADDON_VERSION} listening on 127.0.0.1:{port}{' (token required)' if srv.token else ''}."


def stop():
    global _running
    if _running is None:
        return "FreeCAD-MCP-NET is not running."
    srv, _running = _running, None
    srv.dispatcher.stop()
    srv.shutdown()
    srv.server_close()
    return "FreeCAD-MCP-NET stopped."
