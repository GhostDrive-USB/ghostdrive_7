# main.py

import sys
import os
import logging
import argparse
import ctypes

# ===============================================================
# [0] THREAD LIMITS (PERFORMANCE)
# ===============================================================
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["MKL_NUM_THREADS"] = "2"
os.environ["OPENBLAS_NUM_THREADS"] = "2"
os.environ["VECLIB_MAXIMUM_THREADS"] = "2"
os.environ["NUMEXPR_NUM_THREADS"] = "2"
os.environ["TORCH_NUM_THREADS"] = "2"

# ===============================================================
# [1] DYNAMIC ROOT DETECTION
# ===============================================================
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(sys.executable), ".."))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ===============================================================
# [2] PATH INJECTION
# ===============================================================
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "core"))
sys.path.insert(0, os.path.join(BASE_DIR, "core", "Everything_else"))

# ===============================================================
# [3] VERBOSE LOGGING & GLOBAL EXCEPTION HOOKS
# ===============================================================
from core.logging_utils import (
    SUPPORT_EMAIL,
    get_log_dir,
    get_support_message,
    install_exception_hooks,
    install_qt_message_handler,
    log_system_diagnostics,
    setup_logging,
    show_error_dialog,
)

_is_daemon_mode = any(arg in ("--daemon", "--agent-daemon") for arg in sys.argv[1:])
_verbose_console = "--verbose" in sys.argv[1:] or os.environ.get("GHOSTDRIVE_DEBUG") == "1"

LOG_FILE_PATH = setup_logging(
    app_name="daemon" if _is_daemon_mode else "ghostdrive",
    verbose_console=_verbose_console,
)
install_exception_hooks(enable_qt_dialog=True)
logger = logging.getLogger("ghostdrive.main")
log_system_diagnostics({"Mode": "daemon" if _is_daemon_mode else "desktop"})

try:
    install_qt_message_handler()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QIcon
except Exception as qt_err:
    logger.critical("Failed to import PySide6: %s", qt_err, exc_info=True)
    print(get_support_message(f"GhostDrive failed to start: {qt_err}"), file=sys.stderr)
    raise

# ===============================================================
# [4] IMPORT CORE PATHS AFTER INJECTION
# ===============================================================
try:
    from core.paths import BASE_PATH, CORE_DIR, EVERYTHING_ELSE, USER_DATA
except ImportError:
    import paths as core_paths
    BASE_PATH = core_paths.BASE_PATH
    CORE_DIR = core_paths.CORE_DIR
    EVERYTHING_ELSE = core_paths.EVERYTHING_ELSE
    USER_DATA = core_paths.USER_DATA

PNG_ICON = os.path.join(EVERYTHING_ELSE, "ghost.png")
ICO_ICON = os.path.join(EVERYTHING_ELSE, "ghost.ico")
ICON_PATH = PNG_ICON if os.path.exists(PNG_ICON) else ICO_ICON

def print_system_info():
    try:
        from core import print_system_summary
        print_system_summary()
    except ImportError:
        print("🖥️ GhostDrive Starting...")
    print(f"Logs folder: {get_log_dir()} (send to {SUPPORT_EMAIL} if you have issues)")

main_window = None

def launch_main(username, passphrase, fernet):
    global main_window
    logger.info("Launching main window for user '%s'", username)
    try:
        from ui.main_window import GhostDriveMainWindow
        main_window = GhostDriveMainWindow(username, passphrase, fernet)
        if os.path.exists(ICON_PATH):
            main_window.setWindowIcon(QIcon(ICON_PATH))
        main_window.show()
        logger.info("Main window displayed successfully.")
    except Exception as exc:
        logger.critical("Failed to launch main window: %s", exc, exc_info=True)
        show_error_dialog(
            title="GhostDrive Launch Error",
            message=f"Could not open the main window: {exc}",
            detail=str(exc),
        )

def main():
    parser = argparse.ArgumentParser(description="GhostDrive Launcher", add_help=False)
    parser.add_argument("--daemon", "--agent-daemon", action="store_true", help="Launch background AI Agent Daemon")
    parser.add_argument("--config", type=str, help="Path to specific agent JSON configuration file")
    parser.add_argument("--verbose", action="store_true", help="Also emit DEBUG logs to the console")
    args, _ = parser.parse_known_args()

    logger.debug("Parsed CLI args: daemon=%s config=%s verbose=%s", args.daemon, args.config, args.verbose)

    if getattr(sys, 'frozen', False) and sys.platform == "win32":
        try:
            kernel32 = ctypes.WinDLL('kernel32')
            user32 = ctypes.WinDLL('user32')
            hWnd = kernel32.GetConsoleWindow()
            if hWnd != 0:
                user32.ShowWindow(hWnd, 6)
        except Exception as exc:
            logger.debug("Failed to minimize Windows console: %s", exc)

    app = QApplication(sys.argv)
    app.setApplicationName("GhostDrive")
    
    if os.path.exists(ICON_PATH):
        app.setWindowIcon(QIcon(ICON_PATH))

    if args.daemon:
        from core.Everything_else.agents.daemon import AgentDaemonWindow
        from core.paths import AGENT_CONFIGS_DIR
        
        if args.config:
            config_path = args.config
        else:
            enc_fallback = os.path.join(AGENT_CONFIGS_DIR, "active_agent.enc")
            json_fallback = os.path.join(AGENT_CONFIGS_DIR, "active_agent.json")
            config_path = enc_fallback if os.path.exists(enc_fallback) else json_fallback

        logger.info("Starting AgentDaemonWindow with config: %s", config_path)
        daemon_win = AgentDaemonWindow(config_path=config_path)
        if os.path.exists(ICON_PATH):
            daemon_win.setWindowIcon(QIcon(ICON_PATH))
        daemon_win.show()
        exit_code = app.exec()
        logger.info("AgentDaemonWindow exited with code %s", exit_code)
        sys.exit(exit_code)

    if not getattr(sys, 'frozen', False):
        print_system_info()
    
    from ui.login_window import LoginWindow
    login = LoginWindow(on_login_success=launch_main)
    login.show()
    logger.info("Login window displayed. Logs: %s", LOG_FILE_PATH)
    exit_code = app.exec()
    logger.info("GhostDrive exited with code %s", exit_code)
    sys.exit(exit_code)

if __name__ == "__main__":
    main()