"""Native Windows installer integration. Invoke this file on a Windows test host."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.utils import REPO_ROOT


# The ordinary host_integration marker is Linux-only in tests/conftest.py.
# The same explicit integration opt-in is required for this Windows scenario.
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("AGSEKIT_RUN_HOST_IT") != "1",
    reason="Run on Windows with AGSEKIT_RUN_HOST_IT=1",
)


def test_p1_19_real_windows_pip_failure_cannot_report_success(tmp_path):
    import winreg

    powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if not powershell:
        pytest.skip("PowerShell is required")
    profile = tmp_path / "profile"
    profile.mkdir()
    local_app_data = profile / "AppData/Local"
    local_app_data.mkdir(parents=True)
    venv = profile / ".local/share/agsekit/venv"
    base = Path(sys._base_executable).resolve()

    # Install the actual local package into the old managed venv. Dependencies
    # are unnecessary here because the regression concerns the surviving launcher.
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(wheelhouse)],
                   cwd=REPO_ROOT, check=True, timeout=300)
    wheel = next(wheelhouse.glob("agsekit-*.whl"))
    subprocess.run([str(base), "-m", "venv", str(venv)], check=True, timeout=120)
    venv_python = venv / "Scripts/python.exe"
    subprocess.run([str(venv_python), "-m", "pip", "install", "--no-deps", str(wheel)],
                   check=True, timeout=120)
    old_launcher = venv / "Scripts/agsekit.exe"
    assert old_launcher.is_file()
    old_bytes = old_launcher.read_bytes()

    # Capture the user's actual PATH so even a regression that updates it can
    # be undone. All installer files live in the temporary profile above.
    def read_user_path():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return None

    old_path = read_user_path()
    env = dict(os.environ, USERPROFILE=str(profile), LocalAppData=str(local_app_data),
               PATH=str(base.parent) + os.pathsep + os.environ["PATH"],
               AGSEKIT_PACKAGE=str(tmp_path / "agsekit-0.0.0-py3-none-any.whl"),
               PIP_NO_INDEX="1")
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    script = REPO_ROOT / "scripts/install/install.ps1"

    try:
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script)],
            env=env, capture_output=True, text=True, errors="replace", timeout=300,
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0
        assert "agsekit package installation failed with exit code" in output
        assert "agsekit installed." not in output
        assert old_launcher.read_bytes() == old_bytes
        assert not (profile / ".local/bin/agsekit.cmd").exists()
        assert read_user_path() == old_path
    finally:
        if read_user_path() != old_path:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                if old_path is None:
                    winreg.DeleteValue(key, "Path")
                else:
                    winreg.SetValueEx(key, "Path", 0, old_path[1], old_path[0])
