"""P0/P1 configuration regressions with real CLI invocations and TTY prompts."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from tests.integration.utils import REPO_ROOT, clean_env, run_cli, write_config


pytestmark = pytest.mark.host_integration


@pytest.mark.parametrize("alias", ["absolute", "relative", "symlink", "hardlink"])
def test_p0_03_cli_never_replaces_its_active_config_with_state(tmp_path, alias):
    config = tmp_path / "config.yaml"
    state = config
    if alias == "relative":
        state = Path("config.yaml")
    elif alias in {"symlink", "hardlink"}:
        state = tmp_path / "alias.yaml"
    write_config(config, {
        "global": {"state_file": str(state), "check_new_version": False},
        "vms": {"one": {"cpu": 1, "ram": "1G", "disk": "5G"}},
    })
    if alias == "symlink":
        state.symlink_to(config)
    elif alias == "hardlink":
        os.link(config, state)
    original = config.read_bytes()

    result = run_cli(["run", "--config", str(config), "--help"], cwd=tmp_path, check=False)

    assert result.returncode != 0
    assert "global.state_file" in result.stdout + result.stderr
    assert config.read_bytes() == original
    assert not list(tmp_path.glob("*.lock"))
    if alias in {"symlink", "hardlink"}:
        assert state.samefile(config)
        assert state.read_bytes() == original


@pytest.mark.parametrize("other_content", [b"vms: {}\n", b"vms: ["])
def test_p0_03_existing_non_state_file_is_not_overwritten(tmp_path, other_content):
    config, other = tmp_path / "config.yaml", tmp_path / "other.yaml"
    other.write_bytes(other_content)
    write_config(config, {
        "global": {"state_file": str(other), "check_new_version": False},
        "vms": {"one": {"cpu": 1, "ram": "1G", "disk": "5G"}},
    })
    original = config.read_bytes()
    result = run_cli(["run", "--config", str(config), "--help"], check=False)
    assert result.returncode != 0
    assert "global.state_file" in result.stdout + result.stderr
    assert config.read_bytes() == original
    assert other.read_bytes() == other_content



def _config_for_edit(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        "# Keep this comment\n"
        f"global:\n  state_file: {tmp_path / 'state.yaml'}\n  check_new_version: false\n"
        "vms:\n  one:\n    cpu: 1\n    ram: '1G'\n    disk: '5G'\n",
        encoding="utf-8",
    )
    config.chmod(0o640)
    return config


def _add_args(config, source, target, backup):
    return [
        "addmount", str(source), target, str(backup), "1",
        "--vm", "one", "--max-backups", "2", "--backup-clean-method", "tail",
        "--config", str(config),
    ]


def test_p1_20_config_backup_names_never_overwrite_existing_files(tmp_path):
    config = _config_for_edit(tmp_path)
    original = config.read_bytes()
    # Occupy legacy timestamp names around the entire bounded test window.
    occupied = []
    for offset in range(-2, 61):
        timestamp = (datetime.now() + timedelta(seconds=offset)).strftime("%Y%m%d-%H%M%S")
        path = tmp_path / f"config-backup-{timestamp}.yaml"
        path.write_bytes(b"existing backup")
        occupied.append(path)

    for index in (1, 2):
        source = tmp_path / f"source-{index}"
        source.mkdir()
        before = config.read_bytes()
        run_cli([*_add_args(config, source, f"/home/ubuntu/project-{index}",
                           tmp_path / f"backup-{index}"), "-y", "--non-interactive"])
        assert any(path.read_bytes() == before for path in tmp_path.glob("config-backup-*.yaml")
                   if path not in occupied)
        assert config.stat().st_mode & 0o777 == 0o640

    assert all(path.read_bytes() == b"existing backup" for path in occupied)
    created = set(tmp_path.glob("config-backup-*.yaml")) - set(occupied)
    assert len(created) == 2
    assert original in {path.read_bytes() for path in created}
    assert "# Keep this comment" in config.read_text()
    assert "ram: '1G'" in config.read_text()
    assert len(yaml.safe_load(config.read_text())["mounts"]) == 2


def test_p1_20_concurrent_edit_after_confirmation_prompt_preserves_newer_config(tmp_path):
    pexpect = pytest.importorskip("pexpect")
    config = _config_for_edit(tmp_path)
    stale_source, new_source = tmp_path / "stale", tmp_path / "new"
    stale_source.mkdir()
    new_source.mkdir()

    child = pexpect.spawn(
        sys.executable,
        [str(REPO_ROOT / "agsekit"), *_add_args(config, stale_source, "/home/ubuntu/stale",
                                                tmp_path / "stale-backup")],
        cwd=str(REPO_ROOT),
        env=clean_env({"AGSEKIT_LANG": "en", "PROMPT_TOOLKIT_NO_CPR": "1"}),
        encoding="utf-8", timeout=20,
    )
    try:
        child.expect("Add this mount to")
        # The first CLI has already read and validated its copy of the YAML.
        run_cli([*_add_args(config, new_source, "/home/ubuntu/new", tmp_path / "new-backup"),
                 "-y", "--non-interactive"])
        saved = config.read_bytes()
        child.sendline("y")
        child.expect("changed during editing")
        child.expect(pexpect.EOF)
        child.close()
        assert child.exitstatus != 0
    finally:
        child.close(force=True)
    assert config.read_bytes() == saved
    assert [entry["source"] for entry in yaml.safe_load(saved)["mounts"]] == [str(new_source)]
    assert len(list(tmp_path.glob("config-backup-*.yaml"))) == 1
