# -*- coding: utf-8 -*-
"""Qt5 / Qt6 modal execution compatibility helper."""

__all__ = ["qt_exec"]


def qt_exec(obj, *args, **kwargs):
    """Execute a Qt dialog or menu loop cleanly across PyQt5 and PyQt6."""
    method = getattr(obj, "exec", None)
    if method is None:
        method = getattr(obj, "exec_", None)
    if method is None:
        raise AttributeError(f"{obj!r} exposes neither 'exec' nor 'exec_'")
    return method(*args, **kwargs)
