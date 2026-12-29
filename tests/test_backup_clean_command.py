import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agsekit_cli import backup
from agsekit_cli.commands import backup_clean


def _write_config(config_path: Path, mount_source: Path, backup_dir: Path) -> None:
    config_path.write_text(
        f"""
vms:
  agent:
    cpu: 1
    ram: 1G
    disk: 5G
mounts:
  - source: {mount_source}
    backup: {backup_dir}
""",
        encoding="utf-8",
    )


def test_backup_clean_tail_removes_old_snapshots(tmp_path: Path) -> None:
    mount_source = tmp_path / "data"
    mount_source.mkdir()
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    snapshots = ["20240101-000001", "20240102-000001", "20240103-000001"]
    for name in snapshots:
        (backup_dir / name).mkdir()
        backup.write_inode_snapshot(backup_dir / name)

    config_path = tmp_path / "config.yaml"
    _write_config(config_path, mount_source, backup_dir)

    runner = CliRunner()
    result = runner.invoke(
        backup_clean.backup_clean_command,
        ["--config", str(config_path), str(mount_source), "2", "tail"],
    )

    assert result.exit_code == 0
    assert (backup_dir / snapshots[0]).exists() is False
    assert (backup_dir / snapshots[1]).exists() is True
    assert (backup_dir / snapshots[2]).exists() is True
    assert str(backup_dir / snapshots[0]) in result.output


def test_backup_clean_thin_removes_snapshots(tmp_path: Path) -> None:
    mount_source = tmp_path / "data"
    mount_source.mkdir()
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    snapshots = []
    base_dt = datetime(2024, 1, 1, 0, 0, 0)
    for idx in range(8):
        name = (base_dt + timedelta(minutes=5 * idx)).strftime("%Y%m%d-%H%M%S")
        snapshots.append(name)
        (backup_dir / name).mkdir()
        backup.write_inode_snapshot(backup_dir / name)

    config_path = tmp_path / "config.yaml"
    _write_config(config_path, mount_source, backup_dir)

    runner = CliRunner()
    result = runner.invoke(
        backup_clean.backup_clean_command,
        ["--config", str(config_path), str(mount_source), "4", "thin"],
    )

    assert result.exit_code == 0
    assert len(backup.list_backup_snapshots(backup_dir)) == 4
    assert (backup_dir / snapshots[-1]).exists()
    assert (backup_dir / snapshots[-2]).exists()
    assert (backup_dir / snapshots[-3]).exists()
    assert result.output.count("Removing snapshot") == 4


def test_backup_clean_errors_on_missing_mount(tmp_path: Path) -> None:
    mount_source = tmp_path / "data"
    backup_dir = tmp_path / "backups"

    config_path = tmp_path / "config.yaml"
    _write_config(config_path, mount_source, backup_dir)

    runner = CliRunner()
    result = runner.invoke(
        backup_clean.backup_clean_command,
        ["--config", str(config_path), str(tmp_path / "missing"), "10", "tail"],
    )

    assert result.exit_code != 0
    assert "is not defined" in result.output or "не найден" in result.output


@pytest.mark.parametrize("method", ["tail", "thin"])
def test_only_managed_snapshots_are_counted_and_removed(tmp_path, method):
    dest = tmp_path / "backups"
    dest.mkdir()
    managed = dest / "20240229-010203"
    managed.mkdir()
    backup.write_inode_snapshot(managed)
    for name in ["000-notes", "20250229-010203", "202411-010203", "20250101-250000"]:
        unrelated = dest / name
        unrelated.mkdir()
        backup.write_inode_snapshot(unrelated)
    dated = dest / "20250101-010203"
    dated.mkdir()
    (dated / ".inodes").write_text("user data\n", encoding="utf-8")
    external = tmp_path / "archive"
    external.mkdir()
    backup.write_inode_snapshot(external)
    (dest / "20250102-010203").symlink_to(external, target_is_directory=True)
    linked = dest / "20250103-010203"
    linked.mkdir()
    (linked / ".inodes-20250103-010203").symlink_to(external / backup._manifest_name(external))
    preserved = set(dest.iterdir()) - {managed}

    assert backup.find_previous_backup(dest) == managed
    assert backup.list_backup_snapshots(dest) == [managed]
    assert backup.clean_backups(dest, 0, method) == [managed]
    assert set(dest.iterdir()) == preserved | {dest / "backup.pid"}
    assert backup.find_previous_backup(dest) is None
    assert (external / backup._manifest_name(external)).is_file()
    assert (dated / ".inodes").read_text(encoding="utf-8") == "user data\n"


def test_partial_cleanup_requires_matching_directory_identity(tmp_path):
    original = tmp_path / "20240101-010203-partial"
    original.mkdir()
    marker = backup._partial_marker(original)
    marker.write_bytes(backup._partial_identity(original))
    original.rename(tmp_path / "moved")
    original.mkdir()
    (original / "keep").touch()
    old = tmp_path / "20240102-010203-inprogress"
    old.mkdir()
    link = tmp_path / "20240103-010203-partial"
    link.symlink_to(original, target_is_directory=True)
    backup.remove_inprogress_dirs(tmp_path)
    assert (original / "keep").exists()
    assert old.exists()
    assert link.is_symlink()
    assert marker.exists()


@pytest.mark.parametrize("suffix", ["", "-partial"])
def test_backup_refuses_to_reuse_occupied_paths(monkeypatch, tmp_path, suffix):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 22, 12)

    monkeypatch.setattr(backup, "datetime", FixedDatetime)
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    occupied = dest / ("20261222-120000" + suffix)
    occupied.mkdir(parents=True)
    (occupied / "foreign").touch()
    with pytest.raises(SystemExit, match="1"):
        backup.backup_once(source, dest)
    assert (occupied / "foreign").exists()


@pytest.mark.parametrize("linked", [False, True])
def test_backup_never_overwrites_an_existing_manifest_path(tmp_path, linked, capsys, monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 22, 12)

    monkeypatch.setattr(backup, "datetime", FixedDatetime)
    name = ".inodes-20261222-120000"
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    external = tmp_path / "external"
    external.write_bytes(b"keep")
    if linked:
        (source / name).symlink_to(external)
    else:
        (source / name).write_bytes(b"keep")

    with pytest.raises(SystemExit, match="1"):
        backup.backup_once(source, dest)

    assert ".inodes" in capsys.readouterr().err
    assert external.read_bytes() == b"keep"
    assert (next(dest.glob("*-partial")) / name).read_bytes() == b"keep"
    assert not backup.list_backup_snapshots(dest)
