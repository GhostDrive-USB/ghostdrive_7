import logging
import os
import sys
import threading
import types
from logging.handlers import RotatingFileHandler

import pytest

from core import logging_utils, paths


@pytest.fixture(autouse=True)
def reset_logging():
    """Ensure every test starts and ends with clean logging state."""
    orig_excepthook = sys.excepthook
    orig_thread_excepthook = threading.excepthook
    yield
    logging_utils.shutdown_logging()
    sys.excepthook = orig_excepthook
    threading.excepthook = orig_thread_excepthook


def test_logs_dir_defined_under_host_hidden_dir():
    assert paths.LOGS_DIR == os.path.join(paths.HOST_HIDDEN_DIR, "logs")


def test_setup_logging_creates_verbose_rotating_file(tmp_path):
    log_file = logging_utils.setup_logging(
        app_name="test_app",
        log_dir=str(tmp_path / "logs"),
        capture_streams=False,
        enable_faulthandler=False,
    )

    assert os.path.isfile(log_file)
    assert os.path.dirname(log_file) == str(tmp_path / "logs")

    logger = logging.getLogger("ghostdrive.test")
    logger.debug("verbose debug entry %s", 42)
    logger.info("info entry")

    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "[DEBUG]" in content
    assert "verbose debug entry 42" in content
    assert "[INFO]" in content
    assert "info entry" in content
    assert "ghostdrive.test" in content


def test_setup_logging_uses_rotating_handler_and_is_idempotent(tmp_path):
    log_dir = str(tmp_path / "logs")
    path1 = logging_utils.setup_logging(
        log_dir=log_dir, capture_streams=False, enable_faulthandler=False
    )
    count1 = len(logging_utils._MANAGED_HANDLERS)

    path2 = logging_utils.setup_logging(
        log_dir=log_dir, capture_streams=False, enable_faulthandler=False
    )
    count2 = len(logging_utils._MANAGED_HANDLERS)

    assert path1 == path2
    assert count1 == count2

    file_handlers = [
        h for h in logging_utils._MANAGED_HANDLERS if isinstance(h, RotatingFileHandler)
    ]
    assert len(file_handlers) == 1
    assert file_handlers[0].maxBytes == logging_utils.MAX_LOG_BYTES
    assert file_handlers[0].backupCount == logging_utils.BACKUP_COUNT


def test_secret_redaction_masks_sensitive_values(tmp_path):
    log_file = logging_utils.setup_logging(
        log_dir=str(tmp_path / "logs"),
        capture_streams=False,
        enable_faulthandler=False,
    )

    logger = logging.getLogger("ghostdrive.security_test")
    logger.info("passphrase=SuperSecretValue123")
    logger.info("token: 123456789:AAHxyzABCdefGHIjklMNOpqrSTUvwxYZ1234")
    logger.info("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig")
    logger.info("private_key='my_hex_key'")

    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "SuperSecretValue123" not in content
    assert "AAHxyzABCdefGHIjklMNOpqrSTUvwxYZ1234" not in content
    assert "eyJhbGciOiJIUzI1NiJ9" not in content
    assert "my_hex_key" not in content
    assert "[REDACTED]" in content
    assert "[REDACTED_BOT_TOKEN]" in content


def test_stream_capture_records_stdout_and_stderr_without_recursion(tmp_path):
    log_file = logging_utils.setup_logging(
        log_dir=str(tmp_path / "logs"),
        capture_streams=True,
        enable_faulthandler=False,
    )

    print("captured stdout line")
    print("captured stderr line", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()

    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "captured stdout line" in content
    assert "captured stderr line" in content
    assert "ghostdrive.stdout" in content
    assert "ghostdrive.stderr" in content


def test_stream_capture_handles_none_streams(tmp_path, monkeypatch):
    monkeypatch.setattr(logging_utils, "_ORIGINAL_STDOUT", None)
    monkeypatch.setattr(logging_utils, "_ORIGINAL_STDERR", None)

    log_file = logging_utils.setup_logging(
        log_dir=str(tmp_path / "logs"),
        capture_streams=True,
        enable_faulthandler=False,
    )

    print("headless print message")
    sys.stdout.flush()
    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "headless print message" in content


def test_support_message_contains_folder_and_email(tmp_path):
    log_dir = str(tmp_path / "logs")
    logging_utils.setup_logging(
        log_dir=log_dir, capture_streams=False, enable_faulthandler=False
    )

    msg = logging_utils.get_support_message("Boom happened")
    assert "Boom happened" in msg
    assert log_dir in msg
    assert "info@ghostdriveusb.com" in msg


def test_exception_hooks_log_main_and_thread_tracebacks(tmp_path):
    log_file = logging_utils.setup_logging(
        log_dir=str(tmp_path / "logs"),
        capture_streams=False,
        enable_faulthandler=False,
    )
    logging_utils.install_exception_hooks(enable_qt_dialog=False)

    try:
        raise RuntimeError("synthetic main crash")
    except RuntimeError:
        sys.excepthook(*sys.exc_info())

    try:
        raise ValueError("synthetic thread crash")
    except ValueError:
        exc_type, exc_val, exc_tb = sys.exc_info()
        args = types.SimpleNamespace(
            exc_type=exc_type,
            exc_value=exc_val,
            exc_traceback=exc_tb,
            thread=threading.Thread(name="WorkerTest"),
        )
        threading.excepthook(args)

    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "UNCAUGHT EXCEPTION [RuntimeError]: synthetic main crash" in content
    assert "UNCAUGHT THREAD EXCEPTION (WorkerTest) [ValueError]: synthetic thread crash" in content


def test_log_system_diagnostics_excludes_vault_filenames(tmp_path, monkeypatch):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    secret_file = vault_dir / "ghost_super_secret_filename.dat"
    secret_file.write_bytes(b"encrypted")

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "sample.gguf").write_bytes(b"model")

    monkeypatch.setattr(paths, "USER_DATA", str(vault_dir))
    monkeypatch.setattr(paths, "MODELS_DIR", str(models_dir))

    log_file = logging_utils.setup_logging(
        log_dir=str(tmp_path / "logs"),
        capture_streams=False,
        enable_faulthandler=False,
    )
    logging_utils.log_system_diagnostics({"Mode": "test"})
    logging_utils.shutdown_logging()

    content = open(log_file, encoding="utf-8").read()
    assert "GHOSTDRIVE SESSION STARTED" in content
    assert "info@ghostdriveusb.com" in content
    assert "sample.gguf" in content
    assert "ghost_super_secret_filename.dat" not in content
    assert "Mode: test" in content


def test_resolve_log_dir_falls_back_when_preferred_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file blocking mkdir", encoding="utf-8")

    fallback_dir = tmp_path / "fallback_logs"
    monkeypatch.setattr(paths, "LOGS_DIR", str(fallback_dir))

    resolved = logging_utils.resolve_log_dir(str(blocker / "sub"))
    assert resolved == str(fallback_dir)
    assert fallback_dir.is_dir()
