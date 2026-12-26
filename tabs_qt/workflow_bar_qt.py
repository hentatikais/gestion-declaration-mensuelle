# -*- coding: utf-8 -*-
# tabs_qt/workflow_bar_qt.py
"""
Barre de workflow de la déclaration — PySide6
Affiche le statut, les boutons d'action et les raccourcis clavier.

Intégration dans app_qt.py :
    workflow = WorkflowBarQt(db_manager, ...)
    # Ajouter en haut du contenu, sous le header
"""
from __future__ import annotations
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from typing import Optional, Any

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QPushButton, QFrame
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QKeySequence, QShortcut

from theme_qt import COLORS

logger = logging.getLogger(__name__)

STATUS_STYLES = {
    "brouillon": {
        "bg":    "#FFF8E1",
        "color": "#F57F17",
        "label": "🖊  Brouillon",
    },
    "en_attente": {
        "bg":    "#E3F2FD",
        "color": "#1565C0",
        "label": "⏳  En attente",
    },
    "validée": {
        "bg":    "#E8F5E9",
        "color": "#2E7D32",
        "label": "✅  Validée",
    },
    "payée": {
        "bg":    "#F3E5F5",
        "color": "#6A1B9A",
        "label": "💳  Payée",
    },
    "annulée": {
        "bg":    "#FEE2E2",
        "color": "#991B1B",
        "label": "🚫  Annulée",
    },
}


class WorkflowBarQt(QWidget):
    """
    Barre horizontale affichant :
      - Statut courant (badge coloré)
      - Bouton Sauvegarder (Ctrl+S)
      - Bouton Valider
      - Bouton Payer
      - Bouton Rectifier
      - Bouton Imprimer PDF (Ctrl+P)
      - Bouton Recalculer (F5)
    """

    save_requested      = Signal()
    validate_requested  = Signal()
    pay_requested       = Signal()
    rectify_requested   = Signal()
    print_requested     = Signal()
    refresh_requested   = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(48)
        self.setStyleSheet(
            f"background:{COLORS['surface']};"
            f"border-bottom:1px solid {COLORS['border']};")
        self._last_declaration = None
        self._wf_btns: list[tuple[QPushButton, str]] = []
        self._build_ui()
        self._setup_shortcuts()

    def refresh_theme(self):
        self.setStyleSheet(
            f"background:{COLORS['surface']};"
            f"border-bottom:1px solid {COLORS['border']};")
        for btn, color in getattr(self, "_wf_btns", []):
            self._apply_wf_btn_style(btn, color)
        if hasattr(self, "_status_badge") and self._last_declaration is None:
            self._status_badge.setStyleSheet(
                f"background:{COLORS['surface_alt']}; color:{COLORS['text_hint']};"
                "border-radius:12px; padding:4px 14px; font-size:9pt;")

    def _build_ui(self):
        hl = QHBoxLayout(self)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(8)

        # Badge statut
        self._status_badge = QLabel("🖊  Brouillon")
        self._status_badge.setStyleSheet(
            "background:#FFF8E1; color:#F57F17; border-radius:12px;"
            "padding:4px 14px; font-weight:600; font-size:9pt;")
        self._status_badge.setFixedHeight(28)
        hl.addWidget(self._status_badge)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        hl.addWidget(sep)

        # Bouton Sauvegarder
        self._btn_save = self._make_btn(
            "💾  Sauvegarder", COLORS['primary'], self.save_requested, "Ctrl+S")
        hl.addWidget(self._btn_save)

        # Bouton Valider
        self._btn_validate = self._make_btn(
            "✅  Valider", COLORS['success'], self.validate_requested)
        hl.addWidget(self._btn_validate)

        # Bouton Payer
        self._btn_pay = self._make_btn(
            "💳  Payer", "#6A1B9A", self.pay_requested)
        hl.addWidget(self._btn_pay)

        # Bouton Rectifier
        self._btn_rectify = self._make_btn(
            "📝  Rectifier", COLORS['accent'], self.rectify_requested)
        hl.addWidget(self._btn_rectify)

        hl.addStretch()

        # Bouton Recalculer
        self._btn_refresh = self._make_btn(
            "🔄  Recalculer", COLORS['info'], self.refresh_requested, "F5")
        hl.addWidget(self._btn_refresh)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.VLine)
        sep2.setStyleSheet(f"color:{COLORS['border']};")
        hl.addWidget(sep2)

        # Bouton Imprimer
        self._btn_print = self._make_btn(
            "🖨  PDF", COLORS['text_secondary'], self.print_requested, "Ctrl+P")
        hl.addWidget(self._btn_print)

    @staticmethod
    def _hex_rgba(hex_color: str, alpha: float) -> str:
        """Convertit #RRGGBB en rgba(r, g, b, alpha) (Qt QSS interprète #RRGGBBAA comme #AARRGGBB)."""
        h = hex_color.lstrip("#")
        if len(h) == 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            return f"rgba({r}, {g}, {b}, {alpha:.2f})"
        return hex_color

    def _make_btn(self, label: str, color: str, signal: Any,
                  shortcut: str = "") -> QPushButton:
        btn = QPushButton(label)
        tooltip = label.split()[-1]
        if shortcut:
            tooltip += f" ({shortcut})"
        btn.setToolTip(tooltip)
        btn.setFixedHeight(32)
        self._apply_wf_btn_style(btn, color)
        btn.clicked.connect(signal.emit)
        self._wf_btns.append((btn, color))
        return btn

    def _apply_wf_btn_style(self, btn: QPushButton, color: str) -> None:
        bg = WorkflowBarQt._hex_rgba(color, 0.12)
        bg_hv = WorkflowBarQt._hex_rgba(color, 0.22)
        bg_pr = WorkflowBarQt._hex_rgba(color, 0.34)
        brd = WorkflowBarQt._hex_rgba(color, 0.40)
        btn.setStyleSheet(f"""
            QPushButton {{
                background:{bg};
                color:{color};
                border:1px solid {brd};
                border-radius:6px;
                padding:4px 12px;
                font-weight:600;
                font-size:9pt;
            }}
            QPushButton:hover {{
                background:{bg_hv};
                border-color:{color};
            }}
            QPushButton:pressed {{
                background:{bg_pr};
            }}
            QPushButton:disabled {{
                background:{COLORS['surface_alt']};
                color:{COLORS['text_disabled']};
                border-color:{COLORS['border']};
            }}
        """)

    def _setup_shortcuts(self):
        """Raccourcis clavier globaux."""
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(self.save_requested.emit)
        QShortcut(QKeySequence("Ctrl+P"), self).activated.connect(self.print_requested.emit)
        QShortcut(QKeySequence("F5"), self).activated.connect(self.refresh_requested.emit)
        QShortcut(QKeySequence("Escape"), self).activated.connect(self._on_escape)

    def _on_escape(self):
        """Escape : revenir à l'onglet Sociétés."""
        from compat_bridge import QtSignalBridge
        QtSignalBridge.instance().status_message.emit(
            "Appuyez sur Échap pour revenir aux sociétés")

    def update_status(self, declaration):
        """Met à jour le badge statut et active/désactive les boutons."""
        self._last_declaration = declaration
        if not declaration:
            self._status_badge.setText("—  Aucune déclaration")
            self._status_badge.setStyleSheet(
                f"background:{COLORS['surface_alt']}; color:{COLORS['text_hint']};"
                "border-radius:12px; padding:4px 14px; font-size:9pt;")
            for btn in [self._btn_validate, self._btn_pay,
                        self._btn_rectify, self._btn_save]:
                btn.setEnabled(False)
            return

        statut_val = getattr(declaration.statut, 'value',
                             str(declaration.statut)).lower()
        style = STATUS_STYLES.get(statut_val, STATUS_STYLES['brouillon'])

        self._status_badge.setText(style['label'])
        self._status_badge.setStyleSheet(
            f"background:{style['bg']}; color:{style['color']};"
            "border-radius:12px; padding:4px 14px; "
            "font-weight:600; font-size:9pt;")

        # Activer/désactiver selon statut
        can_validate = getattr(declaration, 'peut_etre_validee', False)
        can_pay      = getattr(declaration, 'peut_etre_payee', False)
        can_rectify  = getattr(declaration, 'peut_etre_rectifiee', False)
        is_editable  = statut_val in ('brouillon', 'en_attente')

        self._btn_save.setEnabled(is_editable)
        self._btn_validate.setEnabled(bool(can_validate))
        self._btn_pay.setEnabled(bool(can_pay))
        self._btn_rectify.setEnabled(bool(can_rectify))
