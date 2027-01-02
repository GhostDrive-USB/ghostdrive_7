"""Assemble a ready-to-run GhostDrive package from PyInstaller output.

Usage:
    python packaging/package.py --target Windows-x64 [--dist dist] [--out release]

Run it after building both specs. It writes:
    release/GhostDrive/                      the staged folder (also used by the Windows installer)
    release/GhostDrive-<target>.zip|.tar.gz  the portable archive

The layout matches what core/paths.py expects from a frozen build. The app's
data root is the folder above the executable's folder (four levels up from
the binary inside a macOS .app), so everything ships under one root:

    GhostDrive/
      app/                       GhostDrive executable + _internal/ (or GhostDrive.app)
      core/Everything_else/
        models/models.yaml       persona config (put .gguf weights next to it)
        games/, vault/, ...      data folders
        agents/runtime_<w|m|l>/  GhostDriveAgents runtime, staged to the host on deploy
      README.txt + a launcher for the platform
"""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
EVERYTHING_ELSE = REPO / "core" / "Everything_else"

# Folders the app reads from or writes to under core/Everything_else.
DATA_DIRS = [
    "models",
    "games",
    "vault",
    "inventory",
    "projects",
    "health",
    "journal",
    "agents/fleet",
    "agents/tools",
]

# Files copied from the repo into core/Everything_else.
DATA_FILES = [
    "models/models.yaml",
    "games/bvz_game_data.json",
    "ghost.png",
    "ghost.ico",
    "ghost.icns",
]


def os_key():
    if sys.platform.startswith("win"):
        return "w"
    if sys.platform == "darwin":
        return "m"
    return "l"


def copy_tree(src: Path, dst: Path):
    # symlinks=True keeps macOS framework symlinks intact, or the .app signature breaks.
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)


def stage(dist: Path, root: Path):
    key = os_key()
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)

    app_dir = root / "app"
    ee = root / "core" / "Everything_else"
    runtime_dir = ee / "agents" / f"runtime_{key}"

    if key == "m":
        for name in ("GhostDrive.app", "GhostDriveAgents.app"):
            if not (dist / name).is_dir():
                sys.exit(f"missing {dist / name}: build both specs first")
        copy_tree(dist / "GhostDrive.app", app_dir / "GhostDrive.app")
        copy_tree(dist / "GhostDriveAgents.app", runtime_dir / "GhostDriveAgents.app")
    else:
        for name in ("GhostDrive", "GhostDriveAgents"):
            if not (dist / name).is_dir():
                sys.exit(f"missing {dist / name}: build both specs first")
        # One-folder builds: the executable must stay next to its _internal folder,
        # which holds python3xx.dll / libpython. Moving the exe alone is what
        # produces "Failed to load Python DLL".
        copy_tree(dist / "GhostDrive", app_dir)
        # deploy_agent.stage_runtime_executables expects the exe and _internal flat here.
        copy_tree(dist / "GhostDriveAgents", runtime_dir)

    for d in DATA_DIRS:
        (ee / d).mkdir(parents=True, exist_ok=True)
    for f in DATA_FILES:
        src = EVERYTHING_ELSE / f
        if src.is_file():
            (ee / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, ee / f)

    shutil.copy2(HERE / "README-package.txt", root / "README.txt")
    if key == "w":
        shutil.copy2(HERE / "windows" / "GhostDrive.bat", root / "GhostDrive.bat")
    elif key == "l":
        for name in ("GhostDrive.sh", "install-linux-deps.sh"):
            shutil.copy2(HERE / "linux" / name, root / name)
            os.chmod(root / name, 0o755)
    else:
        shutil.copy2(HERE / "macos" / "Open GhostDrive.command", root / "Open GhostDrive.command")
        os.chmod(root / "Open GhostDrive.command", 0o755)

    return root


def archive(root: Path, out: Path, target: str) -> Path:
    key = os_key()
    if key == "l":
        path = out / f"GhostDrive-{target}.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            tar.add(root, arcname=root.name)
    elif key == "m":
        path = out / f"GhostDrive-{target}.zip"
        # ditto keeps symlinks, permissions and code signatures; zipfile does not.
        subprocess.run(
            ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(root), str(path)],
            check=True,
        )
    else:
        path = out / f"GhostDrive-{target}.zip"
        base = shutil.make_archive(str(path.with_suffix("")), "zip", root_dir=out, base_dir=root.name)
        path = Path(base)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="label used in the archive name, e.g. Windows-x64")
    parser.add_argument("--dist", default="dist")
    parser.add_argument("--out", default="release")
    args = parser.parse_args()

    dist = Path(args.dist).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    root = stage(dist, out / "GhostDrive")
    path = archive(root, out, args.target)
    size_mb = path.stat().st_size / (1024 * 1024)
    print(f"staged  {root}")
    print(f"archive {path} ({size_mb:.0f} MB)")

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"archive={path}\n")
            f.write(f"stage={root}\n")


if __name__ == "__main__":
    main()
