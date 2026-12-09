# -*- coding: utf-8 -*-
"""Vertical field editor panel for coding attributes of QGIS point layers."""

import hashlib
from typing import Dict, Iterable, List, Optional, Set, Tuple

from qgis.core import QgsFeature, QgsField, QgsFields, QgsSettings, QgsVectorLayer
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

from ..core.field_series import (
    build_field_series,
    describe_series,
    series_prefix_of,
    subsequent_fields,
)
from ..core.i18n import tr
from .legend_panel import LegendEntry

SETTING_PROPAGATE = "MultiTimePIX/editor/propagate_series"
SETTING_SERIES_PREFIX = "MultiTimePIX/editor/series_prefix/"
ALL_SERIES = ""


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
        self._protected_fields: Set[str] = set()
        self._series: Dict[str, List[str]] = {}
        self._suppress_series_signal = False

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

        # Propagation of a class to the later fields of the same series
        propagate_row = QHBoxLayout()
        propagate_row.setSpacing(4)
        self.chk_propagate = QCheckBox(tr("Propagate to later fields"), group)
        self.chk_propagate.setToolTip(
            tr(
                "When a class is assigned to a field of the selected series, copy it to "
                "all later fields of that series (never to earlier ones)."
            )
        )
        self.chk_propagate.setChecked(
            QgsSettings().value(SETTING_PROPAGATE, True, type=bool)
        )
        self.chk_propagate.toggled.connect(self._on_propagate_toggled)
        propagate_row.addWidget(self.chk_propagate)

        propagate_row.addWidget(QLabel(tr("Series:"), group))
        self.series_combo = QComboBox(group)
        self.series_combo.setToolTip(
            tr(
                "Fields whose name is this prefix followed by a number "
                "(e.g. yea2000, yea2001...). Other fields are only edited manually."
            )
        )
        self.series_combo.currentIndexChanged.connect(self._on_series_changed)
        propagate_row.addWidget(self.series_combo, 1)
        layout.addLayout(propagate_row)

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
        self._refresh_series()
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

        layer_changed = self._layer is None or self._layer.id() != layer.id()
        if layer_changed:
            self._layer = layer

        new_names = [f.name() for f in layer.fields()]
        fields_changed = new_names != self._field_names
        self._field_names = new_names
        if layer_changed or fields_changed:
            self._refresh_series()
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
        """Apply a class code to the selected field rows.

        With propagation enabled, the code is also copied to the later fields of the
        selected series, starting from the earliest selected field of that series.
        """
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

        selected_fields: List[str] = []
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
                selected_fields.append(field_name)
        finally:
            self._suppress_table_signal = False

        propagated, skipped = self._propagate_from(selected_fields, code)

        self._dirty = True
        self._update_controls_state()
        self._show_assign_status(code, selected_fields, propagated, skipped)

        # Advance to next field when editing row-by-row without propagation
        if len(selected_rows) == 1 and not self._propagation_applies(selected_fields[:1]):
            next_row = selected_rows[0] + 1
            if next_row < self.fields_table.rowCount():
                self.fields_table.selectRow(next_row)

    # ------------------------------------------------------------------
    # Series propagation
    # ------------------------------------------------------------------
    def set_protected_fields(self, field_names: Iterable[Optional[str]]) -> None:
        """Fields that propagation must never modify (e.g. the navigation ID field)."""
        self._protected_fields = {name for name in field_names if name}

    def propagation_enabled(self) -> bool:
        return self.chk_propagate.isChecked()

    def selected_series_prefix(self) -> str:
        """Selected series prefix, or ALL_SERIES ("") for every detected series."""
        data = self.series_combo.currentData()
        return data if isinstance(data, str) else ALL_SERIES

    def set_selected_series_prefix(self, prefix: str) -> bool:
        idx = self.series_combo.findData(prefix)
        if idx < 0:
            return False
        self.series_combo.setCurrentIndex(idx)
        return True

    def propagation_targets(self, field_name: str) -> List[str]:
        """Later fields of ``field_name``'s series that propagation would modify."""
        if not self.propagation_enabled() or self._layer is None:
            return []
        if field_name in self._protected_fields:
            return []
        targets = subsequent_fields(
            field_name,
            self._field_names,
            exclude=self._protected_fields,
            allowed_prefix=self.selected_series_prefix() or None,
        )
        return [name for name in targets if self._is_field_writable(name)]

    def _propagation_applies(self, field_names: List[str]) -> bool:
        return any(self.propagation_targets(name) for name in field_names)

    def _propagate_from(
        self, edited_fields: List[str], code: str
    ) -> Tuple[List[str], List[str]]:
        """Copy ``code`` to later fields of each series touched by ``edited_fields``.

        Returns (propagated_fields, skipped_fields_with_invalid_type).
        """
        if not code.strip() or not self.propagation_enabled() or self._layer is None:
            return [], []

        # Earliest edited field per series
        earliest: Dict[str, str] = {}
        for name in edited_fields:
            prefix = series_prefix_of(name, self._series)
            if prefix is None:
                continue
            order = self._series[prefix]
            if prefix not in earliest or order.index(name) < order.index(earliest[prefix]):
                earliest[prefix] = name

        fields = self._layer.fields()
        propagated: List[str] = []
        skipped: List[str] = []
        already = set(edited_fields)
        self._suppress_table_signal = True
        try:
            for start_field in earliest.values():
                for target in self.propagation_targets(start_field):
                    if target in already:
                        continue
                    field = fields.field(fields.indexOf(target))
                    try:
                        self._convert_value(code, field)
                    except ValueError:
                        skipped.append(target)
                        continue
                    self._set_field_value(target, code)
                    propagated.append(target)
        finally:
            self._suppress_table_signal = False
        return propagated, skipped

    def _set_field_value(self, field_name: str, code: str) -> None:
        self._edited_values[field_name] = code
        row = self._row_of_field(field_name)
        if row < 0:
            return
        val_item = self.fields_table.item(row, 1)
        if val_item is not None:
            val_item.setText(code)
        self._update_row_legend_badge(row, code)

    def _row_of_field(self, field_name: str) -> int:
        for row in range(self.fields_table.rowCount()):
            item = self.fields_table.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == field_name:
                return row
        return -1

    def _is_field_writable(self, field_name: str) -> bool:
        if self._layer is None:
            return False
        fields = self._layer.fields()
        idx = fields.indexOf(field_name)
        if idx < 0:
            return False
        return fields.fieldOrigin(idx) in (QgsFields.OriginProvider, QgsFields.OriginEdit)

    def _show_assign_status(
        self,
        code: str,
        edited_fields: List[str],
        propagated: List[str],
        skipped: List[str],
    ) -> None:
        if not edited_fields:
            return
        if propagated:
            msg = tr("Class {0} assigned to {1} and propagated to {2} field(s) ({3}–{4}). Unsaved.").format(
                code, ", ".join(edited_fields), len(propagated), propagated[0], propagated[-1]
            )
        else:
            msg = tr("Class {0} assigned to {1}. Unsaved.").format(code, ", ".join(edited_fields))
        if skipped:
            msg += " " + tr("Skipped (invalid type): {0}").format(", ".join(skipped))
        self.lbl_status.setText(msg)

    def _refresh_series(self) -> None:
        """Rebuild the series selector from the current layer fields."""
        self._series = build_field_series(self._field_names)
        self._suppress_series_signal = True
        try:
            self.series_combo.clear()
            self.series_combo.addItem(tr("All series"), ALL_SERIES)
            for prefix in sorted(self._series):
                self.series_combo.addItem(
                    describe_series(prefix, self._series[prefix]), prefix
                )

            saved = None
            if self._layer is not None:
                saved = QgsSettings().value(self._series_setting_key(), None)
            if saved is not None and self.series_combo.findData(str(saved)) >= 0:
                self.series_combo.setCurrentIndex(self.series_combo.findData(str(saved)))
            elif len(self._series) == 1:
                self.series_combo.setCurrentIndex(1)
            else:
                self.series_combo.setCurrentIndex(0)
        finally:
            self._suppress_series_signal = False
        self.series_combo.setEnabled(bool(self._series) and self.chk_propagate.isChecked())

    def _series_setting_key(self) -> str:
        source = self._layer.source() if self._layer is not None else ""
        digest = hashlib.md5(source.encode("utf-8")).hexdigest()
        return SETTING_SERIES_PREFIX + digest

    def _on_series_changed(self, _index: int) -> None:
        if self._suppress_series_signal or self._layer is None:
            return
        QgsSettings().setValue(self._series_setting_key(), self.selected_series_prefix())

    def _on_propagate_toggled(self, checked: bool) -> None:
        QgsSettings().setValue(SETTING_PROPAGATE, bool(checked))
        self.series_combo.setEnabled(bool(self._series) and checked)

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
        # An emptied cell never propagates
        propagated, skipped = self._propagate_from([field_name], text) if text else ([], [])
        if propagated or skipped:
            self._show_assign_status(text, [field_name], propagated, skipped)
        else:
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
