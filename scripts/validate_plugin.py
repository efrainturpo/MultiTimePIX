# -*- coding: utf-8 -*-
"""Validate MultiTimePIX against official QGIS Plugin Repository publishing requirements."""

import configparser
import os
import re
import sys
from typing import List

REQUIRED_META_KEYS = [
    "name",
    "qgisMinimumVersion",
    "description",
    "about",
    "version",
    "author",
    "email",
    "homepage",
    "tracker",
    "repository",
    "category",
    "icon",
]

VALID_CATEGORIES = {"Vector", "Raster", "Database", "Web", "Plugins"}


def validate_repository_ready(repo_root: str) -> List[str]:
    """Return a list of validation errors (empty if compliant)."""
    errors: List[str] = []

    license_path = os.path.join(repo_root, "LICENSE")
    if not os.path.isfile(license_path):
        errors.append("Missing LICENSE file in plugin root.")
    else:
        with open(license_path, "r", encoding="utf-8") as fh:
            lic_text = fh.read()
        if "GNU GENERAL PUBLIC LICENSE" not in lic_text:
            errors.append("LICENSE file must declare GNU General Public License (GPLv2+).")

    init_path = os.path.join(repo_root, "__init__.py")
    if not os.path.isfile(init_path):
        errors.append("Missing __init__.py in plugin root.")
    else:
        with open(init_path, "r", encoding="utf-8") as fh:
            if "def classFactory" not in fh.read():
                errors.append("__init__.py must define classFactory(iface).")

    meta_path = os.path.join(repo_root, "metadata.txt")
    if not os.path.isfile(meta_path):
        errors.append("Missing metadata.txt in plugin root.")
        return errors

    parser = configparser.ConfigParser(interpolation=None)
    parser.read(meta_path, encoding="utf-8")
    if not parser.has_section("general"):
        errors.append("metadata.txt must contain a [general] section.")
        return errors

    general = parser["general"]
    for key in REQUIRED_META_KEYS:
        if not general.get(key, "").strip():
            errors.append(f"metadata.txt missing required key: {key}")

    version = general.get("version", "").strip()
    if not re.match(r"^\d+\.\d+(\.\d+)?$", version):
        errors.append(f"Invalid version format in metadata.txt: '{version}'")

    category = general.get("category", "").strip()
    if category not in VALID_CATEGORIES:
        errors.append(
            f"Invalid category '{category}'. Expected one of {sorted(VALID_CATEGORIES)}."
        )

    icon_rel = general.get("icon", "").strip()
    if icon_rel and not os.path.isfile(os.path.join(repo_root, icon_rel)):
        errors.append(f"Icon file referenced in metadata.txt not found: {icon_rel}")

    for url_key in ("homepage", "tracker", "repository"):
        url_val = general.get(url_key, "").strip()
        if url_val and not (url_val.startswith("https://") or url_val.startswith("http://")):
            errors.append(f"metadata.txt '{url_key}' must be an http(s) URL: '{url_val}'")

    qm_path = os.path.join(repo_root, "i18n", "MultiTimePIX_es.qm")
    if not os.path.isfile(qm_path):
        errors.append("Missing compiled translation file: i18n/MultiTimePIX_es.qm")

    return errors


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    issues = validate_repository_ready(root)
    if issues:
        for issue in issues:
            print(f"ERROR: {issue}")
        sys.exit(1)
    print("OK: Plugin structure, LICENSE, metadata.txt, icon, and i18n passed validation.")
