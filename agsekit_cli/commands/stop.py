from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Optional

import click

from ..config import ConfigError, MountConfig, load_config, load_mounts_config, load_vms_config, resolve_config_path
from ..debug import debug_log_command, debug_log_result, debug_scope
from ..host_tools import multipass_command, run_multipass_subprocess
from ..i18n import tr
from ..mounts import is_mount_registered, load_multipass_mounts, umount_directory
from ..vm import MultipassError, ensure_multipass_available
from . import debug_option, non_interactive_option

STOP_VM_GRACEFUL_TIMEOUT_SECONDS = 30


def _run_multipass_command(command: list[str], *, debug: bool = False) -> subprocess.CompletedProcess[str]:
    debug_log_command(command, enabled=debug)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result, enabled=debug)
    return result


def _read_vm_state(vm_name: str, *, debug: bool = False) -> str:
    try:
        result = _run_multipass_command([multipass_command(), "list", "--format", "json"], debug=debug)
    except (OSError, UnicodeError) as exc:
        raise MultipassError(tr("stop_vm.state_failed", vm_name=vm_name, details=str(exc))) from exc
    if result.returncode != 0:
        raise MultipassError(tr("stop_vm.state_failed", vm_name=vm_name, details=(result.stderr or result.stdout or "").strip()))

    try:
        payload = json.loads(result.stdout)
        instances = payload["list"]
        if not isinstance(instances, list):
            raise ValueError("invalid list")
        for item in instances:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("invalid instance")
            if item["name"] == vm_name:
                state = item.get("state")
                if not isinstance(state, str) or not state.strip():
                    raise ValueError("invalid state")
                return state.strip().lower()
    except (ValueError, KeyError, TypeError) as exc:
        raise MultipassError(tr("stop_vm.state_failed", vm_name=vm_name, details=str(exc))) from exc
    return "absent"


def _stop_vm(vm_name: str, *, debug: bool = False) -> None:
    poweroff_result = _run_multipass_command(
        [multipass_command(), "exec", vm_name, "--", "sudo", "poweroff"],
        debug=debug,
    )

    time.sleep(STOP_VM_GRACEFUL_TIMEOUT_SECONDS)
    state = _read_vm_state(vm_name, debug=debug)
    if state in {"absent", "stopped", "suspended", "deleted"}:
        return

    force_result = _run_multipass_command([multipass_command(), "stop", "--force", vm_name], debug=debug)
    if force_result.returncode != 0:
        stderr = force_result.stderr.strip() or force_result.stdout.strip()
        if not stderr and poweroff_result.returncode != 0:
            stderr = poweroff_result.stderr.strip() or poweroff_result.stdout.strip()
        details = f": {stderr}" if stderr else ""
        raise MultipassError(tr("stop_vm.stop_failed", vm_name=vm_name, details=details))


def _unmount_vm_mounts(vm_name: str, mounts: list[MountConfig], *, debug: bool = False) -> None:
    vm_mounts = [mount for mount in mounts if mount.vm_name == vm_name]
    if not vm_mounts:
        return

    mounted_by_vm = load_multipass_mounts(debug=debug)
    for mount in vm_mounts:
        if not is_mount_registered(mount, mounted_by_vm):
            continue
        umount_directory(mount)
        click.echo(tr("mounts.unmounted", vm_name=mount.vm_name, target=mount.target))


@click.command(name="stop-vm", help=tr("stop_vm.command_help"))
@non_interactive_option
@click.argument("vm_name", required=False)
@click.option("--all-vms", is_flag=True, help=tr("stop_vm.option_all"))
@click.option(
    "config_path",
    "--config",
    type=click.Path(dir_okay=False, exists=False, path_type=str),
    envvar="CONFIG_PATH",
    default=None,
    help=tr("config.option_path"),
)
@debug_option
def stop_vm_command(
    vm_name: Optional[str],
    all_vms: bool,
    config_path: Optional[str],
    debug: bool,
    non_interactive: bool,
) -> None:
    """Останавливает одну или все Multipass ВМ."""
    # not used parameter, explicitly removing it so IDEs/linters do not complain
    del non_interactive

    resolved_path = resolve_config_path(Path(config_path) if config_path else None)
    try:
        config = load_config(resolved_path)
        vms = load_vms_config(config)
        mounts = load_mounts_config(config)
    except ConfigError as exc:
        raise click.ClickException(str(exc))

    if all_vms and vm_name:
        raise click.ClickException(tr("stop_vm.name_with_all"))

    targets: list[str]
    if all_vms:
        targets = list(vms.keys())
    else:
        target_vm = vm_name
        if not target_vm:
            if len(vms) == 1:
                target_vm = next(iter(vms.keys()))
                click.echo(tr("stop_vm.default_vm", vm_name=target_vm))
            else:
                raise click.ClickException(tr("stop_vm.name_required"))
        if target_vm not in vms:
            raise click.ClickException(tr("stop_vm.vm_missing", vm_name=target_vm))
        targets = [target_vm]

    with debug_scope(debug):
        try:
            ensure_multipass_available()
        except MultipassError as exc:
            raise click.ClickException(str(exc))

        for target in targets:
            try:
                _unmount_vm_mounts(target, mounts, debug=debug)
                click.echo(tr("stop_vm.stopping", vm_name=target))
                _stop_vm(target, debug=debug)
            except MultipassError as exc:
                raise click.ClickException(str(exc))
            click.echo(tr("stop_vm.stopped", vm_name=target))
