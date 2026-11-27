# -*- coding: utf-8 -*-
# theme_qt.py
"""
Design Système Premium pour GestionDeclarations.
Supporte les modes Sombre (par défaut) et Clair avec Glassmorphism.
Palette : Bleu Professionnel / Ardoise (Slate).
"""
from __future__ import annotations
from PySide6.QtWidgets import (
    QApplication, QPushButton, QWidget,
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
    "primary_50":     "rgba(59, 130, 246, 0.12)",

    "accent":         "#F59E0B",
    "accent_light":   "#FBBF24",

    "bg":             "#020617",   # Slate 950 (Fond très profond)
    "surface":        "#0F172A",   # Slate 900 (Surfaces)
    "surface_hover":  "#1E293B",   # Slate 800
    "sidebar_bg":     "#020617",   # Identique au fond pour unité
    "sidebar_hover":  "#1E293B",
    "sidebar_active": "#334155",
    "sidebar_text":   "#F1F5F9",
    "sidebar_icon":   "#3B82F6",

    "text_primary":   "#F8FAFC",   # Slate 50
    "text_secondary": "#94A3B8",   # Slate 400
    "text_hint":      "#64748B",
    "text_on_primary":"#FFFFFF",

    "success":        "#10B981",   # Emerald 500
    "success_light":  "rgba(16, 185, 129, 0.1)",
    "warning":        "#F59E0B",
    "warning_light":  "rgba(245, 158, 11, 0.1)",
    "error":          "#EF4444",   # Rose 500
    "danger":         "#EF4444",   # Alias compatibilité
    "error_light":    "rgba(239, 68, 68, 0.1)",
    "info":           "#3B82F6",
    "info_light":     "rgba(59, 130, 246, 0.1)",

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
    "primary_50":     "rgba(37, 99, 235, 0.08)",

    "accent":         "#D97706",
    "accent_light":   "#F59E0B",

    "bg":             "#F8FAFC",   # Slate 50
    "surface":        "#FFFFFF",
    "surface_hover":  "#F1F5F9",
    "sidebar_bg":     "#1E293B",   # Slate 800
    "sidebar_hover":  "#334155",
    "sidebar_active": "#475569",
    "sidebar_text":   "#F1F5F9",
    "sidebar_icon":   "#60A5FA",

    "text_primary":   "#0F172A",   # Slate 900
    "text_secondary": "#475569",   # Slate 600
    "text_hint":      "#94A3B8",
    "text_on_primary":"#FFFFFF",

    "success":        "#059669",
    "success_light":  "#ECFDF5",
    "warning":        "#D97706",
    "warning_light":  "#FFFBEB",
    "error":          "#DC2626",
    "danger":         "#DC2626",
    "error_light":    "#FEF2F2",
    "info":           "#2563EB",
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

# Variable globale pour l'accès aux couleurs actuelles (partagée via mutation)
COLORS = DARK_COLORS.copy()

def get_qss(colors: dict) -> str:
    """Génère la feuille de style QSS globale selon les couleurs choisies."""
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
    border: 1px solid {colors['primary_dark']};
    border-radius: 6px;
    padding: 8px 24px;
    font-weight: 600;
    font-size: 10pt;
}}
QMessageBox QPushButton:hover {{
    background-color: {colors['primary_dark']};
}}
QMessageBox QPushButton:pressed {{
    background-color: {colors['primary_dark']};
    padding-top: 10px;
}}
QMessageBox QPushButton:focus {{
    outline: 2px solid {colors['primary_light']};
    outline-offset: 2px;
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

def apply_theme(app: QApplication, mode: str = "dark"):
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
    # après un changement de thème à chaud (d'où le bug visible uniquement en
    # passant du mode sombre — thème de démarrage — au mode clair). On force
    # explicitement sa palette via l'API dédiée.
    QToolTip.setPalette(palette)
    from PySide6.QtGui import QFont
    QToolTip.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
    # Vide tout affichage en cours pour éviter qu'une infobulle visible au
    # moment du changement de thème reste peinte avec l'ancien style.
    QToolTip.hideText()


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


def apply_theme_with_refresh(app: QApplication, main_window: QWidget, mode: str = "dark"):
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
    
    def layout(self):
        """Retourne le layout principal du widget."""
        return self._layout


def apply_table_theme(table) -> None:
    """Applique le style cohérent de l'application à une QTableWidget."""
    table.setStyleSheet(f"""
        QTableWidget {{
            background-color: {COLORS['surface']};
            alternate-background-color: {COLORS.get('surface_alt', '#F8FAFC')};
            color: {COLORS['text_primary']};
            gridline-color: {COLORS['divider']};
            border: 1px solid {COLORS['border']};
            border-radius: 6px;
            font-size: 9.5pt;
        }}
        QTableWidget::item:selected {{
            background-color: {COLORS.get('selected_bg', '#E2E8F0')};
            color: {COLORS['text_primary']};
        }}
        QHeaderView::section {{
            background-color: {COLORS.get('surface_alt', '#F8FAFC')};
            color: {COLORS['text_secondary']};
            font-weight: 600;
            padding: 6px;
            border: none;
            border-bottom: 2px solid {COLORS['border']};
        }}
    """)


def clamp_dialog_to_screen(dialog: QWidget, ratio: float = 0.90) -> None:
    """Borne la taille d'un dialogue à `ratio` (par défaut 90%) de l'écran disponible
    afin d'éviter tout débordement en 1366×768 ou masquage des boutons du bas."""
    try:
        from PySide6.QtWidgets import QApplication
        screen = dialog.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        # Ignorer les écrans virtuels offscreen trop petits (ex. 800×600 par défaut)
        if avail.width() < 1024 or avail.height() < 680:
            return
        max_w = max(640, int(avail.width() * ratio))
        max_h = max(480, int(avail.height() * ratio))
        if dialog.minimumWidth() > max_w:
            dialog.setMinimumWidth(max_w)
        if dialog.minimumHeight() > max_h:
            dialog.setMinimumHeight(max_h)
        new_w = min(dialog.width(), max_w)
        new_h = min(dialog.height(), max_h)
        if new_w != dialog.width() or new_h != dialog.height():
            dialog.resize(new_w, new_h)
    except Exception:
        pass
