"""Comment-preserving, optimistic transactions for mount config edits."""
from __future__ import annotations

import io
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import click
import portalocker
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from .i18n import tr


def load_config_for_edit(path: Path):
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    try:
        original = path.read_bytes()
        loaded = yaml.load(original.decode("utf-8"))
    except (OSError, UnicodeError, YAMLError) as exc:
        raise click.ClickException(tr("config.edit_failed", path=path, error=exc)) from exc
    if loaded is None:
        loaded = CommentedMap()
    if not isinstance(loaded, dict):
        raise click.ClickException(tr("config.root_not_mapping"))
    return yaml, loaded, original


def _backup_config(path: Path, original: bytes) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    descriptor, name = tempfile.mkstemp(prefix=f"{path.stem}-backup-{timestamp}-",
                                       suffix=".yaml", dir=path.parent)
    backup_path = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(path, backup_path)
    except BaseException:
        backup_path.unlink()
        raise
    return backup_path


@contextmanager
def config_edit_lock(path: Path, original: bytes):
    """Reject stale edits after the user has completed the dialog."""
    path = path.resolve()
    try:
        with portalocker.Lock(str(path.with_name(path.name + ".edit.lock")), mode="a", timeout=60):
            if path.read_bytes() != original:
                raise click.ClickException(tr("config.edit_conflict", path=path))
            yield path
    except (OSError, portalocker.LockException) as exc:
        raise click.ClickException(tr("config.edit_failed", path=path, error=exc)) from exc


def save_config_edit(path: Path, yaml: YAML, data: CommentedMap, original: bytes) -> Path:
    """Serialize and write a temporary file while holding config_edit_lock."""
    buffer = io.StringIO()
    try:
        yaml.dump(data, buffer)
        descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(buffer.getvalue())
                handle.flush()
                os.fsync(handle.fileno())
            shutil.copymode(path, temporary)
            backup_path = _backup_config(path, original)
            if path.read_bytes() != original:
                raise click.ClickException(tr("config.edit_conflict", path=path))
            os.replace(temporary, path)
            return backup_path
        finally:
            temporary.unlink(missing_ok=True)
    except (OSError, YAMLError) as exc:
        raise click.ClickException(tr("config.edit_failed", path=path, error=exc)) from exc
