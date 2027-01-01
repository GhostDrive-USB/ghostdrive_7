"""Centralized verbose logging and support diagnostics for GhostDrive.

Writes rotating, DEBUG-level diagnostic logs to a user-accessible folder
(`~/.ghostdrive/logs` by default) with automatic secret redaction, stdout/stderr
capture, uncaught exception hooks, Qt message forwarding, and native crash
faulthandler output.

Users encountering issues can be pointed directly to the logs folder and asked
to send the log file(s) to info@ghostdriveusb.com.
"""

from __future__ import annotations

import faulthandler
import io
import logging
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any, Optional

SUPPORT_EMAIL = "info@ghostdriveusb.com"
LOG_FILENAME = "ghostdrive.log"
NATIVE_CRASH_FILENAME = "native_crash.log"
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per rotating log file
BACKUP_COUNT = 5

VERBOSE_FORMAT = (
    "%(asctime)s.%(msecs)03d [%(levelname)s] [%(name)s] "
    "[%(threadName)s:%(thread)d] %(filename)s:%(lineno)d - %(message)s"
)
CONSOLE_FORMAT = "[%(levelname)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Patterns redacted before records are written to disk or console.
_SECRET_PATTERNS = [
    # Telegram bot tokens (e.g. 123456789:AAH...)
    (re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{30,}\b"), "[REDACTED_BOT_TOKEN]"),
    # Authorization / Bearer tokens
    (re.compile(r"(Bearer\s+)(?!\[REDACTED)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    # Common key=value or key: value secrets
    (
        re.compile(
            r"(?i)(['\"]?(?:passphrase|password|passwd|secret|api[_-]?key|bot[_-]?token|"
            r"access[_-]?token|auth[_-]?token|token|private[_-]?key|fernet[_-]?key|master[_-]?key)"
            r"['\"]?\s*[:=]\s*['\"]?)(?!\[REDACTED)([^'\"\s,;}]+)"
        ),
        r"\1[REDACTED]",
    ),
]

_STATE_LOCK = threading.RLock()
_TLS = threading.local()

_ORIGINAL_STDOUT = sys.stdout
_ORIGINAL_STDERR = sys.stderr
_ORIGINAL_EXCEPTHOOK = sys.excepthook
_ORIGINAL_THREAD_EXCEPTHOOK = threading.excepthook

_ACTIVE_LOG_DIR: Optional[str] = None
_ACTIVE_LOG_FILE: Optional[str] = None
_NATIVE_CRASH_FILE: Optional[io.TextIOWrapper] = None
_MANAGED_HANDLERS: list[logging.Handler] = []
_STREAMS_CAPTURED = False
_QT_HANDLER_INSTALLED = False
_SHOWING_ERROR_DIALOG = False


def redact_secrets(text: str) -> str:
    """Masks sensitive values such as passphrases, keys, and tokens."""
    if not text:
        return text
    sanitized = text
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips sensitive tokens/passphrases from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            redacted = redact_secrets(message)
            if redacted != message:
                record.msg = redacted
                record.args = ()
        except Exception:
            # Never drop a log record because formatting/redaction failed.
            pass
        return True


class _SkipCapturedStreamFilter(logging.Filter):
    """Prevents print() output captured by StreamToLogger from echoing twice to the console."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.name not in ("ghostdrive.stdout", "ghostdrive.stderr")


class _StreamToLogger:
    """Tees stdout/stderr writes into Python logging without losing console output."""

    def __init__(self, stream: Any, logger_name: str, level: int):
        self._stream = stream
        self._logger = logging.getLogger(logger_name)
        self._level = level
        self._buffer = ""
        self._lock = threading.Lock()

    @property
    def encoding(self) -> str:
        return getattr(self._stream, "encoding", "utf-8") or "utf-8"

    def write(self, data: Any) -> int:
        if data is None:
            return 0
        text = str(data)

        # Preserve original console output if available.
        if self._stream is not None:
            try:
                self._stream.write(text)
            except Exception:
                pass

        # Prevent recursion when logging itself writes to a stream.
        if getattr(_TLS, "in_stream_log", False):
            return len(text)

        _TLS.in_stream_log = True
        try:
            with self._lock:
                self._buffer += text
                while "\n" in self._buffer:
                    line, self._buffer = self._buffer.split("\n", 1)
                    self._emit_line(line)
        finally:
            _TLS.in_stream_log = False

        return len(text)

    def _emit_line(self, line: str) -> None:
        cleaned = line.rstrip("\r")
        if cleaned.strip():
            # Handle carriage-return progress updates by keeping the final segment.
            if "\r" in cleaned:
                cleaned = cleaned.rsplit("\r", 1)[-1]
            self._logger.log(self._level, cleaned)

    def flush(self) -> None:
        if self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass
        if getattr(_TLS, "in_stream_log", False):
            return
        _TLS.in_stream_log = True
        try:
            with self._lock:
                if self._buffer.strip():
                    self._emit_line(self._buffer)
                self._buffer = ""
        finally:
            _TLS.in_stream_log = False

    def isatty(self) -> bool:
        try:
            return bool(self._stream and self._stream.isatty())
        except Exception:
            return False

    def fileno(self) -> int:
        if self._stream is not None and hasattr(self._stream, "fileno"):
            return self._stream.fileno()
        raise io.UnsupportedOperation("Stream does not support fileno()")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def resolve_log_dir(preferred_dir: Optional[str] = None) -> str:
    """Returns a writable directory path for GhostDrive log files."""
    candidates: list[str] = []
    if preferred_dir:
        candidates.append(os.path.abspath(preferred_dir))

    try:
        from core.paths import LOGS_DIR
        candidates.append(os.path.abspath(LOGS_DIR))
    except Exception:
        candidates.append(os.path.abspath(os.path.join(os.path.expanduser("~"), ".ghostdrive", "logs")))

    candidates.append(os.path.abspath(os.path.join(tempfile.gettempdir(), "ghostdrive_logs")))

    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".write_test")
            with open(probe, "a", encoding="utf-8"):
                pass
            try:
                os.remove(probe)
            except OSError:
                pass
            return path
        except OSError:
            continue

    return candidates[-1]


def get_log_dir() -> str:
    """Returns the active log folder path (resolving the default if not yet initialized)."""
    if _ACTIVE_LOG_DIR:
        return _ACTIVE_LOG_DIR
    return resolve_log_dir()


def get_log_file_path() -> str:
    """Returns the active log file path."""
    if _ACTIVE_LOG_FILE:
        return _ACTIVE_LOG_FILE
    return os.path.join(get_log_dir(), LOG_FILENAME)


def get_support_message(summary: str = "") -> str:
    """Builds a user-facing message pointing to the logs folder and support email."""
    log_dir = get_log_dir()
    log_file = os.path.basename(get_log_file_path())
    parts = []
    if summary:
        parts.append(summary.strip())
    parts.append(
        f"Detailed logs are saved in:\n{log_dir}\n\n"
        f"Please email {log_file} (or any files in that folder) to:\n{SUPPORT_EMAIL}"
    )
    return "\n\n".join(parts)


def setup_logging(
    app_name: str = "ghostdrive",
    log_dir: Optional[str] = None,
    verbose_console: bool = False,
    capture_streams: bool = True,
    enable_faulthandler: bool = True,
    force: bool = False,
) -> str:
    """Initializes verbose rotating file logging and returns the active log file path.

    Safe to call multiple times: if already configured for the same log path
    and `force` is False, it leaves existing handlers intact.
    """
    global _ACTIVE_LOG_DIR, _ACTIVE_LOG_FILE, _NATIVE_CRASH_FILE, _STREAMS_CAPTURED

    resolved_dir = resolve_log_dir(log_dir)
    filename = f"{app_name}.log" if app_name else LOG_FILENAME
    target_log_file = os.path.abspath(os.path.join(resolved_dir, filename))

    with _STATE_LOCK:
        if (
            not force
            and _ACTIVE_LOG_FILE == target_log_file
            and _MANAGED_HANDLERS
        ):
            return target_log_file

        # Clean up any previously managed handlers before reconfiguring.
        root_logger = logging.getLogger()
        for handler in list(_MANAGED_HANDLERS):
            try:
                root_logger.removeHandler(handler)
                handler.close()
            except Exception:
                pass
        _MANAGED_HANDLERS.clear()

        root_logger.setLevel(logging.DEBUG)
        redactor = SecretRedactingFilter()

        # 1. Verbose rotating file handler (always DEBUG).
        file_handler = RotatingFileHandler(
            target_log_file,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
            delay=False,
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(VERBOSE_FORMAT, datefmt=DATE_FORMAT))
        file_handler.addFilter(redactor)
        file_handler._ghostdrive_managed = True  # type: ignore[attr-defined]
        root_logger.addHandler(file_handler)
        _MANAGED_HANDLERS.append(file_handler)

        # 2. Console handler writing to the original stderr (when present).
        if _ORIGINAL_STDERR is not None:
            console_handler = logging.StreamHandler(_ORIGINAL_STDERR)
            console_handler.setLevel(logging.DEBUG if verbose_console else logging.INFO)
            console_handler.setFormatter(logging.Formatter(CONSOLE_FORMAT))
            console_handler.addFilter(redactor)
            console_handler.addFilter(_SkipCapturedStreamFilter())
            console_handler._ghostdrive_managed = True  # type: ignore[attr-defined]
            root_logger.addHandler(console_handler)
            _MANAGED_HANDLERS.append(console_handler)

        _ACTIVE_LOG_DIR = resolved_dir
        _ACTIVE_LOG_FILE = target_log_file

        # 3. Tee stdout/stderr so existing print() calls and tracebacks land in the log.
        if capture_streams and not _STREAMS_CAPTURED:
            sys.stdout = _StreamToLogger(_ORIGINAL_STDOUT, "ghostdrive.stdout", logging.INFO)  # type: ignore[assignment]
            sys.stderr = _StreamToLogger(_ORIGINAL_STDERR, "ghostdrive.stderr", logging.WARNING)  # type: ignore[assignment]
            _STREAMS_CAPTURED = True

        # 4. Enable faulthandler to capture native C/C++ crashes (llama.cpp, torch, Qt).
        if enable_faulthandler:
            try:
                if _NATIVE_CRASH_FILE is not None:
                    try:
                        faulthandler.disable()
                    except Exception:
                        pass
                    try:
                        _NATIVE_CRASH_FILE.close()
                    except Exception:
                        pass
                crash_path = os.path.join(resolved_dir, NATIVE_CRASH_FILENAME)
                _NATIVE_CRASH_FILE = open(crash_path, "a", encoding="utf-8")
                _NATIVE_CRASH_FILE.write(
                    f"\n--- Session started {datetime.now().isoformat()} (PID {os.getpid()}) ---\n"
                )
                _NATIVE_CRASH_FILE.flush()
                faulthandler.enable(file=_NATIVE_CRASH_FILE, all_threads=True)
            except Exception as err:
                logging.getLogger("ghostdrive.logging").debug(
                    "faulthandler setup skipped: %s", err
                )

    return target_log_file


def shutdown_logging() -> None:
    """Restores streams, disables faulthandler, and closes managed log handlers."""
    global _NATIVE_CRASH_FILE, _STREAMS_CAPTURED, _ACTIVE_LOG_DIR, _ACTIVE_LOG_FILE

    with _STATE_LOCK:
        if _STREAMS_CAPTURED:
            sys.stdout = _ORIGINAL_STDOUT
            sys.stderr = _ORIGINAL_STDERR
            _STREAMS_CAPTURED = False

        if _NATIVE_CRASH_FILE is not None:
            try:
                faulthandler.disable()
            except Exception:
                pass
            try:
                _NATIVE_CRASH_FILE.close()
            except Exception:
                pass
            _NATIVE_CRASH_FILE = None

        root_logger = logging.getLogger()
        for handler in list(_MANAGED_HANDLERS):
            try:
                handler.flush()
                root_logger.removeHandler(handler)
                handler.close()
            except Exception:
                pass
        _MANAGED_HANDLERS.clear()
        _ACTIVE_LOG_DIR = None
        _ACTIVE_LOG_FILE = None


def log_system_diagnostics(extra: Optional[dict[str, Any]] = None) -> None:
    """Writes a verbose diagnostic header with OS, hardware, and path info.

    Intentionally avoids logging vault contents, filenames inside the vault,
    passphrases, or secret environment variables.
    """
    log = logging.getLogger("ghostdrive.startup")
    now_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")

    log.info("=" * 72)
    log.info("GHOSTDRIVE SESSION STARTED")
    log.info("Timestamp: %s local (%s UTC)", now_local, now_utc)
    log.info("Support Contact: %s", SUPPORT_EMAIL)
    log.info("Log Directory: %s", get_log_dir())
    log.info("Log File: %s", get_log_file_path())
    log.info("PID: %s | Frozen: %s", os.getpid(), getattr(sys, "frozen", False))
    log.info("Executable: %s", sys.executable)
    log.info("Command Args: %s", redact_secrets(" ".join(sys.argv)))
    log.info(
        "OS: %s %s (%s) | Machine: %s | Python: %s",
        platform.system(),
        platform.release(),
        platform.version(),
        platform.machine(),
        platform.python_version(),
    )

    try:
        from core.paths import BASE_PATH, MODELS_DIR, USER_DATA

        log.info("BASE_PATH: %s (exists=%s)", BASE_PATH, os.path.isdir(BASE_PATH))
        log.info("USER_DATA exists: %s", os.path.isdir(USER_DATA))
        if os.path.isdir(MODELS_DIR):
            model_files = sorted(
                f for f in os.listdir(MODELS_DIR) if f.lower().endswith((".gguf", ".pt"))
            )
            log.info("MODELS_DIR: %s (%d model files: %s)", MODELS_DIR, len(model_files), model_files)
        else:
            log.info("MODELS_DIR: %s (missing)", MODELS_DIR)
    except Exception as err:
        log.debug("Path diagnostics unavailable: %s", err)

    try:
        from core.platform_utils import get_gpu_info, get_platform_info

        p_info = get_platform_info()
        log.debug("Platform details: %s", p_info)
        gpu = get_gpu_info()
        log.info("GPU: %s", gpu if gpu else "None detected (CPU mode)")
    except Exception as err:
        log.debug("Platform/GPU diagnostics unavailable: %s", err)

    try:
        import psutil

        vm = psutil.virtual_memory()
        log.info(
            "CPU cores: %s | RAM: %.1f GB total, %.1f GB available (%.0f%% used)",
            os.cpu_count(),
            vm.total / (1024 ** 3),
            vm.available / (1024 ** 3),
            vm.percent,
        )
        disk = psutil.disk_usage(get_log_dir())
        log.info(
            "Log disk: %.1f GB free / %.1f GB total (%.0f%% used)",
            disk.free / (1024 ** 3),
            disk.total / (1024 ** 3),
            disk.percent,
        )
    except Exception as err:
        log.debug("psutil diagnostics unavailable: %s", err)

    if extra:
        for key, value in extra.items():
            log.info("%s: %s", key, redact_secrets(str(value)))

    log.info("=" * 72)


def install_qt_message_handler() -> None:
    """Routes Qt log messages (debug/warning/critical/fatal) into Python logging."""
    global _QT_HANDLER_INSTALLED
    if _QT_HANDLER_INSTALLED:
        return

    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return

    qt_logger = logging.getLogger("Qt")

    def _qt_message_handler(mode, context, message):
        level_map = {
            QtMsgType.QtDebugMsg: logging.DEBUG,
            QtMsgType.QtInfoMsg: logging.INFO,
            QtMsgType.QtWarningMsg: logging.WARNING,
            QtMsgType.QtCriticalMsg: logging.ERROR,
            QtMsgType.QtFatalMsg: logging.CRITICAL,
        }
        level = level_map.get(mode, logging.INFO)
        ctx_parts = []
        if context is not None:
            if getattr(context, "file", None):
                ctx_parts.append(f"{context.file}:{context.line}")
            if getattr(context, "function", None):
                ctx_parts.append(str(context.function))
        if ctx_parts:
            qt_logger.log(level, "[%s] %s", " | ".join(ctx_parts), message)
        else:
            qt_logger.log(level, "%s", message)

    qInstallMessageHandler(_qt_message_handler)
    _QT_HANDLER_INSTALLED = True


def install_exception_hooks(enable_qt_dialog: bool = True) -> None:
    """Installs global main-thread and background-thread exception hooks."""
    crash_logger = logging.getLogger("ghostdrive.crash")

    def _handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            _ORIGINAL_EXCEPTHOOK(exc_type, exc_value, exc_traceback)
            return

        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        crash_logger.critical(
            "UNCAUGHT EXCEPTION [%s]: %s\n%s",
            exc_type.__name__,
            exc_value,
            tb_text,
        )

        # Flush immediately so the crash log is persisted before any exit/dialog.
        for handler in logging.getLogger().handlers:
            try:
                handler.flush()
            except Exception:
                pass

        if enable_qt_dialog and threading.current_thread() is threading.main_thread():
            _maybe_show_crash_dialog(
                title="GhostDrive Error",
                summary=f"An unexpected error occurred: {exc_value}",
                detail=tb_text,
            )

    def _handle_thread_exception(args):
        if args.exc_type and issubclass(args.exc_type, SystemExit):
            return
        thread_name = args.thread.name if args.thread else "BackgroundThread"
        tb_text = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        crash_logger.critical(
            "UNCAUGHT THREAD EXCEPTION (%s) [%s]: %s\n%s",
            thread_name,
            args.exc_type.__name__ if args.exc_type else "Unknown",
            args.exc_value,
            tb_text,
        )
        for handler in logging.getLogger().handlers:
            try:
                handler.flush()
            except Exception:
                pass

    sys.excepthook = _handle_exception
    threading.excepthook = _handle_thread_exception


def _maybe_show_crash_dialog(title: str, summary: str, detail: str = "") -> None:
    """Shows a non-recursive Qt error dialog if a QApplication is currently running."""
    global _SHOWING_ERROR_DIALOG
    if _SHOWING_ERROR_DIALOG:
        return
    try:
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            return
        _SHOWING_ERROR_DIALOG = True
        try:
            show_error_dialog(title=title, message=summary, detail=detail)
        finally:
            _SHOWING_ERROR_DIALOG = False
    except Exception:
        pass


def open_log_folder(log_dir: Optional[str] = None) -> bool:
    """Opens the GhostDrive logs folder in the OS file manager."""
    target = os.path.abspath(log_dir or get_log_dir())
    try:
        os.makedirs(target, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except Exception as err:
        logging.getLogger("ghostdrive.logging").warning(
            "Failed to open log folder '%s': %s", target, err
        )
        return False


def show_support_dialog(parent=None) -> None:
    """Displays a dialog showing the logs folder, support email, and quick actions."""
    _build_support_dialog(
        parent=parent,
        title="GhostDrive Logs & Support",
        heading="HAVING ISSUES? SEND US YOUR LOGS",
        summary=(
            "GhostDrive automatically saves detailed diagnostic logs to help troubleshoot issues. "
            f"If something goes wrong, please attach the log file(s) from the folder below "
            f"and email them to {SUPPORT_EMAIL}."
        ),
        detail="",
        is_error=False,
    )


def show_error_dialog(title: str, message: str, detail: str = "", parent=None) -> None:
    """Displays an error dialog pointing the user to the log folder and support email."""
    _build_support_dialog(
        parent=parent,
        title=title,
        heading=title.upper(),
        summary=(
            f"{message}\n\n"
            f"Diagnostic logs have been saved to the folder below. "
            f"Please email them to {SUPPORT_EMAIL} so we can help resolve this issue."
        ),
        detail=detail,
        is_error=True,
    )


def _build_support_dialog(
    parent,
    title: str,
    heading: str,
    summary: str,
    detail: str,
    is_error: bool,
) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QTextEdit,
        QVBoxLayout,
    )

    log_dir = get_log_dir()
    log_file = get_log_file_path()
    accent = "#da3633" if is_error else "#58a6ff"

    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(560)
    dialog.setStyleSheet(
        f"""
        QDialog {{
            background-color: #0d1117;
            color: #c9d1d9;
            font-family: 'Segoe UI', 'Inter', sans-serif;
        }}
        QLabel {{
            color: #c9d1d9;
            background: transparent;
        }}
        QLineEdit, QTextEdit {{
            background-color: #161b22;
            color: #58a6ff;
            border: 1px solid #30363d;
            border-radius: 6px;
            padding: 8px;
            font-family: 'Consolas', 'Menlo', monospace;
            font-size: 12px;
        }}
        QPushButton {{
            background-color: #21262d;
            color: #c9d1d9;
            border: 1px solid #30363d;
            border-radius: 6px;
            padding: 8px 14px;
            font-weight: 700;
            font-size: 11px;
        }}
        QPushButton:hover {{
            border-color: #58a6ff;
            color: #ffffff;
        }}
        QPushButton#PrimaryBtn {{
            background-color: #1f6feb;
            border-color: #58a6ff;
            color: #ffffff;
        }}
        QPushButton#PrimaryBtn:hover {{
            background-color: #388bfd;
        }}
        """
    )

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 22, 24, 22)
    layout.setSpacing(12)

    heading_lbl = QLabel(heading)
    heading_lbl.setStyleSheet(
        f"color: {accent}; font-size: 14px; font-weight: 900; letter-spacing: 1.5px;"
    )
    layout.addWidget(heading_lbl)

    summary_lbl = QLabel(summary)
    summary_lbl.setWordWrap(True)
    summary_lbl.setStyleSheet("color: #c9d1d9; font-size: 12px; line-height: 1.4;")
    layout.addWidget(summary_lbl)

    folder_title = QLabel("LOGS FOLDER")
    folder_title.setStyleSheet(
        "color: #8b949e; font-size: 10px; font-weight: 800; letter-spacing: 1px; margin-top: 4px;"
    )
    layout.addWidget(folder_title)

    path_field = QLineEdit(log_dir)
    path_field.setReadOnly(True)
    path_field.setCursorPosition(0)
    layout.addWidget(path_field)

    file_lbl = QLabel(f"Active log file: {os.path.basename(log_file)}")
    file_lbl.setStyleSheet("color: #8b949e; font-size: 11px; font-family: 'Consolas', monospace;")
    layout.addWidget(file_lbl)

    email_title = QLabel("SEND LOGS TO")
    email_title.setStyleSheet(
        "color: #8b949e; font-size: 10px; font-weight: 800; letter-spacing: 1px; margin-top: 4px;"
    )
    layout.addWidget(email_title)

    email_field = QLineEdit(SUPPORT_EMAIL)
    email_field.setReadOnly(True)
    email_field.setStyleSheet("color: #ffb000; font-weight: bold;")
    layout.addWidget(email_field)

    if detail:
        detail_title = QLabel("TECHNICAL DETAILS")
        detail_title.setStyleSheet(
            "color: #8b949e; font-size: 10px; font-weight: 800; letter-spacing: 1px; margin-top: 4px;"
        )
        layout.addWidget(detail_title)

        detail_box = QTextEdit()
        detail_box.setReadOnly(True)
        detail_box.setPlainText(redact_secrets(detail))
        detail_box.setFixedHeight(140)
        detail_box.setStyleSheet("color: #f85149; font-size: 11px;")
        layout.addWidget(detail_box)

    privacy_lbl = QLabel(
        "Privacy note: Passphrases, vault contents, and encryption keys are not written to logs."
    )
    privacy_lbl.setWordWrap(True)
    privacy_lbl.setStyleSheet("color: #8b949e; font-size: 10px; font-style: italic;")
    layout.addWidget(privacy_lbl)

    feedback_lbl = QLabel("")
    feedback_lbl.setStyleSheet("color: #3fb950; font-size: 11px;")
    feedback_lbl.setAlignment(Qt.AlignRight)
    layout.addWidget(feedback_lbl)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)

    open_btn = QPushButton("OPEN LOGS FOLDER")
    open_btn.setObjectName("PrimaryBtn")
    open_btn.setCursor(Qt.PointingHandCursor)

    copy_path_btn = QPushButton("COPY PATH")
    copy_path_btn.setCursor(Qt.PointingHandCursor)

    copy_email_btn = QPushButton("COPY EMAIL")
    copy_email_btn.setCursor(Qt.PointingHandCursor)

    close_btn = QPushButton("OK" if is_error else "CLOSE")
    close_btn.setCursor(Qt.PointingHandCursor)

    def _on_open():
        if open_log_folder(log_dir):
            feedback_lbl.setText("Opened logs folder.")
        else:
            feedback_lbl.setText("Could not open folder automatically — copy the path above.")

    def _copy(value: str, label: str):
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(value)
            feedback_lbl.setText(f"Copied {label} to clipboard.")

    open_btn.clicked.connect(_on_open)
    copy_path_btn.clicked.connect(lambda: _copy(log_dir, "logs folder path"))
    copy_email_btn.clicked.connect(lambda: _copy(SUPPORT_EMAIL, "support email"))
    close_btn.clicked.connect(dialog.accept)

    btn_row.addWidget(open_btn)
    btn_row.addWidget(copy_path_btn)
    btn_row.addWidget(copy_email_btn)
    btn_row.addStretch()
    btn_row.addWidget(close_btn)
    layout.addLayout(btn_row)

    dialog.exec()
