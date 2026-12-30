# SPDX-License-Identifier: MPL-2.0
"""Starts a throwaway FreeCAD with the FreeCAD-MCP-NET add-on listening on port 9891 (never the default 9890), a token
and a private user-data folder, so your own FreeCAD session and profile are not touched.

Usage: python start_sandbox.py [path-to-freecad]   (freecad.exe on Windows; the AppImage or freecad on Linux)
Prints the process id; end that process afterwards. The token is in FC_TOKEN below; test_addon.py uses the same one.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time

PORT = 9891
TOKEN = "sandbox-test-token"
HERE = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.abspath(os.path.join(HERE, "..", "..", "addon", "FreeCAD-MCP-NET"))
exe = sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\FreeCAD 26.3\bin\freecad.exe"

if not os.path.isfile(exe):
    sys.exit(f"FreeCAD not found: {exe} (pass the path to FreeCAD: freecad.exe on Windows, the AppImage or freecad on Linux)")
with socket.socket() as s:
    s.settimeout(0.5)
    if s.connect_ex(("127.0.0.1", PORT)) == 0:
        sys.exit(f"Port {PORT} is already in use; a sandbox may already be running.")

sandbox = os.path.join(tempfile.gettempdir(), "fcmcpnet_addon_sandbox")
env = dict(os.environ, FC_PORT=str(PORT), FC_TOKEN=TOKEN, FC_ADDON_DIR=ADDON, FC_SANDBOX_DIR=sandbox)
proc = subprocess.Popen([exe, os.path.join(HERE, "sandbox_inside.py")], cwd=os.path.dirname(exe), env=env)
for _ in range(60):
    with socket.socket() as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            print(f"Sandbox FreeCAD ready on port {PORT} (pid {proc.pid}).")
            sys.exit(0)
    time.sleep(2)
sys.exit("Timed out waiting for the sandbox server.")
