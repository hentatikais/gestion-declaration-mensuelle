# -*- coding: utf-8 -*-
# paie_dialog_qt.py
"""
Saisie des données de la Paie Mensuelle & Synchronisation automatique vers :
  - Retenue à la source (Code 1 : Traitements, salaires, pensions)
  - TFP (Taxe de Formation Professionnelle : masse salariale soumise)
  - FOPROLOS (masse salariale soumise à 1%)
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout, QGroupBox, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QDoubleSpinBox, QSpinBox, QCheckBox, QLineEdit, QComboBox, QFrame
)
from PySide6.QtCore import Qt

from constants import MOIS_NOMS, detect_tfp_regime
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog
from msgbox_qt import styled_info, styled_warning, styled_critical, styled_question, _btn_style
from irpp_is_acomptes_dialog_qt import calculer_irpp_annuel

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Fonctions de calcul de paie & synchronisation DB (testables)
# ─────────────────────────────────────────────────────────────────────────────

def calculer_ligne_paie(
    salaire_brut: float,
    taux_cnss_pct: float = 9.68,
    taux_cnss_patronale_pct: float = 17.07,
    chef_famille: bool = False,
    nb_enfants: int = 0,
    auto_irpp: bool = True,
    rs_irpp_manuel: float = 0.0,
    css_taux_pct: float = 0.5,
    nb_enfants_etudiants: int = 0,
    nb_enfants_handicapes: int = 0,
    parents_charge: int = 0,
    autres_deductions_irpp: float = 0.0,
    bareme: Optional[list[tuple[float, float]]] = None,
) -> dict[str, float]:
    """Calcule CNSS salariale, CNSS patronale (+AT), imposable, IRPP/RS, CSS et Net."""
    brut = max(0.0, float(salaire_brut or 0.0))
    cnss = round(brut * (max(0.0, float(taux_cnss_pct or 0.0)) / 100.0), 3)
    cnss_pat = round(brut * (max(0.0, float(taux_cnss_patronale_pct or 0.0)) / 100.0), 3)
    imposable = max(0.0, round(brut - cnss, 3))

    if auto_irpp:
        ann = calculer_irpp_annuel(
            revenu_net_avant_deductions=imposable * 12.0,
            chef_famille=chef_famille,
            nb_enfants=nb_enfants,
            frais_pro_auto=True,
            autres_deductions=autres_deductions_irpp,
            css_taux_pct=css_taux_pct,
            bareme=bareme,
            nb_enfants_etudiants=nb_enfants_etudiants,
            nb_enfants_handicapes=nb_enfants_handicapes,
            parents_charge=parents_charge,
        )
        rs_irpp = round(ann["irpp_brut"] / 12.0, 3)
        css_m = round(ann["css_montant"] / 12.0, 3)
    else:
        rs_irpp = max(0.0, round(float(rs_irpp_manuel or 0.0), 3))
        css_m = round(imposable * (max(0.0, css_taux_pct) / 100.0), 3) if (imposable * 12.0) > 5_000.0 else 0.0

    net = max(0.0, round(brut - cnss - rs_irpp - css_m, 3))
    return {
        "retenue_cnss": cnss,
        "cnss_patronale": cnss_pat,
        "cout_total_employeur": round(brut + cnss_pat, 3),
        "salaire_imposable": imposable,
        "rs_irpp": rs_irpp,
        "css_salarie": css_m,
        "net_a_payer": net,
    }


def synchroniser_paie_vers_declaration(session, declaration_id: int) -> dict[str, float]:
    """Agrège toutes les lignes `PaieMensuelle` de la déclaration et met à jour :
      1. `RetenueSource` (code 1 : Traitements & salaires)
      2. `TFP` (base_imposition, taxe_due, reste_a_payer, nombre_beneficiaires)
      3. `FOPROLOS` (base_contribution, contribution_due)
    """
    from models import PaieMensuelle, DeclarationMensuelle, RetenueSource, TFP, FOPROLOS

    decl = session.get(DeclarationMensuelle, declaration_id)
    if decl is None:
        raise ValueError(f"Déclaration #{declaration_id} introuvable.")

    lignes = session.query(PaieMensuelle).filter_by(declaration_id=declaration_id).all()

    tot_brut = round(sum(float(l.salaire_brut or 0.0) for l in lignes), 3)
    tot_imposable = round(sum(float(l.salaire_imposable or 0.0) for l in lignes), 3)
    tot_rs = round(sum(float(l.rs_irpp or 0.0) + float(l.css_salarie or 0.0) for l in lignes), 3)
    base_tfp = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_tfp), 3)
    base_fopro = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_foprolos), 3)
    nb_salaries = len(lignes)

    # 1. Retenue à la source — Code 1 (Traitements, salaires, pensions et rentes viagères)
    rs_row = session.query(RetenueSource).filter_by(declaration_id=declaration_id, code=1).first()
    if rs_row is None:
        rs_row = RetenueSource(
            declaration_id=declaration_id,
            code=1,
            intitule="Traitements, salaires, pensions et rentes viagères",
        )
        session.add(rs_row)
    rs_row.assiette = tot_imposable
    rs_row.montant = tot_rs
    rs_row.taux = round(tot_rs / tot_imposable, 4) if tot_imposable > 0 else 0.0

    # 2. TFP
    tfp_row = session.query(TFP).filter_by(declaration_id=declaration_id).first()
    if tfp_row is None:
        soc = decl.societe
        taux_def, exo_def, _label = detect_tfp_regime(soc)
        tfp_row = TFP(
            declaration_id=declaration_id,
            taux=taux_def,
            societe_exoneree=exo_def,
            avance_formation=0.0,
        )
        session.add(tfp_row)
    tfp_row.base_imposition = base_tfp
    tfp_row.nombre_beneficiaires = nb_salaries
    if tfp_row.societe_exoneree:
        tfp_row.taxe_due = 0.0
        tfp_row.reste_a_payer = 0.0
    else:
        tfp_row.taxe_due = round(base_tfp * float(tfp_row.taux or 0.02), 3)
        tfp_row.reste_a_payer = max(0.0, round(tfp_row.taxe_due - float(tfp_row.avance_formation or 0.0), 3))

    # 3. FOPROLOS (1%)
    fopro_row = session.query(FOPROLOS).filter_by(declaration_id=declaration_id).first()
    if fopro_row is None:
        fopro_row = FOPROLOS(declaration_id=declaration_id, taux=0.01)
        session.add(fopro_row)
    fopro_row.base_contribution = base_fopro
    fopro_row.contribution_due = round(base_fopro * float(fopro_row.taux or 0.01), 3)

    session.flush()
    return {
        "nb_salaries": nb_salaries,
        "total_brut": tot_brut,
        "total_imposable": tot_imposable,
        "total_rs": tot_rs,
        "base_tfp": base_tfp,
        "tfp_a_payer": float(tfp_row.reste_a_payer or 0.0),
        "base_foprolos": base_fopro,
        "foprolos_du": float(fopro_row.contribution_due or 0.0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue d'édition d'une ligne de paie salarié
# ─────────────────────────────────────────────────────────────────────────────

class _PaieLigneDialog(QDialog):
    def __init__(self, parent, db_manager, societe_id: int, ligne: Any = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.ligne = ligne
        self.result_data: Optional[dict[str, Any]] = None
        self._syncing_brut = False
        self._bareme_irpp: Optional[list[tuple[float, float]]] = None
        self.setWindowTitle("👤 Fiche Paie Salarié" + (" (Modifier)" if ligne else " (Ajouter)"))
        self.setModal(True)
        self.setMinimumWidth(820)
        self._build_ui()
        if ligne:
            self._load()
        self._recalc()
        auto_fit_dialog(self)

    def _build_ui(self):
        from config_manager import get_paie_config
        from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
        import json as _json
        pcfg = get_paie_config()
        def_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
        base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
        raw_bar = pcfg.get("bareme_irpp")
        self._bareme_irpp = parse_bareme_irpp_json(_json.dumps(raw_bar)) if raw_bar else None
        at_val = 0.0

        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 11)
        grid.setColumnStretch(1, 10)

        # ── Colonne gauche (Haut) : Salarié ──
        grp_sal = QGroupBox("👤 Salarié (Société employeur)")
        fl_sal = QFormLayout(grp_sal)
        fl_sal.setSpacing(7)

        self._cb_tiers = QComboBox()
        self._cb_tiers.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cb_tiers.setMinimumContentsLength(22)
        self._cb_tiers.addItem("— Nouveau salarié (sera créé dans Tiers) —", userData=None)
        session = self.db_manager.get_session() if self.db_manager else None
        if session:
            try:
                from sqlalchemy import and_, or_
                from models import Societe, Tiers, TypeTiers, tiers_role_filter
                soc_obj = session.get(Societe, self.societe_id) if self.societe_id else None
                if soc_obj is not None and getattr(soc_obj, "taux_accident_travail", None) is not None:
                    at_val = float(soc_obj.taux_accident_travail or 0.0)
                salaries = session.query(Tiers).filter(
                    tiers_role_filter(TypeTiers.SALARIE),
                    or_(
                        Tiers.salarie_societe_id == self.societe_id,
                        and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self.societe_id),
                    ),
                ).order_by(Tiers.nom).all()
                for t in salaries:
                    dn = getattr(t, "date_naissance", None)
                    dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                    actif_flag = getattr(t, "salarie_actif", True)
                    tag_inactif = " [Sorti]" if actif_flag is False else ""
                    lbl_info = f"{t.cin or 'sans CIN'}" + (f" · né(e) {dn_str}" if dn_str else "")
                    brut_ref = float(getattr(t, "salaire_brut_mensuel", 0.0) or getattr(t, "salaire_base", 0.0) or 0.0)
                    self._cb_tiers.addItem(
                        f"{t.nom}{tag_inactif} ({lbl_info})",
                        userData={
                            "id": t.id,
                            "nom": t.nom or "",
                            "cin": t.cin or "",
                            "dn": dn,
                            "mat_cnss": getattr(t, "matricule_cnss", None) or "",
                            "chef": bool(getattr(t, "chef_famille", False)),
                            "nb_enf": int(getattr(t, "nb_enfants_charge", 0) or 0),
                            "nb_etud": int(getattr(t, "nb_enfants_etudiants", 0) or 0),
                            "nb_hand": int(getattr(t, "nb_enfants_handicapes", 0) or 0),
                            "nb_par": int(getattr(t, "parents_charge", 0) or 0),
                            "autres_ded": float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0),
                            "salaire_base": float(getattr(t, "salaire_base", 0.0) or 0.0),
                            "prime_transport": float(getattr(t, "prime_transport", 0.0) or 0.0),
                            "prime_presence": float(getattr(t, "prime_presence", 0.0) or 0.0),
                            "prime_rendement": float(getattr(t, "prime_rendement", 0.0) or 0.0),
                            "prime_anciennete": float(getattr(t, "prime_anciennete", 0.0) or 0.0),
                            "autres_primes": float(getattr(t, "autres_primes", 0.0) or 0.0),
                            "brut_ref": brut_ref,
                        },
                    )
            finally:
                session.close()
        self._cb_tiers.currentIndexChanged.connect(self._on_tiers_pick)
        fl_sal.addRow("Fichier Tiers :", self._cb_tiers)

        self._ed_nom = QLineEdit()
        self._ed_cin = QLineEdit()
        self._ed_cin.setPlaceholderText("8 chiffres (obligatoire)")
        self._ed_cin.setMaxLength(8)
        from PySide6.QtWidgets import QDateEdit
        from PySide6.QtCore import QDate
        self._ed_dn = QDateEdit()
        self._ed_dn.setDisplayFormat("dd/MM/yyyy")
        self._ed_dn.setCalendarPopup(True)
        self._ed_dn.setDate(QDate(1990, 1, 1))
        self._ed_cnss = QLineEdit()
        fl_sal.addRow("Nom & Prénom * :", self._ed_nom)
        row_id = QHBoxLayout(); row_id.setSpacing(6)
        row_id.addWidget(self._ed_cin, stretch=1)
        row_id.addWidget(QLabel("Né(e) :"))
        row_id.addWidget(self._ed_dn)
        fl_sal.addRow("CIN (PP) * :", row_id)
        fl_sal.addRow("N° CNSS :", self._ed_cnss)
        grid.addWidget(grp_sal, 0, 0)

        # ── Colonne gauche (Bas) : Rémunération (Salaire de base + Primes → Brut) ──
        grp_remun = QGroupBox("💰 Rémunération : Base + Primes → Brut")
        vl_remun = QVBoxLayout(grp_remun)
        vl_remun.setSpacing(6)

        def _mk_money(tip: str = "") -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(0.0, 999_999.999)
            sp.setDecimals(3)
            sp.setSuffix(" D")
            sp.setMinimumWidth(96)
            sp.setMaximumWidth(135)
            if tip:
                sp.setToolTip(tip)
            sp.valueChanged.connect(self._on_base_or_primes_changed)
            return sp

        g_rem = QGridLayout()
        g_rem.setHorizontalSpacing(6)
        g_rem.setVerticalSpacing(6)
        self._sp_base = _mk_money("Salaire de base mensuel (avant primes).")
        self._sp_prime_transport = _mk_money("Prime / indemnité de transport.")
        self._sp_prime_presence = _mk_money("Prime de présence / assiduité.")
        self._sp_prime_rendement = _mk_money("Prime de rendement / productivité.")
        self._sp_prime_anciennete = _mk_money("Prime d'ancienneté.")
        self._sp_autres_primes = _mk_money("Autres primes imposables / cotisables.")

        g_rem.addWidget(QLabel("Base :"), 0, 0); g_rem.addWidget(self._sp_base, 0, 1)
        g_rem.addWidget(QLabel("Transport :"), 0, 2); g_rem.addWidget(self._sp_prime_transport, 0, 3)
        g_rem.addWidget(QLabel("Présence :"), 1, 0); g_rem.addWidget(self._sp_prime_presence, 1, 1)
        g_rem.addWidget(QLabel("Rendement :"), 1, 2); g_rem.addWidget(self._sp_prime_rendement, 1, 3)
        g_rem.addWidget(QLabel("Ancienneté :"), 2, 0); g_rem.addWidget(self._sp_prime_anciennete, 2, 1)
        g_rem.addWidget(QLabel("Autres :"), 2, 2); g_rem.addWidget(self._sp_autres_primes, 2, 3)
        g_rem.setColumnStretch(1, 1); g_rem.setColumnStretch(3, 1)
        vl_remun.addLayout(g_rem)

        row_brut = QHBoxLayout(); row_brut.setSpacing(8)
        self._sp_brut = QDoubleSpinBox()
        self._sp_brut.setRange(0, 999_999.999); self._sp_brut.setDecimals(3); self._sp_brut.setSuffix(" D")
        self._sp_brut.setStyleSheet("font-weight:bold; color:#1E3A8A;")
        self._lbl_tot_primes = QLabel("Primes : 0.000 D")
        self._lbl_tot_primes.setStyleSheet("color:#475569; font-size:8.5pt;")
        row_brut.addWidget(QLabel("<b>Salaire Brut * :</b>"))
        row_brut.addWidget(self._sp_brut, stretch=1)
        row_brut.addWidget(self._lbl_tot_primes)
        vl_remun.addLayout(row_brut)
        grid.addWidget(grp_remun, 1, 0)

        # ── Colonne droite (Haut) : Situation familiale & Abattements IRPP ──
        grp_irpp = QGroupBox("📊 Situation familiale & Abattements IRPP")
        g_irpp = QGridLayout(grp_irpp)
        g_irpp.setHorizontalSpacing(6)
        g_irpp.setVerticalSpacing(6)

        self._chk_chef = QCheckBox("Chef de famille (300 D/an)")
        self._sp_enf = QSpinBox(); self._sp_enf.setRange(0, 10); self._sp_enf.setMaximumWidth(75)
        self._sp_enf_etud = QSpinBox(); self._sp_enf_etud.setRange(0, 10); self._sp_enf_etud.setMaximumWidth(75)
        self._sp_enf_hand = QSpinBox(); self._sp_enf_hand.setRange(0, 10); self._sp_enf_hand.setMaximumWidth(75)
        self._sp_parents = QSpinBox(); self._sp_parents.setRange(0, 2); self._sp_parents.setMaximumWidth(75)
        self._sp_autres_ded_irpp = QDoubleSpinBox()
        self._sp_autres_ded_irpp.setRange(0.0, 999_999.999); self._sp_autres_ded_irpp.setDecimals(3)
        self._sp_autres_ded_irpp.setSuffix(" D/an"); self._sp_autres_ded_irpp.setMaximumWidth(135)

        g_irpp.addWidget(self._chk_chef, 0, 0, 1, 4)
        g_irpp.addWidget(QLabel("Enfants :"), 1, 0); g_irpp.addWidget(self._sp_enf, 1, 1)
        g_irpp.addWidget(QLabel("Étudiants :"), 1, 2); g_irpp.addWidget(self._sp_enf_etud, 1, 3)
        g_irpp.addWidget(QLabel("Handicapés :"), 2, 0); g_irpp.addWidget(self._sp_enf_hand, 2, 1)
        g_irpp.addWidget(QLabel("Parents :"), 2, 2); g_irpp.addWidget(self._sp_parents, 2, 3)
        g_irpp.addWidget(QLabel("Autres déd. :"), 3, 0); g_irpp.addWidget(self._sp_autres_ded_irpp, 3, 1, 1, 3)
        grid.addWidget(grp_irpp, 0, 1)

        # ── Colonne droite (Bas) : Cotisations, IRPP & Net ──
        grp_calc = QGroupBox("🧾 Cotisations CNSS, IRPP & Net à payer")
        fl_calc = QFormLayout(grp_calc)
        fl_calc.setSpacing(6)

        self._sp_taux_cnss = QDoubleSpinBox()
        self._sp_taux_cnss.setRange(0, 30.0); self._sp_taux_cnss.setDecimals(2); self._sp_taux_cnss.setValue(def_sal); self._sp_taux_cnss.setSuffix(" %")
        self._sp_taux_cnss_pat = QDoubleSpinBox()
        self._sp_taux_cnss_pat.setRange(0, 40.0); self._sp_taux_cnss_pat.setDecimals(2); self._sp_taux_cnss_pat.setValue(round(base_pat + at_val, 2)); self._sp_taux_cnss_pat.setSuffix(" %")
        self._chk_auto_rs = QCheckBox("Calcul auto IRPP / RS (barème tunisien)")
        self._chk_auto_rs.setChecked(True)
        self._sp_rs = QDoubleSpinBox()
        self._sp_rs.setRange(0, 999_999.999); self._sp_rs.setDecimals(3); self._sp_rs.setSuffix(" D")
        self._sp_rs.setEnabled(False)

        self._lbl_cnss = QLabel("0.000 D")
        self._lbl_cnss_pat = QLabel("0.000 D")
        self._lbl_imp = QLabel("0.000 D")
        self._lbl_css = QLabel("0.000 D")
        self._lbl_net = QLabel("0.000 D")
        self._lbl_net.setStyleSheet("font-weight:bold; color:#059669; font-size:11pt;")

        self._chk_tfp = QCheckBox("Soumis TFP"); self._chk_tfp.setChecked(True)
        self._chk_fopro = QCheckBox("Soumis FOPROLOS"); self._chk_fopro.setChecked(True)

        r_cnss_s = QHBoxLayout(); r_cnss_s.addWidget(self._sp_taux_cnss); r_cnss_s.addWidget(self._lbl_cnss); r_cnss_s.addStretch()
        r_cnss_p = QHBoxLayout(); r_cnss_p.addWidget(self._sp_taux_cnss_pat); r_cnss_p.addWidget(self._lbl_cnss_pat); r_cnss_p.addStretch()
        r_tf = QHBoxLayout(); r_tf.addWidget(self._chk_tfp); r_tf.addWidget(self._chk_fopro); r_tf.addStretch()

        fl_calc.addRow("CNSS Salarié :", r_cnss_s)
        fl_calc.addRow("CNSS Pat. (+AT) :", r_cnss_p)
        fl_calc.addRow("Imposable :", self._lbl_imp)
        fl_calc.addRow(self._chk_auto_rs)
        fl_calc.addRow("RS / IRPP :", self._sp_rs)
        fl_calc.addRow("CSS (0.5 %) :", self._lbl_css)
        fl_calc.addRow("Net à payer :", self._lbl_net)
        fl_calc.addRow("Taxes :", r_tf)
        grid.addWidget(grp_calc, 1, 1)

        vl.addLayout(grid)

        for w in (
            self._sp_brut, self._sp_taux_cnss, self._sp_taux_cnss_pat,
            self._sp_enf, self._sp_enf_etud, self._sp_enf_hand, self._sp_parents,
            self._sp_autres_ded_irpp, self._sp_rs,
        ):
            w.valueChanged.connect(self._recalc)
        for c in (self._chk_chef, self._chk_auto_rs):
            c.toggled.connect(self._recalc)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("💾 Valider")
        b_ok.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_ok.clicked.connect(self._accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_ca.clicked.connect(self.reject)
        btns.addWidget(b_ok); btns.addWidget(b_ca)
        vl.addLayout(btns)

    def _on_base_or_primes_changed(self):
        if self._syncing_brut:
            return
        primes = round(
            self._sp_prime_transport.value()
            + self._sp_prime_presence.value()
            + self._sp_prime_rendement.value()
            + self._sp_prime_anciennete.value()
            + self._sp_autres_primes.value(),
            3,
        )
        brut = round(self._sp_base.value() + primes, 3)
        self._lbl_tot_primes.setText(f"Primes : {primes:,.3f} D")
        self._syncing_brut = True
        try:
            self._sp_brut.setValue(brut)
        finally:
            self._syncing_brut = False
        self._recalc()

    def _on_tiers_pick(self):
        data = self._cb_tiers.currentData()
        if not isinstance(data, dict):
            return
        self._ed_nom.setText(data.get("nom", ""))
        self._ed_cin.setText(data.get("cin", ""))
        dn = data.get("dn")
        if dn is not None and hasattr(dn, "year"):
            from PySide6.QtCore import QDate
            self._ed_dn.setDate(QDate(dn.year, dn.month, dn.day))
        if data.get("mat_cnss"):
            self._ed_cnss.setText(data["mat_cnss"])
        self._chk_chef.setChecked(bool(data.get("chef", False)))
        self._sp_enf.setValue(int(data.get("nb_enf", 0) or 0))
        self._sp_enf_etud.setValue(int(data.get("nb_etud", 0) or 0))
        self._sp_enf_hand.setValue(int(data.get("nb_hand", 0) or 0))
        self._sp_parents.setValue(int(data.get("nb_par", 0) or 0))
        self._sp_autres_ded_irpp.setValue(float(data.get("autres_ded", 0.0) or 0.0))
        if self._sp_brut.value() == 0.0:
            self._syncing_brut = True
            try:
                self._sp_base.setValue(float(data.get("salaire_base", 0.0) or 0.0))
                self._sp_prime_transport.setValue(float(data.get("prime_transport", 0.0) or 0.0))
                self._sp_prime_presence.setValue(float(data.get("prime_presence", 0.0) or 0.0))
                self._sp_prime_rendement.setValue(float(data.get("prime_rendement", 0.0) or 0.0))
                self._sp_prime_anciennete.setValue(float(data.get("prime_anciennete", 0.0) or 0.0))
                self._sp_autres_primes.setValue(float(data.get("autres_primes", 0.0) or 0.0))
            finally:
                self._syncing_brut = False
            self._on_base_or_primes_changed()

    def _load(self):
        l = self.ligne
        if l is None:
            return
        self._ed_nom.setText(l.salarie_nom or "")
        self._ed_cin.setText(l.cin or "")
        self._ed_cnss.setText(l.matricule_cnss or "")
        self._syncing_brut = True
        try:
            self._sp_base.setValue(float(getattr(l, "salaire_base", 0.0) or 0.0))
            self._sp_prime_transport.setValue(float(getattr(l, "prime_transport", 0.0) or 0.0))
            self._sp_prime_presence.setValue(float(getattr(l, "prime_presence", 0.0) or 0.0))
            self._sp_prime_rendement.setValue(float(getattr(l, "prime_rendement", 0.0) or 0.0))
            self._sp_prime_anciennete.setValue(float(getattr(l, "prime_anciennete", 0.0) or 0.0))
            self._sp_autres_primes.setValue(float(getattr(l, "autres_primes", 0.0) or 0.0))
            primes_l = round(
                self._sp_prime_transport.value() + self._sp_prime_presence.value()
                + self._sp_prime_rendement.value() + self._sp_prime_anciennete.value()
                + self._sp_autres_primes.value(), 3
            )
            self._lbl_tot_primes.setText(f"Primes : {primes_l:,.3f} D")
            self._sp_brut.setValue(float(l.salaire_brut or 0.0))
        finally:
            self._syncing_brut = False
        self._sp_taux_cnss.setValue(float(l.taux_cnss if l.taux_cnss is not None else 9.68))
        t_pat = getattr(l, "taux_cnss_patronale", None)
        self._sp_taux_cnss_pat.setValue(float(t_pat if t_pat is not None else 17.07))
        self._chk_chef.setChecked(bool(l.chef_famille))
        self._sp_enf.setValue(int(l.nb_enfants or 0))
        self._sp_enf_etud.setValue(int(getattr(l, "nb_enfants_etudiants", 0) or 0))
        self._sp_enf_hand.setValue(int(getattr(l, "nb_enfants_handicapes", 0) or 0))
        self._sp_parents.setValue(int(getattr(l, "parents_charge", 0) or 0))
        self._sp_autres_ded_irpp.setValue(float(getattr(l, "autres_deductions_irpp", 0.0) or 0.0))
        self._chk_auto_rs.setChecked(False)
        self._sp_rs.setValue(float(l.rs_irpp or 0.0))
        self._chk_tfp.setChecked(bool(l.soumis_tfp))
        self._chk_fopro.setChecked(bool(l.soumis_foprolos))

    def _recalc(self):
        auto = self._chk_auto_rs.isChecked()
        self._sp_rs.setEnabled(not auto)
        res = calculer_ligne_paie(
            salaire_brut=self._sp_brut.value(),
            taux_cnss_pct=self._sp_taux_cnss.value(),
            taux_cnss_patronale_pct=self._sp_taux_cnss_pat.value(),
            chef_famille=self._chk_chef.isChecked(),
            nb_enfants=self._sp_enf.value(),
            auto_irpp=auto,
            rs_irpp_manuel=self._sp_rs.value(),
            nb_enfants_etudiants=self._sp_enf_etud.value(),
            nb_enfants_handicapes=self._sp_enf_hand.value(),
            parents_charge=self._sp_parents.value(),
            autres_deductions_irpp=self._sp_autres_ded_irpp.value(),
            bareme=self._bareme_irpp,
        )
        if auto:
            self._sp_rs.blockSignals(True)
            self._sp_rs.setValue(res["rs_irpp"])
            self._sp_rs.blockSignals(False)
        self._lbl_cnss.setText(f"{res['retenue_cnss']:,.3f} D")
        self._lbl_cnss_pat.setText(f"{res['cnss_patronale']:,.3f} D")
        self._lbl_imp.setText(f"{res['salaire_imposable']:,.3f} D")
        self._lbl_css.setText(f"{res['css_salarie']:,.3f} D")
        self._lbl_net.setText(f"{res['net_a_payer']:,.3f} D")
        self._last_res = res

    def _accept(self):
        nom = self._ed_nom.text().strip()
        if not nom:
            styled_warning(self, "Attention", "Le nom du salarié est obligatoire.")
            return
        cin_raw = "".join(ch for ch in self._ed_cin.text() if ch.isdigit())
        if cin_raw and len(cin_raw) < 8:
            cin_raw = cin_raw.zfill(8)
            self._ed_cin.setText(cin_raw)
        qd = self._ed_dn.date()
        dn_val = date(qd.year(), qd.month(), qd.day()) if qd.isValid() else None
        tdata = self._cb_tiers.currentData()
        tid_val = tdata.get("id") if isinstance(tdata, dict) else (self.ligne.tiers_id if self.ligne else None)
        self.result_data = {
            "tiers_id": tid_val,
            "salarie_nom": nom,
            "cin": cin_raw or None,
            "date_naissance": dn_val,
            "matricule_cnss": self._ed_cnss.text().strip() or None,
            "salaire_base": round(self._sp_base.value(), 3),
            "prime_transport": round(self._sp_prime_transport.value(), 3),
            "prime_presence": round(self._sp_prime_presence.value(), 3),
            "prime_rendement": round(self._sp_prime_rendement.value(), 3),
            "prime_anciennete": round(self._sp_prime_anciennete.value(), 3),
            "autres_primes": round(self._sp_autres_primes.value(), 3),
            "salaire_brut": round(self._sp_brut.value(), 3),
            "taux_cnss": self._sp_taux_cnss.value(),
            "retenue_cnss": self._last_res["retenue_cnss"],
            "taux_cnss_patronale": self._sp_taux_cnss_pat.value(),
            "cnss_patronale": self._last_res["cnss_patronale"],
            "salaire_imposable": self._last_res["salaire_imposable"],
            "rs_irpp": self._last_res["rs_irpp"],
            "css_salarie": self._last_res["css_salarie"],
            "net_a_payer": self._last_res["net_a_payer"],
            "soumis_tfp": self._chk_tfp.isChecked(),
            "soumis_foprolos": self._chk_fopro.isChecked(),
            "chef_famille": self._chk_chef.isChecked(),
            "nb_enfants": self._sp_enf.value(),
            "nb_enfants_etudiants": self._sp_enf_etud.value(),
            "nb_enfants_handicapes": self._sp_enf_hand.value(),
            "parents_charge": self._sp_parents.value(),
            "autres_deductions_irpp": round(self._sp_autres_ded_irpp.value(), 3),
        }
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# Tableau façon Excel (édition directe, Entrée, Ctrl+V depuis Excel)
# ─────────────────────────────────────────────────────────────────────────────

def _parse_float_cell(text: str) -> float:
    """Parse une cellule numérique (virgule ou point, espaces insécables, suffixe D/DT)."""
    s = (text or "").strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "")
    s = s.replace("DT", "").replace("D", "").replace(",", ".")
    if not s or s in ("—", "-"):
        return 0.0
    try:
        return round(float(s), 3)
    except ValueError:
        return 0.0


def _parse_date_cell(text: str) -> Optional[date]:
    """Parse une date JJ/MM/AAAA ou AAAA-MM-JJ."""
    s = (text or "").strip()
    if not s or s in ("—", "-"):
        return None
    from datetime import datetime as _dt
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return _dt.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


class _ExcelPaieTable(QTableWidget):
    """QTableWidget avec comportement Excel : saisie directe, Entrée et Ctrl+V multi-lignes."""

    def __init__(self, rows: int, cols: int, on_paste: Optional[Callable[[], None]] = None, parent=None):
        super().__init__(rows, cols, parent)
        self._on_paste = on_paste

    def keyPressEvent(self, event):
        from PySide6.QtGui import QKeySequence
        if event.matches(QKeySequence.StandardKey.Paste) and self._on_paste is not None:
            self._on_paste()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            r = self.currentRow()
            c = self.currentColumn()
            if self.state() == QAbstractItemView.State.EditingState:
                super().keyPressEvent(event)
            if c + 1 < self.columnCount() - 2:
                self.setCurrentCell(r, c + 1)
            elif r + 1 < self.rowCount():
                self.setCurrentCell(r + 1, 0)
            event.accept()
            return
        super().keyPressEvent(event)


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue principal : Saisie Paie Mensuelle façon Excel (Journal de Paie)
# ─────────────────────────────────────────────────────────────────────────────

class PaieDialogQt(QDialog):
    """Fenêtre de saisie de la paie mensuelle façon Excel (reprise Journal de Paie),
    tous champs modifiables directement, liée aux Tiers Salariés (PP/CIN/DN), RS (code 1), TFP et FOPROLOS."""

    COLS = [
        "Salarié", "CIN", "Date naiss.", "Salaire Brut",
        "CNSS Sal.", "CNSS Pat.", "Imposable", "RS / IRPP",
        "CSS", "Net à payer", "TFP", "FOPRO"
    ]
    NUM_COLS = (3, 4, 5, 6, 7, 8, 9)

    def __init__(
        self,
        parent,
        db_manager,
        declaration_id: int,
        on_synced: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self.on_synced = on_synced
        self._societe_id: Optional[int] = None
        self._mois: int = 1
        self._annee: int = 2026
        self._taux_cnss_sal: float = 9.68
        self._taux_cnss_pat: float = 17.07
        self._bareme_irpp: Optional[list[tuple[float, float]]] = None
        self._row_ids: dict[int, Optional[int]] = {}
        self._row_sal_profile: dict[int, dict[str, Any]] = {}
        self._loading_grid: bool = False
        self._dirty: bool = False

        self.setWindowTitle("💼 Journal de Paie Mensuelle — Saisie façon Excel (RS · TFP · FOPROLOS)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(1020, 580)
        self.resize(1180, 660)
        self._build_ui()
        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "PaieDialogQt")
        self._load_data(auto_preload=True)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        self._lbl_header = QLabel("<b>Paie Mensuelle</b>")
        self._lbl_header.setWordWrap(True)
        self._lbl_header.setStyleSheet("font-size: 11pt;")
        vl.addWidget(self._lbl_header)

        # Barre d'actions — ligne 1 : saisie rapide Excel & outils
        bar = QHBoxLayout()
        bar.setSpacing(6)
        btn_add_row = QPushButton("➕ Nouvelle ligne")
        btn_add_row.setToolTip("Ajoute une ligne vierge directement modifiable dans le tableau (façon Excel)")
        btn_add_row.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_add_row.clicked.connect(self._add_blank_row)

        btn_load_sal = QPushButton("👥 Charger salariés")
        btn_load_sal.setToolTip("Charge automatiquement tous les Tiers Salariés de la société non encore présents dans la grille")
        btn_load_sal.setStyleSheet(_btn_style("#4F46E5", "#FFFFFF"))
        btn_load_sal.clicked.connect(lambda: self._load_salaries_tiers(silent=False))

        btn_paste = QPushButton("📋 Coller Excel (Ctrl+V)")
        btn_paste.setToolTip("Coller des lignes copiées depuis Excel / Journal de Paie (colonnes séparées par tabulation)")
        btn_paste.setStyleSheet(_btn_style("#0284C7", "#FFFFFF"))
        btn_paste.clicked.connect(self._paste_from_clipboard)

        btn_save_grid = QPushButton("💾 Enregistrer")
        btn_save_grid.setToolTip("Enregistre toutes les modifications de la grille en base de données")
        btn_save_grid.setStyleSheet(_btn_style("#059669", "#FFFFFF"))
        btn_save_grid.clicked.connect(lambda: self._save_grid(show_feedback=True))

        btn_form = QPushButton("✏️ Fiche détaillée")
        btn_form.setToolTip("Ouvrir la fiche détaillée pour la ligne sélectionnée (ou ajouter via formulaire)")
        btn_form.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_form.clicked.connect(self._open_form_for_current)

        btn_del = QPushButton("🗑️ Supprimer")
        btn_del.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        btn_del.clicked.connect(self._delete_ligne)

        btn_copy_prev = QPushButton("📋 Mois précédent")
        btn_copy_prev.setToolTip("Reprendre les salariés et montants du mois précédent")
        btn_copy_prev.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_copy_prev.clicked.connect(self._copy_previous_month)

        for b in (btn_add_row, btn_load_sal, btn_paste, btn_save_grid, btn_form, btn_del, btn_copy_prev):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        # Barre d'information saisie Journal de Paie
        opt_bar = QHBoxLayout()
        opt_bar.setSpacing(10)
        self._lbl_regles_paie = QLabel(
            "💡 CNSS salariale & patronale, IRPP et CSS calculés automatiquement selon les données du salarié "
            "et le barème IRPP (tous modifiables manuellement) · Entrée/Tab · Ctrl+V Excel"
        )
        self._lbl_regles_paie.setWordWrap(True)
        self._lbl_regles_paie.setStyleSheet("color:#475569; font-size:8.5pt; font-style:italic;")
        opt_bar.addWidget(self._lbl_regles_paie, stretch=1)
        vl.addLayout(opt_bar)

        # Tableau salariés 100 % éditable façon Excel
        self._table = _ExcelPaieTable(0, len(self.COLS), on_paste=self._paste_from_clipboard)
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.verticalHeader().setVisible(True)
        self._table.itemChanged.connect(self._on_cell_changed)
        apply_table_theme(self._table)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        col_widths = {1: 88, 2: 92, 3: 98, 4: 86, 5: 86, 6: 96, 7: 88, 8: 74, 9: 98, 10: 48, 11: 56}
        for i in range(1, len(self.COLS)):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(i, col_widths.get(i, 85))
        vl.addWidget(self._table, stretch=1)

        # Bandeau totaux
        tot_frame = QFrame()
        tot_frame.setStyleSheet(
            f"background:{COLORS.get('surface', '#F8FAFC')}; "
            f"border:1px solid {COLORS.get('border', '#CBD5E1')}; border-radius:8px; padding:8px;"
        )
        tl = QHBoxLayout(tot_frame)
        self._lbl_totals = QLabel("Totaux : —")
        self._lbl_totals.setWordWrap(True)
        self._lbl_totals.setStyleSheet("font-weight:bold; font-size:9.5pt; border:none;")
        tl.addWidget(self._lbl_totals)
        vl.addWidget(tot_frame)

        # Pied de fenêtre : Synchronisation vers RS, TFP & FOPROLOS
        foot = QHBoxLayout()
        btn_sync = QPushButton("🔗 Enregistrer && Synchroniser vers RS (Salaires), TFP && FOPROLOS")
        btn_sync.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sync.clicked.connect(self._sync_to_declaration)
        foot.addWidget(btn_sync)
        foot.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self._on_close)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _make_grid_item(self, col: int, value: Any) -> QTableWidgetItem:
        if col in (10, 11):
            it = QTableWidgetItem("")
            it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if bool(value) else Qt.CheckState.Unchecked)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            return it
        if col in self.NUM_COLS:
            txt = f"{float(value or 0.0):.3f}"
            it = QTableWidgetItem(txt)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return it
        it = QTableWidgetItem(str(value or ""))
        if col in (1, 2):
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return it

    def _populate_row(self, r: int, vals: list[Any], ligne_id: Optional[int] = None) -> None:
        self._row_ids[r] = ligne_id
        for c, v in enumerate(vals):
            self._table.setItem(r, c, self._make_grid_item(c, v))

    def _recalc_totals_bar(self) -> None:
        n = self._table.rowCount()
        tot_brut = tot_cnss = tot_pat = tot_imp = tot_rs = tot_css = tot_net = 0.0
        for r in range(n):
            def _val(col: int) -> float:
                it = self._table.item(r, col)
                return _parse_float_cell(it.text()) if it else 0.0
            tot_brut += _val(3)
            tot_cnss += _val(4)
            tot_pat += _val(5)
            tot_imp += _val(6)
            tot_rs += _val(7)
            tot_css += _val(8)
            tot_net += _val(9)
        self._lbl_totals.setText(
            f"Effectif : {n}  |  Brut : {tot_brut:,.3f} D  |  CNSS Sal. : {tot_cnss:,.3f} D  |  "
            f"CNSS Pat. : {tot_pat:,.3f} D  |  Coût Emp. : {tot_brut + tot_pat:,.3f} D  |  "
            f"RS+CSS : {tot_rs + tot_css:,.3f} D  |  Net : {tot_net:,.3f} D"
        )

    @staticmethod
    def _extract_sal_profile(t) -> dict[str, Any]:
        """Extrait les paramètres d'abattements IRPP d'une fiche Tiers Salarié."""
        if t is None:
            return {}
        return {
            "chef_famille": bool(getattr(t, "chef_famille", False)),
            "nb_enfants": int(getattr(t, "nb_enfants_charge", 0) or 0),
            "nb_enfants_etudiants": int(getattr(t, "nb_enfants_etudiants", 0) or 0),
            "nb_enfants_handicapes": int(getattr(t, "nb_enfants_handicapes", 0) or 0),
            "parents_charge": int(getattr(t, "parents_charge", 0) or 0),
            "autres_deductions": float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0),
        }

    def _calc_irpp_css_for_row(self, r: int, imposable_mensuel: float) -> tuple[float, float]:
        """Calcule l'IRPP mensuel et la CSS mensuelle selon le profil IRPP du salarié et le barème global."""
        if imposable_mensuel <= 0.0:
            return 0.0, 0.0
        prof = self._row_sal_profile.get(r, {})
        ann = calculer_irpp_annuel(
            revenu_net_avant_deductions=imposable_mensuel * 12.0,
            chef_famille=bool(prof.get("chef_famille", False)),
            nb_enfants=int(prof.get("nb_enfants", 0) or 0),
            frais_pro_auto=True,
            autres_deductions=float(prof.get("autres_deductions", 0.0) or 0.0),
            css_taux_pct=0.5,
            bareme=self._bareme_irpp,
            nb_enfants_etudiants=int(prof.get("nb_enfants_etudiants", 0) or 0),
            nb_enfants_handicapes=int(prof.get("nb_enfants_handicapes", 0) or 0),
            parents_charge=int(prof.get("parents_charge", 0) or 0),
        )
        return round(ann["irpp_brut"] / 12.0, 3), round(ann["css_montant"] / 12.0, 3)

    def _on_cell_changed(self, item: QTableWidgetItem) -> None:
        if self._loading_grid:
            return
        r, c = item.row(), item.column()
        self._dirty = True
        self._loading_grid = True
        try:
            if c == 1:
                digits = "".join(ch for ch in item.text() if ch.isdigit())
                if digits:
                    item.setText(digits.zfill(8) if len(digits) <= 8 else digits[:8])
            elif c == 2:
                dn = _parse_date_cell(item.text())
                if dn is not None:
                    item.setText(dn.strftime("%d/%m/%Y"))
            elif c in self.NUM_COLS:
                val = _parse_float_cell(item.text())
                item.setText(f"{val:.3f}")

                def _get_num(col_i: int) -> float:
                    it_x = self._table.item(r, col_i)
                    return _parse_float_cell(it_x.text()) if it_x else 0.0

                def _set_num(col_i: int, num_v: float) -> None:
                    it_x = self._table.item(r, col_i)
                    if it_x is not None:
                        it_x.setText(f"{round(num_v, 3):.3f}")

                if c == 3:
                    # Salaire Brut modifié -> calcul auto CNSS Salariale & Patronale + Imposable + IRPP & CSS + Net
                    cnss_s = round(val * (self._taux_cnss_sal / 100.0), 3)
                    cnss_p = round(val * (self._taux_cnss_pat / 100.0), 3)
                    imp = round(max(0.0, val - cnss_s), 3)
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                    net = round(max(0.0, imp - rs_auto - css_auto), 3)
                    _set_num(4, cnss_s)
                    _set_num(5, cnss_p)
                    _set_num(6, imp)
                    _set_num(7, rs_auto)
                    _set_num(8, css_auto)
                    _set_num(9, net)
                elif c == 4:
                    # CNSS Salariale modifiée manuellement (ex. part non assujettie) -> recalc Imposable, IRPP, CSS & Net
                    brut_cur = _get_num(3)
                    imp = round(max(0.0, brut_cur - val), 3)
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                    net = round(max(0.0, imp - rs_auto - css_auto), 3)
                    _set_num(6, imp)
                    _set_num(7, rs_auto)
                    _set_num(8, css_auto)
                    _set_num(9, net)
                elif c == 6:
                    # Salaire Imposable modifié manuellement -> recalc IRPP, CSS & Net
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, val)
                    net = round(max(0.0, val - rs_auto - css_auto), 3)
                    _set_num(7, rs_auto)
                    _set_num(8, css_auto)
                    _set_num(9, net)
                elif c in (7, 8):
                    # RS/IRPP ou CSS modifié manuellement -> conserve la valeur manuelle et recalc Net à payer
                    imp = _get_num(6)
                    net = round(max(0.0, imp - _get_num(7) - _get_num(8)), 3)
                    _set_num(9, net)
        finally:
            self._loading_grid = False
        self._recalc_totals_bar()

    def _add_blank_row(self) -> None:
        self._loading_grid = True
        try:
            r = self._table.rowCount()
            self._table.insertRow(r)
            self._populate_row(r, ["", "", "", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True], ligne_id=None)
        finally:
            self._loading_grid = False
        self._dirty = True
        self._table.setCurrentCell(r, 0)
        it_first = self._table.item(r, 0)
        if it_first is not None:
            self._table.editItem(it_first)
        self._recalc_totals_bar()

    def _paste_from_clipboard(self) -> None:
        """Colle des lignes tabulées depuis Excel / Journal de Paie à partir de la cellule active."""
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        raw = cb.text() if cb else ""
        if not raw.strip():
            return
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return
        start_r = self._table.currentRow()
        start_c = self._table.currentColumn()
        if start_r < 0:
            start_r = self._table.rowCount()
            start_c = 0
        if start_c < 0:
            start_c = 0

        self._loading_grid = True
        try:
            for offset_r, line in enumerate(lines):
                cells = line.split("\t")
                r = start_r + offset_r
                if r >= self._table.rowCount():
                    self._table.insertRow(r)
                    self._populate_row(r, ["", "", "", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True], ligne_id=None)
                for offset_c, val in enumerate(cells):
                    c = start_c + offset_c
                    if c >= len(self.COLS):
                        break
                    it = self._table.item(r, c)
                    if it is None:
                        it = self._make_grid_item(c, "")
                        self._table.setItem(r, c, it)
                    v_clean = val.strip()
                    if c in (10, 11):
                        checked = v_clean.lower() not in ("0", "non", "no", "false", "❌", "n")
                        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                    elif c in self.NUM_COLS:
                        it.setText(f"{_parse_float_cell(v_clean):.3f}")
                    elif c == 1:
                        digits = "".join(ch for ch in v_clean if ch.isdigit())
                        it.setText(digits.zfill(8) if digits and len(digits) <= 8 else v_clean)
                    elif c == 2:
                        dn = _parse_date_cell(v_clean)
                        it.setText(dn.strftime("%d/%m/%Y") if dn else v_clean)
                    else:
                        it.setText(v_clean)
        finally:
            self._loading_grid = False
        self._dirty = True
        self._recalc_totals_bar()

    def _save_grid(self, show_feedback: bool = False) -> bool:
        """Persiste toutes les lignes de la grille Excel en base (création/mise à jour PaieMensuelle + Tiers Salarié PP)."""
        if self._societe_id is None:
            return False
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return False
        try:
            from models import PaieMensuelle
            def _cell_txt(row_i: int, col_i: int) -> str:
                it_c = self._table.item(row_i, col_i)
                return it_c.text() if it_c is not None else ""

            saved_count = 0
            for r in range(self._table.rowCount()):
                nom = _cell_txt(r, 0).strip()
                if not nom:
                    continue
                cin_txt = _cell_txt(r, 1).strip()
                if cin_txt in ("—", "-"):
                    cin_txt = ""
                dn_txt = _cell_txt(r, 2).strip()
                dn_val = _parse_date_cell(dn_txt)
                brut = _parse_float_cell(_cell_txt(r, 3))
                cnss_sal = _parse_float_cell(_cell_txt(r, 4))
                cnss_pat = _parse_float_cell(_cell_txt(r, 5))
                imposable = _parse_float_cell(_cell_txt(r, 6))
                rs_irpp = _parse_float_cell(_cell_txt(r, 7))
                css_sal = _parse_float_cell(_cell_txt(r, 8))
                net_pay = _parse_float_cell(_cell_txt(r, 9))
                it_tfp = self._table.item(r, 10)
                it_fop = self._table.item(r, 11)
                soumis_tfp = (it_tfp.checkState() == Qt.CheckState.Checked) if it_tfp is not None else True
                soumis_fop = (it_fop.checkState() == Qt.CheckState.Checked) if it_fop is not None else True

                payload = {
                    "salarie_nom": nom,
                    "cin": cin_txt or None,
                    "date_naissance": dn_val,
                    "salaire_brut": brut,
                    "taux_cnss": self._taux_cnss_sal,
                    "retenue_cnss": cnss_sal,
                    "taux_cnss_patronale": self._taux_cnss_pat,
                    "cnss_patronale": cnss_pat,
                    "salaire_imposable": imposable,
                    "rs_irpp": rs_irpp,
                    "css_salarie": css_sal,
                    "net_a_payer": net_pay,
                    "soumis_tfp": soumis_tfp,
                    "soumis_foprolos": soumis_fop,
                }
                lid = self._row_ids.get(r)
                if lid is not None:
                    row = session.get(PaieMensuelle, lid)
                else:
                    row = None

                # Ne pas enregistrer une ligne pré-chargée restée entièrement à 0
                if row is None and brut == 0.0 and cnss_sal == 0.0 and cnss_pat == 0.0 and imposable == 0.0 and rs_irpp == 0.0 and net_pay == 0.0:
                    continue

                if row is None:
                    tid = self._ensure_salarie_tiers(session, payload)
                    payload["tiers_id"] = tid
                    row = PaieMensuelle(
                        declaration_id=self.declaration_id,
                        societe_id=self._societe_id,
                        mois=self._mois,
                        annee=self._annee,
                        **payload,
                    )
                    session.add(row)
                    session.flush()
                    rid_val: Any = getattr(row, "id", None)
                    self._row_ids[r] = int(rid_val) if rid_val is not None else None
                else:
                    payload["tiers_id"] = getattr(row, "tiers_id", None)
                    tid = self._ensure_salarie_tiers(session, payload)
                    payload["tiers_id"] = tid
                    for k, v in payload.items():
                        setattr(row, k, v)
                saved_count += 1
            session.commit()
            self._dirty = False
            if show_feedback:
                styled_info(self, "Journal de Paie enregistré", f"✅ {saved_count} ligne(s) enregistrée(s) avec succès.")
            return True
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur d'enregistrement", str(e))
            return False
        finally:
            session.close()

    def _open_form_for_current(self) -> None:
        if self._dirty:
            self._save_grid(show_feedback=False)
        r = self._table.currentRow()
        if r >= 0 and self._row_ids.get(r) is not None:
            self._edit_ligne()
        else:
            self._add_ligne()

    def _on_close(self) -> None:
        if self._dirty:
            self._save_grid(show_feedback=False)
        self.accept()

    def _load_data(self, auto_preload: bool = False):
        self._loading_grid = True
        self._row_ids.clear()
        self._row_sal_profile.clear()
        self._table.setRowCount(0)
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            self._loading_grid = False
            return
        try:
            from models import DeclarationMensuelle, PaieMensuelle, Tiers
            decl = session.get(DeclarationMensuelle, self.declaration_id)
            if not decl:
                return
            self._societe_id = decl.societe_id
            self._mois = decl.mois
            self._annee = decl.annee
            from config_manager import get_paie_config
            from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
            import json as _json
            pcfg = get_paie_config()
            soc = decl.societe
            self._taux_cnss_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
            base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
            raw_bar = pcfg.get("bareme_irpp")
            self._bareme_irpp = parse_bareme_irpp_json(_json.dumps(raw_bar)) if raw_bar else None
            t_at = getattr(soc, "taux_accident_travail", None) if soc else None
            at_val = float(t_at) if t_at is not None else 0.0
            self._taux_cnss_pat = round(base_pat + at_val, 4)
            soc_nom = soc.raison_sociale if soc else ""
            from utils_math import format_affiliation_cnss
            aff_cnss = format_affiliation_cnss(getattr(soc, "affiliation_cnss", None) or "") if soc else ""
            aff_txt = f" · Aff. CNSS : {aff_cnss}" if aff_cnss else ""
            mois_nom = MOIS_NOMS.get(decl.mois, str(decl.mois))
            pat_desc = (
                f"CNSS Pat. {base_pat:.2f} % + AT {at_val:.2f} % = {self._taux_cnss_pat:.2f} %"
                if at_val > 0 else f"CNSS Pat. {self._taux_cnss_pat:.2f} %"
            )
            self._lbl_header.setText(
                f"<b>💼 Journal de Paie — {soc_nom} · {mois_nom} {decl.annee}</b>  "
                f"<span style='color:#475569; font-size:9.5pt;'>"
                f"(CNSS Sal. {self._taux_cnss_sal:.2f} % · {pat_desc}{aff_txt})</span>"
            )

            lignes = session.query(PaieMensuelle).filter_by(
                declaration_id=self.declaration_id
            ).order_by(PaieMensuelle.salarie_nom).all()

            tiers_ids = [l.tiers_id for l in lignes if getattr(l, "tiers_id", None)]
            dn_map: dict[int, Any] = {}
            prof_map: dict[int, dict[str, Any]] = {}
            if tiers_ids:
                for t in session.query(Tiers).filter(Tiers.id.in_(tiers_ids)).all():
                    if getattr(t, "date_naissance", None):
                        dn_map[t.id] = t.date_naissance
                    prof_map[t.id] = self._extract_sal_profile(t)

            for l in lignes:
                r = self._table.rowCount()
                self._table.insertRow(r)
                tid_l = getattr(l, "tiers_id", None)
                dn = dn_map.get(tid_l) if tid_l else None
                if tid_l and tid_l in prof_map:
                    self._row_sal_profile[r] = dict(prof_map[tid_l])
                else:
                    self._row_sal_profile[r] = {
                        "chef_famille": bool(getattr(l, "chef_famille", False)),
                        "nb_enfants": int(getattr(l, "nb_enfants", 0) or 0),
                    }
                dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                pat_v = getattr(l, "cnss_patronale", None)
                pat_val = float(pat_v if pat_v is not None else round(float(l.salaire_brut or 0.0) * 0.1657, 3))
                vals = [
                    l.salarie_nom or "",
                    l.cin or "",
                    dn_str,
                    float(l.salaire_brut or 0.0),
                    float(l.retenue_cnss or 0.0),
                    pat_val,
                    float(l.salaire_imposable or 0.0),
                    float(l.rs_irpp or 0.0),
                    float(l.css_salarie or 0.0),
                    float(l.net_a_payer or 0.0),
                    bool(l.soumis_tfp),
                    bool(l.soumis_foprolos),
                ]
                self._populate_row(r, vals, ligne_id=l.id)

            self._dirty = False
            self._recalc_totals_bar()
            # À l'ouverture d'un mois vide, pré-charger automatiquement les Tiers Salariés de la société
            if auto_preload and not lignes:
                self._loading_grid = False
                self._load_salaries_tiers(silent=True)
                self._dirty = False
        finally:
            self._loading_grid = False
            session.close()

    def _load_salaries_tiers(self, silent: bool = False) -> int:
        """Charge automatiquement dans la grille tous les Tiers Salariés (PP) de la société
        non encore présents dans le tableau (nom, CIN, date de naissance pré-remplis)."""
        if self._societe_id is None:
            return 0
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return 0
        added = 0
        try:
            from sqlalchemy import and_, or_
            from models import Tiers, TypeTiers, tiers_role_filter
            salaries = session.query(Tiers).filter(
                tiers_role_filter(TypeTiers.SALARIE),
                or_(
                    Tiers.salarie_societe_id == self._societe_id,
                    and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self._societe_id),
                ),
            ).order_by(Tiers.nom).all()

            existing_cins: set[str] = set()
            existing_noms: set[str] = set()
            for r in range(self._table.rowCount()):
                c_it = self._table.item(r, 1)
                n_it = self._table.item(r, 0)
                if c_it:
                    d = "".join(ch for ch in c_it.text() if ch.isdigit())
                    if d:
                        existing_cins.add(d.zfill(8))
                if n_it and n_it.text().strip():
                    existing_noms.add(n_it.text().strip().lower())

            self._loading_grid = True
            try:
                for t in salaries:
                    # Exclure les salariés inactifs (sauf si date de sortie tombe dans ou après le mois de la déclaration)
                    actif_flag = getattr(t, "salarie_actif", True)
                    if actif_flag is False:
                        ds = getattr(t, "date_sortie", None)
                        if ds is None or not hasattr(ds, "year"):
                            continue
                        if (ds.year, ds.month) < (self._annee, self._mois):
                            continue
                    cin_raw = "".join(ch for ch in (t.cin or "") if ch.isdigit())
                    cin_norm = cin_raw.zfill(8) if cin_raw and len(cin_raw) <= 8 else (t.cin or "").strip()
                    nom_clean = (t.nom or "").strip()
                    if not nom_clean:
                        continue
                    if (cin_norm and cin_norm in existing_cins) or (nom_clean.lower() in existing_noms):
                        continue
                    dn = getattr(t, "date_naissance", None)
                    dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                    r = self._table.rowCount()
                    self._table.insertRow(r)
                    prof = self._extract_sal_profile(t)
                    self._row_sal_profile[r] = prof
                    brut_def = float(getattr(t, "salaire_brut_mensuel", 0.0) or getattr(t, "salaire_base", 0.0) or 0.0)
                    if brut_def > 0.0:
                        calc = calculer_ligne_paie(
                            salaire_brut=brut_def,
                            taux_cnss_pct=self._taux_cnss_sal,
                            taux_cnss_patronale_pct=self._taux_cnss_pat,
                            chef_famille=bool(prof.get("chef_famille", False)),
                            nb_enfants=int(prof.get("nb_enfants", 0) or 0),
                            auto_irpp=True,
                            nb_enfants_etudiants=int(prof.get("nb_enfants_etudiants", 0) or 0),
                            nb_enfants_handicapes=int(prof.get("nb_enfants_handicapes", 0) or 0),
                            parents_charge=int(prof.get("parents_charge", 0) or 0),
                            autres_deductions_irpp=float(prof.get("autres_deductions_irpp", 0.0) or 0.0),
                            bareme=self._bareme_irpp,
                        )
                        row_vals = [
                            nom_clean, cin_norm, dn_str, brut_def,
                            calc["retenue_cnss"], calc["cnss_patronale"], calc["salaire_imposable"],
                            calc["rs_irpp"], calc["css_salarie"], calc["net_a_payer"], True, True,
                        ]
                    else:
                        row_vals = [nom_clean, cin_norm, dn_str, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True]
                    self._populate_row(r, row_vals, ligne_id=None)
                    if cin_norm:
                        existing_cins.add(cin_norm)
                    existing_noms.add(nom_clean.lower())
                    added += 1
            finally:
                self._loading_grid = False

            self._recalc_totals_bar()
            if added > 0 and not silent:
                self._table.setCurrentCell(self._table.rowCount() - added, 3)  # focus sur Salaire Brut
                styled_info(
                    self, "Salariés chargés",
                    f"✅ {added} salarié(s) chargé(s) depuis le fichier Tiers.\n"
                    "Saisissez ou collez directement les montants du Journal de Paie puis cliquez sur 💾 Enregistrer."
                )
            elif added == 0 and not silent:
                styled_info(self, "Salariés", "Tous les salariés du fichier Tiers sont déjà présents dans la grille.")
            return added
        finally:
            session.close()

    def _ensure_salarie_tiers(self, session, data: dict) -> Optional[int]:
        """Lie ou crée automatiquement la fiche Tiers (Salarié) correspondante."""
        if data.get("tiers_id"):
            return data["tiers_id"]
        from sqlalchemy import or_
        from models import Tiers, TypeTiers, tiers_role_filter
        nom = (data.get("salarie_nom") or "").strip()
        cin_raw = (data.get("cin") or "").strip()
        cin_norm = cin_raw.zfill(8) if cin_raw.isdigit() and len(cin_raw) <= 8 else cin_raw
        dn_val = data.pop("date_naissance", None)

        existing = None
        if cin_norm:
            existing = session.query(Tiers).filter(
                Tiers.cin == cin_norm,
                or_(Tiers.societe_id == self._societe_id, Tiers.societe_id.is_(None)),
            ).first()
        if existing is None and nom:
            existing = session.query(Tiers).filter(
                tiers_role_filter(TypeTiers.SALARIE),
                Tiers.nom.ilike(nom),
                or_(Tiers.societe_id == self._societe_id, Tiers.societe_id.is_(None)),
            ).first()
        if existing is not None:
            # S'assurer que le salarié est bien PP avec CIN + date de naissance et rôle Salarié actif
            existing.type_personne = "PP"
            existing.is_salarie = True
            if getattr(existing, "salarie_societe_id", None) is None:
                existing.salarie_societe_id = self._societe_id
            if cin_norm and not existing.cin:
                existing.cin = cin_norm
            if dn_val and not getattr(existing, "date_naissance", None):
                existing.date_naissance = dn_val
            is_comm = (
                bool(getattr(existing, "is_client", False))
                or bool(getattr(existing, "is_fournisseur", False))
                or getattr(existing, "type_tiers", None) in (TypeTiers.CLIENT, TypeTiers.FOURNISSEUR)
            )
            if not is_comm:
                existing.identifiant_fiscal = None
            eid = getattr(existing, "id", None)
            return int(eid) if eid is not None else None

        new_t = Tiers(
            societe_id=self._societe_id,
            salarie_societe_id=self._societe_id,
            type_tiers=TypeTiers.SALARIE,
            is_salarie=True,
            type_personne="PP",
            nom=nom,
            cin=cin_norm or None,
            date_naissance=dn_val,
            identifiant_fiscal=None,
        )
        session.add(new_t)
        session.flush()
        nid: Any = getattr(new_t, "id", None)
        return int(nid) if nid is not None else None

    def _add_ligne(self):
        if self._societe_id is None:
            return
        dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            payload = dict(dlg.result_data)
            payload["tiers_id"] = self._ensure_salarie_tiers(session, payload)
            payload.pop("date_naissance", None)
            row = PaieMensuelle(
                declaration_id=self.declaration_id,
                societe_id=self._societe_id,
                mois=self._mois,
                annee=self._annee,
                **payload,
            )
            session.add(row)
            session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _edit_ligne(self):
        r = self._table.currentRow()
        lid = self._row_ids.get(r)
        if not lid or self._societe_id is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            ligne = session.get(PaieMensuelle, lid)
            if not ligne:
                return
            dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id, ligne=ligne)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
                return
            payload = dict(dlg.result_data)
            payload["tiers_id"] = self._ensure_salarie_tiers(session, payload)
            payload.pop("date_naissance", None)
            for k, v in payload.items():
                setattr(ligne, k, v)
            session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _delete_ligne(self):
        r = self._table.currentRow()
        if r < 0:
            return
        lid = self._row_ids.get(r)
        if not styled_question(self, "Confirmation", "Supprimer cette ligne de paie ?"):
            return
        if lid is None:
            self._table.removeRow(r)
            # Recalculer l'indexation de _row_ids après suppression d'une ligne non persistée
            new_ids: dict[int, Optional[int]] = {}
            for old_r, val in sorted(self._row_ids.items()):
                if old_r < r:
                    new_ids[old_r] = val
                elif old_r > r:
                    new_ids[old_r - 1] = val
            self._row_ids = new_ids
            self._recalc_totals_bar()
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            ligne = session.get(PaieMensuelle, lid)
            if ligne:
                session.delete(ligne)
                session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _copy_previous_month(self):
        if self._societe_id is None:
            return
        prev_m = 12 if self._mois == 1 else self._mois - 1
        prev_y = self._annee - 1 if self._mois == 1 else self._annee
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            prev_rows = session.query(PaieMensuelle).filter_by(
                societe_id=self._societe_id, mois=prev_m, annee=prev_y
            ).all()
            if not prev_rows:
                styled_info(self, "Information", f"Aucune paie enregistrée pour {prev_m:02d}/{prev_y}.")
                return
            for p in prev_rows:
                session.add(PaieMensuelle(
                    declaration_id=self.declaration_id,
                    societe_id=self._societe_id,
                    tiers_id=p.tiers_id,
                    mois=self._mois,
                    annee=self._annee,
                    salarie_nom=p.salarie_nom,
                    cin=p.cin,
                    matricule_cnss=p.matricule_cnss,
                    salaire_brut=p.salaire_brut,
                    taux_cnss=p.taux_cnss,
                    retenue_cnss=p.retenue_cnss,
                    taux_cnss_patronale=getattr(p, "taux_cnss_patronale", 16.57),
                    cnss_patronale=getattr(p, "cnss_patronale", 0.0),
                    salaire_imposable=p.salaire_imposable,
                    rs_irpp=p.rs_irpp,
                    css_salarie=p.css_salarie,
                    net_a_payer=p.net_a_payer,
                    soumis_tfp=p.soumis_tfp,
                    soumis_foprolos=p.soumis_foprolos,
                    chef_famille=p.chef_famille,
                    nb_enfants=p.nb_enfants,
                ))
            session.commit()
            self._load_data()
            styled_info(self, "Reprise effectuée", f"{len(prev_rows)} ligne(s) reprise(s) depuis {prev_m:02d}/{prev_y}.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _sync_to_declaration(self):
        if self._dirty:
            if not self._save_grid(show_feedback=False):
                return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            res = synchroniser_paie_vers_declaration(session, self.declaration_id)
            session.commit()
            if self.on_synced:
                self.on_synced()
            styled_info(
                self,
                "Synchronisation réussie ✅",
                f"Les données de paie ({res['nb_salaries']} salarié(s)) ont été reportées :\n\n"
                f"• RS Salaires (Code 1) : Assiette {res['total_imposable']:,.3f} D → Retenue {res['total_rs']:,.3f} D\n"
                f"• TFP : Masse {res['base_tfp']:,.3f} D → À payer {res['tfp_a_payer']:,.3f} D\n"
                f"• FOPROLOS : Masse {res['base_foprolos']:,.3f} D → Dû {res['foprolos_du']:,.3f} D",
            )
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur Synchronisation", str(e))
        finally:
            session.close()
