import pytest

from core.Everything_else import chat_manager, encryption_engine, manifest_manager


@pytest.fixture
def logs(tmp_path, monkeypatch, fernet):
    for module in (chat_manager, encryption_engine, manifest_manager):
        monkeypatch.setattr(module, "USER_DATA", str(tmp_path))
    engine = encryption_engine.GhostEngine(fernet)
    return chat_manager.ChatLogManager(engine, manifest_manager.ManifestManager(engine, "alice"))


def test_new_unnamed_chat_is_saved_and_titled_from_first_message(logs):
    history = [{"role": "user", "content": "<b>How do I boil water?</b>"}]
    log_id = logs.save_chatlog(history)
    assert log_id is not None
    [entry] = logs.get_all_logs()
    assert entry["name"] == "How do I boil water?"
    assert logs.load_chatlog(log_id) == history


def test_resaving_keeps_a_custom_name(logs):
    log_id = logs.save_chatlog([{"role": "user", "content": "hi"}])
    logs.rename_chatlog(log_id, "My chat")
    logs.save_chatlog([{"role": "user", "content": "hi again"}], log_id=log_id)
    assert [e["name"] for e in logs.get_all_logs()] == ["My chat"]


def test_chat_text_is_never_written_in_plaintext(logs, tmp_path, monkeypatch):
    from core import storage

    written = []
    real_write = storage.atomic_write_bytes

    def spy(path, data):
        written.append(data)
        real_write(path, data)

    monkeypatch.setattr(storage, "atomic_write_bytes", spy)
    monkeypatch.setattr(encryption_engine, "atomic_write_bytes", spy)
    logs.save_chatlog([{"role": "user", "content": "topsecret"}])
    assert written and all(b"topsecret" not in data for data in written)
    assert not (tmp_path / "temp_vault_payload.dat").exists()
