# -*- coding: utf-8 -*-
# dialogs_qt/logs_about_qt.py
"""
Visionneur de logs et dialog À propos — PySide6
  - LogsViewerDialog  : affiche les erreurs, logs récents, ouvre le dossier
  - AboutDialog       : version, infos application
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning
import logging
import os
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QFrame
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont, QColor, QTextCharFormat, QTextCursor

from theme_qt import COLORS

logger = logging.getLogger(__name__)

LOG_FILE = Path("logs/app.log")


class LogsViewerDialog(QDialog):
    """Visualiseur de logs avec coloration des niveaux."""

    def __init__(self, parent: Optional[QWidget] = None,
                 mode: str = "recent"):
        """
        mode : 'recent' | 'errors' | 'all'
        """
        super().__init__(parent)
        self.setWindowTitle("📋  Logs de l'application")
        self.setModal(False)
        self.setMinimumSize(820, 520)
        self._build()
        self._load(mode)

    def _build(self):
        vl = QVBoxLayout(self)

        header = QLabel("📋  Logs de l'application")
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        # Barre boutons filtres
        bar = QHBoxLayout()
        btn_errors  = self._btn("🔴  Erreurs",    COLORS['error'],   lambda: self._load("errors"))
        btn_recent  = self._btn("📖  Récents",    COLORS['primary'], lambda: self._load("recent"))
        btn_all     = self._btn("📂  Tous",       COLORS['info'],    lambda: self._load("all"))
        btn_refresh = self._btn("🔄  Rafraîchir", COLORS['success'], lambda: self._load(self._mode))
        btn_open    = self._btn("📁  Ouvrir dossier", COLORS['accent'], self._open_folder)
        for b in [btn_errors, btn_recent, btn_all, btn_refresh, btn_open]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        # Zone texte
        self._text = QTextEdit()
        self._text.setReadOnly(True)
        self._text.setFont(QFont("Courier New", 9))
        self._text.setStyleSheet(
            "background:#1A1A2E; color:#E0E0E0; border-radius:8px;"
            "border:none; padding:10px;")
        vl.addWidget(self._text, stretch=1)

        # Statut
        self._status = QLabel("")
        self._status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-style:italic;")
        vl.addWidget(self._status)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:6px 18px;")
        btn_close.clicked.connect(self.accept)
        vl.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def _btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color}22;color:{color};
                border:1px solid {color}66;border-radius:6px;
                padding:4px 10px;font-size:9pt;font-weight:600;}}
            QPushButton:hover{{background:{color}44;}}
        """)
        b.clicked.connect(slot)
        return b

    def _load(self, mode: str = "recent"):
        self._mode = mode
        self._text.clear()

        if not LOG_FILE.exists():
            self._text.setPlainText("Aucun fichier de logs trouvé.")
            self._status.setText(f"Fichier attendu : {LOG_FILE.absolute()}")
            return

        try:
            with open(LOG_FILE, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except Exception as e:
            self._text.setPlainText(f"Impossible de lire le fichier : {e}")
            return

        if mode == "errors":
            lines = [l for l in lines if "ERROR" in l or "CRITICAL" in l]
        elif mode == "recent":
            lines = lines[-100:]

        if not lines:
            self._text.setPlainText("Aucune entrée correspondante.")
            self._status.setText(f"Mode : {mode} | 0 ligne(s)")
            return

        # Coloration par niveau
        cursor = self._text.textCursor()
        fmt_default = QTextCharFormat()
        fmt_default.setForeground(QColor("#E0E0E0"))

        level_colors = {
            "ERROR":    "#FF5252",
            "CRITICAL": "#FF1744",
            "WARNING":  "#FFD740",
            "INFO":     "#69F0AE",
            "DEBUG":    "#40C4FF",
        }

        for line in lines:
            fmt = QTextCharFormat()
            color = "#E0E0E0"
            for lvl, clr in level_colors.items():
                if lvl in line:
                    color = clr
                    break
            fmt.setForeground(QColor(color))
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(line, fmt)

        self._text.setTextCursor(cursor)
        self._text.ensureCursorVisible()

        # Scroll vers le bas
        sb = self._text.verticalScrollBar()
        sb.setValue(sb.maximum())

        self._status.setText(
            f"Mode : {mode} | {len(lines)} ligne(s) | "
            f"Fichier : {LOG_FILE}")

    @Slot()
    def _open_folder(self):
        folder = LOG_FILE.parent.absolute()
        if not folder.exists():
            styled_warning(self, "Attention", f"Dossier introuvable : {folder}")
            return
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                os.system(f"open '{folder}'")
            else:
                os.system(f"xdg-open '{folder}'")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dialog À propos
# ─────────────────────────────────────────────────────────────────────────────
class AboutDialog(QDialog):
    """Dialog À propos de l'application."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("À propos")
        self.setModal(True)
        self.setFixedSize(480, 360)
        self._build()

    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(16)
        vl.setContentsMargins(30, 24, 30, 24)

        # Logo / titre
        logo = QLabel("📋")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("font-size:48pt; background:transparent;")
        vl.addWidget(logo)

        title = QLabel("GestionDeclarations")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:18pt; font-weight:700;")
        vl.addWidget(title)

        version = QLabel("Version 0.9 — PySide6")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:11pt;")
        vl.addWidget(version)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        desc = QLabel(
            "Application de gestion des déclarations fiscales mensuelles\n"
            "conforme à la réglementation tunisienne.\n\n"
            "TVA · Retenues à la source · TFP · FOPROLOS\n"
            "Droit de consommation · Taxes municipales"
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setWordWrap(True)
        desc.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:10pt; "
            "line-height:1.5;")
        vl.addWidget(desc)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep2)

        try:
            import PySide6
            qt_ver = PySide6.__version__
        except (ImportError, AttributeError):
            qt_ver = "?"
        import sys
        py_ver = sys.version.split()[0]

        tech = QLabel(f"Python {py_ver}  ·  PySide6 {qt_ver}  ·  PostgreSQL")
        tech.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tech.setStyleSheet(
            f"color:{COLORS['text_hint']}; font-size:8pt;")
        vl.addWidget(tech)

        ok = QPushButton("OK")
        ok.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:7px 30px;font-weight:600;")
        ok.clicked.connect(self.accept)
        vl.addWidget(ok, alignment=Qt.AlignmentFlag.AlignCenter)
