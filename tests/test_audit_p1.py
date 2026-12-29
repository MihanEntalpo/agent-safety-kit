"""Regression coverage for data safety and failure propagation."""
import json
import subprocess
import threading
from pathlib import Path
from unittest.mock import Mock

import click
import pytest
import yaml
from click.testing import CliRunner

from agsekit_cli import agents, backup, config, config_edit, mounts
from agsekit_cli.commands import backup_clean, backup_repeated, down, run, stop, portforward


def _config(mount_entries):
    return {"vms": {name: {"cpu": 1, "ram": "1G", "disk": "5G"} for name in ("one", "two")},
            "mounts": mount_entries}


@pytest.mark.parametrize("kind", ["same", "child", "parent", "symlink"])
def test_unsafe_backup_paths_fail_before_creating_lock(tmp_path, kind):
    source = tmp_path / "project"
    source.mkdir()
    if kind == "symlink":
        destination = tmp_path / "alias"
        destination.symlink_to(source, target_is_directory=True)
    else:
        destination = {"same": source, "child": source / "backups", "parent": tmp_path}[kind]
    with pytest.raises(config.ConfigError, match="overlap"):
        config.load_mounts_config(_config([{"source": str(source), "backup": str(destination)}]))
    with pytest.raises(SystemExit):
        backup.backup_once(source, destination)
    with pytest.raises(config.ConfigError):
        backup.backup_repeated(source, destination)
    assert not list(tmp_path.rglob("backup.pid"))
    assert not list(tmp_path.rglob("backup-worker.pid"))
    assert not (source / "backups").exists()


def test_conflicting_backup_destinations_and_policies(tmp_path):
    first = {"source": str(tmp_path / "a" / "project"), "vm": "one"}
    second = {"source": str(tmp_path / "b" / "project"), "vm": "two"}
    settings = _config([first, second])
    settings["global"] = {"backups_root_folder": str(tmp_path / "backups")}
    with pytest.raises(config.ConfigError, match="Conflicting"):
        config.load_mounts_config(settings)
    second.update(source=first["source"], interval=9)
    with pytest.raises(config.ConfigError, match="Conflicting"):
        config.load_mounts_config(settings)
    second["interval"] = 5
    assert len(config.load_mounts_config(settings)) == 2


@pytest.mark.parametrize("code", [23, 24])
def test_failed_repeated_copy_preserves_last_complete_snapshot(tmp_path, monkeypatch, code):
    source = tmp_path / "project"
    source.mkdir()
    dest = tmp_path / "backups"
    previous = dest / "20200101-010101"
    previous.mkdir(parents=True)
    backup.write_inode_snapshot(previous)
    monkeypatch.setattr(backup, "dry_run_has_changes", lambda *a, **kw: True)
    monkeypatch.setattr(backup, "_run_rsync", lambda *a, **kw: subprocess.CompletedProcess([], code))
    with pytest.raises(SystemExit) as exc:
        backup.backup_repeated(source, dest, max_backups=1, max_runs=1, backup_clean_method="tail")
    assert exc.value.code == code
    assert backup.list_backup_snapshots(dest) == [previous]


def test_user_inodes_and_similar_deleted_names_are_preserved(tmp_path, monkeypatch):
    from datetime import datetime

    class Clock(datetime):
        current = datetime(2026, 12, 22, 12, 0, 0)

        @classmethod
        def now(cls):
            return cls.current

    monkeypatch.setattr(backup, "datetime", Clock)
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    (source / ".inodes").write_text("user data")
    (source / "log.inodes.txt").write_text("remove")
    backup.backup_once(source, dest)
    first = backup.find_previous_backup(dest)
    assert (first / ".inodes").read_text() == "user data"
    Clock.current = datetime(2026, 12, 22, 12, 0, 1)
    (source / "log.inodes.txt").unlink()
    backup.backup_once(source, dest)
    second = backup.find_previous_backup(dest)
    assert second != first
    assert not (second / "log.inodes.txt").exists()
    assert (second / ".inodes").read_text() == "user data"


def test_operation_lock_is_independent_of_worker_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_backup_lock_sleep_seconds", lambda: 0.01)
    ready = threading.Event()
    done = threading.Event()
    snapshot = tmp_path / "20200101-010101"
    snapshot.mkdir()
    backup.write_inode_snapshot(snapshot)

    def rotate():
        ready.set()
        backup.clean_backups(tmp_path, 0, "tail")
        done.set()

    with backup.BackupLock(tmp_path, lock_name="backup-worker.pid"):
        with backup.BackupLock(tmp_path):
            thread = threading.Thread(target=rotate)
            thread.start()
            assert ready.wait(2)
            assert not done.wait(0.1)
            assert snapshot.exists()
        assert done.wait(3)
        thread.join()
    assert not snapshot.exists()


def test_ambiguous_mount_requires_selection_and_deduplicates_jobs(tmp_path, monkeypatch):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    first = {"source": str(source), "backup": str(tmp_path / "b1"), "vm": "one"}
    second = {"source": str(source), "backup": str(tmp_path / "b2"), "vm": "two"}
    config_path.write_text(yaml.safe_dump(_config([first, second])))
    for entry in (first, second):
        snapshot = Path(entry["backup"]) / "20200101-010101"
        snapshot.mkdir(parents=True)
        backup.write_inode_snapshot(snapshot)
    runner = CliRunner()
    args = ["--config", str(config_path), str(source), "0", "tail"]
    result = runner.invoke(backup_clean.backup_clean_command, args + ["--non-interactive"])
    assert result.exit_code != 0
    assert all(backup.list_backup_snapshots(Path(entry["backup"])) for entry in (first, second))
    result = runner.invoke(backup_clean.backup_clean_command, args + ["--vm", "two"])
    assert result.exit_code == 0, result.output
    assert not backup.list_backup_snapshots(Path(second["backup"]))
    assert backup.list_backup_snapshots(Path(first["backup"]))
    monkeypatch.setattr("agsekit_cli.interactive.is_interactive_terminal", lambda: True)
    result = runner.invoke(backup_clean.backup_clean_command, args, input="1\n")
    assert result.exit_code == 0, result.output
    assert not backup.list_backup_snapshots(Path(first["backup"]))

    second["backup"] = first["backup"]
    config_path.write_text(yaml.safe_dump(_config([first, second])))
    job = Mock(side_effect=SystemExit(23))
    monkeypatch.setattr(backup_repeated, "backup_repeated", job)
    result = runner.invoke(backup_repeated.backup_repeated_all_command, ["--config", str(config_path)])
    assert result.exit_code != 0
    assert job.call_count == 1


def test_mount_requires_exact_source_and_target(monkeypatch, tmp_path):
    target = Path("/mnt/code")
    mount = config.MountConfig(tmp_path / "a", target, tmp_path / "backup", vm_name="one")
    for raw in ({str(target): {"source_path": str(mount.source)}},
                {str(mount.source): {"mount_path": str(target)}}):
        assert mounts.is_mount_registered(mount, {"one": set(mounts._extract_registered_mounts(raw))})
    assert not mounts.is_mount_registered(mount, {"one": {(mount.source, None)}})
    assert not mounts.is_mount_registered(mount, {"one": {(None, target)}})
    monkeypatch.setattr(run, "load_multipass_mounts", Mock(side_effect=[
        {"one": set()}, {"one": {(tmp_path / "b", target)}}]))
    monkeypatch.setattr(run, "mount_directory", Mock(side_effect=mounts.MountAlreadyMountedError()))
    with pytest.raises(run.MultipassError):
        run._ensure_mount_registered_for_run(mount, auto_mount=True, non_interactive=True)


def test_debug_masks_env_in_both_launch_paths(monkeypatch, capsys):
    vm = config.VmConfig("one", 1, "1G", "5G", {}, [], proxychains="http://localhost:8080")
    process = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(agents, "ensure_multipass_available", lambda: None)
    monkeypatch.setattr(agents.subprocess, "run", process)
    agents.run_in_vm(vm, Path("/work"), ["qwen"], {"TOKEN": "secret-marker"},
                     proxychains="", debug=True)
    command = process.call_args.args[0][-1]
    assert "secret-marker" in command
    assert "--proxychains" not in command
    out = capsys.readouterr().out
    assert "TOKEN" in out and "secret-marker" not in out


def test_vm_state_distinguishes_absence_and_query_error(monkeypatch):
    response = Mock(return_value=subprocess.CompletedProcess([], 0, '{"list":[]}', ""))
    monkeypatch.setattr(stop, "_run_multipass_command", response)
    assert stop._read_vm_state("absent") == "absent"
    response.return_value = subprocess.CompletedProcess([], 1, "", "failure")
    with pytest.raises(stop.MultipassError):
        stop._read_vm_state("absent")


def test_config_read_errors_keep_forwarding_targets(tmp_path, capsys):
    path = tmp_path / "config.yaml"
    path.write_bytes(b"\xff")
    targets = {"one": Mock()}
    processes = {"one": Mock()}
    result = portforward._maybe_reload_forward_targets(path, targets, 10, processes, [])
    assert result[0] is targets
    assert result[2]
    capsys.readouterr()
    repeated = portforward._maybe_reload_forward_targets(path, targets, 10, processes, [], last_warning=result[2])
    assert repeated == result
    assert capsys.readouterr().err == ""


def test_config_edits_are_unique_atomic_and_reject_stale_data(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("mounts: []\n")
    path.chmod(0o640)
    parser, data, original = config_edit.load_config_for_edit(path)
    data["mounts"].append({"source": "/a"})
    with config_edit.config_edit_lock(path, original) as locked:
        first = config_edit.save_config_edit(locked, parser, data, original)
    with pytest.raises(click.ClickException, match="changed"):
        with config_edit.config_edit_lock(path, original):
            pytest.fail("stale edit acquired")
    parser, data, original = config_edit.load_config_for_edit(path)
    data["mounts"].append({"source": "/b"})
    with config_edit.config_edit_lock(path, original) as locked:
        second = config_edit.save_config_edit(locked, parser, data, original)
    assert first != second and first.exists() and second.read_bytes() == original
    assert path.stat().st_mode & 0o777 == 0o640
    current = path.read_bytes()
    monkeypatch.setattr(config_edit.os, "replace", Mock(side_effect=OSError("write failure")))
    with pytest.raises(click.ClickException):
        with config_edit.config_edit_lock(path, current) as locked:
            config_edit.save_config_edit(locked, parser, data, current)
    assert path.read_bytes() == current


def test_legacy_manifest_and_lock_paths(tmp_path):
    dest = tmp_path / "backups"
    old = dest / "20200101-010101"
    old.mkdir(parents=True)
    (old / ".inodes").write_text(".inodes 123\n")
    assert backup.find_previous_backup(dest) == old
    outside = tmp_path / "outside"
    outside.write_text("keep")
    (dest / "backup.pid").symlink_to(outside)
    with pytest.raises(ValueError):
        backup.clean_backups(dest, 0, "tail")
    assert outside.read_text() == "keep"
    assert old.exists()


def test_down_requires_confirmation_if_process_check_failed(monkeypatch, tmp_path):
    settings = _config([])
    settings["agents"] = {"qwen": {"type": "qwen", "vm": "one"}}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(settings))
    monkeypatch.setattr(down, "ensure_multipass_available", lambda: None)
    monkeypatch.setattr(down, "_read_vm_state", lambda name, **kw: "running" if name == "one" else "absent")
    monkeypatch.setattr(down, "_collect_running_agent_processes", Mock(return_value=None))
    shutdown = Mock()
    daemon = Mock()
    monkeypatch.setattr(down, "_shutdown_vms", shutdown)
    monkeypatch.setattr(down, "stop_portforward_daemon", daemon)
    result = CliRunner().invoke(down.down_command, ["--config", str(path), "--non-interactive"])
    assert result.exit_code != 0
    assert "Process check failed" in result.output
    shutdown.assert_not_called()
    daemon.assert_not_called()
