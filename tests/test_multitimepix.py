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
    QgsSettings,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas
from types import SimpleNamespace
from unittest.mock import patch

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QToolBar

# Allow importing MultiTimePIX as a top-level package from its parent directory
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARENT_DIR = os.path.dirname(REPO_ROOT)
PKG_NAME = os.path.basename(REPO_ROOT)
if PARENT_DIR not in sys.path:
    sys.path.insert(0, PARENT_DIR)

MultiTimePIX = __import__(PKG_NAME)
from MultiTimePIX.core.field_series import build_field_series, subsequent_fields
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
from MultiTimePIX.ui.gee_auth_dialog import GEEAuthDialog
from MultiTimePIX.ui.gee_temporal_dialog import (
    GEETemporalAssetsDialog,
    GEETemporalLoadTask,
    add_gee_tile_layers,
    parse_rgb_bands,
)
from MultiTimePIX.ui.attribute_editor import SETTING_PROPAGATE, FieldEditorWidget
from MultiTimePIX.ui.help_panel import help_file_path
from MultiTimePIX.ui.highres_imagery_dialog import (
    SETTINGS_KEY_CUSTOM,
    HighResImageryDialog,
    load_custom_sources,
    load_highres_layers,
    validate_xyz_url,
)
from MultiTimePIX.ui.install_deps_dialog import find_missing_dependencies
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
        self._plugin_menu = QMenu("Plugins", self._main_window)
        self.toolbars = []
        self.toolbar_actions = []
        self.menu_actions = []

    def mainWindow(self):
        return self._main_window

    def mapCanvas(self):
        return self._canvas

    def pluginMenu(self):
        return self._plugin_menu

    def addToolBar(self, name):
        tb = QToolBar(name, self._main_window)
        self._main_window.addToolBar(tb)
        self.toolbars.append(tb)
        return tb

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
        self.assertEqual(len(plugin.actions), 5)
        self.assertIsNotNone(plugin.menu)
        self.assertIsNotNone(plugin.toolbar)
        self.assertEqual(len(plugin.toolbar.actions()), 5)
        self.assertTrue(plugin.actions[0].text().startswith("1."))
        self.assertTrue(plugin.actions[1].text().startswith("2."))
        self.assertTrue(plugin.actions[2].text().startswith("3."))
        self.assertTrue(plugin.actions[3].text().startswith("4."))
        self.assertTrue(plugin.actions[4].text().startswith("5."))

        plugin.run()
        self.assertIsNotNone(plugin.window)
        self.assertTrue(plugin.window.isVisible())

        plugin.unload()
        self.assertIsNone(plugin.window)
        self.assertIsNone(plugin.menu)
        self.assertIsNone(plugin.toolbar)
        self.assertEqual(len(plugin.actions), 0)
        iface.mainWindow().close()

    def test_highres_and_gee_temporal_modules(self):
        # Module 1: dependency check helper returns a list
        self.assertIsInstance(find_missing_dependencies(), list)

        # Module 2 & 4 dialogs instantiate cleanly
        auth_dlg = GEEAuthDialog()
        temp_dlg = GEETemporalAssetsDialog()
        self.assertFalse(hasattr(temp_dlg, "txt_project"))
        self.assertEqual(temp_dlg.txt_property.text(), "Year")
        self.assertEqual(temp_dlg.spin_t_start.value(), 1985)
        self.assertEqual(temp_dlg.spin_t_end.value(), 2026)
        self.assertEqual(parse_rgb_bands("swir1, nir, red"), ["swir1", "nir", "red"])

        # Module 4: contextual help panel, with an EN and ES file for every topic
        self.assertIsNotNone(temp_dlg.help_panel)
        self.assertEqual(temp_dlg.help_panel.current_topic, "overview")
        topics = {"overview", "asset", "property", "time_range", "bands",
                  "stretch", "prefix", "group", "loading"}
        for lang in ("en", "es"):
            for topic in topics:
                path = help_file_path("gee_temporal", topic, lang)
                self.assertIsNotNone(path, f"missing help {lang}/{topic}")
                self.assertIn(os.sep + lang + os.sep, path)
        temp_dlg.help_panel.show_topic("bands")
        self.assertIn("swir1", temp_dlg.help_panel.browser.toPlainText())
        self.assertIn(os.sep + "en" + os.sep, help_file_path("gee_temporal", "asset", "fr"))
        auth_dlg.close()
        temp_dlg.close()

        # Module 3: high-resolution basemap selection & XYZ loading
        hr_dlg = HighResImageryDialog()
        self.assertEqual(
            hr_dlg.selected_names(),
            ["Bing VirtualEarth", "Esri Satellite", "Google Satellite"],
        )
        hr_dlg.close()

        loaded_hr, failed_hr = load_highres_layers(
            ["Bing VirtualEarth", "Esri Satellite", "Google Satellite"]
        )
        self.assertEqual(failed_hr, [])
        self.assertEqual(len(loaded_hr), 3)
        self.assertEqual(
            [lyr.name() for lyr in loaded_hr],
            ["Bing VirtualEarth", "Esri Satellite", "Google Satellite"],
        )
        # Attribution and terms of use are stored in the layer metadata
        for lyr in loaded_hr:
            rights = " ".join(lyr.metadata().rights())
            self.assertTrue(rights, f"{lyr.name()} has no attribution")
            self.assertIn("http", rights)

        # Module 3: custom XYZ URL validation and persistence
        self.assertIsNone(validate_xyz_url("https://a.tile.example.org/{z}/{x}/{y}.png"))
        self.assertIsNone(validate_xyz_url("https://example.org/tiles/{q}.jpeg"))
        self.assertIsNotNone(validate_xyz_url(""))
        self.assertIsNotNone(validate_xyz_url("ftp://example.org/{z}/{x}/{y}.png"))
        self.assertIsNotNone(validate_xyz_url("https://example.org/{z}/{x}.png"))

        settings = QgsSettings()
        old_custom = settings.value(SETTINGS_KEY_CUSTOM, "")
        try:
            settings.setValue(SETTINGS_KEY_CUSTOM, "")
            custom_dlg = HighResImageryDialog()
            self.assertIsNotNone(
                custom_dlg.add_custom_source("My tiles", "ftp://bad/{z}/{x}/{y}")
            )
            self.assertIsNotNone(
                custom_dlg.add_custom_source("Google Satellite", "https://x/{z}/{x}/{y}")
            )
            self.assertIsNone(
                custom_dlg.add_custom_source(
                    "My tiles", "https://tiles.example.org/{z}/{x}/{y}.png", 18
                )
            )
            self.assertIn("My tiles", custom_dlg.selected_names())
            stored = load_custom_sources()
            self.assertEqual([s.name for s in stored], ["My tiles"])
            self.assertEqual(stored[0].zmax, 18)
            custom_dlg.remove_custom_source("My tiles")
            self.assertEqual(load_custom_sources(), [])
            custom_dlg.close()
        finally:
            settings.setValue(SETTINGS_KEY_CUSTOM, old_custom)

        # Module 4: GEE Temporal Asset task with mocked earthengine-api
        class _FakeFilter:
            @staticmethod
            def gte(prop, val):
                return ("gte", prop, val)

            @staticmethod
            def lte(prop, val):
                return ("lte", prop, val)

            @staticmethod
            def eq(prop, val):
                return ("eq", prop, val)

        class _FakeImage:
            def __init__(self, year_val):
                self._year_val = year_val

            def getMapId(self, vis_params):
                self._vis = vis_params
                return {
                    "tile_fetcher": SimpleNamespace(
                        url_format=f"https://earthengine.googleapis.com/v1/mock/{self._year_val}/tiles/{{z}}/{{x}}/{{y}}"
                    )
                }

        class _FakeCollection:
            def __init__(self, items):
                self._items = list(items)

            def filter(self, cond):
                op, _prop, val = cond
                if op == "gte":
                    return _FakeCollection([y for y in self._items if y >= val])
                if op == "lte":
                    return _FakeCollection([y for y in self._items if y <= val])
                if op == "eq":
                    return _FakeCollection([y for y in self._items if y == val])
                return self

            def aggregate_array(self, _prop):
                return SimpleNamespace(getInfo=lambda: list(self._items))

            def mosaic(self):
                return _FakeImage(self._items[0])

        fake_ee = SimpleNamespace(
            Initialize=lambda **kwargs: None,
            Filter=_FakeFilter,
            ImageCollection=lambda asset_id: _FakeCollection([1984, 1985, 1986, 2027]),
        )

        with patch.dict(sys.modules, {"ee": fake_ee}):
            task = GEETemporalLoadTask(
                asset_id="projects/ee-yury/assets/Maure/mosaics",
                prop_name="Year",
                t_start=1985,
                t_end=2026,
                bands=["swir1", "nir", "red"],
                vmin=2000.0,
                vmax=5000.0,
                prefix="Mosaic",
                project_id="ee-yury",
            )
            self.assertTrue(task.run())
            self.assertEqual(
                [name for name, _url in task.layer_specs],
                ["Mosaic_1985", "Mosaic_1986"],
            )
            loaded_gee, failed_gee = add_gee_tile_layers(
                task.layer_specs, group_name="GEE: Mosaic"
            )
            self.assertEqual(failed_gee, [])
            self.assertEqual(
                [lyr.name() for lyr in loaded_gee],
                ["Mosaic_1985", "Mosaic_1986"],
            )

    def test_series_detection(self):
        names = ["id", "yea2000", "yea2001", "yea2003", "year1", "year2", "year10",
                 "month01", "month2", "obs", "area2"]
        series = build_field_series(names)
        self.assertEqual(series["yea"], ["yea2000", "yea2001", "yea2003"])
        self.assertEqual(series["year"], ["year1", "year2", "year10"])
        self.assertEqual(series["month"], ["month01", "month2"])
        self.assertNotIn("area", series)
        self.assertEqual(subsequent_fields("yea2001", names), ["yea2003"])
        self.assertEqual(subsequent_fields("obs", names), [])
        self.assertEqual(subsequent_fields("month01", names, allowed_prefix="yea"), [])

    def test_series_propagation_in_editor(self):
        uri = ("Point?crs=EPSG:4326&field=id:double&field=obs:string"
               + "".join(f"&field=yea{y}:integer" for y in range(2000, 2006))
               + "".join(f"&field=month{m}:integer" for m in range(1, 4)))
        layer = QgsVectorLayer(uri, "lulc_points", "memory")
        self.assertTrue(layer.isValid())
        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
        feat["id"] = 1.0
        layer.dataProvider().addFeatures([feat])
        fid = next(layer.getFeatures()).id()

        settings = QgsSettings()
        old_propagate = settings.value(SETTING_PROPAGATE, True, type=bool)
        editor = FieldEditorWidget()
        try:
            editor.chk_propagate.setChecked(True)
            editor.set_protected_fields(["id"])
            editor.load_feature(layer, fid)
            self.assertTrue(editor.set_selected_series_prefix("yea"))

            def select(field):
                editor.fields_table.clearSelection()
                editor.fields_table.selectRow(editor._row_of_field(field))

            def values(prefix, rng):
                return [editor._edited_values[f"{prefix}{n}"] for n in rng]

            select("yea2000")
            editor.apply_class_code("3")
            self.assertEqual(values("yea", range(2000, 2006)), ["3"] * 6)

            select("yea2003")
            editor.apply_class_code("5")
            self.assertEqual(values("yea", range(2000, 2006)), ["3", "3", "3", "5", "5", "5"])

            # Other series (not selected) and non-series fields are untouched
            select("month1")
            editor.apply_class_code("7")
            self.assertEqual(values("month", range(1, 4)), ["7", "", ""])
            self.assertEqual(editor._edited_values["obs"], "")
            self.assertEqual(editor._edited_values["id"], "1.0")

            # Manual cell edit propagates; emptying a cell does not
            row = editor._row_of_field("yea2004")
            editor.fields_table.item(row, 1).setText("8")
            self.assertEqual(values("yea", range(2003, 2006)), ["5", "8", "8"])
            editor.fields_table.item(row, 1).setText("")
            self.assertEqual(values("yea", range(2004, 2006)), ["", "8"])

            # With propagation off only the edited field changes
            editor.chk_propagate.setChecked(False)
            select("yea2001")
            editor.apply_class_code("9")
            self.assertEqual(values("yea", range(2000, 2004)), ["3", "9", "3", "5"])

            self.assertTrue(editor.save_changes())
            saved = layer.getFeature(fid)
            self.assertEqual([saved[f"yea{y}"] for y in range(2000, 2006)], [3, 9, 3, 5, None, 8])
            self.assertEqual(saved["id"], 1.0)
        finally:
            editor.close()
            settings.setValue(SETTING_PROPAGATE, old_propagate)

    def test_publication_requirements_and_i18n(self):
        issues = validate_repository_ready(REPO_ROOT)
        self.assertEqual(issues, [])

        settings = QgsSettings()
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
