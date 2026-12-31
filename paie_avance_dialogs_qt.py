# -*- coding: utf-8 -*-
"""Dialogue Qt — Phase 3 Sage 100 Paie & RH Avancée (Tunisie) :
1. Avances & Prêts au personnel (échéancier mensuel)
2. Solde de Tout Compte (STC) & Attestations RH PDF (Travail / Salaire / Reçu STC)
3. Virement de Masse Salaires (CSV bancaire RIB) & OD Comptable Paie SCE
4. Suivi Contrats RH (CDI / CDD / SIVP / Karama) & Alertes échéances
"""
from __future__ import annotations

import os
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont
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
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, btn_style


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


class PaieRHAvanceDialogQt(QDialog):
    """Centre Paie & RH Avancé (Sage 100) : Avances/Prêts, STC & Attestations, Virements & OD Paie, Contrats."""

    def __init__(self, parent, db_manager, societe_id: int, initial_tab: int = 0):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._salaries: list[tuple[int, str]] = []
        self._last_stc: Optional[dict[str, Any]] = None

        self.setWindowTitle("💼 Paie & RH Avancée — Avances · STC · Virements · OD Paie · Contrats")
        self.resize(1160, 720)
        self._load_salaries()
        self._build_ui()
        self._tabs.setCurrentIndex(max(0, min(3, initial_tab)))
        self._refresh_all()

    def _load_salaries(self):
        self._salaries = []
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Tiers
            rows: list[Any] = (
                s.query(Tiers)
                .filter(
                    Tiers.is_salarie.is_(True),
                    (Tiers.salarie_societe_id == self.societe_id) | (Tiers.societe_id == self.societe_id),
                )
                .order_by(Tiers.nom)
                .all()
            )
            self._salaries = [(int(r.id), str(r.nom or f"Salarié #{r.id}")) for r in rows]
        finally:
            s.close()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_avances(), "💳 Avances & Prêts")
        self._tabs.addTab(self._build_tab_stc(), "📄 STC & Attestations PDF")
        self._tabs.addTab(self._build_tab_vir_od(), "🏦 Virements & OD Paie SCE")
        self._tabs.addTab(self._build_tab_contrats(), "📑 Contrats RH & Alertes")
        vl.addWidget(self._tabs, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        bot.addWidget(b_cl)
        vl.addLayout(bot)

    # ── Onglet 1 : Avances & Prêts ───────────────────────────────────────────
    def _build_tab_avances(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        top = QHBoxLayout()
        b_add = QPushButton("➕ Nouvelle Avance / Prêt…")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._new_avance)
        top.addWidget(b_add)
        top.addStretch()
        vl.addLayout(top)

        self._tbl_av = QTableWidget(0, 9)
        self._tbl_av.setHorizontalHeaderLabels([
            "Salarié", "Type", "Référence", "Date octroi", "Montant total",
            "Mensualité", "Remboursé", "Reste à payer", "Statut",
        ])
        self._tbl_av.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_av.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_av)
        vl.addWidget(self._tbl_av, 1)
        return w

    # ── Onglet 2 : STC & Attestations RH ─────────────────────────────────────
    def _build_tab_stc(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        fl = QFormLayout()
        self._cb_stc_sal = QComboBox()
        for tid, nom in self._salaries:
            self._cb_stc_sal.addItem(nom, tid)
        self._ed_stc_date = QLineEdit(date.today().isoformat())
        self._cb_stc_motif = QComboBox()
        self._cb_stc_motif.addItems(["DEMISSION", "LICENCIEMENT", "FIN_CDD", "RETRAITE"])
        fl.addRow("Salarié :", self._cb_stc_sal)
        fl.addRow("Date de sortie (AAAA-MM-JJ) :", self._ed_stc_date)
        fl.addRow("Motif de départ :", self._cb_stc_motif)
        vl.addLayout(fl)

        hb = QHBoxLayout()
        b_calc = QPushButton("🧮 Calculer STC")
        b_calc.setStyleSheet(btn_style(COLORS["primary"]))
        b_calc.clicked.connect(self._calc_stc)
        b_pdf_stc = QPushButton("📄 Reçu STC (PDF)")
        b_pdf_stc.setStyleSheet(btn_style("#0D9488"))
        b_pdf_stc.clicked.connect(lambda: self._export_attestation("STC"))
        b_pdf_trv = QPushButton("📄 Attestation de Travail (PDF)")
        b_pdf_trv.setStyleSheet(btn_style("#475569"))
        b_pdf_trv.clicked.connect(lambda: self._export_attestation("TRAVAIL"))
        b_pdf_sal = QPushButton("📄 Attestation de Salaire (PDF)")
        b_pdf_sal.setStyleSheet(btn_style("#7C3AED"))
        b_pdf_sal.clicked.connect(lambda: self._export_attestation("SALAIRE"))
        for b in (b_calc, b_pdf_stc, b_pdf_trv, b_pdf_sal):
            hb.addWidget(b)
        hb.addStretch()
        vl.addLayout(hb)

        self._txt_stc = QTextEdit()
        self._txt_stc.setReadOnly(True)
        self._txt_stc.setFont(QFont("Consolas", 10))
        vl.addWidget(self._txt_stc, 1)
        return w

    # ── Onglet 3 : Virements de masse & OD Comptable Paie ────────────────────
    def _build_tab_vir_od(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Mois :</b>"))
        self._sp_vir_m = QSpinBox()
        self._sp_vir_m.setRange(1, 12)
        self._sp_vir_m.setValue(date.today().month)
        top.addWidget(self._sp_vir_m)
        top.addWidget(QLabel("<b>Année :</b>"))
        self._sp_vir_a = QSpinBox()
        self._sp_vir_a.setRange(2000, 2100)
        self._sp_vir_a.setValue(date.today().year)
        top.addWidget(self._sp_vir_a)

        b_load = QPushButton("🔄 Charger paies du mois")
        b_load.setStyleSheet(btn_style(COLORS["primary"]))
        b_load.clicked.connect(self._refresh_virement)
        b_csv = QPushButton("🏦 Exporter Virement Masse (CSV RIB)…")
        b_csv.setStyleSheet(btn_style("#0D9488"))
        b_csv.clicked.connect(self._export_virement_csv)
        b_od = QPushButton("📒 Générer OD Comptable Paie (Journal PAIE)")
        b_od.setStyleSheet(btn_style("#7C3AED"))
        b_od.clicked.connect(self._gen_od_paie)
        for b in (b_load, b_csv, b_od):
            top.addWidget(b)
        top.addStretch()
        vl.addLayout(top)

        self._tbl_vir = QTableWidget(0, 6)
        self._tbl_vir.setHorizontalHeaderLabels(["Salarié", "CIN", "RIB", "Banque", "Net à virer (DT)", "Motif"])
        self._tbl_vir.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_vir.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_vir)
        vl.addWidget(self._tbl_vir, 1)

        self._lbl_vir_tot = QLabel()
        self._lbl_vir_tot.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        vl.addWidget(self._lbl_vir_tot)
        return w

    # ── Onglet 4 : Contrats RH & Alertes ─────────────────────────────────────
    def _build_tab_contrats(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        top = QHBoxLayout()
        b_add = QPushButton("➕ Nouveau Contrat RH…")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._new_contrat)
        top.addWidget(b_add)
        top.addStretch()
        vl.addLayout(top)

        self._tbl_ctr = QTableWidget(0, 7)
        self._tbl_ctr.setHorizontalHeaderLabels([
            "Salarié", "Type", "Poste", "Début", "Fin contrat", "Fin essai", "Salaire Brut (DT)",
        ])
        self._tbl_ctr.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_ctr.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_ctr)
        vl.addWidget(self._tbl_ctr, 1)

        self._lbl_ctr_alert = QLabel()
        self._lbl_ctr_alert.setStyleSheet("color: #B45309; font-weight: bold;")
        vl.addWidget(self._lbl_ctr_alert)
        return w

    def _refresh_all(self):
        self._refresh_avances()
        self._refresh_virement()
        self._refresh_contrats()

    def _refresh_avances(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import AvancePretSalarie, Tiers
            avs: list[Any] = (
                s.query(AvancePretSalarie)
                .filter_by(societe_id=self.societe_id)
                .order_by(AvancePretSalarie.id.desc())
                .all()
            )
            tmap = {int(t.id): str(t.nom) for t in s.query(Tiers).filter(Tiers.is_salarie.is_(True)).all()}
            self._tbl_av.setRowCount(len(avs))
            for i, a in enumerate(avs):
                self._tbl_av.setItem(i, 0, QTableWidgetItem(tmap.get(int(a.tiers_id), f"#{a.tiers_id}")))
                self._tbl_av.setItem(i, 1, QTableWidgetItem(str(a.type_avance)))
                self._tbl_av.setItem(i, 2, QTableWidgetItem(str(a.reference)))
                self._tbl_av.setItem(i, 3, QTableWidgetItem(str(a.date_octroi)))
                self._tbl_av.setItem(i, 4, QTableWidgetItem(_fmt(a.montant_total)))
                self._tbl_av.setItem(i, 5, QTableWidgetItem(_fmt(a.mensualite)))
                self._tbl_av.setItem(i, 6, QTableWidgetItem(_fmt(a.montant_rembourse)))
                self._tbl_av.setItem(i, 7, QTableWidgetItem(_fmt(a.reste_a_rembourser)))
                st = QTableWidgetItem(str(a.statut))
                st.setForeground(QColor("#16A34A" if a.statut == "SOLDE" else "#2563EB"))
                self._tbl_av.setItem(i, 8, st)
        finally:
            s.close()

    @Slot()
    def _new_avance(self):
        if not self._salaries:
            styled_warning(self, "Aucun salarié", "Ajoutez d'abord des salariés dans la base Tiers.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouvelle Avance / Prêt Salarié")
        fl = QFormLayout(dlg)
        cb_s = QComboBox()
        for tid, nom in self._salaries:
            cb_s.addItem(nom, tid)
        cb_t = QComboBox()
        cb_t.addItems(["AVANCE", "PRET"])
        sp_m = QDoubleSpinBox()
        sp_m.setRange(1.0, 999999.0)
        sp_m.setDecimals(3)
        sp_m.setValue(300.0)
        sp_n = QSpinBox()
        sp_n.setRange(1, 60)
        sp_n.setValue(3)
        ed_deb = QLineEdit(date.today().strftime("%Y-%m"))
        fl.addRow("Salarié :", cb_s)
        fl.addRow("Type :", cb_t)
        fl.addRow("Montant total (DT) :", sp_m)
        fl.addRow("Nombre de mensualités :", sp_n)
        fl.addRow("Début retenue (AAAA-MM) :", ed_deb)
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
            from paie_avance_engine import creer_avance_pret_salarie
            creer_avance_pret_salarie(
                s, self.societe_id, int(cb_s.currentData()),
                sp_m.value(), sp_n.value(), cb_t.currentText(), debut_retenue_mois=ed_deb.text(),
            )
            s.commit()
        finally:
            s.close()
        self._refresh_avances()

    @Slot()
    def _calc_stc(self):
        tid = self._cb_stc_sal.currentData()
        if tid is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from paie_avance_engine import calculer_solde_tout_compte
            stc = calculer_solde_tout_compte(
                s, self.societe_id, int(tid), self._ed_stc_date.text().strip(), self._cb_stc_motif.currentText()
            )
            self._last_stc = stc
            self._txt_stc.setPlainText(
                f"SOLDE DE TOUT COMPTE — {stc['salarie_nom']}\n"
                f"CIN : {stc['cin']}   |   CNSS : {stc['matricule_cnss']}   |   Poste : {stc['poste']}\n"
                f"Entrée : {stc['date_entree']}   |   Sortie : {stc['date_sortie']}   |   Ancienneté : {stc['anciennete_ans']} an(s)\n"
                f"Motif : {stc['motif_depart']}\n"
                f"{'-' * 65}\n"
                f"Salaire brut de référence          : {_fmt(stc['salaire_brut_ref']):>12} DT\n"
                f"Salaire prorata ({stc['jours_prorata']} j / 26)        : {_fmt(stc['salaire_prorata']):>12} DT\n"
                f"Indemnité congés ({stc['jours_conges_restants']:g} j)           : {_fmt(stc['indemnite_conges']):>12} DT\n"
                f"Gratification / Indemnité départ   : {_fmt(stc['indemnite_depart']):>12} DT\n"
                f"Retenue CNSS (9,18 %)              : -{_fmt(stc['retenue_cnss']):>11} DT\n"
                f"Solde Avances / Prêts à déduire    : -{_fmt(stc['solde_avances_prets']):>11} DT\n"
                f"{'=' * 65}\n"
                f"NET À PAYER (SOLDE DE TOUT COMPTE) : {_fmt(stc['net_a_payer_stc']):>12} DT\n"
            )
        except Exception as e:
            styled_warning(self, "Erreur STC", str(e))
        finally:
            s.close()

    def _export_attestation(self, kind: str):
        tid = self._cb_stc_sal.currentData()
        if tid is None:
            return
        if kind == "STC" and self._last_stc is None:
            self._calc_stc()
        out_path, _ = QFileDialog.getSaveFileName(self, f"Enregistrer {kind} PDF", f"{kind.lower()}_{tid}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from paie_avance_engine import generer_attestation_rh_pdf
            generer_attestation_rh_pdf(s, self.societe_id, int(tid), kind, out_path, stc_data=self._last_stc)
            styled_info(self, "PDF généré ✅", f"Document enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        finally:
            s.close()

    @Slot()
    def _refresh_virement(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from paie_avance_engine import generer_virement_masse_salaires
            res = generer_virement_masse_salaires(s, self.societe_id, self._sp_vir_a.value(), self._sp_vir_m.value())
            rows = res["lignes"]
            self._tbl_vir.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self._tbl_vir.setItem(i, 0, QTableWidgetItem(r["salarie_nom"]))
                self._tbl_vir.setItem(i, 1, QTableWidgetItem(r["cin"]))
                it_rib = QTableWidgetItem(r["rib"] or "⚠️ RIB MANQUANT")
                if not r["rib"]:
                    it_rib.setForeground(QColor("#DC2626"))
                self._tbl_vir.setItem(i, 2, it_rib)
                self._tbl_vir.setItem(i, 3, QTableWidgetItem(r["banque"]))
                self._tbl_vir.setItem(i, 4, QTableWidgetItem(_fmt(r["montant"])))
                self._tbl_vir.setItem(i, 5, QTableWidgetItem(r["motif"]))
            warn = f"  ·  ⚠️ {len(res['sans_rib'])} RIB manquant(s)" if res["sans_rib"] else "  ·  ✅ Tous les RIB présents"
            self._lbl_vir_tot.setText(f"{res['nb_salaries']} salarié(s)  ·  Total Net à virer : {_fmt(res['total_net'])} DT{warn}")
        finally:
            s.close()

    @Slot()
    def _export_virement_csv(self):
        a, m = self._sp_vir_a.value(), self._sp_vir_m.value()
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Virement de Masse Salaires", f"virement_salaires_{a}_{m:02d}.csv", "CSV (*.csv)")
        if not out_path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from paie_avance_engine import generer_virement_masse_salaires
            res = generer_virement_masse_salaires(s, self.societe_id, a, m, output_csv_path=out_path)
            styled_info(self, "Fichier virement généré ✅", f"{res['nb_salaries']} salarié(s) · {_fmt(res['total_net'])} DT\n{out_path}")
        finally:
            s.close()

    @Slot()
    def _gen_od_paie(self):
        a, m = self._sp_vir_a.value(), self._sp_vir_m.value()
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from paie_avance_engine import generer_od_comptable_paie
            ec = generer_od_comptable_paie(s, self.societe_id, a, m, auto_valider=False)
            s.commit()
            styled_info(self, "OD Comptable Paie générée ✅", f"Écriture {ec.numero_piece} créée dans le journal PAIE ({ec.statut}).")
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur OD Paie", str(e))
        finally:
            s.close()

    def _refresh_contrats(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import ContratTravailRH, Tiers
            from paie_avance_engine import lister_alertes_contrats_rh
            ctrs: list[Any] = s.query(ContratTravailRH).filter_by(societe_id=self.societe_id, statut="ACTIF").all()
            tmap = {int(t.id): str(t.nom) for t in s.query(Tiers).filter(Tiers.is_salarie.is_(True)).all()}
            self._tbl_ctr.setRowCount(len(ctrs))
            for i, c in enumerate(ctrs):
                self._tbl_ctr.setItem(i, 0, QTableWidgetItem(tmap.get(int(c.tiers_id), f"#{c.tiers_id}")))
                self._tbl_ctr.setItem(i, 1, QTableWidgetItem(str(c.type_contrat)))
                self._tbl_ctr.setItem(i, 2, QTableWidgetItem(str(c.poste or "")))
                self._tbl_ctr.setItem(i, 3, QTableWidgetItem(str(c.date_debut)))
                self._tbl_ctr.setItem(i, 4, QTableWidgetItem(str(c.date_fin or "Indéterminée")))
                self._tbl_ctr.setItem(i, 5, QTableWidgetItem(str(c.date_fin_essai or "—")))
                self._tbl_ctr.setItem(i, 6, QTableWidgetItem(_fmt(c.salaire_brut_contractuel)))
            alertes = lister_alertes_contrats_rh(s, self.societe_id, jours_horizon=30)
            if alertes:
                self._lbl_ctr_alert.setText(
                    f"⚠️ {len(alertes)} échéance(s) contrat/essai sous 30 jours : "
                    + " · ".join(f"{a['salarie_nom']} ({a['type_alerte']} {a['date_echeance']})" for a in alertes[:3])
                )
            else:
                self._lbl_ctr_alert.setText("✅ Aucune échéance de contrat ou période d'essai sous 30 jours.")
        finally:
            s.close()

    @Slot()
    def _new_contrat(self):
        if not self._salaries:
            styled_warning(self, "Aucun salarié", "Ajoutez d'abord des salariés dans la base Tiers.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouveau Contrat de Travail RH")
        fl = QFormLayout(dlg)
        cb_s = QComboBox()
        for tid, nom in self._salaries:
            cb_s.addItem(nom, tid)
        cb_t = QComboBox()
        cb_t.addItems(["CDI", "CDD", "SIVP", "KARAMA", "STAGE"])
        ed_p = QLineEdit()
        ed_d = QLineEdit(date.today().isoformat())
        ed_f = QLineEdit()
        ed_f.setPlaceholderText("AAAA-MM-JJ (vide pour CDI)")
        ed_e = QLineEdit()
        ed_e.setPlaceholderText("AAAA-MM-JJ (optionnel)")
        sp_b = QDoubleSpinBox()
        sp_b.setRange(0.0, 999999.0)
        sp_b.setDecimals(3)
        fl.addRow("Salarié :", cb_s)
        fl.addRow("Type contrat :", cb_t)
        fl.addRow("Poste :", ed_p)
        fl.addRow("Date début :", ed_d)
        fl.addRow("Date fin :", ed_f)
        fl.addRow("Fin période d'essai :", ed_e)
        fl.addRow("Salaire brut (DT) :", sp_b)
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
            from paie_avance_engine import creer_contrat_travail_rh
            creer_contrat_travail_rh(
                s, self.societe_id, int(cb_s.currentData()), cb_t.currentText(),
                ed_d.text().strip(), ed_f.text().strip() or None, ed_e.text().strip() or None,
                ed_p.text().strip(), sp_b.value(),
            )
            s.commit()
        finally:
            s.close()
        self._refresh_contrats()
