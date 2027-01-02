"""Crash-safe writes for user data.

GhostDrive runs from USB drives, so a write can be cut short at any moment.
Opening the real file with "wb" truncates it first, which turns an interrupted
save into permanent data loss. Everything that persists user data should go
through this module instead.
"""

import logging
import os
import tempfile
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)


def atomic_write_bytes(path, data: bytes) -> None:
    """Replace `path` with `data`, leaving the old file intact if anything fails.

    The file is created readable by its owner only, where the OS supports it.
    """
    path = os.fspath(path)
    fd, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(path) or ".", prefix=".ghost_", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def save_encrypted(path, fernet: Fernet, plaintext: bytes) -> None:
    """Encrypt `plaintext` and atomically write it to `path`.

    Loaders fall back to empty defaults when a file can't be decrypted, so a
    plain overwrite here would destroy data that may still be recoverable.
    An existing file this key can't read is renamed out of the way instead.
    """
    path = os.fspath(path)
    token = fernet.encrypt(plaintext)
    if os.path.exists(path) and not _can_decrypt(path, fernet):
        _set_aside(path)
    atomic_write_bytes(path, token)


def _can_decrypt(path: str, fernet: Fernet) -> bool:
    with open(path, "rb") as f:
        existing = f.read()
    try:
        fernet.decrypt(existing)
    except InvalidToken:
        return False
    return True


def _set_aside(path: str) -> str:
    base = f"{path}.unreadable-{datetime.now():%Y%m%d-%H%M%S}"
    backup, n = base, 1
    while os.path.exists(backup):
        backup, n = f"{base}-{n}", n + 1
    os.rename(path, backup)
    logger.warning("Could not decrypt %s; kept the original as %s", path, backup)
    return backup
