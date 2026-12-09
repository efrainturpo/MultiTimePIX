# -*- coding: utf-8 -*-
"""Compact point layer selector and consecutive integer/field navigator."""

from typing import List, Optional, Tuple

from qgis.core import QgsFeatureRequest, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QVariant, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr

ZOOM_SCALE_OPTIONS: List[Tuple[str, Optional[float]]] = [
    ("Keep current zoom", None),
    ("1 : 500", 500.0),
    ("1 : 1 000", 1000.0),
    ("1 : 2 500", 2500.0),
    ("1 : 5 000", 5000.0),
    ("1 : 10 000", 10000.0),
    ("1 : 25 000", 25000.0),
    ("1 : 50 000", 50000.0),
]

MAX_LISTED_FEATURES = 20000


class PointBrowserWidget(QWidget):
    """Compact panel for selecting a QGIS point layer and stepping through points consecutively."""

    pointLayerChanged = pyqtSignal(object)
    showPointsChanged = pyqtSignal(bool)
    syncSelectionToQgisChanged = pyqtSignal(bool)
    featureSelected = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._suppress_layer_signal = False
        self._suppress_field_signal = False
        self._current_layer_id: Optional[str] = None
        self._selected_field: Optional[str] = None
        self._ordered_items: List[Tuple[int, str]] = []
        self._current_index: int = -1

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        group = QGroupBox(tr("Points (consecutive navigation)"), self)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        # Row 1: Point layer selector
        layer_row = QHBoxLayout()
        layer_row.setSpacing(4)
        layer_row.addWidget(QLabel(tr("Layer:"), group))
        self.point_layer_combo = QComboBox(group)
        self.point_layer_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.point_layer_combo.setMinimumContentsLength(10)
        self.point_layer_combo.currentIndexChanged.connect(self._on_layer_combo_changed)
        layer_row.addWidget(self.point_layer_combo, 1)
        layout.addLayout(layer_row)

        # Row 2: Display/navigation field + scale
        field_row = QHBoxLayout()
        field_row.setSpacing(4)
        field_row.addWidget(QLabel(tr("Field:"), group))
        self.display_field_combo = QComboBox(group)
        self.display_field_combo.setToolTip(
            tr("Integer or identifier field used to step through points consecutively")
        )
        self.display_field_combo.currentIndexChanged.connect(
            self._on_display_field_changed
        )
        field_row.addWidget(self.display_field_combo, 1)

        field_row.addWidget(QLabel(tr("Scale:"), group))
        self.zoom_scale_combo = QComboBox(group)
        for label, scale_val in ZOOM_SCALE_OPTIONS:
            self.zoom_scale_combo.addItem(tr(label) if scale_val is None else label, scale_val)
        self.zoom_scale_combo.setCurrentIndex(3)  # 1 : 2 500 default
        field_row.addWidget(self.zoom_scale_combo, 1)
        layout.addLayout(field_row)

        # Row 3: Consecutive navigation controls
        nav_row = QHBoxLayout()
        nav_row.setSpacing(4)

        self.btn_prev = QPushButton("◀", group)
        self.btn_prev.setMaximumWidth(36)
        self.btn_prev.setToolTip(tr("Previous point"))
        self.btn_prev.clicked.connect(self.select_previous_point)
        nav_row.addWidget(self.btn_prev)

        self.value_input = QLineEdit(group)
        self.value_input.setAlignment(Qt.AlignCenter)
        self.value_input.setPlaceholderText(tr("ID / Enter to jump"))
        self.value_input.setToolTip(
            tr("Shows current field value. Type a value and press Enter to jump to that point.")
        )
        self.value_input.returnPressed.connect(self._on_value_jump_requested)
        nav_row.addWidget(self.value_input, 1)

        self.count_label = QLabel("0 / 0", group)
        self.count_label.setAlignment(Qt.AlignCenter)
        self.count_label.setMinimumWidth(56)
        nav_row.addWidget(self.count_label)

        self.btn_next = QPushButton("▶", group)
        self.btn_next.setMaximumWidth(36)
        self.btn_next.setToolTip(tr("Next consecutive point"))
        self.btn_next.clicked.connect(self.select_next_point)
        nav_row.addWidget(self.btn_next)
        layout.addLayout(nav_row)

        # Row 4: Compact toggles
        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(8)
        self.chk_show_points = QCheckBox(tr("Show points"), group)
        self.chk_show_points.setChecked(True)
        self.chk_show_points.toggled.connect(self.showPointsChanged.emit)
        toggles_row.addWidget(self.chk_show_points)

        self.chk_sync_qgis_sel = QCheckBox(tr("Select in QGIS"), group)
        self.chk_sync_qgis_sel.setChecked(False)
        self.chk_sync_qgis_sel.toggled.connect(self.syncSelectionToQgisChanged.emit)
        toggles_row.addWidget(self.chk_sync_qgis_sel)
        toggles_row.addStretch(1)
        layout.addLayout(toggles_row)

        root.addWidget(group)
        self._update_nav_ui()

    def populate_point_layers(
        self,
        point_layers: List[QgsVectorLayer],
        preserve_layer_id: Optional[str] = None,
    ) -> None:
        """Populate the point layer dropdown and reload sequential index if needed."""
        target_id = (
            preserve_layer_id
            if preserve_layer_id is not None
            else self._current_layer_id
        )
        self._suppress_layer_signal = True
        try:
            self.point_layer_combo.clear()
            self.point_layer_combo.addItem(tr("(No point layer)"), None)
            selected_idx = 0
            for idx, layer in enumerate(point_layers, start=1):
                count = layer.featureCount()
                label = f"{layer.name()} ({count})" if count >= 0 else layer.name()
                self.point_layer_combo.addItem(label, layer.id())
                if target_id and layer.id() == target_id:
                    selected_idx = idx

            if selected_idx == 0 and target_id is None and point_layers:
                selected_idx = 1

            self.point_layer_combo.setCurrentIndex(selected_idx)
            new_id = self.point_layer_combo.currentData()
        finally:
            self._suppress_layer_signal = False

        layer_changed = new_id != self._current_layer_id
        self._current_layer_id = new_id
        self._populate_display_fields(preserve_selection=not layer_changed)
        self.reload_features()
        if layer_changed:
            self.pointLayerChanged.emit(self.selected_point_layer())

    def selected_point_layer(self) -> Optional[QgsVectorLayer]:
        layer_id = self.point_layer_combo.currentData()
        if not layer_id:
            return None
        layer = QgsProject.instance().mapLayer(layer_id)
        if isinstance(layer, QgsVectorLayer) and layer.isValid():
            return layer
        return None

    def selected_display_field(self) -> Optional[str]:
        return self.display_field_combo.currentData()

    def set_display_field(self, field_name: Optional[str]) -> bool:
        """Select the field used for consecutive traversal."""
        idx = self.display_field_combo.findData(field_name)
        if idx < 0:
            return False
        self.display_field_combo.setCurrentIndex(idx)
        return True

    def show_points_enabled(self) -> bool:
        return self.chk_show_points.isChecked()

    def sync_selection_to_qgis_enabled(self) -> bool:
        return self.chk_sync_qgis_sel.isChecked()

    def target_zoom_scale(self) -> Optional[float]:
        return self.zoom_scale_combo.currentData()

    def total_features(self) -> int:
        return len(self._ordered_items)

    def current_selected_fid(self) -> Optional[int]:
        if 0 <= self._current_index < len(self._ordered_items):
            return self._ordered_items[self._current_index][0]
        return None

    def current_display_value(self) -> str:
        if 0 <= self._current_index < len(self._ordered_items):
            return self._ordered_items[self._current_index][1]
        return ""

    def reload_features(self) -> None:
        """Load and sort feature IDs numerically for consecutive stepping."""
        prev_fid = self.current_selected_fid()
        self._ordered_items.clear()
        self._current_index = -1
        layer = self.selected_point_layer()

        if layer is None:
            self._update_nav_ui()
            return

        field_name = self.selected_display_field()
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        if field_name:
            request.setSubsetOfAttributes([field_name], layer.fields())
        else:
            request.setSubsetOfAttributes([])
        request.setLimit(MAX_LISTED_FEATURES)

        for feat in layer.getFeatures(request):
            val = self._format_attr(feat[field_name]) if field_name else str(feat.id())
            self._ordered_items.append((feat.id(), val))

        self._ordered_items.sort(key=lambda item: self._sort_key(item[1], item[0]))

        if prev_fid is not None:
            for idx, (fid, _val) in enumerate(self._ordered_items):
                if fid == prev_fid:
                    self._current_index = idx
                    break

        self._update_nav_ui()

    def refresh_feature_row(self, fid: int) -> None:
        """Update cached display value for a single feature after edits."""
        layer = self.selected_point_layer()
        if layer is None:
            return
        feat = layer.getFeature(fid)
        if not feat.isValid():
            return
        field_name = self.selected_display_field()
        new_val = self._format_attr(feat[field_name]) if field_name else str(fid)

        for idx, (item_fid, _old_val) in enumerate(self._ordered_items):
            if item_fid == fid:
                self._ordered_items[idx] = (fid, new_val)
                if idx == self._current_index:
                    self.value_input.setText(new_val)
                break

    def select_feature_by_fid(self, fid: int, emit_signal: bool = False) -> bool:
        """Activate the feature matching fid in the consecutive order."""
        for idx, (item_fid, _val) in enumerate(self._ordered_items):
            if item_fid == fid:
                self._set_current_index(idx, emit_signal=emit_signal)
                return True
        return False

    def select_feature_by_value(self, value_text: str, emit_signal: bool = True) -> bool:
        """Jump directly to the first feature whose selected field matches value_text.

        Numbers are compared by value ("26" matches 26 and 26.0). The feature ID is
        only used when no navigation field is selected ("FID only"), so typing a
        value never jumps to a different point that happens to have that FID.
        """
        target = value_text.strip()
        if not target:
            return False
        use_fid = not self.selected_display_field()
        target_num = self._to_number(target)
        for idx, (fid, val) in enumerate(self._ordered_items):
            candidate = str(fid) if use_fid else val.strip()
            if candidate == target or (
                target_num is not None and self._to_number(candidate) == target_num
            ):
                self._set_current_index(idx, emit_signal=emit_signal)
                return True
        return False

    def select_previous_point(self) -> None:
        if not self._ordered_items:
            return
        new_idx = (
            len(self._ordered_items) - 1
            if self._current_index <= 0
            else self._current_index - 1
        )
        self._set_current_index(new_idx, emit_signal=True)

    def select_next_point(self) -> None:
        if not self._ordered_items:
            return
        new_idx = (
            0
            if self._current_index < 0
            or self._current_index >= len(self._ordered_items) - 1
            else self._current_index + 1
        )
        self._set_current_index(new_idx, emit_signal=True)

    def _set_current_index(self, index: int, emit_signal: bool) -> None:
        if index < 0 or index >= len(self._ordered_items):
            return
        self._current_index = index
        self._update_nav_ui()
        if emit_signal:
            self.featureSelected.emit(self._ordered_items[index][0])

    def _update_nav_ui(self) -> None:
        total = len(self._ordered_items)
        has_rows = total > 0
        self.btn_prev.setEnabled(has_rows)
        self.btn_next.setEnabled(has_rows)
        self.value_input.setEnabled(has_rows)

        if 0 <= self._current_index < total:
            self.value_input.setText(self._ordered_items[self._current_index][1])
            self.count_label.setText(f"{self._current_index + 1} / {total}")
        else:
            self.value_input.clear()
            self.count_label.setText(f"0 / {total}")

    def _populate_display_fields(self, preserve_selection: bool = False) -> None:
        layer = self.selected_point_layer()
        prev_field = self._selected_field if preserve_selection else None

        self._suppress_field_signal = True
        try:
            self.display_field_combo.clear()
            self.display_field_combo.addItem(tr("(FID only)"), None)
            if layer is None:
                self._selected_field = None
                return

            fields = layer.fields()
            field_names = [f.name() for f in fields]
            for name in field_names:
                self.display_field_combo.addItem(name, name)

            target_idx = 0
            if prev_field and prev_field in field_names:
                target_idx = self.display_field_combo.findData(prev_field)
            else:
                preferred = self._pick_default_field(layer)
                if preferred is not None:
                    target_idx = self.display_field_combo.findData(preferred)

            self.display_field_combo.setCurrentIndex(max(0, target_idx))
            self._selected_field = self.display_field_combo.currentData()
        finally:
            self._suppress_field_signal = False

    @staticmethod
    def _pick_default_field(layer: QgsVectorLayer) -> Optional[str]:
        fields = layer.fields()
        field_names = [f.name() for f in fields]
        int_types = {
            QVariant.Int,
            QVariant.UInt,
            QVariant.LongLong,
            QVariant.ULongLong,
        }
        for name in field_names:
            if name.lower() == "id":
                return name
        for field in fields:
            if field.type() in int_types and (
                field.name().lower().endswith("id") or "id_" in field.name().lower()
            ):
                return field.name()
        for field in fields:
            if field.type() in int_types:
                return field.name()
        return field_names[0] if field_names else None

    def _on_layer_combo_changed(self, _index: int) -> None:
        if self._suppress_layer_signal:
            return
        self._current_layer_id = self.point_layer_combo.currentData()
        self._populate_display_fields(preserve_selection=False)
        self.reload_features()
        self.pointLayerChanged.emit(self.selected_point_layer())

    def _on_display_field_changed(self, _index: int) -> None:
        if self._suppress_field_signal:
            return
        self._selected_field = self.display_field_combo.currentData()
        self.reload_features()

    def _on_value_jump_requested(self) -> None:
        if not self.select_feature_by_value(self.value_input.text(), emit_signal=True):
            # Restore current display value if typed value was not found
            self._update_nav_ui()

    @staticmethod
    def _sort_key(val: str, fid: int):
        stripped = val.strip()
        try:
            return (0, float(stripped), fid)
        except ValueError:
            return (1, stripped.lower(), fid)

    @staticmethod
    def _to_number(text: str) -> Optional[float]:
        try:
            return float(text.replace(",", "."))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _format_attr(value) -> str:
        """Text for a field value; whole numbers stored as Real show without decimals."""
        if value is None:
            return ""
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        text = str(value)
        return "" if text == "NULL" else text
