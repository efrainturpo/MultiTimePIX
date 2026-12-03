# -*- coding: utf-8 -*-
"""QGIS plugin lifecycle controller for MultiTimePIX."""

import os
from typing import Optional

from qgis.PyQt.QtCore import QCoreApplication, QSettings, QTranslator
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .core.i18n import tr
from .ui.main_window import MultiTimePIXWindow


class MultiTimePIXPlugin:
    """Main QGIS plugin class registered via classFactory."""

    MENU_NAME = "&MultiTimePIX"

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        png_icon = os.path.join(self.plugin_dir, "resources", "icon.png")
        svg_icon = os.path.join(self.plugin_dir, "resources", "icon.svg")
        self.icon_path = png_icon if os.path.exists(png_icon) else svg_icon
        self.action: Optional[QAction] = None
        self.window: Optional[MultiTimePIXWindow] = None
        self.translator: Optional[QTranslator] = None
        self._install_translator()

    def _install_translator(self) -> None:
        raw_locale = QSettings().value("locale/userLocale", "en")
        locale = str(raw_locale or "en").strip()
        if not locale or locale == "NULL":
            locale = "en"
        lang = locale.split("_")[0].split("-")[0].lower()

        i18n_dir = os.path.join(self.plugin_dir, "i18n")
        candidates = [
            os.path.join(i18n_dir, f"MultiTimePIX_{locale}.qm"),
            os.path.join(i18n_dir, f"MultiTimePIX_{lang}.qm"),
        ]
        for qm_path in candidates:
            if os.path.exists(qm_path):
                translator = QTranslator()
                if translator.load(qm_path):
                    QCoreApplication.installTranslator(translator)
                    self.translator = translator
                    break

    def initGui(self) -> None:
        """Create menu entry and toolbar button inside QGIS."""
        icon = QIcon(self.icon_path) if os.path.exists(self.icon_path) else QIcon()
        self.action = QAction(
            icon,
            tr("MultiTimePIX Multi-Panel Viewer"),
            self.iface.mainWindow(),
        )
        self.action.setStatusTip(
            tr("Open synchronized multi-panel viewer for raster imagery and point coding")
        )
        self.action.triggered.connect(self.run)

        self.iface.addToolBarIcon(self.action)
        if hasattr(self.iface, "addPluginToRasterMenu"):
            self.iface.addPluginToRasterMenu(self.MENU_NAME, self.action)
        else:
            self.iface.addPluginToMenu(self.MENU_NAME, self.action)

    def unload(self) -> None:
        """Clean up toolbar, menu items, translator, and active viewer window when unloading."""
        if self.window is not None:
            try:
                self.window.windowClosed.disconnect(self._on_window_closed)
            except Exception:
                pass
            self.window.close()
            self.window.cleanup()
            self.window.deleteLater()
            self.window = None

        if self.action is not None:
            if hasattr(self.iface, "removePluginRasterMenu"):
                self.iface.removePluginRasterMenu(self.MENU_NAME, self.action)
            else:
                self.iface.removePluginMenu(self.MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

        if self.translator is not None:
            QCoreApplication.removeTranslator(self.translator)
            self.translator = None

    def run(self) -> None:
        """Open or focus the MultiTimePIX multi-panel viewer window."""
        if self.window is None:
            self.window = MultiTimePIXWindow(
                self.iface,
                icon_path=self.icon_path,
                parent=self.iface.mainWindow(),
            )
            self.window.windowClosed.connect(self._on_window_closed)
            self.window.show()
        else:
            self.window.refresh_project_layers()
            self.window.showNormal()
            self.window.raise_()
            self.window.activateWindow()

    def _on_window_closed(self) -> None:
        if self.window is not None:
            self.window.deleteLater()
            self.window = None
