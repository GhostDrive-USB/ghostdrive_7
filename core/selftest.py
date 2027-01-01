"""Headless self-test for GhostDrive builds.

Run a packaged app with ``--self-test`` to check that it can start on this
machine: the bundled Python runtime loads, native libraries (Qt, llama.cpp,
torch) import, and the data files the app looks for are where it expects
them. CI runs this against every build after unpacking it to a fresh folder,
so a broken package fails the build instead of reaching users.

The test never opens a window, never touches vault data and never loads a
model. It exits 0 when every required check passes and 1 otherwise.
"""

import importlib
import json
import os
import platform
import sys
import traceback

# Checks shared by both executables.
COMMON_MODULES = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "cryptography.fernet",
    "yaml",
    "requests",
    "psutil",
    "core.paths",
]

APP_PROFILES = {
    "GhostDrive": {
        "modules": COMMON_MODULES + [
            "numpy",
            "torch",
            "whisper",
            "llama_cpp",
            # Runs the llama.cpp DLL search-path setup, exactly as the Chat page does.
            "core.Everything_else.model_registry",
            "core.Everything_else.encryption_engine",
            "core.Everything_else.ghostvault",
            "ui.login_window",
            "ui.main_window",
        ],
        # Missing these degrades a feature but the app still opens.
        "optional_modules": ["sounddevice"],
        "files": [
            ("models.yaml", ("MODELS_DIR", "models.yaml")),
            ("game data", ("GAMES_DIR", "bvz_game_data.json")),
        ],
    },
    "GhostDriveAgents": {
        "modules": COMMON_MODULES + [
            "llama_cpp",
            "core.Everything_else.agents.decrypt_agent",
            "core.Everything_else.agents.ram_manager",
            "core.Everything_else.agents.telegram_bot",
            "core.Everything_else.agents.tool_runner",
            "core.Everything_else.agents.deploy_agent",
        ],
        "optional_modules": [],
        "files": [],
    },
}


def _say(line):
    # Windowed builds on Windows have no stdout.
    stream = sys.stdout or sys.stderr
    if stream is not None:
        try:
            print(line, file=stream, flush=True)
        except Exception:
            pass


def _check_import(name):
    try:
        importlib.import_module(name)
        return True, ""
    except BaseException as exc:  # model_registry calls sys.exit() on failure
        detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        return False, detail


def _check_whisper_assets():
    try:
        import whisper
    except BaseException as exc:
        return False, f"whisper not importable: {exc}"
    assets = os.path.join(os.path.dirname(whisper.__file__), "assets")
    needed = ["mel_filters.npz"]
    missing = [n for n in needed if not os.path.isfile(os.path.join(assets, n))]
    if missing:
        return False, f"missing in {assets}: {', '.join(missing)}"
    return True, assets


def _check_qt():
    try:
        from PySide6.QtWidgets import QApplication, QWidget

        app = QApplication.instance() or QApplication([sys.argv[0]])
        widget = QWidget()
        widget.resize(10, 10)
        widget.deleteLater()
        app.processEvents()
        return True, f"platform={app.platformName()}"
    except BaseException as exc:
        return False, "".join(traceback.format_exception_only(type(exc), exc)).strip()


def run_self_test(app_name="GhostDrive", report_path=None):
    """Runs every check for ``app_name`` and returns a process exit code."""
    # No display on CI runners, and the test must never show a window.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    profile = APP_PROFILES[app_name]
    results = []

    def record(name, ok, detail="", required=True):
        results.append({"check": name, "ok": ok, "required": required, "detail": detail})
        mark = "PASS" if ok else ("FAIL" if required else "WARN")
        _say(f"[{mark}] {name}" + (f" -- {detail}" if detail else ""))

    _say(f"GhostDrive self-test: {app_name}")
    _say(f"  python   {sys.version.split()[0]} ({platform.machine()})")
    _say(f"  frozen   {bool(getattr(sys, 'frozen', False))}")
    _say(f"  exe      {sys.executable}")

    for mod in profile["modules"]:
        ok, detail = _check_import(mod)
        record(f"import {mod}", ok, detail)

    for mod in profile["optional_modules"]:
        ok, detail = _check_import(mod)
        record(f"import {mod}", ok, detail, required=False)

    if "whisper" in profile["modules"]:
        ok, detail = _check_whisper_assets()
        record("whisper assets", ok, detail)

    try:
        import core.paths as paths

        _say(f"  base     {paths.BASE_PATH}")
        for label, (attr, filename) in profile["files"]:
            path = os.path.join(getattr(paths, attr), filename)
            record(f"data file: {label}", os.path.isfile(path), path)
    except BaseException as exc:
        record("resolve data paths", False, str(exc))

    ok, detail = _check_qt()
    record("Qt application", ok, detail)

    failed = [r for r in results if r["required"] and not r["ok"]]
    passed = not failed
    _say(f"RESULT: {'PASS' if passed else 'FAIL'} ({len(failed)} required check(s) failed)")

    if report_path:
        report = {
            "app": app_name,
            "passed": passed,
            "python": sys.version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "frozen": bool(getattr(sys, "frozen", False)),
            "executable": sys.executable,
            "results": results,
        }
        try:
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)
        except Exception as exc:
            _say(f"could not write report to {report_path}: {exc}")

    return 0 if passed else 1


def self_test_requested(argv=None):
    """Returns (requested, report_path) from the command line."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" not in argv:
        return False, None
    report = None
    if "--self-test-report" in argv:
        idx = argv.index("--self-test-report")
        if idx + 1 < len(argv):
            report = argv[idx + 1]
    return True, report
