# SPDX-License-Identifier: MPL-2.0
"""How much of the computer's memory FreeCAD is using, with a warning when it is a lot.

Found by testing FreeCAD 26.3 (tests/addon/memory_soak.py): the windowed FreeCAD keeps about 0.4 MB from every document it
has shown, even an empty one, and about 1 MB from a modelled one on Windows (0.3 MB on Linux), after the document is closed.
FreeCAD without a window keeps almost none, so it is FreeCAD's document windows, not the add-on, and only a restart gives it
back. Threads and handles do not grow. That is about 1 GB per thousand documents: harmless in a normal session, but worth a
warning on a small machine or after a very long one.
"""

import os
import sys

WARN_FRACTION = 0.5   # warn once FreeCAD uses more than this share of the computer's memory


def _windows():
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                   [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                                   "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + \
                   [(n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                                      "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]

    k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    me = wintypes.HANDLE(k32.GetCurrentProcess())
    pmc = PMC(cb=ctypes.sizeof(PMC))
    psapi.GetProcessMemoryInfo(me, ctypes.byref(pmc), pmc.cb)
    handles = wintypes.DWORD()
    k32.GetProcessHandleCount(me, ctypes.byref(handles))
    ms = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    k32.GlobalMemoryStatusEx(ctypes.byref(ms))
    return pmc.PrivateUsage, ms.ullTotalPhys, handles.value


def _linux():
    status = dict(line.split(":", 1) for line in open("/proc/self/status") if ":" in line)
    meminfo = dict(line.split(":", 1) for line in open("/proc/meminfo") if ":" in line)
    kb = lambda d, k: int(d[k].split()[0]) * 1024
    return kb(status, "VmRSS"), kb(meminfo, "MemTotal"), len(os.listdir("/proc/self/fd"))


def usage():
    """FreeCAD's memory (MB), the computer's memory (MB), its share, open handles (open files on Linux) and a warning when
    FreeCAD uses more than WARN_FRACTION of the computer's memory. Values it cannot read are None."""
    try:
        used, total, handles = _windows() if sys.platform == "win32" else _linux()
    except Exception:   # another platform, or no access: report nothing rather than fail the call
        return {"memory_mb": None, "computer_memory_mb": None, "memory_share": None, "handles": None}, None
    mb = 1024 * 1024
    share = used / total if total else None
    out = {"memory_mb": round(used / mb), "computer_memory_mb": round(total / mb),
           "memory_share": round(share, 3) if share is not None else None, "handles": handles}
    warning = None
    if share is not None and share > WARN_FRACTION:
        warning = (f"FreeCAD is using {used / mb / 1024:.1f} GB, {share:.0%} of this computer's memory. FreeCAD keeps a little "
                   "memory from every document it has shown, even after closing it, and only a restart gives it back. Save "
                   "your work and restart FreeCAD before it slows down.")
    return out, warning
