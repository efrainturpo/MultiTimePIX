# -*- coding: utf-8 -*-
"""PyQGIS layer discovery, coordinate transformation, and pixel/point sampling helpers."""

import math
from typing import Dict, List, Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsPointXY,
    QgsProject,
    QgsRaster,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
    QgsWkbTypes,
)


from .i18n import tr


def _get_project(project: Optional[QgsProject] = None) -> QgsProject:
    return project if project is not None else QgsProject.instance()


def _iter_tree_layers(project: Optional[QgsProject] = None):
    """Yield valid map layers in QGIS layer-tree visual order."""
    proj = _get_project(project)
    seen = set()
    for tree_layer in proj.layerTreeRoot().findLayers():
        layer = tree_layer.layer()
        if layer is not None and layer.isValid() and layer.id() not in seen:
            seen.add(layer.id())
            yield layer


def get_raster_layers(project: Optional[QgsProject] = None) -> List[QgsRasterLayer]:
    """Return all valid raster layers currently loaded in the QGIS project."""
    return [
        layer
        for layer in _iter_tree_layers(project)
        if isinstance(layer, QgsRasterLayer)
    ]


def get_point_layers(project: Optional[QgsProject] = None) -> List[QgsVectorLayer]:
    """Return all valid point vector layers currently loaded in the QGIS project."""
    return [
        layer
        for layer in _iter_tree_layers(project)
        if isinstance(layer, QgsVectorLayer)
        and layer.geometryType() == QgsWkbTypes.PointGeometry
    ]


def get_overlay_vector_layers(project: Optional[QgsProject] = None) -> List[QgsVectorLayer]:
    """Return valid line and polygon vector layers available as optional overlays."""
    return [
        layer
        for layer in _iter_tree_layers(project)
        if isinstance(layer, QgsVectorLayer)
        and layer.geometryType() in (QgsWkbTypes.LineGeometry, QgsWkbTypes.PolygonGeometry)
    ]


def transform_point(
    point: QgsPointXY,
    source_crs: QgsCoordinateReferenceSystem,
    target_crs: QgsCoordinateReferenceSystem,
    project: Optional[QgsProject] = None,
) -> QgsPointXY:
    """Transform a point between coordinate reference systems if needed."""
    if (
        source_crs is not None
        and target_crs is not None
        and source_crs.isValid()
        and target_crs.isValid()
        and source_crs != target_crs
    ):
        xform = QgsCoordinateTransform(source_crs, target_crs, _get_project(project))
        return xform.transform(point)
    return QgsPointXY(point)


def transform_extent(
    extent: QgsRectangle,
    source_crs: QgsCoordinateReferenceSystem,
    target_crs: QgsCoordinateReferenceSystem,
    project: Optional[QgsProject] = None,
) -> QgsRectangle:
    """Transform a bounding box between coordinate reference systems if needed."""
    if (
        source_crs is not None
        and target_crs is not None
        and source_crs.isValid()
        and target_crs.isValid()
        and source_crs != target_crs
    ):
        xform = QgsCoordinateTransform(source_crs, target_crs, _get_project(project))
        return xform.transformBoundingBox(extent)
    return QgsRectangle(extent)


def extract_feature_point(
    feature: QgsFeature,
    layer_crs: QgsCoordinateReferenceSystem,
    target_crs: QgsCoordinateReferenceSystem,
    project: Optional[QgsProject] = None,
) -> Optional[QgsPointXY]:
    """Extract a representative point from a point/multipoint feature in target_crs."""
    if feature is None or not feature.hasGeometry():
        return None
    geom = feature.geometry()
    if geom is None or geom.isEmpty():
        return None

    if geom.isMultipart():
        multipoint = geom.asMultiPoint()
        if multipoint:
            pt = QgsPointXY(multipoint[0])
        else:
            centroid = geom.centroid()
            if centroid.isEmpty():
                return None
            pt = centroid.asPoint()
    else:
        pt = geom.asPoint()

    return transform_point(pt, layer_crs, target_crs, project=project)


def is_local_fast_raster(raster_layer: QgsRasterLayer) -> bool:
    """Return True if the raster provider is fast enough for hover pixel sampling."""
    if raster_layer is None or not raster_layer.isValid():
        return False
    provider = raster_layer.providerType().lower()
    return provider in ("gdal", "memory", "virtual")


def sample_raster_at_point(
    raster_layer: QgsRasterLayer,
    map_point: QgsPointXY,
    map_crs: QgsCoordinateReferenceSystem,
    project: Optional[QgsProject] = None,
) -> Optional[Dict[int, Optional[float]]]:
    """Sample raster band values at map_point.

    Returns:
        Dictionary mapping 1-based band numbers to sampled values, or None if outside
        the raster extent or identification fails.
    """
    if raster_layer is None or not raster_layer.isValid():
        return None
    provider = raster_layer.dataProvider()
    if provider is None:
        return None

    try:
        raster_pt = transform_point(
            map_point, map_crs, raster_layer.crs(), project=project
        )
    except Exception:
        return None

    if not raster_layer.extent().contains(raster_pt):
        return None

    ident = provider.identify(raster_pt, QgsRaster.IdentifyFormatValue)
    if not ident.isValid():
        return None
    return ident.results()


def format_pixel_values(
    values: Optional[Dict[int, Optional[float]]],
    max_bands: int = 4,
) -> str:
    """Format raster band values into a compact single-line string."""
    if values is None:
        return tr("Out of extent")
    if not values:
        return tr("No data")

    parts: List[str] = []
    sorted_bands = sorted(values.keys())
    for band in sorted_bands[:max_bands]:
        val = values[band]
        if val is None or (isinstance(val, float) and math.isnan(val)):
            parts.append(f"B{band}: ND")
        elif isinstance(val, float):
            if val.is_integer() and abs(val) < 1e7:
                parts.append(f"B{band}: {int(val)}")
            elif abs(val) >= 100 or abs(val) < 0.001 and val != 0:
                parts.append(f"B{band}: {val:.3g}")
            else:
                parts.append(f"B{band}: {val:.3f}")
        else:
            parts.append(f"B{band}: {val}")

    if len(sorted_bands) > max_bands:
        parts.append(f"+{len(sorted_bands) - max_bands}")
    return " | ".join(parts)


def find_nearest_point_feature(
    point_layer: QgsVectorLayer,
    map_point: QgsPointXY,
    map_crs: QgsCoordinateReferenceSystem,
    search_radius_map_units: float,
    project: Optional[QgsProject] = None,
) -> Optional[QgsFeature]:
    """Find the closest feature in point_layer within search_radius_map_units of map_point."""
    if (
        point_layer is None
        or not point_layer.isValid()
        or point_layer.geometryType() != QgsWkbTypes.PointGeometry
        or search_radius_map_units <= 0
    ):
        return None

    search_rect_map = QgsRectangle(
        map_point.x() - search_radius_map_units,
        map_point.y() - search_radius_map_units,
        map_point.x() + search_radius_map_units,
        map_point.y() + search_radius_map_units,
    )
    try:
        search_rect_layer = transform_extent(
            search_rect_map, map_crs, point_layer.crs(), project=project
        )
    except Exception:
        return None

    request = QgsFeatureRequest().setFilterRect(search_rect_layer)
    best_feature: Optional[QgsFeature] = None
    best_dist_sq = search_radius_map_units * search_radius_map_units

    for feat in point_layer.getFeatures(request):
        pt_map = extract_feature_point(
            feat, point_layer.crs(), map_crs, project=project
        )
        if pt_map is None:
            continue
        dx = pt_map.x() - map_point.x()
        dy = pt_map.y() - map_point.y()
        dist_sq = dx * dx + dy * dy
        if dist_sq <= best_dist_sq:
            best_dist_sq = dist_sq
            best_feature = feat

    return best_feature
