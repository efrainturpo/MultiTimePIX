# -*- coding: utf-8 -*-
"""Main multi-panel visualization window for MultiTimePIX."""

from typing import List, Optional, Set

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QIcon, QKeySequence
from qgis.PyQt.QtWidgets import (
    QAction,
    QActionGroup,
    QComboBox,
    QGridLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSplitter,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.grid_utils import GRID_PRESETS, compute_auto_grid
from ..core.i18n import tr
from ..core.layer_utils import (
    extract_feature_point,
    find_nearest_point_feature,
    get_overlay_vector_layers,
    get_point_layers,
    get_raster_layers,
    transform_extent,
)
from .attribute_editor import FieldEditorWidget
from .legend_panel import LegendPanelWidget
from .map_panel import MapPanelWidget
from .point_browser import PointBrowserWidget


class MultiTimePIXWindow(QMainWindow):
    """Resizable multi-panel QGIS viewer for synchronized raster and point inspection."""

    windowClosed = pyqtSignal()

    def __init__(self, iface, icon_path: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._panels: List[MapPanelWidget] = []
        self._rows = 2
        self._cols = 2
        self._is_syncing = False
        self._suppress_layout_signal = False
        self._current_tool = "pan"
        self._overlay_layer_ids: Set[str] = set()
        self._active_point_map: Optional[QgsPointXY] = None
        self._pending_hover_point: Optional[QgsPointXY] = None
        self._closed = False

        self.setWindowTitle(tr("MultiTimePIX — Multi-Panel Image & Point Viewer"))
        self.setWindowFlags(
            Qt.Window
            | Qt.WindowMinimizeButtonHint
            | Qt.WindowMaximizeButtonHint
            | Qt.WindowCloseButtonHint
        )
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1460, 840)

        # Debounce timer for live hover pixel readout
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(55)
        self._hover_timer.timeout.connect(self._process_pending_hover_sample)

        # Debounce timer for project layer changes
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(120)
        self._refresh_timer.timeout.connect(self.refresh_project_layers)

        self._build_toolbar()
        self._build_central_ui()
        self._build_status_bar()
        self._connect_project_signals()

        self._initialize_workspace()

    def _build_toolbar(self) -> None:
        toolbar = QToolBar(tr("MultiTimePIX Tools"), self)
        toolbar.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, toolbar)

        # Map navigation tools
        tool_group = QActionGroup(self)
        tool_group.setExclusive(True)

        self.act_pan = QAction(tr("Pan"), self)
        self.act_pan.setCheckable(True)
        self.act_pan.setChecked(True)
        self.act_pan.setToolTip(tr("Pan view across all synchronized panels (1)"))
        self.act_pan.setShortcut(QKeySequence("1"))
        self.act_pan.triggered.connect(self._select_tool_pan)
        tool_group.addAction(self.act_pan)
        toolbar.addAction(self.act_pan)

        self.act_zoom_in = QAction(tr("Zoom In"), self)
        self.act_zoom_in.setCheckable(True)
        self.act_zoom_in.setToolTip(tr("Zoom in (2)"))
        self.act_zoom_in.setShortcut(QKeySequence("2"))
        self.act_zoom_in.triggered.connect(self._select_tool_zoom_in)
        tool_group.addAction(self.act_zoom_in)
        toolbar.addAction(self.act_zoom_in)

        self.act_zoom_out = QAction(tr("Zoom Out"), self)
        self.act_zoom_out.setCheckable(True)
        self.act_zoom_out.setToolTip(tr("Zoom out (3)"))
        self.act_zoom_out.setShortcut(QKeySequence("3"))
        self.act_zoom_out.triggered.connect(self._select_tool_zoom_out)
        tool_group.addAction(self.act_zoom_out)
        toolbar.addAction(self.act_zoom_out)

        self.act_inspect = QAction(tr("Inspect"), self)
        self.act_inspect.setCheckable(True)
        self.act_inspect.setToolTip(
            tr("Click a panel to sample pixels across all panels and select nearby points (4)")
        )
        self.act_inspect.setShortcut(QKeySequence("4"))
        self.act_inspect.triggered.connect(self._select_tool_inspect)
        tool_group.addAction(self.act_inspect)
        toolbar.addAction(self.act_inspect)

        toolbar.addSeparator()

        # Sync & extent actions
        self.act_sync_views = QAction(tr("Sync View"), self)
        self.act_sync_views.setCheckable(True)
        self.act_sync_views.setChecked(True)
        self.act_sync_views.setToolTip(tr("Synchronize map extent and zoom across all panels"))
        toolbar.addAction(self.act_sync_views)

        self.act_sync_cursor = QAction(tr("Sync Cursor"), self)
        self.act_sync_cursor.setCheckable(True)
        self.act_sync_cursor.setChecked(True)
        self.act_sync_cursor.setToolTip(tr("Show synchronized crosshair across all panels"))
        self.act_sync_cursor.toggled.connect(self._on_sync_cursor_toggled)
        toolbar.addAction(self.act_sync_cursor)

        self.act_live_pixel = QAction(tr("Live Pixel"), self)
        self.act_live_pixel.setCheckable(True)
        self.act_live_pixel.setChecked(True)
        self.act_live_pixel.setToolTip(
            tr("Update band values while moving cursor over local rasters")
        )
        toolbar.addAction(self.act_live_pixel)

        toolbar.addSeparator()

        self.act_full_extent = QAction(tr("Full Extent"), self)
        self.act_full_extent.setToolTip(tr("Zoom to combined extent of active layers"))
        self.act_full_extent.triggered.connect(self.zoom_to_full_extent)
        toolbar.addAction(self.act_full_extent)

        self.act_pull_qgis = QAction(tr("From QGIS"), self)
        self.act_pull_qgis.setToolTip(tr("Copy current extent from main QGIS map canvas"))
        self.act_pull_qgis.triggered.connect(self.pull_extent_from_qgis)
        toolbar.addAction(self.act_pull_qgis)

        self.act_push_qgis = QAction(tr("To QGIS"), self)
        self.act_push_qgis.setToolTip(tr("Apply current panel extent to main QGIS map canvas"))
        self.act_push_qgis.triggered.connect(self.push_extent_to_qgis)
        toolbar.addAction(self.act_push_qgis)

        toolbar.addSeparator()

        # Grid controls
        toolbar.addWidget(QLabel(f" {tr('Grid:')} ", self))
        self.layout_combo = QComboBox(self)
        self.layout_combo.addItem(tr("Auto"), "auto")
        for preset_key in GRID_PRESETS:
            self.layout_combo.addItem(preset_key, preset_key)
        self.layout_combo.addItem(tr("Custom"), "custom")
        self.layout_combo.currentIndexChanged.connect(self._on_layout_combo_changed)
        toolbar.addWidget(self.layout_combo)

        btn_add_panel = QPushButton(tr("+ Panel"), self)
        btn_add_panel.setToolTip(tr("Add a new panel to the grid"))
        btn_add_panel.clicked.connect(self.add_panel)
        toolbar.addWidget(btn_add_panel)

        btn_auto_assign = QPushButton(tr("Auto-assign images"), self)
        btn_auto_assign.setToolTip(
            tr("Resize grid and automatically assign loaded QGIS raster layers")
        )
        btn_auto_assign.clicked.connect(self.auto_assign_rasters)
        toolbar.addWidget(btn_auto_assign)

        # Optional vector overlays button with checkable menu
        self.btn_overlays = QToolButton(self)
        self.btn_overlays.setText(tr("Vector Overlays"))
        self.btn_overlays.setToolTip(
            tr("Overlay line or polygon layers loaded in QGIS on all panels")
        )
        self.btn_overlays.setPopupMode(QToolButton.InstantPopup)
        self._overlay_menu = QMenu(self.btn_overlays)
        self.btn_overlays.setMenu(self._overlay_menu)
        toolbar.addWidget(self.btn_overlays)

        self.act_refresh = QAction(tr("Refresh Layers"), self)
        self.act_refresh.setToolTip(tr("Reload layer lists from the QGIS project"))
        self.act_refresh.triggered.connect(self.refresh_project_layers)
        toolbar.addAction(self.act_refresh)

        toolbar.addSeparator()

        self.act_toggle_right_panel = QAction(tr("Editor Panel"), self)
        self.act_toggle_right_panel.setCheckable(True)
        self.act_toggle_right_panel.setChecked(True)
        self.act_toggle_right_panel.setToolTip(
            tr("Show or hide the side panel for points, field editor, and legend")
        )
        self.act_toggle_right_panel.toggled.connect(self._toggle_right_panel)
        toolbar.addAction(self.act_toggle_right_panel)

    def _build_central_ui(self) -> None:
        self._main_splitter = QSplitter(Qt.Horizontal, self)
        self.setCentralWidget(self._main_splitter)

        self._grid_container = QWidget(self._main_splitter)
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setContentsMargins(6, 6, 6, 6)
        self._grid_layout.setSpacing(6)
        self._main_splitter.addWidget(self._grid_container)

        # Single unified right-hand vertical panel:
        # 1) Compact consecutive point navigator at top
        # 2) Field Editor (priority vertical space) + compact Legend below
        self._right_panel = QWidget(self._main_splitter)
        self._right_panel.setMinimumWidth(300)
        right_layout = QVBoxLayout(self._right_panel)
        right_layout.setContentsMargins(4, 6, 6, 6)
        right_layout.setSpacing(6)

        self.point_browser = PointBrowserWidget(self._right_panel)
        self.point_browser.pointLayerChanged.connect(self._on_point_layer_changed)
        self.point_browser.showPointsChanged.connect(self._on_show_points_changed)
        self.point_browser.featureSelected.connect(self._on_browser_feature_selected)
        right_layout.addWidget(self.point_browser, 0)

        self._editor_legend_splitter = QSplitter(Qt.Vertical, self._right_panel)

        self.field_editor = FieldEditorWidget(self._editor_legend_splitter)
        self.field_editor.featureSaved.connect(self._on_feature_saved)
        self._editor_legend_splitter.addWidget(self.field_editor)

        self.legend_panel = LegendPanelWidget(self._editor_legend_splitter)
        self.legend_panel.legendChanged.connect(self._on_legend_changed)
        self.legend_panel.classActivated.connect(self._on_legend_class_activated)
        self._editor_legend_splitter.addWidget(self.legend_panel)

        self.field_editor.set_legend_entries(self.legend_panel.entries())

        # The navigation/ID field is never modified by class propagation
        self.point_browser.display_field_combo.currentIndexChanged.connect(
            self._sync_protected_fields
        )
        self._sync_protected_fields()

        self._editor_legend_splitter.setStretchFactor(0, 4)
        self._editor_legend_splitter.setStretchFactor(1, 1)
        self._editor_legend_splitter.setSizes([470, 180])
        right_layout.addWidget(self._editor_legend_splitter, 1)

        self._main_splitter.addWidget(self._right_panel)
        self._main_splitter.setStretchFactor(0, 4)
        self._main_splitter.setStretchFactor(1, 1)
        self._main_splitter.setSizes([1080, 360])

    def _build_status_bar(self) -> None:
        status = self.statusBar()
        self._lbl_crs = QLabel("CRS: —", self)
        self._lbl_coords = QLabel("X: — | Y: —", self)
        self._lbl_scale = QLabel(tr("Scale: —"), self)
        status.addPermanentWidget(self._lbl_crs)
        status.addPermanentWidget(self._lbl_coords)
        status.addPermanentWidget(self._lbl_scale)
        status.showMessage(tr("Ready. Load raster and point layers in QGIS to compare."), 5000)

    def _connect_project_signals(self) -> None:
        proj = QgsProject.instance()
        proj.layersAdded.connect(self._schedule_refresh)
        proj.layersRemoved.connect(self._schedule_refresh)
        proj.cleared.connect(self._schedule_refresh)

    def _disconnect_project_signals(self) -> None:
        proj = QgsProject.instance()
        for sig in (proj.layersAdded, proj.layersRemoved, proj.cleared):
            try:
                sig.disconnect(self._schedule_refresh)
            except Exception:
                pass

    def _schedule_refresh(self, *_args) -> None:
        if not self._closed:
            self._refresh_timer.start()

    def _initialize_workspace(self) -> None:
        rasters = get_raster_layers()
        if rasters:
            rows, cols = compute_auto_grid(max(2, len(rasters)))
            self.set_grid_dimensions(rows, cols)
            self._select_layout_combo_preset(rows, cols)
        else:
            self.set_grid_dimensions(2, 2)
            self._select_layout_combo_preset(2, 2)

        self.refresh_project_layers()

        # Auto-assign loaded rasters on first open
        for idx, panel in enumerate(self._panels):
            if idx < len(rasters):
                panel.set_selected_raster_id(rasters[idx].id())

        self._update_all_panel_layers()

        # Sync initial extent from QGIS main canvas or combined layer extent
        qgis_canvas = self.iface.mapCanvas() if self.iface is not None else None
        if qgis_canvas is not None and not qgis_canvas.extent().isEmpty():
            initial_extent = transform_extent(
                qgis_canvas.extent(),
                qgis_canvas.mapSettings().destinationCrs(),
                self._target_crs(),
            )
            self._apply_extent_to_all_panels(initial_extent)
        else:
            self.zoom_to_full_extent()

    def _target_crs(self) -> QgsCoordinateReferenceSystem:
        proj_crs = QgsProject.instance().crs()
        if proj_crs.isValid():
            return proj_crs
        if self.iface is not None and self.iface.mapCanvas() is not None:
            canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
            if canvas_crs.isValid():
                return canvas_crs
        for raster in get_raster_layers():
            if raster.crs().isValid():
                return raster.crs()
        return QgsCoordinateReferenceSystem("EPSG:4326")

    def _create_panel(
        self, target_crs: QgsCoordinateReferenceSystem, rasters: List[QgsRasterLayer]
    ) -> MapPanelWidget:
        panel = MapPanelWidget(len(self._panels) + 1, self._grid_container)
        panel.set_destination_crs(target_crs)
        panel.populate_rasters(rasters)
        panel.set_map_tool(self._current_tool)
        panel.extentSyncRequested.connect(self._on_panel_extent_sync)
        panel.rasterChanged.connect(self._on_panel_raster_changed)
        panel.cursorMoved.connect(self._on_panel_cursor_moved)
        panel.cursorLeft.connect(self._on_panel_cursor_left)
        panel.pointInspected.connect(self._on_panel_point_inspected)
        panel.closeRequested.connect(self.remove_panel)
        panel.zoomToRasterRequested.connect(self._on_panel_zoom_to_raster)
        return panel

    def _relayout_grid(self, rows: int, cols: int) -> None:
        self._rows = rows
        self._cols = cols

        while self._grid_layout.count():
            self._grid_layout.takeAt(0)

        for r in range(6):
            self._grid_layout.setRowStretch(r, 1 if r < rows else 0)
        for c in range(6):
            self._grid_layout.setColumnStretch(c, 1 if c < cols else 0)

        for idx, panel in enumerate(self._panels):
            panel.set_panel_index(idx + 1)
            panel.set_removable(len(self._panels) > 1)
            self._grid_layout.addWidget(panel, idx // cols, idx % cols)

    def set_grid_dimensions(self, rows: int, cols: int) -> None:
        """Resize the panel grid to rows x cols while preserving existing panel assignments."""
        rows = max(1, min(rows, 4))
        cols = max(1, min(cols, 4))
        target_count = rows * cols

        ref_extent = self._panels[0].canvas.extent() if self._panels else QgsRectangle()
        target_crs = self._target_crs()
        rasters = get_raster_layers()

        while len(self._panels) < target_count:
            self._panels.append(self._create_panel(target_crs, rasters))

        while len(self._panels) > target_count:
            panel = self._panels.pop()
            self._grid_layout.removeWidget(panel)
            panel.cleanup()
            panel.deleteLater()

        self._relayout_grid(rows, cols)
        self._update_all_panel_layers()
        if not ref_extent.isEmpty():
            self._apply_extent_to_all_panels(ref_extent)
        if self._active_point_map is not None:
            for panel in self._panels:
                panel.set_active_point_marker(self._active_point_map)

    def add_panel(self) -> None:
        if len(self._panels) >= 16:
            return
        ref_extent = self._panels[0].canvas.extent() if self._panels else QgsRectangle()
        panel = self._create_panel(self._target_crs(), get_raster_layers())
        self._panels.append(panel)

        rows, cols = compute_auto_grid(len(self._panels), max_panels=16)
        self._relayout_grid(rows, cols)
        self._update_all_panel_layers()
        if not ref_extent.isEmpty():
            panel.set_extent_silently(ref_extent)
        if self._active_point_map is not None:
            panel.set_active_point_marker(self._active_point_map)
        self._select_layout_combo_preset(rows, cols)

    def remove_panel(self, panel: MapPanelWidget) -> None:
        if len(self._panels) <= 1 or panel not in self._panels:
            return
        self._panels.remove(panel)
        self._grid_layout.removeWidget(panel)
        panel.cleanup()
        panel.deleteLater()

        rows, cols = compute_auto_grid(len(self._panels), max_panels=16)
        self._relayout_grid(rows, cols)
        self._select_layout_combo_preset(rows, cols)

    def auto_assign_rasters(self) -> None:
        rasters = get_raster_layers()
        if not rasters:
            self.statusBar().showMessage(
                tr("No raster layers loaded in the QGIS project."), 4000
            )
            return

        rows, cols = compute_auto_grid(len(rasters), max_panels=12)
        self.set_grid_dimensions(rows, cols)
        self._select_layout_combo_preset(rows, cols)

        for idx, panel in enumerate(self._panels):
            if idx < len(rasters):
                panel.set_selected_raster_id(rasters[idx].id())
            else:
                panel.set_selected_raster_id(None)

        self._update_all_panel_layers()
        self.zoom_to_full_extent()
        self.statusBar().showMessage(
            tr("Assigned {0} image(s) in a {1}x{2} grid.").format(
                min(len(rasters), len(self._panels)), rows, cols
            ),
            4000,
        )

    def refresh_project_layers(self) -> None:
        """Reload raster, point, and overlay vector layer lists from QgsProject."""
        target_crs = self._target_crs()
        crs_label = target_crs.authid() or tr("Custom")
        self._lbl_crs.setText(f"CRS: {crs_label}")

        rasters = get_raster_layers()
        points = get_point_layers()
        overlays = get_overlay_vector_layers()

        for panel in self._panels:
            panel.set_destination_crs(target_crs)
            panel.populate_rasters(rasters)

        self.point_browser.populate_point_layers(points)
        active_point_layer = self.point_browser.selected_point_layer()
        if not self.field_editor.has_unsaved_changes():
            current_fid = self.field_editor.current_fid()
            if active_point_layer is not None and current_fid is not None:
                self.field_editor.load_feature(active_point_layer, current_fid)
            else:
                self.field_editor.set_layer(active_point_layer)
        self._sync_protected_fields()
        self._rebuild_overlay_menu(overlays)
        self._update_all_panel_layers()

    def _rebuild_overlay_menu(self, overlays: List[QgsVectorLayer]) -> None:
        valid_ids = {layer.id() for layer in overlays}
        self._overlay_layer_ids &= valid_ids
        self._overlay_menu.clear()

        if not overlays:
            empty_act = self._overlay_menu.addAction(tr("(No line or polygon layers)"))
            empty_act.setEnabled(False)
            return

        for layer in overlays:
            act = self._overlay_menu.addAction(layer.name())
            act.setCheckable(True)
            act.setData(layer.id())
            act.setChecked(layer.id() in self._overlay_layer_ids)
            act.toggled.connect(self._on_overlay_action_toggled)

    def _on_overlay_action_toggled(self, checked: bool) -> None:
        act = self.sender()
        if act is not None:
            self._on_overlay_toggled(act.data(), checked)

    def _on_overlay_toggled(self, layer_id: str, checked: bool) -> None:
        if checked:
            self._overlay_layer_ids.add(layer_id)
        else:
            self._overlay_layer_ids.discard(layer_id)
        self._update_all_panel_layers()

    def _active_overlay_layers(self) -> List[QgsVectorLayer]:
        proj = QgsProject.instance()
        result: List[QgsVectorLayer] = []
        for lid in self._overlay_layer_ids:
            layer = proj.mapLayer(lid)
            if isinstance(layer, QgsVectorLayer) and layer.isValid():
                result.append(layer)
        return result

    def _update_all_panel_layers(self) -> None:
        point_layer = self.point_browser.selected_point_layer()
        show_points = self.point_browser.show_points_enabled()
        overlays = self._active_overlay_layers()
        for panel in self._panels:
            panel.update_canvas_layers(
                point_layer=point_layer,
                show_points=show_points,
                overlay_layers=overlays,
            )

    def _select_tool_pan(self) -> None:
        self._set_active_tool("pan")

    def _select_tool_zoom_in(self) -> None:
        self._set_active_tool("zoom_in")

    def _select_tool_zoom_out(self) -> None:
        self._set_active_tool("zoom_out")

    def _select_tool_inspect(self) -> None:
        self._set_active_tool("inspect")

    def _set_active_tool(self, tool_name: str) -> None:
        self._current_tool = tool_name
        for panel in self._panels:
            panel.set_map_tool(tool_name)

    def _on_layout_combo_changed(self, _index: int) -> None:
        if self._suppress_layout_signal:
            return
        data = self.layout_combo.currentData()
        if data == "auto":
            rasters = get_raster_layers()
            rows, cols = compute_auto_grid(max(1, len(rasters)), max_panels=12)
            self.set_grid_dimensions(rows, cols)
        elif data in GRID_PRESETS:
            rows, cols = GRID_PRESETS[data]
            self.set_grid_dimensions(rows, cols)

    def _select_layout_combo_preset(self, rows: int, cols: int) -> None:
        key = f"{rows}x{cols}"
        self._suppress_layout_signal = True
        try:
            idx = self.layout_combo.findData(key)
            if idx < 0:
                idx = self.layout_combo.findData("custom")
            if idx >= 0:
                self.layout_combo.setCurrentIndex(idx)
        finally:
            self._suppress_layout_signal = False

    def _on_panel_extent_sync(self, source_panel: MapPanelWidget) -> None:
        scale = source_panel.canvas.scale()
        self._lbl_scale.setText(tr("Scale: 1 : {0:,.0f}").format(scale))
        if self._is_syncing or not self.act_sync_views.isChecked():
            return
        extent = source_panel.canvas.extent()
        if extent.isEmpty():
            return
        self._is_syncing = True
        try:
            for panel in self._panels:
                if panel is not source_panel:
                    panel.set_extent_silently(extent)
        finally:
            self._is_syncing = False

    def _apply_extent_to_all_panels(self, extent: QgsRectangle) -> None:
        if extent is None or extent.isEmpty() or not self._panels:
            return
        self._is_syncing = True
        try:
            for panel in self._panels:
                panel.set_extent_silently(extent)
            scale = self._panels[0].canvas.scale()
            self._lbl_scale.setText(tr("Scale: 1 : {0:,.0f}").format(scale))
        finally:
            self._is_syncing = False

    def _on_panel_raster_changed(self, panel: MapPanelWidget) -> None:
        point_layer = self.point_browser.selected_point_layer()
        show_points = self.point_browser.show_points_enabled()
        panel.update_canvas_layers(
            point_layer=point_layer,
            show_points=show_points,
            overlay_layers=self._active_overlay_layers(),
        )
        # If all canvases are still empty/uninitialized, zoom to the newly selected raster
        if panel.canvas.extent().isEmpty():
            ext = panel.raster_extent_in_canvas_crs()
            if ext is not None and not ext.isEmpty():
                if self.act_sync_views.isChecked():
                    self._apply_extent_to_all_panels(ext)
                else:
                    panel.set_extent_silently(ext)

    def _on_panel_zoom_to_raster(self, panel: MapPanelWidget) -> None:
        ext = panel.raster_extent_in_canvas_crs()
        if ext is None or ext.isEmpty():
            return
        if self.act_sync_views.isChecked():
            self._apply_extent_to_all_panels(ext)
        else:
            panel.set_extent_silently(ext)

    def zoom_to_full_extent(self) -> None:
        """Zoom to the combined bounding box of all active panel rasters and the point layer."""
        target_crs = self._target_crs()
        combined = QgsRectangle()

        for panel in self._panels:
            raster = panel.selected_raster_layer()
            if raster is not None and not raster.extent().isEmpty():
                ext = transform_extent(raster.extent(), raster.crs(), target_crs)
                if combined.isEmpty():
                    combined = QgsRectangle(ext)
                else:
                    combined.combineExtentWith(ext)

        point_layer = self.point_browser.selected_point_layer()
        if (
            point_layer is not None
            and self.point_browser.show_points_enabled()
            and not point_layer.extent().isEmpty()
        ):
            ext = transform_extent(point_layer.extent(), point_layer.crs(), target_crs)
            if combined.isEmpty():
                combined = QgsRectangle(ext)
            else:
                combined.combineExtentWith(ext)

        if not combined.isEmpty():
            combined.scale(1.05)
            self._apply_extent_to_all_panels(combined)

    def pull_extent_from_qgis(self) -> None:
        if self.iface is None or self.iface.mapCanvas() is None:
            return
        qgis_canvas = self.iface.mapCanvas()
        ext = qgis_canvas.extent()
        if ext.isEmpty():
            return
        target_ext = transform_extent(
            ext,
            qgis_canvas.mapSettings().destinationCrs(),
            self._target_crs(),
        )
        self._apply_extent_to_all_panels(target_ext)

    def push_extent_to_qgis(self) -> None:
        if self.iface is None or self.iface.mapCanvas() is None or not self._panels:
            return
        qgis_canvas = self.iface.mapCanvas()
        src_ext = self._panels[0].canvas.extent()
        if src_ext.isEmpty():
            return
        target_ext = transform_extent(
            src_ext,
            self._panels[0].canvas.mapSettings().destinationCrs(),
            qgis_canvas.mapSettings().destinationCrs(),
        )
        qgis_canvas.setExtent(target_ext)
        qgis_canvas.refresh()

    def _on_sync_cursor_toggled(self, enabled: bool) -> None:
        if not enabled:
            for panel in self._panels:
                panel.set_hover_crosshair(None)

    def _on_panel_cursor_moved(self, source_panel: MapPanelWidget, map_point: QgsPointXY) -> None:
        self._lbl_coords.setText(f"X: {map_point.x():.5f} | Y: {map_point.y():.5f}")

        if self.act_sync_cursor.isChecked():
            for panel in self._panels:
                if panel is source_panel:
                    panel.set_hover_crosshair(None)
                else:
                    panel.set_hover_crosshair(map_point)

        if self.act_live_pixel.isChecked():
            self._pending_hover_point = map_point
            if not self._hover_timer.isActive():
                self._hover_timer.start()

    def _on_panel_cursor_left(self, _source_panel: MapPanelWidget) -> None:
        for panel in self._panels:
            panel.set_hover_crosshair(None)

    def _process_pending_hover_sample(self) -> None:
        if self._pending_hover_point is None:
            return
        point = self._pending_hover_point
        for panel in self._panels:
            panel.update_pixel_readout(point, force=False)

    def _on_point_layer_changed(self, point_layer: Optional[QgsVectorLayer]) -> None:
        self._active_point_map = None
        for panel in self._panels:
            panel.set_active_point_marker(None)
        self.field_editor.set_layer(point_layer)
        self._sync_protected_fields()
        self._update_all_panel_layers()

    def _sync_protected_fields(self, *_args) -> None:
        """Keep the editor aware of the navigation field so propagation never edits it."""
        self.field_editor.set_protected_fields(
            [self.point_browser.selected_display_field()]
        )

    def _on_show_points_changed(self, _show: bool) -> None:
        self._update_all_panel_layers()

    def _on_legend_changed(self) -> None:
        self.field_editor.set_legend_entries(self.legend_panel.entries())

    def _on_legend_class_activated(self, class_code: str) -> None:
        self.field_editor.apply_class_code(class_code)

    def _on_feature_saved(self, fid: int) -> None:
        self.point_browser.refresh_feature_row(fid)
        for panel in self._panels:
            panel.canvas.refresh()
        layer = self.point_browser.selected_point_layer()
        if layer is not None:
            layer.triggerRepaint()
        self.statusBar().showMessage(tr("Saved attributes for point FID {0}.").format(fid), 3000)

    def _on_browser_feature_selected(self, fid: int) -> None:
        point_layer = self.point_browser.selected_point_layer()
        if point_layer is None:
            return
        feature = point_layer.getFeature(fid)
        if not feature.isValid():
            return
        target_crs = self._target_crs()
        pt_map = extract_feature_point(feature, point_layer.crs(), target_crs)
        if pt_map is None:
            self.statusBar().showMessage(
                tr("Point FID {0} has no valid geometry.").format(fid), 3000
            )
            return

        self._active_point_map = pt_map
        for panel in self._panels:
            panel.set_active_point_marker(pt_map)

        self._center_panels_on_point(pt_map, self.point_browser.target_zoom_scale())

        if self.point_browser.sync_selection_to_qgis_enabled():
            point_layer.selectByIds([fid])

        self.field_editor.load_feature(point_layer, fid)
        self._update_panel_pixel_readouts(pt_map)

    def _center_panels_on_point(
        self, map_point: QgsPointXY, target_scale: Optional[float]
    ) -> None:
        if not self._panels:
            return
        ref_panel = self._panels[0]
        self._is_syncing = True
        try:
            ref_canvas = ref_panel.canvas
            if ref_canvas.extent().isEmpty():
                # Bootstrap a sensible initial extent around the point
                delta = 0.005 if ref_canvas.mapSettings().destinationCrs().isGeographic() else 500.0
                ref_canvas.setExtent(
                    QgsRectangle(
                        map_point.x() - delta,
                        map_point.y() - delta,
                        map_point.x() + delta,
                        map_point.y() + delta,
                    )
                )
            ref_canvas.setCenter(map_point)
            if target_scale is not None:
                ref_canvas.zoomScale(target_scale)
            ref_canvas.refresh()
            new_extent = ref_canvas.extent()
            for panel in self._panels[1:]:
                panel.set_extent_silently(new_extent)
            self._lbl_scale.setText(tr("Scale: 1 : {0:,.0f}").format(ref_canvas.scale()))
        finally:
            self._is_syncing = False

    def _on_panel_point_inspected(
        self, source_panel: MapPanelWidget, map_point: QgsPointXY
    ) -> None:
        point_layer = self.point_browser.selected_point_layer()
        matched_feature: Optional[QgsFeature] = None

        if point_layer is not None and self.point_browser.show_points_enabled():
            search_radius = max(source_panel.canvas.mapUnitsPerPixel() * 14.0, 1e-6)
            matched_feature = find_nearest_point_feature(
                point_layer,
                map_point,
                source_panel.canvas.mapSettings().destinationCrs(),
                search_radius,
            )

        inspect_point = map_point
        if matched_feature is not None:
            snapped = extract_feature_point(
                matched_feature, point_layer.crs(), self._target_crs()
            )
            if snapped is not None:
                inspect_point = snapped
            self.point_browser.select_feature_by_fid(
                matched_feature.id(), emit_signal=False
            )
            if self.point_browser.sync_selection_to_qgis_enabled():
                point_layer.selectByIds([matched_feature.id()])
            self.field_editor.load_feature(point_layer, matched_feature.id())

        self._active_point_map = inspect_point
        for panel in self._panels:
            panel.set_active_point_marker(inspect_point)

        self._update_panel_pixel_readouts(inspect_point)

    def _update_panel_pixel_readouts(self, map_point: QgsPointXY) -> None:
        for panel in self._panels:
            if panel.selected_raster_layer() is None:
                panel.update_pixel_readout(None)
            else:
                panel.update_pixel_readout(map_point, force=True)

    def _toggle_right_panel(self, visible: bool) -> None:
        self._right_panel.setVisible(visible)

    def cleanup(self) -> None:
        if self._closed:
            return
        if (
            self.field_editor.has_unsaved_changes()
            and self.field_editor.chk_autosave.isChecked()
        ):
            self.field_editor.save_changes()
        self._closed = True
        self._hover_timer.stop()
        self._refresh_timer.stop()
        self._disconnect_project_signals()
        for panel in self._panels:
            panel.cleanup()
        self._panels.clear()

    def closeEvent(self, event) -> None:
        self.cleanup()
        self.windowClosed.emit()
        super().closeEvent(event)
