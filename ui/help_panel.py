# -*- coding: utf-8 -*-
"""Reusable right-side help panel with contextual topics.

Help content lives in HTML files so it can be edited without touching code:

    help/<lang>/<module>/<topic>.html

``<lang>`` follows the QGIS user locale (e.g. ``es``) and falls back to ``en``.
Widgets registered with :meth:`HelpPanel.register_widget` switch the panel to
their topic when they receive keyboard focus or are clicked.
"""

import os
from typing import Dict, List, Optional

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QEvent, QObject
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import tr

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP_DIR = os.path.join(PLUGIN_DIR, "help")
DEFAULT_LANG = "en"
OVERVIEW_TOPIC = "overview"


def current_help_language() -> str:
    """Two-letter language code from the QGIS user locale (default 'en')."""
    raw_locale = QgsSettings().value("locale/userLocale", DEFAULT_LANG)
    locale = str(raw_locale or DEFAULT_LANG).strip()
    if not locale or locale == "NULL":
        return DEFAULT_LANG
    return locale.split("_")[0].split("-")[0].lower()


def help_file_path(module: str, topic: str, lang: Optional[str] = None) -> Optional[str]:
    """Return the path of the help file for *topic*, falling back to English."""
    langs: List[str] = []
    for code in (lang or current_help_language(), DEFAULT_LANG):
        if code not in langs:
            langs.append(code)
    for code in langs:
        candidate = os.path.join(HELP_DIR, code, module, f"{topic}.html")
        if os.path.isfile(candidate):
            return candidate
    return None


def read_help_html(module: str, topic: str, lang: Optional[str] = None) -> str:
    """Read the help HTML for *topic*; returns a short notice if it does not exist."""
    path = help_file_path(module, topic, lang)
    if path is None:
        return "<p><i>{0}</i></p>".format(tr("No help available for this item."))
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


class _TopicEventFilter(QObject):
    """Switch the help topic when a registered widget gets focus or is clicked."""

    def __init__(self, panel: "HelpPanel"):
        super().__init__(panel)
        self._panel = panel
        self._topics: Dict[QObject, str] = {}

    def add(self, widget: QWidget, topic: str) -> None:
        self._topics[widget] = topic
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if event.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
            topic = self._topics.get(obj)
            if topic:
                self._panel.show_topic(topic)
        return False


class HelpPanel(QFrame):
    """Collapsible side panel that renders module help topics."""

    def __init__(self, module: str, parent: Optional[QWidget] = None, lang: Optional[str] = None):
        super().__init__(parent)
        self.module = module
        self.lang = lang or current_help_language()
        self.current_topic: Optional[str] = None
        self._filter = _TopicEventFilter(self)

        self.setObjectName("MultiTimePIXHelpPanel")
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumWidth(260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        header = QHBoxLayout()
        self.lbl_title = QLabel("<b>{0}</b>".format(tr("Help")), self)
        header.addWidget(self.lbl_title)
        header.addStretch(1)
        self.btn_overview = QPushButton(tr("General guide"), self)
        self.btn_overview.setToolTip(tr("Show the general guide for this module"))
        self.btn_overview.clicked.connect(lambda: self.show_topic(OVERVIEW_TOPIC))
        header.addWidget(self.btn_overview)
        layout.addLayout(header)

        self.browser = QTextBrowser(self)
        self.browser.setOpenExternalLinks(True)
        self.browser.setReadOnly(True)
        layout.addWidget(self.browser, 1)

        self.lbl_hint = QLabel(
            tr("Tip: click on a field to see its explanation here."), self
        )
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setStyleSheet("QLabel { color: palette(mid); font-size: 90%; }")
        layout.addWidget(self.lbl_hint)

        self.show_topic(OVERVIEW_TOPIC)

    def register_widget(self, widget: QWidget, topic: str) -> None:
        """Show *topic* whenever *widget* gets focus or is clicked."""
        self._filter.add(widget, topic)

    def show_topic(self, topic: str) -> None:
        if topic == self.current_topic:
            return
        self.current_topic = topic
        html = read_help_html(self.module, topic, self.lang)
        base_dir = os.path.join(HELP_DIR, self.lang, self.module)
        if not os.path.isdir(base_dir):
            base_dir = os.path.join(HELP_DIR, DEFAULT_LANG, self.module)
        self.browser.setSearchPaths([base_dir])
        self.browser.setHtml(html)
        self.browser.verticalScrollBar().setValue(0)
        self.btn_overview.setEnabled(topic != OVERVIEW_TOPIC)
