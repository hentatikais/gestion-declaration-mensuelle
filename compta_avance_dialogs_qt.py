# -*- coding: utf-8 -*-
"""Dialogues Qt — Phase 2 Sage 100 Comptabilité SCE Avancée :
1. RapprochementBancaireDialogQt (532xxx, Import CSV, Pointage auto/manuel, État PDF)
2. ComptabiliteAnalytiqueDialogQt (Axes, Sections, Ventilations, Balance & Budget)
3. ModelesEcrituresDialogQt (Modèles & Abonnements comptables récurrents)
4. BalanceAgeeComptaDialogQt (Balance Âgée 411 Clients / 401 Fournisseurs)
5. FluxTresorerieNCT01DialogQt (Tableau des Flux de Trésorerie NCT 01 + PDF)
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_info, styled_warning
from theme_qt import (
    COLORS,
    apply_table_theme,
    btn_style,
    make_kpi_card,
)


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


# ══════════════════════════════════════════════════════════════════════════════
# 1. RAPPROCHEMENT BANCAIRE (532xxx)
# ══════════════════════════════════════════════════════════════════════════════

class RapprochementBancaireDialogQt(QDialog):
    """Rapprochement Bancaire Sage 100 : relevés 532xxx, import CSV, pointage auto & manuel."""

    def __init__(self, parent, db_manager, societe_id: int, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice if exercice is not None else date.today().year
        self._cur_releve_id: Optional[int] = None

        self.setWindowTitle("🏦 Rapprochement Bancaire (Comptes 532xxx)")
        self.resize(1220, 740)
        self._build_ui()
        self._load_releves()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Relevé bancaire :</b>"))
        self._cb_rel = QComboBox()
        self._cb_rel.setMinimumWidth(340)
        self._cb_rel.currentIndexChanged.connect(self._on_releve_changed)
        top.addWidget(self._cb_rel)

        btn_new = QPushButton("➕ Nouveau relevé…")
        btn_new.setStyleSheet(btn_style(COLORS["primary"]))
        btn_new.clicked.connect(self._new_releve)
        btn_csv = QPushButton("📥 Importer CSV…")
        btn_csv.setStyleSheet(btn_style("#0D9488"))
        btn_csv.clicked.connect(self._import_csv)
        btn_auto = QPushButton("⚡ Pointage Auto")
        btn_auto.setStyleSheet(btn_style("#7C3AED"))
        btn_auto.clicked.connect(self._auto_match)
        btn_ptr = QPushButton("🔗 Pointer sélection")
        btn_ptr.setStyleSheet(btn_style("#16A34A"))
        btn_ptr.clicked.connect(self._manual_match)
        btn_dep = QPushButton("🔓 Dépointer")
        btn_dep.setStyleSheet(btn_style("#D97706"))
        btn_dep.clicked.connect(self._unmatch)
        btn_pdf = QPushButton("📄 État PDF")
        btn_pdf.setStyleSheet(btn_style("#475569"))
        btn_pdf.clicked.connect(self._export_pdf)

        for b in (btn_new, btn_csv, btn_auto, btn_ptr, btn_dep, btn_pdf):
            top.addWidget(b)
        top.addStretch()
        vl.addLayout(top)

        # KPIs
        kpi_row = QHBoxLayout()
        c_cpt, _, self._k_cpt = make_kpi_card("Solde Comptable (532)", "0.000 DT", "#1E3A8A")
        c_bnq, _, self._k_bnq = make_kpi_card("Solde Relevé Banque", "0.000 DT", "#0D9488")
        c_rc, _, self._k_rc = make_kpi_card("Solde Rapproché", "0.000 DT", "#16A34A")
        c_ec, _, self._k_ec = make_kpi_card("Écart de rapprochement", "0.000 DT", "#DC2626")
        for c in (c_cpt, c_bnq, c_rc, c_ec):
            kpi_row.addWidget(c)
        vl.addLayout(kpi_row)

        # Split : Gauche = Lignes Relevé Bancaire | Droite = Écritures 532xxx non pointées
        sp = QSplitter(Qt.Orientation.Horizontal)

        w_l = QWidget()
        vl_l = QVBoxLayout(w_l)
        vl_l.setContentsMargins(0, 0, 0, 0)
        vl_l.addWidget(QLabel("<b>📄 Opérations du Relevé Bancaire</b>"))
        self._tbl_rel = QTableWidget(0, 6)
        self._tbl_rel.setHorizontalHeaderLabels(["Date", "Réf.", "Libellé", "Débit (Sortie)", "Crédit (Entrée)", "Statut"])
        self._tbl_rel.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl_rel.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_rel.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_rel)
        vl_l.addWidget(self._tbl_rel)
        sp.addWidget(w_l)

        w_r = QWidget()
        vl_r = QVBoxLayout(w_r)
        vl_r.setContentsMargins(0, 0, 0, 0)
        vl_r.addWidget(QLabel("<b>📒 Écritures Comptables 532xxx non rapprochées</b>"))
        self._tbl_cpt = QTableWidget(0, 5)
        self._tbl_cpt.setHorizontalHeaderLabels(["Date", "Pièce", "Libellé", "Débit (Entrée)", "Crédit (Sortie)"])
        self._tbl_cpt.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl_cpt.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_cpt.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_cpt)
        vl_r.addWidget(self._tbl_cpt)
        sp.addWidget(w_r)

        sp.setSizes([610, 610])
        vl.addWidget(sp, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        vl.addLayout(bot)

    def _load_releves(self):
        self._cb_rel.blockSignals(True)
        self._cb_rel.clear()
        s = self.db_manager.get_session()
        if not s:
            self._cb_rel.blockSignals(False)
            return
        try:
            from models import ReleveBancaire
            rels: list[Any] = (
                s.query(ReleveBancaire)
                .filter_by(societe_id=self.societe_id)
                .order_by(ReleveBancaire.date_fin.desc(), ReleveBancaire.id.desc())
                .all()
            )
            for r in rels:
                lbl = f"{r.compte_banque} — {r.banque_nom or 'Banque'} ({r.reference or '#' + str(r.id)}) [{r.date_debut} → {r.date_fin}]"
                self._cb_rel.addItem(lbl, int(r.id))
        finally:
            s.close()
        self._cb_rel.blockSignals(False)
        if self._cb_rel.count() > 0:
            self._cur_releve_id = int(self._cb_rel.currentData())
            self._refresh_releve()
        else:
            self._cur_releve_id = None
            self._tbl_rel.setRowCount(0)
            self._tbl_cpt.setRowCount(0)

    @Slot()
    def _on_releve_changed(self):
        data = self._cb_rel.currentData()
        self._cur_releve_id = int(data) if data is not None else None
        self._refresh_releve()

    def _refresh_releve(self):
        if not self._cur_releve_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import calculer_etat_rapprochement
            from models import LigneReleveBancaire

            etat = calculer_etat_rapprochement(s, self.societe_id, self._cur_releve_id)
            self._k_cpt.setText(f"{_fmt(etat['solde_comptable'])} DT")
            self._k_bnq.setText(f"{_fmt(etat['solde_bancaire'])} DT")
            self._k_rc.setText(f"{_fmt(etat['solde_rapproche_compta'])} DT")
            ec_txt = f"{_fmt(etat['ecart'])} DT" + (" ✅" if etat["equilibre"] else " ⚠️")
            self._k_ec.setText(ec_txt)

            lignes_rel: list[Any] = (
                s.query(LigneReleveBancaire)
                .filter_by(releve_id=self._cur_releve_id, societe_id=self.societe_id)
                .order_by(LigneReleveBancaire.date_operation, LigneReleveBancaire.id)
                .all()
            )
            self._tbl_rel.setRowCount(len(lignes_rel))
            for i, lr in enumerate(lignes_rel):
                it0 = QTableWidgetItem(str(lr.date_operation or ""))
                it0.setData(Qt.ItemDataRole.UserRole, int(lr.id))
                self._tbl_rel.setItem(i, 0, it0)
                self._tbl_rel.setItem(i, 1, QTableWidgetItem(str(lr.reference or "")))
                self._tbl_rel.setItem(i, 2, QTableWidgetItem(str(lr.libelle or "")))
                self._tbl_rel.setItem(i, 3, QTableWidgetItem(_fmt(lr.debit) if float(lr.debit or 0) > 0 else ""))
                self._tbl_rel.setItem(i, 4, QTableWidgetItem(_fmt(lr.credit) if float(lr.credit or 0) > 0 else ""))
                st_it = QTableWidgetItem("✅ Pointé" if bool(lr.rapproche) else "⏳ À pointer")
                st_it.setForeground(QColor("#16A34A" if bool(lr.rapproche) else "#D97706"))
                self._tbl_rel.setItem(i, 5, st_it)

            ops_cpt = etat["ops_compta_non_pointees"]
            self._tbl_cpt.setRowCount(len(ops_cpt))
            for i, oc in enumerate(ops_cpt):
                it0 = QTableWidgetItem(oc["date"])
                it0.setData(Qt.ItemDataRole.UserRole, int(oc["id"]))
                self._tbl_cpt.setItem(i, 0, it0)
                self._tbl_cpt.setItem(i, 1, QTableWidgetItem(oc["piece"]))
                self._tbl_cpt.setItem(i, 2, QTableWidgetItem(oc["libelle"]))
                self._tbl_cpt.setItem(i, 3, QTableWidgetItem(_fmt(oc["debit"]) if oc["debit"] > 0 else ""))
                self._tbl_cpt.setItem(i, 4, QTableWidgetItem(_fmt(oc["credit"]) if oc["credit"] > 0 else ""))
        finally:
            s.close()

    @Slot()
    def _new_releve(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouveau Relevé Bancaire")
        fl = QFormLayout(dlg)
        ed_cpt = QLineEdit("532000")
        ed_bnq = QLineEdit()
        ed_bnq.setPlaceholderText("Ex: BIAT, Attijari, BNA…")
        ed_ref = QLineEdit(f"REL-{date.today().strftime('%Y-%m')}")
        ed_deb = QLineEdit(f"{self.exercice}-{date.today().month:02d}-01")
        ed_fin = QLineEdit(date.today().isoformat())
        sp_si = QDoubleSpinBox()
        sp_si.setRange(-999999999, 999999999)
        sp_si.setDecimals(3)
        sp_sf = QDoubleSpinBox()
        sp_sf.setRange(-999999999, 999999999)
        sp_sf.setDecimals(3)
        fl.addRow("Compte banque SCE :", ed_cpt)
        fl.addRow("Banque :", ed_bnq)
        fl.addRow("Référence relevé :", ed_ref)
        fl.addRow("Date début (AAAA-MM-JJ) :", ed_deb)
        fl.addRow("Date fin (AAAA-MM-JJ) :", ed_fin)
        fl.addRow("Solde initial (DT) :", sp_si)
        fl.addRow("Solde final (DT) :", sp_sf)
        hb = QHBoxLayout()
        b_ok = QPushButton("Créer")
        b_ok.setStyleSheet(btn_style(COLORS["primary"]))
        b_ok.clicked.connect(dlg.accept)
        b_no = QPushButton("Annuler")
        b_no.clicked.connect(dlg.reject)
        hb.addWidget(b_ok)
        hb.addWidget(b_no)
        fl.addRow(hb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import creer_releve_bancaire
            creer_releve_bancaire(
                s, self.societe_id,
                ed_cpt.text(), ed_bnq.text(), ed_ref.text(),
                ed_deb.text(), ed_fin.text(), sp_si.value(), sp_sf.value(),
            )
            s.commit()
        finally:
            s.close()
        self._load_releves()

    @Slot()
    def _import_csv(self):
        if not self._cur_releve_id:
            styled_warning(self, "Relevé requis", "Créez ou sélectionnez d'abord un relevé bancaire.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Importer relevé bancaire CSV", "", "CSV (*.csv *.txt)")
        if not path:
            return
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            txt = f.read()
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import importer_lignes_releve_csv
            nb = importer_lignes_releve_csv(s, self.societe_id, self._cur_releve_id, txt)
            s.commit()
            styled_info(self, "Import CSV terminé ✅", f"{nb} opération(s) bancaire(s) importée(s).")
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur import CSV", str(e))
        finally:
            s.close()
        self._refresh_releve()

    @Slot()
    def _auto_match(self):
        if not self._cur_releve_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import auto_rapprocher_releve
            nb = auto_rapprocher_releve(s, self.societe_id, self._cur_releve_id)
            s.commit()
            styled_info(self, "Pointage automatique ✅", f"{nb} opération(s) rapprochée(s) automatiquement.")
        finally:
            s.close()
        self._refresh_releve()

    @Slot()
    def _manual_match(self):
        r_rel = self._tbl_rel.currentRow()
        r_cpt = self._tbl_cpt.currentRow()
        if r_rel < 0 or r_cpt < 0:
            styled_warning(self, "Sélection requise", "Sélectionnez une ligne dans le relevé (gauche) ET une écriture 532 (droite).")
            return
        it_r = self._tbl_rel.item(r_rel, 0)
        it_c = self._tbl_cpt.item(r_cpt, 0)
        if not it_r or not it_c:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import pointer_ligne_rapprochement
            pointer_ligne_rapprochement(
                s, self.societe_id,
                int(it_r.data(Qt.ItemDataRole.UserRole)),
                int(it_c.data(Qt.ItemDataRole.UserRole)),
            )
            s.commit()
        finally:
            s.close()
        self._refresh_releve()

    @Slot()
    def _unmatch(self):
        r_rel = self._tbl_rel.currentRow()
        if r_rel < 0:
            return
        it_r = self._tbl_rel.item(r_rel, 0)
        if not it_r:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import depointer_ligne_rapprochement
            depointer_ligne_rapprochement(s, self.societe_id, int(it_r.data(Qt.ItemDataRole.UserRole)))
            s.commit()
        finally:
            s.close()
        self._refresh_releve()

    @Slot()
    def _export_pdf(self):
        if not self._cur_releve_id:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter État de Rapprochement PDF", f"rapprochement_{self._cur_releve_id}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import generer_rapprochement_bancaire_pdf
            generer_rapprochement_bancaire_pdf(s, self.societe_id, self._cur_releve_id, out_path)
            styled_info(self, "PDF généré ✅", f"État de rapprochement enregistré :\n{out_path}")
        finally:
            s.close()


# ══════════════════════════════════════════════════════════════════════════════
# 2. COMPTABILITÉ ANALYTIQUE (AXES, SECTIONS & BALANCE ANALYTIQUE)
# ══════════════════════════════════════════════════════════════════════════════

class ComptabiliteAnalytiqueDialogQt(QDialog):
    """Gestion des Axes/Sections analytiques & Balance analytique (Charges, Produits, Budget)."""

    def __init__(self, parent, db_manager, societe_id: int, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice if exercice is not None else date.today().year

        self.setWindowTitle("📊 Comptabilité Analytique — Axes, Sections & Budgets")
        self.resize(1100, 680)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Exercice :</b>"))
        self._sp_ex = QSpinBox()
        self._sp_ex.setRange(2000, 2100)
        self._sp_ex.setValue(self.exercice)
        self._sp_ex.valueChanged.connect(self._refresh)
        top.addWidget(self._sp_ex)

        btn_axe = QPushButton("➕ Nouvel Axe…")
        btn_axe.setStyleSheet(btn_style(COLORS["primary"]))
        btn_axe.clicked.connect(self._add_axe)
        btn_sec = QPushButton("➕ Nouvelle Section…")
        btn_sec.setStyleSheet(btn_style("#0D9488"))
        btn_sec.clicked.connect(self._add_section)
        btn_vent = QPushButton("🔀 Ventiler une écriture (6xx/7xx)…")
        btn_vent.setStyleSheet(btn_style("#7C3AED"))
        btn_vent.clicked.connect(self._ventiler_ecriture)
        btn_bud = QPushButton("🎯 Budget Annuel (Prévu / Réalisé)…")
        btn_bud.setStyleSheet(btn_style("#EA580C"))
        btn_bud.clicked.connect(self._open_budgets_dialog)
        btn_rules = QPushButton("⚡ Règles Auto (6xx/7xx)…")
        btn_rules.setStyleSheet(btn_style("#0284C7"))
        btn_rules.clicked.connect(self._open_regles_ventilation_auto)
        top.addWidget(btn_axe)
        top.addWidget(btn_sec)
        top.addWidget(btn_vent)
        top.addWidget(btn_bud)
        top.addWidget(btn_rules)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 8)
        self._tbl.setHorizontalHeaderLabels([
            "Axe", "Code", "Section Analytique", "Responsable",
            "Charges 6xx (DT)", "Produits 7xx (DT)", "Résultat (DT)", "Budget / Écart (DT)",
        ])
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        self._lbl_tot = QLabel()
        self._lbl_tot.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        vl.addWidget(self._lbl_tot)

        bot = QHBoxLayout()
        bot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        bot.addWidget(b_cl)
        vl.addLayout(bot)

    @Slot()
    def _refresh(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import calculer_suivi_budgetaire_analytique
            res = calculer_suivi_budgetaire_analytique(s, self.societe_id, self._sp_ex.value())
            rows = res["lignes"]
            self._tbl.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self._tbl.setItem(i, 0, QTableWidgetItem(f"{r['axe_code']} — {r['axe_libelle']}"))
                self._tbl.setItem(i, 1, QTableWidgetItem(r["code"]))
                self._tbl.setItem(i, 2, QTableWidgetItem(r["libelle"]))
                self._tbl.setItem(i, 3, QTableWidgetItem(r["responsable"]))
                self._tbl.setItem(i, 4, QTableWidgetItem(_fmt(r["charges"])))
                self._tbl.setItem(i, 5, QTableWidgetItem(_fmt(r["produits"])))
                it_res = QTableWidgetItem(_fmt(r["resultat"]))
                it_res.setForeground(QColor("#16A34A" if r["resultat"] >= 0 else "#DC2626"))
                self._tbl.setItem(i, 6, it_res)
                if r["budget_charges"] > 0 or r["budget_produits"] > 0:
                    bud_txt = f"{_fmt(r['budget_charges'])} / {_fmt(r['ecart_charges'])} ({r['taux_conso_charges_pct']:g}%)"
                else:
                    bud_txt = "—"
                it_bud = QTableWidgetItem(bud_txt)
                if r.get("depassement"):
                    it_bud.setForeground(QColor("#DC2626"))
                self._tbl.setItem(i, 7, it_bud)
            self._lbl_tot.setText(
                f"Totaux {res['exercice']} — Charges : {_fmt(res['total_realise_charges'])} / Budget {_fmt(res['total_budget_charges'])} DT  ·  "
                f"Produits : {_fmt(res['total_realise_produits'])} / Obj. {_fmt(res['total_budget_produits'])} DT"
            )
        finally:
            s.close()

    @Slot()
    def _open_budgets_dialog(self):
        """Saisie des budgets annuels (Charges / Produits) par section analytique et exercice."""
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import SectionAnalytique
            secs: list[Any] = (
                s.query(SectionAnalytique)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(SectionAnalytique.code)
                .all()
            )
            choices = [(int(sc.id), f"{sc.code} — {sc.libelle}") for sc in secs]
        finally:
            s.close()
        if not choices:
            styled_warning(self, "Aucune section", "Créez d'abord un axe et une section analytique.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"🎯 Budget Analytique — Exercice {self._sp_ex.value()}")
        fl = QFormLayout(dlg)
        cb_sec = QComboBox()
        for sid_c, lbl_c in choices:
            cb_sec.addItem(lbl_c, sid_c)
        sp_ch = QDoubleSpinBox()
        sp_ch.setRange(0.0, 999_999_999.0)
        sp_ch.setDecimals(3)
        sp_pr = QDoubleSpinBox()
        sp_pr.setRange(0.0, 999_999_999.0)
        sp_pr.setDecimals(3)
        ed_note = QLineEdit()
        fl.addRow("Section analytique :", cb_sec)
        fl.addRow("Budget Charges 6xx (DT) :", sp_ch)
        fl.addRow("Objectif Produits 7xx (DT) :", sp_pr)
        fl.addRow("Note :", ed_note)
        b_save = QPushButton("💾 Enregistrer le budget")
        b_save.setStyleSheet(btn_style(COLORS["primary"]))
        b_save.clicked.connect(dlg.accept)
        fl.addRow(b_save)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        s2 = self.db_manager.get_session()
        if not s2:
            return
        try:
            from compta_avance_engine import definir_budget_analytique
            definir_budget_analytique(
                s2, self.societe_id, int(cb_sec.currentData()), self._sp_ex.value(),
                budget_charges=sp_ch.value(), budget_produits=sp_pr.value(), notes=ed_note.text(),
            )
            s2.commit()
        except Exception as e:
            s2.rollback()
            styled_warning(self, "Erreur budget", str(e))
        finally:
            s2.close()
        self._refresh()

    @Slot()
    def _open_regles_ventilation_auto(self):
        """Définit des règles d'éclatement par préfixe (6xx/7xx) et les applique aux lignes non ventilées."""
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import RegleVentilationAnalytique, SectionAnalytique
            secs: list[Any] = (
                s.query(SectionAnalytique)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(SectionAnalytique.code)
                .all()
            )
            sec_choices = [(int(sc.id), f"{sc.code} — {sc.libelle}") for sc in secs]
            rules_cur: list[Any] = (
                s.query(RegleVentilationAnalytique)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(RegleVentilationAnalytique.prefixe_compte)
                .all()
            )
            rules_txt = "\n".join(f"• {r.prefixe_compte} → {r.repartition_json}" for r in rules_cur) or "Aucune règle définie."
        finally:
            s.close()

        if not sec_choices:
            styled_warning(self, "Aucune section", "Créez d'abord au moins une section analytique.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"⚡ Règles d'éclatement analytique (6xx/7xx) — {self._sp_ex.value()}")
        dlg.resize(520, 340)
        vl = QVBoxLayout(dlg)
        lbl_cur = QLabel(f"<b>Règles actives :</b>\n{rules_txt}")
        lbl_cur.setWordWrap(True)
        vl.addWidget(lbl_cur)

        fl = QFormLayout()
        ed_pref = QLineEdit("607")
        ed_pref.setPlaceholderText("Ex: 607, 640, 701")
        cb_s1 = QComboBox()
        cb_s2 = QComboBox()
        cb_s2.addItem("— Aucune (100 % sur Section 1) —", None)
        for sid_c, lbl_c in sec_choices:
            cb_s1.addItem(lbl_c, sid_c)
            cb_s2.addItem(lbl_c, sid_c)
        sp_p1 = QDoubleSpinBox()
        sp_p1.setRange(0.0, 100.0)
        sp_p1.setValue(100.0)
        sp_p1.setSuffix(" %")
        fl.addRow("Préfixe de compte (6xx/7xx) :", ed_pref)
        fl.addRow("Section 1 :", cb_s1)
        fl.addRow("Part Section 1 :", sp_p1)
        fl.addRow("Section 2 (reste) :", cb_s2)
        vl.addLayout(fl)

        hb = QHBoxLayout()
        b_save_rule = QPushButton("💾 Enregistrer la règle")
        b_save_rule.setStyleSheet(btn_style(COLORS["primary"]))
        b_apply_all = QPushButton(f"⚡ Appliquer aux écritures {self._sp_ex.value()}")
        b_apply_all.setStyleSheet(btn_style(COLORS["success"]))
        b_close = QPushButton("Fermer")
        b_close.clicked.connect(dlg.accept)

        def _save_rule():
            p1 = float(sp_p1.value())
            s1_id = int(cb_s1.currentData())
            s2_id = cb_s2.currentData()
            rep = [{"section_id": s1_id, "pourcentage": p1}]
            if s2_id is not None and p1 < 99.99:
                rep.append({"section_id": int(s2_id), "pourcentage": round(100.0 - p1, 4)})
            sr = self.db_manager.get_session()
            if not sr:
                return
            try:
                from compta_avance_engine import definir_regle_ventilation_analytique
                definir_regle_ventilation_analytique(sr, self.societe_id, ed_pref.text(), rep)
                sr.commit()
                styled_info(dlg, "Règle enregistrée ✅", f"Règle pour le préfixe « {ed_pref.text().strip()} » sauvegardée.")
            except Exception as e:
                sr.rollback()
                styled_warning(dlg, "Règle invalide", str(e))
            finally:
                sr.close()

        def _apply_rules():
            sa = self.db_manager.get_session()
            if not sa:
                return
            try:
                from compta_avance_engine import appliquer_regles_ventilation_auto
                res_a = appliquer_regles_ventilation_auto(sa, self.societe_id, self._sp_ex.value())
                sa.commit()
                styled_info(
                    dlg,
                    "Ventilation automatique terminée ✅",
                    f"{res_a['lignes_ventilees']} ligne(s) ventilée(s) automatiquement.\n"
                    f"{res_a['lignes_ignorees']} ligne(s) sans règle correspondante.",
                )
            except Exception as e:
                sa.rollback()
                styled_warning(dlg, "Erreur ventilation auto", str(e))
            finally:
                sa.close()
            self._refresh()

        b_save_rule.clicked.connect(_save_rule)
        b_apply_all.clicked.connect(_apply_rules)
        hb.addWidget(b_save_rule)
        hb.addWidget(b_apply_all)
        hb.addStretch()
        hb.addWidget(b_close)
        vl.addLayout(hb)
        dlg.exec()

    @Slot()
    def _add_axe(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouvel Axe Analytique")
        fl = QFormLayout(dlg)
        ed_c = QLineEdit()
        ed_c.setPlaceholderText("Ex: CHANTIER, MAGASIN, PROJET")
        ed_l = QLineEdit()
        fl.addRow("Code axe :", ed_c)
        fl.addRow("Libellé :", ed_l)
        b = QPushButton("Créer")
        b.setStyleSheet(btn_style(COLORS["primary"]))
        b.clicked.connect(dlg.accept)
        fl.addRow(b)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import creer_axe_analytique
            creer_axe_analytique(s, self.societe_id, ed_c.text(), ed_l.text())
            s.commit()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh()

    @Slot()
    def _add_section(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import AxeAnalytique
            axes = s.query(AxeAnalytique).filter_by(societe_id=self.societe_id, actif=True).all()
        finally:
            s.close()
        if not axes:
            styled_warning(self, "Axe requis", "Créez d'abord au moins un axe analytique.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouvelle Section Analytique")
        fl = QFormLayout(dlg)
        cb_axe = QComboBox()
        for a in axes:
            cb_axe.addItem(f"{a.code} — {a.libelle}", int(a.id))
        ed_c = QLineEdit()
        ed_l = QLineEdit()
        ed_r = QLineEdit()
        sp_b = QDoubleSpinBox()
        sp_b.setRange(0.0, 999999999.0)
        sp_b.setDecimals(3)
        fl.addRow("Axe :", cb_axe)
        fl.addRow("Code section :", ed_c)
        fl.addRow("Libellé :", ed_l)
        fl.addRow("Responsable :", ed_r)
        fl.addRow("Budget annuel (DT) :", sp_b)
        b = QPushButton("Créer")
        b.setStyleSheet(btn_style("#0D9488"))
        b.clicked.connect(dlg.accept)
        fl.addRow(b)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import creer_section_analytique
            creer_section_analytique(
                s, self.societe_id, int(cb_axe.currentData()),
                ed_c.text(), ed_l.text(), ed_r.text(), sp_b.value(),
            )
            s.commit()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh()

    @Slot()
    def _ventiler_ecriture(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import EcritureComptable, LigneEcritureComptable, SectionAnalytique
            secs: list[Any] = s.query(SectionAnalytique).filter_by(societe_id=self.societe_id, actif=True).order_by(SectionAnalytique.code).all()
            lgs: list[Any] = (
                s.query(LigneEcritureComptable, EcritureComptable)
                .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
                .filter(
                    LigneEcritureComptable.societe_id == self.societe_id,
                    EcritureComptable.exercice == self._sp_ex.value(),
                    EcritureComptable.statut != "ANNULE",
                )
                .order_by(EcritureComptable.date_ecriture.desc(), LigneEcritureComptable.id.desc())
                .limit(200)
                .all()
            )
            lgs_67 = [(le, ec) for le, ec in lgs if str(le.compte_numero or "").startswith(("6", "7"))]
        finally:
            s.close()
        if not secs:
            styled_warning(self, "Sections requises", "Créez d'abord au moins une section analytique.")
            return
        if not lgs_67:
            styled_warning(self, "Aucune écriture", "Aucune ligne de charge (6xx) ou produit (7xx) trouvée sur cet exercice.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("🔀 Ventiler une ligne d'écriture analytiquement")
        fl = QFormLayout(dlg)
        cb_lg = QComboBox()
        for le, ec in lgs_67:
            mnt = abs(float(le.debit or 0.0) - float(le.credit or 0.0))
            cb_lg.addItem(f"{ec.date_ecriture} · {le.compte_numero} · {le.libelle or ec.libelle} ({_fmt(mnt)} DT)", int(le.id))
        cb_s1 = QComboBox()
        cb_s2 = QComboBox()
        cb_s2.addItem("— Aucune (100 % sur section 1) —", None)
        for sec in secs:
            lbl = f"{sec.code} — {sec.libelle}"
            cb_s1.addItem(lbl, int(sec.id))
            cb_s2.addItem(lbl, int(sec.id))
        sp_p1 = QDoubleSpinBox()
        sp_p1.setRange(1.0, 100.0)
        sp_p1.setValue(100.0)
        sp_p1.setSuffix(" %")
        fl.addRow("Ligne d'écriture (6xx/7xx) :", cb_lg)
        fl.addRow("Section 1 :", cb_s1)
        fl.addRow("Part Section 1 (%) :", sp_p1)
        fl.addRow("Section 2 (si < 100 %) :", cb_s2)
        b_ok = QPushButton("💾 Appliquer ventilation")
        b_ok.setStyleSheet(btn_style("#7C3AED"))
        b_ok.clicked.connect(dlg.accept)
        fl.addRow(b_ok)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        reps: list[dict[str, Any]] = [{"section_id": int(cb_s1.currentData()), "pourcentage": sp_p1.value()}]
        if sp_p1.value() < 99.99:
            s2 = cb_s2.currentData()
            if s2 is None:
                styled_warning(self, "Section 2 requise", "Sélectionnez une deuxième section ou mettez 100 %.")
                return
            reps.append({"section_id": int(s2), "pourcentage": round(100.0 - sp_p1.value(), 2)})
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import ventiler_ligne_analytique
            ventiler_ligne_analytique(s, self.societe_id, int(cb_lg.currentData()), reps)
            s.commit()
            styled_info(self, "Ventilation enregistrée ✅", "La ligne comptable a été ventilée sur les sections.")
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur ventilation", str(e))
        finally:
            s.close()
        self._refresh()


# ══════════════════════════════════════════════════════════════════════════════
# 3. MODÈLES D'ÉCRITURES & ABONNEMENTS COMPTABLES
# ══════════════════════════════════════════════════════════════════════════════

class ModelesEcrituresDialogQt(QDialog):
    """Modèles d'écritures & Abonnements comptables récurrents (Sage 100)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🔁 Modèles d'Écritures & Abonnements Comptables")
        self.resize(1020, 620)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        btn_add = QPushButton("➕ Nouveau Modèle / Abonnement…")
        btn_add.setStyleSheet(btn_style(COLORS["primary"]))
        btn_add.clicked.connect(self._new_modele)
        btn_gen_one = QPushButton("▶ Générer écriture (sélection)")
        btn_gen_one.setStyleSheet(btn_style("#0D9488"))
        btn_gen_one.clicked.connect(self._gen_selected)
        btn_gen_all = QPushButton("⚡ Générer tous les abonnements échus")
        btn_gen_all.setStyleSheet(btn_style("#7C3AED"))
        btn_gen_all.clicked.connect(self._gen_echus)
        for b in (btn_add, btn_gen_one, btn_gen_all):
            top.addWidget(b)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Code", "Libellé", "Journal", "Périodicité", "Prochaine échéance", "Auto-valider", "Générations",
        ])
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        bot.addWidget(b_cl)
        vl.addLayout(bot)

    def _refresh(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import ModeleEcritureComptable
            mods: list[Any] = (
                s.query(ModeleEcritureComptable)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(ModeleEcritureComptable.code)
                .all()
            )
            self._tbl.setRowCount(len(mods))
            for i, m in enumerate(mods):
                it0 = QTableWidgetItem(str(m.code))
                it0.setData(Qt.ItemDataRole.UserRole, int(m.id))
                self._tbl.setItem(i, 0, it0)
                self._tbl.setItem(i, 1, QTableWidgetItem(str(m.libelle)))
                self._tbl.setItem(i, 2, QTableWidgetItem(str(m.journal_code)))
                self._tbl.setItem(i, 3, QTableWidgetItem(str(m.periodicite)))
                self._tbl.setItem(i, 4, QTableWidgetItem(str(m.prochaine_echeance or "—")))
                self._tbl.setItem(i, 5, QTableWidgetItem("Oui" if bool(m.auto_valider) else "Brouillard"))
                self._tbl.setItem(i, 6, QTableWidgetItem(str(m.nb_generations or 0)))
        finally:
            s.close()

    @Slot()
    def _new_modele(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouveau Modèle d'Écriture (2 lignes Débit/Crédit)")
        fl = QFormLayout(dlg)
        ed_code = QLineEdit("ABON-LOYER")
        ed_lib = QLineEdit("Loyer mensuel bureau")
        ed_jrn = QLineEdit("OD")
        cb_per = QComboBox()
        cb_per.addItems(["MENSUEL", "TRIMESTRIEL", "SEMESTRIEL", "ANNUEL", "PONCTUEL"])
        ed_ech = QLineEdit(date.today().isoformat())
        ed_cd = QLineEdit("613000")
        ed_cc = QLineEdit("401000")
        sp_m = QDoubleSpinBox()
        sp_m.setRange(0.001, 999999999.0)
        sp_m.setDecimals(3)
        sp_m.setValue(1000.0)
        chk_av = QCheckBox("Valider automatiquement l'écriture générée")
        fl.addRow("Code :", ed_code)
        fl.addRow("Libellé :", ed_lib)
        fl.addRow("Journal :", ed_jrn)
        fl.addRow("Périodicité :", cb_per)
        fl.addRow("Prochaine échéance :", ed_ech)
        fl.addRow("Compte Débit :", ed_cd)
        fl.addRow("Compte Crédit :", ed_cc)
        fl.addRow("Montant (DT) :", sp_m)
        fl.addRow("", chk_av)
        b = QPushButton("Enregistrer")
        b.setStyleSheet(btn_style(COLORS["primary"]))
        b.clicked.connect(dlg.accept)
        fl.addRow(b)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import creer_modele_ecriture
            lignes = [
                {"compte_numero": ed_cd.text().strip(), "libelle": ed_lib.text().strip(), "debit": sp_m.value(), "credit": 0.0},
                {"compte_numero": ed_cc.text().strip(), "libelle": ed_lib.text().strip(), "debit": 0.0, "credit": sp_m.value()},
            ]
            creer_modele_ecriture(
                s, self.societe_id, ed_code.text(), ed_lib.text(), lignes,
                journal_code=ed_jrn.text(), periodicite=cb_per.currentText(),
                prochaine_echeance=ed_ech.text().strip() or None, auto_valider=chk_av.isChecked(),
            )
            s.commit()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh()

    @Slot()
    def _gen_selected(self):
        row = self._tbl.currentRow()
        if row < 0:
            return
        it = self._tbl.item(row, 0)
        if not it:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import generer_ecriture_depuis_modele
            ec = generer_ecriture_depuis_modele(s, self.societe_id, int(it.data(Qt.ItemDataRole.UserRole)))
            s.commit()
            styled_info(self, "Écriture générée ✅", f"Pièce {ec.numero_piece} créée ({ec.statut}).")
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh()

    @Slot()
    def _gen_echus(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import generer_abonnements_comptables_echus
            gen = generer_abonnements_comptables_echus(s, self.societe_id)
            s.commit()
            styled_info(self, "Abonnements échus ✅", f"{len(gen)} écriture(s) comptable(s) générée(s).")
        finally:
            s.close()
        self._refresh()


# ══════════════════════════════════════════════════════════════════════════════
# 4. BALANCE ÂGÉE COMPTABLE (411 CLIENTS / 401 FOURNISSEURS)
# ══════════════════════════════════════════════════════════════════════════════

class BalanceAgeeComptaDialogQt(QDialog):
    """Balance Âgée Comptable des écritures non lettrées (411 Clients / 401 Fournisseurs)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("⏳ Balance Âgée Comptable (411 Clients / 401 Fournisseurs)")
        self.resize(1120, 650)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Compte :</b>"))
        self._cb_pref = QComboBox()
        self._cb_pref.addItem("411 — Clients (Créances non lettrées)", "411")
        self._cb_pref.addItem("401 — Fournisseurs (Dettes non lettrées)", "401")
        self._cb_pref.currentIndexChanged.connect(self._refresh)
        top.addWidget(self._cb_pref)

        top.addWidget(QLabel("<b>Date de référence :</b>"))
        self._ed_date = QLineEdit(date.today().isoformat())
        self._ed_date.setMaximumWidth(120)
        top.addWidget(self._ed_date)

        btn_ok = QPushButton("🔄 Calculer")
        btn_ok.setStyleSheet(btn_style(COLORS["primary"]))
        btn_ok.clicked.connect(self._refresh)
        btn_pdf = QPushButton("📄 Exporter PDF")
        btn_pdf.setStyleSheet(btn_style("#475569"))
        btn_pdf.clicked.connect(self._export_pdf)
        top.addWidget(btn_ok)
        top.addWidget(btn_pdf)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 8)
        self._tbl.setHorizontalHeaderLabels([
            "Compte", "Tiers", "Non échu", "0 - 30 j", "31 - 60 j", "61 - 90 j", "> 90 j", "Total (DT)",
        ])
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        self._lbl_tot = QLabel()
        self._lbl_tot.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        vl.addWidget(self._lbl_tot)

        bot = QHBoxLayout()
        bot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        bot.addWidget(b_cl)
        vl.addLayout(bot)

    @Slot()
    def _refresh(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import calculer_balance_agee_comptable
            res = calculer_balance_agee_comptable(
                s, self.societe_id, str(self._cb_pref.currentData()), self._ed_date.text().strip()
            )
            rows = res["lignes"]
            self._tbl.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self._tbl.setItem(i, 0, QTableWidgetItem(r["compte_numero"]))
                self._tbl.setItem(i, 1, QTableWidgetItem(r["tiers_nom"]))
                self._tbl.setItem(i, 2, QTableWidgetItem(_fmt(r["non_echu"])))
                self._tbl.setItem(i, 3, QTableWidgetItem(_fmt(r["j_0_30"])))
                self._tbl.setItem(i, 4, QTableWidgetItem(_fmt(r["j_31_60"])))
                self._tbl.setItem(i, 5, QTableWidgetItem(_fmt(r["j_61_90"])))
                it90 = QTableWidgetItem(_fmt(r["j_plus_90"]))
                if r["j_plus_90"] > 0.005:
                    it90.setForeground(QColor("#DC2626"))
                self._tbl.setItem(i, 6, it90)
                self._tbl.setItem(i, 7, QTableWidgetItem(_fmt(r["total"])))
            t = res["totaux"]
            self._lbl_tot.setText(
                f"TOTAL {res['type_tiers']} : {_fmt(t['total'])} DT  "
                f"(Non échu: {_fmt(t['non_echu'])} · 0-30j: {_fmt(t['j_0_30'])} · "
                f"31-60j: {_fmt(t['j_31_60'])} · 61-90j: {_fmt(t['j_61_90'])} · >90j: {_fmt(t['j_plus_90'])})"
            )
        finally:
            s.close()

    @Slot()
    def _export_pdf(self):
        pref = str(self._cb_pref.currentData())
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Balance Âgée PDF", f"balance_agee_{pref}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import generer_balance_agee_compta_pdf
            generer_balance_agee_compta_pdf(s, self.societe_id, pref, self._ed_date.text().strip(), out_path)
            styled_info(self, "PDF généré ✅", f"Balance âgée enregistrée :\n{out_path}")
        finally:
            s.close()


# ══════════════════════════════════════════════════════════════════════════════
# 5. TABLEAU DES FLUX DE TRÉSORERIE (NCT 01 — TUNISIE)
# ══════════════════════════════════════════════════════════════════════════════

class FluxTresorerieNCT01DialogQt(QDialog):
    """Tableau des Flux de Trésorerie conforme NCT 01 (Exploitation, Investissement, Financement)."""

    def __init__(self, parent, db_manager, societe_id: int, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice if exercice is not None else date.today().year
        self.setWindowTitle("💧 Tableau des Flux de Trésorerie (NCT 01 — SCE Tunisie)")
        self.resize(860, 640)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Exercice :</b>"))
        self._sp_ex = QSpinBox()
        self._sp_ex.setRange(2000, 2100)
        self._sp_ex.setValue(self.exercice)
        self._sp_ex.valueChanged.connect(self._refresh)
        top.addWidget(self._sp_ex)
        btn_pdf = QPushButton("📄 Exporter PDF NCT 01")
        btn_pdf.setStyleSheet(btn_style("#475569"))
        btn_pdf.clicked.connect(self._export_pdf)
        top.addWidget(btn_pdf)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 2)
        self._tbl.setHorizontalHeaderLabels(["Rubrique — Tableau des Flux de Trésorerie (NCT 01)", "Montant (DT)"])
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl.setColumnWidth(1, 180)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        bot.addWidget(b_cl)
        vl.addLayout(bot)

    @Slot()
    def _refresh(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import calculer_flux_tresorerie_nct01
            ft = calculer_flux_tresorerie_nct01(s, self.societe_id, self._sp_ex.value())
            ex = ft["exploitation"]
            inv = ft["investissement"]
            fin = ft["financement"]

            rows = [
                ("A. FLUX DE TRÉSORERIE LIÉS À L'EXPLOITATION", None, True),
                ("    Résultat net de l'exercice", ex["resultat_net"], False),
                ("    + Dotations aux amortissements et provisions (68x)", ex["dotations"], False),
                ("    - Reprises sur amortissements et provisions (78x)", -ex["reprises"], False),
                ("    Variation des stocks (Classe 3)", ex["var_stocks"], False),
                ("    Variation des clients et comptes rattachés (41x)", ex["var_clients"], False),
                ("    Variation des autres créances d'exploitation", ex["var_autres_creances"], False),
                ("    Variation des fournisseurs (40x)", ex["var_fournisseurs"], False),
                ("    Variation des dettes fiscales & sociales", ex["var_dettes_fiscales_sociales"], False),
                ("  = Flux nets de trésorerie liés à l'exploitation (A)", ex["total"], True),
                ("B. FLUX DE TRÉSORERIE LIÉS AUX ACTIVITÉS D'INVESTISSEMENT", None, True),
                ("    Acquisitions / Cessions d'immobilisations (21x-26x)", inv["var_immobilisations"], False),
                ("  = Flux nets de trésorerie liés aux investissements (B)", inv["total"], True),
                ("C. FLUX DE TRÉSORERIE LIÉS AUX ACTIVITÉS DE FINANCEMENT", None, True),
                ("    Variation du capital et réserves (10x-11x)", fin["var_capital_reserves"], False),
                ("    Variation des emprunts et dettes financières (16x)", fin["var_emprunts"], False),
                ("  = Flux nets de trésorerie liés au financement (C)", fin["total"], True),
                ("VARIATION DE TRÉSORERIE (A + B + C)", ft["variation_tresorerie"], True),
                ("Trésorerie au début de l'exercice (N-1)", ft["tresorerie_debut"], False),
                ("Trésorerie à la clôture de l'exercice (N)", ft["tresorerie_fin"], True),
            ]
            self._tbl.setRowCount(len(rows))
            bold = QFont("Segoe UI", 9, QFont.Weight.Bold)
            for i, (lbl, val, is_bold) in enumerate(rows):
                it0 = QTableWidgetItem(lbl)
                it1 = QTableWidgetItem(_fmt(val) if val is not None else "")
                it1.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_bold:
                    it0.setFont(bold)
                    it1.setFont(bold)
                self._tbl.setItem(i, 0, it0)
                self._tbl.setItem(i, 1, it1)
        finally:
            s.close()

    @Slot()
    def _export_pdf(self):
        ex = self._sp_ex.value()
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Flux de Trésorerie NCT 01 PDF", f"flux_tresorerie_nct01_{ex}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from compta_avance_engine import generer_flux_tresorerie_nct01_pdf
            generer_flux_tresorerie_nct01_pdf(s, self.societe_id, ex, out_path)
            styled_info(self, "PDF généré ✅", f"Tableau des Flux de Trésorerie enregistré :\n{out_path}")
        finally:
            s.close()
