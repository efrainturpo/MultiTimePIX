# -*- coding: utf-8 -*-
"""Integration and unit tests for the MultiTimePIX QGIS plugin."""

import gc
import os
import sys
import tempfile
import unittest

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QCoreApplication, QSettings, Qt
from qgis.PyQt.QtWidgets import QMainWindow

# Allow importing MultiTimePIX as a top-level package from its parent directory
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARENT_DIR = os.path.dirname(REPO_ROOT)
PKG_NAME = os.path.basename(REPO_ROOT)
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

MultiTimePIX = __import__(PKG_NAME)
from MultiTimePIX.core.grid_utils import GRID_PRESETS, compute_auto_grid
from MultiTimePIX.core.layer_utils import (
    find_nearest_point_feature,
    format_pixel_values,
    get_overlay_vector_layers,
    get_point_layers,
    get_raster_layers,
    sample_raster_at_point,
    transform_point,
)
from MultiTimePIX.scripts.validate_plugin import validate_repository_ready
from MultiTimePIX.ui.legend_panel import LegendEntry
from MultiTimePIX.ui.main_window import MultiTimePIXWindow


def _create_test_geotiff(
    path: str, fill_value: float, origin_x: float = 0.0, origin_y: float = 10.0
) -> None:
    gdal.UseExceptions()
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(path, 20, 20, 2, gdal.GDT_Float32)
    ds.SetGeoTransform((origin_x, 0.5, 0.0, origin_y, 0.0, -0.5))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    for band_idx in (1, 2):
        band = ds.GetRasterBand(band_idx)
        arr = np.full((20, 20), fill_value * band_idx, dtype=np.float32)
        arr[0, 0] = fill_value * band_idx + 1.0
        band.WriteArray(arr)
        band.ComputeStatistics(False)
    ds.FlushCache()
    ds = None


class _FakeIface:
    """Minimal QgisInterface stub for plugin lifecycle and window tests."""

    def __init__(self):
        self._main_window = QMainWindow()
        self._canvas = QgsMapCanvas(self._main_window)
        self._canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self._canvas.setExtent(QgsRectangle(0.0, 0.0, 10.0, 10.0))
        self.toolbar_actions = []
        self.menu_actions = []

    def mainWindow(self):
        return self._main_window

    def mapCanvas(self):
        return self._canvas

    def addToolBarIcon(self, action):
        self.toolbar_actions.append(action)

    def removeToolBarIcon(self, action):
        if action in self.toolbar_actions:
            self.toolbar_actions.remove(action)

    def addPluginToMenu(self, menu, action):
        self.menu_actions.append((menu, action))

    def removePluginMenu(self, menu, action):
        self.menu_actions = [
            item for item in self.menu_actions if item != (menu, action)
        ]


class TestMultiTimePIX(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._qgs_config_dir = tempfile.TemporaryDirectory()
        cls.qgs = QgsApplication([], True, cls._qgs_config_dir.name)
        cls.qgs.initQgis()

    @classmethod
    def tearDownClass(cls):
        QgsProject.instance().clear()
        cls.qgs.exitQgis()
        cls._qgs_config_dir.cleanup()

    def setUp(self):
        QgsProject.instance().clear()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tif1_path = os.path.join(self._tmpdir.name, "img_2024.tif")
        self.tif2_path = os.path.join(self._tmpdir.name, "img_2025.tif")
        _create_test_geotiff(self.tif1_path, fill_value=10.0)
        _create_test_geotiff(self.tif2_path, fill_value=25.0)

        self.r1 = QgsRasterLayer(self.tif1_path, "Imagen 2024")
        self.r2 = QgsRasterLayer(self.tif2_path, "Imagen 2025")
        self.assertTrue(self.r1.isValid())
        self.assertTrue(self.r2.isValid())

        self.pts = QgsVectorLayer(
            "Point?crs=EPSG:4326&field=id:integer&field=nombre:string&field=year1981:integer&field=year1982:integer&field=year1983:integer",
            "Puntos Muestreo",
            "memory",
        )
        self.assertTrue(self.pts.isValid())
        f1 = QgsFeature(self.pts.fields())
        f1.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(2.5, 5.5)))
        f1.setAttributes([101, "Parcela A", 1, 1, 2])
        f2 = QgsFeature(self.pts.fields())
        f2.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(7.5, 2.5)))
        f2.setAttributes([102, "Parcela B", 3, 3, 3])
        self.pts.dataProvider().addFeatures([f1, f2])
        self.pts.updateExtents()

        self.poly = QgsVectorLayer("Polygon?crs=EPSG:4326", "Area Estudio", "memory")
        self.assertTrue(self.poly.isValid())

        proj = QgsProject.instance()
        proj.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        proj.addMapLayers([self.r1, self.r2, self.pts, self.poly])

    def tearDown(self):
        self.r1 = None
        self.r2 = None
        self.pts = None
        self.poly = None
        QgsProject.instance().clear()
        QgsApplication.processEvents()
        gc.collect()
        self._tmpdir.cleanup()

    def test_grid_utils(self):
        self.assertEqual(compute_auto_grid(1), (1, 1))
        self.assertEqual(compute_auto_grid(2), (1, 2))
        self.assertEqual(compute_auto_grid(4), (2, 2))
        self.assertEqual(compute_auto_grid(6), (2, 3))
        self.assertEqual(compute_auto_grid(9), (3, 3))
        self.assertIn("2x2", GRID_PRESETS)

    def test_layer_discovery_and_sampling(self):
        rasters = get_raster_layers()
        points = get_point_layers()
        overlays = get_overlay_vector_layers()

        self.assertEqual([r.name() for r in rasters], ["Imagen 2024", "Imagen 2025"])
        self.assertEqual([p.name() for p in points], ["Puntos Muestreo"])
        self.assertEqual([o.name() for o in overlays], ["Area Estudio"])

        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        vals_r1 = sample_raster_at_point(self.r1, QgsPointXY(2.5, 5.5), crs_4326)
        vals_r2 = sample_raster_at_point(self.r2, QgsPointXY(2.5, 5.5), crs_4326)
        self.assertIsNotNone(vals_r1)
        self.assertAlmostEqual(vals_r1[1], 10.0)
        self.assertAlmostEqual(vals_r1[2], 20.0)
        self.assertAlmostEqual(vals_r2[1], 25.0)
        self.assertAlmostEqual(vals_r2[2], 50.0)
        self.assertIn("B1: 10", format_pixel_values(vals_r1))

        outside = sample_raster_at_point(self.r1, QgsPointXY(99.0, 99.0), crs_4326)
        self.assertIsNone(outside)

        nearest = find_nearest_point_feature(
            self.pts, QgsPointXY(2.6, 5.6), crs_4326, search_radius_map_units=0.5
        )
        self.assertIsNotNone(nearest)
        self.assertEqual(nearest["nombre"], "Parcela A")

        # Transform round-trip sanity check
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        pt_3857 = transform_point(QgsPointXY(2.5, 5.5), crs_4326, crs_3857)
        pt_back = transform_point(pt_3857, crs_3857, crs_4326)
        self.assertAlmostEqual(pt_back.x(), 2.5, places=5)
        self.assertAlmostEqual(pt_back.y(), 5.5, places=5)

    def test_window_sync_and_point_browser(self):
        iface = _FakeIface()
        win = MultiTimePIXWindow(iface)
        try:
            self.assertEqual(len(win._panels), 2)
            self.assertEqual(win._panels[0].selected_raster_id(), self.r1.id())
            self.assertEqual(win._panels[1].selected_raster_id(), self.r2.id())

            # Test extent sync across panels
            target_ext = QgsRectangle(1.0, 1.0, 4.0, 4.0)
            win._panels[0].canvas.setExtent(target_ext)
            QgsApplication.processEvents()
            synced_ext = win._panels[1].canvas.extent()
            self.assertAlmostEqual(synced_ext.center().x(), target_ext.center().x(), places=4)
            self.assertAlmostEqual(synced_ext.center().y(), target_ext.center().y(), places=4)

            # Verify single unified right panel, no points list table, and consecutive ID navigation
            self.assertEqual(win._main_splitter.count(), 2)
            self.assertFalse(hasattr(win.point_browser, "pixel_table"))
            self.assertFalse(hasattr(win.point_browser, "points_table"))
            self.assertEqual(win.point_browser.selected_display_field(), "id")
            self.assertEqual(win.point_browser.total_features(), 2)

            # Consecutive forward stepping: first point (101) -> second point (102)
            win.point_browser.select_next_point()
            QgsApplication.processEvents()
            self.assertEqual(win.point_browser.current_display_value(), "101")
            self.assertEqual(win.point_browser.count_label.text(), "1 / 2")

            win.point_browser.select_next_point()
            QgsApplication.processEvents()
            self.assertEqual(win.point_browser.current_display_value(), "102")
            self.assertEqual(win.point_browser.count_label.text(), "2 / 2")

            win.point_browser.select_previous_point()
            QgsApplication.processEvents()
            self.assertEqual(win.point_browser.current_display_value(), "101")

            # Jump directly by integer ID value
            self.assertTrue(win.point_browser.select_feature_by_value("102", emit_signal=True))
            QgsApplication.processEvents()

            self.assertEqual(win.field_editor.fields_table.rowCount(), 5)
            self.assertEqual(win.field_editor.fields_table.item(2, 0).text(), "year1981")
            self.assertEqual(win.field_editor.fields_table.item(2, 1).text(), "3")
            self.assertIn("B1: 10", win._panels[0].pixel_label.text())
            self.assertIn("B1: 25", win._panels[1].pixel_label.text())

            # Test legend update + applying a class code to year1981 and saving
            win.legend_panel.set_entries(
                [
                    LegendEntry("1", "Forest", "#16a34a"),
                    LegendEntry("4", "Urban", "#dc2626"),
                ],
                persist=False,
            )
            win.field_editor.fields_table.selectRow(2)  # year1981
            win.legend_panel.classActivated.emit("4")
            self.assertEqual(win.field_editor.fields_table.item(2, 1).text(), "4")
            self.assertEqual(win.field_editor.fields_table.item(2, 2).text(), "Urban")
            self.assertTrue(win.field_editor.save_changes())

            saved_fid = win.point_browser.current_selected_fid()
            updated_feat = self.pts.getFeature(saved_fid)
            self.assertEqual(updated_feat["year1981"], 4)

            # Test adding and removing panels
            win.add_panel()
            self.assertEqual(len(win._panels), 3)
            win.remove_panel(win._panels[-1])
            self.assertEqual(len(win._panels), 2)

            # Test inspect tool click near Parcela A at full extent loads it into FieldEditor
            win.zoom_to_full_extent()
            QgsApplication.processEvents()
            win._on_panel_point_inspected(win._panels[0], QgsPointXY(2.55, 5.45))
            self.assertEqual(win.field_editor.fields_table.item(1, 1).text(), "Parcela A")
        finally:
            win.close()
            win.cleanup()
            win.deleteLater()
            iface.mainWindow().close()
            QgsApplication.processEvents()

    def test_plugin_lifecycle(self):
        iface = _FakeIface()
        plugin = MultiTimePIX.classFactory(iface)
        plugin.initGui()
        self.assertEqual(len(iface.toolbar_actions), 1)
        self.assertEqual(len(iface.menu_actions), 1)

        plugin.run()
        self.assertIsNotNone(plugin.window)
        self.assertTrue(plugin.window.isVisible())

        plugin.unload()
        self.assertIsNone(plugin.window)
        self.assertEqual(len(iface.toolbar_actions), 0)
        self.assertEqual(len(iface.menu_actions), 0)
        iface.mainWindow().close()

    def test_publication_requirements_and_i18n(self):
        issues = validate_repository_ready(REPO_ROOT)
        self.assertEqual(issues, [])

        settings = QSettings()
        prev_locale = settings.value("locale/userLocale")
        settings.setValue("locale/userLocale", "es_PE")
        iface = _FakeIface()
        plugin = MultiTimePIX.classFactory(iface)
        try:
            self.assertIsNotNone(plugin.translator)
            self.assertEqual(
                QCoreApplication.translate("MultiTimePIX", "Point Field Editor"),
                "Editor de campos del punto",
            )
            self.assertEqual(
                QCoreApplication.translate("MultiTimePIX", "Legend (ID, Class, Color)"),
                "Leyenda (ID, Clase, Color)",
            )
        finally:
            plugin.unload()
            iface.mainWindow().close()
            if prev_locale is None:
                settings.remove("locale/userLocale")
            else:
                settings.setValue("locale/userLocale", prev_locale)


if __name__ == "__main__":
    unittest.main(verbosity=2)
