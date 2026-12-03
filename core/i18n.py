# -*- coding: utf-8 -*-
"""Translation helper for MultiTimePIX."""

from qgis.PyQt.QtCore import QCoreApplication

TRANSLATION_CONTEXT = "MultiTimePIX"


def tr(message: str, context: str = TRANSLATION_CONTEXT) -> str:
    """Translate a UI string using Qt's active QTranslator."""
    return QCoreApplication.translate(context, message)
