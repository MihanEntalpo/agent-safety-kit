"""Launch the interactive configuration editor."""
from pathlib import Path
from typing import Optional

import click

from ..config import resolve_config_path
from ..config_editor import ConfigDocument
from ..i18n import tr
from ..interactive import is_interactive_terminal
from . import non_interactive_option


@click.command(name="tui", help=tr("config_tui.command_help"))
@non_interactive_option
@click.option("config_path", "--config", type=click.Path(dir_okay=False, path_type=Path),
              envvar="CONFIG_PATH", help=tr("config.option_path"))
def config_tui_command(config_path: Optional[Path], non_interactive: bool) -> None:
    if non_interactive or not is_interactive_terminal():
        raise click.ClickException(tr("config_tui.interactive_required"))
    path = resolve_config_path(config_path)
    try:
        document = ConfigDocument(path)
    except Exception as exc:
        raise click.ClickException(tr("config_tui.parse_failed")) from exc
    from ..tui.app import ConfigEditorApp

    ConfigEditorApp(document).run()
