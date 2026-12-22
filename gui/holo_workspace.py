"""JARVIS System Workspace — native shell for the new assistant UI.

The workspace owns navigation and presentation. Existing provider/audio/memory
services are embedded as functional modules; they are never opened as legacy
floating windows over the new visual.
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, pyqtSignal, QEvent
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QStackedWidget, QScrollArea, QSizePolicy, QGridLayout, QLineEdit,
    QComboBox, QTextEdit, QPlainTextEdit, QProgressBar, QSlider,
    QCheckBox, QInputDialog, QMessageBox, QApplication, QFileDialog,
)

BG = "#070a16"
SURFACE = "#0d1326"
SURFACE_2 = "#111b33"
LINE = "rgba(126,112,255,105)"
VIOLET = "#9b8cff"
CYAN = "#55e7de"
TEXT = "#edf1ff"
MUTED = "#8998bd"
DANGER = "#ff829d"


class JARVISWorkspace(QWidget):
    """Full-surface control center, attached to MainWindow.centralWidget()."""

    closed = pyqtSignal()
    audio_test_finished = pyqtSignal(str, bool, str)
    plugin_test_finished = pyqtSignal(str, bool, str)
    setup_validation_finished = pyqtSignal(object)
    iot_test_finished = pyqtSignal(bool, str)
    mqtt_discovery_finished = pyqtSignal(object, str)
    home_assistant_test_finished = pyqtSignal(bool, str)
    home_assistant_discovery_finished = pyqtSignal(object, str)
    home_assistant_areas_finished = pyqtSignal(object, str)
    home_assistant_area_entities_finished = pyqtSignal(str, object, str)
    home_assistant_floors_finished = pyqtSignal(object, str)
    home_assistant_floor_entities_finished = pyqtSignal(str, object, str)
    home_assistant_health_finished = pyqtSignal(object, str)

    NAV = (
        ("overview", "OVERVIEW"),
        ("setup", "SETUP"),
        ("engine", "ENGINE"),
        ("audio", "AUDIO"),
        ("memory", "MEMORY"),
        ("plugins", "EXTENSIONS"),
        ("identity", "IDENTITY"),
        ("plugin_settings", "PLUGIN CFG"),
        ("iot", "IOT"),
        ("remote", "REMOTE"),
    )

    def __init__(self, win, parent=None, embedded=False):
        super().__init__(parent)
        self.win = win
        from memory.config_manager import get_app_language
        self._language = get_app_language()
        self.embedded = bool(embedded)
        self._pages = {}
        self._panels = {}
        self._nav = {}
        self._audio_test_widgets = {}
        self._plugin_status_labels = {}
        self._plugin_setting_widgets = {}
        self.audio_test_finished.connect(self._on_audio_test_finished)
        self.plugin_test_finished.connect(self._on_plugin_test_finished)
        self.setup_validation_finished.connect(self._on_setup_validation_finished)
        self.iot_test_finished.connect(self._on_iot_test_finished)
        self.mqtt_discovery_finished.connect(self._on_iot_mqtt_discovery_finished)
        self.home_assistant_test_finished.connect(self._on_home_assistant_test_finished)
        self.home_assistant_discovery_finished.connect(self._on_home_assistant_discovery_finished)
        self.home_assistant_areas_finished.connect(self._on_home_assistant_areas_finished)
        self.home_assistant_area_entities_finished.connect(self._on_home_assistant_area_entities_finished)
        self.home_assistant_floors_finished.connect(self._on_home_assistant_floors_finished)
        self.home_assistant_floor_entities_finished.connect(self._on_home_assistant_floor_entities_finished)
        self.home_assistant_health_finished.connect(self._on_home_assistant_health_finished)
        self.setObjectName("JarvisSystemWorkspace")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFont(QFont("Segoe UI", 9))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(f"""
            QWidget#JarvisSystemWorkspace {{
                background: transparent;
                color: {TEXT};
                border: 0;
                border-radius: 18px;
            }}
            QLabel {{ color: {TEXT}; background: transparent; }}
            QFrame#WorkspaceNav {{
                background: rgba(8, 11, 25, 178);
                border: 1px solid rgba(126, 112, 255, 72);
                border-radius: 15px;
            }}
            QStackedWidget {{ background: transparent; border: 0; }}
            QScrollArea {{ background: transparent; border: 0; }}
            QScrollBar:vertical {{ background: rgba(24,32,58,105); width: 7px; margin: 4px; border-radius: 3px; }}
            QScrollBar::handle:vertical {{ background: rgba(130,98,255,145); min-height: 26px; border-radius: 3px; }}
            QScrollBar::handle:vertical:hover {{ background: rgba(85,231,222,175); }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0) if self.embedded else root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(0 if self.embedded else 14)

        top_container = QWidget(self)
        top = QHBoxLayout(top_container)
        top.setContentsMargins(0, 0, 0, 0)
        brand = QHBoxLayout()
        mark = QLabel("◈")
        mark.setStyleSheet(f"color:{CYAN};font-size:25px;font-weight:700;")
        brand.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel("JARVIS  /  SYSTEMS")
        title.setStyleSheet(f"color:{TEXT};font-size:15px;font-weight:800;letter-spacing:3px;")
        sub = QLabel("NEURAL INTERFACE  ·  CONTROL PLANE")
        sub.setStyleSheet(f"color:{MUTED};font-size:8px;letter-spacing:2px;")
        names.addWidget(title)
        names.addWidget(sub)
        brand.addLayout(names)
        top.addLayout(brand)
        top.addStretch(1)
        self.status = QLabel("●  SYSTEM ONLINE")
        self.status.setStyleSheet(f"color:{CYAN};font-size:9px;font-weight:700;letter-spacing:1px;")
        top.addWidget(self.status)
        close = QPushButton("×")
        close.setFixedSize(38, 34)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ color:{MUTED}; background:{SURFACE_2}; border:1px solid {LINE};
                           border-radius:10px; font-size:20px; }}
            QPushButton:hover {{ color:white; border-color:{CYAN}; background:#1b2543; }}
        """)
        close.clicked.connect(self._close)
        top.addWidget(close)
        root.addWidget(top_container)

        nav_frame = QFrame()
        nav_frame.setObjectName("WorkspaceNav")
        nav = QHBoxLayout(nav_frame)
        nav.setContentsMargins(7, 6, 7, 6)
        nav.setSpacing(4)
        for key, label in self.NAV:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(35)
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setToolTip(label.title())
            b.clicked.connect(lambda _=False, k=key: self.set_page(k))
            self._nav[key] = b
            nav.addWidget(b)

        # This is the actual embedded settings navigation shown over the live
        # HUD. Keep the updater action here, not only in the settings canvas
        # underneath this workspace, so it remains visible on every settings page.
        self.update_button = QPushButton("UPDATE")
        self.update_button.setObjectName("JarvisWorkspaceUpdateButton")
        self.update_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_button.setToolTip("Check for JARVIS updates")
        self.update_button.setMinimumHeight(35)
        self.update_button.setFixedWidth(72)
        self.update_button.setStyleSheet(f"""
            QPushButton#JarvisWorkspaceUpdateButton {{
                color: {CYAN};
                background: rgba(60,255,200,16);
                border: 1px solid rgba(85,231,222,145);
                border-radius: 10px;
                padding: 0 7px;
                font-size: 8px;
                font-weight: 900;
                letter-spacing: .55px;
            }}
            QPushButton#JarvisWorkspaceUpdateButton:hover {{
                color: white;
                background: rgba(55,205,199,55);
                border-color: {CYAN};
            }}
            QPushButton#JarvisWorkspaceUpdateButton:pressed {{
                background: rgba(55,205,199,90);
            }}
        """)
        self.update_button.clicked.connect(
            lambda _=False: self.win._check_for_updates(manual=True)
        )
        nav.addWidget(self.update_button, 0)
        root.addWidget(nav_frame)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        signature_row = QHBoxLayout()
        signature_row.addStretch(1)
        signature = QLabel("By blaackwood")
        signature.setStyleSheet("color:rgba(177,190,224,175);font-size:8px;font-weight:600;letter-spacing:1px;padding:2px 5px;")
        signature_row.addWidget(signature)
        root.addLayout(signature_row)
        if self.embedded:
            # Keep the HUD brand/signature, but leave the settings module
            # navigation visible so REMOTE/AUDIO/ENGINE remain reachable.
            top_container.hide()
            signature.hide()
        self._build_overview()
        self.set_page("overview")
        self._apply_translations()
        if parent is not None:
            parent.installEventFilter(self)
            self._fit_to_parent(parent)

    def paintEvent(self, event):
        """Paint a standalone canvas only; embedded pages reveal the live HUD below."""
        if self.embedded:
            return
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(0, 0, w, h, QColor(6, 7, 15))

        glow = QRadialGradient(w * 0.50, h * 0.38, max(w, h) * 0.82)
        glow.setColorAt(0.0, QColor(28, 22, 61, 190))
        glow.setColorAt(0.42, QColor(15, 15, 35, 130))
        glow.setColorAt(1.0, QColor(6, 7, 15, 0))
        p.fillRect(0, 0, w, h, glow)

        # Fine neural grid: almost invisible at rest, but gives the canvas depth.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(164, 157, 255, 15))
        for x in range(18, w - 12, 32):
            for y in range(18, h - 12, 32):
                p.drawEllipse(x, y, 2, 2)

        # Large orbital traces stay behind the controls, echoing the neural core.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(130, 98, 255, 17), 1))
        p.drawEllipse(int(w * 0.55), int(-h * 0.53), int(w * 0.78), int(h * 1.30))
        p.setPen(QPen(QColor(60, 255, 200, 10), 1))
        p.drawEllipse(int(w * 0.61), int(-h * 0.44), int(w * 0.69), int(h * 1.18))
        p.setPen(QPen(QColor(130, 98, 255, 11), 1))
        p.drawEllipse(int(-w * 0.48), int(h * 0.61), int(w * 0.78), int(h * 0.90))

        # HUD frame and short signature strokes.
        p.setPen(QPen(QColor(139, 124, 255, 108), 1))
        p.drawRoundedRect(0, 0, w - 1, h - 1, 17, 17)
        p.setPen(QPen(QColor(60, 255, 200, 160), 2))
        p.drawLine(20, 20, 74, 20)
        p.drawLine(20, 20, 20, 54)
        p.setPen(QPen(QColor(130, 98, 255, 105), 1))
        p.drawLine(w - 78, h - 20, w - 22, h - 20)
        p.end()

    def _fit_to_parent(self, parent):
        rect = parent.rect()
        if self.embedded:
            rect = rect.adjusted(18, 76, -18, -96)
        self.setGeometry(rect)

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._fit_to_parent(obj)
        return False

    def _close(self):
        self.hide()
        self.closed.emit()

    def set_page(self, key: str):
        if key not in self._pages:
            self._build_panel_page(key)
        page = self._pages.get(key)
        if page is None:
            key = "overview"
            page = self._pages[key]
        self.stack.setCurrentWidget(page)
        self._apply_translations()
        for name, button in self._nav.items():
            on = name == key
            button.setChecked(on)
            button.setStyleSheet(f"""
                QPushButton {{
                    color: {'#ffffff' if on else 'rgba(188,198,226,190)'};
                    background: {'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(130,98,255,82),stop:1 rgba(60,255,200,20))' if on else 'transparent'};
                    border: {'1px solid rgba(155,139,255,155)' if on else '1px solid transparent'};
                    border-radius: 10px;
                    padding: 0 5px;
                    font-size: 7px;
                    font-weight: 800;
                    letter-spacing: .45px;
                }}
                QPushButton:hover {{
                    color: white;
                    background: rgba(110,95,220,32);
                    border: 1px solid rgba(85,231,222,95);
                }}
            """)
        status_source = "●  " + dict(self.NAV).get(key, "SYSTEM ONLINE")
        self.status.setProperty("_jarvis_i18n_source", status_source)
        status_text = self._tr(status_source)
        self.status.setText(status_text)
        self.status.setProperty("_jarvis_i18n_last_text", status_text)
        self.status.setStyleSheet(f"color:{CYAN};font-size:9px;font-weight:700;letter-spacing:1px;")

    def _refresh_page(self, key: str) -> None:
        """Rebuild one lazy-loaded page so transient services can be retried."""
        old_page = self._pages.pop(key, None)
        if old_page is not None:
            self.stack.removeWidget(old_page)
            old_page.deleteLater()
        self._panels.pop(key, None)
        self._build_panel_page(key)
        self.set_page(key)

    def set_language(self, language: str) -> None:
        """Refresh every static label in the current live settings workspace."""
        from memory.config_manager import normalize_app_language
        self._language = normalize_app_language(language)
        self._apply_translations()

    def _tr(self, text):
        from core.i18n import tr
        return tr(text, self._language)

    def _set_i18n_text(self, widget, source_text) -> None:
        source = str(source_text or "")
        translated = self._tr(source)
        widget.setProperty("_jarvis_i18n_source", source)
        widget.setText(translated)
        widget.setProperty("_jarvis_i18n_last_text", translated)

    def _apply_translations(self) -> None:
        """Translate static widgets while leaving user-entered content untouched."""
        from core.i18n import tr
        for widget in [self, *self.findChildren(QWidget)]:
            if isinstance(widget, (QLabel, QPushButton, QCheckBox)):
                source = widget.property("_jarvis_i18n_source")
                last = widget.property("_jarvis_i18n_last_text")
                if source is None or (last is not None and widget.text() != last):
                    source = widget.text()
                    widget.setProperty("_jarvis_i18n_source", source)
                translated = tr(source, self._language)
                if widget.text() != translated:
                    widget.setText(translated)
                widget.setProperty("_jarvis_i18n_last_text", translated)
                tip = widget.property("_jarvis_i18n_tooltip")
                if tip is None:
                    tip = widget.toolTip()
                    widget.setProperty("_jarvis_i18n_tooltip", tip)
                if tip:
                    widget.setToolTip(tr(tip, self._language))
            elif isinstance(widget, QLineEdit):
                source = widget.property("_jarvis_i18n_placeholder")
                last = widget.property("_jarvis_i18n_last_placeholder")
                if source is None or (last is not None and widget.placeholderText() != last):
                    source = widget.placeholderText()
                    widget.setProperty("_jarvis_i18n_placeholder", source)
                if source:
                    translated = tr(source, self._language)
                    widget.setPlaceholderText(translated)
                    widget.setProperty("_jarvis_i18n_last_placeholder", translated)
            elif isinstance(widget, QComboBox):
                originals = widget.property("_jarvis_i18n_items")
                if not isinstance(originals, list) or len(originals) != widget.count():
                    originals = [widget.itemText(i) for i in range(widget.count())]
                    widget.setProperty("_jarvis_i18n_items", originals)
                current_data = widget.currentData()
                current_index = widget.currentIndex()
                for index, original in enumerate(originals):
                    widget.setItemText(index, tr(original, self._language))
                if current_data is not None:
                    restored = widget.findData(current_data)
                    if restored >= 0:
                        widget.setCurrentIndex(restored)
                elif current_index >= 0:
                    widget.setCurrentIndex(current_index)

    def _make_page(self, key, title, detail):
        page = QWidget()
        page.setStyleSheet("background:transparent;")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(12)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        eyebrow = QLabel("JARVIS  /  CONFIGURAÇÕES DO SISTEMA")
        eyebrow.setStyleSheet(f"color:{CYAN};font-size:8px;font-weight:800;letter-spacing:1.8px;")
        h = QLabel(title)
        h.setStyleSheet(f"color:{TEXT};font-size:23px;font-weight:700;")
        d = QLabel(detail)
        d.setWordWrap(True)
        d.setStyleSheet(f"color:rgba(174,188,220,205);font-size:10px;")
        heading.addWidget(eyebrow)
        heading.addWidget(h)
        heading.addWidget(d)
        layout.addLayout(heading)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner.setStyleSheet("background:transparent;")
        body = QVBoxLayout(inner)
        body.setContentsMargins(0, 4, 10, 12)
        body.setSpacing(12)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)
        self._pages[key] = page
        self.stack.addWidget(page)
        return body, inner

    def _card(self, title, detail, action, key, accent=VIOLET):
        card = QFrame()
        card.setObjectName("WorkspaceOverviewCard")
        card.setMinimumHeight(154)
        card.setStyleSheet(f"""
            QFrame#WorkspaceOverviewCard {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 rgba(24,24,51,190), stop:1 rgba(9,15,31,205));
                border: 1px solid rgba(130,145,198,58);
                border-radius: 17px;
            }}
            QFrame#WorkspaceOverviewCard:hover {{
                border: 1px solid rgba(85,231,222,145);
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 rgba(32,29,66,205), stop:1 rgba(10,21,38,220));
            }}
        """)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(17, 15, 17, 15)
        lay.setSpacing(8)

        head = QHBoxLayout()
        glyph = QLabel("◈")
        glyph.setStyleSheet(f"color:{accent};font-size:16px;font-weight:700;background:transparent;")
        cap = QLabel(title)
        cap.setStyleSheet(f"color:{accent};font-size:9px;font-weight:800;letter-spacing:1.15px;background:transparent;")
        tag = QLabel("MODULE")
        tag.setStyleSheet("color:rgba(150,166,205,125);font-size:7px;font-weight:700;letter-spacing:1.3px;background:transparent;")
        head.addWidget(glyph)
        head.addWidget(cap, 1)
        head.addWidget(tag)
        lay.addLayout(head)

        desc = QLabel(detail)
        desc.setWordWrap(True)
        desc.setMinimumHeight(30)
        desc.setStyleSheet(f"color:rgba(177,190,220,210);font-size:9px;background:transparent;")
        lay.addWidget(desc, 1)

        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet(f"background:rgba(145,158,205,34);border:0;")
        lay.addWidget(separator)

        btn = QPushButton(action)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setMinimumHeight(34)
        btn.clicked.connect(lambda _=False, k=key: self.set_page(k))
        btn.setStyleSheet(f"""
            QPushButton {{
                color: {TEXT};
                background: rgba(255,255,255,8);
                border: 1px solid rgba(150,145,210,95);
                border-left: 2px solid {accent};
                border-radius: 10px;
                padding: 6px 12px;
                text-align: left;
                font-size: 8px;
                font-weight: 800;
                letter-spacing: .7px;
            }}
            QPushButton:hover {{
                color: white;
                background: rgba(85,231,222,25);
                border: 1px solid {CYAN};
            }}
        """)
        lay.addWidget(btn)
        return card

    def _style_action(self, button, accent=VIOLET, primary=False):
        button.setStyleSheet(f"""
            QPushButton {{
                color:{TEXT};
                background:{'rgba(105,88,205,105)' if primary else 'rgba(255,255,255,7)'};
                border:1px solid {accent};
                border-radius:11px;
                padding:8px 14px;
                font-size:9px;
                font-weight:800;
                letter-spacing:.65px;
            }}
            QPushButton:hover {{ color:white; background:rgba(55,205,199,34); border-color:{CYAN}; }}
            QPushButton:pressed {{ background:rgba(105,88,205,145); }}
            QPushButton:disabled {{ color:#59627e; border-color:#333d59; }}
        """)

    def _build_overview(self):
        body, inner = self._make_page(
            "overview", "Neural control center",
            "Live configuration and system modules — connected directly to this JARVIS installation."
        )
        try:
            from memory.config_manager import get_provider_mode, get_pipeline
            mode = get_provider_mode()
            pipe = get_pipeline() or {}
            engine_text = ("GEMINI LIVE" if mode != "pipeline" else
                           "PIPELINE  ·  %s / %s / %s" %
                           tuple(str(pipe.get(k) or "not set").upper() for k in ("stt", "llm", "tts")))
        except Exception:
            engine_text = "ENGINE STATUS UNAVAILABLE"
        try:
            cfg = self.win._read_full_config() if hasattr(self.win, "_read_full_config") else {}
        except Exception:
            cfg = {}
        name = (getattr(self.win, "_assistant_name", None) or cfg.get("assistant_name") or "JARVIS")
        identity_detail = (
            f"{name} · Nome, voz, aparência e motor de conversa."
            if self._language == "pt-BR"
            else f"{name} · Assistant name, voice, color and conversation mode."
        )
        grid = QGridLayout()
        grid.setSpacing(12)
        cards = [
            self._card("ENGINE CORE", engine_text, "MANAGE MODELS  →", "engine", VIOLET),
            self._card("VOICE & AUDIO", "Microphone, speakers, voice route and input/output levels.", "CONFIGURE AUDIO  →", "audio", CYAN),
            self._card("MEMORY", "Inspect, search, update and remove stored memories.", "OPEN MEMORY  →", "memory", "#b49aff"),
            self._card("EXTENSIONS", "Installed plugins, capabilities and their configuration.", "MANAGE EXTENSIONS  →", "plugins", "#ffb45d"),
            self._card("IDENTITY", identity_detail, "CUSTOMIZE JARVIS  →", "identity", "#77b9ff"),
            self._card("IOT ECOSYSTEM", "Home Assistant, MQTT, ESP32, Raspberry Pi, smart lights, switches and sensors.", "MANAGE DEVICES  →", "iot", CYAN),
            self._card("REMOTE ACCESS", "Secure access session and device pairing.", "OPEN REMOTE  →", "remote", "#ff829d"),
            self._card("GEMINI API", "Add or replace the Gemini API key used by this installation.", "ADD / CHANGE API KEY  →", "setup", CYAN),
        ]
        for i, card in enumerate(cards):
            grid.addWidget(card, i // 3, i % 3)
        body.addLayout(grid)
        note = QLabel("LIVE CONFIGURATION  ·  LOCAL SECRETS STAY MASKED  ·  CHANGES APPLY THROUGH THE ORIGINAL ENGINE")
        note.setStyleSheet(f"color:{MUTED};font-size:8px;letter-spacing:1px;padding:6px;")
        body.addWidget(note)
        body.addStretch(1)

    def _build_panel_page(self, key):
        titles = {
            "engine": ("Engine core", "Routing for hearing, reasoning, speaking, background requests and coding."),
            "audio": ("Voice & audio", "Select the real input/output devices and test the signal path."),
            "memory": ("Memory", "Review and maintain the assistant's persistent memory."),
            "plugins": ("Extensions", "Enable or disable installed capabilities."),
            "plugin_settings": ("Extension setup", "Configure credentials and settings for connected modules."),
            "iot": ("IoT ecosystem", "Connect a broker and manage the devices JARVIS is allowed to read or control."),
            "identity": ("Identity", "Assistant identity, voice, appearance and conversation engine."),
            "remote": ("Remote access", "Generate a secure pairing session for another device."),
            "setup": ("Initial setup", "Connect JARVIS to its conversation service and finish the local setup."),
        }
        if key not in titles:
            return
        title, detail = titles[key]
        body, inner = self._make_page(key, title, detail)

        back = QPushButton("←  VOLTAR À VISÃO GERAL" if self.embedded else "←  BACK TO SYSTEM")
        self._style_action(back, VIOLET)
        back.clicked.connect(lambda: self.set_page("overview"))
        body.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        if key == "plugins":
            setup = QPushButton("CONFIGURE EXTENSION SETTINGS  →")
            self._style_action(setup, CYAN)
            setup.clicked.connect(lambda: self.set_page("plugin_settings"))
            body.addWidget(setup)

        try:
            panel = self._create_panel(key, inner)
            self._panels[key] = panel
            if panel is not None:
                body.addWidget(panel, 0)
            else:
                msg = QLabel("This module is not available in the current installation.")
                msg.setStyleSheet(f"color:{MUTED};padding:20px;")
                body.addWidget(msg)
        except Exception as exc:
            err = QLabel("%s  ·  %s" % (type(exc).__name__, str(exc)[:220]))
            err.setWordWrap(True)
            err.setStyleSheet(f"color:{DANGER};padding:18px;")
            body.addWidget(err)
            if hasattr(self.win, "_log"):
                self.win._log.append_log("ERR: %s page failed: %s" % (key, type(exc).__name__))
        body.addStretch(1)


    def _module_frame(self, parent, title, detail="", width=920):
        frame = QFrame(parent)
        frame.setObjectName("WorkspaceModule")
        frame.setMinimumWidth(0)
        frame.setMaximumWidth(width)
        frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        frame.setStyleSheet(f"""
            QFrame#WorkspaceModule {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 rgba(18,20,43,194), stop:1 rgba(8,13,29,220));
                border: 1px solid rgba(135,122,220,92);
                border-radius: 17px;
            }}
            QLabel {{ color:{TEXT}; background:transparent; }}
            QLineEdit, QComboBox, QTextEdit, QPlainTextEdit {{
                color:{TEXT};
                background: rgba(255,255,255,8);
                border:1px solid rgba(130,145,195,88);
                border-radius:11px;
                padding:9px 11px;
                selection-background-color:rgba(105,88,205,170);
            }}
            QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{
                background:rgba(20,28,52,220);
                border:1px solid {CYAN};
            }}
            QComboBox QAbstractItemView {{
                color:{TEXT}; background:#101a32;
                selection-background-color:#50479b;
            }}
            QScrollArea {{ background:transparent; border:0; }}
            QCheckBox {{ color:{TEXT}; spacing:8px; }}
            QSlider::groove:horizontal {{
                height:4px; background:rgba(145,155,200,45); border-radius:2px;
            }}
            QSlider::handle:horizontal {{
                width:14px; margin:-5px 0; border-radius:7px;
                background:{CYAN}; border:1px solid rgba(255,255,255,150);
            }}
        """)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        head = QVBoxLayout()
        head.setSpacing(4)
        h = QLabel(title.upper())
        h.setStyleSheet(f"color:{CYAN};font-size:10px;font-weight:800;letter-spacing:1.4px;background:transparent;")
        head.addWidget(h)
        if detail:
            d = QLabel(detail)
            d.setWordWrap(True)
            d.setStyleSheet(f"color:{MUTED};font-size:9px;background:transparent;")
            head.addWidget(d)
        layout.addLayout(head)
        return frame, layout

    def _section_card(self, parent_layout, title, detail=""):
        card = QFrame()
        card.setObjectName("WorkspaceSection")
        card.setStyleSheet(f"""
            QFrame#WorkspaceSection {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 rgba(25,31,60,175), stop:1 rgba(13,20,40,155));
                border:1px solid rgba(120,139,196,78);
                border-radius:14px;
            }}
        """)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        label = QLabel(title.upper())
        label.setStyleSheet(f"color:{VIOLET};font-size:9px;font-weight:800;letter-spacing:1px;background:transparent;")
        lay.addWidget(label)
        if detail:
            sub = QLabel(detail)
            sub.setWordWrap(True)
            sub.setStyleSheet(f"color:{MUTED};font-size:8px;background:transparent;")
            lay.addWidget(sub)
        parent_layout.addWidget(card)
        return card, lay

    def _field(self, layout, label, widget, hint=""):
        cap = QLabel(label.upper())
        cap.setStyleSheet(f"color:rgba(155,174,218,220);font-size:8px;font-weight:800;letter-spacing:1px;background:transparent;")
        layout.addWidget(cap)
        layout.addWidget(widget)
        if hint:
            note = QLabel(hint)
            note.setWordWrap(True)
            note.setStyleSheet(f"color:{MUTED};font-size:8px;background:transparent;")
            layout.addWidget(note)

    def _action_button(self, label, accent=VIOLET, primary=False):
        button = QPushButton(label)
        button.setMinimumHeight(38)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(f"""
            QPushButton {{
                color:{TEXT};
                background:{'rgba(105,88,205,105)' if primary else 'rgba(255,255,255,8)'};
                border:1px solid {accent};
                border-radius:11px;
                padding:8px 14px;
                font-size:9px;
                font-weight:800;
                letter-spacing:.65px;
            }}
            QPushButton:hover {{ background:rgba(55,205,199,35); border-color:{CYAN}; }}
            QPushButton:disabled {{ color:#59627e; border-color:#333d59; }}
        """)
        return button

    def _status_label(self, text=""):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"color:{MUTED};font-size:8px;background:transparent;")
        return label

    def _create_panel(self, key, parent):
        if key == "engine":
            from gui.providers_holo import ProvidersHoloOverlay
            panel = ProvidersHoloOverlay(parent=parent)
            panel.changed.connect(self.win._on_providers_applied)
            return panel
        if key == "audio":
            return self._build_audio_panel(parent)
        if key == "memory":
            return self._build_memory_panel(parent)
        if key == "plugins":
            return self._build_plugins_panel(parent)
        if key == "plugin_settings":
            return self._build_plugin_settings_panel(parent)
        if key == "iot":
            return self._build_iot_panel(parent)
        if key == "identity":
            return self._build_identity_panel(parent)
        if key == "remote":
            return self._build_remote_panel(parent)
        if key == "setup":
            return self._build_setup_panel(parent)
        return None

    def _build_identity_panel(self, parent):
        from gui.theme import DEFAULT_UI_COLOR, _read_full_config
        from memory.config_manager import AVAILABLE_VOICES, DEFAULT_VOICE, get_provider_mode, get_app_language
        from core.i18n import LANGUAGE_CHOICES, tr
        cfg = _read_full_config()
        frame, root = self._module_frame(
            parent, "Assistant identity",
            "Personalize the JARVIS interface and conversation. Changes are applied to the running session."
        )
        card, form = self._section_card(root, "Profile", "The assistant name appears throughout the desktop interface.")
        name = QLineEdit(str(cfg.get("assistant_name") or "JARVIS"))
        user = QLineEdit(str(cfg.get("user_name") or ""))
        user.setPlaceholderText("Optional")
        self._field(form, "Assistant name", name)
        self._field(form, "Your name", user, "Leave blank when you prefer the assistant to address you automatically.")
        card, form = self._section_card(root, "Voice and engine", "Choose the Live voice and the conversation engine.")
        voice = QComboBox()
        voice.addItems(AVAILABLE_VOICES)
        voice.setCurrentText(str(cfg.get("voice_name") or DEFAULT_VOICE))
        engine = QComboBox()
        engine.addItem("Gemini Live", "gemini")
        engine.addItem("JARVIS Voice pipeline", "pipeline")
        current_mode = get_provider_mode()
        engine.setCurrentIndex(max(0, engine.findData(current_mode)))
        self._field(form, "Assistant voice", voice)
        self._field(form, "Conversation engine", engine)
        language = QComboBox()
        for label, code in LANGUAGE_CHOICES:
            language.addItem(label, code)
        language.setCurrentIndex(max(0, language.findData(get_app_language())))
        self._field(
            form, "JARVIS language", language,
            "Choose the language used for the interface, assistant replies and speech."
        )
        card, form = self._section_card(root, "Visual identity", "Set the accent color used by the JARVIS HUD and controls.")
        color = QLineEdit(str(cfg.get("ui_color") or DEFAULT_UI_COLOR))
        color.setPlaceholderText("#8262ff")
        self._field(form, "Accent color (hex)", color, "Enter a six-digit color such as #8262ff. A valid value previews immediately.")
        def preview(value):
            value = str(value or "").strip()
            if len(value) == 7 and value.startswith("#"):
                try:
                    int(value[1:], 16)
                    self.win._preview_ui_color(value)
                except ValueError:
                    pass
        color.textEdited.connect(preview)
        card, form = self._section_card(root, "Gemini credentials", "Leave blank to keep the currently saved key. Secret values are never displayed.")
        key = QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        key.setPlaceholderText("Paste a new Gemini API key to replace it")
        self._field(form, "Gemini API key", key)
        status = self._status_label()
        root.addWidget(status)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save = self._action_button("SAVE IDENTITY", CYAN, True)
        save.clicked.connect(lambda: self._save_identity(name, user, color, voice, engine, language, key, status))
        buttons.addWidget(save)
        root.addLayout(buttons)
        return frame

    def _save_identity(self, name, user, color, voice, engine, language, key, status):
        hex_color = color.text().strip() or "#8262ff"
        from core.i18n import tr
        if len(hex_color) != 7 or not hex_color.startswith("#"):
            self._set_i18n_text(status, "Use a valid hexadecimal color, for example #8262ff.")
            status.setStyleSheet(f"color:{DANGER};background:transparent;")
            return
        try:
            int(hex_color[1:], 16)
        except ValueError:
            self._set_i18n_text(status, "Use a valid hexadecimal color, for example #8262ff.")
            status.setStyleSheet(f"color:{DANGER};background:transparent;")
            return
        self.win._apply_name_update(
            name.text().strip(), user.text().strip(), hex_color,
            voice.currentText(), engine.currentData(), key.text().strip(),
            language.currentData()
        )
        self._set_i18n_text(status, "Identity saved. The JARVIS interface has been updated.")
        status.setStyleSheet(f"color:{CYAN};background:transparent;")

    def _build_setup_panel(self, parent):
        from gui.theme import _read_full_config
        from memory.config_manager import has_gemini_key
        import platform

        cfg = _read_full_config()
        frame, root = self._module_frame(
            parent,
            "Connect your JARVIS",
            "Each installation uses its owner's Gemini API key. No developer key is bundled or shared."
        )

        card, form = self._section_card(
            root,
            "Primary AI engine",
            "This key powers the main JARVIS conversation and its tool orchestration."
        )
        key = QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        key.setPlaceholderText("Paste your personal Gemini API key")
        self._field(form, "Your Gemini API key", key)

        help_link = QLabel(
            '<a href="https://aistudio.google.com/apikey">Create or manage a key in Google AI Studio ↗</a>'
        )
        help_link.setOpenExternalLinks(True)
        help_link.setStyleSheet(f"color:{CYAN};font-size:9px;background:transparent;")
        form.addWidget(help_link)

        if has_gemini_key():
            saved = self._status_label(
                "A key is already present in this local profile. Enter the key "
                "you want this installation to use; the saved value is never shown."
            )
            form.addWidget(saved)

        card, form = self._section_card(
            root,
            "Installation",
            "The operating system is stored locally with your preferences."
        )
        os_box = QComboBox()
        for label, value in (
            ("Windows", "Windows"),
            ("macOS", "Darwin"),
            ("Linux", "Linux"),
        ):
            os_box.addItem(label, value)
        detected = platform.system()
        os_box.setCurrentIndex(max(0, os_box.findData(detected)))
        self._field(form, "Operating system", os_box)

        status = self._status_label(
            "The key is checked with Google and saved in your operating-system "
            "credential vault (Windows Credential Locker, macOS Keychain or Linux Secret Service)."
        )
        root.addWidget(status)

        button = self._action_button("VALIDATE AND CONNECT", CYAN, True)
        button.clicked.connect(
            lambda: self._start_setup_validation(key, os_box, status, button)
        )
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button)
        root.addLayout(row)
        return frame

    def _start_setup_validation(self, key_widget, os_box, status, button):
        key = key_widget.text().strip()
        if len(key) < 20:
            self._set_i18n_text(status, "Paste a complete Gemini API key before continuing.")
            status.setStyleSheet(f"color:{DANGER};background:transparent;")
            key_widget.setFocus()
            return

        os_name = os_box.currentData()
        button.setEnabled(False)
        self._set_i18n_text(button, "VALIDATING WITH GOOGLE...")
        self._set_i18n_text(status, "Checking the API key securely. The secret is not displayed or logged.")
        status.setStyleSheet(f"color:{MUTED};background:transparent;")

        def worker():
            try:
                from core.api_key_validation import validate_gemini_api_key
                ok, message = validate_gemini_api_key(key)
            except Exception:
                ok = False
                message = (
                    "The API validation service could not start. Check the "
                    "installation and try again."
                )
            self.setup_validation_finished.emit({
                "ok": bool(ok),
                "message": str(message),
                "key": key,
                "os_name": os_name,
                "status": status,
                "button": button,
                "key_widget": key_widget,
            })

        threading.Thread(
            target=worker,
            name="jarvis-api-key-validation",
            daemon=True,
        ).start()

    def _on_setup_validation_finished(self, result):
        status = result.get("status")
        button = result.get("button")
        if button is not None:
            button.setEnabled(True)
            self._set_i18n_text(button, "VALIDATE AND CONNECT")

        if not result.get("ok"):
            if status is not None:
                self._set_i18n_text(status, str(result.get("message") or "The API key could not be validated."))
                status.setStyleSheet(f"color:{DANGER};background:transparent;")
            return

        try:
            self.win._on_setup_done(
                result.get("key", ""),
                result.get("os_name", ""),
                validated=True,
            )
        except Exception as exc:
            if status is not None:
                self._set_i18n_text(status, "The API key was validated, but local setup could not be saved: " + type(exc).__name__)
                status.setStyleSheet(f"color:{DANGER};background:transparent;")
            return

        key_widget = result.get("key_widget")
        if key_widget is not None:
            key_widget.clear()
        if status is not None:
            self._set_i18n_text(status, "API key validated and saved locally. JARVIS is ready.")
            status.setStyleSheet(f"color:{CYAN};background:transparent;")
        self.set_page("overview")

    def _build_audio_panel(self, parent):
        from core.audio_devices import list_devices, DEFAULT_LABEL, get_output_volume, set_output_volume
        from memory.config_manager import (
            get_input_device, get_output_device, save_input_device, save_output_device,
            get_speech_volume,
        )
        frame, root = self._module_frame(
            parent, "Voice and audio",
            "Select the actual microphone and speakers used by JARVIS. Device tests run in a worker and do not freeze the interface."
        )
        self._audio_test_widgets = {}
        card, form = self._section_card(root, "Microphone", "This is the input device JARVIS listens to.")
        inp = QComboBox()
        inp.addItem(DEFAULT_LABEL, "")
        for device in list_devices("input"):
            inp.addItem(device, device)
        selected = get_input_device()
        idx = inp.findData(selected)
        if selected and idx < 0:
            inp.addItem(selected + "  (not connected)", selected)
            idx = inp.count() - 1
        inp.setCurrentIndex(max(0, idx))
        self._field(form, "Input device", inp)
        in_status = self._status_label()
        form.addWidget(in_status)
        in_test = self._action_button("TEST MICROPHONE", VIOLET)
        in_test.clicked.connect(lambda: self._run_audio_test("input", inp.currentData() or "", in_test, in_status))
        form.addWidget(in_test)
        card, form = self._section_card(root, "Speakers", "This is the output device used for spoken replies.")
        out = QComboBox()
        out.addItem(DEFAULT_LABEL, "")
        for device in list_devices("output"):
            out.addItem(device, device)
        selected_out = get_output_device()
        idx = out.findData(selected_out)
        if selected_out and idx < 0:
            out.addItem(selected_out + "  (not connected)", selected_out)
            idx = out.count() - 1
        out.setCurrentIndex(max(0, idx))
        self._field(form, "Output device", out)
        out_status = self._status_label()
        form.addWidget(out_status)
        out_test = self._action_button("PLAY TEST TONE", CYAN)
        out_test.clicked.connect(lambda: self._run_audio_test("output", out.currentData() or "", out_test, out_status))
        form.addWidget(out_test)
        volume = None
        try:
            volume = get_output_volume(out.currentData() or "")
        except Exception:
            volume = None
        if volume is not None:
            card, form = self._section_card(root, "Output level", "The slider applies to the selected output device.")
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(int(volume))
            label = QLabel(str(int(volume)) + "%")
            label.setStyleSheet(f"color:{CYAN};font-weight:700;background:transparent;")
            slider.valueChanged.connect(lambda v: label.setText(str(v) + "%"))
            slider.sliderReleased.connect(lambda s=slider, cb=out: self._save_output_volume(s.value(), cb.currentData() or "", out_status))
            form.addWidget(slider)
            form.addWidget(label)

        # This gain is applied to JARVIS PCM itself, so it also works when
        # macOS/Waves cannot adjust the app's PortAudio stream volume.
        card, form = self._section_card(
            root, "JARVIS voice volume",
            "Adjust only JARVIS speech. This does not change macOS volume or other apps."
        )
        speech_slider = QSlider(Qt.Orientation.Horizontal)
        speech_slider.setRange(0, 100)
        speech_value = get_speech_volume()
        speech_slider.setValue(speech_value)
        speech_label = QLabel(str(speech_value) + "%")
        speech_label.setStyleSheet(f"color:{CYAN};font-weight:700;background:transparent;")
        speech_slider.valueChanged.connect(lambda v: speech_label.setText(str(v) + "%"))
        speech_status = self._status_label("Changes are saved when you release the slider.")
        speech_slider.sliderReleased.connect(
            lambda s=speech_slider, st=speech_status: self._save_speech_volume(s.value(), st)
        )
        form.addWidget(speech_slider)
        form.addWidget(speech_label)
        form.addWidget(speech_status)

        status = self._status_label("Applying device changes reconnects the conversation. Your transcript and memory remain saved.")
        root.addWidget(status)
        row = QHBoxLayout()
        row.addStretch(1)
        apply_btn = self._action_button("APPLY DEVICES", CYAN, True)
        apply_btn.clicked.connect(lambda: self._save_audio_devices(inp, out, status))
        row.addWidget(apply_btn)
        root.addLayout(row)
        return frame

    def _run_audio_test(self, kind, name, button, status):
        button.setEnabled(False)
        self._set_i18n_text(status, "Testing…")
        status.setStyleSheet(f"color:{MUTED};background:transparent;")
        self._audio_test_widgets[kind] = (button, status)
        def worker():
            try:
                from core.audio_devices import measure_input, play_tone
                result = measure_input(name, seconds=2.5) if kind == "input" else play_tone(name, seconds=0.6)
                self.audio_test_finished.emit(kind, bool(result.get("ok")), str(result.get("verdict") or "Test completed."))
            except Exception as exc:
                self.audio_test_finished.emit(kind, False, str(exc))
        import threading
        threading.Thread(target=worker, daemon=True, name="jarvis-audio-settings-test").start()

    def _on_audio_test_finished(self, kind, ok, message):
        button, status = self._audio_test_widgets.get(kind, (None, None))
        if button is not None:
            button.setEnabled(True)
        if status is not None:
            self._set_i18n_text(status, message)
            status.setStyleSheet(f"color:{CYAN if ok else DANGER};background:transparent;")

    def _save_output_volume(self, value, name, status):
        try:
            from core.audio_devices import set_output_volume
            if set_output_volume(value, name):
                self._set_i18n_text(status, "Output level updated.")
            else:
                self._set_i18n_text(status, "The selected output does not expose a software volume control.")
        except Exception as exc:
            self._set_i18n_text(status, "Could not change output level: " + str(exc)[:140])

    def _save_speech_volume(self, value, status):
        try:
            from memory.config_manager import save_speech_volume
            save_speech_volume(value)
            self._set_i18n_text(status, f"JARVIS voice volume saved: {int(value)}%.")
            status.setStyleSheet(f"color:{CYAN};background:transparent;")
        except Exception as exc:
            self._set_i18n_text(status, "Could not save JARVIS voice volume: " + str(exc)[:140])
            status.setStyleSheet(f"color:{DANGER};background:transparent;")

    def _save_audio_devices(self, inp, out, status):
        try:
            from memory.config_manager import save_input_device, save_output_device
            save_input_device(inp.currentData() or "")
            save_output_device(out.currentData() or "")
            self.win._on_audio_devices_applied()
            self._set_i18n_text(status, "Devices saved. JARVIS is reconnecting to the selected audio path.")
            status.setStyleSheet(f"color:{CYAN};background:transparent;")
        except Exception as exc:
            self._set_i18n_text(status, "Could not save audio devices: " + str(exc)[:180])
            status.setStyleSheet(f"color:{DANGER};background:transparent;")

    def _build_memory_panel(self, parent):
        from memory.memory_manager import all_entries_for_ui
        frame, root = self._module_frame(
            parent, "Persistent memory",
            "Review exactly what JARVIS remembers. Edit, search, import, or remove entries stored locally."
        )
        tools_card, tools = self._section_card(root, "Search and filter")
        row = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText("Search by category, key, value or date…")
        category = QComboBox()
        category.addItem("All categories", "all")
        for cat in ("identity", "preferences", "projects", "relationships", "wishes", "notes", "sessions"):
            category.addItem(cat.replace("_", " ").title(), cat)
        row.addWidget(search, 1)
        row.addWidget(category)
        tools.addLayout(row)

        # Conflicting proposals are kept outside the active facts. The user can
        # review and resolve each one explicitly from the same memory workspace.
        conflict_card, conflict_layout = self._section_card(
            root, "Conflict review",
            "Rejected memory updates stay here until you choose which value to keep. Nothing is resolved automatically."
        )
        conflict_summary = self._status_label()
        conflict_layout.addWidget(conflict_summary)
        conflict_actions = QHBoxLayout()
        conflict_review_btn = self._action_button("REVIEW CONFLICTS", DANGER)
        conflict_review_btn.setToolTip("Review and explicitly resolve rejected memory proposals.")
        conflict_review_btn.clicked.connect(
            lambda: self._review_memory_conflicts(update_conflict_status)
        )
        conflict_actions.addWidget(conflict_review_btn)
        conflict_scan_btn = self._action_button("SCAN DISAGREEMENTS", CYAN)
        conflict_scan_btn.setToolTip("Find differing values saved under the same identity field; no data is changed.")
        conflict_scan_btn.clicked.connect(self._scan_memory_disagreements)
        conflict_actions.addWidget(conflict_scan_btn)
        conflict_actions.addStretch(1)
        conflict_layout.addLayout(conflict_actions)

        def update_conflict_status():
            from memory.memory_manager import list_memory_conflicts
            report = list_memory_conflicts(limit=100)
            pending = int(report.get("pending", 0))
            total = int(report.get("total", 0))
            if pending:
                conflict_summary.setText(
                    f"{pending} unresolved proposal(s) · {total} pending review record(s). "
                    "The saved facts remain unchanged until you decide."
                )
            else:
                conflict_summary.setText("No unresolved memory proposals.")

        health_card, health_layout = self._section_card(
            root, "Memory integrity",
            "Check local storage, last-known-good backup and recovery sidecars without exposing their private contents."
        )
        health_summary = self._status_label()
        health_layout.addWidget(health_summary)
        health_btn = self._action_button("CHECK MEMORY HEALTH", CYAN)
        health_layout.addWidget(health_btn)

        def update_memory_health_status():
            from memory.memory_manager import get_memory_health_report
            report = get_memory_health_report()
            state = {
                "healthy": "HEALTHY",
                "review_recommended": "REVIEW RECOMMENDED",
                "warning": "WARNING",
            }.get(report.get("status"), "UNKNOWN")
            health_summary.setText(
                f"{state} · {report.get('fact_count', 0)} facts · "
                f"{report.get('session_count', 0)} session summaries · "
                f"{report.get('pending_conflicts', 0)} pending conflicts"
            )

        def show_memory_health():
            update_memory_health_status()
            self._show_memory_health()

        health_btn.clicked.connect(show_memory_health)
        list_card, list_layout = self._section_card(root, "Stored entries")
        summary = self._status_label()
        list_layout.addWidget(summary)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(250)
        scroll.setMaximumHeight(500)
        inner = QWidget()
        rows_layout = QVBoxLayout(inner)
        rows_layout.setContentsMargins(0, 0, 8, 0)
        rows_layout.setSpacing(8)
        scroll.setWidget(inner)
        list_layout.addWidget(scroll)
        actions = QHBoxLayout()
        import_btn = self._action_button("IMPORT NOTE", VIOLET)
        import_btn.clicked.connect(lambda: self._import_memory_note())
        actions.addWidget(import_btn)
        review_btn = self._action_button("REVIEW DUPLICATES", CYAN)
        review_btn.clicked.connect(self._review_memory_duplicates)
        review_btn.setToolTip("Find repeated or very similar saved facts without deleting anything.")
        actions.addWidget(review_btn)
        actions.addStretch(1)
        list_layout.addLayout(actions)
        def refresh():
            update_conflict_status()
            while rows_layout.count():
                item = rows_layout.takeAt(0)
                child = item.widget()
                if child is not None:
                    child.hide()
                    child.deleteLater()
            all_rows = all_entries_for_ui()
            q = search.text().casefold().strip()
            cat = category.currentData() or "all"
            rows = [r for r in all_rows if (cat == "all" or r.get("category") == cat) and
                    (not q or q in str(r.get("key", "")).casefold() or
                     q in str(r.get("label", "")).casefold() or
                     q in str(r.get("value", "")).casefold() or
                     q in str(r.get("category", "")).casefold() or
                     q in str(r.get("updated", "")).casefold() or
                     q in str(r.get("source_label", "")).casefold() or
                     q in str(r.get("confidence_label", "")).casefold() or
                     q in str(r.get("freshness_label", "")).casefold())]
            total_entries = len(all_rows)
            review_due_count = sum(
                1 for item in all_rows
                if item.get("category") != "sessions" and item.get("is_due")
            )
            summary_text = (
                f"{len(rows)} de {total_entries} registros exibidos · {review_due_count} precisam de revisão · salvos neste computador"
                if self._language == "pt-BR"
                else f"{len(rows)} of {total_entries} entries shown · {review_due_count} need review · stored on this computer"
            )
            summary.setText(summary_text)
            if not rows:
                empty = QLabel("No memories match this filter.")
                empty.setStyleSheet(f"color:{MUTED};background:transparent;padding:18px;")
                rows_layout.addWidget(empty)
            for r in rows:
                item_card = QFrame()
                item_card.setObjectName("MemoryEntry")
                item_card.setStyleSheet("QFrame#MemoryEntry{background:rgba(8,14,31,190);border:1px solid rgba(110,128,188,70);border-radius:10px;}")
                row_l = QVBoxLayout(item_card)
                row_l.setContentsMargins(12, 10, 12, 10)
                row_l.setSpacing(5)
                top = QHBoxLayout()
                title = QLabel(r.get("label") or str(r.get("key", "Memory")).replace("_", " "))
                title.setStyleSheet(f"color:{TEXT};font-weight:700;background:transparent;")
                top.addWidget(title, 1)
                origin = str(r.get("source_label") or "Origin unknown")
                confidence = r.get("confidence")
                confidence_text = (f"{float(confidence):.0%} · {r.get('confidence_label', 'unknown')}"
                                   if confidence is not None else "confidence unknown")
                freshness = str(r.get("freshness_label") or "Freshness unknown")
                reference_at = str(r.get("reference_at") or r.get("updated") or "")
                verified_text = (
                    "verified " + str(r.get("verified_at") or "")[:10]
                    if r.get("reference_kind") == "verified" else
                    ("recorded " + reference_at[:10] if reference_at else "date unknown")
                )
                meta = QLabel(str(r.get("category") or "notes").upper() + "  ·  " +
                              str(r.get("updated") or "—") + "  ·  " + origin + "  ·  " +
                              confidence_text + "  ·  " + freshness + "  ·  " + verified_text)
                meta.setStyleSheet(f"color:{CYAN};font-size:8px;background:transparent;")
                top.addWidget(meta)
                row_l.addLayout(top)
                value = QLabel(str(r.get("value", "")))
                value.setWordWrap(True)
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                value.setStyleSheet(f"color:{MUTED};font-size:9px;background:transparent;")
                row_l.addWidget(value)
                buttons = QHBoxLayout()
                if r.get("category") != "sessions":
                    verify = self._action_button("VERIFY", CYAN)
                    verify.setMinimumHeight(28)
                    verify.setToolTip("Confirm that this fact is still accurate; its content will not change.")
                    verify.clicked.connect(
                        lambda _=False, rr=dict(r), fn=refresh: self._verify_memory_entry(rr, fn)
                    )
                    buttons.addWidget(verify)
                    edit = self._action_button("EDIT", VIOLET)
                    edit.setMinimumHeight(28)
                    edit.clicked.connect(lambda _=False, rr=dict(r), fn=refresh: self._edit_memory_entry(rr, fn))
                    buttons.addWidget(edit)
                forget_btn = self._action_button("FORGET", DANGER)
                forget_btn.setMinimumHeight(28)
                forget_btn.clicked.connect(lambda _=False, rr=dict(r), fn=refresh: self._forget_memory_entry(rr, fn))
                buttons.addWidget(forget_btn)
                buttons.addStretch(1)
                row_l.addLayout(buttons)
                rows_layout.addWidget(item_card)
            rows_layout.addStretch(1)
            self._apply_translations()
        search.textChanged.connect(refresh)
        category.currentIndexChanged.connect(refresh)
        update_memory_health_status()
        refresh()
        return frame

    def _review_memory_duplicates(self):
        from memory.memory_manager import find_memory_duplicate_candidates

        report = find_memory_duplicate_candidates(limit=20)
        candidates = report["candidates"]
        if not candidates:
            message = (
                f"No duplicate candidates were found in {report['scanned_entries']} scanned facts."
            )
        else:
            lines = []
            for candidate in candidates:
                left, right = candidate["left"], candidate["right"]
                kind = "EXACT DUPLICATE" if candidate["kind"] == "exact" else (
                    f"NEAR MATCH · {candidate['similarity']:.0%}"
                )
                left_confidence = (
                    f"{left['confidence']:.0%} {left['confidence_label']}"
                    if left["confidence"] is not None else "confidence unknown"
                )
                right_confidence = (
                    f"{right['confidence']:.0%} {right['confidence_label']}"
                    if right["confidence"] is not None else "confidence unknown"
                )
                lines.append(
                    f"{kind}\n"
                    f"{left['category']}/{left['key']}: {left['value'][:150]}\n"
                    f"  Source: {left['source_label']} · {left_confidence}\n"
                    f"{right['category']}/{right['key']}: {right['value'][:150]}\n"
                    f"  Source: {right['source_label']} · {right_confidence}"
                )
            message = "\n\n".join(lines)
            if report["total_candidates"] > len(candidates):
                message += (
                    f"\n\nShowing {len(candidates)} of {report['total_candidates']} suggestions."
                )
        if report["truncated"]:
            message += (
                f"\n\nThe store has {report['total_entries']} facts; this review scanned "
                f"the {report['scanned_entries']} most recently updated. Older entries were not scanned."
            )
        message += (
            "\n\nThese are suggestions only. JARVIS did not merge or delete any memory. "
            "Review the values before editing or forgetting an entry."
        )
        QMessageBox.information(self, "Memory duplicate review", message)

    def _show_memory_health(self):
        from memory.memory_manager import get_memory_health_report

        report = get_memory_health_report()
        status = {
            "healthy": self._tr("HEALTHY"),
            "review_recommended": self._tr("REVIEW RECOMMENDED"),
            "warning": self._tr("WARNING"),
        }.get(report.get("status"), self._tr("UNKNOWN"))
        backup = (
            self._tr("available and valid") if report.get("backup_schema_valid") is True
            else self._tr("available but invalid") if report.get("backup_exists")
            else self._tr("not created yet")
        )
        primary = (
            self._tr("not created yet") if not report.get("primary_exists")
            else self._tr("valid") if report.get("primary_schema_valid")
            else self._tr("invalid or needs repair")
        )
        lines = [
            f"{self._tr('Status')}: {status}",
            f"{self._tr('Primary store')}: {primary}",
            f"{self._tr('Primary size')}: {report.get('primary_size_bytes', 0):,} bytes",
            f"{self._tr('Last saved')}: {report.get('last_saved_at') or self._tr('unknown')}",
            f"{self._tr('Previous-version backup')}: {backup}",
            f"{self._tr('Stored facts')}: {report.get('fact_count', 0)}",
            f"{self._tr('Session summaries')}: {report.get('session_count', 0)}",
            f"{self._tr('Pending conflicts')}: {report.get('pending_conflicts', 0)}",
            f"{self._tr('Facts due for review')}: {report.get('review_due', 0)}",
            f"{self._tr('Quarantine sidecars / records')}: "
            f"{report.get('quarantine_files', 0)} / {report.get('quarantine_records', 0)}",
            f"{self._tr('Damaged quarantine files')}: "
            f"{report.get('damaged_quarantine_files', 0)}",
            f"{self._tr('Preserved corrupt originals')}: "
            f"{report.get('corrupt_recovery_files', 0)}",
        ]
        warnings = report.get("warnings", [])
        if warnings:
            lines.append("")
            lines.append(self._tr("Review notes:"))
            lines.extend(f"• {self._tr(str(warning))}" for warning in warnings)
        else:
            lines.extend(["", self._tr("No integrity or recovery warnings were reported.")])
        lines.extend([
            "",
            self._tr(
                "This report contains storage metadata only. It does not display the contents "
                "of the primary store, backups or recovery files."
            ),
        ])
        message = "\n".join(lines)
        if report.get("status") == "warning":
            QMessageBox.warning(self, self._tr("Memory health"), message)
        else:
            QMessageBox.information(self, self._tr("Memory health"), message)

    def _review_memory_conflicts(self, refresh=None):
        from memory.memory_manager import list_memory_conflicts, resolve_memory_conflict

        report = list_memory_conflicts(limit=50)
        conflicts = report.get("conflicts", [])
        if not conflicts:
            QMessageBox.information(
                self, self._tr("Memory conflicts"),
                self._tr("There are no unresolved memory proposals.")
            )
            if refresh:
                refresh()
            return

        for conflict in conflicts:
            category = str(conflict.get("category") or "unknown")
            key = str(conflict.get("key") or "unknown")
            existing = str(conflict.get("existing_value") or "")
            proposed = str(conflict.get("proposed_value") or "")
            dialog = QMessageBox(self)
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setWindowTitle(self._tr("Review memory conflict"))
            dialog.setText(
                f"{category}/{key}\n\n"
                f"{self._tr('CURRENTLY SAVED:')}\n{existing}\n\n"
                f"{self._tr('PROPOSED UPDATE:')}\n{proposed}"
            )
            dialog.setInformativeText(
                self._tr(
                    "Choose explicitly. The current value stays active unless you select USE PROPOSED. "
                    "Cancel leaves this and all remaining proposals pending."
                )
            )
            use_new = dialog.addButton(
                self._tr("USE PROPOSED"), QMessageBox.ButtonRole.AcceptRole
            )
            keep = dialog.addButton(
                self._tr("KEEP SAVED"), QMessageBox.ButtonRole.RejectRole
            )
            dismiss = dialog.addButton(
                self._tr("DISMISS"), QMessageBox.ButtonRole.DestructiveRole
            )
            cancel = dialog.addButton(
                self._tr("CANCEL"), QMessageBox.ButtonRole.NoRole
            )
            dialog.setDefaultButton(cancel)
            dialog.exec()
            clicked = dialog.clickedButton()
            if clicked is cancel or clicked is None:
                break
            decision = (
                "accept_new" if clicked is use_new else
                "keep_existing" if clicked is keep else
                "dismiss" if clicked is dismiss else ""
            )
            if not decision:
                break
            result = resolve_memory_conflict(
                str(conflict.get("id") or ""),
                decision,
                expected_existing_value=existing,
            )
            if result.get("status") in {"stale", "stale_review_context"}:
                QMessageBox.warning(
                    self, self._tr("Memory changed"),
                    self._tr(
                        "The saved value changed after this proposal was created. "
                        "Nothing was overwritten; review the current memory again."
                    )
                )
                break
            if result.get("status") not in {
                "accepted_new", "kept_existing", "dismissed"
            }:
                QMessageBox.warning(
                    self, self._tr("Memory unchanged"),
                    self._tr("JARVIS could not resolve this proposal: ")
                    + str(result.get("status", "unknown"))
                )
                break

        if refresh:
            refresh()

    def _scan_memory_disagreements(self):
        from memory.memory_manager import find_memory_conflict_candidates

        report = find_memory_conflict_candidates(scan_limit=250)
        candidates = report.get("candidates", [])
        if not candidates:
            message = self._tr(
                "No differing values were found for the same identity field across categories."
            )
        else:
            lines = []
            for item in candidates[:20]:
                left, right = item["left"], item["right"]
                lines.append(
                    f"{item['attribute'].replace('_', ' ').title()}\n"
                    f"{left['category']}/{left['key']}: {left['value'][:140]} "
                    f"({left['source']})\n"
                    f"{right['category']}/{right['key']}: {right['value'][:140]} "
                    f"({right['source']})"
                )
            message = "\n\n".join(lines)
            if report["total_candidates"] > len(lines):
                message += (
                    f"\n\n{report['total_candidates'] - len(lines)} "
                    + self._tr("additional suggestion(s) not shown.")
                )
        if report.get("truncated"):
            message += (
                f"\n\nScanned {report['scanned_entries']} of "
                f"{report['total_entries']} identity entries; older entries were not scanned."
            )
        message += "\n\n" + self._tr(
            "These are review suggestions only. No fact was changed, merged or deleted."
        )
        QMessageBox.information(self, self._tr("Memory disagreement scan"), message)

    def _verify_memory_entry(self, row, refresh):
        category = str(row.get("category") or "")
        key = str(row.get("key") or "")
        answer = QMessageBox.question(
            self,
            "Confirm memory",
            f"Is this fact still accurate?\n\n{key}: {row.get('value', '')}\n\n"
            "This records that you reviewed it today. The saved content and its original source stay unchanged.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        from memory.memory_manager import confirm_memory_item
        try:
            result = confirm_memory_item(
                category, key, expected_value=str(row.get("value") or "")
            )
        except Exception as exc:
            QMessageBox.warning(
                self, "Memory verification failed",
                f"JARVIS could not record the confirmation: {exc}"
            )
            refresh()
            return
        if result.get("status") == "verified":
            refresh()
            return
        if result.get("status") == "conflict":
            QMessageBox.warning(
                self, "Memory changed",
                "This entry changed since the panel was opened. Review the current value before confirming it."
            )
        elif result.get("status") == "not_found":
            QMessageBox.warning(self, "Memory not found", "This entry no longer exists.")
        else:
            QMessageBox.warning(self, "Memory unchanged", "JARVIS could not verify this entry.")
        refresh()

    def _edit_memory_entry(self, row, refresh):
        from memory.memory_manager import save_memory_item
        value, ok = QInputDialog.getMultiLineText(self, self._tr("Edit memory"), str(row.get("key", "")), str(row.get("value", "")))
        if not ok or not value.strip() or value.strip() == str(row.get("value", "")):
            return
        answer = QMessageBox.question(self, self._tr("Confirm update"), self._tr("Replace this saved memory item?"), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = save_memory_item(str(row["category"]), str(row["key"]), value.strip(), confirm_overwrite=True, source="user_confirmed")
            if result.get("status") in {"duplicate", "possible_duplicate"}:
                duplicate = QMessageBox.question(self, self._tr("Possible duplicate"), self._tr("This memory resembles another saved entry. Store it anyway?"), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if duplicate != QMessageBox.StandardButton.Yes:
                    return
                result = save_memory_item(str(row["category"]), str(row["key"]), value.strip(), confirm_overwrite=True, confirm_duplicate=True, source="user_confirmed")
            if result.get("status") != "saved":
                QMessageBox.warning(self, self._tr("Memory unchanged"), self._tr("The item was not updated: ") + str(result.get("status")))
                return
        except Exception as exc:
            QMessageBox.warning(self, self._tr("Memory error"), str(exc))
            return
        refresh()

    def _forget_memory_entry(self, row, refresh):
        answer = QMessageBox.question(self, self._tr("Confirm deletion"), self._tr("Forget this saved memory?") + "\n\n" + str(row.get("key", "")), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        from memory.memory_manager import forget
        result = forget(str(row.get("key", "")), str(row.get("category", "notes")))
        if not str(result).startswith("Forgotten:"):
            QMessageBox.warning(self, self._tr("Memory unchanged"), str(result))
            return
        refresh()

    def _import_memory_note(self):
        title, ok = QInputDialog.getText(self, self._tr("Import memory"), self._tr("Short title:"))
        if not ok or not title.strip():
            return
        content, ok = QInputDialog.getMultiLineText(self, self._tr("Import memory"), self._tr("Paste information JARVIS should remember (up to 12,000 characters):"))
        if not ok or not content.strip():
            return
        try:
            from memory.memory_manager import import_memory_text
            result = import_memory_text(title.strip(), content)
            QMessageBox.information(self, self._tr("Memory imported"), f"Saved {result.get('entries', 0)} searchable memory part(s).")
        except Exception as exc:
            QMessageBox.warning(self, self._tr("Import failed"), str(exc))

    def _build_plugins_panel(self, parent):
        from memory.config_manager import save_plugin_enabled
        plugins = self.win.get_plugins() if self.win.get_plugins else []
        frame, root = self._module_frame(
            parent, "Extensions",
            "Enable or disable installed JARVIS capabilities. Changes are stored in the local configuration."
        )
        discovered = (
            f"{len(plugins)} módulos encontrados"
            if self._language == "pt-BR"
            else f"{len(plugins)} modules discovered"
        )
        card, body = self._section_card(root, "Installed extensions", discovered)
        if not plugins:
            body.addWidget(self._status_label("No extensions were discovered in the plugins folder."))
            return frame
        for plugin in plugins:
            line = QFrame()
            line.setObjectName("PluginEntry")
            line.setStyleSheet("QFrame#PluginEntry{background:rgba(8,14,31,190);border:1px solid rgba(110,128,188,65);border-radius:10px;}")
            row = QHBoxLayout(line)
            row.setContentsMargins(12, 9, 12, 9)
            text_col = QVBoxLayout()
            name = QLabel(str(plugin.get("name") or plugin.get("file") or "Extension"))
            name.setStyleSheet(f"color:{TEXT};font-weight:700;background:transparent;")
            desc = QLabel(str(plugin.get("description") or plugin.get("error") or "Installed module"))
            desc.setWordWrap(True)
            desc.setStyleSheet(f"color:{MUTED};font-size:8px;background:transparent;")
            text_col.addWidget(name)
            text_col.addWidget(desc)
            row.addLayout(text_col, 1)
            toggle = self._action_button("ON" if plugin.get("enabled", True) else "OFF", CYAN if plugin.get("enabled", True) else VIOLET)
            toggle.setCheckable(True)
            toggle.setChecked(bool(plugin.get("enabled", True)))
            toggle.setMinimumWidth(72)
            if not plugin.get("valid", True):
                self._set_i18n_text(toggle, "ERROR")
                toggle.setEnabled(False)
            else:
                toggle.clicked.connect(lambda checked, n=str(plugin.get("name")), b=toggle: self._toggle_plugin(n, checked, b))
            row.addWidget(toggle)
            body.addWidget(line)
        return frame

    def _toggle_plugin(self, name, enabled, button):
        from memory.config_manager import save_plugin_enabled
        try:
            save_plugin_enabled(name, bool(enabled))
            self._set_i18n_text(button, "ON" if enabled else "OFF")
            button.setStyleSheet(f"QPushButton{{color:{TEXT};background:{'rgba(55,205,199,42)' if enabled else SURFACE_2};border:1px solid {CYAN if enabled else VIOLET};border-radius:9px;padding:7px 14px;font-size:9px;font-weight:800;}}")
        except Exception as exc:
            button.setChecked(not enabled)
            self.win._log.append_log("ERR: Could not save extension setting: " + str(exc)[:160])

    def _build_plugin_settings_panel(self, parent):
        sections = self.win.get_plugin_settings() if self.win.get_plugin_settings else []
        frame, root = self._module_frame(
            parent, "Extension setup",
            "Configure each extension through its declared settings schema. Password values stay masked."
        )
        self._plugin_setting_widgets = {}
        self._plugin_status_labels = {}
        if not sections:
            root.addWidget(self._status_label("No installed extensions currently declare configurable settings."))
            return frame
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            namespace = str(sec.get("namespace") or sec.get("plugin") or "plugin")
            title = str(sec.get("title") or namespace)
            fields = sec.get("fields") or []
            values = sec.get("values") or {}
            card, body = self._section_card(root, title, "Configuration namespace: " + namespace)
            controls = {}
            for field in fields:
                if not isinstance(field, dict) or not field.get("key"):
                    continue
                k = str(field["key"])
                kind = str(field.get("type") or "text").lower()
                label = str(field.get("label") or k)
                value = values.get(k, field.get("default"))
                if kind == "choice":
                    widget = QComboBox()
                    widget.addItems([str(v) for v in field.get("options", [])])
                    if value is not None:
                        widget.setCurrentText(str(value))
                elif kind == "toggle":
                    widget = QCheckBox("Enabled")
                    widget.setChecked(bool(value))
                    widget.setStyleSheet(f"color:{TEXT};background:transparent;")
                else:
                    widget = QLineEdit("" if value is None else str(value))
                    if kind == "password":
                        widget.setEchoMode(QLineEdit.EchoMode.Password)
                    widget.setPlaceholderText(str(field.get("placeholder") or ""))
                self._field(body, label, widget)
                controls[k] = (kind, widget)
            status = self._status_label()
            body.addWidget(status)
            self._plugin_status_labels[namespace] = status
            self._plugin_setting_widgets[namespace] = controls
            action = sec.get("action")
            row = QHBoxLayout()
            save = self._action_button("SAVE SETTINGS", CYAN, True)
            save.clicked.connect(lambda _=False, ns=namespace: self._save_plugin_settings(ns))
            row.addWidget(save)
            if isinstance(action, dict) and callable(action.get("run")):
                test = self._action_button(str(action.get("label") or "TEST CONNECTION"), VIOLET)
                test.clicked.connect(lambda _=False, ns=namespace, fn=action.get("run"): self._run_plugin_test(ns, fn))
                row.addWidget(test)
            row.addStretch(1)
            body.addLayout(row)
        return frame

    def _gather_plugin_settings(self, namespace):
        result = {}
        for key, (kind, widget) in self._plugin_setting_widgets.get(namespace, {}).items():
            if kind == "choice":
                result[key] = widget.currentText()
            elif kind == "toggle":
                result[key] = widget.isChecked()
            else:
                result[key] = widget.text().strip()
        return result

    def _save_plugin_settings(self, namespace):
        from memory.config_manager import save_plugin_config
        try:
            save_plugin_config(namespace, self._gather_plugin_settings(namespace))
            status = self._plugin_status_labels.get(namespace)
            if status:
                self._set_i18n_text(status, "Settings saved.")
                status.setStyleSheet(f"color:{CYAN};background:transparent;")
        except Exception as exc:
            status = self._plugin_status_labels.get(namespace)
            if status:
                self._set_i18n_text(status, "Could not save settings: " + str(exc)[:160])
                status.setStyleSheet(f"color:{DANGER};background:transparent;")

    def _run_plugin_test(self, namespace, runner):
        self._save_plugin_settings(namespace)
        status = self._plugin_status_labels.get(namespace)
        if status:
            self._set_i18n_text(status, "Testing…")
        values = self._gather_plugin_settings(namespace)
        import threading
        def worker():
            try:
                result = runner(values)
                if isinstance(result, tuple) and len(result) == 2:
                    ok, message = bool(result[0]), str(result[1])
                else:
                    ok, message = bool(result), str(result)
            except Exception as exc:
                ok, message = False, str(exc)
            self.plugin_test_finished.emit(namespace, ok, message)
        threading.Thread(target=worker, daemon=True, name="jarvis-plugin-settings-test").start()

    def _on_plugin_test_finished(self, namespace, ok, message):
        status = self._plugin_status_labels.get(namespace)
        if status:
            self._set_i18n_text(status, message)
            status.setStyleSheet(f"color:{CYAN if ok else DANGER};background:transparent;")

    def _build_remote_panel(self, parent):
        frame, root = self._module_frame(
            parent, "Remote access",
            "Create a temporary pairing session to connect another device to this JARVIS installation."
        )
        result = self.win.on_remote_clicked() if self.win.on_remote_clicked else None
        if not result:
            card, body = self._section_card(root, "Dashboard unavailable")
            body.addWidget(self._status_label("The remote dashboard is not running or has not started yet. Start JARVIS again or enable its dashboard integration."))
            retry = self._action_button("RETRY / GENERATE PAIRING KEY", CYAN, True)
            retry.clicked.connect(lambda: self._refresh_page("remote"))
            body.addWidget(retry)
            return frame
        url, secret = str(result[0]), str(result[1])
        auto = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        bind_error = result[4] if len(result) >= 5 else ""
        card, body = self._section_card(root, "Pairing session", "Use the temporary link or copy the access key to the other device.")
        if bind_error:
            warn = self._status_label(bind_error)
            warn.setStyleSheet(f"color:{DANGER};background:transparent;")
            body.addWidget(warn)
        link_input = QLineEdit(str(auto or manual))
        link_input.setReadOnly(True)
        self._field(body, "Connection link", link_input)
        secret_input = QLineEdit(secret)
        secret_input.setReadOnly(True)
        self._field(body, "Temporary access key", secret_input)
        buttons = QHBoxLayout()
        copy_link = self._action_button("COPY LINK", VIOLET)
        copy_link.clicked.connect(lambda: QApplication.clipboard().setText(link_input.text()))
        copy_key = self._action_button("COPY KEY", CYAN)
        copy_key.clicked.connect(lambda: QApplication.clipboard().setText(secret_input.text()))
        buttons.addWidget(copy_link)
        buttons.addWidget(copy_key)
        buttons.addStretch(1)
        body.addLayout(buttons)
        note = self._status_label("Pairing keys expire automatically. Keep them private and only share with a device you control.")
        root.addWidget(note)
        return frame

    def _prepare_embedded_panel(self, panel):
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        panel.setMinimumWidth(0)
        panel.setMaximumWidth(16777215)
        panel.setMinimumHeight(0)
        panel.setMaximumHeight(16777215)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        # Panels were designed as independent floating windows. In the workspace
        # they become content modules, so the parent stylesheet owns their surface.
        panel.setStyleSheet(f"""
            QWidget {{ color:{TEXT}; }}
            QLineEdit, QTextEdit, QPlainTextEdit {{
                color:{TEXT}; background:#101a32; border:1px solid rgba(108,128,190,120);
                border-radius:9px; padding:8px; selection-background-color:#6158b8;
            }}
            QComboBox {{
                color:{TEXT}; background:#101a32; border:1px solid rgba(108,128,190,120);
                border-radius:9px; padding:7px 10px; min-height:20px;
            }}
            QComboBox QAbstractItemView {{ color:{TEXT}; background:#101a32;
                selection-background-color:#50479b; border:1px solid {LINE}; }}
            QPushButton {{
                color:{TEXT}; background:#182341; border:1px solid rgba(126,112,255,140);
                border-radius:9px; padding:7px 12px; font-weight:700;
            }}
            QPushButton:hover {{ border-color:{CYAN}; background:#202c50; }}
            QScrollArea {{ background:transparent; border:0; }}
            QProgressBar {{ background:#101a32; border:1px solid {LINE}; border-radius:4px; }}
            QProgressBar::chunk {{ background:{CYAN}; border-radius:4px; }}
        """)
        # Reapply the new palette to controls that carry their own legacy inline
        # stylesheet. Secrets and stateful controls keep their original behavior.
        for control in panel.findChildren(QWidget):
            if isinstance(control, QLineEdit):
                control.setStyleSheet(
                    f"QLineEdit{{color:{TEXT};background:#101a32;border:1px solid rgba(108,128,190,120);"
                    "border-radius:9px;padding:8px;selection-background-color:#6158b8;}"
                    f"QLineEdit:focus{{border:1px solid {CYAN};}}")
            elif isinstance(control, QComboBox):
                control.setStyleSheet(
                    f"QComboBox{{color:{TEXT};background:#101a32;border:1px solid rgba(108,128,190,120);"
                    "border-radius:9px;padding:7px 10px;min-height:20px;}"
                    f"QComboBox QAbstractItemView{{color:{TEXT};background:#101a32;selection-background-color:#50479b;}}")
            elif isinstance(control, QPushButton):
                label = control.text().upper()
                primary = any(token in label for token in ("APPLY", "SAVE", "TEST", "CONFIRM"))
                accent = CYAN if primary else VIOLET
                control.setStyleSheet(
                    f"QPushButton{{color:{TEXT};background:{'#26315a' if primary else '#182341'};"
                    f"border:1px solid {accent};border-radius:9px;padding:7px 12px;font-weight:700;}}"
                    f"QPushButton:hover{{background:#202c50;border-color:{CYAN};}}"
                    "QPushButton:disabled{color:#59627e;border-color:#333d59;}")
            elif isinstance(control, QLabel):
                # Override only the color, keeping alignment, font and wrapping.
                control.setStyleSheet(control.styleSheet().replace("#00d4ff", VIOLET))
        panel.adjustSize()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self.embedded:
                self._close()
            else:
                self.set_page("overview")
            event.accept()
            return
        super().keyPressEvent(event)
    def _build_iot_panel(self, parent):
        """Configure MQTT inside the current holographic system workspace."""
        from core.intelligence.mqtt_settings import (
            load_mqtt_settings, mqtt_password_is_saved, home_assistant_token_is_saved,
        )

        try:
            settings = load_mqtt_settings()
        except Exception as exc:
            settings = {
                "host": "", "port": 8883, "tls": True,
                "username": "", "tls_ca": "", "devices": {},
            }
            load_error = str(exc)
        else:
            load_error = ""

        self._iot_devices = dict(settings.get("devices") or {})
        self._iot_status = self._status_label(
            load_error or "Not connected. Save your broker details, then test the connection."
        )
        self._iot_status.setStyleSheet(f"color:{DANGER if load_error else MUTED};font-size:9px;background:transparent;")

        frame, root = self._module_frame(
            parent, "IoT ecosystem",
            "Configure MQTT once, register each device by its fixed topics, and test the broker without sending a device command.",
        )

        broker_card, broker = self._section_card(
            root, "MQTT broker",
            "Credentials are stored in the operating-system credential vault. The JSON settings file contains no password.",
        )

        def input_box(label, widget, hint=""):
            box = QVBoxLayout()
            box.setSpacing(5)
            self._field(box, label, widget, hint)
            return box

        self._iot_host = QLineEdit(str(settings.get("host") or ""))
        self._iot_host.setPlaceholderText("192.168.1.20 or mqtt.example.com")
        self._iot_port = QLineEdit(str(settings.get("port") or 8883))
        self._iot_port.setMaximumWidth(130)
        broker_row = QHBoxLayout()
        broker_row.addLayout(input_box("BROKER HOST", self._iot_host), 4)
        broker_row.addLayout(input_box("PORT", self._iot_port), 1)
        broker.addLayout(broker_row)

        self._iot_tls = QCheckBox("Use TLS and validate the broker certificate")
        self._iot_tls.setChecked(bool(settings.get("tls", True)))
        self._iot_tls.setStyleSheet(f"color:{TEXT};background:transparent;font-size:9px;padding:5px;")
        broker.addWidget(self._iot_tls)

        self._iot_username = QLineEdit(str(settings.get("username") or ""))
        self._iot_username.setPlaceholderText("Optional broker username")
        self._iot_password = QLineEdit()
        self._iot_password.setEchoMode(QLineEdit.EchoMode.Password)
        self._iot_password.setPlaceholderText("Leave blank to keep the saved password")
        auth_row = QHBoxLayout()
        auth_row.addLayout(input_box("BROKER USERNAME", self._iot_username), 1)
        auth_row.addLayout(input_box("BROKER PASSWORD", self._iot_password), 1)
        broker.addLayout(auth_row)

        self._iot_ca = QLineEdit(str(settings.get("tls_ca") or ""))
        self._iot_ca.setPlaceholderText("Optional private CA certificate path")
        ca_row = QHBoxLayout()
        ca_row.addWidget(self._iot_ca, 1)
        ca_button = self._action_button("BROWSE", VIOLET)
        ca_button.setMaximumWidth(100)
        ca_button.clicked.connect(self._iot_browse_ca)
        ca_row.addWidget(ca_button)
        ca_widget = QWidget()
        ca_widget.setLayout(ca_row)
        broker.addLayout(input_box("TLS CA CERTIFICATE (OPTIONAL)", ca_widget))

        if load_error:
            self._iot_status.setText("Saved settings could not be loaded: " + load_error[:180])
        else:
            try:
                if settings.get("username") and mqtt_password_is_saved():
                    self._iot_status.setText("Broker settings loaded. Saved password is present in the OS credential vault.")
            except Exception:
                self._iot_status.setText("Broker settings loaded, but the OS credential vault is unavailable.")

        mqtt_discovery_row = QHBoxLayout()
        self._iot_mqtt_discover_button = self._action_button("DISCOVER MQTT DEVICES", CYAN, True)
        self._iot_mqtt_discover_button.clicked.connect(self._iot_discover_mqtt_devices)
        mqtt_discovery_row.addWidget(self._iot_mqtt_discover_button)
        self._iot_mqtt_candidates = QComboBox()
        self._iot_mqtt_candidates.setMinimumWidth(260)
        self._iot_mqtt_candidates.addItem("No MQTT discovery results yet", "")
        mqtt_discovery_row.addWidget(self._iot_mqtt_candidates, 1)
        self._iot_mqtt_load_button = self._action_button("LOAD SELECTED", VIOLET)
        self._iot_mqtt_load_button.clicked.connect(self._iot_load_mqtt_candidate)
        self._iot_mqtt_load_button.setEnabled(False)
        mqtt_discovery_row.addWidget(self._iot_mqtt_load_button)
        broker.addLayout(mqtt_discovery_row)
        self._iot_mqtt_discovery_status = self._status_label(
            "Reads retained Home Assistant MQTT Discovery configs. Found devices are suggestions only; review and add them explicitly."
        )
        broker.addWidget(self._iot_mqtt_discovery_status)
        self._iot_mqtt_candidates_by_topic = {}

        ha_card, ha_body = self._section_card(
            root, "Home Assistant",
            "Connect your existing Home Assistant instance. The long-lived access token is stored separately in the OS credential vault.",
        )
        self._iot_ha_url = QLineEdit(str(settings.get("home_assistant_url") or ""))
        self._iot_ha_url.setPlaceholderText("https://homeassistant.example.com or http://192.168.1.20:8123")
        self._iot_ha_token = QLineEdit()
        self._iot_ha_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._iot_ha_token.setPlaceholderText("Leave blank to keep the saved token")
        ha_fields = QHBoxLayout()
        ha_fields.addLayout(input_box("HOME ASSISTANT URL", self._iot_ha_url), 1)
        ha_fields.addLayout(input_box("LONG-LIVED ACCESS TOKEN", self._iot_ha_token), 1)
        ha_body.addLayout(ha_fields)
        ha_actions = QHBoxLayout()
        self._iot_ha_save_button = self._action_button("SAVE HOME ASSISTANT", CYAN, True)
        self._iot_ha_save_button.clicked.connect(self._iot_save_home_assistant)
        ha_actions.addWidget(self._iot_ha_save_button)
        self._iot_ha_test_button = self._action_button("TEST CONNECTION", VIOLET)
        self._iot_ha_test_button.clicked.connect(self._iot_test_home_assistant)
        ha_actions.addWidget(self._iot_ha_test_button)
        ha_actions.addStretch(1)
        ha_body.addLayout(ha_actions)
        self._iot_ha_status = self._status_label(
            "Home Assistant is not configured." if not settings.get("home_assistant_url")
            else "Saved Home Assistant URL loaded. Test the connection to verify access."
        )
        if settings.get("home_assistant_url"):
            try:
                if home_assistant_token_is_saved():
                    self._iot_ha_status.setText("Home Assistant URL and saved token loaded from the OS credential vault.")
                else:
                    self._iot_ha_status.setText("Home Assistant URL loaded. Enter a long-lived token to finish setup.")
            except Exception:
                self._iot_ha_status.setText("Home Assistant URL loaded, but the OS credential vault is unavailable.")
        ha_body.addWidget(self._iot_ha_status)

        discovery_row = QHBoxLayout()
        self._iot_ha_discover_button = self._action_button("DISCOVER DEVICES", CYAN, True)
        self._iot_ha_discover_button.clicked.connect(self._iot_discover_home_assistant)
        discovery_row.addWidget(self._iot_ha_discover_button)
        self._iot_ha_entities = QComboBox()
        self._iot_ha_entities.setMinimumWidth(260)
        self._iot_ha_entities.addItem("No entities discovered yet", "")
        self._iot_ha_entities.currentIndexChanged.connect(self._iot_show_discovered_entity)
        discovery_row.addWidget(self._iot_ha_entities, 1)
        ha_body.addLayout(discovery_row)
        self._iot_ha_entity_details = self._status_label(
            "Discovery reads entity names and current states only. It never calls a Home Assistant service."
        )
        ha_body.addWidget(self._iot_ha_entity_details)

        room_card, room_body = self._section_card(
            ha_body, "Rooms & grouped devices",
            "Read the room assignments from Home Assistant. JARVIS can control one device type in a room by voice after showing the exact target list for confirmation.",
        )
        room_row = QHBoxLayout()
        self._iot_ha_area_discover = self._action_button("DISCOVER ROOMS", CYAN, True)
        self._iot_ha_area_discover.clicked.connect(self._iot_discover_home_assistant_areas)
        room_row.addWidget(self._iot_ha_area_discover)
        self._iot_ha_areas = QComboBox()
        self._iot_ha_areas.setMinimumWidth(260)
        self._iot_ha_areas.addItem("No rooms discovered yet", "")
        self._iot_ha_areas.currentIndexChanged.connect(self._iot_show_home_assistant_area)
        room_row.addWidget(self._iot_ha_areas, 1)
        room_body.addLayout(room_row)
        self._iot_ha_area_details = QPlainTextEdit()
        self._iot_ha_area_details.setReadOnly(True)
        self._iot_ha_area_details.setMaximumHeight(110)
        self._iot_ha_area_details.setPlaceholderText("Discover rooms to inspect the devices assigned to each one.")
        room_body.addWidget(self._iot_ha_area_details)

        floor_card, floor_body = self._section_card(
            room_body, "Floors & whole-floor groups",
            "Read floors configured in Home Assistant and inspect supported devices across all rooms on each floor. Voice controls still require the exact-target HUD confirmation.",
        )
        floor_row = QHBoxLayout()
        self._iot_ha_floor_discover = self._action_button("DISCOVER FLOORS", CYAN, True)
        self._iot_ha_floor_discover.clicked.connect(self._iot_discover_home_assistant_floors)
        floor_row.addWidget(self._iot_ha_floor_discover)
        self._iot_ha_floors = QComboBox()
        self._iot_ha_floors.setMinimumWidth(260)
        self._iot_ha_floors.addItem("No floors discovered yet", "")
        self._iot_ha_floors.currentIndexChanged.connect(self._iot_show_home_assistant_floor)
        floor_row.addWidget(self._iot_ha_floors, 1)
        floor_body.addLayout(floor_row)
        self._iot_ha_floor_details = QPlainTextEdit()
        self._iot_ha_floor_details.setReadOnly(True)
        self._iot_ha_floor_details.setMaximumHeight(110)
        self._iot_ha_floor_details.setPlaceholderText("Discover floors to inspect the devices assigned across their rooms.")
        floor_body.addWidget(self._iot_ha_floor_details)

        health_card, health_body = self._section_card(
            ha_body, "Unified IoT ecosystem health",
            "Run a read-only diagnostic across MQTT broker connectivity, subscriptions and registered device state topics, plus the Home Assistant API and entity states. Missing MQTT telemetry is reported as unknown, never as proof of physical device failure.",
        )
        health_row = QHBoxLayout()
        self._iot_ha_health_button = self._action_button("RUN FULL IOT DIAGNOSTIC", CYAN, True)
        self._iot_ha_health_button.clicked.connect(self._iot_check_home_assistant_health)
        health_row.addWidget(self._iot_ha_health_button)
        self._iot_ha_health_stale = QComboBox()
        self._iot_ha_health_stale.addItem("Ignore sensor age", 0)
        self._iot_ha_health_stale.addItem("Older than 1 hour", 60)
        self._iot_ha_health_stale.addItem("Older than 6 hours", 360)
        self._iot_ha_health_stale.addItem("Older than 24 hours", 1440)
        self._iot_ha_health_stale.addItem("Older than 7 days", 10080)
        health_row.addWidget(self._iot_ha_health_stale, 1)
        health_body.addLayout(health_row)
        self._iot_ha_health_status = self._status_label(
            "No health check has been run in this session."
        )
        health_body.addWidget(self._iot_ha_health_status)
        self._iot_ha_health_details = QPlainTextEdit()
        self._iot_ha_health_details.setReadOnly(True)
        self._iot_ha_health_details.setMaximumHeight(190)
        self._iot_ha_health_details.setPlaceholderText("Health check results and affected entities will appear here.")
        health_body.addWidget(self._iot_ha_health_details)
        self._iot_ha_health_watch_button = self._action_button("ENABLE UNIFIED IOT ALERTS", VIOLET)
        self._iot_ha_health_watch_button.clicked.connect(self._iot_ha_toggle_health_watch)
        health_body.addWidget(self._iot_ha_health_watch_button)
        self._iot_ha_health_watch_status = self._status_label(
            "Unified MQTT and Home Assistant alerts are opt-in and never issue device commands."
        )
        health_body.addWidget(self._iot_ha_health_watch_status)

        watch_card, watch_body = self._section_card(
            ha_body, "Proactive alerts for Home Assistant",
            "Create persistent alerts from the selected entity. State conditions work for supported entities; numeric thresholds are available for sensor entities. Alerts notify JARVIS and never control the device.",
        )
        watch_row = QHBoxLayout()
        self._iot_ha_watch_condition = QComboBox()
        self._iot_ha_watch_condition.addItem("State equals", "equals")
        self._iot_ha_watch_condition.addItem("State differs", "not_equals")
        self._iot_ha_watch_value = QLineEdit()
        self._iot_ha_watch_value.setPlaceholderText("Expected state, e.g. on")
        watch_row.addWidget(self._iot_ha_watch_condition, 1)
        watch_row.addWidget(self._iot_ha_watch_value, 1)
        watch_body.addLayout(watch_row)
        watch_actions = QHBoxLayout()
        self._iot_ha_watch_add = self._action_button("CREATE PROACTIVE ALERT", CYAN, True)
        self._iot_ha_watch_add.clicked.connect(self._iot_ha_add_watch)
        self._iot_ha_watch_add.setEnabled(False)
        watch_actions.addWidget(self._iot_ha_watch_add)
        self._iot_ha_watch_refresh = self._action_button("REFRESH ALERTS", VIOLET)
        self._iot_ha_watch_refresh.clicked.connect(self._iot_ha_refresh_watches)
        watch_actions.addWidget(self._iot_ha_watch_refresh)
        watch_actions.addStretch(1)
        watch_body.addLayout(watch_actions)
        self._iot_ha_watch_status = self._status_label(
            "Alerts are opt-in, persistent and checked by the JARVIS Intelligence scheduler."
        )
        watch_body.addWidget(self._iot_ha_watch_status)
        self._iot_ha_watch_summary = QPlainTextEdit()
        self._iot_ha_watch_summary.setReadOnly(True)
        self._iot_ha_watch_summary.setMaximumHeight(105)
        self._iot_ha_watch_summary.setPlaceholderText("No Home Assistant or IoT ecosystem alerts configured.")
        watch_body.addWidget(self._iot_ha_watch_summary)
        watch_remove_row = QHBoxLayout()
        self._iot_ha_watch_remove = QComboBox()
        self._iot_ha_watch_remove.setMinimumWidth(200)
        watch_remove_row.addWidget(self._iot_ha_watch_remove, 1)
        self._iot_ha_watch_remove_button = self._action_button("REMOVE ALERT", DANGER)
        self._iot_ha_watch_remove_button.clicked.connect(self._iot_ha_remove_watch)
        watch_remove_row.addWidget(self._iot_ha_watch_remove_button)
        watch_body.addLayout(watch_remove_row)
        self._iot_ha_watch_condition.currentIndexChanged.connect(self._iot_ha_watch_condition_changed)
        self._iot_ha_watch_condition_changed()
        self._iot_ha_refresh_watches()

        device_card, device_body = self._section_card(
            root, "Device registry",
            "Add sensors as read-only. Optional availability topics use MQTT Last Will and Testament (LWT); optional heartbeat topics publish a Unix timestamp so JARVIS can detect stale devices. Locks, alarms and gates are not supported.",
        )

        self._iot_alias = QLineEdit()
        self._iot_alias.setPlaceholderText("office_temperature")
        self._iot_name = QLineEdit()
        self._iot_name.setPlaceholderText("Office temperature")
        self._iot_kind = QComboBox()
        self._iot_kind.addItems(["sensor", "light", "switch", "fan", "demo"])
        self._iot_state_topic = QLineEdit()
        self._iot_state_topic.setPlaceholderText("jarvis/office/temperature")
        self._iot_command_topic = QLineEdit()
        self._iot_command_topic.setPlaceholderText("jarvis/desk/lamp/set")
        self._iot_payload_on = QLineEdit("ON")
        self._iot_payload_off = QLineEdit("OFF")
        self._iot_state_on = QLineEdit("ON")
        self._iot_state_off = QLineEdit("OFF")
        for widget in (
            self._iot_payload_on, self._iot_payload_off,
            self._iot_state_on, self._iot_state_off,
        ):
            widget.setMaximumWidth(150)

        first_row = QHBoxLayout()
        first_row.addLayout(input_box("DEVICE ALIAS", self._iot_alias), 1)
        first_row.addLayout(input_box("DISPLAY NAME", self._iot_name), 1)
        first_row.addLayout(input_box("DEVICE TYPE", self._iot_kind), 1)
        device_body.addLayout(first_row)

        second_row = QHBoxLayout()
        second_row.addLayout(input_box("STATE TOPIC", self._iot_state_topic), 1)
        second_row.addLayout(input_box("COMMAND TOPIC", self._iot_command_topic), 1)
        device_body.addLayout(second_row)

        payload_row = QHBoxLayout()
        payload_row.addLayout(input_box("ON COMMAND PAYLOAD", self._iot_payload_on), 1)
        payload_row.addLayout(input_box("OFF COMMAND PAYLOAD", self._iot_payload_off), 1)
        device_body.addLayout(payload_row)
        state_row = QHBoxLayout()
        state_row.addLayout(input_box("EXPECTED ON STATE", self._iot_state_on), 1)
        state_row.addLayout(input_box("EXPECTED OFF STATE", self._iot_state_off), 1)
        device_body.addLayout(state_row)

        self._iot_availability_topic = QLineEdit()
        self._iot_availability_topic.setPlaceholderText("devices/esp32/availability")
        self._iot_availability_online = QLineEdit("online")
        self._iot_availability_offline = QLineEdit("offline")
        availability_row = QHBoxLayout()
        availability_row.addLayout(input_box("AVAILABILITY TOPIC (LWT)", self._iot_availability_topic), 2)
        availability_row.addLayout(input_box("ONLINE PAYLOAD", self._iot_availability_online), 1)
        availability_row.addLayout(input_box("OFFLINE / LWT PAYLOAD", self._iot_availability_offline), 1)
        device_body.addLayout(availability_row)

        self._iot_heartbeat_topic = QLineEdit()
        self._iot_heartbeat_topic.setPlaceholderText("devices/esp32/heartbeat")
        self._iot_heartbeat_timeout = QLineEdit("180")
        self._iot_heartbeat_timeout.setMaximumWidth(110)
        heartbeat_row = QHBoxLayout()
        heartbeat_row.addLayout(input_box("HEARTBEAT TOPIC (UNIX TIMESTAMP)", self._iot_heartbeat_topic), 3)
        heartbeat_row.addLayout(input_box("TIMEOUT (SECONDS)", self._iot_heartbeat_timeout), 1)
        device_body.addLayout(heartbeat_row)

        self._iot_kind.currentTextChanged.connect(self._iot_kind_changed)
        self._iot_kind_changed(self._iot_kind.currentText())

        add_row = QHBoxLayout()
        add_device = self._action_button("ADD DEVICE TO REGISTRY", CYAN, True)
        add_device.clicked.connect(self._iot_add_device)
        add_row.addWidget(add_device)
        add_row.addStretch(1)
        device_body.addLayout(add_row)

        self._iot_device_summary = QPlainTextEdit()
        self._iot_device_summary.setReadOnly(True)
        self._iot_device_summary.setMinimumHeight(115)
        self._iot_device_summary.setMaximumHeight(165)
        self._iot_device_summary.setPlaceholderText("No MQTT devices registered yet.")
        device_body.addWidget(self._iot_device_summary)

        remove_row = QHBoxLayout()
        self._iot_remove_alias = QComboBox()
        self._iot_remove_alias.setMinimumWidth(180)
        remove_row.addWidget(self._iot_remove_alias, 1)
        remove_button = self._action_button("REMOVE SELECTED DEVICE", DANGER)
        remove_button.clicked.connect(self._iot_remove_device)
        remove_row.addWidget(remove_button)
        device_body.addLayout(remove_row)

        mqtt_watch_card, mqtt_watch_body = self._section_card(
            root, "Proactive alerts for MQTT devices",
            "Choose an imported device to create a persistent alert. State comparisons are available for supported devices; numeric thresholds are limited to read-only sensors. Alerts notify JARVIS and never send device commands.",
        )
        mqtt_watch_row = QHBoxLayout()
        self._iot_mqtt_watch_device = QComboBox()
        self._iot_mqtt_watch_device.setMinimumWidth(190)
        mqtt_watch_row.addWidget(self._iot_mqtt_watch_device, 1)
        self._iot_mqtt_watch_condition = QComboBox()
        self._iot_mqtt_watch_value = QLineEdit()
        self._iot_mqtt_watch_value.setPlaceholderText("Expected state, e.g. occupied")
        mqtt_watch_row.addWidget(self._iot_mqtt_watch_condition, 1)
        mqtt_watch_row.addWidget(self._iot_mqtt_watch_value, 1)
        mqtt_watch_body.addLayout(mqtt_watch_row)
        mqtt_watch_actions = QHBoxLayout()
        self._iot_mqtt_watch_add = self._action_button("CREATE PROACTIVE ALERT", CYAN, True)
        self._iot_mqtt_watch_add.clicked.connect(self._iot_mqtt_add_watch)
        self._iot_mqtt_watch_add.setEnabled(False)
        mqtt_watch_actions.addWidget(self._iot_mqtt_watch_add)
        self._iot_mqtt_watch_refresh_button = self._action_button("REFRESH ALERTS", VIOLET)
        self._iot_mqtt_watch_refresh_button.clicked.connect(self._iot_mqtt_refresh_watches)
        mqtt_watch_actions.addWidget(self._iot_mqtt_watch_refresh_button)
        mqtt_watch_actions.addStretch(1)
        mqtt_watch_body.addLayout(mqtt_watch_actions)
        self._iot_mqtt_watch_status = self._status_label(
            "Alerts are opt-in and use the persistent JARVIS Intelligence scheduler."
        )
        mqtt_watch_body.addWidget(self._iot_mqtt_watch_status)
        self._iot_mqtt_watch_summary = QPlainTextEdit()
        self._iot_mqtt_watch_summary.setReadOnly(True)
        self._iot_mqtt_watch_summary.setMaximumHeight(105)
        self._iot_mqtt_watch_summary.setPlaceholderText("No MQTT proactive alerts configured.")
        mqtt_watch_body.addWidget(self._iot_mqtt_watch_summary)
        mqtt_watch_remove_row = QHBoxLayout()
        self._iot_mqtt_watch_remove = QComboBox()
        self._iot_mqtt_watch_remove.setMinimumWidth(200)
        mqtt_watch_remove_row.addWidget(self._iot_mqtt_watch_remove, 1)
        self._iot_mqtt_watch_remove_button = self._action_button("REMOVE ALERT", DANGER)
        self._iot_mqtt_watch_remove_button.clicked.connect(self._iot_mqtt_remove_watch)
        mqtt_watch_remove_row.addWidget(self._iot_mqtt_watch_remove_button)
        mqtt_watch_body.addLayout(mqtt_watch_remove_row)
        self._iot_mqtt_watch_device.currentIndexChanged.connect(self._iot_mqtt_watch_device_changed)
        self._iot_mqtt_watch_condition.currentIndexChanged.connect(self._iot_mqtt_watch_condition_changed)
        self._iot_refresh_devices()
        self._iot_mqtt_refresh_watches()

        actions = QHBoxLayout()
        save_button = self._action_button("SAVE CONFIGURATION", CYAN, True)
        save_button.clicked.connect(self._iot_save_settings)
        actions.addWidget(save_button)
        self._iot_test_button = self._action_button("TEST BROKER CONNECTION", VIOLET)
        self._iot_test_button.clicked.connect(self._iot_test_connection)
        actions.addWidget(self._iot_test_button)
        actions.addStretch(1)
        root.addLayout(actions)
        root.addWidget(self._iot_status)
        root.addWidget(self._status_label(
            "Security: remote brokers require TLS. Plaintext is accepted only for localhost or private/local hosts. "
            "Commands wait for the configured expected state on the state topic; without feedback JARVIS reports the result as unverified."
        ))
        return frame

    def _iot_discover_mqtt_devices(self):
        try:
            settings = self._iot_collect_settings()
            env = {
                "JARVIS_MQTT_HOST": settings["host"],
                "JARVIS_MQTT_PORT": str(settings["port"]),
                "JARVIS_MQTT_TLS": "true" if settings["tls"] else "false",
                "JARVIS_MQTT_USERNAME": settings["username"],
                "JARVIS_MQTT_PASSWORD": self._iot_password.text(),
                "JARVIS_MQTT_TLS_CA": settings["tls_ca"],
                "JARVIS_MQTT_DEVICES_JSON": __import__("json").dumps(
                    settings["devices"], ensure_ascii=False
                ),
            }
        except Exception as exc:
            self._iot_mqtt_discovery_status.setText("Configuration error: " + str(exc)[:180])
            self._iot_mqtt_discovery_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return

        self._iot_mqtt_discover_button.setEnabled(False)
        self._iot_mqtt_load_button.setEnabled(False)
        self._iot_mqtt_discovery_status.setText(
            "Reading retained Home Assistant MQTT Discovery configs… No device command will be sent."
        )
        self._iot_mqtt_discovery_status.setStyleSheet(f"color:{MUTED};background:transparent;font-size:9px;")

        def worker():
            try:
                if env["JARVIS_MQTT_USERNAME"] and not env["JARVIS_MQTT_PASSWORD"]:
                    from core.intelligence.mqtt_settings import get_mqtt_password
                    env["JARVIS_MQTT_PASSWORD"] = get_mqtt_password()
                from core.intelligence.mqtt_bridge import MQTTBridge
                rows = MQTTBridge(env=env, timeout=4.0).discover_devices(
                    wait_seconds=3.5, limit=50
                )
                self.mqtt_discovery_finished.emit(rows, "")
            except Exception as exc:
                self.mqtt_discovery_finished.emit([], str(exc)[:200])

        threading.Thread(
            target=worker, daemon=True, name="jarvis-mqtt-discovery"
        ).start()

    def _on_iot_mqtt_discovery_finished(self, rows, error):
        self._iot_mqtt_discover_button.setEnabled(True)
        self._iot_mqtt_candidates.clear()
        self._iot_mqtt_candidates_by_topic = {}
        if error:
            self._iot_mqtt_candidates.addItem("Discovery failed", "")
            self._iot_mqtt_load_button.setEnabled(False)
            self._iot_mqtt_discovery_status.setText("MQTT discovery failed: " + str(error))
            self._iot_mqtt_discovery_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return

        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("discovery_topic") or "")
            alias = str(row.get("alias") or "")
            if not topic or not alias:
                continue
            self._iot_mqtt_candidates_by_topic[topic] = row
            label = (
                f"{row.get('name') or alias}  ·  {str(row.get('kind') or 'sensor').upper()}  ·  "
                f"{alias}  ·  {'READ ONLY' if row.get('read_only') else 'ON/OFF + FEEDBACK'}"
            )
            self._iot_mqtt_candidates.addItem(label, topic)

        count = len(self._iot_mqtt_candidates_by_topic)
        if not count:
            self._iot_mqtt_candidates.addItem("No supported retained configs found", "")
        self._iot_mqtt_load_button.setEnabled(bool(count))
        self._iot_mqtt_discovery_status.setText(
            f"Found {count} supported MQTT discovery candidate(s). Nothing has been imported yet. "
            "Select one and LOAD SELECTED to review its local registry fields."
            if count else
            "No supported retained MQTT discovery configs were found. Devices must publish Home Assistant MQTT Discovery configs."
        )
        self._iot_mqtt_discovery_status.setStyleSheet(f"color:{CYAN if count else MUTED};background:transparent;font-size:9px;")

    def _iot_load_mqtt_candidate(self):
        topic = str(self._iot_mqtt_candidates.currentData() or "")
        candidate = self._iot_mqtt_candidates_by_topic.get(topic)
        if not candidate:
            return
        alias = str(candidate.get("alias") or "")
        if alias in self._iot_devices:
            self._iot_mqtt_discovery_status.setText(
                f"Alias {alias} is already registered. Remove or rename the existing entry before importing this candidate."
            )
            self._iot_mqtt_discovery_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_alias.setText(alias)
        self._iot_name.setText(str(candidate.get("name") or alias))
        kind = str(candidate.get("kind") or "sensor")
        index = self._iot_kind.findText(kind, Qt.MatchFlag.MatchFixedString)
        self._iot_kind.setCurrentIndex(index if index >= 0 else self._iot_kind.findText("sensor"))
        self._iot_state_topic.setText(str(candidate.get("state_topic") or ""))
        self._iot_command_topic.setText(str(candidate.get("command_topic") or ""))
        self._iot_availability_topic.setText(str(candidate.get("availability_topic") or ""))
        self._iot_availability_online.setText(str(candidate.get("availability_online_payload") or "online"))
        self._iot_availability_offline.setText(str(candidate.get("availability_offline_payload") or "offline"))
        self._iot_heartbeat_topic.clear()
        self._iot_heartbeat_timeout.setText("180")
        self._iot_payload_on.setText(str(candidate.get("payload_on") or "ON"))
        self._iot_payload_off.setText(str(candidate.get("payload_off") or "OFF"))
        self._iot_state_on.setText(str(candidate.get("state_on") or self._iot_payload_on.text()))
        self._iot_state_off.setText(str(candidate.get("state_off") or self._iot_payload_off.text()))
        self._iot_mqtt_discovery_status.setText(
            f"Loaded {alias} into the form for review. Click ADD DEVICE TO REGISTRY, then SAVE CONFIGURATION to import it."
        )
        self._iot_mqtt_discovery_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_kind_changed(self, kind):
        sensor = str(kind).strip().lower() == "sensor"
        self._iot_command_topic.setEnabled(not sensor)
        self._iot_state_on.setEnabled(not sensor)
        self._iot_state_off.setEnabled(not sensor)
        if sensor:
            self._iot_command_topic.clear()
            self._iot_command_topic.setPlaceholderText("Read-only sensor — no command topic")
        else:
            self._iot_command_topic.setPlaceholderText("Optional fixed command topic")

    def _iot_browse_ca(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, "Select MQTT CA certificate", "", "Certificates (*.pem *.crt *.cer);;All files (*)"
        )
        if path:
            self._iot_ca.setText(path)

    def _iot_add_device(self):
        import json
        from core.intelligence.mqtt_bridge import MQTTBridge

        alias = self._iot_alias.text().strip()
        device = {
            "name": self._iot_name.text().strip() or alias,
            "kind": self._iot_kind.currentText().strip().lower(),
            "state_topic": self._iot_state_topic.text().strip(),
        }
        command_topic = self._iot_command_topic.text().strip()
        if command_topic:
            device["command_topic"] = command_topic
            device["payload_on"] = self._iot_payload_on.text().strip() or "ON"
            device["payload_off"] = self._iot_payload_off.text().strip() or "OFF"
            device["state_on"] = self._iot_state_on.text().strip() or device["payload_on"]
            device["state_off"] = self._iot_state_off.text().strip() or device["payload_off"]
        availability_topic = self._iot_availability_topic.text().strip()
        if availability_topic:
            device["availability_topic"] = availability_topic
            device["availability_online_payload"] = self._iot_availability_online.text().strip() or "online"
            device["availability_offline_payload"] = self._iot_availability_offline.text().strip() or "offline"
        heartbeat_topic = self._iot_heartbeat_topic.text().strip()
        if heartbeat_topic:
            device["heartbeat_topic"] = heartbeat_topic
            device["heartbeat_timeout_seconds"] = self._iot_heartbeat_timeout.text().strip() or "180"
        candidate = dict(self._iot_devices)
        candidate[alias] = device
        try:
            MQTTBridge(env={
                "JARVIS_MQTT_TLS": "true",
                "JARVIS_MQTT_PORT": "8883",
                "JARVIS_MQTT_DEVICES_JSON": json.dumps(candidate, ensure_ascii=False),
            })
        except Exception as exc:
            self._iot_status.setText("Device not added: " + str(exc)[:200])
            self._iot_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_devices = candidate
        self._iot_alias.clear()
        self._iot_name.clear()
        self._iot_state_topic.clear()
        self._iot_command_topic.clear()
        self._iot_availability_topic.clear()
        self._iot_availability_online.setText("online")
        self._iot_availability_offline.setText("offline")
        self._iot_heartbeat_topic.clear()
        self._iot_heartbeat_timeout.setText("180")
        self._iot_payload_on.setText("ON")
        self._iot_payload_off.setText("OFF")
        self._iot_state_on.setText("ON")
        self._iot_state_off.setText("OFF")
        self._iot_refresh_devices()
        self._iot_status.setText(f"Added {alias}. Save the configuration to make it available to JARVIS.")
        self._iot_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_refresh_devices(self):
        rows = []
        for alias, device in sorted(getattr(self, "_iot_devices", {}).items()):
            kind = str(device.get("kind") or "sensor").upper()
            topic = str(device.get("state_topic") or "")
            mode = "READ + ON/OFF" if device.get("command_topic") else "READ ONLY"
            command = str(device.get("command_topic") or "")
            detail = f"\n    {topic}"
            if command:
                detail += f"\n    command: {command}"
                detail += (
                    f"\n    confirmed state: ON={device.get('state_on', device.get('payload_on', 'ON'))}"
                    f" / OFF={device.get('state_off', device.get('payload_off', 'OFF'))}"
                )
            if device.get("availability_topic"):
                detail += (
                    f"\n    LWT availability: {device.get('availability_topic')}"
                    f"  [{device.get('availability_online_payload', 'online')}/"
                    f"{device.get('availability_offline_payload', 'offline')}]"
                )
            if device.get("heartbeat_topic"):
                detail += (
                    f"\n    heartbeat: {device.get('heartbeat_topic')}"
                    f"  (timeout {device.get('heartbeat_timeout_seconds', 180)} s; Unix timestamp)"
                )
            rows.append(f"{alias}  ·  {kind}  ·  {mode}{detail}")
        self._iot_device_summary.setPlainText("\n".join(rows) if rows else "No MQTT devices registered yet.")
        selected = self._iot_remove_alias.currentText()
        self._iot_remove_alias.clear()
        self._iot_remove_alias.addItems(sorted(getattr(self, "_iot_devices", {}).keys()))
        if selected:
            self._iot_remove_alias.setCurrentText(selected)

        if hasattr(self, "_iot_mqtt_watch_device"):
            watch_selected = self._iot_mqtt_watch_device.currentData()
            self._iot_mqtt_watch_device.blockSignals(True)
            self._iot_mqtt_watch_device.clear()
            for alias, device in sorted(getattr(self, "_iot_devices", {}).items()):
                self._iot_mqtt_watch_device.addItem(
                    f"{device.get('name') or alias}  ·  {alias}", alias
                )
            if watch_selected:
                index = self._iot_mqtt_watch_device.findData(watch_selected)
                if index >= 0:
                    self._iot_mqtt_watch_device.setCurrentIndex(index)
            self._iot_mqtt_watch_device.blockSignals(False)
            self._iot_mqtt_watch_device_changed()

    def _iot_remove_device(self):
        alias = self._iot_remove_alias.currentText().strip()
        if not alias:
            return
        self._iot_devices.pop(alias, None)
        self._iot_refresh_devices()
        self._iot_status.setText(f"Removed {alias}. Save the configuration to apply the change.")
        self._iot_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_mqtt_watch_engine(self):
        from core.intelligence import desktop as intelligence
        runtime = intelligence.runtime()
        if runtime is None:
            raise RuntimeError("JARVIS Intelligence runtime is not attached.")
        return runtime.watches

    def _iot_mqtt_watch_device_changed(self, *_args):
        alias = str(self._iot_mqtt_watch_device.currentData() or "")
        device = getattr(self, "_iot_devices", {}).get(alias, {})
        self._iot_mqtt_watch_condition.blockSignals(True)
        self._iot_mqtt_watch_condition.clear()
        self._iot_mqtt_watch_condition.addItem("State equals", "equals")
        self._iot_mqtt_watch_condition.addItem("State differs", "not_equals")
        if str(device.get("kind") or "sensor").lower() == "sensor":
            self._iot_mqtt_watch_condition.addItem("Above numeric threshold", "above")
            self._iot_mqtt_watch_condition.addItem("Below numeric threshold", "below")
        self._iot_mqtt_watch_condition.blockSignals(False)
        self._iot_mqtt_watch_add.setEnabled(bool(alias))
        self._iot_mqtt_watch_condition_changed()

    def _iot_mqtt_watch_condition_changed(self, *_args):
        condition = str(self._iot_mqtt_watch_condition.currentData() or "")
        numeric = condition in {"above", "below"}
        self._iot_mqtt_watch_value.setPlaceholderText(
            "Numeric threshold, e.g. 27.0" if numeric else "Expected state, e.g. occupied"
        )

    def _iot_mqtt_refresh_watches(self):
        try:
            watches = [
                row for row in self._iot_mqtt_watch_engine().list_watches()
                if row.get("source") == "mqtt"
            ]
        except Exception as exc:
            self._iot_mqtt_watch_status.setText("Alerts unavailable: " + str(exc)[:180])
            self._iot_mqtt_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            self._iot_mqtt_watch_summary.setPlainText("The JARVIS Intelligence scheduler is not available.")
            self._iot_mqtt_watch_remove.clear()
            return

        self._iot_mqtt_watch_summary.setPlainText(
            "\n".join(
                f"{row.get('name') or row.get('target')}  ·  {row.get('target')}  ·  "
                f"{row.get('condition')} {row.get('value')}  ·  {row.get('health', 'watching')}"
                + (f"  ·  ERROR: {row.get('last_error')}" if row.get("last_error") else "")
                for row in watches
            ) or "No MQTT proactive alerts configured."
        )
        selected = self._iot_mqtt_watch_remove.currentData()
        self._iot_mqtt_watch_remove.clear()
        for row in watches:
            self._iot_mqtt_watch_remove.addItem(
                f"{row.get('name') or row.get('target')}  ·  {row.get('target')}",
                row.get("id"),
            )
        if selected:
            index = self._iot_mqtt_watch_remove.findData(selected)
            if index >= 0:
                self._iot_mqtt_watch_remove.setCurrentIndex(index)
        self._iot_mqtt_watch_status.setText(
            f"{len(watches)} MQTT proactive alert(s) active. Alerts notify only; they do not control devices."
        )
        self._iot_mqtt_watch_status.setStyleSheet(
            f"color:{CYAN if watches else MUTED};background:transparent;font-size:9px;"
        )

    def _iot_mqtt_add_watch(self):
        alias = str(self._iot_mqtt_watch_device.currentData() or "")
        device = getattr(self, "_iot_devices", {}).get(alias)
        value = self._iot_mqtt_watch_value.text().strip()
        condition = str(self._iot_mqtt_watch_condition.currentData() or "")
        if not device or not alias:
            self._iot_mqtt_watch_status.setText("Add and save an MQTT device before creating an alert.")
            self._iot_mqtt_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        if not value:
            self._iot_mqtt_watch_status.setText("Enter the expected state or numeric threshold.")
            self._iot_mqtt_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        try:
            engine = self._iot_mqtt_watch_engine()

            def same_value(item):
                existing = item.get("value")
                if condition in {"above", "below"}:
                    try:
                        return float(existing) == float(value)
                    except (TypeError, ValueError):
                        return False
                return str(existing).casefold() == value.casefold()

            duplicate = next((
                item for item in engine.list_watches()
                if item.get("source") == "mqtt"
                and item.get("target") == alias
                and item.get("condition") == condition
                and same_value(item)
            ), None)
            if duplicate:
                raise ValueError("An identical alert already exists for this MQTT device.")
            engine.add(
                source="mqtt", target=alias, condition=condition, value=value,
                name=f"{device.get('name') or alias} alert",
                interval_seconds=30, cooldown_seconds=300,
            )
        except Exception as exc:
            self._iot_mqtt_watch_status.setText("Could not create alert: " + str(exc)[:180])
            self._iot_mqtt_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_mqtt_watch_value.clear()
        self._iot_mqtt_refresh_watches()
        self._iot_mqtt_watch_status.setText(
            f"Alert created for {alias}. JARVIS checks it every 30 seconds; no device command was sent."
        )
        self._iot_mqtt_watch_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_mqtt_remove_watch(self):
        watch_id = str(self._iot_mqtt_watch_remove.currentData() or "")
        if not watch_id:
            return
        try:
            removed = self._iot_mqtt_watch_engine().remove(watch_id)
        except Exception as exc:
            self._iot_mqtt_watch_status.setText("Could not remove alert: " + str(exc)[:180])
            self._iot_mqtt_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_mqtt_refresh_watches()
        self._iot_mqtt_watch_status.setText("Alert removed." if removed else "Alert was already removed.")
        self._iot_mqtt_watch_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_collect_settings(self):
        return {
            "host": self._iot_host.text().strip(),
            "port": self._iot_port.text().strip(),
            "tls": self._iot_tls.isChecked(),
            "username": self._iot_username.text().strip(),
            "tls_ca": self._iot_ca.text().strip(),
            "devices": dict(self._iot_devices),
        }

    def _iot_save_settings(self):
        from core.intelligence.mqtt_settings import save_mqtt_settings
        try:
            settings = save_mqtt_settings(
                self._iot_collect_settings(),
                password=self._iot_password.text(),
            )
        except Exception as exc:
            self._iot_status.setText("Could not save IoT settings: " + str(exc)[:200])
            self._iot_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_password.clear()
        self._iot_status.setText(
            f"Saved securely. {len(settings['devices'])} device(s) registered. "
            "The broker is ready for a connection test."
        )
        self._iot_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_test_connection(self):
        try:
            settings = self._iot_collect_settings()
            password = self._iot_password.text()
            env = {
                "JARVIS_MQTT_HOST": settings["host"],
                "JARVIS_MQTT_PORT": str(settings["port"]),
                "JARVIS_MQTT_TLS": "true" if settings["tls"] else "false",
                "JARVIS_MQTT_USERNAME": settings["username"],
                "JARVIS_MQTT_PASSWORD": password,
                "JARVIS_MQTT_TLS_CA": settings["tls_ca"],
            }
            import json
            env["JARVIS_MQTT_DEVICES_JSON"] = json.dumps(settings["devices"], ensure_ascii=False)
        except Exception as exc:
            self._iot_status.setText("Configuration error: " + str(exc)[:200])
            self._iot_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return

        self._iot_test_button.setEnabled(False)
        self._iot_status.setText("Connecting to MQTT broker… No commands will be sent.")
        self._iot_status.setStyleSheet(f"color:{MUTED};background:transparent;font-size:9px;")

        def worker():
            try:
                if env["JARVIS_MQTT_USERNAME"] and not env["JARVIS_MQTT_PASSWORD"]:
                    from core.intelligence.mqtt_settings import get_mqtt_password
                    env["JARVIS_MQTT_PASSWORD"] = get_mqtt_password()
                from core.intelligence.mqtt_bridge import MQTTBridge
                result = MQTTBridge(env=env).test_connection()
                message = (
                    f"Connected to {result['broker']}:{result['port']} with TLS "
                    f"{'enabled' if result['tls'] else 'disabled'}. No device command was sent."
                )
                self.iot_test_finished.emit(True, message)
            except Exception as exc:
                self.iot_test_finished.emit(False, str(exc)[:200])

        threading.Thread(target=worker, daemon=True, name="jarvis-mqtt-connection-test").start()

    def _iot_save_home_assistant(self):
        from core.intelligence.mqtt_settings import save_home_assistant_settings
        try:
            result = save_home_assistant_settings(
                self._iot_ha_url.text().strip(),
                self._iot_ha_token.text(),
            )
        except Exception as exc:
            self._iot_ha_status.setText("Could not save Home Assistant settings: " + str(exc)[:200])
            self._iot_ha_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_ha_token.clear()
        if result["home_assistant_url"]:
            message = "Home Assistant URL saved. Token is held in the OS credential vault."
        else:
            message = "Home Assistant connection settings cleared."
        self._iot_ha_status.setText(message)
        self._iot_ha_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_test_home_assistant(self):
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_test_button.setEnabled(False)
        self._iot_ha_status.setText("Testing Home Assistant API… No device service will be called.")
        self._iot_ha_status.setStyleSheet(f"color:{MUTED};background:transparent;font-size:9px;")

        def worker():
            try:
                if url and not token:
                    from core.intelligence.mqtt_settings import get_home_assistant_token
                    token_value = get_home_assistant_token()
                else:
                    token_value = token
                from core.intelligence.home_assistant import HomeAssistantClient
                result = HomeAssistantClient(base_url=url, token=token_value).status()
                if result.get("connected"):
                    message = "Home Assistant API connection successful. No device service was called."
                    self.home_assistant_test_finished.emit(True, message)
                else:
                    message = str(result.get("error") or result.get("message") or "Home Assistant is not configured.")
                    self.home_assistant_test_finished.emit(False, message[:200])
            except Exception as exc:
                self.home_assistant_test_finished.emit(False, str(exc)[:200])

        threading.Thread(target=worker, daemon=True, name="jarvis-home-assistant-test").start()

    def _iot_discover_home_assistant(self):
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_discover_button.setEnabled(False)
        self._iot_ha_status.setText("Discovering supported Home Assistant entities… Read-only request in progress.")
        self._iot_ha_status.setStyleSheet(f"color:{MUTED};background:transparent;font-size:9px;")

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                rows = client.list_supported_entities(limit=500)
                self.home_assistant_discovery_finished.emit(rows, "")
            except Exception as exc:
                self.home_assistant_discovery_finished.emit([], str(exc)[:220])

        threading.Thread(target=worker, daemon=True, name="jarvis-home-assistant-discovery").start()

    def _iot_check_home_assistant_health(self):
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        stale_after = int(self._iot_ha_health_stale.currentData() or 0)
        self._iot_ha_health_button.setEnabled(False)
        self._iot_ha_health_status.setText(
            "Checking MQTT broker, registered MQTT state topics and Home Assistant API/entities. Read-only; no device commands or services will be called."
        )
        self._iot_ha_health_status.setStyleSheet(f"color:{MUTED};background:transparent;font-size:9px;")

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                from core.intelligence.iot_health import check_iot_ecosystem_health
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                report = check_iot_ecosystem_health(
                    stale_after_minutes=stale_after or None,
                    home_assistant_client=client,
                )
                self.home_assistant_health_finished.emit(report, "")
            except Exception as exc:
                self.home_assistant_health_finished.emit({}, str(exc)[:220])

        threading.Thread(
            target=worker, daemon=True, name="jarvis-iot-ecosystem-health"
        ).start()

    def _on_home_assistant_health_finished(self, report, error):
        self._iot_ha_health_button.setEnabled(True)
        if error:
            self._iot_ha_health_status.setText("IoT diagnostic failed: " + str(error))
            self._iot_ha_health_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            self._iot_ha_health_details.setPlainText("No unified IoT health report was returned.")
            return

        report = report if isinstance(report, dict) else {}
        status = str(report.get("status") or "unknown").upper().replace("_", " ")
        summary = str(report.get("summary") or "No health summary was returned.")
        self._iot_ha_health_status.setText(f"{status}  ·  {summary}")
        color = CYAN if status == "HEALTHY" else (
            MUTED if status == "NOT CONFIGURED" else DANGER
        )
        self._iot_ha_health_status.setStyleSheet(
            f"color:{color};background:transparent;font-size:9px;"
        )

        components = report.get("components")
        components = components if isinstance(components, dict) else {}
        lines = [
            f"Configured integrations: {report.get('configured_components', 0)} / 2",
            f"Integrations needing attention: {report.get('failed_components', 0)}",
            f"Reported issues: {report.get('issue_count', 0)}",
        ]
        mqtt = components.get("mqtt") if isinstance(components.get("mqtt"), dict) else {}
        lines.extend([
            "",
            "MQTT BROKER & DEVICES",
            "Status: " + str(mqtt.get("status") or "not inspected").replace("_", " "),
            str(mqtt.get("summary") or "MQTT is not configured."),
        ])
        broker = mqtt.get("broker") if isinstance(mqtt.get("broker"), dict) else {}
        if broker:
            lines.append(
                f"Broker: {broker.get('host') or 'unknown'}:{broker.get('port') or '?'}"
                + (" · TLS" if broker.get("tls") else " · plaintext/local")
            )
        device_rows = mqtt.get("devices") if isinstance(mqtt.get("devices"), list) else []
        for row in device_rows[:30]:
            if not isinstance(row, dict):
                continue
            row_status = str(row.get("status") or "unknown")
            label = "STATE AVAILABLE" if row_status == "state_available" else row_status.upper()
            delivery = row.get("state_delivery")
            delivery_note = (
                " · retained snapshot (may be stale)" if delivery == "retained"
                else " · live update received" if delivery == "live" else ""
            )
            presence_notes = []
            availability_status = row.get("availability_status")
            if availability_status and availability_status != "not_configured":
                availability_note = "LWT " + str(availability_status)
                if row.get("availability_delivery") == "retained":
                    availability_note += " (retained snapshot)"
                presence_notes.append(availability_note)
            heartbeat_status = row.get("heartbeat_status")
            if heartbeat_status and heartbeat_status != "not_configured":
                heartbeat_note = "heartbeat " + str(heartbeat_status)
                age = row.get("heartbeat_age_seconds")
                threshold = row.get("heartbeat_timeout_seconds")
                if age is not None:
                    heartbeat_note += f" {age}s / timeout {threshold}s"
                presence_notes.append(heartbeat_note)
            presence_suffix = (" · " + " · ".join(presence_notes)) if presence_notes else ""
            lines.append(
                f"[{label}] "
                f"{row.get('name') or row.get('alias') or 'MQTT device'}"
                + (f" ({row.get('alias')})" if row.get("alias") else "")
                + (f" · state: {row.get('state')}" if row.get("state") is not None else "")
                + delivery_note
                + presence_suffix
            )
        if len(device_rows) > 30:
            lines.append(f"...and {len(device_rows) - 30} additional MQTT device(s).")
        if mqtt.get("truncated"):
            lines.append("WARNING: MQTT device inventory was truncated by the diagnostic limit.")

        ha = components.get("home_assistant") if isinstance(components.get("home_assistant"), dict) else {}
        counts = ha.get("counts") if isinstance(ha.get("counts"), dict) else {}
        lines.extend([
            "",
            "HOME ASSISTANT API & ENTITIES",
            "Status: " + str(ha.get("status") or "not inspected").replace("_", " "),
            str(ha.get("summary") or "Home Assistant is not configured."),
        ])
        if counts:
            lines.extend([
                f"Entities checked: {counts.get('total', 0)}",
                f"Healthy: {counts.get('healthy', 0)}",
                f"Unavailable: {counts.get('unavailable', 0)}",
                f"Unknown: {counts.get('unknown', 0)}",
                f"Invalid numeric sensor readings: {counts.get('invalid_sensor', 0)}",
                f"Stale sensors: {counts.get('stale_sensor', 0)}",
                f"Sensors without usable freshness timestamps: {counts.get('timestamp_missing', 0)}",
                f"Affected entities: {counts.get('affected_entities', 0)}",
            ])
        if ha.get("stale_after_minutes"):
            lines.append(f"Freshness threshold: {ha['stale_after_minutes']} minutes")
        if ha.get("truncated"):
            lines.append("WARNING: Home Assistant inventory was truncated by the diagnostic limit.")
        issues = ha.get("issues") if isinstance(ha.get("issues"), list) else []
        if issues:
            lines.append("Home Assistant entity issues:")
            for issue in issues[:30]:
                if not isinstance(issue, dict):
                    continue
                label = str(issue.get("name") or issue.get("entity_id") or "Home Assistant")
                entity = str(issue.get("entity_id") or "")
                category = str(issue.get("category") or "issue").replace("_", " ")
                message = str(issue.get("message") or "")[:180]
                lines.append(
                    f"[{str(issue.get('severity') or 'info').upper()}] {label}"
                    + (f" ({entity})" if entity else "")
                    + f" · {category}: {message}"
                )
            if len(issues) > 30:
                lines.append(f"...and {len(issues) - 30} additional entity issue(s).")
        self._iot_ha_health_details.setPlainText("\n".join(lines))

    def _iot_ha_toggle_health_watch(self):
        try:
            engine = self._iot_ha_watch_engine()
            existing = [
                row for row in engine.list_watches()
                if row.get("source") == "iot_ecosystem_health"
                and row.get("target") == "ecosystem"
            ]
            if existing:
                removed = sum(1 for row in existing if engine.remove(str(row.get("id") or "")))
                self._iot_ha_refresh_watches()
                self._iot_ha_health_watch_status.setText(
                    f"Disabled the unified IoT health alert ({removed} watch(es) removed)."
                )
                self._iot_ha_health_watch_status.setStyleSheet(
                    f"color:{MUTED};background:transparent;font-size:9px;"
                )
                return

            stale_after = int(self._iot_ha_health_stale.currentData() or 0)
            engine.add(
                source="iot_ecosystem_health",
                target="ecosystem",
                condition="has_issues",
                value=stale_after or None,
                name="Unified IoT ecosystem health",
                interval_seconds=300,
                cooldown_seconds=1800,
            )
            self._iot_ha_refresh_watches()
            self._iot_ha_health_watch_status.setText(
                "Unified proactive alerts enabled. JARVIS checks the MQTT broker, registered device telemetry and Home Assistant every 5 minutes. "
                + (f"Home Assistant sensors older than {stale_after} minutes also trigger alerts." if stale_after else "Sensor-age checks are disabled.")
                + " Alerts never issue device commands."
            )
            self._iot_ha_health_watch_status.setStyleSheet(
                f"color:{CYAN};background:transparent;font-size:9px;"
            )
        except Exception as exc:
            self._iot_ha_health_watch_status.setText(
                "Could not change unified IoT health alerts: " + str(exc)[:180]
            )
            self._iot_ha_health_watch_status.setStyleSheet(
                f"color:{DANGER};background:transparent;font-size:9px;"
            )

    def _iot_discover_home_assistant_areas(self):
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_area_discover.setEnabled(False)
        self._iot_ha_area_details.setPlainText(
            "Reading the Home Assistant area registry. This request is read-only."
        )

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                rows = client.list_areas(limit=200)
                self.home_assistant_areas_finished.emit(rows, "")
            except Exception as exc:
                self.home_assistant_areas_finished.emit([], str(exc)[:220])

        threading.Thread(target=worker, daemon=True, name="jarvis-home-assistant-areas").start()

    def _on_home_assistant_areas_finished(self, rows, error):
        self._iot_ha_area_discover.setEnabled(True)
        selected = self._iot_ha_areas.currentData()
        self._iot_ha_areas.blockSignals(True)
        self._iot_ha_areas.clear()
        if error:
            self._iot_ha_areas.addItem("Room discovery failed", "")
            self._iot_ha_area_details.setPlainText("Room discovery error: " + str(error))
            self._iot_ha_areas.blockSignals(False)
            return

        rows = rows if isinstance(rows, list) else []
        self._iot_ha_areas.addItem("Select a room", "")
        for row in rows:
            if not isinstance(row, dict):
                continue
            area_id = str(row.get("area_id") or "")
            name = str(row.get("name") or area_id)
            if area_id:
                self._iot_ha_areas.addItem(name + "  ·  " + area_id, area_id)
        if selected:
            index = self._iot_ha_areas.findData(selected)
            if index >= 0:
                self._iot_ha_areas.setCurrentIndex(index)
        self._iot_ha_areas.blockSignals(False)
        self._iot_ha_area_details.setPlainText(
            f"Discovered {len(rows)} Home Assistant room(s). Select one to inspect its supported entities. "
            "This screen does not send device commands."
        )
        if self._iot_ha_areas.currentData():
            self._iot_show_home_assistant_area()

    def _iot_show_home_assistant_area(self, *_args):
        area_id = str(self._iot_ha_areas.currentData() or "")
        if not area_id:
            self._iot_ha_area_details.setPlainText(
                "Select a discovered room to inspect its devices."
            )
            return
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_area_details.setPlainText(
            f"Loading supported entities assigned to {self._iot_ha_areas.currentText()}…"
        )

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                rows = client.list_area_entities(area_id, limit=200)
                self.home_assistant_area_entities_finished.emit(area_id, rows, "")
            except Exception as exc:
                self.home_assistant_area_entities_finished.emit(area_id, [], str(exc)[:220])

        threading.Thread(
            target=worker, daemon=True, name="jarvis-home-assistant-area-entities"
        ).start()

    def _on_home_assistant_area_entities_finished(self, area_id, rows, error):
        if str(self._iot_ha_areas.currentData() or "") != str(area_id):
            return
        if error:
            self._iot_ha_area_details.setPlainText(
                "Could not inspect this room: " + str(error)
            )
            return
        rows = rows if isinstance(rows, list) else []
        lines = [
            f"{row.get('name') or row.get('entity_id')}  ·  {row.get('domain')}  ·  "
            f"{row.get('state') or 'unknown'}  ·  "
            + ("controllable" if row.get("controllable") else "read-only")
            for row in rows if isinstance(row, dict)
        ]
        self._iot_ha_area_details.setPlainText(
            f"{len(rows)} supported entity(ies) in {self._iot_ha_areas.currentText()}. "
            "Room control is available by voice and requires confirmation of the exact device list.\n"
            + ("\n".join(lines) if lines else "No supported entities were found in this room.")
        )

    def _iot_discover_home_assistant_floors(self):
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_floor_discover.setEnabled(False)
        self._iot_ha_floor_details.setPlainText(
            "Reading the Home Assistant floor registry. This request is read-only."
        )

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                rows = client.list_floors(limit=100)
                self.home_assistant_floors_finished.emit(rows, "")
            except Exception as exc:
                self.home_assistant_floors_finished.emit([], str(exc)[:220])

        threading.Thread(target=worker, daemon=True, name="jarvis-home-assistant-floors").start()

    def _on_home_assistant_floors_finished(self, rows, error):
        self._iot_ha_floor_discover.setEnabled(True)
        selected = self._iot_ha_floors.currentData()
        self._iot_ha_floors.blockSignals(True)
        self._iot_ha_floors.clear()
        if error:
            self._iot_ha_floors.addItem("Floor discovery failed", "")
            self._iot_ha_floor_details.setPlainText("Floor discovery error: " + str(error))
            self._iot_ha_floors.blockSignals(False)
            return

        rows = rows if isinstance(rows, list) else []
        self._iot_ha_floors.addItem("Select a floor", "")
        for row in rows:
            if not isinstance(row, dict):
                continue
            floor_id = str(row.get("floor_id") or "")
            name = str(row.get("name") or floor_id)
            level = row.get("level")
            label = name + (f"  ·  level {level}" if isinstance(level, int) else "")
            if floor_id:
                self._iot_ha_floors.addItem(label + "  ·  " + floor_id, floor_id)
        if selected:
            index = self._iot_ha_floors.findData(selected)
            if index >= 0:
                self._iot_ha_floors.setCurrentIndex(index)
        self._iot_ha_floors.blockSignals(False)
        self._iot_ha_floor_details.setPlainText(
            f"Discovered {len(rows)} Home Assistant floor(s). Select one to inspect supported entities across its rooms. "
            "This screen does not send device commands."
        )
        if self._iot_ha_floors.currentData():
            self._iot_show_home_assistant_floor()

    def _iot_show_home_assistant_floor(self, *_args):
        floor_id = str(self._iot_ha_floors.currentData() or "")
        if not floor_id:
            self._iot_ha_floor_details.setPlainText(
                "Select a discovered floor to inspect its devices."
            )
            return
        url = self._iot_ha_url.text().strip()
        token = self._iot_ha_token.text()
        self._iot_ha_floor_details.setPlainText(
            f"Loading supported entities assigned to {self._iot_ha_floors.currentText()}…"
        )

        def worker():
            try:
                from core.intelligence.home_assistant import HomeAssistantClient
                client = HomeAssistantClient(base_url=url or None, token=token or None)
                rows = client.list_floor_entities(floor_id, limit=200)
                self.home_assistant_floor_entities_finished.emit(floor_id, rows, "")
            except Exception as exc:
                self.home_assistant_floor_entities_finished.emit(floor_id, [], str(exc)[:220])

        threading.Thread(
            target=worker, daemon=True, name="jarvis-home-assistant-floor-entities"
        ).start()

    def _on_home_assistant_floor_entities_finished(self, floor_id, rows, error):
        if str(self._iot_ha_floors.currentData() or "") != str(floor_id):
            return
        if error:
            self._iot_ha_floor_details.setPlainText(
                "Could not inspect this floor: " + str(error)
            )
            return
        rows = rows if isinstance(rows, list) else []
        lines = [
            f"{row.get('name') or row.get('entity_id')}  ·  {row.get('domain')}  ·  "
            f"{row.get('state') or 'unknown'}  ·  "
            + ("controllable" if row.get("controllable") else "read-only")
            for row in rows if isinstance(row, dict)
        ]
        self._iot_ha_floor_details.setPlainText(
            f"{len(rows)} supported entity(ies) across {self._iot_ha_floors.currentText()}. "
            "Floor control is available by voice and requires confirmation of the exact device list.\n"
            + ("\n".join(lines) if lines else "No supported entities were found on this floor.")
        )

    def _on_home_assistant_discovery_finished(self, rows, error):
        self._iot_ha_discover_button.setEnabled(True)
        self._iot_ha_entities.clear()
        if error:
            self._iot_ha_discovered_by_id = {}
            self._iot_ha_entities.addItem("Discovery failed", "")
            self._iot_ha_watch_add.setEnabled(False)
            self._iot_ha_entity_details.setText("Discovery error: " + str(error))
            self._iot_ha_status.setText("Home Assistant discovery failed. Check the URL, token and API connection.")
            self._iot_ha_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return

        rows = rows if isinstance(rows, list) else []
        self._iot_ha_discovered_by_id = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            entity_id = str(row.get("entity_id") or "").strip()
            if not entity_id:
                continue
            self._iot_ha_discovered_by_id[entity_id] = row
            name = str(row.get("name") or entity_id)
            state = str(row.get("state") or "unknown")
            self._iot_ha_entities.addItem(f"{name}  ·  {entity_id}  ·  {state}", entity_id)

        count = len(self._iot_ha_discovered_by_id)
        if not count:
            self._iot_ha_entities.addItem("No supported devices found", "")
        self._iot_ha_status.setText(
            f"Discovery complete: {count} supported entity(ies) found. No device command was sent."
            if count else "Home Assistant is connected, but no supported device entities were found."
        )
        self._iot_ha_status.setStyleSheet(f"color:{CYAN if count else MUTED};background:transparent;font-size:9px;")
        self._iot_show_discovered_entity()

    def _iot_show_discovered_entity(self, *_args):
        entity_id = self._iot_ha_entities.currentData()
        row = getattr(self, "_iot_ha_discovered_by_id", {}).get(entity_id)
        if not row:
            self._iot_ha_entity_details.setText(
                "Select a discovered entity to inspect its current read-only state."
            )
            self._iot_ha_watch_add.setEnabled(False)
            return
        self._iot_ha_entity_details.setText(
            f"Selected: {row.get('name') or entity_id}  ·  {entity_id}  ·  "
            f"Domain: {row.get('domain') or entity_id.partition('.')[0]}  ·  "
            f"State: {row.get('state') or 'unknown'}"
        )
        self._iot_ha_watch_condition.blockSignals(True)
        self._iot_ha_watch_condition.clear()
        self._iot_ha_watch_condition.addItem("State equals", "equals")
        self._iot_ha_watch_condition.addItem("State differs", "not_equals")
        if row.get("domain") == "sensor":
            self._iot_ha_watch_condition.addItem("Above numeric threshold", "above")
            self._iot_ha_watch_condition.addItem("Below numeric threshold", "below")
        self._iot_ha_watch_condition.blockSignals(False)
        self._iot_ha_watch_add.setEnabled(True)
        self._iot_ha_watch_condition_changed()

    def _iot_ha_watch_engine(self):
        from core.intelligence import desktop as intelligence
        runtime = intelligence.runtime()
        if runtime is None:
            raise RuntimeError("JARVIS Intelligence runtime is not attached.")
        return runtime.watches

    def _iot_ha_watch_condition_changed(self, *_args):
        condition = str(self._iot_ha_watch_condition.currentData() or "")
        numeric = condition in {"above", "below"}
        self._iot_ha_watch_value.setPlaceholderText(
            "Numeric threshold, e.g. 25.0" if numeric else "Expected state, e.g. on"
        )

    def _iot_ha_refresh_watches(self):
        try:
            watches = [
                row for row in self._iot_ha_watch_engine().list_watches()
                if row.get("source") in {"home_assistant", "home_assistant_health", "iot_ecosystem_health"}
            ]
        except Exception as exc:
            self._iot_ha_watch_status.setText("Alerts unavailable: " + str(exc)[:180])
            self._iot_ha_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            self._iot_ha_watch_summary.setPlainText("The JARVIS Intelligence scheduler is not available.")
            self._iot_ha_watch_remove.clear()
            return

        summary_rows = []
        for row in watches:
            if row.get("source") in {"home_assistant_health", "iot_ecosystem_health"}:
                threshold = row.get("value")
                label = "unified IoT health" if row.get("source") == "iot_ecosystem_health" else "Home Assistant health"
                condition = label + (
                    f" · stale > {threshold} min" if threshold else " · sensor age ignored"
                )
            else:
                condition = f"{row.get('condition')} {row.get('value')}"
            summary_rows.append(
                f"{row.get('name') or row.get('target')}  ·  {row.get('target')}  ·  "
                f"{condition}  ·  {row.get('health', 'watching')}"
                + (f"  ·  ERROR: {row.get('last_error')}" if row.get("last_error") else "")
            )
        self._iot_ha_watch_summary.setPlainText(
            "\n".join(summary_rows) or "No Home Assistant or IoT ecosystem alerts configured."
        )
        selected = self._iot_ha_watch_remove.currentData()
        self._iot_ha_watch_remove.clear()
        for row in watches:
            self._iot_ha_watch_remove.addItem(
                f"{row.get('name') or row.get('target')}  ·  {row.get('target')}",
                row.get("id"),
            )
        if selected:
            index = self._iot_ha_watch_remove.findData(selected)
            if index >= 0:
                self._iot_ha_watch_remove.setCurrentIndex(index)
        health_watches = [
            row for row in watches if row.get("source") == "home_assistant_health"
        ]
        unified_watches = [
            row for row in watches if row.get("source") == "iot_ecosystem_health"
        ]
        ecosystem_watch_count = len(health_watches) + len(unified_watches)
        entity_watches = len(watches) - ecosystem_watch_count
        self._iot_ha_health_watch_button.setText(
            "DISABLE UNIFIED IOT ALERTS" if unified_watches
            else "ENABLE UNIFIED IOT ALERTS"
        )
        self._iot_ha_health_watch_status.setText(
            "Unified MQTT and Home Assistant monitoring is enabled; no device commands are sent."
            if unified_watches else
            "Unified MQTT and Home Assistant monitoring is disabled. Enable it for proactive alerts."
        )
        self._iot_ha_health_watch_status.setStyleSheet(
            f"color:{CYAN if unified_watches else MUTED};background:transparent;font-size:9px;"
        )
        self._iot_ha_watch_status.setText(
            f"{entity_watches} entity alert(s), {len(health_watches)} Home Assistant health monitor(s) and "
            f"{len(unified_watches)} unified IoT monitor(s) active. Alerts notify only; they do not control devices."
        )
        self._iot_ha_watch_status.setStyleSheet(f"color:{CYAN if watches else MUTED};background:transparent;font-size:9px;")

    def _iot_ha_add_watch(self):
        entity_id = str(self._iot_ha_entities.currentData() or "")
        row = getattr(self, "_iot_ha_discovered_by_id", {}).get(entity_id)
        value = self._iot_ha_watch_value.text().strip()
        condition = str(self._iot_ha_watch_condition.currentData() or "")
        if not row or not entity_id:
            self._iot_ha_watch_status.setText("Discover and select a supported Home Assistant entity first.")
            self._iot_ha_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        if not value:
            self._iot_ha_watch_status.setText("Enter the state or numeric threshold for this alert.")
            self._iot_ha_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        try:
            engine = self._iot_ha_watch_engine()
            def same_value(item):
                existing = item.get("value")
                if condition in {"above", "below"}:
                    try:
                        return float(existing) == float(value)
                    except (TypeError, ValueError):
                        return False
                return str(existing).casefold() == value.casefold()

            duplicate = next((
                item for item in engine.list_watches()
                if item.get("source") == "home_assistant"
                and item.get("target") == entity_id
                and item.get("condition") == condition
                and same_value(item)
            ), None)
            if duplicate:
                raise ValueError("An identical alert already exists for this entity.")
            watch = engine.add(
                source="home_assistant",
                target=entity_id,
                condition=condition,
                value=value,
                name=f"{row.get('name') or entity_id} alert",
                interval_seconds=30,
                cooldown_seconds=300,
            )
        except Exception as exc:
            self._iot_ha_watch_status.setText("Could not create alert: " + str(exc)[:180])
            self._iot_ha_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_ha_watch_value.clear()
        self._iot_ha_refresh_watches()
        self._iot_ha_watch_status.setText(
            f"Alert created for {entity_id}. JARVIS will check it every 30 seconds; no device command was sent."
        )
        self._iot_ha_watch_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _iot_ha_remove_watch(self):
        watch_id = str(self._iot_ha_watch_remove.currentData() or "")
        if not watch_id:
            return
        try:
            removed = self._iot_ha_watch_engine().remove(watch_id)
        except Exception as exc:
            self._iot_ha_watch_status.setText("Could not remove alert: " + str(exc)[:180])
            self._iot_ha_watch_status.setStyleSheet(f"color:{DANGER};background:transparent;font-size:9px;")
            return
        self._iot_ha_refresh_watches()
        self._iot_ha_watch_status.setText("Alert removed." if removed else "Alert was already removed.")
        self._iot_ha_watch_status.setStyleSheet(f"color:{CYAN};background:transparent;font-size:9px;")

    def _on_home_assistant_test_finished(self, ok, message):
        self._iot_ha_test_button.setEnabled(True)
        self._iot_ha_status.setText(message)
        self._iot_ha_status.setStyleSheet(
            f"color:{CYAN if ok else DANGER};background:transparent;font-size:9px;"
        )

    def _on_iot_test_finished(self, ok, message):
        self._iot_test_button.setEnabled(True)
        self._iot_status.setText(message)
        self._iot_status.setStyleSheet(
            f"color:{CYAN if ok else DANGER};background:transparent;font-size:9px;"
        )
