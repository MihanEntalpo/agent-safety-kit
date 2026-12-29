from __future__ import annotations

import signal
import threading
from pathlib import Path
from typing import Optional

import click

from . import backup_debug_option, non_interactive_option

from ..backup import BackupCancelled, backup_repeated
from ..config import ConfigError
from ..mounts import select_backup_mount, load_mounts_from_config, normalize_path
from ..i18n import tr


@click.command(name="backup-repeated", help=tr("backup_repeated.command_help"))
@non_interactive_option
@backup_debug_option
@click.option("--source-dir", required=True, type=click.Path(file_okay=False, path_type=Path), help=tr("backup_repeated.option_source_dir"))
@click.option("--dest-dir", required=True, type=click.Path(file_okay=False, path_type=Path), help=tr("backup_repeated.option_dest_dir"))
@click.option(
    "--exclude",
    "excludes",
    multiple=True,
    help=tr("backup_repeated.option_exclude"),
)
@click.option(
    "--interval",
    default=5,
    show_default=True,
    type=int,
    help=tr("backup_repeated.option_interval"),
)
@click.option(
    "--max-backups",
    default=100,
    show_default=True,
    type=int,
    help=tr("backup_repeated.option_max_backups"),
)
@click.option(
    "--backup-clean-method",
    default="thin",
    show_default=True,
    type=click.Choice(["tail", "thin"], case_sensitive=False),
    help=tr("backup_repeated.option_backup_clean_method"),
)
@click.option("--skip-first", is_flag=True, help=tr("backup_repeated.option_skip_first"))
def backup_repeated_command(
    source_dir: Path,
    dest_dir: Path,
    excludes: tuple[str, ...],
    interval: int,
    max_backups: int,
    backup_clean_method: str,
    skip_first: bool,
    non_interactive: bool,
) -> None:
    """Start repeated backups of a directory."""
    # not used parameter, explicitly removing it so IDEs/linters do not complain
    del non_interactive

    click.echo(
        tr(
            "backup_repeated.starting",
            source=source_dir,
            destination=dest_dir,
            interval=interval,
        )
    )

    def stop_worker(signum, _frame):
        # Unwind active subprocess.run calls before releasing the operation lock.
        raise SystemExit(128 + signum)

    previous_handler = signal.signal(signal.SIGTERM, stop_worker)
    try:
        backup_repeated(
            normalize_path(source_dir),
            normalize_path(dest_dir),
            interval_minutes=interval,
            max_backups=max_backups,
            backup_clean_method=backup_clean_method,
            extra_excludes=list(excludes),
            skip_first=skip_first,
        )
    except (ValueError, OSError, ConfigError) as exc:
        raise click.ClickException(str(exc))

    finally:
        signal.signal(signal.SIGTERM, previous_handler)


@click.command(name="backup-repeated-mount", help=tr("backup_repeated.mount_command_help"))
@non_interactive_option
@backup_debug_option
@click.option("--mount", "mount_path", required=False, type=click.Path(file_okay=False, path_type=Path), help=tr("backup_repeated.option_mount"))
@click.option("--vm", help=tr("run.option_vm"))
@click.option("--mount-target", type=click.Path(path_type=Path), help=tr("run.option_mount_target"))
@click.option(
    "config_path",
    "--config",
    type=click.Path(dir_okay=False, exists=False, path_type=str),
    envvar="CONFIG_PATH",
    default=None,
    help=tr("config.option_path"),
)
def backup_repeated_mount_command(mount_path: Optional[Path], config_path: Optional[str],
                                  non_interactive: bool, vm: Optional[str], mount_target: Optional[Path]) -> None:
    """Start a repeated backup for a mount from the config."""
    try:
        mounts = load_mounts_from_config(config_path)
    except ConfigError as exc:
        raise click.ClickException(str(exc))

    mount_entry = select_backup_mount(mounts, mount_path, vm, mount_target, non_interactive=non_interactive)

    click.echo(
        tr(
            "backup_repeated.starting_mount",
            source=mount_entry.source,
            destination=mount_entry.backup,
            interval=mount_entry.interval_minutes,
        )
    )
    try:
        backup_repeated(
            mount_entry.source,
            mount_entry.backup,
            interval_minutes=mount_entry.interval_minutes,
            max_backups=mount_entry.max_backups,
            backup_clean_method=mount_entry.backup_clean_method,
        )

    except (ValueError, OSError, ConfigError) as exc:
        raise click.ClickException(str(exc))


@click.command(name="backup-repeated-all", help=tr("backup_repeated.all_command_help"))
@non_interactive_option
@backup_debug_option
@click.option(
    "config_path",
    "--config",
    type=click.Path(dir_okay=False, exists=False, path_type=str),
    envvar="CONFIG_PATH",
    default=None,
    help=tr("config.option_path"),
)
def backup_repeated_all_command(config_path: Optional[str], non_interactive: bool) -> None:
    """Start repeated backups for every mount from config.yaml."""
    # not used parameter, explicitly removing it so IDEs/linters do not complain
    del non_interactive

    try:
        mounts = load_mounts_from_config(config_path)
    except ConfigError as exc:
        raise click.ClickException(str(exc))

    if not mounts:
        raise click.ClickException(tr("backup_repeated.no_mounts"))

    jobs = {(mount.source, mount.backup): mount for mount in mounts}
    stop_event = threading.Event()
    failures = []

    def run_job(mount):
        try:
            backup_repeated(
                mount.source, mount.backup,
                interval_minutes=mount.interval_minutes,
                max_backups=mount.max_backups,
                backup_clean_method=mount.backup_clean_method,
                stop_event=stop_event,
            )
        except BackupCancelled:
            return
        except (Exception, SystemExit) as exc:
            failures.append((mount, exc))
            stop_event.set()
            click.echo(tr("backup.job_failed", source=mount.source, error=exc), err=True)

    threads = [threading.Thread(target=run_job, args=(mount,), daemon=True) for mount in jobs.values()]
    for thread in threads:
        thread.start()
    click.echo(tr("backup_repeated.jobs_started", count=len(threads)))

    try:
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:
        stop_event.set()
        click.echo(tr("backup_repeated.stop_requested"))
        for thread in threads:
            thread.join()

    if failures:
        raise click.ClickException(tr("backup.jobs_failed", count=len(failures)))
