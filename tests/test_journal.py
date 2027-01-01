import filecrypt
import jynx_operator_ui as jynx


def test_encrypted_journal_entry_roundtrips_without_plaintext_on_disk(tmp_path, monkeypatch, fernet):
    monkeypatch.setattr(jynx, "JOURNAL_DIR", str(tmp_path))
    monkeypatch.setattr(filecrypt, "get_fernet", lambda passphrase: fernet)

    result = jynx.soul_vent(filename="today", entry="  private thought ", passphrase="pw", chosen_prompt="Why?")

    assert result.startswith("✅")
    assert [p.name for p in tmp_path.iterdir()] == ["today.txt.enc"]
    names, entries = jynx.soul_vent_summon("pw")
    assert names == ["today.txt.enc"]
    assert entries["today.txt.enc"] == "Prompt: Why?\n\nprivate thought\n"
