# -*- coding: utf-8 -*-
"""Module 3: Load high-resolution XYZ satellite basemaps into QGIS."""

import os
from typing import Dict, List, Optional, Tuple

from qgis.core import QgsDataSourceUri, QgsProject, QgsRasterLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core.i18n import tr

HIGHRES_BASEMAPS: List[Tuple[str, str, int, int]] = [
    (
        "Bing VirtualEarth",
        "https://ecn.t3.tiles.virtualearth.net/tiles/a{q}.jpeg?g=1",
        0,
        19,
    ),
    (
        "Esri Satellite",
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        0,
        19,
    ),
    (
        "Google Satellite",
        "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        0,
        20,
    ),
]


def build_xyz_uri(url: str, zmin: int = 0, zmax: int = 19) -> str:
    """Encode an XYZ tile source URI for QGIS's 'wms' raster provider."""
    uri = QgsDataSourceUri()
    uri.setParam("type", "xyz")
    uri.setParam("url", url)
    uri.setParam("zmin", str(zmin))
    uri.setParam("zmax", str(zmax))
    return bytes(uri.encodedUri()).decode("utf-8")


def load_highres_layers(
    selected_names: List[str],
    project: Optional[QgsProject] = None,
) -> Tuple[List[QgsRasterLayer], List[str]]:
    """Create and register selected high-resolution XYZ layers in the QGIS project."""
    proj = project if project is not None else QgsProject.instance()
    catalog: Dict[str, Tuple[str, int, int]] = {
        name: (url, zmin, zmax) for name, url, zmin, zmax in HIGHRES_BASEMAPS
    }

    loaded: List[QgsRasterLayer] = []
    failed: List[str] = []
    for name in selected_names:
        if name not in catalog:
            failed.append(name)
            continue
        url, zmin, zmax = catalog[name]
        uri = build_xyz_uri(url, zmin=zmin, zmax=zmax)
        layer = QgsRasterLayer(uri, name, "wms")
        if layer.isValid():
            proj.addMapLayer(layer)
            loaded.append(layer)
        else:
            failed.append(name)

    return loaded, failed


class HighResImageryDialog(QDialog):
    """Dialog allowing the user to select and load high-resolution satellite basemaps."""

    def __init__(self, parent=None, icon_path: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Load High-Resolution Imagery"))
        if icon_path and os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(380, 230)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)

        lbl_info = QLabel(
            tr("Select the high-resolution satellite basemaps to load into QGIS:"),
            self,
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        group = QGroupBox(tr("Available sources"), self)
        group_layout = QVBoxLayout(group)

        self.checkboxes: Dict[str, QCheckBox] = {}
        for name, _url, _zmin, _zmax in HIGHRES_BASEMAPS:
            chk = QCheckBox(name, group)
            chk.setChecked(True)
            self.checkboxes[name] = chk
            group_layout.addWidget(chk)

        select_row = QHBoxLayout()
        btn_all = QPushButton(tr("Select all"), group)
        btn_all.clicked.connect(lambda: self._set_all_checked(True))
        select_row.addWidget(btn_all)

        btn_none = QPushButton(tr("Clear selection"), group)
        btn_none.clicked.connect(lambda: self._set_all_checked(False))
        select_row.addWidget(btn_none)
        select_row.addStretch(1)
        group_layout.addLayout(select_row)

        layout.addWidget(group)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton(tr("Close"), self)
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)

        self.btn_load = QPushButton(tr("Load selected"), self)
        self.btn_load.setDefault(True)
        self.btn_load.clicked.connect(self._on_load_clicked)
        btn_row.addWidget(self.btn_load)
        layout.addLayout(btn_row)

    def _set_all_checked(self, checked: bool) -> None:
        for chk in self.checkboxes.values():
            chk.setChecked(checked)

    def selected_names(self) -> List[str]:
        return [
            name for name, chk in self.checkboxes.items() if chk.isChecked()
        ]

    def _on_load_clicked(self) -> None:
        selected = self.selected_names()
        if not selected:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr("Select at least one imagery source to load."),
            )
            return

        loaded, failed = load_highres_layers(selected)
        if failed:
            QMessageBox.warning(
                self,
                tr("Partial Load"),
                tr("Loaded {0} layer(s). Failed: {1}").format(
                    len(loaded), ", ".join(failed)
                ),
            )
        else:
            QMessageBox.information(
                self,
                tr("Success"),
                tr("Loaded {0} high-resolution layer(s) into QGIS.").format(len(loaded)),
            )
            self.accept()
