# -*- coding: utf-8 -*-
"""Legend panel (ID, Class, Color) for MultiTimePIX point attribute coding."""

import json
from dataclasses import dataclass
from typing import Dict, List, Optional

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr

DEFAULT_PALETTE = [
    "#16a34a",  # Bosque / Vegetación
    "#eab308",  # Cultivo / Pasto
    "#2563eb",  # Agua
    "#dc2626",  # Urbano / Construido
    "#f97316",  # Suelo desnudo
    "#8b5cf6",  # Humedal
    "#06b6d4",  # Otros
    "#64748b",  # Sin clase
]


@dataclass
class LegendEntry:
    """Single legend class entry mapping a class code to name and color."""

    code: str
    label: str
    color: str


class LegendPanelWidget(QWidget):
    """Editable legend table with (ID, Clase, Color) and quick-apply actions."""

    legendChanged = pyqtSignal()
    classActivated = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._suppress_item_signal = False
        self._entries: List[LegendEntry] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        group = QGroupBox(tr("Legend (ID, Class, Color)"), self)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        # Toolbar row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)

        self.btn_add = QToolButton(group)
        self.btn_add.setText(tr("+ Class"))
        self.btn_add.setToolTip(tr("Add a new class to the legend"))
        self.btn_add.clicked.connect(self.add_entry)
        btn_row.addWidget(self.btn_add)

        self.btn_remove = QToolButton(group)
        self.btn_remove.setText("−")
        self.btn_remove.setToolTip(tr("Remove selected class"))
        self.btn_remove.clicked.connect(self.remove_selected_entry)
        btn_row.addWidget(self.btn_remove)

        btn_row.addStretch(1)

        self.btn_import = QToolButton(group)
        self.btn_import.setText(tr("Load"))
        self.btn_import.setToolTip(tr("Load legend from a JSON file"))
        self.btn_import.clicked.connect(self.import_json_dialog)
        btn_row.addWidget(self.btn_import)

        self.btn_export = QToolButton(group)
        self.btn_export.setText(tr("Save"))
        self.btn_export.setToolTip(tr("Export legend to a JSON file"))
        self.btn_export.clicked.connect(self.export_json_dialog)
        btn_row.addWidget(self.btn_export)

        layout.addLayout(btn_row)

        # Legend table
        self.table = QTableWidget(group)
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels([tr("ID"), tr("Class"), tr("Color")])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents
        )
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        layout.addWidget(self.table, 1)

        # Quick apply button
        self.btn_apply_class = QPushButton(tr("Apply class to selected field"), group)
        self.btn_apply_class.setToolTip(
            tr("Assign the selected class ID (or double-click row) to the active editor field")
        )
        self.btn_apply_class.clicked.connect(self._emit_active_class)
        layout.addWidget(self.btn_apply_class)

        root.addWidget(group)

        self.load_from_project()

    def entries(self) -> List[LegendEntry]:
        return list(self._entries)

    def lookup_map(self) -> Dict[str, LegendEntry]:
        """Return a mapping from trimmed string class ID to LegendEntry."""
        return {e.code.strip(): e for e in self._entries if e.code.strip()}

    def set_entries(self, entries: List[LegendEntry], persist: bool = True) -> None:
        self._entries = [LegendEntry(e.code, e.label, e.color) for e in entries]
        self._rebuild_table()
        if persist:
            self.save_to_project()
        self.legendChanged.emit()

    def add_entry(self) -> None:
        next_num = self._next_numeric_id()
        color = DEFAULT_PALETTE[len(self._entries) % len(DEFAULT_PALETTE)]
        self._entries.append(
            LegendEntry(code=str(next_num), label=tr("Class {0}").format(next_num), color=color)
        )
        self._rebuild_table()
        self.table.selectRow(len(self._entries) - 1)
        self.save_to_project()
        self.legendChanged.emit()

    def remove_selected_entry(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        del self._entries[row]
        self._rebuild_table()
        self.save_to_project()
        self.legendChanged.emit()

    def save_to_project(self) -> None:
        payload = [
            {"id": e.code, "clase": e.label, "color": e.color}
            for e in self._entries
        ]
        QgsProject.instance().writeEntry(
            "MultiTimePIX", "legend_json", json.dumps(payload, ensure_ascii=False)
        )

    def load_from_project(self) -> None:
        raw, ok = QgsProject.instance().readEntry("MultiTimePIX", "legend_json", "")
        if ok and raw:
            try:
                data = json.loads(raw)
                loaded = [
                    LegendEntry(
                        code=str(item.get("id", "")),
                        label=str(item.get("clase", "")),
                        color=str(item.get("color", "#64748b")),
                    )
                    for item in data
                    if isinstance(item, dict)
                ]
                self.set_entries(loaded, persist=False)
                return
            except Exception:
                pass

        # Default starter legend when project has none saved
        self.set_entries(
            [
                LegendEntry("1", tr("Forest"), "#16a34a"),
                LegendEntry("2", tr("Agriculture"), "#eab308"),
                LegendEntry("3", tr("Water"), "#2563eb"),
                LegendEntry("4", tr("Urban"), "#dc2626"),
            ],
            persist=False,
        )

    def import_json_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Load legend"), "", tr("JSON files (*.json)")
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, list):
                raise ValueError(tr("The JSON file must contain a list of classes."))
            loaded = [
                LegendEntry(
                    code=str(item.get("id", "")),
                    label=str(item.get("clase", item.get("class", item.get("label", "")))),
                    color=str(item.get("color", "#64748b")),
                )
                for item in data
                if isinstance(item, dict)
            ]
            self.set_entries(loaded, persist=True)
        except Exception as exc:
            QMessageBox.warning(
                self, tr("Error loading legend"), tr("Could not read file:\n{0}").format(exc)
            )

    def export_json_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save legend"), "multitimepix_legend.json", tr("JSON files (*.json)")
        )
        if not path:
            return
        try:
            payload = [
                {"id": e.code, "clase": e.label, "color": e.color}
                for e in self._entries
            ]
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
        except Exception as exc:
            QMessageBox.warning(
                self, tr("Error saving legend"), tr("Could not write file:\n{0}").format(exc)
            )

    def _next_numeric_id(self) -> int:
        used = set()
        for entry in self._entries:
            try:
                used.add(int(entry.code.strip()))
            except ValueError:
                pass
        candidate = 1
        while candidate in used:
            candidate += 1
        return candidate

    def _rebuild_table(self) -> None:
        self._suppress_item_signal = True
        try:
            self.table.setRowCount(len(self._entries))
            for row_idx, entry in enumerate(self._entries):
                id_item = QTableWidgetItem(entry.code)
                id_item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row_idx, 0, id_item)

                label_item = QTableWidgetItem(entry.label)
                self.table.setItem(row_idx, 1, label_item)

                color_btn = QToolButton(self.table)
                color_btn.setAutoRaise(False)
                color_btn.setToolTip(tr("Click to change color"))
                color_btn.setProperty("legend_row", row_idx)
                self._apply_color_button_style(color_btn, entry.color)
                color_btn.clicked.connect(self._on_color_button_clicked)
                self.table.setCellWidget(row_idx, 2, color_btn)
        finally:
            self._suppress_item_signal = False

    def _apply_color_button_style(self, button: QToolButton, color_hex: str) -> None:
        pix = QPixmap(18, 14)
        qcolor = QColor(color_hex)
        if not qcolor.isValid():
            qcolor = QColor("#64748b")
        pix.fill(qcolor)
        button.setIcon(QIcon(pix))
        button.setText(f" {qcolor.name()}")
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

    def _on_color_button_clicked(self) -> None:
        btn = self.sender()
        if btn is None:
            return
        row_idx = btn.property("legend_row")
        if row_idx is None or row_idx < 0 or row_idx >= len(self._entries):
            return
        initial = QColor(self._entries[row_idx].color)
        chosen = QColorDialog.getColor(
            initial if initial.isValid() else QColor("#16a34a"),
            self,
            tr("Color for class '{0}'").format(self._entries[row_idx].label),
        )
        if chosen.isValid():
            self._entries[row_idx].color = chosen.name()
            self._apply_color_button_style(btn, chosen.name())
            self.save_to_project()
            self.legendChanged.emit()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._suppress_item_signal:
            return
        row = item.row()
        col = item.column()
        if row < 0 or row >= len(self._entries):
            return
        if col == 0:
            self._entries[row].code = item.text().strip()
        elif col == 1:
            self._entries[row].label = item.text().strip()
        self.save_to_project()
        self.legendChanged.emit()

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        if col == 2:
            return
        if 0 <= row < len(self._entries):
            code = self._entries[row].code.strip()
            if code:
                self.classActivated.emit(code)

    def _emit_active_class(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._entries):
            code = self._entries[row].code.strip()
            if code:
                self.classActivated.emit(code)
