# -*- coding: utf-8 -*-
"""Module 4: Load temporal mosaic layers from a Google Earth Engine ImageCollection."""

import os
import traceback
from typing import Dict, List, Optional, Tuple

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsProject, QgsRasterLayer, QgsSettings, QgsTask
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr
from .gee_auth_dialog import get_saved_gee_project
from .help_panel import HelpPanel
from .highres_imagery_dialog import build_xyz_uri

SETTING_ASSET = "multitimepix/gee_temporal_asset"
SETTING_PROP = "multitimepix/gee_temporal_prop"
SETTING_T_START = "multitimepix/gee_temporal_t_start"
SETTING_T_END = "multitimepix/gee_temporal_t_end"
SETTING_BANDS = "multitimepix/gee_temporal_bands"
SETTING_MIN = "multitimepix/gee_temporal_min"
SETTING_MAX = "multitimepix/gee_temporal_max"
SETTING_PREFIX = "multitimepix/gee_temporal_prefix"
SETTING_HELP_VISIBLE = "multitimepix/gee_temporal_help_visible"
HELP_MODULE = "gee_temporal"


def parse_rgb_bands(bands_text: str) -> List[str]:
    """Parse comma-separated band names into a clean list of 1 or 3 bands."""
    bands = [part.strip() for part in bands_text.split(",") if part.strip()]
    if len(bands) not in (1, 3):
        raise ValueError(
            tr("Enter 3 comma-separated RGB bands (e.g. swir1, nir, red) or 1 single band.")
        )
    return bands


def add_gee_tile_layers(
    layer_specs: List[Tuple[str, str]],
    group_name: Optional[str] = None,
    project: Optional[QgsProject] = None,
) -> Tuple[List[QgsRasterLayer], List[str]]:
    """Register GEE XYZ map tile URLs as raster layers in the QGIS project."""
    proj = project if project is not None else QgsProject.instance()
    target_group = None
    if group_name:
        root = proj.layerTreeRoot()
        target_group = root.findGroup(group_name)
        if target_group is None:
            target_group = root.addGroup(group_name)

    loaded: List[QgsRasterLayer] = []
    failed: List[str] = []
    for layer_name, tile_url in layer_specs:
        uri = build_xyz_uri(tile_url, zmin=0, zmax=20)
        layer = QgsRasterLayer(uri, layer_name, "wms")
        if layer.isValid():
            if target_group is not None:
                proj.addMapLayer(layer, False)
                target_group.addLayer(layer)
            else:
                proj.addMapLayer(layer)
            loaded.append(layer)
        else:
            failed.append(layer_name)

    return loaded, failed


class GEETemporalLoadTask(QgsTask):
    """Background task querying a GEE ImageCollection and fetching XYZ tile URLs per year."""

    def __init__(
        self,
        asset_id: str,
        prop_name: str,
        t_start: int,
        t_end: int,
        bands: List[str],
        vmin: float,
        vmax: float,
        prefix: str,
        project_id: str = "",
        description: str = "Loading GEE temporal mosaics",
    ):
        super().__init__(description, QgsTask.CanCancel)
        self.asset_id = asset_id
        self.prop_name = prop_name
        self.t_start = int(t_start)
        self.t_end = int(t_end)
        self.bands = list(bands)
        self.vmin = float(vmin)
        self.vmax = float(vmax)
        self.prefix = prefix.strip() or "Mosaic"
        self.project_id = project_id.strip()
        self.layer_specs: List[Tuple[str, str]] = []
        self.exception_msg: Optional[str] = None

    def run(self) -> bool:
        try:
            import ee

            if self.project_id:
                ee.Initialize(project=self.project_id)
            else:
                ee.Initialize()

            col = ee.ImageCollection(self.asset_id)
            filtered = col.filter(
                ee.Filter.gte(self.prop_name, self.t_start)
            ).filter(ee.Filter.lte(self.prop_name, self.t_end))
            raw_vals = filtered.aggregate_array(self.prop_name).getInfo() or []

            # Fallback in case the property is stored as string in Earth Engine
            if not raw_vals:
                raw_vals = col.aggregate_array(self.prop_name).getInfo() or []

            year_map: Dict[int, object] = {}
            for val in raw_vals:
                if val is None:
                    continue
                try:
                    year_int = int(float(val))
                except (TypeError, ValueError):
                    continue
                if self.t_start <= year_int <= self.t_end and year_int not in year_map:
                    year_map[year_int] = val

            if not year_map:
                raise ValueError(
                    tr(
                        "No images found in '{0}' for property '{1}' between {2} and {3}."
                    ).format(self.asset_id, self.prop_name, self.t_start, self.t_end)
                )

            sorted_years = sorted(year_map.keys())
            vis_params = {
                "bands": self.bands,
                "min": self.vmin,
                "max": self.vmax,
            }

            total = len(sorted_years)
            for idx, year_int in enumerate(sorted_years):
                if self.isCanceled():
                    return False
                orig_val = year_map[year_int]
                year_img = col.filter(ee.Filter.eq(self.prop_name, orig_val)).mosaic()
                map_id = year_img.getMapId(vis_params)
                tile_url = map_id["tile_fetcher"].url_format
                self.layer_specs.append((f"{self.prefix}_{year_int}", tile_url))
                self.setProgress(int(((idx + 1) / total) * 100))

            return True
        except Exception as exc:
            self.exception_msg = str(exc)
            QgsMessageLog.logMessage(
                f"GEE Temporal Load error: {traceback.format_exc()}",
                "MultiTimePIX",
                Qgis.Critical,
            )
            return False


class GEETemporalAssetsDialog(QDialog):
    """Dialog to configure and load multi-temporal GEE ImageCollection mosaics into QGIS."""

    def __init__(self, parent=None, icon_path: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Load GEE Temporal Imagery Asset"))
        if icon_path and os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(900, 480)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.task: Optional[GEETemporalLoadTask] = None

        settings = QgsSettings()
        default_asset = settings.value(
            SETTING_ASSET, "projects/ee-yury/assets/Maure/mosaics", type=str
        )
        default_prop = settings.value(SETTING_PROP, "Year", type=str)
        default_t_start = int(settings.value(SETTING_T_START, 1985))
        default_t_end = int(settings.value(SETTING_T_END, 2026))
        default_bands = settings.value(SETTING_BANDS, "swir1, nir, red", type=str)
        default_min = float(settings.value(SETTING_MIN, 2000.0))
        default_max = float(settings.value(SETTING_MAX, 5000.0))
        default_prefix = settings.value(SETTING_PREFIX, "Mosaic", type=str)

        outer = QVBoxLayout(self)
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        form_widget = QWidget(self.splitter)
        form_widget.setMinimumWidth(420)
        root = QVBoxLayout(form_widget)
        root.setContentsMargins(0, 0, 0, 0)

        # Collection & filter box
        col_group = QGroupBox(tr("Earth Engine ImageCollection"), self)
        col_form = QFormLayout(col_group)

        self.txt_asset = QLineEdit(default_asset, col_group)
        self.txt_asset.setPlaceholderText("projects/ee-yury/assets/Maure/mosaics")
        col_form.addRow(tr("Asset ID:"), self.txt_asset)

        self.txt_property = QLineEdit(default_prop, col_group)
        self.txt_property.setPlaceholderText("Year")
        col_form.addRow(tr("Filter property:"), self.txt_property)

        years_row = QHBoxLayout()
        self.spin_t_start = QSpinBox(col_group)
        self.spin_t_start.setRange(1900, 2100)
        self.spin_t_start.setValue(default_t_start)
        years_row.addWidget(QLabel(tr("Tstart:"), col_group))
        years_row.addWidget(self.spin_t_start, 1)

        self.spin_t_end = QSpinBox(col_group)
        self.spin_t_end.setRange(1900, 2100)
        self.spin_t_end.setValue(default_t_end)
        years_row.addWidget(QLabel(tr("Tend:"), col_group))
        years_row.addWidget(self.spin_t_end, 1)
        col_form.addRow(tr("Time range:"), years_row)

        root.addWidget(col_group)

        # Visualization box
        vis_group = QGroupBox(tr("RGB Visualization & Layer Naming"), self)
        vis_form = QFormLayout(vis_group)

        self.txt_bands = QLineEdit(default_bands, vis_group)
        self.txt_bands.setPlaceholderText("swir1, nir, red")
        vis_form.addRow(tr("RGB bands:"), self.txt_bands)

        minmax_row = QHBoxLayout()
        self.spin_min = QDoubleSpinBox(vis_group)
        self.spin_min.setRange(-1000000.0, 1000000.0)
        self.spin_min.setDecimals(2)
        self.spin_min.setValue(default_min)
        minmax_row.addWidget(QLabel(tr("Min:"), vis_group))
        minmax_row.addWidget(self.spin_min, 1)

        self.spin_max = QDoubleSpinBox(vis_group)
        self.spin_max.setRange(-1000000.0, 1000000.0)
        self.spin_max.setDecimals(2)
        self.spin_max.setValue(default_max)
        minmax_row.addWidget(QLabel(tr("Max:"), vis_group))
        minmax_row.addWidget(self.spin_max, 1)
        vis_form.addRow(tr("Stretch:"), minmax_row)

        self.txt_prefix = QLineEdit(default_prefix, vis_group)
        self.txt_prefix.setPlaceholderText("Mosaic")
        vis_form.addRow(tr("Layer prefix:"), self.txt_prefix)

        self.chk_group = QCheckBox(
            tr("Group loaded mosaics in QGIS Layer Tree"), vis_group
        )
        self.chk_group.setChecked(True)
        vis_form.addRow(self.chk_group)

        root.addWidget(vis_group)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.hide()
        root.addWidget(self.progress)

        self.lbl_status = QLabel("", self)
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        root.addStretch(1)

        # Right-side contextual help panel
        self.help_panel = HelpPanel(HELP_MODULE, self.splitter)
        self.splitter.addWidget(form_widget)
        self.splitter.addWidget(self.help_panel)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes([520, 360])
        outer.addWidget(self.splitter, 1)

        btn_row = QHBoxLayout()
        self.btn_help = QPushButton(tr("Help"), self)
        self.btn_help.setCheckable(True)
        self.btn_help.setToolTip(tr("Show or hide the help panel"))
        self.btn_help.toggled.connect(self._set_help_visible)
        btn_row.addWidget(self.btn_help)
        btn_row.addStretch(1)
        self.btn_close = QPushButton(tr("Close"), self)
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)

        self.btn_load = QPushButton(tr("Load Mosaics into QGIS"), self)
        self.btn_load.setDefault(True)
        self.btn_load.clicked.connect(self.start_loading)
        btn_row.addWidget(self.btn_load)
        outer.addLayout(btn_row)

        # Every widget referenced by the help topics exists from here on
        self._register_help_topics()

        help_visible = settings.value(SETTING_HELP_VISIBLE, True, type=bool)
        self.btn_help.setChecked(bool(help_visible))
        self._set_help_visible(bool(help_visible))

    def _register_help_topics(self) -> None:
        """Link each form widget to its help topic (help/<lang>/gee_temporal/*.html)."""
        topics = [
            (self.txt_asset, "asset"),
            (self.txt_property, "property"),
            (self.spin_t_start, "time_range"),
            (self.spin_t_end, "time_range"),
            (self.txt_bands, "bands"),
            (self.spin_min, "stretch"),
            (self.spin_max, "stretch"),
            (self.txt_prefix, "prefix"),
            (self.chk_group, "group"),
            (self.btn_load, "loading"),
        ]
        for widget, topic in topics:
            self.help_panel.register_widget(widget, topic)

    def _set_help_visible(self, visible: bool) -> None:
        self.help_panel.setVisible(visible)
        QgsSettings().setValue(SETTING_HELP_VISIBLE, bool(visible))

    def start_loading(self) -> None:
        try:
            import ee  # noqa: F401
        except ImportError:
            QMessageBox.critical(
                self,
                tr("Error"),
                tr(
                    "Module 'earthengine-api' was not found. Install Python dependencies first."
                ),
            )
            return

        asset_id = self.txt_asset.text().strip()
        prop_name = self.txt_property.text().strip()
        t_start = self.spin_t_start.value()
        t_end = self.spin_t_end.value()
        vmin = self.spin_min.value()
        vmax = self.spin_max.value()
        prefix = self.txt_prefix.text().strip() or "Mosaic"
        project_id = get_saved_gee_project()

        if not asset_id:
            QMessageBox.warning(
                self, tr("Attention"), tr("Please enter a valid Earth Engine Asset ID.")
            )
            return
        if not prop_name:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr("Please enter a filter property name (e.g. Year)."),
            )
            return
        if t_start > t_end:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr("Tstart must be less than or equal to Tend."),
            )
            return
        if vmin >= vmax:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr("Min value must be strictly less than Max value."),
            )
            return

        try:
            bands = parse_rgb_bands(self.txt_bands.text())
        except ValueError as exc:
            QMessageBox.warning(self, tr("Attention"), str(exc))
            return

        self._save_form_settings(
            asset_id, prop_name, t_start, t_end, ", ".join(bands), vmin, vmax, prefix
        )

        self.task = GEETemporalLoadTask(
            asset_id=asset_id,
            prop_name=prop_name,
            t_start=t_start,
            t_end=t_end,
            bands=bands,
            vmin=vmin,
            vmax=vmax,
            prefix=prefix,
            project_id=project_id,
            description=tr("Loading GEE temporal mosaics"),
        )
        self.task.progressChanged.connect(self._on_progress_changed)
        self.task.taskCompleted.connect(self._on_task_completed)
        self.task.taskTerminated.connect(self._on_task_failed)

        self._set_busy(True)
        self.lbl_status.setText(tr("Querying Earth Engine ImageCollection..."))
        QgsApplication.taskManager().addTask(self.task)

    def _save_form_settings(
        self,
        asset_id: str,
        prop_name: str,
        t_start: int,
        t_end: int,
        bands_str: str,
        vmin: float,
        vmax: float,
        prefix: str,
    ) -> None:
        settings = QgsSettings()
        settings.setValue(SETTING_ASSET, asset_id)
        settings.setValue(SETTING_PROP, prop_name)
        settings.setValue(SETTING_T_START, t_start)
        settings.setValue(SETTING_T_END, t_end)
        settings.setValue(SETTING_BANDS, bands_str)
        settings.setValue(SETTING_MIN, vmin)
        settings.setValue(SETTING_MAX, vmax)
        settings.setValue(SETTING_PREFIX, prefix)

    def _set_busy(self, busy: bool) -> None:
        self.btn_load.setEnabled(not busy)
        self.txt_asset.setEnabled(not busy)
        self.txt_property.setEnabled(not busy)
        self.spin_t_start.setEnabled(not busy)
        self.spin_t_end.setEnabled(not busy)
        self.txt_bands.setEnabled(not busy)
        self.spin_min.setEnabled(not busy)
        self.spin_max.setEnabled(not busy)
        self.txt_prefix.setEnabled(not busy)
        self.chk_group.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    def _on_progress_changed(self, progress: float) -> None:
        self.progress.setValue(int(progress))

    def _on_task_completed(self) -> None:
        self._set_busy(False)
        specs = self.task.layer_specs if self.task else []
        group_name = (
            f"GEE: {self.txt_prefix.text().strip() or 'Mosaic'}"
            if self.chk_group.isChecked()
            else None
        )
        loaded, failed = add_gee_tile_layers(specs, group_name=group_name)
        self.lbl_status.setText(
            tr("Loaded {0} mosaic layer(s) into QGIS.").format(len(loaded))
        )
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
                tr("Loaded {0} GEE mosaic layer(s) into QGIS.").format(len(loaded)),
            )

    def _on_task_failed(self) -> None:
        self._set_busy(False)
        msg = (
            self.task.exception_msg
            if self.task and getattr(self.task, "exception_msg", None)
            else tr("Operation canceled or failed.")
        )
        self.lbl_status.setText(msg)
        QMessageBox.critical(
            self,
            tr("Error Loading GEE Asset"),
            tr("Could not load GEE temporal mosaics:\n\n{0}").format(msg),
        )

    def reject(self) -> None:
        if self.task is not None:
            try:
                self.task.cancel()
            except Exception:
                pass
        super().reject()
