"""Coordinated, atomic writes for config.yaml modifiers."""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

import portalocker


class ConfigConflictError(RuntimeError):
    """The destination changed after the draft was loaded."""


def write_config(path: Path, content: bytes, expected: Optional[bytes], *, overwrite: bool = False) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with portalocker.Lock(str(lock_path), mode="a", timeout=60):
        current = path.read_bytes() if path.exists() else None
        if current != expected and not overwrite:
            raise ConfigConflictError("Configuration changed on disk")
        old_stat = path.stat() if current is not None else None
        backup = None
        if current is not None:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup = path.with_name(f"{path.stem}-backup-{stamp}.yaml")
            shutil.copy2(path, backup)
        fd, temp_name = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as stream:
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), stat.S_IMODE(old_stat.st_mode) if old_stat else 0o600)
                if old_stat and hasattr(os, "fchown"):
                    try:
                        os.fchown(stream.fileno(), old_stat.st_uid, old_stat.st_gid)
                    except PermissionError:
                        pass
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return backup
