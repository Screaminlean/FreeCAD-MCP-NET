"""Packs a published FreeCAD-MCP-NET server and the add-on into release packages.

Usage: python build_packages.py PUBLISH-DIR [OUT-DIR]
       (after: dotnet publish FreeCAD-MCP-NET/FreeCAD-MCP-NET.csproj -c Release -r win-x64 -o PUBLISH-DIR)

Writes into OUT-DIR (default: publish/packages), every name carrying the version from package.xml:

- FreeCAD-MCP-NET-addon-<version>.zip     the FreeCAD add-on, laid out as FreeCAD's Addon Manager installs it: unzip it
                                         into FreeCAD's Mod folder.
- FreeCAD-MCP-NET-<rid>-<version>.zip     the server on its own, for Claude Code or any MCP client (a .tar.gz on Linux
                                         and macOS, so the server stays executable).
- freecad-mcp-net-<version>.mcpb          the Claude Desktop extension (Windows server only): double-click to install.
- freecad-mcp-net-plugin-<version>.zip    the Claude plugin with the modelling skill, the same text as the server's
                                         modeling_strategy prompt.

The extension's tool list is read from the server itself over stdio, so it cannot fall out of step with the tools.
Uses only the standard library; needs no FreeCAD.
"""
import json
import os
import re
import subprocess
import sys
import tarfile
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.join(ROOT, "addon", "FreeCAD-MCP-NET")
SKIP = {".pdb", ".xml", ".dbg"}   # debug symbols and API docs are not needed to run the server


def version():
    with open(os.path.join(ROOT, "package.xml"), encoding="utf-8") as f:
        m = re.search(r"<version>\s*(\d+\.\d+\.\d+)\s*</version>", f.read())
    if not m:
        sys.exit("No major.minor.patch <version> in package.xml.")
    return m.group(1)


def server_tools(exe):
    """The server's tools as (name, first sentence of its description), asked for over stdio."""
    proc = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, encoding="utf-8")

    def request(id_, method, params=None):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}) + "\n")
        proc.stdin.flush()
        while True:
            line = proc.stdout.readline()
            if not line:
                sys.exit(f"The server exited before answering {method}.")
            reply = json.loads(line)
            if reply.get("id") == id_:
                return reply["result"]

    try:
        request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "packager", "version": "1"}})
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        tools = request(2, "tools/list")["tools"]
    finally:
        proc.kill()
    out = []
    for t in tools:
        first = re.split(r"(?<=[.!?])\s", t.get("description", "").strip(), maxsplit=1)[0]
        out.append({"name": t["name"], "description": first})
    return out


def server_files(publish):
    """The files the server needs to run: the executable and the native PDF libraries beside it."""
    files = []
    for name in sorted(os.listdir(publish)):
        path = os.path.join(publish, name)
        if os.path.isfile(path) and os.path.splitext(name)[1].lower() not in SKIP:
            files.append((path, name))
    return files


def add_tree(z, folder, arc):
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in sorted(names):
            if n.endswith(".pyc"):
                continue
            p = os.path.join(base, n)
            z.write(p, os.path.join(arc, os.path.relpath(p, folder)).replace(os.sep, "/"))


def zip_file(path):
    return zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9)


def report(path):
    print(f"{path}  ({os.path.getsize(path) / 1e6:.1f} MB)")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    publish = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(ROOT, "publish", "packages")
    v = version()
    windows = os.path.isfile(os.path.join(publish, "FreeCAD-MCP-NET.exe"))
    exe = os.path.join(publish, "FreeCAD-MCP-NET.exe" if windows else "FreeCAD-MCP-NET")
    if not os.path.isfile(exe):
        sys.exit(f"No published server in {publish}.")
    rid = sys.argv[3] if len(sys.argv) > 3 else ("win-x64" if windows else "linux-x64")
    os.makedirs(out, exist_ok=True)
    icon = os.path.join(ROOT, "FreeCAD-MCP-NET", "icon.png")
    licence = os.path.join(ROOT, "LICENSE")

    # the add-on, as the Addon Manager lays it out: package.xml on top, the add-on in its subdirectory
    path = os.path.join(out, f"FreeCAD-MCP-NET-addon-{v}.zip")
    with zip_file(path) as z:
        z.write(os.path.join(ROOT, "package.xml"), "FreeCAD-MCP-NET/package.xml")
        z.write(licence, "FreeCAD-MCP-NET/LICENSE")
        z.write(icon, "FreeCAD-MCP-NET/FreeCAD-MCP-NET/icon.png")   # package.xml's <icon>
        add_tree(z, ADDON, "FreeCAD-MCP-NET/addon/FreeCAD-MCP-NET")
    report(path)

    # the server on its own
    files = server_files(publish)
    if windows:
        path = os.path.join(out, f"FreeCAD-MCP-NET-{rid}-{v}.zip")
        with zip_file(path) as z:
            for p, n in files:
                z.write(p, f"FreeCAD-MCP-NET/{n}")
            z.write(licence, "FreeCAD-MCP-NET/LICENSE")
    else:
        path = os.path.join(out, f"FreeCAD-MCP-NET-{rid}-{v}.tar.gz")
        with tarfile.open(path, "w:gz") as t:
            for p, n in files + [(licence, "LICENSE")]:
                info = t.gettarinfo(p, f"FreeCAD-MCP-NET/{n}")
                # set, not copied: files built on a Windows drive all look executable
                info.mode = 0o755 if n == "FreeCAD-MCP-NET" or n.endswith((".so", ".dylib")) else 0o644
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                with open(p, "rb") as f:
                    t.addfile(info, f)
    report(path)

    # the Claude Desktop extension: Windows only for now (Claude Desktop on macOS is untested with this server)
    if windows:
        with open(os.path.join(ROOT, "extension", "manifest.json"), encoding="utf-8") as f:
            manifest = f.read().replace("__VERSION__", v)
        manifest = manifest.replace('"__TOOLS__"', json.dumps(server_tools(exe), ensure_ascii=False, indent=4)
                                    .replace("\n", "\n  "))
        if "__" in re.sub(r"\$\{__dirname\}", "", manifest):
            sys.exit("An unreplaced placeholder is left in the extension manifest.")
        json.loads(manifest)
        path = os.path.join(out, f"freecad-mcp-net-{v}.mcpb")
        with zip_file(path) as z:
            z.writestr("manifest.json", manifest)
            z.write(icon, "icon.png")
            z.write(licence, "LICENSE")
            for p, n in files:
                z.write(p, f"server/{n}")
        report(path)

    # the Claude plugin with the skill
    with open(os.path.join(ROOT, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
        plugin = f.read().replace("__VERSION__", v)
    json.loads(plugin)
    path = os.path.join(out, f"freecad-mcp-net-plugin-{v}.zip")
    with zip_file(path) as z:
        z.writestr(".claude-plugin/plugin.json", plugin)
        z.write(icon, "icon.png")
        add_tree(z, os.path.join(ROOT, "plugin", "skills"), "skills")
    report(path)


if __name__ == "__main__":
    main()
