# main.py

import sys
import os

# ===============================================================
# [-1] CRASH LOG (must run before any native library is loaded)
# Windowed builds have no console, so without this a crash inside
# llama.cpp, Qt or torch leaves no trace. faulthandler also records
# native faults (missing DLL entry points, access violations, illegal
# instructions) with the Python stack that triggered them.
#   Windows: %LOCALAPPDATA%\GhostDrive\logs\ghostdrive.log
#   macOS:   ~/Library/Logs/GhostDrive/ghostdrive.log
#   Linux:   ~/.local/state/GhostDrive/ghostdrive.log
# ===============================================================
import faulthandler
import platform as _platform
import time as _time


def _log_dir():
    override = os.environ.get("GHOSTDRIVE_LOG_DIR")
    if override:
        return override
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "GhostDrive", "logs")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Logs/GhostDrive")
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "GhostDrive")


def _open_crash_log(name="ghostdrive.log"):
    try:
        d = _log_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, name)
        if os.path.exists(path) and os.path.getsize(path) > 5 * 1024 * 1024:
            os.replace(path, path + ".1")
        f = open(path, "a", encoding="utf-8", buffering=1)
    except Exception:
        return None, None
    f.write(f"\n===== GhostDrive start {_time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
            f"os={_platform.platform()} machine={_platform.machine()} "
            f"python={_platform.python_version()} frozen={getattr(sys, 'frozen', False)} "
            f"exe={sys.executable}\n")
    return f, path


CRASH_LOG, CRASH_LOG_PATH = _open_crash_log()
if CRASH_LOG is not None:
    faulthandler.enable(file=CRASH_LOG, all_threads=True)
    # Windowed PyInstaller builds set these to None; send them to the log.
    if sys.stdout is None:
        sys.stdout = CRASH_LOG
    if sys.stderr is None:
        sys.stderr = CRASH_LOG

# Support switch for machines with broken GPU drivers or VMs (e.g. Windows
# on Apple Silicon via Parallels): GHOSTDRIVE_SOFTWARE_RENDER=1
if os.environ.get("GHOSTDRIVE_SOFTWARE_RENDER") == "1":
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

# ===============================================================
# [0] THREAD LIMITS & EXCEPTION HOOKS (PERFORMANCE)
# ===============================================================
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["MKL_NUM_THREADS"] = "2"
os.environ["OPENBLAS_NUM_THREADS"] = "2"
os.environ["VECLIB_MAXIMUM_THREADS"] = "2"
os.environ["NUMEXPR_NUM_THREADS"] = "2"
os.environ["TORCH_NUM_THREADS"] = "2"

import traceback
from PySide6.QtCore import qInstallMessageHandler

def handle_exception(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    print("\n==================================================", file=sys.stderr)
    print("CRITICAL RUNTIME EXCEPTION DETECTED:", file=sys.stderr)
    print("==================================================", file=sys.stderr)
    traceback.print_exception(exc_type, exc_value, exc_traceback, file=sys.stderr)
    print("==================================================\n", file=sys.stderr)

sys.excepthook = handle_exception

def qt_message_handler(mode, context, message):
    print(f"[Qt Msg]: {message}", file=sys.stderr)

qInstallMessageHandler(qt_message_handler)

import argparse
import ctypes
from PySide6.QtCore import Qt, QCoreApplication
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon, QFont, QFontDatabase

# QtWebEngine must be initialized before the QApplication exists. chat_page
# imports it only after sign-in, which is too late: Qt then cannot share
# OpenGL contexts and, depending on the GPU driver, the app crashes as the
# main window opens. Doing it here makes that path safe on every machine.
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
try:
    import PySide6.QtWebEngineWidgets  # noqa: F401
except ImportError:
    pass

# ===============================================================
# [1] DYNAMIC ROOT DETECTION
# ===============================================================
def resolve_base_dir():
    """Folder that contains core/. Must match core/paths.py get_base_path().

    Frozen layouts (core/ ships beside the app, never inside it):
      Windows/Linux: <root>/GhostDrive/GhostDrive(.exe)  -> <root>/core
      macOS:         <root>/GhostDrive.app/Contents/MacOS/GhostDrive -> <root>/core
    GHOSTDRIVE_CORE may point at a core folder directly (dev and testing).
    """
    override = os.environ.get("GHOSTDRIVE_CORE")
    if override and os.path.isdir(override):
        return os.path.dirname(os.path.abspath(override))
    if not getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(__file__))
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

# ===============================================================
# [2] PATH INJECTION
# ===============================================================
if getattr(sys, 'frozen', False) and not os.path.isdir(os.path.join(BASE_DIR, "core")):
    _msg = (f"GhostDrive could not find its 'core' folder.\n\n"
            f"Place the 'core' folder next to the GhostDrive application, "
            f"at:\n{os.path.join(BASE_DIR, 'core')}")
    try:
        import ctypes as _ct
        if sys.platform == "win32":
            _ct.windll.user32.MessageBoxW(0, _msg, "GhostDrive", 0x10)
    except Exception:
        pass
    print(_msg, file=sys.stderr)
    sys.exit(2)

sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "core"))
sys.path.insert(0, os.path.join(BASE_DIR, "core", "Everything_else"))

# ===============================================================
# [3] IMPORT CORE AFTER INJECTION
# core is loaded with importlib on purpose: PyInstaller only follows
# static imports, so this keeps core/ out of the executable bundle.
# ===============================================================
import importlib

try:
    _paths = importlib.import_module("core.paths")
except ImportError:
    _paths = importlib.import_module("paths")

BASE_PATH = _paths.BASE_PATH
CORE_DIR = _paths.CORE_DIR
EVERYTHING_ELSE = _paths.EVERYTHING_ELSE
USER_DATA = _paths.USER_DATA

PNG_ICON = os.path.join(EVERYTHING_ELSE, "ghost.png")
ICO_ICON = os.path.join(EVERYTHING_ELSE, "ghost.ico")
ICON_PATH = PNG_ICON if os.path.exists(PNG_ICON) else ICO_ICON

def print_system_info():
    try:
        importlib.import_module("core").print_system_summary()
    except ImportError:
        print("🖥️ GhostDrive Starting...")

def install_font_fallbacks():
    """Map the Windows-only fonts the stylesheets ask for to fonts that exist.

    The UI asks for 'Segoe UI', 'Segoe UI Semibold', 'Consolas' and (on
    non-Windows) 'Inter'. None of these ship with macOS. Qt does not crash on
    a missing family: it falls back on its own, but the first lookup scans
    every installed font (slow, and logged as "Populating font family
    aliases"). Registering substitutes makes the fallback explicit and fast,
    and the report below shows in the crash log what each name resolved to.
    """
    if sys.platform == "darwin":
        ui, mono = ["Helvetica Neue", "Helvetica", "Arial"], ["Menlo", "Monaco", "Courier New"]
    elif sys.platform == "win32":
        ui, mono = ["Segoe UI", "Arial"], ["Consolas", "Courier New"]
    else:
        ui = ["Inter", "Noto Sans", "DejaVu Sans", "Liberation Sans", "Ubuntu"]
        mono = ["DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Ubuntu Mono"]

    installed = set(QFontDatabase.families())
    report = []
    for wanted, candidates in (("Segoe UI", ui), ("Segoe UI Semibold", ui), ("Inter", ui),
                               ("Consolas", mono), ("Fira Code", mono)):
        if wanted in installed:
            report.append(f"{wanted}=installed")
            continue
        subs = [c for c in candidates if c in installed]
        if subs:
            QFont.insertSubstitutions(wanted, subs)
        report.append(f"{wanted}->{subs[0] if subs else 'Qt default'}")
    print("[fonts] " + ", ".join(report), file=sys.stderr)


def run_selftest():
    """Load every native component the way a real session does, then exit.

    Used by CI (and by support: GhostDrive --selftest) to catch missing
    DLLs/dylibs and missing hidden imports before users hit them. Writes to
    the crash log; exit code 0 = all good.
    """
    import traceback as tb
    results = []

    def step(name, fn):
        try:
            detail = fn()
            results.append((name, True, detail or ""))
        except BaseException as e:  # includes SystemExit from old code paths
            results.append((name, False, f"{type(e).__name__}: {e}\n{tb.format_exc()}"))

    def engine():
        mr = importlib.import_module("core.Everything_else.model_registry")
        if mr.ENGINE_IMPORT_ERROR:
            raise RuntimeError(mr.ENGINE_IMPORT_ERROR)
        import llama_cpp
        llama_cpp.llama_backend_init()
        info = llama_cpp.llama_print_system_info()
        return f"llama_cpp {llama_cpp.__version__}: {info.decode(errors='replace') if isinstance(info, bytes) else info}"

    step("core.paths", lambda: importlib.import_module("core.paths") and None)
    step("llama.cpp engine", engine)
    step("main window modules", lambda: importlib.import_module("ui.main_window") and None)
    step("QtWebEngine", lambda: importlib.import_module("PySide6.QtWebEngineWidgets") and None)
    step("pyqtgraph", lambda: importlib.import_module("pyqtgraph").__version__)
    step("torch", lambda: importlib.import_module("torch").__version__)
    step("whisper", lambda: (importlib.import_module("whisper"), "ok")[1])
    step("whisper assets", lambda: importlib.import_module("whisper.audio").mel_filters("cpu", 80).shape)
    step("sounddevice", lambda: importlib.import_module("sounddevice").get_portaudio_version()[1])
    step("agent daemon modules", lambda: importlib.import_module("core.Everything_else.agents.daemon") and None)

    ok = all(r[1] for r in results)
    lines = [f"[selftest] {'PASS' if passed else 'FAIL'} {name} {detail}".rstrip()
             for name, passed, detail in results]
    lines.append(f"[selftest] {'ALL PASSED' if ok else 'FAILED'} (log: {CRASH_LOG_PATH})")
    for line in lines:
        print(line, file=sys.stderr)
        # When stderr went to the log file, echo to the real stdout as well.
        if sys.stderr is CRASH_LOG and sys.__stdout__ is not None:
            try:
                print(line, file=sys.__stdout__)
            except Exception:
                pass
    return 0 if ok else 1


main_window = None

def launch_main(username, passphrase, fernet):
    global main_window
    GhostDriveMainWindow = importlib.import_module("ui.main_window").GhostDriveMainWindow
    main_window = GhostDriveMainWindow(username, passphrase, fernet)
    if os.path.exists(ICON_PATH):
        main_window.setWindowIcon(QIcon(ICON_PATH))
    main_window.show()

def main():
    parser = argparse.ArgumentParser(description="GhostDrive Launcher", add_help=False)
    parser.add_argument("--daemon", "--agent-daemon", action="store_true", help="Launch background AI Agent Daemon")
    parser.add_argument("--config", type=str, help="Path to specific agent JSON configuration file")
    parser.add_argument("--selftest", action="store_true", help="Load all native components and exit")
    args, _ = parser.parse_known_args()

    if args.selftest:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app = QApplication(sys.argv)
        install_font_fallbacks()
        sys.exit(run_selftest())

    if getattr(sys, 'frozen', False) and sys.platform == "win32":
        try:
            kernel32 = ctypes.WinDLL('kernel32')
            user32 = ctypes.WinDLL('user32')
            hWnd = kernel32.GetConsoleWindow()
            if hWnd != 0:
                user32.ShowWindow(hWnd, 6)
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("GhostDrive")
    install_font_fallbacks()

    if os.path.exists(ICON_PATH):
        app.setWindowIcon(QIcon(ICON_PATH))

    if args.daemon:
        AgentDaemonWindow = importlib.import_module("core.Everything_else.agents.daemon").AgentDaemonWindow
        AGENT_CONFIGS_DIR = importlib.import_module("core.paths").AGENT_CONFIGS_DIR
        
        if args.config:
            config_path = args.config
        else:
            enc_fallback = os.path.join(AGENT_CONFIGS_DIR, "active_agent.enc")
            json_fallback = os.path.join(AGENT_CONFIGS_DIR, "active_agent.json")
            config_path = enc_fallback if os.path.exists(enc_fallback) else json_fallback

        daemon_win = AgentDaemonWindow(config_path=config_path)
        if os.path.exists(ICON_PATH):
            daemon_win.setWindowIcon(QIcon(ICON_PATH))
        daemon_win.show()
        sys.exit(app.exec())

    if not getattr(sys, 'frozen', False):
        print_system_info()
    
    LoginWindow = importlib.import_module("ui.login_window").LoginWindow
    login = LoginWindow(on_login_success=launch_main)
    login.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()