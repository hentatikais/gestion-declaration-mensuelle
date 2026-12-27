# -*- coding: utf-8 -*-
# tabs_qt/retenue_source_tab_qt.py
"""
Onglet Retenues à la source — PySide6
Remplace tabs/retenue_source_tab.py (Tkinter)

Structure :
  - Tableau des lignes de retenue (code, intitulé, assiette, taux, montant)
  - Détail bénéficiaires par retenue (double-clic)
  - Boutons : Ajouter / Modifier / Supprimer / Sauvegarder
  - Total en bas
"""

from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QGroupBox, QLabel, QPushButton, QDoubleSpinBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QDialog, QFormLayout, QLineEdit, QComboBox,
    QMessageBox, QFileDialog
)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor
from compat_bridge import require_write
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# Codes et taux importés depuis constants.py (49 codes officiels DGI)
from constants import (
    CODES_RETENUES as _CODES_RETENUES,
    RS_CODES_SALAIRES_HORS_TEJ,
    TAUX_RETENUES as _TAUX_RETENUES,
)
RETENUE_CODES = sorted(_CODES_RETENUES.items())   # [(code, intitulé), ...]
RETENUE_TAUX  = _TAUX_RETENUES                    # {code: taux}

RET_COLS = [
    ("Code",     40,  Qt.AlignmentFlag.AlignCenter),
    ("Intitulé", 180, Qt.AlignmentFlag.AlignLeft),
    ("Base Glb", 80, Qt.AlignmentFlag.AlignRight),
    ("Détail(B)",80, Qt.AlignmentFlag.AlignRight),
    ("Reste(B)", 80, Qt.AlignmentFlag.AlignRight),
    ("Taux",     50,  Qt.AlignmentFlag.AlignCenter),
    ("Mt Glb",   80, Qt.AlignmentFlag.AlignRight),
    ("Détail(M)",80, Qt.AlignmentFlag.AlignRight),
    ("Reste(M)", 80, Qt.AlignmentFlag.AlignRight),
]

DET_COLS = [
    ("Bénéficiaire",  180, Qt.AlignmentFlag.AlignLeft),
    ("CIN",           100, Qt.AlignmentFlag.AlignLeft),
    ("IF",            110, Qt.AlignmentFlag.AlignLeft),
    ("Date paiement", 105, Qt.AlignmentFlag.AlignCenter),
    ("Date saisie",   105, Qt.AlignmentFlag.AlignCenter),
    ("Base (D)",      110, Qt.AlignmentFlag.AlignRight),
    ("Taux",           70, Qt.AlignmentFlag.AlignCenter),
    ("Montant (D)",   110, Qt.AlignmentFlag.AlignRight),
    ("Statut TEJ",    135, Qt.AlignmentFlag.AlignCenter),
]

def _fmt_date_fr(val) -> str:
    """Formate une date (YYYY-MM-DD, JJ/MM/AAAA ou date/datetime) en JJ/MM/AAAA."""
    if not val:
        return ""
    s = str(val).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s

class NumericItem(QTableWidgetItem):
    """Permet de trier numériquement les nombres et chronologiquement les dates JJ/MM/AAAA."""
    def __lt__(self, other):
        t1 = self.text().strip()
        t2 = other.text().strip()
        # Tri chronologique pour les dates JJ/MM/AAAA
        if len(t1) == 10 and t1[2] == "/" and t1[5] == "/" and len(t2) == 10 and t2[2] == "/" and t2[5] == "/":
            try:
                k1 = (int(t1[6:10]), int(t1[3:5]), int(t1[0:2]))
                k2 = (int(t2[6:10]), int(t2[3:5]), int(t2[0:2]))
                return k1 < k2
            except ValueError:
                pass
        try:
            v1_str = t1.replace('D', '').replace('%', '').strip()
            v2_str = t2.replace('D', '').replace('%', '').strip()
            return float(v1_str) < float(v2_str)
        except (ValueError, TypeError):
            return t1 < t2


class RetenueSourceTabQt(QWidget):
    """Widget Retenues à la source."""

    data_changed = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._decl_tej_conf: str = ""
        self._build_ui()

    # ── Construction ─────────────────────────────────────────────────────────
    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(8, 8, 8, 8)
        vl.setSpacing(8)

        # ── Barre d'outils (2 lignes pour lisibilité 1366×768) ────────────
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._btn_add  = self._btn("➕ Ajouter",       "success", self._add_retenue)
        self._btn_edit = self._btn("✏️ Modifier",      "primary", self._edit_retenue)
        self._btn_del  = self._btn("🗑 Supprimer",     "danger",  self._del_retenue)
        self._btn_save = self._btn("💾 Sauvegarder",   "success", self._save_all)
        self._btn_tej  = self._btn("📥 Importer TEJ",  "primary", self._import_tej)
        self._btn_export_tej = self._btn("📤 Exporter TEJ", "primary", self._export_tej)
        self._btn_tej_dashboard = self._btn("Historique TEJ", "secondary", self._open_tej_dashboard)
        self._btn_sage = self._btn("💾 Sage 100 (OD)", "secondary", self._export_sage100_rs)
        self._btn_contrats = self._btn("🏢 Contrats Location", "info", self._open_contrats_location)
        self._btn_sync_loyers = self._btn("⚡ Actualiser RS Loyers", "purple", self._sync_loyers)
        self._btn_sync_paie = self._btn("💼 Actualiser RS && CSS Paie", "purple", self._sync_paie_rs_css)
        for b in [self._btn_add, self._btn_edit, self._btn_del, self._btn_save, self._btn_contrats, self._btn_sync_loyers, self._btn_sync_paie]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        bar_tej = QHBoxLayout()
        bar_tej.setSpacing(6)
        for b in [self._btn_tej, self._btn_export_tej, self._btn_tej_dashboard, self._btn_sage]:
            bar_tej.addWidget(b)
        self._lbl_tej_status = QLabel("")
        self._lbl_tej_status.setStyleSheet(
            "padding: 3px 10px; border-radius: 10px; font-size: 8.5pt; font-weight: 600;"
        )
        self._lbl_tej_status.setVisible(False)
        bar_tej.addWidget(self._lbl_tej_status)
        bar_tej.addStretch()
        vl.addLayout(bar_tej)

        # ── Splitter : tableau retenues | détail bénéficiaires ────────────
        splitter = QSplitter(Qt.Orientation.Vertical)
        vl.addWidget(splitter, stretch=1)

        # Tableau retenues
        ret_box = QGroupBox("Lignes de retenue")
        ret_vl  = QVBoxLayout(ret_box)
        self._ret_table = self._make_table(RET_COLS)
        self._ret_table.doubleClicked.connect(self._edit_retenue)
        self._ret_table.selectionModel().currentRowChanged.connect(
        lambda current, previous: self._on_retenue_select(current.row())
        )
        ret_vl.addWidget(self._ret_table)
        splitter.addWidget(ret_box)

        # Tableau détail bénéficiaires
        det_box = QGroupBox("Détail bénéficiaires (sélectionner une retenue)")
        det_vl  = QVBoxLayout(det_box)
        det_bar = QHBoxLayout()
        self._btn_add_det = self._btn("➕ Ajouter bénéficiaire", "primary",
                                       self._add_detail)
        self._btn_del_det = self._btn("🗑 Supprimer",            "danger",
                                       self._del_detail)
        self._btn_print_det_sel = self._btn(
            "🖨️ Imprimer cette rubrique", "info",
            lambda: self._print_detail_beneficiaires(only_selected=True),
        )
        self._btn_print_det_all = self._btn(
            "🖨️ Imprimer tout le détail", "purple",
            lambda: self._print_detail_beneficiaires(only_selected=False),
        )
        det_bar.addWidget(self._btn_add_det)
        det_bar.addWidget(self._btn_del_det)
        det_bar.addSpacing(10)
        det_bar.addWidget(self._btn_print_det_sel)
        det_bar.addWidget(self._btn_print_det_all)
        det_bar.addStretch()
        det_vl.addLayout(det_bar)
        self._det_table = self._make_table(DET_COLS)
        det_vl.addWidget(self._det_table)
        splitter.addWidget(det_box)
        splitter.setSizes([300, 200])

        # ── Total ─────────────────────────────────────────────────────────
        tot_bar = QHBoxLayout()
        tot_bar.addStretch()
        tot_bar.addWidget(QLabel("TOTAL RETENUES :"))
        self._total_lbl = QLabel("0.000 D")
        tot_bar.addWidget(self._total_lbl)
        vl.addLayout(tot_bar)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        if hasattr(self, "_total_lbl"):
            self._total_lbl.setStyleSheet(
                f"color: {COLORS['danger']}; font-weight: bold; font-size: 13pt;"
            )
        if hasattr(self, "_lbl_tej_status") and self._lbl_tej_status.isVisible():
            self._update_tej_status_badge(getattr(self, "_last_retenues", []))

    # ── Helpers UI ────────────────────────────────────────────────────────────
    @staticmethod
    def _btn(label, style, slot):
        colors = {"success":("#198754","#157347"), "primary":("#0d6efd","#0b5ed7"),
                  "danger": ("#dc3545","#b02a37"), "info": ("#0ea5e9","#0284c7"),
                  "purple": ("#7c3aed","#6d28d9")}
        bg, hv = colors.get(style, ("#6c757d","#5a6268"))
        tc = "white"
        b = QPushButton(label)
        b.setStyleSheet(f"QPushButton{{background:{bg};color:{tc};border-radius:4px;"
                        f"padding:5px 12px;}}QPushButton:hover{{background:{hv};}}")
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _make_table(cols):
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels([c[0] for c in cols])
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setSortingEnabled(True)
        t.horizontalHeader().setStretchLastSection(True)
        for i, (_, w, _) in enumerate(cols):
            t.setColumnWidth(i, w)
        return t

    @staticmethod
    def _item(text, align=Qt.AlignmentFlag.AlignLeft):
        item = NumericItem(str(text))
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    # ── Chargement ────────────────────────────────────────────────────────────
    def load_data(self, declaration=None):
        """Charge les données de l'onglet depuis la base."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return
        try:
            from models import DeclarationMensuelle, PaieMensuelle, RetenueSource, StatutDeclaration, TejSubmissionLog
            from sqlalchemy.orm import selectinload
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                        .options(
                            selectinload(DeclarationMensuelle.retenue_source)
                            .selectinload(RetenueSource.details)
                        )
                        .filter_by(id=declaration.id).first())
                if decl:
                    # Auto-synchroniser le détail nominatif IRPP (Code 1) & CSS (Code 3) si la paie existe
                    # mais que les détails n'ont pas encore été générés (ex. anciens imports).
                    if decl.statut == StatutDeclaration.BROUILLON:
                        has_paie = session.query(PaieMensuelle.id).filter_by(declaration_id=decl.id).first() is not None
                        if has_paie:
                            by_code = {r.code: r for r in decl.retenue_source}
                            r1 = by_code.get(1)
                            r3 = by_code.get(3)
                            if r1 is None or not r1.details or r3 is None or not r3.details:
                                from paie_dialog_qt import synchroniser_paie_vers_declaration
                                synchroniser_paie_vers_declaration(session, decl.id)
                                session.commit()
                                decl = (session.query(DeclarationMensuelle)
                                        .options(
                                            selectinload(DeclarationMensuelle.retenue_source)
                                            .selectinload(RetenueSource.details)
                                        )
                                        .filter_by(id=declaration.id).first())
                    if decl:
                        # Vérifier s'il existe un dépôt TEJ confirmé (Accusé PDF / N° Confirmation)
                        self._decl_tej_conf = ""
                        conf_logs = (
                            session.query(TejSubmissionLog)
                            .filter(
                                TejSubmissionLog.declaration_id == decl.id,
                                TejSubmissionLog.statut.in_(["Déposé sur TEJ", "Confirmé"]),
                            )
                            .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                            .all()
                        )
                        for lg in conf_logs:
                            cn = (getattr(lg, "confirmation_num", None) or "").strip()
                            if cn:
                                self._decl_tej_conf = cn
                                break
                        self._update_tej_status_badge(decl.retenue_source)
                        self._populate(decl.retenue_source)
        except Exception as e:
            logger.error(f"RetenueSourceTabQt.load_data: {e}")

    def _sync_paie_rs_css(self):
        """Synchronise depuis la Paie du mois les lignes Code 1 (IRPP) et Code 3 (CSS) ainsi que le détail par salarié."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Aucune déclaration", "Sélectionnez d'abord une déclaration mensuelle.")
            return
        try:
            from models import PaieMensuelle
            from paie_dialog_qt import synchroniser_paie_vers_declaration
            with self._db_session() as session:
                nb = session.query(PaieMensuelle).filter_by(declaration_id=decl.id).count()
                if nb == 0:
                    styled_info(
                        self, "Aucune paie saisie",
                        "Aucune ligne de paie n'est enregistrée pour cette période.\n"
                        "Saisissez ou importez d'abord la paie dans Déclaration → Paie.",
                    )
                    return
                res = synchroniser_paie_vers_declaration(session, decl.id)
                session.commit()
            self.load_data(decl)
            self.data_changed.emit()
            if callable(self.refresh_callback):
                self.refresh_callback()
            styled_info(
                self,
                "RS & CSS Paie actualisés ✅",
                f"Détail salarié par salarié synchronisé ({res['nb_salaries']} salarié(s)) :\n\n"
                f"• Code 1 (IRPP Salaires) : {res['total_irpp']:,.3f} D\n"
                f"• Code 3 (CSS Salaires) : {res['total_css']:,.3f} D\n\n"
                "Cliquez sur la ligne Code 1 ou Code 3 pour afficher le détail nominatif ci-dessous.",
            )
        except Exception as e:
            logger.error(f"RetenueSourceTabQt._sync_paie_rs_css: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'actualiser RS & CSS depuis la paie :\n{e}")

    def _populate(self, retenues):
        t = self._ret_table
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)
            total = 0.0
            for r in sorted(retenues, key=lambda x: x.code):
                row = t.rowCount()
                t.insertRow(row)
                
                # Somme des détails actifs (hors certificats TEJ annulés)
                _active_dets = [d for d in r.details if getattr(d, "statut_tej", "Actif") != "Annulé"]
                sum_details_base = sum(d.base_retenue or 0 for d in _active_dets)
                sum_details_montant = sum(d.montant_retenue or 0 for d in _active_dets)
                
                reste_base = max(0.0, (r.assiette or 0) - sum_details_base)
                reste_montant = max(0.0, (r.montant or 0) - sum_details_montant)
                
                display_taux = r.taux if (r.taux and r.taux > 0) else RETENUE_TAUX.get(r.code, 0.0)
                
                vals = [str(r.code), r.intitule or "",
                        f"{r.assiette or 0:.3f}",
                        f"{sum_details_base:.3f}",
                        f"{reste_base:.3f}",
                        f"{display_taux*100:.1f}%",
                        f"{r.montant or 0:.3f}",
                        f"{sum_details_montant:.3f}",
                        f"{reste_montant:.3f}"]
                        
                for c, (v, (_, _, align)) in enumerate(zip(vals, RET_COLS)):
                    item = self._item(v, align)
                    # Colorer la ligne si c'est incomplet (Base ou Montant)
                    if reste_base > 0.001 or reste_montant > 0.001:
                        item.setForeground(QColor("#c90"))
                    t.setItem(row, c, item)
                it0 = t.item(row, 0)
                if it0:
                    it0.setData(Qt.ItemDataRole.UserRole, r.id)
                total += r.montant or 0
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)
        self._total_lbl.setText(f"{total:.3f} D")
        self._det_table.setRowCount(0)

    # ── Sélection retenue → chargement détail ────────────────────────────────
    @Slot(int)
    def _on_retenue_select(self, row):
        if row < 0:
            self._det_table.setRowCount(0)
            return
        it = self._ret_table.item(row, 0)
        if not it:
            self._det_table.setRowCount(0)
            return
        retenue_id = it.data(Qt.ItemDataRole.UserRole)
        if not retenue_id:
            return
        try:
            from models import RetenueSource
            from sqlalchemy.orm import selectinload
            with self._db_session() as session:
                r = (session.query(RetenueSource)
                     .options(selectinload(RetenueSource.details))
                     .filter_by(id=retenue_id).first())
                if r:
                    self._populate_detail(r.details, retenue_code=r.code)
        except Exception as e:
            logger.error(f"_on_retenue_select: {e}")

    def _update_tej_status_badge(self, retenues) -> None:
        """Met à jour le badge de statut de dépôt TEJ de la déclaration courante."""
        if not hasattr(self, "_lbl_tej_status"):
            return
        self._last_retenues = retenues or []
        from theme_qt import badge_style
        if self._decl_tej_conf:
            short_ref = self._decl_tej_conf if len(self._decl_tej_conf) <= 18 else f"{self._decl_tej_conf[:15]}…"
            self._lbl_tej_status.setText(f"✅ Déposé sur TEJ (N° {short_ref})")
            self._lbl_tej_status.setToolTip(f"Dépôt TEJ confirmé — N° confirmation : {self._decl_tej_conf}")
            self._lbl_tej_status.setStyleSheet(
                badge_style("success", padding="3px 10px", radius=10, bold=True) + " font-size: 8.5pt;"
            )
            self._lbl_tej_status.setVisible(True)
        elif any(
            (r.montant or 0) > 0 and r.code not in RS_CODES_SALAIRES_HORS_TEJ
            for r in (retenues or [])
        ):
            self._lbl_tej_status.setText("⏳ Non déposé sur TEJ")
            self._lbl_tej_status.setToolTip("Aucun accusé de dépôt TEJ confirmé pour cette déclaration.")
            self._lbl_tej_status.setStyleSheet(
                badge_style("warning", padding="3px 10px", radius=10, bold=False) + " font-size: 8.5pt;"
            )
            self._lbl_tej_status.setVisible(True)
        else:
            self._lbl_tej_status.setVisible(False)

    def _populate_detail(self, details, retenue_code: Optional[int] = None):
        t = self._det_table
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)
            for d in details:
                row = t.rowCount()
                t.insertRow(row)
                raw_t = float(d.taux_retenue or 0.0)
                taux_disp = raw_t * 100.0 if 0.0 < raw_t < 0.5 else raw_t
                st_tej_raw = (getattr(d, "statut_tej", None) or "").strip()
                ref_tej_val = (getattr(d, "ref_tej", None) or "").strip()
                code_ret = getattr(d, "code_retenue", None)
                if code_ret is None:
                    code_ret = retenue_code
                if code_ret in RS_CODES_SALAIRES_HORS_TEJ:
                    tej_lbl = "📋 Décl. Employeur"
                    tej_color = QColor("#2563eb")
                    tej_tip = (
                        "Retenue sur salaires (Hors TEJ) : déclarée uniquement dans la "
                        "Déclaration Mensuelle et la Déclaration Employeur (Annexe 1)."
                    )
                elif st_tej_raw == "Annulé":
                    tej_lbl = "❌ Annulé TEJ"
                    tej_color = QColor("#dc2626")
                    tej_tip = f"Certificat annulé sur TEJ ({ref_tej_val or self._decl_tej_conf or '—'})"
                elif ref_tej_val or self._decl_tej_conf:
                    if st_tej_raw == "Rectifié":
                        tej_lbl = "✅ Déposé TEJ (Rect.)"
                    else:
                        tej_lbl = "✅ Déposé sur TEJ"
                    tej_color = QColor("#15803d")
                    tej_tip = f"Déposé sur TEJ — Réf / Confirmation : {ref_tej_val or self._decl_tej_conf}"
                else:
                    tej_lbl = "⏳ Non déposé"
                    tej_color = QColor("#b45309")
                    tej_tip = "En attente de dépôt TEJ / import d'accusé PDF"
                vals = [
                    d.nom_beneficiaire or "",
                    d.cin_beneficiaire or "",
                    d.identifiant_fiscal_beneficiaire or "",
                    _fmt_date_fr(getattr(d, "date_paiement", None)),
                    _fmt_date_fr(getattr(d, "date_creation", None)),
                    f"{d.base_retenue or 0:.3f}",
                    f"{taux_disp:.1f}%",
                    f"{d.montant_retenue or 0:.3f}",
                    tej_lbl,
                ]
                for c, (v, (_, _, align)) in enumerate(zip(vals, DET_COLS)):
                    it_cell = self._item(v, align)
                    if c == len(DET_COLS) - 1:
                        it_cell.setForeground(tej_color)
                        it_cell.setToolTip(tej_tip)
                    t.setItem(row, c, it_cell)
                it_det = t.item(row, 0)
                if it_det:
                    it_det.setData(Qt.ItemDataRole.UserRole, d.id)
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)

    # ── Impression PDF Détail des Bénéficiaires RS ───────────────────────────
    def _print_detail_beneficiaires(self, only_selected: bool = False) -> None:
        """Génère et affiche l'aperçu PDF du détail des bénéficiaires de retenue à la source."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        selected_ret_id: Optional[int] = None
        if only_selected:
            row = self._ret_table.currentRow()
            if row < 0:
                styled_warning(self, "Sélection requise", "Veuillez sélectionner une ligne de retenue dans le tableau supérieur.")
                return
            it = self._ret_table.item(row, 0)
            if it is not None:
                selected_ret_id = it.data(Qt.ItemDataRole.UserRole)
            if not selected_ret_id:
                styled_warning(self, "Sélection requise", "Veuillez sélectionner une ligne de retenue valide.")
                return

        try:
            import tempfile
            from models import DeclarationMensuelle, RetenueSource
            from sqlalchemy.orm import selectinload
            from paie_pdf_qt import afficher_apercu_pdf

            sections: list[dict] = []
            soc_info: dict[str, str] = {}
            mois_num = 1
            annee_num = 2026

            with self._db_session() as session:
                d_row = (
                    session.query(DeclarationMensuelle)
                    .options(
                        selectinload(DeclarationMensuelle.societe),
                        selectinload(DeclarationMensuelle.retenue_source).selectinload(RetenueSource.details),
                    )
                    .filter_by(id=decl.id)
                    .first()
                )
                if not d_row:
                    styled_warning(self, "Attention", "Déclaration introuvable.")
                    return
                mois_num = int(d_row.mois or 1)
                annee_num = int(d_row.annee or 2026)
                soc = d_row.societe
                soc_info = {
                    "nom": (soc.raison_sociale or "") if soc else "",
                    "mf": (soc.identifiant_fiscal or "") if soc else "",
                    "adresse": ", ".join(
                        p for p in [
                            getattr(soc, "adresse", "") if soc else "",
                            getattr(soc, "code_postal", "") if soc else "",
                            getattr(soc, "ville", "") if soc else "",
                        ] if p
                    ),
                }
                ret_rows = sorted(d_row.retenue_source, key=lambda x: int(x.code or 0))
                if only_selected and selected_ret_id is not None:
                    ret_rows = [r for r in ret_rows if r.id == selected_ret_id]

                for r in ret_rows:
                    dets = []
                    for d in sorted(
                        [x for x in r.details if (getattr(x, "statut_tej", "Actif") or "Actif") != "Annulé"],
                        key=lambda x: (
                            str(getattr(x, "date_paiement", "") or ""),
                            (x.nom_beneficiaire or "").upper(),
                        ),
                    ):
                        raw_t = float(d.taux_retenue or 0.0)
                        taux_disp = raw_t * 100.0 if 0.0 < raw_t < 0.5 else raw_t
                        dets.append({
                            "beneficiaire": (d.nom_beneficiaire or "").strip(),
                            "cin": (d.cin_beneficiaire or "").strip(),
                            "if": (d.identifiant_fiscal_beneficiaire or "").strip(),
                            "date_paiement": _fmt_date_fr(getattr(d, "date_paiement", None)),
                            "date_saisie": _fmt_date_fr(getattr(d, "date_creation", None)),
                            "base": float(d.base_retenue or 0.0),
                            "taux": taux_disp,
                            "montant": float(d.montant_retenue or 0.0),
                        })
                    if dets or only_selected:
                        sections.append({
                            "code": int(r.code or 0),
                            "intitule": r.intitule or _CODES_RETENUES.get(int(r.code or 0), f"Code {r.code}"),
                            "taux": float(r.taux or 0.0),
                            "base_glb": float(r.assiette or 0.0),
                            "montant_glb": float(r.montant or 0.0),
                            "details": dets,
                        })

            if not sections or all(not sec["details"] for sec in sections):
                styled_warning(
                    self,
                    "Aucun bénéficiaire",
                    "Aucun détail bénéficiaire saisi pour cette sélection.",
                )
                return

            suffix = f"code_{sections[0]['code']}" if only_selected else "tous"
            tmp_pdf = os.path.join(
                tempfile.gettempdir(),
                f"detail_beneficiaires_rs_{annee_num}_{mois_num:02d}_{suffix}.pdf",
            )
            generer_detail_beneficiaires_rs_pdf(
                tmp_pdf,
                soc_info=soc_info,
                mois=mois_num,
                annee=annee_num,
                sections=sections,
            )
            default_fn = f"Detail_Beneficiaires_RS_{annee_num}_{mois_num:02d}_{suffix}.pdf"
            title_dlg = (
                f"Détail Bénéficiaires RS — Code {sections[0]['code']} ({mois_num:02d}/{annee_num})"
                if only_selected
                else f"Détail Complet Bénéficiaires RS ({mois_num:02d}/{annee_num})"
            )
            afficher_apercu_pdf(self, tmp_pdf, default_filename=default_fn, title=title_dlg)
        except Exception as e:
            logger.error(f"_print_detail_beneficiaires: {e}", exc_info=True)
            styled_critical(self, "Erreur d'impression", f"Impossible de générer le PDF :\n{e}")

    # ── Actions retenue ───────────────────────────────────────────────────────
    def _check_decl_editable(self, decl) -> bool:
        """Refuse toute modification sur une déclaration validée, payée ou annulée."""
        from models import StatutDeclaration
        st = getattr(decl, "statut", None)
        if st in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(
                self, "Déclaration verrouillée",
                f"Impossible de modifier les retenues : la déclaration est {st.value}."
            )
            return False
        return True

    @Slot()
    def _add_retenue(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if not self._check_decl_editable(decl):
            return
        dlg = RetenueDialog(self, self.db_manager, decl.id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_data()
            self.refresh_callback()

    @Slot()
    def _edit_retenue(self):
        if not require_write(self):
            return
        row = self._ret_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une retenue.")
            return
        it = self._ret_table.item(row, 0)
        if not it:
            return
        retenue_id = it.data(Qt.ItemDataRole.UserRole)
        decl = self.get_current_declaration()
        if not decl or not self._check_decl_editable(decl):
            return
        try:
            from models import RetenueSource
            # Lire les données dans la session et les capturer AVANT fermeture
            # (évite l'expiration SQLAlchemy sur l'objet détaché passé au dialog)
            with self._db_session() as session:
                r = session.query(RetenueSource).filter_by(id=retenue_id).first()
                if not r:
                    return
                retenue_data = {
                    "id":       r.id,
                    "code":     r.code,
                    "intitule": r.intitule,
                    "assiette": r.assiette,
                    "taux":     r.taux,
                    "montant":  r.montant,
                }
            dlg = RetenueDialog(self, self.db_manager, decl.id,
                                retenue_id=retenue_id, retenue_data=retenue_data)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.load_data()
                self.refresh_callback()
        except Exception as e:
            logger.error(f"_edit_retenue: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _del_retenue(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl or not self._check_decl_editable(decl):
            return
        row = self._ret_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une retenue.")
            return
        if QMessageBox.question(self, "Confirmation", "Supprimer cette retenue ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        it = self._ret_table.item(row, 0)
        if not it:
            return
        retenue_id = it.data(Qt.ItemDataRole.UserRole)
        try:
            from models import DeclarationMensuelle, FactureAchat, RetenueSource
            with self._db_session() as session:
                r = session.query(RetenueSource).filter_by(id=retenue_id).first()
                if r:
                    det_ids = [d.id for d in r.details if d.id is not None]
                    if det_ids:
                        session.query(FactureAchat).filter(
                            FactureAchat.retenue_detail_id.in_(det_ids)
                        ).update({FactureAchat.retenue_detail_id: None}, synchronize_session=False)
                    decl_id_r = r.declaration_id
                    session.delete(r)
                    session.flush()
                    dm = session.get(DeclarationMensuelle, decl_id_r)
                    if dm is not None:
                        dm.calculate_total()
            self.load_data()
            self.refresh_callback()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _save_all(self):
        if self.save_data():
            styled_info(self, "Succès", "Retenues sauvegardées.")

    def save_data(self) -> bool:
        """Les modifications sont déjà en DB via les dialogs, on rafraîchit simplement."""
        self.refresh_callback()
        return True

    # ── Importation TEJ ───────────────────────────────────────────────────────
    @Slot()
    def _import_tej(self):
        """Importer les certificats de retenue à la source depuis la plateforme TEJ (Excel / CSV)."""
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration avant d'importer.")
            return

        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Sélectionner l'export TEJ des certificats",
            "",
            "Fichiers TEJ (*.xlsx *.xls *.csv *.xml);;Excel (*.xlsx *.xls);;CSV (*.csv);;XML TEJ (*.xml);;Tous les fichiers (*.*)"
        )
        if not path:
            return

        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt

        try:
            from import_tej_qt import read_tej_certificates, TejImportPreviewDialog, apply_tej_import_to_db

            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                certs = read_tej_certificates(path)
            finally:
                QApplication.restoreOverrideCursor()

            if not certs:
                styled_warning(self, "Attention", "Aucun certificat de retenue valide trouvé dans le fichier sélectionné.")
                return

            societe_nom = ""
            if hasattr(decl, 'societe') and decl.societe:
                societe_nom = decl.societe.raison_sociale

            dlg = TejImportPreviewDialog(self, certs, default_mois=decl.mois, default_annee=decl.annee, societe_nom=societe_nom)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

            selected_certs = dlg.selected_certificates
            cancelled_certs = dlg.cancelled_certificates
            if not selected_certs and not cancelled_certs:
                styled_warning(self, "Attention", "Aucun certificat sélectionné pour l'importation.")
                return

            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                with self._db_session() as session:
                    summary = apply_tej_import_to_db(
                        session=session,
                        declaration_id=decl.id,
                        societe_id=decl.societe_id,
                        certificates=selected_certs,
                        replace_existing=dlg.replace_existing,
                        cancelled_certificates=cancelled_certs
                    )

                self.refresh_callback()
            finally:
                QApplication.restoreOverrideCursor()

            nb_codes = len(summary.get('codes', {}))
            total_c = summary.get('total_certs', 0)
            n_annules = summary.get('annules_supprimes', 0)
            n_rectifies = summary.get('rectifies_remplaces', 0)
            tiers_updates = summary.get('tiers_mis_a_jour', [])

            details_str = "\n".join(
                f"  • Case {code} ({info['label'][:35]}...) : {info['count']} certificats, Base = {info['base']:,.3f} D, Retenue = {info['rs']:,.3f} D"
                for code, info in sorted(summary.get('codes', {}).items())
            )
            extra = ""
            if n_annules:
                extra += f"\n🗑️ Certificats ANNULÉS supprimés de la base : {n_annules}"
            if n_rectifies:
                extra += f"\n🔄 Certificats RECTIFIÉS remplacés : {n_rectifies}"

            # Section mise à jour des fiches Tiers
            tiers_section = ""
            if tiers_updates:
                tiers_section = (
                    f"\n\n📋 Fiches fournisseurs mises à jour ({len(tiers_updates)}) :\n"
                    + "\n".join(tiers_updates)
                )
            else:
                tiers_section = "\n\n✅ Fiches fournisseurs : déjà à jour (aucune modification)."

            styled_info(
                self,
                "Importation TEJ réussie ✅",
                f"Importation terminée avec succès !{extra}\n\n"
                f"Total certificats importés : {total_c}\n"
                f"Cases DGI mises à jour : {nb_codes}\n\n"
                f"Répartition par case :\n{details_str}"
                f"{tiers_section}"
            )
        except Exception as e:
            logger.error(f"_import_tej error: {e}", exc_info=True)
            styled_critical(self, "Erreur importation TEJ", f"Une erreur est survenue lors de l'import : {e}")

    @Slot()
    def _export_tej(self):
        """Exporte les certificats de retenue à la source au format officiel TEJ (XML)."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration avant d'exporter vers TEJ.")
            return

        try:
            from export_tej import TejExportDialog
            dlg = TejExportDialog(self, self.db_manager, decl.id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_export_tej error: {e}", exc_info=True)
            styled_critical(self, "Erreur export TEJ", f"Impossible d'ouvrir l'export TEJ :\n{e}")

    @Slot()
    def _export_tej_loyers(self):
        """Ouvre le formulaire indépendant d'export TEJ XML pour les retenues sur loyers."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration avant d'exporter les loyers vers TEJ.")
            return
        try:
            from export_tej import TejLoyersExportDialog
            dlg = TejLoyersExportDialog(self, self.db_manager, decl.id)
            dlg.exec()
        except Exception as e:
            logger.error(f"_export_tej_loyers error: {e}", exc_info=True)
            styled_critical(self, "Erreur export TEJ Loyers", f"Impossible d'ouvrir l'export TEJ Loyers :\n{e}")

    def _open_tej_dashboard(self):
        """Ouvre le tableau de bord TEJ (historique des dépôts)."""
        decl = self.get_current_declaration()
        declaration_id = decl.id if decl else None
        societe_id = decl.societe_id if decl else None

        try:
            from export_tej import TejDashboardDialog
            dlg = TejDashboardDialog(self, self.db_manager, societe_id=societe_id, declaration_id=declaration_id)
            dlg.exec()
            if getattr(dlg, "_retenues_modified", False) and self.refresh_callback:
                self.refresh_callback()
        except Exception as e:
            logger.error(f"_open_tej_dashboard error: {e}", exc_info=True)
            styled_critical(self, "Erreur Dashboard TEJ", f"Impossible d'ouvrir le dashboard TEJ :\n{e}")

    @Slot()
    def _export_sage100_rs(self):
        """Exporte les retenues à la source de la déclaration courante dans un
        fichier texte compatible avec le modèle d'échange Sage 100 (DME) :
        journal d'OD avec débit fournisseur et crédit État RS (432000).
        """
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        import config_manager
        current_params = config_manager.get_sage100_rs_params(decl.societe_id)
        dlg = _Sage100RsParamsDialog(self, current_params)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_params:
            return
        params = dlg.result_params
        config_manager.set_sage100_rs_params(decl.societe_id, params)

        societe_nom = decl.societe.raison_sociale if hasattr(decl, 'societe') and decl.societe else "Societe"
        safe_name = "".join(c if c.isalnum() or c in ('-', '_') else '_' for c in societe_nom)

        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Sage 100 (DME) — Retenues à la source (OD)",
            f"sage100_rs_{safe_name}_{decl.mois:02d}_{decl.annee}.txt",
            "Texte (*.txt);;Tous (*.*)"
        )
        if not path:
            return

        try:
            import calendar
            from models import RetenueDetail
            with self._db_session() as session:
                details = (session.query(RetenueDetail)
                           .filter_by(declaration_id=decl.id)
                           .order_by(RetenueDetail.id.asc()).all())

            if not details:
                styled_warning(self, "Attention", "Aucun bénéficiaire de retenue à exporter.")
                return

            lignes = []

            def fmt(v):
                try:
                    return f"{float(v or 0):.3f}".replace(".", ",")
                except (TypeError, ValueError):
                    return "0,000"

            def add(date_, piece, compte, libelle, debit, credit, compte_aux=""):
                lignes.append(
                    f"{params['journal']};{piece};{date_};{libelle};{compte};"
                    f"{compte_aux};{fmt(debit)};{fmt(credit)}")

            last_day = calendar.monthrange(decl.annee, decl.mois)[1]
            date_ecriture = f"{last_day:02d}/{decl.mois:02d}/{decl.annee}"
            piece = f"RS{decl.mois:02d}{decl.annee}"

            from constants import RS_CODES_SALAIRES_HORS_TEJ
            total_rs = 0.0
            count_entries = 0
            for det in details:
                if getattr(det, "statut_tej", "Actif") == "Annulé":
                    continue
                mt = round(float(det.montant_retenue or 0), 3)
                if mt <= 0:
                    continue

                benef = (det.nom_beneficiaire or "Beneficiaire").strip()
                code_txt = f" C{det.code_retenue}" if det.code_retenue else ""
                lib = f"RS {benef[:22]}{code_txt}"
                aux = (det.identifiant_fiscal_beneficiaire or det.cin_beneficiaire or "").strip()

                # Compte État RS : utiliser le compte spécifique de la case si disponible
                # sinon tomber sur le compte générique (Point 7)
                case_key = f"compte_case_{det.code_retenue}" if det.code_retenue else None
                compte_etat = (
                    params.get(case_key) or params['compte_etat_rs']
                    if case_key else params['compte_etat_rs']
                )

                # Débit tiers (Personnel 425000 pour salaires, sinon Fournisseur 401100)
                c_debit = "425000" if det.code_retenue in RS_CODES_SALAIRES_HORS_TEJ else params['compte_fournisseur']
                add(date_ecriture, piece, c_debit, lib, mt, 0, compte_aux=aux)
                # Crédit État Retenues à la source (compte spécifique par case)
                add(date_ecriture, piece, compte_etat, lib, 0, mt)
                total_rs += mt
                count_entries += 1

            if not lignes:
                styled_warning(self, "Attention", "Aucune retenue avec montant positif à exporter.")
                return

            with open(path, "w", encoding="cp1252", errors="replace", newline="") as fh:
                fh.write("\r\n".join(lignes) + "\r\n")

            styled_info(
                self, "Export Sage 100 OD réussi ✅",
                f"Fichier : {os.path.basename(path)}\n"
                f"Journal : {params['journal']}\n"
                f"Bénéficiaires exportés : {count_entries}\n"
                f"Total Retenues : {total_rs:,.3f} D\n"
                f"Lignes d'écriture : {len(lignes)}\n\n"
                "⚠️ Les écritures respectent l'équilibre strict Débit = Crédit et le format décimal Sage (virgule)."
            )
        except Exception as e:
            logger.error(f"_export_sage100_rs: {e}", exc_info=True)
            styled_critical(self, "Erreur export Sage 100 RS", str(e))

    # ── Contrats de Location & Loyers ──────────────────────────────────────────
    @Slot()
    def _open_contrats_location(self):
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        from contrats_location_dialog_qt import ContratsLocationDialogQt
        dlg = ContratsLocationDialogQt(
            self,
            self._db_session,
            societe_id=decl.societe_id,
            current_declaration_id=decl.id
        )
        dlg.contrats_updated.connect(self._on_contrats_updated)
        dlg.exec()

    def _on_contrats_updated(self):
        self.load_data()
        self.refresh_callback()

    @Slot()
    def _sync_loyers(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if not self._check_decl_editable(decl):
            return
        try:
            from contrats_location_dialog_qt import synchroniser_retenues_loyers
            with self._db_session() as session:
                res = synchroniser_retenues_loyers(session, decl.id)

            if res["count"] == 0:
                styled_info(self, "Retenues sur Loyers", "Aucun contrat de location actif trouvé pour ce mois.")
            else:
                styled_info(
                    self, "Retenues sur Loyers Mises à Jour",
                    f"✅ {res['count']} contrat(s) de location synchronisé(s) dans la déclaration !\n\n"
                    f"• Total Loyers HT : {res['total_loyers']:.3f} DT\n"
                    f"• Total Retenue Source : {res['total_rs']:.3f} DT\n\n"
                    "Les certificats TEJ sont prêts pour l'exportation."
                )
            self.load_data()
            self.refresh_callback()
        except Exception as e:
            logger.error(f"_sync_loyers: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la mise à jour des retenues sur loyers : {e}")

    # ── Actions détail bénéficiaire ───────────────────────────────────────────
    @Slot()
    def _add_detail(self):
        if not require_write(self):
            return
        row = self._ret_table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez d'abord une retenue.")
            return
        it = self._ret_table.item(row, 0)
        if not it:
            return
        retenue_id = it.data(Qt.ItemDataRole.UserRole)
        if not retenue_id:
            return
        decl = self.get_current_declaration()
        if not decl or not self._check_decl_editable(decl):
            return
        
        old_sum_a, old_sum_m = 0.0, 0.0
        with self._db_session() as session:
            try:
                from models import RetenueSource
                from sqlalchemy.orm import selectinload
                r = session.query(RetenueSource).options(selectinload(RetenueSource.details)).filter_by(id=retenue_id).first()
                if r:
                    active_dets = [
                        d for d in r.details
                        if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"
                    ]
                    old_sum_a = sum(d.base_retenue or 0 for d in active_dets)
                    old_sum_m = sum(d.montant_retenue or 0 for d in active_dets)
            except Exception as e:
                logger.debug(f"_edit_retenue old_sums: {e}")

        dlg = RetenueDetailDialog(self, self.db_manager, retenue_id, decl.id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._on_retenue_select(row)
            self._refresh_retenue_totals(retenue_id, old_sum_a, old_sum_m)
            self.refresh_callback()

    @Slot()
    def _del_detail(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl or not self._check_decl_editable(decl):
            return
        det_row = self._det_table.currentRow()
        if det_row < 0:
            styled_warning(self, "Attention", "Sélectionnez un bénéficiaire.")
            return
        if QMessageBox.question(self, "Confirmation", "Supprimer ce bénéficiaire ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        it = self._det_table.item(det_row, 0)
        if not it:
            return
        detail_id = it.data(Qt.ItemDataRole.UserRole)
        if not detail_id:
            return

        retenue_id = None
        old_sum_a, old_sum_m = 0.0, 0.0
        try:
            from models import FactureAchat, RetenueDetail, RetenueSource
            from sqlalchemy.orm import selectinload
            with self._db_session() as session:
                d = session.query(RetenueDetail).filter_by(id=detail_id).first()
                if d:
                    retenue_id = d.retenue_id
                    r = session.query(RetenueSource).options(selectinload(RetenueSource.details)).filter_by(id=retenue_id).first()
                    if r:
                        active_dets = [det for det in r.details if (getattr(det, "statut_tej", "Actif") or "Actif") != "Annulé"]
                        old_sum_a = sum(det.base_retenue or 0 for det in active_dets)
                        old_sum_m = sum(det.montant_retenue or 0 for det in active_dets)
                    session.query(FactureAchat).filter(
                        FactureAchat.retenue_detail_id == detail_id
                    ).update({FactureAchat.retenue_detail_id: None}, synchronize_session=False)
                    session.delete(d)
                    
            if retenue_id is not None:
                ret_row = self._ret_table.currentRow()
                self._on_retenue_select(ret_row)
                self._refresh_retenue_totals(retenue_id, old_sum_a, old_sum_m)
                self.refresh_callback()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _refresh_retenue_totals(self, retenue_id, old_sum_a=None, old_sum_m=None):
        """Recalcule assiette+montant si un suivi implicite est détecté / limite auto-écrasement."""
        try:
            from models import DeclarationMensuelle, RetenueSource
            from sqlalchemy.orm import selectinload
            with self._db_session() as session:
                r = (session.query(RetenueSource)
                     .options(selectinload(RetenueSource.details))
                     .filter_by(id=retenue_id).first())
                if r:
                    active_dets = [d for d in r.details if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"]
                    new_sum_a = sum(d.base_retenue or 0 for d in active_dets)
                    new_sum_m = sum(d.montant_retenue or 0 for d in active_dets)
                    
                    if old_sum_a is None: old_sum_a = new_sum_a
                    if old_sum_m is None: old_sum_m = new_sum_m

                    tol = 0.001
                    track_a = (abs((r.assiette or 0) - old_sum_a) <= tol) or (r.assiette or 0) == 0
                    track_m = (abs((r.montant or 0) - old_sum_m) <= tol) or (r.montant or 0) == 0

                    if track_a:
                        r.assiette = new_sum_a
                    elif new_sum_a > (r.assiette or 0):
                        r.assiette = new_sum_a
                        
                    if track_m:
                        r.montant = new_sum_m
                    elif new_sum_m > (r.montant or 0):
                        r.montant = new_sum_m
                    session.flush()
                    dm = session.get(DeclarationMensuelle, r.declaration_id)
                    if dm is not None:
                        dm.calculate_total()

            self.load_data()
        except Exception as e:
            logger.error(f"_refresh_retenue_totals: {e}")

    # ── DB session ────────────────────────────────────────────────────────────
    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Paramètres Sage 100 OD Retenues à la source
# ─────────────────────────────────────────────────────────────────────────────
class _Sage100RsParamsDialog(QDialog):
    """Dialogue de configuration des comptes Sage 100 pour l'OD des Retenues à la source."""

    # Champs fixes (journal + comptes généraux)
    BASE_FIELDS = [
        ("journal",            "Code journal OD (défaut OD)"),
        ("compte_fournisseur", "Compte Fournisseur général (défaut 401100)"),
        ("compte_etat_rs",     "Compte État RS générique (si case non listée)"),
    ]

    def __init__(self, parent, params: dict):
        super().__init__(parent)
        self.setWindowTitle("⚙️  Paramètres Sage 100 — Retenues à la source (OD)")
        self.setMinimumWidth(520)
        self.result_params = None

        # Import ici pour accéder à SAGE100_RS_CASE_ACCOUNTS
        import config_manager as _cm
        self._case_accounts = _cm.SAGE100_RS_CASE_ACCOUNTS

        vl = QVBoxLayout(self)
        info = QLabel(
            "Configurez les comptes comptables pour l'écriture d'OD des Retenues à la source.\n"
            "Chaque case DGI peut avoir son propre compte État RS (colonne droite).\n"
            "Si une case ne figure pas ci-dessous, le compte État RS générique est utilisé."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#6c757d;font-size:9pt;")
        vl.addWidget(info)

        form = QFormLayout()
        form.setSpacing(6)
        self._edits: dict[str, QLineEdit] = {}

        # Champs fixes
        for key, label in self.BASE_FIELDS:
            ed = QLineEdit(str(params.get(key, "")))
            self._edits[key] = ed
            form.addRow(label + " :", ed)

        # Champs par case
        from PySide6.QtWidgets import QFrame
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        form.addRow(sep)
        lbl_header = QLabel("Comptes État RS par case DGI :")
        lbl_header.setStyleSheet("font-weight:600;font-size:9pt;")
        form.addRow(lbl_header)

        for code, (default_acc, short_lbl) in sorted(self._case_accounts.items()):
            key = f"compte_case_{code}"
            ed = QLineEdit(str(params.get(key, default_acc)))
            self._edits[key] = ed
            form.addRow(f"Case {code} — {short_lbl} :", ed)

        vl.addLayout(form)

        bar = QHBoxLayout()
        btn_ok = QPushButton("💾 Exporter")
        btn_ok.setStyleSheet("background:#1565C0;color:white;border-radius:6px;padding:7px 18px;font-weight:600;")
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(self.reject)
        bar.addStretch()
        bar.addWidget(btn_cancel)
        bar.addWidget(btn_ok)
        vl.addLayout(bar)

    def _on_ok(self):
        self.result_params = {k: ed.text().strip() for k, ed in self._edits.items()}
        if not self.result_params.get("journal"):
            styled_warning(self, "Attention", "Le code journal est obligatoire.")
            return
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Ajouter / Modifier une retenue
# ─────────────────────────────────────────────────────────────────────────────
class RetenueDialog(QDialog):
    def __init__(self, parent, db_manager, declaration_id,
                 retenue=None, retenue_id=None, retenue_data=None):
        """Dialog création/modification d'une RetenueSource.

        Args:
            retenue:      Objet SQLAlchemy (legacy, déprécié — risque détachement)
            retenue_id:   ID de la retenue à modifier
            retenue_data: dict {'id','code','intitule','assiette','taux','montant'}
                          Préférer ce paramètre pour éviter l'expiration SQLAlchemy.
        """
        super().__init__(parent)
        self.db_manager     = db_manager
        self.declaration_id = declaration_id
        self.retenue        = retenue       # conservé pour compatibilité _save()
        self.retenue_id     = retenue_id or (retenue.id if retenue else None)
        self.retenue_data   = retenue_data  # dict snapshot — pas d'expiration
        is_edit = bool(retenue_id or retenue or retenue_data)
        self.setWindowTitle("Retenue" + (" (Modification)" if is_edit else " (Nouvelle)"))
        self.setModal(True)
        self.setMinimumWidth(420)
        self._build()
        if is_edit:
            self._load()

    def _build(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()
        fl.setSpacing(10)

        self._code_combo = QComboBox()
        self._code_combo.wheelEvent = lambda event: event.ignore()
        for code, label in RETENUE_CODES:
            self._code_combo.addItem(f"{code} — {label}", userData=code)
        self._code_combo.currentIndexChanged.connect(self._on_code_changed)
        fl.addRow("Code :", self._code_combo)

        self._intitule = QLineEdit()
        fl.addRow("Intitulé :", self._intitule)

        self._assiette_spin = self._spin()
        self._assiette_spin.valueChanged.connect(self._recalc)
        fl.addRow("Assiette (D) :", self._assiette_spin)

        self._taux_spin = self._spin(max_val=1.0, dec=4)
        self._taux_spin.valueChanged.connect(self._recalc)
        fl.addRow("Taux (ex: 0.10) :", self._taux_spin)

        self._montant_spin = self._spin(max_val=999_999_999, dec=3)
        fl.addRow("Montant (D) :", self._montant_spin)

        vl.addLayout(fl)

        btn_bar = QHBoxLayout()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet("background:#198754;color:white;padding:5px 14px;"
                             "border-radius:4px;")
        btn_ok.clicked.connect(self._save)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(self.reject)
        btn_bar.addStretch()
        btn_bar.addWidget(btn_ok)
        btn_bar.addWidget(btn_cancel)
        vl.addLayout(btn_bar)

        self._on_code_changed(0)

    @staticmethod
    def _spin(max_val=999_999_999, dec=3):
        s = QDoubleSpinBox()
        s.setMinimum(0); s.setMaximum(max_val); s.setDecimals(dec)
        s.setValue(0.0); s.setMinimumWidth(150)
        s.wheelEvent = lambda event: event.ignore()
        return s

    def _on_code_changed(self, _):
        code = self._code_combo.currentData()
        for c, lbl in RETENUE_CODES:
            if c == code:
                self._intitule.setText(lbl)
                self._taux_spin.setValue(RETENUE_TAUX.get(code, 0))
                break
        self._recalc()

    def _recalc(self):
        code = self._code_combo.currentData()
        if code not in (1, 2):  # Si différent de Salaires (calcul progressif), on calcule automatiquement
            m = round(self._assiette_spin.value() * self._taux_spin.value(), 3)
            self._montant_spin.setValue(m)

    def _load(self):
        """Remplit les champs depuis retenue_data (dict snapshot) ou l'objet SQLAlchemy."""
        # Priorité au dict snapshot (pas d'expiration SQLAlchemy)
        if self.retenue_data:
            d = self.retenue_data
            code     = d.get("code") or 0
            intitule = d.get("intitule") or ""
            assiette = d.get("assiette") or 0.0
            taux     = d.get("taux") or 0.0
            montant  = d.get("montant") or 0.0
        elif self.retenue:
            r = self.retenue
            code     = r.code or 0
            intitule = r.intitule or ""
            assiette = r.assiette or 0.0
            taux     = r.taux or 0.0
            montant  = r.montant or 0.0
        else:
            return

        # Bloquer temporairement le signal pour éviter _on_code_changed
        # d'écraser l'intitulé personnalisé ou le taux de la DB
        self._code_combo.blockSignals(True)
        for i in range(self._code_combo.count()):
            if self._code_combo.itemData(i) == code:
                self._code_combo.setCurrentIndex(i)
                break
        self._code_combo.blockSignals(False)

        self._intitule.setText(intitule)
        self._assiette_spin.setValue(assiette)
        # Utiliser le taux de la DB, ou le taux par défaut si la DB a 0
        final_taux = taux if taux > 0.0001 else RETENUE_TAUX.get(code, 0.0)
        self._taux_spin.setValue(final_taux)
        # Forcer la valeur DB (code 5 barème progressif ou montant manuel)
        self._montant_spin.setValue(montant)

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

    def _save(self):
        try:
            from models import RetenueSource
            code     = self._code_combo.currentData()
            intitule = self._intitule.text().strip()
            assiette = self._assiette_spin.value()
            taux     = self._taux_spin.value()
            montant  = self._montant_spin.value()

            with self._db_session() as session:
                rid = self.retenue_id or (self.retenue.id if self.retenue else None)
                if rid:
                    r = session.query(RetenueSource).filter_by(id=rid).first()
                else:
                    r = RetenueSource(declaration_id=self.declaration_id)
                    session.add(r)
                if not r:
                    raise ValueError(f"Retenue id={rid} introuvable")
                setattr(r, 'code', code)
                setattr(r, 'intitule', intitule)
                setattr(r, 'assiette', assiette)
                setattr(r, 'taux', taux)
                setattr(r, 'montant', montant)
                session.flush()
                from models import DeclarationMensuelle
                dm = session.get(DeclarationMensuelle, self.declaration_id)
                if dm is not None:
                    dm.calculate_total()
            self.accept()
        except Exception as e:
            logger.error(f"RetenueDialog._save: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Ajouter un bénéficiaire
# ─────────────────────────────────────────────────────────────────────────────
class RetenueDetailDialog(QDialog):
    def __init__(self, parent, db_manager, retenue_id, declaration_id):
        super().__init__(parent)
        self.db_manager     = db_manager
        self.retenue_id     = retenue_id
        self.declaration_id = declaration_id
        self.setWindowTitle("Ajouter un bénéficiaire")
        
        # Récupération du code de la retenue pour la logique de calcul
        self.retenue_code = 0
        with self._db_session() as session:
            from models import RetenueSource
            r = session.query(RetenueSource).filter_by(id=retenue_id).first()
            if r:
                self.retenue_code = r.code

        self.setModal(True)
        self.setMinimumWidth(420)
        self._build()
        # Initialiser le taux depuis les constantes selon le code de la retenue
        taux_initial = RETENUE_TAUX.get(self.retenue_code, 0.0)
        self._taux_spin.setValue(taux_initial)
        self._recalc()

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
        vl = QVBoxLayout(self)
        fl = QFormLayout(); fl.setSpacing(10)

        self._nom  = QLineEdit()
        self._cin  = QLineEdit()
        self._if_  = QLineEdit()
        self._date_paiement = QLineEdit()
        self._date_paiement.setPlaceholderText("JJ/MM/AAAA")
        from datetime import date as _date
        self._date_saisie = QLineEdit(_date.today().strftime("%d/%m/%Y"))
        self._date_saisie.setPlaceholderText("JJ/MM/AAAA")
        fl.addRow("Nom bénéficiaire * :", self._nom)
        fl.addRow("CIN :", self._cin)
        fl.addRow("Identifiant fiscal :", self._if_)
        fl.addRow("Date paiement :", self._date_paiement)
        fl.addRow("Date saisie :", self._date_saisie)

        self._base_spin = QDoubleSpinBox()
        self._base_spin.setMaximum(999_999_999); self._base_spin.setDecimals(3)
        self._base_spin.wheelEvent = lambda event: event.ignore()
        self._base_spin.valueChanged.connect(self._recalc)
        fl.addRow("Base retenue (D) :", self._base_spin)

        self._taux_spin = QDoubleSpinBox()
        self._taux_spin.setMaximum(1.0); self._taux_spin.setDecimals(4)
        self._taux_spin.wheelEvent = lambda event: event.ignore()
        self._taux_spin.valueChanged.connect(self._recalc)
        fl.addRow("Taux :", self._taux_spin)

        self._montant_spin = QDoubleSpinBox()
        self._montant_spin.setMaximum(999_999_999); self._montant_spin.setDecimals(3)
        self._montant_spin.wheelEvent = lambda event: event.ignore()
        fl.addRow("Montant (D) :", self._montant_spin)

        vl.addLayout(fl)

        bar = QHBoxLayout()
        ok = QPushButton("💾 Ajouter")
        ok.setStyleSheet("background:#198754;color:white;padding:5px 14px;"
                         "border-radius:4px;")
        ok.clicked.connect(self._save)
        ca = QPushButton("Annuler"); ca.clicked.connect(self.reject)
        bar.addStretch(); bar.addWidget(ok); bar.addWidget(ca)
        vl.addLayout(bar)

    def _recalc(self):
        if hasattr(self, 'retenue_code') and self.retenue_code not in (1, 2):
            m = round(self._base_spin.value() * self._taux_spin.value(), 3)
            self._montant_spin.setValue(m)

    def _save(self):
        if not self._nom.text().strip():
            styled_warning(self, "Attention", "Saisissez le nom du bénéficiaire.")
            return
        try:
            from models import DeclarationMensuelle, RetenueDetail, RetenueSource
            with self._db_session() as session:
                r_obj = session.query(RetenueSource).filter_by(id=self.retenue_id).first()
                decl_obj = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                d = RetenueDetail(
                    retenue_id=self.retenue_id,
                    declaration_id=self.declaration_id,
                    code_retenue=(r_obj.code if r_obj else self.retenue_code) or None,
                    intitule_retenue=(r_obj.intitule if r_obj else None),
                    mois=(decl_obj.mois if decl_obj else None),
                    statut_tej="Actif",
                    nom_beneficiaire=self._nom.text().strip(),
                    cin_beneficiaire=self._cin.text().strip() or None,
                    identifiant_fiscal_beneficiaire=self._if_.text().strip() or None,
                    date_paiement=self._date_paiement.text().strip() or None,
                    date_creation=self._date_saisie.text().strip() or None,
                    base_retenue=self._base_spin.value(),
                    taux_retenue=self._taux_spin.value(),
                    montant_retenue=self._montant_spin.value(),
                )
                session.add(d)
                session.commit()
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))


def generer_detail_beneficiaires_rs_pdf(
    output_path: str,
    soc_info: dict[str, str],
    mois: int,
    annee: int,
    sections: list[dict],
) -> str:
    """Génère le PDF A4 Paysage du détail nominatif des bénéficiaires de retenue à la source."""
    from datetime import datetime
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from constants import MOIS_NOMS
    from paie_pdf_qt import _NumberedCanvas, montant_en_lettres
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import os as _os

    try:
        from documents_salaries_pdf import _ensure_arabic_fonts, _ar
        font_reg, font_bold = _ensure_arabic_fonts()
    except Exception:
        font_reg, font_bold = "Helvetica", "Helvetica-Bold"
        def _ar(text) -> str:
            return str(text or "")

    if font_reg != "Helvetica":
        font_i, font_bi = font_reg, font_bold
        for fname, fpath, kind in (
            ("ArialAR-Italic", r"C:\Windows\Fonts\ariali.ttf", "i"),
            ("ArialAR-BoldItalic", r"C:\Windows\Fonts\arialbi.ttf", "bi"),
        ):
            if _os.path.exists(fpath):
                try:
                    if fname not in pdfmetrics.getRegisteredFontNames():
                        pdfmetrics.registerFont(TTFont(fname, fpath))
                    if kind == "i":
                        font_i = fname
                    else:
                        font_bi = fname
                except Exception:
                    pass
        try:
            pdfmetrics.registerFontFamily(
                font_reg, normal=font_reg, bold=font_bold, italic=font_i, boldItalic=font_bi,
            )
        except Exception:
            pass

    def _esc(val) -> str:
        return _ar(str(val or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def _fmt_dt(val: float) -> str:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")

    mois_nom = MOIS_NOMS.get(mois, f"Mois {mois:02d}")
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle(
        "RsDetTitle", parent=styles["Normal"], fontName=font_bold,
        fontSize=12.5, leading=15, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
    )
    st_sub = ParagraphStyle(
        "RsDetSub", parent=styles["Normal"], fontName=font_reg,
        fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#475569"),
    )
    st_sec = ParagraphStyle(
        "RsDetSec", parent=styles["Normal"], fontName=font_bold,
        fontSize=9.2, leading=12, textColor=colors.HexColor("#1E3A8A"), spaceBefore=5, spaceAfter=3,
    )
    st_c = ParagraphStyle("RsDetC", parent=styles["Normal"], fontName=font_reg, fontSize=7.8, leading=9.8, textColor=colors.HexColor("#1E293B"))
    st_cb = ParagraphStyle("RsDetCB", parent=st_c, fontName=font_bold)
    st_cc = ParagraphStyle("RsDetCC", parent=st_c, alignment=TA_CENTER)
    st_cr = ParagraphStyle("RsDetCR", parent=st_c, alignment=TA_RIGHT)
    st_crb = ParagraphStyle("RsDetCRB", parent=st_cb, alignment=TA_RIGHT)
    st_hdr = ParagraphStyle("RsDetH", parent=st_cb, alignment=TA_CENTER, textColor=colors.white)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=11 * mm,
        bottomMargin=13 * mm,
        title=f"Détail Bénéficiaires Retenue à la Source — {mois_nom} {annee}",
    )

    story: list = []
    # En-tête société + titre
    hdr_tbl = Table(
        [[
            Paragraph(
                f"<b>{_esc(soc_info.get('nom') or '—')}</b><br/>"
                f"MF : {_esc(soc_info.get('mf') or '—')}<br/>"
                f"{_esc(soc_info.get('adresse') or '')}",
                st_c,
            ),
            Paragraph(
                "<b>ÉTAT DÉTAILLÉ DES BÉNÉFICIAIRES — RETENUE À LA SOURCE</b><br/>"
                f"<font size='9' color='#1D4ED8'>Période : {mois_nom} {annee}</font>",
                st_title,
            ),
            Paragraph(
                f"<b>Édité le :</b><br/>{datetime.now().strftime('%d/%m/%Y à %H:%M')}<br/>"
                f"<b>Rubriques :</b> {len(sections)}",
                st_cr,
            ),
        ]],
        colWidths=[78 * mm, 145 * mm, 54 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.9, colors.HexColor("#1E3A8A")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 3 * mm))

    grand_base = 0.0
    grand_rs = 0.0
    grand_cnt = 0

    # Largeurs (somme = 277 mm)
    col_ws = [10 * mm, 76 * mm, 26 * mm, 34 * mm, 25 * mm, 25 * mm, 32 * mm, 17 * mm, 32 * mm]

    for sec in sections:
        dets = sec.get("details") or []
        story.append(
            Paragraph(
                f"Code {sec['code']} — {_esc(sec['intitule'])}  "
                f"<font color='#475569'>({len(dets)} bénéficiaire(s))</font>",
                st_sec,
            )
        )
        tbl_rows: list = [[
            Paragraph("N°", st_hdr),
            Paragraph("Bénéficiaire", st_hdr),
            Paragraph("CIN", st_hdr),
            Paragraph("Matricule Fiscal", st_hdr),
            Paragraph("Date paiement", st_hdr),
            Paragraph("Date saisie", st_hdr),
            Paragraph("Base (DT)", st_hdr),
            Paragraph("Taux", st_hdr),
            Paragraph("Montant RS (DT)", st_hdr),
        ]]
        sec_base = 0.0
        sec_rs = 0.0
        for idx, d in enumerate(dets, start=1):
            b_v = float(d.get("base", 0.0) or 0.0)
            m_v = float(d.get("montant", 0.0) or 0.0)
            t_v = float(d.get("taux", 0.0) or 0.0)
            sec_base += b_v
            sec_rs += m_v
            tbl_rows.append([
                Paragraph(str(idx), st_cc),
                Paragraph(_esc(d.get("beneficiaire", "")), st_c),
                Paragraph(_esc(d.get("cin", "")), st_cc),
                Paragraph(_esc(d.get("if", "")), st_cc),
                Paragraph(_esc(d.get("date_paiement", "")), st_cc),
                Paragraph(_esc(d.get("date_saisie", "")), st_cc),
                Paragraph(_fmt_dt(b_v), st_cr),
                Paragraph(f"{t_v:.2f}%", st_cc),
                Paragraph(f"<b>{_fmt_dt(m_v)}</b>", st_crb),
            ])
        grand_base += sec_base
        grand_rs += sec_rs
        grand_cnt += len(dets)

        tbl_rows.append([
            Paragraph("", st_c),
            Paragraph(f"<b>Sous-total Code {sec['code']} ({len(dets)} ligne(s))</b>", st_cb),
            Paragraph("", st_c),
            Paragraph("", st_c),
            Paragraph("", st_c),
            Paragraph("", st_c),
            Paragraph(f"<b>{_fmt_dt(sec_base)}</b>", st_crb),
            Paragraph("", st_cc),
            Paragraph(f"<b>{_fmt_dt(sec_rs)}</b>", st_crb),
        ])

        tbl = Table(tbl_rows, colWidths=col_ws, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F8FAFC")]),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFF6FF")),
            ("SPAN", (1, -1), (5, -1)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(tbl)
        story.append(Spacer(1, 3 * mm))

    # Récapitulatif global
    tot_tbl = Table(
        [[
            Paragraph(f"<b>TOTAL GÉNÉRAL ({grand_cnt} bénéficiaire(s))</b>", st_cb),
            Paragraph(f"<b>Assiette totale : {_fmt_dt(grand_base)} DT</b>", st_crb),
            Paragraph(f"<b>Total Retenues : {_fmt_dt(grand_rs)} DT</b>", st_crb),
        ]],
        colWidths=[135 * mm, 71 * mm, 71 * mm],
    )
    tot_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.9, colors.HexColor("#065F46")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(tot_tbl)
    story.append(Spacer(1, 2.5 * mm))
    story.append(
        Paragraph(
            f"<b>Arrêté le présent état à la somme totale de retenues de :</b> "
            f"{_esc(montant_en_lettres(grand_rs))} ({_fmt_dt(grand_rs)} DT).",
            st_sub,
        )
    )

    footer_txt = f"Détail Bénéficiaires RS — {mois_nom} {annee} — {soc_info.get('nom', '')}"

    def _make_canvas(*args, **kw):
        kw.pop("draw_center_cut", None)
        return _NumberedCanvas(*args, footer_left=footer_txt, draw_center_cut=False, **kw)

    doc.build(story, canvasmaker=_make_canvas)
    return output_path
