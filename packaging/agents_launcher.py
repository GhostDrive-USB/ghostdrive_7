# GhostDriveAgents entry point.
#
# Resolves the folder that contains core/ (same rules as main.py) and then
# loads the agent daemon from disk, so core/ stays out of the executable.
import faulthandler
import importlib
import os
import sys


def _open_crash_log():
    """Same locations as main.py, file agents.log. See main.py for details."""
    d = os.environ.get("GHOSTDRIVE_LOG_DIR")
    if not d:
        if sys.platform == "win32":
            d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "GhostDrive", "logs")
        elif sys.platform == "darwin":
            d = os.path.expanduser("~/Library/Logs/GhostDrive")
        else:
            d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "GhostDrive")
    try:
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "agents.log")
        if os.path.exists(path) and os.path.getsize(path) > 5 * 1024 * 1024:
            os.replace(path, path + ".1")
        return open(path, "a", encoding="utf-8", buffering=1)
    except Exception:
        return None


CRASH_LOG = _open_crash_log()
if CRASH_LOG is not None:
    faulthandler.enable(file=CRASH_LOG, all_threads=True)
    if sys.stdout is None:
        sys.stdout = CRASH_LOG
    if sys.stderr is None:
        sys.stderr = CRASH_LOG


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

def _selftest():
    """Load llama.cpp and the agent modules, then exit 0/1 (used by CI)."""
    import traceback
    try:
        import llama_cpp
        llama_cpp.llama_backend_init()
        info = llama_cpp.llama_print_system_info()
        importlib.import_module("core.Everything_else.agents.ram_manager")
        importlib.import_module("core.Everything_else.agents.tool_runner")
        importlib.import_module("core.Everything_else.agents.daemon")
        msg = f"[selftest] ALL PASSED llama_cpp {llama_cpp.__version__}: {info!r}"
        code = 0
    except BaseException as e:
        msg = f"[selftest] FAILED {type(e).__name__}: {e}\n{traceback.format_exc()}"
        code = 1
    print(msg, file=sys.stderr)
    if sys.stderr is CRASH_LOG and sys.__stdout__ is not None:
        print(msg, file=sys.__stdout__)
    return code


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.exit(_selftest())
    daemon = importlib.import_module("core.Everything_else.agents.daemon")
    daemon.main()
