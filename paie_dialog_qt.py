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
from PySide6.QtCore import Qt, Slot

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
    jours_absences_payees: float = 0.0,
    primes_detail: Optional[list[dict[str, Any]]] = None,
    primes_rubriques: Optional[dict[str, float]] = None,
    mode_remuneration: str = "MENSUEL",
    heures_travaillees: Optional[float] = None,
) -> dict[str, Any]:
    """Calcule le salaire brut mensuel à partir du pointage, du mode de rémunération
    (MENSUEL / JOURNALIER / HORAIRE) et du régime de travail (48 h ou 40 h).
    - MENSUEL    : proratise le salaire mensuel sur (Jrs Trav. + Fériés + Congés + Abs. Payées) / base_jours.
    - JOURNALIER : taux journalier × (Jrs Trav. + Fériés + Congés + Abs. Payées).
    - HORAIRE    : taux horaire × (Heures travaillées + heures fériés/congés/abs. payées).
    - Calcule les primes selon leur formule réglementaire si `primes_detail` ou `primes_rubriques` est fourni.
    - Calcule les heures supplémentaires selon l'Art. 90 du Code du Travail tunisien."""
    from config_manager import calculer_heures_sup, calculer_primes_selon_pointage
    b_jrs = float(base_jours or 26.0)
    if b_jrs <= 0.0:
        b_jrs = 26.0
    mode_r = (mode_remuneration or "MENSUEL").strip().upper()
    if mode_r not in ("MENSUEL", "JOURNALIER", "HORAIRE"):
        mode_r = "MENSUEL"
    j_t = max(0.0, float(jours_travailles or 0.0))
    j_f = max(0.0, float(jours_feries or 0.0))
    j_c = max(0.0, float(jours_conges or 0.0))
    j_ap = max(0.0, float(jours_absences_payees or 0.0))
    total_jrs = max(0.0, j_t + j_f + j_c + j_ap)
    base_ref = max(0.0, float(salaire_base_ref or 0.0))
    pr_ref = max(0.0, float(primes_ref or 0.0))

    h_mois = 208.0 if (regime_horaire or "48h") != "40h" else (173.0 + 1.0 / 3.0)
    # En Tunisie : 48h/6j = 8 h/jour et 40h/5j = 8 h/jour (si 40h sur 6j/sem., base >= 24 -> 40/6 = 6.667 h/j)
    h_par_j = (40.0 / 6.0) if ((regime_horaire or "48h") == "40h" and b_jrs >= 24.0) else 8.0
    h_base_mois = round(b_jrs * h_par_j, 2)
    heures_trav_calc = round(j_t * h_par_j, 2)
    heures_payees_calc = round(total_jrs * h_par_j, 2)

    if mode_r == "JOURNALIER":
        ratio = total_jrs / b_jrs
        base_prorata = round(base_ref * total_jrs, 3)
        mt_conges = round(base_ref * j_c, 3) if j_c > 0.0 else 0.0
        mt_abs_p = round(base_ref * j_ap, 3) if j_ap > 0.0 else 0.0
        base_hs_mensuel = round(base_ref * b_jrs, 3)
    elif mode_r == "HORAIRE":
        if heures_travaillees is not None and float(heures_travaillees) >= 0.0:
            heures_trav_calc = round(float(heures_travaillees), 2)
            heures_payees_calc = round(heures_trav_calc + (j_f + j_c + j_ap) * h_par_j, 2)
        ratio = heures_payees_calc / h_base_mois if h_base_mois > 0.0 else 0.0
        base_prorata = round(base_ref * heures_payees_calc, 3)
        mt_conges = round(base_ref * round(j_c * h_par_j, 2), 3) if j_c > 0.0 else 0.0
        mt_abs_p = round(base_ref * round(j_ap * h_par_j, 2), 3) if j_ap > 0.0 else 0.0
        base_hs_mensuel = round(base_ref * h_mois, 3)
    else:
        ratio = total_jrs / b_jrs
        base_prorata = round(base_ref * ratio, 3)
        mt_conges = round(base_ref * (j_c / b_jrs), 3) if j_c > 0.0 else 0.0
        mt_abs_p = round(base_ref * (j_ap / b_jrs), 3) if j_ap > 0.0 else 0.0
        base_hs_mensuel = base_ref

    base_trav = round(max(0.0, base_prorata - mt_conges - mt_abs_p), 3)
    primes_ventilation: Optional[dict[str, Any]] = None
    if primes_detail or primes_rubriques:
        j_t_primes = (heures_trav_calc / h_par_j) if (mode_r == "HORAIRE" and h_par_j > 0.0) else j_t
        primes_ventilation = calculer_primes_selon_pointage(
            primes_detail=primes_detail,
            primes_rubriques=primes_rubriques,
            jours_travailles=j_t_primes,
            jours_feries=j_f,
            jours_conges=j_c,
            jours_absences_payees=j_ap,
            base_jours=b_jrs,
        )
        primes_prorata = float(primes_ventilation["total"])
    else:
        primes_prorata = round(pr_ref * ratio, 3)
    hs_res = calculer_heures_sup(base_hs_mensuel, heures_sup, regime_horaire=regime_horaire)
    mt_hsup = hs_res["montant"]
    brut = round(base_prorata + primes_prorata + mt_hsup, 3)
    return {
        "mode_remuneration": mode_r,
        "taux_unitaire": base_ref,
        "heures_travaillees": heures_trav_calc,
        "heures_payees": heures_payees_calc,
        "ratio": round(ratio, 6),
        "salaire_base_prorata": base_prorata,
        "salaire_base_travaille": base_trav,
        "montant_conges": mt_conges,
        "montant_absences_payees": mt_abs_p,
        "primes_prorata": primes_prorata,
        "primes_ventilation": primes_ventilation,
        "montant_heures_sup": mt_hsup,
        "taux_horaire": hs_res["taux_horaire"],
        "h_25": hs_res["h_25"],
        "h_50": hs_res["h_50"],
        "h_75": hs_res["h_75"],
        "salaire_brut": brut,
    }


def _get_prof_val(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _ferie_day_num(entry: Any) -> Optional[int]:
    if not isinstance(entry, dict):
        return None
    d_raw = entry.get("day")
    if isinstance(d_raw, int) and 1 <= d_raw <= 31:
        return d_raw
    s = str(entry.get("date", "") or "").strip()
    if len(s) >= 2 and "/" in s:
        try:
            d_val = int(s.split("/", 1)[0])
            if 1 <= d_val <= 31:
                return d_val
        except ValueError:
            pass
    return None


def calculer_pointage_salarie(
    tiers_obj: Any,
    annee: int,
    mois: int,
    base_jours_mois: float = 26.0,
    cal_info: Optional[dict[str, Any]] = None,
    jours_feries_defaut: float = 0.0,
    jours_feries_override: Optional[float] = None,
    jours_conges: float = 0.0,
    jours_absences_payees: float = 0.0,
    jours_absences_non_payees: float = 0.0,
) -> dict[str, Any]:
    """Calcule l'éligibilité, la capacité de présence (entrée/sortie en cours de mois),
    les jours fériés payés sur la période de présence et les jours travaillés nets :

      Jrs Trav. = max(0, Capacité présence - Jrs Fériés - Jrs Congés - Abs. Payées - Abs. Non Payées)

    Accepte un objet ORM `Tiers` ou un dict profil contenant `date_entree`, `date_sortie`, `salarie_actif`.
    """
    import calendar

    base_m = max(1.0, float(base_jours_mois or 26.0))
    j_fer_full = float(
        cal_info.get("jours_feries_payes", jours_feries_defaut)
        if isinstance(cal_info, dict)
        else jours_feries_defaut
    )
    de = _get_prof_val(tiers_obj, "date_entree", None)
    if de is None or not hasattr(de, "year"):
        return {
            "eligible": False, "capacite_presence": 0.0, "jours_feries": 0.0,
            "jours_travailles": 0.0, "prorata_periode": False,
        }
    if (de.year, de.month) > (annee, mois):
        return {
            "eligible": False, "capacite_presence": 0.0, "jours_feries": 0.0,
            "jours_travailles": 0.0, "prorata_periode": False,
        }

    actif_flag = _get_prof_val(tiers_obj, "salarie_actif", True)
    ds = _get_prof_val(tiers_obj, "date_sortie", None)
    if ds is not None and hasattr(ds, "year"):
        if (ds.year, ds.month) < (annee, mois):
            return {
                "eligible": False, "capacite_presence": 0.0, "jours_feries": 0.0,
                "jours_travailles": 0.0, "prorata_periode": False,
            }
    elif actif_flag is False:
        return {
            "eligible": False, "capacite_presence": 0.0, "jours_feries": 0.0,
            "jours_travailles": 0.0, "prorata_periode": False,
        }

    nb_jours_mois = calendar.monthrange(annee, mois)[1]
    jour_debut = de.day if ((de.year, de.month) == (annee, mois) and de.day > 1) else 1
    jour_fin = (
        ds.day
        if (ds is not None and hasattr(ds, "year") and (ds.year, ds.month) == (annee, mois) and ds.day < nb_jours_mois)
        else nb_jours_mois
    )
    if jour_fin < jour_debut:
        return {
            "eligible": False, "capacite_presence": 0.0, "jours_feries": 0.0,
            "jours_travailles": 0.0, "prorata_periode": True,
        }

    is_prorata = (jour_debut > 1 or jour_fin < nb_jours_mois)
    mode = str(cal_info.get("mode", "") or "") if isinstance(cal_info, dict) else ""

    if not is_prorata:
        capacite_presence = base_m
        j_fer = j_fer_full
    else:
        jours_presence_cal = max(0, jour_fin - jour_debut + 1)
        ratio_cal = jours_presence_cal / float(nb_jours_mois)
        liste_feries = cal_info.get("liste_feries") if isinstance(cal_info, dict) else None
        if isinstance(liste_feries, list):
            j_fer = float(
                sum(
                    1
                    for f in liste_feries
                    if (d_num := _ferie_day_num(f)) is not None
                    and jour_debut <= d_num <= jour_fin
                    and str(f.get("sur_repos", "0")) != "1"
                )
            )
        else:
            j_fer = round(j_fer_full * ratio_cal, 1)

        if mode == "calendaire":
            capacite_presence = float(jours_presence_cal)
        else:
            if isinstance(cal_info, dict) and "repos_effectif" in cal_info:
                repos_set = set(int(x) for x in (cal_info.get("repos_effectif") or []))
            elif mode in ("ouvres", "forfait_22") or (not mode and base_m <= 22.5):
                repos_set = {5, 6}
            else:
                repos_set = {6}
            ouv_mois = sum(
                1 for d in range(1, nb_jours_mois + 1) if date(annee, mois, d).weekday() not in repos_set
            )
            ouv_pres = sum(
                1 for d in range(jour_debut, jour_fin + 1) if date(annee, mois, d).weekday() not in repos_set
            )
            if mode in ("ouvrables", "ouvres") and abs(base_m - float(ouv_mois)) < 0.01:
                capacite_presence = float(ouv_pres)
            elif ouv_mois > 0:
                capacite_presence = round(base_m * (ouv_pres / float(ouv_mois)), 1)
            else:
                capacite_presence = round(base_m * ratio_cal, 1)

    j_fer_eff = float(jours_feries_override) if jours_feries_override is not None else j_fer
    j_cong = max(0.0, float(jours_conges or 0.0))
    j_ap = max(0.0, float(jours_absences_payees or 0.0))
    j_anp = max(0.0, float(jours_absences_non_payees or 0.0))
    j_trav = max(0.0, round(capacite_presence - j_fer_eff - j_cong - j_ap - j_anp, 1))
    return {
        "eligible": True,
        "capacite_presence": round(capacite_presence, 1),
        "jours_feries": round(j_fer_eff, 1),
        "jours_travailles": j_trav,
        "prorata_periode": is_prorata,
    }


def verifier_eligibilite_et_prorata_entree(
    tiers_obj: Any,
    annee: int,
    mois: int,
    jours_travailles_defaut: float = 26.0,
    jours_feries_defaut: float = 0.0,
    cal_info: Optional[dict[str, Any]] = None,
) -> tuple[bool, float, float]:
    """Vérifie si un salarié est éligible à la paie de `(annee, mois)` selon `date_entree`
    et `date_sortie`, et retourne `(eligible, jours_travailles, jours_feries)`.

    - Si `date_entree` est vide ou postérieure à `(annee, mois)` -> `(False, 0.0, 0.0)`.
    - Si `date_sortie` est antérieure à `(annee, mois)` (ou salarié inactif sans `date_sortie`) -> `(False, 0.0, 0.0)`.
    - Si `date_entree` et/ou `date_sortie` tombent dans `(annee, mois)` -> calcule les jours
      travaillés et fériés exactement sur la fenêtre de présence `[jour_debut, jour_fin]`.
    """
    base_m = float(
        cal_info.get("base_jours", jours_travailles_defaut + jours_feries_defaut)
        if isinstance(cal_info, dict)
        else (jours_travailles_defaut + jours_feries_defaut)
    )
    res = calculer_pointage_salarie(
        tiers_obj=tiers_obj,
        annee=annee,
        mois=mois,
        base_jours_mois=base_m if base_m > 0.0 else 26.0,
        cal_info=cal_info,
        jours_feries_defaut=jours_feries_defaut,
    )
    return bool(res["eligible"]), float(res["jours_travailles"]), float(res["jours_feries"])



def calculer_irpp_css_formule2(
    imposable_mensuel: float,
    cum_imp_prev: float = 0.0,
    cum_irpp_prev: float = 0.0,
    cum_css_prev: float = 0.0,
    nb_mois_prev: int = 0,
    mois: int = 1,
    nb_payes_an: int = 12,
    chef_famille: bool = False,
    nb_enfants: int = 0,
    nb_enfants_etudiants: int = 0,
    nb_enfants_handicapes: int = 0,
    parents_charge: int = 0,
    autres_deductions_irpp: float = 0.0,
    css_taux_pct: float = 0.5,
    bareme: Optional[list[tuple[float, float]]] = None,
    use_cumul: bool = True,
) -> dict[str, float]:
    """Calcule l'IRPP et la CSS mensuels selon la Formule IRPP N°2 (PolyPaye / Barème LF 2025-2026) :
      1. Annualisation sur `nb_payes_an` (12) mois :
         `Sal_Imp_Annuel = Cumul_Imp_Paye + Imposable_Mois * (12 - Nbr_Payes)`
      2. Frais professionnels 10 % plafonnés à 2 000 D (tronqués à 3 décimales) + abattements familiaux.
      3. Arrondi du revenu net imposable annuel au dinar supérieur (`math.ceil`).
      4. Barème progressif IRPP 2025/2026 + CSS sur l'assiette nette arrondie (si > 5 000 D).
      5. Prorata mensuel :
         - Si `Nbr_Payes < 12` (hors liquidation) : `Annuel * Imposable_Mois / Sal_Imp_Annuel`
         - Mois de liquidation (12e paie / décembre) : `Annuel - Cumul_Deja_Paye`
    """
    import math

    imp_m = max(0.0, round(float(imposable_mensuel or 0.0), 3))
    if imp_m <= 0.0:
        return {
            "rev_annuel": 0.0,
            "rev_net_arr": 0.0,
            "irpp_annuel": 0.0,
            "css_annuel": 0.0,
            "irpp_mois": 0.0,
            "css_mois": 0.0,
        }

    nb_an = max(1, nb_payes_an or 12)
    has_prev = use_cumul and float(cum_imp_prev or 0.0) > 0.0
    nb_prev = max(0, nb_mois_prev or 0) if has_prev else 0
    nb_payes = min(nb_an, nb_prev + 1)
    cum_imp_courant = (float(cum_imp_prev or 0.0) if has_prev else 0.0) + imp_m
    # En mode cumulatif sur un mois calendrier connu (ex: décembre pour un salarié entré en cours d'année),
    # ne pas extrapoler au-delà de la fin de l'exercice fiscal (mois restants = nb_an - max(nb_payes, mois)).
    mois_eff = max(nb_payes, mois) if (use_cumul and mois is not None and mois >= 1) else nb_payes
    nb_restants = max(0, nb_an - mois_eff)
    rev_annuel = round(cum_imp_courant + imp_m * nb_restants, 3)

    # Frais professionnels : 10 % plafonné à 2 000 D (tronqué à 3 décimales comme PolyPaye)
    frais_pro = min(2000.0, math.floor(rev_annuel * 0.10 * 1000.0 + 1e-9) / 1000.0)

    ded_chef = 300.0 if chef_famille else 0.0
    # Art. 40 CIRPPIS : plafond global de 4 premiers enfants pour (étudiants 1 000 DT + autres enfants 100 DT) ;
    # les enfants handicapés (2 000 DT) restent sans limite de rang.
    nb_etud_cap = min(4, max(0, nb_enfants_etudiants or 0))
    nb_enf_cap = min(max(0, 4 - nb_etud_cap), max(0, nb_enfants or 0))
    ded_enf = nb_enf_cap * 100.0
    ded_etud = nb_etud_cap * 1000.0
    ded_hand = max(0, nb_enfants_handicapes or 0) * 2000.0
    ded_par = min(2, max(0, parents_charge or 0)) * min(450.0, round(rev_annuel * 0.05, 3))
    ded_autres = max(0.0, float(autres_deductions_irpp or 0.0))
    tot_ded = round(frais_pro + ded_chef + ded_enf + ded_etud + ded_hand + ded_par + ded_autres, 3)

    rev_net = max(0.0, round(rev_annuel - tot_ded, 3))
    rev_net_arr = float(math.ceil(rev_net)) if rev_net > 0.0 else 0.0

    # Barème IRPP (défaut : barème LF 2025/2026)
    tranches = bareme or [
        (5000.0, 0.0),
        (10000.0, 15.0),
        (20000.0, 25.0),
        (30000.0, 30.0),
        (40000.0, 33.0),
        (50000.0, 36.0),
        (70000.0, 38.0),
        (float("inf"), 40.0),
    ]
    irpp_an = 0.0
    borne_inf = 0.0
    for plafond_raw, taux_raw in tranches:
        plafond = float("inf") if plafond_raw is None else float(plafond_raw)
        taux_dec = float(taux_raw) / 100.0 if float(taux_raw) > 1.0 else float(taux_raw)
        if rev_net_arr <= borne_inf:
            break
        part = min(rev_net_arr, plafond) - borne_inf
        if part > 0.0:
            irpp_an += part * taux_dec
        borne_inf = plafond
    irpp_an = round(irpp_an, 3)

    css_pct = max(0.0, float(css_taux_pct or 0.0))
    css_an = round(rev_net_arr * (css_pct / 100.0), 3) if rev_net_arr > 5000.0 else 0.0

    # Prorata mensuel Formule N°2 : liquidation au 12e mois (ou dernier mois de l'exercice), sinon prorata imp_m / rev_annuel
    is_liquidation = has_prev and ((nb_payes >= nb_an) or (mois is not None and mois >= nb_an))
    if is_liquidation:
        irpp_m = round(max(0.0, irpp_an - float(cum_irpp_prev or 0.0)), 3)
        css_m = round(max(0.0, css_an - float(cum_css_prev or 0.0)), 3)
    elif rev_annuel > 0.0:
        irpp_m = round(irpp_an * imp_m / rev_annuel, 3)
        css_m = round(css_an * imp_m / rev_annuel, 3)
    else:
        irpp_m = 0.0
        css_m = 0.0

    return {
        "rev_annuel": rev_annuel,
        "rev_net_arr": rev_net_arr,
        "irpp_annuel": irpp_an,
        "css_annuel": css_an,
        "irpp_mois": irpp_m,
        "css_mois": css_m,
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
    primes_non_cnss: float = 0.0,
    primes_non_imposables: float = 0.0,
) -> dict[str, float]:
    """Calcule CNSS salariale, CNSS patronale (+AT), imposable, IRPP/RS, CSS et Net.

    - `primes_non_cnss` : part des primes exonérées de CNSS (exclue de la base CNSS salariale & patronale).
    - `primes_non_imposables` : part des primes non imposables à l'IRPP (exclue de la base imposable IRPP & CSS).
    Ces primes restent intégrées dans `salaire_brut` et dans `net_a_payer`.
    """
    brut = max(0.0, float(salaire_brut or 0.0))
    excl_cnss = min(brut, max(0.0, float(primes_non_cnss or 0.0)))
    excl_imp = min(brut, max(0.0, float(primes_non_imposables or 0.0)))
    base_cnss = max(0.0, round(brut - excl_cnss, 3))
    cnss = round(base_cnss * (max(0.0, float(taux_cnss_pct or 0.0)) / 100.0), 3)
    cnss_pat = round(base_cnss * (max(0.0, float(taux_cnss_patronale_pct or 0.0)) / 100.0), 3)
    imposable = max(0.0, round(brut - excl_imp - cnss, 3))

    if auto_irpp:
        f2 = calculer_irpp_css_formule2(
            imposable_mensuel=imposable,
            chef_famille=chef_famille,
            nb_enfants=nb_enfants,
            nb_enfants_etudiants=nb_enfants_etudiants,
            nb_enfants_handicapes=nb_enfants_handicapes,
            parents_charge=parents_charge,
            autres_deductions_irpp=autres_deductions_irpp,
            css_taux_pct=css_taux_pct,
            bareme=bareme,
            use_cumul=False,
        )
        rs_irpp = f2["irpp_mois"]
        css_m = f2["css_mois"]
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
    from utils_fiscal import active_declarations_for_year

    active_decl_ids = list(active_declarations_for_year(session, societe_id, annee).keys())
    q_all = session.query(PaieMensuelle).filter(
        PaieMensuelle.societe_id == societe_id,
        PaieMensuelle.annee == annee,
    )
    if active_decl_ids:
        q_all = q_all.filter(
            (PaieMensuelle.declaration_id.is_(None))
            | (PaieMensuelle.declaration_id.in_(active_decl_ids))
        )
    all_rows = q_all.order_by(PaieMensuelle.mois.asc(), PaieMensuelle.id.asc()).all()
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

    cum_by_tid: dict[int, tuple[float, float, float, int]] = {}
    cum_by_nom: dict[str, tuple[float, float, float, int]] = {}

    def _add_cumul(row: Any) -> None:
        imp = float(row.salaire_imposable or 0.0)
        irpp = float(row.rs_irpp or 0.0)
        css = float(row.css_salarie or 0.0)
        if imp <= 0.0 and irpp <= 0.0 and css <= 0.0:
            return
        if row.tiers_id:
            oi, or_, oc, om = cum_by_tid.get(int(row.tiers_id), (0.0, 0.0, 0.0, 0))
            cum_by_tid[int(row.tiers_id)] = (oi + imp, or_ + irpp, oc + css, om + 1)
        nk = (row.salarie_nom or "").strip().lower()
        if nk:
            oi, or_, oc, om = cum_by_nom.get(nk, (0.0, 0.0, 0.0, 0))
            cum_by_nom[nk] = (oi + imp, or_ + irpp, oc + css, om + 1)

    for m in sorted(by_month.keys()):
        if m <= mois_depart:
            for row in by_month[m]:
                _add_cumul(row)

    nb_an_cfg = max(1, round(float(pcfg.get("nb_mois_paie", 12.0) or 12.0)))
    use_cumul_cfg = bool(pcfg.get("irpp_cumulatif", True))
    try:
        from models import Societe
        soc_p = session.get(Societe, societe_id)
        if soc_p is not None and getattr(soc_p, "paie_irpp_cumulatif", None) is not None:
            use_cumul_cfg = bool(soc_p.paie_irpp_cumulatif)
    except Exception:
        pass

    mois_recalcules: list[int] = []
    lignes_maj = 0
    for m in sorted(by_month.keys()):
        if m <= mois_depart:
            continue
        rows_m = by_month[m]
        if any(bool(getattr(r, "est_cloturee", False)) for r in rows_m):
            break

        decl_ids: set[int] = set()
        for row in rows_m:
            # Ne pas écraser l'IRPP différentiel des mois supplémentaires (13e/14e mois, primes annuelles)
            if (getattr(row, "type_paie", None) or "MENSUEL") != "MENSUEL":
                _add_cumul(row)
                continue
            imp_m = round(float(row.salaire_imposable or 0.0), 3)
            if imp_m > 0.0:
                nk = (row.salarie_nom or "").strip().lower()
                c_prev = (
                    cum_by_tid.get(int(row.tiers_id)) if row.tiers_id else None
                ) or cum_by_nom.get(nk) or (0.0, 0.0, 0.0, 0)
                cum_imp_prev, cum_irpp_prev, cum_css_prev, nb_mois_prev = c_prev
                f2 = calculer_irpp_css_formule2(
                    imposable_mensuel=imp_m,
                    cum_imp_prev=cum_imp_prev,
                    cum_irpp_prev=cum_irpp_prev,
                    cum_css_prev=cum_css_prev,
                    nb_mois_prev=nb_mois_prev,
                    mois=m,
                    nb_payes_an=nb_an_cfg,
                    chef_famille=bool(getattr(row, "chef_famille", False)),
                    nb_enfants=int(getattr(row, "nb_enfants", 0) or 0),
                    nb_enfants_etudiants=int(getattr(row, "nb_enfants_etudiants", 0) or 0),
                    nb_enfants_handicapes=int(getattr(row, "nb_enfants_handicapes", 0) or 0),
                    parents_charge=int(getattr(row, "parents_charge", 0) or 0),
                    autres_deductions_irpp=float(getattr(row, "autres_deductions_irpp", 0.0) or 0.0),
                    css_taux_pct=css_pct,
                    bareme=bar,
                    use_cumul=use_cumul_cfg,
                )
                row.rs_irpp = f2["irpp_mois"]
                row.css_salarie = f2["css_mois"]
                brut_r = float(row.salaire_brut or 0.0)
                cnss_r = float(row.retenue_cnss or 0.0)
                base_net = (brut_r - cnss_r) if brut_r > 0.0 else imp_m
                row.net_a_payer = round(max(0.0, base_net - row.rs_irpp - row.css_salarie), 3)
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
    def __init__(
        self,
        parent,
        db_manager,
        societe_id: int,
        ligne: Any = None,
        annee: Optional[int] = None,
        mois: Optional[int] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.ligne = ligne
        self.annee = annee
        self.mois = mois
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
        from config_manager import get_paie_config, calculer_calendrier_mois
        from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
        import json as _json
        pcfg = get_paie_config()
        def_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
        base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
        def_css = float(pcfg.get("taux_css", 0.5))
        raw_bar = pcfg.get("bareme_irpp")
        self._bareme_irpp = parse_bareme_irpp_json(_json.dumps(raw_bar)) if raw_bar else None
        self._regimes_primes: dict[str, dict[str, bool]] = {}
        self._dlg_cal_info: Optional[dict[str, Any]] = None
        self._picked_tiers_meta: dict[str, Any] = {}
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
                if self.annee and self.mois:
                    _cal_cfg_d = dict(pcfg.get("calendrier_paie") or {})
                    if soc_obj is not None:
                        if getattr(soc_obj, "paie_mode_calendrier", None):
                            _cal_cfg_d["mode"] = str(soc_obj.paie_mode_calendrier)
                        if getattr(soc_obj, "paie_regime_horaire", None):
                            _cal_cfg_d["regime_horaire"] = str(soc_obj.paie_regime_horaire)
                    self._dlg_cal_info = calculer_calendrier_mois(self.annee, self.mois, _cal_cfg_d)
                try:
                    from grilles_salaires_dialog_qt import get_active_regimes_primes
                    _ref_d = date(self.annee, self.mois, 1) if (self.annee and self.mois) else date.today()
                    self._regimes_primes = get_active_regimes_primes(session, self.societe_id, _ref_d)
                except Exception:
                    self._regimes_primes = {}
                salaries = session.query(Tiers).filter(
                    tiers_role_filter(TypeTiers.SALARIE),
                    or_(
                        Tiers.salarie_societe_id == self.societe_id,
                        and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self.societe_id),
                    ),
                ).order_by(Tiers.nom).all()
                current_tid = getattr(self.ligne, "tiers_id", None) if self.ligne is not None else None
                for t in salaries:
                    de = getattr(t, "date_entree", None)
                    if t.id != current_tid:
                        if de is None or not hasattr(de, "year"):
                            continue
                        if self.annee is not None and self.mois is not None:
                            if (de.year, de.month) > (self.annee, self.mois):
                                continue
                    dn = getattr(t, "date_naissance", None)
                    dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                    actif_flag = getattr(t, "salarie_actif", True)
                    tag_inactif = " [Sorti]" if actif_flag is False else ""
                    lbl_info = f"{t.cin or 'sans CIN'}" + (f" · né(e) {dn_str}" if dn_str else "")
                    _b_ref = float(getattr(t, "salaire_base", 0.0) or 0.0)
                    _p_tr = float(getattr(t, "prime_transport", 0.0) or 0.0)
                    _p_pr = float(getattr(t, "prime_presence", 0.0) or 0.0)
                    _p_rd = float(getattr(t, "prime_rendement", 0.0) or 0.0)
                    _p_an = float(getattr(t, "prime_anciennete", 0.0) or 0.0)
                    _p_au = float(getattr(t, "autres_primes", 0.0) or 0.0)
                    if self.annee and self.mois:
                        try:
                            from grilles_salaires_dialog_qt import resoudre_remuneration_a_date
                            _soc_gid_f = getattr(soc_obj, "grille_salaire_id", None) if soc_obj is not None else None
                            _res_d = resoudre_remuneration_a_date(
                                session, t, self.annee, self.mois,
                                societe_id=self.societe_id, societe_grille_id=_soc_gid_f,
                            )
                            _b_ref = _res_d["salaire_base"]
                            _p_tr = _res_d["prime_transport"]
                            _p_pr = _res_d["prime_presence"]
                            _p_rd = _res_d["prime_rendement"]
                            _p_an = _res_d["prime_anciennete"]
                            _p_au = _res_d["autres_primes"]
                        except Exception:
                            pass
                    _p_ref = round(_p_tr + _p_pr + _p_rd + _p_an + _p_au, 3)
                    brut_ref = round(_b_ref + _p_ref, 3) if (_b_ref + _p_ref) > 0.0 else float(getattr(t, "salaire_brut_mensuel", 0.0) or 0.0)
                    _j_cong_t = 0.0
                    _j_ap_t = 0.0
                    _j_anp_t = 0.0
                    if self.annee and self.mois and t.id:
                        try:
                            from conges_absences_dialog_qt import get_synthese_conges_mois
                            _syn_t = get_synthese_conges_mois(session, int(t.id), self.annee, self.mois)
                            _j_cong_t = float(_syn_t["jours_conges"])
                            _j_ap_t = float(_syn_t["jours_absences_payees"])
                            _j_anp_t = float(_syn_t["jours_absences_non_payees"])
                        except Exception:
                            pass
                    self._cb_tiers.addItem(
                        f"{t.nom}{tag_inactif} ({lbl_info})",
                        userData={
                            "id": t.id,
                            "nom": t.nom or "",
                            "cin": t.cin or "",
                            "dn": dn,
                            "mat_cnss": getattr(t, "matricule_cnss", None) or "",
                            "date_entree": de,
                            "date_sortie": getattr(t, "date_sortie", None),
                            "salarie_actif": actif_flag,
                            "j_conges": _j_cong_t,
                            "j_abs_payees": _j_ap_t,
                            "j_abs_non_payees": _j_anp_t,
                            "chef": bool(getattr(t, "chef_famille", False)),
                            "nb_enf": int(getattr(t, "nb_enfants_charge", 0) or 0),
                            "nb_etud": int(getattr(t, "nb_enfants_etudiants", 0) or 0),
                            "nb_hand": int(getattr(t, "nb_enfants_handicapes", 0) or 0),
                            "nb_par": int(getattr(t, "parents_charge", 0) or 0),
                            "autres_ded": float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0),
                            "salaire_base": _b_ref,
                            "prime_transport": _p_tr,
                            "prime_presence": _p_pr,
                            "prime_rendement": _p_rd,
                            "prime_anciennete": _p_an,
                            "autres_primes": _p_au,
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
        self._sp_jrs_cong = _mk_pt(0.0, 31.0, 1, "Jours de congé annuel payés (déduits du solde)")
        self._sp_jrs_abs_p = _mk_pt(0.0, 15.0, 1, "Absences exceptionnelles payées (mariage, circoncision, naissance, décès…)")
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

        self._cb_ligne_mode_remun = QComboBox()
        self._cb_ligne_mode_remun.addItem("Mensuel", "MENSUEL")
        self._cb_ligne_mode_remun.addItem("Jour.", "JOURNALIER")
        self._cb_ligne_mode_remun.addItem("Horaire", "HORAIRE")
        self._cb_ligne_mode_remun.setMaximumWidth(78)
        self._cb_ligne_mode_remun.setToolTip("Mode de rémunération : Mensuel, Journalier (DT/j) ou Horaire (DT/h)")
        self._sp_heures_trav = _mk_pt(0.0, 310.0, 1, "Heures normales travaillées (utilisé en mode Horaire)")
        self._sp_heures_trav.setMaximumWidth(62)

        row_pt.addWidget(self._cb_ligne_mode_remun)
        row_pt.addWidget(QLabel("Trav.:")); row_pt.addWidget(self._sp_jrs_trav)
        row_pt.addWidget(QLabel("H.Tr:")); row_pt.addWidget(self._sp_heures_trav)
        row_pt.addWidget(QLabel("Fér.:")); row_pt.addWidget(self._sp_jrs_fer)
        row_pt.addWidget(QLabel("Cong.:")); row_pt.addWidget(self._sp_jrs_cong)
        row_pt.addWidget(QLabel("Abs.P:")); row_pt.addWidget(self._sp_jrs_abs_p)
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
        btn_primes_cat = QPushButton("🎁 Primes")
        btn_primes_cat.setToolTip("Choisir et personnaliser les primes du catalogue pour ce salarié")
        btn_primes_cat.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_primes_cat.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_primes_cat.clicked.connect(self._open_primes_picker)
        row_brut.addWidget(QLabel("<b>Salaire Brut * :</b>"))
        row_brut.addWidget(self._sp_brut, stretch=1)
        row_brut.addWidget(self._lbl_tot_primes)
        row_brut.addWidget(btn_primes_cat)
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

    def _open_primes_picker(self):
        """Ouvre le sélecteur de primes du catalogue pour ce salarié avec montants modifiables."""
        from config_manager import (
            RUBRIQUES_PRIMES,
            get_primes_catalogue,
            get_primes_salarie,
            save_primes_salarie,
            agreger_primes_par_rubrique,
        )

        cat = get_primes_catalogue()
        if not cat:
            styled_info(
                self,
                "Catalogue vide",
                "Ajoutez d'abord des primes dans Paramétrage Paie & CNSS → onglet « Primes & Attribution ».",
            )
            return

        tdata = self._cb_tiers.currentData()
        tid = tdata.get("id") if isinstance(tdata, dict) else (self.ligne.tiers_id if self.ligne else None)
        saved_map: dict[str, dict] = {}
        if tid is not None:
            for sp in get_primes_salarie(int(tid)):
                ck = str(sp.get("code", "")).strip()
                if ck:
                    saved_map[ck] = sp

        cur_rubs = {
            "prime_transport": self._sp_prime_transport.value(),
            "prime_presence": self._sp_prime_presence.value(),
            "prime_rendement": self._sp_prime_rendement.value(),
            "prime_anciennete": self._sp_prime_anciennete.value(),
            "autres_primes": self._sp_autres_primes.value(),
        }
        rub_labels = dict(RUBRIQUES_PRIMES)

        dlg = QDialog(self)
        dlg.setWindowTitle("🎁 Attribuer / Modifier les primes du salarié")
        dlg.setModal(True)
        dlg.setMinimumSize(560, 380)
        vl = QVBoxLayout(dlg)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        lbl_h = QLabel(
            "Cochez les primes à attribuer à ce salarié et ajustez librement les montants si besoin :"
        )
        lbl_h.setWordWrap(True)
        vl.addWidget(lbl_h)

        tbl = QTableWidget(0, 4)
        tbl.setHorizontalHeaderLabels(["Attribuer", "Prime", "Rubrique", "Montant (DT)"])
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tbl.setColumnWidth(0, 72)
        tbl.setColumnWidth(2, 160)
        tbl.setColumnWidth(3, 115)

        used_rub: set[str] = set()
        for item in cat:
            r = tbl.rowCount()
            tbl.insertRow(r)
            code = item["code"]
            lib = item["libelle"]
            rub = item["rubrique"]
            def_m = float(item.get("montant", 0.0) or 0.0)

            if saved_map:
                if code in saved_map:
                    checked = True
                    mnt = float(saved_map[code].get("montant", def_m) or 0.0)
                else:
                    checked = False
                    mnt = def_m
            else:
                v_cur = float(cur_rubs.get(rub, 0.0) or 0.0)
                if v_cur > 0.0 and rub not in used_rub and (code == rub or item.get("par_defaut")):
                    checked = True
                    mnt = v_cur
                    used_rub.add(rub)
                else:
                    checked = False
                    mnt = def_m

            it_c = QTableWidgetItem("")
            it_c.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it_c.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            it_c.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_c.setData(
                Qt.ItemDataRole.UserRole,
                {
                    "code": code,
                    "libelle": lib,
                    "rubrique": rub,
                    "mode_calcul": item.get("mode_calcul", "PRORATA_PAYE"),
                    "soumis_cnss": bool(item.get("soumis_cnss", True)),
                    "imposable": bool(item.get("imposable", True)),
                },
            )
            tbl.setItem(r, 0, it_c)

            it_l = QTableWidgetItem(lib)
            it_l.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 1, it_l)

            it_r = QTableWidgetItem(rub_labels.get(rub, rub))
            it_r.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 2, it_r)

            it_m = QTableWidgetItem(f"{mnt:.3f}")
            it_m.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl.setItem(r, 3, it_m)

        vl.addWidget(tbl, stretch=1)

        chk_save_tiers = QCheckBox("Mémoriser ces primes comme référence permanente pour ce salarié (fiche Tiers)")
        chk_save_tiers.setChecked(tid is not None)
        chk_save_tiers.setEnabled(tid is not None)
        vl.addWidget(chk_save_tiers)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("✅ Appliquer")
        b_ok.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_ok.clicked.connect(dlg.accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_ca.clicked.connect(dlg.reject)
        btns.addWidget(b_ok)
        btns.addWidget(b_ca)
        vl.addLayout(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        chosen: list[dict] = []
        for r in range(tbl.rowCount()):
            it_c = tbl.item(r, 0)
            if it_c is None or it_c.checkState() != Qt.CheckState.Checked:
                continue
            meta = it_c.data(Qt.ItemDataRole.UserRole)
            if not isinstance(meta, dict):
                continue
            it_m = tbl.item(r, 3)
            mnt = _parse_float_cell(it_m.text() if it_m else "0")
            chosen.append({
                "code": meta["code"],
                "libelle": meta["libelle"],
                "rubrique": meta["rubrique"],
                "mode_calcul": meta.get("mode_calcul", "PRORATA_PAYE"),
                "soumis_cnss": bool(meta.get("soumis_cnss", True)),
                "imposable": bool(meta.get("imposable", True)),
                "montant": max(0.0, mnt),
            })

        agg = agreger_primes_par_rubrique(chosen)
        self._ref_primes = {
            "transport": agg["prime_transport"],
            "presence": agg["prime_presence"],
            "rendement": agg["prime_rendement"],
            "anciennete": agg["prime_anciennete"],
            "autres": agg["autres_primes"],
        }
        self._syncing_brut = True
        try:
            self._sp_prime_transport.setValue(agg["prime_transport"])
            self._sp_prime_presence.setValue(agg["prime_presence"])
            self._sp_prime_rendement.setValue(agg["prime_rendement"])
            self._sp_prime_anciennete.setValue(agg["prime_anciennete"])
            self._sp_autres_primes.setValue(agg["autres_primes"])
        finally:
            self._syncing_brut = False
        self._on_base_or_primes_changed()

        if tid is not None and chk_save_tiers.isChecked():
            save_primes_salarie(int(tid), chosen)
            session = self.db_manager.get_session() if self.db_manager else None
            if session:
                try:
                    from models import Tiers
                    t_obj = session.get(Tiers, int(tid))
                    if t_obj is not None:
                        t_obj.prime_transport = agg["prime_transport"]
                        t_obj.prime_presence = agg["prime_presence"]
                        t_obj.prime_rendement = agg["prime_rendement"]
                        t_obj.prime_anciennete = agg["prime_anciennete"]
                        t_obj.autres_primes = agg["autres_primes"]
                        session.commit()
                except Exception as e:
                    session.rollback()
                    logger.warning(f"_open_primes_picker save Tiers: {e}")
                finally:
                    session.close()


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
        mode_rem = str(self._cb_ligne_mode_remun.currentData() or "MENSUEL") if hasattr(self, "_cb_ligne_mode_remun") else "MENSUEL"
        h_trav_in = self._sp_heures_trav.value() if (mode_rem == "HORAIRE" and hasattr(self, "_sp_heures_trav") and self._sp_heures_trav.value() > 0.0) else None
        _pr_rub_in = {
            "prime_transport": float(self._ref_primes.get("transport", 0.0) or 0.0),
            "prime_presence": float(self._ref_primes.get("presence", 0.0) or 0.0),
            "prime_rendement": float(self._ref_primes.get("rendement", 0.0) or 0.0),
            "prime_anciennete": float(self._ref_primes.get("anciennete", 0.0) or 0.0),
            "autres_primes": float(self._ref_primes.get("autres", 0.0) or 0.0),
        }
        if sum(_pr_rub_in.values()) <= 0.0:
            _pr_rub_in = {
                "prime_transport": self._sp_prime_transport.value(),
                "prime_presence": self._sp_prime_presence.value(),
                "prime_rendement": self._sp_prime_rendement.value(),
                "prime_anciennete": self._sp_prime_anciennete.value(),
                "autres_primes": self._sp_autres_primes.value(),
            }
        pt = calculer_brut_depuis_pointage(
            salaire_base_ref=base_ref,
            primes_ref=pr_ref,
            jours_travailles=self._sp_jrs_trav.value(),
            jours_feries=self._sp_jrs_fer.value(),
            jours_conges=self._sp_jrs_cong.value(),
            jours_absences_payees=self._sp_jrs_abs_p.value(),
            heures_sup=self._sp_hsup.value(),
            base_jours=self._sp_base_jrs.value(),
            regime_horaire=str(self._cb_ligne_regime.currentData() or "48h"),
            primes_rubriques=_pr_rub_in,
            mode_remuneration=mode_rem,
            heures_travaillees=h_trav_in,
        )
        self._last_montant_hsup = round(float(pt.get("montant_heures_sup", 0.0) or 0.0), 3)
        if mode_rem == "HORAIRE" and hasattr(self, "_sp_heures_trav"):
            self._sp_heures_trav.setValue(float(pt.get("heures_travaillees", 0.0) or 0.0))
            _reg_l = str(self._cb_ligne_regime.currentData() or "48h")
            h_par_j = (40.0 / 6.0) if (_reg_l == "40h" and self._sp_base_jrs.value() >= 24.0) else 8.0
            if h_trav_in is not None and h_par_j > 0.0:
                self._sp_jrs_trav.setValue(round(h_trav_in / h_par_j, 2))
        vent = pt.get("primes_ventilation") or {}
        self._syncing_brut = True
        try:
            self._sp_base.setValue(pt["salaire_base_prorata"])
            if sum(self._ref_primes.values()) > 0:
                self._sp_prime_transport.setValue(round(float(vent.get("prime_transport", 0.0) or 0.0), 3))
                self._sp_prime_presence.setValue(round(float(vent.get("prime_presence", 0.0) or 0.0), 3))
                self._sp_prime_rendement.setValue(round(float(vent.get("prime_rendement", 0.0) or 0.0), 3))
                self._sp_prime_anciennete.setValue(round(float(vent.get("prime_anciennete", 0.0) or 0.0), 3))
                self._sp_autres_primes.setValue(round(float(vent.get("autres_primes", 0.0) or 0.0), 3))
            primes_now = round(
                self._sp_prime_transport.value() + self._sp_prime_presence.value()
                + self._sp_prime_rendement.value() + self._sp_prime_anciennete.value()
                + self._sp_autres_primes.value() + self._last_montant_hsup, 3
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
        self._picked_tiers_meta = dict(data)
        self._ref_primes = {
            "transport": float(data.get("prime_transport", 0.0) or 0.0),
            "presence": float(data.get("prime_presence", 0.0) or 0.0),
            "rendement": float(data.get("prime_rendement", 0.0) or 0.0),
            "anciennete": float(data.get("prime_anciennete", 0.0) or 0.0),
            "autres": float(data.get("autres_primes", 0.0) or 0.0),
        }
        if self._sp_brut.value() == 0.0:
            if self.ligne is None and self.annee and self.mois:
                base_j = float((self._dlg_cal_info or {}).get("base_jours", self._sp_base_jrs.value()) or 26.0)
                j_c = float(data.get("j_conges", 0.0) or 0.0)
                j_ap = float(data.get("j_abs_payees", 0.0) or 0.0)
                j_anp = float(data.get("j_abs_non_payees", 0.0) or 0.0)
                pt_m = calculer_pointage_salarie(
                    data, self.annee, self.mois,
                    base_jours_mois=base_j,
                    cal_info=self._dlg_cal_info,
                    jours_conges=j_c,
                    jours_absences_payees=j_ap,
                    jours_absences_non_payees=j_anp,
                )
                self._sp_base_jrs.setValue(base_j)
                self._sp_jrs_fer.setValue(float(pt_m["jours_feries"]))
                self._sp_jrs_cong.setValue(j_c)
                self._sp_jrs_abs_p.setValue(j_ap)
                self._sp_jrs_trav.setValue(float(pt_m["jours_travailles"]))
                self._apply_pointage_to_remun()
                return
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
        # Sélectionner le Tiers lié dans _cb_tiers (sans écraser les montants de la ligne)
        tid_l = getattr(l, "tiers_id", None)
        matched_data = None
        if tid_l is not None:
            for idx_t in range(self._cb_tiers.count()):
                td = self._cb_tiers.itemData(idx_t)
                if isinstance(td, dict) and td.get("id") == tid_l:
                    self._cb_tiers.blockSignals(True)
                    self._cb_tiers.setCurrentIndex(idx_t)
                    self._cb_tiers.blockSignals(False)
                    matched_data = td
                    break
        self._ed_nom.setText(l.salarie_nom or "")
        self._ed_cin.setText(l.cin or "")
        mat_cnss_val = l.matricule_cnss or (matched_data.get("mat_cnss", "") if matched_data else "")
        self._ed_cnss.setText(mat_cnss_val)
        if matched_data and matched_data.get("dn") is not None and hasattr(matched_data["dn"], "year"):
            from PySide6.QtCore import QDate
            dn_t = matched_data["dn"]
            self._ed_dn.setDate(QDate(dn_t.year, dn_t.month, dn_t.day))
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
        _m_rem_l = str(getattr(l, "mode_remuneration", None) or (matched_data.get("mode_remuneration") if matched_data else None) or "MENSUEL").upper()
        if hasattr(self, "_cb_ligne_mode_remun"):
            idx_mr = self._cb_ligne_mode_remun.findData(_m_rem_l)
            self._cb_ligne_mode_remun.setCurrentIndex(idx_mr if idx_mr >= 0 else 0)
        if hasattr(self, "_sp_heures_trav"):
            self._sp_heures_trav.setValue(float(getattr(l, "heures_travaillees", None) or 0.0))
        _j_trav_raw = getattr(l, "jours_travailles", None)
        self._sp_jrs_trav.setValue(float(_j_trav_raw) if _j_trav_raw is not None else 26.0)
        self._sp_jrs_fer.setValue(float(getattr(l, "jours_feries", None) or 0.0))
        self._sp_jrs_cong.setValue(float(getattr(l, "jours_conges", None) or 0.0))
        self._sp_jrs_abs_p.setValue(float(getattr(l, "jours_absences_payees", None) or 0.0))
        self._sp_hsup.setValue(float(getattr(l, "heures_sup", None) or 0.0))
        if matched_data is not None:
            _m_base = float(matched_data.get("salaire_base", 0.0) or 0.0)
            self._ref_base = _m_base if _m_base > 0.0 else float(getattr(l, "salaire_base", 0.0) or 0.0)
            self._ref_primes = {
                "transport": float(matched_data.get("prime_transport", 0.0) or 0.0),
                "presence": float(matched_data.get("prime_presence", 0.0) or 0.0),
                "rendement": float(matched_data.get("prime_rendement", 0.0) or 0.0),
                "anciennete": float(matched_data.get("prime_anciennete", 0.0) or 0.0),
                "autres": float(matched_data.get("autres_primes", 0.0) or 0.0),
            }
        else:
            self._ref_base = float(getattr(l, "salaire_base", 0.0) or 0.0)
        self._chk_auto_rs.setChecked(True)
        self._chk_rectif_manuel.setChecked(False)
        self._sp_rs.setValue(float(l.rs_irpp or 0.0))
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
        excl_cnss = 0.0
        excl_imp = 0.0
        if getattr(self, "_regimes_primes", None):
            try:
                from grilles_salaires_dialog_qt import calculer_bases_primes
                bp_res = calculer_bases_primes(
                    {
                        "prime_transport": self._sp_prime_transport.value(),
                        "prime_presence": self._sp_prime_presence.value(),
                        "prime_rendement": self._sp_prime_rendement.value(),
                        "prime_anciennete": self._sp_prime_anciennete.value(),
                        "autres_primes": self._sp_autres_primes.value(),
                    },
                    self._regimes_primes,
                )
                excl_cnss = bp_res["primes_non_cnss"]
                excl_imp = bp_res["primes_non_imposables"]
                if hasattr(self, "_lbl_tot_primes"):
                    parts_ex = []
                    if excl_cnss > 0.0:
                        parts_ex.append(f"{excl_cnss:.3f} hors CNSS")
                    if excl_imp > 0.0:
                        parts_ex.append(f"{excl_imp:.3f} non imp.")
                    sfx = f" ({' · '.join(parts_ex)})" if parts_ex else ""
                    self._lbl_tot_primes.setText(f"Primes : {bp_res['total_primes']:,.3f} D{sfx}")
            except Exception:
                excl_cnss = 0.0
                excl_imp = 0.0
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
            primes_non_cnss=excl_cnss,
            primes_non_imposables=excl_imp,
        )
        if rectif:
            cnss_s = round(self._sp_cnss_sal.value(), 3)
            imp = round(max(0.0, self._sp_brut.value() - excl_imp - cnss_s), 3)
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
        _j_c = round(self._sp_jrs_cong.value(), 2)
        _j_ap = round(self._sp_jrs_abs_p.value(), 2)
        _b_j = max(1.0, round(self._sp_base_jrs.value(), 1))
        _base_ref_c = self._ref_base if getattr(self, "_ref_base", 0.0) > 0.0 else round(self._sp_base.value(), 3)
        _mode_rem_acc = str(self._cb_ligne_mode_remun.currentData() or "MENSUEL").upper() if hasattr(self, "_cb_ligne_mode_remun") else "MENSUEL"
        _reg_acc = str(self._cb_ligne_regime.currentData() or "48h") if hasattr(self, "_cb_ligne_regime") else "48h"
        _h_par_j_acc = (40.0 / 6.0) if (_reg_acc == "40h" and _b_j >= 24.0) else 8.0
        if _mode_rem_acc == "JOURNALIER":
            _mt_cong = round(_base_ref_c * _j_c, 3) if _j_c > 0.0 else 0.0
            _mt_absp = round(_base_ref_c * _j_ap, 3) if _j_ap > 0.0 else 0.0
        elif _mode_rem_acc == "HORAIRE":
            _mt_cong = round(_base_ref_c * round(_j_c * _h_par_j_acc, 2), 3) if _j_c > 0.0 else 0.0
            _mt_absp = round(_base_ref_c * round(_j_ap * _h_par_j_acc, 2), 3) if _j_ap > 0.0 else 0.0
        else:
            _mt_cong = round(_base_ref_c * (_j_c / _b_j), 3) if _j_c > 0.0 else 0.0
            _mt_absp = round(_base_ref_c * (_j_ap / _b_j), 3) if _j_ap > 0.0 else 0.0
        _h_trav_acc = round(self._sp_heures_trav.value(), 2) if hasattr(self, "_sp_heures_trav") else 0.0
        _taux_u_acc = round(float(self._ref_base or self._sp_base.value()), 3)
        self.result_data = {
            "tiers_id": tid_val,
            "salarie_nom": nom,
            "cin": cin_raw or None,
            "date_naissance": dn_val,
            "matricule_cnss": self._ed_cnss.text().strip() or None,
            "mode_remuneration": _mode_rem_acc,
            "taux_unitaire": _taux_u_acc,
            "heures_travaillees": _h_trav_acc,
            "salaire_base": round(self._sp_base.value(), 3),
            "base_jours": _b_j,
            "jours_travailles": round(self._sp_jrs_trav.value(), 2),
            "jours_feries": round(self._sp_jrs_fer.value(), 2),
            "jours_conges": _j_c,
            "jours_absences_payees": _j_ap,
            "montant_conges": _mt_cong,
            "montant_absences_payees": _mt_absp,
            "heures_sup": round(self._sp_hsup.value(), 2),
            "montant_heures_sup": round(float(getattr(self, "_last_montant_hsup", 0.0) or 0.0), 3),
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
        "Sal. Base", "Total Primes", "Salaire Brut",
        "CNSS Sal.", "CNSS Pat.", "Imposable",
        "RS / IRPP", "CSS", "Net à payer", "TFP", "FOPRO"
    ]
    COL_NOM = 0
    COL_CIN = 1
    COL_DN = 2
    COL_JRS_TRAV = 3
    COL_JRS_FER = 4
    COL_JRS_CONG = 5
    COL_HSUP = 6
    COL_BASE = 7
    COL_PRIMES = 8
    COL_BRUT = 9
    COL_CNSS_SAL = 10
    COL_CNSS_PAT = 11
    COL_IMP = 12
    COL_RS = 13
    COL_CSS = 14
    COL_NET = 15
    COL_TFP = 16
    COL_FOPRO = 17

    POINTAGE_COLS = (3, 4, 5, 6)
    NUM_COLS = (7, 8, 9, 10, 11, 12, 13, 14, 15)
    CHK_COLS = (16, 17)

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
        self._cumul_prev_by_tiers: dict[int, tuple[float, float, float, int]] = {}
        self._cumul_prev_by_nom: dict[str, tuple[float, float, float, int]] = {}
        self._bareme_irpp: Optional[list[tuple[float, float]]] = None
        self._regimes_primes: dict[str, dict[str, bool]] = {}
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

        # Bandeau d'alerte : avancements d'échelon éligibles sur le mois de paie (masqué si aucun)
        self._echelon_eligibles_cache: list[dict[str, Any]] = []
        self._echelon_alert_bar = QFrame()
        self._echelon_alert_bar.setStyleSheet(
            "QFrame{background:#ECFDF5; border:1px solid #6EE7B7; border-radius:6px;}"
        )
        ech_lay = QHBoxLayout(self._echelon_alert_bar)
        ech_lay.setContentsMargins(10, 6, 10, 6)
        ech_lay.setSpacing(8)
        self._lbl_echelon_alert = QLabel("")
        self._lbl_echelon_alert.setWordWrap(True)
        self._lbl_echelon_alert.setStyleSheet("color:#065F46; font-weight:600; font-size:9pt; border:none;")
        ech_lay.addWidget(self._lbl_echelon_alert, stretch=1)
        btn_ech_apply = QPushButton("⚡ Appliquer les avancements…")
        btn_ech_apply.setStyleSheet(_btn_style("#059669", "#FFFFFF"))
        btn_ech_apply.clicked.connect(self._on_apply_echelon_avancements_from_paie)
        ech_lay.addWidget(btn_ech_apply)
        btn_ech_open = QPushButton("📜 Voir dans Grilles")
        btn_ech_open.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_ech_open.clicked.connect(lambda: self._open_grilles_salaires_dialog(tab_index=1))
        ech_lay.addWidget(btn_ech_open)
        self._echelon_alert_bar.setVisible(False)
        vl.addWidget(self._echelon_alert_bar)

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

        btn_grilles = QPushButton("📊 Grilles & Augment.")
        btn_grilles.setToolTip("Gérer les catégories, échelons, grilles de salaires, augmentations salariales et augmentations de primes")
        btn_grilles.setStyleSheet(_btn_style("#0369A1", "#FFFFFF"))
        btn_grilles.clicked.connect(self._open_grilles_salaires_dialog)

        btn_conges = QPushButton("🌴 Congés & Absences")
        btn_conges.setToolTip("Saisir les congés annuels, absences payées (mariage, circoncision, décès…) et consulter les soldes automatiques")
        btn_conges.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_conges.clicked.connect(self._open_conges_absences_dialog)

        for b in (btn_add_row, btn_load_sal, btn_mois_supp, btn_grilles, btn_conges, btn_paste, btn_import_xl, btn_save_grid, btn_form, btn_del, btn_copy_prev):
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
        self._cb_base_jrs.setFixedWidth(135)
        self._cb_base_jrs.currentIndexChanged.connect(self._on_base_jours_changed)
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

        btn_recalc_paie = QPushButton("🔄 Recalculer la paie")
        btn_recalc_paie.setToolTip(
            "Recharge les salaires de base, primes et situations familiales depuis les fiches Tiers "
            "et recalcule toutes les lignes (Brut, CNSS, Imposable, IRPP, CSS, Net) selon le pointage saisi"
        )
        btn_recalc_paie.setStyleSheet(_btn_style("#0D9488", "#FFFFFF"))
        btn_recalc_paie.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_recalc_paie.clicked.connect(self._recalculer_toute_paie)
        self._edit_buttons.append(btn_recalc_paie)
        opt_bar.addWidget(btn_recalc_paie)

        btn_dedup = QPushButton("🧹 Suppr. doublons")
        btn_dedup.setToolTip(
            "Détecte et supprime les lignes en double sur ce mois (ex. ancienne + nouvelle importation) "
            "en conservant la ligne la plus récente / complète"
        )
        btn_dedup.setStyleSheet(_btn_style("#EA580C", "#FFFFFF"))
        btn_dedup.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dedup.clicked.connect(self._dedupliquer_paie_courante)
        self._edit_buttons.append(btn_dedup)
        opt_bar.addWidget(btn_dedup)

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
            1: 80, 2: 84,
            3: 56, 4: 50, 5: 56, 6: 50,
            7: 84, 8: 84, 9: 88,
            10: 78, 11: 78, 12: 86, 13: 78, 14: 64, 15: 88,
            16: 42, 17: 48,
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

        btn_cnss_trim = QPushButton("💿 CNSS Trim. (Manuel/CD)")
        btn_cnss_trim.setToolTip(
            "Ouvrir la Déclaration Trimestrielle CNSS (DS) : mode manuel (PDF I16 + Bordereau) et support CD (fichier DS 122 car.)"
        )
        btn_cnss_trim.setStyleSheet(_btn_style("#0D9488", "#FFFFFF"))
        btn_cnss_trim.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cnss_trim.clicked.connect(self._open_cnss_trimestrielle)
        foot.addWidget(btn_cnss_trim)

        btn_docs_sal = QPushButton("📑 Documents Salarié")
        btn_docs_sal.setToolTip(
            "Imprimer / exporter en PDF les formulaires officiels : Certificat de Retenue IRPP, "
            "Demande d'Immatriculation CNSS et Déclaration de Recrutement (ANETI)"
        )
        btn_docs_sal.setStyleSheet(_btn_style("#1E3A8A", "#FFFFFF"))
        btn_docs_sal.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_docs_sal.clicked.connect(self._open_documents_salaries)
        foot.addWidget(btn_docs_sal)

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
        tot_base = tot_primes = tot_brut = tot_cnss = tot_pat = tot_imp = tot_rs = tot_css = tot_net = 0.0
        for r in range(n):
            def _val(col: int) -> float:
                it = self._table.item(r, col)
                return _parse_float_cell(it.text()) if it else 0.0
            tot_base += _val(self.COL_BASE)
            tot_primes += _val(self.COL_PRIMES)
            tot_brut += _val(self.COL_BRUT)
            tot_cnss += _val(self.COL_CNSS_SAL)
            tot_pat += _val(self.COL_CNSS_PAT)
            tot_imp += _val(self.COL_IMP)
            tot_rs += _val(self.COL_RS)
            tot_css += _val(self.COL_CSS)
            tot_net += _val(self.COL_NET)
        self._lbl_totals.setText(
            f"Effectif : {n}  |  Base : {tot_base:,.3f} D  |  Primes : {tot_primes:,.3f} D  |  "
            f"Brut : {tot_brut:,.3f} D  |  CNSS Sal. : {tot_cnss:,.3f} D  |  "
            f"CNSS Pat. : {tot_pat:,.3f} D  |  Coût Emp. : {tot_brut + tot_pat:,.3f} D  |  "
            f"RS+CSS : {tot_rs + tot_css:,.3f} D  |  Net : {tot_net:,.3f} D"
        )

    @staticmethod
    def _profile_primes_rubriques(prof: dict[str, Any]) -> Optional[dict[str, float]]:
        """Retourne le dict des 5 rubriques primes de référence si au moins une est renseignée."""
        rubs = {
            "prime_transport": float(prof.get("prime_transport_ref", 0.0) or 0.0),
            "prime_presence": float(prof.get("prime_presence_ref", 0.0) or 0.0),
            "prime_rendement": float(prof.get("prime_rendement_ref", 0.0) or 0.0),
            "prime_anciennete": float(prof.get("prime_anciennete_ref", 0.0) or 0.0),
            "autres_primes": float(prof.get("autres_primes_ref", 0.0) or 0.0),
        }
        return rubs if any(v > 0.0 for v in rubs.values()) else None

    @staticmethod
    def _extract_sal_profile(
        t,
        session: Any = None,
        annee: Optional[int] = None,
        mois: Optional[int] = None,
        societe_id: Optional[int] = None,
        societe_grille_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Extrait les paramètres IRPP et rémunération de référence d'une fiche Tiers Salarié.
        Si `(session, annee, mois)` sont fournis, résout automatiquement la version de grille
        et le barème daté des primes applicables à cette période."""
        if t is None:
            return {}
        p_tr = float(getattr(t, "prime_transport", 0.0) or 0.0)
        p_pr = float(getattr(t, "prime_presence", 0.0) or 0.0)
        p_rd = float(getattr(t, "prime_rendement", 0.0) or 0.0)
        p_an = float(getattr(t, "prime_anciennete", 0.0) or 0.0)
        p_au = float(getattr(t, "autres_primes", 0.0) or 0.0)
        base_ref_val = float(getattr(t, "salaire_base", 0.0) or 0.0)
        _from_bareme_primes = False
        if session is not None and annee and mois:
            try:
                from grilles_salaires_dialog_qt import resoudre_remuneration_a_date
                rem = resoudre_remuneration_a_date(
                    session, t, annee, mois,
                    societe_id=societe_id, societe_grille_id=societe_grille_id,
                )
                base_ref_val = rem["salaire_base"]
                p_tr = rem["prime_transport"]
                p_pr = rem["prime_presence"]
                p_rd = rem["prime_rendement"]
                p_an = rem["prime_anciennete"]
                p_au = rem["autres_primes"]
                _from_bareme_primes = str(rem.get("source_primes") or "") not in ("", "Fiche Tiers")
            except Exception:
                pass
        primes_sum = round(p_tr + p_pr + p_rd + p_an + p_au, 3)
        primes_ref = primes_sum if primes_sum > 0.0 else float(getattr(t, "total_primes", 0.0) or 0.0)
        if base_ref_val <= 0.0 and primes_ref <= 0.0:
            base_ref_val = float(getattr(t, "salaire_brut_mensuel", 0.0) or 0.0)
        primes_detail: list[dict[str, Any]] = []
        tid_ext = getattr(t, "id", None)
        if tid_ext is not None and not _from_bareme_primes:
            try:
                from config_manager import get_primes_salarie
                primes_detail = get_primes_salarie(int(tid_ext))
            except Exception:
                primes_detail = []
        return {
            "tiers_id": tid_ext,
            "matricule_cnss": getattr(t, "matricule_cnss", None) or "",
            "date_entree": getattr(t, "date_entree", None),
            "date_sortie": getattr(t, "date_sortie", None),
            "salarie_actif": getattr(t, "salarie_actif", True),
            "chef_famille": bool(getattr(t, "chef_famille", False)),
            "nb_enfants": int(getattr(t, "nb_enfants_charge", 0) or 0),
            "nb_enfants_etudiants": int(getattr(t, "nb_enfants_etudiants", 0) or 0),
            "nb_enfants_handicapes": int(getattr(t, "nb_enfants_handicapes", 0) or 0),
            "parents_charge": int(getattr(t, "parents_charge", 0) or 0),
            "autres_deductions": float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0),
            "mode_remuneration": str(getattr(t, "mode_remuneration", None) or "MENSUEL").upper(),
            "salaire_base_ref": base_ref_val,
            "primes_ref": primes_ref,
            "primes_detail": primes_detail,
            "prime_transport_ref": p_tr,
            "prime_presence_ref": p_pr,
            "prime_rendement_ref": p_rd,
            "prime_anciennete_ref": p_an,
            "autres_primes_ref": p_au,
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

    def _on_base_jours_changed(self) -> None:
        if self._loading_grid or self._table.rowCount() == 0:
            return
        for r in range(self._table.rowCount()):
            it_t = self._table.item(r, self.COL_JRS_TRAV)
            if it_t is not None:
                self._on_cell_changed(it_t)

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
                it_b = self._table.item(r, self.COL_BRUT)
                it_c = self._table.item(r, self.COL_CNSS_SAL)
                brut_v = _parse_float_cell(it_b.text()) if it_b is not None else 0.0
                cnss_v = _parse_float_cell(it_c.text()) if it_c is not None else 0.0
                base_net_v = (brut_v - cnss_v) if brut_v > 0.0 else imp_v
                net_v = round(max(0.0, base_net_v - rs_v - css_v), 3)
                for col_i, num_v in ((self.COL_RS, rs_v), (self.COL_CSS, css_v), (self.COL_NET, net_v)):
                    it_x = self._table.item(r, col_i)
                    if it_x is not None:
                        it_x.setText(f"{num_v:.3f}")
        finally:
            self._loading_grid = False
        self._dirty = True
        self._recalc_totals_bar()

    def _calc_irpp_css_for_row(self, r: int, imposable_mensuel: float) -> tuple[float, float]:
        """Calcule l'IRPP mensuel et la CSS mensuelle selon la Formule IRPP N°2 (PolyPaye)."""
        if imposable_mensuel <= 0.0:
            return 0.0, 0.0
        prof = self._row_sal_profile.get(r, {})
        use_cumul = bool(getattr(self, "_irpp_cumulatif", False)) and self._mois > 1
        cum_imp_prev = cum_irpp_prev = cum_css_prev = 0.0
        nb_mois_prev = 0
        if use_cumul:
            tid = prof.get("tiers_id")
            it_nom = self._table.item(r, self.COL_NOM)
            nom_k = (it_nom.text().strip().lower() if it_nom else "")
            cum_by_tid = self._cumul_prev_by_tiers.get(int(tid)) if tid is not None else None
            cum_imp_prev, cum_irpp_prev, cum_css_prev, nb_mois_prev = (
                cum_by_tid
                or self._cumul_prev_by_nom.get(nom_k)
                or (0.0, 0.0, 0.0, 0)
            )
        f2 = calculer_irpp_css_formule2(
            imposable_mensuel=imposable_mensuel,
            cum_imp_prev=cum_imp_prev,
            cum_irpp_prev=cum_irpp_prev,
            cum_css_prev=cum_css_prev,
            nb_mois_prev=nb_mois_prev,
            mois=self._mois,
            nb_payes_an=round(self._nb_mois_paie or 12.0),
            chef_famille=bool(prof.get("chef_famille", False)),
            nb_enfants=int(prof.get("nb_enfants", 0) or 0),
            nb_enfants_etudiants=int(prof.get("nb_enfants_etudiants", 0) or 0),
            nb_enfants_handicapes=int(prof.get("nb_enfants_handicapes", 0) or 0),
            parents_charge=int(prof.get("parents_charge", 0) or 0),
            autres_deductions_irpp=float(prof.get("autres_deductions", 0.0) or 0.0),
            css_taux_pct=self._taux_css,
            bareme=self._bareme_irpp,
            use_cumul=use_cumul,
        )
        return f2["irpp_mois"], f2["css_mois"]

    def _calc_primes_exclusions_for_row(self, row: int, primes_actuelles: Optional[float] = None) -> tuple[float, float]:
        """Retourne `(primes_non_cnss, primes_non_imposables)` pour la ligne `row`
        selon les primes configurées du salarié (si présentes) ou le barème primes actif."""
        prof = self._row_sal_profile.get(row, {})
        if not prof:
            return 0.0, 0.0
        p_detail = prof.get("primes_detail")
        if isinstance(p_detail, list) and p_detail:
            try:
                from config_manager import calculer_primes_selon_pointage
                def _g_col(col_i: int) -> float:
                    it = self._table.item(row, col_i) if hasattr(self, "_table") else None
                    return _parse_float_cell(it.text()) if it is not None else 0.0
                base_jrs = 26.0
                if hasattr(self, "_cb_base_jrs"):
                    try:
                        b_data = self._cb_base_jrs.currentData()
                        if isinstance(b_data, (int, float)) and float(b_data) > 0:
                            base_jrs = float(b_data)
                    except Exception:
                        pass
                res_p = calculer_primes_selon_pointage(
                    primes_detail=p_detail,
                    jours_travailles=_g_col(self.COL_JRS_TRAV),
                    jours_feries=_g_col(self.COL_JRS_FER),
                    jours_conges=_g_col(self.COL_JRS_CONG),
                    jours_absences_payees=float(prof.get("jours_absences_payees", 0.0) or 0.0),
                    base_jours=base_jrs,
                )
                return (
                    round(float(res_p.get("primes_non_cnss", 0.0) or 0.0), 3),
                    round(float(res_p.get("primes_non_imposables", 0.0) or 0.0), 3),
                )
            except Exception:
                pass
        reg = getattr(self, "_regimes_primes", None)
        if not reg:
            return 0.0, 0.0
        try:
            from grilles_salaires_dialog_qt import calculer_bases_primes
            primes_dict = {
                "prime_transport": float(prof.get("prime_transport_ref", 0.0) or 0.0),
                "prime_presence": float(prof.get("prime_presence_ref", 0.0) or 0.0),
                "prime_rendement": float(prof.get("prime_rendement_ref", 0.0) or 0.0),
                "prime_anciennete": float(prof.get("prime_anciennete_ref", 0.0) or 0.0),
                "autres_primes": float(prof.get("autres_primes_ref", 0.0) or 0.0),
            }
            bases = calculer_bases_primes(primes_dict, reg)
            tot_ref = bases["total_primes"]
            if tot_ref <= 0.0:
                return 0.0, 0.0
            ratio = 1.0
            if primes_actuelles is not None and primes_actuelles >= 0.0:
                ratio = min(1.0, max(0.0, float(primes_actuelles) / tot_ref))
            return (
                round(bases["primes_non_cnss"] * ratio, 3),
                round(bases["primes_non_imposables"] * ratio, 3),
            )
        except Exception:
            return 0.0, 0.0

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
                excl_cnss, excl_imp = self._calc_primes_exclusions_for_row(r, _get_num(self.COL_PRIMES))
                base_cnss = max(0.0, round(brut_v - excl_cnss, 3))
                cnss_s = round(base_cnss * (self._taux_cnss_sal / 100.0), 3)
                cnss_p = round(base_cnss * (self._taux_cnss_pat / 100.0), 3)
                imp = round(max(0.0, brut_v - excl_imp - cnss_s), 3)
                rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                net = round(max(0.0, brut_v - cnss_s - rs_auto - css_auto), 3)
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
                base_jrs = float(self._cb_base_jrs.currentData() or 26.0)
                j_abs_p_r = float(prof.get("jours_absences_payees", 0.0) or 0.0)
                j_abs_np_r = float(prof.get("jours_absences_non_payees", 0.0) or 0.0)
                if c in (self.COL_JRS_CONG, self.COL_JRS_FER):
                    if prof.get("date_entree") is not None:
                        pt_row = calculer_pointage_salarie(
                            prof,
                            self._annee,
                            self._mois,
                            base_jours_mois=base_jrs,
                            cal_info=self._cal_info,
                            jours_feries_override=_get_num(self.COL_JRS_FER),
                            jours_conges=_get_num(self.COL_JRS_CONG),
                            jours_absences_payees=j_abs_p_r,
                            jours_absences_non_payees=j_abs_np_r,
                        )
                        j_trav_auto = float(pt_row["jours_travailles"])
                    else:
                        j_trav_auto = max(
                            0.0,
                            round(base_jrs - _get_num(self.COL_JRS_FER) - _get_num(self.COL_JRS_CONG) - j_abs_p_r - j_abs_np_r, 1),
                        )
                    it_jt = self._table.item(r, self.COL_JRS_TRAV)
                    if it_jt is not None:
                        it_jt.setText(f"{j_trav_auto:.1f}")
                base_ref = float(prof.get("salaire_base_ref", 0.0) or 0.0)
                primes_ref = float(prof.get("primes_ref", 0.0) or 0.0)
                if base_ref > 0.0 or primes_ref > 0.0:
                    pt = calculer_brut_depuis_pointage(
                        salaire_base_ref=base_ref,
                        primes_ref=primes_ref,
                        jours_travailles=_get_num(self.COL_JRS_TRAV),
                        jours_feries=_get_num(self.COL_JRS_FER),
                        jours_conges=_get_num(self.COL_JRS_CONG),
                        jours_absences_payees=j_abs_p_r,
                        heures_sup=_get_num(self.COL_HSUP),
                        base_jours=base_jrs,
                        regime_horaire=self._regime_horaire,
                        primes_detail=prof.get("primes_detail"),
                        primes_rubriques=self._profile_primes_rubriques(prof),
                        mode_remuneration=str(prof.get("mode_remuneration", "MENSUEL")),
                    )
                    if str(prof.get("mode_remuneration", "MENSUEL")).upper() == "HORAIRE":
                        prof["heures_travaillees"] = float(pt.get("heures_travaillees", 0.0) or 0.0)
                    _set_num(self.COL_BASE, pt["salaire_base_prorata"])
                    _set_num(self.COL_PRIMES, round(pt["primes_prorata"] + pt["montant_heures_sup"], 3))
                    _set_num(self.COL_BRUT, pt["salaire_brut"])
                    _cascade_from_brut(pt["salaire_brut"])
                else:
                    # Fallback : si la ligne n'a pas de référence Tiers (ligne ajoutée/collée manuellement),
                    # recalculer tout de même Brut, CNSS, Imposable, RS/IRPP, CSS et Net depuis les montants présents
                    cur_base = _get_num(self.COL_BASE)
                    cur_primes = _get_num(self.COL_PRIMES)
                    cur_brut = round(cur_base + cur_primes, 3) if (cur_base > 0.0 or cur_primes > 0.0) else _get_num(self.COL_BRUT)
                    if cur_brut > 0.0:
                        _set_num(self.COL_BRUT, cur_brut)
                        _cascade_from_brut(cur_brut)
            elif c in self.NUM_COLS:
                val = _parse_float_cell(item.text())
                item.setText(f"{val:.3f}")
                if c in (self.COL_BASE, self.COL_PRIMES):
                    # Salaire de Base ou Total Primes modifié -> recalc Salaire Brut + cascade CNSS/IRPP/CSS/Net
                    brut_new = round(_get_num(self.COL_BASE) + _get_num(self.COL_PRIMES), 3)
                    _set_num(self.COL_BRUT, brut_new)
                    _cascade_from_brut(brut_new)
                elif c == self.COL_BRUT:
                    # Salaire Brut modifié -> calcul auto CNSS Sal. & Pat. + Imposable + IRPP & CSS + Net
                    _cascade_from_brut(val)
                elif c == self.COL_CNSS_SAL:
                    # CNSS Salariale rectifiée manuellement -> recalc Imposable (hors primes non imposables), IRPP, CSS & Net
                    brut_cur = _get_num(self.COL_BRUT)
                    _, p_non_imp = self._calc_primes_exclusions_for_row(r)
                    imp = round(max(0.0, brut_cur - p_non_imp - val), 3)
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, imp)
                    net = round(max(0.0, brut_cur - val - rs_auto - css_auto), 3)
                    _set_num(self.COL_IMP, imp)
                    _set_num(self.COL_RS, rs_auto)
                    _set_num(self.COL_CSS, css_auto)
                    _set_num(self.COL_NET, net)
                elif c == self.COL_IMP:
                    # Salaire Imposable rectifié manuellement -> recalc IRPP, CSS & Net (préserve primes non imposables)
                    rs_auto, css_auto = self._calc_irpp_css_for_row(r, val)
                    brut_cur = _get_num(self.COL_BRUT)
                    cnss_cur = _get_num(self.COL_CNSS_SAL)
                    base_net = (brut_cur - cnss_cur) if brut_cur > 0.0 else val
                    net = round(max(0.0, base_net - rs_auto - css_auto), 3)
                    _set_num(self.COL_RS, rs_auto)
                    _set_num(self.COL_CSS, css_auto)
                    _set_num(self.COL_NET, net)
                elif c in (self.COL_RS, self.COL_CSS):
                    # RS/IRPP ou CSS rectifié manuellement -> conserve la valeur manuelle et recalc Net à payer
                    brut_cur = _get_num(self.COL_BRUT)
                    cnss_cur = _get_num(self.COL_CNSS_SAL)
                    base_net = (brut_cur - cnss_cur) if brut_cur > 0.0 else _get_num(self.COL_IMP)
                    net = round(max(0.0, base_net - _get_num(self.COL_RS) - _get_num(self.COL_CSS)), 3)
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
                ["", "", "", base_jrs, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True],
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
                        ["", "", "", base_jrs, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True],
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
                sal_base = _parse_float_cell(_cell_txt(r, self.COL_BASE))
                tot_primes = _parse_float_cell(_cell_txt(r, self.COL_PRIMES))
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
                    "salaire_base": sal_base,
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
                if (
                    row is None and sal_base == 0.0 and tot_primes == 0.0 and brut == 0.0
                    and cnss_sal == 0.0 and cnss_pat == 0.0 and imposable == 0.0
                    and rs_irpp == 0.0 and net_pay == 0.0
                ):
                    continue

                prof_r = self._row_sal_profile.get(r, {})
                _mode_r_save = str(prof_r.get("mode_remuneration", "MENSUEL") or "MENSUEL").upper()
                _j_abs_p = float(prof_r.get("jours_absences_payees", 0.0) or 0.0)
                _b_ref_save = float(prof_r.get("salaire_base_ref", 0.0) or sal_base or 0.0)
                _b_j_save = max(1.0, float(base_jrs_cur or 26.0))
                _h_par_j_s = (40.0 / 6.0) if (self._regime_horaire == "40h" and _b_j_save >= 24.0) else 8.0
                payload["mode_remuneration"] = _mode_r_save
                payload["taux_unitaire"] = round(_b_ref_save, 3)
                payload["heures_travaillees"] = round(
                    float(prof_r.get("heures_travaillees") or (jrs_trav * _h_par_j_s)), 2
                ) if _mode_r_save == "HORAIRE" else 0.0
                payload["jours_absences_payees"] = round(_j_abs_p, 2)
                if _mode_r_save == "JOURNALIER":
                    payload["montant_conges"] = round(_b_ref_save * jrs_cong, 3) if jrs_cong > 0.0 else 0.0
                    payload["montant_absences_payees"] = round(_b_ref_save * _j_abs_p, 3) if _j_abs_p > 0.0 else 0.0
                elif _mode_r_save == "HORAIRE":
                    payload["montant_conges"] = round(_b_ref_save * round(jrs_cong * _h_par_j_s, 2), 3) if jrs_cong > 0.0 else 0.0
                    payload["montant_absences_payees"] = round(_b_ref_save * round(_j_abs_p * _h_par_j_s, 2), 3) if _j_abs_p > 0.0 else 0.0
                else:
                    payload["montant_conges"] = round(_b_ref_save * (jrs_cong / _b_j_save), 3) if jrs_cong > 0.0 else 0.0
                    payload["montant_absences_payees"] = round(_b_ref_save * (_j_abs_p / _b_j_save), 3) if _j_abs_p > 0.0 else 0.0
                if prof_r:
                    if prof_r.get("matricule_cnss"):
                        payload["matricule_cnss"] = prof_r["matricule_cnss"]
                    payload["chef_famille"] = bool(prof_r.get("chef_famille", False))
                    payload["nb_enfants"] = int(prof_r.get("nb_enfants", 0) or 0)
                    payload["nb_enfants_etudiants"] = int(prof_r.get("nb_enfants_etudiants", 0) or 0)
                    payload["nb_enfants_handicapes"] = int(prof_r.get("nb_enfants_handicapes", 0) or 0)
                    payload["parents_charge"] = int(prof_r.get("parents_charge", 0) or 0)
                    payload["autres_deductions_irpp"] = float(prof_r.get("autres_deductions", 0.0) or 0.0)
                    _tid_s = prof_r.get("tiers_id")
                    if _tid_s:
                        try:
                            from models import Tiers as _TiersModel
                            from conges_absences_dialog_qt import calculer_solde_conges_salarie
                            _t_obj = session.get(_TiersModel, int(_tid_s))
                            if _t_obj is not None:
                                _sol = calculer_solde_conges_salarie(
                                    session, _t_obj, self._annee, self._mois,
                                    jours_conges_mois_override=jrs_cong,
                                )
                                payload["solde_conge_anterieur"] = _sol["solde_anterieur"]
                                payload["conge_acquis_mois"] = _sol["acquis_mois"]
                                payload["solde_conge_restant"] = _sol["solde_restant"]
                        except Exception:
                            pass

                def _repartir_primes_depuis_profil(total_pr: float) -> dict[str, float]:
                    p_tr_r = float(prof_r.get("prime_transport_ref", 0.0) or 0.0)
                    p_pr_r = float(prof_r.get("prime_presence_ref", 0.0) or 0.0)
                    p_rd_r = float(prof_r.get("prime_rendement_ref", 0.0) or 0.0)
                    p_an_r = float(prof_r.get("prime_anciennete_ref", 0.0) or 0.0)
                    p_au_r = float(prof_r.get("autres_primes_ref", 0.0) or 0.0)
                    sum_pr_r = round(p_tr_r + p_pr_r + p_rd_r + p_an_r + p_au_r, 3)
                    if sum_pr_r > 0.0 and total_pr > 0.0:
                        k_pr = total_pr / sum_pr_r
                        p_tr = round(p_tr_r * k_pr, 3)
                        p_pr = round(p_pr_r * k_pr, 3)
                        p_rd = round(p_rd_r * k_pr, 3)
                        p_an = round(p_an_r * k_pr, 3)
                        p_au = round(max(0.0, total_pr - p_tr - p_pr - p_rd - p_an), 3)
                        return {
                            "prime_transport": p_tr,
                            "prime_presence": p_pr,
                            "prime_rendement": p_rd,
                            "prime_anciennete": p_an,
                            "autres_primes": p_au,
                        }
                    return {"autres_primes": total_pr}

                if row is None:
                    payload.update(_repartir_primes_depuis_profil(tot_primes))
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
                    p_tr_e = float(getattr(row, "prime_transport", 0.0) or 0.0)
                    p_pr_e = float(getattr(row, "prime_presence", 0.0) or 0.0)
                    p_rd_e = float(getattr(row, "prime_rendement", 0.0) or 0.0)
                    p_an_e = float(getattr(row, "prime_anciennete", 0.0) or 0.0)
                    p_au_e = float(getattr(row, "autres_primes", 0.0) or 0.0)
                    m_hs_e = float(getattr(row, "montant_heures_sup", 0.0) or 0.0)
                    sum_pr_e = round(p_tr_e + p_pr_e + p_rd_e + p_an_e + p_au_e + m_hs_e, 3)
                    fixe_e = round(p_tr_e + p_pr_e + p_rd_e + p_an_e + m_hs_e, 3)
                    if (fixe_e == 0.0 and tot_primes > 0.0) or (abs(sum_pr_e - tot_primes) > 0.001 and m_hs_e == 0.0):
                        payload.update(_repartir_primes_depuis_profil(tot_primes))
                    elif abs(sum_pr_e - tot_primes) > 0.001:
                        if tot_primes >= fixe_e:
                            payload["autres_primes"] = round(tot_primes - fixe_e, 3)
                        else:
                            payload["prime_transport"] = 0.0
                            payload["prime_presence"] = 0.0
                            payload["prime_rendement"] = 0.0
                            payload["prime_anciennete"] = 0.0
                            payload["montant_heures_sup"] = 0.0
                            payload["autres_primes"] = tot_primes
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

    def _open_cnss_trimestrielle(self) -> None:
        if self._dirty:
            self._save_grid(show_feedback=False)
        if not self._societe_id:
            styled_warning(self, "Société", "Impossible d'identifier la société courante.")
            return
        try:
            from cnss_trimestrielle_dialog_qt import CnssTrimestrielleDialogQt
            trim_cur = ((self._mois - 1) // 3 + 1) if self._mois else None
            dlg = CnssTrimestrielleDialogQt(
                self,
                self.db_manager,
                societe_id=self._societe_id,
                annee=self._annee,
                trimestre=trim_cur,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_cnss_trimestrielle: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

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
            try:
                from grilles_salaires_dialog_qt import get_active_regimes_primes
                self._regimes_primes = get_active_regimes_primes(
                    session, self._societe_id, date(self._annee, self._mois, 1)
                )
            except Exception:
                self._regimes_primes = {}
            from config_manager import get_paie_config, calculer_calendrier_mois
            from irpp_is_acomptes_dialog_qt import parse_bareme_irpp_json
            import json as _json
            pcfg = get_paie_config()
            soc = decl.societe
            self._taux_cnss_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
            base_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
            self._taux_css = float(pcfg.get("taux_css", 0.5))
            self._nb_mois_paie = float(pcfg.get("nb_mois_paie", 12.0))
            _soc_irpp_cum = getattr(soc, "paie_irpp_cumulatif", None) if soc is not None else None
            self._irpp_cumulatif = bool(_soc_irpp_cum) if _soc_irpp_cum is not None else bool(pcfg.get("irpp_cumulatif", False))
            _cal_cfg = dict(pcfg.get("calendrier_paie") or {})
            _soc_mode_cal = getattr(soc, "paie_mode_calendrier", None) if soc is not None else None
            _soc_reg_h = getattr(soc, "paie_regime_horaire", None) if soc is not None else None
            if _soc_mode_cal:
                _cal_cfg["mode"] = str(_soc_mode_cal)
            if _soc_reg_h:
                _cal_cfg["regime_horaire"] = str(_soc_reg_h)
            self._cal_info = calculer_calendrier_mois(decl.annee, decl.mois, _cal_cfg)
            self._regime_horaire = str(_soc_reg_h or self._cal_info.get("regime_horaire", "48h"))
            if hasattr(self, "_cb_regime_horaire"):
                self._cb_regime_horaire.blockSignals(True)
                idx_r = self._cb_regime_horaire.findData(self._regime_horaire)
                if idx_r >= 0:
                    self._cb_regime_horaire.setCurrentIndex(idx_r)
                self._cb_regime_horaire.blockSignals(False)

            # Mettre à jour la base jours selon le calendrier configuré (toujours proposer les ouvrables réels)
            self._cb_base_jrs.blockSignals(True)
            try:
                j_ouv_reel = float(self._cal_info.get("jours_ouvrables", 26))
                if self._cb_base_jrs.findData(j_ouv_reel) < 0:
                    self._cb_base_jrs.addItem(f"{int(j_ouv_reel)} jrs (Cal. réel)", j_ouv_reel)
                base_cal = float(self._cal_info.get("base_jours", j_ouv_reel))
                idx_b = self._cb_base_jrs.findData(base_cal)
                if idx_b < 0:
                    self._cb_base_jrs.addItem(f"{int(base_cal)} jrs (Cal. réel)", base_cal)
                    idx_b = self._cb_base_jrs.count() - 1
                self._cb_base_jrs.setCurrentIndex(idx_b)
            finally:
                self._cb_base_jrs.blockSignals(False)

            if hasattr(self, "_chk_irpp_cumul"):
                self._chk_irpp_cumul.blockSignals(True)
                self._chk_irpp_cumul.setChecked(self._irpp_cumulatif)
                self._chk_irpp_cumul.blockSignals(False)

            # Pré-charger les cumuls annuels (mois 1 .. mois-1) + nombre de mois payés par salarié
            self._cumul_prev_by_tiers = {}
            self._cumul_prev_by_nom = {}
            if decl.mois > 1:
                from utils_fiscal import active_declarations_for_year
                _act_decl_ids = list(active_declarations_for_year(session, decl.societe_id, decl.annee).keys())
                _q_prev = session.query(PaieMensuelle).filter(
                    PaieMensuelle.societe_id == decl.societe_id,
                    PaieMensuelle.annee == decl.annee,
                    PaieMensuelle.mois < decl.mois,
                )
                if _act_decl_ids:
                    _q_prev = _q_prev.filter(
                        (PaieMensuelle.declaration_id.is_(None))
                        | (PaieMensuelle.declaration_id.in_(_act_decl_ids))
                    )
                prev_paies = _q_prev.all()
                _m_by_tid: dict[int, set[int]] = {}
                _m_by_nom: dict[str, set[int]] = {}
                _s_by_tid: dict[int, tuple[float, float, float]] = {}
                _s_by_nom: dict[str, tuple[float, float, float]] = {}
                for pp in prev_paies:
                    p_imp = float(pp.salaire_imposable or 0.0)
                    p_irpp = float(pp.rs_irpp or 0.0)
                    p_css = float(pp.css_salarie or 0.0)
                    if p_imp <= 0.0 and p_irpp <= 0.0 and p_css <= 0.0:
                        continue
                    pm = int(pp.mois or 0)
                    if pp.tiers_id:
                        tid_k = int(pp.tiers_id)
                        oi, or_, oc = _s_by_tid.get(tid_k, (0.0, 0.0, 0.0))
                        _s_by_tid[tid_k] = (oi + p_imp, or_ + p_irpp, oc + p_css)
                        if pm > 0:
                            _m_by_tid.setdefault(tid_k, set()).add(pm)
                    nk = (pp.salarie_nom or "").strip().lower()
                    if nk:
                        oi, or_, oc = _s_by_nom.get(nk, (0.0, 0.0, 0.0))
                        _s_by_nom[nk] = (oi + p_imp, or_ + p_irpp, oc + p_css)
                        if pm > 0:
                            _m_by_nom.setdefault(nk, set()).add(pm)
                for tid_k, (si, sr, sc) in _s_by_tid.items():
                    self._cumul_prev_by_tiers[tid_k] = (si, sr, sc, len(_m_by_tid.get(tid_k, set())))
                for nk, (si, sr, sc) in _s_by_nom.items():
                    self._cumul_prev_by_nom[nk] = (si, sr, sc, len(_m_by_nom.get(nk, set())))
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
            conge_syn_map: dict[int, dict[str, Any]] = {}
            if tiers_ids:
                _soc_gid_ld = getattr(soc, "grille_salaire_id", None) if soc is not None else None
                for t in session.query(Tiers).filter(Tiers.id.in_(tiers_ids)).all():
                    if getattr(t, "date_naissance", None):
                        dn_map[t.id] = t.date_naissance
                    prof_map[t.id] = self._extract_sal_profile(
                        t, session=session, annee=self._annee, mois=self._mois,
                        societe_id=self._societe_id, societe_grille_id=_soc_gid_ld,
                    )
                try:
                    from conges_absences_dialog_qt import get_synthese_conges_mois
                    for _tid_c in set(int(x) for x in tiers_ids if x):
                        conge_syn_map[_tid_c] = get_synthese_conges_mois(session, _tid_c, self._annee, self._mois)
                except Exception:
                    conge_syn_map = {}

            self._dirty = False
            for l in lignes:
                r = self._table.rowCount()
                self._table.insertRow(r)
                tid_l = getattr(l, "tiers_id", None)
                dn = dn_map.get(tid_l) if tid_l else None
                _syn_l = conge_syn_map.get(int(tid_l), {}) if tid_l else {}
                _j_ap_l = float(getattr(l, "jours_absences_payees", 0.0) or _syn_l.get("jours_absences_payees", 0.0) or 0.0)
                _j_anp_l = float(_syn_l.get("jours_absences_non_payees", 0.0) or 0.0)
                if tid_l and tid_l in prof_map:
                    prof_r = dict(prof_map[tid_l])
                    if prof_r.get("salaire_base_ref", 0.0) <= 0.0:
                        prof_r["salaire_base_ref"] = float(getattr(l, "salaire_base", 0.0) or getattr(l, "salaire_brut", 0.0) or 0.0)
                    prof_r["jours_absences_payees"] = _j_ap_l
                    prof_r["jours_absences_non_payees"] = _j_anp_l
                    prof_r["type_paie"] = getattr(l, "type_paie", None) or "MENSUEL"
                    self._row_sal_profile[r] = prof_r
                else:
                    self._row_sal_profile[r] = {
                        "type_paie": getattr(l, "type_paie", None) or "MENSUEL",
                        "chef_famille": bool(getattr(l, "chef_famille", False)),
                        "nb_enfants": int(getattr(l, "nb_enfants", 0) or 0),
                        "jours_absences_payees": _j_ap_l,
                        "jours_absences_non_payees": _j_anp_l,
                        "salaire_base_ref": float(getattr(l, "salaire_base", 0.0) or getattr(l, "salaire_brut", 0.0) or 0.0),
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
                sal_base_v = float(getattr(l, "salaire_base", 0.0) or 0.0)
                primes_v = round(
                    float(getattr(l, "prime_transport", 0.0) or 0.0)
                    + float(getattr(l, "prime_presence", 0.0) or 0.0)
                    + float(getattr(l, "prime_rendement", 0.0) or 0.0)
                    + float(getattr(l, "prime_anciennete", 0.0) or 0.0)
                    + float(getattr(l, "autres_primes", 0.0) or 0.0)
                    + float(getattr(l, "montant_heures_sup", 0.0) or 0.0),
                    3,
                )
                brut_v = float(l.salaire_brut or 0.0)
                j_fer_v = float(getattr(l, "jours_feries", 0.0) or 0.0)
                j_cong_v = float(getattr(l, "jours_conges", 0.0) or 0.0)
                h_sup_v = float(getattr(l, "heures_sup", 0.0) or 0.0)
                cnss_s_v = float(l.retenue_cnss or 0.0)
                imp_v = float(l.salaire_imposable or 0.0)
                rs_v = float(l.rs_irpp or 0.0)
                css_v = float(l.css_salarie or 0.0)
                net_v = float(l.net_a_payer or 0.0)

                pr_row = self._row_sal_profile.get(r, {})
                b_r = float(pr_row.get("salaire_base_ref", 0.0) or 0.0)
                p_r = float(pr_row.get("primes_ref", 0.0) or 0.0)

                if sal_base_v == 0.0 and primes_v == 0.0 and brut_v > 0.0:
                    if (b_r + p_r) > 0.0 and abs((b_r + p_r) - brut_v) < 0.02:
                        sal_base_v = b_r
                        primes_v = p_r
                    else:
                        sal_base_v = brut_v

                # Si la paie est ouverte et que les primes de la fiche Tiers n'ont pas encore été intégrées
                # (ligne enregistrée avec brut == salaire de base et primes == 0), recalculer depuis le pointage
                if (
                    not self._est_cloturee
                    and primes_v == 0.0
                    and p_r > 0.0
                    and abs(brut_v - sal_base_v) < 0.02
                ):
                    pt_r = calculer_brut_depuis_pointage(
                        salaire_base_ref=b_r if b_r > 0.0 else sal_base_v,
                        primes_ref=p_r,
                        jours_travailles=j_trav_v,
                        jours_feries=j_fer_v,
                        jours_conges=j_cong_v,
                        heures_sup=h_sup_v,
                        base_jours=base_cal,
                        regime_horaire=self._regime_horaire,
                        primes_detail=pr_row.get("primes_detail"),
                        primes_rubriques=self._profile_primes_rubriques(pr_row),
                        mode_remuneration=str(pr_row.get("mode_remuneration", "MENSUEL")),
                    )
                    sal_base_v = pt_r["salaire_base_prorata"]
                    primes_v = round(pt_r["primes_prorata"] + pt_r["montant_heures_sup"], 3)
                    brut_v = pt_r["salaire_brut"]
                    excl_c_r, excl_i_r = self._calc_primes_exclusions_for_row(r, primes_v)
                    calc_r = calculer_ligne_paie(
                        salaire_brut=brut_v,
                        taux_cnss_pct=self._taux_cnss_sal,
                        taux_cnss_patronale_pct=self._taux_cnss_pat,
                        chef_famille=bool(pr_row.get("chef_famille", False)),
                        nb_enfants=int(pr_row.get("nb_enfants", 0) or 0),
                        auto_irpp=True,
                        css_taux_pct=self._taux_css,
                        nb_enfants_etudiants=int(pr_row.get("nb_enfants_etudiants", 0) or 0),
                        nb_enfants_handicapes=int(pr_row.get("nb_enfants_handicapes", 0) or 0),
                        parents_charge=int(pr_row.get("parents_charge", 0) or 0),
                        autres_deductions_irpp=float(pr_row.get("autres_deductions", 0.0) or 0.0),
                        bareme=self._bareme_irpp,
                        primes_non_cnss=excl_c_r,
                        primes_non_imposables=excl_i_r,
                    )
                    cnss_s_v = calc_r["retenue_cnss"]
                    pat_val = calc_r["cnss_patronale"]
                    imp_v = calc_r["salaire_imposable"]
                    rs_v = calc_r["rs_irpp"]
                    css_v = calc_r["css_salarie"]
                    net_v = calc_r["net_a_payer"]
                    self._dirty = True

                vals = [
                    l.salarie_nom or "",
                    l.cin or "",
                    dn_str,
                    j_trav_v,
                    j_fer_v,
                    j_cong_v,
                    h_sup_v,
                    sal_base_v,
                    primes_v,
                    brut_v,
                    cnss_s_v,
                    pat_val,
                    imp_v,
                    rs_v,
                    css_v,
                    net_v,
                    bool(l.soumis_tfp),
                    bool(l.soumis_foprolos),
                ]
                self._populate_row(r, vals, ligne_id=l.id)

            if not getattr(self, "_dirty", False):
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
        self._check_avancements_echelon_eligibles()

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
                base_jrs_cur = float(self._cb_base_jrs.currentData() or self._cal_info.get("base_jours", 26.0))
                j_fer_cal = float(self._cal_info.get("jours_feries_payes", 0.0))

                for t in salaries:
                    cin_raw = "".join(ch for ch in (t.cin or "") if ch.isdigit())
                    cin_norm = cin_raw.zfill(8) if cin_raw and len(cin_raw) <= 8 else (t.cin or "").strip()
                    nom_clean = (t.nom or "").strip()
                    if not nom_clean:
                        continue
                    if (cin_norm and cin_norm in existing_cins) or (nom_clean.lower() in existing_noms):
                        continue

                    j_cong_def = 0.0
                    j_abs_p_def = 0.0
                    j_abs_np_def = 0.0
                    if t.id:
                        try:
                            from conges_absences_dialog_qt import get_synthese_conges_mois
                            _syn = get_synthese_conges_mois(session, int(t.id), self._annee, self._mois)
                            j_cong_def = float(_syn["jours_conges"])
                            j_abs_p_def = float(_syn["jours_absences_payees"])
                            j_abs_np_def = float(_syn["jours_absences_non_payees"])
                        except Exception:
                            pass

                    pt_stat = calculer_pointage_salarie(
                        t,
                        self._annee,
                        self._mois,
                        base_jours_mois=base_jrs_cur,
                        cal_info=self._cal_info,
                        jours_feries_defaut=j_fer_cal,
                        jours_conges=j_cong_def,
                        jours_absences_payees=j_abs_p_def,
                        jours_absences_non_payees=j_abs_np_def,
                    )
                    if not pt_stat["eligible"]:
                        continue
                    j_trav_def = float(pt_stat["jours_travailles"])
                    j_fer_def = float(pt_stat["jours_feries"])

                    dn = getattr(t, "date_naissance", None)
                    dn_str = dn.strftime("%d/%m/%Y") if dn else ""
                    r = self._table.rowCount()
                    self._table.insertRow(r)
                    prof = self._extract_sal_profile(
                        t, session=session, annee=self._annee, mois=self._mois,
                        societe_id=self._societe_id,
                    )
                    prof["jours_absences_payees"] = j_abs_p_def
                    prof["jours_absences_non_payees"] = j_abs_np_def
                    self._row_sal_profile[r] = prof

                    base_ref = float(prof.get("salaire_base_ref", 0.0) or 0.0)
                    primes_ref = float(prof.get("primes_ref", 0.0) or 0.0)
                    brut_calc = round(base_ref + primes_ref, 3)
                    brut_ref = brut_calc if brut_calc > 0.0 else float(getattr(t, "salaire_brut_mensuel", 0.0) or 0.0)

                    # Proratiser le salaire brut initial si entrée/sortie en cours de mois ou absences non payées
                    if (
                        pt_stat["prorata_periode"]
                        or (j_trav_def + j_fer_def + j_cong_def + j_abs_p_def) < base_jrs_cur
                        or j_abs_np_def > 0.0
                        or j_fer_def > 0.0
                        or j_cong_def > 0.0
                        or j_abs_p_def > 0.0
                        or bool(prof.get("primes_detail"))
                        or str(prof.get("mode_remuneration", "MENSUEL")).upper() in ("JOURNALIER", "HORAIRE")
                    ) and (base_ref > 0.0 or primes_ref > 0.0):
                        pt_ent = calculer_brut_depuis_pointage(
                            salaire_base_ref=base_ref,
                            primes_ref=primes_ref,
                            jours_travailles=j_trav_def,
                            jours_feries=j_fer_def,
                            jours_conges=j_cong_def,
                            jours_absences_payees=j_abs_p_def,
                            heures_sup=0.0,
                            base_jours=base_jrs_cur,
                            regime_horaire=self._regime_horaire,
                            primes_detail=prof.get("primes_detail"),
                            primes_rubriques=self._profile_primes_rubriques(prof),
                            mode_remuneration=str(prof.get("mode_remuneration", "MENSUEL")),
                        )
                        base_def = pt_ent["salaire_base_prorata"]
                        primes_def = round(pt_ent["primes_prorata"] + pt_ent["montant_heures_sup"], 3)
                        brut_def = pt_ent["salaire_brut"]
                    else:
                        base_def = base_ref if (base_ref > 0.0 or primes_ref > 0.0) else brut_ref
                        primes_def = primes_ref
                        brut_def = brut_ref
                    if brut_def > 0.0:
                        excl_c_d, excl_i_d = self._calc_primes_exclusions_for_row(r, primes_def)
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
                            primes_non_cnss=excl_c_d,
                            primes_non_imposables=excl_i_d,
                        )
                        row_vals = [
                            nom_clean, cin_norm, dn_str,
                            j_trav_def, j_fer_def, j_cong_def, 0.0,
                            base_def, primes_def, brut_def,
                            calc["retenue_cnss"], calc["cnss_patronale"], calc["salaire_imposable"],
                            calc["rs_irpp"], calc["css_salarie"], calc["net_a_payer"], True, True,
                        ]
                    else:
                        row_vals = [
                            nom_clean, cin_norm, dn_str,
                            j_trav_def, j_fer_def, j_cong_def, 0.0,
                            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, True,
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
        if existing is None and cin_norm:
            # Recherche globale par CIN (salarié déjà connu dans un autre dossier) : pas de doublon
            from models import associate_tiers_to_societe, find_existing_tiers
            existing = find_existing_tiers(session, cin=cin_norm)
            if existing is not None:
                associate_tiers_to_societe(session, existing, self._societe_id)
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
        dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id, annee=self._annee, mois=self._mois)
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
            dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id, ligne=ligne, annee=self._annee, mois=self._mois)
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
            new_profs: dict[int, dict[str, Any]] = {}
            for old_r, pval in sorted(self._row_sal_profile.items()):
                if old_r < r:
                    new_profs[old_r] = pval
                elif old_r > r:
                    new_profs[old_r - 1] = pval
            self._row_sal_profile = new_profs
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
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Impossible de reprendre le mois précédent sur une paie déjà clôturée.")
            return
        prev_m = 12 if self._mois == 1 else self._mois - 1
        prev_y = self._annee - 1 if self._mois == 1 else self._annee
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            from utils_fiscal import active_declarations_for_year
            _act_prev_ids = list(active_declarations_for_year(session, self._societe_id, prev_y).keys())
            _q_cp = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == self._societe_id,
                PaieMensuelle.mois == prev_m,
                PaieMensuelle.annee == prev_y,
            )
            if _act_prev_ids:
                _q_cp = _q_cp.filter(
                    (PaieMensuelle.declaration_id.is_(None))
                    | (PaieMensuelle.declaration_id.in_(_act_prev_ids))
                )
            prev_rows = [
                p for p in _q_cp.all()
                if (getattr(p, "type_paie", None) or "MENSUEL") == "MENSUEL"
            ]
            if not prev_rows:
                styled_info(self, "Information", f"Aucune paie mensuelle enregistrée pour {prev_m:02d}/{prev_y}.")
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
                    mode_remuneration=getattr(p, "mode_remuneration", "MENSUEL") or "MENSUEL",
                    taux_unitaire=getattr(p, "taux_unitaire", 0.0),
                    heures_travaillees=getattr(p, "heures_travaillees", 0.0),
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
                    taux_cnss_patronale=getattr(p, "taux_cnss_patronale", 17.07),
                    cnss_patronale=getattr(p, "cnss_patronale", 0.0),
                    salaire_imposable=p.salaire_imposable,
                    rs_irpp=p.rs_irpp,
                    css_salarie=p.css_salarie,
                    net_a_payer=p.net_a_payer,
                    soumis_tfp=p.soumis_tfp,
                    soumis_foprolos=p.soumis_foprolos,
                    chef_famille=p.chef_famille,
                    nb_enfants=p.nb_enfants,
                    nb_enfants_etudiants=getattr(p, "nb_enfants_etudiants", 0),
                    nb_enfants_handicapes=getattr(p, "nb_enfants_handicapes", 0),
                    parents_charge=getattr(p, "parents_charge", 0),
                    autres_deductions_irpp=getattr(p, "autres_deductions_irpp", 0.0),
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
        """Applique les jours travaillés & jours fériés payés du calendrier configuré aux lignes du mois
        (en tenant compte des dates d'entrée/sortie, congés et absences payées/non payées)
        et recalcule Base, Primes, Brut, CNSS, IRPP, CSS et Net depuis le profil Tiers."""
        if self._table.rowCount() == 0:
            return
        j_fer_glob = float(self._cal_info.get("jours_feries_payes", 0.0))
        base_jrs = float(self._cb_base_jrs.currentData() or self._cal_info.get("base_jours", 26.0))
        j_trav_glob = round(max(0.0, base_jrs - j_fer_glob), 1)
        self._loading_grid = True
        try:
            for r in range(self._table.rowCount()):
                prof = self._row_sal_profile.get(r, {})
                it_c = self._table.item(r, self.COL_JRS_CONG)
                it_h = self._table.item(r, self.COL_HSUP)
                j_cong = _parse_float_cell(it_c.text()) if it_c else 0.0
                h_sup = _parse_float_cell(it_h.text()) if it_h else 0.0
                j_ap = float(prof.get("jours_absences_payees", 0.0) or 0.0)
                j_anp = float(prof.get("jours_absences_non_payees", 0.0) or 0.0)

                if prof.get("date_entree") is not None:
                    pt_row = calculer_pointage_salarie(
                        prof,
                        self._annee,
                        self._mois,
                        base_jours_mois=base_jrs,
                        cal_info=self._cal_info,
                        jours_feries_defaut=j_fer_glob,
                        jours_conges=j_cong,
                        jours_absences_payees=j_ap,
                        jours_absences_non_payees=j_anp,
                    )
                    j_fer = float(pt_row["jours_feries"])
                    j_trav = float(pt_row["jours_travailles"])
                else:
                    j_fer = j_fer_glob
                    j_trav = max(0.0, round(base_jrs - j_fer - j_cong - j_ap - j_anp, 1))

                it_t = self._table.item(r, self.COL_JRS_TRAV)
                it_f = self._table.item(r, self.COL_JRS_FER)
                if it_t is not None:
                    it_t.setText(f"{j_trav:.1f}")
                if it_f is not None:
                    it_f.setText(f"{j_fer:.1f}")

                base_ref = float(prof.get("salaire_base_ref", 0.0) or 0.0)
                primes_ref = float(prof.get("primes_ref", 0.0) or 0.0)
                if base_ref > 0.0 or primes_ref > 0.0:
                    pt = calculer_brut_depuis_pointage(
                        salaire_base_ref=base_ref,
                        primes_ref=primes_ref,
                        jours_travailles=j_trav,
                        jours_feries=j_fer,
                        jours_conges=j_cong,
                        jours_absences_payees=j_ap,
                        heures_sup=h_sup,
                        base_jours=base_jrs,
                        regime_horaire=self._regime_horaire,
                        primes_detail=prof.get("primes_detail"),
                        primes_rubriques=self._profile_primes_rubriques(prof),
                        mode_remuneration=str(prof.get("mode_remuneration", "MENSUEL")),
                    )
                    brut_v = pt["salaire_brut"]
                    primes_pt = round(pt["primes_prorata"] + pt["montant_heures_sup"], 3)
                    excl_c_cal, excl_i_cal = self._calc_primes_exclusions_for_row(r, primes_pt)
                    base_cnss_cal = max(0.0, round(brut_v - excl_c_cal, 3))
                    cnss_s = round(base_cnss_cal * (self._taux_cnss_sal / 100.0), 3)
                    cnss_p = round(base_cnss_cal * (self._taux_cnss_pat / 100.0), 3)
                    imp_v = round(max(0.0, brut_v - excl_i_cal - cnss_s), 3)
                    rs_v, css_v = self._calc_irpp_css_for_row(r, imp_v)
                    net_v = round(max(0.0, brut_v - cnss_s - rs_v - css_v), 3)
                    for col_i, num_v in (
                        (self.COL_BASE, pt["salaire_base_prorata"]),
                        (self.COL_PRIMES, round(pt["primes_prorata"] + pt["montant_heures_sup"], 3)),
                        (self.COL_BRUT, brut_v),
                        (self.COL_CNSS_SAL, cnss_s),
                        (self.COL_CNSS_PAT, cnss_p),
                        (self.COL_IMP, imp_v),
                        (self.COL_RS, rs_v),
                        (self.COL_CSS, css_v),
                        (self.COL_NET, net_v),
                    ):
                        it_x = self._table.item(r, col_i)
                        if it_x is not None:
                            it_x.setText(f"{num_v:.3f}")
        finally:
            self._loading_grid = False
        self._dirty = True
        self._recalc_totals_bar()
        styled_info(
            self, "Calendrier appliqué ✅",
            f"Pointage et rémunérations recalculés sur {self._table.rowCount()} ligne(s) :\n"
            f"• Base mensuelle : {base_jrs:.0f} jrs · Calendrier standard : {j_trav_glob:.1f} j trav. + {j_fer_glob:.1f} j fériés\n"
            f"• Prorata entrée/sortie, congés et absences pris en compte individuellement."
        )

    def _recalculer_toute_paie(self) -> None:
        """Recharge les profils salariés (salaire de base, primes, situation familiale) depuis les fiches Tiers
        et recalcule toutes les lignes du tableau selon le pointage actuel (sans écraser les jours saisis)."""
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est clôturée et ne peut plus être modifiée.")
            return
        if self._table.rowCount() == 0:
            return

        # Recharger les profils frais depuis la table Tiers
        session = self.db_manager.get_session() if self.db_manager else None
        if session:
            try:
                from sqlalchemy import and_, or_
                from models import Tiers, TypeTiers, tiers_role_filter
                try:
                    from grilles_salaires_dialog_qt import get_active_regimes_primes
                    self._regimes_primes = get_active_regimes_primes(
                        session, self._societe_id, date(self._annee, self._mois, 1)
                    )
                except Exception:
                    self._regimes_primes = {}
                salaries = session.query(Tiers).filter(
                    tiers_role_filter(TypeTiers.SALARIE),
                    or_(
                        Tiers.salarie_societe_id == self._societe_id,
                        and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self._societe_id),
                    ),
                ).all()
                by_id: dict[int, Any] = {}
                by_cin: dict[str, Any] = {}
                by_nom: dict[str, Any] = {}
                for t in salaries:
                    if t.id is not None:
                        by_id[int(t.id)] = t
                    c_d = "".join(ch for ch in (t.cin or "") if ch.isdigit())
                    if c_d:
                        by_cin[c_d.zfill(8) if len(c_d) <= 8 else c_d[:8]] = t
                    nk = (t.nom or "").strip().lower()
                    if nk:
                        by_nom[nk] = t

                for r in range(self._table.rowCount()):
                    prof_cur = self._row_sal_profile.get(r, {})
                    tid = prof_cur.get("tiers_id")
                    t_match = by_id.get(int(tid)) if tid is not None else None
                    if t_match is None:
                        it_c = self._table.item(r, self.COL_CIN)
                        c_txt = "".join(ch for ch in (it_c.text() if it_c else "") if ch.isdigit())
                        if c_txt:
                            t_match = by_cin.get(c_txt.zfill(8) if len(c_txt) <= 8 else c_txt[:8])
                    if t_match is None:
                        it_n = self._table.item(r, self.COL_NOM)
                        n_txt = (it_n.text().strip().lower() if it_n else "")
                        if n_txt:
                            t_match = by_nom.get(n_txt)
                    if t_match is not None:
                        _new_prof = self._extract_sal_profile(
                            t_match, session=session, annee=self._annee, mois=self._mois,
                            societe_id=self._societe_id,
                        )
                        _new_prof["jours_absences_payees"] = float(prof_cur.get("jours_absences_payees", 0.0) or 0.0)
                        _new_prof["jours_absences_non_payees"] = float(prof_cur.get("jours_absences_non_payees", 0.0) or 0.0)
                        if float(prof_cur.get("heures_travaillees", 0.0) or 0.0) > 0.0:
                            _new_prof["heures_travaillees"] = float(prof_cur["heures_travaillees"])
                        if t_match.id:
                            try:
                                from conges_absences_dialog_qt import get_synthese_conges_mois
                                _syn_rec = get_synthese_conges_mois(session, int(t_match.id), self._annee, self._mois)
                                if (
                                    _syn_rec["jours_conges"] > 0.0
                                    or _syn_rec["jours_absences_payees"] > 0.0
                                    or _syn_rec["jours_absences_non_payees"] > 0.0
                                ):
                                    _new_prof["jours_absences_payees"] = float(_syn_rec["jours_absences_payees"])
                                    _new_prof["jours_absences_non_payees"] = float(_syn_rec["jours_absences_non_payees"])
                                    _new_prof["_sync_jrs_conges"] = float(_syn_rec["jours_conges"])
                            except Exception:
                                pass
                        _new_prof["type_paie"] = prof_cur.get("type_paie", "MENSUEL")
                        self._row_sal_profile[r] = _new_prof
            finally:
                session.close()

        base_jrs = float(self._cb_base_jrs.currentData() or self._cal_info.get("base_jours", 26.0))
        recalc_count = 0
        self._loading_grid = True
        try:
            for r in range(self._table.rowCount()):
                def _g(col_i: int) -> float:
                    it_x = self._table.item(r, col_i)
                    return _parse_float_cell(it_x.text()) if it_x else 0.0

                prof = self._row_sal_profile.get(r, {})
                if str(prof.get("type_paie", "MENSUEL") or "MENSUEL").upper() != "MENSUEL":
                    continue
                j_t_cur = _g(self.COL_JRS_TRAV)
                j_f_cur = _g(self.COL_JRS_FER)
                j_c_cur = _g(self.COL_JRS_CONG)
                j_ap_cur = float(prof.get("jours_absences_payees", 0.0) or 0.0)
                j_anp_cur = float(prof.get("jours_absences_non_payees", 0.0) or 0.0)
                if "_sync_jrs_conges" in prof:
                    j_c_cur = float(prof["_sync_jrs_conges"])
                    it_c_rec = self._table.item(r, self.COL_JRS_CONG)
                    if it_c_rec is not None:
                        it_c_rec.setText(f"{j_c_cur:.1f}")

                _j_t_recomputed = False
                if prof.get("date_entree") is not None:
                    pt_cap = calculer_pointage_salarie(
                        prof,
                        self._annee,
                        self._mois,
                        base_jours_mois=base_jrs,
                        cal_info=self._cal_info,
                        jours_conges=j_c_cur,
                        jours_absences_payees=j_ap_cur,
                        jours_absences_non_payees=j_anp_cur,
                    )
                    tot_saisi = j_t_cur + j_f_cur + j_c_cur + j_ap_cur + j_anp_cur
                    if (
                        (pt_cap["prorata_periode"] and tot_saisi > pt_cap["capacite_presence"] + 0.05)
                        or "_sync_jrs_conges" in prof
                        or j_ap_cur > 0.0
                        or j_anp_cur > 0.0
                    ):
                        j_f_cur = float(pt_cap["jours_feries"])
                        j_t_cur = float(pt_cap["jours_travailles"])
                        _j_t_recomputed = True
                        it_f_rec = self._table.item(r, self.COL_JRS_FER)
                        it_t_rec = self._table.item(r, self.COL_JRS_TRAV)
                        if it_f_rec is not None:
                            it_f_rec.setText(f"{j_f_cur:.1f}")
                        if it_t_rec is not None:
                            it_t_rec.setText(f"{j_t_cur:.1f}")

                base_ref = float(prof.get("salaire_base_ref", 0.0) or 0.0)
                primes_ref = float(prof.get("primes_ref", 0.0) or 0.0)
                if base_ref > 0.0 or primes_ref > 0.0:
                    _mode_rec = str(prof.get("mode_remuneration", "MENSUEL")).upper()
                    _h_trav_rec = (
                        float(prof["heures_travaillees"])
                        if (_mode_rec == "HORAIRE" and float(prof.get("heures_travaillees", 0.0) or 0.0) > 0.0 and not _j_t_recomputed and "_sync_jrs_conges" not in prof)
                        else None
                    )
                    pt = calculer_brut_depuis_pointage(
                        salaire_base_ref=base_ref,
                        primes_ref=primes_ref,
                        jours_travailles=j_t_cur,
                        jours_feries=j_f_cur,
                        jours_conges=j_c_cur,
                        jours_absences_payees=j_ap_cur,
                        heures_sup=_g(self.COL_HSUP),
                        base_jours=base_jrs,
                        regime_horaire=self._regime_horaire,
                        primes_detail=prof.get("primes_detail"),
                        primes_rubriques=self._profile_primes_rubriques(prof),
                        mode_remuneration=_mode_rec,
                        heures_travaillees=_h_trav_rec,
                    )
                    sal_base_v = pt["salaire_base_prorata"]
                    primes_v = round(pt["primes_prorata"] + pt["montant_heures_sup"], 3)
                    brut_v = pt["salaire_brut"]
                else:
                    sal_base_v = _g(self.COL_BASE)
                    primes_v = _g(self.COL_PRIMES)
                    brut_v = round(sal_base_v + primes_v, 3) if (sal_base_v > 0.0 or primes_v > 0.0) else _g(self.COL_BRUT)

                excl_c_rec, excl_i_rec = self._calc_primes_exclusions_for_row(r, primes_v)
                base_cnss_rec = max(0.0, round(brut_v - excl_c_rec, 3))
                cnss_s = round(base_cnss_rec * (self._taux_cnss_sal / 100.0), 3)
                cnss_p = round(base_cnss_rec * (self._taux_cnss_pat / 100.0), 3)
                imp_v = round(max(0.0, brut_v - excl_i_rec - cnss_s), 3)
                rs_v, css_v = self._calc_irpp_css_for_row(r, imp_v)
                net_v = round(max(0.0, brut_v - cnss_s - rs_v - css_v), 3)

                for col_i, num_v in (
                    (self.COL_BASE, sal_base_v),
                    (self.COL_PRIMES, primes_v),
                    (self.COL_BRUT, brut_v),
                    (self.COL_CNSS_SAL, cnss_s),
                    (self.COL_CNSS_PAT, cnss_p),
                    (self.COL_IMP, imp_v),
                    (self.COL_RS, rs_v),
                    (self.COL_CSS, css_v),
                    (self.COL_NET, net_v),
                ):
                    it_x = self._table.item(r, col_i)
                    if it_x is not None:
                        it_x.setText(f"{num_v:.3f}")
                recalc_count += 1
        finally:
            self._loading_grid = False

        self._dirty = True
        self._recalc_totals_bar()
        styled_info(
            self,
            "Paie recalculée ✅",
            f"🔄 {recalc_count} ligne(s) recalculée(s) depuis les fiches Tiers et le pointage actuel (Base : {base_jrs:.0f} jrs).\n"
            "Cliquez sur 💾 Enregistrer pour sauvegarder les nouveaux montants.",
        )

    def _dedupliquer_paie_courante(self) -> None:
        """Supprime les doublons de paie déjà présents sur la déclaration courante (non clôturée)."""
        if self._est_cloturee:
            styled_warning(self, "Paie clôturée", "Cette paie est clôturée et ne peut plus être modifiée.")
            return
        if self._dirty:
            if not self._save_grid(show_feedback=False):
                return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from import_paie_excel import dedupliquer_paies_declaration
            res = dedupliquer_paies_declaration(session, self.declaration_id)
            session.commit()
            sup = res.get("supprimes", 0)
            if sup > 0:
                self._load_data()
                if self.on_synced:
                    self.on_synced()
                styled_info(
                    self,
                    "Doublons supprimés ✅",
                    f"🧹 {sup} ligne(s) en double supprimée(s) ({res.get('restants', 0)} salarié(s) conservé(s)).\n"
                    "La déclaration (RS, CSS, TFP, FOPROLOS) a été resynchronisée.",
                )
            else:
                styled_info(self, "Aucun doublon", "Aucun doublon détecté sur ce mois.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur dédoublonnage", str(e))
        finally:
            session.close()

    def _check_avancements_echelon_eligibles(self) -> None:
        """Détecte les salariés actifs éligibles à un avancement d'échelon à la fin du mois de paie."""
        if not hasattr(self, "_echelon_alert_bar"):
            return
        self._echelon_eligibles_cache = []
        if self._est_cloturee or not self._societe_id or not self.db_manager:
            self._echelon_alert_bar.setVisible(False)
            return
        session = self.db_manager.get_session()
        if not session:
            self._echelon_alert_bar.setVisible(False)
            return
        try:
            import calendar as _cal
            from sqlalchemy import and_, or_
            from models import GrilleSalaireLigne, Tiers, TypeTiers, tiers_role_filter
            from grilles_salaires_dialog_qt import calculer_anciennete_echelon, resoudre_grille_pour_salarie

            last_day = _cal.monthrange(self._annee, self._mois)[1]
            ref_d = date(self._annee, self._mois, last_day)

            sals = (
                session.query(Tiers)
                .filter(
                    tiers_role_filter(TypeTiers.SALARIE),
                    or_(Tiers.salarie_actif.is_(True), Tiers.salarie_actif.is_(None)),
                    or_(
                        Tiers.salarie_societe_id == self._societe_id,
                        and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self._societe_id),
                    ),
                )
                .order_by(Tiers.nom.asc())
                .all()
            )
            lignes_by_gid: dict[int, list[Any]] = {}
            for lg in session.query(GrilleSalaireLigne).all():
                lignes_by_gid.setdefault(int(lg.grille_id), []).append(lg)  # type: ignore[arg-type]

            elig: list[dict[str, Any]] = []
            for sal in sals:
                g_obj = resoudre_grille_pour_salarie(session, sal, societe_id=self._societe_id)
                if g_obj is None:
                    continue
                gid = int(g_obj.id)  # type: ignore[arg-type]
                lgs = lignes_by_gid.get(gid, [])
                anc = calculer_anciennete_echelon(sal, g_obj, lgs, ref_date=ref_d)
                if anc.get("est_eligible"):
                    elig.append({
                        "tiers_id": int(sal.id),  # type: ignore[arg-type]
                        "nom": str(sal.nom or ""),
                        "categorie": str(sal.categorie_salarie or ""),
                        "ancien_echelon": str(sal.echelon_salarie or ""),
                        "prochain_echelon": str(anc.get("prochain_echelon") or ""),
                        "date_prochain": anc.get("date_prochain") or ref_d,
                        "duree_requise_mois": int(anc.get("duree_requise_mois") or 24),
                        "grille_id": gid,
                    })
            self._echelon_eligibles_cache = elig
            if not elig:
                self._echelon_alert_bar.setVisible(False)
                return
            preview = ", ".join(
                f"{e['nom']} ({e['ancien_echelon']} → {e['prochain_echelon']})"
                for e in elig[:3]
            )
            if len(elig) > 3:
                preview += f" +{len(elig) - 3} autre(s)"
            self._lbl_echelon_alert.setText(
                f"⬆️ {len(elig)} salarié(s) éligible(s) à un avancement d'échelon ({self._mois:02d}/{self._annee}) : {preview}"
            )
            self._echelon_alert_bar.setVisible(True)
        except Exception as e:
            logger.debug(f"_check_avancements_echelon_eligibles: {e}")
            self._echelon_alert_bar.setVisible(False)
        finally:
            session.close()

    @Slot()
    def _on_apply_echelon_avancements_from_paie(self) -> None:
        """Applique les avancements d'échelon éligibles détectés et propose de recalculer la paie."""
        elig = list(getattr(self, "_echelon_eligibles_cache", []))
        if not elig or not self.db_manager:
            return
        lines_txt = "\n".join(
            f"• {e['nom']} ({e['categorie']}) : {e['ancien_echelon']} → {e['prochain_echelon']}"
            for e in elig[:12]
        )
        if len(elig) > 12:
            lines_txt += f"\n… et {len(elig) - 12} autre(s)."
        if not styled_question(
            self,
            "Appliquer les avancements d'échelon",
            f"Passer {len(elig)} salarié(s) éligible(s) à l'échelon supérieur et mettre à jour "
            f"leur salaire de base depuis la grille ?\n\n{lines_txt}",
        ):
            return

        session = self.db_manager.get_session()
        if not session:
            return
        advanced = 0
        try:
            import calendar as _cal
            from models import GrilleSalaire, GrilleSalaireLigne, Tiers
            from grilles_salaires_dialog_qt import avancer_echelon_salarie, calculer_anciennete_echelon

            last_day = _cal.monthrange(self._annee, self._mois)[1]
            ref_d = date(self._annee, self._mois, last_day)
            lignes_cache: dict[int, list[Any]] = {}
            grilles_cache: dict[int, Any] = {}
            for e in elig:
                sal = session.get(Tiers, e["tiers_id"])
                if sal is None:
                    continue
                gid = int(e["grille_id"])
                if gid not in lignes_cache:
                    lignes_cache[gid] = session.query(GrilleSalaireLigne).filter_by(grille_id=gid).all()
                    grilles_cache[gid] = session.query(GrilleSalaire).filter_by(id=gid).first()
                # Rattraper tous les échelons échus jusqu'à fin du mois de paie (max 15 paliers)
                promu_sal = False
                for _step in range(15):
                    anc_s = calculer_anciennete_echelon(sal, grilles_cache[gid], lignes_cache[gid], ref_date=ref_d)
                    if not anc_s.get("est_eligible"):
                        break
                    d_eff_s = anc_s.get("date_prochain") or ref_d
                    h = avancer_echelon_salarie(
                        session, sal, lignes_cache[gid], d_eff_s,
                        motif=f"Avancement à l'ancienneté ({int(anc_s.get('duree_requise_mois') or 24)} mois dans {sal.echelon_salarie})",
                        societe_id=self._societe_id,
                    )
                    if h is None:
                        break
                    promu_sal = True
                if promu_sal:
                    advanced += 1
            session.commit()
        except Exception as exc:
            session.rollback()
            styled_critical(self, "Erreur", str(exc))
            return
        finally:
            session.close()

        self._check_avancements_echelon_eligibles()
        if advanced > 0:
            if hasattr(self, "_recalculer_toute_paie"):
                self._recalculer_toute_paie()
            styled_info(
                self,
                "Avancements appliqués ✅",
                f"{advanced} salarié(s) promu(s) à l'échelon supérieur et salaire(s) de base mis à jour.",
            )

    @Slot()
    def _open_grilles_salaires_dialog(self, tab_index: int = 0) -> None:
        """Ouvre le dialogue Conventions Collectives, Grilles & Augmentations."""
        try:
            from grilles_salaires_dialog_qt import GrillesSalairesDialogQt
            dlg = GrillesSalairesDialogQt(self, self.db_manager, societe_id=self._societe_id)
            if tab_index and hasattr(dlg, "_tabs") and 0 <= tab_index < dlg._tabs.count():
                dlg._tabs.setCurrentIndex(tab_index)
            dlg.exec()
            self._check_avancements_echelon_eligibles()
        except Exception as e:
            logger.error(f"_open_grilles_salaires_dialog: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _open_conges_absences_dialog(self) -> None:
        """Ouvre la gestion des Congés Payés & Absences Exceptionnelles puis synchronise le pointage du mois."""
        try:
            from conges_absences_dialog_qt import CongesAbsencesDialogQt, get_synthese_conges_mois
            dlg = CongesAbsencesDialogQt(
                self, self.db_manager, societe_id=self._societe_id,
                annee=self._annee, mois=self._mois, read_only=self._est_cloturee,
            )
            dlg.exec()
            if self._est_cloturee or self._table.rowCount() == 0:
                return
            session = self.db_manager.get_session() if self.db_manager else None
            if not session:
                return
            synced = 0
            try:
                base_jrs = float(self._cb_base_jrs.currentData() or self._cal_info.get("base_jours", 26.0))
                self._loading_grid = True
                for r in range(self._table.rowCount()):
                    prof = self._row_sal_profile.get(r, {})
                    tid = prof.get("tiers_id")
                    if not tid:
                        continue
                    syn = get_synthese_conges_mois(session, int(tid), self._annee, self._mois)
                    j_c = float(syn["jours_conges"])
                    j_ap = float(syn["jours_absences_payees"])
                    j_anp = float(syn["jours_absences_non_payees"])
                    old_j_ap = float(prof.get("jours_absences_payees", 0.0) or 0.0)
                    old_j_anp = float(prof.get("jours_absences_non_payees", 0.0) or 0.0)
                    it_c = self._table.item(r, self.COL_JRS_CONG)
                    old_j_c = _parse_float_cell(it_c.text()) if it_c else 0.0
                    prof["jours_absences_payees"] = j_ap
                    prof["jours_absences_non_payees"] = j_anp
                    self._row_sal_profile[r] = prof
                    if (
                        j_c > 0.0 or j_ap > 0.0 or j_anp > 0.0
                        or abs(j_c - old_j_c) > 0.01 or abs(j_ap - old_j_ap) > 0.01 or abs(j_anp - old_j_anp) > 0.01
                    ):
                        it_f = self._table.item(r, self.COL_JRS_FER)
                        j_f = _parse_float_cell(it_f.text()) if it_f else 0.0
                        if prof.get("date_entree") is not None:
                            pt_row = calculer_pointage_salarie(
                                prof,
                                self._annee,
                                self._mois,
                                base_jours_mois=base_jrs,
                                cal_info=self._cal_info,
                                jours_feries_override=j_f,
                                jours_conges=j_c,
                                jours_absences_payees=j_ap,
                                jours_absences_non_payees=j_anp,
                            )
                            j_t_new = float(pt_row["jours_travailles"])
                        else:
                            j_t_new = max(0.0, round(base_jrs - j_f - j_c - j_ap - j_anp, 1))
                        it_t = self._table.item(r, self.COL_JRS_TRAV)
                        if it_t is not None:
                            it_t.setText(f"{j_t_new:.1f}")
                        if it_c is not None:
                            it_c.setText(f"{j_c:.1f}")
                        synced += 1
            finally:
                self._loading_grid = False
                session.close()
            if synced > 0:
                self._recalculer_toute_paie()
        except Exception as e:
            logger.error(f"_open_conges_absences_dialog: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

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
            from utils_fiscal import active_declarations_for_year
            active_decl_ids_ms = list(active_declarations_for_year(session, self._societe_id, self._annee).keys())
            q_paies_an = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == self._societe_id,
                PaieMensuelle.annee == self._annee,
            )
            if active_decl_ids_ms:
                q_paies_an = q_paies_an.filter(
                    (PaieMensuelle.declaration_id.is_(None))
                    | (PaieMensuelle.declaration_id.in_(active_decl_ids_ms))
                )
            paies_an = q_paies_an.all()
            existing_supp_tids = {
                p.tiers_id for p in paies_an
                if p.declaration_id == self.declaration_id
                and (getattr(p, "type_paie", None) or "MENSUEL") == type_code
                and p.tiers_id is not None
            }
            mois_by_tid: dict[int, set[int]] = {}
            imp_an_by_tid: dict[int, float] = {}
            for p in paies_an:
                if p.tiers_id:
                    if (getattr(p, "type_paie", None) or "MENSUEL") == "MENSUEL":
                        mois_by_tid.setdefault(p.tiers_id, set()).add(int(p.mois))
                    imp_an_by_tid[p.tiers_id] = imp_an_by_tid.get(p.tiers_id, 0.0) + float(p.salaire_imposable or 0.0)

            for t in salaries:
                if t.id in existing_supp_tids:
                    continue
                eligible, _, _ = verifier_eligibilite_et_prorata_entree(t, self._annee, self._mois)
                if not eligible or getattr(t, "salarie_actif", True) is False:
                    continue
                prof_s = self._extract_sal_profile(
                    t, session=session, annee=self._annee, mois=self._mois, societe_id=self._societe_id
                )
                base_ref = float(prof_s.get("salaire_base_ref", 0.0) or 0.0)
                primes_ref_s = float(prof_s.get("primes_ref", 0.0) or 0.0)
                brut_ref = round(base_ref + primes_ref_s, 3) if (base_ref + primes_ref_s) > 0.0 else float(getattr(t, "salaire_brut_mensuel", 0.0) or 0.0)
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
                    nb_enfants_etudiants=nb_et,
                    nb_enfants_handicapes=nb_ha,
                    parents_charge=nb_pa,
                    autres_deductions_irpp=aut_d,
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
        et demande s'il faut importer uniquement le mois courant ou tous les mois non clôturés."""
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

        # Demander la portée de l'import : mois courant uniquement ou tous les mois
        mois_nom = MOIS_NOMS.get(self._mois or 1, str(self._mois))
        scope_dlg = QDialog(self)
        scope_dlg.setWindowTitle("📥 Portée de l'import Excel")
        scope_dlg.setModal(True)
        scope_dlg.setMinimumWidth(460)
        svl = QVBoxLayout(scope_dlg)
        svl.setSpacing(12)
        svl.setContentsMargins(16, 16, 16, 16)
        lbl_q = QLabel(
            f"<b>Quelles périodes souhaitez-vous importer depuis le(s) fichier(s) sélectionné(s) ?</b><br><br>"
            f"• <b>Mois courant uniquement ({mois_nom} {self._annee})</b> : ne charge que les bulletins de ce mois.<br>"
            f"• <b>Tous les mois du fichier</b> : importe tous les mois présents "
            f"(les mois déjà clôturés sont automatiquement ignorés)."
        )
        lbl_q.setWordWrap(True)
        svl.addWidget(lbl_q)

        choice = {"mode": None}
        s_btns = QHBoxLayout()
        s_btns.setSpacing(8)
        b_cur = QPushButton(f"📅 Mois courant ({mois_nom} {self._annee})")
        b_cur.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        b_cur.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cur.clicked.connect(lambda: (choice.__setitem__("mode", "current"), scope_dlg.accept()))

        b_all = QPushButton("📚 Tous les mois")
        b_all.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        b_all.setCursor(Qt.CursorShape.PointingHandCursor)
        b_all.clicked.connect(lambda: (choice.__setitem__("mode", "all"), scope_dlg.accept()))

        b_cancel = QPushButton("Annuler")
        b_cancel.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cancel.clicked.connect(scope_dlg.reject)

        s_btns.addWidget(b_cur)
        s_btns.addWidget(b_all)
        s_btns.addStretch()
        s_btns.addWidget(b_cancel)
        svl.addLayout(s_btns)

        if scope_dlg.exec() != QDialog.DialogCode.Accepted or not choice["mode"]:
            return

        filtre_an = self._annee if choice["mode"] == "current" else None
        filtre_mo = self._mois if choice["mode"] == "current" else None

        try:
            from import_paie_excel import importer_fichier_paie_excel
            lines_report = []
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                for p in paths:
                    stats = importer_fichier_paie_excel(
                        session,
                        self._societe_id,
                        p,
                        filtre_annee=filtre_an,
                        filtre_mois=filtre_mo,
                    )
                    clot_ign = stats.get("mois_clotures_ignores", 0)
                    extra_clot = f", {clot_ign} mois clôturé(s) ignoré(s)" if clot_ign else ""
                    lines_report.append(
                        f"• {stats['fichier']} ({stats['type']}) : "
                        f"{stats.get('salaries_crees', 0)} créés, {stats.get('salaries_maj', 0)} maj, "
                        f"{stats.get('bulletins_importes', 0)} bulletins ({stats.get('mois_touches', 0)} mois{extra_clot})"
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
            scope_txt = f"Mois courant ({mois_nom} {self._annee})" if choice["mode"] == "current" else "Tous les mois"
            styled_info(
                self,
                "Import Paie Excel terminé ✅",
                f"Portée : {scope_txt}\n\n" + "\n".join(lines_report),
            )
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

    def _open_documents_salaries(self) -> None:
        """Ouvre le module d'impression des formulaires officiels salariés (Certificat IRPP, CNSS, Recrutement)."""
        try:
            from documents_salaries_pdf import DocumentsSalariesDialogQt

            sel_nom: Optional[str] = None
            sel_tiers_id: Optional[int] = None
            r = self._table.currentRow()
            if r >= 0:
                it0 = self._table.item(r, 0)
                if it0 is not None:
                    sel_nom = it0.text().strip() or None
                    uid = it0.data(Qt.ItemDataRole.UserRole + 1)
                    if uid is not None:
                        try:
                            sel_tiers_id = int(uid)
                        except (TypeError, ValueError):
                            pass

            dlg = DocumentsSalariesDialogQt.create(
                self,
                db_manager=self.db_manager,
                societe_id=self._societe_id or 0,
                annee=self._annee,
                initial_tiers_id=sel_tiers_id,
                initial_salarie_nom=sel_nom,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_documents_salaries: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir les documents salariés :\n{e}")
