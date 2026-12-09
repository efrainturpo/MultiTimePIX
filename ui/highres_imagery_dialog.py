# -*- coding: utf-8 -*-
"""Module 3: Load high-resolution XYZ satellite basemaps into QGIS.

Built-in sources (Bing, Esri, Google) are third-party tile services. Each one is
loaded with its attribution and a link to the provider's terms of use, and the
dialog shows a usage notice. Users can also register their own XYZ tile URLs,
which are persisted in QgsSettings.
"""

import json
import os
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

from qgis.core import (
    QgsDataSourceUri,
    QgsProject,
    QgsRasterLayer,
    QgsSettings,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr


class BasemapSource(NamedTuple):
    """A selectable XYZ tile source."""

    name: str
    url: str
    zmin: int
    zmax: int
    attribution: str = ""
    terms_url: str = ""
    custom: bool = False


HIGHRES_BASEMAPS: List[BasemapSource] = [
    BasemapSource(
        "Bing VirtualEarth",
        "https://ecn.t3.tiles.virtualearth.net/tiles/a{q}.jpeg?g=1",
        0,
        19,
        "Imagery © Microsoft Corporation",
        "https://www.microsoft.com/licensing/terms/en-US/productoffering/BingMaps/allprograms",
    ),
    BasemapSource(
        "Esri Satellite",
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        0,
        19,
        "Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
        "https://www.arcgis.com/home/item.html?id=10df2279f9684e4a9f6a7f08febac2a9",
    ),
    BasemapSource(
        "Google Satellite",
        "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        0,
        20,
        "Imagery © Google",
        "https://cloud.google.com/maps-platform/terms",
    ),
]

SETTINGS_KEY_CUSTOM = "MultiTimePIX/highres/custom_sources"

_TILE_PLACEHOLDERS_XYZ = ("{x}", "{y}", "{z}")
_TILE_PLACEHOLDER_QUADKEY = "{q}"


# ---------------------------------------------------------------------------
# Pure helpers (no widgets), testable without a dialog
# ---------------------------------------------------------------------------
def validate_xyz_url(url: str) -> Optional[str]:
    """Return None if *url* is a usable XYZ template, otherwise an error message."""
    url = (url or "").strip()
    if not url:
        return tr("The URL is empty.")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        return tr("The URL must start with http:// or https://")
    has_xyz = all(ph in url for ph in _TILE_PLACEHOLDERS_XYZ)
    has_quadkey = _TILE_PLACEHOLDER_QUADKEY in url
    if not (has_xyz or has_quadkey):
        return tr(
            "The URL must contain the {x}, {y} and {z} placeholders (or {q} for quadkeys)."
        )
    return None


def build_xyz_uri(url: str, zmin: int = 0, zmax: int = 19) -> str:
    """Encode an XYZ tile source URI for QGIS's 'wms' raster provider."""
    uri = QgsDataSourceUri()
    uri.setParam("type", "xyz")
    uri.setParam("url", url)
    uri.setParam("zmin", str(zmin))
    uri.setParam("zmax", str(zmax))
    return bytes(uri.encodedUri()).decode("utf-8")


def load_custom_sources(settings: Optional[QgsSettings] = None) -> List[BasemapSource]:
    """Read user-defined XYZ sources stored in QgsSettings."""
    settings = settings if settings is not None else QgsSettings()
    raw = settings.value(SETTINGS_KEY_CUSTOM, "", type=str) or ""
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return []

    sources: List[BasemapSource] = []
    for item in items if isinstance(items, list) else []:
        try:
            name = str(item["name"]).strip()
            url = str(item["url"]).strip()
            zmin = int(item.get("zmin", 0))
            zmax = int(item.get("zmax", 19))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if name and validate_xyz_url(url) is None:
            sources.append(
                BasemapSource(
                    name, url, zmin, zmax, str(item.get("attribution", "")), "", True
                )
            )
    return sources


def save_custom_sources(
    sources: List[BasemapSource], settings: Optional[QgsSettings] = None
) -> None:
    """Persist the custom entries of *sources* in QgsSettings."""
    settings = settings if settings is not None else QgsSettings()
    payload = [
        {
            "name": s.name,
            "url": s.url,
            "zmin": s.zmin,
            "zmax": s.zmax,
            "attribution": s.attribution,
        }
        for s in sources
        if s.custom
    ]
    settings.setValue(SETTINGS_KEY_CUSTOM, json.dumps(payload))


def available_sources(settings: Optional[QgsSettings] = None) -> List[BasemapSource]:
    """Built-in sources followed by user-defined ones (custom names never shadow built-ins)."""
    builtin_names = {s.name for s in HIGHRES_BASEMAPS}
    custom = [s for s in load_custom_sources(settings) if s.name not in builtin_names]
    return list(HIGHRES_BASEMAPS) + custom


def apply_attribution(layer: QgsRasterLayer, source: BasemapSource) -> None:
    """Store attribution and terms-of-use link in the layer metadata and properties.

    The text appears in Layer Properties > Metadata (Access > Rights) and in the
    layer's attribution property, which QGIS Server and some exports reuse.
    """
    if not source.attribution and not source.terms_url:
        return

    metadata = layer.metadata()
    rights = []
    if source.attribution:
        rights.append(source.attribution)
    if source.terms_url:
        rights.append(tr("Terms of use: {0}").format(source.terms_url))
    metadata.setRights(rights)
    layer.setMetadata(metadata)

    if not source.attribution:
        return
    server_props_getter = getattr(layer, "serverProperties", None)
    server_props = server_props_getter() if callable(server_props_getter) else None
    if server_props is not None and hasattr(server_props, "setAttribution"):
        # QGIS >= 3.38: attribution moved to QgsMapLayerServerProperties
        server_props.setAttribution(source.attribution)
        if source.terms_url and hasattr(server_props, "setAttributionUrl"):
            server_props.setAttributionUrl(source.terms_url)
    elif hasattr(layer, "setAttribution"):
        layer.setAttribution(source.attribution)
        if source.terms_url and hasattr(layer, "setAttributionUrl"):
            layer.setAttributionUrl(source.terms_url)


def load_highres_layers(
    selected_names: List[str],
    project: Optional[QgsProject] = None,
    sources: Optional[List[BasemapSource]] = None,
) -> Tuple[List[QgsRasterLayer], List[str]]:
    """Create and register selected high-resolution XYZ layers in the QGIS project."""
    proj = project if project is not None else QgsProject.instance()
    catalog: Dict[str, BasemapSource] = {
        s.name: s for s in (sources if sources is not None else available_sources())
    }

    loaded: List[QgsRasterLayer] = []
    failed: List[str] = []
    for name in selected_names:
        source = catalog.get(name)
        if source is None:
            failed.append(name)
            continue
        uri = build_xyz_uri(source.url, zmin=source.zmin, zmax=source.zmax)
        layer = QgsRasterLayer(uri, name, "wms")
        if layer.isValid():
            apply_attribution(layer, source)
            proj.addMapLayer(layer)
            loaded.append(layer)
        else:
            failed.append(name)

    return loaded, failed


# ---------------------------------------------------------------------------
# Dialog
# ---------------------------------------------------------------------------
class HighResImageryDialog(QDialog):
    """Dialog allowing the user to select and load high-resolution satellite basemaps."""

    def __init__(self, parent=None, icon_path: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Load High-Resolution Imagery"))
        if icon_path and os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(480, 460)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self.sources: List[BasemapSource] = available_sources()
        self.checkboxes: Dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)

        lbl_info = QLabel(
            tr("Select the high-resolution satellite basemaps to load into QGIS:"),
            self,
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        # --- Source list -------------------------------------------------
        group = QGroupBox(tr("Available sources"), self)
        group_layout = QVBoxLayout(group)
        self.sources_container = QWidget(group)
        self.sources_layout = QVBoxLayout(self.sources_container)
        self.sources_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.addWidget(self.sources_container)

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
        self._rebuild_source_list()

        # --- Custom XYZ source ------------------------------------------
        custom_group = QGroupBox(tr("Add custom XYZ source"), self)
        custom_layout = QVBoxLayout(custom_group)

        self.txt_custom_name = QLineEdit(custom_group)
        self.txt_custom_name.setPlaceholderText(tr("Name (e.g. My orthophoto)"))
        custom_layout.addWidget(self.txt_custom_name)

        self.txt_custom_url = QLineEdit(custom_group)
        self.txt_custom_url.setPlaceholderText(
            "https://example.com/tiles/{z}/{x}/{y}.png"
        )
        custom_layout.addWidget(self.txt_custom_url)

        zoom_row = QHBoxLayout()
        zoom_row.addWidget(QLabel(tr("Max zoom"), custom_group))
        self.spin_custom_zmax = QSpinBox(custom_group)
        self.spin_custom_zmax.setRange(1, 23)
        self.spin_custom_zmax.setValue(19)
        zoom_row.addWidget(self.spin_custom_zmax)
        zoom_row.addStretch(1)
        self.btn_add_custom = QPushButton(tr("Add source"), custom_group)
        self.btn_add_custom.clicked.connect(self._on_add_custom_clicked)
        zoom_row.addWidget(self.btn_add_custom)
        custom_layout.addLayout(zoom_row)
        layout.addWidget(custom_group)

        # --- Terms-of-use notice ----------------------------------------
        self.lbl_notice = QLabel(
            tr(
                "<b>Notice:</b> third-party basemaps (Bing, Esri, Google) are subject "
                "to each provider's terms of use. MultiTimePIX only adds the tile URL "
                "to QGIS; you are responsible for using these services in compliance "
                "with their terms. Use the links next to each source to review them."
            ),
            self,
        )
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setTextFormat(Qt.RichText)
        self.lbl_notice.setStyleSheet(
            "QLabel { background: #fff8e1; color: #3e2f00; border: 1px solid #f0c36d; "
            "border-radius: 3px; padding: 6px; }"
        )
        layout.addWidget(self.lbl_notice)

        # --- Buttons ----------------------------------------------------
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

    # ------------------------------------------------------------------
    def _rebuild_source_list(self) -> None:
        previous = {name: chk.isChecked() for name, chk in self.checkboxes.items()}
        while self.sources_layout.count():
            item = self.sources_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.checkboxes = {}

        for source in self.sources:
            row = QWidget(self.sources_container)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)

            chk = QCheckBox(source.name, row)
            chk.setChecked(previous.get(source.name, True))
            chk.setToolTip(source.url)
            self.checkboxes[source.name] = chk
            row_layout.addWidget(chk)
            row_layout.addStretch(1)

            if source.terms_url:
                lbl_terms = QLabel(
                    '<a href="{0}">{1}</a>'.format(source.terms_url, tr("Terms of use")),
                    row,
                )
                lbl_terms.setTextFormat(Qt.RichText)
                lbl_terms.setOpenExternalLinks(True)
                row_layout.addWidget(lbl_terms)

            if source.custom:
                btn_remove = QPushButton(tr("Remove"), row)
                btn_remove.setToolTip(tr("Remove this custom source"))
                btn_remove.clicked.connect(
                    lambda _checked=False, n=source.name: self.remove_custom_source(n)
                )
                row_layout.addWidget(btn_remove)

            self.sources_layout.addWidget(row)

    def _set_all_checked(self, checked: bool) -> None:
        for chk in self.checkboxes.values():
            chk.setChecked(checked)

    def selected_names(self) -> List[str]:
        return [name for name, chk in self.checkboxes.items() if chk.isChecked()]

    def add_custom_source(self, name: str, url: str, zmax: int = 19) -> Optional[str]:
        """Validate, persist and list a custom source. Returns an error message or None."""
        name = (name or "").strip()
        url = (url or "").strip()
        if not name:
            return tr("Enter a name for the source.")
        if any(s.name == name for s in self.sources):
            return tr("A source named '{0}' already exists.").format(name)
        error = validate_xyz_url(url)
        if error:
            return error

        self.sources.append(BasemapSource(name, url, 0, int(zmax), "", "", True))
        save_custom_sources(self.sources)
        self._rebuild_source_list()
        return None

    def remove_custom_source(self, name: str) -> None:
        self.sources = [s for s in self.sources if not (s.custom and s.name == name)]
        save_custom_sources(self.sources)
        self._rebuild_source_list()

    def _on_add_custom_clicked(self) -> None:
        error = self.add_custom_source(
            self.txt_custom_name.text(),
            self.txt_custom_url.text(),
            self.spin_custom_zmax.value(),
        )
        if error:
            QMessageBox.warning(self, tr("Attention"), error)
            return
        self.txt_custom_name.clear()
        self.txt_custom_url.clear()

    def _on_load_clicked(self) -> None:
        selected = self.selected_names()
        if not selected:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr("Select at least one imagery source to load."),
            )
            return

        loaded, failed = load_highres_layers(selected, sources=self.sources)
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
