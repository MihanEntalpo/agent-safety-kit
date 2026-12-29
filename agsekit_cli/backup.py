from __future__ import annotations

import os
import platform
import re
import sys
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import log2
from pathlib import Path
from threading import Event
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

import portalocker
import psutil

from .config import ConfigError, validate_backup_paths
from .debug import is_debug_enabled
from .macos_rsync import DIAGNOSTIC_PREFIX
from .i18n import tr
from .host_tools import rsync_command

FilterRule = Tuple[str, str]
BACKUP_LOCK_SLEEP_ENV_VAR = "AGSEKIT_BACKUP_LOCK_SLEEP_SECONDS"
DEFAULT_BACKUP_LOCK_SLEEP_SECONDS = 60.0
SNAPSHOT_FORMAT = "%Y%m%d-%H%M%S"
SNAPSHOT_NAME = re.compile(r"([0-9]{8}-[0-9]{6})(-partial|-inprogress)?")


@dataclass(frozen=True)
class ThinParams:
    interval_minutes: int = 5
    protect_newest_k: int = 3
    max_intervals_space: int = 288


class BackupCancelled(Exception):
    pass


class BackupLock:
    def __init__(
        self,
        dest_dir: Path,
        *,
        announce_wait: bool = True,
        lock_name: str = "backup.pid",
        stop_event: Optional[Event] = None,
        announce_once: bool = False,
        sleep_seconds: float = 60,
        logger: Callable[[str], None] = print,
        sleep_func: Callable[[float], None] = time.sleep,
    ) -> None:
        self.dest_dir = dest_dir
        self.lock_name = lock_name
        self.stop_event = stop_event
        self.announce_wait = announce_wait
        self.announce_once = announce_once
        self.sleep_seconds = sleep_seconds
        self.logger = logger
        self.sleep_func = sleep_func
        self._handle: Optional[object] = None

    def __enter__(self) -> "BackupLock":
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        lock_path = self.dest_dir / self.lock_name
        if lock_path.is_symlink() or (lock_path.exists() and not lock_path.is_file()):
            raise ValueError(tr("backup.path_occupied", path=lock_path))
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_APPEND
                     | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0), 0o600)
        handle = os.fdopen(fd, "a+", encoding="utf-8")
        self._handle = handle

        try:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(tr("backup.path_occupied", path=lock_path))
            announced = False
            while True:
                if self.stop_event is not None and self.stop_event.is_set():
                    raise BackupCancelled()
                if _try_acquire_lock(handle):
                    handle.seek(0)
                    try:
                        content = handle.read(64).strip()
                    except UnicodeError as exc:
                        raise ValueError(tr("backup.path_occupied", path=lock_path)) from exc
                    if os.fstat(handle.fileno()).st_size > 64 or (content and not (content.isascii() and content.isdigit())):
                        raise ValueError(tr("backup.path_occupied", path=lock_path))
                    _write_lock_pid(handle)
                    return self

                pid = _read_lock_pid(handle)
                pid_display = None
                if pid is not None and _pid_is_ags_backup(pid):
                    pid_display = str(pid)

                if self.announce_wait and (not announced or not self.announce_once):
                    self.logger(
                        tr(
                            "backup.lock_waiting",
                            path=self.dest_dir,
                            pid=pid_display or tr("backup.lock_pid_unknown"),
                        )
                    )
                    announced = True

                if self.stop_event is not None:
                    self.stop_event.wait(self.sleep_seconds)
                else:
                    self.sleep_func(self.sleep_seconds)
        except BaseException:
            handle.close()
            self._handle = None
            raise

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._handle is None:
            return
        try:
            portalocker.unlock(self._handle)
        finally:
            self._handle.close()
            self._handle = None


def _try_acquire_lock(handle) -> bool:
    try:
        portalocker.lock(handle, portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING)
    except portalocker.LockException:
        return False
    return True


def _backup_lock_sleep_seconds() -> float:
    raw_value = os.environ.get(BACKUP_LOCK_SLEEP_ENV_VAR, "").strip()
    if not raw_value:
        return DEFAULT_BACKUP_LOCK_SLEEP_SECONDS
    try:
        value = float(raw_value)
    except ValueError:
        return DEFAULT_BACKUP_LOCK_SLEEP_SECONDS
    if value <= 0:
        return DEFAULT_BACKUP_LOCK_SLEEP_SECONDS
    return value


def _read_lock_pid(handle) -> Optional[int]:
    try:
        handle.seek(0)
        content = handle.read().strip()
    except (OSError, UnicodeError):
        return None
    if not content:
        return None
    token = content.split(maxsplit=1)[0]
    if not token.isdigit():
        return None
    return int(token)


def _write_lock_pid(handle) -> None:
    handle.seek(0)
    handle.truncate(0)
    handle.write(str(os.getpid()))
    handle.flush()


def _pid_is_ags_backup(pid: int) -> bool:
    try:
        cmdline = psutil.Process(pid).cmdline()
    except (psutil.Error, OSError, ValueError):
        return False
    if not cmdline:
        return False
    command = " ".join(str(part) for part in cmdline).strip()
    return "agsekit" in command


def gather_backupignore_rules(source_dir: Path) -> List[FilterRule]:
    rules: List[FilterRule] = []
    for dirpath, _dirnames, filenames in os.walk(source_dir):
        if ".backupignore" not in filenames:
            continue

        ignore_path = Path(dirpath) / ".backupignore"
        rel_prefix = Path(dirpath).relative_to(source_dir)
        with ignore_path.open("r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue

                action = "+" if line.startswith("!") else "-"
                pattern_body = line[1:] if action == "+" else line
                normalized = normalize_pattern(pattern_body, rel_prefix)
                if not normalized:
                    continue
                rules.append((action, normalized))
    return rules


def normalize_pattern(pattern: str, rel_prefix: Path) -> str:
    pattern = pattern.lstrip()
    if pattern.startswith("/"):
        pattern = pattern[1:]

    prefix_str = "" if str(rel_prefix) == "." else rel_prefix.as_posix()
    full_pattern = pattern
    if prefix_str:
        full_pattern = f"{prefix_str}/{pattern}" if pattern else prefix_str

    if full_pattern.endswith("/"):
        full_pattern = f"{full_pattern}**"

    return full_pattern.replace("\\", "/")


def _partial_marker(path: Path) -> Path:
    # Keep the marker outside the rsync --delete destination.
    return path.with_name(f".{path.name}.agsekit")


def _partial_identity(path: Path) -> bytes:
    info = path.lstat()
    return f"agsekit partial v1 {info.st_dev} {info.st_ino}\n".encode("ascii")


def _manifest_name(snapshot: Path) -> str:
    return f".inodes-{snapshot.name.removesuffix('-partial').removesuffix('-inprogress')}"


def _snapshot_manifest(snapshot: Path) -> Optional[Path]:
    for name in (_manifest_name(snapshot), ".inodes"):
        manifest = snapshot / name
        if manifest.is_symlink() or not manifest.is_file():
            continue
        pattern = re.escape(os.fsencode(name)) + rb" [0-9]+\r?\n"
        with manifest.open("rb") as handle:
            if any(re.fullmatch(pattern, line) for line in handle):
                return manifest
    return None


def _is_managed_snapshot(path: Path, *, unfinished: bool = False) -> bool:
    match = SNAPSHOT_NAME.fullmatch(path.name)
    if not match or bool(match[2]) != unfinished:
        return False
    try:
        datetime.strptime(match[1], SNAPSHOT_FORMAT)
        if path.is_symlink() or not path.is_dir():
            return False
        if unfinished:
            marker = _partial_marker(path)
            if marker.is_symlink() or not marker.is_file():
                return False
            expected = _partial_identity(path)
            with marker.open("rb") as handle:
                return handle.read(len(expected) + 1) == expected

        return _snapshot_manifest(path) is not None
    except (OSError, ValueError):
        return False


def find_previous_backup(dest_dir: Path) -> Optional[Path]:
    for path in sorted(dest_dir.iterdir(), reverse=True):
        if _is_managed_snapshot(path):
            return path
    return None


def list_backup_snapshots(dest_dir: Path) -> List[Path]:
    if not dest_dir.exists():
        return []
    return sorted(path for path in dest_dir.iterdir() if _is_managed_snapshot(path))


def clean_backups_tail(
    dest_dir: Path, keep: int, on_remove: Optional[Callable[[Path], None]] = None
) -> List[Path]:
    if keep < 0:
        raise ValueError("keep must be non-negative")

    snapshots = list_backup_snapshots(dest_dir)
    if keep >= len(snapshots):
        return []

    to_remove = snapshots[: len(snapshots) - keep]
    for path in to_remove:
        if on_remove:
            on_remove(path)
        shutil.rmtree(path)

    return to_remove


def _snapshot_datetime(snapshot: Path) -> datetime:
    return datetime.strptime(snapshot.name, SNAPSHOT_FORMAT)


def _bucket_id(age_minutes: float, interval_minutes: int) -> int:
    if age_minutes <= 0:
        return -1
    ratio = max(1.0, age_minutes / float(interval_minutes))
    return max(0, int(log2(ratio)))


def _bucket_target(bucket_id: int) -> int:
    if bucket_id <= 0:
        return 3
    if bucket_id == 1:
        return 2
    return 1


def _choose_thin_deletion(times: List[datetime], params: ThinParams, keep: int) -> int:
    count = len(times)
    if count <= 1:
        return 0

    base_gap = timedelta(minutes=params.interval_minutes)
    max_gap = base_gap * params.max_intervals_space

    for older, newer in zip(times, times[1:]):
        if (newer - older) > max_gap:
            return 0

    newest = times[-1]
    protect_count = min(params.protect_newest_k, keep, count)
    protected: Set[int] = set(range(count - protect_count, count))
    candidates_idx = [i for i in range(count) if i not in protected and i != (count - 1)]
    if not candidates_idx:
        return 0

    buckets: Dict[int, List[int]] = {}
    for idx in candidates_idx:
        age_min = (newest - times[idx]).total_seconds() / 60.0
        bucket = _bucket_id(age_min, params.interval_minutes)
        buckets.setdefault(bucket, []).append(idx)

    overflow: List[Tuple[float, int]] = []
    for bucket, idxs in buckets.items():
        target = _bucket_target(bucket)
        ratio = len(idxs) / float(target)
        if ratio > 1.0:
            overflow.append((ratio, bucket))

    def damage(idx: int) -> Tuple[timedelta, timedelta, datetime]:
        if idx == 0:
            gap = times[1] - times[0]
            return (gap + gap, gap, times[idx])
        if idx == count - 1:
            gap = times[idx] - times[idx - 1]
            return (gap + gap, gap, times[idx])

        left = times[idx] - times[idx - 1]
        right = times[idx + 1] - times[idx]
        return (left + right, max(left, right), times[idx])

    if overflow:
        overflow.sort(key=lambda item: (-item[0], -item[1]))
        bucket = overflow[0][1]
        idxs = buckets[bucket]
        idxs.sort(key=damage)
        return idxs[0]

    candidates_idx.sort(key=damage)
    return candidates_idx[0]


def clean_backups_thin(
    dest_dir: Path,
    keep: int,
    interval_minutes: int,
    on_remove: Optional[Callable[[Path], None]] = None,
) -> List[Path]:
    if keep < 0:
        raise ValueError("keep must be non-negative")

    snapshots = list_backup_snapshots(dest_dir)
    if keep >= len(snapshots):
        return []

    entries = [(_snapshot_datetime(snapshot), snapshot) for snapshot in snapshots]
    entries.sort(key=lambda item: (item[0], item[1].name))
    removed: List[Path] = []
    params = ThinParams(interval_minutes=interval_minutes)

    while len(entries) > keep:
        times = [entry[0] for entry in entries]
        idx = _choose_thin_deletion(times, params, keep)
        path = entries[idx][1]
        if on_remove:
            on_remove(path)
        shutil.rmtree(path)
        removed.append(path)
        del entries[idx]

    return removed


def clean_backups(
    dest_dir: Path,
    keep: int,
    method: str,
    *,
    interval_minutes: int = 5,
    on_remove: Optional[Callable[[Path], None]] = None,
    use_lock: bool = True,
) -> List[Path]:
    method = method.lower()
    if method not in {"tail", "thin"}:
        raise ValueError(tr("backup.clean_method_unknown", method=method))

    if not dest_dir.exists():
        return []

    if use_lock:
        with BackupLock(dest_dir, sleep_seconds=_backup_lock_sleep_seconds()):
            return clean_backups(dest_dir, keep, method, interval_minutes=interval_minutes,
                                 on_remove=on_remove, use_lock=False)
    if method == "thin":
        return clean_backups_thin(dest_dir, keep, interval_minutes, on_remove=on_remove)

    return clean_backups_tail(dest_dir, keep, on_remove=on_remove)


def remove_inprogress_dirs(dest_dir: Path) -> None:
    for entry in dest_dir.iterdir():
        if _is_managed_snapshot(entry, unfinished=True):
            shutil.rmtree(entry)
            _partial_marker(entry).unlink()
            print(tr("backup.removed_unfinished_snapshot", path=entry))


def write_inode_snapshot(snapshot_dir: Path) -> None:
    inodes_path = snapshot_dir / _manifest_name(snapshot_dir)
    with inodes_path.open("x", encoding="utf-8", errors="surrogateescape") as handle:
        entries: List[Tuple[str, int]] = []
        for dirpath, _dirnames, filenames in os.walk(snapshot_dir):
            for filename in filenames:
                file_path = Path(dirpath) / filename
                rel_path = file_path.relative_to(snapshot_dir).as_posix()
                inode = file_path.lstat().st_ino
                entries.append((rel_path, inode))

        entries.sort(key=lambda item: item[0])

        for rel_path, inode in entries:
            handle.write(f"{rel_path} {inode}\n")


def build_rsync_command(
    source_dir: Path,
    destination: Path,
    link_dest: Optional[Path],
    filters: Iterable[FilterRule],
    extra_flags: Optional[Iterable[str]] = None,
) -> List[str]:
    command = [rsync_command(), "-avz", "--delete"]

    if extra_flags:
        command.extend(extra_flags)
    for action, pattern in filters:
        command.append(f"--filter={action} {pattern}")

    if link_dest is not None:
        command.append(f"--link-dest={link_dest}")

    command.extend([f"{source_dir.as_posix()}/", destination.as_posix()])
    return command


def rsync_progress_flags(host_system: Optional[str] = None) -> List[str]:
    system = host_system or platform.system()
    if system == "Linux":
        return ["--progress", "--info=progress2"]
    if system in {"Darwin", "Windows"}:
        return ["--progress"]
    return ["--progress"]


def _extract_progress_percentage(line: str) -> Optional[int]:
    for chunk in line.split():
        if not chunk.endswith("%"):
            continue
        numeric = chunk.rstrip("%")
        if numeric.isdigit():
            percent = int(numeric)
            if 0 <= percent <= 100:
                return percent
    return None


def _render_progress_bar(percent: int) -> None:
    percent = max(0, min(100, percent))
    bar_width = 30
    filled = int(bar_width * percent / 100)
    bar = "#" * filled + "-" * (bar_width - filled)
    print(tr("backup.progress_bar", bar=bar, percent=percent), end="", flush=True)


def _run_rsync(command: List[str], *, show_progress: bool) -> subprocess.CompletedProcess[str]:
    if platform.system() != "Darwin":
        return _execute_rsync(command, show_progress=show_progress)

    # The launcher replaces itself with rsync, keeping the adjusted limit local to the child.
    launcher = Path(__file__).with_name("macos_rsync.py")
    warning = tr("backup.rsync_limit_warning")
    args = [sys.executable, "-I", str(launcher), str(int(is_debug_enabled())), warning, *command]
    result = _execute_rsync(args, show_progress=show_progress)
    result.args = command
    stderr = []
    for line in result.stderr.splitlines(keepends=True):
        if line.startswith(DIAGNOSTIC_PREFIX):
            print(line[len(DIAGNOSTIC_PREFIX):], file=sys.stderr, end="")
        else:
            stderr.append(line)
    result.stderr = "".join(stderr)
    return result


def _execute_rsync(command: List[str], *, show_progress: bool) -> subprocess.CompletedProcess[str]:
    if not show_progress:
        return subprocess.run(command, check=False, capture_output=True, text=True, errors="replace")

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        bufsize=1,
    )
    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []
    last_percent = None

    try:
        if process.stdout:
            for line in process.stdout:
                stdout_chunks.append(line)
                progress = _extract_progress_percentage(line)
                if progress is not None and progress != last_percent:
                    _render_progress_bar(progress)
                    last_percent = progress

        if process.stderr:
            stderr_chunks.append(process.stderr.read())

        process.wait()
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise
    finally:
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()

    if last_percent is not None:
        print()

    return subprocess.CompletedProcess(
        command,
        process.returncode,
        stdout="".join(stdout_chunks),
        stderr="".join(stderr_chunks),
    )


def _is_rsync_warning(returncode: int) -> bool:
    return returncode in {23, 24}


def dry_run_has_changes(command: List[str], *, manifest_name: Optional[str] = None) -> bool:
    result = _run_rsync(command, show_progress=False)
    if result.returncode == 24:
        print(tr("backup.rsync_warning", code=24), file=sys.stderr)
        return True
    if result.returncode != 0:
        if result.stderr:
            print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
        else:
            print(tr("backup.rsync_dry_run_failed"), file=sys.stderr)
        raise SystemExit(result.returncode)

    noisy_prefixes = (
        "sending incremental file list",
        "sent ",
        "total size ",
        "delta-transmission ",
    )

    for line in result.stdout.splitlines():
        if not line.strip() or any(line.startswith(prefix) for prefix in noisy_prefixes):
            continue
        if manifest_name and line == f"*deleting   {manifest_name}":
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            flags, path = parts
            if flags.startswith(".d") and path.endswith("/"):
                continue
        return True

    return False


def backup_once(
    source_dir: Path,
    dest_dir: Path,
    extra_excludes: Optional[Iterable[str]] = None,
    *,
    show_progress: bool = False,
    use_lock: bool = True,
    announce_snapshot_created: bool = True,
) -> None:
    source_dir = source_dir.expanduser().resolve()
    dest_dir = dest_dir.expanduser().resolve()

    try:
        validate_backup_paths(source_dir, dest_dir)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc

    if not source_dir.is_dir():
        print(tr("backup.source_dir_missing", path=source_dir), file=sys.stderr)
        raise SystemExit(1)

    dest_dir.mkdir(parents=True, exist_ok=True)

    lock_ctx = BackupLock(dest_dir, sleep_seconds=_backup_lock_sleep_seconds()) if use_lock else None
    if lock_ctx is None:
        _backup_once_impl(
            source_dir,
            dest_dir,
            extra_excludes=extra_excludes,
            show_progress=show_progress,
            announce_snapshot_created=announce_snapshot_created,
        )
        return
    with lock_ctx:
        _backup_once_impl(
            source_dir,
            dest_dir,
            extra_excludes=extra_excludes,
            show_progress=show_progress,
            announce_snapshot_created=announce_snapshot_created,
        )


def _backup_once_impl(
    source_dir: Path,
    dest_dir: Path,
    extra_excludes: Optional[Iterable[str]],
    *,
    show_progress: bool,
    announce_snapshot_created: bool,
) -> None:
        timestamp = datetime.now().strftime(SNAPSHOT_FORMAT)
        remove_inprogress_dirs(dest_dir)

        previous_backup = find_previous_backup(dest_dir)

        rules = gather_backupignore_rules(source_dir)
        for cli_pattern in extra_excludes or []:
            if cli_pattern:
                rules.append(("-", cli_pattern))

        if previous_backup is not None:
            change_check_command = build_rsync_command(
                source_dir,
                previous_backup,
                None,
                rules,
                extra_flags=["--dry-run", "--itemize-changes"],
            )

            manifest = _snapshot_manifest(previous_backup)
            if not dry_run_has_changes(change_check_command, manifest_name=manifest.name if manifest else None):
                print(tr("backup.no_changes_detected"))
                return

        inprogress_dir = dest_dir / f"{timestamp}-partial"
        final_dir = dest_dir / timestamp
        marker = _partial_marker(inprogress_dir)
        for path in (inprogress_dir, final_dir, marker):
            if path.is_symlink() or path.exists():
                print(tr("backup.path_occupied", path=path), file=sys.stderr)
                raise SystemExit(1)

        inprogress_dir.mkdir()
        with marker.open("xb") as handle:
            handle.write(_partial_identity(inprogress_dir))
        time.sleep(0.1)

        extra_flags = rsync_progress_flags() if show_progress else None
        command = build_rsync_command(source_dir, inprogress_dir, previous_backup, rules, extra_flags=extra_flags)

        print(tr("backup.rsync_running", path=inprogress_dir))
        result = _run_rsync(command, show_progress=show_progress)
        if result.returncode != 0:
            if _is_rsync_warning(result.returncode):
                print(tr("backup.rsync_warning", code=result.returncode), file=sys.stderr)
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
            print(tr("backup.incomplete_transfer", code=result.returncode), file=sys.stderr)
            raise SystemExit(result.returncode)

        try:
            write_inode_snapshot(inprogress_dir)
        except FileExistsError:
            print(tr("backup.path_occupied", path=inprogress_dir / _manifest_name(inprogress_dir)), file=sys.stderr)
            raise SystemExit(1)
        if final_dir.is_symlink() or final_dir.exists():
            print(tr("backup.path_occupied", path=final_dir), file=sys.stderr)
            raise SystemExit(1)
        inprogress_dir.rename(final_dir)
        marker.unlink()
        if announce_snapshot_created:
            print(tr("backup.snapshot_created", path=final_dir))


def backup_repeated(
    source_dir: Path,
    dest_dir: Path,
    *,
    interval_minutes: int = 5,
    max_backups: int = 100,
    backup_clean_method: str = "thin",
    extra_excludes: Optional[Iterable[str]] = None,
    sleep_func: Callable[[float], None] = time.sleep,
    max_runs: Optional[int] = None,
    skip_first: bool = False,
    stop_event: Optional[Event] = None,
) -> None:
    """Run backups in a loop with the given interval.

    The function starts with an immediate backup and then repeats it every
    ``interval_minutes``. ``sleep_func`` and ``max_runs`` are provided to
    simplify testing and should not be customized in normal usage.
    """

    if interval_minutes <= 0:
        raise ValueError(tr("backup.interval_positive_required"))
    if max_backups <= 0:
        raise ValueError(tr("backup.keep_positive_required"))

    source_dir, dest_dir = source_dir.expanduser().resolve(), dest_dir.expanduser().resolve()
    validate_backup_paths(source_dir, dest_dir)
    if not source_dir.is_dir():
        raise ValueError(tr("backup.source_dir_missing", path=source_dir))

    if stop_event is not None:
        sleep_func = stop_event.wait

    announce_lock_wait = os.environ.get("AGSEKIT_BACKUP_LOCK_QUIET") != "1"
    with BackupLock(
        dest_dir,
        announce_wait=announce_lock_wait,
        lock_name="backup-worker.pid",
        stop_event=stop_event,
        sleep_seconds=_backup_lock_sleep_seconds(),
        sleep_func=sleep_func,
    ):
        runs_completed = 0
        first_cycle = True
        while stop_event is None or not stop_event.is_set():
            if skip_first and first_cycle:
                first_cycle = False
                sleep_func(interval_minutes * 60)
                continue

            with BackupLock(dest_dir, announce_wait=announce_lock_wait, sleep_seconds=_backup_lock_sleep_seconds(),
                            stop_event=stop_event):
                backup_once(source_dir, dest_dir, extra_excludes=extra_excludes, use_lock=False)
                removed = clean_backups(dest_dir, max_backups, backup_clean_method,
                                        interval_minutes=interval_minutes, use_lock=False)
            for path in removed:
                print(tr("backup_clean.removed_snapshot", path=path))
            first_cycle = False
            runs_completed += 1
            print(tr("backup.waiting_minutes", minutes=interval_minutes))

            if max_runs is not None and runs_completed >= max_runs:
                return

            sleep_func(interval_minutes * 60)
