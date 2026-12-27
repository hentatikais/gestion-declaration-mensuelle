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


def _active_decl_ids_for_year(session, societe_id: int, annee: int) -> list[int]:
    """Retourne les IDs des déclarations actives par mois (1 seule par mois : dernière rectificative ou spontanée)."""
    from utils_fiscal import active_declarations_for_year
    return list(active_declarations_for_year(session, societe_id, annee).keys())


def _is_mode_especes(mode: Optional[str]) -> bool:
    if not mode:
        return False
    norm = mode.strip().lower().replace("è", "e").replace("é", "e")
    return "espece" in norm or norm == "cash"


def _is_produit_financier_cat(cat: Optional[str]) -> bool:
    if not cat:
        return False
    low = cat.strip().lower()
    return any(k in low for k in ("financ", "interet", "intérêt", "change", "dividende", "placement", "bancaire"))


def calculer_etat_resultat_annuel(
    session,
    societe_id: int,
    annee: int,
    *,
    exclure_immobilisations: bool = True,
    inclure_tva_non_ded: bool = True,
    reintegrer_especes_5000: bool = True,
    stock_initial: float = 0.0,
    stock_final: float = 0.0,
    autres_charges_exploitation: float = 0.0,
    charges_financieres: float = 0.0,
    produits_financiers: float = 0.0,
    dotations_amortissements: float = 0.0,
    dotations_provisions: float = 0.0,
    reprises_provisions: float = 0.0,
    autres_produits: float = 0.0,
    plus_values_cession: float = 0.0,
    impot_societes_manuel: float = 0.0,
    reintegrations_fiscales: float = 0.0,
    deductions_fiscales: float = 0.0,
    deficits_reportables: float = 0.0,
    ard_reportables: float = 0.0,
) -> dict[str, float]:
    """Calcule l'État de Résultat Comptable (SCE Tunisien) et le Résultat Fiscal sur l'exercice."""
    from models import (
        FactureVente, FactureAchat,
        ContratLocation, PaieMensuelle, TFP, FOPROLOS, TaxesMunicipales, AutresTaxesCA,
        Immobilisation, ChargeDiverse, DeclarationIrppIs,
    )
    from immobilisations_dialog_qt import calculer_amortissement_exercice
    from utils_math import ratio_exercice_n

    # 1 seule déclaration active par mois (évite le double comptage des rectificatives)
    decl_ids = _active_decl_ids_for_year(session, societe_id, annee)
    # Déclarations actives de N+1 pour reprendre les factures de l'exercice N déclarées en N+1 (is_facture_n1=True)
    decl_ids_next = _active_decl_ids_for_year(session, societe_id, annee + 1)

    # 1. Ventes HT (part N des factures de N + part N des factures N+1 marquées N-1, avoirs soustraits)
    ventes_ht = 0.0
    ventes_reprises_n1 = 0.0
    if decl_ids:
        for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all():
            ratio_n = ratio_exercice_n(fv)
            if ratio_n <= 0.0:
                continue
            sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
            ventes_ht += round(sign * abs(float(fv.total_ht or 0.0)) * ratio_n, 3)
    if decl_ids_next:
        for fv in (
            session.query(FactureVente)
            .filter(FactureVente.declaration_id.in_(decl_ids_next), FactureVente.is_facture_n1 == True)  # noqa: E712
            .all()
        ):
            ratio_pour_n = round(1.0 - ratio_exercice_n(fv), 6)
            if ratio_pour_n <= 0.0:
                continue
            sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
            mt = round(sign * abs(float(fv.total_ht or 0.0)) * ratio_pour_n, 3)
            ventes_ht += mt
            ventes_reprises_n1 += mt
    ventes_ht = round(ventes_ht, 3)
    ventes_reprises_n1 = round(ventes_reprises_n1, 3)

    # 2. Achats HT + Immobilisations + Frais généraux + TVA non déductible + Timbres achats + Espèces >= 5 000 DT
    achats_ht = 0.0
    achats_immo_ht = 0.0
    achats_frais_gen_ht = 0.0
    tva_non_ded = 0.0
    tva_non_ded_immo = 0.0
    timbres_achats = 0.0
    achats_especes_nd = 0.0
    nb_achats_especes_nd = 0

    def _accumulate_achat(fa, ratio_eff: float) -> None:
        nonlocal achats_ht, achats_immo_ht, achats_frais_gen_ht
        nonlocal tva_non_ded, tva_non_ded_immo, timbres_achats
        nonlocal achats_especes_nd, nb_achats_especes_nd

        sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
        ht = round(sign * abs(float(fa.total_ht or 0.0)) * ratio_eff, 3)
        ta = getattr(fa, "type_achat", None)
        is_immo = _is_immobilisation(ta)
        if is_immo:
            achats_immo_ht += ht
            if not exclure_immobilisations:
                achats_ht += ht
        elif _is_frais_generaux(ta):
            achats_frais_gen_ht += ht
        else:
            achats_ht += ht

        # TVA non déductible : si immobilisation exclue, rattachée à la Classe 2 (NCT 05), pas en charge directe
        tva_nd_ligne = 0.0
        if getattr(fa, "tva_7_non_ded", False):
            tva_nd_ligne += round(sign * abs(float(fa.tva_7 or 0.0)) * ratio_eff, 3)
        if getattr(fa, "tva_13_non_ded", False):
            tva_nd_ligne += round(sign * abs(float(fa.tva_13 or 0.0)) * ratio_eff, 3)
        if getattr(fa, "tva_19_non_ded", False):
            tva_nd_ligne += round(sign * abs(float(fa.tva_19 or 0.0)) * ratio_eff, 3)
        if is_immo and exclure_immobilisations:
            tva_non_ded_immo += tva_nd_ligne
        else:
            tva_non_ded += tva_nd_ligne

        # Timbre fiscal sur facture d'achat (Compte 6654 — déductible en Impôts & Taxes)
        tb = round(sign * abs(float(getattr(fa, "timbre", 0.0) or 0.0)) * ratio_eff, 3)
        timbres_achats += tb

        # Art. 14 CIRPPIS : charges payées en espèces >= 5 000 DT HT non déductibles fiscalement
        if sign > 0 and not (is_immo and exclure_immobilisations):
            if _is_mode_especes(getattr(fa, "mode_paiement", None)) and float(fa.total_ht or 0.0) >= 5000.0:
                achats_especes_nd += ht
                nb_achats_especes_nd += 1

    if decl_ids:
        for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all():
            ratio_n = ratio_exercice_n(fa)
            if ratio_n > 0.0:
                _accumulate_achat(fa, ratio_n)
    if decl_ids_next:
        for fa in (
            session.query(FactureAchat)
            .filter(FactureAchat.declaration_id.in_(decl_ids_next), FactureAchat.is_facture_n1 == True)  # noqa: E712
            .all()
        ):
            ratio_pour_n = round(1.0 - ratio_exercice_n(fa), 6)
            if ratio_pour_n > 0.0:
                _accumulate_achat(fa, ratio_pour_n)

    achats_ht = round(achats_ht, 3)
    achats_immo_ht = round(achats_immo_ht, 3)
    achats_frais_gen_ht = round(achats_frais_gen_ht, 3)
    tva_non_ded_immo = round(tva_non_ded_immo, 3)
    tva_non_ded = round(tva_non_ded if inclure_tva_non_ded else 0.0, 3)
    timbres_achats = round(timbres_achats, 3)
    achats_especes_nd = round(achats_especes_nd, 3)

    # Variation de stocks (Stock initial - Stock final) : positif = déstockage (charge), négatif = stockage
    var_stocks = round(float(stock_initial or 0.0) - float(stock_final or 0.0), 3)
    achats_consommes = round(achats_ht + var_stocks + tva_non_ded, 3)
    marge_brute = round(ventes_ht - achats_consommes, 3)

    # 3. Loyers bruts annuels (Charges Cpt 613 vs Produits Cpt 732) + détection doublon Factures Achat/Vente
    from models import EcheanceLoyer
    invoiced_produit_pairs: set[tuple[int, int]] = set()
    try:
        for _ec in (
            session.query(EcheanceLoyer.contrat_id, EcheanceLoyer.mois)
            .filter(
                EcheanceLoyer.societe_id == societe_id,
                EcheanceLoyer.annee == annee,
                EcheanceLoyer.facture_vente_id.isnot(None),
            )
            .all()
        ):
            invoiced_produit_pairs.add((int(_ec[0]), int(_ec[1])))
    except Exception:
        pass

    loyers_annuels = 0.0
    loyers_produits_annuels = 0.0
    active_bailleur_tids: set[int] = set()
    active_bailleur_noms: set[str] = set()
    for c in session.query(ContratLocation).filter_by(societe_id=societe_id).all():
        is_prod = bool(getattr(c, "is_produit", False))
        c_tot = 0.0
        for m in range(1, 13):
            if is_prod and (int(c.id), m) in invoiced_produit_pairs:
                # Déjà comptabilisé dans les ventes HT via la facture de vente liée
                continue
            c_tot += float(c.get_loyer_mois(annee, m) or 0.0)
        if c_tot > 0.0:
            if is_prod:
                loyers_produits_annuels += c_tot
            else:
                loyers_annuels += c_tot
                if getattr(c, "bailleur_tiers_id", None):
                    active_bailleur_tids.add(int(c.bailleur_tiers_id))
                bn = str(getattr(c, "bailleur_nom", "") or "").strip().lower()
                if len(bn) >= 3:
                    active_bailleur_noms.add(bn)
    loyers_annuels = round(loyers_annuels, 3)
    loyers_produits_annuels = round(loyers_produits_annuels, 3)

    loyers_doublon_suspect = 0.0
    nb_loyers_doublon_suspect = 0
    if loyers_annuels > 0.0 and decl_ids:
        for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all():
            ratio_n = ratio_exercice_n(fa)
            if ratio_n <= 0.0:
                continue
            sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
            if sign <= 0:
                continue
            f_tid = getattr(fa, "fournisseur_tiers_id", None)
            f_nom = str(getattr(fa, "fournisseur", "") or "").strip().lower()
            f_ta = str(getattr(fa, "type_achat", "") or "").strip().lower()
            is_match = (
                (f_tid is not None and int(f_tid) in active_bailleur_tids)
                or (f_nom and any(bn in f_nom or f_nom in bn for bn in active_bailleur_noms))
                or ("loyer" in f_ta)
                or ("loyer" in f_nom)
            )
            if is_match:
                loyers_doublon_suspect += round(float(fa.total_ht or 0.0) * ratio_n, 3)
                nb_loyers_doublon_suspect += 1
    loyers_doublon_suspect = round(loyers_doublon_suspect, 3)

    # 4. Charges de personnel (Paie mensuelle : Salaires bruts + CNSS patronale — sans double comptage rectificatives)
    salaires_bruts = 0.0
    cnss_patronale = 0.0
    q_paie_er = session.query(PaieMensuelle).filter_by(societe_id=societe_id, annee=annee)
    if decl_ids:
        q_paie_er = q_paie_er.filter(
            (PaieMensuelle.declaration_id.is_(None))
            | (PaieMensuelle.declaration_id.in_(decl_ids))
        )
    for p in q_paie_er.all():
        b = float(p.salaire_brut or 0.0)
        salaires_bruts += b
        pat = getattr(p, "cnss_patronale", None)
        if pat is None:
            t_pat = float(getattr(p, "taux_cnss_patronale", 17.07) or 17.07)
            pat = round(b * (t_pat / 100.0), 3)
        cnss_patronale += float(pat or 0.0)
    salaires_bruts = round(salaires_bruts, 3)
    cnss_patronale = round(cnss_patronale, 3)
    charges_personnel = round(salaires_bruts + cnss_patronale, 3)

    # 5. Impôts & Taxes déductibles (Classe 66 : TFP due + FOPROLOS + TCL + Autres taxes CA à charge + Timbres achats)
    impots_taxes_decl = 0.0
    if decl_ids:
        for t in session.query(TFP).filter(TFP.declaration_id.in_(decl_ids)).all():
            # Charge comptable de l'exercice = taxe_due (le report de crédit antérieur est une créance de bilan)
            t_val = float(t.taxe_due or 0.0)
            if t_val <= 0.0 and t.reste_a_payer is not None:
                t_val = float(t.reste_a_payer or 0.0)
            impots_taxes_decl += t_val
        for f in session.query(FOPROLOS).filter(FOPROLOS.declaration_id.in_(decl_ids)).all():
            impots_taxes_decl += float(f.contribution_due or 0.0)
        for tm in session.query(TaxesMunicipales).filter(TaxesMunicipales.declaration_id.in_(decl_ids)).all():
            tot_m = float(getattr(tm, "total_municipal", 0.0) or 0.0)
            if tot_m <= 0.0:
                tot_m = (
                    float(getattr(tm, "tcl_restant_du", 0.0) or getattr(tm, "tcl_taxe_due", 0.0) or 0.0)
                    + float(getattr(tm, "hotel_montant", 0.0) or 0.0)
                    + float(getattr(tm, "licence_montant", 0.0) or 0.0)
                )
            impots_taxes_decl += tot_m
        for ax in session.query(AutresTaxesCA).filter(AutresTaxesCA.declaration_id.in_(decl_ids)).all():
            if bool(getattr(ax, "charge_entreprise", False)):
                impots_taxes_decl += float(ax.montant or 0.0)
    impots_taxes_decl = round(impots_taxes_decl, 3)
    impots_taxes = round(impots_taxes_decl + timbres_achats, 3)

    # 6. Registre Immobilisations (Dotations 681 + amort. non déductible > 9 CV + Plus/Moins-values cession)
    amort_auto = 0.0
    amort_nd_auto = 0.0
    cessions_auto = 0.0
    for im in session.query(Immobilisation).filter_by(societe_id=societe_id, is_actif=True).all():
        am = calculer_amortissement_exercice(im, annee)
        amort_auto += am["dotation_exercice"]
        amort_nd_auto += am["dotation_non_deductible"]
        d_ces = str(getattr(im, "date_cession", "") or "").strip()
        px_ces = float(getattr(im, "prix_cession", 0.0) or 0.0)
        if d_ces and d_ces.startswith(f"{annee:04d}-"):
            cessions_auto += round(px_ces - float(am["vnc_fin_exercice"] or 0.0), 3)
    amort_auto = round(amort_auto, 3)
    amort_nd_auto = round(amort_nd_auto, 3)
    cessions_auto = round(cessions_auto, 3)

    # 7. Registre Frais généraux, Charges financières & Produits (Exploitation vs Financiers)
    frais_exp_auto = achats_frais_gen_ht
    frais_fin_auto = 0.0
    produits_exp_auto = 0.0
    produits_fin_auto = 0.0
    charges_nd_auto = 0.0
    for ch in session.query(ChargeDiverse).filter_by(societe_id=societe_id, annee=annee).all():
        mt = float(ch.montant or 0.0)
        tf = (ch.type_flux or "").strip().upper()
        if tf == "CHARGE_FINANCIERE":
            frais_fin_auto += mt
        elif tf == "PRODUIT_FINANCIER":
            produits_fin_auto += mt
        elif tf == "PRODUIT":
            if _is_produit_financier_cat(getattr(ch, "categorie", None)):
                produits_fin_auto += mt
            else:
                produits_exp_auto += mt
        else:
            frais_exp_auto += mt
        if ch.non_deductible_fiscal and not tf.startswith("PRODUIT"):
            charges_nd_auto += mt
    frais_exp_auto = round(frais_exp_auto, 3)
    frais_fin_auto = round(frais_fin_auto, 3)
    produits_exp_auto = round(produits_exp_auto, 3)
    produits_fin_auto = round(produits_fin_auto, 3)
    charges_nd_auto = round(charges_nd_auto, 3)

    # 8. Agrégation Exploitation / Financier / Cessions -> Résultat Comptable Avant Impôt (SCE)
    autres_ch_man = round(float(autres_charges_exploitation or 0.0), 3)
    ch_fin_man = round(float(charges_financieres or 0.0), 3)
    prod_fin_man = round(float(produits_financiers or 0.0), 3)
    amort_man = round(float(dotations_amortissements or 0.0), 3)
    prov_dot = round(float(dotations_provisions or 0.0), 3)
    prov_rep = round(float(reprises_provisions or 0.0), 3)
    autres_prod_man = round(float(autres_produits or 0.0), 3)
    cessions_man = round(float(plus_values_cession or 0.0), 3)

    autres_ch = round(frais_exp_auto + autres_ch_man, 3)
    ch_fin = round(frais_fin_auto + ch_fin_man, 3)
    prod_fin = round(produits_fin_auto + prod_fin_man, 3)
    dot_amort = round(amort_auto + amort_man, 3)
    autres_prod = round(produits_exp_auto + loyers_produits_annuels + autres_prod_man, 3)
    plus_values_nettes = round(cessions_auto + cessions_man, 3)

    resultat_exploitation = round(
        marge_brute
        - loyers_annuels
        - charges_personnel
        - impots_taxes
        - autres_ch
        - dot_amort
        - prov_dot
        + prov_rep
        + autres_prod,
        3,
    )
    resultat_financier = round(prod_fin - ch_fin, 3)
    resultat_comptable = round(resultat_exploitation + resultat_financier + plus_values_nettes, 3)

    # 9. Impôt sur les bénéfices (IS / IRPP + CSS) -> Résultat Net Comptable de l'Exercice
    impot_auto = 0.0
    decl_is = session.query(DeclarationIrppIs).filter_by(societe_id=societe_id, annee=annee).first()
    if decl_is is not None:
        impot_auto = round(float(getattr(decl_is, "impot_du_total", 0.0) or 0.0), 3)
    impot_man = round(float(impot_societes_manuel or 0.0), 3)
    impot_benefices = impot_man if impot_man > 0.0 else impot_auto
    resultat_net = round(resultat_comptable - impot_benefices, 3)

    # 10. Passage au Résultat Fiscal (réintégrations auto >9CV, amendes, espèces >= 5000 + manuel)
    reint_especes = achats_especes_nd if reintegrer_especes_5000 else 0.0
    reint_auto = round(amort_nd_auto + charges_nd_auto + reint_especes, 3)
    reint_man = round(float(reintegrations_fiscales or 0.0), 3)
    reint = round(reint_auto + reint_man, 3)
    deduc = round(float(deductions_fiscales or 0.0), 3)
    defic = round(float(deficits_reportables or 0.0), 3)
    ard = round(float(ard_reportables or 0.0), 3)
    rf_avant_report = round(resultat_comptable + reint - deduc, 3)
    if rf_avant_report > 0.0:
        resultat_fiscal = round(max(0.0, rf_avant_report - defic - ard), 3)
    else:
        resultat_fiscal = rf_avant_report

    return {
        "amort_nd_auto": amort_nd_auto,
        "ventes_ht": ventes_ht,
        "ventes_reprises_n1": ventes_reprises_n1,
        "achats_ht": achats_ht,
        "achats_immo_ht": achats_immo_ht,
        "tva_non_ded": tva_non_ded,
        "tva_non_ded_immo": tva_non_ded_immo,
        "timbres_achats": timbres_achats,
        "var_stocks": var_stocks,
        "achats_consommes": achats_consommes,
        "marge_brute": marge_brute,
        "loyers_annuels": loyers_annuels,
        "loyers_produits_annuels": loyers_produits_annuels,
        "loyers_doublon_suspect": loyers_doublon_suspect,
        "nb_loyers_doublon_suspect": float(nb_loyers_doublon_suspect),
        "salaires_bruts": salaires_bruts,
        "cnss_patronale": cnss_patronale,
        "charges_personnel": charges_personnel,
        "impots_taxes_decl": impots_taxes_decl,
        "impots_taxes": impots_taxes,
        "frais_exp_auto": frais_exp_auto,
        "frais_fin_auto": frais_fin_auto,
        "produits_auto": produits_exp_auto,
        "produits_fin_auto": produits_fin_auto,
        "amort_auto": amort_auto,
        "cessions_auto": cessions_auto,
        "achats_especes_nd": achats_especes_nd,
        "nb_achats_especes_nd": float(nb_achats_especes_nd),
        "reint_auto": reint_auto,
        "autres_charges_exploitation": autres_ch,
        "autres_charges_manuel": autres_ch_man,
        "dotations_amortissements": dot_amort,
        "dotations_amort_manuel": amort_man,
        "dotations_provisions": prov_dot,
        "reprises_provisions": prov_rep,
        "autres_produits": autres_prod,
        "autres_produits_manuel": autres_prod_man,
        "produits_financiers": prod_fin,
        "produits_financiers_manuel": prod_fin_man,
        "charges_financieres": ch_fin,
        "charges_financieres_manuel": ch_fin_man,
        "resultat_financier": resultat_financier,
        "plus_values_cession": plus_values_nettes,
        "plus_values_manuel": cessions_man,
        "resultat_exploitation": resultat_exploitation,
        "resultat_comptable": resultat_comptable,
        "impot_benefices_auto": impot_auto,
        "impot_benefices": impot_benefices,
        "resultat_net": resultat_net,
        "reintegrations_fiscales": reint,
        "reintegrations_manuel": reint_man,
        "deductions_fiscales": deduc,
        "deficits_reportables": defic,
        "ard_reportables": ard,
        "resultat_fiscal": resultat_fiscal,
    }


def calculer_deficits_reportables_anterieurs(
    session,
    societe_id: int,
    annee: int,
) -> dict[str, object]:
    """Calcule les déficits ordinaires (N-5 à N-1, Art. 48 CIRPPIS) et les ARD (report illimité)
    restant à imputer sur l'exercice `annee` à partir des États de Résultat antérieurs enregistrés.
    """
    from models import EtatResultatAnnuel

    recs = (
        session.query(EtatResultatAnnuel)
        .filter(
            EtatResultatAnnuel.societe_id == societe_id,
            EtatResultatAnnuel.annee < annee,
        )
        .order_by(EtatResultatAnnuel.annee.asc())
        .all()
    )
    # File FIFO des déficits ordinaires [(annee_origine, montant_restant)] + stock ARD illimité
    ord_queue: list[list[float]] = []  # [annee, montant]
    ard_stock = 0.0
    details: list[str] = []

    for rec in recs:
        yr = int(rec.annee)
        # Expiration des déficits ordinaires de plus de 5 ans avant l'exercice yr
        ord_queue = [item for item in ord_queue if (yr - int(item[0])) <= 5 and item[1] > 1e-6]

        res = calculer_etat_resultat_annuel(
            session,
            societe_id,
            yr,
            exclure_immobilisations=bool(rec.exclure_immobilisations),
            inclure_tva_non_ded=bool(rec.inclure_tva_non_ded),
            reintegrer_especes_5000=bool(
                getattr(rec, "reintegrer_especes_5000", True)
                if getattr(rec, "reintegrer_especes_5000", None) is not None
                else True
            ),
            stock_initial=float(rec.stock_initial or 0.0),
            stock_final=float(rec.stock_final or 0.0),
            autres_charges_exploitation=float(rec.autres_charges_exploitation or 0.0),
            charges_financieres=float(rec.charges_financieres or 0.0),
            produits_financiers=float(getattr(rec, "produits_financiers", 0.0) or 0.0),
            dotations_amortissements=float(rec.dotations_amortissements or 0.0),
            dotations_provisions=float(getattr(rec, "dotations_provisions", 0.0) or 0.0),
            reprises_provisions=float(getattr(rec, "reprises_provisions", 0.0) or 0.0),
            autres_produits=float(rec.autres_produits or 0.0),
            plus_values_cession=float(getattr(rec, "plus_values_cession", 0.0) or 0.0),
            reintegrations_fiscales=float(rec.reintegrations_fiscales or 0.0),
            deductions_fiscales=float(rec.deductions_fiscales or 0.0),
            deficits_reportables=0.0,
            ard_reportables=0.0,
        )
        rf_avant_report = float(res["resultat_fiscal"])
        dot_amort = max(0.0, float(res["dotations_amortissements"]) - float(res.get("amort_nd_auto", 0.0) or 0.0))

        if rf_avant_report < 0.0:
            perte = abs(rf_avant_report)
            part_ard = min(perte, dot_amort)
            part_ord = round(max(0.0, perte - part_ard), 3)
            if part_ord > 0.0:
                ord_queue.append([float(yr), part_ord])
            if part_ard > 0.0:
                ard_stock = round(ard_stock + part_ard, 3)
            details.append(f"{yr} : déficit {perte:,.3f} D (Ordinaire {part_ord:,.3f} D · ARD {part_ard:,.3f} D)")
        elif rf_avant_report > 0.0:
            dispo = rf_avant_report
            # Art. 48 CIRPPIS : imputer d'abord les déficits ordinaires les plus anciens, puis les ARD
            for item in ord_queue:
                if dispo <= 0.0:
                    break
                take = min(dispo, item[1])
                item[1] = round(item[1] - take, 3)
                dispo = round(dispo - take, 3)
            if dispo > 0.0 and ard_stock > 0.0:
                take_ard = min(dispo, ard_stock)
                ard_stock = round(ard_stock - take_ard, 3)
            details.append(f"{yr} : bénéfice {rf_avant_report:,.3f} D (absorption des reports antérieurs)")

    # Filtrage final pour l'exercice cible `annee` (fenêtre 5 ans pour déficits ordinaires)
    ord_valid = [item for item in ord_queue if (annee - int(item[0])) <= 5 and item[1] > 1e-6]
    defic_ord_total = round(sum(item[1] for item in ord_valid), 3)
    return {
        "deficits_ordinaires": defic_ord_total,
        "ard_reportables": round(ard_stock, 3),
        "details": details,
    }


def generer_etat_resultat_pdf(
    output_path: str,
    societe_nom: str,
    matricule_fiscal: str,
    annee: int,
    res: dict[str, float],
    table_rows: list[tuple[str, str, float, bool]],
    notes: str = "",
) -> str:
    """Génère le PDF officiel de l'État de Résultat Comptable (SCE Tunisien) & Passage Fiscal."""
    from datetime import datetime
    from typing import Any
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from paie_pdf_qt import _NumberedCanvas

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle(
        "ErTitle", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=13, leading=16, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
    )
    st_sub = ParagraphStyle(
        "ErSub", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9, leading=12, alignment=TA_CENTER, textColor=colors.HexColor("#475569"),
    )
    st_cell = ParagraphStyle("ErCell", parent=styles["Normal"], fontName="Helvetica", fontSize=8.2, leading=10.5)
    st_cell_b = ParagraphStyle("ErCellB", parent=st_cell, fontName="Helvetica-Bold")
    st_cell_r = ParagraphStyle("ErCellR", parent=st_cell, alignment=TA_RIGHT)
    st_cell_rb = ParagraphStyle("ErCellRB", parent=st_cell_b, alignment=TA_RIGHT)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"État de Résultat {annee} — {societe_nom}",
    )

    story: list[Any] = [
        Paragraph(f"<b>ÉTAT DE RÉSULTAT COMPTABLE (SCE TUNISIEN) & PASSAGE FISCAL</b>", st_title),
        Paragraph(
            f"<b>{societe_nom}</b>  |  MF : {matricule_fiscal or '—'}  |  "
            f"Exercice clos le 31/12/{annee}  |  Édité le {datetime.now().strftime('%d/%m/%Y')}",
            st_sub,
        ),
        Spacer(1, 4 * mm),
    ]

    # Synthèse KPI
    kpi_tbl = Table(
        [
            [
                Paragraph("<b>Marge Brute</b>", st_cell_b),
                Paragraph("<b>Rés. Exploitation</b>", st_cell_b),
                Paragraph("<b>Rés. Avant Impôt</b>", st_cell_b),
                Paragraph("<b>Résultat Net</b>", st_cell_b),
                Paragraph("<b>Résultat Fiscal</b>", st_cell_b),
            ],
            [
                Paragraph(f"{res.get('marge_brute', 0.0):,.3f} D", st_cell_rb),
                Paragraph(f"{res.get('resultat_exploitation', 0.0):,.3f} D", st_cell_rb),
                Paragraph(f"{res.get('resultat_comptable', 0.0):,.3f} D", st_cell_rb),
                Paragraph(f"{res.get('resultat_net', 0.0):,.3f} D", st_cell_rb),
                Paragraph(f"{res.get('resultat_fiscal', 0.0):,.3f} D", st_cell_rb),
            ],
        ],
        colWidths=[37 * mm] * 5,
    )
    kpi_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#EFF6FF")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 4 * mm))

    # Tableau principal
    data: list[list[Any]] = [[
        Paragraph("<b>Rubrique Comptable / Fiscale (SCE)</b>", st_cell_b),
        Paragraph("<b>Source</b>", st_cell_b),
        Paragraph("<b>Montant (DT)</b>", st_cell_rb),
    ]]
    style_cmds: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    for idx, (lbl, src, val, is_bold) in enumerate(table_rows, start=1):
        clean_lbl = lbl.replace("ℹ️ ", "").strip()
        if is_bold:
            data.append([
                Paragraph(f"<b>{clean_lbl}</b>", st_cell_b),
                Paragraph(f"<b>{src}</b>", st_cell_b),
                Paragraph(f"<b>{val:,.3f}</b>", st_cell_rb),
            ])
            style_cmds.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#EFF6FF")))
        else:
            data.append([
                Paragraph(clean_lbl, st_cell),
                Paragraph(src, st_cell),
                Paragraph(f"{val:,.3f}", st_cell_r),
            ])
            if idx % 2 == 0:
                style_cmds.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#F8FAFC")))

    main_tbl = Table(data, colWidths=[106 * mm, 47 * mm, 33 * mm], repeatRows=1)
    main_tbl.setStyle(TableStyle(style_cmds))
    story.append(main_tbl)

    if notes.strip():
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(f"<b>Notes de clôture :</b> {notes.strip()}", st_cell))

    story.append(Spacer(1, 6 * mm))
    sig_tbl = Table(
        [[
            Paragraph("<b>Direction / Gérance</b><br/><br/><i>Cachet et signature :</i>", st_cell),
            Paragraph("<b>Comptable / Commissaire aux comptes</b><br/><br/><i>Visa et signature :</i>", st_cell),
        ]],
        colWidths=[93 * mm, 93 * mm],
        rowHeights=[24 * mm],
    )
    sig_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (0, 0), 0.5, colors.HexColor("#94A3B8")),
        ("BOX", (1, 0), (1, 0), 0.5, colors.HexColor("#94A3B8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(sig_tbl)

    footer_txt = f"État de Résultat {annee} — {societe_nom} (SCE Tunisien)"

    def _make_canvas(*args: Any, **kw: Any) -> Any:
        kw.pop("draw_center_cut", None)
        return _NumberedCanvas(*args, footer_left=footer_txt, draw_center_cut=False, **kw)

    doc.build(story, canvasmaker=_make_canvas)
    return output_path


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
        self._soc_mf = ""
        self._loading = False
        self._last_res: dict[str, float] = {}
        self._last_table_rows: list[tuple[str, str, float, bool]] = []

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
            fr.setStyleSheet(f"background:{bg}; border-radius:8px; border:1px solid {COLORS['border']}; padding:6px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 5, 8, 5)
            lt = QLabel(title)
            lt.setStyleSheet(f"font-size:8.5pt; font-weight:600; color:{COLORS['text_secondary']}; border:none; background:transparent;")
            lv = QLabel("0.000 D")
            lv.setStyleSheet(f"font-size:13pt; font-weight:bold; color:{fg}; border:none; background:transparent;")
            fl.addWidget(lt); fl.addWidget(lv)
            return fr, lv

        c1, self._kpi_marge = _card("📊 Marge Brute", COLORS['info_light'], COLORS['info'])
        c2, self._kpi_rex = _card("🏭 Rés. Exploitation", COLORS['success_light'], COLORS['success'])
        c3, self._kpi_rc = _card("📘 Rés. Avant Impôt", COLORS['success_light'], COLORS['success'])
        c4, self._kpi_rnet = _card("💎 Résultat Net", COLORS['surface_alt'], COLORS['kpi_mun'])
        c5, self._kpi_rf = _card("🏛️ Résultat Fiscal", COLORS['warning_light'], COLORS['warning'])
        for c in (c1, c2, c3, c4, c5):
            cards.addWidget(c)
        vl.addLayout(cards)

        # Onglets : Tableau État de Résultat | Ajustements & Fiscal
        tabs = QTabWidget()

        # Onglet 1 : Tableau État de Résultat synthétique
        tab_tbl = QWidget()
        tl = QVBoxLayout(tab_tbl)
        self._lbl_alert_loyers = QLabel("")
        self._lbl_alert_loyers.setWordWrap(True)
        self._lbl_alert_loyers.setVisible(False)
        self._lbl_alert_loyers.setStyleSheet(
            "background:#FEF3C7; color:#92400E; border:1px solid #F59E0B; "
            "border-radius:6px; padding:6px 10px; font-weight:600; font-size:8.8pt;"
        )
        tl.addWidget(self._lbl_alert_loyers)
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

        grp_opt = QGroupBox("⚙️ Règles d'agrégation depuis les factures & règles fiscales")
        go = QVBoxLayout(grp_opt)
        go_row1 = QHBoxLayout()
        self._chk_ex_immo = QCheckBox("Exclure les immobilisations des charges directes (et leur TVA non déd. → Classe 2)")
        self._chk_ex_immo.setChecked(True)
        self._chk_tva_nd = QCheckBox("Inclure la TVA non déductible en charge")
        self._chk_tva_nd.setChecked(True)
        go_row1.addWidget(self._chk_ex_immo); go_row1.addWidget(self._chk_tva_nd)
        go.addLayout(go_row1)
        self._chk_reint_esp = QCheckBox("Réintégrer automatiquement les achats payés en espèces ≥ 5 000 DT HT (Art. 14 CIRPPIS)")
        self._chk_reint_esp.setChecked(True)
        go.addWidget(self._chk_reint_esp)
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

        grp_ch = QGroupBox("🧾 Ajustements manuels complémentaires (hors registres auto · Classes 61/65/68/73/75/78)")
        gc = QGridLayout(grp_ch)
        self._sp_autres_ch = self._dspin()
        self._sp_ch_fin = self._dspin()
        self._sp_prod_fin = self._dspin()
        self._sp_amort = self._dspin()
        self._sp_prov_dot = self._dspin()
        self._sp_prov_rep = self._dspin()
        self._sp_autres_pr = self._dspin()
        self._sp_plus_val = self._dspin(allow_neg=True)
        self._sp_impot_man = self._dspin()
        gc.addWidget(QLabel("Autres charges d'exploitation (61/62/63) :"), 0, 0)
        gc.addWidget(self._sp_autres_ch, 0, 1)
        gc.addWidget(QLabel("Autres produits d'exploitation (73/74) :"), 0, 2)
        gc.addWidget(self._sp_autres_pr, 0, 3)
        gc.addWidget(QLabel("Dotations aux amortissements (681) :"), 1, 0)
        gc.addWidget(self._sp_amort, 1, 1)
        gc.addWidget(QLabel("Dotations aux provisions (6815/6817) :"), 1, 2)
        gc.addWidget(self._sp_prov_dot, 1, 3)
        gc.addWidget(QLabel("Reprises sur provisions (781) :"), 2, 0)
        gc.addWidget(self._sp_prov_rep, 2, 1)
        gc.addWidget(QLabel("Plus / Moins-values de cession (736/636) :"), 2, 2)
        gc.addWidget(self._sp_plus_val, 2, 3)
        gc.addWidget(QLabel("Charges financières (65) :"), 3, 0)
        gc.addWidget(self._sp_ch_fin, 3, 1)
        gc.addWidget(QLabel("Produits financiers (75) :"), 3, 2)
        gc.addWidget(self._sp_prod_fin, 3, 3)
        gc.addWidget(QLabel("Impôt sur bénéfices (si ≠ IS/IRPP auto) :"), 4, 0)
        gc.addWidget(self._sp_impot_man, 4, 1)
        al.addWidget(grp_ch)

        grp_fis = QGroupBox("🏛️ Tableau de Détermination du Résultat Fiscal")
        gf = QGridLayout(grp_fis)
        self._sp_reint = self._dspin()
        self._sp_deduc = self._dspin()
        self._sp_defic = self._dspin()
        self._sp_ard = self._dspin()
        gf.addWidget(QLabel("(+) Réintégrations fiscales (amendes, amort. excédentaires…) :"), 0, 0)
        gf.addWidget(self._sp_reint, 0, 1)
        gf.addWidget(QLabel("(−) Déductions fiscales (dividendes exonérés…) :"), 0, 2)
        gf.addWidget(self._sp_deduc, 0, 3)
        gf.addWidget(QLabel("(−) Déficits ordinaires reportables (N-1 à N-5, Art. 48) :"), 1, 0)
        gf.addWidget(self._sp_defic, 1, 1)
        gf.addWidget(QLabel("(−) Amortissements réputés différés (ARD — sans limite) :"), 1, 2)
        gf.addWidget(self._sp_ard, 1, 3)
        btn_calc_def = QPushButton("🔄 Calculer déficits N-1..N-5 && ARD depuis exercices antérieurs")
        btn_calc_def.setStyleSheet(_btn_style("#0369A1", "#FFFFFF"))
        btn_calc_def.clicked.connect(self._auto_calc_deficits)
        gf.addWidget(btn_calc_def, 2, 0, 1, 4)
        al.addWidget(grp_fis)

        self._txt_notes = QTextEdit()
        self._txt_notes.setMaximumHeight(65)
        self._txt_notes.setPlaceholderText("Notes comptables et fiscales de clôture…")
        al.addWidget(self._txt_notes)
        al.addStretch()
        tabs.addTab(tab_adj, "✏️ Ajustements Stocks, Provisions, Amortissements && Fiscal")

        vl.addWidget(tabs, stretch=1)

        # Connexions recalcul temps réel
        for sp in (
            self._sp_stk_ini, self._sp_stk_fin, self._sp_autres_ch, self._sp_ch_fin,
            self._sp_prod_fin, self._sp_amort, self._sp_prov_dot, self._sp_prov_rep,
            self._sp_autres_pr, self._sp_plus_val, self._sp_impot_man,
            self._sp_reint, self._sp_deduc, self._sp_defic, self._sp_ard,
        ):
            sp.valueChanged.connect(self._recalc)
        self._chk_ex_immo.toggled.connect(self._recalc)
        self._chk_tva_nd.toggled.connect(self._recalc)
        self._chk_reint_esp.toggled.connect(self._recalc)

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

        btn_pdf = QPushButton("🖨️ Exporter PDF (SCE)")
        btn_pdf.setStyleSheet(_btn_style("#0369A1", "#FFFFFF"))
        btn_pdf.clicked.connect(self._export_pdf)
        foot.addWidget(btn_pdf)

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
                self._soc_mf = (soc.identifiant_fiscal or "") if soc else ""
                self._lbl_soc.setText(f"<b>Société :</b> {self._soc_nom}")

                rec = session.query(EtatResultatAnnuel).filter_by(
                    societe_id=self.societe_id, annee=self.annee
                ).first()
                if rec:
                    self._chk_ex_immo.setChecked(bool(rec.exclure_immobilisations))
                    self._chk_tva_nd.setChecked(bool(rec.inclure_tva_non_ded))
                    self._chk_reint_esp.setChecked(
                        bool(getattr(rec, "reintegrer_especes_5000", True) if getattr(rec, "reintegrer_especes_5000", None) is not None else True)
                    )
                    self._sp_stk_ini.setValue(float(rec.stock_initial or 0.0))
                    self._sp_stk_fin.setValue(float(rec.stock_final or 0.0))
                    self._sp_autres_ch.setValue(float(rec.autres_charges_exploitation or 0.0))
                    self._sp_ch_fin.setValue(float(rec.charges_financieres or 0.0))
                    self._sp_prod_fin.setValue(float(getattr(rec, "produits_financiers", 0.0) or 0.0))
                    self._sp_amort.setValue(float(rec.dotations_amortissements or 0.0))
                    self._sp_prov_dot.setValue(float(getattr(rec, "dotations_provisions", 0.0) or 0.0))
                    self._sp_prov_rep.setValue(float(getattr(rec, "reprises_provisions", 0.0) or 0.0))
                    self._sp_autres_pr.setValue(float(rec.autres_produits or 0.0))
                    self._sp_plus_val.setValue(float(getattr(rec, "plus_values_cession", 0.0) or 0.0))
                    self._sp_impot_man.setValue(float(getattr(rec, "impot_societes_manuel", 0.0) or 0.0))
                    self._sp_reint.setValue(float(rec.reintegrations_fiscales or 0.0))
                    self._sp_deduc.setValue(float(rec.deductions_fiscales or 0.0))
                    self._sp_defic.setValue(float(rec.deficits_reportables or 0.0))
                    self._sp_ard.setValue(float(getattr(rec, "ard_reportables", 0.0) or 0.0))
                    self._txt_notes.setPlainText(rec.notes or "")
                else:
                    self._chk_ex_immo.setChecked(True)
                    self._chk_tva_nd.setChecked(True)
                    self._chk_reint_esp.setChecked(True)
                    for sp in (
                        self._sp_stk_ini, self._sp_stk_fin, self._sp_autres_ch, self._sp_ch_fin,
                        self._sp_prod_fin, self._sp_amort, self._sp_prov_dot, self._sp_prov_rep,
                        self._sp_autres_pr, self._sp_plus_val, self._sp_impot_man,
                        self._sp_reint, self._sp_deduc, self._sp_defic, self._sp_ard,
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
                reintegrer_especes_5000=self._chk_reint_esp.isChecked(),
                stock_initial=self._sp_stk_ini.value(),
                stock_final=self._sp_stk_fin.value(),
                autres_charges_exploitation=self._sp_autres_ch.value(),
                charges_financieres=self._sp_ch_fin.value(),
                produits_financiers=self._sp_prod_fin.value(),
                dotations_amortissements=self._sp_amort.value(),
                dotations_provisions=self._sp_prov_dot.value(),
                reprises_provisions=self._sp_prov_rep.value(),
                autres_produits=self._sp_autres_pr.value(),
                plus_values_cession=self._sp_plus_val.value(),
                impot_societes_manuel=self._sp_impot_man.value(),
                reintegrations_fiscales=self._sp_reint.value(),
                deductions_fiscales=self._sp_deduc.value(),
                deficits_reportables=self._sp_defic.value(),
                ard_reportables=self._sp_ard.value(),
            )
            self._last_res = res
        finally:
            session.close()

        nb_dup = int(res.get("nb_loyers_doublon_suspect", 0))
        if nb_dup > 0:
            self._lbl_alert_loyers.setText(
                f"⚠️ Risque de double comptage Loyers : {nb_dup} facture(s) d'achat ({res['loyers_doublon_suspect']:,.3f} DT HT) "
                f"correspondent à un bailleur ou contiennent « loyer », alors que {res['loyers_annuels']:,.3f} DT sont déjà déduits "
                "via les Contrats de location. Vérifiez que ces loyers ne sont pas comptés deux fois."
            )
            self._lbl_alert_loyers.setVisible(True)
        else:
            self._lbl_alert_loyers.setVisible(False)

        self._kpi_marge.setText(f"{res['marge_brute']:,.3f} D")
        self._kpi_rex.setText(f"{res['resultat_exploitation']:,.3f} D")
        self._kpi_rc.setText(f"{res['resultat_comptable']:,.3f} D")
        self._kpi_rnet.setText(f"{res['resultat_net']:,.3f} D")
        self._kpi_rf.setText(f"{res['resultat_fiscal']:,.3f} D")

        def _src_mix(auto_v: float, man_v: float, auto_lbl: str, man_lbl: str) -> str:
            has_a = abs(auto_v) > 1e-6
            has_m = abs(man_v) > 1e-6
            if has_a and has_m:
                return f"Auto ({auto_v:,.0f}) + Manuel ({man_v:,.0f})"
            if has_a:
                return f"Auto · {auto_lbl}"
            if has_m:
                return f"Manuel · {man_lbl}"
            return f"Auto + Manuel · {man_lbl}"

        v_src = "Auto · Factures Vente" + (f" (+{res['ventes_reprises_n1']:,.0f} N+1)" if res["ventes_reprises_n1"] else "")
        imp_src = f"Auto · Décl. ({res['impots_taxes_decl']:,.0f}) + Timbres ({res['timbres_achats']:,.0f})" if res["timbres_achats"] else "Auto · Déclarations"
        impot_src = (
            "Manuel · Saisie directe"
            if self._sp_impot_man.value() > 0.0
            else ("Auto · Déclaration IS / IRPP" if res["impot_benefices_auto"] > 0.0 else "Auto · IS/IRPP (non calculé)")
        )
        esp_hint = f" · {int(res['nb_achats_especes_nd'])} fact. espèces ≥5000" if res["nb_achats_especes_nd"] > 0 and self._chk_reint_esp.isChecked() else ""
        reint_src = _src_mix(res["reint_auto"], res["reintegrations_manuel"], f">9CV/Amendes{esp_hint}", "Fiscal")

        rows = [
            ("(+) Chiffre d'affaires HT (Ventes − Avoirs, hors N-1 + reprises N+1)", v_src, res["ventes_ht"], False),
            ("(−) Achats HT (hors N-1" + (", hors immobilisations)" if self._chk_ex_immo.isChecked() else ")"), "Auto · Factures Achat", -res["achats_ht"], False),
            ("    ℹ️ Dont achats d'immobilisations exclus (+ TVA ND immo pour mémoire)", f"Info · Cl.2 (TVA ND : {res['tva_non_ded_immo']:,.3f})", res["achats_immo_ht"], False),
            ("(−) TVA non déductible en charge (hors immobilisations)", "Auto · Factures Achat", -res["tva_non_ded"], False),
            ("(±) Variation de stocks (Stock initial − Stock final)", "Manuel · 603/713", -res["var_stocks"], False),
            ("(=) MARGE BRUTE COMPTABLE", "Sous-total", res["marge_brute"], True),
            ("(−) Loyers bruts annuels", "Auto · Contrats Location", -res["loyers_annuels"], False),
            ("(−) Charges de personnel (Salaires bruts + CNSS patronale)", f"Auto · Paie ({res['salaires_bruts']:,.0f} + {res['cnss_patronale']:,.0f})", -res["charges_personnel"], False),
            ("(−) Impôts & Taxes déductibles (TFP + FOPROLOS + TCL + Taxes CA + Timbres)", imp_src, -res["impots_taxes"], False),
            ("(−) Autres charges d'exploitation (frais généraux, assurances…)", _src_mix(res["frais_exp_auto"], res["autres_charges_manuel"], "Frais gén.", "61/62/63"), -res["autres_charges_exploitation"], False),
            ("(−) Dotations aux amortissements (681)", _src_mix(res["amort_auto"], res["dotations_amort_manuel"], "Registre Immo", "681"), -res["dotations_amortissements"], False),
            ("(−) Dotations aux provisions (6815/6817)", "Manuel · 6815/6817", -res["dotations_provisions"], False),
            ("(+) Reprises sur provisions (781)", "Manuel · 781", res["reprises_provisions"], False),
            ("(+) Autres produits d'exploitation (73/74)", _src_mix(res["produits_auto"], res["autres_produits_manuel"], "Registre Charges/Prod", "73/74"), res["autres_produits"], False),
            ("(=) RÉSULTAT D'EXPLOITATION", "Sous-total SCE", res["resultat_exploitation"], True),
            ("(+) Produits financiers (75)", _src_mix(res["produits_fin_auto"], res["produits_financiers_manuel"], "Registre Fin.", "75"), res["produits_financiers"], False),
            ("(−) Charges financières (intérêts, frais bancaires — 65)", _src_mix(res["frais_fin_auto"], res["charges_financieres_manuel"], "Registre Fin.", "65"), -res["charges_financieres"], False),
            ("(±) Plus / Moins-values nettes de cession d'immobilisations (736/636)", _src_mix(res["cessions_auto"], res["plus_values_manuel"], "Cessions Immo", "736/636"), res["plus_values_cession"], False),
            ("(=) RÉSULTAT COMPTABLE AVANT IMPÔT", "Total Comptable", res["resultat_comptable"], True),
            ("(−) Impôt sur les bénéfices (IS / IRPP + CSS Entreprise)", impot_src, -res["impot_benefices"], False),
            ("(=) RÉSULTAT NET COMPTABLE DE L'EXERCICE", "Résultat Net SCE", res["resultat_net"], True),
            ("(+) Réintégrations fiscales (>9 CV, amendes, espèces ≥ 5 000 DT…)", reint_src, res["reintegrations_fiscales"], False),
            ("(−) Déductions fiscales", "Manuel · Fiscal", -res["deductions_fiscales"], False),
            ("(−) Déficits ordinaires reportables (N-1 à N-5)", "Manuel · Art. 48", -res["deficits_reportables"], False),
            ("(−) Amortissements réputés différés (ARD — sans limite)", "Manuel · Art. 48", -res["ard_reportables"], False),
            ("(=) RÉSULTAT FISCAL IMPOSABLE (BASE IRPP / IS)", "Total Fiscal", res["resultat_fiscal"], True),
        ]
        self._last_table_rows = rows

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
        from compat_bridge import require_write
        if not require_write(self):
            return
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
            rec.reintegrer_especes_5000 = self._chk_reint_esp.isChecked()
            rec.stock_initial = self._sp_stk_ini.value()
            rec.stock_final = self._sp_stk_fin.value()
            rec.autres_charges_exploitation = self._sp_autres_ch.value()
            rec.charges_financieres = self._sp_ch_fin.value()
            rec.produits_financiers = self._sp_prod_fin.value()
            rec.dotations_amortissements = self._sp_amort.value()
            rec.dotations_provisions = self._sp_prov_dot.value()
            rec.reprises_provisions = self._sp_prov_rep.value()
            rec.autres_produits = self._sp_autres_pr.value()
            rec.plus_values_cession = self._sp_plus_val.value()
            rec.impot_societes_manuel = self._sp_impot_man.value()
            rec.reintegrations_fiscales = self._sp_reint.value()
            rec.deductions_fiscales = self._sp_deduc.value()
            rec.deficits_reportables = self._sp_defic.value()
            rec.ard_reportables = self._sp_ard.value()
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
        from compat_bridge import require_write
        if not require_write(self):
            return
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
            loy_prod = round(float(self._last_res.get("loyers_produits_annuels", 0.0) or 0.0), 3)
            if rec.regime == "IS":
                rec.benefice_fiscal = rf
                prod_fin = round(float(self._last_res.get("produits_financiers", 0.0) or 0.0), 3)
                rec.is_produits_fonciers = loy_prod
                rec.is_produits_financiers = prod_fin
                rec.is_produits_inclus_benefice = True
            else:
                rec.rev_fonciers_brut = loy_prod
                rec.benefice_fiscal = max(0.0, round(rf - loy_prod, 3)) if loy_prod > 0.0 else rf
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

    def _auto_calc_deficits(self):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            info = calculer_deficits_reportables_anterieurs(session, self.societe_id, self._spin_annee.value())
        finally:
            session.close()
        def_ord = float(info.get("deficits_ordinaires", 0.0) or 0.0)  # type: ignore[arg-type]
        ard_val = float(info.get("ard_reportables", 0.0) or 0.0)  # type: ignore[arg-type]
        details_raw = info.get("details", [])
        details_list = details_raw if isinstance(details_raw, list) else []
        self._sp_defic.setValue(def_ord)
        self._sp_ard.setValue(ard_val)
        resume = "\n".join(f"• {d}" for d in details_list) if details_list else "• Aucun exercice antérieur enregistré."
        styled_info(
            self,
            "Reports déficitaires calculés (Art. 48 CIRPPIS)",
            f"Déficits ordinaires reportables (N-5..N-1) : {def_ord:,.3f} DT\n"
            f"Amortissements réputés différés (ARD) : {ard_val:,.3f} DT\n\n"
            f"Historique analysé :\n{resume}",
        )

    def _export_pdf(self):
        if not self._last_res or not self._last_table_rows:
            styled_warning(self, "Vide", "Aucun résultat calculé à exporter.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exporter État de Résultat (PDF SCE)",
            f"Etat_Resultat_SCE_{self._soc_nom.replace(' ', '_')}_{self._spin_annee.value()}.pdf",
            "PDF (*.pdf)",
        )
        if not path:
            return
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            generer_etat_resultat_pdf(
                output_path=path,
                societe_nom=self._soc_nom,
                matricule_fiscal=self._soc_mf,
                annee=self._spin_annee.value(),
                res=self._last_res,
                table_rows=self._last_table_rows,
                notes=self._txt_notes.toPlainText(),
            )
            styled_info(self, "PDF généré", f"État de Résultat SCE enregistré :\n{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            logger.error(f"_export_pdf EtatResultat: {e}", exc_info=True)
            styled_critical(self, "Erreur Export PDF", str(e))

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
