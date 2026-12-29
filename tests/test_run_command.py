import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import sys
from typing import Dict, Optional

import click
from click.testing import CliRunner
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agsekit_cli.commands.run as run_module
from agsekit_cli.config import AGENT_RUNTIME_BINARIES
from agsekit_cli.commands.run import run_command
from agsekit_cli.mounts import normalize_path

_REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN = run_module._ensure_mount_registered_for_run


@pytest.fixture(autouse=True)
def bypass_mount_registration_prompt(monkeypatch):
    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", lambda *args, **kwargs: True)


@pytest.fixture(autouse=True)
def bypass_version_state(monkeypatch):
    stop_event = SimpleNamespace(set=lambda: None)
    state = SimpleNamespace(
        current_version="1.6.9",
        last_version="1.6.9",
        has_newer_version=lambda: False,
    )
    monkeypatch.setattr(run_module, "initialize_state", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(run_module, "get_state_manager", lambda: state)
    monkeypatch.setattr(run_module, "start_periodic_version_check_thread", lambda *_args, **_kwargs: stop_event)
    return stop_event


def _write_config(
    config_path: Path,
    source: Path,
    *,
    agent_type: str = "qwen",
    vm_proxychains: Optional[str] = None,
    vm_http_proxy=None,
    vm_allowed_agents: Optional[list[str]] = None,
    agent_proxychains: Optional[str] = None,
    agent_proxychains_set: bool = False,
    agent_http_proxy=None,
    agent_http_proxy_set: bool = False,
    global_http_proxy_port_pool: Optional[dict] = None,
    mount_allowed_agents: Optional[list[str]] = None,
    mount_first_backup: Optional[bool] = None,
    include_codex_agent: bool = False,
    create_source: bool = True,
) -> None:
    if create_source:
        source.mkdir(parents=True, exist_ok=True)
    proxychains_line = f"    proxychains: {json.dumps(vm_proxychains)}\n" if vm_proxychains is not None else ""
    vm_http_proxy_line = f"    http_proxy: {json.dumps(vm_http_proxy)}\n" if isinstance(vm_http_proxy, str) else ""
    if isinstance(vm_http_proxy, dict):
        vm_http_proxy_line = "    http_proxy:\n"
        for key, value in vm_http_proxy.items():
            vm_http_proxy_line += f"      {key}: {json.dumps(value)}\n"
    vm_allowed_agents_line = (
        f"    allowed_agents: {json.dumps(vm_allowed_agents)}\n"
        if vm_allowed_agents is not None
        else ""
    )
    agent_proxychains_line = ""
    if agent_proxychains_set:
        value = "" if agent_proxychains is None else agent_proxychains
        agent_proxychains_line = f"    proxychains: {json.dumps(value)}\n"
    agent_http_proxy_line = ""
    if agent_http_proxy_set:
        if isinstance(agent_http_proxy, str):
            agent_http_proxy_line = f"    http_proxy: {json.dumps(agent_http_proxy)}\n"
        elif isinstance(agent_http_proxy, dict):
            agent_http_proxy_line = "    http_proxy:\n"
            for key, value in agent_http_proxy.items():
                agent_http_proxy_line += f"      {key}: {json.dumps(value)}\n"
        else:
            agent_http_proxy_line = "    http_proxy: \"\"\n"
    allowed_agents_line = (
        f"    allowed_agents: {json.dumps(mount_allowed_agents)}\n"
        if mount_allowed_agents is not None
        else ""
    )
    first_backup_line = (
        f"    first_backup: {json.dumps(mount_first_backup)}\n"
        if mount_first_backup is not None
        else ""
    )
    codex_agent_block = ""
    if include_codex_agent:
        codex_agent_block = """
  codex:
    type: codex
    vm: agent
    env: {}
"""
    global_block = ""
    if global_http_proxy_port_pool is not None:
        global_block = (
            "global:\n"
            "  http_proxy_port_pool:\n"
            f"    start: {global_http_proxy_port_pool['start']}\n"
            f"    end: {global_http_proxy_port_pool['end']}\n"
        )
    config_path.write_text(
        f"""
{global_block}vms:
  agent:
    cpu: 1
    ram: 1G
    disk: 5G
{proxychains_line if proxychains_line else ''}{vm_http_proxy_line if vm_http_proxy_line else ''}{vm_allowed_agents_line if vm_allowed_agents_line else ''}mounts:
  - source: {source}
    target: /home/ubuntu/project
    vm: agent
{allowed_agents_line if allowed_agents_line else ''}{first_backup_line if first_backup_line else ''}    interval: 3
    backup: {source.parent / "backups"}
agents:
  qwen:
    type: {agent_type}
{agent_proxychains_line if agent_proxychains_line else ''}{agent_http_proxy_line if agent_http_proxy_line else ''}    vm: agent
    env:
      TOKEN: abc
{codex_agent_block if codex_agent_block else ''}
""",
        encoding="utf-8",
    )


def test_run_command_starts_backup_and_agent(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
            "command": command,
            "env": env_vars,
            "proxychains": proxychains,
        })
        return 0

    class DummyProcess:
        def __init__(self):
            self.terminated = False
            self.killed = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.killed = True

    backups = []

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        backups.append((mount.source, mount.backup, cli_path, skip_first))
        return DummyProcess()

    one_off_calls = []

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        one_off_calls.append((src, dst, show_progress, announce_snapshot_created))

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: False)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen", "--flag"])

    assert result.exit_code == 0
    assert calls["vm"] == "agent"
    assert calls["workdir"] == Path("/home/ubuntu/project")
    assert calls["command"] == ["qwen", "--flag"]
    assert calls["env"]["TOKEN"] == "abc"
    assert "ALL_PROXY" not in calls["env"]
    assert one_off_calls == [(source.resolve(), (source.parent / "backups").resolve(), True, False)]
    assert backups and backups[0][0] == source.resolve()
    assert backups[0][3] is True
    assert calls["proxychains"] is None


def test_run_command_announces_newer_version_and_stops_background_checker(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    stop_calls = []
    monkeypatch.setattr(
        run_module,
        "get_state_manager",
        lambda: SimpleNamespace(
            current_version="1.6.9",
            last_version="1.7.0",
            has_newer_version=lambda: True,
        ),
    )
    monkeypatch.setattr(run_module, "initialize_state", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        run_module,
        "start_periodic_version_check_thread",
        lambda *_args, **_kwargs: SimpleNamespace(set=lambda: stop_calls.append("stopped")),
    )
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert "A newer agsekit version is available: 1.7.0 (current: 1.6.9)." in result.output
    assert run_module.CHANGELOG_URL in result.output
    assert stop_calls == ["stopped"]


def test_run_command_for_forgecode_adds_default_tracker_env(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, agent_type="forgecode")

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "command": command,
            "env": env_vars,
        })
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert calls["command"] == ["forge"]
    assert calls["env"] == {
        "TOKEN": "abc",
        "FORGE_TRACKER": "false",
    }


def test_run_command_for_aider_adds_default_update_env(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, agent_type="aider")

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "command": command,
            "env": env_vars,
        })
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert calls["command"] == ["aider"]
    assert calls["env"] == {
        "TOKEN": "abc",
        "AIDER_CHECK_UPDATE": "false",
    }


def test_run_command_reports_missing_workdir(monkeypatch, tmp_path):
    monkeypatch.setenv("AGSEKIT_LANG", "en")
    source = tmp_path / "missing"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, create_source=False)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--non-interactive", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code != 0
    assert str(normalize_path(source)) in result.output
    assert "does not exist" in result.output


def test_run_command_missing_workdir_can_use_temp_vm_dir_without_backups(monkeypatch, tmp_path):
    source = tmp_path / "missing"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, create_source=False)

    calls: Dict[str, object] = {}
    backup_calls: list[str] = []
    temp_dir = Path("/tmp/run-abc123")

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
            "command": command,
        })
        return 0

    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "_create_temp_vm_workdir", lambda *_args, **_kwargs: temp_dir)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: backup_calls.append("once"))
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: backup_calls.append("repeated"))

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert "Папка проекта не найдена, вы хотите запустить агента во временной папке? [y/N]: y" in result.output
    assert calls["vm"] == "agent"
    assert calls["workdir"] == temp_dir
    assert calls["command"] == ["qwen"]
    assert not backup_calls


def test_run_command_suspends_spinner_for_missing_workdir_prompt(monkeypatch, tmp_path):
    source = tmp_path / "missing"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, create_source=False)

    events = []
    temp_dir = Path("/tmp/run-missing")

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            events.append(("init", enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            events.append(("update", message))

        @contextmanager
        def suspend(self):
            events.append(("suspend_enter",))
            try:
                yield
            finally:
                events.append(("suspend_exit",))

    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_create_temp_vm_workdir", lambda *_args, **_kwargs: temp_dir)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "en"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert ("update", "Preparing agent launch") in events
    assert ("suspend_enter",) in events
    assert events.index(("update", "Preparing agent launch")) < events.index(("suspend_enter",))


def test_run_command_does_not_set_proxy_for_agent(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, agent_type="codex")

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
            "command": command,
            "env": env_vars,
            "proxychains": proxychains,
        })
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen", "--flag"])

    assert result.exit_code == 0
    assert "ALL_PROXY" not in calls["env"]
    assert calls["proxychains"] is None


def test_run_command_can_disable_backups(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    started = []

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        started.append("backup")
        return None

    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--disable-backups", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert not started


def test_run_command_first_backup_forces_blocking_backup_even_if_snapshots_exist(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []
    blocking_backups: list[tuple[Path, Path, bool, bool]] = []
    repeated_backups: list[tuple[Path, Path, bool]] = []
    cleaned_backups: list[tuple[Path, int, str, int]] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(vm_config.name)
        return 0

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        blocking_backups.append((src, dst, show_progress, announce_snapshot_created))

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        repeated_backups.append((mount.source, mount.backup, skip_first))
        return None

    def fake_clean_backups(path, max_backups, clean_method, interval_minutes, use_lock=True):
        cleaned_backups.append((path, max_backups, clean_method, interval_minutes))
        return [path / "20260101-000000"]

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)
    monkeypatch.setattr(run_module, "clean_backups", fake_clean_backups)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--first-backup", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert run_calls == ["agent"]
    assert blocking_backups == [(source.resolve(), (source.parent / "backups").resolve(), True, False)]
    assert cleaned_backups == [((source.parent / "backups").resolve(), 100, "thin", 3)]
    assert repeated_backups == [(source.resolve(), (source.parent / "backups").resolve(), True)]
    assert "20260101-000000" not in result.output


def test_run_command_no_first_backup_skips_blocking_backup_when_snapshots_exist(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []
    blocking_backups: list[tuple[Path, Path, bool, bool]] = []
    repeated_backups: list[tuple[Path, Path, bool]] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(vm_config.name)
        return 0

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        blocking_backups.append((src, dst, show_progress, announce_snapshot_created))

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        repeated_backups.append((mount.source, mount.backup, skip_first))
        return None

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--no-first-backup", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert run_calls == ["agent"]
    assert not blocking_backups
    assert repeated_backups == [(source.resolve(), (source.parent / "backups").resolve(), False)]


def test_run_command_mount_first_backup_false_skips_blocking_backup_without_override(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_first_backup=False)

    run_calls: list[str] = []
    blocking_backups: list[tuple[Path, Path, bool, bool]] = []
    repeated_backups: list[tuple[Path, Path, bool]] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(vm_config.name)
        return 0

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        blocking_backups.append((src, dst, show_progress, announce_snapshot_created))

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        repeated_backups.append((mount.source, mount.backup, skip_first))
        return None

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert run_calls == ["agent"]
    assert not blocking_backups
    assert repeated_backups == [(source.resolve(), (source.parent / "backups").resolve(), False)]


def test_run_command_mount_first_backup_false_can_be_overridden_by_first_backup(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_first_backup=False)

    run_calls: list[str] = []
    blocking_backups: list[tuple[Path, Path, bool, bool]] = []
    repeated_backups: list[tuple[Path, Path, bool]] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(vm_config.name)
        return 0

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        blocking_backups.append((src, dst, show_progress, announce_snapshot_created))

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        repeated_backups.append((mount.source, mount.backup, skip_first))
        return None

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--first-backup", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert run_calls == ["agent"]
    assert blocking_backups == [(source.resolve(), (source.parent / "backups").resolve(), True, False)]
    assert repeated_backups == [(source.resolve(), (source.parent / "backups").resolve(), True)]


def test_run_command_disable_backups_still_keeps_default_blocking_first_backup(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []
    blocking_backups: list[tuple[Path, Path, bool, bool]] = []
    repeated_backups: list[str] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(vm_config.name)
        return 0

    def fake_backup_once(
        src,
        dst,
        show_progress=False,
        extra_excludes=None,
        announce_snapshot_created=True,
        use_lock=True,
    ):
        blocking_backups.append((src, dst, show_progress, announce_snapshot_created))

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        repeated_backups.append("started")
        return None

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "backup_once", fake_backup_once)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--disable-backups", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert run_calls == ["agent"]
    assert blocking_backups == [(source.resolve(), (source.parent / "backups").resolve(), True, False)]
    assert not repeated_backups


def test_run_command_prints_debug_commands(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    class DummyProcess:
        def poll(self):
            return None

        def terminate(self):
            return None

        def wait(self, timeout=None):
            return 0

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        if debug:
            click.echo(f"[DEBUG] run_in_vm {vm_config.name} {workdir}")
        return 0

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        if debug:
            click.echo(f"[DEBUG] start_backup_process {mount.source} -> {mount.backup}")
        return DummyProcess()

    def fake_ensure_agent_binary_available(agent_command, vm_config, proxychains=None, debug=False):
        if debug:
            click.echo(f"[DEBUG] ensure_agent_binary_available {vm_config.name}")

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--debug", "--workdir", str(source), "qwen", "--flag"],
    )

    assert result.exit_code == 0


def test_run_command_uses_dots_status_spinner_without_debug(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    spinner_inits = []
    spinner_updates = []
    spinner_suspends = []

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            spinner_inits.append((enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            spinner_updates.append(message)

        @contextmanager
        def suspend(self):
            spinner_suspends.append("suspend")
            yield

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        return 0

    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "en"},
    )

    assert result.exit_code == 0
    assert spinner_inits == [(True, "dots")]
    assert spinner_updates == [
        "Preparing agent launch",
        "Checking mount state",
        "Checking mount visibility inside the VM",
        "Running blocking pre-run backup",
        "Starting background backups",
        "Launching qwen",
    ]
    assert spinner_suspends


def test_run_command_starts_spinner_before_mount_checks(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    events = []

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            events.append(("init", enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            events.append(("update", message))

        @contextmanager
        def suspend(self):
            events.append(("suspend",))
            yield

    def fake_ensure_mount_registered_for_run(*args, **kwargs):
        del args, kwargs
        events.append(("mount_check",))
        return True

    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", fake_ensure_mount_registered_for_run)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "en"},
    )

    assert result.exit_code == 0
    mount_check_index = events.index(("mount_check",))
    first_update_index = events.index(("update", "Preparing agent launch"))
    assert first_update_index < mount_check_index


def test_run_command_treats_run_like_options_after_agent_as_agent_args(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["command"] = list(command)
        calls["debug"] = debug
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen", "--debug", "--vm", "inner-vm"],
    )

    assert result.exit_code == 0
    assert calls["command"] == ["qwen", "--debug", "--vm", "inner-vm"]
    assert calls["debug"] is False


@pytest.mark.parametrize("relative_path, expected_suffix", [(".", Path(".")), ("./subdir/inner", Path("subdir/inner"))])
def test_run_command_resolves_relative_path_inside_mount(monkeypatch, tmp_path, relative_path, expected_suffix):
    source = tmp_path / "project"
    nested = source / "subdir" / "inner"
    nested.mkdir(parents=True)
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    calls: Dict[str, object] = {}
    backups: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
        })
        return 0

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        backups.update({
            "source": mount.source,
            "backup": mount.backup,
        })
        return None

    monkeypatch.chdir(source)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", relative_path, "qwen"],
    )

    assert result.exit_code == 0
    expected_workdir = Path("/home/ubuntu/project") / expected_suffix
    assert calls["workdir"] == expected_workdir
    assert backups["source"] == source.resolve()
    assert backups["backup"] == (source.parent / "backups").resolve()


def test_run_command_uses_current_directory_mount_when_source_not_passed(monkeypatch, tmp_path):
    source = tmp_path / "project"
    nested = source / "subdir" / "inner"
    nested.mkdir(parents=True)
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    calls: Dict[str, object] = {}
    backups: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["workdir"] = workdir
        return 0

    def fake_start_backup_process(mount, cli_path, skip_first=False, debug=False):
        backups["source"] = mount.source
        return None

    monkeypatch.chdir(nested)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", fake_start_backup_process)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--non-interactive", "qwen"])

    assert result.exit_code == 0
    assert calls["workdir"] == Path("/home/ubuntu/project/subdir/inner")
    assert backups["source"] == source.resolve()


def test_run_command_prompts_to_select_an_ambiguous_mount(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  agent:
    cpu: 1
    ram: 1G
    disk: 5G
mounts:
  - source: {source}
    target: /home/ubuntu/project-one
    vm: agent
    interval: 3
    backup: {tmp_path / 'backups-one'}
  - source: {source}
    target: /home/ubuntu/project-two
    vm: agent
    interval: 3
    backup: {tmp_path / 'backups-two'}
agents:
  qwen:
    type: qwen
    vm: agent
""",
        encoding="utf-8",
    )

    class DummyQuestion:
        def __init__(self, choices):
            self.choices = choices

        def ask(self):
            return self.choices[1].value

    calls: Dict[str, object] = {}

    def fake_select(message, *, choices, **_kwargs):
        calls["selection_prompt"] = message
        return DummyQuestion(choices)

    monkeypatch.setattr(
        run_module.questionary,
        "select",
        fake_select,
    )
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(
        run_module,
        "run_in_vm",
        lambda _vm, workdir, *_args, **_kwargs: calls.setdefault("workdir", workdir) and 0,
    )
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert "belongs to multiple mount points" in calls["selection_prompt"]
    assert calls["workdir"] == Path("/home/ubuntu/project-two")


def test_run_command_explains_how_to_select_ambiguous_mount_non_interactively(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  agent-one:
    cpu: 1
    ram: 1G
    disk: 5G
  agent-two:
    cpu: 1
    ram: 1G
    disk: 5G
mounts:
  - source: {source}
    target: /home/ubuntu/project
    vm: agent-one
    interval: 3
    backup: {tmp_path / 'backups-one'}
  - source: {source}
    target: /workspace/project
    vm: agent-two
    interval: 3
    backup: {tmp_path / 'backups-two'}
agents:
  qwen:
    type: qwen
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "--non-interactive", "qwen"],
        env={"AGSEKIT_LANG": "en"},
    )

    assert result.exit_code != 0
    assert "--vm agent-one --mount-target /home/ubuntu/project" in result.output
    assert "--vm agent-two --mount-target /workspace/project" in result.output


def test_run_command_uses_agent_allowlists_to_select_an_ambiguous_mount(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  personal:
    cpu: 1
    ram: 1G
    disk: 5G
    allowed_agents: [codex, claude]
  work:
    cpu: 1
    ram: 1G
    disk: 5G
    allowed_agents: [opencode]
mounts:
  - source: {source}
    target: /home/ubuntu/personal-codex
    vm: personal
    interval: 3
    backup: {tmp_path / 'backups-codex'}
  - source: {source}
    target: /home/ubuntu/personal-claude
    vm: personal
    allowed_agents: [claude]
    interval: 3
    backup: {tmp_path / 'backups-claude'}
  - source: {source}
    target: /home/ubuntu/work
    vm: work
    interval: 3
    backup: {tmp_path / 'backups-work'}
agents:
  codex:
    type: codex
  claude:
    type: claude
  opencode:
    type: opencode
""",
        encoding="utf-8",
    )

    calls: Dict[str, object] = {}
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(
        run_module,
        "run_in_vm",
        lambda vm, workdir, *_args, **_kwargs: calls.update({"vm": vm.name, "workdir": workdir}) or 0,
    )
    monkeypatch.setattr(
        run_module.questionary,
        "select",
        lambda *_args, **_kwargs: pytest.fail("a unique allowed mount must not prompt"),
    )

    result = CliRunner().invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "--non-interactive", "codex"],
    )

    assert result.exit_code == 0
    assert calls == {"vm": "personal", "workdir": Path("/home/ubuntu/personal-codex")}


def test_run_command_prompts_only_for_allowed_ambiguous_mounts(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  personal:
    cpu: 1
    ram: 1G
    disk: 5G
    allowed_agents: [codex, claude]
  work:
    cpu: 1
    ram: 1G
    disk: 5G
    allowed_agents: [opencode]
mounts:
  - source: {source}
    target: /home/ubuntu/personal-codex
    vm: personal
    interval: 3
    backup: {tmp_path / 'backups-codex'}
  - source: {source}
    target: /home/ubuntu/personal-claude
    vm: personal
    allowed_agents: [claude]
    interval: 3
    backup: {tmp_path / 'backups-claude'}
  - source: {source}
    target: /home/ubuntu/work
    vm: work
    interval: 3
    backup: {tmp_path / 'backups-work'}
agents:
  codex:
    type: codex
  claude:
    type: claude
  opencode:
    type: opencode
""",
        encoding="utf-8",
    )

    calls: Dict[str, object] = {}

    class Question:
        def __init__(self, choices):
            self.choices = choices

        def ask(self):
            return self.choices[1].value

    def fake_select(_message, *, choices, **_kwargs):
        calls["choices"] = [choice.title for choice in choices]
        return Question(choices)

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module.questionary, "select", fake_select)
    monkeypatch.setattr(
        run_module,
        "run_in_vm",
        lambda vm, workdir, *_args, **_kwargs: calls.update({"vm": vm.name, "workdir": workdir}) or 0,
    )

    result = CliRunner().invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "claude"])

    assert result.exit_code == 0
    assert calls["choices"] == ["personal: /home/ubuntu/personal-codex", "personal: /home/ubuntu/personal-claude"]
    assert calls["vm"] == "personal"
    assert calls["workdir"] == Path("/home/ubuntu/personal-claude")


def test_run_command_warns_when_mounted_directory_is_empty_inside_vm(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(
        run_module,
        "load_multipass_mounts",
        lambda **_kwargs: {"agent": {(source.resolve(), Path("/home/ubuntu/project"))}},
    )
    monkeypatch.setattr(run_module, "vm_path_has_entries", lambda *_args, **_kwargs: False)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert (
        f"WARNING: Папка {source.resolve()} примонтирована, но внутри ВМ в ней пусто, воспользуйтесь командой agsekit doctor"
        in result.output
    )
    assert "Всё равно запустить агента? [y/N]: y" in result.output


def test_run_command_suspends_spinner_for_empty_mount_warning_prompt(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    events = []

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            events.append(("init", enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            events.append(("update", message))

        @contextmanager
        def suspend(self):
            events.append(("suspend_enter",))
            try:
                yield
            finally:
                events.append(("suspend_exit",))

    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", lambda *args, **kwargs: True)
    monkeypatch.setattr(run_module, "_vm_directory_is_empty_while_host_has_files", lambda *args, **kwargs: True)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "en"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert ("update", "Checking mount visibility inside the VM") in events
    assert ("suspend_enter",) in events
    assert events.index(("update", "Checking mount visibility inside the VM")) < events.index(("suspend_enter",))


def test_run_command_warns_and_confirms_for_current_directory(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, include_codex_agent=True)

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["workdir"] = workdir
        calls["command"] = command
        return 0

    monkeypatch.chdir(source)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(
        run_module,
        "load_multipass_mounts",
        lambda **_kwargs: {"agent": {(source.resolve(), Path("/home/ubuntu/project"))}},
    )
    monkeypatch.setattr(run_module, "vm_path_has_entries", lambda *_args, **_kwargs: False)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", ".", "codex"],
        env={"AGSEKIT_LANG": "ru"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert (
        f"WARNING: Папка {source.resolve()} примонтирована, но внутри ВМ в ней пусто, воспользуйтесь командой agsekit doctor"
        in result.output
    )
    assert "Всё равно запустить агента? [y/N]: y" in result.output
    assert calls["workdir"] == Path("/home/ubuntu/project")
    assert calls["command"] == ["codex"]


def test_run_command_aborts_when_empty_vm_directory_warning_is_rejected(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append("run")
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(
        run_module,
        "load_multipass_mounts",
        lambda **_kwargs: {"agent": {(source.resolve(), Path("/home/ubuntu/project"))}},
    )
    monkeypatch.setattr(run_module, "vm_path_has_entries", lambda *_args, **_kwargs: False)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="\n",
    )

    assert result.exit_code != 0
    assert "Всё равно запустить агента? [y/N]:" in result.output
    assert not run_calls


def test_run_command_does_not_warn_for_unmounted_directory(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
    )

    assert result.exit_code == 0
    assert "WARNING: Папка" not in result.output


def test_run_command_prompts_to_mount_unmounted_directory_and_continues(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[Path] = []
    mount_calls: list[Path] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(workdir)
        return 0

    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})
    monkeypatch.setattr(run_module, "mount_directory", lambda mount: mount_calls.append(mount.source))

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert f"Папка {source.resolve()} сейчас не примонтирована. Примонтировать? [Y/n]: y" in result.output
    assert f"Смонтировано {source.resolve()} в agent:/home/ubuntu/project." in result.output
    assert mount_calls == [source.resolve()]
    assert run_calls == [Path("/home/ubuntu/project")]


def test_run_command_suspends_spinner_for_mount_prompt(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    events = []

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            events.append(("init", enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            events.append(("update", message))

        @contextmanager
        def suspend(self):
            events.append(("suspend_enter",))
            try:
                yield
            finally:
                events.append(("suspend_exit",))

    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})
    monkeypatch.setattr(run_module, "mount_directory", lambda mount: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert ("update", "Проверяем состояние mount") in events
    assert ("suspend_enter",) in events
    assert events.index(("update", "Проверяем состояние mount")) < events.index(("suspend_enter",))


def test_run_command_stops_when_mount_prompt_is_rejected(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []
    mount_calls: list[str] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append("run")
        return 0

    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})
    monkeypatch.setattr(run_module, "mount_directory", lambda mount: mount_calls.append("mount"))

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
        input="n\n",
    )

    assert result.exit_code == 0
    assert f"Папка {source.resolve()} сейчас не примонтирована. Примонтировать? [Y/n]: n" in result.output
    assert not mount_calls
    assert not run_calls


def test_run_command_requires_mounted_directory_in_non_interactive_mode(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[str] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append("run")
        return 0

    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--non-interactive", "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
    )

    assert result.exit_code != 0
    assert "но сейчас не примонтирована в Multipass" in result.output
    assert not run_calls


def test_run_command_auto_mounts_without_prompt_in_interactive_mode(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[Path] = []
    mount_calls: list[Path] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(workdir)
        return 0

    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})
    monkeypatch.setattr(run_module, "mount_directory", lambda mount: mount_calls.append(mount.source))

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--auto-mount", "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
    )

    assert result.exit_code == 0
    assert "сейчас не примонтирована. Примонтировать?" not in result.output
    assert f"Смонтировано {source.resolve()} в agent:/home/ubuntu/project." in result.output
    assert mount_calls == [source.resolve()]
    assert run_calls == [Path("/home/ubuntu/project")]


def test_run_command_auto_mounts_in_non_interactive_mode(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    run_calls: list[Path] = []
    mount_calls: list[Path] = []

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        run_calls.append(workdir)
        return 0

    monkeypatch.setattr(run_module, "_ensure_mount_registered_for_run", _REAL_ENSURE_MOUNT_REGISTERED_FOR_RUN)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "load_multipass_mounts", lambda **_kwargs: {"agent": set()})
    monkeypatch.setattr(run_module, "mount_directory", lambda mount: mount_calls.append(mount.source))

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--non-interactive", "--auto-mount", "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
    )

    assert result.exit_code == 0
    assert "сейчас не примонтирована. Примонтировать?" not in result.output
    assert f"Смонтировано {source.resolve()} в agent:/home/ubuntu/project." in result.output
    assert mount_calls == [source.resolve()]
    assert run_calls == [Path("/home/ubuntu/project")]


def test_run_command_does_not_warn_for_empty_host_directory(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)
    monkeypatch.setattr(
        run_module,
        "load_multipass_mounts",
        lambda **_kwargs: {"agent": {(source.resolve(), Path("/home/ubuntu/project"))}},
    )
    vm_checks: list[str] = []
    monkeypatch.setattr(
        run_module,
        "vm_path_has_entries",
        lambda *_args, **_kwargs: vm_checks.append("checked") or False,
    )

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
        env={"AGSEKIT_LANG": "ru"},
    )

    assert result.exit_code == 0
    assert "WARNING: Папка" not in result.output
    assert not vm_checks


def test_run_command_without_workdir_can_use_temp_vm_dir_outside_mount(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    calls: Dict[str, object] = {}
    backup_calls: list[str] = []
    temp_dir = Path("/tmp/run-outside")

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
            "command": command,
        })
        return 0

    monkeypatch.chdir(outside_dir)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "_create_temp_vm_workdir", lambda *_args, **_kwargs: temp_dir)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: backup_calls.append("repeated"))
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: backup_calls.append("once"))

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "qwen"], env={"AGSEKIT_LANG": "ru"}, input="y\n")

    assert result.exit_code == 0
    assert "Текущая папка не входит в монтируемые папки, вы хотите запустить агента во временной, не примонтированной папке? [y/N]: y" in result.output
    assert calls["vm"] == "agent"
    assert calls["workdir"] == temp_dir
    assert calls["command"] == ["qwen"]
    assert not backup_calls


def test_run_command_suspends_spinner_for_unconfigured_workdir_prompt(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    events = []
    temp_dir = Path("/tmp/run-outside")

    class FakeStatusSpinner:
        def __init__(self, *, enabled: bool, spinner: str):
            events.append(("init", enabled, spinner))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def update(self, message: str):
            events.append(("update", message))

        @contextmanager
        def suspend(self):
            events.append(("suspend_enter",))
            try:
                yield
            finally:
                events.append(("suspend_exit",))

    monkeypatch.chdir(outside_dir)
    monkeypatch.setattr(run_module, "StatusSpinner", FakeStatusSpinner)
    monkeypatch.setattr(run_module, "_create_temp_vm_workdir", lambda *_args, **_kwargs: temp_dir)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "qwen"],
        env={"AGSEKIT_LANG": "en"},
        input="y\n",
    )

    assert result.exit_code == 0
    assert ("update", "Preparing agent launch") in events
    assert ("suspend_enter",) in events
    assert events.index(("update", "Preparing agent launch")) < events.index(("suspend_enter",))


def test_run_command_without_workdir_rejects_current_directory_outside_mount_in_non_interactive_mode(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source)

    monkeypatch.chdir(outside_dir)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--non-interactive", "qwen"])

    assert result.exit_code != 0
    assert str(normalize_path(outside_dir)) in result.output
    assert "mount" in result.output.lower()


def test_run_command_passes_proxychains_override(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_proxychains="socks5://127.0.0.1:8080",
        agent_proxychains="http://192.168.1.1:3128",
        agent_proxychains_set=True,
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls.update({
            "vm": vm_config.name,
            "workdir": workdir,
            "command": command,
            "env": env_vars,
            "proxychains": proxychains,
        })
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--proxychains", "http://10.0.0.5:3128", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert calls["proxychains"] == "http://10.0.0.5:3128"

    calls.clear()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--proxychains", "", "--workdir", str(source), "qwen"],
    )
    assert result.exit_code == 0
    assert calls["proxychains"] == ""


def test_run_command_uses_agent_proxychains_override(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_proxychains="socks5://127.0.0.1:8080",
        agent_proxychains="http://192.168.1.1:3128",
        agent_proxychains_set=True,
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["proxychains"] = proxychains
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert calls["proxychains"] == "http://192.168.1.1:3128"


@pytest.mark.parametrize(("agent_type", "runtime_binary"), sorted(AGENT_RUNTIME_BINARIES.items()))
def test_run_command_uses_runtime_binary(monkeypatch, tmp_path, agent_type: str, runtime_binary: str):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        agent_type=agent_type,
        vm_proxychains="socks5://127.0.0.1:8080",
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["proxychains"] = proxychains
        calls["command"] = list(command)
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen", "--print"],
    )

    assert result.exit_code == 0
    assert calls["proxychains"] is None
    assert calls["command"][0] == runtime_binary


def test_run_command_agent_empty_proxychains_disables_vm_proxy(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_proxychains="socks5://127.0.0.1:8080",
        agent_proxychains="",
        agent_proxychains_set=True,
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["proxychains"] = proxychains
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert calls["proxychains"] == ""


def test_run_command_sets_direct_http_proxy_env(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_http_proxy={"url": "http://127.0.0.1:18881"},
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(vm_config, workdir, command, env_vars, proxychains=None, debug=False):
        calls["env"] = env_vars
        calls["proxychains"] = proxychains
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert calls["env"]["HTTP_PROXY"] == "http://127.0.0.1:18881"
    assert calls["env"]["http_proxy"] == "http://127.0.0.1:18881"
    assert calls["proxychains"] is None


def test_run_command_wraps_upstream_http_proxy(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        agent_http_proxy={"upstream": "socks5://127.0.0.1:8181", "listen": "8585"},
        agent_http_proxy_set=True,
        global_http_proxy_port_pool={"start": 48100, "end": 48200},
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(
        vm_config,
        workdir,
        command,
        env_vars,
        proxychains=None,
        debug=False,
        http_proxy=None,
        http_proxy_port_pool=None,
    ):
        calls["http_proxy"] = http_proxy
        calls["http_proxy_port_pool"] = http_proxy_port_pool
        calls["proxychains"] = proxychains
        calls["env"] = env_vars
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert calls["proxychains"] is None
    assert calls["http_proxy"].upstream == "socks5://127.0.0.1:8181"
    assert calls["http_proxy"].listen == "127.0.0.1:8585"
    assert calls["http_proxy_port_pool"].start == 48100
    assert calls["env"]["TOKEN"] == "abc"
    assert "HTTP_PROXY" not in calls["env"]


def test_run_command_http_proxy_cli_override_wins_over_config(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_http_proxy={"url": "http://127.0.0.1:18881"},
        agent_http_proxy={"url": "http://127.0.0.1:18882"},
        agent_http_proxy_set=True,
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(
        vm_config,
        workdir,
        command,
        env_vars,
        proxychains=None,
        debug=False,
        http_proxy=None,
        http_proxy_port_pool=None,
    ):
        calls["http_proxy"] = http_proxy
        calls["http_proxy_port_pool"] = http_proxy_port_pool
        calls["proxychains"] = proxychains
        calls["env"] = env_vars
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        [
            "--config",
            str(config_path),
            "--http-proxy",
            "socks5://127.0.0.1:8181",
            "--workdir",
            str(source),
            "qwen",
        ],
    )

    assert result.exit_code == 0
    assert calls["proxychains"] is None
    assert calls["http_proxy"].upstream == "socks5://127.0.0.1:8181"
    assert calls["http_proxy"].listen is None
    assert "HTTP_PROXY" not in calls["env"]


def test_run_command_http_proxy_cli_empty_disables_config(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_http_proxy={"url": "http://127.0.0.1:18881"},
    )

    calls: Dict[str, object] = {}

    def fake_run_in_vm(
        vm_config,
        workdir,
        command,
        env_vars,
        proxychains=None,
        debug=False,
        http_proxy=None,
        http_proxy_port_pool=None,
    ):
        calls["http_proxy"] = http_proxy
        calls["proxychains"] = proxychains
        calls["env"] = env_vars
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        ["--config", str(config_path), "--http-proxy", "", "--workdir", str(source), "qwen"],
    )

    assert result.exit_code == 0
    assert calls["http_proxy"] is None
    assert calls["proxychains"] is None
    assert "HTTP_PROXY" not in calls["env"]
    assert "http_proxy" not in calls["env"]


def test_run_command_rejects_http_proxy_cli_override_with_effective_proxychains(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_proxychains="socks5://127.0.0.1:8080",
    )

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(
        run_command,
        [
            "--config",
            str(config_path),
            "--http-proxy",
            "socks5://127.0.0.1:8181",
            "--workdir",
            str(source),
            "qwen",
        ],
    )

    assert result.exit_code != 0
    assert "HTTP proxy and runtime proxychains cannot be enabled at the same time" in result.output


def test_run_command_rejects_http_proxy_with_effective_proxychains(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_proxychains="socks5://127.0.0.1:8080",
        agent_http_proxy_set=True,
        agent_http_proxy="socks5://127.0.0.1:8181",
    )

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_, **__: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code != 0
    assert "HTTP proxy and runtime proxychains cannot be enabled at the same time" in result.output


def test_run_command_rejects_agent_outside_mount_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_allowed_agents=["codex"])

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code != 0
    assert "allowed_agents" in result.output
    assert called["run_in_vm"] is False


def test_run_command_allows_agent_from_mount_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_allowed_agents=["qwen"])

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert called["run_in_vm"] is True


def test_run_command_rejects_agent_in_mount_subdirectory_when_not_allowed(monkeypatch, tmp_path):
    source = tmp_path / "project"
    nested = source / "nested" / "inner"
    nested.mkdir(parents=True)
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_allowed_agents=["codex"])

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(nested), "qwen"])

    assert result.exit_code != 0
    assert "allowed_agents" in result.output


def test_run_command_without_workdir_rejects_disallowed_agent_in_current_directory_mount(monkeypatch, tmp_path):
    source = tmp_path / "project"
    nested = source / "nested" / "inner"
    nested.mkdir(parents=True)
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, mount_allowed_agents=["codex"])

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.chdir(nested)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--non-interactive", "qwen"])

    assert result.exit_code != 0
    assert "allowed_agents" in result.output
    assert called["run_in_vm"] is False


def test_run_command_rejects_agent_outside_vm_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, vm_allowed_agents=["codex"], include_codex_agent=True)

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code != 0
    assert "allowed_agents" in result.output
    assert "`agent`" in result.output
    assert called["run_in_vm"] is False


def test_run_command_allows_agent_from_vm_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, vm_allowed_agents=["qwen"])

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert called["run_in_vm"] is True


def test_run_command_prefers_mount_allowed_agents_over_vm_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(
        config_path,
        source,
        vm_allowed_agents=["codex"],
        mount_allowed_agents=["qwen"],
        include_codex_agent=True,
    )

    called = {"run_in_vm": False}

    def fake_run_in_vm(*_args, **_kwargs):
        called["run_in_vm"] = True
        return 0

    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", fake_run_in_vm)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "qwen"])

    assert result.exit_code == 0
    assert called["run_in_vm"] is True


def test_run_command_without_mount_rejects_current_directory_even_before_vm_allowed_agents(monkeypatch, tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, vm_allowed_agents=["codex"], include_codex_agent=True)

    monkeypatch.chdir(outside_dir)
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "run_in_vm", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *_, **__: None)
    monkeypatch.setattr(run_module, "backup_once", lambda *_, **__: None)

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--non-interactive", "qwen"])

    assert result.exit_code != 0
    assert str(normalize_path(outside_dir)) in result.output
    assert "mount" in result.output.lower()


def test_run_command_reports_context_for_agent_type_field_typo(tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  agent:
    cpu: 1
    ram: 1G
    disk: 5G
mounts:
  - source: {source}
    target: /home/ubuntu/project
    vm: agent
agents:
  cline:
    tpye: cline
    vm: agent
    env: {{}}
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "cline"])

    assert result.exit_code != 0
    assert f"Configuration error in file `{config_path}`" in result.output
    assert "path agents.cline" in result.output
    assert "Agent `cline`" in result.output
    assert "looks like a typo" in result.output
    assert "`tpye`" in result.output


def test_run_command_suggests_agent_type_for_typo(tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
vms:
  agent:
    cpu: 1
    ram: 1G
    disk: 5G
mounts:
  - source: {source}
    target: /home/ubuntu/project
    vm: agent
agents:
  cline:
    type: cilne
    vm: agent
    env: {{}}
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(run_command, ["--config", str(config_path), "--workdir", str(source), "cline"])

    assert result.exit_code != 0
    assert f"Configuration error in file `{config_path}`" in result.output
    assert "path agents.cline" in result.output
    assert "Agent `cline`" in result.output
    assert "Unknown agent type: cilne." in result.output
    assert "Did you mean `cline`?" in result.output


def test_run_preserves_explicit_proxy_disable_with_http_proxy_and_reports_backup_failure(monkeypatch, tmp_path):
    source = tmp_path / "project"
    config_path = tmp_path / "config.yaml"
    _write_config(config_path, source, vm_proxychains="http://127.0.0.1:3128")
    calls = {}
    monkeypatch.setattr(run_module, "_has_existing_backup", lambda *_: True)
    monkeypatch.setattr(run_module, "backup_once", lambda *a, **kw: None)
    monkeypatch.setattr(run_module, "start_backup_process", lambda *a, **kw: SimpleNamespace(
        poll=lambda: 23, wait=lambda timeout=None: 23,
    ))

    def fake_run(vm, workdir, command, env, **kwargs):
        calls.update(kwargs)
        return 0

    monkeypatch.setattr(run_module, "run_in_vm", fake_run)
    result = CliRunner().invoke(run_command, [
        "--config", str(config_path), "--workdir", str(source),
        "--proxychains", "", "--http-proxy", "socks5://127.0.0.1:8181", "qwen",
    ])
    assert calls["proxychains"] == ""
    assert calls["http_proxy"].upstream == "socks5://127.0.0.1:8181"
    assert result.exit_code == 1
    assert "backup.log" in result.output and "23" in result.output
