# SPDX-License-Identifier: MPL-2.0
"""Checks the add-on's token handling without FreeCAD: a token is made the first time and kept, and it is written to the
token file the server reads, readable by this user only. Needs no FreeCAD, so CI runs it on every push.

Usage: python test_token.py
"""
import importlib
import os
import shutil
import stat
import sys
import tempfile
import types

ADDON = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "addon", "FreeCAD-MCP-NET"))
failures = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(label)


class _Params:
    def __init__(self):
        self.values = {}

    def GetString(self, key, default=""):
        return self.values.get(key, default)

    def SetString(self, key, value):
        self.values[key] = value

    def GetInt(self, key, default=0):
        return self.values.get(key, default)

    def GetBool(self, key, default=False):
        return self.values.get(key, default)


params = _Params()
sys.modules["FreeCAD"] = types.SimpleNamespace(ParamGet=lambda path: params, Vector=type("Vector", (), {}))
package = types.ModuleType("freecad_mcp_net")   # the package without its __init__, which loads every operation
package.__path__ = [os.path.join(ADDON, "freecad_mcp_net")]
sys.modules["freecad_mcp_net"] = package
server = importlib.import_module("freecad_mcp_net.server")

home = tempfile.mkdtemp(prefix="fcmcpnet-token-")
os.environ["APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME"] = home
path = server.token_file(9890)
check("the token file is in the user's settings folder, per port",
      path == os.path.join(home, "FreeCAD-MCP-NET", "token-9890") and server.token_file(9891).endswith("token-9891"), path)

first = server._token_from_settings()
check("a random token is made the first time", len(first) >= 40 and params.values.get("Token") == first, first)
check("the token is kept afterwards", server._token_from_settings() == first)
params.values["Token"] = "my-own-token"
check("a token set in FreeCAD's parameters is used as it is", server._token_from_settings() == "my-own-token")

check("sharing the token reports no problem", server._share_token(9890, first) is None)
with open(path, encoding="utf-8") as f:
    check("the token file holds the token", f.read() == first)
server._share_token(9890, "second")
with open(path, encoding="utf-8") as f:
    check("a new token replaces the old one", f.read() == "second")
if os.name != "nt":
    mode = stat.S_IMODE(os.stat(path).st_mode)
    check("the token file is readable by this user only", mode == 0o600, oct(mode))

blocked = os.path.join(home, "blocked")
with open(blocked, "w") as f:
    f.write("a file where the folder should be")
os.environ["APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME"] = blocked
problem = server._share_token(9890, first)
check("a token file that cannot be written is reported, not fatal", problem is not None and "--token" in problem, problem)

message = server.start(9899, "")
check("the server will not start without a token (it cannot be turned off)", "did not start" in message and not server.is_running(), message)
params.values["Token"] = ""
check("an empty token in FreeCAD's parameters is replaced by a random one", len(server._token_from_settings()) >= 40)

shutil.rmtree(home, ignore_errors=True)
print(f"\n{'All checks passed' if not failures else f'{len(failures)} failed: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
