"""CLI commands for agsekit."""

from __future__ import annotations

from functools import wraps

import click

from ..debug import debug_scope
from ..i18n import tr

non_interactive_option = click.option(
    "--non-interactive",
    is_flag=True,
    help=tr("cli.non_interactive_help"),
)

debug_option = click.option(
    "--debug",
    is_flag=True,
    help=tr("debug.option"),
)

def backup_debug_option(command):
    @debug_option
    @wraps(command)
    def run(*args, debug=False, **kwargs):
        with debug_scope(debug):
            return command(*args, **kwargs)

    return run


__all__ = ["backup_debug_option", "debug_option", "non_interactive_option"]
