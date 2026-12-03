# -*- coding: utf-8 -*-
"""Grid layout calculations and presets for MultiTimePIX."""

import math
from typing import Dict, Tuple

GRID_PRESETS: Dict[str, Tuple[int, int]] = {
    "1x1": (1, 1),
    "1x2": (1, 2),
    "2x1": (2, 1),
    "2x2": (2, 2),
    "2x3": (2, 3),
    "3x2": (3, 2),
    "3x3": (3, 3),
    "3x4": (3, 4),
}


def compute_auto_grid(item_count: int, max_panels: int = 12) -> Tuple[int, int]:
    """Compute a balanced (rows, cols) grid for a given number of items.

    Args:
        item_count: Number of panels/layers to display.
        max_panels: Upper cap on grid cells to keep panels usable.

    Returns:
        Tuple of (rows, cols), at least (1, 1).
    """
    count = max(1, min(int(item_count), max_panels))
    if count == 1:
        return (1, 1)
    if count == 2:
        return (1, 2)
    cols = math.ceil(math.sqrt(count))
    rows = math.ceil(count / cols)
    return (rows, cols)
