# MultiTimePIX — Synchronized Multi-Panel Viewer & Point Coding Plugin for QGIS

**MultiTimePIX** is a **QGIS 3 (≥ 3.22)** PyQGIS plugin licensed under **GPL-2.0-or-later** that provides a synchronized multi-panel map workspace to compare multiple raster layers (such as multi-temporal satellite imagery) and code point shapefile attributes efficiently.

## Key Features

- **Configurable Multi-Panel Grid**:
  - Presets (`1x1`, `1x2`, `2x1`, `2x2`, `2x3`, `3x2`, `3x3`, `3x4`), `Auto` mode, `+ Panel` / `✕`, and **Auto-assign images** to distribute loaded QGIS rasters across panels.
- **Real-Time Synchronization**:
  - Synchronized pan and zoom (`QgsMapCanvas`), synchronized cursor crosshair, live pixel band readout on local rasters, and extent exchange with the main QGIS canvas (**From QGIS** / **To QGIS**).
  - Optional **Vector Overlays** (line and polygon layers) displayed across all panels.
- **Unified Right-Hand Editing Panel**:
  - **Consecutive Point Navigator**: choose any QGIS point layer and integer/ID field (auto-selects `id` or the first integer field), step consecutively (`◀ / ▶`), or jump to a specific value (`Enter`).
  - **Point Field Editor**: automatically discovers all fields of the active point layer (e.g., `year1981`, `year1982`, `year1983`), supports multi-row selection, legend color previews, validation, and saving (`Ctrl+S` or **Auto-save when changing point**).
  - **Compact Legend (`ID`, `Class`, `Color`)**: edit class codes, labels, and colors, persist in the QGIS project, import/export JSON, and apply codes to the editor with a double-click.
- **Internationalization (`i18n`)**:
  - English base UI with automatic Spanish translation (`i18n/MultiTimePIX_es.qm`) loaded via `QTranslator` according to QGIS locale settings.

## Installation in QGIS

### Option 1: Install from ZIP
1. Build the distributable archive:
   ```powershell
   python scripts/package_zip.py
   ```
2. In QGIS open **Plugins → Manage and Install Plugins → Install from ZIP** and select `dist/MultiTimePIX.zip`.

### Option 2: Copy folder into QGIS profile
Copy the `MultiTimePIX` folder to `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\MultiTimePIX` and enable it in Plugin Manager.

## Validation, Testing & Packaging

```powershell
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" scripts\validate_plugin.py
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" tests\test_multitimepix.py
& "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat" scripts\package_zip.py
```

Upload the generated `dist/MultiTimePIX.zip` to the [QGIS Python Plugins Repository](https://plugins.qgis.org/).

## Author & Links

- **Author**: Efrain Yury Turpo Cayo (`sigyury@gmail.com`)
- **Repository**: https://github.com/efrainturpo/MultiTimePIX
- **Issue Tracker**: https://github.com/efrainturpo/MultiTimePIX/issues

## License

GNU General Public License v2.0 or later (`GPL-2.0-or-later`). See [LICENSE](LICENSE).
