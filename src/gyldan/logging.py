"""Provider-neutral controls; the selected Python plugin owns worker cleanup."""
import os
from pathlib import Path
from gyldan_core import NotAllowed


def _control(database):
    getter = getattr(database, "logging_control", None)
    control = getter() if getter is not None else None
    if control is None:
        raise NotAllowed("logging_not_supported")
    return control


def enable_logging(database, level="warning"):
    return Path(_control(database).enable_logging(level))


def enable_logging_in(database, directory, level="warning"):
    return Path(_control(database).enable_logging_in(os.fspath(directory), level))


def set_log_level(database, level, *, category=None):
    _control(database).set_log_level(level, category)


def disable_logging(database):
    _control(database).disable_logging()


__all__ = ["enable_logging", "enable_logging_in", "set_log_level", "disable_logging"]
