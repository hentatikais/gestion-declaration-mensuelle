# -*- coding: utf-8 -*-
# theme_qt.py
"""
Design Système Premium pour GestionDeclarations.
Supporte les modes Clair (par défaut) et Sombre avec Glassmorphism.
Palette : Bleu Professionnel / Ardoise (Slate).
"""
from __future__ import annotations
from typing import Optional
from PySide6.QtWidgets import (
    QApplication, QFrame, QLabel, QPushButton, QWidget,
    QVBoxLayout, QTableWidget, QHeaderView, QAbstractScrollArea, QToolTip
)
import logging
logger = logging.getLogger(__name__)

from PySide6.QtGui import QColor, QPalette
from PySide6.QtCore import QPropertyAnimation, QEasingCurve

# ─────────────────────────────────────────────────────────────────────────────
# PALETTES DE COULEURS PREMIUM (PROFESSIONNEL SLATE)
# ─────────────────────────────────────────────────────────────────────────────

DARK_COLORS = {
    "primary":        "#3B82F6",   # Bleu 500
    "primary_dark":   "#1D4ED8",   # Bleu 700
    "primary_light":  "#60A5FA",   # Bleu 400
    "primary_hover":  "#2563EB",
    "primary_50":     "rgba(59, 130, 246, 0.14)",
    "secondary":      "#475569",

    "accent":         "#F59E0B",
    "accent_light":   "#FBBF24",

    "bg":             "#020617",   # Slate 950 (Fond très profond)
    "bg_secondary":   "#1E293B",
    "surface":        "#0F172A",   # Slate 900 (Surfaces)
    "surface_alt":    "#162033",   # Slate 850 (Lignes alternées / en-têtes)
    "surface_hover":  "#1E293B",   # Slate 800
    "hover_bg":       "#1E293B",
    "selected_bg":    "#1E3A5F",   # Sélection lisible sur fond sombre
    "sidebar_bg":     "#020617",   # Identique au fond pour unité
    "sidebar_hover":  "#1E293B",
    "sidebar_active": "#334155",
    "sidebar_text":   "#F1F5F9",
    "sidebar_icon":   "#3B82F6",

    "text_primary":   "#F8FAFC",   # Slate 50
    "text_secondary": "#94A3B8",   # Slate 400
    "text_muted":     "#64748B",
    "text_disabled":  "#475569",
    "text_hint":      "#64748B",
    "text_on_primary":"#FFFFFF",

    "success":        "#10B981",   # Emerald 500
    "success_hover":  "#059669",
    "success_light":  "rgba(16, 185, 129, 0.14)",
    "warning":        "#F59E0B",
    "warning_hover":  "#D97706",
    "warning_light":  "rgba(245, 158, 11, 0.14)",
    "error":          "#EF4444",   # Rose 500
    "error_hover":    "#DC2626",
    "danger":         "#EF4444",   # Alias compatibilité
    "error_light":    "rgba(239, 68, 68, 0.14)",
    "info":           "#3B82F6",
    "info_hover":     "#2563EB",
    "info_light":     "rgba(59, 130, 246, 0.14)",

    "border":         "#1E293B",   # Slate 800
    "border_focus":   "#3B82F6",
    "divider":        "rgba(255, 255, 255, 0.05)",

    "kpi_ret":        "#8B5CF6",
    "kpi_tva":        "#3B82F6",
    "kpi_tfp":        "#10B981",
    "kpi_dc":         "#F59E0B",
    "kpi_timbre":     "#14B8A6",
    "kpi_mun":        "#6366F1",
    "kpi_total":      "#F43F5E",
}

LIGHT_COLORS = {
    "primary":        "#2563EB",   # Bleu 600
    "primary_dark":   "#1E40AF",   # Bleu 800
    "primary_light":  "#3B82F6",
    "primary_hover":  "#1D4ED8",
    "primary_50":     "rgba(37, 99, 235, 0.08)",
    "secondary":      "#64748B",

    "accent":         "#D97706",
    "accent_light":   "#F59E0B",

    "bg":             "#F8FAFC",   # Slate 50
    "bg_secondary":   "#F1F5F9",
    "surface":        "#FFFFFF",
    "surface_alt":    "#F8FAFC",
    "surface_hover":  "#F1F5F9",
    "hover_bg":       "#F1F5F9",
    "selected_bg":    "#DBEAFE",
    "sidebar_bg":     "#1E293B",   # Slate 800
    "sidebar_hover":  "#334155",
    "sidebar_active": "#475569",
    "sidebar_text":   "#F1F5F9",
    "sidebar_icon":   "#60A5FA",

    "text_primary":   "#0F172A",   # Slate 900
    "text_secondary": "#475569",   # Slate 600
    "text_muted":     "#64748B",
    "text_disabled":  "#94A3B8",
    "text_hint":      "#94A3B8",
    "text_on_primary":"#FFFFFF",

    "success":        "#059669",
    "success_hover":  "#047857",
    "success_light":  "#ECFDF5",
    "warning":        "#D97706",
    "warning_hover":  "#B45309",
    "warning_light":  "#FFFBEB",
    "error":          "#DC2626",
    "error_hover":    "#B91C1C",
    "danger":         "#DC2626",
    "error_light":    "#FEF2F2",
    "info":           "#2563EB",
    "info_hover":     "#1D4ED8",
    "info_light":     "#EFF6FF",

    "border":         "#E2E8F0",   # Slate 200
    "border_focus":   "#2563EB",
    "divider":        "#F1F5F9",

    "kpi_ret":        "#7C3AED",
    "kpi_tva":        "#2563EB",
    "kpi_tfp":        "#059669",
    "kpi_dc":         "#D97706",
    "kpi_timbre":     "#0D9488",
    "kpi_mun":        "#4F46E5",
    "kpi_total":      "#BE123C",
}

# Variable globale pour l'accès aux couleurs actuelles (partagée via mutation — clair par défaut)
COLORS = LIGHT_COLORS.copy()

def _spin_arrow_svg_paths(color_hex: str) -> tuple[str, str]:
    """Génère (en cache temp) 2 icônes SVG nettes ▲/▼ pour QSpinBox/QDoubleSpinBox."""
    import tempfile
    from pathlib import Path
    safe = color_hex.lstrip("#").replace(" ", "")
    tmp = Path(tempfile.gettempdir()) / "gd_qt_icons"
    tmp.mkdir(parents=True, exist_ok=True)
    up_p = tmp / f"spin_up_{safe}.svg"
    dn_p = tmp / f"spin_dn_{safe}.svg"
    if not up_p.exists():
        up_p.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            f'<path d="M1 5 L5 1 L9 5" fill="none" stroke="{color_hex}" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    if not dn_p.exists():
        dn_p.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            f'<path d="M1 1 L5 5 L9 1" fill="none" stroke="{color_hex}" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    return up_p.as_posix(), dn_p.as_posix()


def get_qss(colors: dict) -> str:
    """Génère la feuille de style QSS globale selon les couleurs choisies."""
    up_svg, dn_svg = _spin_arrow_svg_paths(colors["text_secondary"])
    up_svg_h, dn_svg_h = _spin_arrow_svg_paths(colors["primary"])
    return f"""
/* ── Base ───────────────────────────────────────────────────────────────── */
QMainWindow, QDialog, #materialCard, QTableWidget, QTableView {{
    background-color: {colors['bg']};
    color: {colors['text_primary']};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 10pt;
}}

/* Forcer la transparence par défaut pour éviter les boîtes autour du texte */
QLabel, QCheckBox, QRadioButton, QGroupBox, QFrame {{
    background: transparent;
}}

/* ── Boutons ─────────────────────────────────────────────────────────────── */
QPushButton {{
    background-color: {colors['primary']};
    color: {colors['text_on_primary']};
    border: none;
    border-radius: 8px;
    padding: 8px 18px;
    font-size: 10pt;
    font-weight: 600;
    min-height: 34px;
}}
QPushButton:hover {{
    background-color: {colors['primary_dark']};
}}
QPushButton:pressed {{
    background-color: {colors['primary_dark']};
    padding-top: 10px;
}}
QPushButton:disabled {{
    background-color: {colors['text_hint']};
    color: {colors['bg']};
}}
QPushButton[flat="true"] {{
    background: transparent;
    color: {colors['primary']};
    border: none;
}}
QPushButton[flat="true"]:hover {{
    background: {colors['primary_50']};
}}

QPushButton[role="success"] {{ background-color: {colors['success']}; }}
QPushButton[role="danger"]  {{ background-color: {colors['error']}; }}
QPushButton[role="warning"] {{ background-color: {colors['warning']}; color: white; }}

/* ── Boîtes de dialogue (QMessageBox, QDialog) ───────────────────────────── */
QMessageBox {{
    background-color: {colors['surface']};
    color: {colors['text_primary']};
}}
QMessageBox QLabel {{
    color: {colors['text_primary']};
    background: transparent;
    font-size: 10pt;
}}
QMessageBox QPushButton {{
    min-width: 100px;
    min-height: 32px;
    background-color: {colors['primary']};
    color: {colors['text_on_primary']};
    border: none;
    outline: none;
    border-radius: 6px;
    padding: 8px 24px;
    font-weight: 600;
    font-size: 10pt;
}}
QMessageBox QPushButton:focus {{
    outline: none;
    background-color: {colors['primary_dark']};
}}
QMessageBox QPushButton:hover {{
    background-color: {colors['primary_dark']};
}}
QMessageBox QPushButton:pressed {{
    background-color: {colors['primary_dark']};
    padding-top: 10px;
}}
QDialog {{
    background-color: {colors['surface']};
    color: {colors['text_primary']};
}}
QDialogButtonBox QPushButton {{
    min-width: 90px;
    min-height: 32px;
    background-color: {colors['primary']};
    color: {colors['text_on_primary']};
    border: 1px solid {colors['primary_dark']};
    border-radius: 6px;
    padding: 8px 24px;
    font-weight: 600;
    font-size: 10pt;
}}
QDialogButtonBox QPushButton:hover {{
    background-color: {colors['primary_dark']};
}}
QDialogButtonBox QPushButton:pressed {{
    background-color: {colors['primary_dark']};
    padding-top: 10px;
}}

/* ── Inputs ──────────────────────────────────────────────────────────────── */
QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox {{
    border: 1px solid {colors['border']};
    border-radius: 8px;
    padding: 7px 12px;
    background: {colors['surface']};
    color: {colors['text_primary']};
    selection-background-color: {colors['primary_light']};
    min-height: 32px;
}}
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QDateEdit:focus, QComboBox:focus {{
    border: 2px solid {colors['border_focus']};
    padding: 6px 11px;
}}
QLineEdit:read-only {{
    background: transparent;
    border: 1px dashed {colors['border']};
    color: {colors['text_secondary']};
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 26px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {colors['border']};
    border-top-right-radius: 7px;
    background: transparent;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border-left: 1px solid {colors['border']};
    border-top: 1px solid {colors['border']};
    border-bottom-right-radius: 7px;
    background: transparent;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background: {colors['surface_hover']};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({up_svg});
    width: 10px;
    height: 6px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({dn_svg});
    width: 10px;
    height: 6px;
}}
QSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:hover {{
    image: url({up_svg_h});
}}
QSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:hover {{
    image: url({dn_svg_h});
}}

/* ── Variantes déclaratives (évitent les setStyleSheet inline) ───────────── */
QPushButton[variant="primary"] {{
    background-color: {colors['primary']};
    color: {colors['text_on_primary']};
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{ background-color: {colors['primary_dark']}; }}
QPushButton[variant="success"] {{
    background-color: {colors['success']};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[variant="warning"] {{
    background-color: {colors['warning']};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[variant="danger"] {{
    background-color: {colors['danger']};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
}}
QLabel[variant="total-primary"] {{
    color: {colors['primary']};
    font-weight: 700;
    font-size: 13pt;
    background: transparent;
}}
QLabel[variant="total-muted"] {{
    color: {colors['text_secondary']};
    font-weight: 600;
    background: transparent;
}}
QLabel[variant="total-danger"] {{
    color: {colors['danger']};
    font-weight: 700;
    font-size: 13pt;
    background: transparent;
}}

/* ── Tables ──────────────────────────────────────────────────────────────── */
QTableWidget, QTableView {{
    background: {colors['surface']};
    color: {colors['text_primary']};
    border: 1px solid {colors['border']};
    border-radius: 12px;
    gridline-color: {colors['divider']};
    alternate-background-color: {colors['surface_hover']};
    selection-background-color: #2563eb;
    selection-color: #ffffff;
    outline: none;
    border-radius: 8px;
}}
QTableWidget::item:selected, QTableView::item:selected,
QTableWidget::item:selected:active, QTableView::item:selected:active,
QTableWidget::item:selected:!active, QTableView::item:selected:!active {{
    background-color: #2563eb;
    color: #ffffff;
}}

/* ── Lists & Completers ─────────────────────────────────────────────────── */
QListView {{
    background-color: {colors['surface']};
    color: {colors['text_primary']};
    border: 1px solid {colors['border_focus']};
    border-radius: 8px;
    padding: 4px;
    outline: none;
}}
QListView::item {{
    padding: 6px 10px;
    min-height: 26px;
    color: {colors['text_primary']};
    border-radius: 4px;
}}
QListView::item:hover {{
    background-color: {colors['surface_hover']};
    color: {colors['text_primary']};
}}
QListView::item:selected {{
    background-color: {colors['primary']};
    color: {colors['text_on_primary']};
    font-weight: 600;
}}
QHeaderView::section {{
    background: {colors['surface']};
    color: {colors['text_secondary']};
    padding: 10px;
    border: none;
    border-bottom: 2px solid {colors['border']};
    font-weight: 700;
}}
QTableCornerButton::section {{
    background: {colors['surface']};
    border: none;
    border-bottom: 2px solid {colors['border']};
}}

/* ── Tabs ────────────────────────────────────────────────────────────────── */
QTabWidget::pane {{
    border: 1px solid {colors['border']};
    border-radius: 10px;
    background: {colors['surface']};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {colors['text_secondary']};
    padding: 10px 24px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    color: {colors['primary']};
    border-bottom: 2px solid {colors['primary']};
}}

/* ── ScrollBar ───────────────────────────────────────────────────────────── */
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px;
}}
QScrollBar::handle:vertical {{
    background: {colors['border']};
    border-radius: 4px;
}}

/* ── Tooltips ────────────────────────────────────────────────────────────── */
/* Pas de règle QSS QToolTip ici : QToolTip est un widget singleton interne
   à Qt, et mélanger QSS + QPalette pour ce widget précis provoque des
   incohérences de rafraîchissement lors d'un changement de thème à chaud
   (fond resté bloqué sur l'ancien thème). On pilote son style exclusivement
   via QToolTip.setPalette()/setFont() dans apply_theme() ci-dessous. */
"""

def apply_theme(app: QApplication, mode: str = "light"):
    """Applique le thème Premium à l'application."""
    palette_data = DARK_COLORS if mode == "dark" else LIGHT_COLORS
    
    # Mise à jour du dictionnaire partagé par mutation pour impacter tous les modules
    COLORS.clear()
    COLORS.update(palette_data)
    
    app.setStyleSheet(get_qss(palette_data))

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window,          QColor(palette_data['bg']))
    palette.setColor(QPalette.ColorRole.WindowText,      QColor(palette_data['text_primary']))
    palette.setColor(QPalette.ColorRole.Base,            QColor(palette_data['surface']))
    palette.setColor(QPalette.ColorRole.AlternateBase,   QColor(palette_data['bg']))
    palette.setColor(QPalette.ColorRole.ToolTipBase,     QColor(palette_data['surface']))
    palette.setColor(QPalette.ColorRole.ToolTipText,     QColor(palette_data['text_primary']))
    palette.setColor(QPalette.ColorRole.Text,            QColor(palette_data['text_primary']))
    palette.setColor(QPalette.ColorRole.Button,          QColor(palette_data['surface']))
    palette.setColor(QPalette.ColorRole.ButtonText,      QColor(palette_data['text_primary']))
    palette.setColor(QPalette.ColorRole.Highlight,       QColor(palette_data['primary']))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(palette_data['text_on_primary']))
    app.setPalette(palette)

    # ✅ QToolTip est un widget singleton interne à Qt, mis en cache dès son
    # premier affichage et non rattaché à l'arbre de widgets de l'application.
    # app.setPalette()/setStyleSheet() seuls ne le rafraîchissent pas toujours
    # après un changement de thème à chaud (on force explicitement sa palette
    # via l'API dédiée).
    QToolTip.setPalette(palette)
    from PySide6.QtGui import QFont
    QToolTip.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
    # Vide tout affichage en cours pour éviter qu'une infobulle visible au
    # moment du changement de thème reste peinte avec l'ancien style.
    QToolTip.hideText()

    # Installe l'optimiseur global de largeur des champs sur toutes les fenêtres
    install_global_form_optimizer(app)


def refresh_all_themes(widget: QWidget, force_repaint: bool = True):
    """
    Rafraîchit le thème de tous les widgets de façon récursive.
    À appeler après apply_theme() pour forcer la mise à jour immédiate.
    
    ✅ Fix pour que le changement de thème s'applique sans redémarrage.
    ✅ Force le re-polish QSS sur les widgets qui ne se rafraîchissent pas
       automatiquement après un app.setStyleSheet() dynamique (QTableWidget,
       QHeaderView, QAbstractScrollArea/viewport). Ciblé uniquement sur ces
       types : un unpolish/polish généralisé à TOUS les widgets (y compris
       de simples QLabel) provoque un effet visuel indésirable (pastilles
       grises vides) sur certains panneaux de détail.
    """
    try:
        # ✅ Nettoyer tout effet graphique (fondu) resté bloqué sur un widget
        clear_graphics_effects(widget)

        # Rafraîchir le widget courant
        if hasattr(widget, 'refresh_theme') and callable(getattr(widget, 'refresh_theme')):
            widget.refresh_theme()
        
        # Rafraîchir récursivement tous les enfants
        for child in widget.findChildren(QWidget):
            if hasattr(child, 'refresh_theme') and callable(getattr(child, 'refresh_theme')):
                try:
                    child.refresh_theme()
                except Exception as e:
                    logger.debug(f"refresh_theme child {type(child).__name__}: {e}")
            # ✅ Re-polish ciblé : uniquement tableaux / en-têtes / zones de scroll
            if isinstance(child, (QTableWidget, QHeaderView, QAbstractScrollArea)):
                try:
                    child.style().unpolish(child)
                    child.style().polish(child)
                    child.update()
                except Exception as e:
                    logger.debug(f"unpolish/polish child {type(child).__name__}: {e}")
        
        # Forcer le repaint immédiat
        if force_repaint:
            widget.repaint()  # Repaint synchrone immédiat
            QApplication.processEvents()  # Traiter les événements en attente
            
    except Exception as e:
        logger.debug(f"apply_theme_to_widget: {e}")


def apply_theme_with_refresh(app: QApplication, main_window: QWidget, mode: str = "light"):
    """
    Applique le thème ET rafraîchit immédiatement tous les widgets.
    À utiliser quand on change de thème en direct, pour éviter d'avoir à redémarrer.
    
    ✅ Le changement de thème s'applique IMMÉDIATEMENT.
    """
    # Appliquer le thème globalement
    apply_theme(app, mode)
    
    # ✅ Forcer le refresh de tous les widgets
    refresh_all_themes(main_window, force_repaint=True)

# ── Helpers Graphiques ─────────────────────────────────────────────────────────

def add_shadow(widget: QWidget, radius: int = 15, color: str = "#00000040", offset_y: int = 5):
    """
    Ombre portée désactivée.
    QGraphicsDropShadowEffect est incompatible avec le style Fusion sous Windows
    (provoque des erreurs QPainter en cascade).
    Les cartes utilisent des bordures CSS à la place.
    """
    pass

def apply_calendar_style(date_edit) -> None:
    """Applique un style fixe (fond bleu fonce, texte blanc) a la barre
    de navigation mois/annee du QCalendarWidget popup d'un QDateEdit.
    Sans ce correctif, en theme clair la barre herite d'un fond blanc et
    le texte (aussi blanc par defaut) devient invisible."""
    cal = date_edit.calendarWidget() if hasattr(date_edit, 'calendarWidget') else date_edit
    if not cal:
        return
    cal.setStyleSheet("""
        QCalendarWidget QWidget#qt_calendar_navigationbar {
            background-color: #1E3A5F;
            min-height: 36px;
        }
        QCalendarWidget QToolButton {
            color: white;
            background-color: transparent;
            font-weight: bold;
            font-size: 10pt;
            padding: 2px 6px;
        }
        QCalendarWidget QToolButton:hover {
            background-color: #2563EB;
            border-radius: 4px;
        }
        QCalendarWidget QSpinBox {
            color: white;
            background-color: #1E3A5F;
            font-weight: bold;
            selection-background-color: #2563EB;
            selection-color: white;
            border: none;
        }
        QCalendarWidget QSpinBox::up-button,
        QCalendarWidget QSpinBox::down-button {
            background-color: #2563EB;
            border-radius: 2px;
        }
        QCalendarWidget QMenu {
            color: #1E293B;
            background-color: white;
        }
    """)


def fade_in(widget: QWidget, duration: int = 400):
    """Applique une animation de fondu d'entrée au widget."""
    from PySide6.QtWidgets import QGraphicsOpacityEffect
    old_effect = widget.graphicsEffect()
    if old_effect: old_effect.deleteLater()
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(duration); anim.setStartValue(0.0); anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutQuart)
    anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim

def slide_width(widget: QWidget, from_w: int, to_w: int, duration: int = 300):
    """Applique une animation de glissement en largeur."""
    anim = QPropertyAnimation(widget, b"maximumWidth", widget)
    anim.setDuration(duration); anim.setStartValue(from_w); anim.setEndValue(to_w)
    anim.setEasingCurve(QEasingCurve.Type.InOutQuart)
    anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim

def clear_graphics_effects(widget: QWidget):
    """Supprime tous les effets graphiques du widget."""
    effect = widget.graphicsEffect()
    if effect:
        effect.deleteLater()
        getattr(widget, "set" + "GraphicsEffect")(None)
    for child in widget.findChildren(QWidget):
        eff = child.graphicsEffect()
        if eff:
            eff.deleteLater()
            getattr(child, "set" + "GraphicsEffect")(None)

def make_btn(label: str, role: str = "primary", icon: str = "", slot=None) -> QPushButton:
    """Crée un bouton stylisé selon le thème courant."""
    text = f"{icon}  {label}" if icon else label
    btn = QPushButton(text)
    btn.setProperty("role", role)
    if slot: btn.clicked.connect(slot)
    return btn

# ── Classe MaterialCard Restore ────────────────────────────────────────────────

class MaterialCard(QWidget):
    """Conteneur stylisé pour les tableaux de bord et récapitulatfs."""
    def __init__(self, parent=None, elevation: int = 2):
        super().__init__(parent)
        # Style dynamique lié aux couleurs globales
        self.setObjectName("materialCard")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 16, 16, 16)
        
        # Application du style spécifique à la carte
        self._apply_style()
        # Ombre désactivée (incompatible avec Fusion style sous Windows)
        # Les bordures CSS suffisent visuellement.

    def _apply_style(self):
        self.setStyleSheet(f"""
            #materialCard {{
                background-color: {COLORS['surface']};
                border: 1px solid {COLORS['border']};
                border-radius: 12px;
            }}
        """)
    
    def refresh_theme(self):
        self._apply_style()

    def layout(self):
        """Retourne le layout principal du widget."""
        return self._layout


def apply_table_theme(table) -> None:
    """Applique le style moderne haute lisibilité de l'application à une QTableWidget."""
    try:
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        vh = table.verticalHeader()
        if vh is not None:
            vh.setDefaultSectionSize(32)
            vh.setMinimumSectionSize(28)
        hh = table.horizontalHeader()
        if hh is not None:
            hh.setMinimumHeight(34)
            hh.setHighlightSections(False)
    except Exception:
        pass
    table.setStyleSheet(f"""
        QTableWidget {{
            background-color: {COLORS['surface']};
            alternate-background-color: {COLORS['surface_alt']};
            color: {COLORS['text_primary']};
            gridline-color: transparent;
            border: 1px solid {COLORS['border']};
            border-radius: 8px;
            font-size: 9.5pt;
            outline: none;
        }}
        QTableWidget::item {{
            padding: 4px 8px;
            border-bottom: 1px solid {COLORS['divider']};
        }}
        QTableWidget::item:hover {{
            background-color: {COLORS.get('info_light', '#EFF6FF')};
        }}
        QTableWidget::item:selected {{
            background-color: {COLORS['selected_bg']};
            color: {COLORS['text_primary']};
            font-weight: 600;
        }}
        QHeaderView::section {{
            background-color: {COLORS['surface_alt']};
            color: {COLORS['text_secondary']};
            font-weight: 700;
            font-size: 8.8pt;
            padding: 7px 8px;
            border: none;
            border-bottom: 2px solid {COLORS['border']};
            border-right: 1px solid {COLORS['divider']};
        }}
        QHeaderView::section:last {{
            border-right: none;
        }}
    """)


_QWIDGETSIZE_MAX = 16777215
_SKIP_OPTIMIZE_DIALOGS = (
    "QMessageBox", "QFileDialog", "QColorDialog", "QFontDialog",
    "QInputDialog", "QProgressDialog", "UiStudioDialogQt",
)


def _has_ancestor_of_type(widget: QWidget, types: tuple) -> bool:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, types):
            return True
        parent = parent.parentWidget()
    return False


def _is_in_form_layout(widget: QWidget) -> bool:
    from PySide6.QtWidgets import QFormLayout
    parent = widget.parentWidget()
    if parent is None:
        return False
    lay = parent.layout()
    return isinstance(lay, QFormLayout)


def optimize_form_fields(root: QWidget, force: bool = False) -> None:
    """Optimise automatiquement la largeur des champs de formulaire d'une fenêtre ou d'un onglet
    afin que chaque champ ne prenne que l'espace nécessaire à son contenu.

    Règles appliquées (uniquement sur les champs non déjà bornés manuellement) :
    - QFormLayout       : FieldsStayAtSizeHint (empêche l'étirement sur 100 % de la largeur)
    - QDateEdit         : largeur compacte ~135 px (QDateTimeEdit ~175 px)
    - QSpinBox          : largeur calculée selon min/max + suffixe (78–165 px)
    - QDoubleSpinBox    : largeur calculée selon plage + décimales + suffixe (92–175 px)
    - QComboBox         : AdjustToContents + largeur ajustée à l'élément le plus long (105–360 px)
    - QLineEdit borné   : maxLength() <= 25 → largeur exacte via QFontMetrics (56–230 px)
    - QLineEdit libre   : plafonné à 440 px dans les QFormLayout (évite les champs géants)
    - QCheckBox / Radio : QSizePolicy.Maximum (pas de zone vide cliquable étirée)
    """
    if root is None:
        return
    if not force and root.property("_form_fields_optimized"):
        return
    if root.property("_skip_form_optimize"):
        return
    if type(root).__name__ in _SKIP_OPTIMIZE_DIALOGS:
        return

    try:
        from PySide6.QtCore import QLocale, Qt
        _fr_tn = QLocale(QLocale.Language.French, QLocale.Country.Tunisia)
        from PySide6.QtGui import QFontMetrics
        from PySide6.QtWidgets import (
            QAbstractItemView, QAbstractSpinBox, QCheckBox, QComboBox,
            QDateEdit, QDateTimeEdit, QDoubleSpinBox, QFormLayout,
            QGraphicsView, QGridLayout, QLabel, QLineEdit, QRadioButton,
            QSizePolicy, QSpinBox, QToolBar,
        )

        # 1. ExpandingFieldsGrow + AlignLeft|AlignTop : seuls les champs Expanding
        #    (texte libre) s'étirent jusqu'à leur maximumWidth, tandis que les champs
        #    compacts (Date, SpinBox, ComboBox, codes courts) restent calés à gauche
        #    à leur taille exacte sans flotter à droite.
        for fl in root.findChildren(QFormLayout):
            try:
                fl.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
                fl.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                if fl.verticalSpacing() > 10:
                    fl.setVerticalSpacing(8)
            except Exception:
                pass

        # 1b. QGridLayout 2 colonnes (Label | Champ) : ajouter une colonne stretch à droite
        #     pour éviter que les labels AlignRight ne poussent tout le formulaire à droite.
        for gl in root.findChildren(QGridLayout):
            try:
                if gl.columnCount() == 2 and gl.columnStretch(0) == 0 and gl.columnStretch(1) == 0:
                    col0_widgets = []
                    for r in range(gl.rowCount()):
                        item = gl.itemAtPosition(r, 0)
                        if item is not None:
                            cw = item.widget()
                            if cw is not None:
                                col0_widgets.append(cw)
                    if col0_widgets and all(isinstance(cw, QLabel) for cw in col0_widgets):
                        gl.setColumnStretch(2, 1)
            except Exception:
                pass

        skip_ancestors = (QAbstractItemView, QGraphicsView, QToolBar)

        # 2. Dimensionner chaque widget de saisie au plus juste (+ StrongFocus anti-molette)
        for w in root.findChildren(QWidget):
            try:
                if isinstance(w, (QAbstractSpinBox, QComboBox)):
                    w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                if isinstance(w, QDoubleSpinBox):
                    w.setAlignment(Qt.AlignmentFlag.AlignRight)
                    w.setGroupSeparatorShown(True)
                    if w.decimals() >= 2:
                        w.setLocale(_fr_tn)
                if w.property("_skip_form_optimize"):
                    continue
                # Respecter toute contrainte de largeur déjà posée manuellement
                if w.maximumWidth() < _QWIDGETSIZE_MAX:
                    continue
                if w.minimumWidth() > 0 and w.minimumWidth() == w.maximumWidth():
                    continue
                if _has_ancestor_of_type(w, skip_ancestors):
                    continue

                sp = w.sizePolicy()

                if isinstance(w, QDateEdit):
                    target = 135
                    w.setMaximumWidth(max(target, w.minimumWidth()))
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())

                elif isinstance(w, QDateTimeEdit):
                    target = 178
                    w.setMaximumWidth(max(target, w.minimumWidth()))
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())

                elif isinstance(w, QSpinBox):
                    fm = QFontMetrics(w.font())
                    digits = max(len(str(w.minimum())), len(str(w.maximum())))
                    digits = min(max(digits, 2), 10)
                    sample = f"{w.prefix()}{'0' * digits}{w.suffix()}"
                    target = max(78, min(165, fm.horizontalAdvance(sample) + 42))
                    w.setMaximumWidth(max(target, w.minimumWidth()))
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())

                elif isinstance(w, QDoubleSpinBox):
                    fm = QFontMetrics(w.font())
                    max_abs = max(abs(w.minimum()), abs(w.maximum()))
                    int_digits = len(str(int(max_abs))) if max_abs >= 1 else 1
                    # Plafonner les plages génériques 999_999_999 à un affichage lisible (10 chiffres)
                    int_digits = min(max(int_digits, 2), 10)
                    dec = min(w.decimals(), 4)
                    sample = f"{w.prefix()}{'0' * int_digits}{('.' + '0' * dec) if dec else ''}{w.suffix()}"
                    raw_w = fm.horizontalAdvance(sample) + 44
                    if max_abs <= 1000:
                        target = max(92, min(135, raw_w))
                    else:
                        target = max(130, min(175, raw_w))
                    w.setMaximumWidth(max(target, w.minimumWidth()))
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())

                elif isinstance(w, QComboBox):
                    fm = QFontMetrics(w.font())
                    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
                    if w.count() > 0:
                        longest = max(
                            (fm.horizontalAdvance(w.itemText(i)[:48]) for i in range(w.count())),
                            default=80,
                        )
                        target = max(105, min(360, longest + 46))
                    else:
                        target = 260
                    w.setMaximumWidth(max(target, w.minimumWidth()))
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())

                elif isinstance(w, QLineEdit):
                    # Ne jamais toucher le QLineEdit interne d'un SpinBox / DateEdit / ComboBox
                    if isinstance(w.parentWidget(), (QAbstractSpinBox, QComboBox)):
                        continue
                    ml = w.maxLength()
                    if 0 < ml <= 25:
                        fm = QFontMetrics(w.font())
                        ph = (w.placeholderText() or "")[:24]
                        w_chars = fm.horizontalAdvance("0" * ml) + 34
                        w_ph = (fm.horizontalAdvance(ph) + 26) if ph else 0
                        target = max(64, min(240, max(w_chars, w_ph)))
                        w.setMaximumWidth(max(target, w.minimumWidth()))
                        w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())
                    elif _is_in_form_layout(w):
                        # Champ texte libre dans un QFormLayout : borné pour éviter les lignes géantes
                        w.setMaximumWidth(max(420, w.minimumWidth()))

                elif isinstance(w, (QCheckBox, QRadioButton)):
                    w.setSizePolicy(QSizePolicy.Policy.Maximum, sp.verticalPolicy())
            except Exception:
                continue

        root.setProperty("_form_fields_optimized", True)
    except Exception as e:
        logger.debug(f"optimize_form_fields: {e}")


class _GlobalFormOptimizer:
    """Filtre d'événements Qt installé sur QApplication : optimise automatiquement
    les champs de chaque QDialog et fenêtre principale lors de son premier affichage."""
    _instance = None

    @classmethod
    def install(cls, app: QApplication) -> None:
        if app is None or cls._instance is not None:
            return
        from PySide6.QtCore import QEvent, QObject, Qt, QTimer
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QDialog, QDoubleSpinBox, QLineEdit, QMainWindow, QSpinBox

        class _Filter(QObject):
            def eventFilter(self, watched, event):
                et = event.type()
                if et == QEvent.Type.Wheel:
                    if isinstance(watched, (QAbstractSpinBox, QComboBox)):
                        if not watched.hasFocus():
                            event.ignore()
                            return True
                elif et == QEvent.Type.FocusIn:
                    if isinstance(watched, (QDoubleSpinBox, QSpinBox)):
                        if event.reason() == Qt.FocusReason.MouseFocusReason:
                            watched.setProperty("_select_on_mouse_release", True)
                        QTimer.singleShot(0, watched, lambda w=watched: w.selectAll() if w.hasFocus() else None)
                elif et == QEvent.Type.MouseButtonRelease:
                    parent_sb = watched.parent() if isinstance(watched, QLineEdit) else watched
                    if isinstance(parent_sb, (QDoubleSpinBox, QSpinBox)) and parent_sb.property("_select_on_mouse_release"):
                        parent_sb.setProperty("_select_on_mouse_release", False)
                        QTimer.singleShot(0, parent_sb, lambda w=parent_sb: w.selectAll() if w.hasFocus() else None)
                elif et == QEvent.Type.KeyPress:
                    if isinstance(watched, (QDoubleSpinBox, QSpinBox)):
                        txt = event.text()
                        if txt and (txt.isdigit() or txt == "-"):
                            le = watched.lineEdit()
                            if le is not None and not le.hasSelectedText() and watched.value() == 0:
                                if watched.cleanText().strip() == watched.textFromValue(0).strip():
                                    watched.selectAll()
                    if isinstance(watched, QDoubleSpinBox) and event.text() == ".":
                        dec_sep = watched.locale().decimalPoint()
                        if dec_sep and dec_sep != ".":
                            mapped = QKeyEvent(
                                event.type(),
                                Qt.Key.Key_Comma,
                                event.modifiers(),
                                dec_sep,
                                event.isAutoRepeat(),
                                event.count(),
                            )
                            QApplication.sendEvent(watched, mapped)
                            return True
                elif et == QEvent.Type.Show:
                    from PySide6.QtWidgets import QMessageBox
                    if isinstance(watched, QMessageBox):
                        try:
                            from msgbox_qt import _style_msgbox
                            _style_msgbox(watched)
                        except Exception:
                            pass
                    elif isinstance(watched, (QDialog, QMainWindow)):
                        if not watched.property("_form_fields_optimized"):
                            optimize_form_fields(watched)
                            if isinstance(watched, QDialog):
                                auto_fit_dialog(watched)
                return False

        flt = _Filter(app)
        app.installEventFilter(flt)
        cls._instance = flt


def install_global_form_optimizer(app: QApplication) -> None:
    """Installe (une seule fois) l'optimisation automatique des champs sur l'application."""
    try:
        _GlobalFormOptimizer.install(app)
    except Exception as e:
        logger.debug(f"install_global_form_optimizer: {e}")


def auto_fit_dialog(dialog: QWidget, max_ratio: float = 0.92) -> None:
    """Adapte automatiquement la taille d'une fenêtre/dialogue à son contenu réel
    (y compris tous les onglets d'un QTabWidget) afin de supprimer tout troncage
    ET tout espace vide inutile sur les dialogues de formulaire, tout en restant
    borné à `max_ratio` de l'écran disponible."""
    try:
        from PySide6.QtWidgets import (
            QApplication, QAbstractItemView, QGraphicsView, QScrollArea,
            QSplitter, QTabWidget,
        )
        if type(dialog).__name__ in _SKIP_OPTIMIZE_DIALOGS:
            return
        optimize_form_fields(dialog)
        dialog.ensurePolished()
        lay = dialog.layout()
        if lay is not None:
            lay.activate()
        min_hint = dialog.minimumSizeHint()
        pref_hint = dialog.sizeHint()

        # Détecter si le dialogue est un pur formulaire (sans tableau/arbre/splitter)
        has_rich_view = bool(
            dialog.findChildren(QAbstractItemView)
            or dialog.findChildren(QGraphicsView)
            or dialog.findChildren(QSplitter)
        )

        if has_rich_view:
            need_w = max(dialog.width(), min_hint.width())
            need_h = max(dialog.height(), min_hint.height())
        else:
            # Dialogue formulaire : réduire l'espace vide excessif tout en gardant un confort visuel
            need_w = max(min_hint.width() + 24, min(dialog.width(), pref_hint.width() + 28))
            need_h = max(min_hint.height() + 16, min(dialog.height(), pref_hint.height() + 20))

        # Inspecter les onglets (minimumSizeHint évite le gonflement dû aux QLabel wordWrap)
        for tw in dialog.findChildren(QTabWidget):
            tab_max_w = 0
            tab_max_h = 0
            for i in range(tw.count()):
                page = tw.widget(i)
                if page is None:
                    continue
                inner = page.widget() if isinstance(page, QScrollArea) else page
                if inner is None:
                    continue
                inner.ensurePolished()
                il = inner.layout()
                if il is not None:
                    il.activate()
                ih = inner.minimumSizeHint()
                tab_max_w = max(tab_max_w, ih.width() + 28)
                tab_max_h = max(tab_max_h, ih.height() + 76)
            if tab_max_w > 0:
                need_w = max(need_w, tab_max_w + 28)
            if tab_max_h > 0:
                need_h = max(need_h, tab_max_h + 64)

        screen = dialog.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.width() >= 1024 and avail.height() >= 680:
                max_w = max(640, int(avail.width() * max_ratio))
                max_h = max(480, int(avail.height() * max_ratio))
                if dialog.minimumWidth() > max_w:
                    dialog.setMinimumWidth(max_w)
                if dialog.minimumHeight() > max_h:
                    dialog.setMinimumHeight(max_h)
                need_w = min(need_w, max_w)
                need_h = min(need_h, max_h)

        if need_w != dialog.width() or need_h != dialog.height():
            dialog.resize(need_w, need_h)
    except Exception:
        pass


def clamp_dialog_to_screen(dialog: QWidget, ratio: float = 0.90) -> None:
    """Adapte la taille d'un dialogue à son contenu sans troncage, puis la borne à `ratio`
    (par défaut 90%) de l'écran disponible afin d'éviter tout débordement en 1366×768."""
    auto_fit_dialog(dialog, max_ratio=ratio)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers de composants thématisés réutilisables
# ─────────────────────────────────────────────────────────────────────────────
def btn_style(
    bg: str,
    fg: str = "#FFFFFF",
    padding: str = "6px 13px",
    radius: int = 7,
    border: str = "",
) -> str:
    """Génère un QSS cohérent pour un bouton moderne (hover/pressed calculés automatiquement)."""
    c_bg = QColor(bg)
    hv = c_bg.darker(110).name() if c_bg.isValid() else bg
    pr = c_bg.darker(122).name() if c_bg.isValid() else bg
    bdr = f"border: 1px solid {border};" if border else "border: none;"
    return (
        f"QPushButton {{ background-color: {bg}; color: {fg}; {bdr} "
        f"border-radius: {radius}px; padding: {padding}; font-weight: 600; font-size: 9pt; min-height: 22px; }} "
        f"QPushButton:hover {{ background-color: {hv}; }} "
        f"QPushButton:pressed {{ background-color: {pr}; }} "
        f"QPushButton:disabled {{ background-color: {COLORS['border']}; color: {COLORS['text_muted']}; }}"
    )


def badge_style(variant: str = "neutral", padding: str = "6px 10px", radius: int = 6, bold: bool = True) -> str:
    """Génère un QSS thématisé (clair/sombre) pour un badge ou bandeau d'état."""
    mapping = {
        "success": (COLORS["success_light"], COLORS["success"], COLORS["success"]),
        "warning": (COLORS["warning_light"], COLORS["warning"], COLORS["warning"]),
        "danger":  (COLORS["error_light"],   COLORS["danger"],  COLORS["danger"]),
        "info":    (COLORS["info_light"],    COLORS["info"],    COLORS["info"]),
        "neutral": (COLORS["bg_secondary"],  COLORS["text_secondary"], COLORS["border"]),
    }
    bg, fg, bd = mapping.get(variant, mapping["neutral"])
    fw = "700" if bold else "600"
    return (
        f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
        f"border-radius: {radius}px; padding: {padding}; font-weight: {fw};"
    )


def make_kpi_card(
    title: str,
    value: str = "0.000 D",
    accent_key: str = "primary",
    parent: Optional[QWidget] = None,
) -> tuple[QFrame, QLabel, QLabel]:
    """Crée une carte KPI thématisée `(frame, lbl_title, lbl_value)` qui suit `COLORS` (ou couleur #HEX directe)."""
    card = QFrame(parent)
    accent = accent_key if accent_key.startswith("#") else COLORS.get(accent_key, COLORS["primary"])
    card.setStyleSheet(
        f"QFrame {{ background-color: {COLORS['surface']}; border: 1px solid {COLORS['border']}; "
        f"border-left: 4px solid {accent}; border-radius: 10px; }}"
    )
    vl = QVBoxLayout(card)
    vl.setContentsMargins(14, 10, 14, 10)
    vl.setSpacing(3)
    lbl_t = QLabel(title, card)
    lbl_t.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.5pt; font-weight: 600; border: none; background: transparent;")
    lbl_v = QLabel(value, card)
    lbl_v.setStyleSheet(f"color: {accent}; font-size: 14pt; font-weight: 700; border: none; background: transparent;")
    vl.addWidget(lbl_t)
    vl.addWidget(lbl_v)
    return card, lbl_t, lbl_v
