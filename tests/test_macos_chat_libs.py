"""Tests verifying macOS native library discovery, packaging, and AI chat safety."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"


def test_specs_do_not_strip_macos_binaries():
    for spec_name in ("GhostDrive.spec", "GhostDriveAgents.spec"):
        text = (ROOT / spec_name).read_text(encoding="utf-8")
        assert "should_strip = platform.system() == 'Linux'" in text, (
            f"{spec_name} must only strip on Linux; stripping macOS binaries breaks code signatures."
        )


def test_ci_macos_jobs_preserve_symlinks_and_verify_dylibs():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    # Ensure macOS zips preserve symlinks (-ry, not plain -r)
    assert re.search(r"zip -ry \.\./GhostDrive-macOS-Intel\.zip GhostDrive\.app", workflow)
    assert re.search(r"zip -ry \.\./GhostDriveAgents-macOS-Intel\.zip GhostDriveAgents\.app", workflow)
    assert re.search(r"zip -ry \.\./GhostDrive-macOS-Apple\.zip GhostDrive\.app", workflow)
    assert re.search(r"zip -ry \.\./GhostDriveAgents-macOS-Apple\.zip GhostDriveAgents\.app", workflow)
    # Ensure macOS jobs verify signatures and dylibs
    assert "codesign --verify --deep --strict dist/GhostDrive.app" in workflow
    assert "libggml-metal" in workflow


def test_find_llama_lib_dirs_includes_macos_app_frameworks(monkeypatch, tmp_path):
    from core.Everything_else import model_registry

    fake_exe = tmp_path / "GhostDrive.app" / "Contents" / "MacOS" / "GhostDrive"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "GhostDrive.app" / "Contents" / "Frameworks"), raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")

    dirs = model_registry._find_llama_lib_dirs()
    expected = str(tmp_path / "GhostDrive.app" / "Contents" / "Frameworks" / "llama_cpp" / "lib")
    assert expected in dirs


def test_model_registry_missing_model_raises_clean_error_without_native_call(monkeypatch, tmp_path):
    from core.Everything_else import model_registry

    monkeypatch.setattr(model_registry, "MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(model_registry, "ACTIVE_LLM", None)
    monkeypatch.setattr(model_registry, "ACTIVE_MODEL_ID", None)

    with pytest.raises(model_registry.ModelNotInstalledError):
        model_registry.load_model_from_config("nonexistent_model_id")


def test_model_registry_preload_and_load_dylibs_on_macos():
    if sys.platform != "darwin":
        pytest.skip("macOS-only dylib check")

    import llama_cpp
    from core.Everything_else import model_registry

    lib_dir = Path(llama_cpp.__file__).resolve().parent / "lib"
    assert lib_dir.is_dir(), f"Missing llama_cpp lib dir: {lib_dir}"

    dylibs = sorted(p.name for p in lib_dir.glob("*.dylib"))
    assert any("libllama" in name for name in dylibs), f"libllama missing in {dylibs}"
    assert any("libggml-base" in name for name in dylibs), f"libggml-base missing in {dylibs}"
    assert any("libggml-cpu" in name for name in dylibs), f"libggml-cpu missing in {dylibs}"
    assert any("libggml." in name for name in dylibs), f"libggml missing in {dylibs}"

    # Verify every dylib in llama_cpp/lib has a valid signature
    for name in dylibs:
        result = subprocess.run(
            ["codesign", "--verify", str(lib_dir / name)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Invalid signature on {name}: {result.stderr}"

    # Ensure preloading in dependency order does not crash
    model_registry._preload_native_dependencies(str(lib_dir))


def test_model_registry_passes_stop_kwarg_and_vision_stream_syntax():
    src = (ROOT / "core" / "Everything_else" / "model_registry.py").read_text(encoding="utf-8")
    assert "len(chunk)['choices']" not in src
    assert "len(chunk['choices']) > 0" in src
    assert 'stops = kwargs.get("stop") or workflow.get_stop_sequences(model_id)' in src


def test_chat_page_handles_non_not_installed_load_errors_and_timestamp():
    src = (ROOT / "core" / "ui" / "chat_page.py").read_text(encoding="utf-8")
    assert "except Exception as e:\n                self._on_generation_error" in src
    assert "os.time()" not in src
