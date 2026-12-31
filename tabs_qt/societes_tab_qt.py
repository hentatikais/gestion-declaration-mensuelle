# -*- coding: utf-8 -*-
# tabs_qt/societes_tab_qt.py
"""
Onglet Sociétés — PySide6
Remplace l'onglet Sociétés Tkinter.

Fonctionnalités :
  - Liste des sociétés avec recherche rapide
  - Ajouter / Modifier / Supprimer
  - Panneau détail à droite (infos + liste déclarations)
  - Double-clic sur une déclaration → charge la déclaration dans l'app
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Optional, Any

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QSplitter,
    QGroupBox, QLabel, QPushButton, QLineEdit,
    QTableWidget, QTableWidgetItem, QAbstractItemView,
    QDialog, QFormLayout, QComboBox, QCheckBox,
    QMessageBox, QSizePolicy, QFileDialog, QTextEdit
)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor

from compat_bridge import QtSignalBridge, require_write
from theme_qt import COLORS

logger = logging.getLogger(__name__)


class NumericSortItem(QTableWidgetItem):
    """QTableWidgetItem avec valeur de tri personnalisée (numérique ou tuple)."""
    def __init__(self, display_text: str, sort_val, align=Qt.AlignmentFlag.AlignCenter):
        super().__init__(display_text)
        self.sort_val = sort_val
        self.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        self.setFlags(self.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def __lt__(self, other):
        if hasattr(other, 'sort_val'):
            return self.sort_val < other.sort_val
        return super().__lt__(other)


SOC_COLS = [
    ("ID",              40,  Qt.AlignmentFlag.AlignCenter),
    ("Raison sociale", 210,  Qt.AlignmentFlag.AlignLeft),
    ("Nature",          65,  Qt.AlignmentFlag.AlignCenter),
    ("Identifiant fiscal", 130, Qt.AlignmentFlag.AlignLeft),
    ("Ville",           90,  Qt.AlignmentFlag.AlignLeft),
    ("Activité",       150,  Qt.AlignmentFlag.AlignLeft),
    ("Actif",           50,  Qt.AlignmentFlag.AlignCenter),
]

DECL_COLS = [
    ("ID",     40,  Qt.AlignmentFlag.AlignCenter),
    ("Année",  60,  Qt.AlignmentFlag.AlignCenter),
    ("Mois",  130,  Qt.AlignmentFlag.AlignLeft),
    ("Statut", 90,  Qt.AlignmentFlag.AlignLeft),
    ("Total", 100,  Qt.AlignmentFlag.AlignRight),
    ("📝",     30,  Qt.AlignmentFlag.AlignCenter),
]

from constants import MOIS_NOMS


class SocietesTabQt(QWidget):
    """Widget liste + détail des sociétés."""

    declaration_selected = Signal(int)   # ID déclaration sélectionnée

    def __init__(self, db_manager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.bridge     = QtSignalBridge.instance()
        self._current_societe_id: Optional[int] = None
        self._build_ui()
        self.load_societes()

    def load_data(self):
        """Méthode requise par l'interface des onglets. Recharge la liste des sociétés."""
        self.load_societes()

    # ── Construction ─────────────────────────────────────────────────────────
    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(8, 8, 8, 8)
        vl.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        vl.addWidget(splitter)

        # ── Panneau gauche : liste ────────────────────────────────────────
        left = QWidget()
        ll   = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)

        # Barre outils
        bar = QHBoxLayout()
        self._btn_add_soc = QPushButton("➕ Ajouter")
        self._apply_btn_style(self._btn_add_soc, "success")
        self._btn_add_soc.clicked.connect(self._add)
        
        self._btn_mod = QPushButton("✏️ Modifier")
        self._apply_btn_style(self._btn_mod, "primary")
        self._btn_mod.clicked.connect(self._edit)
        
        self._btn_del = QPushButton("🗑 Supprimer")
        self._apply_btn_style(self._btn_del, "danger")
        self._btn_del.clicked.connect(self._delete)

        self._btn_backup_soc = QPushButton("💾 Exporter")
        self._apply_btn_style(self._btn_backup_soc, "secondary")
        self._btn_backup_soc.setToolTip("Sauvegarder complètement la société sélectionnée (déclarations, factures, tiers, Sage 100)")
        self._btn_backup_soc.clicked.connect(self._backup_selected_soc)

        self._btn_restore_soc = QPushButton("📥 Importer")
        self._apply_btn_style(self._btn_restore_soc, "secondary")
        self._btn_restore_soc.setToolTip("Restaurer une société complète depuis un fichier de sauvegarde")
        self._btn_restore_soc.clicked.connect(self._restore_soc)

        for b in [self._btn_add_soc, self._btn_mod, self._btn_del, self._btn_backup_soc, self._btn_restore_soc]:
            bar.addWidget(b)
        bar.addStretch()
        ll.addLayout(bar)

        # Recherche
        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍  Rechercher…")
        self._search.textChanged.connect(self._filter)
        ll.addWidget(self._search)

        # Tableau
        self._soc_table = self._make_table(SOC_COLS)
        self._soc_table.selectionModel().currentRowChanged.connect(
        lambda current, previous: self._on_soc_select(current.row())
        )
        self._soc_table.doubleClicked.connect(self._edit)
        ll.addWidget(self._soc_table)
        splitter.addWidget(left)

        # ── Panneau droit : détail ────────────────────────────────────────
        right = QWidget()
        rl    = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)

        info_box = QGroupBox("Informations")
        ig = QGridLayout(info_box)
        ig.setSpacing(8)

        self._detail_fields: dict[str, QLabel] = {}
        for r, (lbl, key) in enumerate([
            ("Raison sociale :",       "raison_sociale"),
            ("Nature du dossier :",    "nature_dossier"),
            ("Télédéclaration :",      "teledeclaration"),
            ("Identifiant fiscal :",   "identifiant_fiscal"),
            ("Identifiant TVA :",      "identifiant_tva"),
            ("Code catégorie :",       "code_categorie"),
            ("Registre commerce :",    "registre_commerce"),
            ("Représentant légal :",   "representant_legal"),
            ("Qualité représentant :", "qualite_representant"),
            ("Téléphone :",            "telephone"),
            ("Email :",                "email"),
            ("Adresse :",              "adresse"),
            ("Ville :",                "ville"),
            ("Activité :",             "activite"),
            ("Type activité :",        "type_activite"),
        ]):
            ig.addWidget(QLabel(lbl), r, 0,
                         alignment=Qt.AlignmentFlag.AlignRight)
            val_lbl = QLabel("—")
            val_lbl.setWordWrap(True)
            self._detail_fields[key] = val_lbl
            ig.addWidget(val_lbl, r, 1)

        info_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        rl.addWidget(info_box)

        decl_box = QGroupBox("Déclarations")
        dl = QVBoxLayout(decl_box)

        from i18n import tr
        decl_bar = QHBoxLayout()
        self._btn_new_decl = QPushButton(tr("➕ Nouvelle déclaration"))
        self._apply_btn_style(self._btn_new_decl, "primary")
        self._btn_new_decl.clicked.connect(self._new_declaration)
        decl_bar.addWidget(self._btn_new_decl)

        self._btn_contrats = QPushButton(tr("🏢 Contrats de location"))
        self._apply_btn_style(self._btn_contrats, "secondary")
        self._btn_contrats.clicked.connect(self._open_contrats_location)
        decl_bar.addWidget(self._btn_contrats)

        self._btn_decl_notes = QPushButton(tr("📝 Notes"))
        self._apply_btn_style(self._btn_decl_notes, "secondary")
        self._btn_decl_notes.setToolTip("Afficher ou modifier les notes de la déclaration sélectionnée")
        self._btn_decl_notes.clicked.connect(self._edit_declaration_notes)
        decl_bar.addWidget(self._btn_decl_notes)

        decl_bar.addStretch()
        dl.addLayout(decl_bar)

        self._decl_table = self._make_table(DECL_COLS)
        self._decl_table.doubleClicked.connect(self._load_declaration)
        dl.addWidget(self._decl_table, stretch=1)
        rl.addWidget(decl_box, stretch=1)

        splitter.addWidget(right)
        splitter.setSizes([420, 500])

    # ── Helpers UI ────────────────────────────────────────────────────────────
    # (Mécanisme de style centralisé remplacé par _apply_btn_style)

    @staticmethod
    def _make_table(cols, height: int = 0) -> QTableWidget:
        from i18n import tr
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels([tr(c[0]) for c in cols])
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setSortingEnabled(True)
        t.horizontalHeader().setStretchLastSection(True)
        for i, (_, w, _) in enumerate(cols):
            t.setColumnWidth(i, w)
        if height:
            t.setFixedHeight(height)
        return t

    @staticmethod
    def _item(text, align=Qt.AlignmentFlag.AlignLeft):
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    @staticmethod
    def _num_item(numeric_val, display_text, align=Qt.AlignmentFlag.AlignCenter):
        """Item avec valeur numérique pour tri correct via NumericSortItem."""
        return NumericSortItem(display_text, numeric_val, align)

    # ── Chargement sociétés ───────────────────────────────────────────────────
    # (Doublon de load_data supprimé pour cohérence)

    def load_societes(self):
        """Charge les données dans le widget."""
        try:
            from models import Societe
            from compat_bridge import get_current_user
            from permissions_manager import filter_accessible_societes
            with self._db_session() as session:
                socs = session.query(Societe).order_by(
                    Societe.raison_sociale).all()
                socs = filter_accessible_societes(get_current_user(), socs)
                self._populate_soc(socs)
                allowed_ids = {s.id for s in socs}
                if self._current_societe_id not in allowed_ids:
                    self._current_societe_id = None
                    if hasattr(self, "_decl_table"):
                        self._decl_table.setRowCount(0)
                    for lbl in getattr(self, "_detail_fields", {}).values():
                        lbl.setText("—")
                    try:
                        p = self.window()
                        if p and hasattr(p, "current_societe"):
                            setattr(p, "current_societe", None)
                    except Exception:
                        pass
                if socs and self._current_societe_id is None:
                    self._soc_table.selectRow(0)
                    self._on_soc_select(0)
        except Exception as e:
            logger.error(f"load_societes: {e}")

    def _populate_soc(self, socs):
        t = self._soc_table
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)
            for s in socs:
                r = t.rowCount()
                t.insertRow(r)
                nat_code = (getattr(s, "nature_dossier", None) or "PM").strip().upper()
                nat_disp = "👤 PP" if nat_code == "PP" else "🏢 PM"
                vals = [str(s.id), s.raison_sociale or "",
                        nat_disp,
                        s.identifiant_fiscal or "",
                        s.ville or "", s.activite or "",
                        "✅" if s.is_active else "❌"]
                for c, (v, (_, _, align)) in enumerate(zip(vals, SOC_COLS)):
                    item = self._item(v, align)
                    if c == 2:
                        item.setToolTip("Personne Physique (PP)" if nat_code == "PP" else "Personne Morale (PM)")
                    if not s.is_active:
                        item.setForeground(QColor("#adb5bd"))
                    t.setItem(r, c, item)
                it0 = t.item(r, 0)
                if it0 is not None:
                    it0.setData(Qt.ItemDataRole.UserRole, s.id)
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)

    # ── Filtre recherche ──────────────────────────────────────────────────────
    @Slot(str)
    def _filter(self, text: str):
        text = text.lower()
        for row in range(self._soc_table.rowCount()):
            match = False
            for c in range(self._soc_table.columnCount()):
                item = self._soc_table.item(row, c)
                if item and text in item.text().lower():
                    match = True
                    break
            self._soc_table.setRowHidden(row, not match)

    # ── Système de thème ──────────────────────────────────────────────────────
    def refresh_theme(self):
        """Mise à jour dynamique des styles de l'onglet."""
        # Rafraîchir les boutons personnalisés
        for btn in [self._btn_add_soc, self._btn_mod, self._btn_del, self._btn_new_decl]:
            if hasattr(btn, "_style_type"):
                self._apply_btn_style(btn, btn._style_type)
        
        # Forcer le rafraîchissement des tableaux (alternance de lignes)
        self._soc_table.viewport().update()
        self._decl_table.viewport().update()
        
        # Recalculer le style des conteneurs
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _apply_btn_style(self, btn, style_type):
        """Applique le style Material aux boutons selon le thème actuel."""
        from theme_qt import COLORS
        colors = {
            "success": (COLORS.get('success', '#198754'), COLORS.get('success_hover', '#157347'), "white", "none"),
            "primary": (COLORS['primary'], COLORS['primary_dark'], "white", "none"),
            "danger":  (COLORS.get('error', '#dc3545'), COLORS.get('error_hover', '#b02a37'), "white", "none"),
            "secondary": (
                COLORS.get('surface_hover', '#F1F5F9'),
                COLORS.get('border', '#E2E8F0'),
                COLORS.get('text_primary', '#1E293B'),
                f"1px solid {COLORS.get('border', '#CBD5E1')}",
            ),
        }
        bg, hv, fg, brd = colors.get(
            style_type,
            (
                COLORS.get('surface_hover', '#F1F5F9'),
                COLORS.get('border', '#E2E8F0'),
                COLORS.get('text_primary', '#1E293B'),
                f"1px solid {COLORS.get('border', '#CBD5E1')}",
            ),
        )
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {bg}; color: {fg}; border-radius: 6px;
                padding: 6px 16px; font-weight: 600; border: {brd};
            }}
            QPushButton:hover {{ background: {hv}; }}
            QPushButton:disabled {{
                background: {COLORS.get('bg_secondary', '#F1F5F9')};
                color: {COLORS.get('text_muted', '#94A3B8')};
                border: 1px solid {COLORS.get('border', '#E2E8F0')};
            }}
        """)
        btn._style_type = style_type
    @Slot(int)
    def _on_soc_select(self, row):
        if row < 0:
            return
        it = self._soc_table.item(row, 0)
        soc_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not soc_id:
            return
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation d'accéder à ce dossier.")
            return
        self._current_societe_id = soc_id
        try:
            from models import Societe
            from sqlalchemy.orm import selectinload
            with self._db_session() as session:
                s = (session.query(Societe)
                     .options(selectinload(Societe.declarations))
                     .filter_by(id=soc_id).first())
                if not s:
                    return
                # Mettre à jour la société courante de l'application
                p: Any = self.window()
                if hasattr(p, 'current_societe'):
                    session.expunge(s)
                    p.current_societe = s
                # Détail
                for key, lbl in self._detail_fields.items():
                    if key == "nature_dossier":
                        nat = (getattr(s, "nature_dossier", None) or "PM").strip().upper()
                        lbl.setText("👤 Personne Physique (PP)" if nat == "PP" else "🏢 Personne Morale (PM)")
                    elif key == "teledeclaration":
                        td = getattr(s, "teledeclaration", True)
                        td = True if td is None else bool(td)
                        lbl.setText("🌐 Oui (PM : échéance le 20)" if td else "📄 Non (PM : échéance le 28)")
                    else:
                        val = getattr(s, key, None) or "—"
                        lbl.setText(str(val))
                # Déclarations
                self._populate_decl(s.declarations)
        except Exception as e:
            logger.error(f"_on_soc_select: {e}")

    def _populate_decl(self, decls):
        t = self._decl_table
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)

            # Tri primaire : année desc, secondaire : mois desc
            for d in sorted(decls, key=lambda x: (x.annee or 0, x.mois or 0), reverse=True):
                r = t.rowCount()
                t.insertRow(r)
                statut = getattr(d.statut, 'value', str(d.statut)) \
                    if d.statut else "—"
                # Nom du mois en français
                try:
                    from constants import MOIS_NOMS
                    mois_nom = MOIS_NOMS.get(d.mois, str(d.mois)) if d.mois else "—"
                except Exception:
                    mois_nom = str(d.mois) if d.mois else "—"

                annee_val = int(d.annee or 0)
                mois_val = int(d.mois or 0)
                # Clé chronologique composite: année * 100 + mois (ex: 202609)
                chrono_key = annee_val * 100 + mois_val

                # Colonne 0 : ID (numérique)
                id_item = NumericSortItem(str(d.id), int(d.id or 0), Qt.AlignmentFlag.AlignCenter)
                id_item.setData(Qt.ItemDataRole.UserRole, d.id)
                t.setItem(r, 0, id_item)

                # Colonne 1 : Année (tri par chrono_key pour conserver l'ordre des mois)
                t.setItem(r, 1, NumericSortItem(str(annee_val or ""), chrono_key, Qt.AlignmentFlag.AlignCenter))

                # Colonne 2 : Mois (tri par chrono_key également pour garder la cohérence chronologique)
                t.setItem(r, 2, NumericSortItem(f"{mois_val:02d} – {mois_nom}", chrono_key, Qt.AlignmentFlag.AlignLeft))

                # Colonne 3 : Statut
                t.setItem(r, 3, self._item(statut, Qt.AlignmentFlag.AlignLeft))

                # Colonne 4 : Total (tri numérique par montant)
                t.setItem(r, 4, NumericSortItem(f"{d.montant_total or 0:.3f} D", float(d.montant_total or 0.0), Qt.AlignmentFlag.AlignRight))

                # Colonne 5 : Notes (Sprint 1 — #11)
                note_txt = (getattr(d, 'notes', None) or "").strip()
                note_item = self._item("📝" if note_txt else "", Qt.AlignmentFlag.AlignCenter)
                if note_txt:
                    note_item.setToolTip(note_txt)
                t.setItem(r, 5, note_item)
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)

        # Tri par défaut : Année desc (avec mois desc garanti par chrono_key)
        t.sortItems(1, Qt.SortOrder.DescendingOrder)

    # ── Charger déclaration ───────────────────────────────────────────────────
    @Slot()
    def _load_declaration(self):
        row = self._decl_table.currentRow()
        if row < 0:
            logger.warning("_load_declaration: No row selected")
            return
        it = self._decl_table.item(row, 0)
        decl_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        logger.info(f"_load_declaration: Emitting declaration_changed for ID={decl_id}")
        if decl_id:
            self.bridge.declaration_changed.emit(decl_id)
            self.bridge.status_message.emit(
                f"Déclaration {decl_id} chargée")
        else:
            logger.warning("_load_declaration: decl_id is None")

    # ── Notes sur déclaration (Sprint 1 — #11) ───────────────────────────────
    @Slot()
    def _edit_declaration_notes(self):
        """Affiche et permet d'éditer les notes libres de la déclaration sélectionnée."""
        if not require_write(self):
            return
        row = self._decl_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une déclaration dans le tableau.")
            return
        it = self._decl_table.item(row, 0)
        decl_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not decl_id:
            return
        try:
            from models import DeclarationMensuelle
            with self._db_session() as session:
                d = session.get(DeclarationMensuelle, decl_id)
                if not d:
                    styled_warning(self, "Attention", "Déclaration introuvable.")
                    return
                current_notes = getattr(d, 'notes', None) or ""
                titre = f"Notes — Déclaration {d.mois:02d}/{d.annee}"

            dlg = QDialog(self)
            dlg.setWindowTitle(titre)
            dlg.setMinimumSize(460, 280)
            vlay = QVBoxLayout(dlg)
            vlay.addWidget(QLabel("Notes / commentaires libres sur cette déclaration :"))
            txt = QTextEdit()
            txt.setPlainText(current_notes)
            txt.setPlaceholderText("Saisissez une note, un rappel ou une observation…")
            vlay.addWidget(txt, stretch=1)

            btn_bar = QHBoxLayout()
            btn_bar.addStretch()
            btn_save = QPushButton("💾 Enregistrer")
            self._apply_btn_style(btn_save, "primary")
            btn_save.clicked.connect(dlg.accept)
            btn_cancel = QPushButton("Annuler")
            self._apply_btn_style(btn_cancel, "secondary")
            btn_cancel.clicked.connect(dlg.reject)
            btn_bar.addWidget(btn_save)
            btn_bar.addWidget(btn_cancel)
            vlay.addLayout(btn_bar)

            if dlg.exec() == QDialog.DialogCode.Accepted:
                new_notes = txt.toPlainText().strip()
                with self._db_session() as session:
                    d = session.get(DeclarationMensuelle, decl_id)
                    if d:
                        d.notes = new_notes or None
                        session.commit()
                # Mettre à jour l'icône et le tooltip dans la ligne courante
                note_item = self._item("📝" if new_notes else "", Qt.AlignmentFlag.AlignCenter)
                if new_notes:
                    note_item.setToolTip(new_notes)
                self._decl_table.setItem(row, 5, note_item)
        except Exception as e:
            logger.error(f"_edit_declaration_notes: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'enregistrer les notes :\n{e}")

    # ── Nouvelle déclaration ──────────────────────────────────────────────────
    @Slot()
    def _new_declaration(self):
        if not require_write(self):
            return
        if not self._current_societe_id:
            styled_warning(self, "Attention", "Sélectionnez une société.")
            return
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), self._current_societe_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation d'accéder à ce dossier.")
            return
        dlg = NewDeclarationDialog(self, self.db_manager,
                                   self._current_societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._on_soc_select(self._soc_table.currentRow())
            if dlg.created_id:
                self.bridge.declaration_changed.emit(dlg.created_id)

    @Slot()
    def _open_contrats_location(self):
        soc_id = self._current_societe_id
        if not soc_id:
            styled_warning(self, "Attention", "Sélectionnez d'abord une société.")
            return
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation d'accéder à ce dossier.")
            return
        from contrats_location_dialog_qt import ContratsLocationDialogQt
        dlg = ContratsLocationDialogQt(self, self._db_session, societe_id=soc_id)
        dlg.exec()

    def refresh_current_selection(self):
        """Rafraîchit le panneau de détail (infos + liste des déclarations)
        pour la société actuellement sélectionnée dans cet onglet. À appeler
        depuis l'extérieur (ex: navigation mois à mois dans l'en-tête) après
        la création d'une déclaration, pour que la nouvelle ligne apparaisse
        sans qu'il soit nécessaire de re-cliquer sur la société."""
        row = self._soc_table.currentRow()
        if row >= 0:
            self._on_soc_select(row)

    # ── CRUD Société ──────────────────────────────────────────────────────────
    @Slot()
    def _add(self):
        if not require_write(self):
            return
        from compat_bridge import get_current_user
        from permissions_manager import get_user_permissions, is_admin_user
        u = get_current_user()
        if u is not None and not is_admin_user(u) and not get_user_permissions(u)["all_societes"]:
            styled_warning(
                self,
                "Accès refusé",
                "Votre compte est restreint à des dossiers spécifiques.\n"
                "Vous ne pouvez pas créer de nouveau dossier.",
            )
            return
        dlg = SocieteDialog(self, self.db_manager)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_societes()

    @Slot()
    def _edit(self):
        if not require_write(self):
            return
        row = self._soc_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une société.")
            return
        it = self._soc_table.item(row, 0)
        soc_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation de modifier ce dossier.")
            return
        try:
            from models import Societe
            with self._db_session() as session:
                s = session.query(Societe).filter_by(id=soc_id).first()
            if s:
                dlg = SocieteDialog(self, self.db_manager, societe=s)
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    self.load_societes()
                    # Retrouver la nouvelle ligne après tri alphabétique (en cas de renommage)
                    new_row = row
                    for r_i in range(self._soc_table.rowCount()):
                        it_r = self._soc_table.item(r_i, 0)
                        if it_r and it_r.data(Qt.ItemDataRole.UserRole) == soc_id:
                            new_row = r_i
                            break
                    if 0 <= new_row < self._soc_table.rowCount():
                        self._soc_table.selectRow(new_row)
                        self._on_soc_select(new_row)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _delete(self):
        if not require_write(self):
            return
        row = self._soc_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une société.")
            return
        it = self._soc_table.item(row, 0)
        soc_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation de supprimer ce dossier.")
            return
        if QMessageBox.question(
            self, "Confirmation",
            "Supprimer cette société et toutes ses déclarations ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            from models import Societe
            with self._db_session() as session:
                s = session.query(Societe).filter_by(id=soc_id).first()
                if s:
                    session.delete(s)
            self.load_societes()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _backup_selected_soc(self):
        row = self._soc_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une société à sauvegarder.")
            return
        it = self._soc_table.item(row, 0)
        soc_id = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not soc_id:
            return
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            styled_warning(self, "Accès refusé", "Vous n'avez pas l'autorisation de sauvegarder ce dossier.")
            return
        try:
            from datetime import datetime
            from models import Societe
            with self._db_session() as session:
                s = session.query(Societe).filter_by(id=soc_id).first()
                if not s:
                    styled_warning(self, "Attention", "Société introuvable.")
                    return
                nom = (s.raison_sociale or "societe").replace(" ", "_")[:40]
            
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            path, _ = QFileDialog.getSaveFileName(
                self, "Sauvegarde complète de la société",
                f"societe_{nom}_{ts}.gdbackup",
                "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json)")
            if not path:
                return
            
            from societe_backup_manager import export_societe_complete
            res = export_societe_complete(self.db_manager, soc_id, path)
            stats = res.get("stats", {})
            msg = (
                f"✅ Sauvegarde complète réussie !\n\n"
                f"Société : {res.get('raison_sociale')}\n"
                f"Déclarations : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}\n\n"
                f"Fichier sauvegardé avec succès :\n{path}"
            )
            styled_info(self, "Sauvegarde terminée", msg)
        except Exception as e:
            logger.error(f"Erreur export société: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la sauvegarde : {e}")

    @Slot()
    def _restore_soc(self):
        if not require_write(self):
            return
        from compat_bridge import get_current_user
        from permissions_manager import get_user_permissions, is_admin_user
        u = get_current_user()
        if u is not None and not is_admin_user(u) and not get_user_permissions(u)["all_societes"]:
            styled_warning(
                self,
                "Accès refusé",
                "Votre compte est restreint à des dossiers spécifiques.\n"
                "La restauration de dossier nécessite l'accès à tous les dossiers.",
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Restaurer une société complète", "",
            "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json);;Tous (*.*)")
        if not path:
            return
        try:
            from societe_backup_manager import (
                inspect_societe_backup,
                check_societe_exists,
                restore_societe_complete,
                RestoreSocieteDialog
            )
            info = inspect_societe_backup(path)
            mf = info.get("identifiant_fiscal")
            existing = check_societe_exists(self.db_manager, mf) if mf else None
            db_type = getattr(self.db_manager, "db_type", "sqlite")
            
            dlg = RestoreSocieteDialog(self, info, existing, target_db_type=db_type)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            
            res = restore_societe_complete(
                self.db_manager,
                info["raw_data"],
                mode=dlg.choice_mode,
                copy_mf=dlg.copy_mf,
                copy_nom=dlg.copy_nom
            )
            stats = res.get("stats", {})
            mode_lbl = "Création" if res.get("mode") == "new" else ("Remplacement" if res.get("mode") == "replace" else "Copie")
            msg = (
                f"✅ Restauration réussie ({mode_lbl}) !\n\n"
                f"Société : {res.get('raison_sociale')}\n"
                f"Matricule : {res.get('identifiant_fiscal')}\n"
                f"Déclarations restaurées : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}"
            )
            styled_info(self, "Restauration terminée", msg)
            self.load_societes()
        except Exception as e:
            logger.error(f"Erreur restauration société: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la restauration : {e}")

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session; session.commit()
        except Exception:
            session.rollback(); raise
        finally:
            session.close()


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Ajouter / Modifier une société
# ─────────────────────────────────────────────────────────────────────────────
class _ShortCodeComboBox(QComboBox):
    """ComboBox compact : affiche uniquement le code court fermé (userData),
    et les libellés complets dans la liste déroulante au clic."""

    def __init__(self, popup_min_width: int = 240, parent=None):
        super().__init__(parent)
        self._popup_min_width = popup_min_width
        v = self.view()
        if v is not None:
            v.setMinimumWidth(popup_min_width)

    def showPopup(self):
        v = self.view()
        if v is not None:
            v.setMinimumWidth(self._popup_min_width)
        super().showPopup()

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStylePainter, QStyleOptionComboBox, QStyle
        painter = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        short = self.currentData()
        if short:
            setattr(opt, "currentText", str(short))
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)


class SocieteDialog(QDialog):
    def __init__(self, parent, db_manager, societe=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe    = societe
        self.setWindowTitle("Société" + (" (Modification)" if societe else " (Nouvelle)"))
        self.setModal(True)
        self.setMinimumWidth(480)
        self._build()
        if societe:
            self._load()
        from ui_components_qt import DirtyTracker
        self._dirty_tracker = DirtyTracker(self, save_callback=self._save)
        self._dirty_tracker.mark_clean()
        if "raison_sociale" in self._fields:
            self._fields["raison_sociale"].setFocus()

    def reject(self):
        if hasattr(self, "_dirty_tracker") and not self._dirty_tracker.confirm_close():
            return
        super().reject()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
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


    def _build(self):
        from PySide6.QtWidgets import QDoubleSpinBox, QRadioButton, QButtonGroup, QTabWidget
        from config_manager import get_paie_config
        from PySide6.QtCore import QRegularExpression
        from PySide6.QtGui import QRegularExpressionValidator
        self._updating_mf = False
        self.setMinimumWidth(720)
        vl = QVBoxLayout(self)
        self._soc_tabs = QTabWidget()
        tab_info = QWidget()
        fl = QFormLayout(tab_info); fl.setSpacing(8)

        row_nature = QHBoxLayout()
        row_nature.setSpacing(14)
        self._rb_pm = QRadioButton("🏢 Personne Morale (PM)")
        self._rb_pp = QRadioButton("👤 Personne Physique (PP)")
        self._rb_pm.setChecked(True)
        self._nature_group = QButtonGroup(self)
        self._nature_group.setExclusive(True)
        self._nature_group.addButton(self._rb_pm)
        self._nature_group.addButton(self._rb_pp)
        self._rb_pm.toggled.connect(self._on_nature_changed)
        self._rb_pp.toggled.connect(self._on_nature_changed)

        self._teledecl_check = QCheckBox("📡 Télédéclaration")
        self._teledecl_check.setChecked(True)
        self._teledecl_check.setToolTip("Télédéclaration (échéance PM : 20 du mois suivant au lieu du 28)")

        row_nature.addWidget(self._rb_pm)
        row_nature.addWidget(self._rb_pp)
        row_nature.addSpacing(8)
        row_nature.addWidget(self._teledecl_check)
        row_nature.addStretch()
        fl.addRow("Nature du dossier * :", row_nature)

        self._fields: dict[str, QLineEdit] = {}
        self._fields["raison_sociale"] = QLineEdit()
        self._fields["raison_sociale"].setMaxLength(200)
        self._fields["raison_sociale"].setPlaceholderText("(obligatoire)")
        self._fields["raison_sociale"].textChanged.connect(self._sync_pp_representant)
        fl.addRow("Raison sociale * :", self._fields["raison_sociale"])

        # ── Bloc Matricule Fiscal structuré sur une seule ligne (N° + Clé / TVA / Cat / Étab) ──
        row_mf = QHBoxLayout()
        row_mf.setSpacing(5)
        self._mf_num = QLineEdit()
        self._mf_num.setPlaceholderText("7 chiffres")
        self._mf_num.setToolTip("Numéro Matricule Fiscal (7 chiffres)")
        self._mf_num.setMaxLength(7)
        self._mf_num.setFixedWidth(105)
        self._mf_num.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,7}$")))

        self._mf_cle = QLineEdit()
        self._mf_cle.setPlaceholderText("Clé")
        self._mf_cle.setToolTip("Clé de contrôle (Modulo 23)")
        self._mf_cle.setMaxLength(1)
        self._mf_cle.setFixedWidth(50)
        self._mf_cle.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[A-Za-z]?$")))

        btn_calc_cle = QPushButton("⚡")
        btn_calc_cle.setFixedWidth(34)
        btn_calc_cle.setToolTip("Calculer automatiquement la clé Modulo 23")
        btn_calc_cle.setStyleSheet("background:#2563EB;color:white;padding:3px 6px;border-radius:4px;")
        btn_calc_cle.clicked.connect(self._auto_calc_mf_cle)

        self._combo_code_tva = _ShortCodeComboBox(popup_min_width=230)
        for c_tva, lbl_tva in [
            ("A", "A — Assujetti total"),
            ("B", "B — Assujetti partiel"),
            ("D", "D — Assujetti total (Débit)"),
            ("N", "N — Non assujetti"),
            ("P", "P — Assujetti partiel / Forfaitaire"),
        ]:
            self._combo_code_tva.addItem(lbl_tva, userData=c_tva)
        self._combo_code_tva.setFixedWidth(58)
        self._combo_code_tva.setToolTip("Code TVA (cliquer pour afficher le libellé complet)")

        self._combo_code_cat = _ShortCodeComboBox(popup_min_width=240)
        self._combo_code_cat.setFixedWidth(58)
        self._combo_code_cat.setToolTip("Code Catégorie (cliquer pour afficher le libellé complet)")

        self._mf_etab = QLineEdit("000")
        self._mf_etab.setMaxLength(3)
        self._mf_etab.setFixedWidth(56)
        self._mf_etab.setToolTip("Code Établissement (3 chiffres, 000 par défaut)")
        self._mf_etab.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,3}$")))

        self._lbl_cle_status = QLabel("—")
        self._lbl_cle_status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")

        row_mf.addWidget(self._mf_num)
        row_mf.addWidget(self._mf_cle)
        row_mf.addWidget(btn_calc_cle)
        row_mf.addWidget(QLabel("/"))
        row_mf.addWidget(self._combo_code_tva)
        row_mf.addWidget(QLabel("/"))
        row_mf.addWidget(self._combo_code_cat)
        row_mf.addWidget(QLabel("/"))
        row_mf.addWidget(self._mf_etab)
        row_mf.addSpacing(6)
        row_mf.addWidget(self._lbl_cle_status, stretch=1)
        fl.addRow("Identifiant fiscal * :", row_mf)

        # Champs cachés/synchro pour 100 % rétrocompatibilité avec le modèle & les tests
        self._fields["identifiant_fiscal"] = QLineEdit()
        self._fields["identifiant_tva"] = QLineEdit()
        self._fields["code_categorie"] = QLineEdit()
        self._fields["identifiant_fiscal"].setVisible(False)
        self._fields["identifiant_tva"].setVisible(False)
        self._fields["code_categorie"].setVisible(False)

        for sig in (
            self._mf_num.textChanged,
            self._mf_cle.textChanged,
            self._mf_etab.textChanged,
            self._combo_code_tva.currentIndexChanged,
            self._combo_code_cat.currentIndexChanged,
        ):
            sig.connect(self._on_mf_parts_changed)
        self._fields["identifiant_fiscal"].textChanged.connect(self._on_full_mf_text_changed)
        self._on_nature_changed()

        # ── Registre de commerce & Affiliation CNSS sur la même ligne ──
        row_rc_cnss = QHBoxLayout()
        row_rc_cnss.setSpacing(8)
        rc_field = QLineEdit()
        rc_field.setMaxLength(20)
        rc_field.setPlaceholderText("Ex : B01234562020 (5–20 car.)")
        rc_field.setFixedWidth(185)
        self._fields["registre_commerce"] = rc_field

        cnss_field = QLineEdit()
        cnss_field.setMaxLength(11)
        cnss_field.setPlaceholderText("Ex : 000000-00")
        cnss_field.setFixedWidth(165)
        cnss_field.textEdited.connect(self._on_cnss_edited)
        self._fields["affiliation_cnss"] = cnss_field

        row_rc_cnss.addWidget(rc_field)
        row_rc_cnss.addSpacing(8)
        row_rc_cnss.addWidget(QLabel("Affiliation CNSS :"))
        row_rc_cnss.addWidget(cnss_field)
        row_rc_cnss.addStretch()
        fl.addRow("Registre de commerce :", row_rc_cnss)

        # ── Représentant légal & Qualité sur la même ligne ──
        row_rep = QHBoxLayout()
        row_rep.setSpacing(8)
        rep_field = QLineEdit()
        rep_field.setMaxLength(200)
        rep_field.setPlaceholderText("Nom & prénom du gérant / PDG…")
        self._fields["representant_legal"] = rep_field

        qual_field = QLineEdit()
        qual_field.setMaxLength(100)
        qual_field.setFixedWidth(165)
        qual_field.setPlaceholderText("Ex : Gérant, PDG, DG")
        self._fields["qualite_representant"] = qual_field

        row_rep.addWidget(rep_field, stretch=1)
        row_rep.addSpacing(8)
        row_rep.addWidget(QLabel("Qualité :"))
        row_rep.addWidget(qual_field)
        fl.addRow("Représentant légal :", row_rep)

        # ── Téléphone & Email sur la même ligne ──
        row_tel_email = QHBoxLayout()
        row_tel_email.setSpacing(8)
        tel_field = QLineEdit()
        tel_field.setMaxLength(20)
        tel_field.setFixedWidth(185)
        tel_field.setPlaceholderText("Ex : 71 123 456 (min. 8 ch.)")
        self._fields["telephone"] = tel_field

        email_field = QLineEdit()
        email_field.setMaxLength(100)
        email_field.setPlaceholderText("Ex : contact@societe.tn")
        self._fields["email"] = email_field

        row_tel_email.addWidget(tel_field)
        row_tel_email.addSpacing(8)
        row_tel_email.addWidget(QLabel("Email :"))
        row_tel_email.addWidget(email_field, stretch=1)
        fl.addRow("Téléphone :", row_tel_email)

        adr_field = QLineEdit()
        adr_field.setMaxLength(500)
        self._fields["adresse"] = adr_field
        fl.addRow("Adresse :", adr_field)

        # ── Code postal & Ville sur la même ligne ──
        row_cp_ville = QHBoxLayout()
        row_cp_ville.setSpacing(8)
        cp_field = QLineEdit()
        cp_field.setMaxLength(4)
        cp_field.setFixedWidth(130)
        cp_field.setPlaceholderText("4 chiffres (ex : 1000)")
        cp_field.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,4}$")))
        self._fields["code_postal"] = cp_field

        ville_field = QLineEdit()
        ville_field.setMaxLength(100)
        ville_field.setPlaceholderText("Ex : Tunis, Sfax, Sousse...")
        self._fields["ville"] = ville_field

        row_cp_ville.addWidget(cp_field)
        row_cp_ville.addWidget(QLabel("Ville :"))
        row_cp_ville.addWidget(ville_field, stretch=1)
        fl.addRow("Code postal :", row_cp_ville)

        # ── Activité & Type d'activité sur la même ligne ──
        row_act = QHBoxLayout()
        row_act.setSpacing(8)
        act_field = QLineEdit()
        act_field.setMaxLength(200)
        act_field.setPlaceholderText("Ex : Commerce de gros, Conseil...")
        self._fields["activite"] = act_field

        self._type_combo = QComboBox()
        for t in ["", "Industrie", "Commerce", "Services", "Agriculture", "Tourisme", "Totalement exportatrice", "Éducation / Enseignement"]:
            self._type_combo.addItem(t)

        row_act.addWidget(act_field, stretch=1)
        row_act.addSpacing(8)
        row_act.addWidget(QLabel("Type :"))
        row_act.addWidget(self._type_combo)
        fl.addRow("Activité :", row_act)

        # Taux Accident du Travail (AT) spécifique au secteur de ce dossier
        pcfg = get_paie_config()
        base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
        at_row = QHBoxLayout()
        self._spin_taux_at = QDoubleSpinBox()
        self._spin_taux_at.setRange(0.0, 20.0)
        self._spin_taux_at.setDecimals(2)
        self._spin_taux_at.setSingleStep(0.10)
        self._spin_taux_at.setSuffix(" %")
        self._spin_taux_at.setValue(0.00)
        self._spin_taux_at.setMinimumWidth(90)
        self._spin_taux_at.setToolTip(
            "Taux Accident du Travail (AT) variable selon le secteur du dossier (ex. 0.40 % à 4.00 %).\n"
            "Les taux CNSS nationaux et le barème IRPP se règlent dans Paramètres → Paie & CNSS."
        )
        self._lbl_cnss_pat_total = QLabel(f"Total CNSS Pat. : <b>{base_pat:.2f} %</b>")
        self._lbl_cnss_pat_total.setStyleSheet("color: #0369A1; font-size: 9pt;")
        self._spin_taux_at.valueChanged.connect(
            lambda v, bp=base_pat: self._lbl_cnss_pat_total.setText(
                f"Total CNSS Pat. : <b>{bp + v:.2f} %</b> ({bp:.2f} % + {v:.2f} % AT)"
            )
        )
        at_row.addWidget(self._spin_taux_at)
        at_row.addWidget(self._lbl_cnss_pat_total)
        at_row.addStretch()
        fl.addRow("Taux Accident du Travail (AT) :", at_row)

        # Convention collective du dossier (1 à 3 grilles : Mensuel / Journalier / Horaire)
        self._combo_grille_salaire = QComboBox()
        self._combo_grille_salaire.addItem("— Aucune convention sélectionnée —", None)
        self._combo_grille_salaire.setToolTip(
            "Convention collective applicable à ce dossier (partagée entre tous les dossiers).\n"
            "Une même convention peut contenir 1, 2 ou 3 grilles (Mensuel, Journalier, Horaire) :\n"
            "chaque salarié est automatiquement orienté vers la grille correspondant à son mode de paie."
        )
        try:
            from models import GrilleSalaire
            _mode_ord = {"MENSUEL": 0, "JOURNALIER": 1, "HORAIRE": 2}
            _mode_lbl = {"MENSUEL": "Mensuel", "JOURNALIER": "Journalier", "HORAIRE": "Horaire"}
            with self._db_session() as _gs:
                _all_g = _gs.query(GrilleSalaire).order_by(GrilleSalaire.nom.asc()).all()
                _by_conv: dict = {}
                _standalone = []
                for _g in _all_g:
                    _conv = (getattr(_g, "convention", None) or "").strip()
                    if _conv:
                        _by_conv.setdefault(_conv.lower(), []).append(_g)
                    else:
                        _standalone.append(_g)
                for _ck in sorted(_by_conv.keys()):
                    _grp = sorted(
                        _by_conv[_ck],
                        key=lambda x: _mode_ord.get(str(getattr(x, "mode_remuneration", None) or "MENSUEL").upper(), 9),
                    )
                    _conv_disp = (getattr(_grp[0], "convention", None) or "").strip()
                    _modes = [
                        _mode_lbl.get(str(getattr(x, "mode_remuneration", None) or "MENSUEL").upper(), "Mensuel")
                        for x in _grp
                    ]
                    _def_gid = int(_grp[0].id)  # type: ignore[arg-type]
                    self._combo_grille_salaire.addItem(
                        f"📜 {_conv_disp}  ({' · '.join(_modes)})",
                        ("CONV", _conv_disp, _def_gid),
                    )
                for _g in _standalone:
                    _reg = getattr(_g, "regime_horaire", None) or "48h"
                    _m_lbl = _mode_lbl.get(str(getattr(_g, "mode_remuneration", None) or "MENSUEL").upper(), "Mensuel")
                    self._combo_grille_salaire.addItem(
                        f"{_g.nom} ({_reg} · {_m_lbl})",
                        ("GID", "", int(_g.id)),  # type: ignore[arg-type]
                    )
        except Exception:
            pass
        fl.addRow("Convention collective :", self._combo_grille_salaire)

        # Paramétrage Paie & CNSS propre au dossier (Régime horaire, Base jours/Calendrier, IRPP cumulatif)
        paie_row = QHBoxLayout()
        paie_row.setSpacing(6)
        self._combo_paie_regime = QComboBox()
        self._combo_paie_regime.addItem("Défaut global", None)
        self._combo_paie_regime.addItem("48 h (208h · +75%)", "48h")
        self._combo_paie_regime.addItem("40 h (173,3h · +25%/+50%)", "40h")
        self._combo_paie_regime.setToolTip("Régime légal de travail propre à ce dossier (heures supplémentaires).")

        self._combo_paie_cal = QComboBox()
        self._combo_paie_cal.addItem("Base : Défaut global", None)
        self._combo_paie_cal.addItem("Base : Calendrier réel (ouvrables)", "ouvrables")
        self._combo_paie_cal.addItem("Base : Calendrier réel (ouvrés)", "ouvres")
        self._combo_paie_cal.addItem("Base : Forfait 26 jrs (48h)", "forfait_26")
        self._combo_paie_cal.addItem("Base : Forfait 22 jrs (40h)", "forfait_22")
        self._combo_paie_cal.addItem("Base : Jours calendaires (28-31 j)", "calendaire")
        self._combo_paie_cal.setToolTip("Méthode de calcul de la base jours mensuelle pour ce dossier.")

        paie_row.addWidget(self._combo_paie_regime)
        paie_row.addWidget(self._combo_paie_cal, stretch=1)
        fl.addRow("Régime & Base Paie :", paie_row)

        self._combo_paie_irpp_cumul = QComboBox()
        self._combo_paie_irpp_cumul.addItem("Défaut global (Paramètres Paie & CNSS)", None)
        self._combo_paie_irpp_cumul.addItem("✅ Activé — IRPP cumulatif annuel (Formule N°2)", True)
        self._combo_paie_irpp_cumul.addItem("⬜ Désactivé — Calcul mensuel simple", False)
        self._combo_paie_irpp_cumul.setToolTip(
            "Active ou désactive la régularisation cumulative annuelle de l'IRPP/CSS spécifiquement pour ce dossier."
        )
        fl.addRow("IRPP cumulatif annuel :", self._combo_paie_irpp_cumul)

        self._active_check = QCheckBox("Société active")
        self._active_check.setChecked(True)
        fl.addRow("", self._active_check)

        self._soc_tabs.addTab(tab_info, "🏢 Informations générales")

        # ── Onglet Banques & Comptes du dossier (base unifiée PostgreSQL) ──
        tab_bank = QWidget()
        bl = QVBoxLayout(tab_bank)
        bl.setContentsMargins(8, 8, 8, 8)
        if self.societe is not None and getattr(self.societe, "id", None) is not None:
            try:
                from modules.cheque_printer import database as cp_db, societe_context
                from modules.cheque_printer.ui.comptes_view import ComptesView
                cp_db.set_db_manager(self.db_manager)
                cp_db.init_db()
                societe_context.definir(self.societe.id, self.societe.raison_sociale or "")
                self._comptes_view = ComptesView(
                    tab_bank,
                    societe_id=self.societe.id,
                    societe_nom=self.societe.raison_sociale or "",
                )
                bl.addWidget(self._comptes_view)
            except Exception as _ce:
                bl.addWidget(QLabel(f"Module Banques & Comptes indisponible : {_ce}"))
        else:
            lbl_save_first = QLabel(
                "ℹ️ Enregistrez d'abord ce dossier pour ajouter et gérer ses banques et comptes bancaires."
            )
            lbl_save_first.setWordWrap(True)
            lbl_save_first.setStyleSheet(f"color:{COLORS['text_secondary']}; padding:16px; font-style:italic;")
            bl.addWidget(lbl_save_first)
            bl.addStretch()
        self._soc_tabs.addTab(tab_bank, "🏦 Banques & Comptes")

        # ── Onglet 3 : Modules & Packs activés pour ce dossier ──────────────
        tab_mods = QWidget()
        ml = QVBoxLayout(tab_mods)
        ml.setContentsMargins(12, 12, 12, 12)
        ml.setSpacing(8)
        lbl_m_info = QLabel(
            "<b>Activez ou désactivez les modules métier spécifiques à ce dossier :</b><br>"
            "<span style='color:#64748B;'>Seuls les modules cochés seront proposés pour cette société "
            "(Fiscalité, Paie & RH, Comptabilité SCE, Commercial/POS, Restauration, Recouvrement…).</span>"
        )
        lbl_m_info.setWordWrap(True)
        ml.addWidget(lbl_m_info)

        from packs_manager import ALL_PACKS, PACK_PRESETS
        preset_bar = QHBoxLayout()
        preset_bar.addWidget(QLabel("Préréglage rapide :"))
        self._cb_mod_preset = QComboBox()
        self._cb_mod_preset.addItem("— Choisir un profil métier —", None)
        for p_lbl, p_ids in PACK_PRESETS.items():
            self._cb_mod_preset.addItem(p_lbl, list(p_ids))
        self._cb_mod_preset.currentIndexChanged.connect(self._apply_module_preset)
        preset_bar.addWidget(self._cb_mod_preset, 1)
        ml.addLayout(preset_bar)

        self._mod_checks: dict[str, QCheckBox] = {}
        for p_def in ALL_PACKS:
            pid = str(p_def["id"])
            chk = QCheckBox(str(p_def["label"]))
            chk.setStyleSheet("font-weight: 600; font-size: 9.5pt;")
            chk.setChecked(True)
            if p_def.get("required"):
                chk.setEnabled(False)
            self._mod_checks[pid] = chk
            ml.addWidget(chk)
            desc = QLabel(f"    {p_def['description']}")
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #64748B; font-size: 8.5pt; margin-bottom: 4px;")
            ml.addWidget(desc)
        ml.addStretch()
        self._soc_tabs.addTab(tab_mods, "🧩 Modules du dossier")
        vl.addWidget(self._soc_tabs, stretch=1)

        bar = QHBoxLayout()
        ok = QPushButton("💾 Enregistrer")
        ok.setStyleSheet("background:#198754;color:white;padding:6px 18px;"
                         "border-radius:4px;")
        ok.clicked.connect(self._save)
        ca = QPushButton("Annuler"); ca.clicked.connect(self.reject)
        bar.addStretch(); bar.addWidget(ok); bar.addWidget(ca)
        vl.addLayout(bar)
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "SocieteDialog")

    def _on_nature_changed(self):
        """Adapte les codes catégorie MF et la visibilité de Télédéclaration selon PM vs PP."""
        is_pp = self._rb_pp.isChecked()
        self._teledecl_check.setVisible(not is_pp)
        if not hasattr(self, "_combo_code_cat"):
            return
        self._combo_code_cat.blockSignals(True)
        cur_cat = self._combo_code_cat.currentData() or ""
        self._combo_code_cat.clear()
        if is_pp:
            self._combo_code_cat.addItem("P — Profession Libérale", "P")
            self._combo_code_cat.addItem("C — Commerçant / Artisan", "C")
            self._combo_code_cat.addItem("N — Personne Physique", "N")
        else:
            self._combo_code_cat.addItem("M — Personne Morale (Société)", "M")
            self._combo_code_cat.addItem("P — Professionnel", "P")
        idx = self._combo_code_cat.findData(cur_cat)
        if idx >= 0:
            self._combo_code_cat.setCurrentIndex(idx)
        self._combo_code_cat.blockSignals(False)
        self._on_mf_parts_changed()
        self._sync_pp_representant()

    def _sync_pp_representant(self):
        """Pour une Personne Physique (PP), le représentant légal est automatiquement la personne elle-même."""
        if "representant_legal" not in self._fields or "qualite_representant" not in self._fields:
            return
        rep_f = self._fields["representant_legal"]
        qual_f = self._fields["qualite_representant"]
        is_pp = self._rb_pp.isChecked()
        if is_pp:
            rs = self._fields["raison_sociale"].text().strip()
            rep_f.setText(rs)
            rep_f.setReadOnly(True)
            rep_f.setToolTip("Personne Physique (PP) : le représentant légal est automatiquement identique au nom / raison sociale.")
            rep_f.setStyleSheet(f"background-color: {COLORS['surface_alt']}; color: {COLORS['text_secondary']};")
            if not qual_f.text().strip():
                qual_f.setText("Propriétaire")
        else:
            rep_f.setReadOnly(False)
            rep_f.setToolTip("")
            rep_f.setStyleSheet("")

    def _auto_calc_mf_cle(self):
        from utils_fiscal import calculer_cle_matricule_fiscal
        num = self._mf_num.text().strip()
        cle = calculer_cle_matricule_fiscal(num)
        if cle:
            self._mf_cle.setText(cle)
        else:
            styled_warning(self, "Matricule Fiscal", "Veuillez saisir un numéro à 7 chiffres pour calculer la clé.")

    def _on_mf_parts_changed(self):
        if getattr(self, "_updating_mf", False):
            return
        from utils_fiscal import calculer_cle_matricule_fiscal, formater_matricule_fiscal
        self._updating_mf = True
        try:
            num = self._mf_num.text().strip()
            cle = self._mf_cle.text().strip().upper()
            tva = str(self._combo_code_tva.currentData() or self._combo_code_tva.currentText().strip()[:1] or "A")
            cat = str(self._combo_code_cat.currentData() or "M")
            etab = self._mf_etab.text().strip() or "000"

            self._fields["identifiant_tva"].setText(tva)
            self._fields["code_categorie"].setText(cat)

            if len(num) == 7:
                cle_calc = calculer_cle_matricule_fiscal(num)
                if cle:
                    if cle == cle_calc:
                        self._lbl_cle_status.setText("✅ Clé valide")
                        self._lbl_cle_status.setStyleSheet("color:#16A34A; font-weight:bold; font-size:9pt;")
                    else:
                        self._lbl_cle_status.setText(f"❌ Attendue: {cle_calc}")
                        self._lbl_cle_status.setStyleSheet("color:#EF4444; font-weight:bold; font-size:9pt;")
                else:
                    self._lbl_cle_status.setText(f"💡 Suggérée: {cle_calc}")
                    self._lbl_cle_status.setStyleSheet("color:#2563EB; font-weight:bold; font-size:9pt;")
            else:
                self._lbl_cle_status.setText("—")
                self._lbl_cle_status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")

            if num and cle:
                self._fields["identifiant_fiscal"].setText(
                    formater_matricule_fiscal(num, cle, tva, cat, etab)
                )
        finally:
            self._updating_mf = False

    def _on_full_mf_text_changed(self, text: str):
        if getattr(self, "_updating_mf", False) or not text.strip():
            return
        from utils_fiscal import parser_matricule_fiscal_complet, calculer_cle_matricule_fiscal
        parsed = parser_matricule_fiscal_complet(text)
        if parsed.get("num"):
            self._updating_mf = True
            try:
                self._mf_num.setText(parsed["num"])
                self._mf_cle.setText(parsed["cle"])
                if parsed.get("tva"):
                    idx_t = self._combo_code_tva.findData(parsed["tva"])
                    if idx_t >= 0:
                        self._combo_code_tva.setCurrentIndex(idx_t)
                    self._fields["identifiant_tva"].setText(parsed["tva"])
                if parsed.get("cat"):
                    idx_c = self._combo_code_cat.findData(parsed["cat"])
                    if idx_c >= 0:
                        self._combo_code_cat.setCurrentIndex(idx_c)
                    self._fields["code_categorie"].setText(parsed["cat"])
                if parsed.get("etab"):
                    self._mf_etab.setText(parsed["etab"])
                if len(parsed["num"]) == 7 and parsed.get("cle"):
                    cle_calc = calculer_cle_matricule_fiscal(parsed["num"])
                    if parsed["cle"] == cle_calc:
                        self._lbl_cle_status.setText("✅ Clé valide")
                        self._lbl_cle_status.setStyleSheet("color:#16A34A; font-weight:bold; font-size:9pt;")
                    else:
                        self._lbl_cle_status.setText(f"❌ Attendue: {cle_calc}")
                        self._lbl_cle_status.setStyleSheet("color:#EF4444; font-weight:bold; font-size:9pt;")
            finally:
                self._updating_mf = False

    def _on_cnss_edited(self, text: str):
        from utils_math import format_affiliation_cnss
        field = self._fields["affiliation_cnss"]
        cur_pos = field.cursorPosition()
        digits_before = sum(1 for ch in text[:cur_pos] if ch.isdigit())
        formatted = format_affiliation_cnss(text)
        if formatted != text:
            field.blockSignals(True)
            field.setText(formatted)
            # Repositionner le curseur après le même nombre de chiffres
            new_pos = 0
            seen = 0
            for ch in formatted:
                if seen >= digits_before:
                    break
                new_pos += 1
                if ch.isdigit():
                    seen += 1
            field.setCursorPosition(new_pos)
            field.blockSignals(False)

    def _load(self):
        s = self.societe
        if not s:
            return
        nat = (getattr(s, 'nature_dossier', None) or "").strip().upper()
        if nat not in ("PM", "PP"):
            nat = "PP" if (getattr(s, 'code_categorie', '') or "").strip().upper() == "P" else "PM"
        if nat == "PP":
            self._rb_pp.setChecked(True)
        else:
            self._rb_pm.setChecked(True)
        self._on_nature_changed()
        td = getattr(s, 'teledeclaration', True)
        self._teledecl_check.setChecked(True if td is None else bool(td))
        for key, field in self._fields.items():
            val = getattr(s, key, "") or ""
            if key == "affiliation_cnss" and val:
                from utils_math import format_affiliation_cnss
                val = format_affiliation_cnss(val)
            field.setText(val)
        # Synchroniser les combos TVA / Catégorie si renseignés hors MF complet
        tva_db = (getattr(s, 'identifiant_tva', '') or "").strip().upper()
        if tva_db:
            idx_t = self._combo_code_tva.findData(tva_db)
            if idx_t >= 0:
                self._combo_code_tva.setCurrentIndex(idx_t)
        cat_db = (getattr(s, 'code_categorie', '') or "").strip().upper()
        if cat_db:
            idx_c = self._combo_code_cat.findData(cat_db)
            if idx_c >= 0:
                self._combo_code_cat.setCurrentIndex(idx_c)
        idx = self._type_combo.findText(getattr(s, 'type_activite', '') or "")
        if idx >= 0:
            self._type_combo.setCurrentIndex(idx)
        t_at = getattr(s, 'taux_accident_travail', None)
        self._spin_taux_at.setValue(float(t_at) if t_at is not None else 0.0)
        if hasattr(self, "_combo_grille_salaire"):
            conv_s = (getattr(s, "convention_collective", None) or "").strip()
            g_id = getattr(s, "grille_salaire_id", None)
            idx_g = -1
            if conv_s:
                for _i in range(self._combo_grille_salaire.count()):
                    _d = self._combo_grille_salaire.itemData(_i)
                    if isinstance(_d, tuple) and _d[0] == "CONV" and str(_d[1]).strip().lower() == conv_s.lower():
                        idx_g = _i
                        break
            if idx_g < 0 and g_id is not None:
                # Repli rétro-compatible : retrouver la convention contenant g_id ou la grille directe
                _conv_of_gid = ""
                try:
                    from models import GrilleSalaire
                    with self._db_session() as _gs:
                        _g0 = _gs.query(GrilleSalaire).filter_by(id=int(g_id)).first()
                        if _g0 is not None:
                            _conv_of_gid = (getattr(_g0, "convention", None) or "").strip()
                except Exception:
                    pass
                for _i in range(self._combo_grille_salaire.count()):
                    _d = self._combo_grille_salaire.itemData(_i)
                    if isinstance(_d, tuple):
                        if _conv_of_gid and _d[0] == "CONV" and str(_d[1]).strip().lower() == _conv_of_gid.lower():
                            idx_g = _i
                            break
                        if _d[2] == int(g_id):
                            idx_g = _i
                            break
            self._combo_grille_salaire.setCurrentIndex(idx_g if idx_g >= 0 else 0)
        if hasattr(self, "_combo_paie_regime"):
            idx_pr = self._combo_paie_regime.findData(getattr(s, "paie_regime_horaire", None))
            self._combo_paie_regime.setCurrentIndex(idx_pr if idx_pr >= 0 else 0)
        if hasattr(self, "_combo_paie_cal"):
            idx_pc = self._combo_paie_cal.findData(getattr(s, "paie_mode_calendrier", None))
            self._combo_paie_cal.setCurrentIndex(idx_pc if idx_pc >= 0 else 0)
        if hasattr(self, "_combo_paie_irpp_cumul"):
            _ic = getattr(s, "paie_irpp_cumulatif", None)
            idx_ic = 1 if _ic is True else (2 if _ic is False else 0)
            self._combo_paie_irpp_cumul.setCurrentIndex(idx_ic)
        is_act = bool(s.is_active) if s.is_active is not None else True
        self._active_check.setChecked(is_act)
        if hasattr(self, "_mod_checks"):
            from packs_manager import get_societe_enabled_packs
            enabled_s = set(get_societe_enabled_packs(s))
            for pid, chk in self._mod_checks.items():
                if chk.isEnabled():
                    chk.setChecked(pid in enabled_s)
        self._sync_pp_representant()

    def _apply_module_preset(self):
        if not hasattr(self, "_cb_mod_preset") or not hasattr(self, "_mod_checks"):
            return
        ids = self._cb_mod_preset.currentData()
        if not isinstance(ids, list):
            return
        s_ids = set(ids)
        for pid, chk in self._mod_checks.items():
            if chk.isEnabled():
                chk.setChecked(pid in s_ids)

    def _save(self):
        rs = self._fields["raison_sociale"].text().strip()
        if_ = self._fields["identifiant_fiscal"].text().strip()
        if not rs or not if_:
            styled_warning(self, "Attention", "Raison sociale et identifiant fiscal obligatoires.")
            return

        # 1. Contrôle Matricule Fiscal & Clé Modulo 23 (aligné sur Fiche Tiers)
        from utils_fiscal import calculer_cle_matricule_fiscal, formater_matricule_fiscal
        num_mf = self._mf_num.text().strip()
        cle_mf = self._mf_cle.text().strip().upper()
        if num_mf:
            if len(num_mf) != 7:
                styled_warning(self, "Matricule Fiscal", "Le numéro de matricule fiscal doit comporter 7 chiffres.")
                return
            cle_calc = calculer_cle_matricule_fiscal(num_mf)
            if cle_mf and cle_mf != cle_calc:
                res_cle = QMessageBox.question(
                    self, "Clé de contrôle erronée",
                    f"La clé saisie '{cle_mf}' est différente de la clé calculée '{cle_calc}' (Modulo 23).\n\n"
                    "Voulez-vous la corriger automatiquement ?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if res_cle == QMessageBox.StandardButton.Yes:
                    cle_mf = cle_calc
                    self._mf_cle.setText(cle_calc)
                    self._on_mf_parts_changed()
                    if_ = self._fields["identifiant_fiscal"].text().strip()
            elif not cle_mf and cle_calc:
                cle_mf = cle_calc
                self._mf_cle.setText(cle_calc)
                self._on_mf_parts_changed()
                if_ = self._fields["identifiant_fiscal"].text().strip()

        # 2. Contrôles de longueur et format des champs (si renseignés)
        etab_v = self._mf_etab.text().strip()
        if etab_v and len(etab_v) != 3:
            styled_warning(self, "Code établissement", "Le code établissement doit comporter exactement 3 chiffres (ex : 000).")
            self._mf_etab.setFocus()
            return

        rc_v = self._fields["registre_commerce"].text().strip()
        if rc_v and not (5 <= len(rc_v) <= 20):
            styled_warning(self, "Registre de commerce", "Le numéro de registre de commerce (RNE) doit comporter entre 5 et 20 caractères.")
            self._fields["registre_commerce"].setFocus()
            return

        cnss_v = self._fields["affiliation_cnss"].text().strip()
        if cnss_v:
            from utils_math import format_affiliation_cnss
            cnss_digits = "".join(ch for ch in cnss_v if ch.isdigit())
            if not (8 <= len(cnss_digits) <= 10):
                styled_warning(self, "Affiliation CNSS", "Le numéro d'affiliation CNSS doit comporter entre 8 et 10 chiffres (ex : 000000-00).")
                self._fields["affiliation_cnss"].setFocus()
                return
            self._fields["affiliation_cnss"].setText(format_affiliation_cnss(cnss_digits))

        tel_v = self._fields["telephone"].text().strip()
        if tel_v:
            tel_digits = "".join(ch for ch in tel_v if ch.isdigit())
            if len(tel_digits) < 8:
                styled_warning(self, "Téléphone", "Le numéro de téléphone doit comporter au moins 8 chiffres.")
                self._fields["telephone"].setFocus()
                return

        cp_v = self._fields["code_postal"].text().strip()
        if cp_v and len(cp_v) != 4:
            styled_warning(self, "Code postal", "Le code postal tunisien doit comporter exactement 4 chiffres (ex : 1000).")
            self._fields["code_postal"].setFocus()
            return

        email_v = self._fields["email"].text().strip()
        if email_v and ("@" not in email_v or "." not in email_v.split("@")[-1]):
            styled_warning(self, "Email invalide", f"L'adresse email '{email_v}' semble invalide.")
            self._fields["email"].setFocus()
            return

        try:
            import re as _re
            import unicodedata as _ud
            from models import Societe

            def _norm_mf_root(v: str) -> str:
                return _re.sub(r"[^A-Z0-9]", "", (v or "").upper())[:8]

            def _norm_rs(v: str) -> str:
                s_n = _ud.normalize("NFKD", v or "").encode("ascii", "ignore").decode("utf-8")
                return _re.sub(r"[^a-z0-9]", "", s_n.lower())

            with self._db_session() as session:
                # 3. Contrôle de doublon (Matricule Fiscal racine ou Raison sociale)
                cur_id = self.societe.id if self.societe else None
                mf_root_new = _norm_mf_root(if_)
                rs_norm_new = _norm_rs(rs)
                for other in session.query(Societe).all():
                    if cur_id is not None and other.id == cur_id:
                        continue
                    same_mf = bool(mf_root_new and len(mf_root_new) >= 7 and _norm_mf_root(other.identifiant_fiscal or "") == mf_root_new)
                    same_rs = bool(rs_norm_new and _norm_rs(other.raison_sociale or "") == rs_norm_new)
                    if same_mf or same_rs:
                        raison = "le même Matricule Fiscal" if same_mf else "la même Raison sociale"
                        ans = QMessageBox.question(
                            self, "Doublon potentiel",
                            f"Une société existe déjà avec {raison} :\n\n"
                            f"• {other.raison_sociale} ({other.identifiant_fiscal})\n\n"
                            "Souhaitez-vous quand même enregistrer ?",
                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        )
                        if ans != QMessageBox.StandardButton.Yes:
                            return
                        break

                if self.societe:
                    s = session.query(Societe).filter_by(id=self.societe.id).first()
                else:
                    s = Societe()
                    session.add(s)
                nat_val = "PP" if self._rb_pp.isChecked() else "PM"
                setattr(s, 'nature_dossier', nat_val)
                setattr(s, 'teledeclaration', self._teledecl_check.isChecked() if nat_val == "PM" else False)
                for key, field in self._fields.items():
                    setattr(s, key, field.text().strip() or None)
                if nat_val == "PP":
                    setattr(s, 'representant_legal', rs)
                    if not (self._fields["qualite_representant"].text().strip()):
                        setattr(s, 'qualite_representant', "Propriétaire")
                setattr(s, 'identifiant_tva', str(self._combo_code_tva.currentData() or self._fields["identifiant_tva"].text().strip() or "") or None)
                setattr(s, 'code_categorie', str(self._combo_code_cat.currentData() or self._fields["code_categorie"].text().strip() or "") or None)
                setattr(s, 'type_activite', self._type_combo.currentText() or "")
                setattr(s, 'taux_accident_travail', round(self._spin_taux_at.value(), 2))
                if hasattr(self, "_combo_grille_salaire"):
                    _sel_g = self._combo_grille_salaire.currentData()
                    if isinstance(_sel_g, tuple):
                        setattr(s, 'convention_collective', (_sel_g[1] or None))
                        setattr(s, 'grille_salaire_id', _sel_g[2])
                    else:
                        setattr(s, 'convention_collective', None)
                        setattr(s, 'grille_salaire_id', _sel_g)
                if hasattr(self, "_combo_paie_regime"):
                    setattr(s, 'paie_regime_horaire', self._combo_paie_regime.currentData())
                if hasattr(self, "_combo_paie_cal"):
                    setattr(s, 'paie_mode_calendrier', self._combo_paie_cal.currentData())
                if hasattr(self, "_combo_paie_irpp_cumul"):
                    setattr(s, 'paie_irpp_cumulatif', self._combo_paie_irpp_cumul.currentData())
                setattr(s, 'is_active', self._active_check.isChecked())
                if hasattr(self, "_mod_checks"):
                    from packs_manager import set_societe_enabled_packs
                    chosen = [pid for pid, chk in self._mod_checks.items() if chk.isChecked()]
                    set_societe_enabled_packs(s, chosen)
                session.commit()
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Nouvelle déclaration
# ─────────────────────────────────────────────────────────────────────────────
class NewDeclarationDialog(QDialog):
    def __init__(self, parent, db_manager, societe_id: int,
                 mois: Optional[int] = None, annee: Optional[int] = None,
                 taxes_preset: Optional[set] = None):
        super().__init__(parent)
        self.db_manager   = db_manager
        self.societe_id   = societe_id
        self._mois_preset  = mois
        self._annee_preset = annee
        self._taxes_preset = taxes_preset
        self._info_reprise: str = ""

        # Déterminer la dernière déclaration existante pour cette société
        # afin de proposer le mois suivant et de reprendre les cases choisies
        if self._mois_preset is None or self._annee_preset is None or self._taxes_preset is None:
            try:
                with self._db_session() as session:
                    from models import DeclarationMensuelle
                    all_decls = session.query(
                        DeclarationMensuelle.mois,
                        DeclarationMensuelle.annee,
                        DeclarationMensuelle.tax_selection
                    ).filter_by(
                        societe_id=self.societe_id
                    ).order_by(
                        DeclarationMensuelle.annee.desc(),
                        DeclarationMensuelle.mois.desc()
                    ).all()

                    if all_decls:
                        last_m, last_y, last_taxes = all_decls[0]
                        # 1. Période suggérée : mois suivant de la dernière déclaration
                        if self._mois_preset is None or self._annee_preset is None:
                            existing_set = {(d[0], d[1]) for d in all_decls}
                            next_m = 1 if last_m == 12 else last_m + 1
                            next_y = last_y + 1 if last_m == 12 else last_y
                            # Avancer si cette période existe déjà
                            while (next_m, next_y) in existing_set:
                                next_m, next_y = (1, next_y + 1) if next_m == 12 else (next_m + 1, next_y)
                            self._mois_preset = next_m
                            self._annee_preset = next_y

                        # 2. Reprendre les cases choisies dans la déclaration précédente
                        if self._taxes_preset is None and last_taxes:
                            self._taxes_preset = set(last_taxes.split(","))

                        self._info_reprise = f"Mois suivant suggéré d'après {last_m:02d}/{last_y} (taxes reprises)"
            except Exception as e:
                logger.debug(f"NewDeclarationDialog init lookup: {e}")

        # Si aucune déclaration précédente n'existe pour cette société :
        if self._mois_preset is None or self._annee_preset is None:
            from datetime import datetime
            now = datetime.now()
            if now.month == 1:
                self._mois_preset = 12
                self._annee_preset = now.year - 1
            else:
                self._mois_preset = now.month - 1
                self._annee_preset = now.year

        self.created_id: Optional[int] = None
        self.setWindowTitle("Nouvelle déclaration")
        self.setModal(True)
        self.setMinimumWidth(400)
        self._build()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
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

    def _build(self):
        from datetime import datetime
        vl = QVBoxLayout(self)
        fl = QFormLayout(); fl.setSpacing(10)

        if self._info_reprise:
            lbl_rep = QLabel(f"ℹ️ {self._info_reprise}")
            lbl_rep.setStyleSheet("color:#0d6efd; font-size:9pt; font-weight:600; padding-bottom:2px;")
            vl.addWidget(lbl_rep)

        self._mois_combo = QComboBox()
        for m, n in MOIS_NOMS.items():
            self._mois_combo.addItem(f"{m:02d} — {n}", userData=m)
        idx_m = self._mois_combo.findData(self._mois_preset)
        self._mois_combo.setCurrentIndex(idx_m if idx_m >= 0 else 0)
        fl.addRow("Mois :", self._mois_combo)

        self._annee_combo = QComboBox()
        cur_year = datetime.now().year
        preset_y = self._annee_preset or cur_year
        low_y = min(cur_year - 5, preset_y - 1)
        high_y = max(cur_year + 3, preset_y + 2)
        for y in range(low_y, high_y + 1):
            self._annee_combo.addItem(str(y), userData=y)
        idx_y = self._annee_combo.findData(preset_y)
        if idx_y >= 0:
            self._annee_combo.setCurrentIndex(idx_y)
        else:
            self._annee_combo.setCurrentText(str(preset_y))
        fl.addRow("Année :", self._annee_combo)

        vl.addLayout(fl)

        # ── Sélection des taxes applicables ──
        tax_group = QGroupBox("Taxes applicables")
        tax_vl = QVBoxLayout(tax_group)
        tax_vl.setSpacing(4)

        TAXES = [
            ("retenues",  "Retenues à la source (الخصم من المورد)"),
            ("tfp",       "TFP — Formation professionnelle (الأداء على التكوين المهني)"),
            ("foprolos",  "FOPROLOS — Logement (المساهمة في صندوق النهوض بالمسكن)"),
            ("dc",        "Droit de consommation (المعلوم على الاستهلاك)"),
            ("tva",       "TVA (الأداء على القيمة المضافة)"),
            ("autres_ca", "Autres taxes CA / FODEC (معاليم أخرى على رقم المعاملات)"),
            ("tcl",       "TCL — Taxes municipales (المعاليم الراجعة للجماعات المحلية)"),
            ("hotel",     "Taxe hôtelière (معلوم النزل)"),
            ("licence",   "Droit de licence (معلوم رخصة بيع المشروبات)"),
            ("timbre",    "Timbre fiscal (معلوم الطابع الجبائي)"),
        ]

        self._tax_checks: dict[str, QCheckBox] = {}
        for key, label in TAXES:
            cb = QCheckBox(label)
            # Reprend les cases choisies dans la déclaration précédente
            cb.setChecked(key in self._taxes_preset if self._taxes_preset is not None else True)
            self._tax_checks[key] = cb
            tax_vl.addWidget(cb)

        vl.addWidget(tax_group)

        bar = QHBoxLayout()
        ok = QPushButton("✅ Créer")
        ok.setStyleSheet("background:#0d6efd;color:white;padding:6px 18px;"
                         "border-radius:4px;")
        ok.clicked.connect(self._create)
        ca = QPushButton("Annuler"); ca.clicked.connect(self.reject)
        bar.addStretch(); bar.addWidget(ok); bar.addWidget(ca)
        vl.addLayout(bar)

    def _create(self):
        mois  = self._mois_combo.currentData()
        annee = self._annee_combo.currentData()
        try:
            from models import (DeclarationMensuelle, RetenueSource, TFP,
                                FOPROLOS, TVA, DroitConsommation,
                                AutresTaxesCA, TaxesMunicipales, Societe)
            with self._db_session() as session:
                existing = session.query(DeclarationMensuelle).filter_by(
                    societe_id=self.societe_id, mois=mois, annee=annee).first()
                if existing:
                    styled_warning(
                        self, "Attention",
                        f"Une déclaration {mois:02d}/{annee} existe déjà.")
                    return
                # Construire la liste des taxes sélectionnées
                selected = [k for k, cb in self._tax_checks.items() if cb.isChecked()]
                selected_set = set(selected)
                d = DeclarationMensuelle(
                    societe_id=self.societe_id,
                    mois=mois, annee=annee,
                    tax_selection=",".join(selected))
                session.add(d)
                session.flush()  # Obtenir d.id avant d'ajouter les sous-objets

                # ── Peupler les sous-objets selon les taxes sélectionnées ──

                # Retenues à la source
                if 'retenues' in selected_set:
                    from constants import CODES_RETENUES as _CR_all, TAUX_RETENUES as _TR_all
                    DEFAULT_RETENUES = list(_CR_all.items())  # 49 codes officiels DGI
                    for code, intitule in DEFAULT_RETENUES:
                        session.add(RetenueSource(
                            declaration_id=d.id, code=code,
                            intitule=intitule, assiette=0, taux=_TR_all.get(code, 0.0), montant=0))

                # TFP (Taux & Exonération liés à l'activité de la société - Point 6)
                if 'tfp' in selected_set:
                    from constants import detect_tfp_regime
                    soc_obj = session.query(Societe).filter_by(id=self.societe_id).first()
                    taux_tfp, exo_tfp, _ = detect_tfp_regime(soc_obj)
                    session.add(TFP(
                        declaration_id=d.id, base_imposition=0,
                        taux=taux_tfp, taxe_due=0, societe_exoneree=exo_tfp))

                # FOPROLOS
                if 'foprolos' in selected_set:
                    session.add(FOPROLOS(
                        declaration_id=d.id, base_contribution=0,
                        taux=0.01, contribution_due=0))

                # TVA
                if 'tva' in selected_set:
                    session.add(TVA(declaration_id=d.id))

                # Droit de consommation
                if 'dc' in selected_set:
                    session.add(DroitConsommation(declaration_id=d.id))

                # Autres taxes CA (FODEC + codes standards)
                if 'autres_ca' in selected_set:
                    from constants import CODES_AUTRES_TAXES
                    for code, (intitule, taux, unite) in sorted(CODES_AUTRES_TAXES.items()):
                        session.add(AutresTaxesCA(
                            declaration_id=d.id, code=code,
                            intitule=intitule, base=0, taux=taux,
                            unite=unite, montant=0))

                # Taxes municipales (TCL, Hotel, Licence)
                if any(k in selected_set for k in ['tcl', 'hotel', 'licence']):
                    session.add(TaxesMunicipales(declaration_id=d.id))

                session.commit()
                session.refresh(d)
                d_any: Any = d
                self.created_id = d_any.id
                logger.info(f"Déclaration créée: id={d.id}, taxes={selected}, "
                            f"sous-objets initialisés")
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
