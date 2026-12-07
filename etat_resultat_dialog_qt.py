# -*- coding: utf-8 -*-
# etat_resultat_dialog_qt.py
"""
État de Résultat Comptable Estimé (SCE Tunisien) & Tableau de Passage au Résultat Fiscal.

Agrège automatiquement sur l'exercice :
  - Ventes HT (hors N-1, avoirs déduits)
  - Achats HT (hors N-1, avoirs déduits, option exclusion Immobilisations/Équipements)
  - TVA non déductible (Factures d'achat)
  - Variation de stocks (Stock initial - Stock final)
  - Loyers bruts annuels (Contrats de location)
  - Charges de personnel (Paie mensuelle : Salaires bruts + CNSS patronale)
  - Impôts & Taxes déductibles (TFP + FOPROLOS + TCL)
  - Autres charges d'exploitation / financières / Dotations aux amortissements (681) / Autres produits
  - Réintégrations & Déductions fiscales / Déficits reportables -> Résultat Fiscal
  - Transfert en 1 clic vers le module IRPP / IS & Acomptes Provisionnels.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QDoubleSpinBox, QSpinBox, QCheckBox, QTextEdit, QGroupBox, QTabWidget,
    QWidget, QFrame, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QHeaderView, QFileDialog
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont

from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_info, styled_warning, styled_critical, _btn_style

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Moteur de calcul comptable & fiscal (fonction pure testable)
# ─────────────────────────────────────────────────────────────────────────────

from utils_math import (
    is_achat_immobilisation as _is_immobilisation,
    is_achat_frais_generaux as _is_frais_generaux,
)


def calculer_etat_resultat_annuel(
    session,
    societe_id: int,
    annee: int,
    *,
    exclure_immobilisations: bool = True,
    inclure_tva_non_ded: bool = True,
    stock_initial: float = 0.0,
    stock_final: float = 0.0,
    autres_charges_exploitation: float = 0.0,
    charges_financieres: float = 0.0,
    dotations_amortissements: float = 0.0,
    autres_produits: float = 0.0,
    reintegrations_fiscales: float = 0.0,
    deductions_fiscales: float = 0.0,
    deficits_reportables: float = 0.0,
) -> dict[str, float]:
    """Calcule l'État de Résultat Comptable et le Résultat Fiscal sur l'exercice."""
    from models import (
        DeclarationMensuelle, FactureVente, FactureAchat,
        ContratLocation, PaieMensuelle, TFP, FOPROLOS, TaxesMunicipales,
        Immobilisation, ChargeDiverse,
    )
    from immobilisations_dialog_qt import calculer_amortissement_exercice

    decls = session.query(DeclarationMensuelle).filter_by(
        societe_id=societe_id, annee=annee
    ).all()
    decl_ids = [d.id for d in decls]

    # 1. Ventes HT (hors part N-1, avoirs soustraits)
    from utils_math import ratio_exercice_n
    ventes_ht = 0.0
    if decl_ids:
        for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all():
            ratio_n = ratio_exercice_n(fv)
            if ratio_n <= 0.0:
                continue
            sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
            ventes_ht += round(sign * float(fv.total_ht or 0.0) * ratio_n, 3)
    ventes_ht = round(ventes_ht, 3)

    # 2. Achats HT (hors part N-1, avoirs soustraits) + Immobilisations + Frais généraux + TVA non déductible
    achats_ht = 0.0
    achats_immo_ht = 0.0
    achats_frais_gen_ht = 0.0
    tva_non_ded = 0.0
    if decl_ids:
        for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all():
            ratio_n = ratio_exercice_n(fa)
            if ratio_n <= 0.0:
                continue
            sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
            ht = round(sign * float(fa.total_ht or 0.0) * ratio_n, 3)
            ta = getattr(fa, "type_achat", None)
            if _is_immobilisation(ta):
                achats_immo_ht += ht
                if not exclure_immobilisations:
                    achats_ht += ht
            elif _is_frais_generaux(ta):
                achats_frais_gen_ht += ht
            else:
                achats_ht += ht
            # TVA non déductible cochée par taux (au prorata N)
            if getattr(fa, "tva_7_non_ded", False):
                tva_non_ded += round(sign * float(fa.tva_7 or 0.0) * ratio_n, 3)
            if getattr(fa, "tva_13_non_ded", False):
                tva_non_ded += round(sign * float(fa.tva_13 or 0.0) * ratio_n, 3)
            if getattr(fa, "tva_19_non_ded", False):
                tva_non_ded += round(sign * float(fa.tva_19 or 0.0) * ratio_n, 3)

    achats_ht = round(achats_ht, 3)
    achats_immo_ht = round(achats_immo_ht, 3)
    tva_non_ded = round(tva_non_ded if inclure_tva_non_ded else 0.0, 3)

    # Variation de stocks (Stock initial - Stock final) : positif = déstockage (charge), négatif = stockage
    var_stocks = round(float(stock_initial or 0.0) - float(stock_final or 0.0), 3)
    achats_consommes = round(achats_ht + var_stocks + tva_non_ded, 3)
    marge_brute = round(ventes_ht - achats_consommes, 3)

    # 3. Loyers bruts annuels (contrats actifs sur les 12 mois)
    loyers_annuels = 0.0
    for c in session.query(ContratLocation).filter_by(societe_id=societe_id).all():
        for m in range(1, 13):
            loyers_annuels += float(c.get_loyer_mois(annee, m) or 0.0)
    loyers_annuels = round(loyers_annuels, 3)

    # 4. Charges de personnel (Paie mensuelle : Salaires bruts + CNSS patronale)
    salaires_bruts = 0.0
    cnss_patronale = 0.0
    for p in session.query(PaieMensuelle).filter_by(societe_id=societe_id, annee=annee).all():
        b = float(p.salaire_brut or 0.0)
        salaires_bruts += b
        pat = getattr(p, "cnss_patronale", None)
        if pat is None:
            t_pat = float(getattr(p, "taux_cnss_patronale", 16.57) or 16.57)
            pat = round(b * (t_pat / 100.0), 3)
        cnss_patronale += float(pat or 0.0)
    salaires_bruts = round(salaires_bruts, 3)
    cnss_patronale = round(cnss_patronale, 3)
    charges_personnel = round(salaires_bruts + cnss_patronale, 3)

    # 5. Impôts & Taxes déductibles (Classe 66 : TFP + FOPROLOS + TCL)
    impots_taxes = 0.0
    if decl_ids:
        for t in session.query(TFP).filter(TFP.declaration_id.in_(decl_ids)).all():
            impots_taxes += float(t.reste_a_payer if t.reste_a_payer is not None else (t.taxe_due or 0.0))
        for f in session.query(FOPROLOS).filter(FOPROLOS.declaration_id.in_(decl_ids)).all():
            impots_taxes += float(f.contribution_due or 0.0)
        for tm in session.query(TaxesMunicipales).filter(TaxesMunicipales.declaration_id.in_(decl_ids)).all():
            impots_taxes += float(getattr(tm, "total_taxes_municipales", 0.0) or 0.0)
    impots_taxes = round(impots_taxes, 3)

    # 6. Registre Immobilisations (Dotations 681 + amort. non déductible > 9 CV)
    amort_auto = 0.0
    amort_nd_auto = 0.0
    for im in session.query(Immobilisation).filter_by(societe_id=societe_id, is_actif=True).all():
        am = calculer_amortissement_exercice(im, annee)
        amort_auto += am["dotation_exercice"]
        amort_nd_auto += am["dotation_non_deductible"]
    amort_auto = round(amort_auto, 3)
    amort_nd_auto = round(amort_nd_auto, 3)

    # 7. Registre Frais généraux, Charges financières & Autres produits (+ Factures Achat "Frais généraux")
    frais_exp_auto = round(achats_frais_gen_ht, 3)
    frais_fin_auto = 0.0
    produits_auto = 0.0
    charges_nd_auto = 0.0
    for ch in session.query(ChargeDiverse).filter_by(societe_id=societe_id, annee=annee).all():
        mt = float(ch.montant or 0.0)
        if ch.type_flux == "CHARGE_FINANCIERE":
            frais_fin_auto += mt
        elif ch.type_flux == "PRODUIT":
            produits_auto += mt
        else:
            frais_exp_auto += mt
        if ch.non_deductible_fiscal and ch.type_flux != "PRODUIT":
            charges_nd_auto += mt
    frais_exp_auto = round(frais_exp_auto, 3)
    frais_fin_auto = round(frais_fin_auto, 3)
    produits_auto = round(produits_auto, 3)
    charges_nd_auto = round(charges_nd_auto, 3)

    # 8. Charges & produits totaux (Registres auto + ajustements manuels complémentaires)
    autres_ch = round(frais_exp_auto + float(autres_charges_exploitation or 0.0), 3)
    ch_fin = round(frais_fin_auto + float(charges_financieres or 0.0), 3)
    dot_amort = round(amort_auto + float(dotations_amortissements or 0.0), 3)
    autres_prod = round(produits_auto + float(autres_produits or 0.0), 3)

    resultat_exploitation = round(
        marge_brute - loyers_annuels - charges_personnel - impots_taxes - autres_ch - dot_amort + autres_prod,
        3,
    )
    resultat_comptable = round(resultat_exploitation - ch_fin, 3)

    # 9. Passage au Résultat Fiscal (réintégrations auto >9CV & amendes + manuel)
    reint_auto = round(amort_nd_auto + charges_nd_auto, 3)
    reint = round(reint_auto + float(reintegrations_fiscales or 0.0), 3)
    deduc = round(float(deductions_fiscales or 0.0), 3)
    defic = round(float(deficits_reportables or 0.0), 3)
    resultat_fiscal = round(resultat_comptable + reint - deduc - defic, 3)

    return {
        "ventes_ht": ventes_ht,
        "achats_ht": achats_ht,
        "achats_immo_ht": achats_immo_ht,
        "tva_non_ded": tva_non_ded,
        "var_stocks": var_stocks,
        "achats_consommes": achats_consommes,
        "marge_brute": marge_brute,
        "loyers_annuels": loyers_annuels,
        "salaires_bruts": salaires_bruts,
        "cnss_patronale": cnss_patronale,
        "charges_personnel": charges_personnel,
        "impots_taxes": impots_taxes,
        "frais_exp_auto": frais_exp_auto,
        "frais_fin_auto": frais_fin_auto,
        "produits_auto": produits_auto,
        "amort_auto": amort_auto,
        "reint_auto": reint_auto,
        "autres_charges_exploitation": autres_ch,
        "dotations_amortissements": dot_amort,
        "autres_produits": autres_prod,
        "charges_financieres": ch_fin,
        "resultat_exploitation": resultat_exploitation,
        "resultat_comptable": resultat_comptable,
        "reintegrations_fiscales": reint,
        "deductions_fiscales": deduc,
        "deficits_reportables": defic,
        "resultat_fiscal": resultat_fiscal,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue PySide6 : État de Résultat Comptable & Fiscal
# ─────────────────────────────────────────────────────────────────────────────

class EtatResultatDialogQt(QDialog):
    """Fenêtre État de Résultat Comptable (SCE) & Passage au Résultat Fiscal."""

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: Optional[int] = None,
        annee: Optional[int] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.annee = annee or date.today().year
        self._soc_nom = ""
        self._loading = False
        self._last_res: dict[str, float] = {}

        self.setWindowTitle("📈 État de Résultat Comptable & Passage au Résultat Fiscal")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(820, 560)
        self.resize(980, 660)
        self._build_ui()
        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)
        self._load_data()

    @staticmethod
    def _dspin(allow_neg: bool = False) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(-999_999_999.0 if allow_neg else 0.0, 999_999_999.0)
        s.setDecimals(3)
        s.setSuffix(" D")
        s.setMinimumWidth(160)
        return s

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        # Barre supérieure
        top = QHBoxLayout()
        self._lbl_soc = QLabel("<b>Société :</b> —")
        self._lbl_soc.setWordWrap(True)
        self._lbl_soc.setStyleSheet("font-size: 10.5pt;")
        top.addWidget(self._lbl_soc, stretch=1)
        top.addWidget(QLabel("Exercice :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2000, 2100)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.setFixedWidth(80)
        self._spin_annee.valueChanged.connect(self._load_data)
        top.addWidget(self._spin_annee)
        vl.addLayout(top)

        # Cartes KPI
        cards = QHBoxLayout()
        cards.setSpacing(10)

        def _card(title: str, bg: str, fg: str):
            fr = QFrame()
            fr.setStyleSheet(f"background:{bg}; border-radius:8px; border:1px solid #CBD5E1; padding:6px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 5, 8, 5)
            lt = QLabel(title)
            lt.setStyleSheet("font-size:8.5pt; font-weight:600; color:#475569; border:none;")
            lv = QLabel("0.000 D")
            lv.setStyleSheet(f"font-size:13pt; font-weight:bold; color:{fg}; border:none;")
            fl.addWidget(lt); fl.addWidget(lv)
            return fr, lv

        c1, self._kpi_marge = _card("📊 Marge Brute Comptable", "#EFF6FF", "#1E40AF")
        c2, self._kpi_rex = _card("🏭 Résultat d'Exploitation", "#F0FDF4", "#0F766E")
        c3, self._kpi_rc = _card("📘 Résultat Comptable", "#ECFDF5", "#065F46")
        c4, self._kpi_rf = _card("🏛️ Résultat Fiscal (IRPP/IS)", "#FEF3C7", "#92400E")
        for c in (c1, c2, c3, c4):
            cards.addWidget(c)
        vl.addLayout(cards)

        # Onglets : Tableau État de Résultat | Ajustements & Fiscal
        tabs = QTabWidget()

        # Onglet 1 : Tableau État de Résultat synthétique
        tab_tbl = QWidget()
        tl = QVBoxLayout(tab_tbl)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Rubrique Comptable / Fiscale (SCE)", "Source", "Montant (D)"])
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        apply_table_theme(self._table)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        tl.addWidget(self._table)
        tabs.addTab(tab_tbl, "📋 État de Résultat && Passage Fiscal")

        # Onglet 2 : Saisie des ajustements comptables & fiscaux
        tab_adj = QWidget()
        al = QVBoxLayout(tab_adj)
        al.setSpacing(10)

        grp_opt = QGroupBox("⚙️ Règles d'agrégation depuis les factures")
        go = QHBoxLayout(grp_opt)
        self._chk_ex_immo = QCheckBox("Exclure les achats d'immobilisations / équipements des charges directes")
        self._chk_ex_immo.setChecked(True)
        self._chk_tva_nd = QCheckBox("Inclure la TVA non déductible en charge")
        self._chk_tva_nd.setChecked(True)
        go.addWidget(self._chk_ex_immo); go.addWidget(self._chk_tva_nd)
        al.addWidget(grp_opt)

        grp_stk = QGroupBox("📦 Variation de Stocks (Comptes 603 / 713)")
        gs = QGridLayout(grp_stk)
        self._sp_stk_ini = self._dspin()
        self._sp_stk_fin = self._dspin()
        gs.addWidget(QLabel("Stock initial (01/01) :"), 0, 0)
        gs.addWidget(self._sp_stk_ini, 0, 1)
        gs.addWidget(QLabel("Stock final (31/12) :"), 0, 2)
        gs.addWidget(self._sp_stk_fin, 0, 3)
        al.addWidget(grp_stk)

        grp_ch = QGroupBox("🧾 Charges && Produits hors factures TVA (Classes 61/62/65/68/75)")
        gc = QGridLayout(grp_ch)
        self._sp_autres_ch = self._dspin()
        self._sp_ch_fin = self._dspin()
        self._sp_amort = self._dspin()
        self._sp_autres_pr = self._dspin()
        gc.addWidget(QLabel("Autres charges d'exploitation (assurances, frais généraux…) :"), 0, 0)
        gc.addWidget(self._sp_autres_ch, 0, 1)
        gc.addWidget(QLabel("Charges financières (intérêts, frais bancaires…) :"), 0, 2)
        gc.addWidget(self._sp_ch_fin, 0, 3)
        gc.addWidget(QLabel("Dotations aux amortissements (681) :"), 1, 0)
        gc.addWidget(self._sp_amort, 1, 1)
        gc.addWidget(QLabel("Autres produits (subventions, produits fin.…) :"), 1, 2)
        gc.addWidget(self._sp_autres_pr, 1, 3)
        al.addWidget(grp_ch)

        grp_fis = QGroupBox("🏛️ Tableau de Détermination du Résultat Fiscal")
        gf = QGridLayout(grp_fis)
        self._sp_reint = self._dspin()
        self._sp_deduc = self._dspin()
        self._sp_defic = self._dspin()
        gf.addWidget(QLabel("(+) Réintégrations fiscales (amendes, amort. excédentaires…) :"), 0, 0)
        gf.addWidget(self._sp_reint, 0, 1)
        gf.addWidget(QLabel("(−) Déductions fiscales (dividendes exonérés…) :"), 0, 2)
        gf.addWidget(self._sp_deduc, 0, 3)
        gf.addWidget(QLabel("(−) Déficits reportables (N-1 à N-5) :"), 1, 0)
        gf.addWidget(self._sp_defic, 1, 1)
        al.addWidget(grp_fis)

        self._txt_notes = QTextEdit()
        self._txt_notes.setMaximumHeight(65)
        self._txt_notes.setPlaceholderText("Notes comptables et fiscales de clôture…")
        al.addWidget(self._txt_notes)
        al.addStretch()
        tabs.addTab(tab_adj, "✏️ Ajustements Stocks, Amortissements && Fiscal")

        vl.addWidget(tabs, stretch=1)

        # Connexions recalcul temps réel
        for sp in (
            self._sp_stk_ini, self._sp_stk_fin, self._sp_autres_ch, self._sp_ch_fin,
            self._sp_amort, self._sp_autres_pr, self._sp_reint, self._sp_deduc, self._sp_defic,
        ):
            sp.valueChanged.connect(self._recalc)
        self._chk_ex_immo.toggled.connect(self._recalc)
        self._chk_tva_nd.toggled.connect(self._recalc)

        # Pied de fenêtre
        foot = QHBoxLayout()
        btn_save = QPushButton("💾 Enregistrer")
        btn_save.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_save.clicked.connect(self._save_data)
        foot.addWidget(btn_save)

        btn_immo = QPushButton("🏗️ Immobilisations")
        btn_immo.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_immo.clicked.connect(self._open_immobilisations)
        foot.addWidget(btn_immo)

        btn_frais = QPushButton("🧾 Frais généraux")
        btn_frais.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
        btn_frais.clicked.connect(self._open_charges_diverses)
        foot.addWidget(btn_frais)

        btn_transfer = QPushButton("🏛️ Transférer → IRPP / IS")
        btn_transfer.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_transfer.clicked.connect(self._transfer_to_irpp_is)
        foot.addWidget(btn_transfer)

        btn_exp = QPushButton("📊 Exporter Excel")
        btn_exp.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_exp.clicked.connect(self._export_excel)
        foot.addWidget(btn_exp)

        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _load_data(self):
        if self._loading:
            return
        self._loading = True
        try:
            self.annee = self._spin_annee.value()
            session = self.db_manager.get_session() if self.db_manager else None
            if not session:
                return
            try:
                from models import Societe, EtatResultatAnnuel
                from compat_bridge import get_current_user
                from permissions_manager import can_access_societe, filter_accessible_societes
                _u = get_current_user()
                if self.societe_id is None:
                    socs = filter_accessible_societes(
                        _u, session.query(Societe).order_by(Societe.raison_sociale).all()
                    )
                    if socs:
                        self.societe_id = socs[0].id
                if self.societe_id is None or not can_access_societe(_u, self.societe_id):
                    return
                soc = session.get(Societe, self.societe_id)
                self._soc_nom = soc.raison_sociale if soc else f"Société #{self.societe_id}"
                self._lbl_soc.setText(f"<b>Société :</b> {self._soc_nom}")

                rec = session.query(EtatResultatAnnuel).filter_by(
                    societe_id=self.societe_id, annee=self.annee
                ).first()
                if rec:
                    self._chk_ex_immo.setChecked(bool(rec.exclure_immobilisations))
                    self._chk_tva_nd.setChecked(bool(rec.inclure_tva_non_ded))
                    self._sp_stk_ini.setValue(float(rec.stock_initial or 0.0))
                    self._sp_stk_fin.setValue(float(rec.stock_final or 0.0))
                    self._sp_autres_ch.setValue(float(rec.autres_charges_exploitation or 0.0))
                    self._sp_ch_fin.setValue(float(rec.charges_financieres or 0.0))
                    self._sp_amort.setValue(float(rec.dotations_amortissements or 0.0))
                    self._sp_autres_pr.setValue(float(rec.autres_produits or 0.0))
                    self._sp_reint.setValue(float(rec.reintegrations_fiscales or 0.0))
                    self._sp_deduc.setValue(float(rec.deductions_fiscales or 0.0))
                    self._sp_defic.setValue(float(rec.deficits_reportables or 0.0))
                    self._txt_notes.setPlainText(rec.notes or "")
                else:
                    self._chk_ex_immo.setChecked(True)
                    self._chk_tva_nd.setChecked(True)
                    for sp in (
                        self._sp_stk_ini, self._sp_stk_fin, self._sp_autres_ch, self._sp_ch_fin,
                        self._sp_amort, self._sp_autres_pr, self._sp_reint, self._sp_deduc, self._sp_defic,
                    ):
                        sp.setValue(0.0)
                    self._txt_notes.setPlainText("")
            finally:
                session.close()
        finally:
            self._loading = False
            self._recalc()

    def _recalc(self):
        if self._loading or not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            res = calculer_etat_resultat_annuel(
                session,
                self.societe_id,
                self._spin_annee.value(),
                exclure_immobilisations=self._chk_ex_immo.isChecked(),
                inclure_tva_non_ded=self._chk_tva_nd.isChecked(),
                stock_initial=self._sp_stk_ini.value(),
                stock_final=self._sp_stk_fin.value(),
                autres_charges_exploitation=self._sp_autres_ch.value(),
                charges_financieres=self._sp_ch_fin.value(),
                dotations_amortissements=self._sp_amort.value(),
                autres_produits=self._sp_autres_pr.value(),
                reintegrations_fiscales=self._sp_reint.value(),
                deductions_fiscales=self._sp_deduc.value(),
                deficits_reportables=self._sp_defic.value(),
            )
            self._last_res = res
        finally:
            session.close()

        self._kpi_marge.setText(f"{res['marge_brute']:,.3f} D")
        self._kpi_rex.setText(f"{res['resultat_exploitation']:,.3f} D")
        self._kpi_rc.setText(f"{res['resultat_comptable']:,.3f} D")
        self._kpi_rf.setText(f"{res['resultat_fiscal']:,.3f} D")

        rows = [
            ("(+) Chiffre d'affaires HT (Ventes − Avoirs, hors N-1)", "Auto · Factures Vente", res["ventes_ht"], False),
            ("(−) Achats HT (hors N-1" + (", hors immobilisations)" if self._chk_ex_immo.isChecked() else ")"), "Auto · Factures Achat", -res["achats_ht"], False),
            ("    ℹ️ Dont achats d'immobilisations exclus (pour mémoire)", "Info · Classe 2", res["achats_immo_ht"], False),
            ("(−) TVA non déductible en charge", "Auto · Factures Achat", -res["tva_non_ded"], False),
            ("(±) Variation de stocks (Stock initial − Stock final)", "Manuel · 603/713", -res["var_stocks"], False),
            ("(=) MARGE BRUTE COMPTABLE", "Sous-total", res["marge_brute"], True),
            ("(−) Loyers bruts annuels", "Auto · Contrats Location", -res["loyers_annuels"], False),
            ("(−) Charges de personnel (Salaires bruts + CNSS patronale)", f"Auto · Paie ({res['salaires_bruts']:,.0f} + {res['cnss_patronale']:,.0f})", -res["charges_personnel"], False),
            ("(−) Impôts & Taxes déductibles (TFP + FOPROLOS + TCL)", "Auto · Déclarations", -res["impots_taxes"], False),
            ("(−) Autres charges d'exploitation (frais généraux, assurances…)", "Manuel · 61/62/63", -res["autres_charges_exploitation"], False),
            ("(−) Dotations aux amortissements", "Manuel · 681", -res["dotations_amortissements"], False),
            ("(+) Autres produits d'exploitation / financiers", "Manuel · 74/75", res["autres_produits"], False),
            ("(=) RÉSULTAT D'EXPLOITATION", "Sous-total", res["resultat_exploitation"], True),
            ("(−) Charges financières (intérêts, frais bancaires)", "Manuel · 65", -res["charges_financieres"], False),
            ("(=) RÉSULTAT COMPTABLE AVANT IMPÔT", "Total Comptable", res["resultat_comptable"], True),
            ("(+) Réintégrations fiscales", "Manuel · Fiscal", res["reintegrations_fiscales"], False),
            ("(−) Déductions fiscales", "Manuel · Fiscal", -res["deductions_fiscales"], False),
            ("(−) Déficits reportables", "Manuel · Fiscal", -res["deficits_reportables"], False),
            ("(=) RÉSULTAT FISCAL IMPOSABLE (BASE IRPP / IS)", "Total Fiscal", res["resultat_fiscal"], True),
        ]

        self._table.setRowCount(0)
        for lbl, src, val, is_bold in rows:
            r = self._table.rowCount()
            self._table.insertRow(r)
            it0 = QTableWidgetItem(lbl)
            it1 = QTableWidgetItem(src)
            it2 = QTableWidgetItem(f"{val:,.3f}")
            it2.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if is_bold:
                f = QFont()
                f.setBold(True)
                is_dark = COLORS.get("bg", "").lower() in ("#020617", "#0f172a")
                sub_bg = QColor("#1E293B") if is_dark else QColor("#EFF6FF")
                sub_fg = QColor("#F8FAFC") if is_dark else QColor("#0F172A")
                for it in (it0, it1, it2):
                    it.setFont(f)
                    it.setBackground(sub_bg)
                    it.setForeground(sub_fg)
                it2.setForeground(QColor("#10B981" if is_dark else "#059669") if val >= 0 else QColor("#EF4444" if is_dark else "#DC2626"))
            self._table.setItem(r, 0, it0)
            self._table.setItem(r, 1, it1)
            self._table.setItem(r, 2, it2)

    def _save_data(self, silent: bool = False):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import EtatResultatAnnuel
            rec = session.query(EtatResultatAnnuel).filter_by(
                societe_id=self.societe_id, annee=self._spin_annee.value()
            ).first()
            if rec is None:
                rec = EtatResultatAnnuel(societe_id=self.societe_id, annee=self._spin_annee.value())
                session.add(rec)
            rec.exclure_immobilisations = self._chk_ex_immo.isChecked()
            rec.inclure_tva_non_ded = self._chk_tva_nd.isChecked()
            rec.stock_initial = self._sp_stk_ini.value()
            rec.stock_final = self._sp_stk_fin.value()
            rec.autres_charges_exploitation = self._sp_autres_ch.value()
            rec.charges_financieres = self._sp_ch_fin.value()
            rec.dotations_amortissements = self._sp_amort.value()
            rec.autres_produits = self._sp_autres_pr.value()
            rec.reintegrations_fiscales = self._sp_reint.value()
            rec.deductions_fiscales = self._sp_deduc.value()
            rec.deficits_reportables = self._sp_defic.value()
            rec.notes = self._txt_notes.toPlainText().strip() or None
            session.commit()
            if not silent:
                styled_info(self, "Enregistré", f"État de Résultat {self._spin_annee.value()} enregistré.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _open_immobilisations(self):
        from immobilisations_dialog_qt import ImmobilisationsDialogQt
        dlg = ImmobilisationsDialogQt(
            self, self.db_manager, societe_id=self.societe_id,
            annee=self._spin_annee.value(), on_changed=self._recalc,
        )
        dlg.exec()
        self._recalc()

    def _open_charges_diverses(self):
        from charges_diverses_dialog_qt import ChargesDiversesDialogQt
        dlg = ChargesDiversesDialogQt(
            self, self.db_manager, societe_id=self.societe_id,
            annee=self._spin_annee.value(), on_changed=self._recalc,
        )
        dlg.exec()
        self._recalc()

    def _transfer_to_irpp_is(self):
        if not self.societe_id or not self.db_manager:
            return
        self._save_data(silent=True)
        rf = max(0.0, float(self._last_res.get("resultat_fiscal", 0.0)))
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DeclarationIrppIs, Societe
            soc = session.get(Societe, self.societe_id)
            nat = (getattr(soc, "nature_dossier", None) or "PM").strip().upper() if soc else "PM"
            rec = session.query(DeclarationIrppIs).filter_by(
                societe_id=self.societe_id, annee=self._spin_annee.value()
            ).first()
            if rec is None:
                rec = DeclarationIrppIs(
                    societe_id=self.societe_id,
                    annee=self._spin_annee.value(),
                    regime="IRPP" if nat == "PP" else "IS",
                )
                session.add(rec)
            rec.benefice_fiscal = rf
            session.commit()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
            return
        finally:
            session.close()

        from irpp_is_acomptes_dialog_qt import IrppIsAcomptesDialogQt
        dlg = IrppIsAcomptesDialogQt(self, self.db_manager, societe_id=self.societe_id, annee=self._spin_annee.value())
        dlg.exec()

    def _export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter État de Résultat",
            f"Etat_Resultat_{self._soc_nom.replace(' ', '_')}_{self._spin_annee.value()}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            if ws is None:
                return
            ws.title = f"Resultat_{self._spin_annee.value()}"
            ws.append(["Société", self._soc_nom, f"Exercice {self._spin_annee.value()}"])
            ws.append([])
            ws.append(["Rubrique", "Source", "Montant (D)"])
            for r in range(self._table.rowCount()):
                ws.append([
                    it.text() if (it := self._table.item(r, c)) is not None else ""
                    for c in range(3)
                ])
            ws.column_dimensions["A"].width = 52
            ws.column_dimensions["B"].width = 28
            ws.column_dimensions["C"].width = 18
            wb.save(path)
            styled_info(self, "Export réussi", f"État de Résultat exporté :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))
