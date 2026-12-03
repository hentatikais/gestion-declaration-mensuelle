# -*- coding: utf-8 -*-
# msgbox_qt.py
"""
Wrappers stylisés pour QMessageBox.
Résout le bug Windows où les boutons des QMessageBox statiques sont invisibles
car le style natif ignore le QSS même avec Fusion.

Usage:
    from msgbox_qt import styled_info, styled_warning, styled_critical, styled_question
    styled_info(parent, "Titre", "Message")
"""
from __future__ import annotations
from PySide6.QtWidgets import QMessageBox, QPushButton
from PySide6.QtCore import Qt


def _get_colors():
    """Récupère les couleurs du thème actuel."""
    try:
        from theme_qt import COLORS
        return COLORS
    except ImportError:
        return {
            "primary": "#3B82F6",
            "primary_dark": "#1D4ED8",
            "primary_light": "#60A5FA",
            "surface": "#0F172A",
            "text_primary": "#F8FAFC",
            "text_on_primary": "#FFFFFF",
            "error": "#EF4444",
            "success": "#10B981",
            "warning": "#F59E0B",
        }


def _btn_style(bg: str, text: str = "#FFFFFF") -> str:
    """Génère le style inline d'un bouton de dialogue avec changement réel
    d'intensité au survol, au focus clavier (sans carré de sélection) et au clic."""
    from PySide6.QtGui import QColor
    base = QColor(bg)
    if base.isValid():
        bg_hover   = base.darker(120).name()
        bg_focus   = base.darker(132).name()
        bg_pressed = base.darker(148).name()
    else:
        bg_hover = bg_focus = bg_pressed = bg
    return (
        f"QPushButton {{"
        f"  background-color: {bg};"
        f"  color: {text};"
        f"  border: none;"
        f"  outline: none;"
        f"  border-radius: 6px;"
        f"  padding: 6px 20px;"
        f"  font-weight: 600;"
        f"  font-size: 10pt;"
        f"  min-width: 70px;"
        f"  min-height: 28px;"
        f"}}"
        f"QPushButton:focus {{"
        f"  background-color: {bg_focus};"
        f"  outline: none;"
        f"}}"
        f"QPushButton:hover {{"
        f"  background-color: {bg_hover};"
        f"}}"
        f"QPushButton:focus:hover {{"
        f"  background-color: {bg_pressed};"
        f"}}"
        f"QPushButton:pressed {{"
        f"  background-color: {bg_pressed};"
        f"}}"
    )


def _style_msgbox(msg: QMessageBox):
    """Applique le style à un QMessageBox et tous ses boutons."""
    colors = _get_colors()

    # Style du fond de la boîte de dialogue
    msg.setStyleSheet(f"""
        QMessageBox {{
            background-color: {colors['surface']};
        }}
        QMessageBox QLabel {{
            color: {colors['text_primary']};
            background: transparent;
            font-size: 10pt;
        }}
    """)

    # Style inline forcé sur chaque bouton individuellement
    btn_css = _btn_style(colors['primary'], colors['text_on_primary'])
    for btn in msg.findChildren(QPushButton):
        btn.setStyleSheet(btn_css)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)


def styled_info(parent, title: str, text: str):
    """QMessageBox.information() stylisé."""
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setIcon(QMessageBox.Icon.Information)
    msg.setStandardButtons(QMessageBox.StandardButton.Ok)
    _style_msgbox(msg)
    return msg.exec()


def styled_warning(parent, title: str, text: str):
    """QMessageBox.warning() stylisé."""
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setIcon(QMessageBox.Icon.Warning)
    msg.setStandardButtons(QMessageBox.StandardButton.Ok)
    _style_msgbox(msg)
    return msg.exec()


def styled_critical(parent, title: str, text: str):
    """QMessageBox.critical() stylisé."""
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setIcon(QMessageBox.Icon.Critical)
    msg.setStandardButtons(QMessageBox.StandardButton.Ok)
    _style_msgbox(msg)
    return msg.exec()


def styled_question(parent, title: str, text: str,
                    yes_text: str = "Oui", no_text: str = "Non") -> bool:
    """QMessageBox.question() stylisé. Retourne True si Oui."""
    colors = _get_colors()
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setIcon(QMessageBox.Icon.Question)

    btn_yes = msg.addButton(yes_text, QMessageBox.ButtonRole.YesRole)
    btn_no = msg.addButton(no_text, QMessageBox.ButtonRole.NoRole)

    # Style du fond
    msg.setStyleSheet(f"""
        QMessageBox {{
            background-color: {colors['surface']};
        }}
        QMessageBox QLabel {{
            color: {colors['text_primary']};
            background: transparent;
            font-size: 10pt;
        }}
    """)

    # Boutons avec couleurs distinctes (garde None si addButton échoue)
    if btn_yes is not None:
        btn_yes.setStyleSheet(_btn_style(colors['primary'], colors['text_on_primary']))
        btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
    if btn_no is not None:
        btn_no.setStyleSheet(_btn_style(colors['error'], "#FFFFFF"))
        btn_no.setCursor(Qt.CursorShape.PointingHandCursor)

    msg.setDefaultButton(btn_no)
    msg.exec()
    return msg.clickedButton() == btn_yes


def patch_qmessagebox():
    """
    Monkey-patch les méthodes statiques de QMessageBox pour forcer le style.
    Appeler une seule fois au démarrage de l'application.
    """
    # _orig_info = QMessageBox.information  # noqa: variable de capture inutilisée
    # _orig_warn = QMessageBox.warning  # noqa: variable de capture inutilisée
    # _orig_crit = QMessageBox.critical  # noqa: variable de capture inutilisée
    # _orig_ques = QMessageBox.question  # noqa: variable de capture inutilisée

    def _patched_info(parent, title, text, *args, **kwargs):
        return styled_info(parent, title, text)

    def _patched_warning(parent, title, text, *args, **kwargs):
        return styled_warning(parent, title, text)

    def _patched_critical(parent, title, text, *args, **kwargs):
        return styled_critical(parent, title, text)

    def _patched_question(parent, title, text, *args, **kwargs):
        # Garder la compatibilité avec les appels qui vérifient StandardButton
        result = styled_question(parent, title, text)
        return QMessageBox.StandardButton.Yes if result else QMessageBox.StandardButton.No

    setattr(QMessageBox, "information", staticmethod(_patched_info))
    setattr(QMessageBox, "warning", staticmethod(_patched_warning))
    setattr(QMessageBox, "critical", staticmethod(_patched_critical))
    setattr(QMessageBox, "question", staticmethod(_patched_question))