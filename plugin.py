# -*- coding: utf-8 -*-
"""QGIS plugin lifecycle controller for MultiTimePIX."""

import os
from typing import List, Optional

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QCoreApplication, QTranslator
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMenu, QToolBar

from .core.i18n import tr
from .core.qt_compat import qt_exec
from .ui.gee_auth_dialog import GEEAuthDialog
from .ui.gee_temporal_dialog import GEETemporalAssetsDialog
from .ui.highres_imagery_dialog import HighResImageryDialog
from .ui.install_deps_dialog import check_and_install_dependencies
from .ui.main_window import MultiTimePIXWindow


class MultiTimePIXPlugin:
    """Main QGIS plugin class registered via classFactory."""

    MENU_NAME = "&MultiTimePIX"

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.icon_path = self._resolve_icon("multitimepix_icon.png", "icono1.png", "icon.png", "icon.svg")
        self.python_icon_path = self._resolve_icon("python.png")
        self.gee_icon_path = self._resolve_icon("gee.png")
        self.highres_icon_path = self._resolve_icon("highres.svg", "icon.png")
        self.gee_temporal_icon_path = self._resolve_icon("gee_temporal.svg", "gee.png")

        self.actions: List[QAction] = []
        self.menu: Optional[QMenu] = None
        self.toolbar: Optional[QToolBar] = None
        self.window: Optional[MultiTimePIXWindow] = None
        self.translator: Optional[QTranslator] = None
        self._install_translator()

    def _resolve_icon(self, *filenames: str) -> str:
        for fname in filenames:
            candidate = os.path.join(self.plugin_dir, "resources", fname)
            if os.path.exists(candidate):
                return candidate
        return ""

    def _install_translator(self) -> None:
        raw_locale = QgsSettings().value("locale/userLocale", "en")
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

    def _create_action(
        self, text: str, status_tip: str, icon_path: str, callback
    ) -> QAction:
        icon = QIcon(icon_path) if icon_path and os.path.exists(icon_path) else QIcon()
        action = QAction(icon, text, self.iface.mainWindow())
        action.setStatusTip(status_tip)
        action.triggered.connect(callback)
        self.actions.append(action)
        return action

    def initGui(self) -> None:
        """Create ordered MultiTimePIX menu and toolbar inside QGIS."""
        main_win = self.iface.mainWindow()
        self.menu = QMenu(tr("MultiTimePIX"), main_win)
        if self.icon_path:
            self.menu.setIcon(QIcon(self.icon_path))

        if hasattr(self.iface, "addToolBar"):
            self.toolbar = self.iface.addToolBar(tr("MultiTimePIX"))
            self.toolbar.setObjectName("MultiTimePIXToolbar")

        # 1. Install Python dependencies
        act_deps = self._create_action(
            tr("1. Install Python Dependencies..."),
            tr("Check and install Python packages required by MultiTimePIX"),
            self.python_icon_path,
            self.run_install_dependencies,
        )
        # 2. Authenticate Google Earth Engine
        act_gee_auth = self._create_action(
            tr("2. Authenticate Google Earth Engine"),
            tr("Configure Gmail/Project ID and authenticate Google Earth Engine"),
            self.gee_icon_path,
            self.run_gee_auth,
        )
        # 3. Load High-Resolution Imagery (Bing, Esri, Google)
        act_highres = self._create_action(
            tr("3. Load High-Resolution Imagery"),
            tr("Select and load Bing VirtualEarth, Esri Satellite, or Google Satellite"),
            self.highres_icon_path,
            self.run_highres_imagery,
        )
        # 4. Load GEE Temporal Imagery Asset
        act_gee_temporal = self._create_action(
            tr("4. Load GEE Temporal Imagery Asset"),
            tr("Load multi-temporal mosaic layers from a Google Earth Engine ImageCollection"),
            self.gee_temporal_icon_path,
            self.run_gee_temporal,
        )
        # 5. Multi-Panel Image & Point Viewer
        act_viewer = self._create_action(
            tr("5. Multi-Panel Image & Point Viewer"),
            tr("Open synchronized multi-panel viewer for raster imagery and point coding"),
            self.icon_path,
            self.run,
        )

        ordered_actions = [
            act_deps,
            act_gee_auth,
            act_highres,
            act_gee_temporal,
            act_viewer,
        ]

        for idx, action in enumerate(ordered_actions):
            if idx == 2 or idx == 4:
                self.menu.addSeparator()
            self.menu.addAction(action)
            if self.toolbar is not None:
                self.toolbar.addAction(action)
            else:
                self.iface.addToolBarIcon(action)

        if hasattr(self.iface, "pluginMenu"):
            self.iface.pluginMenu().addMenu(self.menu)
        elif hasattr(self.iface, "addPluginToRasterMenu"):
            for action in ordered_actions:
                self.iface.addPluginToRasterMenu(self.MENU_NAME, action)
        else:
            for action in ordered_actions:
                self.iface.addPluginToMenu(self.MENU_NAME, action)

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

        if self.toolbar is not None:
            self.iface.mainWindow().removeToolBar(self.toolbar)
            self.toolbar.deleteLater()
            self.toolbar = None

        if self.menu is not None:
            if hasattr(self.iface, "pluginMenu"):
                self.iface.pluginMenu().removeAction(self.menu.menuAction())
            elif hasattr(self.iface, "removePluginRasterMenu"):
                for action in self.actions:
                    self.iface.removePluginRasterMenu(self.MENU_NAME, action)
            else:
                for action in self.actions:
                    self.iface.removePluginMenu(self.MENU_NAME, action)
            self.menu.deleteLater()
            self.menu = None

        for action in self.actions:
            if not hasattr(self.iface, "addToolBar"):
                self.iface.removeToolBarIcon(action)
            action.deleteLater()
        self.actions.clear()

        if self.translator is not None:
            QCoreApplication.removeTranslator(self.translator)
            self.translator = None

    def run_install_dependencies(self) -> None:
        check_and_install_dependencies(
            self.iface.mainWindow(), icon_path=self.python_icon_path
        )

    def run_gee_auth(self) -> None:
        dlg = GEEAuthDialog(self.iface.mainWindow(), icon_path=self.gee_icon_path)
        qt_exec(dlg)

    def run_highres_imagery(self) -> None:
        dlg = HighResImageryDialog(
            self.iface.mainWindow(), icon_path=self.highres_icon_path
        )
        qt_exec(dlg)

    def run_gee_temporal(self) -> None:
        dlg = GEETemporalAssetsDialog(
            self.iface.mainWindow(), icon_path=self.gee_temporal_icon_path
        )
        qt_exec(dlg)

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
