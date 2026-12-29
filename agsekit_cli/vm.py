from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import psutil
import yaml

from .config import ConfigError, PortForwardingRule, VmConfig, load_config, load_vms_config
from .debug import debug_log_command, debug_log_result
from .host_tools import host_tool_exists, is_windows, multipass_command, run_multipass_subprocess
from .i18n import tr

SIZE_MAP: Dict[str, int] = {
    "": 1,
    "B": 1,
    "K": 1024,
    "KB": 1024,
    "KI": 1024,
    "KIB": 1024,
    "M": 1024 ** 2,
    "MB": 1024 ** 2,
    "MI": 1024 ** 2,
    "MIB": 1024 ** 2,
    "G": 1024 ** 3,
    "GB": 1024 ** 3,
    "GI": 1024 ** 3,
    "GIB": 1024 ** 3,
    "T": 1024 ** 4,
    "TB": 1024 ** 4,
    "TI": 1024 ** 4,
    "TIB": 1024 ** 4,
}

RESOURCE_SIZE_RELATIVE_TOLERANCE = 0.10
MULTIPASS_LAUNCH_TIMEOUT_ENV_VAR = "AGSEKIT_MULTIPASS_LAUNCH_TIMEOUT_SECONDS"


class MultipassError(RuntimeError):
    """Raised when multipass operations fail."""


def to_bytes(value: Optional[object]) -> Optional[int]:
    """Convert a human-readable size like ``1G`` or ``512MiB`` into bytes."""

    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    match = re.match(r"^(\d+(?:\.\d+)?)([KMGTP]?I?B?)?$", text, re.IGNORECASE)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "").upper()
    factor = SIZE_MAP.get(unit)
    if factor is None:
        return None
    return int(number * factor)


def load_existing_entry(raw: str, name: str) -> Optional[Dict[str, object]]:
    """Extract one VM entry from ``multipass list --format json`` output."""

    if not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    for item in data.get("list", []):
        if item.get("name") == name:
            return item
    return None


def _to_bytes_deep(value: object) -> Optional[int]:
    """Parse a size value recursively from nested Multipass JSON structures."""

    direct = to_bytes(value)
    if direct is not None:
        return direct

    if not isinstance(value, dict):
        return None

    for key in ("total", "size", "limit", "max"):
        if key in value:
            parsed = _to_bytes_deep(value[key])
            if parsed is not None:
                return parsed

    nested_totals: List[int] = []
    for nested in value.values():
        if isinstance(nested, dict):
            parsed = _to_bytes_deep(nested)
            if parsed is not None:
                nested_totals.append(parsed)
    if nested_totals:
        return sum(nested_totals)
    return None


def _fetch_runtime_info_entry(name: str) -> Optional[Dict[str, object]]:
    """Load the detailed ``multipass info`` entry for one VM when available."""

    command = [multipass_command(), "info", name, "--format", "json"]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    if result.returncode != 0:
        return None

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None

    info = payload.get("info")
    if not isinstance(info, dict):
        return None
    entry = info.get(name)
    if not isinstance(entry, dict):
        return None
    return entry


def _extract_cpu_count(list_entry: Dict[str, object], info_entry: Optional[Dict[str, object]]) -> Optional[str]:
    """Read the effective CPU count from list/info payloads with loose schema handling."""

    for source in (list_entry, info_entry):
        if not source:
            continue
        for key in ("cpus", "cpu_count", "cpu-count"):
            value = source.get(key)
            if isinstance(value, (int, float)):
                return str(int(value))
            if isinstance(value, str) and value.strip():
                return value.strip()
        cpu_payload = source.get("cpu")
        if isinstance(cpu_payload, dict):
            count = cpu_payload.get("count")
            if isinstance(count, (int, float)):
                return str(int(count))
            if isinstance(count, str) and count.strip():
                return count.strip()
    return None


def _extract_ram_bytes(list_entry: Dict[str, object], info_entry: Optional[Dict[str, object]]) -> Optional[int]:
    """Read the effective RAM size in bytes from list/info payloads."""

    candidates: List[object] = [
        list_entry.get("mem"),
        list_entry.get("memory"),
        list_entry.get("memory_total"),
        list_entry.get("ram"),
    ]
    if info_entry:
        candidates.extend(
            [
                info_entry.get("memory"),
                info_entry.get("mem"),
                info_entry.get("memory_total"),
                info_entry.get("ram"),
            ]
        )

    for candidate in candidates:
        if candidate is None:
            continue
        parsed = _to_bytes_deep(candidate)
        if parsed is not None:
            return parsed
    return None


def _extract_disk_bytes(list_entry: Dict[str, object], info_entry: Optional[Dict[str, object]]) -> Optional[int]:
    """Read the effective disk size in bytes from list/info payloads."""

    candidates: List[object] = [
        list_entry.get("disk"),
        list_entry.get("disk_total"),
        list_entry.get("disk_space"),
    ]
    if info_entry:
        candidates.extend(
            [
                info_entry.get("disk"),
                info_entry.get("disks"),
                info_entry.get("disk_total"),
            ]
        )

    for candidate in candidates:
        if candidate is None:
            continue
        parsed = _to_bytes_deep(candidate)
        if parsed is not None:
            return parsed
    return None


def _resource_size_matches(actual: Optional[int], expected: Optional[int]) -> bool:
    """Compare resource sizes with tolerance for Multipass-adjusted effective values."""

    if actual is None or expected is None:
        return True
    if actual == expected:
        return True

    # Multipass reports effective resource sizes that can be lower than requested.
    delta = abs(actual - expected)
    return (delta / max(expected, 1)) <= RESOURCE_SIZE_RELATIVE_TOLERANCE


def _get_vm_resource_setting(name: str, key: str) -> str:
    setting = f"local.{name}.{key}"
    command = [multipass_command(), "get", setting]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    value = result.stdout.strip()
    if result.returncode != 0 or not value:
        raise MultipassError(tr("vm.resource_read_failed", setting=setting, details=result.stderr.strip()))
    return value


def _cpu_and_memory(
    name: str, entry: Dict[str, object], runtime: Optional[Dict[str, object]]
) -> tuple[Optional[str], Optional[int]]:
    cpus = _extract_cpu_count(entry, runtime)
    memory = _extract_ram_bytes(entry, runtime)
    # Multipass omits runtime resource statistics for stopped instances.
    if str(entry.get("state", "")).lower() == "stopped":
        if cpus is None:
            cpus = _get_vm_resource_setting(name, "cpus")
            if not cpus.isdigit():
                raise MultipassError(tr("vm.resource_read_failed", setting=f"local.{name}.cpus", details=cpus))
        if memory is None:
            value = _get_vm_resource_setting(name, "memory")
            memory = to_bytes(value)
            if memory is None:
                raise MultipassError(tr("vm.resource_read_failed", setting=f"local.{name}.memory", details=value))
    return cpus, memory


def compare_vm(
    raw_info: str,
    name: str,
    expected_cpus: str,
    expected_mem_raw: str,
    expected_disk_raw: str,
    runtime_info: Optional[Dict[str, object]] = None,
) -> str:
    """Compare an existing VM against requested resources and return a compact status string."""

    entry = load_existing_entry(raw_info, name)
    if entry is None:
        return "absent"

    runtime_entry = runtime_info or _fetch_runtime_info_entry(name)

    current_cpus, current_mem = _cpu_and_memory(name, entry, runtime_entry)
    current_disk = _extract_disk_bytes(entry, runtime_entry)

    expected_mem = to_bytes(expected_mem_raw)
    expected_disk = to_bytes(expected_disk_raw)

    mismatches: List[str] = []
    if current_cpus is not None and str(current_cpus) != str(expected_cpus):
        mismatches.append("cpus")
    if not _resource_size_matches(current_mem, expected_mem):
        mismatches.append("memory")
    if not _resource_size_matches(current_disk, expected_disk):
        mismatches.append("disk")

    if mismatches:
        return f"mismatch {';'.join(mismatches)}"
    return "match"


def vm_mismatch_details(
    raw_info: str,
    vm_config: VmConfig,
) -> List[str]:
    """Return resource names that differ for one existing VM.

    ``compare_vm`` remains the compact public status used by older callers;
    resize workflows need the individual fields so that a disk difference does
    not prevent applying an independent CPU/RAM change.
    """

    comparison = compare_vm(raw_info, vm_config.name, str(vm_config.cpu), vm_config.ram, vm_config.disk)
    status, _, details = comparison.partition(" ")
    if status != "mismatch":
        return []
    return [item for item in details.split(";") if item]


def get_vm_state(raw_info: str, name: str) -> Optional[str]:
    """Return the normalized Multipass state for *name*, if it is listed."""

    entry = load_existing_entry(raw_info, name)
    if entry is None:
        return None
    state = entry.get("state")
    return str(state).strip().lower() if state is not None else None


def format_vm_cpu_ram(raw_info: str, name: str) -> str:
    """Format the effective CPU/RAM values for a user-facing mismatch notice."""

    entry = load_existing_entry(raw_info, name)
    if entry is None:
        return tr("vm.resources_unknown")
    runtime = _fetch_runtime_info_entry(name)
    cpus = _extract_cpu_count(entry, runtime) or "?"
    memory = _extract_ram_bytes(entry, runtime)
    if memory is None:
        memory_text = "?"
    elif memory % (1024 ** 3) == 0:
        memory_text = f"{memory // (1024 ** 3)} GiB"
    else:
        memory_text = f"{memory / (1024 ** 2):.0f} MiB"
    return f"CPU={cpus}, RAM={memory_text}"


def _set_vm_setting(vm_name: str, key: str, value: str) -> None:
    command = [multipass_command(), "set", f"local.{vm_name}.{key}={value}"]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise MultipassError(tr("vm.resize_failed", vm_name=vm_name, details=details or key))


def apply_vm_cpu_ram(vm_config: VmConfig, raw_info: str) -> List[str]:
    """Apply only CPU/RAM differences to a stopped Multipass instance."""

    details = vm_mismatch_details(raw_info, vm_config)
    changed: List[str] = []
    if "cpus" in details:
        _set_vm_setting(vm_config.name, "cpus", str(vm_config.cpu))
        changed.append("cpus")
    if "memory" in details:
        _set_vm_setting(vm_config.name, "memory", vm_config.ram)
        changed.append("memory")
    return changed


def _stop_vm_for_resize(vm_name: str) -> None:
    command = [multipass_command(), "stop", vm_name]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise MultipassError(tr("vm.resize_stop_failed", vm_name=vm_name, details=details or ""))


def _start_vm_after_resize(vm_name: str) -> None:
    command = [multipass_command(), "start", vm_name]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise MultipassError(tr("vm.resize_start_failed", vm_name=vm_name, details=details or ""))


def ensure_multipass_available() -> None:
    """Fail fast with a translated error if the Multipass CLI is not installed."""

    if not host_tool_exists("multipass"):
        raise MultipassError(tr("vm.multipass_missing"))


def fetch_existing_info() -> str:
    """Return raw ``multipass list --format json`` output for later comparisons."""

    command = [
        multipass_command(),
        "list",
        "--format",
        "json",
    ]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)
    if result.returncode != 0:
        raise MultipassError(result.stderr.strip() or tr("vm.list_failed"))
    return result.stdout


def _system_cpu_count() -> int:
    """Read the host CPU count used by resource admission checks."""

    cpu_count = os.cpu_count()
    if cpu_count is None:
        raise MultipassError(tr("vm.cpu_count_failed"))
    return cpu_count


def _system_memory_bytes() -> int:
    """Read total host memory in bytes using OS sysconf first and psutil as fallback."""

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")  # type: ignore[arg-type]
        page_count = os.sysconf("SC_PHYS_PAGES")  # type: ignore[arg-type]
        return int(page_size) * int(page_count)
    except (AttributeError, ValueError, OSError):
        pass

    try:
        return int(psutil.virtual_memory().total)
    except (AttributeError, OSError, ValueError):
        raise MultipassError(tr("vm.memory_total_failed"))


def _sum_existing_allocations(raw_info: str) -> tuple[int, int]:
    """Estimate CPU and RAM already allocated to existing Multipass VMs."""

    allocated_cpus = 0
    allocated_mem = 0

    try:
        data = json.loads(raw_info)
    except json.JSONDecodeError:
        return 0, 0

    for item in data.get("list", []):
        cpus = item.get("cpus")
        mem = to_bytes(item.get("mem") or item.get("memory") or item.get("memory_total") or item.get("ram"))
        if cpus is not None:
            try:
                allocated_cpus += int(cpus)
            except (TypeError, ValueError):
                continue
        if mem is not None:
            allocated_mem += mem

    return allocated_cpus, allocated_mem


def _planned_resources(vms: Iterable[VmConfig]) -> tuple[int, int]:
    """Sum CPU and RAM requested by the VMs we are about to create."""

    cpus = 0
    mem = 0
    for vm in vms:
        cpus += vm.cpu
        mem_bytes = to_bytes(vm.ram)
        if mem_bytes is None:
            raise ConfigError(tr("vm.memory_parse_failed", vm_name=vm.name, ram=vm.ram))
        mem += mem_bytes
    return cpus, mem


def ensure_resources_available(existing_info: str, planned: Iterable[VmConfig]) -> None:
    """Reject a launch plan that would leave the host with too few free resources."""

    planned_cpus, planned_mem = _planned_resources(planned)
    existing_cpus, existing_mem = _sum_existing_allocations(existing_info)

    total_cpus = _system_cpu_count()
    total_mem = _system_memory_bytes()

    remaining_cpus = total_cpus - existing_cpus - planned_cpus
    remaining_mem = total_mem - existing_mem - planned_mem

    if remaining_cpus < 1 or remaining_mem < 1024 ** 3:
        raise MultipassError(tr("vm.insufficient_resources"))


def ensure_resize_resources_available(existing_info: str, vm_config: VmConfig) -> None:
    """Reject a CPU/RAM increase that cannot fit beside existing instances."""

    entry = load_existing_entry(existing_info, vm_config.name)
    if entry is None:
        return
    runtime = _fetch_runtime_info_entry(vm_config.name)
    current_cpus, current_mem = _cpu_and_memory(vm_config.name, entry, runtime)
    expected_mem = to_bytes(vm_config.ram)
    if current_cpus is None or current_mem is None or expected_mem is None:
        # Multipass still validates the setting. Do not invent a capacity
        # failure when an older driver omits resource data.
        return
    try:
        cpu_increase = max(0, vm_config.cpu - int(current_cpus))
    except ValueError:
        return
    mem_increase = max(0, expected_mem - current_mem)
    allocated_cpus, allocated_mem = _sum_existing_allocations(existing_info)
    if _system_cpu_count() - allocated_cpus - cpu_increase < 1 or _system_memory_bytes() - allocated_mem - mem_increase < 1024 ** 3:
        raise MultipassError(tr("vm.insufficient_resources"))


def _format_mismatch_details(details: str) -> str:
    """Turn an internal mismatch code list into translated user-facing labels."""

    if not details:
        return ""
    mapping = {
        "cpus": tr("vm.mismatch_cpus"),
        "memory": tr("vm.mismatch_memory"),
        "disk": tr("vm.mismatch_disk"),
    }
    items = []
    for chunk in details.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        items.append(mapping.get(chunk, chunk))
    return ", ".join(items)


def _dump_cloud_init(data: Dict[str, object]) -> Optional[Path]:
    """Write cloud-init data to a temporary YAML file for ``multipass launch``."""

    if not data:
        return None

    temp = tempfile.NamedTemporaryFile(delete=False, suffix="-cloudinit.yaml")
    try:
        yaml.safe_dump(data, temp)
        temp.flush()
        return Path(temp.name)
    finally:
        temp.close()


def resolve_multipass_launch_timeout_seconds() -> Optional[int]:
    """Parse the optional launch timeout override from the environment."""

    raw_value = os.environ.get(MULTIPASS_LAUNCH_TIMEOUT_ENV_VAR)
    if raw_value is None:
        return None

    value = raw_value.strip()
    if not value:
        return None

    try:
        timeout_seconds = int(value)
    except ValueError as exc:
        raise MultipassError(
            tr("vm.launch_timeout_invalid", env_var=MULTIPASS_LAUNCH_TIMEOUT_ENV_VAR, value=raw_value)
        ) from exc

    if timeout_seconds <= 0:
        raise MultipassError(
            tr("vm.launch_timeout_invalid", env_var=MULTIPASS_LAUNCH_TIMEOUT_ENV_VAR, value=raw_value)
        )

    return timeout_seconds


def _build_launch_command(
    vm_config: VmConfig,
    cloud_init_path: Optional[Path],
    *,
    launch_timeout_seconds: Optional[int] = None,
) -> List[str]:
    """Build the exact ``multipass launch`` command for one VM config."""

    command = [
        multipass_command(),
        "launch",
        "--name",
        vm_config.name,
        "--cpus",
        str(vm_config.cpu),
        "--memory",
        vm_config.ram,
        "--disk",
        vm_config.disk,
    ]

    if launch_timeout_seconds is not None:
        command.extend(["--timeout", str(launch_timeout_seconds)])

    if cloud_init_path:
        command.extend(["--cloud-init", str(cloud_init_path)])

    return command


def _is_transient_launch_error(stderr: str) -> bool:
    """Detect retryable catalog/network launch errors reported by Multipass."""

    normalized = stderr.lower()
    return "remote" in normalized and "unknown or unreachable" in normalized


def _extract_hyperv_vm_name(stderr: str) -> Optional[str]:
    """Extract the VM name from a ``Start-VM`` error so we can inspect Hyper-V logs."""

    match = re.search(r'Start-VM\s*:\s*"([^"]+)"', stderr, re.IGNORECASE)
    if match:
        return match.group(1)
    return None


def _lookup_recent_hyperv_vmms_event_ids(vm_name: str) -> List[str]:
    """Fetch recent Hyper-V VMMS event IDs for one VM to classify Windows launch failures."""

    if not is_windows():
        return []

    quoted_vm_name = json.dumps(vm_name)
    command = [
        "powershell.exe",
        "-NoProfile",
        "-Command",
        (
            "$ErrorActionPreference='Stop'; "
            "$cutoff=(Get-Date).AddMinutes(-2); "
            f"$vmName={quoted_vm_name}; "
            "Get-WinEvent -LogName 'Microsoft-Windows-Hyper-V-VMMS-Admin' -MaxEvents 20 | "
            "Where-Object { $_.TimeCreated -ge $cutoff -and $_.Message -like ('*\"' + $vmName + '\"*') } | "
            "Select-Object -ExpandProperty Id"
        ),
    ]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError:
        return []

    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def wrap_multipass_hyperv_error(stderr: str) -> Optional[str]:
    """Replace raw Hyper-V startup failures with a more user-friendly, classified message."""

    normalized = stderr.casefold()
    is_start_vm_error = (
        "microsoft.hyperv.powershell.commands.startvm" in normalized
        or ("start-vm" in normalized and "virtualizationexception" in normalized)
    )
    if not is_start_vm_error:
        return None

    is_known_components_error = (
        "one of the hyper-v components is not running" in normalized
        or ("один из компонентов hyper-v" in normalized and "не запущ" in normalized)
    )
    if is_known_components_error:
        return tr("vm.hyperv_components_not_running", details=stderr.strip())

    vm_name = _extract_hyperv_vm_name(stderr)
    if vm_name and "20144" in _lookup_recent_hyperv_vmms_event_ids(vm_name):
        return tr("vm.hyperv_components_not_running", details=stderr.strip())
    return tr("vm.hyperv_start_problem", details=stderr.strip())


def _warm_multipass_catalog() -> None:
    """Warm the local Multipass image catalog before retrying a transient launch error."""

    command = [multipass_command(), "find"]
    debug_log_command(command)
    result = run_multipass_subprocess(command, check=False, capture_output=True)
    debug_log_result(result)


def _launch_with_retries(launch_cmd: List[str], max_attempts: int = 3) -> subprocess.CompletedProcess[str]:
    """Run ``multipass launch`` with a small retry loop for transient remote/catalog failures."""

    last_result: Optional[subprocess.CompletedProcess[str]] = None
    for attempt in range(1, max_attempts + 1):
        debug_log_command(launch_cmd)
        result = run_multipass_subprocess(launch_cmd, check=False, capture_output=True)
        debug_log_result(result)
        last_result = result
        if result.returncode == 0:
            return result

        stderr = (result.stderr or "").strip()
        if attempt < max_attempts and _is_transient_launch_error(stderr):
            _warm_multipass_catalog()
            time.sleep(min(2 * attempt, 5))
            continue
        return result

    assert last_result is not None
    return last_result


def do_launch(
    vm_config: VmConfig,
    existing_info: str,
    *,
    launch_timeout_seconds: Optional[int] = None,
) -> str:
    """Create one VM when absent, or raise a translated error when launch is not possible."""

    comparison_result = compare_vm(
        existing_info,
        vm_config.name,
        str(vm_config.cpu),
        vm_config.ram,
        vm_config.disk,
    )

    status, _, details = comparison_result.partition(" ")
    if status == "mismatch":
        readable = _format_mismatch_details(details)
        raise MultipassError(tr("vm.mismatch_not_supported", vm_name=vm_config.name, details=readable))
    if status == "match":
        return tr("vm.already_matches", vm_name=vm_config.name)
    if status != "absent":
        raise MultipassError(tr("vm.status_unknown", vm_name=vm_config.name, response=comparison_result))

    cloud_init_path = _dump_cloud_init(vm_config.cloud_init)
    try:
        effective_launch_timeout = (
            resolve_multipass_launch_timeout_seconds()
            if launch_timeout_seconds is None
            else launch_timeout_seconds
        )
        launch_cmd = _build_launch_command(
            vm_config,
            cloud_init_path,
            launch_timeout_seconds=effective_launch_timeout,
        )
        launch_result = _launch_with_retries(launch_cmd)
    finally:
        if cloud_init_path:
            try:
                cloud_init_path.unlink()
            except OSError:
                pass

    if launch_result.returncode != 0:
        stderr = launch_result.stderr.strip()
        raise MultipassError(wrap_multipass_hyperv_error(stderr) or stderr or tr("vm.create_failed"))
    return tr("vm.created", vm_name=vm_config.name)


def build_port_forwarding_args(rules: Iterable[PortForwardingRule]) -> List[str]:
    """Convert port-forwarding rules from config into SSH CLI arguments."""

    args: List[str] = []
    for rule in rules:
        if rule.type == "local":
            args.extend(["-L", f"{rule.host_addr}:{rule.vm_addr}"])
        elif rule.type == "remote":
            args.extend(["-R", f"{rule.vm_addr}:{rule.host_addr}"])
        elif rule.type == "socks5":
            args.extend(["-D", rule.vm_addr])
    return args


PROXYCHAINS_RUNNER_PATH = "/usr/bin/agsekit-run_with_proxychains.sh"
HTTP_PROXY_RUNNER_PATH = "/usr/bin/agsekit-run_with_http_proxy.sh"
RUN_AGENT_RUNNER_PATH = "/usr/bin/agsekit-run_agent.sh"


def resolve_proxychains(vm: VmConfig, override: Optional[str]) -> Optional[str]:
    """Resolve the effective proxychains profile, honoring a CLI override when provided."""

    if override is None:
        return vm.proxychains

    cleaned = str(override).strip()
    if not cleaned:
        return None
    return cleaned


def _load_vms(path: Optional[str] = None) -> Dict[str, VmConfig]:
    """Load and parse only the VM section from the project config file."""

    config = load_config(Path(path) if path else None)
    return load_vms_config(config)


def create_vm_from_config(
    path: Optional[str],
    vm_name: str,
    *,
    launch_timeout_seconds: Optional[int] = None,
) -> tuple[str, Optional[str]]:
    """Create one configured VM and return the main status plus an optional warning."""

    vms = _load_vms(path)
    if vm_name not in vms:
        raise ConfigError(tr("vm.missing_in_config", vm_name=vm_name))

    ensure_multipass_available()
    existing_info = fetch_existing_info()

    target_vm = vms[vm_name]
    comparison = compare_vm(existing_info, target_vm.name, str(target_vm.cpu), target_vm.ram, target_vm.disk)
    status, _, details = comparison.partition(" ")
    if status == "mismatch":
        readable = _format_mismatch_details(details)
        return tr("vm.exists_continue", vm_name=target_vm.name), tr(
            "vm.mismatch_not_supported",
            vm_name=target_vm.name,
            details=readable,
        )
    if status == "match":
        return tr("vm.already_matches", vm_name=target_vm.name), None
    if status != "absent":
        raise MultipassError(tr("vm.status_unknown", vm_name=target_vm.name, response=comparison))

    ensure_resources_available(existing_info, [target_vm])

    return do_launch(
        target_vm,
        existing_info,
        launch_timeout_seconds=launch_timeout_seconds,
    ), None


def create_all_vms_from_config(
    path: Optional[str],
    *,
    launch_timeout_seconds: Optional[int] = None,
    update_existing_resources: bool = False,
    force_update_running: bool = False,
) -> tuple[List[str], List[str], Dict[str, str]]:
    """Create all configured VMs and return created/mismatch status summaries."""

    vms = _load_vms(path)

    ensure_multipass_available()
    existing_info = fetch_existing_info()

    planned: List[VmConfig] = []
    statuses: Dict[str, str] = {}
    mismatch_messages: List[str] = []

    for vm in vms.values():
        comparison = compare_vm(existing_info, vm.name, str(vm.cpu), vm.ram, vm.disk)
        status, _, details = comparison.partition(" ")
        resource_details = [item for item in details.split(";") if item] if status == "mismatch" else []
        cpu_ram_mismatch = [item for item in resource_details if item in {"cpus", "memory"}]
        deferred_running_resize = False

        if status == "mismatch" and update_existing_resources and cpu_ram_mismatch:
            state = get_vm_state(existing_info, vm.name)
            if state == "stopped":
                ensure_resize_resources_available(existing_info, vm)
                apply_vm_cpu_ram(vm, existing_info)
                existing_info = fetch_existing_info()
                comparison = compare_vm(existing_info, vm.name, str(vm.cpu), vm.ram, vm.disk)
                status, _, details = comparison.partition(" ")
            elif state == "running" and force_update_running:
                ensure_resize_resources_available(existing_info, vm)
                _stop_vm_for_resize(vm.name)
                try:
                    stopped_info = fetch_existing_info()
                    apply_vm_cpu_ram(vm, stopped_info)
                finally:
                    _start_vm_after_resize(vm.name)
                existing_info = fetch_existing_info()
                comparison = compare_vm(existing_info, vm.name, str(vm.cpu), vm.ram, vm.disk)
                status, _, details = comparison.partition(" ")
            elif state == "suspended":
                mismatch_messages.append(tr("vm.resize_suspended", vm_name=vm.name))
                statuses[vm.name] = "suspended"
                continue
            elif state == "running":
                deferred_running_resize = True
                mismatch_messages.append(
                    tr(
                        "vm.resize_deferred_running",
                        vm_name=vm.name,
                        actual=format_vm_cpu_ram(existing_info, vm.name),
                        expected=f"CPU={vm.cpu}, RAM={vm.ram}",
                    )
                )
        if status == "mismatch":
            remaining_details = [item for item in details.split(";") if item]
            if not deferred_running_resize or "disk" in remaining_details:
                readable = _format_mismatch_details(details)
                mismatch_messages.append(tr("vm.mismatch_not_supported", vm_name=vm.name, details=readable))
        statuses[vm.name] = status
        if status == "absent":
            planned.append(vm)
        elif status not in {"match", "mismatch"}:
            raise MultipassError(tr("vm.status_unknown", vm_name=vm.name, response=comparison))

    if planned:
        ensure_resources_available(existing_info, planned)

    messages: List[str] = []
    for vm in planned:
        messages.append(
            do_launch(
                vm,
                existing_info,
                launch_timeout_seconds=launch_timeout_seconds,
            )
        )
        existing_info = fetch_existing_info()
    for name, status in statuses.items():
        if status == "match":
            messages.append(tr("vm.already_matches", vm_name=name))
        elif status == "mismatch":
            messages.append(tr("vm.exists_continue", vm_name=name))

    final_statuses: Dict[str, str] = {}
    for name, status in statuses.items():
        if status == "absent":
            final_statuses[name] = "created"
        else:
            final_statuses[name] = status

    return messages, mismatch_messages, final_statuses
