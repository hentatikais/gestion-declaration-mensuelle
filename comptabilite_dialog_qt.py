#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
comptabilite_dialog_qt.py — Interface du Pack Comptabilité Générale (SCE Tunisie).
5 onglets :
  1. 📒 Journaux & Écritures (Synchronisation Factures/Paie/Amortissements + Saisie OD équilibrée + Export Excel)
  2. 📖 Grand Livre & Lettrage (Filtrage compte/non-lettrés, Lettrage multi-lignes, Export PDF)
  3. ⚖️ Balance Générale 6 colonnes (Contrôle équilibre + Export PDF)
  4. 🏛️ Bilan SCE Actif / Passif (Résultat net + Contrôle Actif == Passif + Export PDF)
  5. 🗂️ Plan Comptable SCE (Classes 1–7, ajout de compte, initialisation SCE)
"""

import os
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import QDate, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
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
from sqlalchemy.orm import joinedload

from comptabilite_engine import (
    JOURNAUX_SCE,
    MODELES_ECRITURES_PAR_JOURNAL,
    calculer_balance_generale,
    calculer_bilan_sce,
    calculer_grand_livre,
    cloturer_exercice_et_generer_an,
    creer_ecriture_equilibree,
    delettrer_lignes,
    est_exercice_cloture,
    extourner_ecriture,
    init_plan_comptable_societe,
    lettrage_automatique_compte,
    lettrer_lignes,
    modifier_ecriture_brouillon,
    synchroniser_ecritures_exercice,
    valider_ecriture,
)
from comptabilite_pdf_qt import (
    exporter_comptabilite_excel,
    generer_balance_pdf,
    generer_bilan_sce_pdf,
    generer_grand_livre_pdf,
    generer_journal_general_pdf,
)
from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card
from ui_components_qt import MoneySpinBox


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f}".replace(",", " ")


class _SaisieODDialog(QDialog):
    """Formulaire de saisie / modification (Brouillard) d'une écriture comptable avec contrôle temps réel Débit == Crédit."""

    def __init__(
        self,
        parent,
        exercice: int,
        comptes_list: list[tuple[str, str]],
        initial_ecriture: Optional[dict[str, Any]] = None,
    ):
        super().__init__(parent)
        self.exercice = exercice
        self.comptes_list = comptes_list
        self._initial = initial_ecriture
        self.result_payload: Optional[dict[str, Any]] = None

        titre = f"✏️ Modifier Brouillard — Exercice {exercice}" if initial_ecriture else f"➕ Saisie Écriture / OD — Exercice {exercice}"
        self.setWindowTitle(titre)
        self.setModal(True)
        self.resize(900, 540)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        self._cb_jnl = QComboBox()
        for code, lbl in JOURNAUX_SCE.items():
            self._cb_jnl.addItem(f"{code} — {lbl}", userData=code)
        idx_od = self._cb_jnl.findData("OD")
        if idx_od >= 0:
            self._cb_jnl.setCurrentIndex(idx_od)
        self._cb_jnl.currentIndexChanged.connect(self._on_journal_changed)

        self._dt_ecr = QDateEdit()
        self._dt_ecr.setDisplayFormat("dd/MM/yyyy")
        self._dt_ecr.setCalendarPopup(True)
        t = date.today()
        self._dt_ecr.setDate(QDate(self.exercice, t.month if t.year == self.exercice else 12, min(t.day, 28)))

        self._ed_piece = QLineEdit()
        self._ed_piece.setPlaceholderText("N° pièce (ex. OD-2026-01)")
        self._ed_lib = QLineEdit()
        self._ed_lib.setPlaceholderText("Libellé général de l'écriture…")
        self._cb_statut = QComboBox()
        self._cb_statut.addItem("Validée", userData="VALIDE")
        self._cb_statut.addItem("Brouillard", userData="BROUILLON")

        top.addWidget(QLabel("Journal :"))
        top.addWidget(self._cb_jnl)
        top.addWidget(QLabel("Date :"))
        top.addWidget(self._dt_ecr)
        top.addWidget(QLabel("Pièce :"))
        top.addWidget(self._ed_piece)
        top.addWidget(QLabel("Statut :"))
        top.addWidget(self._cb_statut)
        top.addWidget(QLabel("Libellé :"))
        top.addWidget(self._ed_lib, 1)
        vl.addLayout(top)

        # Sélecteur de modèle standard selon le journal choisi
        mod_row = QHBoxLayout()
        mod_row.addWidget(QLabel("<b>Modèle standard :</b>"))
        self._cb_modele = QComboBox()
        btn_apply_mod = QPushButton("⚡ Charger ce modèle")
        btn_apply_mod.setStyleSheet(btn_style(COLORS["primary"]))
        btn_apply_mod.clicked.connect(self._apply_selected_modele)
        mod_row.addWidget(self._cb_modele, 1)
        mod_row.addWidget(btn_apply_mod)
        vl.addLayout(mod_row)

        self._tbl = QTableWidget(0, 5)
        self._tbl.setHorizontalHeaderLabels(["Compte SCE", "Tiers (opt.)", "Libellé ligne", "Débit (DT)", "Crédit (DT)"])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bar = QHBoxLayout()
        btn_add = QPushButton("➕ Ajouter ligne")
        btn_add.setStyleSheet(btn_style(COLORS["info"]))
        btn_add.clicked.connect(lambda: self._add_line())
        btn_del = QPushButton("🗑️ Retirer ligne")
        btn_del.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del.clicked.connect(self._remove_line)
        btn_bal = QPushButton("⚖️ Équilibrer dernière ligne")
        btn_bal.setStyleSheet(btn_style(COLORS["warning"]))
        btn_bal.clicked.connect(self._auto_balance_last_line)
        self._lbl_eq = QLabel("Débit : 0,000  ·  Crédit : 0,000  ·  Écart : 0,000")
        self._lbl_eq.setStyleSheet("font-weight: 700;")
        bar.addWidget(btn_add)
        bar.addWidget(btn_del)
        bar.addWidget(btn_bal)
        bar.addStretch()
        bar.addWidget(self._lbl_eq)
        vl.addLayout(bar)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_c = QPushButton("Annuler")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)
        btn_ok = QPushButton("💾 Enregistrer l'écriture")
        btn_ok.setStyleSheet(btn_style(COLORS["success"]))
        btn_ok.clicked.connect(self._on_save)
        foot.addWidget(btn_c)
        foot.addWidget(btn_ok)
        vl.addLayout(foot)

        self._on_journal_changed()
        if self._initial:
            self._load_initial_ecriture(self._initial)

    def _load_initial_ecriture(self, data: dict[str, Any]):
        self._cb_jnl.blockSignals(True)
        idx = self._cb_jnl.findData(str(data.get("journal_code") or "OD"))
        if idx >= 0:
            self._cb_jnl.setCurrentIndex(idx)
        self._cb_jnl.blockSignals(False)
        dt_s = str(data.get("date_ecriture") or f"{self.exercice}-01-01")[:10]
        parts = dt_s.split("-")
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            self._dt_ecr.setDate(QDate(int(parts[0]), int(parts[1]), int(parts[2])))
        self._ed_piece.setText(str(data.get("numero_piece") or ""))
        self._ed_lib.setText(str(data.get("libelle") or ""))
        idx_st = self._cb_statut.findData("BROUILLON")
        if idx_st >= 0:
            self._cb_statut.setCurrentIndex(idx_st)
        self._cb_statut.setEnabled(False)
        self._tbl.setRowCount(0)
        for lg in data.get("lignes", []):
            self._add_line(
                compte_code=str(lg.get("compte_numero") or ""),
                libelle_ligne=str(lg.get("libelle") or ""),
                tiers_nom=str(lg.get("tiers_nom") or ""),
                debit=float(lg.get("debit") or 0.0),
                credit=float(lg.get("credit") or 0.0),
            )
        self._refresh_balance()

    def _has_nonzero_amounts(self) -> bool:
        for r in range(self._tbl.rowCount()):
            wd = self._tbl.cellWidget(r, 3)
            wc = self._tbl.cellWidget(r, 4)
            if (isinstance(wd, MoneySpinBox) and wd.value() > 0.0) or (isinstance(wc, MoneySpinBox) and wc.value() > 0.0):
                return True
        return False

    def _on_journal_changed(self):
        jnl = str(self._cb_jnl.currentData() or "OD")
        mods = MODELES_ECRITURES_PAR_JOURNAL.get(jnl) or MODELES_ECRITURES_PAR_JOURNAL["OD"]
        self._cb_modele.blockSignals(True)
        self._cb_modele.clear()
        for m in mods:
            self._cb_modele.addItem(str(m["nom"]), userData=m)
        self._cb_modele.blockSignals(False)
        # Appliquer automatiquement le modèle par défaut du journal si aucun montant n'a encore été saisi
        if self._tbl.rowCount() == 0 or not self._has_nonzero_amounts():
            self._apply_selected_modele()

    def _apply_selected_modele(self):
        mod = self._cb_modele.currentData()
        if not isinstance(mod, dict):
            return
        self._tbl.setRowCount(0)
        if not self._ed_lib.text().strip():
            self._ed_lib.setText(str(mod.get("libelle_defaut") or ""))
        for cpt_code, sens, lib_lg in mod.get("lignes", []):
            self._add_line(compte_code=str(cpt_code), libelle_ligne=str(lib_lg), sens_hint=str(sens))
        self._refresh_balance()

    def _auto_balance_last_line(self):
        if self._tbl.rowCount() < 2:
            return
        last_r = self._tbl.rowCount() - 1
        sd = sc = 0.0
        for r in range(last_r):
            wd = self._tbl.cellWidget(r, 3)
            wc = self._tbl.cellWidget(r, 4)
            if isinstance(wd, MoneySpinBox):
                sd += wd.value()
            if isinstance(wc, MoneySpinBox):
                sc += wc.value()
        diff = round(sd - sc, 3)
        wd_last = self._tbl.cellWidget(last_r, 3)
        wc_last = self._tbl.cellWidget(last_r, 4)
        if isinstance(wd_last, MoneySpinBox) and isinstance(wc_last, MoneySpinBox):
            if diff > 0:
                wd_last.setValue(0.0)
                wc_last.setValue(diff)
            elif diff < 0:
                wc_last.setValue(0.0)
                wd_last.setValue(abs(diff))
        self._refresh_balance()

    def _add_line(
        self,
        compte_code: str = "",
        libelle_ligne: str = "",
        sens_hint: str = "",
        tiers_nom: str = "",
        debit: float = 0.0,
        credit: float = 0.0,
    ):
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        cb_cpt = QComboBox()
        cb_cpt.setEditable(True)
        for num, lbl in self.comptes_list:
            cb_cpt.addItem(f"{num} — {lbl}", userData=num)
        if compte_code:
            idx = cb_cpt.findData(compte_code)
            if idx >= 0:
                cb_cpt.setCurrentIndex(idx)
            else:
                cb_cpt.setCurrentText(compte_code)
        self._tbl.setCellWidget(r, 0, cb_cpt)
        self._tbl.setItem(r, 1, QTableWidgetItem(tiers_nom))
        self._tbl.setItem(r, 2, QTableWidgetItem(libelle_ligne))

        sp_d = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3)
        sp_c = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3)
        if debit > 0.0:
            sp_d.setValue(debit)
        if credit > 0.0:
            sp_c.setValue(credit)
        if sens_hint == "D":
            sp_d.setToolTip("Sens standard : Débit")
        elif sens_hint == "C":
            sp_c.setToolTip("Sens standard : Crédit")
        sp_d.valueChanged.connect(self._refresh_balance)
        sp_c.valueChanged.connect(self._refresh_balance)
        self._tbl.setCellWidget(r, 3, sp_d)
        self._tbl.setCellWidget(r, 4, sp_c)
        self._tbl.setRowHeight(r, 32)

    def _remove_line(self):
        r = self._tbl.currentRow()
        if r >= 0 and self._tbl.rowCount() > 2:
            self._tbl.removeRow(r)
            self._refresh_balance()

    def _refresh_balance(self):
        sd = sc = 0.0
        for r in range(self._tbl.rowCount()):
            wd = self._tbl.cellWidget(r, 3)
            wc = self._tbl.cellWidget(r, 4)
            if isinstance(wd, MoneySpinBox):
                sd += wd.value()
            if isinstance(wc, MoneySpinBox):
                sc += wc.value()
        ecart = round(abs(sd - sc), 3)
        col = "#16A34A" if ecart <= 0.005 else "#DC2626"
        self._lbl_eq.setStyleSheet(f"font-weight: 700; color: {col};")
        self._lbl_eq.setText(f"Débit : {_fmt_dt(sd)}  ·  Crédit : {_fmt_dt(sc)}  ·  Écart : {_fmt_dt(ecart)}")

    def _on_save(self):
        lib = self._ed_lib.text().strip()
        if not lib:
            styled_warning(self, "Libellé requis", "Veuillez renseigner le libellé général de l'écriture.")
            return
        lignes: list[dict[str, Any]] = []
        sd = sc = 0.0
        for r in range(self._tbl.rowCount()):
            cb = self._tbl.cellWidget(r, 0)
            wd = self._tbl.cellWidget(r, 3)
            wc = self._tbl.cellWidget(r, 4)
            cpt_txt = cb.currentText().strip() if isinstance(cb, QComboBox) else ""
            cpt_num = cpt_txt.split("—")[0].strip().split()[0] if cpt_txt else ""
            d = round(wd.value(), 3) if isinstance(wd, MoneySpinBox) else 0.0
            c = round(wc.value(), 3) if isinstance(wc, MoneySpinBox) else 0.0
            if not cpt_num or (d <= 0.0005 and c <= 0.0005):
                continue
            sd = round(sd + d, 3)
            sc = round(sc + c, 3)
            it_t = self._tbl.item(r, 1)
            it_l = self._tbl.item(r, 2)
            lignes.append({
                "compte_numero": cpt_num,
                "tiers_nom": it_t.text().strip() if it_t else "",
                "libelle": (it_l.text().strip() if it_l else "") or lib,
                "debit": d,
                "credit": c,
            })
        if len(lignes) < 2 or abs(sd - sc) > 0.005:
            styled_warning(
                self, "Écriture non équilibrée",
                f"Total Débit ({_fmt_dt(sd)}) doit être égal au Total Crédit ({_fmt_dt(sc)}) avec au moins 2 lignes.",
            )
            return
        qd = self._dt_ecr.date()
        if qd.year() != self.exercice:
            styled_warning(
                self, "Date hors exercice",
                f"La date de l'écriture ({qd.year()}) doit appartenir à l'exercice sélectionné ({self.exercice}).",
            )
            return
        self.result_payload = {
            "journal_code": str(self._cb_jnl.currentData() or "OD"),
            "date_ecriture": f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}",
            "numero_piece": self._ed_piece.text().strip(),
            "libelle": lib,
            "statut": str(self._cb_statut.currentData() or "VALIDE"),
            "lignes": lignes,
        }
        self.accept()


class ComptabiliteDialogQt(QDialog):
    """Fenêtre principale du Pack Comptabilité Générale (SCE Tunisie)."""

    def __init__(self, parent, db_manager, societe_id: Optional[int] = None, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice or date.today().year
        self._ecr_ids: dict[int, int] = {}
        self._gl_ligne_ids: dict[int, int] = {}

        self.setWindowTitle("📚 Comptabilité Générale (SCE Tunisie) — Journaux · Grand Livre · Balance · Bilan")
        self.resize(1320, 800)
        self._build_ui()
        self._auto_sync_silently()
        self._refresh_all()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # Barre de menu normalisée façon Sage 100 Comptabilité (mode autonome)
        if type(self.parent()).__name__ != "ModuleShellWindowQt":
            from PySide6.QtWidgets import QMenuBar
            mb_loc = QMenuBar(self)
            m_str = mb_loc.addMenu("Structure")
            m_str.addAction("🗂️ Plan Comptable SCE", lambda: self._tabs.setCurrentIndex(4))
            m_str.addAction("➕ Nouveau compte SCE…", self._add_compte)
            m_str.addSeparator()
            m_str.addAction("📊 Comptabilité Analytique && Budgets…", self._open_analytique)
            m_str.addAction("🔁 Modèles d'Écritures && Abonnements…", self._open_modeles_ecritures)

            m_trt = mb_loc.addMenu("Traitement")
            m_trt.addAction("📒 Journaux && Écritures", lambda: self._tabs.setCurrentIndex(0))
            m_trt.addAction("➕ Saisie OD / Écriture…\tCtrl+N", self._add_od)
            m_trt.addAction("✏️ Modifier Brouillard sélectionné…", self._edit_ecriture_brouillon)
            m_trt.addAction("✅ Valider écriture sélectionnée", self._valider_ecriture)
            m_trt.addAction("↩️ Extourner écriture sélectionnée", self._extourner_ecriture)
            m_trt.addSeparator()
            m_trt.addAction("🏦 Rapprochement Bancaire (532xxx)…", self._open_rapprochement_bancaire)
            m_trt.addAction("🔄 Resynchroniser l'exercice", lambda: self._sync_exercice(force_rebuild=True))
            m_trt.addAction("🔒 Clôturer Exercice && À-Nouveaux N+1", self._cloturer_exercice)

            m_et = mb_loc.addMenu("État")
            m_et.addAction("📖 Grand Livre && Lettrage", lambda: self._tabs.setCurrentIndex(1))
            m_et.addAction("⚖️ Balance Générale (6 col.)", lambda: self._tabs.setCurrentIndex(2))
            m_et.addAction("⏳ Balance Âgée Comptable (411 / 401)…", self._open_balance_agee)
            m_et.addAction("🏛️ Bilan SCE (Actif / Passif NCT 01)", lambda: self._tabs.setCurrentIndex(3))
            m_et.addAction("💧 Tableau des Flux de Trésorerie (NCT 01)…", self._open_flux_tresorerie)
            m_et.addSeparator()
            m_et.addAction("📄 Journal Général PDF…", self._export_journal_pdf)
            m_et.addAction("📄 Grand Livre PDF…", self._export_gl_pdf)
            m_et.addAction("📄 Balance 6 col. PDF…", self._export_balance_pdf)
            m_et.addAction("📄 Bilan SCE PDF…", self._export_bilan_pdf)
            m_et.addSeparator()
            m_et.addAction("📊 Export Excel SCE (4 feuilles)…", self._export_excel)
            vl.setMenuBar(mb_loc)

        # Raccourcis clavier productivité Sage 100
        QShortcut(QKeySequence("Ctrl+N"), self, self._add_od)
        QShortcut(QKeySequence("F5"), self, self._refresh_all)

        # ── En-tête : Exercice + Synchronisation auto + Exports ──
        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("<b>Exercice :</b>"))
        self._sp_ex = QSpinBox()
        self._sp_ex.setRange(2000, 2100)
        self._sp_ex.setValue(self.exercice)
        self._sp_ex.valueChanged.connect(self._on_exercice_changed)
        hdr.addWidget(self._sp_ex)

        btn_sync = QPushButton("🔄 Resynchroniser tout l'exercice")
        btn_sync.setToolTip("Reconstruit les écritures automatiques détaillées (Ventes, Achats, Règlements, Paie, DGI, Loyers, Charges, Immos/Amortissements) en préservant les OD manuelles, extournes et À-Nouveaux")
        btn_sync.setStyleSheet(btn_style(COLORS["primary"]))
        btn_sync.clicked.connect(lambda: self._sync_exercice(force_rebuild=True))

        btn_od = QPushButton("➕ Saisie OD / Écriture")
        btn_od.setStyleSheet(btn_style(COLORS["success"]))
        btn_od.clicked.connect(self._add_od)

        self._btn_cloture = QPushButton("🔒 Clôturer & AN N+1")
        self._btn_cloture.setToolTip("Clôture définitivement l'exercice et génère les À-Nouveaux d'ouverture au 01/01/(N+1)")
        self._btn_cloture.setStyleSheet(btn_style(COLORS["warning"]))
        self._btn_cloture.clicked.connect(self._cloturer_exercice)

        btn_xlsx = QPushButton("📊 Export Excel SCE (4 feuilles)")
        btn_xlsx.setStyleSheet(btn_style("#0D9488"))
        btn_xlsx.clicked.connect(self._export_excel)

        self._lbl_cloture_badge = QLabel("")
        self._lbl_cloture_badge.setStyleSheet("font-weight: 700; color: #DC2626; padding: 2px 8px;")

        hdr.addWidget(btn_sync)
        hdr.addWidget(btn_od)
        hdr.addWidget(self._btn_cloture)
        hdr.addWidget(btn_xlsx)
        hdr.addWidget(self._lbl_cloture_badge)
        hdr.addStretch()
        vl.addLayout(hdr)

        # ── KPIs ──
        kpi = QHBoxLayout()
        c1, _, self._kpi_ecr = make_kpi_card("📒 Écritures", "0", COLORS["primary"])
        c2, _, self._kpi_deb = make_kpi_card("⚖️ Total Mouvements", "0.000 D", COLORS["info"])
        c3, _, self._kpi_act = make_kpi_card("🏛️ Total Actif (Bilan)", "0.000 D", COLORS.get("purple", "#7C3AED"))
        c4, _, self._kpi_res = make_kpi_card("📈 Résultat Net SCE", "0.000 D", COLORS["success"])
        for c in (c1, c2, c3, c4):
            kpi.addWidget(c, 1)
        vl.addLayout(kpi)

        self._tabs = QTabWidget()

        # ── Onglet 1 : Journaux & Écritures ──
        t1 = QWidget()
        v1 = QVBoxLayout(t1)
        r1 = QHBoxLayout()
        self._cb_flt_jnl = QComboBox()
        self._cb_flt_jnl.addItem("Tous les journaux", userData="")
        for code, lbl in JOURNAUX_SCE.items():
            self._cb_flt_jnl.addItem(f"{code} — {lbl}", userData=code)
        self._cb_flt_jnl.currentIndexChanged.connect(self._load_journaux)
        btn_edit_ecr = QPushButton("✏️ Modifier (Brouillard)")
        btn_edit_ecr.setStyleSheet(btn_style(COLORS["info"]))
        btn_edit_ecr.clicked.connect(self._edit_ecriture_brouillon)

        btn_val_ecr = QPushButton("✅ Valider")
        btn_val_ecr.setStyleSheet(btn_style(COLORS["success"]))
        btn_val_ecr.clicked.connect(self._valider_ecriture)

        btn_ext_ecr = QPushButton("↩️ Extourner")
        btn_ext_ecr.setToolTip("Crée une écriture OD de contre-passation (Débit ↔ Crédit) sans supprimer l'originale")
        btn_ext_ecr.setStyleSheet(btn_style(COLORS["warning"]))
        btn_ext_ecr.clicked.connect(self._extourner_ecriture)

        btn_del_ecr = QPushButton("🗑️ Supprimer")
        btn_del_ecr.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del_ecr.clicked.connect(self._delete_ecriture)

        btn_jg_pdf = QPushButton("📄 Journal Général PDF")
        btn_jg_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_jg_pdf.clicked.connect(self._export_journal_pdf)

        r1.addWidget(QLabel("Journal :"))
        r1.addWidget(self._cb_flt_jnl)
        self._ed_flt_jnl = QLineEdit()
        self._ed_flt_jnl.setPlaceholderText("🔍 Filtrer pièce, libellé, source…")
        self._ed_flt_jnl.setMaximumWidth(250)
        self._ed_flt_jnl.textChanged.connect(self._filter_journaux_rows)
        r1.addWidget(self._ed_flt_jnl)
        r1.addStretch()
        r1.addWidget(btn_edit_ecr)
        r1.addWidget(btn_val_ecr)
        r1.addWidget(btn_ext_ecr)
        r1.addWidget(btn_del_ecr)
        r1.addWidget(btn_jg_pdf)
        v1.addLayout(r1)

        sp_jnl = QSplitter(Qt.Orientation.Vertical)
        self._tbl_jnl = QTableWidget(0, 8)
        self._tbl_jnl.setHorizontalHeaderLabels(["Date", "Jnl", "Pièce", "Libellé", "Source", "Statut", "Débit", "Crédit"])
        self._tbl_jnl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_jnl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_jnl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_jnl.verticalHeader().setVisible(False)
        self._tbl_jnl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_jnl)
        self._tbl_jnl.itemSelectionChanged.connect(self._load_selected_ecriture_detail)
        sp_jnl.addWidget(self._tbl_jnl)

        self._tbl_jnl_detail = QTableWidget(0, 7)
        self._tbl_jnl_detail.setHorizontalHeaderLabels(["Compte", "Intitulé du compte", "Tiers", "Libellé détaillé", "Let.", "Débit", "Crédit"])
        self._tbl_jnl_detail.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_jnl_detail.verticalHeader().setVisible(False)
        self._tbl_jnl_detail.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_jnl_detail)
        sp_jnl.addWidget(self._tbl_jnl_detail)
        sp_jnl.setSizes([340, 200])
        v1.addWidget(sp_jnl, 1)
        self._tabs.addTab(t1, "📒 Journaux & Écritures")

        # ── Onglet 2 : Grand Livre & Lettrage ──
        t2 = QWidget()
        v2 = QVBoxLayout(t2)
        r2 = QHBoxLayout()
        self._ed_gl_cpt = QLineEdit()
        self._ed_gl_cpt.setPlaceholderText("Filtrer par préfixe compte (ex. 411, 401, 532)…")
        self._ed_gl_cpt.textChanged.connect(self._load_grand_livre)
        self._chk_non_let = QCheckBox("Non lettrés uniquement")
        self._chk_non_let.toggled.connect(self._load_grand_livre)
        btn_let = QPushButton("🔗 Lettrer")
        btn_let.setStyleSheet(btn_style(COLORS["primary"]))
        btn_let.clicked.connect(self._lettrer_selected)
        btn_delet = QPushButton("🔓 Délettrer")
        btn_delet.setStyleSheet(btn_style(COLORS["warning"]))
        btn_delet.clicked.connect(self._delettrer_selected)
        btn_auto_let = QPushButton("✨ Lettrage auto")
        btn_auto_let.setToolTip("Rapproche automatiquement les lignes équilibrées du compte filtré (ex : 411100 ou 401100)")
        btn_auto_let.setStyleSheet(btn_style(COLORS["success"]))
        btn_auto_let.clicked.connect(self._lettrage_auto)
        btn_gl_pdf = QPushButton("📄 Grand Livre PDF")
        btn_gl_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_gl_pdf.clicked.connect(self._export_gl_pdf)
        r2.addWidget(self._ed_gl_cpt, 1)
        r2.addWidget(self._chk_non_let)
        r2.addWidget(btn_let)
        r2.addWidget(btn_delet)
        r2.addWidget(btn_auto_let)
        r2.addWidget(btn_gl_pdf)
        v2.addLayout(r2)

        self._tbl_gl = QTableWidget(0, 9)
        self._tbl_gl.setHorizontalHeaderLabels(["Compte", "Date", "Jnl", "Pièce", "Tiers", "Libellé", "Let.", "Débit", "Crédit"])
        self._tbl_gl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_gl.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tbl_gl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_gl.verticalHeader().setVisible(False)
        self._tbl_gl.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_gl)
        v2.addWidget(self._tbl_gl, 1)
        self._tabs.addTab(t2, "📖 Grand Livre & Lettrage")

        # ── Onglet 3 : Balance Générale 6 colonnes ──
        t3 = QWidget()
        v3 = QVBoxLayout(t3)
        r3 = QHBoxLayout()
        self._lbl_bal_eq = QLabel("")
        self._lbl_bal_eq.setStyleSheet("font-weight: 700;")
        btn_bal_pdf = QPushButton("📄 Balance 6 col. PDF")
        btn_bal_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_bal_pdf.clicked.connect(self._export_balance_pdf)
        r3.addWidget(self._lbl_bal_eq, 1)
        r3.addWidget(btn_bal_pdf)
        v3.addLayout(r3)

        self._tbl_bal = QTableWidget(0, 6)
        self._tbl_bal.setHorizontalHeaderLabels(["Compte", "Intitulé", "Mvt Débit", "Mvt Crédit", "Solde Débiteur", "Solde Créditeur"])
        self._tbl_bal.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_bal.verticalHeader().setVisible(False)
        self._tbl_bal.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_bal)
        v3.addWidget(self._tbl_bal, 1)
        self._tabs.addTab(t3, "⚖️ Balance Générale (6 col.)")

        # ── Onglet 4 : Bilan SCE (Actif / Passif) ──
        t4 = QWidget()
        v4 = QVBoxLayout(t4)
        r4 = QHBoxLayout()
        self._lbl_bilan_eq = QLabel("")
        self._lbl_bilan_eq.setStyleSheet("font-weight: 700;")
        btn_bil_pdf = QPushButton("📄 Bilan SCE PDF")
        btn_bil_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_bil_pdf.clicked.connect(self._export_bilan_pdf)
        r4.addWidget(self._lbl_bilan_eq, 1)
        r4.addWidget(btn_bil_pdf)
        v4.addLayout(r4)

        sp_bil = QSplitter(Qt.Orientation.Horizontal)
        self._tbl_actif = QTableWidget(0, 3)
        self._tbl_actif.setHorizontalHeaderLabels(["ACTIF — Compte", "Rubrique", "Montant (DT)"])
        self._tbl_actif.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_actif.verticalHeader().setVisible(False)
        self._tbl_actif.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_actif)

        self._tbl_passif = QTableWidget(0, 3)
        self._tbl_passif.setHorizontalHeaderLabels(["PASSIF & CP — Compte", "Rubrique", "Montant (DT)"])
        self._tbl_passif.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_passif.verticalHeader().setVisible(False)
        self._tbl_passif.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_passif)

        sp_bil.addWidget(self._tbl_actif)
        sp_bil.addWidget(self._tbl_passif)
        v4.addWidget(sp_bil, 1)
        self._tabs.addTab(t4, "🏛️ Bilan SCE (Actif / Passif)")

        # ── Onglet 5 : Plan Comptable SCE ──
        t5 = QWidget()
        v5 = QVBoxLayout(t5)
        r5 = QHBoxLayout()
        self._ed_new_num = QLineEdit()
        self._ed_new_num.setPlaceholderText("N° compte (ex. 607100)")
        self._ed_new_lbl = QLineEdit()
        self._ed_new_lbl.setPlaceholderText("Intitulé du compte…")
        btn_add_cpt = QPushButton("➕ Ajouter compte")
        btn_add_cpt.setStyleSheet(btn_style(COLORS["success"]))
        btn_add_cpt.clicked.connect(self._add_compte)
        btn_init_sce = QPushButton("🔄 Initialiser Plan SCE Tunisie")
        btn_init_sce.setStyleSheet(btn_style(COLORS["info"]))
        btn_init_sce.clicked.connect(self._init_plan_sce)
        r5.addWidget(self._ed_new_num)
        r5.addWidget(self._ed_new_lbl, 1)
        r5.addWidget(btn_add_cpt)
        r5.addWidget(btn_init_sce)
        v5.addLayout(r5)

        self._tbl_plan = QTableWidget(0, 4)
        self._tbl_plan.setHorizontalHeaderLabels(["N° Compte", "Intitulé", "Classe", "Nature"])
        self._tbl_plan.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_plan.verticalHeader().setVisible(False)
        self._tbl_plan.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_plan)
        self._ed_flt_plan = QLineEdit()
        self._ed_flt_plan.setPlaceholderText("🔍 Rechercher un compte SCE (numéro ou intitulé)…")
        self._ed_flt_plan.textChanged.connect(self._filter_plan_rows)
        v5.addWidget(self._ed_flt_plan)
        v5.addWidget(self._tbl_plan, 1)
        self._tabs.addTab(t5, "🗂️ Plan Comptable SCE")

        # ── Disposition façon Sage 100 : Sidebar sombre à gauche + Onglets à droite ──
        body = QHBoxLayout()
        body.setSpacing(12)
        self._sidebar = QFrame()
        self._sidebar.setFixedWidth(225)
        self._sidebar.setStyleSheet(
            f"QFrame {{ background: {COLORS.get('sidebar_bg', '#1E293B')}; border-radius: 10px; }}"
        )
        sb_l = QVBoxLayout(self._sidebar)
        sb_l.setContentsMargins(10, 12, 10, 12)
        sb_l.setSpacing(4)

        def _sb_sec(title: str) -> None:
            ls = QLabel(title)
            ls.setStyleSheet(
                "color: #94A3B8; font-size: 7.5pt; font-weight: 800; "
                "letter-spacing: 1px; padding: 8px 6px 2px 6px; border: none;"
            )
            sb_l.addWidget(ls)

        self._sb_btns: list[tuple[int, QPushButton]] = []

        def _sb_tab(label: str, tab_idx: int) -> None:
            b = QPushButton(label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=tab_idx: self._tabs.setCurrentIndex(idx))
            sb_l.addWidget(b)
            self._sb_btns.append((tab_idx, b))

        def _sb_act(label: str, cb: Any) -> None:
            b = QPushButton(label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background: transparent; color: #CBD5E1; text-align: left; "
                "padding: 7px 10px; border-radius: 6px; font-weight: 600; font-size: 9pt; border: none; }"
                "QPushButton:hover { background: rgba(255,255,255,0.12); color: white; }"
            )
            b.clicked.connect(cb)
            sb_l.addWidget(b)

        _sb_sec("SAISIE & TRAITEMENTS")
        _sb_tab("📒 Journaux & Écritures", 0)
        _sb_act("➕ Saisie OD (Ctrl+N)", self._add_od)
        _sb_act("🏦 Rapprochement Bancaire", self._open_rapprochement_bancaire)
        _sb_act("🔁 Modèles & Abonnements", self._open_modeles_ecritures)

        _sb_sec("ÉTATS & LIVRES SCE")
        _sb_tab("📖 Grand Livre & Lettrage", 1)
        _sb_tab("⚖️ Balance 6 colonnes", 2)
        _sb_act("⏳ Balance Âgée (411/401)", self._open_balance_agee)
        _sb_tab("🏛️ Bilan SCE (NCT 01)", 3)
        _sb_act("💧 Flux Trésorerie NCT 01", self._open_flux_tresorerie)

        _sb_sec("STRUCTURE & ANALYTIQUE")
        _sb_tab("🗂️ Plan Comptable SCE", 4)
        _sb_act("📊 Compta Analytique", self._open_analytique)
        sb_l.addStretch()

        self._tabs.currentChanged.connect(self._sync_sidebar_active)
        self._sync_sidebar_active(0)

        body.addWidget(self._sidebar)
        body.addWidget(self._tabs, 1)
        vl.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _sync_sidebar_active(self, current_idx: int):
        active_col = COLORS.get("sidebar_active", "#4F46E5")
        for idx, b in getattr(self, "_sb_btns", []):
            if idx == current_idx:
                b.setStyleSheet(
                    f"QPushButton {{ background: {active_col}; color: white; text-align: left; "
                    "padding: 7px 10px; border-radius: 6px; font-weight: 700; font-size: 9pt; border: none; }"
                )
            else:
                b.setStyleSheet(
                    "QPushButton { background: transparent; color: #E2E8F0; text-align: left; "
                    "padding: 7px 10px; border-radius: 6px; font-weight: 600; font-size: 9pt; border: none; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.12); color: white; }"
                )

    @Slot(str)
    def _filter_journaux_rows(self, query: str):
        q = (query or "").strip().lower()
        for r in range(self._tbl_jnl.rowCount()):
            if not q:
                self._tbl_jnl.setRowHidden(r, False)
                continue
            hit = False
            for c in (1, 2, 3, 4, 5):
                it = self._tbl_jnl.item(r, c)
                if it is not None and q in it.text().lower():
                    hit = True
                    break
            self._tbl_jnl.setRowHidden(r, not hit)

    @Slot(str)
    def _filter_plan_rows(self, query: str):
        q = (query or "").strip().lower()
        for r in range(self._tbl_plan.rowCount()):
            if not q:
                self._tbl_plan.setRowHidden(r, False)
                continue
            c0 = self._tbl_plan.item(r, 0)
            c1 = self._tbl_plan.item(r, 1)
            hit = (c0 is not None and q in c0.text().lower()) or (c1 is not None and q in c1.text().lower())
            self._tbl_plan.setRowHidden(r, not hit)

    def _on_exercice_changed(self, val: int):
        self.exercice = val
        self._auto_sync_silently()
        self._refresh_all()

    def _auto_sync_silently(self):
        """Synchronisation automatique à l'ouverture / changement d'exercice (idempotente, sans pop-up)."""
        if not self.societe_id or not self.db_manager:
            return
        try:
            from compat_bridge import get_current_user
            from permissions_manager import can_write
            if not can_write(get_current_user(), feature_id="comptabilite"):
                return
        except Exception:
            pass
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            if est_exercice_cloture(session, self.societe_id, self.exercice):
                return
            synchroniser_ecritures_exercice(session, self.societe_id, self.exercice, force_rebuild=False)
            session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()

    def _refresh_all(self):
        self._update_cloture_badge()
        self._load_plan()
        self._load_journaux()
        self._load_grand_livre()
        self._load_balance_and_bilan()

    def _update_cloture_badge(self):
        closed = False
        if self.societe_id and self.db_manager:
            session = self.db_manager.get_session()
            if session:
                try:
                    closed = est_exercice_cloture(session, self.societe_id, self.exercice)
                finally:
                    session.close()
        if closed:
            self._lbl_cloture_badge.setText(f"🔒 EXERCICE {self.exercice} CLÔTURÉ (lecture seule)")
            self._btn_cloture.setEnabled(False)
        else:
            self._lbl_cloture_badge.setText("")
            self._btn_cloture.setEnabled(True)

    def _load_plan(self):
        self._tbl_plan.setRowCount(0)
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import CompteComptable
            rows: list[Any] = (
                session.query(CompteComptable)
                .filter_by(societe_id=self.societe_id)
                .order_by(CompteComptable.numero)
                .all()
            )
            for c in rows:
                r = self._tbl_plan.rowCount()
                self._tbl_plan.insertRow(r)
                for col_i, val in enumerate((str(c.numero), str(c.libelle), f"Cl. {c.classe}", str(c.nature))):
                    self._tbl_plan.setItem(r, col_i, QTableWidgetItem(val))
        finally:
            session.close()

    def _load_journaux(self):
        self._tbl_jnl.setRowCount(0)
        self._ecr_ids.clear()
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import EcritureComptable
            q = (
                session.query(EcritureComptable)
                .options(joinedload(EcritureComptable.lignes))
                .filter_by(societe_id=self.societe_id, exercice=self.exercice)
            )
            flt = str(self._cb_flt_jnl.currentData() or "")
            if flt:
                q = q.filter(EcritureComptable.journal_code == flt)
            rows: list[Any] = q.order_by(EcritureComptable.date_ecriture.desc(), EcritureComptable.id.desc()).all()
            for e in rows:
                r = self._tbl_jnl.rowCount()
                self._tbl_jnl.insertRow(r)
                self._ecr_ids[r] = int(e.id)
                td = round(sum(float(x.debit or 0.0) for x in e.lignes), 3)
                tc = round(sum(float(x.credit or 0.0) for x in e.lignes), 3)
                for ci, val in enumerate((
                    str(e.date_ecriture or ""), str(e.journal_code or ""), str(e.numero_piece or "—"),
                    str(e.libelle or ""), str(e.source_type or "MANUEL"), str(e.statut or "VALIDE"),
                    _fmt_dt(td), _fmt_dt(tc),
                )):
                    it = QTableWidgetItem(val)
                    if ci in (6, 7):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_jnl.setItem(r, ci, it)
            self._kpi_ecr.setText(str(len(rows)))
            if self._tbl_jnl.rowCount() > 0:
                self._tbl_jnl.selectRow(0)
            else:
                self._tbl_jnl_detail.setRowCount(0)
        finally:
            session.close()

    @Slot()
    def _load_selected_ecriture_detail(self):
        self._tbl_jnl_detail.setRowCount(0)
        r = self._tbl_jnl.currentRow()
        eid = self._ecr_ids.get(r) if r >= 0 else None
        if eid is None or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import EcritureComptable
            e: Any = session.get(EcritureComptable, eid)
            if e is None:
                return
            for lg in e.lignes:
                rr = self._tbl_jnl_detail.rowCount()
                self._tbl_jnl_detail.insertRow(rr)
                vals = [
                    str(lg.compte_numero or ""),
                    str(lg.compte_libelle or ""),
                    str(lg.tiers_nom or ""),
                    str(lg.libelle or ""),
                    str(lg.lettrage or ""),
                    _fmt_dt(lg.debit) if float(lg.debit or 0.0) > 0 else "",
                    _fmt_dt(lg.credit) if float(lg.credit or 0.0) > 0 else "",
                ]
                for ci, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if ci in (5, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_jnl_detail.setItem(rr, ci, it)
        finally:
            session.close()

    def _load_grand_livre(self):
        self._tbl_gl.setRowCount(0)
        self._gl_ligne_ids.clear()
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            gl = calculer_grand_livre(
                session, self.societe_id, self.exercice,
                compte_prefix=self._ed_gl_cpt.text().strip(),
                non_lettres_only=self._chk_non_let.isChecked(),
            )
            for cpt in gl["comptes"]:
                for m in cpt["mouvements"]:
                    r = self._tbl_gl.rowCount()
                    self._tbl_gl.insertRow(r)
                    self._gl_ligne_ids[r] = int(m["ligne_id"])
                    vals = [
                        cpt["compte_numero"], m["date"], m["journal"], m["piece"],
                        m["tiers"], m["libelle"], m["lettrage"],
                        _fmt_dt(m["debit"]) if m["debit"] > 0 else "",
                        _fmt_dt(m["credit"]) if m["credit"] > 0 else "",
                    ]
                    for ci, v in enumerate(vals):
                        it = QTableWidgetItem(str(v))
                        if ci in (7, 8):
                            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        self._tbl_gl.setItem(r, ci, it)
        finally:
            session.close()

    def _load_balance_and_bilan(self):
        self._tbl_bal.setRowCount(0)
        self._tbl_actif.setRowCount(0)
        self._tbl_passif.setRowCount(0)
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            bal = calculer_balance_generale(session, self.societe_id, self.exercice)
            for lg in bal["lignes"]:
                r = self._tbl_bal.rowCount()
                self._tbl_bal.insertRow(r)
                vals = [
                    lg["compte_numero"], lg["compte_libelle"],
                    _fmt_dt(lg["mvt_debit"]), _fmt_dt(lg["mvt_credit"]),
                    _fmt_dt(lg["solde_debiteur"]) if lg["solde_debiteur"] > 0 else "",
                    _fmt_dt(lg["solde_crediteur"]) if lg["solde_crediteur"] > 0 else "",
                ]
                for ci, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if ci >= 2:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_bal.setItem(r, ci, it)
            eq_txt = "✅ Balance équilibrée" if bal["equilibree"] else "⚠️ Déséquilibre détecté"
            self._lbl_bal_eq.setText(
                f"{eq_txt}  ·  Mouvements : {_fmt_dt(bal['total_mvt_debit'])} D / {_fmt_dt(bal['total_mvt_credit'])} D  ·  "
                f"Soldes : {_fmt_dt(bal['total_solde_debiteur'])} D / {_fmt_dt(bal['total_solde_crediteur'])} D"
            )
            self._kpi_deb.setText(f"{_fmt_dt(bal['total_mvt_debit'])} D")

            bil = calculer_bilan_sce(session, self.societe_id, self.exercice)
            for item in bil["actifs_non_courants"] + bil["actifs_courants"]:
                r = self._tbl_actif.rowCount()
                self._tbl_actif.insertRow(r)
                for ci, v in enumerate((item["compte"], item["libelle"], _fmt_dt(item["montant"]))):
                    it = QTableWidgetItem(v)
                    if ci == 2:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_actif.setItem(r, ci, it)

            for item in bil["capitaux_propres"] + bil["passifs"]:
                r = self._tbl_passif.rowCount()
                self._tbl_passif.insertRow(r)
                for ci, v in enumerate((item["compte"], item["libelle"], _fmt_dt(item["montant"]))):
                    it = QTableWidgetItem(v)
                    if ci == 2:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_passif.setItem(r, ci, it)

            bil_eq = "✅ Actif = Capitaux Propres & Passifs" if bil["equilibre"] else "⚠️ Écart Bilan"
            self._lbl_bilan_eq.setText(
                f"{bil_eq}  ·  Total Actif : {_fmt_dt(bil['total_actif'])} D  ·  "
                f"Total Passif & CP : {_fmt_dt(bil['total_passif_cp'])} D  ·  "
                f"Résultat net : {_fmt_dt(bil['resultat_net'])} D"
            )
            self._kpi_act.setText(f"{_fmt_dt(bil['total_actif'])} D")
            self._kpi_res.setText(f"{_fmt_dt(bil['resultat_net'])} D")
        finally:
            session.close()

    @Slot()
    def _sync_exercice(self, force_rebuild: bool = False):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        if force_rebuild:
            if not styled_question(
                self,
                "Resynchroniser tout l'exercice",
                f"Reconstruire toutes les écritures automatiques de l'exercice {self.exercice} ?\n"
                "(Les écritures manuelles, extournes et À-Nouveaux sont préservées ; les lettrages des écritures automatiques seront réinitialisés.)",
            ):
                return
        session = self.db_manager.get_session()
        if not session:
            return
        res: Optional[dict[str, int]] = None
        err_msg: Optional[str] = None
        try:
            res = synchroniser_ecritures_exercice(session, self.societe_id, self.exercice, force_rebuild=force_rebuild)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()

        if err_msg:
            styled_critical(self, "Erreur synchronisation", err_msg)
            return
        self._refresh_all()
        if res is not None:
            styled_info(
                self, "Synchronisation comptable détaillée ✅",
                f"Écritures générées pour {self.exercice} :\n"
                f"• Ventes (TVA par taux / Export / Suspension) : {res['ventes']}\n"
                f"• Achats (TVA par taux / non déductible) : {res['achats']}\n"
                f"• Règlements (Banque / Caisse / RS) : {res['reglements']}\n"
                f"• Paie détaillée par salarié : {res['paie']}\n"
                f"• Déclarations mensuelles DGI (TVA / TFP / FOPROLOS / TCL) : {res.get('declarations_dgi', 0)}\n"
                f"• Loyers (Charges & Produits) : {res['loyers']}\n"
                f"• Charges & Produits divers : {res['charges_diverses']}\n"
                f"• Acquisitions immobilisations : {res.get('acquisitions_immo', 0)}\n"
                f"• Amortissements prorata temporis : {res['amortissements']}",
            )

    def _fetch_comptes_list(self) -> list[tuple[str, str]]:
        if not self.societe_id or not self.db_manager:
            return []
        session = self.db_manager.get_session()
        if not session:
            return []
        try:
            from models import CompteComptable
            init_plan_comptable_societe(session, self.societe_id)
            session.commit()
            rows: list[Any] = (
                session.query(CompteComptable)
                .filter_by(societe_id=self.societe_id)
                .order_by(CompteComptable.numero)
                .all()
            )
            return [(str(c.numero), str(c.libelle)) for c in rows]
        finally:
            session.close()

    @Slot()
    def _add_od(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        comptes = self._fetch_comptes_list()
        dlg = _SaisieODDialog(self, self.exercice, comptes)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            p = dlg.result_payload
            creer_ecriture_equilibree(
                session, self.societe_id, self.exercice,
                p["journal_code"], p["date_ecriture"], p["libelle"], p["lignes"],
                numero_piece=p["numero_piece"], source_type="MANUEL",
                statut=str(p.get("statut") or "VALIDE"),
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Erreur saisie OD", err_msg)
        else:
            self._refresh_all()

    @Slot()
    def _edit_ecriture_brouillon(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_jnl.currentRow()
        eid = self._ecr_ids.get(r) if r >= 0 else None
        if eid is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une écriture en statut BROUILLON à modifier.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        initial: Optional[dict[str, Any]] = None
        try:
            from models import EcritureComptable
            e: Any = (
                session.query(EcritureComptable)
                .options(joinedload(EcritureComptable.lignes))
                .filter_by(id=eid, societe_id=self.societe_id)
                .first()
            )
            if e is None:
                return
            if str(e.statut or "").upper() != "BROUILLON":
                styled_warning(
                    self, "Écriture validée",
                    "Seule une écriture en statut BROUILLON peut être modifiée.\n"
                    "Pour corriger une écriture validée, utilisez « ↩️ Extourner ».",
                )
                return
            initial = {
                "journal_code": str(e.journal_code or "OD"),
                "date_ecriture": str(e.date_ecriture or f"{self.exercice}-01-01"),
                "numero_piece": str(e.numero_piece or ""),
                "libelle": str(e.libelle or ""),
                "lignes": [
                    {
                        "compte_numero": str(lg.compte_numero or ""),
                        "tiers_nom": str(lg.tiers_nom or ""),
                        "libelle": str(lg.libelle or ""),
                        "debit": float(lg.debit or 0.0),
                        "credit": float(lg.credit or 0.0),
                    }
                    for lg in (e.lignes or [])
                ],
            }
        finally:
            session.close()
        if initial is None:
            return

        comptes = self._fetch_comptes_list()
        dlg = _SaisieODDialog(self, self.exercice, comptes, initial_ecriture=initial)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            p = dlg.result_payload
            modifier_ecriture_brouillon(
                session, self.societe_id, eid,
                p["journal_code"], p["date_ecriture"], p["libelle"], p["lignes"],
                numero_piece=p["numero_piece"],
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Erreur modification", err_msg)
        else:
            self._refresh_all()

    @Slot()
    def _valider_ecriture(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_jnl.currentRow()
        eid = self._ecr_ids.get(r) if r >= 0 else None
        if eid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            valider_ecriture(session, self.societe_id, eid)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Erreur validation", err_msg)
        else:
            self._refresh_all()

    @Slot()
    def _extourner_ecriture(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_jnl.currentRow()
        eid = self._ecr_ids.get(r) if r >= 0 else None
        if eid is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une écriture à extourner (contre-passer).")
            return
        if not styled_question(
            self, "Extourner l'écriture",
            "Créer une écriture OD d'extourne inversant Débit ↔ Crédit sans supprimer l'écriture originale ?",
        ):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            extourner_ecriture(session, self.societe_id, eid)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Erreur extourne", err_msg)
        else:
            self._refresh_all()
            styled_info(self, "Extourne créée ✅", "L'écriture de contre-passation a été générée sur le journal OD.")

    @Slot()
    def _cloturer_exercice(self):
        from compat_bridge import get_current_user, require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        if not styled_question(
            self, f"Clôturer l'exercice {self.exercice}",
            f"Clôturer définitivement l'exercice comptable {self.exercice} et générer les À-Nouveaux d'ouverture au 01/01/{self.exercice + 1} ?\n\n"
            "⚠️ Cette opération verrouille l'exercice en lecture seule (aucune saisie ni modification ultérieure).",
        ):
            return
        user = get_current_user()
        uname = str(getattr(user, "username", None) or getattr(user, "nom", None) or "admin")
        session = self.db_manager.get_session()
        if not session:
            return
        res: Optional[dict[str, Any]] = None
        err_msg: Optional[str] = None
        try:
            res = cloturer_exercice_et_generer_an(session, self.societe_id, self.exercice, utilisateur=uname)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Clôture impossible", err_msg)
            return
        self._refresh_all()
        if res is not None:
            styled_info(
                self, f"Exercice {self.exercice} clôturé ✅",
                f"• Résultat net arrêté : {_fmt_dt(res['resultat_net'])} DT\n"
                f"• Écriture d'À-Nouveaux générée sur {res['exercice_suivant']} : {res['nb_lignes_an']} ligne(s).",
            )

    @Slot()
    def _delete_ecriture(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id:
            return
        r = self._tbl_jnl.currentRow()
        eid = self._ecr_ids.get(r) if r >= 0 else None
        if eid is None or not self.db_manager:
            return
        if not styled_question(self, "Supprimer écriture", "Supprimer définitivement cette écriture comptable ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            from models import EcritureComptable
            if est_exercice_cloture(session, self.societe_id, self.exercice):
                raise ValueError(f"L'exercice {self.exercice} est clôturé — suppression interdite.")
            e: Any = (
                session.query(EcritureComptable)
                .filter_by(id=eid, societe_id=self.societe_id)
                .first()
            )
            if e is not None:
                if str(e.statut or "").upper() != "BROUILLON" and str(e.source_type or "").upper() != "MANUEL":
                    raise ValueError(
                        "Impossible de supprimer une écriture automatique validée. "
                        "Utilisez « ↩️ Extourner » ou « 🔄 Resynchroniser »."
                    )
                session.delete(e)
                session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_warning(self, "Suppression refusée", err_msg)
        else:
            self._refresh_all()

    @Slot()
    def _lettrer_selected(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        sel_rows = sorted({idx.row() for idx in self._tbl_gl.selectedIndexes()})
        ids = [self._gl_ligne_ids[r] for r in sel_rows if r in self._gl_ligne_ids]
        if len(ids) < 2:
            styled_warning(self, "Sélection requise", "Sélectionnez au moins 2 lignes équilibrées d'un même compte.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        code: Optional[str] = None
        err_msg: Optional[str] = None
        try:
            code = lettrer_lignes(session, self.societe_id, ids)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_warning(self, "Lettrage impossible", err_msg)
        else:
            self._load_grand_livre()
            styled_info(self, "Lettrage effectué ✅", f"{len(ids)} ligne(s) lettrée(s) sous le code « {code} ».")

    @Slot()
    def _delettrer_selected(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        sel_rows = sorted({idx.row() for idx in self._tbl_gl.selectedIndexes()})
        ids = [self._gl_ligne_ids[r] for r in sel_rows if r in self._gl_ligne_ids]
        if not ids:
            styled_warning(self, "Sélection requise", "Sélectionnez au moins une ligne lettrée à délettrer.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        n_del = 0
        err_msg: Optional[str] = None
        try:
            n_del = delettrer_lignes(session, self.societe_id, ligne_ids=ids)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_warning(self, "Délettrage impossible", err_msg)
        else:
            self._load_grand_livre()
            styled_info(self, "Délettrage effectué ✅", f"{n_del} ligne(s) délettrée(s).")

    @Slot()
    def _lettrage_auto(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        cpt = self._ed_gl_cpt.text().strip()
        if not cpt or len(cpt) < 4:
            styled_warning(
                self, "Compte précis requis",
                "Saisissez un numéro de compte exact dans le filtre (ex : 411100 ou 401100) avant de lancer le lettrage automatique.",
            )
            return
        session = self.db_manager.get_session()
        if not session:
            return
        codes: list[str] = []
        err_msg: Optional[str] = None
        try:
            codes = lettrage_automatique_compte(session, self.societe_id, self.exercice, cpt)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_warning(self, "Lettrage auto impossible", err_msg)
        else:
            self._load_grand_livre()
            styled_info(
                self, "Lettrage automatique ✅",
                f"{len(codes)} groupe(s) lettré(s) sur le compte {cpt}" + (f" ({', '.join(codes)})" if codes else " (aucune paire équilibrée trouvée)."),
            )

    @Slot()
    def _add_compte(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        num = self._ed_new_num.text().strip()
        lbl = self._ed_new_lbl.text().strip()
        if not num or not num.isdigit() or num[0] not in "1234567" or len(num) < 3 or not lbl:
            styled_warning(
                self, "Champs requis",
                "Saisissez un numéro de compte SCE valide (uniquement des chiffres, commençant par 1 à 7, min. 3 chiffres) et un intitulé.",
            )
            return
        cl = int(num[0])
        nat = {1: "CAPITAUX", 2: "ACTIF", 3: "ACTIF", 4: "PASSIF", 5: "ACTIF", 6: "CHARGE", 7: "PRODUIT"}.get(cl, "ACTIF")
        session = self.db_manager.get_session()
        if not session:
            return
        err_msg: Optional[str] = None
        try:
            from models import CompteComptable
            dup = session.query(CompteComptable.id).filter_by(societe_id=self.societe_id, numero=num).first()
            if dup is not None:
                raise ValueError(f"Le compte {num} existe déjà dans le Plan Comptable de cette société.")
            session.add(CompteComptable(societe_id=self.societe_id, numero=num, libelle=lbl, classe=cl, nature=nat))
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_warning(self, "Ajout compte impossible", err_msg)
        else:
            self._ed_new_num.clear()
            self._ed_new_lbl.clear()
            self._load_plan()

    @Slot()
    def _init_plan_sce(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="comptabilite") or not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        n = 0
        err_msg: Optional[str] = None
        try:
            n = init_plan_comptable_societe(session, self.societe_id)
            session.commit()
        except Exception as e:
            session.rollback()
            err_msg = str(e)
        finally:
            session.close()
        if err_msg:
            styled_critical(self, "Erreur", err_msg)
        else:
            self._load_plan()
            styled_info(self, "Plan SCE initialisé ✅", f"{n} compte(s) ajouté(s).")

    def _export_balance_pdf(self):
        self._export_pdf_generic("BALANCE", f"balance_sce_{self.exercice}.pdf")

    def _export_bilan_pdf(self):
        self._export_pdf_generic("BILAN", f"bilan_sce_{self.exercice}.pdf")

    def _export_gl_pdf(self):
        self._export_pdf_generic("GL", f"grand_livre_{self.exercice}.pdf")

    def _export_journal_pdf(self):
        self._export_pdf_generic("JOURNAL", f"journal_general_{self.exercice}.pdf")

    def _export_pdf_generic(self, kind: str, default_name: str):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le document PDF", default_name, "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import EcritureComptable, Societe
            soc = session.get(Societe, self.societe_id)
            if soc is None:
                return
            if kind == "BALANCE":
                generer_balance_pdf(out_path, soc, calculer_balance_generale(session, self.societe_id, self.exercice), self.exercice)
            elif kind == "BILAN":
                generer_bilan_sce_pdf(out_path, soc, calculer_bilan_sce(session, self.societe_id, self.exercice), self.exercice)
            elif kind == "JOURNAL":
                ecrs: list[Any] = (
                    session.query(EcritureComptable)
                    .options(joinedload(EcritureComptable.lignes))
                    .filter_by(societe_id=self.societe_id, exercice=self.exercice)
                    .order_by(EcritureComptable.date_ecriture.asc(), EcritureComptable.id.asc())
                    .all()
                )
                generer_journal_general_pdf(out_path, soc, ecrs, self.exercice)
            else:
                generer_grand_livre_pdf(out_path, soc, calculer_grand_livre(session, self.societe_id, self.exercice), self.exercice)
            styled_info(self, "PDF généré ✅", f"Enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    @Slot()
    def _export_excel(self):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Exporter la Comptabilité SCE (Excel)", f"comptabilite_sce_{self.exercice}.xlsx", "Excel (*.xlsx)"
        )
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import EcritureComptable, Societe
            soc: Any = session.get(Societe, self.societe_id)
            soc_nom = str(getattr(soc, "raison_sociale", None) or "")
            bal = calculer_balance_generale(session, self.societe_id, self.exercice)
            bil = calculer_bilan_sce(session, self.societe_id, self.exercice)
            gl = calculer_grand_livre(session, self.societe_id, self.exercice)
            ecrs: list[Any] = (
                session.query(EcritureComptable)
                .options(joinedload(EcritureComptable.lignes))
                .filter_by(societe_id=self.societe_id, exercice=self.exercice)
                .order_by(EcritureComptable.date_ecriture.asc(), EcritureComptable.id.asc())
                .all()
            )
            exporter_comptabilite_excel(out_path, soc_nom, self.exercice, bal, bil, gl, ecritures=ecrs)
            styled_info(self, "Export Excel SCE ✅", f"Enregistré (4 feuilles) :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur Excel", str(e))
        finally:
            session.close()

    @Slot()
    def _open_rapprochement_bancaire(self):
        if not self.societe_id or not self.db_manager:
            return
        from compta_avance_dialogs_qt import RapprochementBancaireDialogQt
        dlg = RapprochementBancaireDialogQt(self, self.db_manager, self.societe_id, exercice=self.exercice)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_analytique(self):
        if not self.societe_id or not self.db_manager:
            return
        from compta_avance_dialogs_qt import ComptabiliteAnalytiqueDialogQt
        dlg = ComptabiliteAnalytiqueDialogQt(self, self.db_manager, self.societe_id, exercice=self.exercice)
        dlg.exec()

    @Slot()
    def _open_modeles_ecritures(self):
        if not self.societe_id or not self.db_manager:
            return
        from compta_avance_dialogs_qt import ModelesEcrituresDialogQt
        dlg = ModelesEcrituresDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_balance_agee(self):
        if not self.societe_id or not self.db_manager:
            return
        from compta_avance_dialogs_qt import BalanceAgeeComptaDialogQt
        dlg = BalanceAgeeComptaDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()

    @Slot()
    def _open_flux_tresorerie(self):
        if not self.societe_id or not self.db_manager:
            return
        from compta_avance_dialogs_qt import FluxTresorerieNCT01DialogQt
        dlg = FluxTresorerieNCT01DialogQt(self, self.db_manager, self.societe_id, exercice=self.exercice)
        dlg.exec()
