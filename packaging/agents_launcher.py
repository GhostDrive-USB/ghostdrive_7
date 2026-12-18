# GhostDriveAgents entry point.
#
# Resolves the folder that contains core/ (same rules as main.py) and then
# loads the agent daemon from disk, so core/ stays out of the executable.
import importlib
import os
import sys


def resolve_base_dir():
    override = os.environ.get("GHOSTDRIVE_CORE")
    if override and os.path.isdir(override):
        return os.path.dirname(os.path.abspath(override))
    if not getattr(sys, "frozen", False):
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    if sys.platform == "darwin":
        root = os.path.abspath(os.path.join(exe_dir, "..", "..", ".."))
        if not os.path.isdir(os.path.join(root, "core")):
            fallback = os.path.expanduser("~/Library/Application Support/GhostDrive")
            if os.path.isdir(os.path.join(fallback, "core")):
                return fallback
        return root
    return os.path.abspath(os.path.join(exe_dir, ".."))


BASE_DIR = resolve_base_dir()
CORE_PATH = os.path.join(BASE_DIR, "core")

if not os.path.isdir(CORE_PATH):
    print(f"GhostDriveAgents could not find core/ at: {CORE_PATH}", file=sys.stderr)
    sys.exit(2)

sys.path.insert(0, BASE_DIR)
sys.path.insert(0, CORE_PATH)
sys.path.insert(0, os.path.join(CORE_PATH, "Everything_else"))

daemon = importlib.import_module("core.Everything_else.agents.daemon")

if __name__ == "__main__":
    daemon.main()
