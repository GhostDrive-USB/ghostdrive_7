"""User data must survive interrupted writes and saves made with the wrong key."""

import os
import sys

import pytest
from cryptography.fernet import Fernet

from core import storage
from core.Everything_else import health_manager, inventory_manager, manifest_manager
from core.Everything_else.encryption_engine import GhostEngine


def _set_aside_files(directory):
    return [p for p in directory.rglob("*") if ".unreadable-" in p.name]


def test_atomic_write_replaces_content_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "data.bin"
    storage.atomic_write_bytes(target, b"one")
    storage.atomic_write_bytes(target, b"two")
    assert target.read_bytes() == b"two"
    assert list(tmp_path.iterdir()) == [target]


def test_interrupted_write_keeps_the_old_file(tmp_path, monkeypatch):
    target = tmp_path / "data.bin"
    target.write_bytes(b"original")

    def unplugged(fd):
        raise OSError("device removed")

    monkeypatch.setattr(storage.os, "fsync", unplugged)
    with pytest.raises(OSError, match="device removed"):
        storage.atomic_write_bytes(target, b"replacement")
    assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_files_are_private_to_the_owner(tmp_path):
    target = tmp_path / "secret.key"
    storage.atomic_write_bytes(target, b"k")
    assert os.stat(target).st_mode & 0o777 == 0o600


def test_save_with_same_key_overwrites_normally(tmp_path, fernet):
    target = tmp_path / "x.enc"
    storage.save_encrypted(target, fernet, b"one")
    storage.save_encrypted(target, fernet, b"two")
    assert fernet.decrypt(target.read_bytes()) == b"two"
    assert _set_aside_files(tmp_path) == []


def test_every_unreadable_file_is_kept(tmp_path):
    target = tmp_path / "x.enc"
    for _ in range(3):
        storage.save_encrypted(target, Fernet(Fernet.generate_key()), b"data")
    assert len(_set_aside_files(tmp_path)) == 2


def test_inventory_saved_with_another_key_keeps_the_original(tmp_path, monkeypatch, fernet):
    monkeypatch.setattr(inventory_manager, "INVENTORY_BASE", str(tmp_path))
    inventory_manager.save_inventory("bob", {"schema": ["name"], "data": [{"name": "axe"}]}, fernet, "gear")

    other = Fernet(Fernet.generate_key())
    payload = inventory_manager.load_inventory("bob", other, "gear")
    assert inventory_manager.save_inventory("bob", payload, other, "gear")

    [backup] = _set_aside_files(tmp_path)
    assert b"axe" in fernet.decrypt(backup.read_bytes())
    assert inventory_manager.list_inventory_sheets("bob") == ["gear"]


def test_corrupt_health_data_is_kept(tmp_path, monkeypatch, fernet):
    monkeypatch.setattr(health_manager, "HEALTH_DIR", str(tmp_path / "health"))
    health_manager.save_health_data("bob", fernet, {"logs": {"2026-01-01": {}}})
    path = tmp_path / "health" / "bob_health.enc"
    path.write_bytes(path.read_bytes()[:-5])
    corrupt = path.read_bytes()

    data = health_manager.load_health_data("bob", fernet)
    assert data["logs"] == {}
    health_manager.save_health_data("bob", fernet, data)

    [backup] = _set_aside_files(tmp_path)
    assert backup.read_bytes() == corrupt


def test_manifest_saved_with_another_key_keeps_the_original(tmp_path, monkeypatch, fernet):
    monkeypatch.setattr(manifest_manager, "USER_DATA", str(tmp_path))
    manifest_manager.ManifestManager(GhostEngine(fernet), "alice").add_entry("a.pdf", "g1", 1, "pdf")

    other = GhostEngine(Fernet(Fernet.generate_key()))
    manifest_manager.ManifestManager(other, "alice").add_folder("Work")

    [backup] = _set_aside_files(tmp_path)
    assert b"a.pdf" in fernet.decrypt(backup.read_bytes())
