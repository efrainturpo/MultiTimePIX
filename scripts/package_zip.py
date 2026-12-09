# -*- coding: utf-8 -*-
"""Create an installable MultiTimePIX.zip archive for QGIS Plugin Manager / Repository."""

import os
import zipfile

from compile_qm import compile_ts_to_qm
from validate_plugin import validate_repository_ready

EXCLUDE_DIRS = {".git", "__pycache__", "tests", "scripts", "docs", ".pytest_cache", "dist"}
EXCLUDE_EXTS = {".pyc", ".pyo", ".zip", ".db"}


def build_zip(output_dir: str = "dist") -> str:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Compile any .ts translation files into .qm before packaging
    i18n_dir = os.path.join(repo_root, "i18n")
    if os.path.isdir(i18n_dir):
        for fname in os.listdir(i18n_dir):
            if fname.endswith(".ts"):
                compile_ts_to_qm(
                    os.path.join(i18n_dir, fname),
                    os.path.join(i18n_dir, fname[:-3] + ".qm"),
                )

    issues = validate_repository_ready(repo_root)
    if issues:
        raise RuntimeError("Validation failed:\n" + "\n".join(issues))

    plugin_name = "MultiTimePIX"
    out_path = os.path.join(repo_root, output_dir)
    os.makedirs(out_path, exist_ok=True)
    zip_path = os.path.join(out_path, f"{plugin_name}.zip")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for current_root, dirs, files in os.walk(repo_root):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for filename in files:
                if os.path.splitext(filename)[1].lower() in EXCLUDE_EXTS:
                    continue
                abs_file = os.path.join(current_root, filename)
                rel_file = os.path.relpath(abs_file, repo_root)
                arc_name = os.path.join(plugin_name, rel_file)
                zf.write(abs_file, arc_name)

    return zip_path


if __name__ == "__main__":
    archive = build_zip()
    print(f"Package generated: {archive}")
