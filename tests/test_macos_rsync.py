import shutil
import subprocess
import sys
import time

import pytest

from agsekit_cli import backup, macos_rsync


@pytest.mark.parametrize("soft,hard,maximum,expected", [
    (256, -1, 61440, 61440),
    (256, 4096, 61440, 4096),
    (70000, -1, 61440, None),
    (-1, -1, 61440, None),
    (256, 256, 61440, None),
    (256, -1, None, 65536),
])
def test_limit(monkeypatch, soft, hard, maximum, expected):
    resource = pytest.importorskip("resource")
    monkeypatch.setattr(resource, "RLIM_INFINITY", -1)
    monkeypatch.setattr(resource, "getrlimit", lambda _: (soft, hard))
    monkeypatch.setattr(macos_rsync, "kernel_max", lambda: maximum)
    calls = []
    monkeypatch.setattr(resource, "setrlimit", lambda key, limits: calls.append((key, limits)))
    macos_rsync.adjust_limit(False, "warning")
    assert calls == ([] if expected is None else [(resource.RLIMIT_NOFILE, (expected, hard))])


@pytest.mark.parametrize("fail_twice", [True, False])
def test_retry(monkeypatch, capsys, fail_twice):
    resource = pytest.importorskip("resource")
    monkeypatch.setattr(resource, "getrlimit", lambda _: (256, 65536))
    monkeypatch.setattr(macos_rsync, "kernel_max", lambda: None)
    calls = []

    def raise_limit(key, limits):
        calls.append(limits)
        if fail_twice or len(calls) == 1:
            raise ValueError("denied")

    monkeypatch.setattr(resource, "setrlimit", raise_limit)
    command = ["rsync", "--dry-run", "source", "destination"]
    monkeypatch.setattr(sys, "argv", ["launcher", "0", "warning", *command])
    executed = []
    monkeypatch.setattr(macos_rsync.os, "execvp", lambda name, args: executed.append((name, args)))
    macos_rsync.main()
    assert executed == [("rsync", command)]
    assert calls == [(65536, 65536), (16384, 65536)]
    assert ("warning" in capsys.readouterr().err) == fail_twice


@pytest.mark.parametrize("system", ["Linux", "Windows"])
def test_direct_execution(monkeypatch, system):
    monkeypatch.setattr(backup.platform, "system", lambda: system)
    command = ["rsync", "--dry-run"]
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0, "", ""))
    assert backup._run_rsync(command, show_progress=False).args is command


@pytest.mark.parametrize("progress", [True, False])
def test_child_limit_and_error(monkeypatch, capsys, progress):
    resource = pytest.importorskip("resource")
    monkeypatch.setattr(backup.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("AGSEKIT_DEBUG", "1")
    before = resource.getrlimit(resource.RLIMIT_NOFILE)
    command = [sys.executable, "-c", "import sys; print('failed', file=sys.stderr); sys.exit(11)"]
    result = backup._run_rsync(command, show_progress=progress)
    assert result.returncode == 11
    assert result.stderr == "failed\n"
    assert result.args == command
    assert "RLIMIT_NOFILE" in capsys.readouterr().err
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == before


@pytest.mark.skipif(not shutil.which("rsync"), reason="requires rsync")
def test_snapshot_and_dry_run(monkeypatch, tmp_path, capsys):
    pytest.importorskip("resource")
    monkeypatch.setattr(backup.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("AGSEKIT_DEBUG", "1")
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_text("example")
    dest = tmp_path / "snapshots"
    backup.backup_once(source, dest)
    assert "RLIMIT_NOFILE" in capsys.readouterr().err
    time.sleep(1.1)
    (source / "new").write_text("change")
    backup.backup_once(source, dest)
    assert capsys.readouterr().err.count("RLIMIT_NOFILE: soft=") == 2
    first, second = sorted(path for path in dest.iterdir() if path.is_dir())
    assert (first / "file").samefile(second / "file")
