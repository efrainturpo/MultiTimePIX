# -*- coding: utf-8 -*-
"""Vertical field editor panel for coding attributes of QGIS point layers."""

from typing import Dict, List, Optional

from qgis.core import QgsFeature, QgsField, QgsFields, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QVariant, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QKeySequence, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QShortcut,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr
from .legend_panel import LegendEntry


class FieldEditorWidget(QWidget):
    """Right-hand vertical panel to inspect and edit all fields of the active point."""

    featureSaved = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._layer: Optional[QgsVectorLayer] = None
        self._current_fid: Optional[int] = None
        self._legend_map: Dict[str, LegendEntry] = {}
        self._legend_entries: List[LegendEntry] = []
        self._field_names: List[str] = []
        self._edited_values: Dict[str, str] = {}
        self._dirty = False
        self._suppress_table_signal = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        group = QGroupBox(tr("Point Field Editor"), self)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        self.lbl_feature = QLabel(tr("No point selected"), group)
        self.lbl_feature.setWordWrap(True)
        self.lbl_feature.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.lbl_feature)

        # Quick legend code assignment bar
        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        self.quick_class_combo = QComboBox(group)
        self.quick_class_combo.setToolTip(tr("Select legend class to assign"))
        quick_row.addWidget(self.quick_class_combo, 1)

        self.btn_quick_apply = QPushButton(tr("Assign"), group)
        self.btn_quick_apply.setToolTip(
            tr("Assign selected class code to highlighted fields in the table")
        )
        self.btn_quick_apply.clicked.connect(self._on_quick_apply_clicked)
        quick_row.addWidget(self.btn_quick_apply)
        layout.addLayout(quick_row)

        # Field filter
        self.field_filter_input = QLineEdit(group)
        self.field_filter_input.setPlaceholderText(tr("Filter fields (e.g. year198)..."))
        self.field_filter_input.setClearButtonEnabled(True)
        self.field_filter_input.textChanged.connect(self._apply_field_filter)
        layout.addWidget(self.field_filter_input)

        # Fields table: Field | Code / Value | Class
        self.fields_table = QTableWidget(group)
        self.fields_table.setColumnCount(3)
        self.fields_table.setHorizontalHeaderLabels(
            [tr("Field"), tr("Code / Value"), tr("Class")]
        )
        self.fields_table.verticalHeader().setVisible(False)
        self.fields_table.verticalHeader().setDefaultSectionSize(24)
        self.fields_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.fields_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.fields_table.setAlternatingRowColors(True)
        self.fields_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.fields_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Interactive
        )
        self.fields_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch
        )
        self.fields_table.itemChanged.connect(self._on_table_item_changed)
        layout.addWidget(self.fields_table, 1)

        # Auto-save option
        self.chk_autosave = QCheckBox(tr("Auto-save when changing point"), group)
        self.chk_autosave.setChecked(True)
        layout.addWidget(self.chk_autosave)

        # Save / Discard buttons
        action_row = QHBoxLayout()
        self.btn_save = QPushButton(tr("Save changes"), group)
        self.btn_save.clicked.connect(self.save_changes)
        action_row.addWidget(self.btn_save, 1)

        self.btn_discard = QPushButton(tr("Discard"), group)
        self.btn_discard.clicked.connect(self.discard_changes)
        action_row.addWidget(self.btn_discard)
        layout.addLayout(action_row)

        self.lbl_status = QLabel("", group)
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        root.addWidget(group)

        self._save_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self._save_shortcut.activated.connect(self.save_changes)

        self._update_controls_state()

    def set_legend_entries(self, entries: List[LegendEntry]) -> None:
        """Update legend lookup and refresh class badges and quick-assign combo."""
        self._legend_entries = list(entries)
        self._legend_map = {e.code.strip(): e for e in entries if e.code.strip()}

        prev_code = self.quick_class_combo.currentData()
        self.quick_class_combo.clear()
        for entry in self._legend_entries:
            pix = QPixmap(14, 14)
            color = QColor(entry.color)
            pix.fill(color if color.isValid() else QColor("#64748b"))
            self.quick_class_combo.addItem(
                QIcon(pix), f"{entry.code} — {entry.label}", entry.code
            )
        if prev_code is not None:
            idx = self.quick_class_combo.findData(prev_code)
            if idx >= 0:
                self.quick_class_combo.setCurrentIndex(idx)

        self._refresh_legend_badges()

    def set_layer(self, layer: Optional[QgsVectorLayer]) -> None:
        """Bind a new point layer and auto-discover all of its fields."""
        self._layer = layer if layer is not None and layer.isValid() else None
        self._current_fid = None
        self._edited_values.clear()
        self._dirty = False
        self._field_names = (
            [f.name() for f in self._layer.fields()] if self._layer is not None else []
        )
        self._populate_fields_table()
        self.lbl_feature.setText(
            tr("Layer: {0} — select a point").format(self._layer.name())
            if self._layer is not None
            else tr("No point layer selected")
        )
        self.lbl_status.setText("")
        self._update_controls_state()

    def load_feature(
        self, layer: Optional[QgsVectorLayer], fid: Optional[int]
    ) -> None:
        """Load all field values of feature `fid`, auto-saving previous edits if enabled."""
        if (
            self._dirty
            and self.chk_autosave.isChecked()
            and self._layer is not None
            and self._current_fid is not None
            and (layer is not self._layer or fid != self._current_fid)
        ):
            self.save_changes()

        if layer is None or not layer.isValid() or fid is None:
            self.set_layer(layer)
            return

        if self._layer is None or self._layer.id() != layer.id():
            self._layer = layer

        self._field_names = [f.name() for f in layer.fields()]
        feature = layer.getFeature(fid)
        if not feature.isValid():
            self._current_fid = None
            self._edited_values.clear()
            self._dirty = False
            self._populate_fields_table()
            self.lbl_feature.setText(tr("Point not found"))
            self._update_controls_state()
            return

        self._current_fid = fid
        self._edited_values = {
            name: self._format_value(feature[name]) for name in self._field_names
        }
        self._dirty = False
        self._populate_fields_table()
        self.lbl_feature.setText(
            tr("Point FID {0} ({1} fields)").format(fid, len(self._field_names))
        )
        self.lbl_status.setText("")
        self._update_controls_state()

    def current_fid(self) -> Optional[int]:
        return self._current_fid

    def has_unsaved_changes(self) -> bool:
        return self._dirty

    def apply_class_code(self, code: str) -> None:
        """Apply a class code to selected field rows (and advance if single row)."""
        if self._layer is None or self._current_fid is None:
            return
        selected_rows = sorted(
            {idx.row() for idx in self.fields_table.selectionModel().selectedRows()}
        )
        if not selected_rows:
            # Default to first row if none selected
            if self.fields_table.rowCount() > 0:
                selected_rows = [0]
            else:
                return

        self._suppress_table_signal = True
        try:
            for row in selected_rows:
                val_item = self.fields_table.item(row, 1)
                field_item = self.fields_table.item(row, 0)
                if val_item is None or field_item is None:
                    continue
                field_name = field_item.data(Qt.UserRole)
                val_item.setText(code)
                self._edited_values[field_name] = code
                self._update_row_legend_badge(row, code)
        finally:
            self._suppress_table_signal = False

        self._dirty = True
        self._update_controls_state()

        # Advance to next field automatically when editing row-by-row
        if len(selected_rows) == 1:
            next_row = selected_rows[0] + 1
            if next_row < self.fields_table.rowCount():
                self.fields_table.selectRow(next_row)

    def discard_changes(self) -> None:
        if self._layer is None or self._current_fid is None:
            return
        self._dirty = False
        self.load_feature(self._layer, self._current_fid)
        self.lbl_status.setText(tr("Changes discarded."))

    def save_changes(self) -> bool:
        """Validate edited field values and write them to the QGIS point layer."""
        if not self._dirty or self._layer is None or self._current_fid is None:
            return True

        layer = self._layer
        fid = self._current_fid
        fields: QgsFields = layer.fields()

        attr_updates: Dict[int, object] = {}
        for idx, field in enumerate(fields):
            name = field.name()
            if name not in self._edited_values:
                continue
            raw_text = self._edited_values[name]
            try:
                converted = self._convert_value(raw_text, field)
            except ValueError as exc:
                QMessageBox.warning(
                    self,
                    tr("Invalid value"),
                    tr("Field '{0}': {1}").format(name, exc),
                )
                return False
            attr_updates[idx] = converted

        if not attr_updates:
            self._dirty = False
            self._update_controls_state()
            return True

        was_editable = layer.isEditable()
        if not was_editable and not layer.startEditing():
            QMessageBox.warning(
                self,
                tr("Layer not editable"),
                tr("Layer '{0}' does not allow editing.").format(layer.name()),
            )
            return False

        layer.beginEditCommand(tr("Update attributes in MultiTimePIX"))
        ok = layer.changeAttributeValues(fid, attr_updates)
        if not ok:
            layer.destroyEditCommand()
            if not was_editable:
                layer.rollBack()
            QMessageBox.warning(
                self,
                tr("Save error"),
                tr("Could not update attributes for point FID {0}.").format(fid),
            )
            return False
        layer.endEditCommand()

        if not was_editable:
            if not layer.commitChanges():
                errors = "\n".join(layer.commitErrors())
                layer.rollBack()
                QMessageBox.warning(
                    self,
                    tr("Commit error"),
                    tr("Could not save changes to file:\n{0}").format(errors),
                )
                return False

        self._dirty = False
        self.lbl_status.setText(tr("Saved FID {0}.").format(fid))
        self._update_controls_state()
        self.featureSaved.emit(fid)
        return True

    def _populate_fields_table(self) -> None:
        self._suppress_table_signal = True
        try:
            self.fields_table.setRowCount(0)
            if self._layer is None:
                return
            fields = self._layer.fields()
            self.fields_table.setRowCount(len(fields))
            for row_idx, field in enumerate(fields):
                name = field.name()
                name_item = QTableWidgetItem(name)
                name_item.setFlags(name_item.flags() & ~Qt.ItemIsEditable)
                name_item.setData(Qt.UserRole, name)
                name_item.setToolTip(f"{name} ({field.typeName()})")
                self.fields_table.setItem(row_idx, 0, name_item)

                val_str = self._edited_values.get(name, "")
                val_item = QTableWidgetItem(val_str)
                if self._current_fid is None:
                    val_item.setFlags(val_item.flags() & ~Qt.ItemIsEditable)
                self.fields_table.setItem(row_idx, 1, val_item)

                badge_item = QTableWidgetItem("")
                badge_item.setFlags(badge_item.flags() & ~Qt.ItemIsEditable)
                self.fields_table.setItem(row_idx, 2, badge_item)
                self._update_row_legend_badge(row_idx, val_str)
        finally:
            self._suppress_table_signal = False

        self._apply_field_filter(self.field_filter_input.text())

    def _apply_field_filter(self, text: str) -> None:
        query = text.strip().lower()
        for row_idx in range(self.fields_table.rowCount()):
            item = self.fields_table.item(row_idx, 0)
            name = (item.text() if item is not None else "").lower()
            self.fields_table.setRowHidden(row_idx, bool(query) and query not in name)

    def _refresh_legend_badges(self) -> None:
        self._suppress_table_signal = True
        try:
            for row_idx in range(self.fields_table.rowCount()):
                val_item = self.fields_table.item(row_idx, 1)
                val_str = val_item.text() if val_item is not None else ""
                self._update_row_legend_badge(row_idx, val_str)
        finally:
            self._suppress_table_signal = False

    def _update_row_legend_badge(self, row_idx: int, code_text: str) -> None:
        badge_item = self.fields_table.item(row_idx, 2)
        if badge_item is None:
            return
        entry = self._legend_map.get(code_text.strip())
        if entry is None:
            badge_item.setText("")
            badge_item.setIcon(QIcon())
            return
        pix = QPixmap(12, 12)
        qcolor = QColor(entry.color)
        pix.fill(qcolor if qcolor.isValid() else QColor("#64748b"))
        badge_item.setIcon(QIcon(pix))
        badge_item.setText(entry.label)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._suppress_table_signal or item.column() != 1:
            return
        row = item.row()
        name_item = self.fields_table.item(row, 0)
        if name_item is None:
            return
        field_name = name_item.data(Qt.UserRole)
        text = item.text().strip()
        self._edited_values[field_name] = text
        self._suppress_table_signal = True
        try:
            self._update_row_legend_badge(row, text)
        finally:
            self._suppress_table_signal = False
        self._dirty = True
        self.lbl_status.setText(tr("Unsaved changes..."))
        self._update_controls_state()

    def _on_quick_apply_clicked(self) -> None:
        code = self.quick_class_combo.currentData()
        if code is not None:
            self.apply_class_code(str(code))

    def _update_controls_state(self) -> None:
        has_feature = self._layer is not None and self._current_fid is not None
        self.btn_quick_apply.setEnabled(
            has_feature and self.quick_class_combo.count() > 0
        )
        self.btn_save.setEnabled(has_feature and self._dirty)
        self.btn_discard.setEnabled(has_feature and self._dirty)

    @staticmethod
    def _format_value(value) -> str:
        if value is None:
            return ""
        text = str(value)
        return "" if text == "NULL" else text

    @staticmethod
    def _convert_value(raw_text: str, field: QgsField):
        text = raw_text.strip()
        if text == "":
            return None

        ftype = field.type()
        if ftype in (QVariant.Int, QVariant.UInt, QVariant.LongLong, QVariant.ULongLong):
            try:
                return int(text)
            except ValueError as exc:
                raise ValueError(tr("Expected an integer ('{0}').").format(text)) from exc

        if ftype == QVariant.Double:
            try:
                return float(text.replace(",", "."))
            except ValueError as exc:
                raise ValueError(tr("Expected a decimal number ('{0}').").format(text)) from exc

        if ftype == QVariant.Bool:
            lowered = text.lower()
            if lowered in ("1", "true", "t", "si", "sí", "yes"):
                return True
            if lowered in ("0", "false", "f", "no"):
                return False
            raise ValueError(tr("Expected a boolean ('{0}').").format(text))

        return text
