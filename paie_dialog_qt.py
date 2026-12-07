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

def calculer_brut_depuis_pointage(
    salaire_base_ref: float,
    primes_ref: float = 0.0,
    jours_travailles: float = 26.0,
    jours_feries: float = 0.0,
    jours_conges: float = 0.0,
    heures_sup: float = 0.0,
    base_jours: float = 26.0,
    regime_horaire: str = "48h",
) -> dict[str, float]:
    """Calcule le salaire brut mensuel à partir du pointage et du régime de travail (48 h ou 40 h).
    Proratise le salaire de base et les primes sur (Jrs Trav. + Jrs Fériés + Jrs Congés) / base_jours,
    et calcule les heures supplémentaires selon l'Art. 90 du Code du Travail tunisien :
      - Régime 48 h (208 h/mois)     : +75 %
      - Régime 40 h (173,333 h/mois) : +25 % jusqu'à 34,667 h/mois, puis +50 % au-delà."""
    from config_manager import calculer_heures_sup
    b_jrs = float(base_jours or 26.0)
    if b_jrs <= 0.0:
        b_jrs = 26.0
    total_jrs = max(0.0, float(jours_travailles or 0.0) + float(jours_feries or 0.0) + float(jours_conges or 0.0))
    ratio = total_jrs / b_jrs
    base_ref = max(0.0, float(salaire_base_ref or 0.0))
    pr_ref = max(0.0, float(primes_ref or 0.0))
    base_prorata = round(base_ref * ratio, 3)
    primes_prorata = round(pr_ref * ratio, 3)
    hs_res = calculer_heures_sup(base_ref, heures_sup, regime_horaire=regime_horaire)
    mt_hsup = hs_res["montant"]
    brut = round(base_prorata + primes_prorata + mt_hsup, 3)
    return {
        "ratio": round(ratio, 6),
        "salaire_base_prorata": base_prorata,
        "primes_prorata": primes_prorata,
        "montant_heures_sup": mt_hsup,
        "taux_horaire": hs_res["taux_horaire"],
        "h_25": hs_res["h_25"],
        "h_50": hs_res["h_50"],
        "h_75": hs_res["h_75"],
        "salaire_brut": brut,
    }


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
      1. `RetenueSource` (code 1 : Traitements & salaires — IRPP) + détail nominatif `RetenueDetail`
      2. `RetenueSource` (code 3 : CSS sur salaires) + détail nominatif `RetenueDetail`
      3. `TFP` (base_imposition, taxe_due, reste_a_payer, nombre_beneficiaires)
      4. `FOPROLOS` (base_contribution, contribution_due)
    """
    from models import (
        DeclarationMensuelle, FOPROLOS, PaieMensuelle, RetenueDetail, RetenueSource, TFP,
    )

    decl = session.get(DeclarationMensuelle, declaration_id)
    if decl is None:
        raise ValueError(f"Déclaration #{declaration_id} introuvable.")

    lignes = (
        session.query(PaieMensuelle)
        .filter_by(declaration_id=declaration_id)
        .order_by(PaieMensuelle.salarie_nom)
        .all()
    )

    tot_brut = round(sum(float(l.salaire_brut or 0.0) for l in lignes), 3)
    tot_imposable = round(sum(float(l.salaire_imposable or 0.0) for l in lignes), 3)
    tot_irpp = round(sum(float(l.rs_irpp or 0.0) for l in lignes), 3)
    tot_css = round(sum(float(l.css_salarie or 0.0) for l in lignes), 3)
    tot_rs = round(tot_irpp + tot_css, 3)
    base_tfp = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_tfp), 3)
    base_fopro = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_foprolos), 3)
    nb_salaries = len(lignes)

    # 1. Retenue à la source — Code 1 (Traitements, salaires, pensions et rentes viagères — IRPP)
    rs_row = session.query(RetenueSource).filter_by(declaration_id=declaration_id, code=1).first()
    if rs_row is None:
        rs_row = RetenueSource(
            declaration_id=declaration_id,
            code=1,
            intitule="Traitements, salaires, pensions et rentes viagères (Régime commun)",
        )
        session.add(rs_row)
    rs_row.assiette = tot_imposable
    rs_row.montant = tot_irpp
    rs_row.taux = round(tot_irpp / tot_imposable, 4) if tot_imposable > 0 else 0.0
    session.flush()

    # Détail nominatif IRPP par salarié (remplacement propre des détails générés par la paie)
    session.query(RetenueDetail).filter_by(retenue_id=rs_row.id).delete(synchronize_session=False)
    for l in lignes:
        imp_l = round(float(l.salaire_imposable or 0.0), 3)
        irpp_l = round(float(l.rs_irpp or 0.0), 3)
        if imp_l <= 0.0 and irpp_l <= 0.0:
            continue
        taux_l = round(irpp_l / imp_l, 4) if imp_l > 0 else 0.0
        session.add(RetenueDetail(
            retenue_id=rs_row.id,
            declaration_id=declaration_id,
            tiers_id=l.tiers_id,
            nom_beneficiaire=l.salarie_nom or "Salarié",
            cin_beneficiaire=l.cin or None,
            identifiant_fiscal_beneficiaire=l.matricule_cnss or l.cin or None,
            num_cert=f"PAIE-{decl.mois:02d}/{decl.annee}",
            code_retenue=1,
            intitule_retenue="Retenue IRPP Salaires",
            mois=decl.mois,
            base_retenue=imp_l,
            taux_retenue=taux_l,
            montant_retenue=irpp_l,
        ))

    # 2. Retenue CSS — Code 3 (Contribution Sociale de Solidarité sur salaires)
    css_row = session.query(RetenueSource).filter_by(declaration_id=declaration_id, code=3).first()
    if lignes or css_row is not None:
        if css_row is None:
            css_row = RetenueSource(
                declaration_id=declaration_id,
                code=3,
                intitule="Contribution Sociale de Solidarité (CSS) sur les salaires, pensions et rentes",
            )
            session.add(css_row)
        css_row.assiette = tot_imposable
        css_row.montant = tot_css
        css_row.taux = round(tot_css / tot_imposable, 4) if tot_imposable > 0 else 0.0
        session.flush()

        session.query(RetenueDetail).filter_by(retenue_id=css_row.id).delete(synchronize_session=False)
        for l in lignes:
            imp_l = round(float(l.salaire_imposable or 0.0), 3)
            css_l = round(float(l.css_salarie or 0.0), 3)
            if imp_l <= 0.0 and css_l <= 0.0:
                continue
            taux_c = round(css_l / imp_l, 4) if imp_l > 0 else 0.0
            session.add(RetenueDetail(
                retenue_id=css_row.id,
                declaration_id=declaration_id,
                tiers_id=l.tiers_id,
                nom_beneficiaire=l.salarie_nom or "Salarié",
                cin_beneficiaire=l.cin or None,
                identifiant_fiscal_beneficiaire=l.matricule_cnss or l.cin or None,
                num_cert=f"PAIE-CSS-{decl.mois:02d}/{decl.annee}",
                code_retenue=3,
                intitule_retenue="Retenue CSS Salaires",
                mois=decl.mois,
                base_retenue=imp_l,
                taux_retenue=taux_c,
                montant_retenue=css_l,
            ))

    # 3. TFP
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

    # 4. FOPROLOS (1%)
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
        "total_irpp": tot_irpp,
        "total_css": tot_css,
        "total_rs": tot_rs,
        "base_tfp": base_tfp,
        "tfp_a_payer": float(tfp_row.reste_a_payer or 0.0),
        "base_foprolos": base_fopro,
        "foprolos_du": float(fopro_row.contribution_due or 0.0),
    }


def verifier_reouverture_paie_autorisee(
    session, societe_id: int, annee: int, mois: int
) -> tuple[bool, list[int]]:
    """Vérifie qu'aucune paie ultérieure de la même année n'est encore clôturée.

    Une paie clôturée ne peut être rouverte que si toutes les paies suivantes (mois > mois)
    sont déjà ouvertes (non clôturées).
    """
    from models import PaieMensuelle

    rows = (
        session.query(PaieMensuelle.mois)
        .filter(
            PaieMensuelle.societe_id == societe_id,
            PaieMensuelle.annee == annee,
            PaieMensuelle.mois > mois,
            PaieMensuelle.est_cloturee == True,  # noqa: E712
        )
        .distinct()
        .order_by(PaieMensuelle.mois.desc())
        .all()
    )
    mois_bloques = [int(m) for (m,) in rows]
    return (len(mois_bloques) == 0, mois_bloques)


def recalculer_paies_suivantes(
    session,
    societe_id: int,
    annee: int,
    mois_depart: int,
    taux_css: Optional[float] = None,
    bareme_irpp: Optional[list[tuple[float, float]]] = None,
) -> dict[str, Any]:
    """Propage en cascade toute modification du mois `mois_depart` vers les mois suivants
    non clôturés de la même année (recalcul IRPP/CSS cumulatif annuel, Net à payer et
    synchronisation RS Code 1 / CSS Code 3 / TFP / FOPROLOS de chaque mois impacté).
    """
    import json as _json
    import config_manager
    from models import PaieMensuelle

    all_rows = (
        session.query(PaieMensuelle)
        .filter(
            PaieMensuelle.societe_id == societe_id,
            PaieMensuelle.annee == annee,
        )
        .order_by(PaieMensuelle.mois.asc(), PaieMensuelle.id.asc())
        .all()
    )
    if not all_rows:
        return {"mois_recalcules": [], "lignes_maj": 0}

    pcfg = config_manager.get_paie_config()
    css_pct = float(taux_css if taux_css is not None else pcfg.get("taux_css", 0.5))
    bar = bareme_irpp
    if bar is None:
        raw_bar = pcfg.get("bareme_irpp")
        if raw_bar:
            from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
            bar = parse_bareme_irpp_json(_json.dumps(raw_bar))

    by_month: dict[int, list[Any]] = {}
    for row in all_rows:
        by_month.setdefault(int(row.mois), []).append(row)

    cum_by_tid: dict[int, tuple[float, float, float]] = {}
    cum_by_nom: dict[str, tuple[float, float, float]] = {}

    def _add_cumul(row: Any) -> None:
        imp = float(row.salaire_imposable or 0.0)
        irpp = float(row.rs_irpp or 0.0)
        css = float(row.css_salarie or 0.0)
        if row.tiers_id:
            oi, or_, oc = cum_by_tid.get(int(row.tiers_id), (0.0, 0.0, 0.0))
            cum_by_tid[int(row.tiers_id)] = (oi + imp, or_ + irpp, oc + css)
        nk = (row.salarie_nom or "").strip().lower()
        if nk:
            oi, or_, oc = cum_by_nom.get(nk, (0.0, 0.0, 0.0))
            cum_by_nom[nk] = (oi + imp, or_ + irpp, oc + css)

    for m in sorted(by_month.keys()):
        if m <= mois_depart:
            for row in by_month[m]:
                _add_cumul(row)

    mois_recalcules: list[int] = []
    lignes_maj = 0
    for m in sorted(by_month.keys()):
        if m <= mois_depart:
            continue
        rows_m = by_month[m]
        if any(bool(getattr(r, "est_cloturee", False)) for r in rows_m):
            break

        restants = max(1, 13 - m)
        decl_ids: set[int] = set()
        for row in rows_m:
            imp_m = round(float(row.salaire_imposable or 0.0), 3)
            if imp_m > 0.0:
                nk = (row.salarie_nom or "").strip().lower()
                c_prev = (
                    cum_by_tid.get(int(row.tiers_id)) if row.tiers_id else None
                ) or cum_by_nom.get(nk) or (0.0, 0.0, 0.0)
                cum_imp_prev, cum_irpp_prev, cum_css_prev = c_prev
                rev_annuel = cum_imp_prev + imp_m * restants
                ann = calculer_irpp_annuel(
                    revenu_net_avant_deductions=rev_annuel,
                    chef_famille=bool(getattr(row, "chef_famille", False)),
                    nb_enfants=int(getattr(row, "nb_enfants", 0) or 0),
                    frais_pro_auto=True,
                    autres_deductions=float(getattr(row, "autres_deductions_irpp", 0.0) or 0.0),
                    css_taux_pct=css_pct,
                    bareme=bar,
                    nb_enfants_etudiants=int(getattr(row, "nb_enfants_etudiants", 0) or 0),
                    nb_enfants_handicapes=int(getattr(row, "nb_enfants_handicapes", 0) or 0),
                    parents_charge=int(getattr(row, "parents_charge", 0) or 0),
                )
                row.rs_irpp = round(max(0.0, (ann["irpp_brut"] - cum_irpp_prev) / restants), 3)
                row.css_salarie = round(max(0.0, (ann["css_montant"] - cum_css_prev) / restants), 3)
                row.net_a_payer = round(max(0.0, imp_m - row.rs_irpp - row.css_salarie), 3)
                lignes_maj += 1
            _add_cumul(row)
            if row.declaration_id:
                decl_ids.add(int(row.declaration_id))

        for did in decl_ids:
            synchroniser_paie_vers_declaration(session, did)
        mois_recalcules.append(m)

    session.flush()
    return {"mois_recalcules": mois_recalcules, "lignes_maj": lignes_maj}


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
        self._ref_base: float = 0.0
        self._ref_primes: dict[str, float] = {
            "transport": 0.0, "presence": 0.0, "rendement": 0.0, "anciennete": 0.0, "autres": 0.0,
        }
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
        def_css = float(pcfg.get("taux_css", 0.5))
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

        # ── Colonne gauche (Bas) : Pointage + Rémunération (Base + Primes → Brut) ──
        grp_remun = QGroupBox("💰 Pointage && Rémunération : Base + Primes → Brut")
        vl_remun = QVBoxLayout(grp_remun)
        vl_remun.setSpacing(6)

        # Ligne Pointage
        row_pt = QHBoxLayout(); row_pt.setSpacing(5)
        def _mk_pt(val: float, mx: float, dec: int = 1, tip: str = "") -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(0.0, mx); sp.setDecimals(dec); sp.setValue(val)
            sp.setMaximumWidth(64)
            if tip:
                sp.setToolTip(tip)
            return sp

        self._sp_jrs_trav = _mk_pt(26.0, 31.0, 1, "Jours travaillés")
        self._sp_jrs_fer = _mk_pt(0.0, 15.0, 1, "Jours fériés payés")
        self._sp_jrs_cong = _mk_pt(0.0, 31.0, 1, "Jours de congé payés")
        self._sp_hsup = _mk_pt(0.0, 200.0, 1, "Heures supplémentaires (selon régime 48h : +75%, ou 40h : +25%/+50%)")
        self._sp_base_jrs = _mk_pt(26.0, 31.0, 0, "Base mensuelle (26 jrs = 48h, 22 jrs = 40h)")
        self._sp_base_jrs.setMinimum(1.0)
        self._cb_ligne_regime = QComboBox()
        self._cb_ligne_regime.addItem("48h", "48h")
        self._cb_ligne_regime.addItem("40h", "40h")
        self._cb_ligne_regime.setMaximumWidth(58)
        def_reg = str((pcfg.get("calendrier_paie") or {}).get("regime_horaire", "48h"))
        idx_lr = self._cb_ligne_regime.findData(def_reg)
        if idx_lr >= 0:
            self._cb_ligne_regime.setCurrentIndex(idx_lr)
        btn_calc_pt = QPushButton("⏱️ Calc.")
        btn_calc_pt.setToolTip("Recalculer le salaire de base, les primes et le brut à partir du pointage et du régime")
        btn_calc_pt.setStyleSheet(_btn_style(COLORS.get("info", "#0284C7"), "#FFFFFF"))
        btn_calc_pt.clicked.connect(self._apply_pointage_to_remun)

        row_pt.addWidget(QLabel("Trav.:")); row_pt.addWidget(self._sp_jrs_trav)
        row_pt.addWidget(QLabel("Fér.:")); row_pt.addWidget(self._sp_jrs_fer)
        row_pt.addWidget(QLabel("Cong.:")); row_pt.addWidget(self._sp_jrs_cong)
        row_pt.addWidget(QLabel("H.Sup:")); row_pt.addWidget(self._sp_hsup)
        row_pt.addWidget(QLabel("/")); row_pt.addWidget(self._sp_base_jrs)
        row_pt.addWidget(self._cb_ligne_regime)
        row_pt.addWidget(btn_calc_pt)
        vl_remun.addLayout(row_pt)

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
        self._chk_rectif_manuel = QCheckBox("✏️ Rectifier manuellement CNSS / CSS / Net")
        self._chk_rectif_manuel.setToolTip(
            "Permet d'ajuster manuellement la retenue CNSS salariale, la CSS ou le Net à payer."
        )
        self._sp_rs = QDoubleSpinBox()
        self._sp_rs.setRange(0, 999_999.999); self._sp_rs.setDecimals(3); self._sp_rs.setSuffix(" D")
        self._sp_rs.setEnabled(False)

        self._sp_cnss_sal = QDoubleSpinBox()
        self._sp_cnss_sal.setRange(0, 999_999.999); self._sp_cnss_sal.setDecimals(3); self._sp_cnss_sal.setSuffix(" D")
        self._sp_cnss_sal.setEnabled(False)
        self._lbl_cnss_pat = QLabel("0.000 D")
        self._lbl_imp = QLabel("0.000 D")
        self._sp_taux_css = QDoubleSpinBox()
        self._sp_taux_css.setRange(0.0, 10.0); self._sp_taux_css.setDecimals(2); self._sp_taux_css.setValue(def_css); self._sp_taux_css.setSuffix(" %")
        self._sp_taux_css.setToolTip("Taux CSS (Contribution Sociale de Solidarité) — 0 % pour désactiver")
        self._sp_css = QDoubleSpinBox()
        self._sp_css.setRange(0, 999_999.999); self._sp_css.setDecimals(3); self._sp_css.setSuffix(" D")
        self._sp_css.setEnabled(False)
        self._sp_net = QDoubleSpinBox()
        self._sp_net.setRange(0, 999_999.999); self._sp_net.setDecimals(3); self._sp_net.setSuffix(" D")
        self._sp_net.setEnabled(False)
        self._sp_net.setStyleSheet("font-weight:bold; color:#059669; font-size:10.5pt;")

        self._chk_tfp = QCheckBox("Soumis TFP"); self._chk_tfp.setChecked(True)
        self._chk_fopro = QCheckBox("Soumis FOPROLOS"); self._chk_fopro.setChecked(True)

        r_cnss_s = QHBoxLayout(); r_cnss_s.addWidget(self._sp_taux_cnss); r_cnss_s.addWidget(self._sp_cnss_sal, stretch=1)
        r_cnss_p = QHBoxLayout(); r_cnss_p.addWidget(self._sp_taux_cnss_pat); r_cnss_p.addWidget(self._lbl_cnss_pat); r_cnss_p.addStretch()
        r_tf = QHBoxLayout(); r_tf.addWidget(self._chk_tfp); r_tf.addWidget(self._chk_fopro); r_tf.addStretch()

        fl_calc.addRow("CNSS Salarié :", r_cnss_s)
        fl_calc.addRow("CNSS Pat. (+AT) :", r_cnss_p)
        fl_calc.addRow("Imposable :", self._lbl_imp)
        fl_calc.addRow(self._chk_auto_rs)
        fl_calc.addRow(self._chk_rectif_manuel)
        r_css = QHBoxLayout(); r_css.addWidget(self._sp_taux_css); r_css.addWidget(self._sp_css, stretch=1)
        fl_calc.addRow("RS / IRPP :", self._sp_rs)
        fl_calc.addRow("CSS :", r_css)
        fl_calc.addRow("Net à payer :", self._sp_net)
        fl_calc.addRow("Taxes :", r_tf)
        grid.addWidget(grp_calc, 1, 1)

        vl.addLayout(grid)

        for w in (
            self._sp_brut, self._sp_taux_cnss, self._sp_taux_cnss_pat, self._sp_taux_css,
            self._sp_enf, self._sp_enf_etud, self._sp_enf_hand, self._sp_parents,
            self._sp_autres_ded_irpp, self._sp_rs, self._sp_cnss_sal, self._sp_css, self._sp_net,
        ):
            w.valueChanged.connect(self._recalc)
        for c in (self._chk_chef, self._chk_auto_rs, self._chk_rectif_manuel):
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

    def _apply_pointage_to_remun(self):
        base_ref = self._ref_base if self._ref_base > 0 else self._sp_base.value()
        pr_ref = sum(self._ref_primes.values())
        if pr_ref <= 0:
            pr_ref = (
                self._sp_prime_transport.value()
                + self._sp_prime_presence.value()
                + self._sp_prime_rendement.value()
                + self._sp_prime_anciennete.value()
                + self._sp_autres_primes.value()
            )
        pt = calculer_brut_depuis_pointage(
            salaire_base_ref=base_ref,
            primes_ref=pr_ref,
            jours_travailles=self._sp_jrs_trav.value(),
            jours_feries=self._sp_jrs_fer.value(),
            jours_conges=self._sp_jrs_cong.value(),
            heures_sup=self._sp_hsup.value(),
            base_jours=self._sp_base_jrs.value(),
            regime_horaire=str(self._cb_ligne_regime.currentData() or "48h"),
        )
        ratio = pt["ratio"]
        self._syncing_brut = True
        try:
            self._sp_base.setValue(pt["salaire_base_prorata"])
            if sum(self._ref_primes.values()) > 0:
                self._sp_prime_transport.setValue(round(self._ref_primes["transport"] * ratio, 3))
                self._sp_prime_presence.setValue(round(self._ref_primes["presence"] * ratio, 3))
                self._sp_prime_rendement.setValue(round(self._ref_primes["rendement"] * ratio, 3))
                self._sp_prime_anciennete.setValue(round(self._ref_primes["anciennete"] * ratio, 3))
                self._sp_autres_primes.setValue(round(self._ref_primes["autres"] * ratio + pt["montant_heures_sup"], 3))
            elif pt["montant_heures_sup"] > 0:
                self._sp_autres_primes.setValue(round(self._sp_autres_primes.value() + pt["montant_heures_sup"], 3))
            primes_now = round(
                self._sp_prime_transport.value() + self._sp_prime_presence.value()
                + self._sp_prime_rendement.value() + self._sp_prime_anciennete.value()
                + self._sp_autres_primes.value(), 3
            )
            self._lbl_tot_primes.setText(f"Primes : {primes_now:,.3f} D")
            self._sp_brut.setValue(pt["salaire_brut"])
        finally:
            self._syncing_brut = False
        self._recalc()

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
        self._ref_base = float(data.get("salaire_base", 0.0) or 0.0)
        self._ref_primes = {
            "transport": float(data.get("prime_transport", 0.0) or 0.0),
            "presence": float(data.get("prime_presence", 0.0) or 0.0),
            "rendement": float(data.get("prime_rendement", 0.0) or 0.0),
            "anciennete": float(data.get("prime_anciennete", 0.0) or 0.0),
            "autres": float(data.get("autres_primes", 0.0) or 0.0),
        }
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
        self._sp_base_jrs.setValue(float(getattr(l, "base_jours", None) or 26.0))
        _j_trav_raw = getattr(l, "jours_travailles", None)
        self._sp_jrs_trav.setValue(float(_j_trav_raw) if _j_trav_raw is not None else 26.0)
        self._sp_jrs_fer.setValue(float(getattr(l, "jours_feries", None) or 0.0))
        self._sp_jrs_cong.setValue(float(getattr(l, "jours_conges", None) or 0.0))
        self._sp_hsup.setValue(float(getattr(l, "heures_sup", None) or 0.0))
        self._ref_base = float(getattr(l, "salaire_base", 0.0) or 0.0)
        self._chk_auto_rs.setChecked(False)
        self._sp_rs.setValue(float(l.rs_irpp or 0.0))
        self._chk_rectif_manuel.setChecked(True)
        self._sp_cnss_sal.setValue(float(l.retenue_cnss or 0.0))
        self._sp_css.setValue(float(l.css_salarie or 0.0))
        self._sp_net.setValue(float(l.net_a_payer or 0.0))
        self._chk_tfp.setChecked(bool(l.soumis_tfp))
        self._chk_fopro.setChecked(bool(l.soumis_foprolos))

    def _recalc(self):
        auto = self._chk_auto_rs.isChecked()
        rectif = self._chk_rectif_manuel.isChecked()
        self._sp_rs.setEnabled(not auto or rectif)
        self._sp_cnss_sal.setEnabled(rectif)
        self._sp_css.setEnabled(rectif)
        self._sp_net.setEnabled(rectif)
        res = calculer_ligne_paie(
            salaire_brut=self._sp_brut.value(),
            taux_cnss_pct=self._sp_taux_cnss.value(),
            taux_cnss_patronale_pct=self._sp_taux_cnss_pat.value(),
            chef_famille=self._chk_chef.isChecked(),
            nb_enfants=self._sp_enf.value(),
            auto_irpp=auto,
            rs_irpp_manuel=self._sp_rs.value(),
            css_taux_pct=self._sp_taux_css.value(),
            nb_enfants_etudiants=self._sp_enf_etud.value(),
            nb_enfants_handicapes=self._sp_enf_hand.value(),
            parents_charge=self._sp_parents.value(),
            autres_deductions_irpp=self._sp_autres_ded_irpp.value(),
            bareme=self._bareme_irpp,
        )
        if rectif:
            cnss_s = round(self._sp_cnss_sal.value(), 3)
            imp = round(max(0.0, self._sp_brut.value() - cnss_s), 3)
            rs_v = round(self._sp_rs.value(), 3)
            css_v = round(self._sp_css.value(), 3)
            net_v = round(self._sp_net.value(), 3)
            res = dict(res)
            res["retenue_cnss"] = cnss_s
            res["salaire_imposable"] = imp
            res["rs_irpp"] = rs_v
            res["css_salarie"] = css_v
            res["net_a_payer"] = net_v
        else:
            for sp_x, key_x in (
                (self._sp_cnss_sal, "retenue_cnss"),
                (self._sp_css, "css_salarie"),
                (self._sp_net, "net_a_payer"),
            ):
                sp_x.blockSignals(True)
                sp_x.setValue(res[key_x])
                sp_x.blockSignals(False)
            if auto:
                self._sp_rs.blockSignals(True)
                self._sp_rs.setValue(res["rs_irpp"])
                self._sp_rs.blockSignals(False)
        self._lbl_cnss_pat.setText(f"{res['cnss_patronale']:,.3f} D")
        self._lbl_imp.setText(f"{res['salaire_imposable']:,.3f} D")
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
            "base_jours": round(self._sp_base_jrs.value(), 1),
            "jours_travailles": round(self._sp_jrs_trav.value(), 2),
            "jours_feries": round(self._sp_jrs_fer.value(), 2),
            "jours_conges": round(self._sp_jrs_cong.value(), 2),
            "heures_sup": round(self._sp_hsup.value(), 2),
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
        "Salarié", "CIN", "Date naiss.",
        "Jrs Trav.", "Jrs Fér.", "Jrs Cong.", "H. Sup",
        "Salaire Brut", "CNSS Sal.", "CNSS Pat.", "Imposable",
        "RS / IRPP", "CSS", "Net à payer", "TFP", "FOPRO"
    ]
    COL_NOM = 0
    COL_CIN = 1
    COL_DN = 2
    COL_JRS_TRAV = 3
    COL_JRS_FER = 4
    COL_JRS_CONG = 5
    COL_HSUP = 6
    COL_BRUT = 7
    COL_CNSS_SAL = 8
    COL_CNSS_PAT = 9
    COL_IMP = 10
    COL_RS = 11
    COL_CSS = 12
    COL_NET = 13
    COL_TFP = 14
    COL_FOPRO = 15

    POINTAGE_COLS = (3, 4, 5, 6)
    NUM_COLS = (7, 8, 9, 10, 11, 12, 13)
    CHK_COLS = (14, 15)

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
        self._taux_css: float = 0.5
        self._nb_mois_paie: float = 12.0
        self._regime_horaire: str = "48h"
        self._irpp_cumulatif: bool = False
        self._cal_info: dict[str, Any] = {
            "mode": "forfait_26", "jours_calendaires": 30, "jours_ouvrables": 26,
            "jours_feries_payes": 0, "base_jours": 26.0, "jours_travailles_defaut": 26.0, "liste_feries": [],
        }
        self._cumul_prev_by_tiers: dict[int, tuple[float, float, float]] = {}
        self._cumul_prev_by_nom: dict[str, tuple[float, float, float]] = {}
        self._bareme_irpp: Optional[list[tuple[float, float]]] = None
        self._row_ids: dict[int, Optional[int]] = {}
        self._row_sal_profile: dict[int, dict[str, Any]] = {}
        self._loading_grid: bool = False
        self._dirty: bool = False

        self.setWindowTitle("💼 Journal de Paie Mensuelle — Saisie façon Excel (RS · TFP · FOPROLOS)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(1120, 600)
        self.resize(1300, 680)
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

        self._est_cloturee: bool = False
        self._date_cloture: Any = None
        hdr_row = QHBoxLayout()
        self._lbl_header = QLabel("<b>Paie Mensuelle</b>")
        self._lbl_header.setWordWrap(True)
        self._lbl_header.setStyleSheet("font-size: 11pt;")
        hdr_row.addWidget(self._lbl_header, stretch=1)

        self._lbl_cloture_badge = QLabel("🟢 Paie ouverte")
        self._lbl_cloture_badge.setStyleSheet(
            "background:#ECFDF5; color:#047857; border:1px solid #6EE7B7; "
            "border-radius:12px; padding:4px 12px; font-weight:700; font-size:9pt;"
        )
        hdr_row.addWidget(self._lbl_cloture_badge, alignment=Qt.AlignmentFlag.AlignTop)
        vl.addLayout(hdr_row)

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

        btn_import_xl = QPushButton("📥 Importer Excel")
        btn_import_xl.setToolTip("Importer une liste de salariés ou un journal de paie Excel (format PolyPaye)")
        btn_import_xl.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
        btn_import_xl.clicked.connect(self._import_paie_excel_dialog)

        btn_mois_supp = QPushButton("🎁 Mois supp. (13e/14e)")
        btn_mois_supp.setToolTip("Calculer et générer un mois de paie supplémentaire (13e mois, 14e mois, prime annuelle)")
        btn_mois_supp.setStyleSheet(_btn_style("#9333EA", "#FFFFFF"))
        btn_mois_supp.clicked.connect(self._open_mois_supplementaire_dialog)

        for b in (btn_add_row, btn_load_sal, btn_mois_supp, btn_paste, btn_import_xl, btn_save_grid, btn_form, btn_del, btn_copy_prev):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(b)
        self._edit_buttons = [
            btn_add_row, btn_load_sal, btn_mois_supp, btn_paste,
            btn_import_xl, btn_save_grid, btn_del, btn_copy_prev,
        ]
        self._btn_form = btn_form
        bar.addStretch()
        vl.addLayout(bar)

        # Barre d'information & Base jours de pointage + Régime horaire
        opt_bar = QHBoxLayout()
        opt_bar.setSpacing(8)
        opt_bar.addWidget(QLabel("⏱️ Régime :"))
        self._cb_regime_horaire = QComboBox()
        self._cb_regime_horaire.addItem("48 h (208h · +75%)", "48h")
        self._cb_regime_horaire.addItem("40 h (173,3h · +25%/+50%)", "40h")
        self._cb_regime_horaire.setFixedWidth(165)
        self._cb_regime_horaire.setToolTip(
            "Régime légal de travail (Art. 90 Code du Travail) :\n"
            "• 48 h/sem (208 h/mois) : Heures sup majorées à +75 %\n"
            "• 40 h/sem (173,33 h/mois) : +25 % jusqu'à 34,67 h/mois puis +50 % au-delà"
        )
        self._cb_regime_horaire.currentIndexChanged.connect(self._on_regime_changed)
        opt_bar.addWidget(self._cb_regime_horaire)

        opt_bar.addWidget(QLabel("Base :"))
        self._cb_base_jrs = QComboBox()
        self._cb_base_jrs.addItem("26 jrs (48h)", 26.0)
        self._cb_base_jrs.addItem("22 jrs (40h)", 22.0)
        self._cb_base_jrs.addItem("30 jrs (Cal.)", 30.0)
        self._cb_base_jrs.setFixedWidth(120)
        opt_bar.addWidget(self._cb_base_jrs)

        btn_apply_cal = QPushButton("📅 Appliquer calendrier")
        btn_apply_cal.setToolTip(
            "Applique les jours travaillés et jours fériés du calendrier configuré (Paie & CNSS) aux lignes du mois"
        )
        btn_apply_cal.setStyleSheet(_btn_style("#0369A1", "#FFFFFF"))
        btn_apply_cal.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_apply_cal.clicked.connect(self._apply_calendar_to_grid)
        self._edit_buttons.append(btn_apply_cal)
        opt_bar.addWidget(btn_apply_cal)

        self._chk_irpp_cumul = QCheckBox("📊 IRPP cumulatif annuel")
        self._chk_irpp_cumul.setToolTip(
            "Régularisation cumulative annuelle : projette le cumul imposable réel depuis janvier "
            "et lisse l'IRPP/CSS sur les mois restants jusqu'à décembre."
        )
        self._chk_irpp_cumul.toggled.connect(self._on_irpp_cumul_toggled)
        opt_bar.addWidget(self._chk_irpp_cumul)

        self._lbl_regles_paie = QLabel(
            "💡 Saisissez le pointage (Jrs Trav. / Fér. / Cong. / H.Sup) pour calculer automatiquement la paie, "
            "ou rectifiez directement n'importe quel montant (Brut, CNSS, IRPP, CSS, Net)."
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
        col_widths = {
            1: 82, 2: 86,
            3: 60, 4: 54, 5: 60, 6: 54,
            7: 92, 8: 82, 9: 82, 10: 90, 11: 82, 12: 68, 13: 92,
            14: 44, 15: 50,
        }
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

        # Pied de fenêtre : Synchronisation, Clôture & Impressions PDF
        foot = QHBoxLayout()
        foot.setSpacing(6)
        btn_sync = QPushButton("🔗 Enregistrer && Sync RS/CSS/TFP/FOPRO")
        btn_sync.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sync.clicked.connect(self._sync_to_declaration)
        self._edit_buttons.append(btn_sync)
        foot.addWidget(btn_sync)

        self._btn_cloturer = QPushButton("🔒 Clôturer la paie")
        self._btn_cloturer.setToolTip(
            "Clôture définitivement la paie du mois (synchronisation + verrouillage en lecture seule)"
        )
        self._btn_cloturer.setStyleSheet(_btn_style("#B91C1C", "#FFFFFF"))
        self._btn_cloturer.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cloturer.clicked.connect(self._toggle_cloture_paie)
        foot.addWidget(self._btn_cloturer)

        btn_pdf_journal = QPushButton("🖨️ Journal de paie (PDF)")
        btn_pdf_journal.setStyleSheet(_btn_style("#0369A1", "#FFFFFF"))
        btn_pdf_journal.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pdf_journal.clicked.connect(self._print_journal_paie)
        foot.addWidget(btn_pdf_journal)

        btn_pdf_fiche = QPushButton("📄 Fiche de paie")
        btn_pdf_fiche.setToolTip("Imprimer / exporter en PDF le bulletin de paie du salarié sélectionné")
        btn_pdf_fiche.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_pdf_fiche.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pdf_fiche.clicked.connect(self._print_fiche_paie_courante)
        foot.addWidget(btn_pdf_fiche)

        btn_pdf_all = QPushButton("📚 Toutes les fiches")
        btn_pdf_all.setToolTip("Exporter en un seul PDF tous les bulletins de paie du mois (1 page par salarié)")
        btn_pdf_all.setStyleSheet(_btn_style("#4338CA", "#FFFFFF"))
        btn_pdf_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pdf_all.clicked.connect(self._print_toutes_fiches_paie)
        foot.addWidget(btn_pdf_all)

        foot.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self._on_close)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _make_grid_item(self, col: int, value: Any) -> QTableWidgetItem:
        if col in self.CHK_COLS:
            it = QTableWidgetItem("")
            it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if bool(value) else Qt.CheckState.Unchecked)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            return it
        if col in self.POINTAGE_COLS:
            txt = f"{float(value or 0.0):.1f}"
            it = QTableWidgetItem(txt)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            return it
        if col in self.NUM_COLS:
            txt = f"{float(value or 0.0):.3f}"
            it = QTableWidgetItem(txt)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return it
        it = QTableWidgetItem(str(value or ""))
        if col in (self.COL_CIN, self.COL_DN):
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
            tot_brut += _val(self.COL_BRUT)
            tot_cnss += _val(self.COL_CNSS_SAL)
            tot_pat += _val(self.COL_CNSS_PAT)
            tot_imp += _val(self.COL_IMP)
            tot_rs += _val(self.COL_RS)
            tot_css += _val(self.COL_CSS)
            tot_net += _val(self.COL_NET)
        self._lbl_totals.setText(
            f"Effectif : {n}  |  Brut : {tot_brut:,.3f} D  |  CNSS Sal. : {tot_cnss:,.3f} D  |  "
            f"CNSS Pat. : {tot_pat:,.3f} D  |  Coût Emp. : {tot_brut + tot_pat:,.3f} D  |  "
            f"RS+CSS : {tot_rs + tot_css:,.3f} D  |  Net : {tot_net:,.3f} D"
        )

    @staticmethod
    def _extract_sal_profile(t) -> dict[str, Any]:
        """Extrait les paramètres IRPP et rémunération de référence d'une fiche Tiers Salarié."""
        if t is None:
            return {}
        return {
            "tiers_id": getattr(t, "id", None),
            "chef_famille": bool(getattr(t, "chef_famille", False)),
            "nb_enfants": int(getattr(t, "nb_enfants_charge", 0) or 0),
            "nb_enfants_etudiants": int(getattr(t, "nb_enfants_etudiants", 0) or 0),
            "nb_enfants_handicapes": int(getattr(t, "nb_enfants_handicapes", 0) or 0),
            "parents_charge": int(getattr(t, "parents_charge", 0) or 0),
            "autres_deductions": float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0),
            "salaire_base_ref": float(getattr(t, "salaire_base", 0.0) or 0.0),
            "primes_ref": float(getattr(t, "total_primes", 0.0) or 0.0),
        }

    def _on_regime_changed(self) -> None:
        self._regime_horaire = str(self._cb_regime_horaire.currentData() or "48h")
        if self._loading_grid:
            return
        # Synchroniser la base jours par défaut si forfait 26/22
        if self._regime_horaire == "40h" and self._cb_base_jrs.currentData() == 26.0:
            idx22 = self._cb_base_jrs.findData(22.0)
            if idx22 >= 0:
                self._cb_base_jrs.setCurrentIndex(idx22)
        elif self._regime_horaire == "48h" and self._cb_base_jrs.currentData() == 22.0:
            idx26 = self._cb_base_jrs.findData(26.0)
            if idx26 >= 0:
                self._cb_base_jrs.setCurrentIndex(idx26)
        # Recalculer les lignes ayant des heures supplémentaires
        for r in range(self._table.rowCount()):
            it_h = self._table.item(r, self.COL_HSUP)
            if it_h is not None and _parse_float_cell(it_h.text()) > 0.0:
                self._on_cell_changed(it_h)

    def _on_irpp_cumul_toggled(self, checked: bool) -> None:
        self._irpp_cumulatif = checked
        if self._loading_grid or self._table.rowCount() == 0:
            return
        self._loading_grid = True
        try:
            for r in range(self._table.rowCount()):
                it_imp = self._table.item(r, self.COL_IMP)
                if it_imp is None:
                    continue
                imp_v = _parse_float_cell(it_imp.text())
                if imp_v <= 0.0:
                    continue
                rs_v, css_v = self._calc_irpp_css_for_row(r, imp_v)
                net_v = round(max(0.0, imp_v - rs_v - css_v), 3)
                for col_i, num_v in ((self.COL_RS, rs_v), (self.COL_CSS, css_v), (self.COL_NET, net_v)):
                    it_x = self._table.item(r, col_i)
                    if it_x is not None:
                        it_x.setText(f"{num_v:.3f}")
        finally:
            self._loading_grid = False
        self._dirty = True
        self._recalc_totals_bar()

    def _calc_irpp_css_for_row(self, r: int, imposable_mensuel: float) -> tuple[float, float]:
        """Calcule l'IRPP mensuel et la CSS mensuelle selon le profil IRPP du salarié,
        en mode mensuel indépendant ou en mode cumulatif annuel (PolyPaye)."""
        if imposable_mensuel <= 0.0:
            return 0.0, 0.0
        prof = self._row_sal_profile.get(r, {})
        use_cumul = bool(getattr(self, "_irpp_cumulatif", False)) and self._mois > 1
        if use_cumul:
            tid = prof.get("tiers_id")
            it_nom = self._table.item(r, self.COL_NOM)
            nom_k = (it_nom.text().strip().lower() if it_nom else "")
            cum_by_tid = self._cumul_prev_by_tiers.get(int(tid)) if tid is not None else None
            cum_imp_prev, cum_irpp_prev, cum_css_prev = (
                cum_by_tid
                or self._cumul_prev_by_nom.get(nom_k)
                or (0.0, 0.0, 0.0)
            )
            restants = max(1, 13 - self._mois)
            rev_annuel = cum_imp_prev + imposable_mensuel * restants
            ann = calculer_irpp_annuel(
                revenu_net_avant_deductions=rev_annuel,
                chef_famille=bool(prof.get("chef_famille", False)),
                nb_enfants=int(prof.get("nb_enfants", 0) or 0),
                frais_pro_auto=True,
                autres_deductions=float(prof.get("autres_deductions", 0.0) or 0.0),
                css_taux_pct=self._taux_css,
                bareme=self._bareme_irpp,
                nb_enfants_etudiants=int(prof.get("nb_enfants_etudiants", 0) or 0),
                nb_enfants_handicapes=int(prof.get("nb_enfants_handicapes", 0) or 0),
                parents_charge=int(prof.get("parents_charge", 0) or 0),
            )
            rs_m = round(max(0.0, (ann["irpp_brut"] - cum_irpp_prev) / restants), 3)
            css_m = round(max(0.0, (ann["css_montant"] - cum_css_prev) / restants), 3)
            return rs_m, css_m

        ann = calculer_irpp_annuel(
            revenu_net_avant_deductions=imposable_mensuel * 12.0,
            chef_famille=bool(prof.get("chef_famille", False)),
            nb_enfants=int(prof.get("nb_enfants", 0) or 0),
            frais_pro_auto=True,
            autres_deductions=float(prof.get("autres_deductions", 0.0) or 0.0),
            css_taux_pct=self._taux_css,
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
            def _get_num(col_i: int) -> float:
                it_x = self._table.item(r, col_i)
                return _parse_float_cell(it_x.text()) if it_x else 0.0

            def _set_num(col_i: int, num_v: float) -> None:
                it_x = self._table.item(r, col_i)
                if it_x is not None:
                    it_x.setText(f"{round(num_v, 3):.3f}")

            def _cascade_from_brut(brut_v: float) -> None:
                cnss_s = round(brut_v * (self._taux_cnss_sal / 100.0), 3)
                cnss_p = round(brut_v * (self._taux_cnss_pat / 100.0), 3)
                imp = round(max(0.0, brut_v - cnss_s), 3)
                rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                net = round(max(0.0, imp - rs_auto - css_auto), 3)
                _set_num(self.COL_CNSS_SAL, cnss_s)
                _set_num(self.COL_CNSS_PAT, cnss_p)
                _set_num(self.COL_IMP, imp)
                _set_num(self.COL_RS, rs_auto)
                _set_num(self.COL_CSS, css_auto)
                _set_num(self.COL_NET, net)

            if c == self.COL_CIN:
                digits = "".join(ch for ch in item.text() if ch.isdigit())
                if digits:
                    item.setText(digits.zfill(8) if len(digits) <= 8 else digits[:8])
            elif c == self.COL_DN:
                dn = _parse_date_cell(item.text())
                if dn is not None:
                    item.setText(dn.strftime("%d/%m/%Y"))
            elif c in self.POINTAGE_COLS:
                val = max(0.0, _parse_float_cell(item.text()))
                item.setText(f"{val:.1f}")
                prof = self._row_sal_profile.get(r, {})
                base_ref = float(prof.get("salaire_base_ref", 0.0) or 0.0)
                primes_ref = float(prof.get("primes_ref", 0.0) or 0.0)
                if base_ref > 0.0 or primes_ref > 0.0:
                    base_jrs = float(self._cb_base_jrs.currentData() or 26.0)
                    pt = calculer_brut_depuis_pointage(
                        salaire_base_ref=base_ref,
                        primes_ref=primes_ref,
                        jours_travailles=_get_num(self.COL_JRS_TRAV),
                        jours_feries=_get_num(self.COL_JRS_FER),
                        jours_conges=_get_num(self.COL_JRS_CONG),
                        heures_sup=_get_num(self.COL_HSUP),
                        base_jours=base_jrs,
                        regime_horaire=self._regime_horaire,
                    )
                    _set_num(self.COL_BRUT, pt["salaire_brut"])
                    _cascade_from_brut(pt["salaire_brut"])
            elif c in self.NUM_COLS:
                val = _parse_float_cell(item.text())
                item.setText(f"{val:.3f}")
                if c == self.COL_BRUT:
                    # Salaire Brut modifié -> calcul auto CNSS Sal. & Pat. + Imposable + IRPP & CSS + Net
                    _cascade_from_brut(val)
                elif c == self.COL_CNSS_SAL:
                    # CNSS Salariale rectifiée manuellement -> recalc Imposable, IRPP, CSS & Net
                    brut_cur = _get_num(self.COL_BRUT)
                    imp = round(max(0.0, brut_cur - val), 3)
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                    net = round(max(0.0, imp - rs_auto - css_auto), 3)
                    _set_num(self.COL_IMP, imp)
                    _set_num(self.COL_RS, rs_auto)
                    _set_num(self.COL_CSS, css_auto)
                    _set_num(self.COL_NET, net)
                elif c == self.COL_IMP:
                    # Salaire Imposable rectifié manuellement -> recalc IRPP, CSS & Net
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, val)
                    net = round(max(0.0, val - rs_auto - css_auto), 3)
                    _set_num(self.COL_RS, rs_auto)
                    _set_num(self.COL_CSS, css_auto)
                    _set_num(self.COL_NET, net)
                elif c in (self.COL_RS, self.COL_CSS):
                    # RS/IRPP ou CSS rectifié manuellement -> conserve la valeur manuelle et recalc Net à payer
                    imp = _get_num(self.COL_IMP)
                    net = round(max(0.0, imp - _get_num(self.COL_RS) - _get_num(self.COL_CSS)), 3)
                    _set_num(self.COL_NET, net)
        finally:
            self._loading_grid = False
        self._recalc_totals_bar()

    def _add_blank_row(self) -> None:
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est clôturée et ne peut plus être modifiée.")
            return
        self._loading_grid = True
        try:
            r = self._table.rowCount()
            self._table.insertRow(r)
            base_jrs = float(self._cb_base_jrs.currentData() or 26.0)
            self._populate_row(
                r,
                ["", "", "", base_jrs, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True],
                ligne_id=None,
            )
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
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est clôturée et ne peut plus être modifiée.")
            return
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
                    base_jrs = float(self._cb_base_jrs.currentData() or 26.0)
                    self._populate_row(
                        r,
                        ["", "", "", base_jrs, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True],
                        ligne_id=None,
                    )
                for offset_c, val in enumerate(cells):
                    c = start_c + offset_c
                    if c >= len(self.COLS):
                        break
                    it = self._table.item(r, c)
                    if it is None:
                        it = self._make_grid_item(c, "")
                        self._table.setItem(r, c, it)
                    v_clean = val.strip()
                    if c in self.CHK_COLS:
                        checked = v_clean.lower() not in ("0", "non", "no", "false", "❌", "n")
                        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                    elif c in self.POINTAGE_COLS:
                        it.setText(f"{_parse_float_cell(v_clean):.1f}")
                    elif c in self.NUM_COLS:
                        it.setText(f"{_parse_float_cell(v_clean):.3f}")
                    elif c == self.COL_CIN:
                        digits = "".join(ch for ch in v_clean if ch.isdigit())
                        it.setText(digits.zfill(8) if digits and len(digits) <= 8 else v_clean)
                    elif c == self.COL_DN:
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
        if self._est_cloturee:
            if show_feedback:
                styled_warning(self, "Paie clôturée", "Cette paie est clôturée et verrouillée en lecture seule.")
            return False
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
            base_jrs_cur = float(self._cb_base_jrs.currentData() or 26.0)
            for r in range(self._table.rowCount()):
                nom = _cell_txt(r, self.COL_NOM).strip()
                if not nom:
                    continue
                cin_txt = _cell_txt(r, self.COL_CIN).strip()
                if cin_txt in ("—", "-"):
                    cin_txt = ""
                dn_txt = _cell_txt(r, self.COL_DN).strip()
                dn_val = _parse_date_cell(dn_txt)
                jrs_trav = _parse_float_cell(_cell_txt(r, self.COL_JRS_TRAV))
                jrs_fer = _parse_float_cell(_cell_txt(r, self.COL_JRS_FER))
                jrs_cong = _parse_float_cell(_cell_txt(r, self.COL_JRS_CONG))
                h_sup = _parse_float_cell(_cell_txt(r, self.COL_HSUP))
                brut = _parse_float_cell(_cell_txt(r, self.COL_BRUT))
                cnss_sal = _parse_float_cell(_cell_txt(r, self.COL_CNSS_SAL))
                cnss_pat = _parse_float_cell(_cell_txt(r, self.COL_CNSS_PAT))
                imposable = _parse_float_cell(_cell_txt(r, self.COL_IMP))
                rs_irpp = _parse_float_cell(_cell_txt(r, self.COL_RS))
                css_sal = _parse_float_cell(_cell_txt(r, self.COL_CSS))
                net_pay = _parse_float_cell(_cell_txt(r, self.COL_NET))
                it_tfp = self._table.item(r, self.COL_TFP)
                it_fop = self._table.item(r, self.COL_FOPRO)
                soumis_tfp = (it_tfp.checkState() == Qt.CheckState.Checked) if it_tfp is not None else True
                soumis_fop = (it_fop.checkState() == Qt.CheckState.Checked) if it_fop is not None else True

                payload = {
                    "salarie_nom": nom,
                    "cin": cin_txt or None,
                    "date_naissance": dn_val,
                    "base_jours": base_jrs_cur,
                    "jours_travailles": jrs_trav,
                    "jours_feries": jrs_fer,
                    "jours_conges": jrs_cong,
                    "heures_sup": h_sup,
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
            prop = recalculer_paies_suivantes(
                session, self._societe_id, self._annee, self._mois,
                taux_css=self._taux_css, bareme_irpp=self._bareme_irpp,
            )
            session.commit()
            self._dirty = False
            if show_feedback:
                m_list = prop.get("mois_recalcules") or []
                extra_p = ""
                if m_list:
                    noms_m = ", ".join(MOIS_NOMS.get(m, str(m)) for m in m_list)
                    extra_p = f"\n🔄 Cumuls IRPP/CSS et déclarations recalculés automatiquement sur : {noms_m}."
                styled_info(
                    self,
                    "Journal de Paie enregistré",
                    f"✅ {saved_count} ligne(s) enregistrée(s) avec succès.{extra_p}",
                )
            return True
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur d'enregistrement", str(e))
            return False
        finally:
            session.close()

    def _open_form_for_current(self) -> None:
        if self._est_cloturee:
            styled_info(
                self, "Paie clôturée",
                "Cette paie est clôturée (lecture seule).\n"
                "Utilisez « 📄 Fiche de paie » pour consulter/imprimer le bulletin du salarié sélectionné.",
            )
            return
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
            from config_manager import get_paie_config, calculer_calendrier_mois
            from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
            import json as _json
            pcfg = get_paie_config()
            soc = decl.societe
            self._taux_cnss_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
            base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
            self._taux_css = float(pcfg.get("taux_css", 0.5))
            self._nb_mois_paie = float(pcfg.get("nb_mois_paie", 12.0))
            self._irpp_cumulatif = bool(pcfg.get("irpp_cumulatif", False))
            self._cal_info = calculer_calendrier_mois(decl.annee, decl.mois, pcfg.get("calendrier_paie"))
            self._regime_horaire = str(self._cal_info.get("regime_horaire", "48h"))
            if hasattr(self, "_cb_regime_horaire"):
                self._cb_regime_horaire.blockSignals(True)
                idx_r = self._cb_regime_horaire.findData(self._regime_horaire)
                if idx_r >= 0:
                    self._cb_regime_horaire.setCurrentIndex(idx_r)
                self._cb_regime_horaire.blockSignals(False)

            # Mettre à jour la base jours selon le calendrier configuré
            base_cal = float(self._cal_info.get("base_jours", 26.0))
            idx_b = self._cb_base_jrs.findData(base_cal)
            if idx_b < 0:
                self._cb_base_jrs.addItem(f"{int(base_cal)} jrs (Cal. réel)", base_cal)
                idx_b = self._cb_base_jrs.count() - 1
            self._cb_base_jrs.setCurrentIndex(idx_b)

            if hasattr(self, "_chk_irpp_cumul"):
                self._chk_irpp_cumul.blockSignals(True)
                self._chk_irpp_cumul.setChecked(self._irpp_cumulatif)
                self._chk_irpp_cumul.blockSignals(False)

            # Pré-charger les cumuls annuels (mois 1 .. mois-1) pour le calcul IRPP cumulatif
            self._cumul_prev_by_tiers = {}
            self._cumul_prev_by_nom = {}
            if decl.mois > 1:
                prev_paies = session.query(PaieMensuelle).filter(
                    PaieMensuelle.societe_id == decl.societe_id,
                    PaieMensuelle.annee == decl.annee,
                    PaieMensuelle.mois < decl.mois,
                ).all()
                for pp in prev_paies:
                    p_imp = float(pp.salaire_imposable or 0.0)
                    p_irpp = float(pp.rs_irpp or 0.0)
                    p_css = float(pp.css_salarie or 0.0)
                    if pp.tiers_id:
                        oi, or_, oc = self._cumul_prev_by_tiers.get(pp.tiers_id, (0.0, 0.0, 0.0))
                        self._cumul_prev_by_tiers[pp.tiers_id] = (oi + p_imp, or_ + p_irpp, oc + p_css)
                    nk = (pp.salarie_nom or "").strip().lower()
                    if nk:
                        oi, or_, oc = self._cumul_prev_by_nom.get(nk, (0.0, 0.0, 0.0))
                        self._cumul_prev_by_nom[nk] = (oi + p_imp, or_ + p_irpp, oc + p_css)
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
            feries_lst = self._cal_info.get("liste_feries") or []
            feries_txt = (
                f" · {self._cal_info['jours_feries_payes']} férié(s) ("
                + ", ".join(f"{f['date']} {f['libelle']}" for f in feries_lst[:2])
                + ("…" if len(feries_lst) > 2 else "")
                + ")"
            ) if feries_lst else " · 0 férié"
            cal_desc = (
                f"📅 {self._cal_info['jours_calendaires']} cal. · "
                f"{self._cal_info['jours_ouvrables']} ouvrables{feries_txt}"
            )
            self._lbl_header.setText(
                f"<b>💼 Journal de Paie — {soc_nom} · {mois_nom} {decl.annee}</b>  "
                f"<span style='color:#475569; font-size:9pt;'>"
                f"(CNSS Sal. {self._taux_cnss_sal:.2f} % · {pat_desc} · CSS {self._taux_css:.2f} %{aff_txt})<br>"
                f"{cal_desc}</span>"
            )

            lignes = session.query(PaieMensuelle).filter_by(
                declaration_id=self.declaration_id
            ).order_by(PaieMensuelle.salarie_nom).all()

            self._est_cloturee = any(bool(getattr(l, "est_cloturee", False)) for l in lignes)
            self._date_cloture = next(
                (getattr(l, "date_cloture", None) for l in lignes if getattr(l, "date_cloture", None)),
                None,
            )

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
                    prof_r = dict(prof_map[tid_l])
                    if prof_r.get("salaire_base_ref", 0.0) <= 0.0 and getattr(l, "salaire_base", 0.0):
                        prof_r["salaire_base_ref"] = float(l.salaire_base or 0.0)
                    self._row_sal_profile[r] = prof_r
                else:
                    self._row_sal_profile[r] = {
                        "chef_famille": bool(getattr(l, "chef_famille", False)),
                        "nb_enfants": int(getattr(l, "nb_enfants", 0) or 0),
                        "salaire_base_ref": float(getattr(l, "salaire_base", 0.0) or 0.0),
                        "primes_ref": float(
                            (getattr(l, "prime_transport", 0.0) or 0.0)
                            + (getattr(l, "prime_presence", 0.0) or 0.0)
                            + (getattr(l, "prime_rendement", 0.0) or 0.0)
                            + (getattr(l, "prime_anciennete", 0.0) or 0.0)
                            + (getattr(l, "autres_primes", 0.0) or 0.0)
                        ),
                    }
                dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                pat_v = getattr(l, "cnss_patronale", None)
                pat_val = float(pat_v if pat_v is not None else round(float(l.salaire_brut or 0.0) * 0.1657, 3))
                j_trav = getattr(l, "jours_travailles", None)
                j_trav_v = float(j_trav if j_trav is not None else 26.0)
                vals = [
                    l.salarie_nom or "",
                    l.cin or "",
                    dn_str,
                    j_trav_v,
                    float(getattr(l, "jours_feries", 0.0) or 0.0),
                    float(getattr(l, "jours_conges", 0.0) or 0.0),
                    float(getattr(l, "heures_sup", 0.0) or 0.0),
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
            self._apply_cloture_state()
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
                    j_trav_def = float(self._cal_info.get("jours_travailles_defaut", 26.0))
                    j_fer_def = float(self._cal_info.get("jours_feries_payes", 0.0))
                    if brut_def > 0.0:
                        calc = calculer_ligne_paie(
                            salaire_brut=brut_def,
                            taux_cnss_pct=self._taux_cnss_sal,
                            taux_cnss_patronale_pct=self._taux_cnss_pat,
                            chef_famille=bool(prof.get("chef_famille", False)),
                            nb_enfants=int(prof.get("nb_enfants", 0) or 0),
                            auto_irpp=True,
                            css_taux_pct=self._taux_css,
                            nb_enfants_etudiants=int(prof.get("nb_enfants_etudiants", 0) or 0),
                            nb_enfants_handicapes=int(prof.get("nb_enfants_handicapes", 0) or 0),
                            parents_charge=int(prof.get("parents_charge", 0) or 0),
                            autres_deductions_irpp=float(prof.get("autres_deductions", 0.0) or 0.0),
                            bareme=self._bareme_irpp,
                        )
                        row_vals = [
                            nom_clean, cin_norm, dn_str,
                            j_trav_def, j_fer_def, 0.0, 0.0,
                            brut_def,
                            calc["retenue_cnss"], calc["cnss_patronale"], calc["salaire_imposable"],
                            calc["rs_irpp"], calc["css_salarie"], calc["net_a_payer"], True, True,
                        ]
                    else:
                        row_vals = [
                            nom_clean, cin_norm, dn_str,
                            j_trav_def, j_fer_def, 0.0, 0.0,
                            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True,
                        ]
                    self._populate_row(r, row_vals, ligne_id=None)
                    if cin_norm:
                        existing_cins.add(cin_norm)
                    existing_noms.add(nom_clean.lower())
                    added += 1
            finally:
                self._loading_grid = False

            self._recalc_totals_bar()
            if added > 0 and not silent:
                self._table.setCurrentCell(self._table.rowCount() - added, self.COL_JRS_TRAV)  # focus sur Jrs Trav.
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
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est clôturée et ne peut plus être modifiée.")
            return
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
                    salaire_base=getattr(p, "salaire_base", 0.0),
                    base_jours=getattr(p, "base_jours", 26.0),
                    jours_travailles=getattr(p, "jours_travailles", 26.0),
                    jours_feries=getattr(p, "jours_feries", 0.0),
                    jours_conges=getattr(p, "jours_conges", 0.0),
                    heures_sup=getattr(p, "heures_sup", 0.0),
                    montant_heures_sup=getattr(p, "montant_heures_sup", 0.0),
                    prime_transport=getattr(p, "prime_transport", 0.0),
                    prime_presence=getattr(p, "prime_presence", 0.0),
                    prime_rendement=getattr(p, "prime_rendement", 0.0),
                    prime_anciennete=getattr(p, "prime_anciennete", 0.0),
                    autres_primes=getattr(p, "autres_primes", 0.0),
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

    def _apply_calendar_to_grid(self) -> None:
        """Applique les jours travaillés & jours fériés payés du calendrier configuré aux lignes du mois."""
        if self._table.rowCount() == 0:
            return
        j_trav = float(self._cal_info.get("jours_travailles_defaut", 26.0))
        j_fer = float(self._cal_info.get("jours_feries_payes", 0.0))
        self._loading_grid = True
        try:
            for r in range(self._table.rowCount()):
                it_t = self._table.item(r, self.COL_JRS_TRAV)
                it_f = self._table.item(r, self.COL_JRS_FER)
                if it_t is not None:
                    it_t.setText(f"{j_trav:.1f}")
                if it_f is not None:
                    it_f.setText(f"{j_fer:.1f}")
        finally:
            self._loading_grid = False
        self._dirty = True
        self._recalc_totals_bar()
        styled_info(
            self, "Calendrier appliqué ✅",
            f"Pointage mis à jour sur {self._table.rowCount()} ligne(s) :\n"
            f"• Base : {self._cal_info.get('base_jours', 26.0):.0f} jrs\n"
            f"• Jours travaillés : {j_trav:.1f} j · Jours fériés payés : {j_fer:.1f} j"
        )

    def _open_mois_supplementaire_dialog(self) -> None:
        """Calcule et ajoute un mois de paie supplémentaire (13e mois, 14e mois, prime de bilan)
        pour les salariés actifs du dossier."""
        if self._societe_id is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("🎁 Calcul d'un mois de paie supplémentaire (13e / 14e mois)")
        dlg.setModal(True)
        dlg.setMinimumWidth(460)
        vl = QVBoxLayout(dlg)
        fl = QFormLayout()
        fl.setSpacing(8)

        cb_nature = QComboBox()
        cb_nature.addItem("13ème mois", ("13E_MOIS", "13ème mois"))
        cb_nature.addItem("14ème mois", ("14E_MOIS", "14ème mois"))
        cb_nature.addItem("Prime de fin d'année / Bilan", ("PRIME_SUPP", "Prime annuelle"))
        fl.addRow("Nature :", cb_nature)

        sp_coef = QDoubleSpinBox()
        sp_coef.setRange(0.05, 3.0)
        sp_coef.setDecimals(2)
        sp_coef.setSingleStep(0.25)
        def_coef = round(self._nb_mois_paie - 12.0, 2) if self._nb_mois_paie > 12.0 else 1.0
        sp_coef.setValue(max(0.25, min(3.0, def_coef)))
        sp_coef.setSuffix(" mois")
        fl.addRow("Coefficient :", sp_coef)

        cb_assiette = QComboBox()
        cb_assiette.addItem("Salaire Brut de référence (Base + Primes)", "brut")
        cb_assiette.addItem("Salaire de Base uniquement", "base")
        fl.addRow("Assiette :", cb_assiette)

        chk_prorata = QCheckBox("Proratiser selon le nombre de mois payés dans l'année (/ 12)")
        chk_prorata.setChecked(True)
        fl.addRow("Ancienneté :", chk_prorata)

        chk_diff_irpp = QCheckBox("Calcul IRPP différentiel annuel (règle fiscale primes / 13e mois)")
        chk_diff_irpp.setChecked(True)
        chk_diff_irpp.setToolTip(
            "IRPP sur mois supplémentaire = IRPP annuel(revenu annuel + prime) − IRPP annuel(revenu annuel)."
        )
        fl.addRow("Méthode IRPP :", chk_diff_irpp)
        vl.addLayout(fl)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("🎁 Générer les bulletins")
        b_ok.setStyleSheet(_btn_style("#9333EA", "#FFFFFF"))
        b_ok.clicked.connect(dlg.accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_ca.clicked.connect(dlg.reject)
        btns.addWidget(b_ok); btns.addWidget(b_ca)
        vl.addLayout(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        type_code, type_lbl = cb_nature.currentData()
        coef = float(sp_coef.value())
        use_base_only = (cb_assiette.currentData() == "base")
        use_prorata = chk_prorata.isChecked()
        use_diff_irpp = chk_diff_irpp.isChecked()

        added = self.generer_mois_supplementaire(
            type_code=type_code,
            type_label=type_lbl,
            coefficient=coef,
            use_base_only=use_base_only,
            prorata_annee=use_prorata,
            irpp_differentiel=use_diff_irpp,
        )
        self._load_data()
        styled_info(
            self, "Mois supplémentaire généré ✅",
            f"🎁 {added} bulletin(s) « {type_lbl} » (coef. {coef:.2f}) généré(s) et enregistré(s).\n"
            "Vous pouvez rectifier n'importe quel montant directement dans la grille."
        )

    def generer_mois_supplementaire(
        self,
        type_code: str = "13E_MOIS",
        type_label: str = "13ème mois",
        coefficient: float = 1.0,
        use_base_only: bool = False,
        prorata_annee: bool = True,
        irpp_differentiel: bool = True,
    ) -> int:
        """Génère et persiste les lignes de paie supplémentaire (13e/14e mois, prime annuelle)
        pour les salariés actifs du dossier."""
        if self._societe_id is None:
            return 0
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return 0
        added = 0
        try:
            from sqlalchemy import and_, or_
            from models import Tiers, TypeTiers, tiers_role_filter, PaieMensuelle

            salaries = session.query(Tiers).filter(
                tiers_role_filter(TypeTiers.SALARIE),
                or_(
                    Tiers.salarie_societe_id == self._societe_id,
                    and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self._societe_id),
                ),
            ).order_by(Tiers.nom).all()

            # Cumul annuel imposable + nb de mois payés dans l'année par salarié
            paies_an = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == self._societe_id,
                PaieMensuelle.annee == self._annee,
            ).all()
            mois_by_tid: dict[int, set[int]] = {}
            imp_an_by_tid: dict[int, float] = {}
            for p in paies_an:
                if p.tiers_id:
                    if (getattr(p, "type_paie", None) or "MENSUEL") == "MENSUEL":
                        mois_by_tid.setdefault(p.tiers_id, set()).add(int(p.mois))
                    imp_an_by_tid[p.tiers_id] = imp_an_by_tid.get(p.tiers_id, 0.0) + float(p.salaire_imposable or 0.0)

            for t in salaries:
                if getattr(t, "salarie_actif", True) is False:
                    continue
                base_ref = float(getattr(t, "salaire_base", 0.0) or 0.0)
                brut_ref = float(getattr(t, "salaire_brut_mensuel", 0.0) or base_ref)
                assiette = base_ref if use_base_only else brut_ref
                if assiette <= 0.0:
                    continue

                nb_m = len(mois_by_tid.get(t.id, set()))
                ratio_an = (min(12, nb_m) / 12.0) if (prorata_annee and nb_m > 0) else 1.0
                brut_supp = round(assiette * coefficient * ratio_an, 3)
                if brut_supp <= 0.0:
                    continue

                cnss_s = round(brut_supp * (self._taux_cnss_sal / 100.0), 3)
                cnss_p = round(brut_supp * (self._taux_cnss_pat / 100.0), 3)
                imp_supp = round(max(0.0, brut_supp - cnss_s), 3)

                chef = bool(getattr(t, "chef_famille", False))
                nb_enf = int(getattr(t, "nb_enfants_charge", 0) or 0)
                nb_et = int(getattr(t, "nb_enfants_etudiants", 0) or 0)
                nb_ha = int(getattr(t, "nb_enfants_handicapes", 0) or 0)
                nb_pa = int(getattr(t, "parents_charge", 0) or 0)
                aut_d = float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0)

                if irpp_differentiel:
                    rev_base = imp_an_by_tid.get(t.id, 0.0)
                    if rev_base <= 0.0:
                        rev_base = round(max(0.0, brut_ref * (1.0 - self._taux_cnss_sal / 100.0)) * 12.0, 3)
                    ann_avant = calculer_irpp_annuel(
                        revenu_net_avant_deductions=rev_base,
                        chef_famille=chef, nb_enfants=nb_enf, frais_pro_auto=True,
                        autres_deductions=aut_d, css_taux_pct=self._taux_css, bareme=self._bareme_irpp,
                        nb_enfants_etudiants=nb_et, nb_enfants_handicapes=nb_ha, parents_charge=nb_pa,
                    )
                    ann_apres = calculer_irpp_annuel(
                        revenu_net_avant_deductions=rev_base + imp_supp,
                        chef_famille=chef, nb_enfants=nb_enf, frais_pro_auto=True,
                        autres_deductions=aut_d, css_taux_pct=self._taux_css, bareme=self._bareme_irpp,
                        nb_enfants_etudiants=nb_et, nb_enfants_handicapes=nb_ha, parents_charge=nb_pa,
                    )
                    rs_supp = round(max(0.0, ann_apres["irpp_brut"] - ann_avant["irpp_brut"]), 3)
                    css_supp = round(max(0.0, ann_apres["css_montant"] - ann_avant["css_montant"]), 3)
                else:
                    calc = calculer_ligne_paie(
                        salaire_brut=brut_supp,
                        taux_cnss_pct=self._taux_cnss_sal,
                        taux_cnss_patronale_pct=self._taux_cnss_pat,
                        chef_famille=chef, nb_enfants=nb_enf, auto_irpp=True,
                        css_taux_pct=self._taux_css, bareme=self._bareme_irpp,
                        nb_enfants_etudiants=nb_et, nb_enfants_handicapes=nb_ha,
                        parents_charge=nb_pa, autres_deductions_irpp=aut_d,
                    )
                    rs_supp = calc["rs_irpp"]
                    css_supp = calc["css_salarie"]

                net_supp = round(max(0.0, imp_supp - rs_supp - css_supp), 3)
                nom_lbl = f"{(t.nom or '').strip()} [{type_label}]"

                session.add(PaieMensuelle(
                    declaration_id=self.declaration_id,
                    societe_id=self._societe_id,
                    tiers_id=t.id,
                    mois=self._mois,
                    annee=self._annee,
                    salarie_nom=nom_lbl,
                    cin=t.cin,
                    matricule_cnss=getattr(t, "matricule_cnss", None),
                    type_paie=type_code,
                    salaire_base=brut_supp,
                    base_jours=float(self._cal_info.get("base_jours", 26.0)),
                    jours_travailles=0.0,
                    jours_feries=0.0,
                    jours_conges=0.0,
                    heures_sup=0.0,
                    salaire_brut=brut_supp,
                    taux_cnss=self._taux_cnss_sal,
                    retenue_cnss=cnss_s,
                    taux_cnss_patronale=self._taux_cnss_pat,
                    cnss_patronale=cnss_p,
                    salaire_imposable=imp_supp,
                    rs_irpp=rs_supp,
                    css_salarie=css_supp,
                    net_a_payer=net_supp,
                    soumis_tfp=True,
                    soumis_foprolos=True,
                    chef_famille=chef,
                    nb_enfants=nb_enf,
                    notes=f"{type_label} (coef. {coefficient:.2f}, prorata {ratio_an*100:.0f}%)",
                ))
                added += 1

            session.commit()
            return added
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur Mois supplémentaire", str(e))
            return 0
        finally:
            session.close()

    def _import_paie_excel_dialog(self):
        """Ouvre un sélecteur de fichiers Excel (PolyPaye : Liste Salariés ou Journaux de Paie)
        et importe les données dans le dossier courant."""
        if self._societe_id is None:
            return
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Importer des fichiers Excel de Paie (PolyPaye)",
            "",
            "Fichiers Excel (*.xlsx *.xls)",
        )
        if not paths:
            return
        try:
            from import_paie_excel import importer_fichier_paie_excel
            lines_report = []
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                for p in paths:
                    stats = importer_fichier_paie_excel(session, self._societe_id, p)
                    lines_report.append(
                        f"• {stats['fichier']} ({stats['type']}) : "
                        f"{stats.get('salaries_crees', 0)} créés, {stats.get('salaries_maj', 0)} maj, "
                        f"{stats.get('bulletins_importes', 0)} bulletins ({stats.get('mois_touches', 0)} mois)"
                    )
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
            self._load_data()
            if self.on_synced:
                self.on_synced()
            styled_info(self, "Import Paie Excel terminé ✅", "\n".join(lines_report))
        except Exception as e:
            styled_critical(self, "Erreur Import Paie Excel", str(e))

    def _sync_to_declaration(self):
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est déjà clôturée et synchronisée.")
            return
        if self._dirty:
            if not self._save_grid(show_feedback=False):
                return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            res = synchroniser_paie_vers_declaration(session, self.declaration_id)
            prop = (
                recalculer_paies_suivantes(
                    session, self._societe_id, self._annee, self._mois,
                    taux_css=self._taux_css, bareme_irpp=self._bareme_irpp,
                )
                if self._societe_id is not None else {"mois_recalcules": []}
            )
            session.commit()
            if self.on_synced:
                self.on_synced()
            m_list = prop.get("mois_recalcules") or []
            extra_p = (
                "\n• 🔄 Mois suivants recalculés en cascade : "
                + ", ".join(MOIS_NOMS.get(m, str(m)) for m in m_list)
                if m_list else ""
            )
            styled_info(
                self,
                "Synchronisation réussie ✅",
                f"Les données de paie ({res['nb_salaries']} salarié(s)) ont été reportées :\n\n"
                f"• RS Salaires IRPP (Code 1) : Assiette {res['total_imposable']:,.3f} D → Retenue {res['total_irpp']:,.3f} D (détail salarié par salarié)\n"
                f"• Retenue CSS Salaires (Code 3) : Assiette {res['total_imposable']:,.3f} D → Retenue {res['total_css']:,.3f} D (détail salarié par salarié)\n"
                f"• TFP : Masse {res['base_tfp']:,.3f} D → À payer {res['tfp_a_payer']:,.3f} D\n"
                f"• FOPROLOS : Masse {res['base_foprolos']:,.3f} D → Dû {res['foprolos_du']:,.3f} D{extra_p}",
            )
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur Synchronisation", str(e))
        finally:
            session.close()

    # ── Clôture / Réouverture de la paie ──────────────────────────────────────
    def _apply_cloture_state(self) -> None:
        """Verrouille ou déverrouille la grille et les actions selon `self._est_cloturee`."""
        locked = self._est_cloturee
        if locked:
            dc_txt = ""
            if self._date_cloture is not None and hasattr(self._date_cloture, "strftime"):
                dc_txt = f" le {self._date_cloture.strftime('%d/%m/%Y')}"
            self._lbl_cloture_badge.setText(f"🔒 Paie clôturée{dc_txt}")
            self._lbl_cloture_badge.setStyleSheet(
                "background:#FEF2F2; color:#B91C1C; border:1px solid #FCA5A5; "
                "border-radius:12px; padding:4px 12px; font-weight:700; font-size:9pt;"
            )
            self._btn_cloturer.setText("🔓 Rouvrir la paie")
            self._btn_cloturer.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
            self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self._btn_form.setText("👁️ Fiche (verrouillée)")
        else:
            self._lbl_cloture_badge.setText("🟢 Paie ouverte")
            self._lbl_cloture_badge.setStyleSheet(
                "background:#ECFDF5; color:#047857; border:1px solid #6EE7B7; "
                "border-radius:12px; padding:4px 12px; font-weight:700; font-size:9pt;"
            )
            self._btn_cloturer.setText("🔒 Clôturer la paie")
            self._btn_cloturer.setStyleSheet(_btn_style("#B91C1C", "#FFFFFF"))
            self._table.setEditTriggers(
                QAbstractItemView.EditTrigger.DoubleClicked
                | QAbstractItemView.EditTrigger.EditKeyPressed
                | QAbstractItemView.EditTrigger.AnyKeyPressed
            )
            self._btn_form.setText("✏️ Fiche détaillée")

        for b in getattr(self, "_edit_buttons", []):
            b.setEnabled(not locked)
        self._cb_regime_horaire.setEnabled(not locked)
        self._cb_base_jrs.setEnabled(not locked)
        self._chk_irpp_cumul.setEnabled(not locked)

        # Désactiver aussi les cases à cocher TFP / FOPROLOS dans la grille si clôturé
        self._loading_grid = True
        try:
            for r in range(self._table.rowCount()):
                for c in self.CHK_COLS:
                    it = self._table.item(r, c)
                    if it is not None:
                        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                        if not locked:
                            flags |= Qt.ItemFlag.ItemIsUserCheckable
                        it.setFlags(flags)
        finally:
            self._loading_grid = False

    def _toggle_cloture_paie(self) -> None:
        from datetime import datetime as _dt
        from models import PaieMensuelle

        mois_nom = MOIS_NOMS.get(self._mois or 1, str(self._mois))
        if not self._est_cloturee:
            if self._dirty and not self._save_grid(show_feedback=False):
                return
            if self._table.rowCount() == 0:
                styled_warning(self, "Paie vide", "Ajoutez au moins un salarié avant de clôturer la paie.")
                return
            if not styled_question(
                self,
                "Clôturer la paie ?",
                f"Voulez-vous clôturer la paie de <b>{mois_nom} {self._annee}</b> ?\n\n"
                "• Les montants IRPP (Code 1), CSS (Code 3), TFP et FOPROLOS ainsi que le détail par salarié "
                "seront synchronisés avec la déclaration.\n"
                "• La grille de paie sera verrouillée en lecture seule afin d'empêcher toute modification ultérieure.",
            ):
                return
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                now = _dt.now()
                lignes = session.query(PaieMensuelle).filter_by(declaration_id=self.declaration_id).all()
                for l in lignes:
                    l.est_cloturee = True
                    l.date_cloture = now
                res = synchroniser_paie_vers_declaration(session, self.declaration_id)
                session.commit()
                self._est_cloturee = True
                self._date_cloture = now
                self._apply_cloture_state()
                if self.on_synced:
                    self.on_synced()
                styled_info(
                    self,
                    "Paie clôturée 🔒",
                    f"La paie de {mois_nom} {self._annee} ({res['nb_salaries']} salarié(s)) est désormais clôturée "
                    f"et synchronisée :\n\n"
                    f"• IRPP Salaires (Code 1) : {res['total_irpp']:,.3f} D\n"
                    f"• CSS Salaires (Code 3) : {res['total_css']:,.3f} D\n"
                    f"• TFP : {res['tfp_a_payer']:,.3f} D  ·  FOPROLOS : {res['foprolos_du']:,.3f} D",
                )
            except Exception as e:
                session.rollback()
                styled_critical(self, "Erreur Clôture", str(e))
            finally:
                session.close()
        else:
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                if self._societe_id is not None:
                    ok_open, mois_bloques = verifier_reouverture_paie_autorisee(
                        session, self._societe_id, self._annee, self._mois
                    )
                    if not ok_open:
                        noms_b = ", ".join(MOIS_NOMS.get(m, str(m)) for m in mois_bloques)
                        styled_warning(
                            self,
                            "Réouverture bloquée 🔒",
                            f"Impossible de rouvrir la paie de <b>{mois_nom} {self._annee}</b> :\n\n"
                            f"La/les paie(s) suivante(s) sont encore clôturée(s) : <b>{noms_b}</b>.\n"
                            "Veuillez d'abord rouvrir les mois suivants (du plus récent au plus ancien).",
                        )
                        return
                if not styled_question(
                    self,
                    "Rouvrir la paie ?",
                    f"Cette paie ({mois_nom} {self._annee}) est actuellement <b>clôturée</b>.\n\n"
                    "Voulez-vous vraiment la rouvrir pour autoriser des modifications ?\n"
                    "(Toute modification propagera automatiquement le recalcul sur les mois suivants ouverts.)",
                ):
                    return
                lignes = session.query(PaieMensuelle).filter_by(declaration_id=self.declaration_id).all()
                for l in lignes:
                    l.est_cloturee = False
                    l.date_cloture = None
                session.commit()
                self._est_cloturee = False
                self._date_cloture = None
                self._apply_cloture_state()
                styled_info(self, "Paie rouverte 🔓", f"La paie de {mois_nom} {self._annee} est de nouveau modifiable.")
            except Exception as e:
                session.rollback()
                styled_critical(self, "Erreur Réouverture", str(e))
            finally:
                session.close()

    # ── Impressions PDF : Journal de Paie & Fiche(s) de Paie ──────────────────
    def _fetch_paie_print_context(self) -> tuple[Any, list[Any], float, float, dict[int, Any]]:
        from models import DeclarationMensuelle, FOPROLOS, PaieMensuelle, Societe, TFP, Tiers
        if self._dirty and not self._est_cloturee:
            self._save_grid(show_feedback=False)
        session = self.db_manager.get_session()
        if not session:
            return None, [], 0.02, 0.01, {}
        try:
            decl = session.get(DeclarationMensuelle, self.declaration_id)
            soc = session.get(Societe, decl.societe_id) if decl else None
            lignes = (
                session.query(PaieMensuelle)
                .filter_by(declaration_id=self.declaration_id)
                .order_by(PaieMensuelle.salarie_nom)
                .all()
            )
            tids = [int(l.tiers_id) for l in lignes if getattr(l, "tiers_id", None) is not None]
            tiers_map: dict[int, Any] = {}
            if tids:
                for t in session.query(Tiers).filter(Tiers.id.in_(tids)).all():
                    session.expunge(t)
                    tiers_map[int(getattr(t, "id"))] = t
            tfp_row = session.query(TFP).filter_by(declaration_id=self.declaration_id).first()
            fop_row = session.query(FOPROLOS).filter_by(declaration_id=self.declaration_id).first()
            if tfp_row is not None:
                t_tfp = 0.0 if tfp_row.societe_exoneree else float(tfp_row.taux or 0.02)
            else:
                t_def, exo_def, _ = detect_tfp_regime(soc)
                t_tfp = 0.0 if exo_def else float(t_def)
            t_fop = float(fop_row.taux or 0.01) if fop_row is not None else 0.01
            if soc is not None:
                session.expunge(soc)
            for l in lignes:
                session.expunge(l)
            return soc, lignes, t_tfp, t_fop, tiers_map
        finally:
            session.close()

    def _open_pdf_file(self, path: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _print_journal_paie(self) -> None:
        import tempfile
        from paie_pdf_qt import afficher_apercu_pdf, generer_journal_paie_pdf

        soc, lignes, t_tfp, t_fop, tiers_map = self._fetch_paie_print_context()
        if not lignes:
            styled_warning(self, "Journal vide", "Aucune ligne de paie à imprimer pour ce mois.")
            return
        mois_cur = self._mois or 1
        annee_cur = self._annee or 2026
        soc_slug = "".join(c if c.isalnum() else "_" for c in (getattr(soc, "raison_sociale", "") or "Societe"))[:30]
        def_name = f"Journal_Paie_{soc_slug}_{mois_cur:02d}_{annee_cur}.pdf"
        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp_path = tmp.name
        tmp.close()
        try:
            generer_journal_paie_pdf(
                tmp_path, soc, mois_cur, annee_cur, lignes,
                taux_tfp=t_tfp, taux_fopro=t_fop,
                est_cloturee=self._est_cloturee, date_cloture=self._date_cloture,
                tiers_map=tiers_map,
            )
            afficher_apercu_pdf(
                self, tmp_path, def_name,
                title=f"🖨️ Aperçu — Livre / Journal de Paie {mois_cur:02d}/{annee_cur}",
                landscape_mode=True,
            )
        except Exception as e:
            logger.error(f"_print_journal_paie: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", f"Impossible de générer le journal de paie :\n{e}")

    def _print_fiche_paie_courante(self) -> None:
        import tempfile
        from paie_pdf_qt import afficher_apercu_pdf, generer_fiches_paie_pdf

        r = self._table.currentRow()
        if r < 0:
            styled_warning(self, "Aucun salarié sélectionné", "Cliquez d'abord sur la ligne du salarié dans le tableau.")
            return
        soc, lignes, t_tfp, t_fop, tiers_map = self._fetch_paie_print_context()
        lid = self._row_ids.get(r)
        cible = next((l for l in lignes if l.id == lid), None) if lid is not None else None
        if cible is None and 0 <= r < len(lignes):
            cible = lignes[r]
        if cible is None:
            styled_warning(self, "Salarié introuvable", "Enregistrez la grille avant d'imprimer cette fiche.")
            return

        mois_cur = self._mois or 1
        annee_cur = self._annee or 2026
        nom_slug = "".join(c if c.isalnum() else "_" for c in (cible.salarie_nom or "Salarie"))[:30]
        def_name = f"Fiche_Paie_{nom_slug}_{mois_cur:02d}_{annee_cur}.pdf"
        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp_path = tmp.name
        tmp.close()
        try:
            generer_fiches_paie_pdf(
                tmp_path, soc, mois_cur, annee_cur, [cible],
                taux_tfp=t_tfp, taux_fopro=t_fop,
                est_cloturee=self._est_cloturee, date_cloture=self._date_cloture,
                tiers_map=tiers_map,
            )
            afficher_apercu_pdf(
                self, tmp_path, def_name,
                title=f"📄 Aperçu — Bulletin de Paie {cible.salarie_nom} ({mois_cur:02d}/{annee_cur})",
                landscape_mode=True,
            )
        except Exception as e:
            logger.error(f"_print_fiche_paie_courante: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", f"Impossible de générer la fiche de paie :\n{e}")

    def _print_toutes_fiches_paie(self) -> None:
        import tempfile
        from paie_pdf_qt import afficher_apercu_pdf, generer_fiches_paie_pdf

        soc, lignes, t_tfp, t_fop, tiers_map = self._fetch_paie_print_context()
        if not lignes:
            styled_warning(self, "Paie vide", "Aucune fiche de paie à imprimer pour ce mois.")
            return
        mois_cur = self._mois or 1
        annee_cur = self._annee or 2026
        soc_slug = "".join(c if c.isalnum() else "_" for c in (getattr(soc, "raison_sociale", "") or "Societe"))[:30]
        def_name = f"Fiches_Paie_{soc_slug}_{mois_cur:02d}_{annee_cur}.pdf"
        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp_path = tmp.name
        tmp.close()
        try:
            generer_fiches_paie_pdf(
                tmp_path, soc, mois_cur, annee_cur, lignes,
                taux_tfp=t_tfp, taux_fopro=t_fop,
                est_cloturee=self._est_cloturee, date_cloture=self._date_cloture,
                tiers_map=tiers_map,
            )
            afficher_apercu_pdf(
                self, tmp_path, def_name,
                title=f"📚 Aperçu — Tous les Bulletins de Paie ({len(lignes)} salarié(s) · {mois_cur:02d}/{annee_cur})",
                landscape_mode=True,
            )
        except Exception as e:
            logger.error(f"_print_toutes_fiches_paie: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", f"Impossible de générer les fiches de paie :\n{e}")
