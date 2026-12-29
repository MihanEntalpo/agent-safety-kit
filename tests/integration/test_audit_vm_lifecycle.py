"""P0/P1 checks on real Multipass instances, guest processes and SSH tunnels."""
from __future__ import annotations

import hashlib
import http.client
import json
import shlex
import socket
import tempfile
import time
from pathlib import Path

import psutil
import pytest
import yaml

from tests.integration.utils import (
    clean_env, logged_cli, random_vm_name, require_host_tools, run_cli, run_cmd, wait_for, write_config,
)


pytestmark = pytest.mark.host_integration
VM_RESOURCES = {"cpu": 1, "ram": "1G", "disk": "6G"}


def _vm_states():
    result = run_cmd(["multipass", "list", "--format", "json"], env=clean_env())
    return {entry["name"]: entry["state"].lower() for entry in json.loads(result.stdout)["list"]}


def _guest(vm, *args, check=True):
    return run_cmd(["multipass", "exec", vm, "--", *args], check=check, env=clean_env())


def _instance_config(root, name, **extra):
    payload = {
        "global": {
            "state_file": str(root / "state.yaml"),
            "ssh_keys_folder": str(root / "ssh"),
            "check_new_version": False,
        },
        "vms": {name: dict(VM_RESOURCES)},
    }
    payload.update(extra)
    return payload


@pytest.fixture(scope="module")
def multipass_ready(tmp_path_factory):
    require_host_tools()
    directory = tmp_path_factory.mktemp("audit-prepare")
    config = directory / "config.yaml"
    write_config(config, _instance_config(directory, "unused"))
    run_cli(["prepare", "--config", str(config), "--non-interactive"])


@pytest.fixture(scope="module")
def audit_vm(multipass_ready, tmp_path_factory):
    directory = tmp_path_factory.mktemp("audit-vm")
    name = random_vm_name("it-audit")
    config = directory / "setup.yaml"
    write_config(config, _instance_config(directory, name))
    try:
        run_cli(["create-vm", name, "--config", str(config), "--non-interactive"])
        yield name, directory
    finally:
        # Never purge instances owned by unrelated tests or by the user.
        run_cmd(["multipass", "delete", "--purge", name], check=False, env=clean_env())


def _config_for_vm(audit_vm, path, *, source=None, backup=None, target=None, agent=None):
    name, root = audit_vm
    payload = _instance_config(root, name)
    if source is not None:
        payload["mounts"] = [{
            "source": str(source), "target": target, "backup": str(backup), "vm": name,
            "interval": 1, "max_backups": 2, "backup_clean_method": "tail",
        }]
    if agent is not None:
        payload["agents"] = {"audit": {"type": "custom", "command": "bash", "vm": name, **agent}}
    write_config(path, payload)
    return payload


@pytest.fixture
def project(audit_vm):
    # Multipass's snap confinement expects mounted host paths to be under HOME.
    name, _ = audit_vm
    with tempfile.TemporaryDirectory(prefix="agsekit-it-audit-", dir=Path.home()) as folder:
        root = Path(folder)
        target = f"/home/ubuntu/{root.name}"
        try:
            yield root, target
        finally:
            run_cmd(["multipass", "umount", f"{name}:{target}"], check=False, env=clean_env())


def _run_agent(config, source, *agent_args, extra_options=(), check=True):
    return run_cli([
        "run", "--config", str(config), "--workdir", str(source),
        "--auto-mount", "--disable-backups", "--non-interactive", *extra_options, "audit", *agent_args,
    ], check=check)


def test_p0_01_destroy_vm_keeps_an_unrelated_deleted_instance_recoverable(multipass_ready, tmp_path):
    unrelated, selected = random_vm_name("it-purge-keep"), random_vm_name("it-purge-target")
    config = tmp_path / "config.yaml"
    write_config(config, _instance_config(tmp_path, selected))

    def launch(name):
        run_cmd(["multipass", "launch", "--name", name, "--cpus", "1",
                 "--memory", "1G", "--disk", "5G", "--timeout", "600"], env=clean_env())

    try:
        launch(unrelated)
        _guest(unrelated, "bash", "-lc", "printf 'recoverable content' > ~/audit-kept")
        run_cmd(["multipass", "delete", unrelated], env=clean_env())
        assert _vm_states()[unrelated] == "deleted"

        for selection in ([selected], ["--all"]):
            launch(selected)
            run_cli(["destroy-vm", *selection, "-y", "--config", str(config), "--non-interactive"])
            states = _vm_states()
            assert selected not in states
            assert states.get(unrelated) == "deleted"

        run_cmd(["multipass", "recover", unrelated], env=clean_env())
        run_cmd(["multipass", "start", unrelated], env=clean_env())
        assert _guest(unrelated, "cat", "/home/ubuntu/audit-kept").stdout == "recoverable content"
    finally:
        for name in (selected, unrelated):
            run_cmd(["multipass", "delete", "--purge", name], check=False, env=clean_env())


def test_p1_11_wrong_live_mount_blocks_agent_and_backup(audit_vm, project, tmp_path):
    name, _ = audit_vm
    root, target = project
    source = root / "expected"
    wrong = root / "wrong"
    source.mkdir()
    wrong.mkdir()
    (source / "identity").write_text("expected")
    (wrong / "identity").write_text("wrong")
    config, backup = tmp_path / "config.yaml", tmp_path / "backup"
    _config_for_vm(audit_vm, config, source=source, backup=backup, target=target, agent={})
    _guest(name, "sudo", "install", "-d", "-o", "ubuntu", "-g", "ubuntu", target)
    run_cmd(["multipass", "mount", str(wrong), f"{name}:{target}"], env=clean_env())
    wait_for(lambda: _guest(name, "cat", f"{target}/identity", check=False).stdout == "wrong",
             timeout=20, message="Wrong mount did not become visible inside VM")

    result = _run_agent(config, source, "-c", "printf started > agent-marker", check=False)
    assert result.returncode != 0
    assert "Cannot verify mount" in result.stdout + result.stderr
    assert not (source / "agent-marker").exists()
    assert not (wrong / "agent-marker").exists()
    assert not backup.exists()
    assert _guest(name, "cat", f"{target}/identity").stdout == "wrong"

    run_cmd(["multipass", "umount", f"{name}:{target}"], env=clean_env())
    _run_agent(config, source, "-c", "test \"$(cat identity)\" = expected && printf started > agent-marker")
    wait_for(lambda: (source / "agent-marker").is_file(), timeout=20,
             message="Correct source was not modified by the real agent")
    assert not (wrong / "agent-marker").exists()


def test_p1_13_ssh_preserves_remote_commands_and_their_flags(audit_vm, tmp_path):
    name, _ = audit_vm
    config = tmp_path / "config.yaml"
    _config_for_vm(audit_vm, config)
    pwd = run_cli(["ssh", name, "--config", str(config), "-T", "--", "pwd"])
    assert pwd.stdout.strip() == "/home/ubuntu"

    # These option names belong to the remote printf command, not to agsekit.
    flags = run_cli(["ssh", name, "--config", str(config), "-T", "--",
                     "printf", "'%s\\n'", "--config", "--debug", "--non-interactive"])
    assert flags.stdout.splitlines() == ["--config", "--debug", "--non-interactive"]


@pytest.mark.parametrize("fallback", [False, True])
def test_p1_17_debug_redaction_keeps_real_guest_environment(audit_vm, project, tmp_path, fallback):
    name, _ = audit_vm
    source, target = project
    config = tmp_path / "config.yaml"
    secret = "audit-secret 'with spaces' & $value"
    _config_for_vm(audit_vm, config, source=source, backup=tmp_path / "backups",
                   target=target, agent={"env": {"AUDIT_SECRET": secret}})
    wrapper = "/usr/bin/agsekit-run_agent.sh"
    saved_wrapper = wrapper + ".audit-test"
    _guest(name, "test", "-x", wrapper)
    if fallback:
        _guest(name, "sudo", "mv", wrapper, saved_wrapper)
    try:
        result = _run_agent(config, source, "-c", 'printf "%s" "$AUDIT_SECRET" | sha256sum',
                            extra_options=("--debug",))
        output = result.stdout + result.stderr
        assert hashlib.sha256(secret.encode()).hexdigest() in output
        assert "AUDIT_SECRET" in output and "<redacted>" in output
        assert secret not in output
        # Also catch representations in which quoting would split the exact string.
        assert "audit-secret" not in output and "$value" not in output
    finally:
        if fallback:
            _guest(name, "sudo", "mv", saved_wrapper, wrapper)


def test_p1_09_run_reports_real_background_process_failure_while_agent_is_active(audit_vm, project, tmp_path):
    name, _ = audit_vm
    source, target = project
    config, backup = tmp_path / "config.yaml", tmp_path / "backup"
    _config_for_vm(audit_vm, config, source=source, backup=backup, target=target, agent={})
    (source / "file").write_text("complete")
    run_cli(["backup-once", "--source-dir", str(source), "--dest-dir", str(backup),
             "--non-interactive"], env_overrides={"CONFIG_PATH": str(config)})
    # A real filesystem conflict makes the background CLI exit immediately.
    (backup / "backup-worker.pid").mkdir()
    log = tmp_path / "run.log"
    script = (
        "touch agent-ready; "
        "for i in $(seq 1 600); do "
        "  if [ -f agent-release ]; then echo AUDIT_AGENT_OK; exit 0; fi; sleep 0.2; "
        "done; exit 91"
    )
    args = ["run", "--config", str(config), "--workdir", str(source), "--auto-mount",
            "--no-first-backup", "--non-interactive", "audit", "-c", script]
    try:
        with logged_cli(args, log) as process:
            wait_for(lambda: (source / "agent-ready").exists(), timeout=45,
                     message="Real agent did not start")
            wait_for(lambda: "Background backups stopped" in log.read_text(), timeout=20,
                     message="Background backup failure was not reported during agent session")
            assert process.poll() is None
            (source / "agent-release").touch()
            assert process.wait(timeout=20) != 0, log.read_text()
            assert "AUDIT_AGENT_OK" in log.read_text()
            assert "backup-worker.pid" in (backup / "backup.log").read_text()
    finally:
        (source / "agent-release").touch()


def test_p1_14_failed_guest_ps_requires_confirmation(audit_vm, tmp_path, preserve_portforward_user_service):
    name, _ = audit_vm
    config = tmp_path / "config.yaml"
    _config_for_vm(audit_vm, config, agent={"command": "sleep"})
    unit = "agsekit-audit-agent"
    # Run the agent outside the short-lived SSH session used by multipass exec.
    _guest(name, "sudo", "systemd-run", "--unit", unit, "--uid", "ubuntu", "/usr/bin/sleep", "180")
    ps_replaced = False
    try:
        pid = _guest(name, "systemctl", "show", unit, "--property", "MainPID", "--value").stdout.strip()
        assert pid.isdigit() and int(pid) > 0
        _guest(name, "test", "-d", f"/proc/{pid}")
        running = run_cli(["down", "--config", str(config), "--non-interactive"], check=False)
        assert running.returncode != 0
        assert "sleep" in running.stdout + running.stderr
        assert _vm_states()[name] == "running"

        # Fail the real guest's ps command without changing any installed files.
        _guest(name, "sudo", "mount", "--bind", "/usr/bin/false", "/usr/bin/ps")
        ps_replaced = True
        assert _guest(name, "ps", "-eo", "pid=,ppid=,args=", check=False).returncode != 0
        failed = run_cli(["down", "--config", str(config), "--non-interactive"], check=False)
        assert failed.returncode != 0
        assert "Process check failed" in failed.stdout + failed.stderr
        assert _vm_states()[name] == "running"
        _guest(name, "test", "-d", f"/proc/{pid}")
    finally:
        if _vm_states().get(name) != "running":
            run_cmd(["multipass", "start", name], check=False, env=clean_env())
        if ps_replaced:
            _guest(name, "sudo", "umount", "/usr/bin/ps", check=False)
        _guest(name, "sudo", "systemctl", "stop", unit, check=False)


def test_p1_15_down_skips_absent_vm_and_stops_existing_vm(audit_vm, tmp_path, preserve_portforward_user_service):
    name, root = audit_vm
    missing = random_vm_name("it-absent")
    config = tmp_path / "config.yaml"
    payload = _instance_config(root, name)
    payload["vms"] = {missing: dict(VM_RESOURCES), name: dict(VM_RESOURCES)}
    write_config(config, payload)
    assert missing not in _vm_states()

    try:
        result = run_cli(["down", "--config", str(config), "--force", "--non-interactive"])
        assert f"VM `{missing}` is absent" in result.stdout
        wait_for(lambda: _vm_states().get(name) in {"stopped", "suspended"}, timeout=90,
                 message="Existing VM was not stopped after skipping the absent one")
        assert missing not in _vm_states()
    finally:
        if _vm_states().get(name) != "running":
            run_cmd(["multipass", "start", name], env=clean_env())


def _free_host_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _read_http(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        return response.read() if response.status == 200 else None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def _ssh_child_pids(process):
    try:
        children = psutil.Process(process.pid).children(recursive=True)
        return {child.pid for child in children if child.name() == "ssh"}
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return set()


def test_p1_16_invalid_yaml_keeps_real_ssh_tunnel_and_reload_recovers(audit_vm, tmp_path):
    name, root = audit_vm
    config = tmp_path / "config.yaml"
    host_port = _free_host_port()
    new_port = _free_host_port()
    while new_port == host_port:
        new_port = _free_host_port()
    guest_port = int(_guest(name, "python3", "-c",
                            "import socket; s=socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])").stdout)
    guest_dir = f"/tmp/agsekit-audit-http-{guest_port}"
    content = b"AUDIT_TUNNEL_OK"
    script = (
        f"mkdir -p {shlex.quote(guest_dir)}; "
        f"printf AUDIT_TUNNEL_OK > {shlex.quote(guest_dir + '/index.html')}; "
        f"nohup python3 -m http.server {guest_port} --bind 127.0.0.1 --directory {shlex.quote(guest_dir)} "
        f"</dev/null >{shlex.quote(guest_dir + '/server.log')} 2>&1 & echo $!"
    )
    pid = _guest(name, "bash", "-lc", script).stdout.strip()
    assert pid.isdigit()

    def write_forwarder(port):
        payload = _instance_config(root, name)
        payload["global"]["portforward_config_check_interval_sec"] = 1
        payload["vms"][name]["port-forwarding"] = [{
            "type": "local", "host-addr": f"127.0.0.1:{port}", "vm-addr": f"127.0.0.1:{guest_port}",
        }]
        write_config(config, payload)

    write_forwarder(host_port)
    log = tmp_path / "forwarder.log"
    try:
        with logged_cli(["portforward", "--config", str(config), "--non-interactive"], log) as process:
            wait_for(lambda: _read_http(host_port) == content, timeout=60,
                     message="Real HTTP request over the SSH tunnel failed")
            ssh_pids = _ssh_child_pids(process)
            assert ssh_pids
            config.write_bytes(b"\xff\xfe")
            wait_for(lambda: "failed to reload port-forwarding configuration" in log.read_text(),
                     timeout=10, message="Invalid UTF-8 was not reported")
            # Leave the file invalid for several actual reload intervals.
            for _ in range(3):
                time.sleep(1.1)
                assert process.poll() is None
                assert _read_http(host_port) == content
                assert _ssh_child_pids(process) == ssh_pids
            assert log.read_text().count("failed to reload port-forwarding configuration") == 1

            write_forwarder(new_port)
            wait_for(lambda: _read_http(new_port) == content, timeout=60,
                     message="New valid forwarding rules did not take effect")
            wait_for(lambda: _read_http(host_port) is None, timeout=20,
                     message="Old forwarding rule was not removed after recovery")
            assert "configuration reload recovered" in log.read_text()
    finally:
        _guest(name, "kill", pid, check=False)
        _guest(name, "rm", "-rf", guest_dir, check=False)


def test_p1_20_real_addmount_and_removemount_save_independent_config_backups(audit_vm, project, tmp_path):
    name, _ = audit_vm
    source, target = project
    (source / "marker").write_text("visible")
    config, backup = tmp_path / "config.yaml", tmp_path / "backup"
    _config_for_vm(audit_vm, config)
    config.chmod(0o640)
    initial = config.read_bytes()

    run_cli(["addmount", str(source), target, str(backup), "1", "--vm", name,
             "--config", str(config), "--max-backups", "2", "--backup-clean-method", "tail",
             "--mount", "-y", "--non-interactive"])
    wait_for(lambda: _guest(name, "cat", f"{target}/marker", check=False).stdout == "visible",
             timeout=20, message="Real mount was not visible after addmount")
    added = config.read_bytes()
    assert yaml.safe_load(added)["mounts"][0]["source"] == str(source)

    run_cli(["removemount", str(source), "--vm", name, "--config", str(config),
             "-y", "--non-interactive"])
    wait_for(lambda: _guest(name, "test", "!", "-e", f"{target}/marker", check=False).returncode == 0,
             timeout=20, message="Real mount was not removed")
    assert (source / "marker").read_text() == "visible"
    assert not yaml.safe_load(config.read_text())["mounts"]
    assert config.stat().st_mode & 0o777 == 0o640
    copies = list(tmp_path.glob("config-backup-*.yaml"))
    assert len(copies) == 2
    assert {path.read_bytes() for path in copies} == {initial, added}


def test_p1_08_second_real_agent_session_can_backup_while_first_worker_sleeps(audit_vm, project, tmp_path):
    source, target = project
    config, backup = tmp_path / "config.yaml", tmp_path / "backup"
    payload = _config_for_vm(audit_vm, config, source=source, backup=backup, target=target, agent={})
    payload["mounts"][0]["interval"] = 5
    write_config(config, payload)
    (source / "file").write_text("before")
    # Keep the first real guest agent alive while its worker sleeps between snapshots.
    script = (
        "touch first-ready; "
        "for i in $(seq 1 600); do "
        "  if [ -f first-release ]; then exit 0; fi; sleep 0.2; "
        "done; exit 91"
    )
    args = ["run", "--config", str(config), "--workdir", str(source), "--auto-mount",
            "--non-interactive", "audit", "-c", script]
    first_log, second_log = tmp_path / "first.log", tmp_path / "second.log"
    env = {"AGSEKIT_BACKUP_LOCK_SLEEP_SECONDS": "0.1"}
    try:
        with logged_cli(args, first_log, env_overrides=env) as first:
            wait_for(lambda: (source / "first-ready").exists(), timeout=45,
                     message="First live agent did not start")
            worker_lock = backup / "backup-worker.pid"
            wait_for(lambda: worker_lock.is_file() and worker_lock.read_text().strip().isdigit(),
                     timeout=20, message="First session did not start its background worker")

            worker_pid = int(worker_lock.read_text().strip())
            assert psutil.pid_exists(worker_pid)
            assert "Background backups stopped" not in first_log.read_text()

            # A new version forces the second session to do a real blocking backup.
            time.sleep(1.1)
            (source / "file").write_text("changed by first session")
            second_args = ["run", "--config", str(config), "--workdir", str(source),
                           "--auto-mount", "--disable-backups", "--first-backup",
                           "--non-interactive", "audit", "-c", "echo SECOND_AGENT_OK"]
            with logged_cli(second_args, second_log, env_overrides=env) as second:
                assert second.wait(timeout=30) == 0, second_log.read_text()
                assert "SECOND_AGENT_OK" in second_log.read_text()
                assert first.poll() is None
                assert psutil.pid_exists(worker_pid)
                assert "Background backups stopped" not in first_log.read_text()
                completed = [path for path in backup.iterdir()
                             if path.is_dir() and (path / f".inodes-{path.name}").is_file()]
                assert any((path / "file").read_text() == "changed by first session"
                           for path in completed)
            (source / "first-release").touch()
            assert first.wait(timeout=20) == 0, first_log.read_text()
    finally:
        (source / "first-release").touch()
