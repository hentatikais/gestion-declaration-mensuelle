# -*- coding: utf-8 -*-
"""
Fenêtre principale PySide6 — Material Design
Sidebar de navigation + barre de statut enrichie + animations.
"""
from __future__ import annotations
from contextlib import contextmanager
from msgbox_qt import (
    styled_info, styled_warning, styled_critical, patch_qmessagebox,
)  # ✅ Correction 1
patch_qmessagebox()
import logging
from pathlib import Path
from typing import Any
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QStackedWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFrame, QStatusBar,
    QApplication, QDialog, QMessageBox, QStyle
)
from PySide6.QtCore import Qt, Signal, Slot, QTimer, QSize, QRect
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from compat_bridge import QtSignalBridge, QtDBManager
from theme_qt import COLORS, fade_in, slide_width, apply_theme, refresh_all_themes
import config_manager
from i18n import tr, set_language, get_language, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)  # ✅ Correction 2

_MENU_ICON_CACHE: dict[str, QIcon] = {}
_LANG_BADGE_COLORS: dict[str, tuple[str, str]] = {
    "LANG:fr": ("#2563EB", "FR"),
    "LANG:ar": ("#DC2626", "AR"),
    "LANG:en": ("#4F46E5", "EN"),
}
_LEADING_MENU_EMOJIS = (
    "📤", "📥", "⏭️", "🏛️", "📈", "🏗️", "🧾", "💼", "📋", "📅",
    "📊", "🔍", "⚡", "⚠️", "🗄️", "🎨", "📖", "🔄", "📄", "🌐",
    "🏠", "💿", "💡", "💳", "📑", "🏥", "✍️", "🌴", "📜", "⚙️", "👤", "🛠️",
    "⏱️", "⏱", "✅", "⚖️", "⚖", "💾", "📂", "🖨️", "🚪", "🚨", "🔑", "🎯", "✨", "🪟",
    "🇫🇷", "🇹🇳", "🇬🇧",
)


def _escape_qt_ampersand(text: str) -> str:
    """Échappe les '&' simples en '&&' pour éviter que Qt ne les transforme en raccourci '_'."""
    return text.replace("&&", "\x00").replace("&", "&&").replace("\x00", "&&")


def _clean_menu_text(text: str) -> str:
    """Retire tout emoji/symbole en début de libellé une fois l'icône QIcon posée (évite tout doublon d'icône)."""
    import re as _re
    stripped = text.lstrip()
    for prefix in _LEADING_MENU_EMOJIS:
        if stripped.startswith(prefix):
            return stripped[len(prefix):].lstrip()
    # Couverture générique : tout emoji/pictogramme Unicode en tête de libellé (+ variation selector / ZWJ)
    cleaned = _re.sub(
        r"^(?:[\U0001F000-\U0001FAFF\u2300-\u27BF\u2600-\u26FF][\uFE0F\u200D]?)+[\s\u00A0]*",
        "",
        stripped,
    )
    return cleaned if cleaned else text


def _menu_icon(glyph: str) -> QIcon:
    """Génère et met en cache une petite icône nette 16x16 (@2x) pour les éléments de menu."""
    if not glyph:
        return QIcon()
    cached = _MENU_ICON_CACHE.get(glyph)
    if cached is not None:
        return cached

    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(2.0)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    badge = _LANG_BADGE_COLORS.get(glyph)
    if badge is not None:
        bg, code = badge
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(1, 2, 14, 12, 3.0, 3.0)
        painter.setPen(QColor("#FFFFFF"))
        f = QFont("Segoe UI", 7)
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(QRect(1, 2, 14, 12), Qt.AlignmentFlag.AlignCenter, code)
    else:
        f = QFont("Segoe UI Emoji")
        f.setPixelSize(13)
        painter.setFont(f)
        painter.drawText(QRect(0, 0, 16, 16), Qt.AlignmentFlag.AlignCenter, glyph)

    painter.end()
    icon = QIcon(pm)
    _MENU_ICON_CACHE[glyph] = icon
    return icon

NAV_ITEMS = [
    ("societes", "🏢 ", "Sociétés"),
    ("retenues", "👤 ", "Retenues"),
    ("tfp", "📊 ", "TFP / FOPROLOS"),
    ("dc", "🏭 ", "Droit Conso."),
    ("tva", "💰 ", "TVA"),
    ("autres", "📋 ", "Autres taxes CA"),
    ("factures", "🧾 ", "Factures"),
    ("municipales", "🏛️ ", "Taxes Munic."),
    ("recap", "📈 ", "Récapitulatif"),
]

ID_TO_TAB = {
    "retenues": "Retenues à la source",
    "tfp": "TFP / FOPROLOS",
    "dc": "Droit de consommation",
    "tva": "TVA",
    "autres": "Autres taxes CA",
    "factures": "Factures",
    "municipales": "Taxes municipales",
    "recap": "Récapitulatif",
}

SIDEBAR_FULL = 220
SIDEBAR_MINI = 56


class _SidebarToolTip(QLabel):
    """Info-bulle personnalisée pour les boutons de la barre latérale.
    La sidebar reste TOUJOURS sombre, indépendamment du thème clair/sombre
    de l'application ; on utilise donc des couleurs fixes (texte clair sur
    fond sombre) plutôt que le QToolTip natif global, qui suit le thème
    courant et devient illisible quand celui-ci est clair."""
    def __init__(self):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet(
            "background-color:#1E293B; color:#F8FAFC; border:1px solid #3B82F6;"
            "border-radius:6px; padding:5px 10px; font-size:9pt; font-weight:600;")
        self.hide()

    def show_near(self, widget: QWidget, text: str):
        self.setText(text)
        self.adjustSize()
        pos = widget.mapToGlobal(widget.rect().topRight())
        pos.setX(pos.x() + 6)
        pos.setY(pos.y() + (widget.height() - self.height()) // 2)
        self.move(pos)
        self.show()
        self.raise_()


class SidebarButton(QPushButton):
    _shared_tooltip: "_SidebarToolTip | None" = None

    def __init__(self, nav_id, icon, label, parent=None):  # ✅ Correction 5
        super().__init__(parent)  # ✅ Correction 6
        self.nav_id = nav_id
        self._icon = icon
        self._label = label
        self._full = True
        self._update_text()
        self.setCheckable(False)
        self.setMinimumHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_style(False)
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.timeout.connect(self._show_custom_tooltip)

    @classmethod
    def _get_shared_tooltip(cls) -> "_SidebarToolTip":
        if cls._shared_tooltip is None:
            cls._shared_tooltip = _SidebarToolTip()
        return cls._shared_tooltip

    def _show_custom_tooltip(self):
        self._get_shared_tooltip().show_near(self, self._label)

    def enterEvent(self, event):
        self._tip_timer.start(450)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._tip_timer.stop()
        self._get_shared_tooltip().hide()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._tip_timer.stop()
        self._get_shared_tooltip().hide()
        super().hideEvent(event)

    def _update_text(self):
        self.setText(f"  {self._icon}  {self._label} " if self._full else self._icon)  # ✅ f-string
        # ⚠️ Pas de setToolTip() natif ici : on utilise une info-bulle
        # personnalisée (voir _SidebarToolTip) toujours lisible quel que soit
        # le thème, car la sidebar reste toujours sombre.

    def set_full(self, full):
        """Définit full."""
        self._full = full
        self._update_text()

    def set_active(self, active):
        """Définit active."""
        self._apply_style(active)  # ✅ Espace supprimé

    def _apply_style(self, active):
        if active:
            self.setStyleSheet(f"""
                QPushButton {{
                    background:{COLORS['sidebar_active']};color:white;
                    border:none;border-left:4px solid {COLORS['accent']};
                    border-radius:0;padding:10px 16px;text-align:left;
                    font-weight:600;font-size:10pt;
                }}""")  # ✅ f""" triple-quote
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background:transparent;color:{COLORS['sidebar_text']};
                    border:none;border-left:4px solid transparent;
                    border-radius:0;padding:10px 16px;text-align:left;font-size:10pt;
                }}
                QPushButton:hover {{
                    background:{COLORS['sidebar_hover']};color:white;
                    border-left:4px solid {COLORS['primary_light']};
                }}""")


class StatusChip(QWidget):
    def __init__(self, icon, value, accent=False):  # ✅ __init__
        super().__init__()  # ✅ super().__init__
        hl = QHBoxLayout(self)
        hl.setContentsMargins(6, 0, 6, 0)
        hl.setSpacing(4)
        icon_lbl = QLabel(icon)
        icon_lbl.setStyleSheet("color:rgba(255,255,255,0.7);background:transparent;font-size:10pt;")
        hl.addWidget(icon_lbl)
        self._val = QLabel(value)
        self._accent = accent
        self._apply_style()
        hl.addWidget(self._val)

    def _apply_style(self):
        from theme_qt import COLORS
        color = COLORS['accent_light'] if self._accent else "white"
        weight = "bold" if self._accent else "normal"
        self._val.setStyleSheet(f"color:{color};background:transparent;font-weight:{weight};")

    def refresh_theme(self):
        """Rafraîchit l'affichage."""
        self._apply_style()

    def set_value(self, text):
        """Définit value."""
        self._val.setText(text)


class MainWindowQt(QMainWindow):
    declaration_loaded = Signal(object)
    DECL_TABS = [
        "Retenues à la source", "TFP / FOPROLOS", "Droit de consommation",
        "TVA", "Autres taxes CA", "Factures", "Taxes municipales", "Récapitulatif",
    ]

    def __init__(self, db_manager, settings_manager=None, current_user=None, parent=None):
        super().__init__(parent)
        self.db_manager = QtDBManager(db_manager)
        self.settings_manager = settings_manager
        self.current_user = current_user
        from compat_bridge import set_current_user
        self.bridge = QtSignalBridge.instance()
        set_current_user(current_user)  # 🔒 exposé globalement pour permissions & require_write()
        try:
            from audit_journal import log_user_transaction
            u_name = getattr(current_user, "username", None) or "invité"
            log_user_transaction(
                self.db_manager,
                action="CONNEXION",
                module="Session",
                summary=f"Ouverture de session ({u_name})",
            )
        except Exception:
            pass
        self.current_declaration = None
        self.current_societe = None
        self._sidebar_expanded = True
        self._nav_btns: dict = {}
        self._custom_nav_btns: dict = {}
        self._custom_tab_widgets: dict = {}
        self._active_nav_id = "societes"
        self._decl_widgets: dict = {}
        self._bg_update_thread: Any = None
        self._build_window()
        self.apply_ui_layout()
        self._connect_signals()
        self._setup_shortcuts()

    @property
    def is_guest(self) -> bool:
        """Retourne True si l'utilisateur connecté est un invité (lecture seule)."""
        if self.current_user is None:
            return True
        role = getattr(self.current_user, 'role', None)
        if role == 'guest':
            return True
        # Utilisateur DB non-admin sans is_admin défini → pas invité
        return False

    @contextmanager
    def _db_session(self):
        """Context manager DB sécurisé pour MainWindowQt.
        Usage: with self._db_session() as session: ...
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

    def _require_write(self) -> bool:
        """
        Vérifie que l'utilisateur a le droit d'écriture (non invité ET permission can_write).
        """
        from permissions_manager import can_write
        if self.is_guest or not can_write(self.current_user):
            styled_warning(
                self, "Accès refusé — Mode lecture seule",
                "Votre compte est en mode lecture seule.\n"
                "Cette action nécessite des droits d'écriture.\n\n"
                "Contactez votre administrateur."
            )
            return False
        return True

    def _require_unlocked_declaration(self) -> bool:
        """Vérifie que la déclaration courante n'est pas verrouillée (VALIDEE / PAYEE / ANNULEE)."""
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return False
        from models import StatutDeclaration
        st = getattr(self.current_declaration, "statut", None)
        if st in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(
                self, "Déclaration verrouillée",
                f"La déclaration est au statut « {getattr(st, 'value', st)} ».\n"
                "Aucune modification n'est autorisée. Créez une déclaration rectificative si besoin."
            )
            return False
        return True

    def _build_window(self):
        from constants import APP_NAME, APP_VERSION
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1440, 900)
        self.setMinimumSize(1024, 700)
        try:
            import os, sys
            from PySide6.QtGui import QIcon
            _base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            for _ico_name in ("icon.ico", "icon.png"):
                _ico_path = os.path.join(_base_dir, "assets", _ico_name)
                if os.path.exists(_ico_path):
                    self.setWindowIcon(QIcon(_ico_path))
                    break
        except Exception:
            pass

        root = QWidget()
        root.setStyleSheet(f"background:{COLORS['bg']};")
        self._root_widget = root
        self.setCentralWidget(root)
        hl = QHBoxLayout(root)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)

        self._sidebar = self._build_sidebar()
        hl.addWidget(self._sidebar)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{COLORS['divider']};")
        hl.addWidget(sep)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._build_header())

        # ── Bannière mode lecture seule (invité ou compte restreint) ───────
        from permissions_manager import can_write as _can_write_user, is_guest as _is_guest_user
        if _is_guest_user(self.current_user) or not _can_write_user(self.current_user):
            msg_ro = (
                "👁  MODE LECTURE SEULE — Connecté en tant qu'invité. Aucune modification n'est autorisée."
                if _is_guest_user(self.current_user)
                else "👁  MODE LECTURE SEULE — Votre compte est en consultation uniquement."
            )
            guest_banner = QLabel(msg_ro)
            guest_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
            guest_banner.setStyleSheet(
                "background:#FF6F00; color:white; font-weight:bold;"
                "font-size:9pt; padding:5px;"
            )
            col.addWidget(guest_banner)

        self._stack = QStackedWidget()
        self._stack.setStyleSheet(f"background:{COLORS['bg']};")

        self._societes_placeholder = QWidget()
        self._stack.addWidget(self._societes_placeholder)

        self._decl_stack = QStackedWidget()
        for name in self.DECL_TABS:
            ph = QWidget()
            self._decl_widgets[name] = ph
            self._decl_stack.addWidget(ph)
        self._stack.addWidget(self._decl_stack)

        col.addWidget(self._stack, stretch=1)
        hl.addLayout(col, stretch=1)

        self._build_status_bar()
        self._build_menu_bar()
        self._apply_user_permissions()

    def _apply_user_permissions(self):
        """Masque les onglets de la sidebar non autorisés (permissions utilisateur + Packs activés)."""
        from packs_manager import is_tab_enabled_by_packs
        from permissions_manager import can_access_tab
        first_allowed = None
        for nid, btn in self._nav_btns.items():
            allowed = can_access_tab(self.current_user, nid) and is_tab_enabled_by_packs(nid)
            btn.setVisible(allowed)
            if allowed and first_allowed is None:
                first_allowed = nid
        if first_allowed and not (
            can_access_tab(self.current_user, self._active_nav_id)
            and is_tab_enabled_by_packs(self._active_nav_id)
        ):
            self._nav_to(first_allowed)

    def _build_menu_bar(self):
        """Barre de menus Qt (Fichier, Déclaration, Paramètres, Aide)."""
        # QAction importé au niveau module
        mb = self.menuBar()
        mb.clear()
        mb.setNativeMenuBar(False)
        self._menu_bar = mb
        self._refresh_menu_bar_style()

        def act(label, slot, shortcut="", icon=""):
            """Crée une QAction traduite avec icône 16x16 et raccourci optionnel."""
            translated = tr(label)
            text = _clean_menu_text(translated) if icon else translated
            a = QAction(_escape_qt_ampersand(text), self)
            if icon:
                a.setIcon(_menu_icon(icon))
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            return a

        def add_submenu(parent_menu, label, icon=""):
            """Crée un sous-menu traduit doté d'une petite icône."""
            translated = tr(label)
            text = _clean_menu_text(translated) if icon else translated
            sub = parent_menu.addMenu(_escape_qt_ampersand(text))
            if icon:
                sub.setIcon(_menu_icon(icon))
            return sub

        # Détermination des droits une seule fois
        from permissions_manager import can_write as _can_write
        guest    = self.is_guest
        can_w    = (not guest) and _can_write(self.current_user)
        is_admin = (
            hasattr(self.current_user, 'is_admin') and self.current_user.is_admin
        ) if self.current_user else False

        def rw_act(label, slot, shortcut="", icon=""):
            """Action active seulement si l'utilisateur a le droit d'écriture."""
            a = act(label, slot, shortcut, icon=icon)
            if not can_w:
                a.setEnabled(False)
                a.setToolTip("Non disponible en mode lecture seule")
            return a

        # ── 1. Fichier (opérations documentaires & échanges) ──────────────
        m_file = mb.addMenu(tr("Fichier"))
        m_file.addAction(rw_act("Sauvegarder (Ctrl+S)", self.save_current_declaration, "Ctrl+S", "💾"))
        m_file.addAction(act("Imprimer PDF (Ctrl+P)", self._menu_print_pdf, "Ctrl+P", "🖨️"))
        m_file.addSeparator()
        m_file.addAction(act("Exporter CSV comptable", self._open_export_widget, "Ctrl+E", "📊"))
        m_file.addAction(act("Rapport annuel Excel", self._open_annual_report, icon="📈"))
        m_file.addSeparator()
        # Packs activés
        from packs_manager import (
            PACK_COMMERCIAL,
            PACK_COMPTABILITE,
            PACK_FISCALITE,
            PACK_PAIE_RH,
            PACK_RECOUVREMENT,
            PACK_TRESORERIE,
            is_pack_enabled,
        )
        pk_fisc   = is_pack_enabled(PACK_FISCALITE)
        pk_paie   = is_pack_enabled(PACK_PAIE_RH)
        pk_treso  = is_pack_enabled(PACK_TRESORERIE)
        pk_recov  = is_pack_enabled(PACK_RECOUVREMENT)
        pk_compta = is_pack_enabled(PACK_COMPTABILITE)
        pk_comm   = is_pack_enabled(PACK_COMMERCIAL)
        if pk_fisc:
            m_file.addAction(act("📥 Importer depuis Excel…", self._open_import_excel, icon="📥"))
            m_file.addAction(act("📥 Charger taxes depuis Excel", self._charger_taxes_depuis_excel, icon="📥"))
            m_file.addSeparator()
        m_file.addAction(rw_act("Sauvegarder société", self._backup_societe, icon="💾"))
        m_file.addAction(rw_act("Restaurer société", self._restore_societe, icon="📂"))
        m_file.addAction(rw_act("Sauvegarde automatique…", self._configure_auto_backup, icon="⏱️"))
        m_file.addSeparator()
        m_file.addAction(act("Interfaces dédiées par module (Hub)…", self._open_module_hub, icon="🪟"))
        m_file.addSeparator()
        m_file.addAction(act("Quitter", self.close, "Ctrl+Q", "🚪"))

        # ── 2. Fiscalité (Mensuelle & Annuelle) ───────────────────────────
        if pk_fisc:
            m_fisc = mb.addMenu(tr("Fiscalité"))
            m_fisc.addAction(act("Recalculer (F5)", lambda: self.bridge.data_refreshed.emit(), "F5", "🔄"))
            m_fisc.addAction(rw_act("⏭️ Préparer mois suivant…", self._prepare_next_month, icon="⏭️"))
            m_fisc.addAction(act("📤 Exporter TEJ XML (Retenues)", self._export_tej_xml, icon="📤"))
            m_fisc.addSeparator()
            m_fisc.addAction(rw_act("Valider déclaration", self._menu_validate, icon="✅"))
            m_fisc.addAction(rw_act("Enregistrer paiement", self._menu_pay, icon="💳"))
            m_fisc.addAction(rw_act("Créer rectificative", self._menu_rectify, icon="📝"))
            m_fisc.addSeparator()
            m_dm_cfg = add_submenu(m_fisc, "⚙️ Options déclaration mensuelle", "⚙️")
            m_dm_cfg.addAction(rw_act("Type de déclaration…", self._select_type_declaration, icon="🏷️"))
            m_dm_cfg.addAction(rw_act("Taxes applicables…", self._show_tax_selection_dialog, icon="⚖️"))
            m_dm_cfg.addAction(rw_act("Init retenues par défaut", self._init_default_retenues, icon="🧰"))
            m_dm_cfg.addAction(rw_act("Init taxes CA par défaut", self._init_default_autres_taxes, icon="🧮"))
            m_fisc.addSeparator()
            m_fisc.addAction(act("🏛️ IRPP / IS & Acomptes provisionnels…", self._open_irpp_is_acomptes, icon="🏛️"))
            m_fisc.addAction(act("📋 Déclaration Employeur (Annuelle · Template officiel & DGI)…", self._generate_dec_employeur, icon="📋"))
            m_fisc.addSeparator()
            m_fisc.addAction(act("📈 État de Résultat Comptable & Fiscal…", self._open_etat_resultat, icon="📈"))
            m_fisc.addAction(act("🏗️ Immobilisations & Amortissements…", self._open_immobilisations, icon="🏗️"))
            m_fisc.addAction(act("🧾 Frais Généraux & Charges Diverses…", self._open_charges_diverses, icon="🧾"))

        # ── 3. Paie & RH ──────────────────────────────────────────────────
        if pk_paie:
            m_emp = mb.addMenu(_escape_qt_ampersand(tr("Paie & RH")))
            m_emp.addAction(act("💼 Saisie de la Paie (RS · TFP · FOPROLOS)…", self._open_paie_mensuelle, icon="💼"))
            m_emp.addAction(act("📜 Conventions Collectives, Grilles & Augmentations…", self._open_grilles_salaires, icon="📜"))
            m_emp.addAction(act("🌴 Congés Payés & Absences Exceptionnelles…", self._open_conges_absences, icon="🌴"))
            m_emp.addSeparator()
            m_emp.addAction(act("💿 Déclaration Trimestrielle CNSS (DS — Manuel & CD)…", self._open_cnss_trimestrielle, icon="💿"))
            m_emp_docs = add_submenu(m_emp, "📑 Imprimés Salariés & CNSS", "📑")
            m_emp_docs.addAction(act("📄 Certificat de Retenue IRPP Salarié (Annuel)…", lambda: self._open_documents_salaries(0), icon="📄"))
            m_emp_docs.addAction(act("🏥 Demande d'Immatriculation Travailleur Salarié (CNSS N45)…", lambda: self._open_documents_salaries(1), icon="🏥"))
            m_emp_docs.addAction(act("📋 Déclaration de Recrutement de Nouveaux Employés (CNSS AT 18)…", lambda: self._open_documents_salaries(2), icon="📋"))
            m_emp_docs.addAction(act("🧾 Attestation des Salaires Déclarés (CNSS P 02)…", lambda: self._open_documents_salaries(3), icon="🧾"))
            m_emp_docs.addAction(act("✍️ Attestation de Travail (FR / شهادة عمل)…", lambda: self._open_documents_salaries(4), icon="✍️"))

        # ── 4. Trésorerie (Moyens de paiement, Loyers & Recouvrement) ────
        if pk_treso or pk_recov:
            m_treso = mb.addMenu(tr("Trésorerie"))
            if pk_treso:
                m_treso.addAction(act("Moyens de paiement (Chèques · Espèces · Traites · Virements)…", self._open_cheque_printer, icon="💳"))
                m_treso.addSeparator()
                m_treso.addAction(act("🏠 Contrats de Location (Charges & Produits)…", self._open_contrats_location, icon="🏠"))
                m_treso.addAction(act("📅 Échéancier & Règlements des Loyers…", self._open_echeancier_loyers, icon="📅"))
                m_treso.addSeparator()
                m_treso.addAction(act("🎯 Prévisionnel de Trésorerie (Cash-Flow 30/60/90 j)…", self._open_tresorerie_previsionnelle, icon="🎯"))
            if pk_treso and pk_recov:
                m_treso.addSeparator()
            if pk_recov:
                m_treso.addAction(act("Recouvrement & Contentieux (Débiteurs · Huissiers · Maîtres)…", self._open_recouvrement, icon="⚖️"))

        # ── 4b. Comptabilité Générale (SCE Tunisie) ───────────────────────
        if pk_compta:
            m_compta = mb.addMenu(tr("Comptabilité"))
            m_compta.addAction(act("Comptabilité Générale (Journaux · Grand Livre · Balance · Bilan)…", self._open_comptabilite_generale, icon="📚"))

        if pk_comm:
            m_comm = mb.addMenu(tr("Commercial"))
            m_comm.addAction(act("Gestion Commerciale, Stock & Production (Achats · Ventes · OF)…", self._open_commercial, icon="🛒"))
            m_comm.addAction(act("Caisse Tactile (POS · Mode Hors-Ligne PC distant)…", self._open_pos_caisse, icon="🖥️"))

        # ── 5. Tiers (Fichier Tiers & États Retenues) ─────────────────────
        m_tiers = mb.addMenu(tr("Tiers"))
        m_tiers.addAction(act("Tous les tiers (Ctrl+T)", self._open_tiers_file, "Ctrl+T", "👥"))
        m_tiers.addAction(act("Fournisseurs", lambda: self._open_tiers_file("fournisseur"), icon="🏭"))
        m_tiers.addAction(act("Clients", lambda: self._open_tiers_file("client"), icon="🤝"))
        m_tiers.addAction(act("Salariés", lambda: self._open_tiers_file("salarie"), icon="👷"))
        m_tiers.addAction(act("Bailleurs", lambda: self._open_tiers_file("bailleur"), icon="🏠"))
        if pk_fisc:
            m_tiers.addSeparator()
            m_tiers.addAction(act("🔍 Recherche bénéficiaires RS", self._open_beneficiaires, icon="🔍"))
            m_tiers.addAction(act("Fiche bénéficiaire PDF", lambda: self._generate_etats_retenues("fiche"), icon="🪪"))
            m_tiers.addAction(act("État global retenues PDF", lambda: self._generate_etats_retenues("global"), icon="📄"))
            m_tiers.addAction(act("État annuel retenues PDF", lambda: self._generate_etats_retenues("annuel"), icon="📆"))
        m_tiers.addSeparator()
        m_tiers.addAction(rw_act("⚡ Fusionner doublons auto", self._merge_all_tiers_duplicates, icon="⚡"))
        if pk_fisc:
            m_tiers.addAction(act("⚠️ Factures sans tiers...", self._open_factures_sans_tiers, icon="⚠️"))

        # ── 6. Pilotage ───────────────────────────────────────────────────
        m_pil = mb.addMenu(tr("Pilotage"))
        if pk_fisc:
            m_pil.addAction(act("📊 Tableau de bord annuel…", self._open_dashboard_annuel, icon="📊"))
            m_pil.addAction(act("Check-list de clôture annuelle…", self._open_cloture_annuelle, icon="✅"))
            m_pil.addAction(act("📅 Calendrier des échéances fiscales…", self._open_echeances_fiscales, icon="📅"))
            m_pil.addAction(act("🔍 Recherche globale factures (Ctrl+F)", self._open_global_search, "Ctrl+F", "🔍"))
        m_pil.addAction(act("⚡ Palette globale rapide (Ctrl+K)", self._open_command_palette, "Ctrl+K", "⚡"))

        # ── 7. Administration (Paramètres, Utilisateurs & Outils) ─────────
        m_admin = mb.addMenu(tr("Administration"))
        m_admin.addAction(rw_act("Paramétrage fiscal", self._open_settings_fiscal, icon="⚖️"))
        m_admin.addAction(rw_act("Paie & CNSS", self._open_settings_paie, icon="💼"))
        act_packs = act("Packs & Modules activés…", self._open_packs_manager, icon="📦")
        if not is_admin or guest:
            act_packs.setEnabled(False)
            act_packs.setToolTip("Réservé aux administrateurs")
        m_admin.addAction(act_packs)
        act_db_conn = act("🗄️ Connexion base de données & Service PG…", self._open_db_connection, icon="🗄️")
        if not is_admin or guest:
            act_db_conn.setEnabled(False)
            act_db_conn.setToolTip("Réservé aux administrateurs")
        m_admin.addAction(act_db_conn)

        # Sous-menu Langue (FR / AR / EN)
        m_lang = add_submenu(m_admin, "🌐 Langue / اللغة / Language", "🌐")
        cur_lang = get_language()
        for code, lbl in SUPPORTED_LANGUAGES:
            clean_lbl = _clean_menu_text(lbl)
            display_lbl = f"✓ {clean_lbl}" if code == cur_lang else clean_lbl
            a_lang = QAction(display_lbl, self)
            a_lang.setIcon(_menu_icon(f"LANG:{code}"))
            a_lang.setCheckable(True)
            a_lang.setChecked(code == cur_lang)
            a_lang.triggered.connect(lambda checked=False, c=code: self._change_language(c))
            m_lang.addAction(a_lang)

        m_admin.addSeparator()
        m_users = add_submenu(m_admin, "👤 Utilisateurs & Sécurité", "👤")
        act_users = act("Gérer les utilisateurs", self._open_users_management, icon="👤")
        if not is_admin or guest:
            act_users.setEnabled(False)
            act_users.setToolTip("Réservé aux administrateurs")
        m_users.addAction(act_users)
        act_stats = act("Statistiques utilisateurs", self._user_statistics, icon="📈")
        if not is_admin or guest:
            act_stats.setEnabled(False)
        m_users.addAction(act_stats)
        act_journal = act("Journal des transactions", self._open_audit_journal, icon="📜")
        if guest:
            act_journal.setEnabled(False)
            act_journal.setToolTip("Non disponible en mode invité")
        m_users.addAction(act_journal)
        m_users.addSeparator()
        act_pwd = act("Changer mon mot de passe", self._change_my_password, icon="🔑")
        if guest:
            act_pwd.setEnabled(False)
            act_pwd.setToolTip("Non disponible en mode invité")
        m_users.addAction(act_pwd)

        m_studio = add_submenu(m_admin, "🎨 Studio Interface", "🎨")
        m_studio.addAction(act("Coordonnées PDF", lambda: self._open_coords_editor(0), icon="🎯"))
        m_studio.addAction(act("Barre latérale", lambda: self._open_coords_editor(1), icon="📑"))
        m_studio.addAction(act("Éditeur Visuel Onglets", lambda: self._open_coords_editor(2), icon="✨"))
        m_studio.addAction(act("Éditeur Visuel Fenêtres", lambda: self._open_coords_editor(3), icon="🪟"))
        m_studio.addAction(act("Profils & Thème", lambda: self._open_coords_editor(4), icon="🎨"))

        m_logs = add_submenu(m_admin, "🛠️ Diagnostic & Logs", "🛠️")
        m_logs.addAction(act("Voir les erreurs", lambda: self._open_logs("errors"), icon="🚨"))
        m_logs.addAction(act("Logs récents", lambda: self._open_logs("recent"), icon="📜"))
        m_logs.addAction(act("Ouvrir dossier logs", lambda: self._open_logs("folder"), icon="📂"))

        # ── 8. Aide ───────────────────────────────────────────────────────
        m_help = mb.addMenu(tr("Aide"))
        m_help.addAction(act("📖  Guide d'utilisation", self._show_help, "F1", "📖"))
        m_help.addAction(act("💡  Envoyer une remarque / proposition…", self._open_feedback, icon="💡"))
        m_help.addAction(act("🔄  Vérifier les mises à jour…", self._open_updates, icon="🔄"))
        m_help.addSeparator()
        m_help.addAction(act("À propos", self._open_about, icon="ℹ️"))

    def _refresh_menu_bar_style(self):
        """(Re)applique le style de la barre de menus selon le thème courant.
        Appelé à la construction ET à chaque bascule clair/sombre, car
        QMenuBar a son propre setStyleSheet() qui ne suit pas automatiquement
        le QSS global de l'application."""
        self._menu_bar.setStyleSheet(f"""
            QMenuBar {{
                background:{COLORS['surface']};
                color:{COLORS['text_primary']};
                border-bottom:1px solid {COLORS['border']};
                padding:2px;
            }}
            QMenuBar::item {{
                padding:4px 12px; border-radius:4px;
            }}
            QMenuBar::item:selected {{
                background:{COLORS['primary_50']};
                color:{COLORS['primary']};
            }}
            QMenu {{
                background:{COLORS['surface']};
                color:{COLORS['text_primary']};
                border:1px solid {COLORS['border']};
                border-radius:6px;
                padding:4px;
            }}
            QMenu::icon {{
                padding-left:8px;
            }}
            QMenu::item {{
                padding:6px 24px 6px 28px;
                border-radius:4px;
            }}
            QMenu::item:selected {{
                background:{COLORS['primary_50']};
                color:{COLORS['primary']};
            }}
            QMenu::item:disabled {{
                color:{COLORS['text_secondary']};
            }}
            QMenu::separator {{
                height:1px;
                background:{COLORS['divider']};
                margin:4px 10px;
            }}""")

    # ── Actions menu ──────────────────────────────────────────────────────────
    def _open_export_widget(self):
        try:
            from export_reports_qt import ExportReportsWidget  # ✅ Espace supprimé
            dlg = QDialog(self)
            dlg.setWindowTitle("Export & Rapports")
            dlg.setMinimumSize(700, 500)
            vl = QVBoxLayout(dlg)
            w = ExportReportsWidget(
                self.db_manager,
                lambda: self.current_declaration,
                dlg,
                refresh_callback=lambda: self.bridge.data_refreshed.emit())
            vl.addWidget(w)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_annual_report(self):
        self._open_export_widget()

    def _export_tej_xml(self):
        from compat_bridge import require_feature
        if not require_feature("export_tej", self):
            return
        """Ouvre le dialogue d'exportation officiel TEJ (XML) pour les retenues à la source."""
        decl = self.current_declaration
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration avant d'exporter vers TEJ.")
            return
        try:
            from export_tej import TejExportDialog
            dlg = TejExportDialog(self, self.db_manager, decl.id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_export_tej_xml error: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir l'export TEJ :\n{e}")

    def _export_tej_loyers_xml(self):
        from compat_bridge import require_feature
        if not require_feature("export_tej", self):
            return
        decl = self.current_declaration
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration avant d'exporter les loyers vers TEJ.")
            return
        try:
            from export_tej import TejLoyersExportDialog
            dlg = TejLoyersExportDialog(self, self.db_manager, decl.id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_export_tej_loyers_xml error: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir l'export TEJ Loyers :\n{e}")

    def _menu_validate(self):
        if not self._require_write(): return
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        try:
            from workflow_dialogs_qt import ValidationDialog
            dlg = ValidationDialog(self, self.db_manager, self.current_declaration, current_user=self.current_user)
            if dlg.exec():
                self.bridge.declaration_changed.emit(self.current_declaration.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _menu_pay(self):
        if not self._require_write(): return
        if not self.current_declaration:
            return
        if not getattr(self.current_declaration, "peut_etre_payee", False):
            st_lbl = getattr(getattr(self.current_declaration, "statut", None), "value", "inconnu")
            styled_warning(
                self, "Paiement impossible",
                f"L'enregistrement du paiement n'est possible que lorsque la déclaration est validée "
                f"(statut actuel : {st_lbl}).",
            )
            return
        try:
            from workflow_dialogs_qt import PaiementDialog
            dlg = PaiementDialog(self, self.db_manager, self.current_declaration, current_user=self.current_user)
            if dlg.exec():
                self.bridge.declaration_changed.emit(self.current_declaration.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _menu_rectify(self):
        if not self._require_write(): return
        if not self.current_declaration:
            return
        if not getattr(self.current_declaration, "peut_etre_rectifiee", False):
            st_lbl = getattr(getattr(self.current_declaration, "statut", None), "value", "inconnu")
            styled_warning(
                self, "Rectificative impossible",
                f"La création d'une déclaration rectificative n'est possible que lorsque la déclaration "
                f"est validée et payée (statut actuel : {st_lbl}).",
            )
            return
        try:
            from workflow_dialogs_qt import RectificativeDialog
            dlg = RectificativeDialog(self, self.db_manager, self.current_declaration, current_user=self.current_user)
            if dlg.exec() and dlg.created_id:
                self.bridge.declaration_changed.emit(dlg.created_id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Import Excel ───────────────────────────────────────────────────────────

    def _open_import_excel(self):
        """Import d'un fichier Excel de déclaration mensuelle (DM ou Classeur1)."""
        logger.info("_open_import_excel: ouverture dialog import")
        if not self._require_write():
            return
        if self.current_declaration and not self._require_unlocked_declaration():
            return
        if not self.current_societe:
            styled_warning(self, "Attention", "Veuillez sélectionner une société.")
            return
        from PySide6.QtWidgets import QFileDialog, QProgressDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "Importer fichier Excel", "",
            "Excel (*.xlsx *.xls);;Tous (*.*)")
        if not path:
            return
        progress = QProgressDialog("Import en cours…", "Annuler", 0, 0, self)
        progress.setWindowTitle("Import Excel")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        try:
            from import_excel import ExcelImporter
            importer = ExcelImporter(self.db_manager)
            filename = Path(path).name.lower()
            if "classeur1" in filename or "classeur" in filename:
                # Import Classeur1 ventes
                decl_id = self.current_declaration.id if self.current_declaration else None
                if not decl_id:
                    progress.close()
                    styled_warning(self, "Attention", "Veuillez charger une déclaration.")
                    return
                result = importer.import_classeur1_ventes(path, decl_id)
            else:
                # Import déclaration mensuelle complète
                result = importer.import_declaration(path)
            importer.close()
            progress.close()
            if result:
                self.bridge.data_refreshed.emit()
                self.show_status("✅ Import Excel réussi", 4000)
                styled_info(self, "Import réussi",
                    f"✅ Fichier importé avec succès :\n{Path(path).name}")
            else:
                styled_warning(self, "Import", "Import terminé avec des avertissements.")
        except Exception as e:
            progress.close()
            logger.error(f"_open_import_excel: {e}", exc_info=True)
            styled_critical(self, "Erreur import", str(e))

    # ── Import taxes depuis Excel ──────────────────────────────────────────────

    def _charger_taxes_depuis_excel(self):
        """Charge les taxes (TVA, retenues) depuis un fichier Excel."""
        logger.info("_charger_taxes_depuis_excel: ouverture dialog")
        if not self._require_write():
            return
        if not self._require_unlocked_declaration():
            return
        cur_decl = self.current_declaration
        if cur_decl is None:
            return
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "Charger taxes depuis Excel", "",
            "Excel (*.xlsx *.xls);;Tous (*.*)")
        if not path:
            return
        try:
            from import_excel import ExcelImporter
            importer = ExcelImporter(self.db_manager)
            import pandas as pd
            df = pd.read_excel(path, sheet_name=0, header=None)
            decl_id = cur_decl.id
            importer.extract_retenues(df, decl_id)
            importer.extract_tva(df, decl_id)
            importer.extract_tfp(df, decl_id)
            importer.extract_foprolos(df, decl_id)
            importer.extract_autres_taxes(df, decl_id)
            importer.close()
            self.bridge.data_refreshed.emit()
            self.show_status("✅ Taxes chargées depuis Excel", 4000)
        except Exception as e:
            logger.error(f"_charger_taxes_depuis_excel: {e}")
            styled_critical(self, "Erreur", str(e))

    # ── Sélection type déclaration ─────────────────────────────────────────────

    def _select_type_declaration(self):
        """Permet de choisir le type de déclaration (spontanée, rectificative, etc.)."""
        logger.info("_select_type_declaration: ouverture dialog")
        if not self._require_write():
            return
        if not self._require_unlocked_declaration():
            return
        cur_decl = self.current_declaration
        if cur_decl is None:
            return
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QRadioButton, QDialogButtonBox, QGroupBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Type de déclaration")
        dlg.setFixedSize(360, 280)
        vl = QVBoxLayout(dlg)
        vl.setSpacing(12)
        gb = QGroupBox("Choisir le type")
        gb_vl = QVBoxLayout(gb)
        try:
            from models import TypeDeclaration
            types = [
                (TypeDeclaration.SPONTANEE,      "0 — Spontanée (dépôt normal)"),
                (TypeDeclaration.REGULARISATION,  "1 — Régularisation"),
                (TypeDeclaration.RECTIFICATIVE,   "2 — Rectificative"),
                (TypeDeclaration.TAXATION_OFFICE, "3 — Taxation d'office"),
                (TypeDeclaration.CESSATION,       "4 — Cessation"),
            ]
        except (ImportError, AttributeError) as e:
            logger.error(f"_select_type_declaration import: {e}")
            styled_critical(self, "Erreur", "Impossible de charger les types de déclaration.")
            return
        radios = {}
        current_type = cur_decl.type_declaration
        for typ, label in types:
            rb = QRadioButton(label)
            if current_type == typ:
                rb.setChecked(True)
            radios[typ] = rb
            gb_vl.addWidget(rb)
        vl.addWidget(gb)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        vl.addWidget(btns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        selected = next((t for t, rb in radios.items() if rb.isChecked()), None)
        if selected is None or selected == current_type:
            return
        try:
            with self._db_session() as session:
                from models import DeclarationMensuelle
                decl = session.query(DeclarationMensuelle).filter_by(
                    id=cur_decl.id).first()
                if decl:
                    decl.type_declaration = selected
                    self.bridge.declaration_changed.emit(cur_decl.id)
                    self.show_status(f"Type mis à jour : {selected.name}", 3000)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Initialisation retenues par défaut ────────────────────────────────────

    def _init_default_retenues(self):
        """Initialise les codes de retenues à la source par défaut."""
        logger.info("_init_default_retenues: initialisation")
        if not self._require_write():
            return
        if not self._require_unlocked_declaration():
            return
        cur_decl = self.current_declaration
        if cur_decl is None:
            return
        if QMessageBox.question(
            self, "Initialiser retenues",
            "Ajouter les codes de retenues standards (1-49) s'ils sont absents ?\n"
            "Les retenues existantes ne seront pas modifiées.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        from constants import CODES_RETENUES as _CR_all, TAUX_RETENUES as _TR_all
        DEFAULT_RETENUES = list(_CR_all.items())  # 49 codes officiels DGI
        try:
            from models import RetenueSource
            with self._db_session() as session:
                existing_codes = {r.code for r in session.query(RetenueSource).filter_by(
                    declaration_id=cur_decl.id).all()}
                added = 0
                for code, intitule in DEFAULT_RETENUES:
                    if code not in existing_codes:
                        r = RetenueSource(
                            declaration_id=cur_decl.id,
                            code=code, intitule=intitule,
                            assiette=0, taux=_TR_all.get(code, 0.0), montant=0)
                        session.add(r)
                        added += 1
            self.bridge.data_refreshed.emit()
            self.show_status(f"✅ {added} retenues par défaut ajoutées", 3000)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Initialisation autres taxes par défaut ────────────────────────────────

    def _init_default_autres_taxes(self):
        """Initialise les codes taxes CA par défaut (FODEC, codes 1-30)."""
        logger.info("_init_default_autres_taxes: initialisation")
        if not self._require_write():
            return
        if not self._require_unlocked_declaration():
            return
        cur_decl = self.current_declaration
        if cur_decl is None:
            return
        if QMessageBox.question(
            self, "Initialiser taxes CA",
            "Ajouter les taxes CA standards (FODEC code 1, etc.) si absentes ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        from constants import CODES_AUTRES_TAXES
        try:
            from models import AutresTaxesCA
            with self._db_session() as session:
                existing_codes = {t.code for t in session.query(AutresTaxesCA).filter_by(
                    declaration_id=cur_decl.id).all()}
                added = 0
                for code, (intitule, taux, unite) in sorted(CODES_AUTRES_TAXES.items()):
                    if code not in existing_codes:
                        t = AutresTaxesCA(
                            declaration_id=cur_decl.id,
                            code=code, intitule=intitule,
                            base=0, taux=taux, unite=unite, montant=0)
                        session.add(t)
                        added += 1
            self.bridge.data_refreshed.emit()
            self.show_status(f"✅ {added} taxes CA par défaut ajoutées", 3000)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Sélection taxes applicables ────────────────────────────────────────────

    def _show_tax_selection_dialog(self):
        """Permet de choisir quelles taxes s'appliquent à cette déclaration."""
        logger.info("_show_tax_selection_dialog: ouverture")
        if not self._require_write():
            return
        if not self._require_unlocked_declaration():
            return
        cur_decl = self.current_declaration
        if cur_decl is None:
            return
        from PySide6.QtWidgets import (QDialog, QVBoxLayout, QDialogButtonBox,
                                        QCheckBox, QScrollArea, QWidget)
        dlg = QDialog(self)
        dlg.setWindowTitle("Taxes applicables à cette déclaration")
        dlg.setMinimumSize(380, 420)
        vl = QVBoxLayout(dlg)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner_vl = QVBoxLayout(inner)

        TAXES = [
            ("tva",        "TVA (Taxe sur la Valeur Ajoutée)"),
            ("retenues",   "Retenues à la source"),
            ("tfp",        "TFP (Taxe Formation Professionnelle)"),
            ("foprolos",   "FOPROLOS"),
            ("dc",         "Droit de consommation"),
            ("autres_ca",  "Autres taxes CA (FODEC, codes 1-30)"),
            ("tcl",        "TCL (Taxes Collectivités Locales)"),
            ("hotel",      "Taxe hôtelière"),
            ("licence",    "Droit de licence"),
            ("timbre",     "Droit de timbre fiscal"),
        ]

        # Lire la sélection actuelle
        current = set()
        try:
            sel = cur_decl.tax_selection
            if sel:
                current = set(sel.split(","))
        except (AttributeError, ValueError):
            pass  # tax_selection absent ou malformé

        checkboxes = {}
        for key, label in TAXES:
            cb = QCheckBox(label)
            cb.setChecked(key in current or not current)  # tout coché par défaut
            checkboxes[key] = cb
            inner_vl.addWidget(cb)

        inner_vl.addStretch()
        scroll.setWidget(inner)
        vl.addWidget(scroll)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        vl.addWidget(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        selected_keys = [k for k, cb in checkboxes.items() if cb.isChecked()]
        try:
            with self._db_session() as session:
                from models import DeclarationMensuelle
                decl = session.query(DeclarationMensuelle).filter_by(
                    id=cur_decl.id).first()
                if decl:
                    decl.tax_selection = ",".join(selected_keys)
                    self.show_status(f"✅ {len(selected_keys)} taxes sélectionnées", 3000)
                    self.bridge.declaration_changed.emit(decl.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Statistiques utilisateurs ──────────────────────────────────────────────

    def _open_audit_journal(self):
        """Ouvre le Journal des Transactions Utilisateurs (personnel par défaut, ou global si admin/droit accordé)."""
        if self.is_guest:
            styled_warning(self, "Accès refusé", "Non disponible en mode invité.")
            return
        try:
            from permissions_manager import can_view_all_audit_transactions, is_admin_user
            from audit_journal_dialog_qt import AuditJournalDialogQt
            is_admin = is_admin_user(self.current_user)
            can_all = can_view_all_audit_transactions(self.current_user)
            uname = getattr(self.current_user, "username", None) or ""
            dlg = AuditJournalDialogQt(
                self,
                self.db_manager,
                is_admin=is_admin,
                current_username=uname,
                can_view_all=can_all,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_audit_journal: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir le journal des transactions :\n{e}")

    def _user_statistics(self):
        """Affiche les statistiques d'utilisation par utilisateur."""
        is_admin = bool(self.current_user and getattr(self.current_user, 'is_admin', False))
        if self.is_guest or not is_admin:
            styled_warning(self, "Accès refusé", "Réservé aux administrateurs.")
            return
        logger.info("_user_statistics: ouverture")
        try:
            from models import User
            with self._db_session() as session:
                users = session.query(User).filter_by(is_active=True).all()
                stat_lines = ["<b>Statistiques utilisateurs</b><br><br>"]
                for u in users:
                    n_actions = len(u.actions) if hasattr(u, 'actions') else 0
                    last = u.last_login.strftime("%d/%m/%Y %H:%M") if u.last_login else "Jamais"
                    role = "Admin" if u.is_admin else "Utilisateur"
                    stat_lines.append(
                        f"<b>{u.username}</b> ({role})<br>"
                        f"&nbsp;&nbsp;Dernière connexion : {last}<br>"
                        f"&nbsp;&nbsp;Actions enregistrées : {n_actions}<br><br>")
            from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QDialogButtonBox
            dlg = QDialog(self)
            dlg.setWindowTitle("Statistiques utilisateurs")
            dlg.setMinimumSize(400, 350)
            vl = QVBoxLayout(dlg)
            lbl = QLabel("".join(stat_lines))
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            vl.addWidget(lbl)
            btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            btns.rejected.connect(dlg.reject)
            vl.addWidget(btns)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Guide d'utilisation ────────────────────────────────────────────────────

    def _show_help(self):
        """Lecteur de documentation intégré (FR / AR / EN) avec sommaire latéral,
        recherche surlignée avec compteur, zoom texte A-/A+ et impression PDF."""
        logger.info("_show_help: ouverture guide")
        import os, re, sys
        from typing import Any
        from urllib.parse import unquote
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
            QTextBrowser, QComboBox, QSplitter, QTreeWidget, QTreeWidgetItem,
            QLabel, QTextEdit
        )
        from PySide6.QtGui import (
            QTextDocument, QTextOption, QDesktopServices, QTextCharFormat,
            QColor, QShortcut, QKeySequence
        )
        from msgbox_qt import _btn_style
        from i18n import get_language, SUPPORTED_LANGUAGES

        from constants import APP_NAME, APP_VERSION
        dlg = QDialog(self)
        dlg.setWindowTitle(tr(f"📖  Guide d'utilisation — {APP_NAME} v{APP_VERSION}"))
        dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        dlg.setMinimumSize(940, 660)
        dlg.resize(1120, 760)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        # ── Barre d'outils supérieure ─────────────────────────────────────
        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        txt_find = QLineEdit()
        txt_find.setPlaceholderText(
            tr("🔍 Rechercher un mot-clé dans le guide (ex: TVA, TEJ, CIN, loyer, N-1)…")
        )
        txt_find.setClearButtonEnabled(True)
        lbl_matches = QLabel("")
        lbl_matches.setStyleSheet(f"color: {COLORS.get('text_secondary', '#64748B')}; font-size: 8.5pt; font-weight: 600;")
        lbl_matches.setMinimumWidth(48)
        lbl_matches.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_prev = QPushButton("◀")
        btn_prev.setToolTip(tr("◀ Précédent"))
        btn_next = QPushButton("▶")
        btn_next.setToolTip(tr("Suivant ▶"))
        btn_zoom_out = QPushButton("A−")
        btn_zoom_out.setToolTip("Réduire la taille du texte")
        btn_zoom_in = QPushButton("A+")
        btn_zoom_in.setToolTip("Agrandir la taille du texte")
        btn_top = QPushButton(tr("⬆ Sommaire"))
        btn_print = QPushButton("🖨️")
        btn_print.setToolTip("Imprimer / Exporter PDF")

        cmb_lang = QComboBox()
        for code, label in SUPPORTED_LANGUAGES:
            cmb_lang.addItem(label, code)
        cur_lang = get_language()
        idx_cur = cmb_lang.findData(cur_lang)
        if idx_cur >= 0:
            cmb_lang.setCurrentIndex(idx_cur)

        for b, bg in (
            (btn_prev, "#64748B"),
            (btn_next, COLORS.get("primary", "#3B82F6")),
            (btn_zoom_out, "#475569"),
            (btn_zoom_in, "#475569"),
            (btn_top, "#0F766E"),
            (btn_print, "#1D4ED8"),
        ):
            b.setStyleSheet(_btn_style(bg, "#FFFFFF"))
            b.setCursor(Qt.CursorShape.PointingHandCursor)

        search_row.addWidget(txt_find, stretch=1)
        search_row.addWidget(lbl_matches)
        search_row.addWidget(btn_prev)
        search_row.addWidget(btn_next)
        search_row.addWidget(btn_zoom_out)
        search_row.addWidget(btn_zoom_in)
        search_row.addWidget(btn_top)
        search_row.addWidget(btn_print)
        search_row.addWidget(cmb_lang)
        vl.addLayout(search_row)

        # ── Zone centrale : Sommaire latéral (QTreeWidget) + Lecteur ──────
        splitter = QSplitter(Qt.Orientation.Horizontal)

        toc_tree = QTreeWidget()
        toc_tree.setHeaderHidden(True)
        toc_tree.setIndentation(14)
        toc_tree.setMinimumWidth(220)
        toc_tree.setMaximumWidth(340)
        toc_tree.setStyleSheet(f"""
            QTreeWidget {{
                background-color: {COLORS.get('surface', '#FFFFFF')};
                color: {COLORS.get('text_primary', '#0F172A')};
                border: 1px solid {COLORS.get('border', '#CBD5E1')};
                border-radius: 8px;
                padding: 6px;
                font-size: 9pt;
            }}
            QTreeWidget::item {{ padding: 4px 2px; border-radius: 4px; }}
            QTreeWidget::item:selected {{
                background-color: {COLORS.get('primary', '#2563EB')}22;
                color: {COLORS.get('primary', '#2563EB')};
                font-weight: 700;
            }}
        """)

        font_state = {"pt": 10}

        browser = QTextBrowser()
        browser.setOpenLinks(False)
        browser.setOpenExternalLinks(False)

        def _apply_browser_style():
            browser.setStyleSheet(f"""
                QTextBrowser {{
                    background-color: {COLORS.get('surface', '#FFFFFF')};
                    color: {COLORS.get('text_primary', '#0F172A')};
                    border: 1px solid {COLORS.get('border', '#CBD5E1')};
                    border-radius: 8px;
                    padding: 18px;
                    font-size: {font_state['pt']}pt;
                }}
            """)

        _apply_browser_style()
        splitter.addWidget(toc_tree)
        splitter.addWidget(browser)
        splitter.setSizes([270, 820])
        vl.addWidget(splitter, stretch=1)

        base_dirs = [
            getattr(sys, "_MEIPASS", ""),
            os.path.dirname(os.path.abspath(__file__)),
            os.getcwd(),
        ]

        def _clean_latex_for_qt(md: str) -> str:
            """Convertit les formules $$...$$ / $\\text{...}$ en texte lisible dans QTextBrowser."""
            def _repl(m):
                inner = m.group(1)
                inner = re.sub(r"\\text\{([^}]*)\}", r"\1", inner)
                inner = (inner.replace(r"\times", "×").replace(r"\quad;\quad", "  |  ")
                         .replace(r"\quad", " ").replace(r"\-", "−").strip())
                return f"`{inner}`"
            md = re.sub(r"\$\$(.+?)\$\$", _repl, md, flags=re.DOTALL)
            md = re.sub(r"\$([^$\n]+?)\$", _repl, md)
            return md

        def _scroll_to_block(block):
            cursor = browser.textCursor()
            cursor.setPosition(block.position())
            browser.setTextCursor(cursor)
            rect = browser.cursorRect(cursor)
            vbar = browser.verticalScrollBar()
            if vbar is not None:
                vbar.setValue(max(0, vbar.value() + rect.top() - 10))

        def _rebuild_toc():
            toc_tree.clear()
            doc = browser.document()
            if doc is None:
                return
            current_h2 = None
            blk = doc.begin()
            while blk.isValid():
                lvl = blk.blockFormat().headingLevel()
                txt = blk.text().strip()
                if lvl == 2 and txt:
                    item = QTreeWidgetItem([txt])
                    item.setData(0, Qt.ItemDataRole.UserRole, blk.position())
                    toc_tree.addTopLevelItem(item)
                    current_h2 = item
                elif lvl == 3 and txt and current_h2 is not None:
                    sub = QTreeWidgetItem([txt])
                    sub.setData(0, Qt.ItemDataRole.UserRole, blk.position())
                    current_h2.addChild(sub)
                blk = blk.next()
            toc_tree.collapseAll()

        def _on_toc_clicked(item: QTreeWidgetItem, _col: int):
            pos = item.data(0, Qt.ItemDataRole.UserRole)
            doc = browser.document()
            if pos is not None and doc is not None:
                blk = doc.findBlock(int(pos))
                if blk.isValid():
                    _scroll_to_block(blk)

        toc_tree.itemClicked.connect(_on_toc_clicked)

        def _load_guide(lang_code: str):
            rel_candidates = (
                [os.path.join("locales", f"GUIDE_UTILISATION_{lang_code}.md"), "GUIDE_UTILISATION.md"]
                if lang_code != "fr"
                else ["GUIDE_UTILISATION.md"]
            )
            md_content = None
            for rel in rel_candidates:
                for bdir in base_dirs:
                    if not bdir:
                        continue
                    cand = os.path.join(bdir, rel)
                    if os.path.exists(cand):
                        try:
                            with open(cand, "r", encoding="utf-8") as f:
                                md_content = f.read()
                            break
                        except OSError as e:
                            logger.warning(f"_show_help lecture {cand}: {e}")
                if md_content:
                    break

            is_ar = (lang_code == "ar")
            direction = Qt.LayoutDirection.RightToLeft if is_ar else Qt.LayoutDirection.LeftToRight
            splitter.setLayoutDirection(direction)
            toc_tree.setLayoutDirection(direction)
            browser.setLayoutDirection(direction)

            if md_content:
                browser.setMarkdown(_clean_latex_for_qt(md_content))
            else:
                browser.setHtml(
                    f"<h2>{tr(f'📖  Guide d\'utilisation — {APP_NAME} v{APP_VERSION}')}</h2>"
                    "<p><code>GUIDE_UTILISATION.md</code> introuvable.</p>"
                )

            doc = browser.document()
            if doc is not None:
                opt = QTextOption()
                opt.setTextDirection(direction)
                if is_ar:
                    opt.setAlignment(Qt.AlignmentFlag.AlignRight)
                doc.setDefaultTextOption(opt)
            _rebuild_toc()
            vbar = browser.verticalScrollBar()
            if vbar is not None:
                vbar.setValue(0)
            lbl_matches.setText("")
            browser.setExtraSelections([])

        def _slugify(text: str) -> str:
            t = text.strip().lower()
            t = re.sub(r"[^\w\s-]", "", t, flags=re.UNICODE)
            return t.replace(" ", "-")

        def _on_anchor_clicked(url):
            scheme = (url.scheme() or "").lower()
            if scheme in ("http", "https", "mailto"):
                QDesktopServices.openUrl(url)
                return

            frag = unquote(url.fragment() or "").strip()
            if not frag:
                raw = unquote(url.toString() or "")
                if "#" in raw:
                    frag = raw.split("#", 1)[1].strip()
            if not frag:
                return

            doc = browser.document()
            if doc is None:
                return

            headings = []
            blk = doc.begin()
            while blk.isValid():
                if blk.blockFormat().headingLevel() > 0:
                    headings.append(blk)
                blk = blk.next()

            frag_low = frag.lower()
            for h in headings:
                if _slugify(h.text()) == frag_low:
                    _scroll_to_block(h)
                    return

            m_num = re.match(r"^(\d+)(?:-|$)", frag_low)
            if m_num:
                num_prefix = f"{m_num.group(1)}."
                for h in headings:
                    if h.text().strip().startswith(num_prefix):
                        _scroll_to_block(h)
                        return

            for h in headings:
                if frag_low in _slugify(h.text()):
                    _scroll_to_block(h)
                    return

        def _highlight_all(query: str) -> int:
            selections = []
            if not query:
                browser.setExtraSelections([])
                lbl_matches.setText("")
                return 0
            doc = browser.document()
            if doc is None:
                return 0
            fmt = QTextCharFormat()
            fmt.setBackground(QColor("#FDE047"))
            fmt.setForeground(QColor("#0F172A"))
            cur = doc.find(query, 0)
            while not cur.isNull():
                sel: Any = QTextEdit.ExtraSelection()
                sel.cursor = cur
                sel.format = fmt
                selections.append(sel)
                cur = doc.find(query, cur.selectionEnd())
            browser.setExtraSelections(selections)
            lbl_matches.setText(f"{len(selections)} rés." if selections else "0 rés.")
            return len(selections)

        def _do_find(backward: bool = False):
            q = txt_find.text().strip()
            if not q:
                _highlight_all("")
                return
            _highlight_all(q)
            flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
            if not browser.find(q, flags):
                cursor = browser.textCursor()
                cursor.movePosition(
                    cursor.MoveOperation.End if backward else cursor.MoveOperation.Start
                )
                browser.setTextCursor(cursor)
                browser.find(q, flags)

        def _zoom(delta: int):
            font_state["pt"] = max(8, min(18, font_state["pt"] + delta))
            _apply_browser_style()

        def _print_guide():
            try:
                from PySide6.QtPrintSupport import QPrinter, QPrintDialog
                printer = QPrinter(QPrinter.PrinterMode.HighResolution)
                pdlg = QPrintDialog(printer, dlg)
                if pdlg.exec() == QDialog.DialogCode.Accepted:
                    browser.print_(printer)
            except Exception as e:
                styled_critical(dlg, "Erreur", str(e))

        browser.anchorClicked.connect(_on_anchor_clicked)
        cmb_lang.currentIndexChanged.connect(lambda: _load_guide(cmb_lang.currentData() or "fr"))
        btn_top.clicked.connect(
            lambda: browser.verticalScrollBar().setValue(0) if browser.verticalScrollBar() else None
        )
        btn_zoom_out.clicked.connect(lambda: _zoom(-1))
        btn_zoom_in.clicked.connect(lambda: _zoom(1))
        btn_print.clicked.connect(_print_guide)
        txt_find.textChanged.connect(lambda t: _highlight_all(t.strip()))
        txt_find.returnPressed.connect(lambda: _do_find(False))
        btn_next.clicked.connect(lambda: _do_find(False))
        btn_prev.clicked.connect(lambda: _do_find(True))

        sc_find = QShortcut(QKeySequence("Ctrl+F"), dlg)
        sc_find.activated.connect(lambda: (txt_find.setFocus(), txt_find.selectAll()))

        _load_guide(cur_lang)

        btn_row = QHBoxLayout()
        lbl_tip = QLabel("💡 Ctrl+F : rechercher  ·  Cliquez un chapitre à gauche pour naviguer directement")
        lbl_tip.setStyleSheet(f"color: {COLORS.get('text_secondary', '#64748B')}; font-size: 8.5pt; font-style: italic;")
        btn_row.addWidget(lbl_tip)
        btn_row.addStretch()
        btn_close = QPushButton(tr("Fermer"))
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_close)
        vl.addLayout(btn_row)

        dlg.exec()

    def _open_users_management(self):
        """Ouvre l'interface de gestion des utilisateurs (admins uniquement)."""
        # 🔒 Vérification explicite ici (défense en profondeur) : ne pas se fier
        # uniquement au menu désactivé pour les non-admins/invités.
        is_admin = bool(self.current_user and getattr(self.current_user, 'is_admin', False))
        if self.is_guest or not is_admin:
            styled_warning(self, "Accès refusé", "Réservé aux administrateurs.")
            return
        try:
            from users_management_qt import UsersManagementDialog
            dlg = UsersManagementDialog(self, self.db_manager, self.current_user)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _change_my_password(self):
        """Permet à l'utilisateur connecté de changer son mot de passe."""
        if not self.current_user or not hasattr(self.current_user, 'id'):
            styled_warning(self, "Attention", "Aucun utilisateur connecté.")
            return
        from PySide6.QtWidgets import QDialog, QFormLayout, QDialogButtonBox, QVBoxLayout
        dlg = QDialog(self)
        dlg.setWindowTitle("🔑 Changer mon mot de passe")
        dlg.setFixedSize(360, 220)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 20, 20, 16)
        form = QFormLayout()
        from PySide6.QtWidgets import QLineEdit
        pwd_old = QLineEdit(); pwd_old.setEchoMode(QLineEdit.EchoMode.Password)
        pwd_new = QLineEdit(); pwd_new.setEchoMode(QLineEdit.EchoMode.Password)
        pwd_new.setPlaceholderText("8 caractères minimum")
        pwd_cfm = QLineEdit(); pwd_cfm.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Mot de passe actuel :", pwd_old)
        form.addRow("Nouveau mot de passe :", pwd_new)
        form.addRow("Confirmer :", pwd_cfm)
        layout.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        layout.addWidget(btns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        old_p, new_p, cfm_p = pwd_old.text(), pwd_new.text(), pwd_cfm.text()
        if not old_p or not new_p:
            styled_warning(self, "Erreur", "Tous les champs sont obligatoires.")
            return
        if new_p != cfm_p:
            styled_warning(self, "Erreur", "Les deux nouveaux mots de passe ne correspondent pas.")
            return
        if len(new_p) < 8:
            styled_warning(self, "Erreur", "Le nouveau mot de passe doit contenir au moins 8 caractères.")
            return
        # Vérifier l'ancien mot de passe
        verified = self.db_manager.authenticate_user(self.current_user.username, old_p)
        if not verified:
            styled_critical(self, "Erreur", "Mot de passe actuel incorrect.")
            return
        ok, msg = self.db_manager.update_user(self.current_user.id, new_password=new_p)
        if ok:
            styled_info(self, "✅ Succès", "Mot de passe modifié avec succès.")
        else:
            styled_critical(self, "Erreur", msg)

    def _open_beneficiaires(self):
        from compat_bridge import require_feature
        if not require_feature("tiers", self):
            return
        if not self.current_societe:
            styled_warning(self, "Attention", "Veuillez sélectionner une société.")
            return
        try:
            from beneficiaires_qt import BeneficiairesSearchDialog
            annee = self.current_declaration.annee if self.current_declaration else None  # ✅ Espace supprimé
            dlg = BeneficiairesSearchDialog(self, self.db_manager, self.current_societe.id, annee)
            dlg.show()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _generate_dec_employeur(self):
        """Génère la déclaration employeur sur le template officiel DEC_EMPL_2022.pdf."""
        from compat_bridge import require_feature
        if not require_feature("export_tej", self):
            return
        try:
            from dec_employeur_pdf import DecEmployeurDialog
            DecEmployeurDialog.generate_and_open(
                self,
                db_manager=self.db_manager,
                declaration=self.current_declaration,
                societe=self.current_societe,
            )
        except Exception as e:
            import traceback
            traceback.print_exc()
            styled_critical(self, "Erreur", str(e))

    def _open_documents_salaries(self, initial_tab: int = 0):
        """Ouvre le dialogue des formulaires officiels salariés sur l'imprimé demandé (0=IRPP, 1=N45, 2=AT18, 3=P02)."""
        from compat_bridge import require_feature
        if not require_feature("paie", self):
            return
        if not self.current_societe:
            styled_warning(self, "Attention", "Veuillez sélectionner une société.")
            return
        try:
            from documents_salaries_pdf import DocumentsSalariesDialogQt
            an = int(self.current_declaration.annee) if self.current_declaration else None
            dlg = DocumentsSalariesDialogQt.create(
                self,
                db_manager=self.db_manager,
                societe_id=int(self.current_societe.id),
                annee=an,
                initial_tab=initial_tab,
                single_tab=True,
            )
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible d'ouvrir les documents salariés :\n{e}")

    def _generate_etats_retenues(self, mode: str = "global"):
        """Ouvre le dialogue de génération des états retenues PDF."""
        from compat_bridge import require_feature
        if not require_feature("tiers", self):
            return
        if not self.current_societe:
            styled_warning(self, "Attention", "Veuillez sélectionner une société.")
            return
        try:
            from retenues_etat_dialog_qt import RetenuesEtatDialog
            dlg = RetenuesEtatDialog(
                self,
                db_manager=self.db_manager,
                societe_id=self.current_societe.id,
                declaration=self.current_declaration,
                mode=mode,
            )
            dlg.exec()
        except Exception as e:
            import traceback
            traceback.print_exc()
            styled_critical(self, "Erreur", str(e))

    def _open_tiers_file(self, type_filter: str = ""):
        from compat_bridge import require_feature
        if not require_feature("tiers", self):
            return
        """Ouvre le fichier des tiers en mode gestion autonome (sans sélection).

        Args:
            type_filter: '' = tous, 'fournisseur', 'client', 'salarie', 'autre'
        """
        # QAction.triggered(bool) peut passer checked=False au lieu d'une str
        if not isinstance(type_filter, str):
            type_filter = ""
        try:
            from tiers_dialogs_qt import TiersSearchDialogQt
            from models import TypeTiers
            type_mapping = {
                "fournisseur": TypeTiers.FOURNISSEUR,
                "client":      TypeTiers.CLIENT,
                "salarie":     TypeTiers.SALARIE,
                "bailleur":    TypeTiers.BAILLEUR,
                "autre":       TypeTiers.AUTRE,
            }
            type_tiers = type_mapping.get(type_filter.lower()) if type_filter else None
            societe_id = self._get_active_societe_id(allow_fallback=False)
            title_map = {
                "fournisseur": "📁 Fichier Fournisseurs",
                "client":      "📁 Fichier Clients",
                "salarie":     "📁 Fichier Salariés",
            }
            title = title_map.get(type_filter.lower(), "📁 Fichier des Tiers")
            dlg = TiersSearchDialogQt(
                self,
                self.db_manager,
                type_tiers=type_tiers,
                title=title,
                societe_id=societe_id,
                mode="manage",
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_tiers_file: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _first_accessible_societe_id(self):
        """Retourne l'ID du premier dossier accessible à l'utilisateur courant (ou None)."""
        from models import Societe
        from permissions_manager import filter_accessible_societes
        with self._db_session() as session:
            socs = session.query(Societe).order_by(Societe.raison_sociale).all()
            accessible = filter_accessible_societes(self.current_user, socs)
            return accessible[0].id if accessible else None

    def _get_active_societe_id(self, allow_fallback: bool = True):
        """Retourne l'ID de la société courante si elle est autorisée à l'utilisateur."""
        from permissions_manager import can_access_societe
        soc_id = self.current_societe.id if self.current_societe else None
        if not soc_id:
            soc_tab = getattr(self, 'societes_tab', None) or getattr(self, '_societes_placeholder', None)
            if soc_tab is not None:
                soc_id = getattr(soc_tab, '_current_societe_id', None)
        if soc_id is not None and not can_access_societe(self.current_user, soc_id):
            soc_id = None
        if soc_id is None and allow_fallback:
            soc_id = self._first_accessible_societe_id()
        return soc_id

    def _open_echeances_fiscales(self):
        """Ouvre le calendrier annuel des échéances fiscales pour la société courante (Sprint 2)."""
        try:
            from echeances_fiscales_dialog_qt import EcheancesFiscalesDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            dlg = EcheancesFiscalesDialogQt(
                self,
                self.db_manager,
                societe_id=soc_id,
                annee=annee,
                on_open_declaration=lambda decl_id: self.bridge.declaration_changed.emit(decl_id),
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_echeances_fiscales: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_cloture_annuelle(self):
        """Ouvre la check-list de clôture annuelle (Fiscale, Sociale & Comptable)."""
        from compat_bridge import require_feature
        if not require_feature("dashboard", self):
            return
        try:
            from cloture_annuelle_dialog_qt import ClotureAnnuelleDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            callbacks = {
                "tej": self._export_tej_xml,
                "cnss": self._open_cnss_trimestrielle,
                "immobilisations": self._open_immobilisations,
                "etat_resultat": self._open_etat_resultat,
                "irpp_is": self._open_irpp_is_acomptes,
            }
            dlg = ClotureAnnuelleDialogQt(
                self, self.db_manager, societe_id=soc_id, annee=annee, action_callbacks=callbacks
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_cloture_annuelle: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _configure_auto_backup(self):
        """Configure la sauvegarde automatique .gdbackup v2.1 avec rotation."""
        from compat_bridge import require_feature
        if not require_feature("backup", self, write=True):
            return
        from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QFormLayout, QLineEdit, QSpinBox, QDialogButtonBox
        from config_manager import get_auto_backup_config, save_auto_backup_config
        from societe_backup_manager import run_auto_backup_all_societes

        cfg = get_auto_backup_config()
        dlg = QDialog(self)
        dlg.setWindowTitle("⏱️ Sauvegarde automatique (.gdbackup v2.1)")
        dlg.setMinimumWidth(520)
        vl = QVBoxLayout(dlg)
        form = QFormLayout()
        chk_en = QCheckBox("Activer la sauvegarde automatique à la fermeture")
        chk_en.setChecked(cfg["enabled"])
        form.addRow(chk_en)
        row_dir = QHBoxLayout()
        ed_dir = QLineEdit(cfg["folder"])
        ed_dir.setPlaceholderText("Dossier de destination (local, OneDrive ou réseau)…")
        btn_b = QPushButton("Parcourir…")
        btn_b.clicked.connect(lambda: ed_dir.setText(QFileDialog.getExistingDirectory(dlg, "Dossier de sauvegarde", ed_dir.text()) or ed_dir.text()))
        row_dir.addWidget(ed_dir, 1)
        row_dir.addWidget(btn_b)
        form.addRow("Dossier :", row_dir)
        sp_keep = QSpinBox()
        sp_keep.setRange(1, 100)
        sp_keep.setValue(cfg["keep_last"])
        sp_keep.setSuffix(" archives / société")
        form.addRow("Rotation :", sp_keep)
        vl.addLayout(form)

        row_btns = QHBoxLayout()
        btn_now = QPushButton("▶ Sauvegarder maintenant")
        def _run_now():
            folder = ed_dir.text().strip()
            if not folder:
                styled_warning(dlg, "Dossier requis", "Choisissez d'abord un dossier de destination.")
                return
            res = run_auto_backup_all_societes(self.db_manager, folder, keep_last=sp_keep.value())
            errs = res.get("errors") or []
            if errs:
                styled_warning(
                    dlg,
                    "Sauvegarde automatique (avec alertes)",
                    f"{res.get('exported', 0)} société(s) sauvegardée(s) dans :\n{res.get('dir', folder)}\n\n"
                    "Erreurs rencontrées :\n• " + "\n• ".join(str(x) for x in errs[:5]),
                )
            else:
                styled_info(
                    dlg,
                    "Sauvegarde automatique ✅",
                    f"{res.get('exported', 0)} société(s) sauvegardée(s) dans :\n{res.get('dir', folder)}\n"
                    f"Anciennes archives purgées (rotation) : {res.get('deleted_old', 0)}",
                )
        btn_now.clicked.connect(_run_now)
        row_btns.addWidget(btn_now)
        row_btns.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        row_btns.addWidget(bb)
        vl.addLayout(row_btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            save_auto_backup_config(chk_en.isChecked(), ed_dir.text().strip(), sp_keep.value(), on_close=True)
            styled_info(self, "Enregistré ✅", "Configuration de sauvegarde automatique enregistrée.")

    def _open_dashboard_annuel(self):
        """Ouvre le tableau de bord annuel pour la société courante (Sprint 3)."""
        from compat_bridge import require_feature
        if not require_feature("dashboard", self):
            return
        try:
            from dashboard_annuel_dialog_qt import DashboardAnnuelDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            dlg = DashboardAnnuelDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_dashboard_annuel: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_etat_resultat(self):
        """Ouvre l'État de Résultat Comptable (SCE) & Passage au Résultat Fiscal."""
        from compat_bridge import require_feature
        if not require_feature("etat_resultat", self):
            return
        try:
            from etat_resultat_dialog_qt import EtatResultatDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            dlg = EtatResultatDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_etat_resultat: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_immobilisations(self):
        """Ouvre le registre des Immobilisations & Amortissements (Phase 2)."""
        from compat_bridge import require_feature
        if not require_feature("etat_resultat", self):
            return
        try:
            from immobilisations_dialog_qt import ImmobilisationsDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            ImmobilisationsDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee).exec()
        except Exception as e:
            logger.error(f"_open_immobilisations: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_charges_diverses(self):
        """Ouvre le registre des Frais Généraux, Charges Financières & Autres Produits (Phase 2)."""
        from compat_bridge import require_feature
        if not require_feature("etat_resultat", self):
            return
        try:
            from charges_diverses_dialog_qt import ChargesDiversesDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            ChargesDiversesDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee).exec()
        except Exception as e:
            logger.error(f"_open_charges_diverses: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_contrats_location(self):
        """Ouvre la gestion des Contrats de Location (Charges & Produits)."""
        from compat_bridge import require_feature
        if not require_feature("reglements", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            from contrats_location_dialog_qt import ContratsLocationDialogQt, safe_db_session
            decl_id = self.current_declaration.id if self.current_declaration else None
            dlg = ContratsLocationDialogQt(
                self,
                lambda: safe_db_session(self.db_manager),
                soc_id,
                current_declaration_id=decl_id,
            )
            dlg.contrats_updated.connect(lambda: self.bridge.data_refreshed.emit())
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_contrats_location: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_echeancier_loyers(self):
        """Ouvre l'Échéancier & Règlements mensuels des Loyers (Charges & Produits)."""
        from compat_bridge import require_feature
        if not require_feature("reglements", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            from datetime import date
            from contrats_location_dialog_qt import EcheancierLoyersDialogQt, safe_db_session
            an = int(self.current_declaration.annee) if self.current_declaration else date.today().year
            mo = int(self.current_declaration.mois) if self.current_declaration else date.today().month
            dlg = EcheancierLoyersDialogQt(
                self,
                lambda: safe_db_session(self.db_manager),
                soc_id,
                annee=an,
                mois=mo,
                db_manager=self.db_manager,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_echeancier_loyers: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_tresorerie_previsionnelle(self):
        """Ouvre le tableau de bord Prévisionnel de Trésorerie (Cash-Flow 30 / 60 / 90 j)."""
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            soc_nom = ""
            s = self.db_manager.get_session() if self.db_manager else None
            if s is not None:
                try:
                    from models import Societe
                    soc_obj = s.get(Societe, soc_id)
                    if soc_obj is not None:
                        soc_nom = str(soc_obj.raison_sociale or "")
                finally:
                    s.close()
            from tresorerie_previsionnelle_dialog_qt import TresoreriePrevisionnelleDialogQt
            dlg = TresoreriePrevisionnelleDialogQt(self, self.db_manager, soc_id, soc_nom)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_tresorerie_previsionnelle: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_comptabilite_generale(self):
        """Ouvre le Pack Comptabilité Générale (SCE Tunisie)."""
        from compat_bridge import require_feature
        if not require_feature("comptabilite", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            ex = getattr(self.current_declaration, "annee", None) if getattr(self, "current_declaration", None) else None
            from comptabilite_dialog_qt import ComptabiliteDialogQt
            dlg = ComptabiliteDialogQt(self, self.db_manager, societe_id=soc_id, exercice=ex)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_comptabilite_generale: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_commercial(self):
        """Ouvre le Pack Gestion Commerciale, Stock & Production."""
        from compat_bridge import require_feature
        if not require_feature("commercial", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            ex = getattr(self.current_declaration, "annee", None) if getattr(self, "current_declaration", None) else None
            from commercial_dialog_qt import CommercialDialogQt
            dlg = CommercialDialogQt(self, self.db_manager, societe_id=soc_id, exercice=ex)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_commercial: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_module_hub(self):
        """Ouvre le sélecteur d'interfaces dédiées (1 fenêtre autonome par module en plus de l'interface commune)."""
        try:
            from module_launchers_qt import ModuleHubDialogQt, ModuleShellWindowQt
            dlg = ModuleHubDialogQt(self, current_user=self.current_user)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_module_id:
                return
            mid = dlg.selected_module_id
            if mid in ("complet", "fiscalite"):
                self.raise_()
                self.activateWindow()
                return
            if not hasattr(self, "_module_windows"):
                self._module_windows = []

            def _focus_common(_m: str) -> None:
                self.showMaximized()
                self.raise_()
                self.activateWindow()

            win = ModuleShellWindowQt(
                module_id=mid,
                db_manager=self.db_manager,
                current_user=self.current_user,
                societe_id=self._get_active_societe_id(),
                on_switch_module=_focus_common,
            )
            self._module_windows.append(win)
            win.showMaximized()
            win.raise_()
            win.activateWindow()
        except Exception as e:
            logger.error(f"_open_module_hub: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_pos_caisse(self):
        """Ouvre l'interface Caisse Tactile (POS) avec mode Hors-Ligne SQLite pour PC distant."""
        from compat_bridge import require_feature
        if not require_feature("commercial", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            soc_nom = str(getattr(self.current_societe, "raison_sociale", None) or "Société")
            soc_mf = str(getattr(self.current_societe, "identifiant_fiscal", None) or "")
            caissier = str(getattr(self.current_user, "username", None) or getattr(self.current_user, "nom", None) or "Caissier")
            from pos_caisse_dialog_qt import PosCaisseDialogQt
            dlg = PosCaisseDialogQt(
                self, self.db_manager, societe_id=soc_id,
                societe_nom=soc_nom, societe_mf=soc_mf, caissier=caissier,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_pos_caisse: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_recouvrement(self):
        """Ouvre le module Recouvrement & Contentieux (Société ↔ Débiteur ↔ Recouvrement / Huissier / Maître)."""
        from compat_bridge import require_feature
        if not require_feature("recouvrement", self):
            return
        try:
            soc_id = self._get_active_societe_id()
            if not soc_id:
                styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
                return
            from recouvrement_dialog_qt import RecouvrementDialogQt
            dlg = RecouvrementDialogQt(self, self.db_manager, societe_id=soc_id)
            dlg.exec()
            self._refresh_recouvrement_alertes_badge()
        except Exception as e:
            logger.error(f"_open_recouvrement: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_irpp_is_acomptes(self):
        """Ouvre la gestion de l'IRPP, de l'IS et des 3 Acomptes Provisionnels."""
        from compat_bridge import require_feature
        if not require_feature("irpp_is", self):
            return
        try:
            from irpp_is_acomptes_dialog_qt import IrppIsAcomptesDialogQt
            soc_id = self._get_active_societe_id()
            annee = self.current_declaration.annee if self.current_declaration else None
            dlg = IrppIsAcomptesDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_irpp_is_acomptes: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_paie_mensuelle(self):
        """Ouvre la saisie de la paie mensuelle liée à la RS (salaires), TFP et FOPROLOS."""
        from compat_bridge import require_feature
        if not require_feature("paie", self):
            return
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration mensuelle avant d'ouvrir la paie.")
            return
        try:
            from paie_dialog_qt import PaieDialogQt
            dlg = PaieDialogQt(
                self,
                self.db_manager,
                declaration_id=self.current_declaration.id,
                on_synced=lambda: self.bridge.data_refreshed.emit(),
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_paie_mensuelle: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_grilles_salaires(self):
        """Ouvre la gestion des grilles de salaires, catégories, échelons et augmentations salariales/primes."""
        from compat_bridge import require_feature
        from permissions_manager import can_write_feature
        if not require_feature("paie", self):
            return
        soc_id = self._get_active_societe_id(allow_fallback=False)
        if not soc_id:
            styled_warning(self, "Attention", "Veuillez sélectionner un dossier société avant d'ouvrir les grilles de salaires.")
            return
        try:
            from grilles_salaires_dialog_qt import GrillesSalairesDialogQt
            ro = not can_write_feature(self.current_user, "paie")
            dlg = GrillesSalairesDialogQt(self, self.db_manager, societe_id=soc_id, read_only=ro)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_grilles_salaires: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_conges_absences(self):
        """Ouvre la gestion des congés payés, soldes automatiques et absences exceptionnelles payées."""
        from compat_bridge import require_feature
        from permissions_manager import can_write_feature
        if not require_feature("paie", self):
            return
        soc_id = self._get_active_societe_id(allow_fallback=False)
        if not soc_id:
            styled_warning(self, "Attention", "Veuillez sélectionner un dossier société avant d'ouvrir les congés & absences.")
            return
        try:
            from conges_absences_dialog_qt import CongesAbsencesDialogQt
            ro = not can_write_feature(self.current_user, "paie")
            dlg = CongesAbsencesDialogQt(
                self, self.db_manager, societe_id=soc_id,
                annee=getattr(self.current_declaration, "annee", None),
                mois=getattr(self.current_declaration, "mois", None),
                read_only=ro,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_conges_absences: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_cnss_trimestrielle(self):
        """Ouvre le module Déclaration Trimestrielle CNSS (DS — Mode Manuel & Support CD)."""
        from compat_bridge import require_feature
        if not require_feature("paie", self):
            return
        soc_id = self._get_active_societe_id(allow_fallback=False)
        if not soc_id:
            styled_warning(self, "Attention", "Veuillez sélectionner un dossier société avant d'ouvrir la déclaration CNSS.")
            return
        try:
            from cnss_trimestrielle_dialog_qt import CnssAssistantGenerationDialogQt
            annee_cur = getattr(self.current_declaration, "annee", None) if self.current_declaration else None
            mois_cur = getattr(self.current_declaration, "mois", None) if self.current_declaration else None
            trim_cur = ((mois_cur - 1) // 3 + 1) if mois_cur else None
            dlg = CnssAssistantGenerationDialogQt(
                self,
                self.db_manager,
                societe_id=soc_id,
                annee=annee_cur,
                trimestre=trim_cur,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_cnss_trimestrielle: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_global_search(self):
        """Ouvre la recherche globale sur toutes les factures (Ctrl+F, Sprint 4)."""
        from permissions_manager import can_access_tab
        if not can_access_tab(self.current_user, "factures"):
            styled_warning(self, "Accès refusé", "Vous n'avez pas accès au module Factures.")
            return
        try:
            from recherche_globale_dialog_qt import RechercheGlobaleFacturesDialogQt
            soc_id = self._get_active_societe_id(allow_fallback=False)
            dlg = RechercheGlobaleFacturesDialogQt(
                self,
                self.db_manager,
                societe_id=soc_id,
                on_open_declaration=lambda decl_id: self.bridge.declaration_changed.emit(decl_id),
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_global_search: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _prepare_next_month(self):
        """Crée automatiquement la déclaration du mois suivant (report TVA + loyers contractuels)."""
        if not self._require_write():
            return
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez d'abord charger une déclaration.")
            return
        try:
            from msgbox_qt import styled_info, styled_question
            cur = self.current_declaration
            next_m = 1 if cur.mois == 12 else cur.mois + 1
            next_y = cur.annee + 1 if cur.mois == 12 else cur.annee
            if not styled_question(
                self,
                "Préparer mois suivant",
                f"Créer automatiquement la déclaration de {next_m:02d}/{next_y} ?\n\n"
                "• Copie de la sélection des taxes\n"
                "• Report automatique du crédit de TVA (s'il existe)\n"
                "• Génération des retenues loyers depuis les contrats actifs",
                yes_text="Créer et ouvrir",
                no_text="Annuler",
            ):
                return
            res = self.db_manager.prepare_next_month_declaration(cur.id)
            if res.get("already_exists"):
                styled_info(
                    self,
                    "Déclaration existante",
                    f"La déclaration {next_m:02d}/{next_y} existe déjà — ouverture en cours."
                )
            else:
                styled_info(
                    self,
                    "Mois suivant préparé",
                    f"✅ Déclaration {next_m:02d}/{next_y} créée !\n\n"
                    f"• Crédit TVA reporté : {res.get('tva_report', 0.0):,.3f} D\n"
                    f"• Loyers synchronisés : {res.get('loyers_ajoutes', 0)} contrat(s)".replace(",", " ")
                )
            self.bridge.declaration_changed.emit(res["declaration_id"])
            if hasattr(self, "societes_tab"):
                self.societes_tab.load_societes()
        except Exception as e:
            logger.error(f"_prepare_next_month: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de préparer le mois suivant :\n{e}")

    def _change_language(self, lang_code: str):
        """Change la langue de l'interface (FR / AR / EN), applique RTL/LTR et met à jour les menus et la barre latérale."""
        from PySide6.QtWidgets import QApplication
        set_language(lang_code, app=QApplication.instance(), persist=True)
        self._build_menu_bar()
        # Mettre à jour les libellés de la barre latérale
        for nav_id, icon, label in NAV_ITEMS:
            btn = self._nav_btns.get(nav_id)
            if btn is not None:
                t_lbl = tr(label)
                btn._label = t_lbl
                btn.set_full(self._sidebar_expanded)
                btn.setProperty("full_label", f"{icon}{t_lbl}")
        styled_info(
            self,
            tr("Langue modifiée"),
            tr("La langue a été changée. Redémarrez l'application pour traduire l'ensemble des onglets déjà ouverts.")
        )

    def _open_factures_sans_tiers(self):
        """Ouvre la liste des factures ayant un tiers non enregistré (Remarque 11)."""
        from permissions_manager import can_access_tab
        if not can_access_tab(self.current_user, "factures"):
            styled_warning(self, "Accès refusé", "Vous n'avez pas accès au module Factures.")
            return
        try:
            from factures_sans_tiers_dialog_qt import FacturesSansTiersDialogQt
            soc_id = self._get_active_societe_id()
            dlg = FacturesSansTiersDialogQt(self, self.db_manager, societe_id=soc_id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_factures_sans_tiers: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _merge_all_tiers_duplicates(self):
        """Lance la fusion automatique de tous les doublons de tiers pour la société courante."""
        from compat_bridge import require_feature
        if not require_feature("tiers", self, write=True):
            return
        try:
            from msgbox_qt import styled_info
            societe_id = self.current_societe.id if self.current_societe else None
            if not societe_id and hasattr(self, 'societes_tab'):
                societe_id = getattr(self.societes_tab, '_current_societe_id', None)
            clusters = self.db_manager.find_duplicate_tiers_clusters(societe_id=societe_id)
            if not clusters:
                styled_info(self, "Doublons de tiers", "Aucun doublon de tiers détecté pour cette société.")
                return
            from PySide6.QtWidgets import QMessageBox
            msg_lines = [f"⚠️ {len(clusters)} groupe(s) de doublons détecté(s) :\n"]
            for c in clusters[:6]:
                k = c['keep']
                dups_nom = ", ".join(d.nom or f"ID {d.id}" for d in c['duplicates'])
                msg_lines.append(f"• Conserver : {k.nom or f'ID {k.id}'} (MF: {k.identifiant_fiscal or '—'})")
                msg_lines.append(f"  Supprimer : {dups_nom}")
            if len(clusters) > 6:
                msg_lines.append(f"... et {len(clusters) - 6} autre(s) groupe(s).")
            msg_lines.append("\nToutes les factures et retenues seront réassignées.\nConfirmer la fusion ?")
            rep = QMessageBox.question(
                self, "Fusion automatique des doublons",
                "\n".join(msg_lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if rep != QMessageBox.StandardButton.Yes:
                return
            res = self.db_manager.merge_all_duplicate_tiers(societe_id=societe_id)
            styled_info(
                self, "Fusion terminée",
                f"✔ {res['clusters_count']} groupe(s) fusionné(s) avec succès !\n"
                f"Doublons supprimés  : {res['deleted_count']}\n"
                f"Factures d'achat   : {res['factures_achat']}\n"
                f"Factures de vente  : {res['factures_vente']}\n"
                f"Retenues réassig.  : {res['retenues']}"
            )
            self.bridge.data_refreshed.emit()
        except Exception as e:
            logger.error(f"_merge_all_tiers_duplicates: {e}", exc_info=True)
            styled_critical(self, "Erreur fusion doublons", str(e))

    def _open_settings(self, mode: str = "fiscal"):
        from compat_bridge import require_feature
        if not require_feature("parametres", self):
            return
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager, self.current_societe, mode=mode)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_settings_fiscal(self):
        self._open_settings(mode="fiscal")

    def _open_settings_paie(self):
        self._open_settings(mode="paie")

    def _open_cheque_printer(self, initial_tab: str = "cheque", prefill: dict | None = None):
        """Ouvre le module intégré d'impression Chèques, Traites et Ordres de Virement."""
        from compat_bridge import require_feature
        if not require_feature("impression_paiement", self):
            return
        from permissions_manager import can_write_feature
        try:
            from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog
            can_w = can_write_feature(self.current_user, "impression_paiement")
            dlg = ChequePrinterDialog(
                self,
                self.db_manager,
                societe=self.current_societe,
                initial_tab=initial_tab,
                prefill=prefill,
                read_only=not can_w,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_cheque_printer: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_db_connection(self):
        """Ouvre le paramétrage de connexion base de données et gestion du service PostgreSQL."""
        is_admin = bool(self.current_user and getattr(self.current_user, 'is_admin', False))
        if self.is_guest or not is_admin:
            styled_warning(self, "Accès refusé", "Réservé aux administrateurs.")
            return
        try:
            from db_connection_dialog_qt import DbConnectionDialogQt
            dlg = DbConnectionDialogQt(self, self.db_manager)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_db_connection: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _backup_societe(self):
        from compat_bridge import require_feature
        if not require_feature("backup", self):
            return
        if not self.current_societe:
            styled_warning(self, "Attention", "Sélectionnez une société.")
            return
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager, self.current_societe)
            dlg._backup_societe()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _restore_societe(self):
        from compat_bridge import require_feature
        if not require_feature("backup", self, write=True):
            return
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager)
            dlg._restore_societe()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_coords_editor(self, initial_tab: int = 0):
        """Ouvre la section demandée du Studio Interface (sans onglets, accès via sous-menus)."""
        from compat_bridge import require_feature
        if not require_feature("parametres", self, write=True):
            return
        try:
            from ui_studio_dialog_qt import UiStudioDialogQt
            if not hasattr(self, "_coords_editor_dlg") or not self._coords_editor_dlg.isVisible():
                self._coords_editor_dlg = UiStudioDialogQt(self, initial_tab=initial_tab, single_tab=True)
                def _on_coords_saved(coords):
                    logger.info("Coordonnées PDF mises à jour — le générateur sera rechargé au prochain PDF.")
                    self.show_status("✅  Coordonnées PDF sauvegardées", 3000)
                self._coords_editor_dlg.coords_saved.connect(_on_coords_saved)
                self._coords_editor_dlg.layout_applied.connect(self.apply_ui_layout)
            else:
                self._coords_editor_dlg.switch_to_section(initial_tab)
            self._coords_editor_dlg.show()
            self._coords_editor_dlg.raise_()
            self._coords_editor_dlg.activateWindow()
        except Exception as e:
            import traceback
            traceback.print_exc()
            styled_critical(self, "Erreur", f"Impossible d'ouvrir le Studio Interface :\n{e}")

    def _get_custom_tab_context(self):
        soc_id = self.current_societe.id if self.current_societe else None
        if soc_id is None and hasattr(self, "societes_tab"):
            soc_id = getattr(self.societes_tab, "_current_societe_id", None)
        decl_id = self.current_declaration.id if self.current_declaration else None
        return (soc_id, decl_id)

    def apply_ui_layout(self):
        """Applique à chaud la configuration ui_layout.json (sidebar, onglets personnalisés, fenêtre)."""
        try:
            from ui_studio_manager import (
                CustomTabWidgetQt,
                apply_window_customization,
                get_ui_layout,
            )
            layout_cfg = get_ui_layout()
            vl = getattr(self, "_sidebar_layout", None)
            if vl is None:
                return

            # 1. Mettre à jour l'ordre, icônes, libellés et visibilité des boutons natifs (hors societes)
            sb_items = layout_cfg.get("sidebar", [])
            self._ui_hidden_nav_ids = {
                it["id"] for it in sb_items if it["id"] != "societes" and not it.get("visible", True)
            }
            # Retirer temporairement les boutons natifs (hors societes) + anciens boutons custom
            for nid, btn in list(self._nav_btns.items()):
                if nid == "societes":
                    continue
                vl.removeWidget(btn)
            for c_id, c_btn in list(self._custom_nav_btns.items()):
                vl.removeWidget(c_btn)
                c_btn.deleteLater()
                self._nav_btns.pop(c_id, None)
            self._custom_nav_btns.clear()

            # Supprimer les anciens widgets d'onglets personnalisés du stack
            for c_id, c_w in list(self._custom_tab_widgets.items()):
                self._stack.removeWidget(c_w)
                c_w.deleteLater()
            self._custom_tab_widgets.clear()

            # Insérer juste après self._section_lbl
            insert_pos = vl.indexOf(self._section_lbl) + 1
            for it in sb_items:
                nid = it["id"]
                btn = self._nav_btns.get(nid)
                if btn is None:
                    continue
                icon = it.get("icon", "")
                lbl = tr(it.get("label", nid))
                btn._icon = icon
                btn._label = lbl
                btn.set_full(self._sidebar_expanded)
                if nid != "societes":
                    from permissions_manager import can_access_tab as _can_tab_lay
                    vl.insertWidget(insert_pos, btn)
                    insert_pos += 1
                    btn.setVisible(bool(it.get("visible", True)) and _can_tab_lay(self.current_user, nid))

            # 2. Ajouter les onglets personnalisés visibles
            for ct in layout_cfg.get("custom_tabs", []):
                if not ct.get("visible", True):
                    continue
                cid = ct["id"]
                c_btn = SidebarButton(cid, ct.get("icon", "📌 "), ct.get("label", cid))
                c_btn.set_full(self._sidebar_expanded)
                c_btn.clicked.connect(lambda _c=False, nid=cid: self._nav_to(nid))
                vl.insertWidget(insert_pos, c_btn)
                insert_pos += 1
                self._custom_nav_btns[cid] = c_btn
                self._nav_btns[cid] = c_btn

                c_widget = CustomTabWidgetQt(ct, get_context_cb=self._get_custom_tab_context, parent=self)
                self._stack.addWidget(c_widget)
                self._custom_tab_widgets[cid] = c_widget

            # Si l'onglet actif a été supprimé ou masqué, revenir à Sociétés
            if self._active_nav_id not in self._nav_btns or self._active_nav_id in self._ui_hidden_nav_ids:
                self._nav_to("societes")

            # 3. Personnalisation de la fenêtre principale
            apply_window_customization(self, "MainWindow", layout_cfg)
        except Exception as e:
            logger.debug(f"apply_ui_layout: {e}")

    def _open_logs(self, mode: str = "recent"):
        try:
            from logs_about_qt import LogsViewerDialog
            if mode == "folder":
                dlg = LogsViewerDialog(self, "all")
                dlg._open_folder()
            else:
                dlg = LogsViewerDialog(self, mode)
                dlg.show()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_feedback(self):
        try:
            from compat_bridge import QtSignalBridge
            from feedback_dialog_qt import FeedbackDialogQt
            cur_mod = ""
            if hasattr(self, "_page_title") and self._page_title is not None:
                cur_mod = self._page_title.text()
            FeedbackDialogQt(
                self,
                current_module=cur_mod,
                current_user=getattr(QtSignalBridge, "current_user", None),
            ).exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_updates(self):
        from compat_bridge import require_feature
        if not require_feature("parametres", self, write=True):
            return
        try:
            from updater_qt import UpdateDialogQt
            UpdateDialogQt(self).exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_about(self):
        try:
            from logs_about_qt import AboutDialog
            AboutDialog(self).exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))  # ✅ Espace supprimé

    def _build_sidebar(self):
        sb = QWidget()
        sb.setFixedWidth(SIDEBAR_FULL)
        sb.setStyleSheet(f"background:{COLORS['sidebar_bg']};")
        vl = QVBoxLayout(sb)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        self._sidebar_layout = vl

        # Logo
        logo = QWidget()
        logo.setFixedHeight(64)
        logo.setStyleSheet(f"background:{COLORS['primary_dark']};border-bottom:1px solid rgba(255,255,255,0.1);")
        self._logo_widget = logo
        ll = QHBoxLayout(logo)
        ll.setContentsMargins(12, 0, 8, 0)
        self._logo_lbl = QLabel("📋 GestionDecl.")
        self._logo_lbl.setStyleSheet("color:white;font-size:13pt;font-weight:700;background:transparent;")
        ll.addWidget(self._logo_lbl, stretch=1)
        self._collapse_btn = QPushButton("◀")
        self._collapse_btn.setFixedSize(28, 28)
        self._collapse_btn.setStyleSheet("""
            QPushButton{background:rgba(255,255,255,0.15);color:white;border:none;border-radius:14px;padding:0;min-height:0;font-size:10pt;}
            QPushButton:hover{background:rgba(255,255,255,0.3);}""")
        self._collapse_btn.clicked.connect(self._toggle_sidebar)
        ll.addWidget(self._collapse_btn)
        vl.addWidget(logo)
        vl.addSpacing(8)

        # Bouton Sociétés
        btn_s = SidebarButton("societes", "🏢 ", "Sociétés")
        btn_s.clicked.connect(lambda: self._nav_to("societes"))
        btn_s.set_active(True)
        self._nav_btns["societes"] = btn_s
        vl.addWidget(btn_s)

        # Séparateur section
        self._section_lbl = QLabel("  DÉCLARATION")
        self._section_lbl.setStyleSheet(
            "color:rgba(255,255,255,0.4);font-size:8pt;font-weight:600;"
            "letter-spacing:1px;background:transparent;")
        self._section_lbl.setFixedHeight(28)
        vl.addWidget(self._section_lbl)

        for nav_id, icon, label in NAV_ITEMS:
            if nav_id == "societes":
                continue
            btn = SidebarButton(nav_id, icon, tr(label))
            btn.clicked.connect(lambda c=False, nid=nav_id: self._nav_to(nid))
            self._nav_btns[nav_id] = btn
            vl.addWidget(btn)

        vl.addStretch()
        from constants import APP_VERSION
        self._ver_lbl = QLabel(f"  v{APP_VERSION}")
        self._ver_lbl.setStyleSheet("color:rgba(255,255,255,0.3);font-size:8pt;background:transparent;")
        self._ver_lbl.setFixedHeight(28)
        vl.addWidget(self._ver_lbl)
        vl.addSpacing(8)
        return sb

    def _build_header(self):
        h = QWidget()
        h.setFixedHeight(52)
        self._header_widget = h
        self._refresh_header_bg()
        hl = QHBoxLayout(h)
        hl.setContentsMargins(20, 0, 20, 0)
        self._page_title = QLabel(tr("Sociétés"))
        self._page_title.setStyleSheet(
            f"color:{COLORS['primary']};font-size:14pt;font-weight:700;background:transparent;")
        hl.addWidget(self._page_title)
        hl.addStretch()

        # --- Société + navigation mois ↔ mois + total ---
        self._header_soc_lbl = QLabel("")
        self._header_soc_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']};font-size:9pt;background:transparent;")
        hl.addWidget(self._header_soc_lbl)

        hl.addSpacing(10)

        self._btn_header_prev_month = QPushButton()
        self._btn_header_prev_month.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowLeft))
        self._btn_header_prev_month.setToolTip("Mois précédent")
        self._btn_header_prev_month.setFixedSize(26, 26)
        self._btn_header_prev_month.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_header_prev_month.setEnabled(False)
        self._btn_header_prev_month.clicked.connect(lambda: self._navigate_month(-1))
        hl.addWidget(self._btn_header_prev_month)

        self._header_period_lbl = QLabel("—")
        self._header_period_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._header_period_lbl.setStyleSheet(
            f"color:{COLORS['primary']};font-size:9pt;font-weight:700;"
            "background:transparent;padding:0 6px;")
        self._header_period_lbl.setMinimumWidth(90)
        hl.addWidget(self._header_period_lbl)

        self._btn_header_next_month = QPushButton()
        self._btn_header_next_month.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowRight))
        self._btn_header_next_month.setToolTip("Mois suivant")
        self._btn_header_next_month.setFixedSize(26, 26)
        self._btn_header_next_month.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_header_next_month.setEnabled(False)
        self._btn_header_next_month.clicked.connect(lambda: self._navigate_month(1))
        hl.addWidget(self._btn_header_next_month)

        for nav_btn in (self._btn_header_prev_month, self._btn_header_next_month):
            nav_btn.setIconSize(QSize(13, 13))
            nav_btn.setStyleSheet(f"""
                QPushButton {{
                    background:{COLORS['primary_50']};
                    color:{COLORS['primary']};
                    border:1px solid {COLORS['border']};
                    border-radius:13px;
                    padding:0;
                    min-height:0;
                    font-weight:700;
                    font-size:9pt;
                }}
                QPushButton:hover {{
                    background:{COLORS['primary_light']};
                    color:white;
                }}
                QPushButton:disabled {{
                    background:transparent;
                    color:{COLORS['text_hint']};
                    border-color:{COLORS['border']};
                }}
            """)

        self._header_total_lbl = QLabel("")
        self._header_total_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']};font-size:9pt;background:transparent;")
        hl.addWidget(self._header_total_lbl)

        hl.addSpacing(10)
        
        # --- Theme Switcher ---
        self._theme_btn = QPushButton()
        self._theme_btn.setFixedSize(36, 36)
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_theme_btn_icon()
        self._theme_btn.clicked.connect(self._toggle_theme)
        self._theme_btn.setStyleSheet(f"""
            QPushButton {{
                background: {COLORS['primary_50']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 18px;
                padding: 0;
                min-height: 0;
                font-size: 14pt;
            }}
            QPushButton:hover {{
                background: {COLORS['primary_light']};
                color: white;
            }}
        """)
        hl.addWidget(self._theme_btn)

        return h

    def _refresh_header_bg(self):
        """(Re)applique le fond de la bande d'en-tête selon le thème courant.
        Comme pour la barre de menus, ce widget a son propre setStyleSheet()
        indépendant du QSS global, donc il doit être rafraîchi explicitement."""
        self._header_widget.setStyleSheet(
            f"background:{COLORS['surface']};border-bottom:1px solid {COLORS['border']};")

    def _update_theme_btn_icon(self):
        mode = config_manager.get_theme()
        icon = "🌙" if mode == "dark" else "☀️"
        self._theme_btn.setText(icon)
        self._theme_btn.setToolTip("Passer en mode " + ("Clair" if mode == "dark" else "Sombre"))
        self._theme_btn.setStyleSheet(f"""
            QPushButton {{
                background: {COLORS['primary_50']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 18px;
                padding: 0;
                min-height: 0;
                font-size: 14pt;
            }}
            QPushButton:hover {{
                background: {COLORS['primary_light']};
                color: white;
            }}
        """)

    @Slot()
    def _toggle_theme(self):
        old_mode = config_manager.get_theme()
        new_mode = "light" if old_mode == "dark" else "dark"
        config_manager.set_theme(new_mode)
        
        # Appliquer globalement
        app_inst = QApplication.instance()
        if app_inst and isinstance(app_inst, QApplication):
            apply_theme(app_inst, new_mode)
        
        # Rafraîchir l'icône, les styles locaux et tous les widgets
        self._update_theme_btn_icon()
        self._apply_global_theme_updates()
        
        # Forcer le rafraîchissement des événements
        if app_inst:
            app_inst.processEvents()

    def _apply_global_theme_updates(self):
        from theme_qt import COLORS
        # Mise à jour des styles qui ne sont pas entièrement gérés par le QSS global
        self._root_widget.setStyleSheet(f"background:{COLORS['bg']};")
        self._stack.setStyleSheet(f"background:{COLORS['bg']};")
        self._refresh_header_bg()
        self._refresh_menu_bar_style()
        self._refresh_status_bar_style()
        self._sidebar.setStyleSheet(f"background:{COLORS['sidebar_bg']}; border-right: 1px solid {COLORS['border']};")
        if hasattr(self, '_logo_widget'):
            self._logo_widget.setStyleSheet(
                f"background:{COLORS['primary_dark']};border-bottom:1px solid rgba(255,255,255,0.1);")
        self._logo_lbl.setStyleSheet("color:white; font-size:13pt; font-weight:700; background:transparent;")
        self._section_lbl.setStyleSheet(
            "color:rgba(255,255,255,0.45); font-size:8pt; font-weight:600; "
            "letter-spacing:1px; background:transparent;")
        
        # Titre de la page et étiquette d'en-tête
        self._page_title.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:14pt; font-weight:700; background:transparent;")
        self._header_soc_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; background:transparent;")
        self._header_period_lbl.setStyleSheet(
            f"color:{COLORS['primary']};font-size:9pt;font-weight:700;"
            "background:transparent;padding:0 6px;")
        self._header_total_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; background:transparent;")
        for nav_btn in (self._btn_header_prev_month, self._btn_header_next_month):
            nav_btn.setStyleSheet(f"""
                QPushButton {{
                    background:{COLORS['primary_50']};
                    color:{COLORS['primary']};
                    border:1px solid {COLORS['border']};
                    border-radius:13px;
                    padding:0;
                    min-height:0;
                    font-weight:700;
                    font-size:9pt;
                }}
                QPushButton:hover {{
                    background:{COLORS['primary_light']};
                    color:white;
                }}
                QPushButton:disabled {{
                    background:transparent;
                    color:{COLORS['text_hint']};
                    border-color:{COLORS['border']};
                }}
            """)
        
        # Mise à jour des boutons de navigation
        for btn in self._nav_btns.values():
             btn._apply_style(btn.nav_id == self._active_nav_id)
        
        # Mise à jour de la barre de statut (Status Chips)
        self._status_societe.refresh_theme()
        if hasattr(self, '_status_msg'):
             self._status_msg.setStyleSheet("color:white;background:transparent;")
        
        # ✅ Forcer le re-polish QSS récursivement sur TOUS les widgets enfants
        # (propage aussi refresh_theme() à tous les onglets sans double appel).
        refresh_all_themes(self, force_repaint=False)
        
        # Forcer le recalcul du style sur toute la fenêtre
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _build_status_bar(self):
        sb = QStatusBar()
        self._status_bar_widget = sb
        self._refresh_status_bar_style()
        self.setStatusBar(sb)
        self._status_msg = QLabel("Prêt")
        self._status_msg.setStyleSheet("color:white;background:transparent;")
        sb.addWidget(self._status_msg)
        self._btn_rec_alertes = QPushButton("")
        self._btn_rec_alertes.setVisible(False)
        self._btn_rec_alertes.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_rec_alertes.setStyleSheet(
            "QPushButton { background:#F59E0B; color:#1E293B; font-weight:700; "
            "border-radius:10px; padding:2px 10px; font-size:8.5pt; border:none; }"
            "QPushButton:hover { background:#FBBF24; }"
        )
        self._btn_rec_alertes.clicked.connect(self._open_recouvrement)
        sb.addPermanentWidget(self._btn_rec_alertes)
        sb.addPermanentWidget(QLabel(""), 1)
        self._status_societe = StatusChip("🏢 ", "—")
        sb.addPermanentWidget(self._status_societe)
        for _ in range(2):
            s = QLabel("  │   ")
            s.setStyleSheet("color:rgba(255,255,255,0.3);background:transparent;")
            sb.addPermanentWidget(s)
            if _ == 0:
                self._status_periode = StatusChip("📅 ", "—")
                sb.addPermanentWidget(self._status_periode)
        self._status_total = StatusChip("💰 ", "0.000 D", accent=True)
        sb.addPermanentWidget(self._status_total)
        sb.addPermanentWidget(QLabel("   "))

    def _refresh_status_bar_style(self):
        """(Re)applique le style de la barre de statut selon le thème courant."""
        self._status_bar_widget.setStyleSheet(f"""
            QStatusBar{{background:{COLORS['primary_dark']};color:white;
                border-top:3px solid {COLORS['accent']};font-size:9pt;padding:0 8px;}}
            QStatusBar::item{{ border:none;}}""")

    def _toggle_sidebar(self):
        if self._sidebar_expanded:
            slide_width(self._sidebar, SIDEBAR_FULL, SIDEBAR_MINI)
            self._collapse_btn.setText("▶")
            self._logo_lbl.setText("📋")
            self._section_lbl.setVisible(False)
            self._ver_lbl.setVisible(False)
            for b in self._nav_btns.values():
                b.set_full(False)
        else:
            slide_width(self._sidebar, SIDEBAR_MINI, SIDEBAR_FULL)  # ✅ Espace supprimé
            self._collapse_btn.setText("◀")
            self._logo_lbl.setText("📋 GestionDecl.")
            self._section_lbl.setVisible(True)
            self._ver_lbl.setVisible(True)
            for b in self._nav_btns.values():
                b.set_full(True)
        self._sidebar_expanded = not self._sidebar_expanded  # ✅ Espace supprimé

    def _nav_to(self, nav_id):
        from permissions_manager import can_access_tab
        if not can_access_tab(self.current_user, nav_id):
            styled_warning(
                self,
                "Accès refusé",
                "Vous n'avez pas les droits d'accès à cet onglet.\n"
                "Contactez votre administrateur.",
            )
            return
        if self._active_nav_id in self._nav_btns:
            self._nav_btns[self._active_nav_id].set_active(False)
        self._active_nav_id = nav_id
        if nav_id in self._nav_btns:
            self._nav_btns[nav_id].set_active(True)
        btn_cur = self._nav_btns.get(nav_id)
        label = getattr(btn_cur, "_label", None) or next((l for nid, _, l in NAV_ITEMS if nid == nav_id), nav_id)
        self._page_title.setText(label)
        if nav_id == "societes":
            self._stack.setCurrentIndex(0)
        elif nav_id in self._custom_tab_widgets:
            cw = self._custom_tab_widgets[nav_id]
            if hasattr(cw, "load_data"):
                cw.load_data()
            self._stack.setCurrentWidget(cw)
        else:
            tab_name = ID_TO_TAB.get(nav_id)
            if tab_name and tab_name in self._decl_widgets:
                idx = list(self._decl_widgets.keys()).index(tab_name)
                self._decl_stack.setCurrentIndex(idx)
            self._stack.setCurrentIndex(1)
        cur_w = self._stack.currentWidget()
        if cur_w:
            fade_in(cur_w, 180)

    def _connect_signals(self):  # ✅ Espace supprimé
        self.bridge.status_message.connect(self._on_status)
        self.bridge.error_occurred.connect(self._on_error)
        self.bridge.declaration_changed.connect(self._on_declaration_changed)  # ✅ Espaces supprimés
        self.bridge.data_refreshed.connect(self._on_data_refreshed)

    def _setup_shortcuts(self):
        """Raccourcis clavier globaux : Ctrl+S, Ctrl+P, F5, Escape."""
        from PySide6.QtGui import QShortcut, QKeySequence
        shortcuts = [
            ("Ctrl+S", self.save_current_declaration),
            ("Ctrl+P", self._menu_print_pdf),
            ("F5",     lambda: self.bridge.data_refreshed.emit()),
            ("F1",     self._show_help),
            ("Escape", self._on_escape),
        ]
        for key, slot in shortcuts:
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(slot)

    def _open_packs_manager(self):
        """Ouvre la configuration des Packs activables et rafraîchit menus + barre latérale à chaud."""
        from packs_dialog_qt import PacksManagerDialogQt
        is_adm = (not self.is_guest) and bool(getattr(self.current_user, "is_admin", False)) if self.current_user else (not self.is_guest)
        dlg = PacksManagerDialogQt(self, is_admin=is_adm)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.saved:
            self._build_menu_bar()
            self._apply_user_permissions()
            if getattr(self, "current_declaration", None) is not None:
                self._update_sidebar_tabs(self.current_declaration)
            self._refresh_recouvrement_alertes_badge()
            styled_info(self, "Packs mis à jour ✅", "Les modules activés ont été appliqués immédiatement.")

    def _refresh_recouvrement_alertes_badge(self):
        """Met à jour le badge proactif d'alertes Recouvrement dans la barre de statut."""
        if not hasattr(self, "_btn_rec_alertes"):
            return
        from packs_manager import PACK_RECOUVREMENT, is_pack_enabled
        if not is_pack_enabled(PACK_RECOUVREMENT):
            self._btn_rec_alertes.setVisible(False)
            return
        soc_id = self._get_active_societe_id()
        if not soc_id or not getattr(self, "db_manager", None):
            self._btn_rec_alertes.setVisible(False)
            return
        try:
            from models import DossierRecouvrement
            from recouvrement_juridique import calculer_dashboard_recouvrement, load_recouvrement_params
            seuil_s = int(load_recouvrement_params(soc_id).get("seuil_sortie_j", 3))
            with self._db_session() as session:
                dossiers = session.query(DossierRecouvrement).filter_by(societe_id=soc_id).all()
                dash = calculer_dashboard_recouvrement(dossiers, seuil_sortie_j=seuil_s)
            nb_al = len(dash.get("alertes_globales") or [])
            if nb_al > 0:
                self._btn_rec_alertes.setText(f"⚖️ {nb_al} alerte(s) Recouvrement")
                self._btn_rec_alertes.setToolTip("\n".join(dash["alertes_globales"][:8]))
                self._btn_rec_alertes.setVisible(True)
            else:
                self._btn_rec_alertes.setVisible(False)
        except Exception:
            self._btn_rec_alertes.setVisible(False)

    @Slot()
    def _open_command_palette(self):
        """Ouvre la palette globale rapide (Ctrl+K) sur Factures, Tiers, Salariés, Loyers & Recouvrement."""
        try:
            from recouvrement_p3_dialogs_qt import _GlobalCommandPaletteDialog
            dlg = _GlobalCommandPaletteDialog(self, self.db_manager, societe_id=self._get_active_societe_id())
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_action:
                mod, _target_id = dlg.selected_action
                if mod == "RECOUVREMENT":
                    self._open_recouvrement()
                elif mod == "TIERS":
                    self._open_tiers_file()
                elif mod == "PAIE":
                    self._open_paie_mensuelle()
                elif mod == "LOYERS":
                    self._open_contrats_location()
                elif mod == "FACTURES":
                    self._nav_to("factures")
        except Exception as e:
            logger.error(f"_open_command_palette: {e}", exc_info=True)

    @Slot()
    def _on_escape(self):
        """Escape : ferme les dialogs ouverts ou annule la sélection en cours."""
        focused = self.focusWidget()
        if focused:
            focused.clearFocus()

    @Slot(str)
    def _on_status(self, msg):
        self._status_msg.setText(msg)
        QTimer.singleShot(5000, lambda: self._status_msg.setText("Prêt"))  # ✅ Espace supprimé

    @Slot(str)
    def _on_error(self, msg):
        styled_critical(self, "Erreur", msg)

    def _update_sidebar_tabs(self, decl):
        """Masque/Affiche les onglets de la sidebar en fonction des taxes sélectionnées."""
        if not decl:
            return
            
        tax_sel_str = getattr(decl, 'tax_selection', '') or ''
        
        from packs_manager import is_tab_enabled_by_packs
        from permissions_manager import can_access_tab
        _hidden_nav = getattr(self, "_ui_hidden_nav_ids", set())
        if not tax_sel_str:
            # Anciennes déclarations sans sélection : respecter les droits utilisateur, les packs et le layout masqué
            for nav_id, btn in self._nav_btns.items():
                btn.setVisible(
                    can_access_tab(self.current_user, nav_id)
                    and is_tab_enabled_by_packs(nav_id)
                    and nav_id not in _hidden_nav
                )
            return

        selected = set(tax_sel_str.split(','))
        
        # Mappings des onglets vers les clés de tax_selection
        mappings = {
            'retenues': ['retenues'],
            'tfp': ['tfp', 'foprolos'],
            'dc': ['dc'],
            'tva': ['tva'],
            'autres': ['autres_ca', 'timbre'],
            'municipales': ['tcl', 'hotel', 'licence']
        }

        from packs_manager import is_tab_enabled_by_packs
        from permissions_manager import can_access_tab
        for nav_id, btn in self._nav_btns.items():
            user_ok = can_access_tab(self.current_user, nav_id) and is_tab_enabled_by_packs(nav_id)
            if nav_id in mappings:
                # Visible si autorisé par les droits utilisateur ET au moins une des taxes est sélectionnée
                is_visible = user_ok and any(tax in selected for tax in mappings[nav_id])
                btn.setVisible(is_visible)
            else:
                # "societes", "factures", "recap" : visibles uniquement si autorisés par les droits
                btn.setVisible(user_ok)

        # Si l'onglet actuellement actif est caché, basculer sur le premier onglet autorisé visible
        active_btn = self._nav_btns.get(self._active_nav_id)
        if active_btn and not active_btn.isVisible():
            fallback_tab = next(
                (nid for nid, _, _ in NAV_ITEMS
                 if can_access_tab(self.current_user, nid)
                 and self._nav_btns.get(nid) and self._nav_btns[nid].isVisible()),
                None,
            )
            if fallback_tab:
                self._nav_to(fallback_tab)

    @Slot(int)
    def _on_declaration_changed(self, decl_id):
        if getattr(self, "_loading_declaration", False):
            logger.debug(f"_on_declaration_changed: ré-entrée ignorée pour ID={decl_id}")
            return
        self._loading_declaration = True
        logger.info(f"_on_declaration_changed: ID={decl_id}")
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload
            logger.info(f"_on_declaration_changed: Querying DB for decl {decl_id}")
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                    .options(
                        joinedload(DeclarationMensuelle.societe),
                        joinedload(DeclarationMensuelle.tfp),
                        joinedload(DeclarationMensuelle.foprolos),
                        joinedload(DeclarationMensuelle.tva),
                        joinedload(DeclarationMensuelle.droit_consommation),
                        joinedload(DeclarationMensuelle.taxes_municipales),
                        selectinload(DeclarationMensuelle.retenue_source),
                        selectinload(DeclarationMensuelle.autres_taxes_ca),
                        selectinload(DeclarationMensuelle.factures_vente),
                        selectinload(DeclarationMensuelle.factures_achat),
                    ).filter_by(id=decl_id).first())
                logger.info(f"_on_declaration_changed: Declaration found = {decl is not None}")
                if decl:
                    from permissions_manager import can_access_societe
                    if not can_access_societe(self.current_user, decl.societe_id):
                        logger.warning(
                            f"_on_declaration_changed: accès dossier refusé (decl_id={decl_id}, societe_id={decl.societe_id})"
                        )
                        styled_warning(
                            self,
                            "Accès refusé",
                            "Vous n'avez pas l'autorisation d'accéder au dossier de cette déclaration.",
                        )
                        return
                    is_new_decl = (not self.current_declaration or self.current_declaration.id != decl_id)
                    self.current_declaration = decl
                    self.current_societe = decl.societe
                    
                    # Recalculer le montant total pour garantir la synchronisation parfaite
                    calc_total = decl.calculate_total()
                    if abs((decl.montant_total or 0.0) - calc_total) > 0.0001:
                        decl.montant_total = calc_total
                        try:
                            session.commit()
                        except Exception as e:
                            logger.warning(f"Erreur commit sync montant_total: {e}")
                    
                    self._update_status_bar(decl)
                    self._update_sidebar_tabs(decl)
                    logger.info(f"_on_declaration_changed: Emitting declaration_loaded for {decl.id}")
                    self.declaration_loaded.emit(decl)
                    if is_new_decl:
                        from permissions_manager import can_access_tab
                        first_visible = None
                        for nav_id, _, _ in NAV_ITEMS:
                            if nav_id == "societes":
                                continue
                            if (
                                can_access_tab(self.current_user, nav_id)
                                and self._nav_btns.get(nav_id)
                                and self._nav_btns[nav_id].isVisible()
                            ):
                                first_visible = nav_id
                                break
                        if first_visible:
                            self._nav_to(first_visible)
            logger.info("_on_declaration_changed: Session closed")
        except Exception as e:
            logger.error(f"_on_declaration_changed: {e}", exc_info=True)
        finally:
            self._loading_declaration = False

    @Slot()
    def _menu_print_pdf(self):
        if not self.current_declaration:
            self.bridge.status_message.emit("Aucune déclaration chargée")
            return
        try:
            from export_pdf import print_preview_pdf
            self.bridge.status_message.emit("Aperçu avant impression en cours...")
            success = print_preview_pdf(self, self.current_declaration, self.db_manager)
            if success:
                self.bridge.status_message.emit("Aperçu généré avec succès ✅")
            else:
                self.bridge.status_message.emit("Aperçu ignoré ou problème ❌")
        except Exception as e:
            logger.error(f"Erreur _menu_print_pdf: {e}")
            styled_critical(self, "Erreur", str(e))

    def _navigate_month(self, delta: int):
        """Navigue vers la déclaration du mois précédent (-1) ou suivant (+1)
        pour la société courante. Propose la création si elle n'existe pas."""
        if not self.current_declaration or not self.current_societe:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        mois, annee = self.current_declaration.mois, self.current_declaration.annee
        mois += delta
        while mois < 1:
            mois += 12
            annee -= 1
        while mois > 12:
            mois -= 12
            annee += 1

        try:
            from constants import MOIS_NOMS
            label = f"{MOIS_NOMS.get(mois, mois)} {annee}"
        except ImportError:
            label = f"{mois:02d}/{annee}"

        try:
            from models import DeclarationMensuelle, TypeDeclaration
            from permissions_manager import can_write as _can_write_nav
            societe_id = self.current_societe.id
            tax_selection = self.current_declaration.tax_selection
            with self._db_session() as session:
                decls_m = (session.query(DeclarationMensuelle)
                           .filter_by(societe_id=societe_id, mois=mois, annee=annee)
                           .all())
                decl = max(
                    decls_m,
                    key=lambda d: (
                        1 if d.type_declaration == TypeDeclaration.RECTIFICATIVE else 0,
                        int(d.numero_rectification or 0),
                        int(d.id or 0),
                    ),
                ) if decls_m else None
                decl_id = decl.id if decl else None

            if decl_id:
                self.bridge.declaration_changed.emit(decl_id)
                self.show_status(f"📅 Déclaration {label} chargée", 3000)
                return

            # Aucune déclaration pour ce mois
            if self.is_guest or not _can_write_nav(self.current_user):
                self.show_status(f"Aucune déclaration pour {label}", 4000)
                return

            if QMessageBox.question(
                self, "Nouvelle déclaration",
                f"Aucune déclaration n'existe pour {label}.\n\nLa créer maintenant ?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            ) != QMessageBox.StandardButton.Yes:
                self.show_status(f"Aucune déclaration pour {label}", 4000)
                return

            # Ouvrir la fenêtre standard de sélection des rubriques à déclarer
            # (la même que pour « Nouvelle déclaration » depuis l'onglet Sociétés),
            # pré-remplie avec le mois/année cible et la même sélection de taxes
            # que la déclaration d'origine — modifiable par l'utilisateur avant création.
            from tabs_qt.societes_tab_qt import NewDeclarationDialog
            taxes_preset = set(tax_selection.split(",")) if tax_selection else None
            dlg = NewDeclarationDialog(self, self.db_manager, societe_id,
                                       mois=mois, annee=annee,
                                       taxes_preset=taxes_preset)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.created_id:
                self.show_status(f"Création annulée pour {label}", 4000)
                return

            new_id = dlg.created_id
            self.bridge.declaration_changed.emit(new_id)
            self.show_status(f"✅ Déclaration {label} créée", 3000)

            # Rafraîchir immédiatement la liste des déclarations dans l'onglet
            # Sociétés, sans attendre une réouverture manuelle de la société.
            try:
                soc_tab = self._societes_placeholder
                if hasattr(soc_tab, "refresh_current_selection"):
                    soc_tab.refresh_current_selection()
            except Exception as e:
                logger.debug(f"_navigate_month: refresh onglet Sociétés échoué: {e}")
        except Exception as e:
            logger.error(f"_navigate_month: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def save_current_declaration(self):
        """Moteur de sauvegarde globale : parcourt tous les widgets d'onglets."""
        if not self.current_declaration:
            return
        if not self._require_write():
            return
        from models import StatutDeclaration
        if getattr(self.current_declaration, "statut", None) in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(
                self,
                "Déclaration verrouillée",
                "Cette déclaration est déjà validée ou payée et ne peut plus être modifiée.\n"
                "Créez une déclaration rectificative pour apporter des corrections.",
            )
            return

        self.bridge.status_message.emit("Sauvegarde en cours...")
        success_count = 0
        total_tabs = 0

        # Parcourir tous les widgets d'onglets chargés (en respectant les droits L/É par onglet)
        from permissions_manager import can_write_tab
        _tab_name_to_id = {v: k for k, v in ID_TO_TAB.items()}
        for name, widget in self._decl_widgets.items():
            tid = _tab_name_to_id.get(name)
            if tid and not can_write_tab(self.current_user, tid):
                continue
            if hasattr(widget, "save_data"):
                total_tabs += 1
                try:
                    if widget.save_data():
                        success_count += 1
                except Exception as e:
                    logger.error(f"Erreur sauvegarde onglet {name}: {e}")

        # Certains widgets ne sont pas dans _decl_widgets mais sont accessibles via le bridge ou des références directes
        # On peut aussi émettre un signal global pour que les widgets s'auto-sauvegardent
        # Mais l'approche directe est plus sûre ici.

        # Recalculer et persister le montant_total global de la déclaration
        if self.current_declaration:
            try:
                with self._db_session() as session:
                    from models import DeclarationMensuelle
                    dm = session.query(DeclarationMensuelle).filter_by(id=self.current_declaration.id).first()
                    if dm:
                        tot = dm.calculate_total()
                        dm.montant_total = tot
                        self.current_declaration.montant_total = tot
                        self._update_status_bar(self.current_declaration)
            except Exception as e:
                logger.error(f"Erreur recalcul total déclaration: {e}")

        self.bridge.status_message.emit(f"Sauvegarde terminée ({success_count}/{total_tabs} sections)")
        # Optionnel: on rafraîchit les KPIs du récap
        self.bridge.data_refreshed.emit()

    @Slot()
    def _on_data_refreshed(self):
        if self.current_declaration and not getattr(self, "_loading_declaration", False):
            self._on_declaration_changed(self.current_declaration.id)

    def _update_status_bar(self, decl):
        try:
            from constants import MOIS_NOMS
        except ImportError:
            MOIS_NOMS = {}
        soc = decl.societe.raison_sociale if decl.societe else "—"
        mois = MOIS_NOMS.get(decl.mois, str(decl.mois))
        total = decl.calculate_total() if hasattr(decl, 'calculate_total') else (decl.montant_total or 0)
        self._status_societe.set_value(soc[:28])
        self._refresh_recouvrement_alertes_badge()
        self._status_periode.set_value(f"{mois} {decl.annee}")
        self._status_total.set_value(f"{total:.3f} D")
        self._header_soc_lbl.setText(soc)
        self._header_period_lbl.setText(f"{mois} {decl.annee}")
        self._header_total_lbl.setText(f"· {total:.3f} D")
        self._btn_header_prev_month.setEnabled(True)
        self._btn_header_next_month.setEnabled(True)

    def set_tab_widget(self, tab_name, widget):
        """Définit tab widget."""
        if tab_name == "Sociétés":
            old = self._societes_placeholder
            idx = self._stack.indexOf(old)
            is_current = (self._stack.currentWidget() == old)
            self._stack.removeWidget(old)
            self._stack.insertWidget(idx, widget)
            self._societes_placeholder = widget
            self.societes_tab = widget
            if is_current:
                self._stack.setCurrentWidget(widget)
            old.deleteLater()
            return
        if tab_name not in self._decl_widgets:
            logger.warning(f"Tab inconnu : {tab_name}"); return
        old = self._decl_widgets[tab_name]
        idx = self._decl_stack.indexOf(old)
        is_current = (self._decl_stack.currentWidget() == old)
        self._decl_stack.removeWidget(old)
        self._decl_stack.insertWidget(idx, widget)
        self._decl_widgets[tab_name] = widget
        if is_current:
            self._decl_stack.setCurrentWidget(widget)
        old.deleteLater()

    def show_status(self, msg, timeout_ms=4000):
        """Affiche le widget."""
        self._status_msg.setText(msg)
        if timeout_ms:
            QTimer.singleShot(timeout_ms, lambda: self._status_msg.setText("Prêt"))

    def closeEvent(self, event):
        """Ferme le dialog."""
        from PySide6.QtWidgets import QMessageBox
        r = QMessageBox.question(self, "Quitter", "Voulez-vous quitter ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            # Auto-sauvegarde .gdbackup v2.1 à la fermeture si activée
            try:
                from config_manager import get_auto_backup_config
                ab_cfg = get_auto_backup_config()
                if ab_cfg["enabled"] and ab_cfg["on_close"] and ab_cfg["folder"]:
                    from societe_backup_manager import run_auto_backup_all_societes
                    run_auto_backup_all_societes(
                        self.db_manager, ab_cfg["folder"], keep_last=ab_cfg["keep_last"]
                    )
            except Exception as _ab_e:
                logger.warning(f"closeEvent auto_backup: {_ab_e}")
            # Détacher proprement le thread de vérification des mises à jour s'il tourne encore
            try:
                bg_thr = getattr(self, "_bg_update_thread", None)
                if bg_thr is not None and bg_thr.isRunning():
                    bg_thr.setParent(None)
                    from updater_qt import _ORPHAN_THREADS
                    _ORPHAN_THREADS.append(bg_thr)
                    bg_thr.finished.connect(
                        lambda t=bg_thr: _ORPHAN_THREADS.remove(t) if t in _ORPHAN_THREADS else None
                    )
                    bg_thr.quit()
            except Exception as _te:
                logger.debug(f"closeEvent detach _bg_update_thread: {_te}")
            try:
                from config_manager import set_last_opened_module
                set_last_opened_module("complet", getattr(self.current_user, "username", None))
            except Exception:
                pass
            try:
                from audit_journal import log_user_transaction
                u_name = getattr(self.current_user, "username", None) or "invité"
                log_user_transaction(
                    self.db_manager,
                    action="DECONNEXION",
                    module="Session",
                    summary=f"Fermeture de session ({u_name})",
                )
            except Exception:
                pass
            event.accept()
        else:
            event.ignore()