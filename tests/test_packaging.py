"""Tests for the build self-test and the portable package layout."""

import importlib.util
import json
from pathlib import Path

import pytest

from core import selftest

REPO = Path(__file__).resolve().parent.parent


def _load_package_module():
    spec = importlib.util.spec_from_file_location("gd_package", REPO / "packaging" / "package.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- self-test -----------------------------------------------------------------

def test_self_test_flag_parsing():
    assert selftest.self_test_requested([]) == (False, None)
    assert selftest.self_test_requested(["--self-test"]) == (True, None)
    assert selftest.self_test_requested(
        ["--self-test", "--self-test-report", "out.json"]
    ) == (True, "out.json")


def test_self_test_passes_and_writes_report(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setitem(selftest.APP_PROFILES, "Fake", {
        "modules": ["json", "core.paths"],
        "optional_modules": ["module_that_does_not_exist_xyz"],
        "files": [],
    })
    report = tmp_path / "report.json"
    assert selftest.run_self_test("Fake", str(report)) == 0

    data = json.loads(report.read_text())
    assert data["passed"] is True
    optional = [r for r in data["results"] if r["check"].endswith("_xyz")]
    assert optional and optional[0]["ok"] is False and optional[0]["required"] is False


def test_self_test_fails_on_missing_module_or_file(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setitem(selftest.APP_PROFILES, "Fake", {
        "modules": ["module_that_does_not_exist_xyz"],
        "optional_modules": [],
        "files": [("nothing", ("MODELS_DIR", "no_such_file.yaml"))],
    })
    report = tmp_path / "report.json"
    assert selftest.run_self_test("Fake", str(report)) == 1

    failed = {r["check"] for r in json.loads(report.read_text())["results"] if not r["ok"]}
    assert "import module_that_does_not_exist_xyz" in failed
    assert "data file: nothing" in failed


def test_real_profiles_check_the_data_files_the_app_needs():
    files = dict(selftest.APP_PROFILES["GhostDrive"]["files"])
    assert files["models.yaml"] == ("MODELS_DIR", "models.yaml")


# --- package layout ------------------------------------------------------------

def _fake_onedir(dist: Path, name: str, exe: str):
    (dist / name / "_internal").mkdir(parents=True)
    (dist / name / exe).write_text("binary")
    (dist / name / "_internal" / "python312.dll").write_text("dll")


@pytest.mark.parametrize("key,exe_suffix,launcher", [("w", ".exe", "GhostDrive.bat"), ("l", "", "GhostDrive.sh")])
def test_stage_layout_matches_frozen_paths(tmp_path, monkeypatch, key, exe_suffix, launcher):
    package = _load_package_module()
    monkeypatch.setattr(package, "os_key", lambda: key)

    dist = tmp_path / "dist"
    _fake_onedir(dist, "GhostDrive", f"GhostDrive{exe_suffix}")
    _fake_onedir(dist, "GhostDriveAgents", f"GhostDriveAgents{exe_suffix}")

    root = package.stage(dist, tmp_path / "out" / "GhostDrive")

    # core/paths.py: frozen BASE_PATH is the folder above the executable's folder.
    exe = root / "app" / f"GhostDrive{exe_suffix}"
    assert exe.is_file()
    assert (exe.parent / "_internal" / "python312.dll").is_file()
    assert exe.parent.parent == root

    ee = root / "core" / "Everything_else"
    assert (ee / "models" / "models.yaml").is_file()
    assert (ee / "games" / "bvz_game_data.json").is_file()
    assert (ee / "vault").is_dir()

    # deploy_agent.stage_runtime_executables looks for the exe and _internal flat here.
    runtime = ee / "agents" / f"runtime_{key}"
    assert (runtime / f"GhostDriveAgents{exe_suffix}").is_file()
    assert (runtime / "_internal").is_dir()

    assert (root / "README.txt").is_file()
    assert (root / launcher).is_file()


def test_stage_refuses_incomplete_dist(tmp_path, monkeypatch):
    package = _load_package_module()
    monkeypatch.setattr(package, "os_key", lambda: "l")
    dist = tmp_path / "dist"
    _fake_onedir(dist, "GhostDrive", "GhostDrive")  # agents build missing
    with pytest.raises(SystemExit):
        package.stage(dist, tmp_path / "out" / "GhostDrive")
