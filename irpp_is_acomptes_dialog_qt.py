# -*- coding: utf-8 -*-
# irpp_is_acomptes_dialog_qt.py
"""
Gestion de l'IRPP (Personnes Physiques), de l'IS (Personnes Morales)
et des 3 Acomptes Provisionnels — Réglementation Tunisienne (LF 2025/2026).
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QPushButton, QDoubleSpinBox, QSpinBox, QComboBox,
    QCheckBox, QLineEdit, QTextEdit, QGroupBox, QTabWidget,
    QWidget, QFrame, QFileDialog, QScrollArea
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


def parse_bareme_irpp_json(raw_json: Optional[str]) -> list[tuple[float, float]]:
    """Convertit le JSON `Societe.bareme_irpp_json` en liste [(plafond, taux_decimal), ...].
    Retourne BAREME_IRPP_TN si absent ou invalide."""
    if not raw_json:
        return list(BAREME_IRPP_TN)
    try:
        import json
        data = json.loads(raw_json)
        if not isinstance(data, list) or not data:
            return list(BAREME_IRPP_TN)
        res: list[tuple[float, float]] = []
        for row in data:
            cap_v = row.get("plafond")
            cap = float("inf") if (cap_v is None or str(cap_v).strip() == "") else float(cap_v)
            rate_pct = float(row.get("taux", 0.0))
            rate = rate_pct / 100.0 if rate_pct > 1.0 else rate_pct
            res.append((cap, max(0.0, rate)))
        return res if res else list(BAREME_IRPP_TN)
    except Exception:
        return list(BAREME_IRPP_TN)


def calculer_irpp_annuel(
    revenu_net_avant_deductions: float,
    chef_famille: bool = False,
    nb_enfants: int = 0,
    frais_pro_auto: bool = False,
    autres_deductions: float = 0.0,
    css_taux_pct: float = 0.5,
    bareme: Optional[list[tuple[float, float]]] = None,
    nb_enfants_etudiants: int = 0,
    nb_enfants_handicapes: int = 0,
    parents_charge: int = 0,
) -> dict[str, Any]:
    """Calcule l'IRPP annuel + CSS selon le barème progressif tunisien (ou personnalisé)."""
    rev = max(0.0, float(revenu_net_avant_deductions or 0.0))
    frais_pro = min(rev * 0.10, 2_000.0) if frais_pro_auto else 0.0
    ded_chef = 300.0 if chef_famille else 0.0
    # Art. 40 CIRPPIS : plafond global de 4 premiers enfants pour (étudiants 1 000 DT + autres enfants 100 DT)
    nb_etud_cap = min(4, max(0, nb_enfants_etudiants or 0))
    nb_enf_cap = min(max(0, 4 - nb_etud_cap), max(0, nb_enfants or 0))
    ded_enf = nb_enf_cap * 100.0
    ded_etud = nb_etud_cap * 1_000.0
    ded_hand = max(0, nb_enfants_handicapes or 0) * 2_000.0
    nb_par = min(max(0, parents_charge or 0), 2)
    ded_parents = nb_par * min(rev * 0.05, 450.0)
    ded_fam = ded_chef + ded_enf + ded_etud + ded_hand + ded_parents
    autres = max(0.0, float(autres_deductions or 0.0))

    revenu_imposable = max(0.0, round(rev - frais_pro - ded_fam - autres, 3))

    tranches = bareme if bareme else BAREME_IRPP_TN
    irpp = 0.0
    prev_cap = 0.0
    tranches_detail: list[tuple[float, float, float, float, float]] = []
    for cap, rate in tranches:
        if revenu_imposable <= prev_cap:
            break
        tranche = min(revenu_imposable, cap) - prev_cap
        imp_t = round(tranche * rate, 3)
        irpp += tranche * rate
        tranches_detail.append((prev_cap, cap, round(rate * 100.0, 2), round(tranche, 3), imp_t))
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
        "tranches_detail": tranches_detail,
    }


def calculer_revenus_hors_activite(
    salaires_brut: float = 0.0,
    fonciers_brut: float = 0.0,
    pensions_brut: float = 0.0,
    capitaux_mob: float = 0.0,
    autres_hors_act: float = 0.0,
) -> dict[str, float]:
    """Calcule les revenus nets par catégorie hors activité selon le Code de l'IRPP Tunisie :
      - Traitements & salaires : abattement frais pro 10 % plafonné à 2 000 D/an
      - Revenus fonciers (loyers perçus) : abattement forfaitaire 20 %
      - Pensions & rentes viagères : abattement 25 %
      - Capitaux mobiliers (intérêts…) : 100 % (RS 20 % imputable)
      - Autres revenus nets hors activité : 100 %
    """
    sal = max(0.0, float(salaires_brut or 0.0))
    fon = max(0.0, float(fonciers_brut or 0.0))
    pen = max(0.0, float(pensions_brut or 0.0))
    cap = max(0.0, float(capitaux_mob or 0.0))
    aut = max(0.0, float(autres_hors_act or 0.0))

    abatt_sal = round(min(sal * 0.10, 2_000.0), 3)
    sal_net = round(max(0.0, sal - abatt_sal), 3)
    abatt_fon = round(fon * 0.20, 3)
    fon_net = round(max(0.0, fon - abatt_fon), 3)
    abatt_pen = round(pen * 0.25, 3)
    pen_net = round(max(0.0, pen - abatt_pen), 3)

    total_net = round(sal_net + fon_net + pen_net + cap + aut, 3)
    return {
        "abatt_salaires": abatt_sal,
        "salaires_net": sal_net,
        "abatt_fonciers": abatt_fon,
        "fonciers_net": fon_net,
        "abatt_pensions": abatt_pen,
        "pensions_net": pen_net,
        "capitaux_net": round(cap, 3),
        "autres_net": round(aut, 3),
        "total_hors_activite_net": total_net,
    }


def calculer_produits_fonciers_financiers_is(
    benefice_fiscal: float = 0.0,
    produits_fonciers: float = 0.0,
    produits_financiers: float = 0.0,
    dividendes_exoneres: float = 0.0,
    inclus_dans_benefice: bool = False,
) -> dict[str, float]:
    """Calcule l'impact fiscal des produits fonciers et financiers sur l'assiette IS (Tunisie — PM) :
      - Produits fonciers (loyers perçus) : imposables à 100 % à l'IS (pas d'abattement 20 % PP ; RS 10 % imputable)
      - Produits financiers (intérêts, obligations…) : imposables à 100 % à l'IS (RS 20 % imputable)
      - Dividendes reçus de sociétés résidentes en Tunisie : déductibles à 100 % (exonérés IS — Art. 48-III)
    Si `inclus_dans_benefice` est True (ex. import depuis l'État de résultat), les produits fonciers/financiers
    sont déjà compris dans `benefice_fiscal` et seuls les dividendes exonérés en sont déduits.
    """
    ben = max(0.0, float(benefice_fiscal or 0.0))
    fonc = max(0.0, float(produits_fonciers or 0.0))
    fin = max(0.0, float(produits_financiers or 0.0))
    div = max(0.0, float(dividendes_exoneres or 0.0))

    if inclus_dans_benefice:
        ajustement = round(-div, 3)
    else:
        ajustement = round(fonc + fin, 3)

    assiette_nette = round(max(0.0, ben + ajustement), 3)
    rs_fonc = round(fonc * 0.10, 3)
    rs_fin = round(fin * 0.20, 3)
    rs_tot = round(rs_fonc + rs_fin, 3)

    return {
        "produits_fonciers": round(fonc, 3),
        "produits_financiers": round(fin, 3),
        "dividendes_exoneres": round(div, 3),
        "ajustement_assiette": ajustement,
        "assiette_is_nette": assiette_nette,
        "rs_estimee_fonciers": rs_fonc,
        "rs_estimee_financiers": rs_fin,
        "rs_estimee_totale": rs_tot,
    }


def calculer_is_annuel(
    benefice_fiscal: float,
    taux_is_pct: float = 20.0,
    ca_ttc_local: float = 0.0,
    ca_ttc_export: float = 0.0,
    css_taux_pct: float = 3.0,
    produits_fonciers: float = 0.0,
    produits_financiers: float = 0.0,
    dividendes_exoneres: float = 0.0,
    produits_inclus_benefice: bool = False,
) -> dict[str, Any]:
    """Calcule l'IS annuel, le minimum d'impôt sur CA TTC et la CSS (Tunisie)."""
    ff = calculer_produits_fonciers_financiers_is(
        benefice_fiscal=benefice_fiscal,
        produits_fonciers=produits_fonciers,
        produits_financiers=produits_financiers,
        dividendes_exoneres=dividendes_exoneres,
        inclus_dans_benefice=produits_inclus_benefice,
    )
    ben = ff["assiette_is_nette"]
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
        "assiette_is_nette": ben,
        "produits_ff": ff,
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


def calculer_echeancier_acomptes(
    regime: str,
    annee: int,
    acomptes_bruts: list[float],
    rs_par_acompte: Optional[list[float]] = None,
    credit_reporte_n1: float = 0.0,
    payes: Optional[list[bool]] = None,
    today: Optional[date] = None,
    dispense_1ere_annee: bool = False,
) -> dict:
    """Calcule en cascade les 3 Acomptes Provisionnels selon l'Art. 51 du Code IRPP/IS Tunisie.
    - PM (IS) : échéances 28/06, 28/09, 28/12.
    - PP (IRPP) : échéances 25/06, 25/09, 25/12.
    - Le crédit reporté N-1 et les RS subies de chaque période s'imputent en cascade sur les acomptes.
    """
    ref_day = today or date.today()
    jour = 25 if (regime or "IS").upper() == "IRPP" else 28
    mois_list = (6, 9, 12)
    rs_list = list(rs_par_acompte or [0.0, 0.0, 0.0])
    pay_list = list(payes or [False, False, False])
    brut_list = list(acomptes_bruts or [0.0, 0.0, 0.0])
    while len(rs_list) < 3:
        rs_list.append(0.0)
    while len(pay_list) < 3:
        pay_list.append(False)
    while len(brut_list) < 3:
        brut_list.append(0.0)

    credit_dispo = max(0.0, float(credit_reporte_n1 or 0.0))
    lignes = []
    tot_brut = 0.0
    tot_imp_ac = 0.0
    tot_net = 0.0
    tot_paye_eff = 0.0
    tot_rs_ac = 0.0

    for i in range(3):
        ech = date(annee, mois_list[i], jour)
        brut = 0.0 if dispense_1ere_annee else max(0.0, round(float(brut_list[i] or 0.0), 3))
        rs_p = max(0.0, round(float(rs_list[i] or 0.0), 3))
        paye = pay_list[i]

        imp_credit = min(brut, credit_dispo)
        reste_1 = max(0.0, round(brut - imp_credit, 3))
        credit_apres = max(0.0, round(credit_dispo - imp_credit, 3))

        imp_rs = min(reste_1, rs_p)
        net_a_payer = max(0.0, round(reste_1 - imp_rs, 3))
        excedent_rs = max(0.0, round(rs_p - imp_rs, 3))
        excedent_suivant = round(credit_apres + excedent_rs, 3)

        total_impute_ligne = round(imp_credit + imp_rs, 3)

        if dispense_1ere_annee:
            statut, color = "🟢 Dispensé (1re année)", "#15803D"
        elif paye:
            statut, color = "✅ Payé", "#065F46"
        elif brut > 0.0 and net_a_payer == 0.0:
            statut, color = "🟢 Couvert (Crédit/RS)", "#0F766E"
        elif brut <= 0.0:
            statut, color = "— Néant", "#64748B"
        elif ref_day > ech:
            retard = (ref_day - ech).days
            statut, color = f"🔴 En retard (J+{retard})", "#B91C1C"
        elif (ech - ref_day).days <= 30:
            reste_j = (ech - ref_day).days
            statut, color = f"🟡 Échéance J-{reste_j}", "#B45309"
        else:
            statut, color = "⏳ À venir", "#1D4ED8"

        lignes.append({
            "numero": i + 1,
            "echeance": ech,
            "echeance_str": ech.strftime("%d/%m/%Y"),
            "brut": brut,
            "rs_periode": rs_p,
            "impute": total_impute_ligne,
            "net_a_payer": net_a_payer,
            "excedent_suivant": excedent_suivant,
            "paye": paye,
            "statut": statut,
            "color": color,
        })

        credit_dispo = excedent_suivant
        tot_brut += brut
        tot_imp_ac += total_impute_ligne
        tot_net += net_a_payer
        tot_rs_ac += rs_p
        if paye:
            tot_paye_eff += net_a_payer

    return {
        "lignes": lignes,
        "total_brut": round(tot_brut, 3),
        "total_imputations_ac": round(tot_imp_ac, 3),
        "total_net_a_payer": round(tot_net, 3),
        "total_paye_effectif": round(tot_paye_eff, 3),
        "total_rs_acomptes": round(tot_rs_ac, 3),
        "excedent_final": round(credit_dispo, 3),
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
        self._bareme_irpp: Optional[list[tuple[float, float]]] = None
        self._loading = False

        self.setWindowTitle("🏛️ IRPP / IS & Acomptes Provisionnels (Tunisie)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(940, 660)
        self.resize(1060, 740)
        self._build_ui()
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "IrppIsAcomptesDialogQt")
        self._load_data()
        from ui_components_qt import DirtyTracker
        self._dirty_tracker = DirtyTracker(self, save_callback=self._save_data)
        self._dirty_tracker.mark_clean()

    def reject(self):
        if hasattr(self, "_dirty_tracker") and not self._dirty_tracker.confirm_close():
            return
        super().reject()

    @staticmethod
    def _dspin(max_val: float = 999_999_999.0, dec: int = 3, suffix: str = " D", min_w: int = 140) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0.0, max_val)
        s.setDecimals(dec)
        if suffix:
            s.setSuffix(suffix)
        s.setMinimumWidth(min_w)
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
            fr.setStyleSheet(f"background:{bg}; border-radius:8px; border:1px solid {COLORS['border']}; padding:6px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 5, 8, 5)
            fl.setSpacing(2)
            lt = QLabel(title)
            lt.setStyleSheet(f"font-size:8.5pt; font-weight:600; color:{COLORS['text_secondary']}; border:none; background:transparent;")
            lv = QLabel("0.000 D")
            lv.setStyleSheet(f"font-size:13pt; font-weight:bold; color:{fg}; border:none; background:transparent;")
            fl.addWidget(lt)
            fl.addWidget(lv)
            return fr, lv

        c1, self._kpi_impot = _card("🏛️ Impôt total dû (+ CSS)", COLORS['info_light'], COLORS['info'])
        c2, self._kpi_acomptes = _card("💳 Acomptes payés + RS + Crédit", COLORS['success_light'], COLORS['success'])
        c3, self._kpi_solde = _card("🔴 Solde à payer (Régul.)", COLORS['error_light'], COLORS['error'])
        c4, self._kpi_credit = _card("🟢 Crédit à reporter", COLORS['success_light'], COLORS['success'])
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
        self._lbl_is_retenu = QLabel("0.000 D")
        self._lbl_is_css = QLabel("0.000 D")
        for lb in (self._lbl_is_brut, self._lbl_is_min, self._lbl_is_retenu, self._lbl_is_css):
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
        h_imp_is = QHBoxLayout()
        h_imp_is.setSpacing(6)
        btn_pull_ca = QPushButton("🔄 Importer CA (ventes)")
        btn_pull_ca.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_pull_ca.clicked.connect(self._import_ca_from_factures)
        btn_pull_res_is = QPushButton("📊 Importer Résultat Comptable")
        btn_pull_res_is.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_pull_res_is.clicked.connect(self._import_resultat_comptable)
        h_imp_is.addWidget(btn_pull_ca)
        h_imp_is.addWidget(btn_pull_res_is)
        g_is.addLayout(h_imp_is, 2, 2, 1, 2)

        g_is.addWidget(QLabel("IS Brut calculé :"), 3, 0)
        g_is.addWidget(self._lbl_is_brut, 3, 1)
        g_is.addWidget(QLabel("Minimum d'impôt :"), 3, 2)
        g_is.addWidget(self._lbl_is_min, 3, 3)
        g_is.addWidget(QLabel("IS Retenu (max Brut / Min) :"), 4, 0)
        g_is.addWidget(self._lbl_is_retenu, 4, 1)
        g_is.addWidget(QLabel("CSS calculée :"), 4, 2)
        g_is.addWidget(self._lbl_is_css, 4, 3)
        cl.addWidget(self._grp_is)

        # Bloc Produits Fonciers & Financiers côté IS (visible en régime IS)
        self._grp_is_ff = QGroupBox("🏛️ Produits Fonciers & Financiers (IS — Personne Morale)")
        g_is_ff = QGridLayout(self._grp_is_ff)
        g_is_ff.setSpacing(8)
        self._chk_is_ff_inclus = QCheckBox("Déjà inclus dans le bénéfice fiscal ci-dessus (ex. import État de résultat)")
        self._chk_is_ff_inclus.setToolTip(
            "Si coché : les loyers et intérêts sont déjà dans le bénéfice fiscal ; "
            "seuls les dividendes exonérés (Art. 48-III) en sont déduits.\n"
            "Si décoché : les produits fonciers et financiers imposables s'ajoutent à l'assiette IS."
        )
        self._sp_is_fonciers = self._dspin(min_w=135)
        self._sp_is_financiers = self._dspin(min_w=135)
        self._sp_is_dividendes = self._dspin(min_w=135)
        self._lbl_is_ff_total = QLabel("Assiette IS nette : 0.000 D  |  RS subies estimées (10% / 20%) : 0.000 D")
        self._lbl_is_ff_total.setWordWrap(True)
        self._lbl_is_ff_total.setStyleSheet(
            f"color:{COLORS['info']}; font-weight:bold; font-size:9pt; background:{COLORS['info_light']}; "
            f"border:1px solid {COLORS['border']}; border-radius:6px; padding:6px;"
        )
        btn_apply_rs_ff = QPushButton("➕ Imputer RS estimées")
        btn_apply_rs_ff.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_apply_rs_ff.setToolTip("Ajoute la RS estimée (10% loyers + 20% intérêts) au champ RS subies (onglet Liquidation).")
        btn_apply_rs_ff.clicked.connect(self._apply_is_ff_rs)

        g_is_ff.addWidget(self._chk_is_ff_inclus, 0, 0, 1, 4)
        g_is_ff.addWidget(QLabel("Produits fonciers / Loyers perçus (100% IS) :"), 1, 0)
        g_is_ff.addWidget(self._sp_is_fonciers, 1, 1)
        g_is_ff.addWidget(QLabel("Produits financiers / Intérêts (100% IS, RS 20%) :"), 1, 2)
        g_is_ff.addWidget(self._sp_is_financiers, 1, 3)
        g_is_ff.addWidget(QLabel("Dividendes sociétés tunisiennes (Exonérés Art. 48-III) :"), 2, 0)
        g_is_ff.addWidget(self._sp_is_dividendes, 2, 1)
        g_is_ff.addWidget(btn_apply_rs_ff, 2, 2, 1, 2)
        g_is_ff.addWidget(self._lbl_is_ff_total, 3, 0, 1, 4)
        cl.addWidget(self._grp_is_ff)

        # Bloc IRPP
        self._grp_irpp = QGroupBox("👤 Calcul de l'IRPP (Barème progressif Tunisien — Paramètres Application)")
        g_ir = QGridLayout(self._grp_irpp)
        g_ir.setSpacing(8)
        self._sp_rev_irpp = self._dspin()
        self._chk_chef = QCheckBox("Chef de famille (−300 D)")
        self._sp_enfants = QSpinBox()
        self._sp_enfants.setRange(0, 10)
        self._sp_enf_etud = QSpinBox()
        self._sp_enf_etud.setRange(0, 10)
        self._sp_enf_hand = QSpinBox()
        self._sp_enf_hand.setRange(0, 10)
        self._sp_parents = QSpinBox()
        self._sp_parents.setRange(0, 2)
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
        btn_pull_res_ir = QPushButton("📊 Importer Résultat Comptable")
        btn_pull_res_ir.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_pull_res_ir.clicked.connect(self._import_resultat_comptable)
        g_ir.addWidget(btn_pull_res_ir, 0, 2, 1, 2)

        g_ir.addWidget(self._chk_chef, 1, 0, 1, 2)
        g_ir.addWidget(self._chk_frais_pro, 1, 2, 1, 2)

        g_ir.addWidget(QLabel("Enfants à charge (×100 D, max 4) :"), 2, 0)
        g_ir.addWidget(self._sp_enfants, 2, 1)
        g_ir.addWidget(QLabel("Enfants étudiants (×1 000 D) :"), 2, 2)
        g_ir.addWidget(self._sp_enf_etud, 2, 3)

        g_ir.addWidget(QLabel("Enfants handicapés (×2 000 D) :"), 3, 0)
        g_ir.addWidget(self._sp_enf_hand, 3, 1)
        g_ir.addWidget(QLabel("Parents à charge (5% plaf. 450 D) :"), 3, 2)
        g_ir.addWidget(self._sp_parents, 3, 3)

        g_ir.addWidget(QLabel("Autres déductions (Assurance vie, CEA…) :"), 4, 0)
        g_ir.addWidget(self._sp_autres_ded, 4, 1)
        g_ir.addWidget(QLabel("Taux CSS (0.5%) :"), 4, 2)
        g_ir.addWidget(self._sp_css_irpp, 4, 3)

        g_ir.addWidget(QLabel("Revenu net imposable :"), 5, 0)
        g_ir.addWidget(self._lbl_ir_imp, 5, 1)
        g_ir.addWidget(QLabel("IRPP Brut (barème) :"), 5, 2)
        g_ir.addWidget(self._lbl_ir_brut, 5, 3)

        g_ir.addWidget(QLabel("CSS (0.5% si > 5 000 D) :"), 6, 0)
        g_ir.addWidget(self._lbl_ir_css, 6, 1)

        self._lbl_tranches_detail = QLabel("")
        self._lbl_tranches_detail.setWordWrap(True)
        self._lbl_tranches_detail.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:8.5pt; background:{COLORS['surface_alt']}; "
            f"border:1px solid {COLORS['border']}; border-radius:6px; padding:6px;"
        )
        g_ir.addWidget(self._lbl_tranches_detail, 7, 0, 1, 4)
        cl.addWidget(self._grp_irpp)

        # Bloc Revenus hors activité (Catégories IRPP Tunisie — visible en régime IRPP)
        self._grp_hors_act = QGroupBox("💼 Revenus hors activité (Catégories IRPP — Tunisie)")
        g_ha = QGridLayout(self._grp_hors_act)
        g_ha.setSpacing(8)
        self._sp_rev_sal = self._dspin(min_w=135)
        self._sp_rev_fon = self._dspin(min_w=135)
        self._sp_rev_pen = self._dspin(min_w=135)
        self._sp_rev_cap = self._dspin(min_w=135)
        self._sp_rev_aut = self._dspin(min_w=135)

        self._lbl_ha_sal_net = QLabel("Net : 0.000 D")
        self._lbl_ha_fon_net = QLabel("Net : 0.000 D")
        self._lbl_ha_pen_net = QLabel("Net : 0.000 D")
        self._lbl_ha_total = QLabel("Total hors activité net : 0.000 D  |  Revenu net global : 0.000 D")
        for lb in (self._lbl_ha_sal_net, self._lbl_ha_fon_net, self._lbl_ha_pen_net):
            lb.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.5pt;")
        self._lbl_ha_total.setWordWrap(True)
        self._lbl_ha_total.setStyleSheet(
            f"color:{COLORS['info']}; font-weight:bold; font-size:9pt; background:{COLORS['info_light']}; "
            f"border:1px solid {COLORS['border']}; border-radius:6px; padding:6px;"
        )

        g_ha.addWidget(QLabel("Traitements & Salaires (abatt. 10% plaf. 2 000 D) :"), 0, 0)
        g_ha.addWidget(self._sp_rev_sal, 0, 1)
        g_ha.addWidget(self._lbl_ha_sal_net, 0, 2, 1, 2)

        g_ha.addWidget(QLabel("Revenus fonciers bruts / Loyers (abatt. 20%) :"), 1, 0)
        g_ha.addWidget(self._sp_rev_fon, 1, 1)
        g_ha.addWidget(self._lbl_ha_fon_net, 1, 2, 1, 2)

        g_ha.addWidget(QLabel("Pensions & Rentes viagères (abatt. 25%) :"), 2, 0)
        g_ha.addWidget(self._sp_rev_pen, 2, 1)
        g_ha.addWidget(self._lbl_ha_pen_net, 2, 2, 1, 2)

        g_ha.addWidget(QLabel("Capitaux mobiliers (intérêts, obligations) :"), 3, 0)
        g_ha.addWidget(self._sp_rev_cap, 3, 1)
        g_ha.addWidget(QLabel("Autres revenus nets (étranger, jetons…) :"), 3, 2)
        g_ha.addWidget(self._sp_rev_aut, 3, 3)

        g_ha.addWidget(self._lbl_ha_total, 4, 0, 1, 4)
        cl.addWidget(self._grp_hors_act)
        cl.addStretch()

        scroll_calc = QScrollArea()
        scroll_calc.setWidgetResizable(True)
        scroll_calc.setFrameShape(QFrame.Shape.NoFrame)
        scroll_calc.setWidget(tab_calc)
        self._tabs.addTab(scroll_calc, "🧮 Calcul IRPP / IS")

        # --- Onglet 2 : 3 Acomptes Provisionnels (Cascade Art. 51) ---
        tab_ac = QWidget()
        al = QVBoxLayout(tab_ac)
        al.setSpacing(10)

        base_row = QHBoxLayout()
        base_row.setSpacing(8)
        base_row.addWidget(QLabel("<b>Impôt N-1 (hors CSS, base 3 × 30%) :</b>"))
        self._sp_impot_n1 = self._dspin(min_w=130)
        base_row.addWidget(self._sp_impot_n1)
        btn_calc_ac = QPushButton("⚡ Calculer 3 × 30%")
        btn_calc_ac.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_calc_ac.clicked.connect(self._fill_acomptes_30pct)
        base_row.addWidget(btn_calc_ac)
        self._chk_dispense_1ere = QCheckBox("Dispense 1re année d'activité")
        self._chk_dispense_1ere.setToolTip("Art. 51 Code IRPP/IS : dispense légale d'acomptes provisionnels la 1re année.")
        base_row.addWidget(self._chk_dispense_1ere)
        base_row.addStretch()
        al.addLayout(base_row)

        self._lbl_ech_info = QLabel("")
        self._lbl_ech_info.setWordWrap(True)
        self._lbl_ech_info.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.5pt; font-style:italic;")
        al.addWidget(self._lbl_ech_info)

        grp_ac = QGroupBox("📅 Échéancier des 3 Acomptes Provisionnels (Imputation en cascade Crédit N-1 && RS)")
        ga = QGridLayout(grp_ac)
        ga.setSpacing(7)
        headers_ac = [
            "Acompte", "Échéance", "Brut (30%)", "RS période",
            "Imputé", "Net à payer", "Date paiement", "N° Quittance", "Payé", "Statut"
        ]
        for col_i, htxt in enumerate(headers_ac):
            ga.addWidget(QLabel(f"<b>{htxt}</b>"), 0, col_i)

        self._ac_widgets = []      # (sp_mt, ed_dt, chk_p) — rétrocompatibilité tests
        self._ac_extra = []        # (lbl_ech, sp_rs, lbl_imp, lbl_net, ed_ref, lbl_statut)
        for idx, titre in enumerate(["1er Acompte", "2e Acompte", "3e Acompte"], start=1):
            lbl_ech = QLabel("—")
            lbl_ech.setStyleSheet(f"font-weight:600; color:{COLORS['text_primary']};")
            sp_mt = self._dspin(min_w=105)
            sp_rs = self._dspin(min_w=95)
            sp_rs.setToolTip("Retenues à la source subies durant la période, imputables sur cet acompte.")
            lbl_imp = QLabel("0.000 D")
            lbl_imp.setStyleSheet(f"color:{COLORS['success']}; font-weight:600;")
            lbl_net = QLabel("0.000 D")
            lbl_net.setStyleSheet(f"color:{COLORS['primary']}; font-weight:bold;")
            ed_dt = QLineEdit()
            ed_dt.setPlaceholderText("AAAA-MM-JJ")
            ed_dt.setFixedWidth(92)
            ed_ref = QLineEdit()
            ed_ref.setPlaceholderText("Réf. quittance")
            ed_ref.setFixedWidth(98)
            chk_p = QCheckBox("")
            lbl_statut = QLabel("—")
            lbl_statut.setStyleSheet("font-size:8.5pt; font-weight:600;")

            ga.addWidget(QLabel(f"<b>{titre}</b>"), idx, 0)
            ga.addWidget(lbl_ech, idx, 1)
            ga.addWidget(sp_mt, idx, 2)
            ga.addWidget(sp_rs, idx, 3)
            ga.addWidget(lbl_imp, idx, 4)
            ga.addWidget(lbl_net, idx, 5)
            ga.addWidget(ed_dt, idx, 6)
            ga.addWidget(ed_ref, idx, 7)
            ga.addWidget(chk_p, idx, 8)
            ga.addWidget(lbl_statut, idx, 9)

            self._ac_widgets.append((sp_mt, ed_dt, chk_p))
            self._ac_extra.append((lbl_ech, sp_rs, lbl_imp, lbl_net, ed_ref, lbl_statut))

        self._lbl_ac_totaux = QLabel("")
        self._lbl_ac_totaux.setWordWrap(True)
        self._lbl_ac_totaux.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:9pt; font-weight:600; background:{COLORS['surface_alt']}; "
            f"border:1px solid {COLORS['border']}; border-radius:6px; padding:6px;"
        )
        ga.addWidget(self._lbl_ac_totaux, 4, 0, 1, 10)
        al.addWidget(grp_ac)

        # Imputations complémentaires
        grp_imp = QGroupBox("📉 Imputations annuelles && Liquidation finale")
        gi = QFormLayout(grp_imp)
        h_rs_tot = QHBoxLayout()
        h_rs_tot.setSpacing(6)
        self._sp_rs_subies = self._dspin()
        btn_sum_rs = QPushButton("🔄 Somme RS acomptes")
        btn_sum_rs.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_sum_rs.clicked.connect(self._sync_rs_from_acomptes)
        h_rs_tot.addWidget(self._sp_rs_subies)
        h_rs_tot.addWidget(btn_sum_rs)
        h_rs_tot.addStretch()

        self._sp_credit_rep = self._dspin()
        self._combo_statut = QComboBox()
        self._combo_statut.addItems(["Brouillon", "Déposée", "Payée"])
        self._txt_notes = QTextEdit()
        self._txt_notes.setMaximumHeight(65)
        self._txt_notes.setPlaceholderText("Observations, références quittances acomptes…")

        gi.addRow("Retenues à la source subies (total annuel) :", h_rs_tot)
        gi.addRow("Crédit d'impôt reporté (N-1) :", self._sp_credit_rep)
        gi.addRow("Statut de la déclaration :", self._combo_statut)
        gi.addRow("Notes :", self._txt_notes)
        al.addWidget(grp_imp)
        al.addStretch()

        scroll_ac = QScrollArea()
        scroll_ac.setWidgetResizable(True)
        scroll_ac.setFrameShape(QFrame.Shape.NoFrame)
        scroll_ac.setWidget(tab_ac)
        self._tabs.addTab(scroll_ac, "💳 Acomptes && Liquidation")

        vl.addWidget(self._tabs, stretch=1)

        # Connexions recalcul temps réel
        for sp in (
            self._sp_ben_is, self._sp_ca_loc, self._sp_ca_exp, self._sp_css_is,
            self._sp_is_fonciers, self._sp_is_financiers, self._sp_is_dividendes,
            self._sp_rev_irpp, self._sp_autres_ded, self._sp_css_irpp,
            self._sp_rev_sal, self._sp_rev_fon, self._sp_rev_pen, self._sp_rev_cap, self._sp_rev_aut,
            self._sp_impot_n1, self._sp_rs_subies, self._sp_credit_rep,
        ):
            sp.valueChanged.connect(self._recalc)
        self._cb_taux_is.currentIndexChanged.connect(self._recalc)
        self._chk_is_ff_inclus.toggled.connect(self._recalc)
        self._chk_chef.toggled.connect(self._recalc)
        self._chk_frais_pro.toggled.connect(self._recalc)
        self._chk_dispense_1ere.toggled.connect(self._recalc)
        for sp_i in (self._sp_enfants, self._sp_enf_etud, self._sp_enf_hand, self._sp_parents):
            sp_i.valueChanged.connect(self._recalc)
        for sp_mt, _ed, chk_p in self._ac_widgets:
            sp_mt.valueChanged.connect(self._recalc)
            chk_p.toggled.connect(self._recalc)
        for _le, sp_rs, _li, _ln, _er, _ls in self._ac_extra:
            sp_rs.valueChanged.connect(self._recalc)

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

        btn_pdf = QPushButton("📄 Exporter PDF")
        btn_pdf.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_pdf.clicked.connect(self._export_pdf)
        foot.addWidget(btn_pdf)

        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _on_regime_changed(self):
        reg = self._combo_regime.currentData() or "IS"
        self._grp_is.setVisible(reg == "IS")
        self._grp_is_ff.setVisible(reg == "IS")
        self._grp_irpp.setVisible(reg == "IRPP")
        self._grp_hors_act.setVisible(reg == "IRPP")
        self._recalc()

    def _apply_is_ff_rs(self):
        ff = calculer_produits_fonciers_financiers_is(
            benefice_fiscal=self._sp_ben_is.value(),
            produits_fonciers=self._sp_is_fonciers.value(),
            produits_financiers=self._sp_is_financiers.value(),
            dividendes_exoneres=self._sp_is_dividendes.value(),
            inclus_dans_benefice=self._chk_is_ff_inclus.isChecked(),
        )
        rs_est = ff["rs_estimee_totale"]
        if rs_est <= 0.0:
            styled_info(self, "Information", "Aucune RS estimée (saisissez des produits fonciers ou financiers).")
            return
        self._sp_rs_subies.setValue(round(self._sp_rs_subies.value() + rs_est, 3))
        self._recalc()
        styled_info(
            self, "RS subies imputées",
            f"RS estimée ajoutée aux RS subies : +{rs_est:,.3f} D\n"
            f"• Loyers (10%) : {ff['rs_estimee_fonciers']:,.3f} D\n"
            f"• Intérêts / Capitaux (20%) : {ff['rs_estimee_financiers']:,.3f} D"
        )

    def _fill_acomptes_30pct(self):
        if self._chk_dispense_1ere.isChecked():
            ac = 0.0
        else:
            ac = round(self._sp_impot_n1.value() * 0.30, 3)
        for sp_mt, _ed, _chk in self._ac_widgets:
            sp_mt.setValue(ac)
        self._recalc()

    def _sync_rs_from_acomptes(self):
        tot_rs = round(sum(sp_rs.value() for _le, sp_rs, _li, _ln, _er, _ls in self._ac_extra), 3)
        self._sp_rs_subies.setValue(tot_rs)
        self._recalc()

    def _import_resultat_comptable(self):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from etat_resultat_dialog_qt import calculer_etat_resultat_annuel
            from models import EtatResultatAnnuel
            annee_imp = self._spin_annee.value()
            er_row = session.query(EtatResultatAnnuel).filter_by(
                societe_id=self.societe_id, annee=annee_imp
            ).first()
            import inspect as _inspect
            _valid_er_keys = set(_inspect.signature(calculer_etat_resultat_annuel).parameters.keys())
            er_kwargs: dict = {}
            if er_row is not None:
                er_kwargs = {
                    col.name: getattr(er_row, col.name)
                    for col in EtatResultatAnnuel.__table__.columns
                    if col.name in _valid_er_keys and col.name not in ("session", "societe_id", "annee")
                }
            er = calculer_etat_resultat_annuel(session, self.societe_id, annee_imp, **er_kwargs)
            res_av_imp = max(
                0.0,
                round(
                    float(
                        er.get("resultat_fiscal")
                        if er.get("resultat_fiscal") is not None
                        else (
                            er.get("resultat_comptable")
                            if er.get("resultat_comptable") is not None
                            else (er.get("resultat_avant_impot", 0.0) or 0.0)
                        )
                    ),
                    3,
                ),
            )
            reg = self._combo_regime.currentData() or "IS"
            loyers_prod_er = round(float(er.get("loyers_produits_annuels", 0.0) or 0.0), 3)
            if reg == "IS":
                self._sp_ben_is.setValue(res_av_imp)
                prod_fin_er = round(float(er.get("produits_financiers", 0.0) or 0.0), 3)
                if loyers_prod_er > 0.0:
                    self._sp_is_fonciers.setValue(loyers_prod_er)
                if prod_fin_er > 0.0:
                    self._sp_is_financiers.setValue(prod_fin_er)
                self._chk_is_ff_inclus.setChecked(True)
            else:
                # En IRPP, les loyers perçus (contrats PRODUIT) relèvent des revenus fonciers (abatt. 20%)
                if loyers_prod_er > 0.0:
                    self._sp_rev_irpp.setValue(max(0.0, round(res_av_imp - loyers_prod_er, 3)))
                    self._sp_rev_fon.setValue(loyers_prod_er)
                else:
                    self._sp_rev_irpp.setValue(res_av_imp)
            self._recalc()
            styled_info(
                self, "Import Résultat Comptable",
                f"Résultat avant impôt estimé ({self._spin_annee.value()}) : {res_av_imp:,.3f} D\n"
                f"• Ventes HT : {float(er.get('ventes_ht', 0.0)):,.3f} D\n"
                f"• Achats HT : {float(er.get('achats_ht', 0.0)):,.3f} D\n"
                f"• Charges personnel : {float(er.get('charges_personnel', 0.0)):,.3f} D"
            )
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _import_ca_from_factures(self):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import FactureVente
            from utils_fiscal import active_declarations_for_year
            from utils_math import ratio_exercice_n
            an_imp = self._spin_annee.value()
            decl_ids = list(active_declarations_for_year(session, self.societe_id, an_imp).keys())
            decl_ids_n1 = list(active_declarations_for_year(session, self.societe_id, an_imp + 1).keys())
            if not decl_ids and not decl_ids_n1:
                styled_info(self, "Information", "Aucune déclaration mensuelle trouvée pour cet exercice.")
                return
            fvs = session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all() if decl_ids else []
            fvs_n1 = (
                session.query(FactureVente)
                .filter(FactureVente.declaration_id.in_(decl_ids_n1), FactureVente.is_facture_n1.is_(True))
                .all()
                if decl_ids_n1 else []
            )
            ca_loc = 0.0
            ca_exp = 0.0
            for fv in fvs:
                sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                ratio = ratio_exercice_n(fv)
                if (getattr(fv, "type_vente", "normale") or "").lower() == "export":
                    ca_exp += sign * abs(float(fv.total_ttc or 0.0)) * ratio
                else:
                    ca_loc += sign * abs(float(fv.total_ttc or 0.0)) * ratio
            for fv in fvs_n1:
                sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                ratio_n1 = float(getattr(fv, "pourcentage_n1", 100.0) or 100.0) / 100.0
                if (getattr(fv, "type_vente", "normale") or "").lower() == "export":
                    ca_exp += sign * abs(float(fv.total_ttc or 0.0)) * ratio_n1
                else:
                    ca_loc += sign * abs(float(fv.total_ttc or 0.0)) * ratio_n1
            self._sp_ca_loc.setValue(max(0.0, round(ca_loc, 3)))
            self._sp_ca_exp.setValue(max(0.0, round(ca_exp, 3)))
            self._recalc()
            styled_info(self, "Import CA", f"CA TTC importé :\n• Local : {ca_loc:,.3f} D\n• Export : {ca_exp:,.3f} D")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _recalc(self) -> dict:
        reg = self._combo_regime.currentData() or "IS"
        an = self._spin_annee.value()
        if reg == "IS":
            taux_is = float(self._cb_taux_is.currentData() or 20.0)
            res = calculer_is_annuel(
                benefice_fiscal=self._sp_ben_is.value(),
                taux_is_pct=taux_is,
                ca_ttc_local=self._sp_ca_loc.value(),
                ca_ttc_export=self._sp_ca_exp.value(),
                css_taux_pct=self._sp_css_is.value(),
                produits_fonciers=self._sp_is_fonciers.value(),
                produits_financiers=self._sp_is_financiers.value(),
                dividendes_exoneres=self._sp_is_dividendes.value(),
                produits_inclus_benefice=self._chk_is_ff_inclus.isChecked(),
            )
            ff = res["produits_ff"]
            self._lbl_is_ff_total.setText(
                f"Assiette IS nette : {ff['assiette_is_nette']:,.3f} D  "
                f"(Ajust. {ff['ajustement_assiette']:+,.3f} D)  |  "
                f"RS subies estimées : {ff['rs_estimee_totale']:,.3f} D "
                f"(10% fonc. {ff['rs_estimee_fonciers']:,.3f} + 20% fin. {ff['rs_estimee_financiers']:,.3f})"
            )
            self._lbl_is_brut.setText(f"{res['is_brut']:,.3f} D")
            self._lbl_is_min.setText(f"{res['minimum_impot']:,.3f} D")
            self._lbl_is_retenu.setText(f"{res['is_retenu']:,.3f} D")
            self._lbl_is_css.setText(f"{res['css_montant']:,.3f} D")
            impot_total = res["impot_du_total"]
            self._lbl_ech_info.setText(
                f"📅 Échéances légales PM (IS {an}) : Acomptes les 28/06/{an}, 28/09/{an}, 28/12/{an} · "
                f"Déclaration & liquidation IS au plus tard le 25/03/{an + 1}."
            )
        else:
            ha = calculer_revenus_hors_activite(
                salaires_brut=self._sp_rev_sal.value(),
                fonciers_brut=self._sp_rev_fon.value(),
                pensions_brut=self._sp_rev_pen.value(),
                capitaux_mob=self._sp_rev_cap.value(),
                autres_hors_act=self._sp_rev_aut.value(),
            )
            self._lbl_ha_sal_net.setText(f"Abatt. −{ha['abatt_salaires']:,.3f} D → Net : {ha['salaires_net']:,.3f} D")
            self._lbl_ha_fon_net.setText(f"Abatt. −{ha['abatt_fonciers']:,.3f} D → Net : {ha['fonciers_net']:,.3f} D")
            self._lbl_ha_pen_net.setText(f"Abatt. −{ha['abatt_pensions']:,.3f} D → Net : {ha['pensions_net']:,.3f} D")

            rev_act = self._sp_rev_irpp.value()
            # Les frais pro 10% sont plafonnés à 2 000 D cumulés (salaires hors activité + revenu principal)
            plafond_frais_pro_restant = max(0.0, 2_000.0 - float(ha.get("abatt_salaires", 0.0) or 0.0))
            abatt_frais_pro_act = (
                round(min(max(0.0, rev_act) * 0.10, plafond_frais_pro_restant), 3)
                if self._chk_frais_pro.isChecked()
                else 0.0
            )
            rev_act_net = max(0.0, round(rev_act - abatt_frais_pro_act, 3))
            rev_global_brut = round(rev_act_net + ha["total_hors_activite_net"], 3)
            self._lbl_ha_total.setText(
                f"Total revenus nets hors activité : {ha['total_hors_activite_net']:,.3f} D  |  "
                f"Revenu net global (Activité + Hors activité) : {rev_global_brut:,.3f} D"
            )
            res = calculer_irpp_annuel(
                revenu_net_avant_deductions=rev_global_brut,
                chef_famille=self._chk_chef.isChecked(),
                nb_enfants=self._sp_enfants.value(),
                frais_pro_auto=False,
                autres_deductions=self._sp_autres_ded.value(),
                css_taux_pct=self._sp_css_irpp.value(),
                bareme=self._bareme_irpp,
                nb_enfants_etudiants=self._sp_enf_etud.value(),
                nb_enfants_handicapes=self._sp_enf_hand.value(),
                parents_charge=self._sp_parents.value(),
            )
            res["hors_activite"] = ha
            self._lbl_ir_imp.setText(f"{res['revenu_imposable']:,.3f} D")
            self._lbl_ir_brut.setText(f"{res['irpp_brut']:,.3f} D")
            self._lbl_ir_css.setText(f"{res['css_montant']:,.3f} D")
            tranches_det = res.get("tranches_detail", [])
            if tranches_det:
                parts = []
                for b0, b1, tx, base_t, imp_t in tranches_det:
                    hi = "∞" if b1 == float("inf") else f"{b1:,.0f}"
                    parts.append(f"{b0:,.0f}–{hi} ({tx:g}%) : {imp_t:,.3f} D")
                self._lbl_tranches_detail.setText("Tranches IRPP : " + "  |  ".join(parts))
            else:
                self._lbl_tranches_detail.setText("Tranches IRPP : Revenu imposable nul (0.000 D).")
            impot_total = res["impot_du_total"]
            self._lbl_ech_info.setText(
                f"📅 Échéances légales PP (IRPP {an}) : Acomptes les 25/06/{an}, 25/09/{an}, 25/12/{an} · "
                f"Déclaration annuelle IRPP : 25/04 (commerçants), 25/05 (services/prof. libérales) ou 25/07/{an + 1}."
            )

        dispense = self._chk_dispense_1ere.isChecked()
        for sp_mt, _ed, _chk in self._ac_widgets:
            sp_mt.setEnabled(not dispense)

        ech = calculer_echeancier_acomptes(
            regime=reg,
            annee=an,
            acomptes_bruts=[sp.value() for sp, _ed, _chk in self._ac_widgets],
            rs_par_acompte=[sp_rs.value() for _le, sp_rs, _li, _ln, _er, _ls in self._ac_extra],
            credit_reporte_n1=self._sp_credit_rep.value(),
            payes=[chk.isChecked() for _sp, _ed, chk in self._ac_widgets],
            dispense_1ere_annee=dispense,
        )
        for line, (lbl_ech, _sp_rs, lbl_imp, lbl_net, _ed_ref, lbl_statut) in zip(ech["lignes"], self._ac_extra):
            lbl_ech.setText(line["echeance_str"])
            lbl_imp.setText(f"{line['impute']:,.3f} D")
            lbl_net.setText(f"{line['net_a_payer']:,.3f} D")
            lbl_statut.setText(line["statut"])
            lbl_statut.setStyleSheet(f"font-size:8.5pt; font-weight:600; color:{line['color']};")

        self._lbl_ac_totaux.setText(
            f"Totaux Acomptes — Brut : {ech['total_brut']:,.3f} D  |  "
            f"Imputé (Crédit/RS) : {ech['total_imputations_ac']:,.3f} D  |  "
            f"Net à payer : {ech['total_net_a_payer']:,.3f} D  |  "
            f"Payé effectif : {ech['total_paye_effectif']:,.3f} D  |  "
            f"Excédent restant : {ech['excedent_final']:,.3f} D"
        )

        # Liquidation finale : les acomptes versés (nets effectifs) + crédit N-1 + max(RS annuelles, somme RS acomptes)
        rs_eff = max(self._sp_rs_subies.value(), ech["total_rs_acomptes"])
        liq = calculer_acomptes_et_solde(
            impot_du_total=impot_total,
            impot_n_minus_1=self._sp_impot_n1.value(),
            acomptes_payes=ech["total_paye_effectif"],
            rs_subies=rs_eff,
            credit_reporte=self._sp_credit_rep.value(),
        )
        self._kpi_impot.setText(f"{impot_total:,.3f} D")
        self._kpi_acomptes.setText(f"{liq['total_imputations']:,.3f} D")
        self._kpi_solde.setText(f"{liq['solde_a_payer']:,.3f} D")
        self._kpi_credit.setText(f"{liq['credit_a_reporter']:,.3f} D")
        return {**res, **liq, "impot_du_total": impot_total, "echeancier": ech}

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
                from config_manager import get_paie_config
                import json as _json
                pcfg = get_paie_config()
                raw_bar = pcfg.get("bareme_irpp")
                self._bareme_irpp = parse_bareme_irpp_json(_json.dumps(raw_bar)) if raw_bar else None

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
                soc_bar_raw = getattr(soc, "bareme_irpp_json", None) if soc is not None else None
                if soc_bar_raw:
                    self._bareme_irpp = parse_bareme_irpp_json(str(soc_bar_raw))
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
                    self._sp_enf_etud.setValue(int(getattr(rec, "nb_enfants_etudiants", 0) or 0))
                    self._sp_enf_hand.setValue(int(getattr(rec, "nb_enfants_handicapes", 0) or 0))
                    self._sp_parents.setValue(int(getattr(rec, "parents_charge", 0) or 0))
                    self._chk_frais_pro.setChecked(bool(rec.frais_pro_auto))
                    self._sp_autres_ded.setValue(float(rec.autres_deductions or 0.0))
                    self._sp_rev_sal.setValue(float(getattr(rec, "rev_salaires_brut", 0.0) or 0.0))
                    self._sp_rev_fon.setValue(float(getattr(rec, "rev_fonciers_brut", 0.0) or 0.0))
                    self._sp_rev_pen.setValue(float(getattr(rec, "rev_pensions_brut", 0.0) or 0.0))
                    self._sp_rev_cap.setValue(float(getattr(rec, "rev_capitaux_mob", 0.0) or 0.0))
                    self._sp_rev_aut.setValue(float(getattr(rec, "rev_autres_hors_act", 0.0) or 0.0))
                    self._sp_is_fonciers.setValue(float(getattr(rec, "is_produits_fonciers", 0.0) or 0.0))
                    self._sp_is_financiers.setValue(float(getattr(rec, "is_produits_financiers", 0.0) or 0.0))
                    self._sp_is_dividendes.setValue(float(getattr(rec, "is_dividendes_exoneres", 0.0) or 0.0))
                    self._chk_is_ff_inclus.setChecked(bool(getattr(rec, "is_produits_inclus_benefice", False)))
                    self._chk_dispense_1ere.setChecked(bool(getattr(rec, "dispense_1ere_annee", False)))
                    self._sp_impot_n1.setValue(float(rec.impot_n_minus_1 or 0.0))
                    vals_ac = [
                        (rec.acompte_1, rec.acompte_1_date, rec.acompte_1_paye, getattr(rec, "acompte_1_rs", 0.0), getattr(rec, "acompte_1_ref", "")),
                        (rec.acompte_2, rec.acompte_2_date, rec.acompte_2_paye, getattr(rec, "acompte_2_rs", 0.0), getattr(rec, "acompte_2_ref", "")),
                        (rec.acompte_3, rec.acompte_3_date, rec.acompte_3_paye, getattr(rec, "acompte_3_rs", 0.0), getattr(rec, "acompte_3_ref", "")),
                    ]
                    for (sp_mt, ed_dt, chk_p), (_le, sp_rs, _li, _ln, ed_ref, _ls), (mt, dt, py, rs_v, ref_v) in zip(
                        self._ac_widgets, self._ac_extra, vals_ac
                    ):
                        sp_mt.setValue(float(mt or 0.0))
                        ed_dt.setText(str(dt or ""))
                        chk_p.setChecked(bool(py))
                        sp_rs.setValue(float(rs_v or 0.0))
                        ed_ref.setText(str(ref_v or ""))
                    self._sp_rs_subies.setValue(float(rec.rs_subies or 0.0))
                    self._sp_credit_rep.setValue(float(rec.credit_reporte or 0.0))
                    st_idx = self._combo_statut.findText(rec.statut or "Brouillon")
                    if st_idx >= 0:
                        self._combo_statut.setCurrentIndex(st_idx)
                    self._txt_notes.setPlainText(rec.notes or "")
                else:
                    # Valeurs vierges + pré-remplissage impôt N-1 (hors CSS, Art. 51) si exercice précédent existe
                    prev = session.query(DeclarationIrppIs).filter_by(
                        societe_id=self.societe_id, annee=self.annee - 1
                    ).first()
                    base_n1 = 0.0
                    if prev:
                        if (prev.regime or "IS").upper() == "IS":
                            base_n1 = max(float(prev.is_brut or 0.0), float(prev.minimum_impot or 0.0))
                        else:
                            base_n1 = float(prev.irpp_brut or 0.0)
                        if base_n1 <= 0.0:
                            base_n1 = float(prev.impot_du_total or 0.0)
                    self._sp_ben_is.setValue(0.0)
                    self._sp_rev_irpp.setValue(0.0)
                    self._sp_ca_loc.setValue(0.0)
                    self._sp_ca_exp.setValue(0.0)
                    self._sp_enf_etud.setValue(0)
                    self._sp_enf_hand.setValue(0)
                    self._sp_parents.setValue(0)
                    self._sp_rev_sal.setValue(0.0)
                    self._sp_rev_fon.setValue(0.0)
                    self._sp_rev_pen.setValue(0.0)
                    self._sp_rev_cap.setValue(0.0)
                    self._sp_rev_aut.setValue(0.0)
                    self._sp_is_fonciers.setValue(0.0)
                    self._sp_is_financiers.setValue(0.0)
                    self._sp_is_dividendes.setValue(0.0)
                    self._chk_is_ff_inclus.setChecked(False)
                    self._chk_dispense_1ere.setChecked(False)
                    self._sp_impot_n1.setValue(round(base_n1, 3))
                    self._sp_credit_rep.setValue(float(prev.credit_a_reporter or 0.0) if prev else 0.0)
                    self._sp_rs_subies.setValue(0.0)
                    for (sp_mt, ed_dt, chk_p), (_le, sp_rs, _li, _ln, ed_ref, _ls) in zip(self._ac_widgets, self._ac_extra):
                        sp_mt.setValue(0.0)
                        ed_dt.setText("")
                        chk_p.setChecked(False)
                        sp_rs.setValue(0.0)
                        ed_ref.setText("")
                    self._txt_notes.setPlainText("")
            finally:
                session.close()
        finally:
            self._loading = False
            self._on_regime_changed()

    def _save_data(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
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
            rec.nb_enfants_etudiants = self._sp_enf_etud.value()
            rec.nb_enfants_handicapes = self._sp_enf_hand.value()
            rec.parents_charge = self._sp_parents.value()
            rec.frais_pro_auto = self._chk_frais_pro.isChecked()
            rec.autres_deductions = self._sp_autres_ded.value()
            rec.rev_salaires_brut = self._sp_rev_sal.value()
            rec.rev_fonciers_brut = self._sp_rev_fon.value()
            rec.rev_pensions_brut = self._sp_rev_pen.value()
            rec.rev_capitaux_mob = self._sp_rev_cap.value()
            rec.rev_autres_hors_act = self._sp_rev_aut.value()
            rec.is_produits_fonciers = self._sp_is_fonciers.value()
            rec.is_produits_financiers = self._sp_is_financiers.value()
            rec.is_dividendes_exoneres = self._sp_is_dividendes.value()
            rec.is_produits_inclus_benefice = self._chk_is_ff_inclus.isChecked()
            rec.revenu_imposable = float(res.get("revenu_imposable", 0.0))
            rec.irpp_brut = float(res.get("irpp_brut", 0.0))
            rec.dispense_1ere_annee = self._chk_dispense_1ere.isChecked()
            rec.impot_n_minus_1 = self._sp_impot_n1.value()
            rec.acompte_1 = self._ac_widgets[0][0].value()
            rec.acompte_1_rs = self._ac_extra[0][1].value()
            rec.acompte_1_date = self._ac_widgets[0][1].text().strip() or None
            rec.acompte_1_ref = self._ac_extra[0][4].text().strip() or None
            rec.acompte_1_paye = self._ac_widgets[0][2].isChecked()
            rec.acompte_2 = self._ac_widgets[1][0].value()
            rec.acompte_2_rs = self._ac_extra[1][1].value()
            rec.acompte_2_date = self._ac_widgets[1][1].text().strip() or None
            rec.acompte_2_ref = self._ac_extra[1][4].text().strip() or None
            rec.acompte_2_paye = self._ac_widgets[1][2].isChecked()
            rec.acompte_3 = self._ac_widgets[2][0].value()
            rec.acompte_3_rs = self._ac_extra[2][1].value()
            rec.acompte_3_date = self._ac_widgets[2][1].text().strip() or None
            rec.acompte_3_ref = self._ac_extra[2][4].text().strip() or None
            rec.acompte_3_paye = self._ac_widgets[2][2].isChecked()
            rec.rs_subies = self._sp_rs_subies.value()
            rec.credit_reporte = self._sp_credit_rep.value()
            rec.impot_du_total = float(res.get("impot_du_total", 0.0))
            rec.solde_a_payer = float(res.get("solde_a_payer", 0.0))
            rec.credit_a_reporter = float(res.get("credit_a_reporter", 0.0))
            rec.statut = self._combo_statut.currentText()
            rec.notes = self._txt_notes.toPlainText().strip() or None
            session.commit()
            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_clean()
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
            from openpyxl.styles import Font, PatternFill, Alignment
            res = self._recalc()
            ech = res["echeancier"]
            reg = self._combo_regime.currentData() or "IS"
            an = self._spin_annee.value()
            wb = openpyxl.Workbook()
            ws = wb.active
            if ws is None:
                return
            ws.title = f"{reg}_{an}"

            f_title = Font(bold=True, size=13, color="FFFFFF")
            fill_title = PatternFill("solid", fgColor="1E3A8A")
            f_hdr = Font(bold=True, size=10, color="FFFFFF")
            fill_hdr = PatternFill("solid", fgColor="2563EB")
            f_bold = Font(bold=True)
            num_fmt = "#,##0.000"

            ws.merge_cells("A1:H1")
            ws["A1"] = f"LIQUIDATION {reg} & ACOMPTES PROVISIONNELS — {self._soc_nom} ({an})"
            ws["A1"].font = f_title
            ws["A1"].fill = fill_title
            ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 26

            rows = [
                ("Société", self._soc_nom),
                ("Exercice", an),
                ("Régime", reg),
                ("Base imposable / Bénéfice", (res.get("produits_ff") or {}).get("assiette_is_nette", self._sp_ben_is.value()) if reg == "IS" else res.get("revenu_imposable", 0.0)),
            ]
            if reg == "IRPP" and isinstance(res.get("hors_activite"), dict) and res["hors_activite"]["total_hors_activite_net"] > 0:
                ha_x = res["hors_activite"]
                rows.append(("Revenus nets hors activité (IRPP)", ha_x["total_hors_activite_net"]))
            rows.extend([
                ("Impôt principal (IS retenu / IRPP)", res.get("is_retenu", 0.0) if reg == "IS" else res.get("irpp_brut", 0.0)),
                ("CSS calculée", res.get("css_montant", 0.0)),
                ("Impôt total dû (+ CSS)", res["impot_du_total"]),
                ("Base Acomptes (Impôt N-1 hors CSS)", self._sp_impot_n1.value()),
                ("Total Acomptes payés effectifs", ech["total_paye_effectif"]),
                ("RS Subies (retenues annuelles)", max(self._sp_rs_subies.value(), ech["total_rs_acomptes"])),
                ("Crédit d'impôt reporté N-1", self._sp_credit_rep.value()),
                ("Total imputations", res["total_imputations"]),
                ("Solde à payer (Régularisation)", res["solde_a_payer"]),
                ("Crédit à reporter sur N+1", res["credit_a_reporter"]),
            ])
            r_idx = 3
            for lbl, val in rows:
                ws.cell(r_idx, 1, lbl).font = f_bold if "total" in lbl.lower() or "solde" in lbl.lower() else Font()
                c_v = ws.cell(r_idx, 2, val)
                if isinstance(val, float):
                    c_v.number_format = num_fmt
                r_idx += 1

            r_idx += 1
            ac_hdrs = ["Acompte", "Échéance", "Brut (30%)", "RS période", "Imputé", "Net à payer", "Date paiement", "Quittance / Statut"]
            for ci, h in enumerate(ac_hdrs, start=1):
                cell = ws.cell(r_idx, ci, h)
                cell.font = f_hdr
                cell.fill = fill_hdr
            r_idx += 1
            for i, line in enumerate(ech["lignes"]):
                dt_s = self._ac_widgets[i][1].text().strip()
                ref_s = self._ac_extra[i][4].text().strip()
                vals_row = [
                    f"Acompte {line['numero']}", line["echeance_str"], line["brut"], line["rs_periode"],
                    line["impute"], line["net_a_payer"], dt_s, f"{ref_s} — {line['statut']}".strip(" —"),
                ]
                for ci, v in enumerate(vals_row, start=1):
                    c_x = ws.cell(r_idx, ci, v)
                    if isinstance(v, float):
                        c_x.number_format = num_fmt
                r_idx += 1

            widths = [36, 16, 15, 15, 15, 15, 15, 28]
            for idx_w, w in enumerate(widths, start=1):
                ws.column_dimensions[openpyxl.utils.get_column_letter(idx_w)].width = w
            wb.save(path)
            styled_info(self, "Export réussi", f"Fichier Excel généré :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))

    def _export_pdf(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Fiche IRPP/IS & Acomptes (PDF)",
            f"IRPP_IS_{self._soc_nom.replace(' ', '_')}_{self._spin_annee.value()}.pdf",
            "PDF (*.pdf)"
        )
        if not path:
            return
        try:
            from PySide6.QtPrintSupport import QPrinter
            from PySide6.QtGui import QTextDocument
            res = self._recalc()
            ech = res["echeancier"]
            reg = self._combo_regime.currentData() or "IS"
            an = self._spin_annee.value()
            ac_rows_html = ""
            for i, line in enumerate(ech["lignes"]):
                dt_s = self._ac_widgets[i][1].text().strip() or "—"
                ref_s = self._ac_extra[i][4].text().strip() or "—"
                ac_rows_html += (
                    f"<tr><td><b>Acompte {line['numero']}</b></td><td>{line['echeance_str']}</td>"
                    f"<td align='right'>{line['brut']:,.3f}</td><td align='right'>{line['rs_periode']:,.3f}</td>"
                    f"<td align='right'>{line['impute']:,.3f}</td><td align='right'><b>{line['net_a_payer']:,.3f}</b></td>"
                    f"<td>{dt_s}</td><td>{ref_s}</td><td>{line['statut']}</td></tr>"
                )
            html = f"""
            <html><body style='font-family:Segoe UI,Arial,sans-serif; font-size:9.5pt; color:#1E293B;'>
            <h2 style='color:#1E3A8A; border-bottom:2px solid #2563EB; padding-bottom:4px;'>
                🏛️ Liquidation {reg} &amp; Acomptes Provisionnels — {an}
            </h2>
            <p><b>Société :</b> {self._soc_nom} &nbsp;|&nbsp; <b>Régime :</b> {reg} &nbsp;|&nbsp;
               <b>Statut :</b> {self._combo_statut.currentText()}</p>
            <table border='1' cellspacing='0' cellpadding='5' width='100%' style='border-collapse:collapse;'>
                <tr style='background:#EFF6FF;'><th>Rubrique</th><th align='right'>Montant (DT)</th></tr>
                <tr><td>Impôt total dû (+ CSS)</td><td align='right'><b>{res['impot_du_total']:,.3f}</b></td></tr>
                <tr><td>Base des acomptes (Impôt N-1 hors CSS)</td><td align='right'>{self._sp_impot_n1.value():,.3f}</td></tr>
                <tr><td>Acomptes provisionnels payés effectifs</td><td align='right'>{ech['total_paye_effectif']:,.3f}</td></tr>
                <tr><td>Retenues à la source subies</td><td align='right'>{max(self._sp_rs_subies.value(), ech['total_rs_acomptes']):,.3f}</td></tr>
                <tr><td>Crédit d'impôt reporté N-1</td><td align='right'>{self._sp_credit_rep.value():,.3f}</td></tr>
                <tr style='background:#FEF2F2;'><td><b>Solde à payer (Régularisation)</b></td><td align='right'><b>{res['solde_a_payer']:,.3f}</b></td></tr>
                <tr style='background:#F0FDF4;'><td><b>Crédit à reporter sur {an + 1}</b></td><td align='right'><b>{res['credit_a_reporter']:,.3f}</b></td></tr>
            </table>
            <h3 style='color:#1E3A8A; margin-top:16px;'>📅 Échéancier des 3 Acomptes Provisionnels (Art. 51)</h3>
            <table border='1' cellspacing='0' cellpadding='4' width='100%' style='border-collapse:collapse; font-size:8.5pt;'>
                <tr style='background:#2563EB; color:white;'>
                    <th>Acompte</th><th>Échéance</th><th>Brut (30%)</th><th>RS période</th>
                    <th>Imputé</th><th>Net à payer</th><th>Date</th><th>Quittance</th><th>Statut</th>
                </tr>
                {ac_rows_html}
            </table>
            </body></html>
            """
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(path)
            doc = QTextDocument()
            doc.setHtml(html)
            doc.print_(printer)
            styled_info(self, "Export PDF réussi", f"Fichier PDF généré :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export PDF", str(e))
