# -*- coding: utf-8 -*-
"""Custom PyQGIS map tools for MultiTimePIX panels."""

from qgis.core import QgsPointXY
from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import Qt, pyqtSignal


class InspectMapTool(QgsMapToolEmitPoint):
    """Map tool that emits inspected map coordinates on left-click."""

    pointInspected = pyqtSignal(QgsPointXY)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setCursor(Qt.CrossCursor)
        self.canvasClicked.connect(self._on_canvas_clicked)

    def _on_canvas_clicked(self, point: QgsPointXY, button):
        if button == Qt.LeftButton:
            self.pointInspected.emit(QgsPointXY(point))
