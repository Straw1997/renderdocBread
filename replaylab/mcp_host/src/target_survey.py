"""Survey a target's process neighbourhood before choosing a connection route.

Why this exists
---------------
Choosing a route by trial and error is slow: every attempt costs a launch, a wait, and a guess
about why it failed. Most of those guesses are answerable from one snapshot of the machine — who
started the process, who owns the graphics device, what has been loaded into it, and whether it is
running normally at all.

This module gathers that snapshot with plain ctypes so it needs no extra dependency. It reports
facts and leaves the judgement to the caller. A small process with no window may be suspended, or
may simply be a launcher stub, and only the rest of the evidence tells you which.

Reading the result
------------------
- `chain` shows the ancestry of each matched process. A parent that is a launcher, a platform
  wrapper, or an updater explains why a direct start is rejected.
- `moduleHighlights` lists loaded modules whose names suggest integrity or anti-tamper work. Their
  presence says the process watches itself; it does not say what it watches for.
- `deviceCandidates` ranks processes by the graphics libraries they have loaded. The one holding
  the device is the one worth connecting to, and it is not always the process with a window.
- `smallFootprints` lists processes that are alive but tiny and windowless. That is what a
  suspended start looks like from outside; confirm by checking whether it ever advances.
"""

from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes
from typing import Any

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
MAX_PATH = 260
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)



# Module name fragments that suggest an integrity or anti-tamper component. Kept as fragments
# because vendors spell these differently and rename them between releases.
WATCHDOG_HINTS = (
    "anticheat",
    "anti-cheat",
    "ace-",
    "ace_",
    "aceservice",
    "tenprotect",
    "tencentprotect",
    "vgk",
    "vgc",
    "easyanticheat",
    "eac",
    "battleye",
    "beservice",
    "xigncode",
    "nprotect",
    "gameguard",
    "mhyprot",
    "denuvo",
    "vmprotect",
    "themida",
    "guard",
)

# Libraries that only appear in a process that talks to the GPU.
DEVICE_HINTS = (
    "d3d11",
    "d3d12",
    "dxgi",
    "vulkan",
    "opengl32",
    "nvapi",
    "amdxc",
    "igd",
)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * 256),
        ("szExePath", wintypes.WCHAR * MAX_PATH),
    ]


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]

# Handles are pointer-sized. Without these declarations ctypes assumes a 32-bit int and truncates
# every handle on a 64-bit build, which makes every snapshot call look like it failed.
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Module32FirstW.restype = wintypes.BOOL
kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wintypes.BOOL
kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
psapi.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX),
    wintypes.DWORD,
]


def _processes() -> dict[int, dict[str, Any]]:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        return {}
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    table: dict[int, dict[str, Any]] = {}
    ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while ok:
        pid = int(entry.th32ProcessID)
        table[pid] = {
            "pid": pid,
            "ppid": int(entry.th32ParentProcessID),
            "name": str(entry.szExeFile),
            "threads": int(entry.cntThreads),
        }
        ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    kernel32.CloseHandle(snapshot)
    return table


def _modules(pid: int) -> list[str]:
    flags = TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32
    snapshot = kernel32.CreateToolhelp32Snapshot(flags, pid)
    if snapshot == INVALID_HANDLE_VALUE:
        return []
    entry = MODULEENTRY32W()
    entry.dwSize = ctypes.sizeof(MODULEENTRY32W)
    names: list[str] = []
    ok = kernel32.Module32FirstW(snapshot, ctypes.byref(entry))
    while ok:
        names.append(str(entry.szModule))
        ok = kernel32.Module32NextW(snapshot, ctypes.byref(entry))
    kernel32.CloseHandle(snapshot)
    return names


def _working_set_mb(pid: int) -> float:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return 0.0
    try:
        counters = PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX)
        if not psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb
        ):
            return 0.0
        return round(counters.WorkingSetSize / (1024 * 1024), 1)
    finally:
        kernel32.CloseHandle(handle)


def _windows_per_pid() -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = str(buffer.value).strip()
            if title:
                found.setdefault(int(pid.value), []).append(title)
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return found


def _chain(pid: int, table: dict[int, dict[str, Any]]) -> list[str]:
    names: list[str] = []
    seen: set[int] = set()
    current = pid
    while current and current not in seen and current in table:
        seen.add(current)
        names.append(f'{table[current]["name"]}({current})')
        current = table[current]["ppid"]
    names.append("<root>")
    return names


def survey(names: list[str], include_all: bool = False) -> dict[str, Any]:
    """Report the process neighbourhood for the given executable name fragments."""

    table = _processes()
    windows = _windows_per_pid()
    wanted = [n.lower() for n in names if n]

    if include_all:
        matched = list(table)
    else:
        matched = [
            pid
            for pid, info in table.items()
            if any(fragment in info["name"].lower() for fragment in wanted)
        ]

    # Genealogy of the matched set, so an indirect start is visible.
    related: set[int] = set(matched)
    for pid in matched:
        current = table[pid]["ppid"]
        depth = 0
        while current and current in table and depth < 8:
            related.add(current)
            current = table[current]["ppid"]
            depth += 1
        for other, info in table.items():
            if info["ppid"] == pid:
                related.add(other)

    report: list[dict[str, Any]] = []
    device_candidates: list[dict[str, Any]] = []
    small_footprints: list[dict[str, Any]] = []
    watchdog_users: list[dict[str, Any]] = []

    for pid in sorted(related):
        info = table.get(pid)
        if not info:
            continue
        modules = _modules(pid)
        lowered = [m.lower() for m in modules]
        highlights = [
            m
            for m in modules
            if any(hint in m.lower() for hint in WATCHDOG_HINTS)
        ]
        device = [m for m in modules if any(h in m.lower() for h in DEVICE_HINTS)]
        memory = _working_set_mb(pid)
        titles = windows.get(pid, [])

        row = {
            "pid": pid,
            "name": info["name"],
            "ppid": info["ppid"],
            "threads": info["threads"],
            "workingSetMB": memory,
            "windows": titles[:3],
            "matched": pid in matched,
            "chain": _chain(pid, table),
            "moduleCount": len(modules),
        }
        if highlights:
            row["moduleHighlights"] = highlights[:8]
            watchdog_users.append({"pid": pid, "name": info["name"], "modules": highlights[:8]})
        if device:
            row["graphicsLibraries"] = device[:8]
            device_candidates.append(
                {"pid": pid, "name": info["name"], "libraries": device[:8], "windows": titles[:2]}
            )
        if pid in matched and memory > 0 and memory < 40 and not titles and info["threads"] <= 4:
            small_footprints.append(
                {"pid": pid, "name": info["name"], "workingSetMB": memory, "threads": info["threads"]}
            )
        report.append(row)

    return {
        "query": names,
        "processCount": len(table),
        "matched": [
            {"pid": p, "name": table[p]["name"]} for p in matched if p in table
        ],
        "processes": report,
        "deviceCandidates": device_candidates,
        "moduleHighlights": watchdog_users,
        "smallFootprints": small_footprints,
        "howToRead": [
            "chain: a launcher or wrapper in the ancestry usually explains a refusal to start; "
            "starting the same binary directly skips whatever that parent provides",
            "deviceCandidates: connect to the process that loaded the graphics libraries, which "
            "is not always the one with a visible window",
            "moduleHighlights: entries here mean the process inspects itself; expect a short "
            "window after creation before any check engages",
            "smallFootprints: alive, tiny and windowless usually means a suspended start that "
            "never resumed — confirm by re-reading after a few seconds",
        ],
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: target_survey.py <name fragment> [more fragments] [--all]")
        return 2
    include_all = "--all" in argv
    names = [a for a in argv[1:] if not a.startswith("--")]
    print(json.dumps(survey(names, include_all=include_all), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
