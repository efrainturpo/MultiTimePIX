# MultiTimePIX — Multi-Temporal GEE, High-Res Basemaps & Multi-Panel Point Coding Plugin for QGIS

**MultiTimePIX** is a **QGIS 3 (≥ 3.22)** PyQGIS plugin licensed under **GPL-2.0-or-later** designed for multi-temporal satellite imagery visual inspection, high-resolution basemap comparison, and point attribute coding.

![MultiTimePIX Multi-Panel Viewer in QGIS](docs/multitimepix_preview.jpg)

*Example workflow in QGIS: 3×4 synchronized multi-panel grid comparing annual Google Earth Engine mosaics (`Mosaic_2000`–`Mosaic_2010`) alongside `Google Satellite` (`#12`), while stepping consecutively through point sample `26 / 145` and coding multi-year fields (`yea2000`–`yea2010`) with the customizable class legend.*

## Ordered Modules (1 → 5)

1. **Install Python Dependencies (`resources/python.png`)**:
   - Checks required Python libraries (`earthengine-api`) and launches an integrated `pip` console installer targeting QGIS's Python environment.
2. **Authenticate Google Earth Engine (`resources/gee.png`)**:
   - Configures your Gmail account and Google Cloud Project ID and performs OAuth authentication (`ee.Authenticate()` + `ee.Initialize()`) in a background `QgsTask`.
3. **Load High-Resolution Imagery (`resources/highres.svg`)**:
   - Selectable loader to add **Bing VirtualEarth**, **Esri Satellite**, and **Google Satellite** XYZ tile layers directly into QGIS for reference comparison.
   - Each layer is loaded with its provider attribution and a link to the provider's terms of use (stored in *Layer Properties → Metadata*).
   - **Custom XYZ sources**: add your own tile URL (`{x}`, `{y}`, `{z}` or `{q}` placeholders) and maximum zoom; custom sources are saved in the QGIS user profile.
   - > **Terms of use notice:** Bing, Esri and Google basemaps are third-party services subject to each provider's terms. MultiTimePIX only adds the tile URL to QGIS; you are responsible for using these services in compliance with their terms.
4. **Load GEE Temporal Imagery Asset (`resources/gee_temporal.svg`)**:
   - Loads multi-temporal mosaics from any Google Earth Engine `ImageCollection` (e.g. `projects/ee-yury/assets/Maure/mosaics`) filtered by an integer property (e.g. `Year`, `Tstart=1985`, `Tend=2026`), custom RGB bands (e.g. `swir1, nir, red`), and `Min`/`Max` stretch (e.g. `2000`–`5000`), adding one layer per year (`Mosaic_1985`, `Mosaic_1986`, ...).
   - **Contextual help panel** on the right side of the dialog (toggle with **Help**): a general guide plus an explanation and example for each field, shown when you click the field. Content is editable HTML in `help/<lang>/gee_temporal/` (English and Spanish, following the QGIS locale).
5. **Multi-Panel Image & Point Viewer (`resources/multitimepix_icon.png`)**:
   - **Synchronized Multi-Panel Grid**: Configurable layouts (`1x1` to `3x4`, `Auto`, `+ Panel`, **Auto-assign images**) with synchronized pan/zoom, synchronized cursor crosshair, live pixel band readout on local rasters, optional vector overlays, and extent sync with the main QGIS canvas (**From QGIS** / **To QGIS**).
   - **Consecutive Point Navigator**: Select any QGIS point layer and integer/ID field (auto-selects `id` or first integer field), step consecutively (`◀ / ▶`), jump directly to an ID (`Enter`), and center all panels at a chosen scale.
   - **Point Field Editor**: Auto-discovers all attribute fields of the point layer (e.g. `yea2000`–`yea2010`, `year1981`–`year2026`), supports filtering, multi-row coding, color/class previews, type validation, and saving (`Ctrl+S` or **Auto-save when changing point**).
   - **Class propagation along a time series**: fields named as a prefix plus a number (`yea2000`, `yea2001`, … or `year1`, `year2`, … or `month1`, …) form a series ordered by that number. With **Propagate to later fields** enabled, assigning a class to one field also writes it to every *later* field of the series selected in **Series**, never to earlier ones. Example: class `3` in `yea2000` fills `yea2000`–`yea2010`; then class `5` in `yea2006` changes only `yea2006`–`yea2010`. The navigation ID field, other series and fields without a numeric suffix (`obs`, `descripcio`, …) are only edited manually. The series choice is remembered per layer.
   - **Compact Legend (`ID`, `Class`, `Color`)**: Define class codes, labels, and colors (persisted in the QGIS project and importable/exportable as JSON), and assign codes to the active editor field with a double-click.

## Internationalization (`i18n`)

English base UI with automatic Spanish translation (`i18n/MultiTimePIX_es.qm`) loaded via `QTranslator` according to QGIS locale settings.

## Installation in QGIS

### Option 1: Install from ZIP
1. Build the distributable archive:
   ```powershell
   python scripts/package_zip.py
   ```
2. In QGIS open **Plugins → Manage and Install Plugins → Install from ZIP** and select `dist/MultiTimePIX.zip`.

### Option 2: Copy folder into QGIS profile
Copy the `MultiTimePIX` folder into `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\MultiTimePIX` and enable it in the QGIS Plugin Manager.

## Validation, Testing & Packaging

```powershell
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" scripts\validate_plugin.py
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" tests\test_multitimepix.py
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" scripts\package_zip.py
```

## Author & Links

- **Author**: Efrain Yury Turpo Cayo (`sigyury@gmail.com`)
- **Repository**: https://github.com/efrainturpo/MultiTimePIX.git
- **Issue Tracker**: https://github.com/efrainturpo/MultiTimePIX/issues

## License

GNU General Public License v2.0 or later (`GPL-2.0-or-later`). See [LICENSE](LICENSE).
