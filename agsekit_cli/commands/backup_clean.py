from __future__ import annotations

from pathlib import Path
from typing import Optional

import click

from . import non_interactive_option
from ..backup import clean_backups
from ..config import ConfigError
from ..i18n import tr
from ..mounts import select_backup_mount, load_mounts_from_config


@click.command(name="backup-clean", help=tr("backup_clean.command_help"))
@non_interactive_option
@click.argument("mount_source", required=False, type=click.Path(file_okay=False, path_type=Path))
@click.argument("keep", required=False, default=50, type=int)
@click.argument(
    "method",
    required=False,
    default="thin",
    type=click.Choice(["tail", "thin"], case_sensitive=False),
)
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
def backup_clean_command(
    mount_source: Optional[Path],
    keep: int,
    method: str,
    config_path: Optional[str],
    non_interactive: bool,
    vm: Optional[str],
    mount_target: Optional[Path],
) -> None:
    """Clean old backup snapshots for a mount."""

    if keep < 0:
        raise click.ClickException(tr("backup_clean.keep_non_negative"))

    try:
        mounts = load_mounts_from_config(config_path)
    except ConfigError as exc:
        raise click.ClickException(str(exc))

    mount_entry = select_backup_mount(mounts, mount_source, vm, mount_target, non_interactive=non_interactive)

    backup_dir = mount_entry.backup
    if not backup_dir.exists():
        raise click.ClickException(tr("backup_clean.backup_missing", path=backup_dir))

    def report_removal(path: Path) -> None:
        click.echo(tr("backup_clean.removing_snapshot", path=path))

    try:
        removed = clean_backups(
            backup_dir,
            keep,
            method,
            interval_minutes=mount_entry.interval_minutes,
            on_remove=report_removal,
        )
    except (ValueError, OSError) as exc:
        raise click.ClickException(str(exc))

    if not removed:
        click.echo(tr("backup_clean.nothing_removed", keep=keep))
        return
