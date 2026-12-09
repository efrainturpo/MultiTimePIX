# -*- coding: utf-8 -*-
"""Module 2: Google Earth Engine authentication and project configuration dialog."""

import os
import traceback
from typing import Optional

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsSettings, QgsTask
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ..core.i18n import tr

GEE_SETTINGS_EMAIL_KEY = "multitimepix/gee_email"
GEE_SETTINGS_PROJECT_KEY = "multitimepix/gee_project"


def get_saved_gee_email() -> str:
    settings = QgsSettings()
    val = settings.value(GEE_SETTINGS_EMAIL_KEY, "", type=str)
    if not val:
        val = settings.value("geomaticape/gee_email", "", type=str)
    return str(val or "").strip()


def get_saved_gee_project() -> str:
    settings = QgsSettings()
    val = settings.value(GEE_SETTINGS_PROJECT_KEY, "", type=str)
    if not val:
        val = settings.value("geomaticape/gee_project", "", type=str)
    return str(val or "").strip()


class GEEAuthTask(QgsTask):
    """Background task to authenticate and verify Google Earth Engine access."""

    def __init__(self, project_id: str, description: str = "Authenticating Google Earth Engine"):
        super().__init__(description, QgsTask.CanCancel)
        self.project_id = project_id
        self.exception_msg: Optional[str] = None
        self.success = False

    def run(self) -> bool:
        try:
            import ee

            ee.Authenticate()
            kwargs = {}
            if self.project_id:
                kwargs["project"] = self.project_id
            ee.Initialize(**kwargs)
            self.success = True
            return True
        except Exception as exc:
            self.exception_msg = str(exc)
            QgsMessageLog.logMessage(
                f"GEE Auth error: {traceback.format_exc()}",
                "MultiTimePIX",
                Qgis.Critical,
            )
            return False

    def finished(self, result: bool) -> None:
        settings = QgsSettings()
        if result and self.success:
            QgsMessageLog.logMessage(
                "GEE authentication succeeded.",
                "MultiTimePIX",
                Qgis.Success,
            )
            if self.project_id:
                settings.setValue(GEE_SETTINGS_PROJECT_KEY, self.project_id)
            else:
                settings.remove(GEE_SETTINGS_PROJECT_KEY)
        else:
            QgsMessageLog.logMessage(
                f"GEE authentication failed: {self.exception_msg}",
                "MultiTimePIX",
                Qgis.Critical,
            )


class GEEAuthDialog(QDialog):
    """Dialog to configure Google Cloud Project ID and run OAuth authentication for GEE."""

    def __init__(self, parent=None, icon_path: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle(tr("GEE Configuration & Authentication"))
        if icon_path and os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(450, 210)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.task: Optional[GEEAuthTask] = None

        layout = QVBoxLayout(self)

        lbl_info = QLabel(
            tr(
                "Configure your Gmail account and Google Cloud Project ID. "
                "If this is your first time, click Authenticate to grant API permissions."
            ),
            self,
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        current_email = get_saved_gee_email()
        current_project = get_saved_gee_project()

        h_layout_email = QHBoxLayout()
        lbl_email = QLabel(tr("Gmail address:"), self)
        lbl_email.setFixedWidth(130)
        self.txt_email = QLineEdit(self)
        if current_email:
            self.txt_email.setText(current_email)
        self.txt_email.setPlaceholderText(tr("e.g. user@gmail.com"))
        h_layout_email.addWidget(lbl_email)
        h_layout_email.addWidget(self.txt_email)
        layout.addLayout(h_layout_email)

        h_layout_proj = QHBoxLayout()
        lbl_project = QLabel(tr("GEE Project ID:"), self)
        lbl_project.setFixedWidth(130)
        self.txt_project = QLineEdit(self)
        if current_project:
            self.txt_project.setText(current_project)
        self.txt_project.setPlaceholderText(tr("e.g. my-gee-project-12345"))
        h_layout_proj.addWidget(lbl_project)
        h_layout_proj.addWidget(self.txt_project)
        layout.addLayout(h_layout_proj)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)

        btn_layout = QVBoxLayout()
        self.btn_auth = QPushButton(
            tr("Authenticate with Google and verify connection"), self
        )
        self.btn_save = QPushButton(tr("Save configuration"), self)
        self.btn_cancel = QPushButton(tr("Close"), self)

        btn_layout.addWidget(self.btn_auth)
        h_btn = QHBoxLayout()
        h_btn.addStretch()
        h_btn.addWidget(self.btn_cancel)
        h_btn.addWidget(self.btn_save)
        btn_layout.addLayout(h_btn)
        layout.addLayout(btn_layout)

        self.btn_auth.clicked.connect(self.start_auth)
        self.btn_save.clicked.connect(self.save_config)
        self.btn_cancel.clicked.connect(self.reject)

    def _save_to_settings(self) -> None:
        settings = QgsSettings()
        email = self.txt_email.text().strip()
        project = self.txt_project.text().strip()

        if email:
            settings.setValue(GEE_SETTINGS_EMAIL_KEY, email)
        else:
            settings.remove(GEE_SETTINGS_EMAIL_KEY)

        if project:
            settings.setValue(GEE_SETTINGS_PROJECT_KEY, project)
        else:
            settings.remove(GEE_SETTINGS_PROJECT_KEY)

    def save_config(self) -> None:
        self._save_to_settings()
        QMessageBox.information(
            self,
            tr("Saved"),
            tr("Configuration saved successfully."),
        )
        self.accept()

    def start_auth(self) -> None:
        try:
            import ee  # noqa: F401
        except ImportError:
            QMessageBox.critical(
                self,
                tr("Error"),
                tr("Module 'earthengine-api' was not found. Install Python dependencies first."),
            )
            return

        project_id = self.txt_project.text().strip()
        if not project_id:
            QMessageBox.warning(
                self,
                tr("Attention"),
                tr(
                    "Please enter a valid GEE Project ID (Google Cloud Project) to continue."
                ),
            )
            return

        self.task = GEEAuthTask(project_id, tr("Authenticating Google Earth Engine"))
        self.task.taskCompleted.connect(self.on_task_completed)
        self.task.taskTerminated.connect(self.on_task_failed)

        self._set_busy(True)
        QgsApplication.taskManager().addTask(self.task)

    def _set_busy(self, busy: bool) -> None:
        self.btn_auth.setEnabled(not busy)
        self.btn_save.setEnabled(not busy)
        self.txt_project.setEnabled(not busy)
        self.txt_email.setEnabled(not busy)
        self.progress.setVisible(busy)

    def on_task_completed(self) -> None:
        self._set_busy(False)
        self._save_to_settings()
        QMessageBox.information(
            self,
            tr("Success"),
            tr("Google Earth Engine authentication completed successfully."),
        )
        self.accept()

    def on_task_failed(self) -> None:
        self._set_busy(False)
        msg = (
            self.task.exception_msg
            if self.task and getattr(self.task, "exception_msg", None)
            else tr("Unknown error")
        )
        QMessageBox.critical(
            self,
            tr("Authentication Failed"),
            tr("Authentication failed:\n\n{0}").format(msg),
        )

    def reject(self) -> None:
        if self.task is not None:
            try:
                self.task.cancel()
            except Exception:
                pass
        super().reject()
