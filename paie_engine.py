# -*- coding: utf-8 -*-
# paie_engine.py
"""
Moteur de calcul de la Paie Mensuelle & Synchronisation DB (sans dépendance Qt).
Extrait de paie_dialog_qt.py pour séparer la logique métier de l'interface Qt.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from constants import detect_tfp_regime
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
        # Art. 90 : taux horaire réel = base_ref / h_par_j, indépendant de b_jrs (24..27 j)
        base_hs_mensuel = round((base_ref / h_par_j) * h_mois, 3) if h_par_j > 0.0 else round(base_ref * b_jrs, 3)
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
    # Art. 40-IV CIRPPIS : 5 % du revenu net après frais professionnels, plafonné à 450 DT par parent (max 2)
    rev_apres_fp = max(0.0, round(rev_annuel - frais_pro, 3))
    ded_par = min(2, max(0, parents_charge or 0)) * min(450.0, round(rev_apres_fp * 0.05, 3))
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

    # Prorata mensuel Formule N°2 : liquidation au dernier mois de l'exercice (`nb_an`), sinon prorata imp_m / rev_annuel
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
        f2_css = calculer_irpp_css_formule2(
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
        css_m = f2_css["css_mois"]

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
        taux_tfp = 0.02 if tfp_row.taux is None else float(tfp_row.taux)
        tfp_row.taxe_due = round(base_tfp * taux_tfp, 3)
        tfp_row.reste_a_payer = max(0.0, round(tfp_row.taxe_due - float(tfp_row.avance_formation or 0.0), 3))

    # 4. FOPROLOS (1%)
    fopro_row = session.query(FOPROLOS).filter_by(declaration_id=declaration_id).first()
    if fopro_row is None:
        fopro_row = FOPROLOS(declaration_id=declaration_id, taux=0.01)
        session.add(fopro_row)
    fopro_row.base_contribution = base_fopro
    taux_fopro = 0.01 if fopro_row.taux is None else float(fopro_row.taux)
    fopro_row.contribution_due = round(base_fopro * taux_fopro, 3)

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
        is_mensuel = str(getattr(row, "type_paie", None) or "MENSUEL").upper() == "MENSUEL"
        inc_m = 1 if is_mensuel else 0
        if row.tiers_id:
            oi, or_, oc, om = cum_by_tid.get(int(row.tiers_id), (0.0, 0.0, 0.0, 0))
            cum_by_tid[int(row.tiers_id)] = (oi + imp, or_ + irpp, oc + css, om + inc_m)
        nk = (row.salarie_nom or "").strip().lower()
        if nk:
            oi, or_, oc, om = cum_by_nom.get(nk, (0.0, 0.0, 0.0, 0))
            cum_by_nom[nk] = (oi + imp, or_ + irpp, oc + css, om + inc_m)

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


