# SPDX-License-Identifier: MPL-2.0
"""Soak test: does FreeCAD keep memory, handles or threads from documents it has closed?

Usage: python memory_soak.py [rounds] [mode]   (against the sandbox from start_sandbox.py; default 300 rounds, mode full)
Modes: full (below), no_view (the same without the picture), empty (new empty document, closed at once; one per round).
Each round makes a part (sketch, pad, through cut, fillet), takes a picture of it, summarises it, saves it, closes it, then
opens the saved file again and closes it. Every 20 rounds it prints the sandbox FreeCAD's memory, threads and handles (open
files on Linux), and at the end how much each grew per document. Uses only the standard library.
"""
import ctypes
import json
import os
import sys
import tempfile
import time
import urllib.request

PORT, TOKEN = 9891, "sandbox-test-token"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 300
MODE = sys.argv[2] if len(sys.argv) > 2 else "full"
if MODE not in ("full", "no_view", "empty"):
    sys.exit(f"Unknown mode {MODE}: use full, no_view or empty.")


def ok(method, **params):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/rpc", data=json.dumps({"method": method, "params": params}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        reply = json.loads(r.read())
    if not reply["ok"]:
        raise AssertionError(f"{method} failed: {reply['error']}")
    return reply["result"]


def _freecad_pid_linux():
    """The FreeCAD process running the sandbox: the AppImage starts it as a child, so find it by its command line."""
    best = None
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read()
            if b"sandbox_inside.py" in cmd and b"python" not in cmd.split(b"\0")[0]:
                rss = _linux(pid)["memory_mb"]
                if best is None or rss > best[1]:
                    best = (pid, rss)
        except OSError:
            pass
    return best[0] if best else None


def _linux(pid):
    status = dict(line.split(":", 1) for line in open(f"/proc/{pid}/status") if ":" in line)
    return {"memory_mb": int(status["VmRSS"].split()[0]) // 1024, "threads": int(status["Threads"]),
            "handles": len(os.listdir(f"/proc/{pid}/fd"))}


def _windows_pid():
    """freecad.exe listening on the sandbox port, from netstat."""
    import subprocess

    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{PORT}") and parts[3] == "LISTENING":
            return int(parts[4])
    return None


def _windows(pid):
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                   [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                                   "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]

    class THREADENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                    ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD)]

    k32, psapi, user32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi"), ctypes.WinDLL("user32")
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)   # QUERY_INFORMATION | VM_READ
    try:
        pmc = PMC(cb=ctypes.sizeof(PMC))
        psapi.GetProcessMemoryInfo(wintypes.HANDLE(h), ctypes.byref(pmc), pmc.cb)
        handles = wintypes.DWORD()
        k32.GetProcessHandleCount(wintypes.HANDLE(h), ctypes.byref(handles))
        gdi, usr = user32.GetGuiResources(wintypes.HANDLE(h), 0), user32.GetGuiResources(wintypes.HANDLE(h), 1)
    finally:
        k32.CloseHandle(wintypes.HANDLE(h))
    snap = k32.CreateToolhelp32Snapshot(0x4, 0)
    te, threads = THREADENTRY32(dwSize=ctypes.sizeof(THREADENTRY32)), 0
    more = k32.Thread32First(wintypes.HANDLE(snap), ctypes.byref(te))
    while more:
        threads += te.th32OwnerProcessID == pid
        more = k32.Thread32Next(wintypes.HANDLE(snap), ctypes.byref(te))
    k32.CloseHandle(wintypes.HANDLE(snap))
    return {"memory_mb": pmc.PrivateUsage // (1024 * 1024), "threads": threads, "handles": handles.value,
            "gdi_objects": gdi, "user_objects": usr}


WINDOWS = sys.platform == "win32"
pid = _windows_pid() if WINDOWS else _freecad_pid_linux()
if pid is None:
    sys.exit("No sandbox FreeCAD found. Start one with start_sandbox.py.")
usage = (lambda: _windows(pid)) if WINDOWS else (lambda: _linux(str(pid)))
path = os.path.join(tempfile.gettempdir(), "fcmcpnet_soak.FCStd")


def one_round(i):
    d = ok("new_document", name=f"Soak {i}")["document"]
    if MODE == "empty":
        ok("close_document", document=d)
        return
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=[{"type": "rectangle", "x1": 0, "y1": 0, "x2": 40, "y2": 20}])
    ok("pad", depth=10)
    ok("create_sketch", plane="XY")
    ok("draw_shapes", shapes=[{"type": "circle", "x": 20, "y": 10, "radius": 4}])
    ok("pocket", through_all=True)
    g = ok("get_geometry", include_faces=False)
    edge = next(e for e in g["edges"] if e["type"] == "Line" and abs(e["point"][2] - 10) < 1e-6)
    ok("fillet", edges=[edge["point"]], radius=1)
    if MODE == "full":
        ok("get_view", view="iso", width=400, height=300)
    ok("get_model_summary")
    ok("save_document", path=path, overwrite=True)
    ok("close_document", document=d)
    o = ok("open_document", path=path)
    ok("close_document", document=o["document"])


base = usage()
per_round = 1 if MODE == "empty" else 2
print(f"FreeCAD pid {pid}, {ROUNDS} rounds of {MODE} ({per_round} document(s) each). Start: {base}")
start = time.time()
for i in range(1, ROUNDS + 1):
    one_round(i)
    if i % 20 == 0 or i == ROUNDS:
        print(f"round {i:4d} ({time.time() - start:5.0f}s): {usage()}", flush=True)
end = usage()
if os.path.exists(path):
    os.remove(path)
docs = ROUNDS * per_round
growth = {k: end[k] - base[k] for k in base}
print("growth: " + ", ".join(f"{k} {v:+d} ({v / docs:+.2f} per document)" for k, v in growth.items()))
