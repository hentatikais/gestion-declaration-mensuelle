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
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QStackedWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFrame, QStatusBar,
    QApplication, QDialog, QMessageBox, QStyle
)
from PySide6.QtCore import Qt, Signal, Slot, QTimer, QSize
from PySide6.QtGui import QAction
from compat_bridge import QtSignalBridge, QtDBManager
from theme_qt import COLORS, fade_in, slide_width, apply_theme, refresh_all_themes
import config_manager
from i18n import tr, set_language, get_language, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)  # ✅ Correction 2

NAV_ITEMS = [
    ("societes", "🏢 ", "Sociétés"),
    ("contrats", "📄 ", "Contrats Location"),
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
    "contrats": "Contrats de location",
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
        "Contrats de location", "Retenues à la source", "TFP / FOPROLOS", "Droit de consommation",
        "TVA", "Autres taxes CA", "Factures", "Taxes municipales", "Récapitulatif",
    ]

    def __init__(self, db_manager, settings_manager=None, current_user=None, parent=None):
        super().__init__(parent)
        self.db_manager = QtDBManager(db_manager)
        self.settings_manager = settings_manager
        self.current_user = current_user
        self.bridge = QtSignalBridge.instance()
        self.bridge.current_user = current_user  # 🔒 exposé globalement pour require_write() des onglets
        self.current_declaration = None
        self.current_societe = None
        self._sidebar_expanded = True
        self._nav_btns: dict = {}
        self._active_nav_id = "societes"
        self._decl_widgets: dict = {}
        self._build_window()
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
        Vérifie que l'utilisateur a le droit d'écriture.
        Affiche un avertissement et retourne False si c'est un invité.
        """
        if self.is_guest:
            styled_warning(
                self, "Accès refusé — Mode lecture seule",
                "Vous êtes connecté en mode invité.\n"
                "Cette action nécessite un compte utilisateur.\n\n"
                "Contactez votre administrateur."
            )
            return False
        return True

    def _build_window(self):
        self.setWindowTitle("GestionDeclarations v5.0")
        self.resize(1440, 900)
        self.setMinimumSize(1024, 700)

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

        # ── Bannière mode invité ───────────────────────────────────────────
        if getattr(self.current_user, 'role', None) == 'guest':
            guest_banner = QLabel(
                "👁  MODE LECTURE SEULE — Connecté en tant qu'invité. "
                "Aucune modification n'est autorisée."
            )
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

    def _build_menu_bar(self):
        """Barre de menus Qt (Fichier, Déclaration, Paramètres, Aide)."""
        # QAction importé au niveau module
        mb = self.menuBar()
        mb.clear()
        mb.setNativeMenuBar(False)
        self._menu_bar = mb
        self._refresh_menu_bar_style()

        def act(label, slot, shortcut=""):
            """Crée une QAction traduite avec le texte et le raccourci donnés."""
            a = QAction(tr(label), self)
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            return a

        # ── Fichier ───────────────────────────────────────────────────────
        m_file = mb.addMenu(tr("Fichier"))
        m_file.addAction(act("Exporter CSV comptable", self._open_export_widget, "Ctrl+E"))
        m_file.addAction(act("📤 Exporter TEJ XML (Retenues)", self._export_tej_xml))
        m_file.addAction(act("Rapport annuel Excel", self._open_annual_report))
        m_file.addSeparator()
        m_file.addAction(act("Imprimer PDF (Ctrl+P)", self._menu_print_pdf, "Ctrl+P"))
        m_file.addSeparator()
        m_file.addAction(act("📥 Importer Excel (DM)", self._open_import_excel))
        m_file.addAction(act("📥 Importer Classeur1 ventes", self._open_import_excel))
        m_file.addAction(act("📥 Charger taxes depuis Excel", self._charger_taxes_depuis_excel))
        m_file.addSeparator()
        m_file.addAction(act("Quitter", self.close, "Ctrl+Q"))

        # Détermination des droits une seule fois
        guest    = self.is_guest
        is_admin = (
            hasattr(self.current_user, 'is_admin') and self.current_user.is_admin
        ) if self.current_user else False

        def rw_act(label, slot, shortcut=""):
            """Action active seulement si l'utilisateur a le droit d'écriture."""
            a = act(label, slot, shortcut)
            if guest:
                a.setEnabled(False)
                a.setToolTip("Non disponible en mode lecture seule")
            return a

        # ── Déclaration ────────────────────────────────────────────────────
        m_decl = mb.addMenu(tr("Déclaration"))
        m_decl.addAction(act("Recalculer (F5)",
                              lambda: self.bridge.data_refreshed.emit(), "F5"))
        m_decl.addSeparator()
        m_decl.addAction(rw_act("Sauvegarder (Ctrl+S)", self.save_current_declaration, "Ctrl+S"))
        m_decl.addAction(rw_act("Valider déclaration", self._menu_validate))
        m_decl.addAction(rw_act("Enregistrer paiement", self._menu_pay))
        m_decl.addAction(rw_act("Créer rectificative", self._menu_rectify))
        m_decl.addSeparator()
        m_decl.addAction(rw_act("Type de déclaration…", self._select_type_declaration))
        m_decl.addAction(rw_act("Taxes applicables…", self._show_tax_selection_dialog))
        m_decl.addSeparator()
        m_decl.addAction(rw_act("Init retenues par défaut", self._init_default_retenues))
        m_decl.addAction(rw_act("Init taxes CA par défaut", self._init_default_autres_taxes))
        m_decl.addSeparator()
        m_decl.addAction(act("📅 Calendrier des échéances fiscales…", self._open_echeances_fiscales))
        m_decl.addAction(act("📊 Tableau de bord annuel…", self._open_dashboard_annuel))
        m_decl.addAction(act("🔍 Recherche globale factures (Ctrl+F)", self._open_global_search, "Ctrl+F"))
        m_decl.addAction(rw_act("⏭️ Préparer mois suivant…", self._prepare_next_month))

        # ── Bénéficiaires (lecture autorisée) ─────────────────────────────
        m_ben = mb.addMenu(tr("Bénéficiaires"))
        m_ben.addAction(act("Recherche avancée", self._open_beneficiaires))
        m_ben.addAction(act("Fiche bénéficiaire PDF", lambda: self._generate_etats_retenues("fiche")))
        m_ben.addAction(act("État global retenues PDF", lambda: self._generate_etats_retenues("global")))
        m_ben.addAction(act("État annuel retenues PDF", lambda: self._generate_etats_retenues("annuel")))
        m_ben.addSeparator()
        m_ben.addAction(act("📋  Déclaration Employeur (template officiel)", self._generate_dec_employeur))

        # ── Fichier Tiers ──────────────────────────────────────────────────
        m_tiers = mb.addMenu(tr("📁 Tiers"))
        m_tiers.addAction(act("Tous les tiers (Ctrl+T)", self._open_tiers_file, "Ctrl+T"))
        m_tiers.addAction(act("Fournisseurs", lambda: self._open_tiers_file("fournisseur")))
        m_tiers.addAction(act("Clients", lambda: self._open_tiers_file("client")))
        m_tiers.addAction(act("Salariés", lambda: self._open_tiers_file("salarie")))
        m_tiers.addSeparator()
        m_tiers.addAction(rw_act("⚡ Fusionner doublons auto", self._merge_all_tiers_duplicates))
        m_tiers.addAction(act("⚠️ Factures sans tiers...", self._open_factures_sans_tiers))

        # ── Paramètres ─────────────────────────────────────────────────────
        m_set = mb.addMenu(tr("Paramètres"))
        m_set.addAction(rw_act("Paramètres application", self._open_settings))

        # Sous-menu Langue (FR / AR / EN)
        m_lang = m_set.addMenu(tr("🌐 Langue / اللغة / Language"))
        cur_lang = get_language()
        for code, lbl in SUPPORTED_LANGUAGES:
            a_lang = QAction(lbl, self)
            a_lang.setCheckable(True)
            a_lang.setChecked(code == cur_lang)
            a_lang.triggered.connect(lambda checked=False, c=code: self._change_language(c))
            m_lang.addAction(a_lang)

        m_set.addSeparator()
        m_set.addAction(rw_act("Sauvegarder société", self._backup_societe))
        m_set.addAction(rw_act("Restaurer société", self._restore_societe))

        # ── Utilisateurs ───────────────────────────────────────────────────
        m_users = mb.addMenu(tr("Utilisateurs"))
        act_users = act("Gérer les utilisateurs", self._open_users_management)
        if not is_admin or guest:
            act_users.setEnabled(False)
            act_users.setToolTip("Réservé aux administrateurs")
        m_users.addAction(act_users)
        act_stats = act("Statistiques utilisateurs", self._user_statistics)
        if not is_admin or guest:
            act_stats.setEnabled(False)
        m_users.addAction(act_stats)
        m_users.addSeparator()
        act_pwd = act("Changer mon mot de passe", self._change_my_password)
        if guest:
            act_pwd.setEnabled(False)
            act_pwd.setToolTip("Non disponible en mode invité")
        m_users.addAction(act_pwd)

        # ── Outils ────────────────────────────────────────────────────────
        m_tools = mb.addMenu(tr("Outils"))
        m_tools.addAction(act("Voir les erreurs", lambda: self._open_logs("errors")))
        m_tools.addAction(act("Logs récents", lambda: self._open_logs("recent")))
        m_tools.addAction(act("Ouvrir dossier logs", lambda: self._open_logs("folder")))
        m_tools.addSeparator()
        m_tools.addAction(act("🎯  Éditeur coordonnées PDF", self._open_coords_editor))

        # ── Aide ──────────────────────────────────────────────────────────
        m_help = mb.addMenu("Aide")
        m_help.addAction(act("📖  Guide d'utilisation", self._show_help, "F1"))
        m_help.addSeparator()
        m_help.addAction(act("À propos", self._open_about))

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
                border:1px solid {COLORS['border']};
                border-radius:6px;
                padding:4px;
            }}
            QMenu::item {{
                padding:6px 20px;
                border-radius:4px;
            }}
            QMenu::item:selected {{
                background:{COLORS['primary_50']};
                color:{COLORS['primary']};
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

    def _menu_validate(self):
        if not self._require_write(): return
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        try:
            from workflow_dialogs_qt import ValidationDialog
            dlg = ValidationDialog(self, self.db_manager, self.current_declaration)
            if dlg.exec():
                self.bridge.declaration_changed.emit(self.current_declaration.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _menu_pay(self):
        if not self._require_write(): return
        if not self.current_declaration:
            return
        try:
            from workflow_dialogs_qt import PaiementDialog
            dlg = PaiementDialog(self, self.db_manager, self.current_declaration)
            if dlg.exec():
                self.bridge.declaration_changed.emit(self.current_declaration.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _menu_rectify(self):
        if not self._require_write(): return
        if not self.current_declaration:
            return
        try:
            from workflow_dialogs_qt import RectificativeDialog
            dlg = RectificativeDialog(self, self.db_manager, self.current_declaration)  # ✅ Espaces supprimés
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
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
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
            decl_id = self.current_declaration.id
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
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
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
        current_type = self.current_declaration.type_declaration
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
                    id=self.current_declaration.id).first()
                if decl:
                    decl.type_declaration = selected
                    self.bridge.declaration_changed.emit(self.current_declaration.id)
                    self.show_status(f"Type mis à jour : {selected.name}", 3000)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Initialisation retenues par défaut ────────────────────────────────────

    def _init_default_retenues(self):
        """Initialise les codes de retenues à la source par défaut."""
        logger.info("_init_default_retenues: initialisation")
        if not self._require_write():
            return
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if QMessageBox.question(
            self, "Initialiser retenues",
            "Ajouter les codes de retenues standards (1-49) s'ils sont absents ?\n"
            "Les retenues existantes ne seront pas modifiées.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        from constants import CODES_RETENUES as _CR_all
        DEFAULT_RETENUES = list(_CR_all.items())  # 49 codes officiels DGI
        try:
            from models import RetenueSource
            with self._db_session() as session:
                existing_codes = {r.code for r in session.query(RetenueSource).filter_by(
                    declaration_id=self.current_declaration.id).all()}
                added = 0
                for code, intitule in DEFAULT_RETENUES:
                    if code not in existing_codes:
                        r = RetenueSource(
                            declaration_id=self.current_declaration.id,
                            code=code, intitule=intitule,
                            assiette=0, taux=0, montant=0)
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
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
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
                    declaration_id=self.current_declaration.id).all()}
                added = 0
                for code, (intitule, taux, unite) in sorted(CODES_AUTRES_TAXES.items()):
                    if code not in existing_codes:
                        t = AutresTaxesCA(
                            declaration_id=self.current_declaration.id,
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
        if not self.current_declaration:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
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
            sel = self.current_declaration.tax_selection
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
                    id=self.current_declaration.id).first()
                if decl:
                    decl.tax_selection = ",".join(selected_keys)
                    self.show_status(f"✅ {len(selected_keys)} taxes sélectionnées", 3000)
                    self.bridge.declaration_changed.emit(decl.id)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Statistiques utilisateurs ──────────────────────────────────────────────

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
        """Affiche le guide d'utilisation détaillé de l'application."""
        logger.info("_show_help: ouverture guide")
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QDialogButtonBox, QScrollArea, QWidget
        dlg = QDialog(self)
        dlg.setWindowTitle("📖  Guide d'utilisation — GestionDéclarations v5.0")
        dlg.setMinimumSize(820, 640)
        dlg.resize(920, 720)
        vl = QVBoxLayout(dlg)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner_vl = QVBoxLayout(inner)
        inner_vl.setContentsMargins(16, 16, 16, 16)

        HELP_TEXT = """
<div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; line-height: 1.5; color: #202124;">

<h2 style="color: #1a73e8; margin-top: 0; padding-bottom: 8px; border-bottom: 2px solid #1a73e8;">
    📋 Guide d'utilisation Complet — GestionDéclarations v5.0
</h2>

<p style="font-size: 10.5pt; color: #5f6368;">
    Ce guide récapitule toutes les fonctionnalités de l'application : gestion des sociétés, déclarations fiscales mensuelles,
    facturation, exports comptables, sauvegardes intégrales et génération des certificats de retenue conformes à la plateforme officielle <b>TEJ</b> (DGI Tunisie).
</p>

<!-- SOMMAIRE RAPIDE -->
<div style="background: #f8f9fa; border: 1px solid #dadce0; border-radius: 8px; padding: 12px 16px; margin: 12px 0 18px 0;">
    <b style="color: #1a73e8;">📑 Sommaire thématique :</b><br/>
    <span style="font-size: 9.5pt;">
    1. <a href="#societes" style="color:#1557b0; text-decoration:none;">Gestion des Sociétés & Sauvegardes Complètes</a> &bull;
    2. <a href="#cycle" style="color:#1557b0; text-decoration:none;">Cycle de Vie d'une Déclaration & Navigation</a> &bull;
    3. <a href="#factures" style="color:#1557b0; text-decoration:none;">Factures (Achats/Ventes) & Sage 100</a> &bull;
    4. <a href="#tej" style="color:#1557b0; text-decoration:none;">Module TEJ & Retenues Mois Précédents</a> &bull;
    5. <a href="#taxes" style="color:#1557b0; text-decoration:none;">TVA, Retenues, TFP, TCL & Marge Brute</a> &bull;
    6. <a href="#exports" style="color:#1557b0; text-decoration:none;">Exports & Impression PDF Officiel</a> &bull;
    7. <a href="#raccourcis" style="color:#1557b0; text-decoration:none;">Raccourcis Clavier & Paramètres</a>
    </span>
</div>

<!-- SECTION 1 : SOCIETES & BACKUP -->
<a name="societes"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    🏢 1. Gestion des Sociétés & Sauvegardes Intégrales (.gdbackup)
</h3>
<ul>
    <li><b>Sélection et Fiches Sociétés :</b> Cliquez sur <b>Sociétés</b> dans la barre latérale pour afficher la liste de vos entreprises, leurs matricules fiscaux et leurs régimes. Utilisez <b>➕ Nouvelle société</b> pour créer une nouvelle fiche.</li>
    <li><b>Sauvegarde Complète (.gdbackup) :</b>
        Depuis l'onglet Sociétés (bouton <b>💾 Exporter</b>) ou via <i>Paramètres &rarr; Sauvegarder</i>, vous pouvez exporter l'intégralité du dossier d'une société dans un fichier sécurisé <code>.gdbackup</code>. Cette sauvegarde contient : la fiche société, toutes ses déclarations mensuelles historiques, toutes les rubriques fiscales, l'ensemble des factures de vente et d'achat, ainsi que le répertoire complet des tiers (fournisseurs/clients).
    </li>
    <li><b>Restauration Intelligente (SQLite & PostgreSQL) :</b>
        Le bouton <b>📥 Importer</b> inspecte le fichier et vérifie si le matricule fiscal existe déjà en base :
        <ul>
            <li><i>Société inexistante :</i> Restauration directe et intégrale de toutes les données.</li>
            <li><i>Société existante (Détection de conflit) :</i> Vous avez le choix entre <b>Remplacer</b> (mise à jour complète avec purge propre en cascade) ou <b>Créer une copie</b> (duplication propre sous un matricule fiscal et nom distincts sans altérer l'original).</li>
        </ul>
    </li>
</ul>

<!-- SECTION 2 : CYCLE DE VIE & NAVIGATION -->
<a name="cycle"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    📄 2. Cycle de Vie d'une Déclaration & Navigation Mois à Mois
</h3>
<ol>
    <li><b>Création d'une déclaration :</b> Bouton <b>➕ Nouvelle déclaration</b> dans la fiche société. Choisissez le mois/année et cochez les rubriques de taxes applicables (TVA, Retenues, TFP/FOPROLOS, TCL, Droit de consommation, Autres taxes). Seuls les onglets des rubriques sélectionnées s'afficheront dans la barre latérale.</li>
    <li><b>Navigation rapide mois à mois :</b>
        Les flèches <b>◀ ▶</b> dans l'en-tête supérieur vous permettent de basculer instantanément vers le mois précédent ou suivant pour la même société. Si la déclaration ciblée n'existe pas encore, l'application propose de la créer immédiatement, pré-remplie avec les rubriques du mois précédent.
    </li>
    <li><b>Les 4 Statuts :</b>
        <ul>
            <li><b>BROUILLON :</b> Saisie libre et imports modifiables. Sauvegardez à tout moment avec <kbd>Ctrl+S</kbd>.</li>
            <li><b>VALIDEE :</b> Déclaration arrêtée et verrouillée (Menu <i>Déclaration &rarr; Valider</i>).</li>
            <li><b>PAYEE :</b> Saisie de la date de règlement, quittance et moyen de paiement.</li>
            <li><b>RECTIFICATIVE :</b> En cas d'erreur découverte après validation, utilisez <i>Déclaration &rarr; Créer rectificative</i> pour générer une déclaration corrective liée.</li>
        </ul>
    </li>
</ol>

<!-- SECTION 3 : FACTURES & SAGE 100 -->
<a name="factures"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    🧾 3. Factures (Achats & Ventes) & Export Comptable Sage 100
</h3>
<ul>
    <li><b>Saisie et Import Excel / Classeur1 :</b>
        Vous pouvez saisir les factures unitairement ou importer directement un fichier Excel de ventes ou d'achats via le bouton <b>Importer Excel</b>. L'application détecte automatiquement les colonnes, applique les taux de TVA et ordonne rigoureusement les factures de façon chronologique.
    </li>
    <li><b>Tiers (Fournisseurs / Clients) :</b>
        Recherche par nom, matricule fiscal ou CIN. Prise en charge des avoirs d'achat et outil de fusion de tiers en doublon.
    </li>
    <li><b>Export Comptable Sage 100 (DME) :</b>
        Dans l'onglet Factures (section Ventes), le bouton <b>💾 Sage 100</b> génère un fichier texte normalisé (Windows-1252) prêt pour l'intégration dans Sage 100.
        <br/>
        <i>Important :</i> La configuration des comptes comptables (journal, compte client, compte tiers, comptes de vente et TVA par taux, timbre) est <b>mémorisée spécifiquement par société</b> d'un mois sur l'autre.
    </li>
</ul>

<!-- SECTION 4 : MODULE TEJ -->
<a name="tej"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    🌐 4. Module TEJ & Certificats de Retenue à la Source (Plateforme DGI)
</h3>
<p>
    Accessible via le bouton <b>🌐 Export TEJ</b> dans l'onglet Factures ou Retenues, ce module génère les fichiers XML officiels conformes au cahier des charges de la plateforme <b>TEJ</b> de la DGI tunisienne :
</p>
<ul>
    <li><b>⏮️ Factures des mois précédents sans retenue :</b>
        En cochant la case <i>"Inclure les factures des mois précédents dont la retenue à la source n'a pas été faite"</i>, le système recherche automatiquement toutes les factures d'achat antérieures non certifiées et non retenues de la société. Elles sont identifiées par un badge visuel <code>⏮️ Préc. (MM/AAAA)</code>.
    </li>
    <li><b>🔎 Filtrage multicritère en temps réel :</b>
        Une barre de recherche instantanée permet de filtrer en direct le tableau sur le <b>Nom du fournisseur</b>, le <b>Matricule Fiscal</b>, le <b>CIN</b>, le <b>N° de facture</b>, la <b>Date</b> ou la <b>Période</b>.
    </li>
    <li><b>⚡ Seuil légal de 1 000 DT TTC :</b>
        Bouton d'action rapide permettant de cocher en un clic toutes les factures atteignant ou dépassant le seuil légal de 1 000 DT TTC (en respectant les filtres de recherche actifs).
    </li>
    <li><b>Assujettissement Fournisseur & Taux :</b>
        Le statut assujetti et le taux proviennent de la fiche du tiers fournisseur (ou 1.5% Case 32 par défaut). Vous pouvez également modifier le taux directement dans la colonne éditable du tableau pour chaque facture.
    </li>
    <li><b>Synchronisation avec la Déclaration Mensuelle :</b>
        Lors de la validation, les factures sélectionnées sont automatiquement injectées dans l'onglet <b>Retenue à la source</b> (création des lignes et détails bénéficiaires) et marquées dans la base pour ne plus jamais être reproposées comme non retenues.
    </li>
    <li><b>Numéro de confirmation TEJ :</b>
        Possibilité d'enregistrer le numéro officiel d'accusé de réception TEJ retourné par le portail fiscal.
    </li>
</ul>

<!-- SECTION 5 : TAXES & MARGE BRUTE -->
<a name="taxes"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    📊 5. Rubriques Fiscales, Calculs & Marge Brute
</h3>
<ul>
    <li><b>TVA :</b> CA taxable par taux (7%, 13%, 19%), déductions sur achats locaux, importations et équipements, gestion du crédit reporté du mois précédent et calcul du montant net dû ou du report.</li>
    <li><b>Retenues à la source :</b> Nomenclature officielle des <b>49 codes DGI</b>, répartition globale et ventilation détaillée par bénéficiaire avec IF/CIN.</li>
    <li><b>TFP & FOPROLOS :</b> Assiette des salaires déclarés et application automatique du taux selon l'activité de la société (1% pour les entreprises industrielles, 2% pour les activités commerciales et de services).</li>
    <li><b>TCL (Taxe sur les Établissements) :</b> Calcul dynamique selon la nature de la base (Chiffre d'affaires HT ou Marge brute) et statut d'exonération, en synchronisation directe avec le montant du Récapitulatif et de la barre d'état.</li>
    <li><b>Marge Brute (Mois & Année) :</b> L'onglet Récapitulatif calcule en temps réel la marge brute du mois (<i>Ventes HT &minus; Achats HT</i>) ainsi que la marge brute cumulée sur l'ensemble de l'année.</li>
</ul>

<!-- SECTION 6 : EXPORTS & IMPRESSIONS -->
<a name="exports"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    🖨️ 6. Exports & Impression PDF Officiel
</h3>
<ul>
    <li><b>Impression PDF Officiel (<kbd>Ctrl+P</kbd>) :</b> Génère la Déclaration Mensuelle officielle sur le formulaire réglementaire DGI (arabe/français).</li>
    <li><b>Éditeur de coordonnées PDF :</b> Menu <i>Outils &rarr; Éditeur coordonnées PDF</i> permet de calibrer visuellement et au millimètre près la position d'impression de chaque champ sur le formulaire Cerfa officiel.</li>
    <li><b>Déclaration Employeur :</b> Menu <i>Bénéficiaires &rarr; Déclaration Employeur</i> pour la consolidation annuelle et l'impression des fiches individuelles de retenues.</li>
    <li><b>Exports Comptables & Fichiers :</b> Export CSV comptable (<kbd>Ctrl+E</kbd>), Rapport annuel consolidé Excel, Factures d'achat/vente sous Excel (.xlsx) ou PDF. Le nom de la société est automatiquement inclus dans le nom des fichiers exportés.</li>
</ul>

<!-- SECTION 7 : RACCOURCIS & THEME -->
<a name="raccourcis"></a>
<h3 style="color: #1557b0; border-bottom: 1px solid #dadce0; padding-bottom: 4px; margin-top: 20px;">
    ⌨️ 7. Raccourcis Clavier & Paramètres
</h3>

<table style="border-collapse: collapse; width: 100%; margin: 8px 0; border: 1px solid #dadce0;">
    <tr style="background: #f1f3f4;">
        <th style="padding: 6px 10px; border: 1px solid #dadce0; text-align: left; width: 140px;">Raccourci</th>
        <th style="padding: 6px 10px; border: 1px solid #dadce0; text-align: left;">Action</th>
    </tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>Ctrl + S</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Sauvegarder la déclaration courante</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>Ctrl + P</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Imprimer le formulaire PDF officiel DGI</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>F5</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Recalculer les totaux et rafraîchir l'affichage</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>Ctrl + E</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Exporter les écritures au format CSV comptable</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>F1</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Ouvrir ce guide d'utilisation</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>Ctrl + Q</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Quitter l'application en toute sécurité</td></tr>
    <tr><td style="padding: 5px 10px; border: 1px solid #dadce0;"><kbd>Échap</kbd></td><td style="padding: 5px 10px; border: 1px solid #dadce0;">Désélectionner les lignes dans les tableaux</td></tr>
</table>

<p style="margin-top: 10px;">
    <b>🌙/☀️ Thème :</b> Le bouton situé en haut à droite permet de basculer instantanément entre le thème sombre et le thème clair (préférence mémorisée).
    <br/>
    <b>👥 Mode Invité :</b> En mode invité, les fonctions de modification et de sauvegarde sont neutralisées pour garantir la sécurité et la consultation sereine des dossiers.
</p>

</div>
"""
        lbl = QLabel(HELP_TEXT)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setOpenExternalLinks(True)
        inner_vl.addWidget(lbl)
        inner_vl.addStretch()
        scroll.setWidget(inner)
        vl.addWidget(scroll)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(dlg.reject)
        vl.addWidget(btns)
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
        if len(new_p) < 6:
            styled_warning(self, "Erreur", "Le nouveau mot de passe doit contenir au moins 6 caractères.")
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

    def _generate_etats_retenues(self, mode: str = "global"):
        """Ouvre le dialogue de génération des états retenues PDF."""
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
                "autre":       TypeTiers.AUTRE,
            }
            type_tiers = type_mapping.get(type_filter.lower()) if type_filter else None
            societe_id = self.current_societe.id if self.current_societe else None
            if not societe_id and hasattr(self, 'societes_tab'):
                societe_id = getattr(self.societes_tab, '_current_societe_id', None)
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

    def _open_echeances_fiscales(self):
        """Ouvre le calendrier annuel des échéances fiscales pour la société courante (Sprint 2)."""
        try:
            from echeances_fiscales_dialog_qt import EcheancesFiscalesDialogQt
            soc_id = self.current_societe.id if self.current_societe else None
            if not soc_id and hasattr(self, 'societes_tab'):
                soc_id = getattr(self.societes_tab, '_current_societe_id', None)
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

    def _open_dashboard_annuel(self):
        """Ouvre le tableau de bord annuel pour la société courante (Sprint 3)."""
        try:
            from dashboard_annuel_dialog_qt import DashboardAnnuelDialogQt
            soc_id = self.current_societe.id if self.current_societe else None
            if not soc_id and hasattr(self, 'societes_tab'):
                soc_id = getattr(self.societes_tab, '_current_societe_id', None)
            annee = self.current_declaration.annee if self.current_declaration else None
            dlg = DashboardAnnuelDialogQt(self, self.db_manager, societe_id=soc_id, annee=annee)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_dashboard_annuel: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _open_global_search(self):
        """Ouvre la recherche globale sur toutes les factures (Ctrl+F, Sprint 4)."""
        try:
            from recherche_globale_dialog_qt import RechercheGlobaleFacturesDialogQt
            soc_id = self.current_societe.id if self.current_societe else None
            if not soc_id and hasattr(self, 'societes_tab'):
                soc_id = getattr(self.societes_tab, '_current_societe_id', None)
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
        is_mini = getattr(self, "_sidebar_collapsed", False)
        for nav_id, icon, label in NAV_ITEMS:
            btn = self._nav_btns.get(nav_id)
            if btn is not None:
                t_lbl = tr(label)
                btn.setText(icon.strip() if is_mini else f"{icon}{t_lbl}")
                btn.setProperty("full_label", f"{icon}{t_lbl}")
        styled_info(
            self,
            tr("Langue modifiée"),
            tr("La langue a été changée. Redémarrez l'application pour traduire l'ensemble des onglets déjà ouverts.")
        )

    def _open_factures_sans_tiers(self):
        """Ouvre la liste des factures ayant un tiers non enregistré (Remarque 11)."""
        try:
            from factures_sans_tiers_dialog_qt import FacturesSansTiersDialogQt
            soc_id = self.current_societe.id if self.current_societe else None
            if not soc_id and hasattr(self, 'societes_tab'):
                soc_id = getattr(self.societes_tab, '_current_societe_id', None)
            dlg = FacturesSansTiersDialogQt(self, self.db_manager, societe_id=soc_id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_factures_sans_tiers: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _merge_all_tiers_duplicates(self):
        """Lance la fusion automatique de tous les doublons de tiers pour la société courante."""
        if not self._require_write():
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

    def _open_settings(self):
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager, self.current_societe)  # ✅ Espace supprimé
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _backup_societe(self):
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
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager)
            dlg._restore_societe()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _open_coords_editor(self):
        """Ouvre l'éditeur visuel de coordonnées PDF (non-modal, instance unique)."""
        try:
            from pdf_coords_editor_qt import PDFCoordsEditorDialog
            # Réutiliser la fenêtre si déjà ouverte
            if not hasattr(self, "_coords_editor_dlg") or not self._coords_editor_dlg.isVisible():
                self._coords_editor_dlg = PDFCoordsEditorDialog(self)
                # Recharger le générateur PDF après sauvegarde des coords
                def _on_coords_saved(coords):
                    logger.info("Coordonnées PDF mises à jour — le générateur sera rechargé au prochain PDF.")
                    self.show_status("✅  Coordonnées PDF sauvegardées", 3000)
                self._coords_editor_dlg.coords_saved.connect(_on_coords_saved)
            self._coords_editor_dlg.show()
            self._coords_editor_dlg.raise_()
            self._coords_editor_dlg.activateWindow()
        except Exception as e:
            import traceback
            traceback.print_exc()
            styled_critical(self, "Erreur", f"Impossible d'ouvrir l'éditeur :\n{e}")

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

        # Logo
        logo = QWidget()
        logo.setFixedHeight(64)
        logo.setStyleSheet(f"background:{COLORS['primary_dark']};border-bottom:1px solid rgba(255,255,255,0.1);")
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
        self._ver_lbl = QLabel("  v5.0")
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
            f"color:{COLORS['primary_dark']};font-size:14pt;font-weight:700;background:transparent;")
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
            f"color:{COLORS['primary_dark']};font-size:9pt;font-weight:700;"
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
        self._logo_lbl.setStyleSheet("color:white; font-size:13pt; font-weight:700; background:transparent;")
        self._section_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:8pt; font-weight:600; "
            f"letter-spacing:1px; background:transparent;")
        
        # Titre de la page et étiquette d'en-tête
        self._page_title.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:14pt; font-weight:700; background:transparent;")
        self._header_soc_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; background:transparent;")
        self._header_period_lbl.setStyleSheet(
            f"color:{COLORS['primary_dark']};font-size:9pt;font-weight:700;"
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
             self._status_msg.setStyleSheet(f"color:{COLORS['text_primary']};background:transparent;")
        
        # PROPAGATION AUX ONGLETS
        for i in range(self._stack.count()):
             tab = self._stack.widget(i)
             if hasattr(tab, "refresh_theme"):
                  tab.refresh_theme()
        
        # ✅ Forcer le re-polish QSS récursivement sur TOUS les widgets enfants
        # (QTableWidget, QHeaderView, etc. ne se rafraîchissent pas automatiquement
        # après un app.setStyleSheet() dynamique sans cet appel explicite).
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
        if self._active_nav_id in self._nav_btns:
            self._nav_btns[self._active_nav_id].set_active(False)
        self._active_nav_id = nav_id
        if nav_id in self._nav_btns:
            self._nav_btns[nav_id].set_active(True)
        label = next((l for nid, _, l in NAV_ITEMS if nid == nav_id), nav_id)
        self._page_title.setText(label)  # ✅ Espace supprimé
        if nav_id == "societes":
            self._stack.setCurrentIndex(0)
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
        
        if not tax_sel_str:
            # Anciennes déclarations sans sélection : on affiche tout par défaut
            for nav_id, btn in self._nav_btns.items():
                btn.setVisible(True)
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

        for nav_id, btn in self._nav_btns.items():
            if nav_id in mappings:
                # Visible si au moins une des taxes du mapping est sélectionnée
                is_visible = any(tax in selected for tax in mappings[nav_id])
                btn.setVisible(is_visible)
            else:
                # "societes", "factures", "recap" sont toujours visibles
                btn.setVisible(True)
                
        # Si l'onglet actuellement actif est caché, revenir au récapitulatif
        active_btn = self._nav_btns.get(self._active_nav_id)
        if active_btn and not active_btn.isVisible():
            self._nav_to("recap")

    @Slot(int)
    def _on_declaration_changed(self, decl_id):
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
                        first_visible = "recap"
                        for nav_id, _, _ in NAV_ITEMS:
                            if nav_id == "societes": continue
                            if self._nav_btns.get(nav_id) and self._nav_btns[nav_id].isVisible():
                                first_visible = nav_id
                                break
                        self._nav_to(first_visible)
            logger.info("_on_declaration_changed: Session closed")
        except Exception as e:
            logger.error(f"_on_declaration_changed: {e}", exc_info=True)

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
            from models import DeclarationMensuelle
            societe_id = self.current_societe.id
            tax_selection = self.current_declaration.tax_selection
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                        .filter_by(societe_id=societe_id, mois=mois, annee=annee)
                        .order_by(DeclarationMensuelle.numero_rectification.desc())
                        .first())
                decl_id = decl.id if decl else None

            if decl_id:
                self.bridge.declaration_changed.emit(decl_id)
                self.show_status(f"📅 Déclaration {label} chargée", 3000)
                return

            # Aucune déclaration pour ce mois
            if self.is_guest:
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

        self.bridge.status_message.emit("Sauvegarde en cours...")
        success_count = 0
        total_tabs = 0

        # Parcourir tous les widgets d'onglets chargés
        for name, widget in self._decl_widgets.items():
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
                        self.current_declaration.montant_total = tot
                        self._update_status_bar(self.current_declaration)
            except Exception as e:
                logger.error(f"Erreur recalcul total déclaration: {e}")

        self.bridge.status_message.emit(f"Sauvegarde terminée ({success_count}/{total_tabs} sections)")
        # Optionnel: on rafraîchit les KPIs du récap
        self.bridge.data_refreshed.emit()

    @Slot()
    def _on_data_refreshed(self):
        if self.current_declaration:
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
        logger.info(f"Tab '{tab_name}' migré Qt")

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
        event.accept() if r == QMessageBox.StandardButton.Yes else event.ignore()  # ✅ Espace supprimé