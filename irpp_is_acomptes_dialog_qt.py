# -*- coding: utf-8 -*-
# irpp_is_acomptes_dialog_qt.py
"""
Gestion de l'IRPP (Personnes Physiques), de l'IS (Personnes Morales)
et des 3 Acomptes Provisionnels — Réglementation Tunisienne (LF 2025/2026).
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QPushButton, QDoubleSpinBox, QSpinBox, QComboBox,
    QCheckBox, QLineEdit, QTextEdit, QGroupBox, QTabWidget,
    QWidget, QFrame, QFileDialog
)
from PySide6.QtCore import Qt

from theme_qt import COLORS
from msgbox_qt import styled_info, styled_warning, styled_critical, _btn_style

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Moteur de calcul fiscal tunisien (fonctions pures testables)
# ─────────────────────────────────────────────────────────────────────────────

# Barème progressif IRPP Tunisie (Loi de Finances 2025/2026) : (plafond, taux)
BAREME_IRPP_TN = [
    (5_000.0,  0.00),
    (10_000.0, 0.15),
    (20_000.0, 0.25),
    (30_000.0, 0.30),
    (40_000.0, 0.33),
    (50_000.0, 0.36),
    (70_000.0, 0.38),
    (float("inf"), 0.40),
]


def calculer_irpp_annuel(
    revenu_net_avant_deductions: float,
    chef_famille: bool = False,
    nb_enfants: int = 0,
    frais_pro_auto: bool = False,
    autres_deductions: float = 0.0,
    css_taux_pct: float = 0.5,
) -> dict[str, float]:
    """Calcule l'IRPP annuel + CSS selon le barème progressif tunisien."""
    rev = max(0.0, float(revenu_net_avant_deductions or 0.0))
    frais_pro = min(rev * 0.10, 2_000.0) if frais_pro_auto else 0.0
    ded_fam = (300.0 if chef_famille else 0.0) + max(0, nb_enfants or 0) * 100.0
    autres = max(0.0, float(autres_deductions or 0.0))

    revenu_imposable = max(0.0, round(rev - frais_pro - ded_fam - autres, 3))

    irpp = 0.0
    prev_cap = 0.0
    for cap, rate in BAREME_IRPP_TN:
        if revenu_imposable <= prev_cap:
            break
        tranche = min(revenu_imposable, cap) - prev_cap
        irpp += tranche * rate
        prev_cap = cap

    irpp = round(irpp, 3)
    # CSS : 0.5% sur revenu net imposable au-delà de 5 000 DT (LF Tunisie)
    css = round(revenu_imposable * (max(0.0, css_taux_pct) / 100.0), 3) if revenu_imposable > 5_000.0 else 0.0

    return {
        "frais_pro": round(frais_pro, 3),
        "deductions_famille": round(ded_fam, 3),
        "revenu_imposable": revenu_imposable,
        "irpp_brut": irpp,
        "css_montant": css,
        "impot_du_total": round(irpp + css, 3),
    }


def calculer_is_annuel(
    benefice_fiscal: float,
    taux_is_pct: float = 20.0,
    ca_ttc_local: float = 0.0,
    ca_ttc_export: float = 0.0,
    css_taux_pct: float = 3.0,
) -> dict[str, float]:
    """Calcule l'IS annuel, le minimum d'impôt sur CA TTC et la CSS (Tunisie)."""
    ben = max(0.0, float(benefice_fiscal or 0.0))
    taux = max(0.0, float(taux_is_pct or 0.0))
    ca_loc = max(0.0, float(ca_ttc_local or 0.0))
    ca_exp = max(0.0, float(ca_ttc_export or 0.0))

    is_brut = round(ben * (taux / 100.0), 3)

    # Minimum d'impôt Tunisie : 0.2% CA TTC local (min 500 D) ou 0.1% (min 300 D) si taux <= 10%
    if taux <= 10.0:
        min_impot = max(300.0, round((ca_loc + ca_exp) * 0.001, 3)) if (ca_loc + ca_exp) > 0 else 300.0
        css_min = 200.0
    else:
        min_impot = max(500.0, round(ca_loc * 0.002 + ca_exp * 0.001, 3)) if (ca_loc + ca_exp) > 0 else 500.0
        css_min = 500.0 if taux >= 35.0 else 400.0

    is_retenu = max(is_brut, min_impot)
    css = max(css_min, round(ben * (max(0.0, css_taux_pct) / 100.0), 3)) if css_taux_pct > 0 else 0.0

    return {
        "is_brut": is_brut,
        "minimum_impot": round(min_impot, 3),
        "is_retenu": round(is_retenu, 3),
        "css_montant": round(css, 3),
        "impot_du_total": round(is_retenu + css, 3),
    }


def calculer_acomptes_et_solde(
    impot_du_total: float,
    impot_n_minus_1: float,
    acomptes_payes: float,
    rs_subies: float,
    credit_reporte: float,
) -> dict[str, float]:
    """Calcule le montant légal de chaque acompte (30% de l'impôt N-1) et le solde final."""
    base_ac = max(0.0, float(impot_n_minus_1 or 0.0))
    ac_theorique = round(base_ac * 0.30, 3)
    total_imputations = round(
        max(0.0, float(acomptes_payes or 0.0))
        + max(0.0, float(rs_subies or 0.0))
        + max(0.0, float(credit_reporte or 0.0)),
        3,
    )
    diff = round(float(impot_du_total or 0.0) - total_imputations, 3)
    return {
        "acompte_theorique": ac_theorique,
        "total_imputations": total_imputations,
        "solde_a_payer": max(0.0, diff),
        "credit_a_reporter": max(0.0, -diff),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue PySide6 : IRPP / IS & Acomptes Provisionnels
# ─────────────────────────────────────────────────────────────────────────────

class IrppIsAcomptesDialogQt(QDialog):
    """Fenêtre de gestion de l'IRPP, de l'IS et des 3 Acomptes Provisionnels."""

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
        self._soc_nature = "PM"
        self._loading = False

        self.setWindowTitle("🏛️ IRPP / IS & Acomptes Provisionnels (Tunisie)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(820, 620)
        self.resize(900, 680)
        self._build_ui()
        self._load_data()

    @staticmethod
    def _dspin(max_val: float = 999_999_999.0, dec: int = 3, suffix: str = " D") -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0.0, max_val)
        s.setDecimals(dec)
        if suffix:
            s.setSuffix(suffix)
        s.setMinimumWidth(160)
        return s

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        # ── Barre supérieure : Société + Exercice + Régime (IS / IRPP) ────
        top = QHBoxLayout()
        self._lbl_soc = QLabel("<b>Société :</b> —")
        self._lbl_soc.setWordWrap(True)
        self._lbl_soc.setStyleSheet("font-size: 10.5pt;")
        top.addWidget(self._lbl_soc, stretch=1)

        top.addWidget(QLabel("Exercice :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2000, 2100)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.setMinimumWidth(80)
        self._spin_annee.valueChanged.connect(self._load_data)
        top.addWidget(self._spin_annee)

        top.addSpacing(10)
        top.addWidget(QLabel("Régime :"))
        self._combo_regime = QComboBox()
        self._combo_regime.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._combo_regime.addItem("🏢 IS — Impôt sur les Sociétés (PM)", userData="IS")
        self._combo_regime.addItem("👤 IRPP — Impôt sur le Revenu (PP)", userData="IRPP")
        self._combo_regime.currentIndexChanged.connect(self._on_regime_changed)
        top.addWidget(self._combo_regime)
        vl.addLayout(top)
        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)

        # ── Cartes KPI Synthèse ───────────────────────────────────────────
        cards = QHBoxLayout()
        cards.setSpacing(10)

        def _card(title: str, bg: str, fg: str):
            fr = QFrame()
            fr.setStyleSheet(f"background:{bg}; border-radius:8px; border:1px solid #CBD5E1; padding:6px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 5, 8, 5)
            fl.setSpacing(2)
            lt = QLabel(title)
            lt.setStyleSheet("font-size:8.5pt; font-weight:600; color:#475569; border:none;")
            lv = QLabel("0.000 D")
            lv.setStyleSheet(f"font-size:13pt; font-weight:bold; color:{fg}; border:none;")
            fl.addWidget(lt)
            fl.addWidget(lv)
            return fr, lv

        c1, self._kpi_impot = _card("🏛️ Impôt total dû (+ CSS)", "#EFF6FF", "#1E40AF")
        c2, self._kpi_acomptes = _card("💳 Acomptes payés + RS + Crédit", "#ECFDF5", "#065F46")
        c3, self._kpi_solde = _card("🔴 Solde à payer (Régul.)", "#FEF2F2", "#991B1B")
        c4, self._kpi_credit = _card("🟢 Crédit à reporter", "#F0FDF4", "#15803D")
        for c in (c1, c2, c3, c4):
            cards.addWidget(c)
        vl.addLayout(cards)

        # ── Onglets : Calcul Impôt | Acomptes Provisionnels | Liquidation ──
        self._tabs = QTabWidget()

        # --- Onglet 1 : Calcul IS / IRPP ---
        tab_calc = QWidget()
        cl = QVBoxLayout(tab_calc)
        cl.setSpacing(10)

        # Bloc IS
        self._grp_is = QGroupBox("🏢 Calcul de l'Impôt sur les Sociétés (IS)")
        g_is = QGridLayout(self._grp_is)
        g_is.setSpacing(8)
        self._sp_ben_is = self._dspin()
        self._sp_ca_loc = self._dspin()
        self._sp_ca_exp = self._dspin()
        self._cb_taux_is = QComboBox()
        for lbl, val in [
            ("20% — Droit commun (LF 2025)", 20.0),
            ("15% — Taux réduit PME / spécifique", 15.0),
            ("10% — Agriculture / Artisanat / Export", 10.0),
            ("25% — Secteurs spécifiques", 25.0),
            ("35% — Banques / Assurances / Télécoms", 35.0),
        ]:
            self._cb_taux_is.addItem(lbl, userData=val)
        self._sp_css_is = self._dspin(max_val=20.0, dec=2, suffix=" %")
        self._sp_css_is.setValue(3.0)

        self._lbl_is_brut = QLabel("0.000 D")
        self._lbl_is_min = QLabel("0.000 D")
        self._lbl_is_css = QLabel("0.000 D")
        for lb in (self._lbl_is_brut, self._lbl_is_min, self._lbl_is_css):
            lb.setStyleSheet("font-weight:bold;")

        g_is.addWidget(QLabel("Bénéfice fiscal annuel :"), 0, 0)
        g_is.addWidget(self._sp_ben_is, 0, 1)
        g_is.addWidget(QLabel("Taux IS applicable :"), 0, 2)
        g_is.addWidget(self._cb_taux_is, 0, 3)

        g_is.addWidget(QLabel("CA TTC local (base minimum 0.2%) :"), 1, 0)
        g_is.addWidget(self._sp_ca_loc, 1, 1)
        g_is.addWidget(QLabel("CA TTC export (base minimum 0.1%) :"), 1, 2)
        g_is.addWidget(self._sp_ca_exp, 1, 3)

        g_is.addWidget(QLabel("Taux CSS (3% ou 4%) :"), 2, 0)
        g_is.addWidget(self._sp_css_is, 2, 1)
        btn_pull_ca = QPushButton("🔄 Importer CA depuis factures vente")
        btn_pull_ca.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_pull_ca.clicked.connect(self._import_ca_from_factures)
        g_is.addWidget(btn_pull_ca, 2, 2, 1, 2)

        g_is.addWidget(QLabel("IS Brut calculé :"), 3, 0)
        g_is.addWidget(self._lbl_is_brut, 3, 1)
        g_is.addWidget(QLabel("Minimum d'impôt :"), 3, 2)
        g_is.addWidget(self._lbl_is_min, 3, 3)
        g_is.addWidget(QLabel("CSS calculée :"), 4, 0)
        g_is.addWidget(self._lbl_is_css, 4, 1)
        cl.addWidget(self._grp_is)

        # Bloc IRPP
        self._grp_irpp = QGroupBox("👤 Calcul de l'IRPP (Barème progressif Tunisien LF 2025/2026)")
        g_ir = QGridLayout(self._grp_irpp)
        g_ir.setSpacing(8)
        self._sp_rev_irpp = self._dspin()
        self._chk_chef = QCheckBox("Chef de famille (−300 D)")
        self._sp_enfants = QSpinBox()
        self._sp_enfants.setRange(0, 10)
        self._chk_frais_pro = QCheckBox("Frais professionnels 10% (plafonné 2 000 D)")
        self._sp_autres_ded = self._dspin()
        self._sp_css_irpp = self._dspin(max_val=10.0, dec=2, suffix=" %")
        self._sp_css_irpp.setValue(0.5)

        self._lbl_ir_imp = QLabel("0.000 D")
        self._lbl_ir_brut = QLabel("0.000 D")
        self._lbl_ir_css = QLabel("0.000 D")
        for lb in (self._lbl_ir_imp, self._lbl_ir_brut, self._lbl_ir_css):
            lb.setStyleSheet("font-weight:bold;")

        g_ir.addWidget(QLabel("Revenu net annuel avant déductions :"), 0, 0)
        g_ir.addWidget(self._sp_rev_irpp, 0, 1)
        g_ir.addWidget(self._chk_chef, 0, 2)
        g_ir.addWidget(self._chk_frais_pro, 0, 3)

        g_ir.addWidget(QLabel("Enfants à charge (×100 D) :"), 1, 0)
        g_ir.addWidget(self._sp_enfants, 1, 1)
        g_ir.addWidget(QLabel("Autres déductions (Assurance vie, intérêts…) :"), 1, 2)
        g_ir.addWidget(self._sp_autres_ded, 1, 3)

        g_ir.addWidget(QLabel("Taux CSS (0.5%) :"), 2, 0)
        g_ir.addWidget(self._sp_css_irpp, 2, 1)
        g_ir.addWidget(QLabel("Revenu net imposable :"), 2, 2)
        g_ir.addWidget(self._lbl_ir_imp, 2, 3)

        g_ir.addWidget(QLabel("IRPP Brut (barème) :"), 3, 0)
        g_ir.addWidget(self._lbl_ir_brut, 3, 1)
        g_ir.addWidget(QLabel("CSS (0.5% si > 5 000 D) :"), 3, 2)
        g_ir.addWidget(self._lbl_ir_css, 3, 3)
        cl.addWidget(self._grp_irpp)
        cl.addStretch()
        self._tabs.addTab(tab_calc, "🧮 Calcul IRPP / IS")

        # --- Onglet 2 : 3 Acomptes Provisionnels ---
        tab_ac = QWidget()
        al = QVBoxLayout(tab_ac)
        al.setSpacing(10)

        base_row = QHBoxLayout()
        base_row.addWidget(QLabel("<b>Impôt de référence N-1 (base des 3 acomptes × 30%) :</b>"))
        self._sp_impot_n1 = self._dspin()
        base_row.addWidget(self._sp_impot_n1)
        btn_calc_ac = QPushButton("⚡ Calculer 3 × 30%")
        btn_calc_ac.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_calc_ac.clicked.connect(self._fill_acomptes_30pct)
        base_row.addWidget(btn_calc_ac)
        base_row.addStretch()
        al.addLayout(base_row)

        grp_ac = QGroupBox("📅 Échéancier des 3 Acomptes Provisionnels")
        ga = QGridLayout(grp_ac)
        ga.setSpacing(10)
        ga.addWidget(QLabel("<b>Acompte</b>"), 0, 0)
        ga.addWidget(QLabel("<b>Échéance légale</b>"), 0, 1)
        ga.addWidget(QLabel("<b>Montant (30%)</b>"), 0, 2)
        ga.addWidget(QLabel("<b>Date paiement</b>"), 0, 3)
        ga.addWidget(QLabel("<b>Payé</b>"), 0, 4)

        self._ac_widgets = []
        for idx, (titre, ech_pm, ech_pp) in enumerate([
            ("1er Acompte", "28 Juin", "25 Juin"),
            ("2e Acompte",  "28 Septembre", "25 Septembre"),
            ("3e Acompte",  "28 Décembre", "25 Décembre"),
        ], start=1):
            lbl_ech = QLabel(f"{ech_pm} (PM) / {ech_pp} (PP)")
            sp_mt = self._dspin()
            ed_dt = QLineEdit()
            ed_dt.setPlaceholderText("AAAA-MM-JJ")
            ed_dt.setFixedWidth(110)
            chk_p = QCheckBox("Payé")
            ga.addWidget(QLabel(f"<b>{titre}</b>"), idx, 0)
            ga.addWidget(lbl_ech, idx, 1)
            ga.addWidget(sp_mt, idx, 2)
            ga.addWidget(ed_dt, idx, 3)
            ga.addWidget(chk_p, idx, 4)
            self._ac_widgets.append((sp_mt, ed_dt, chk_p))
        al.addWidget(grp_ac)

        # Imputations complémentaires
        grp_imp = QGroupBox("📉 Imputations & Liquidation finale")
        gi = QFormLayout(grp_imp)
        self._sp_rs_subies = self._dspin()
        self._sp_credit_rep = self._dspin()
        self._combo_statut = QComboBox()
        self._combo_statut.addItems(["Brouillon", "Déposée", "Payée"])
        self._txt_notes = QTextEdit()
        self._txt_notes.setMaximumHeight(70)
        self._txt_notes.setPlaceholderText("Observations, références quittances acomptes…")

        gi.addRow("Retenues à la source subies (certificats clients) :", self._sp_rs_subies)
        gi.addRow("Crédit d'impôt reporté (N-1) :", self._sp_credit_rep)
        gi.addRow("Statut de la déclaration :", self._combo_statut)
        gi.addRow("Notes :", self._txt_notes)
        al.addWidget(grp_imp)
        al.addStretch()
        self._tabs.addTab(tab_ac, "💳 Acomptes & Liquidation")

        vl.addWidget(self._tabs, stretch=1)

        # Connexions recalcul temps réel
        for sp in (
            self._sp_ben_is, self._sp_ca_loc, self._sp_ca_exp, self._sp_css_is,
            self._sp_rev_irpp, self._sp_autres_ded, self._sp_css_irpp,
            self._sp_impot_n1, self._sp_rs_subies, self._sp_credit_rep,
        ):
            sp.valueChanged.connect(self._recalc)
        self._cb_taux_is.currentIndexChanged.connect(self._recalc)
        self._chk_chef.toggled.connect(self._recalc)
        self._chk_frais_pro.toggled.connect(self._recalc)
        self._sp_enfants.valueChanged.connect(self._recalc)
        for sp_mt, _ed, chk_p in self._ac_widgets:
            sp_mt.valueChanged.connect(self._recalc)
            chk_p.toggled.connect(self._recalc)

        # ── Pied de fenêtre ───────────────────────────────────────────────
        foot = QHBoxLayout()
        btn_save = QPushButton("💾 Enregistrer")
        btn_save.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_save.clicked.connect(self._save_data)
        foot.addWidget(btn_save)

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

    def _on_regime_changed(self):
        reg = self._combo_regime.currentData() or "IS"
        self._grp_is.setVisible(reg == "IS")
        self._grp_irpp.setVisible(reg == "IRPP")
        self._recalc()

    def _fill_acomptes_30pct(self):
        ac = round(self._sp_impot_n1.value() * 0.30, 3)
        for sp_mt, _ed, _chk in self._ac_widgets:
            sp_mt.setValue(ac)
        self._recalc()

    def _import_ca_from_factures(self):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import FactureVente, DeclarationMensuelle
            decls = session.query(DeclarationMensuelle.id).filter_by(
                societe_id=self.societe_id, annee=self._spin_annee.value()
            ).all()
            decl_ids = [d[0] for d in decls]
            if not decl_ids:
                styled_info(self, "Information", "Aucune déclaration mensuelle trouvée pour cet exercice.")
                return
            fvs = session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all()
            ca_loc = 0.0
            ca_exp = 0.0
            for fv in fvs:
                sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                if (getattr(fv, "type_vente", "normale") or "").lower() == "export":
                    ca_exp += sign * float(fv.total_ttc or 0.0)
                else:
                    ca_loc += sign * float(fv.total_ttc or 0.0)
            self._sp_ca_loc.setValue(max(0.0, round(ca_loc, 3)))
            self._sp_ca_exp.setValue(max(0.0, round(ca_exp, 3)))
            self._recalc()
            styled_info(self, "Import CA", f"CA TTC importé :\n• Local : {ca_loc:,.3f} D\n• Export : {ca_exp:,.3f} D")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _recalc(self) -> dict[str, float]:
        reg = self._combo_regime.currentData() or "IS"
        if reg == "IS":
            taux_is = float(self._cb_taux_is.currentData() or 20.0)
            res = calculer_is_annuel(
                benefice_fiscal=self._sp_ben_is.value(),
                taux_is_pct=taux_is,
                ca_ttc_local=self._sp_ca_loc.value(),
                ca_ttc_export=self._sp_ca_exp.value(),
                css_taux_pct=self._sp_css_is.value(),
            )
            self._lbl_is_brut.setText(f"{res['is_brut']:,.3f} D")
            self._lbl_is_min.setText(f"{res['minimum_impot']:,.3f} D")
            self._lbl_is_css.setText(f"{res['css_montant']:,.3f} D")
            impot_total = res["impot_du_total"]
        else:
            res = calculer_irpp_annuel(
                revenu_net_avant_deductions=self._sp_rev_irpp.value(),
                chef_famille=self._chk_chef.isChecked(),
                nb_enfants=self._sp_enfants.value(),
                frais_pro_auto=self._chk_frais_pro.isChecked(),
                autres_deductions=self._sp_autres_ded.value(),
                css_taux_pct=self._sp_css_irpp.value(),
            )
            self._lbl_ir_imp.setText(f"{res['revenu_imposable']:,.3f} D")
            self._lbl_ir_brut.setText(f"{res['irpp_brut']:,.3f} D")
            self._lbl_ir_css.setText(f"{res['css_montant']:,.3f} D")
            impot_total = res["impot_du_total"]

        ac_payes = sum(sp.value() for sp, _ed, chk in self._ac_widgets if chk.isChecked())
        liq = calculer_acomptes_et_solde(
            impot_du_total=impot_total,
            impot_n_minus_1=self._sp_impot_n1.value(),
            acomptes_payes=ac_payes,
            rs_subies=self._sp_rs_subies.value(),
            credit_reporte=self._sp_credit_rep.value(),
        )
        self._kpi_impot.setText(f"{impot_total:,.3f} D")
        self._kpi_acomptes.setText(f"{liq['total_imputations']:,.3f} D")
        self._kpi_solde.setText(f"{liq['solde_a_payer']:,.3f} D")
        self._kpi_credit.setText(f"{liq['credit_a_reporter']:,.3f} D")
        return {**res, **liq, "impot_du_total": impot_total}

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
                from models import Societe, DeclarationIrppIs
                if self.societe_id is None:
                    first = session.query(Societe).first()
                    if first:
                        self.societe_id = first.id
                if self.societe_id is None:
                    return
                soc = session.get(Societe, self.societe_id)
                self._soc_nom = soc.raison_sociale if soc else f"Société #{self.societe_id}"
                self._soc_nature = (getattr(soc, "nature_dossier", None) or "PM").strip().upper() if soc else "PM"
                badge = "👤 PP" if self._soc_nature == "PP" else "🏢 PM"
                self._lbl_soc.setText(f"<b>Société :</b> {self._soc_nom}  <span style='color:#64748B;'>({badge})</span>")

                rec = session.query(DeclarationIrppIs).filter_by(
                    societe_id=self.societe_id, annee=self.annee
                ).first()

                default_reg = "IRPP" if self._soc_nature == "PP" else "IS"
                reg = (rec.regime if rec and rec.regime else default_reg)
                r_idx = self._combo_regime.findData(reg)
                if r_idx >= 0:
                    self._combo_regime.setCurrentIndex(r_idx)

                if rec:
                    self._sp_ben_is.setValue(float(rec.benefice_fiscal or 0.0))
                    self._sp_rev_irpp.setValue(float(rec.benefice_fiscal or 0.0))
                    self._sp_ca_loc.setValue(float(rec.ca_ttc_local or 0.0))
                    self._sp_ca_exp.setValue(float(rec.ca_ttc_export or 0.0))
                    t_idx = self._cb_taux_is.findData(float(rec.taux_is or 20.0))
                    if t_idx >= 0:
                        self._cb_taux_is.setCurrentIndex(t_idx)
                    if reg == "IS":
                        self._sp_css_is.setValue(float(rec.css_taux if rec.css_taux is not None else 3.0))
                    else:
                        self._sp_css_irpp.setValue(float(rec.css_taux if rec.css_taux is not None else 0.5))
                    self._chk_chef.setChecked(bool(rec.chef_famille))
                    self._sp_enfants.setValue(int(rec.nb_enfants or 0))
                    self._chk_frais_pro.setChecked(bool(rec.frais_pro_auto))
                    self._sp_autres_ded.setValue(float(rec.autres_deductions or 0.0))
                    self._sp_impot_n1.setValue(float(rec.impot_n_minus_1 or 0.0))
                    vals_ac = [
                        (rec.acompte_1, rec.acompte_1_date, rec.acompte_1_paye),
                        (rec.acompte_2, rec.acompte_2_date, rec.acompte_2_paye),
                        (rec.acompte_3, rec.acompte_3_date, rec.acompte_3_paye),
                    ]
                    for (sp_mt, ed_dt, chk_p), (mt, dt, py) in zip(self._ac_widgets, vals_ac):
                        sp_mt.setValue(float(mt or 0.0))
                        ed_dt.setText(str(dt or ""))
                        chk_p.setChecked(bool(py))
                    self._sp_rs_subies.setValue(float(rec.rs_subies or 0.0))
                    self._sp_credit_rep.setValue(float(rec.credit_reporte or 0.0))
                    st_idx = self._combo_statut.findText(rec.statut or "Brouillon")
                    if st_idx >= 0:
                        self._combo_statut.setCurrentIndex(st_idx)
                    self._txt_notes.setPlainText(rec.notes or "")
                else:
                    # Valeurs vierges + pré-remplissage impôt N-1 si exercice précédent existe
                    prev = session.query(DeclarationIrppIs).filter_by(
                        societe_id=self.societe_id, annee=self.annee - 1
                    ).first()
                    self._sp_ben_is.setValue(0.0)
                    self._sp_rev_irpp.setValue(0.0)
                    self._sp_ca_loc.setValue(0.0)
                    self._sp_ca_exp.setValue(0.0)
                    self._sp_impot_n1.setValue(float(prev.impot_du_total or 0.0) if prev else 0.0)
                    self._sp_credit_rep.setValue(float(prev.credit_a_reporter or 0.0) if prev else 0.0)
                    self._sp_rs_subies.setValue(0.0)
                    for sp_mt, ed_dt, chk_p in self._ac_widgets:
                        sp_mt.setValue(0.0)
                        ed_dt.setText("")
                        chk_p.setChecked(False)
                    self._txt_notes.setPlainText("")
            finally:
                session.close()
        finally:
            self._loading = False
            self._on_regime_changed()

    def _save_data(self):
        if not self.societe_id or not self.db_manager:
            styled_warning(self, "Attention", "Aucune société sélectionnée.")
            return
        res = self._recalc()
        reg = self._combo_regime.currentData() or "IS"
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DeclarationIrppIs
            rec = session.query(DeclarationIrppIs).filter_by(
                societe_id=self.societe_id, annee=self._spin_annee.value()
            ).first()
            if rec is None:
                rec = DeclarationIrppIs(societe_id=self.societe_id, annee=self._spin_annee.value())
                session.add(rec)

            rec.regime = reg
            rec.benefice_fiscal = self._sp_ben_is.value() if reg == "IS" else self._sp_rev_irpp.value()
            rec.ca_ttc_local = self._sp_ca_loc.value()
            rec.ca_ttc_export = self._sp_ca_exp.value()
            rec.taux_is = float(self._cb_taux_is.currentData() or 20.0)
            rec.is_brut = float(res.get("is_brut", 0.0))
            rec.minimum_impot = float(res.get("minimum_impot", 0.0))
            rec.css_taux = self._sp_css_is.value() if reg == "IS" else self._sp_css_irpp.value()
            rec.css_montant = float(res.get("css_montant", 0.0))
            rec.chef_famille = self._chk_chef.isChecked()
            rec.nb_enfants = self._sp_enfants.value()
            rec.frais_pro_auto = self._chk_frais_pro.isChecked()
            rec.autres_deductions = self._sp_autres_ded.value()
            rec.revenu_imposable = float(res.get("revenu_imposable", 0.0))
            rec.irpp_brut = float(res.get("irpp_brut", 0.0))
            rec.impot_n_minus_1 = self._sp_impot_n1.value()
            rec.acompte_1 = self._ac_widgets[0][0].value()
            rec.acompte_1_date = self._ac_widgets[0][1].text().strip() or None
            rec.acompte_1_paye = self._ac_widgets[0][2].isChecked()
            rec.acompte_2 = self._ac_widgets[1][0].value()
            rec.acompte_2_date = self._ac_widgets[1][1].text().strip() or None
            rec.acompte_2_paye = self._ac_widgets[1][2].isChecked()
            rec.acompte_3 = self._ac_widgets[2][0].value()
            rec.acompte_3_date = self._ac_widgets[2][1].text().strip() or None
            rec.acompte_3_paye = self._ac_widgets[2][2].isChecked()
            rec.rs_subies = self._sp_rs_subies.value()
            rec.credit_reporte = self._sp_credit_rep.value()
            rec.impot_du_total = float(res.get("impot_du_total", 0.0))
            rec.solde_a_payer = float(res.get("solde_a_payer", 0.0))
            rec.credit_a_reporter = float(res.get("credit_a_reporter", 0.0))
            rec.statut = self._combo_statut.currentText()
            rec.notes = self._txt_notes.toPlainText().strip() or None
            session.commit()
            styled_info(self, "Enregistré", f"Déclaration {reg} {self._spin_annee.value()} enregistrée avec succès.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter IRPP/IS & Acomptes",
            f"IRPP_IS_{self._soc_nom.replace(' ', '_')}_{self._spin_annee.value()}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            import openpyxl
            res = self._recalc()
            reg = self._combo_regime.currentData() or "IS"
            wb = openpyxl.Workbook()
            ws = wb.active
            if ws is None:
                return
            ws.title = f"{reg}_{self._spin_annee.value()}"
            rows = [
                ("Société", self._soc_nom),
                ("Exercice", self._spin_annee.value()),
                ("Régime", reg),
                ("Impôt total dû (+ CSS)", res["impot_du_total"]),
                ("Base Acomptes (Impôt N-1)", self._sp_impot_n1.value()),
                ("1er Acompte (Juin)", self._ac_widgets[0][0].value()),
                ("2e Acompte (Septembre)", self._ac_widgets[1][0].value()),
                ("3e Acompte (Décembre)", self._ac_widgets[2][0].value()),
                ("RS Subies", self._sp_rs_subies.value()),
                ("Crédit reporté N-1", self._sp_credit_rep.value()),
                ("Total imputations", res["total_imputations"]),
                ("Solde à payer", res["solde_a_payer"]),
                ("Crédit à reporter", res["credit_a_reporter"]),
            ]
            for r in rows:
                ws.append(list(r))
            ws.column_dimensions["A"].width = 34
            ws.column_dimensions["B"].width = 22
            wb.save(path)
            styled_info(self, "Export réussi", f"Fichier Excel généré :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))
