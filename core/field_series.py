# -*- coding: utf-8 -*-
"""Detect time-series field groups (prefix + numeric suffix) for class propagation.

A field belongs to a series when its name ends in digits, e.g. ``yea2000`` or
``year1``. The text before the digits (case-insensitive) is the series prefix and
the number gives the temporal order, so ``year10`` comes after ``year9``
regardless of the column order in the attribute table. Fields without a numeric
suffix (``id``, ``obs``, ``descripcio``) never belong to a series.
"""

import re
from typing import Dict, Iterable, List, Optional, Tuple

_SERIES_RE = re.compile(r"^(.*?)(\d+)$")

MIN_SERIES_SIZE = 2


def split_series_name(field_name: str) -> Optional[Tuple[str, int]]:
    """Return ``(prefix_lower, number)`` for ``field_name`` or None if it has no numeric suffix."""
    match = _SERIES_RE.match(field_name or "")
    if not match or not match.group(1):
        return None
    return match.group(1).lower(), int(match.group(2))


def build_field_series(field_names: Iterable[str]) -> Dict[str, List[str]]:
    """Group field names into series keyed by lower-case prefix, ordered by numeric suffix.

    Series with fewer than ``MIN_SERIES_SIZE`` fields are discarded. The original
    field order is used as a tie-breaker (e.g. ``month01`` and ``month1``).
    """
    groups: Dict[str, List[Tuple[int, int, str]]] = {}
    for position, name in enumerate(field_names):
        parts = split_series_name(name)
        if parts is None:
            continue
        prefix, number = parts
        groups.setdefault(prefix, []).append((number, position, name))

    return {
        prefix: [name for _num, _pos, name in sorted(items)]
        for prefix, items in groups.items()
        if len(items) >= MIN_SERIES_SIZE
    }


def series_prefix_of(field_name: str, series: Dict[str, List[str]]) -> Optional[str]:
    """Prefix of the series that contains ``field_name``, or None."""
    for prefix, names in series.items():
        if field_name in names:
            return prefix
    return None


def subsequent_fields(
    field_name: str,
    field_names: Iterable[str],
    exclude: Iterable[str] = (),
    allowed_prefix: Optional[str] = None,
) -> List[str]:
    """Fields of the same series that come after ``field_name`` (never before it).

    Args:
        field_name: field that was edited.
        field_names: all field names of the layer.
        exclude: fields that must never be modified (e.g. the navigation ID field).
        allowed_prefix: when given, only this series propagates; other series
            return an empty list.
    """
    series = build_field_series(field_names)
    prefix = series_prefix_of(field_name, series)
    if prefix is None:
        return []
    if allowed_prefix and prefix != allowed_prefix.lower():
        return []

    ordered = series[prefix]
    excluded = set(exclude)
    start = ordered.index(field_name) + 1
    return [name for name in ordered[start:] if name not in excluded]


def describe_series(prefix: str, names: List[str]) -> str:
    """Short label such as ``yea (2000–2010, 10)`` for selectors."""
    numbers = [split_series_name(n)[1] for n in names]
    return f"{prefix} ({min(numbers)}–{max(numbers)}, {len(names)})"
