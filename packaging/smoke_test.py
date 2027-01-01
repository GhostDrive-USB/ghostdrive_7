"""Smoke-test a packaged GhostDrive build the way a user would run it.

Usage:
    python packaging/smoke_test.py --archive release/GhostDrive-Windows-x64.zip
    python packaging/smoke_test.py --dir "C:/Users/me/AppData/Local/GhostDrive"

With --archive, the package is extracted into a new temporary folder whose path
contains a space. Both executables are then started with --self-test in a
stripped-down environment: no Python on PATH, no PYTHONHOME or virtualenv, and
a throwaway home folder. If the package relies on anything outside itself, such
as a python312.dll that only the build machine has, the test fails here
instead of on a user's computer.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


def os_key():
    if sys.platform.startswith("win"):
        return "w"
    if sys.platform == "darwin":
        return "m"
    return "l"


def executables(root: Path):
    key = os_key()
    runtime = root / "core" / "Everything_else" / "agents" / f"runtime_{key}"
    if key == "w":
        return {
            "GhostDrive": root / "app" / "GhostDrive.exe",
            "GhostDriveAgents": runtime / "GhostDriveAgents.exe",
        }
    if key == "m":
        return {
            "GhostDrive": root / "app" / "GhostDrive.app" / "Contents" / "MacOS" / "GhostDrive",
            "GhostDriveAgents": runtime / "GhostDriveAgents.app" / "Contents" / "MacOS" / "GhostDriveAgents",
        }
    return {
        "GhostDrive": root / "app" / "GhostDrive",
        "GhostDriveAgents": runtime / "GhostDriveAgents",
    }


def extract(archive: Path, dest: Path) -> Path:
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive) as tar:
            tar.extractall(dest)
    elif sys.platform == "darwin":
        # ditto restores symlinks and permissions inside the .app bundles.
        subprocess.run(["ditto", "-x", "-k", str(archive), str(dest)], check=True)
    else:
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    root = dest / "GhostDrive"
    if not root.is_dir():
        sys.exit(f"FAIL: {archive.name} has no top-level GhostDrive/ folder")
    return root


def clean_env(home: Path):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "CONDA", "LD_LIBRARY", "DYLD_"))
        and k.upper() not in ("PATH", "PYTHONLOCATION", "HOME", "USERPROFILE")
    }
    if os_key() == "w":
        sysroot = os.environ.get("SystemRoot", r"C:\Windows")
        env["PATH"] = os.pathsep.join([rf"{sysroot}\System32", sysroot, rf"{sysroot}\System32\Wbem"])
        env["USERPROFILE"] = str(home)
        env["HOME"] = str(home)
    else:
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        env["HOME"] = str(home)
    env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def run_self_test(name: str, exe: Path, work: Path, env: dict) -> bool:
    print(f"\n=== {name}: {exe}", flush=True)
    if not exe.is_file():
        print(f"FAIL: executable not found")
        return False
    if os_key() == "w" and not (exe.parent / "_internal").is_dir():
        print(f"FAIL: {exe.parent / '_internal'} is missing; the exe can't find python312.dll without it")
        return False

    report = work / f"{name}-selftest.json"
    try:
        proc = subprocess.run(
            [str(exe), "--self-test", "--self-test-report", str(report)],
            cwd=str(exe.parent),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=900,
        )
    except subprocess.TimeoutExpired:
        print("FAIL: timed out after 15 minutes")
        return False

    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.stderr.strip():
        print("--- stderr ---")
        print(proc.stderr.rstrip()[-8000:])

    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
        # Windowed builds have no console, so print the report's checks here.
        if not proc.stdout.strip():
            for r in data["results"]:
                mark = "PASS" if r["ok"] else ("FAIL" if r["required"] else "WARN")
                print(f"[{mark}] {r['check']}" + (f" -- {r['detail']}" if r["detail"] else ""))
    else:
        print("FAIL: no self-test report was written. The bootloader or Python runtime "
              "failed before any app code ran (e.g. 'Failed to load Python DLL').")
        return False

    ok = proc.returncode == 0 and data.get("passed") is True
    print(f"=== {name}: {'PASS' if ok else 'FAIL'} (exit code {proc.returncode})")
    return ok


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--archive", type=Path, help="portable .zip or .tar.gz to extract and test")
    group.add_argument("--dir", type=Path, help="already extracted or installed GhostDrive folder")
    parser.add_argument("--keep", action="store_true", help="leave the temporary folder in place")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="ghostdrive smoke "))
    try:
        if args.archive:
            root = extract(args.archive.resolve(), tmp / "extracted here")
        else:
            root = args.dir.resolve()
        print(f"Testing package at: {root}")

        expected = [
            root / "README.txt",
            root / "core" / "Everything_else" / "models" / "models.yaml",
            root / "core" / "Everything_else" / "games" / "bvz_game_data.json",
        ]
        missing = [str(p) for p in expected if not p.exists()]
        if missing:
            print("FAIL: package is missing files:\n  " + "\n  ".join(missing))
            sys.exit(1)

        home = tmp / "home"
        home.mkdir()
        env = clean_env(home)
        results = {name: run_self_test(name, exe, tmp, env) for name, exe in executables(root).items()}

        print("\nSummary:")
        for name, ok in results.items():
            print(f"  {name}: {'PASS' if ok else 'FAIL'}")
        sys.exit(0 if all(results.values()) else 1)
    finally:
        if args.keep:
            print(f"kept {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
