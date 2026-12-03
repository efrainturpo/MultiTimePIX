# -*- coding: utf-8 -*-
"""Entry point for the MultiTimePIX QGIS plugin."""


def classFactory(iface):
    """Instantiate the MultiTimePIX plugin for QGIS.

    Args:
        iface (QgisInterface): A QGIS interface instance passed by QGIS at startup.

    Returns:
        MultiTimePIXPlugin: Initialized plugin instance.
    """
    from .plugin import MultiTimePIXPlugin

    return MultiTimePIXPlugin(iface)
