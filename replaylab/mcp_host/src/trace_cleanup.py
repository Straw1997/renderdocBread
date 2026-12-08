"""Read what a connection attempt left behind, and decide whether any of it matters.

What this can and cannot do
---------------------------
A module mapped into a running process cannot be removed from outside it: unmapping needs code
running inside the target, and the titles worth worrying about do not let that happen. Neither can
an altered import table be restored from outside. Those are the traces that matter most, and they
close when the process closes — nothing here can shorten that.

What is reachable is the disk side, plus an honest description of the process side. That matters
because the most common failure is a retry that inherits the previous attempt's state: a module
still sitting beside the executable, a marker saying it was installed, a cached build. Clearing
those makes the next attempt genuinely different instead of the same attempt repeated.

So this module answers three questions and acts on the third only:

1. is the target still running, and does it still have our module mapped
2. what is left on disk, and is it provably ours
3. of that, what is worth removing before trying again

It is meant to be called after a title accepted a module and then left unexpectedly, or when the
operator reports that behaviour. It is not a routine step.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

try:
    from . import proxy_injection
except ImportError:  # standalone run
    import proxy_injection

SCHEMA = "bread-connection-aftermath/v1"

# Names that may be ours when found beside a target. Presence alone is not proof; the marker or a
# known hash decides.
MODULE_NAMES = ("dxgi.dll", "dxgi_orig.dll", "d3d11.dll", "d3d12.dll", "winmm.dll", "version.dll")


def _known_hashes() -> set[str]:
    try:
        return proxy_injection._known_proxy_hashes()
    except Exception:
        return set()


def _mapped_modules(pid: int) -> list[str]:
    """Modules currently mapped in a process, or an empty list when it cannot be read."""
    try:
        import target_survey

        return target_survey._modules(pid)
    except Exception:
        return []


def _pid_by_name(fragment: str) -> list[int]:
    try:
        import target_survey

        table = target_survey._processes()
    except Exception:
        return []
    needle = str(fragment or "").lower()
    if not needle:
        return []
    return [pid for pid, info in table.items() if needle in info["name"].lower()]


def _describe(pid: int, names: tuple[str, ...]) -> dict[str, Any]:
    modules = _mapped_modules(pid)
    lowered = {name.lower() for name in modules}
    hits = [name for name in names if name.lower() in lowered]
    return {
        "pid": pid,
        "moduleCount": len(modules),
        "readable": bool(modules),
        "mappedCandidates": hits,
    }


def inspect(
    exe_path: str = "",
    process_fragment: str = "",
    include_captures: bool = False,
    include_profile_store: bool = False,
) -> dict[str, Any]:
    """Report the process and disk state a previous attempt left, without changing anything."""

    target = str(exe_path or "").strip().strip('"')
    fragment = str(process_fragment or "").strip()
    if not fragment and target:
        fragment = Path(target).stem

    processes: list[dict[str, Any]] = []
    for pid in _pid_by_name(fragment) if fragment else []:
        processes.append(_describe(pid, MODULE_NAMES + ("breadcapture.dll", "breadcore.dll")))

    disk: list[dict[str, Any]] = []
    notes: list[str] = []
    known = _known_hashes()

    if target:
        exe = Path(target)
        if exe.is_file():
            directory = exe.parent
            marker = directory / proxy_injection.MARKER_NAME
            marker_present = marker.is_file()
            if marker_present:
                disk.append(
                    {
                        "path": str(marker),
                        "kind": "marker",
                        "reason": "records that a module was installed here",
                    }
                )
            for name in MODULE_NAMES:
                candidate = directory / name
                if not candidate.is_file():
                    continue
                digest = ""
                try:
                    digest = proxy_injection._sha256(candidate)
                except Exception:
                    pass
                if digest and digest in known:
                    disk.append(
                        {"path": str(candidate), "kind": "module", "reason": "hash matches a build we made"}
                    )
                elif marker_present:
                    disk.append(
                        {"path": str(candidate), "kind": "module", "reason": "present with our marker beside it"}
                    )
                else:
                    notes.append(
                        f"{candidate.name} sits beside the target with no marker and no matching "
                        "hash, so it is treated as the target's own file"
                    )
            backup_dir = directory / proxy_injection.BACKUP_DIR
            if backup_dir.is_dir():
                disk.append(
                    {"path": str(backup_dir), "kind": "backup", "reason": "original kept before an install"}
                )
        else:
            notes.append(f"executable not found: {exe}")

    local = os.environ.get("LOCALAPPDATA")
    if local:
        for cached in (Path(local) / "ReplayLab").glob("*/dxgi.dll"):
            disk.append(
                {"path": str(cached), "kind": "cache", "reason": "cached build of the forwarding module"}
            )

    if include_captures:
        temp = os.environ.get("TEMP") or os.environ.get("TMP")
        if temp:
            rdc_dir = Path(temp) / "Rdc"
            if rdc_dir.is_dir():
                for capture in rdc_dir.glob("*.rdc"):
                    disk.append(
                        {"path": str(capture), "kind": "capture", "reason": "capture in a temp folder"}
                    )

    if include_profile_store:
        appdata = os.environ.get("APPDATA")
        if appdata:
            store = Path(appdata) / "ReplayLab" / "live_capture_profiles.json"
            if store.is_file():
                disk.append(
                    {"path": str(store), "kind": "profile", "reason": "saved start routes; removing loses them"}
                )

    mapped = [p for p in processes if p.get("mappedCandidates")]
    findings: list[str] = []
    if mapped:
        findings.append(
            "the target still has a module we built mapped in memory; that cannot be undone from "
            "outside the process and ends when it exits"
        )
    if processes and not any(p["readable"] for p in processes):
        findings.append(
            "the process list could not be read; the usual reason is that it runs at a higher "
            "integrity level than this session, which is an elevation question"
        )
    if disk:
        findings.append(
            "disk state remains and will be visible to the next launch; clearing it makes a retry "
            "a different attempt rather than a repeat"
        )
    if not processes:
        findings.append("the target is not running, so only disk state remains")

    return {
        "schema": SCHEMA,
        "mode": "inspect",
        "exe_path": target,
        "processes": processes,
        "disk": disk,
        "findings": findings,
        "notes": notes,
        "limits": [
            "a module mapped into a running process cannot be unmapped from outside it",
            "an altered import table cannot be restored from outside the process",
            "neither is a problem once the process exits, which is why the disk side is what a "
            "retry actually inherits",
        ],
    }


def clear(
    exe_path: str = "",
    include_captures: bool = False,
    include_profile_store: bool = False,
) -> dict[str, Any]:
    """Remove the disk items `inspect` identified. Never touches the target's own files."""

    planned = inspect(exe_path, include_captures=include_captures, include_profile_store=include_profile_store)
    removed: list[str] = []
    failed: list[dict[str, str]] = []

    for item in planned["disk"]:
        path = Path(item["path"])
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
            removed.append(str(path))
        except OSError as error:
            failed.append({"path": str(path), "error": str(error)})

    result = dict(planned)
    result["mode"] = "clear"
    result["removed"] = removed
    result["failed"] = failed
    if failed:
        result["findings"] = list(result["findings"]) + [
            "a file still held open cannot be removed; close the title and run this again"
        ]
    return result


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]
    write = "--clear" in argv
    positional = [a for a in argv if not a.startswith("--")]
    target = positional[0] if positional else ""
    outcome = (
        clear(target, include_captures="--captures" in argv)
        if write
        else inspect(target, include_captures="--captures" in argv)
    )
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
