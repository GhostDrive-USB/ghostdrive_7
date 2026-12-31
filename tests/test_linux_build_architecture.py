import re
import shutil
import struct
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build.yml"


@pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("bash") or not shutil.which("readelf"),
    reason="Linux build checks require Linux with bash and readelf",
)
@pytest.mark.parametrize(
    "label,expected,other",
    [("x64", 62, 183), ("ARM64", 183, 62)],
)
@pytest.mark.parametrize("wrong_executable", [None, "GhostDrive", "GhostDriveAgents"])
def test_linux_artifact_architecture_check(tmp_path, label, expected, other, wrong_executable):
    workflow = WORKFLOW.read_text()
    match = re.search(
        rf"      - name: Verify Linux {label} executables\n"
        r"        run: \|\n((?:          .*\n)+)",
        workflow,
    )
    assert match

    for name in ("GhostDrive", "GhostDriveAgents"):
        executable = tmp_path / "dist" / name / name
        executable.parent.mkdir(parents=True)
        machine = other if name == wrong_executable else expected
        executable.write_bytes(struct.pack(
            "<16sHHIQQQIHHHHHH",
            b"\x7fELF\x02\x01\x01", 2, machine, 1, 0, 0, 0, 0, 64, 0, 0, 0, 0, 0,
        ))

    result = subprocess.run(
        [shutil.which("bash"), "-eo", "pipefail", "-c", textwrap.dedent(match.group(1))],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) == (wrong_executable is None), result.stderr
