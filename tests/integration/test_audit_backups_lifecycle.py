"""P0/P1 backup regressions through actual CLI processes and host rsync."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pytest

from tests.integration.utils import REPO_ROOT, clean_env, logged_cli, run_cli, wait_for, write_config


pytestmark = pytest.mark.host_integration
TIMESTAMP = re.compile(r"[0-9]{8}-[0-9]{6}")


@pytest.fixture(autouse=True)
def require_rsync():
    if shutil.which("rsync") is None:
        pytest.skip("rsync is required for backup lifecycle tests")


@pytest.fixture
def backup_config(tmp_path):
    config = tmp_path / "config.yaml"

    def configure(mounts):
        write_config(config, {
            "global": {"state_file": str(tmp_path / "state.yaml"), "check_new_version": False},
            "vms": {name: {"cpu": 1, "ram": "1G", "disk": "5G"} for name in ("one", "two")},
            "mounts": mounts,
        })
        return {"CONFIG_PATH": str(config), "AGSEKIT_BACKUP_LOCK_SLEEP_SECONDS": "0.1"}

    return config, configure


def _mount(source, dest, vm="one", **kwargs):
    return {
        "source": str(source), "backup": str(dest), "vm": vm,
        "interval": 1, "max_backups": 1, "backup_clean_method": "tail", **kwargs,
    }


def _backup_args(source, dest):
    return ["backup-once", "--source-dir", str(source), "--dest-dir", str(dest), "--non-interactive"]


def _snapshot_dirs(dest):
    if not dest.exists():
        return []
    return sorted(p for p in dest.iterdir() if p.is_dir() and not p.is_symlink()
                  and TIMESTAMP.fullmatch(p.name))


def _make_snapshot(source, dest, env):
    before = set(_snapshot_dirs(dest))
    run_cli(_backup_args(source, dest), env_overrides=env)
    created = set(_snapshot_dirs(dest)) - before
    assert len(created) == 1
    return created.pop()


def _next_snapshot_second(previous):
    wait_for(lambda: datetime.now().strftime("%Y%m%d-%H%M%S") > previous.name,
             timeout=3, message="Snapshot timestamp must advance", interval=0.05)


@pytest.mark.parametrize("method", ["tail", "thin"])
def test_p0_02_real_cleanup_preserves_foreign_directories(tmp_path, backup_config, method):
    config, configure = backup_config
    source, dest = tmp_path / "source", tmp_path / "backups"
    source.mkdir()
    (source / "project.txt").write_text("project")
    env = configure([_mount(source, dest)])
    snapshot = _make_snapshot(source, dest, env)

    # A genuine old-format manifest, as written by earlier releases.
    legacy = dest / "20200101-010101"
    legacy.mkdir()
    manifest = legacy / ".inodes"
    manifest.touch()
    manifest.write_text(f".inodes {manifest.stat().st_ino}\n")
    foreign = {
        dest / "notes", dest / "20250101-010203", dest / "20250102-010203-partial",
        dest / "report-inprogress", dest / "20250230-010203",
    }
    for directory in foreign:
        directory.mkdir()
        (directory / "keep").write_text("unrelated")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("outside")
    link = dest / "20250103-010203"
    link.symlink_to(outside, target_is_directory=True)
    (dest / "20250101-010203" / ".inodes").write_text("unrelated data")
    invalid_manifest = dest / "20250230-010203" / ".inodes-20250230-010203"
    invalid_manifest.touch()
    invalid_manifest.write_text(f"{invalid_manifest.name} {invalid_manifest.stat().st_ino}\n")

    run_cli(["backup-clean", str(source), "0", method, "--config", str(config),
             "--non-interactive"], env_overrides=env)

    assert not snapshot.exists() and not legacy.exists()
    assert all((directory / "keep").read_text() == "unrelated" for directory in foreign)
    assert link.is_symlink() and (outside / "keep").read_text() == "outside"


@pytest.mark.parametrize("kind", ["same", "child", "parent", "symlink"])
def test_p1_04_unsafe_paths_rejected_before_any_backup_operation(tmp_path, backup_config, kind):
    config, configure = backup_config
    source = tmp_path / "project"
    source.mkdir()
    sentinel = source / "keep.txt"
    sentinel.write_text("important")
    if kind == "symlink":
        dest = tmp_path / "alias"
        dest.symlink_to(source, target_is_directory=True)
    else:
        dest = {"same": source, "child": source / "backup", "parent": tmp_path}[kind]
    env = configure([_mount(source, dest)])

    commands = [
        _backup_args(source, dest),
        ["backup-repeated", "--source-dir", str(source), "--dest-dir", str(dest), "--non-interactive"],
        ["backup-clean", str(source), "0", "tail", "--config", str(config), "--non-interactive"],
    ]
    for index, command in enumerate(commands):
        log = tmp_path / f"unsafe-{index}.log"
        with logged_cli(command, log, env_overrides=env) as process:
            assert process.wait(timeout=20) != 0, log.read_text()
            assert "overlap" in log.read_text()
    assert sentinel.read_text() == "important"
    assert not list(tmp_path.rglob("backup.pid"))
    assert not list(tmp_path.rglob("backup-worker.pid"))
    assert not (source / "backup").exists()


@pytest.mark.parametrize("kind", ["default", "explicit", "nested", "policy"])
def test_p1_05_conflicting_chains_are_rejected_before_starting_workers(tmp_path, backup_config, kind):
    config, configure = backup_config
    source_a = tmp_path / "a" / "project"
    source_b = tmp_path / "b" / "project"
    source_a.mkdir(parents=True)
    source_b.mkdir(parents=True)
    dest = tmp_path / "backups"
    first = _mount(source_a, dest)
    second = _mount(source_b, dest, "two")
    if kind == "default":
        first.pop("backup")
        second.pop("backup")
    elif kind == "nested":
        second["backup"] = str(dest / "nested")
    elif kind == "policy":
        second.update(source=str(source_a), max_backups=2)
    env = configure([first, second])
    if kind == "default":
        import yaml
        payload = yaml.safe_load(config.read_text())
        payload["global"]["backups_root_folder"] = str(dest)
        write_config(config, payload)
    log = tmp_path / "workers.log"
    with logged_cli(["backup-repeated-all", "--config", str(config), "--non-interactive"],
                    log, env_overrides=env) as process:
        assert process.wait(timeout=20) != 0
        assert "Conflicting backup destinations" in log.read_text()
    assert not dest.exists()


def test_p1_07_real_rsync_preserves_user_manifest_and_detects_similar_deletions(tmp_path, backup_config):
    _, configure = backup_config
    source, dest = tmp_path / "source", tmp_path / "backups"
    source.mkdir()
    (source / ".inodes").write_text("user file")
    (source / "log.inodes.txt").write_text("to delete")
    env = configure([_mount(source, dest)])

    first = _make_snapshot(source, dest, env)
    assert (first / ".inodes").read_text() == "user file"
    manifest = first / f".inodes-{first.name}"
    assert manifest.is_file()
    assert f"{manifest.name} {manifest.stat().st_ino}" in manifest.read_text().splitlines()

    run_cli(_backup_args(source, dest), env_overrides=env)
    assert _snapshot_dirs(dest) == [first]

    _next_snapshot_second(first)
    (source / "log.inodes.txt").unlink()
    second = _make_snapshot(source, dest, env)
    assert (second / ".inodes").read_text() == "user file"
    assert not (second / "log.inodes.txt").exists()


def test_p1_06_real_rsync_access_failure_preserves_last_complete_snapshot(tmp_path, backup_config):
    if os.geteuid() == 0:
        pytest.skip("This scenario requires an unprivileged rsync process")
    _, configure = backup_config
    source, dest = tmp_path / "source", tmp_path / "backups"
    source.mkdir()
    (source / "valuable").write_text("complete")
    env = configure([_mount(source, dest)])
    previous = _make_snapshot(source, dest, env)
    _next_snapshot_second(previous)
    blocked = source / "unreadable"
    blocked.write_text("cannot transfer")
    blocked.chmod(0)
    try:
        log = tmp_path / "failed.log"
        with logged_cli(["backup-repeated", "--source-dir", str(source), "--dest-dir", str(dest),
                         "--max-backups", "1", "--backup-clean-method", "tail", "--non-interactive"],
                        log, env_overrides=env) as process:
            assert process.wait(timeout=30) == 23, log.read_text()
        assert _snapshot_dirs(dest) == [previous]
        assert (previous / "valuable").read_text() == "complete"
        unfinished = list(dest.glob("*-partial"))
        assert len(unfinished) == 1
        foreign = dest / "20250101-010203-partial"
        foreign.mkdir()
        (foreign / "keep").touch()
    finally:
        blocked.chmod(0o600)
    # A later successful real transfer cleans only its own interrupted staging directory.
    new = _make_snapshot(source, dest, env)
    assert (new / "unreadable").read_text() == "cannot transfer"
    assert all(not path.exists() for path in unfinished)
    assert (foreign / "keep").is_file()


def test_p1_06_real_rsync_vanished_file_does_not_publish(tmp_path, backup_config):
    _, configure = backup_config
    source, dest = tmp_path / "source", tmp_path / "backups"
    source.mkdir()
    (source / "valuable").write_text("complete")
    env = configure([_mount(source, dest)])
    previous = _make_snapshot(source, dest, env)
    _next_snapshot_second(previous)

    # The wrapper only throttles real rsync; its native exit code is preserved.
    # z-vanish is removed after rsync begins transmitting the earlier large file.
    (source / "a-large").write_bytes(os.urandom(1024 * 1024))
    vanished = source / "z-vanish"
    vanished.write_text("will disappear")
    wrapper_dir = tmp_path / "bin"
    wrapper_dir.mkdir()
    wrapper = wrapper_dir / "rsync"
    real_rsync = shlex.quote(shutil.which("rsync"))
    wrapper.write_text(f'#!/bin/sh\nexec {real_rsync} --bwlimit=128 "$@"\n')
    wrapper.chmod(0o755)
    env["PATH"] = str(wrapper_dir) + os.pathsep + os.environ["PATH"]

    log = tmp_path / "vanish.log"
    with logged_cli(["backup-repeated", "--source-dir", str(source), "--dest-dir", str(dest),
                     "--max-backups", "1", "--backup-clean-method", "tail", "--non-interactive"],
                    log, env_overrides=env) as process:
        wait_for(lambda: any(path.is_file() for path in dest.glob("*-partial/.a-large.*")),
                 timeout=15, message="Real rsync did not begin transferring a-large", interval=0.05)
        vanished.unlink()
        assert process.wait(timeout=40) == 24, log.read_text()
    assert _snapshot_dirs(dest) == [previous]
    assert (previous / "valuable").read_text() == "complete"


def test_p1_08_clean_and_one_off_share_operation_lock_but_not_worker_lock(tmp_path, backup_config):
    config, configure = backup_config
    source, dest = tmp_path / "source", tmp_path / "backups"
    source.mkdir()
    (source / "file").write_text("old")
    env = configure([_mount(source, dest)])
    previous = _make_snapshot(source, dest, env)
    _next_snapshot_second(previous)
    (source / "file").write_text("new version")

    # Pause before real rsync runs, while the CLI already owns the operation lock.
    ready, release = tmp_path / "transfer-ready", tmp_path / "transfer-release"
    wrapper_dir = tmp_path / "bin"
    wrapper_dir.mkdir()
    wrapper = wrapper_dir / "rsync"
    wrapper.write_text(
        '#!/bin/sh\n'
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "--dry-run" ]; then exec ' + shlex.quote(shutil.which("rsync")) + ' "$@"; fi\n'
        'done\n'
        f'touch {shlex.quote(str(ready))}\n'
        'attempt=0\n'
        f'while [ ! -f {shlex.quote(str(release))} ]; do\n'
        '  attempt=$((attempt+1)); [ "$attempt" -lt 600 ] || exit 99; sleep 0.1\n'
        'done\n'
        'exec ' + shlex.quote(shutil.which("rsync")) + ' "$@"\n'
    )
    wrapper.chmod(0o755)
    env["PATH"] = str(wrapper_dir) + os.pathsep + os.environ["PATH"]
    worker_log, clean_log = tmp_path / "worker.log", tmp_path / "clean.log"
    with logged_cli(["backup-repeated", "--source-dir", str(source), "--dest-dir", str(dest),
                     "--interval", "5", "--max-backups", "2", "--non-interactive"],
                    worker_log, env_overrides=env) as worker:
        wait_for(ready.is_file, timeout=20, message="Background copy did not acquire the lock")
        with logged_cli(["backup-clean", str(source), "1", "tail", "--config", str(config),
                         "--non-interactive"], clean_log, env_overrides=env) as cleanup:
            wait_for(lambda: "already running" in clean_log.read_text(),
                     timeout=15, message="Manual cleanup did not wait for the copy lock")
            assert cleanup.poll() is None and previous.exists()
            release.touch()
            assert cleanup.wait(timeout=30) == 0, clean_log.read_text()
            assert worker.poll() is None
            snapshots = _snapshot_dirs(dest)
            assert len(snapshots) == 1 and (snapshots[0] / "file").read_text() == "new version"

        # One-off backup must complete while the worker is still asleep.
        with logged_cli(_backup_args(source, dest), tmp_path / "once.log", env_overrides=env) as once:
            assert once.wait(timeout=20) == 0
        assert worker.poll() is None


@pytest.mark.parametrize("all_fail", [False, True])
def test_p1_09_failed_worker_propagates_to_repeated_all(tmp_path, backup_config, all_fail):
    config, configure = backup_config
    good = tmp_path / "good"
    if not all_fail:
        good.mkdir()
        (good / "file").touch()
    mounts = [_mount(good, tmp_path / "good-backup"),
              _mount(tmp_path / "missing", tmp_path / "missing-backup", "two")]
    env = configure(mounts)
    log = tmp_path / "all.log"
    with logged_cli(["backup-repeated-all", "--config", str(config), "--non-interactive"],
                    log, env_overrides=env) as process:
        assert process.wait(timeout=30) != 0, log.read_text()
        assert "failed" in log.read_text().lower()
    assert not (tmp_path / "missing-backup").exists()


def test_p1_10_ambiguous_backup_selection_is_safe_in_both_modes(tmp_path, backup_config):
    pexpect = pytest.importorskip("pexpect")
    config, configure = backup_config
    source, first, second = tmp_path / "source", tmp_path / "first", tmp_path / "second"
    source.mkdir()
    (source / "file").write_text("project")
    env = configure([_mount(source, first), _mount(source, second, "two")])
    first_snapshot = _make_snapshot(source, first, env)
    second_snapshot = _make_snapshot(source, second, env)

    for index, args in enumerate((["backup-clean", str(source), "0", "tail"],
                                  ["backup-clean"], ["backup-repeated-mount", "--mount", str(source)])):
        log = tmp_path / f"ambiguous-{index}.log"
        with logged_cli([*args, "--config", str(config), "--non-interactive"],
                        log, env_overrides=env) as process:
            assert process.wait(timeout=20) != 0, log.read_text()
            assert "Multiple mounts found" in log.read_text()
        assert first_snapshot.exists() and second_snapshot.exists()

    # Real TTY selection, including the prompt emitted by Click.
    child = pexpect.spawn(
        sys.executable,
        [str(REPO_ROOT / "agsekit"), "backup-clean", str(source), "0", "tail",
         "--config", str(config)],
        cwd=str(REPO_ROOT), env=clean_env({"AGSEKIT_LANG": "en", **env}),
        encoding="utf-8", timeout=15,
    )
    try:
        child.expect("Select a backup")
        child.sendline("2")
        child.expect(pexpect.EOF)
        child.close()
        assert child.exitstatus == 0
    finally:
        child.close(force=True)
    assert first_snapshot.exists() and not second_snapshot.exists()

    # Explicit VM selector starts the previously cleaned chain, leaving the
    # other one intact. Then test the same selector on manual cleanup.
    with logged_cli(["backup-repeated-mount", "--mount", str(source), "--vm", "two",
                     "--config", str(config), "--non-interactive"],
                    tmp_path / "selected.log", env_overrides=env) as worker:
        wait_for(lambda: len(_snapshot_dirs(second)) == 1, timeout=30,
                 message="The explicitly selected chain did not start copying")
        assert first_snapshot.exists()
        assert not (first / "backup-worker.pid").exists()
        assert worker.poll() is None

    run_cli(["backup-clean", str(source), "0", "tail", "--vm", "one",
             "--config", str(config), "--non-interactive"], env_overrides=env)
    assert not first_snapshot.exists()


def test_p1_05_identical_jobs_share_one_real_worker(tmp_path, backup_config):
    config, configure = backup_config
    source, destination = tmp_path / "source", tmp_path / "dest"
    source.mkdir()
    (source / "file").write_text("shared")
    env = configure([_mount(source, destination), _mount(source, destination, "two")])
    log = tmp_path / "dedup.log"
    with logged_cli(["backup-repeated-all", "--config", str(config), "--non-interactive"],
                    log, env_overrides=env) as worker:
        wait_for(lambda: "Started 1 repeated backup job(s)" in log.read_text(), timeout=20,
                 message="Identical source/destination pairs were not deduplicated")
        wait_for(lambda: len(_snapshot_dirs(destination)) == 1, timeout=30,
                 message="The real backup worker did not publish a snapshot")
        assert worker.poll() is None
        assert (_snapshot_dirs(destination)[0] / "file").read_text() == "shared"
