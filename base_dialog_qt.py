# -*- coding: utf-8 -*-
# base_dialog_qt.py
"""
Classe de base pour tous les dialogs PySide6 de GestionDeclarations.

Fournit :
  - Centrage automatique sur le parent
  - show_error / show_warning / show_info / ask_confirmation
  - safe_float / safe_int (compatibilité avec le code legacy)
  - Gestion de session DB avec context manager
"""

from __future__ import annotations
import logging
from contextlib import contextmanager
from typing import Optional, Any

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QPushButton, QWidget, QApplication
)
logger = logging.getLogger(__name__)


class BaseDialogQt(QDialog):
    """
    Classe de base pour tous les QDialog de l'application.

    Args:
        parent      : widget parent (QWidget ou None)
        db_manager  : instance de QtDBManager ou DatabaseManager
        title       : titre de la fenêtre
        modal       : True = bloque la fenêtre parent (défaut)
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        title: str = "",
        modal: bool = True,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.setWindowTitle(title)
        if modal:
            self.setModal(True)

        # Layout racine — les sous-classes ajoutent leur contenu ici
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(12, 12, 12, 12)
        self._root_layout.setSpacing(8)

        self.build_ui()
        self._center_on_parent()

    # ── À surcharger ────────────────────────────────────────────────────────
    def build_ui(self):
        """Construire le contenu du dialog. À implémenter dans chaque sous-classe."""
        pass

    # ── Centrage ────────────────────────────────────────────────────────────
    def _center_on_parent(self):
        p = self.parent()
        if isinstance(p, QWidget):
            w = p.window()
            if w:
                geo = w.geometry()
                self.move(
                    geo.center().x() - self.width() // 2,
                    geo.center().y() - self.height() // 2,
                )
                return
        screen_obj = QApplication.primaryScreen()
        if screen_obj:
            screen = screen_obj.geometry()
            self.move(
                screen.center().x() - self.width() // 2,
                screen.center().y() - self.height() // 2,
            )

    # ── Messages ────────────────────────────────────────────────────────────
    def show_error(self, message: str, title: str = "Erreur"):
        """Affiche le widget."""
        from msgbox_qt import styled_critical
        styled_critical(self, title, message)

    def show_warning(self, message: str, title: str = "Attention"):
        """Affiche le widget."""
        from msgbox_qt import styled_warning
        styled_warning(self, title, message)

    def show_info(self, message: str, title: str = "Information"):
        """Affiche le widget."""
        from msgbox_qt import styled_info
        styled_info(self, title, message)

    def ask_confirmation(self, title: str, message: str) -> bool:
        """Affiche un dialog de confirmation et retourne le choix."""
        from msgbox_qt import styled_question
        return styled_question(self, title, message)

    # ── Conversions sûres (compatibilité legacy) ─────────────────────────
    @staticmethod
    def safe_float(value: Any, default: float = 0.0) -> float:
        """Convertit une valeur en float, retourne 0.0 si invalide."""
        try:
            return float(str(value).replace(",", ".").strip() or default)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def safe_int(value: Any, default: int = 0) -> int:
        """Convertit une valeur en int, retourne 0 si invalide."""
        try:
            return int(str(value).strip() or default)
        except (TypeError, ValueError):
            return default

    # ── Session DB ──────────────────────────────────────────────────────────
    @contextmanager
    def db_session(self):
        """
        Context manager pour une session DB.

        Usage :
            with self.db_session() as session:
                obj = session.query(Model).first()
        """
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # Alias pratique pour compatibilité
    _get_session = db_session

    # ── Boutons standard ────────────────────────────────────────────────────
    def make_button_bar(
        self,
        ok_label: str = "Enregistrer",
        cancel_label: str = "Annuler",
        ok_callback=None,
        cancel_callback=None,
    ) -> QWidget:
        """
        Crée une barre OK/Annuler standard et la retourne.
        À ajouter dans build_ui() avec self._root_layout.addWidget(...)
        """
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 8, 0, 0)

        btn_ok = QPushButton(ok_label)
        btn_ok.setDefault(True)
        btn_ok.setMinimumWidth(120)
        btn_ok.setStyleSheet("QPushButton { background: #0d6efd; color: white; "
                             "border-radius: 4px; padding: 6px 16px; }")
        btn_ok.clicked.connect(ok_callback or self.accept)

        btn_cancel = QPushButton(cancel_label)
        btn_cancel.setMinimumWidth(100)
        btn_cancel.setStyleSheet("QPushButton { background: #dc3545; color: white; "
                                 "border-radius: 4px; padding: 6px 16px; }")
        btn_cancel.clicked.connect(cancel_callback or self.reject)

        layout.addStretch()
        layout.addWidget(btn_ok)
        layout.addWidget(btn_cancel)
        return bar
