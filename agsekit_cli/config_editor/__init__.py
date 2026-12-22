"""Configuration editing primitives independent of any user interface."""

from .document import ConfigDocument, ConfigConflictError

__all__ = ["ConfigDocument", "ConfigConflictError"]
