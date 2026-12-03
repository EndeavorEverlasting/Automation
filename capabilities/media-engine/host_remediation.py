#!/usr/bin/env python3
"""Locate and retire legacy media-tool installations on a Windows host, by owner.

``inventory`` is read-only: package-manager folders, links, the Uninstall registry,
PATH and (with ``--deep``) bounded scans for bundled copies. It never executes a
found binary. ``retire`` uninstalls only an exact package that ``inventory`` just
attributed to WinGet, Chocolatey or Scoop, through that package manager, and
re-inventories to verify. Bundled copies inside other applications are reported,
never deleted. Output can contain private paths: keep receipts out of Git.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CONTRACT = "automation.media-host-remediation/v1"
LEGACY_NAME = re.compile(r"ffmpeg", re.I)  # media-exit-guard: inventory pattern
LEGACY_EXES = ("ffmpeg.exe", "ffprobe.exe", "ffplay.exe")  # media-exit-guard: inventory names
LEGACY_LIB = re.compile(r"^(?:avcodec|avformat|avutil|avfilter|swscale|swresample)-\d+\.dll$", re.I)  # media-exit-guard: inventory pattern
VERSION = re.compile(r"-(\d+(?:\.\d+){1,3})(?:[-_]|$)")
MAX_DEEP_ENTRIES = 400_000
MAX_DEEP_DEPTH = 6
OWNERS = ("winget", "chocolatey", "scoop")


def _sha256(path: Path) -> str | None:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _binaries(root: Path, depth: int = 4) -> list[dict]:
    found = []
    stack = [(root, 0)]
    while stack:
        folder, level = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False) and level < depth:
                    stack.append((Path(entry.path), level + 1))
                elif entry.name.lower() in LEGACY_EXES or LEGACY_LIB.match(entry.name):
                    path = Path(entry.path)
                    found.append({"file": entry.name, "path": str(path), "sha256": _sha256(path)})
            except OSError:
                continue
    return sorted(found, key=lambda f: f["path"])


def _version(name: str) -> str | None:
    match = VERSION.search(name)
    return match.group(1) if match else None


def _registry(env) -> list[dict]:
    try:
        import winreg  # type: ignore
    except ImportError:
        return []
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "machine"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", "machine-x86"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "user")]
    found = []
    for hive, base, scope in keys:
        try:
            root = winreg.OpenKey(hive, base)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    name = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, name) as key:
                        def value(field):
                            try:
                                return winreg.QueryValueEx(key, field)[0]
                            except OSError:
                                return None
                        display = value("DisplayName") or ""
                        if not LEGACY_NAME.search(display) and not LEGACY_NAME.search(name):
                            continue
                        found.append({"owner": "registry", "scope": scope, "key": name, "display_name": display,
                                      "version": value("DisplayVersion"), "publisher": value("Publisher"),
                                      "install_location": value("InstallLocation"),
                                      "has_uninstaller": bool(value("UninstallString"))})
                except OSError:
                    continue
    return found


def inventory(env: dict | None = None, deep_roots: list[Path] | None = None) -> dict:
    env = dict(os.environ if env is None else env)
    findings: list[dict] = []
    owned_roots: list[Path] = []
    local = Path(env.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    winget = local / "Microsoft" / "WinGet"
    packages = winget / "Packages"
    if packages.is_dir():
        for folder in sorted(packages.iterdir()):
            if folder.is_dir() and LEGACY_NAME.search(folder.name):
                package_id = folder.name.split("_Microsoft.Winget.Source", 1)[0].split("_", 1)[0]
                builds = [p.name for p in folder.iterdir() if p.is_dir()]
                owned_roots.append(folder)
                findings.append({"owner": "winget", "package_id": package_id,
                                 "versions": sorted(filter(None, (_version(b) for b in builds))),
                                 "path": str(folder), "binaries": _binaries(folder)})
    links = winget / "Links"
    if links.is_dir():
        linked = [str(links / n) for n in LEGACY_EXES if (links / n).exists() or (links / n).is_symlink()]
        if linked:
            findings.append({"owner": "winget-link", "paths": linked})
    choco = Path(env.get("ChocolateyInstall", Path(env.get("ProgramData", r"C:\ProgramData")) / "chocolatey"))
    if (choco / "lib").is_dir():
        for folder in sorted((choco / "lib").iterdir()):
            if folder.is_dir() and LEGACY_NAME.search(folder.name):
                owned_roots.append(folder)
                findings.append({"owner": "chocolatey", "package_id": folder.name, "path": str(folder),
                                 "versions": [], "binaries": _binaries(folder)})
    scoop = Path(env.get("SCOOP", Path(env.get("USERPROFILE", Path.home())) / "scoop"))
    if (scoop / "apps").is_dir():
        for folder in sorted((scoop / "apps").iterdir()):
            if folder.is_dir() and LEGACY_NAME.search(folder.name):
                owned_roots.append(folder)
                versions = [p.name for p in folder.iterdir() if p.is_dir() and p.name != "current"]
                findings.append({"owner": "scoop", "package_id": folder.name, "path": str(folder),
                                 "versions": sorted(versions), "binaries": _binaries(folder)})
    findings.extend(_registry(env))
    seen = set()
    for directory in filter(None, env.get("PATH", "").split(os.pathsep)):
        for name in LEGACY_EXES:
            candidate = Path(directory) / name
            if candidate.is_file() and str(candidate).lower() not in seen:
                seen.add(str(candidate).lower())
                resolved = candidate.resolve()
                owner = next((root for root in owned_roots if resolved.is_relative_to(root)), None)
                if owner is None and not str(resolved).lower().startswith(str(links).lower()):
                    findings.append({"owner": "unowned-path", "path": str(candidate), "sha256": _sha256(candidate)})
    for root in deep_roots or []:
        count = 0
        for found in _binaries(Path(root), MAX_DEEP_DEPTH):
            count += 1
            if count > MAX_DEEP_ENTRIES:
                break
            if not any(Path(found["path"]).is_relative_to(r) for r in owned_roots):
                found["owner"] = "bundled-in-application"
                findings.append(found)
    return {"contract": CONTRACT,
            "status": "LEGACY_MEDIA_TOOLS_PRESENT" if findings else "NO_LEGACY_MEDIA_TOOLS_FOUND",
            "findings": findings,
            "proof_ceiling": "KNOWN_OWNER_LOCATIONS_REGISTRY_PATH_AND_REQUESTED_ROOTS_ONLY"}


def uninstall_command(owner: str, package_id: str) -> list[str]:
    if owner == "winget":
        return ["winget", "uninstall", "--id", package_id, "--exact", "--silent",
                "--disable-interactivity", "--accept-source-agreements"]
    if owner == "chocolatey":
        return ["choco", "uninstall", package_id, "-y"]
    if owner == "scoop":
        return ["scoop", "uninstall", package_id]
    raise ValueError("UNSUPPORTED_OWNER")


def running_legacy_processes() -> list[str]:
    if os.name != "nt":
        return []
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20,
                           check=False, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return ["UNKNOWN"]
    names = [line.split('","', 1)[0].strip('"').lower() for line in r.stdout.splitlines() if line]
    return sorted({n for n in names if n in LEGACY_EXES})


def retire(owner: str, package_id: str, *, apply: bool, runner=subprocess.run, env: dict | None = None) -> dict:
    before = inventory(env)
    match = [f for f in before["findings"] if f.get("owner") == owner and f.get("package_id") == package_id]
    packet = {"contract": CONTRACT, "owner": owner, "package_id": package_id}
    if owner not in OWNERS or len(match) != 1:
        return dict(packet, status="BLOCKED", failure="PACKAGE_NOT_IN_INVENTORY")
    command = uninstall_command(owner, package_id)
    versions = match[0].get("versions") or []
    packet.update(versions=versions, command=command,
                  rollback=("winget install --id " + package_id + " --exact" +
                            (" --version " + versions[-1] if versions else "")) if owner == "winget" else None,
                  rollback_warning="Reinstalling restores the vulnerable build; use only to recover a broken workflow.")
    if not apply:
        return dict(packet, status="DRY_RUN_ONLY")
    if shutil.which(command[0]) is None:
        return dict(packet, status="BLOCKED", failure="PACKAGE_MANAGER_UNAVAILABLE")
    busy = running_legacy_processes()
    if busy:
        return dict(packet, status="BLOCKED", failure="LEGACY_PROCESS_RUNNING", processes=busy)
    try:
        result = runner(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return dict(packet, status="BLOCKED", failure="UNINSTALL_DID_NOT_COMPLETE")
    after = inventory(env)
    remaining = [f for f in after["findings"] if f.get("package_id") == package_id or f.get("owner") == "winget-link"]
    packet.update(uninstaller_exit=result.returncode, remaining=remaining,
                  remaining_other_findings=[f for f in after["findings"] if f not in remaining])
    packet["status"] = "RETIRED" if result.returncode == 0 and not remaining else "RETIRE_INCOMPLETE"
    return packet


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    inv = sub.add_parser("inventory", help="Read-only ownership inventory")
    inv.add_argument("--deep", action="append", type=Path, default=[], help="Also scan this root for bundled copies")
    ret = sub.add_parser("retire", help="Uninstall one exact inventoried package through its owner")
    ret.add_argument("--owner", choices=OWNERS, required=True)
    ret.add_argument("--package-id", required=True)
    ret.add_argument("--apply", action="store_true", help="Without this flag only the plan is printed")
    args = parser.parse_args(argv)
    if args.command == "inventory":
        packet = inventory(deep_roots=args.deep)
        print(json.dumps(packet, indent=2))
        return 0
    packet = retire(args.owner, args.package_id, apply=args.apply)
    print(json.dumps(packet, indent=2))
    return 0 if packet["status"] in ("RETIRED", "DRY_RUN_ONLY") else 2


if __name__ == "__main__":
    sys.exit(main())
