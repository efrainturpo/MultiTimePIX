# -*- coding: utf-8 -*-
"""Individual map panel widget containing header controls, QgsMapCanvas, and pixel readout."""

from typing import Dict, List, Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsMapLayer,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom, QgsVertexMarker
from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr
from ..core.layer_utils import (
    format_pixel_values,
    is_local_fast_raster,
    sample_raster_at_point,
    transform_extent,
)
from .map_tools import InspectMapTool


class MapPanelWidget(QFrame):
    """A single synchronized viewport panel in the MultiTimePIX grid."""

    extentSyncRequested = pyqtSignal(object)
    rasterChanged = pyqtSignal(object)
    cursorMoved = pyqtSignal(object, QgsPointXY)
    cursorLeft = pyqtSignal(object)
    pointInspected = pyqtSignal(object, QgsPointXY)
    closeRequested = pyqtSignal(object)
    zoomToRasterRequested = pyqtSignal(object)

    def __init__(self, panel_index: int = 1, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._panel_index = panel_index
        self._suppress_extent_signal = False
        self._suppress_combo_signal = False
        self._cleaned_up = False

        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("MultiTimePIXPanel")
        self.setStyleSheet(
            """
            QFrame#MultiTimePIXPanel {
                border: 1px solid #334155;
                border-radius: 4px;
                background-color: #0f172a;
            }
            QWidget#PanelHeader {
                background-color: #1e293b;
                border-bottom: 1px solid #334155;
            }
            QLabel#PanelBadge {
                background-color: #2563eb;
                color: #f8fafc;
                font-weight: bold;
                font-size: 11px;
                padding: 2px 6px;
                border-radius: 3px;
            }
            QLabel#PixelReadout {
                background-color: #1e293b;
                color: #cbd5e1;
                font-family: Consolas, monospace;
                font-size: 11px;
                padding: 2px 6px;
                border-top: 1px solid #334155;
            }
            """
        )

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Header bar
        self._header = QWidget(self)
        self._header.setObjectName("PanelHeader")
        header_layout = QHBoxLayout(self._header)
        header_layout.setContentsMargins(6, 4, 6, 4)
        header_layout.setSpacing(5)

        self._badge = QLabel(f"#{panel_index}", self._header)
        self._badge.setObjectName("PanelBadge")
        header_layout.addWidget(self._badge)

        self.raster_combo = QComboBox(self._header)
        self.raster_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.raster_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.raster_combo.setMinimumContentsLength(10)
        self.raster_combo.setToolTip(tr("Select raster layer for this panel"))
        self.raster_combo.currentIndexChanged.connect(self._on_raster_combo_changed)
        header_layout.addWidget(self.raster_combo, 1)

        self.btn_zoom_raster = QToolButton(self._header)
        self.btn_zoom_raster.setText(tr("Ext."))
        self.btn_zoom_raster.setToolTip(tr("Zoom to this panel's raster extent"))
        self.btn_zoom_raster.setAutoRaise(True)
        self.btn_zoom_raster.clicked.connect(self._on_zoom_raster_clicked)
        header_layout.addWidget(self.btn_zoom_raster)

        self.btn_remove = QToolButton(self._header)
        self.btn_remove.setText("✕")
        self.btn_remove.setToolTip(tr("Close this panel"))
        self.btn_remove.setAutoRaise(True)
        self.btn_remove.clicked.connect(self._on_remove_clicked)
        header_layout.addWidget(self.btn_remove)

        root_layout.addWidget(self._header)

        # Map canvas
        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor("#111827"))
        self.canvas.enableAntiAliasing(True)
        self.canvas.setCachingEnabled(True)
        self.canvas.setParallelRenderingEnabled(True)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas.setMinimumSize(140, 110)
        self.canvas.installEventFilter(self)
        root_layout.addWidget(self.canvas, 1)

        # Footer pixel readout
        self.pixel_label = QLabel(tr("No image selected"), self)
        self.pixel_label.setObjectName("PixelReadout")
        self.pixel_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root_layout.addWidget(self.pixel_label)

        # Hover crosshair marker
        self._hover_marker = QgsVertexMarker(self.canvas)
        self._hover_marker.setIconType(QgsVertexMarker.ICON_CROSS)
        self._hover_marker.setColor(QColor("#38bdf8"))
        self._hover_marker.setIconSize(16)
        self._hover_marker.setPenWidth(2)
        self._hover_marker.hide()

        # Active selected point reticle (outer ring + inner cross)
        self._point_outer_marker = QgsVertexMarker(self.canvas)
        self._point_outer_marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
        self._point_outer_marker.setColor(QColor("#f43f5e"))
        self._point_outer_marker.setIconSize(20)
        self._point_outer_marker.setPenWidth(3)
        self._point_outer_marker.hide()

        self._point_inner_marker = QgsVertexMarker(self.canvas)
        self._point_inner_marker.setIconType(QgsVertexMarker.ICON_CROSS)
        self._point_inner_marker.setColor(QColor("#facc15"))
        self._point_inner_marker.setIconSize(12)
        self._point_inner_marker.setPenWidth(2)
        self._point_inner_marker.hide()

        # Per-panel map tools
        self._tools: Dict[str, object] = {
            "pan": QgsMapToolPan(self.canvas),
            "zoom_in": QgsMapToolZoom(self.canvas, False),
            "zoom_out": QgsMapToolZoom(self.canvas, True),
            "inspect": InspectMapTool(self.canvas),
        }
        self._tools["inspect"].pointInspected.connect(self._on_inspect_tool_point)
        self.set_map_tool("pan")

        # Canvas signals
        self.canvas.extentsChanged.connect(self._on_canvas_extents_changed)
        self.canvas.xyCoordinates.connect(self._on_canvas_xy_coordinates)

    def eventFilter(self, watched, event):
        if watched is self.canvas and event.type() == QEvent.Leave:
            self.cursorLeft.emit(self)
        return super().eventFilter(watched, event)

    def set_panel_index(self, index: int) -> None:
        self._panel_index = index
        self._badge.setText(f"#{index}")

    def panel_index(self) -> int:
        return self._panel_index

    def set_removable(self, removable: bool) -> None:
        self.btn_remove.setEnabled(removable)
        self.btn_remove.setVisible(removable)

    def set_active_highlight(self, active: bool) -> None:
        border = "#38bdf8" if active else "#334155"
        self.setStyleSheet(
            f"""
            QFrame#MultiTimePIXPanel {{
                border: 1px solid {border};
                border-radius: 4px;
                background-color: #0f172a;
            }}
            QWidget#PanelHeader {{
                background-color: #1e293b;
                border-bottom: 1px solid #334155;
            }}
            QLabel#PanelBadge {{
                background-color: {"#0284c7" if active else "#2563eb"};
                color: #f8fafc;
                font-weight: bold;
                font-size: 11px;
                padding: 2px 6px;
                border-radius: 3px;
            }}
            QLabel#PixelReadout {{
                background-color: #1e293b;
                color: #cbd5e1;
                font-family: Consolas, monospace;
                font-size: 11px;
                padding: 2px 6px;
                border-top: 1px solid #334155;
            }}
            """
        )

    def set_map_tool(self, tool_name: str) -> None:
        tool = self._tools.get(tool_name)
        if tool is not None:
            self.canvas.setMapTool(tool)

    def populate_rasters(
        self,
        raster_layers: List[QgsRasterLayer],
        preserve_layer_id: Optional[str] = None,
    ) -> None:
        """Refresh the raster layer dropdown while optionally preserving selection."""
        target_id = (
            preserve_layer_id
            if preserve_layer_id is not None
            else self.selected_raster_id()
        )
        self._suppress_combo_signal = True
        try:
            self.raster_combo.clear()
            self.raster_combo.addItem(tr("(No image)"), None)
            selected_idx = 0
            for idx, layer in enumerate(raster_layers, start=1):
                self.raster_combo.addItem(layer.name(), layer.id())
                if target_id and layer.id() == target_id:
                    selected_idx = idx
            self.raster_combo.setCurrentIndex(selected_idx)
        finally:
            self._suppress_combo_signal = False
        self._update_idle_readout()

    def selected_raster_id(self) -> Optional[str]:
        return self.raster_combo.currentData()

    def set_selected_raster_id(self, layer_id: Optional[str]) -> bool:
        """Select a raster layer by QGIS layer ID. Returns True if found."""
        self._suppress_combo_signal = True
        found = False
        try:
            if layer_id is None:
                self.raster_combo.setCurrentIndex(0)
                found = True
            else:
                for idx in range(self.raster_combo.count()):
                    if self.raster_combo.itemData(idx) == layer_id:
                        self.raster_combo.setCurrentIndex(idx)
                        found = True
                        break
                if not found:
                    self.raster_combo.setCurrentIndex(0)
        finally:
            self._suppress_combo_signal = False
        self._update_idle_readout()
        return found

    def selected_raster_layer(self) -> Optional[QgsRasterLayer]:
        layer_id = self.selected_raster_id()
        if not layer_id:
            return None
        layer = QgsProject.instance().mapLayer(layer_id)
        if isinstance(layer, QgsRasterLayer) and layer.isValid():
            return layer
        return None

    def set_destination_crs(self, crs: QgsCoordinateReferenceSystem) -> None:
        if crs is not None and crs.isValid() and self.canvas.mapSettings().destinationCrs() != crs:
            self.canvas.setDestinationCrs(crs)

    def update_canvas_layers(
        self,
        point_layer: Optional[QgsVectorLayer] = None,
        show_points: bool = True,
        overlay_layers: Optional[List[QgsVectorLayer]] = None,
    ) -> None:
        """Update the layers rendered in this panel's QgsMapCanvas."""
        layers: List[QgsMapLayer] = []
        seen_ids = set()

        # In QgsMapCanvas.setLayers, index 0 renders on top.
        if show_points and point_layer is not None and point_layer.isValid():
            layers.append(point_layer)
            seen_ids.add(point_layer.id())

        if overlay_layers:
            for vec_layer in overlay_layers:
                if vec_layer is not None and vec_layer.isValid() and vec_layer.id() not in seen_ids:
                    layers.append(vec_layer)
                    seen_ids.add(vec_layer.id())

        raster = self.selected_raster_layer()
        if raster is not None and raster.id() not in seen_ids:
            layers.append(raster)
            seen_ids.add(raster.id())

        self.canvas.setLayers(layers)
        self.canvas.refresh()
        self._update_idle_readout()

    def set_extent_silently(self, extent: QgsRectangle) -> None:
        """Apply a map extent without triggering an outbound sync loop."""
        if extent is None or extent.isEmpty():
            return
        self._suppress_extent_signal = True
        try:
            self.canvas.setExtent(extent)
            self.canvas.refresh()
        finally:
            self._suppress_extent_signal = False

    def raster_extent_in_canvas_crs(self) -> Optional[QgsRectangle]:
        raster = self.selected_raster_layer()
        if raster is None:
            return None
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        return transform_extent(raster.extent(), raster.crs(), canvas_crs)

    def set_hover_crosshair(self, point: Optional[QgsPointXY]) -> None:
        if point is None:
            self._hover_marker.hide()
        else:
            self._hover_marker.setCenter(point)
            self._hover_marker.show()

    def set_active_point_marker(self, point: Optional[QgsPointXY]) -> None:
        if point is None:
            self._point_outer_marker.hide()
            self._point_inner_marker.hide()
        else:
            self._point_outer_marker.setCenter(point)
            self._point_inner_marker.setCenter(point)
            self._point_outer_marker.show()
            self._point_inner_marker.show()

    def update_pixel_readout(
        self, map_point: Optional[QgsPointXY], force: bool = False
    ) -> Optional[Dict[int, Optional[float]]]:
        """Sample the panel's raster at map_point and update the footer label."""
        raster = self.selected_raster_layer()
        if raster is None:
            self.pixel_label.setText(tr("No image selected"))
            return None
        if map_point is None:
            self._update_idle_readout()
            return None
        if not force and not is_local_fast_raster(raster):
            self.pixel_label.setText(f"{raster.name()} ({tr('click with Inspect')})")
            return None

        canvas_crs = self.canvas.mapSettings().destinationCrs()
        values = sample_raster_at_point(raster, map_point, canvas_crs)
        self.pixel_label.setText(format_pixel_values(values))
        return values

    def _update_idle_readout(self) -> None:
        raster = self.selected_raster_layer()
        if raster is None:
            self.pixel_label.setText(tr("No image selected"))
            self.btn_zoom_raster.setEnabled(False)
            return
        self.btn_zoom_raster.setEnabled(True)
        bands = raster.bandCount()
        crs_auth = raster.crs().authid() or "CRS"
        self.pixel_label.setText(tr("{0} band(s) | {1}").format(bands, crs_auth))

    def _on_zoom_raster_clicked(self) -> None:
        self.zoomToRasterRequested.emit(self)

    def _on_remove_clicked(self) -> None:
        self.closeRequested.emit(self)

    def _on_inspect_tool_point(self, pt: QgsPointXY) -> None:
        self.pointInspected.emit(self, pt)

    def _on_raster_combo_changed(self, _index: int) -> None:
        if not self._suppress_combo_signal:
            self.rasterChanged.emit(self)

    def _on_canvas_extents_changed(self) -> None:
        if not self._suppress_extent_signal:
            self.extentSyncRequested.emit(self)

    def _on_canvas_xy_coordinates(self, point: QgsPointXY) -> None:
        self.cursorMoved.emit(self, QgsPointXY(point))

    def cleanup(self) -> None:
        """Detach tools, canvas items, and layers before widget destruction."""
        if self._cleaned_up:
            return
        self._cleaned_up = True
        try:
            self.canvas.extentsChanged.disconnect(self._on_canvas_extents_changed)
        except Exception:
            pass
        try:
            self.canvas.xyCoordinates.disconnect(self._on_canvas_xy_coordinates)
        except Exception:
            pass

        try:
            self.canvas.removeEventFilter(self)
        except Exception:
            pass
        try:
            self.canvas.stopRendering()
            self.canvas.waitWhileRendering()
        except Exception:
            pass
        current_tool = self.canvas.mapTool()
        if current_tool is not None:
            self.canvas.unsetMapTool(current_tool)
        for marker in (
            self._hover_marker,
            self._point_outer_marker,
            self._point_inner_marker,
        ):
            marker.hide()
        self.canvas.setLayers([])
        self._tools.clear()
