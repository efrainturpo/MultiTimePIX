# -*- coding: utf-8 -*-
"""Module 1: Check and install Python dependencies required by MultiTimePIX."""

import importlib
import os
import sys
import tempfile
from typing import List, Optional, Tuple

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QProcess
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from ..core.i18n import tr
from ..core.qt_compat import qt_exec

REQUIRED_PACKAGES: List[Tuple[str, str]] = [
    ("ee", "earthengine-api"),
]


def find_missing_dependencies() -> List[str]:
    """Return pip package names for required Python modules that fail to import."""
    missing: List[str] = []
    for module_name, pip_name in REQUIRED_PACKAGES:
        try:
            importlib.import_module(module_name)
        except ImportError:
            missing.append(pip_name)
    return missing


def check_and_install_dependencies(parent=None, icon_path: Optional[str] = None) -> None:
    """Check required Python dependencies and prompt installation if missing."""
    missing = find_missing_dependencies()
    if not missing:
        QMessageBox.information(
            parent,
            tr("Dependencies Complete"),
            tr("All required Python dependencies are already installed."),
        )
        return

    msg_box = QMessageBox(parent)
    msg_box.setIcon(QMessageBox.Warning)
    msg_box.setWindowTitle(tr("MultiTimePIX - Install Dependencies"))
    if icon_path and os.path.exists(icon_path):
        msg_box.setWindowIcon(QIcon(icon_path))
    msg_box.setText(
        tr(
            "The following Python libraries are missing:\n\n{0}\n\n"
            "Do you want to install them now?"
        ).format(", ".join(missing))
    )
    msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    msg_box.setDefaultButton(QMessageBox.Yes)

    if qt_exec(msg_box) == QMessageBox.Yes:
        dlg = InstallDepsDialog(missing, parent=parent, icon_path=icon_path)
        qt_exec(dlg)


class InstallDepsDialog(QDialog):
    """Console dialog running pip installation inside QGIS's Python environment."""

    def __init__(
        self,
        missing_deps: List[str],
        parent=None,
        icon_path: Optional[str] = None,
    ):
        super().__init__(parent)
        self.missing_deps = list(missing_deps)
        self.temp_bat: Optional[str] = None
        self.setWindowTitle(tr("Installing MultiTimePIX Dependencies"))
        if icon_path and os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(650, 450)

        layout = QVBoxLayout(self)

        self.info_label = QLabel(
            tr(
                "Installing required packages: <b>{0}</b><br>"
                "Please wait and do not close this window."
            ).format(", ".join(self.missing_deps)),
            self,
        )
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        self.text_edit = QTextEdit(self)
        self.text_edit.setReadOnly(True)
        self.text_edit.setStyleSheet(
            "background-color: #1e1e1e; color: #00FF00; "
            "font-family: 'Consolas', 'Courier New', monospace; "
            "font-size: 12px; padding: 5px;"
        )
        layout.addWidget(self.text_edit)

        self.close_btn = QPushButton(tr("Close (Installation in progress...)"), self)
        self.close_btn.setEnabled(False)
        self.close_btn.clicked.connect(self.accept)
        layout.addWidget(self.close_btn)

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.handle_stdout)
        self.process.finished.connect(self.process_finished)

        self.start_installation()

    def start_installation(self) -> None:
        deps = " ".join(self.missing_deps)
        osgeo4w_root = os.environ.get("OSGEO4W_ROOT")
        break_pkg = " --break-system-packages" if sys.version_info >= (3, 11) else ""

        try:
            target_dir = os.path.join(QgsApplication.qgisSettingsDirPath(), "python")
        except Exception:
            target_dir = ""

        target_arg = f'--target "{target_dir}"' if target_dir else "--user"
        self.text_edit.append(tr("Starting dependency installation...\n"))
        if target_dir:
            self.text_edit.append(tr("Target directory: {0}\n").format(target_dir))

        if (
            os.name == "nt"
            and osgeo4w_root
            and os.path.exists(os.path.join(osgeo4w_root, "OSGeo4W.bat"))
        ):
            bat_path = os.path.join(osgeo4w_root, "OSGeo4W.bat")
            script_content = (
                "@echo off\n"
                "echo Installing MultiTimePIX dependencies...\n"
                f'call "{bat_path}" python -m pip install {deps} {target_arg} '
                f"--upgrade --disable-pip-version-check{break_pkg}\n"
            )
            self.temp_bat = os.path.join(
                tempfile.gettempdir(), "install_multitimepix_deps.bat"
            )
            with open(self.temp_bat, "w", encoding="utf-8") as fh:
                fh.write(script_content)

            self.text_edit.append(f"$ cmd.exe /c {self.temp_bat}\n")
            self.process.start("cmd.exe", ["/c", self.temp_bat])
        else:
            python_exe = (
                os.path.join(sys.exec_prefix, "bin", "python3")
                if os.name != "nt"
                else os.path.join(sys.exec_prefix, "python.exe")
            )
            cmd_args = ["-m", "pip", "install", "--upgrade", *self.missing_deps]
            if target_dir:
                cmd_args.extend(["--target", target_dir])
            else:
                cmd_args.append("--user")
            cmd_args.append("--disable-pip-version-check")
            if sys.version_info >= (3, 11):
                cmd_args.append("--break-system-packages")

            self.text_edit.append(f"$ {python_exe} {' '.join(cmd_args)}\n")
            self.process.start(python_exe, cmd_args)

    def handle_stdout(self) -> None:
        data = self.process.readAllStandardOutput()
        stdout = bytes(data).decode("utf8", errors="replace")
        self.text_edit.insertPlainText(stdout)
        scrollbar = self.text_edit.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def process_finished(self, exit_code: int, _exit_status) -> None:
        self.close_btn.setText(tr("Close"))
        self.close_btn.setEnabled(True)
        if exit_code == 0:
            importlib.invalidate_caches()
            self.info_label.setText(
                tr("<b>Installation completed successfully!</b> Please <b>RESTART QGIS</b> to apply changes.")
            )
            self.info_label.setStyleSheet("color: #2E8B57; font-size: 13px;")
            self.text_edit.append("\n>>> OK. Restart QGIS.")
        else:
            self.info_label.setText(
                tr("<b>Installation finished with errors.</b> Check the console output below for details.")
            )
            self.info_label.setStyleSheet("color: #D32F2F; font-size: 13px;")
            self.text_edit.append("\n>>> ERROR.")

        if self.temp_bat and os.path.exists(self.temp_bat):
            try:
                os.remove(self.temp_bat)
            except OSError:
                pass
