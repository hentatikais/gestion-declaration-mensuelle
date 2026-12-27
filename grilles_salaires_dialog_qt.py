# -*- coding: utf-8 -*-
"""
Gestion des Catégories, Échelons, Grilles de Salaires,
Augmentations Salariales et Augmentations des Primes (PySide6).
"""
from __future__ import annotations

import calendar
import json
import logging
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QDate, Qt, Slot
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from models import (
    AugmentationSalariale,
    BaremePrimes,
    GrilleSalaire,
    GrilleSalaireLigne,
    GrilleSalaireVersion,
    Societe,
    Tiers,
    TypeTiers,
    tiers_role_filter,
)
from msgbox_qt import styled_critical, styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# =============================================================================
#  CONSTANTES & HELPERS MÉTIER PURS
# =============================================================================

CATEGORIES_DEFAUT: List[str] = [f"Cat. {i}" for i in range(1, 11)]
ECHELONS_DEFAUT: List[str] = [f"Éch. {i}" for i in range(1, 11)]

PRIME_FIELDS: List[Tuple[str, str]] = [
    ("prime_transport",  "Prime de transport"),
    ("prime_presence",   "Prime de présence"),
    ("prime_rendement",  "Prime de rendement"),
    ("prime_anciennete", "Prime d'ancienneté"),
    ("autres_primes",    "Autres primes"),
]
PRIME_LABELS: Dict[str, str] = dict(PRIME_FIELDS)

CIBLE_OPTIONS: List[Tuple[str, str]] = [
    ("SALAIRE_BASE",     "Salaire de base uniquement"),
    ("GLOBALE",          "Salaire de base + Toutes les primes"),
    ("TOUTES_PRIMES",    "Toutes les primes (hors salaire de base)"),
    ("prime_transport",  "Prime de transport"),
    ("prime_presence",   "Prime de présence"),
    ("prime_rendement",  "Prime de rendement"),
    ("prime_anciennete", "Prime d'ancienneté"),
    ("autres_primes",    "Autres primes"),
]

MODE_OPTIONS: List[Tuple[str, str]] = [
    ("POURCENTAGE",  "+ Pourcentage (%)"),
    ("MONTANT_FIXE", "+ Montant fixe (DT)"),
    ("VALEUR_CIBLE", "Nouveau montant fixe (DT)"),
]

TYPE_AUG_LABELS: Dict[str, str] = {
    "SALAIRE_BASE":       "Salaire de base",
    "PRIMES":             "Primes",
    "GLOBALE":            "Globale (Base + Primes)",
    "AVANCEMENT_ECHELON": "Avancement échelon",
    "GRILLE":             "Application grille",
}


def _fmt_dt(val: Any) -> str:
    try:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


def _natural_sort_key(text: Any) -> Tuple[Any, ...]:
    parts = re.split(r"(\d+)", str(text or "").strip().lower())
    return tuple(int(p) if p.isdigit() else p for p in parts)


def convertir_salaire_grille_pour_salarie(
    montant_grille: float,
    mode_grille: str = "MENSUEL",
    mode_salarie: str = "MENSUEL",
    regime_horaire: str = "48h",
) -> float:
    """Convertit un salaire de base issu d'une grille (MENSUEL / JOURNALIER / HORAIRE)
    vers l'unité du salarié selon le régime horaire (48h = 26j / 208h, 40h = 22j / 173,333h)."""
    val = max(0.0, float(montant_grille or 0.0))
    mg = (mode_grille or "MENSUEL").strip().upper()
    ms = (mode_salarie or "MENSUEL").strip().upper()
    if val <= 0.0 or mg == ms:
        return round(val, 3)
    is_40 = (regime_horaire or "48h").strip().lower() == "40h"
    j_mois = 22.0 if is_40 else 26.0
    h_mois = (173.0 + 1.0 / 3.0) if is_40 else 208.0
    if mg == "JOURNALIER":
        mensuel = val * j_mois
    elif mg == "HORAIRE":
        mensuel = val * h_mois
    else:
        mensuel = val
    if ms == "JOURNALIER":
        return round(mensuel / j_mois, 3)
    if ms == "HORAIRE":
        return round(mensuel / h_mois, 3)
    return round(mensuel, 3)


def calculer_nouvelle_valeur(ancien: float, mode: str, valeur: float) -> float:
    """Calcule la nouvelle valeur arrondie au millime selon le mode choisi."""
    anc = max(0.0, float(ancien or 0.0))
    val = float(valeur or 0.0)
    if mode == "POURCENTAGE":
        return round(max(0.0, anc * (1.0 + val / 100.0)), 3)
    if mode == "MONTANT_FIXE":
        return round(max(0.0, anc + val), 3)
    if mode == "VALEUR_CIBLE":
        return round(max(0.0, val), 3)
    return round(anc, 3)


def simuler_augmentation_salarie(
    sal: Any,
    cible: str,
    mode: str,
    valeur: float,
    regime_horaire: str = "48h",
) -> Dict[str, Any]:
    """Simule une augmentation salariale ou de prime(s) sur un salarié sans modifier la DB."""
    from utils_math import salaire_base_mensuel_equivalent
    anc_base = round(float(getattr(sal, "salaire_base", 0.0) or 0.0), 3)
    mode_rem = str(getattr(sal, "mode_remuneration", None) or "MENSUEL").upper()
    anc_base_mensuel = salaire_base_mensuel_equivalent(anc_base, mode_rem, regime_horaire=regime_horaire)
    anc_primes: Dict[str, float] = {
        k: round(float(getattr(sal, k, 0.0) or 0.0), 3) for k, _ in PRIME_FIELDS
    }
    anc_tot_primes = round(sum(anc_primes.values()), 3)
    anc_brut = round(anc_base_mensuel + anc_tot_primes, 3)

    new_base = anc_base
    new_primes = dict(anc_primes)
    updates: Dict[str, float] = {}

    if cible == "SALAIRE_BASE":
        new_base = calculer_nouvelle_valeur(anc_base, mode, valeur)
        updates["salaire_base"] = new_base
        type_aug = "SALAIRE_BASE"
        prime_cible = None
        anc_cible_val = anc_base
        new_cible_val = new_base
    elif cible == "GLOBALE":
        new_base = calculer_nouvelle_valeur(anc_base, mode, valeur)
        updates["salaire_base"] = new_base
        if mode == "POURCENTAGE":
            for k in anc_primes:
                if anc_primes[k] > 0:
                    new_primes[k] = calculer_nouvelle_valeur(anc_primes[k], mode, valeur)
                    updates[k] = new_primes[k]
        type_aug = "GLOBALE"
        prime_cible = "TOUTES"
        anc_cible_val = anc_brut
        new_cible_val = round(
            salaire_base_mensuel_equivalent(new_base, mode_rem, regime_horaire=regime_horaire)
            + sum(new_primes.values()),
            3,
        )
    elif cible == "TOUTES_PRIMES":
        for k in anc_primes:
            if mode == "POURCENTAGE":
                if anc_primes[k] > 0:
                    new_primes[k] = calculer_nouvelle_valeur(anc_primes[k], mode, valeur)
                    updates[k] = new_primes[k]
            else:
                if anc_primes[k] > 0:
                    new_primes[k] = calculer_nouvelle_valeur(anc_primes[k], mode, valeur)
                    updates[k] = new_primes[k]
        type_aug = "PRIMES"
        prime_cible = "TOUTES"
        anc_cible_val = anc_tot_primes
        new_cible_val = round(sum(new_primes.values()), 3)
    elif cible in PRIME_LABELS:
        new_primes[cible] = calculer_nouvelle_valeur(anc_primes[cible], mode, valeur)
        updates[cible] = new_primes[cible]
        type_aug = "PRIMES"
        prime_cible = cible
        anc_cible_val = anc_primes[cible]
        new_cible_val = new_primes[cible]
    else:
        type_aug = "SALAIRE_BASE"
        prime_cible = None
        anc_cible_val = anc_base
        new_cible_val = anc_base

    new_tot_primes = round(sum(new_primes.values()), 3)
    new_brut = round(
        salaire_base_mensuel_equivalent(new_base, mode_rem, regime_horaire=regime_horaire) + new_tot_primes,
        3,
    )
    ecart_cible = round(new_cible_val - anc_cible_val, 3)
    ecart_brut = round(new_brut - anc_brut, 3)
    taux_eff = round((ecart_cible / anc_cible_val) * 100.0, 2) if anc_cible_val > 0 else 0.0

    return {
        "tiers_id": getattr(sal, "id", None),
        "salarie_nom": str(getattr(sal, "nom", "") or ""),
        "categorie": str(getattr(sal, "categorie_salarie", "") or ""),
        "echelon": str(getattr(sal, "echelon_salarie", "") or ""),
        "type_augmentation": type_aug,
        "prime_cible": prime_cible,
        "ancien_base": anc_base,
        "nouveau_base": new_base,
        "ancien_cible": anc_cible_val,
        "nouveau_cible": new_cible_val,
        "ecart_cible": ecart_cible,
        "ancien_brut": anc_brut,
        "nouveau_brut": new_brut,
        "ecart_brut": ecart_brut,
        "taux_effectif": taux_eff,
        "updates": updates,
    }


def appliquer_augmentation_salarie(
    session: Any,
    sal: Any,
    cible: str,
    mode: str,
    valeur: float,
    date_effet: date,
    motif: str = "",
    societe_id: Optional[int] = None,
) -> Optional[AugmentationSalariale]:
    """Applique l'augmentation au salarié en base et crée l'entrée d'historique AugmentationSalariale."""
    soc_id = societe_id or getattr(sal, "salarie_societe_id", None) or getattr(sal, "societe_id", None)
    regime_h = "48h"
    if soc_id and session is not None:
        from models import Societe
        soc_obj = session.get(Societe, int(soc_id))
        if soc_obj is not None and getattr(soc_obj, "paie_regime_horaire", None):
            regime_h = str(soc_obj.paie_regime_horaire)
    sim = simuler_augmentation_salarie(sal, cible, mode, valeur, regime_horaire=regime_h)
    if abs(sim["ecart_brut"]) < 0.0005 and not sim["updates"]:
        return None
    for field, new_v in sim["updates"].items():
        setattr(sal, field, new_v)

    hist = AugmentationSalariale(
        societe_id=soc_id,
        tiers_id=sal.id,
        salarie_nom=sal.nom or "",
        date_effet=date_effet,
        type_augmentation=sim["type_augmentation"],
        mode_calcul=mode,
        taux_pourcentage=float(valeur) if mode == "POURCENTAGE" else sim["taux_effectif"],
        montant_ecart=sim["ecart_brut"],
        ancienne_categorie=sal.categorie_salarie,
        nouvelle_categorie=sal.categorie_salarie,
        ancien_echelon=sal.echelon_salarie,
        nouvel_echelon=sal.echelon_salarie,
        ancien_salaire_base=sim["ancien_base"],
        nouveau_salaire_base=sim["nouveau_base"],
        prime_cible=sim["prime_cible"],
        ancienne_prime_val=sim["ancien_cible"] if sim["prime_cible"] else 0.0,
        nouvelle_prime_val=sim["nouveau_cible"] if sim["prime_cible"] else 0.0,
        ancien_brut=sim["ancien_brut"],
        nouveau_brut=sim["nouveau_brut"],
        motif=(motif or "").strip() or None,
    )
    session.add(hist)
    return hist


def _add_months(d: date, months: int) -> date:
    """Ajoute N mois calendaires à une date (clamp au dernier jour du mois si besoin)."""
    import calendar
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, last_day))


def _months_between(d1: date, d2: date) -> int:
    """Nombre entier de mois complets écoulés entre d1 et d2."""
    if d2 < d1:
        return 0
    m = (d2.year - d1.year) * 12 + (d2.month - d1.month)
    if d2.day < d1.day:
        m -= 1
    return max(0, m)


def calculer_anciennete_echelon(
    sal: Any,
    grille: Any,
    grille_lignes: List[Any],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Calcule l'ancienneté du salarié dans son échelon actuel et son éligibilité au passage à l'échelon suivant."""
    today = ref_date or date.today()
    d_deb = getattr(sal, "date_dernier_echelon", None) or getattr(sal, "date_entree", None)
    cat = (getattr(sal, "categorie_salarie", None) or "").strip()
    ech = (getattr(sal, "echelon_salarie", None) or "").strip()
    def_mois = int(getattr(grille, "duree_avancement_mois", 24) or 24) if grille is not None else 24

    same_cat = sorted(
        [l for l in grille_lignes if (getattr(l, "categorie", None) or "").strip().lower() == cat.lower()],
        key=lambda l: _natural_sort_key(getattr(l, "echelon", "")),
    ) if cat else []

    cur_ligne = None
    next_ligne = None
    for i, lg in enumerate(same_cat):
        if (getattr(lg, "echelon", None) or "").strip().lower() == ech.lower():
            cur_ligne = lg
            if i + 1 < len(same_cat):
                next_ligne = same_cat[i + 1]
            break

    duree_req = int(getattr(cur_ligne, "duree_mois_echelon", 0) or 0) if cur_ligne is not None else 0
    if duree_req <= 0:
        duree_req = def_mois

    if d_deb is None:
        return {
            "date_debut_echelon": None,
            "anciennete_mois": 0,
            "duree_requise_mois": duree_req,
            "date_prochain": None,
            "prochain_echelon": getattr(next_ligne, "echelon", None) if next_ligne else None,
            "est_eligible": False,
        }

    anc_mois = _months_between(d_deb, today)
    d_proch = _add_months(d_deb, duree_req)
    est_elig = (next_ligne is not None) and (today >= d_proch)
    return {
        "date_debut_echelon": d_deb,
        "anciennete_mois": anc_mois,
        "duree_requise_mois": duree_req,
        "date_prochain": d_proch if next_ligne is not None else None,
        "prochain_echelon": getattr(next_ligne, "echelon", None) if next_ligne else None,
        "est_eligible": est_elig,
    }


def _resolve_version_salaire_base(
    session: Any,
    grille_id: int,
    categorie: str,
    echelon: str,
    ref_date: date,
    fallback: float = 0.0,
) -> float:
    """Résout le salaire de base d'un couple (catégorie, échelon) depuis la version datée
    de `GrilleSalaireVersion` active à `ref_date` (évite d'appliquer une version future 2027/2028)."""
    sb_out = float(fallback or 0.0)
    try:
        ver_eff = (
            session.query(GrilleSalaireVersion)
            .filter(
                GrilleSalaireVersion.grille_id == grille_id,
                GrilleSalaireVersion.date_effet <= ref_date,
            )
            .order_by(GrilleSalaireVersion.date_effet.desc(), GrilleSalaireVersion.id.desc())
            .first()
        )
        if ver_eff is None:
            ver_eff = (
                session.query(GrilleSalaireVersion)
                .filter(GrilleSalaireVersion.grille_id == grille_id)
                .order_by(GrilleSalaireVersion.date_effet.asc(), GrilleSalaireVersion.id.asc())
                .first()
            )
        if ver_eff is not None:
            vals_v = json.loads(str(getattr(ver_eff, "valeurs_json", "[]") or "[]"))
            ck_n = (categorie or "").strip().lower()
            ek_n = (echelon or "").strip().lower()
            for it_v in vals_v:
                if (
                    isinstance(it_v, dict)
                    and str(it_v.get("categorie", "")).strip().lower() == ck_n
                    and str(it_v.get("echelon", "")).strip().lower() == ek_n
                ):
                    v_sb = float(it_v.get("salaire_base", 0.0) or 0.0)
                    if v_sb > 0.0:
                        sb_out = v_sb
                    break
    except Exception:
        pass
    return sb_out


def avancer_echelon_salarie(
    session: Any,
    sal: Any,
    grille_lignes: List[Any],
    date_effet: date,
    motif: str = "Avancement d'échelon",
    societe_id: Optional[int] = None,
) -> Optional[AugmentationSalariale]:
    """Fait passer le salarié à l'échelon supérieur dans sa catégorie sur sa grille et met à jour son salaire."""
    cat = (sal.categorie_salarie or "").strip()
    ech = (sal.echelon_salarie or "").strip()
    if not cat:
        return None
    same_cat = sorted(
        [l for l in grille_lignes if (l.categorie or "").strip().lower() == cat.lower()],
        key=lambda l: _natural_sort_key(l.echelon or ""),
    )
    if not same_cat:
        return None

    next_ligne: Optional[Any] = None
    if not ech:
        next_ligne = same_cat[0]
    else:
        for i, lg in enumerate(same_cat):
            if (lg.echelon or "").strip().lower() == ech.lower():
                if i + 1 < len(same_cat):
                    next_ligne = same_cat[i + 1]
                break
    if next_ligne is None:
        return None

    anc_base = round(float(sal.salaire_base or 0.0), 3)
    anc_brut = sal.salaire_brut_mensuel
    anc_ech = sal.echelon_salarie

    sal.echelon_salarie = next_ligne.echelon
    sal.date_dernier_echelon = date_effet
    sb_grille = _resolve_version_salaire_base(
        session,
        int(next_ligne.grille_id),
        str(next_ligne.categorie or ""),
        str(next_ligne.echelon or ""),
        date_effet,
        fallback=float(next_ligne.salaire_base or 0.0),
    )
    if sb_grille > 0:
        g_obj = session.query(GrilleSalaire).filter_by(id=next_ligne.grille_id).first()
        sb_conv = convertir_salaire_grille_pour_salarie(
            sb_grille,
            mode_grille=str(getattr(g_obj, "mode_remuneration", None) or "MENSUEL") if g_obj is not None else "MENSUEL",
            mode_salarie=str(getattr(sal, "mode_remuneration", None) or "MENSUEL"),
            regime_horaire=str(getattr(g_obj, "regime_horaire", None) or "48h") if g_obj is not None else "48h",
        )
        # Ne jamais diminuer involontairement un sursalaire négocié supérieur à la grille
        sal.salaire_base = max(float(sal.salaire_base or 0.0), float(sb_conv))

    new_base = round(float(sal.salaire_base or 0.0), 3)
    new_brut = sal.salaire_brut_mensuel
    ecart = round(new_brut - anc_brut, 3)
    taux = round((ecart / anc_brut) * 100.0, 2) if anc_brut > 0 else 0.0
    soc_id = societe_id or getattr(sal, "salarie_societe_id", None) or getattr(sal, "societe_id", None)

    hist = AugmentationSalariale(
        societe_id=soc_id,
        tiers_id=sal.id,
        salarie_nom=sal.nom or "",
        date_effet=date_effet,
        type_augmentation="AVANCEMENT_ECHELON",
        mode_calcul="GRILLE",
        taux_pourcentage=taux,
        montant_ecart=ecart,
        ancienne_categorie=sal.categorie_salarie,
        nouvelle_categorie=sal.categorie_salarie,
        ancien_echelon=anc_ech,
        nouvel_echelon=next_ligne.echelon,
        ancien_salaire_base=anc_base,
        nouveau_salaire_base=new_base,
        ancien_brut=anc_brut,
        nouveau_brut=new_brut,
        motif=(motif or "Avancement d'échelon").strip(),
    )
    session.add(hist)
    return hist


def revaloriser_grille(
    session,
    grille_id: int,
    cible: str,
    mode: str,
    valeur: float,
    categorie_filtre: str = "",
) -> int:
    """Revalorise en masse les lignes d'une grille de salaires (salaire de base et/ou primes)."""
    q = session.query(GrilleSalaireLigne).filter_by(grille_id=grille_id)
    lignes = q.all()
    cat_f = (categorie_filtre or "").strip().lower()
    count = 0
    for lg in lignes:
        if cat_f and (lg.categorie or "").strip().lower() != cat_f:
            continue
        if cible == "SALAIRE_BASE":
            lg.salaire_base = calculer_nouvelle_valeur(lg.salaire_base, mode, valeur)
        elif cible == "GLOBALE":
            lg.salaire_base = calculer_nouvelle_valeur(lg.salaire_base, mode, valeur)
            if mode == "POURCENTAGE":
                for k, _ in PRIME_FIELDS:
                    cur = float(getattr(lg, k, 0.0) or 0.0)
                    if cur > 0:
                        setattr(lg, k, calculer_nouvelle_valeur(cur, mode, valeur))
        elif cible == "TOUTES_PRIMES":
            for k, _ in PRIME_FIELDS:
                cur = float(getattr(lg, k, 0.0) or 0.0)
                if cur > 0:
                    setattr(lg, k, calculer_nouvelle_valeur(cur, mode, valeur))
        elif cible in PRIME_LABELS:
            cur = float(getattr(lg, cible, 0.0) or 0.0)
            setattr(lg, cible, calculer_nouvelle_valeur(cur, mode, valeur))
        count += 1
    return count


def _sync_latest_version_to_lignes(session: Any, grille_id: int) -> None:
    """Synchronise `GrilleSalaireLigne` avec la version datée la plus récente de la grille."""
    latest = (
        session.query(GrilleSalaireVersion)
        .filter_by(grille_id=grille_id)
        .order_by(GrilleSalaireVersion.date_effet.desc(), GrilleSalaireVersion.id.desc())
        .first()
    )
    if not latest:
        return
    try:
        vals = json.loads(latest.valeurs_json or "[]")
    except Exception:
        vals = []
    if not isinstance(vals, list):
        return
    existing = {
        ((lg.categorie or "").strip().lower(), (lg.echelon or "").strip().lower()): lg
        for lg in session.query(GrilleSalaireLigne).filter_by(grille_id=grille_id).all()
    }
    seen_keys = set()
    for item in vals:
        if not isinstance(item, dict):
            continue
        cat = str(item.get("categorie", "") or "").strip()
        ech = str(item.get("echelon", "") or "").strip()
        if not cat or not ech:
            continue
        sal_b = round(max(0.0, float(item.get("salaire_base", 0.0) or 0.0)), 3)
        dur_m_raw = item.get("duree_mois_echelon")
        dur_m = int(dur_m_raw) if dur_m_raw not in (None, "", 0, "0") else None
        k = (cat.lower(), ech.lower())
        seen_keys.add(k)
        if k in existing:
            existing[k].categorie = cat
            existing[k].echelon = ech
            existing[k].salaire_base = sal_b
            existing[k].duree_mois_echelon = dur_m
        else:
            session.add(GrilleSalaireLigne(
                grille_id=grille_id, categorie=cat, echelon=ech,
                salaire_base=sal_b, duree_mois_echelon=dur_m,
            ))
    for k, lg in existing.items():
        if k not in seen_keys:
            session.delete(lg)


def ensure_initial_grille_version(session: Any, grille_id: int) -> Any:
    """Garantit qu'une grille possède au moins une version datée (crée la version initiale depuis ses lignes)."""
    ver = (
        session.query(GrilleSalaireVersion)
        .filter_by(grille_id=grille_id)
        .order_by(GrilleSalaireVersion.date_effet.desc(), GrilleSalaireVersion.id.desc())
        .first()
    )
    if ver is not None:
        return ver
    g = session.query(GrilleSalaire).filter_by(id=grille_id).first()
    lignes = session.query(GrilleSalaireLigne).filter_by(grille_id=grille_id).all()
    lignes.sort(key=lambda l: (_natural_sort_key(l.categorie), _natural_sort_key(l.echelon)))
    vals = [
        {
            "categorie": str(l.categorie or ""),
            "echelon": str(l.echelon or ""),
            "salaire_base": round(float(getattr(l, "salaire_base", 0.0) or 0.0), 3),
            "duree_mois_echelon": getattr(l, "duree_mois_echelon", None),
        }
        for l in lignes
    ]
    d_eff = getattr(g, "date_effet", None) or date.today()
    ver = GrilleSalaireVersion(
        grille_id=grille_id,
        date_effet=d_eff,
        mode_creation="INITIAL",
        taux_pourcentage=0.0,
        montant_ecart=0.0,
        motif="Grille initiale",
        valeurs_json=json.dumps(vals, ensure_ascii=False),
    )
    session.add(ver)
    session.flush()
    return ver


def creer_version_grille(
    session: Any,
    grille_id: int,
    date_effet: date,
    mode_creation: str,
    valeur: float = 0.0,
    motif: str = "",
    source_version_id: Optional[int] = None,
) -> GrilleSalaireVersion:
    """Crée une nouvelle revalorisation datée de la grille (en %, +DT, ou saisie manuelle libre)."""
    src_ver = None
    if source_version_id:
        src_ver = session.query(GrilleSalaireVersion).filter_by(id=source_version_id).first()
    if src_ver is None:
        src_ver = ensure_initial_grille_version(session, grille_id)

    try:
        base_vals = json.loads(src_ver.valeurs_json or "[]")
    except Exception:
        base_vals = []

    new_vals = []
    for item in base_vals:
        if not isinstance(item, dict):
            continue
        anc = round(max(0.0, float(item.get("salaire_base", 0.0) or 0.0)), 3)
        if mode_creation == "POURCENTAGE":
            nouv = calculer_nouvelle_valeur(anc, "POURCENTAGE", valeur)
        elif mode_creation == "MONTANT_FIXE":
            nouv = calculer_nouvelle_valeur(anc, "MONTANT_FIXE", valeur)
        else:
            # Mode MANUEL : cloner les valeurs pour permettre la ressaisie manuelle libre
            nouv = anc
        new_vals.append({
            "categorie": str(item.get("categorie", "") or ""),
            "echelon": str(item.get("echelon", "") or ""),
            "salaire_base": nouv,
            "duree_mois_echelon": item.get("duree_mois_echelon"),
        })

    ver = GrilleSalaireVersion(
        grille_id=grille_id,
        date_effet=date_effet,
        mode_creation=mode_creation,
        taux_pourcentage=float(valeur) if mode_creation == "POURCENTAGE" else 0.0,
        montant_ecart=float(valeur) if mode_creation == "MONTANT_FIXE" else 0.0,
        motif=(motif or "").strip() or None,
        valeurs_json=json.dumps(new_vals, ensure_ascii=False),
    )
    session.add(ver)
    session.flush()
    _sync_latest_version_to_lignes(session, grille_id)
    return ver


def enregistrer_valeurs_version_grille(
    session: Any,
    version_id: int,
    valeurs: List[Dict[str, Any]],
) -> None:
    """Enregistre les valeurs ressaisies manuellement d'une version datée de grille."""
    ver = session.query(GrilleSalaireVersion).filter_by(id=version_id).first()
    if not ver:
        return
    clean_vals = []
    for item in valeurs:
        cat = str(item.get("categorie", "") or "").strip()
        ech = str(item.get("echelon", "") or "").strip()
        if not cat or not ech:
            continue
        dur_raw = item.get("duree_mois_echelon")
        dur_m = int(dur_raw) if dur_raw not in (None, "", 0, "0") else None
        clean_vals.append({
            "categorie": cat,
            "echelon": ech,
            "salaire_base": round(max(0.0, float(item.get("salaire_base", 0.0) or 0.0)), 3),
            "duree_mois_echelon": dur_m,
        })
    clean_vals.sort(key=lambda x: (_natural_sort_key(x["categorie"]), _natural_sort_key(x["echelon"])))
    ver.valeurs_json = json.dumps(clean_vals, ensure_ascii=False)
    session.flush()
    _sync_latest_version_to_lignes(session, int(ver.grille_id))


def default_regimes_primes() -> Dict[str, Dict[str, bool]]:
    """Régime social (CNSS) et fiscal (IRPP) par défaut de chaque prime."""
    return {k: {"soumis_cnss": True, "imposable": True} for k, _ in PRIME_FIELDS}


def get_regimes_primes(bareme: Any) -> Dict[str, Dict[str, bool]]:
    """Retourne le dictionnaire normalisé `{prime_key: {'soumis_cnss': bool, 'imposable': bool}}`."""
    res = default_regimes_primes()
    if bareme is None:
        return res
    raw = getattr(bareme, "regimes_json", None) if not isinstance(bareme, dict) else bareme
    data: Any = None
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    if isinstance(data, dict):
        for k, _ in PRIME_FIELDS:
            entry = data.get(k)
            if isinstance(entry, dict):
                res[k] = {
                    "soumis_cnss": bool(entry.get("soumis_cnss", True)),
                    "imposable": bool(entry.get("imposable", True)),
                }
    return res


def calculer_bases_primes(
    primes: Dict[str, float],
    regimes: Optional[Dict[str, Dict[str, bool]]] = None,
) -> Dict[str, float]:
    """Ventile les primes entre assujetties / hors CNSS et imposables / non imposables."""
    reg = regimes if isinstance(regimes, dict) else default_regimes_primes()
    total = 0.0
    cnss_ok = 0.0
    cnss_no = 0.0
    imp_ok = 0.0
    imp_no = 0.0
    for k, _ in PRIME_FIELDS:
        v = max(0.0, float(primes.get(k, 0.0) or 0.0))
        total += v
        r_k = reg.get(k) or {}
        if r_k.get("soumis_cnss", True):
            cnss_ok += v
        else:
            cnss_no += v
        if r_k.get("imposable", True):
            imp_ok += v
        else:
            imp_no += v
    return {
        "total_primes": round(total, 3),
        "primes_cnss": round(cnss_ok, 3),
        "primes_non_cnss": round(cnss_no, 3),
        "primes_imposables": round(imp_ok, 3),
        "primes_non_imposables": round(imp_no, 3),
    }


def get_convention_for_societe(
    session: Any,
    societe_id: Optional[int] = None,
    societe_grille_id: Optional[int] = None,
) -> Optional[str]:
    """Retourne le nom de la convention collective associée à une société (ou via sa grille par défaut)."""
    if session is None:
        return None
    conv = ""
    gid = societe_grille_id
    if societe_id is not None:
        try:
            soc = session.query(Societe).filter_by(id=societe_id).first()
            if soc is not None:
                conv = str(getattr(soc, "convention_collective", None) or "").strip()
                if not gid:
                    raw_g = getattr(soc, "grille_salaire_id", None)
                    gid = int(raw_g) if raw_g else None
        except Exception:
            pass
    if not conv and gid is not None:
        try:
            g0 = session.query(GrilleSalaire).filter_by(id=gid).first()
            if g0 is not None:
                conv = str(getattr(g0, "convention", None) or "").strip()
        except Exception:
            pass
    return conv or None


def resoudre_grille_pour_salarie(
    session: Any,
    tiers_obj: Any,
    societe_id: Optional[int] = None,
    societe_grille_id: Optional[int] = None,
    convention_collective: Optional[str] = None,
) -> Optional[GrilleSalaire]:
    """Résout la `GrilleSalaire` applicable à un salarié selon la convention de la société
    et le mode de rémunération du salarié (`MENSUEL`, `JOURNALIER`, `HORAIRE`).

    Une convention collective peut contenir 1, 2 ou 3 grilles (une par mode) :
      1. Si une convention est identifiée et possède une grille exactement dans le mode du salarié,
         elle est sélectionnée automatiquement (ex. salarié horaire -> grille Horaire de la convention).
      2. Sinon, repli sur la grille explicite du salarié, la grille par défaut de la société,
         ou la grille Mensuelle / première grille de la convention (la conversion d'unité prenant le relais).
    """
    if session is None:
        return None
    sal_mode = str(getattr(tiers_obj, "mode_remuneration", None) or "MENSUEL").strip().upper()
    if sal_mode not in ("MENSUEL", "JOURNALIER", "HORAIRE"):
        sal_mode = "MENSUEL"

    soc_id_eff = (
        societe_id
        or getattr(tiers_obj, "salarie_societe_id", None)
        or getattr(tiers_obj, "societe_id", None)
    )
    direct_gid = getattr(tiers_obj, "grille_salaire_id", None)
    direct_g: Optional[GrilleSalaire] = None
    if direct_gid:
        try:
            direct_g = session.query(GrilleSalaire).filter_by(id=int(direct_gid)).first()
        except Exception:
            direct_g = None

    # Déterminer la convention collective effective
    conv_eff = (convention_collective or "").strip()
    if not conv_eff and direct_g is not None:
        conv_eff = str(getattr(direct_g, "convention", None) or "").strip()
    if not conv_eff:
        conv_eff = get_convention_for_societe(
            session,
            societe_id=int(soc_id_eff) if soc_id_eff is not None else None,
            societe_grille_id=societe_grille_id,
        ) or ""

    # Si le salarié a une grille directe qui correspond déjà à son mode, la retourner directement
    if direct_g is not None:
        dg_mode = str(getattr(direct_g, "mode_remuneration", None) or "MENSUEL").strip().upper()
        if dg_mode == sal_mode:
            return direct_g

    # Chercher les grilles de la convention (1 à 3 grilles : Mensuel / Journalier / Horaire)
    if conv_eff:
        try:
            conv_low = conv_eff.lower()
            conv_grilles = [
                g for g in session.query(GrilleSalaire).all()
                if str(getattr(g, "convention", None) or "").strip().lower() == conv_low
            ]
        except Exception:
            conv_grilles = []
        if conv_grilles:
            for g in conv_grilles:
                if str(getattr(g, "mode_remuneration", None) or "MENSUEL").strip().upper() == sal_mode:
                    return g
            # Aucune grille dédiée pour ce mode dans la convention -> repli
            if direct_g is not None:
                return direct_g
            if societe_grille_id is not None:
                for g in conv_grilles:
                    if int(g.id) == int(societe_grille_id):  # type: ignore[arg-type]
                        return g
            for g in conv_grilles:
                if str(getattr(g, "mode_remuneration", None) or "MENSUEL").strip().upper() == "MENSUEL":
                    return g
            return conv_grilles[0]

    if direct_g is not None:
        return direct_g

    # Repli hérité : grille par défaut de la société
    fallback_gid = societe_grille_id
    if not fallback_gid and soc_id_eff is not None:
        try:
            soc_obj = session.query(Societe).filter_by(id=int(soc_id_eff)).first()
            if soc_obj is not None:
                fallback_gid = getattr(soc_obj, "grille_salaire_id", None)
        except Exception:
            fallback_gid = None
    if fallback_gid:
        try:
            return session.query(GrilleSalaire).filter_by(id=int(fallback_gid)).first()
        except Exception:
            return None
    return None


def _resolve_active_bareme_primes(
    session: Any,
    societe_id: Optional[int] = None,
    ref_date: Optional[date] = None,
    grille_salaire_id: Optional[int] = None,
) -> Optional[BaremePrimes]:
    """Résout le barème de primes actif à `ref_date` selon la convention collective / grille :
      1. Barème rattaché directement à `grille_salaire_id` (prioritaire, trans-dossier)
      2. Barème rattaché à la même `convention` (partagé entre les 1 à 3 grilles de la convention)
      3. Barème général de la société (`societe_id == soc`, sans grille)
      4. Barème général global (`societe_id IS NULL`, sans grille)
    Les revalorisations de la grille de salaires n'affectent jamais ce barème : les primes
    restent fixes jusqu'à la date d'effet d'une nouvelle version de `BaremePrimes`.
    """
    if session is None:
        return None
    gid = grille_salaire_id
    conv_norm = ""
    if societe_id is not None:
        try:
            soc_obj = session.query(Societe).filter_by(id=societe_id).first()
            if soc_obj is not None:
                conv_norm = str(getattr(soc_obj, "convention_collective", None) or "").strip().lower()
                if gid is None:
                    raw_gid = getattr(soc_obj, "grille_salaire_id", None)
                    gid = int(raw_gid) if raw_gid else None
        except Exception:
            pass

    if gid is not None:
        try:
            g_obj = session.query(GrilleSalaire).filter_by(id=gid).first()
            if g_obj is not None:
                g_conv = str(getattr(g_obj, "convention", None) or "").strip().lower()
                if g_conv:
                    conv_norm = g_conv
        except Exception:
            pass

    bps = session.query(BaremePrimes).all()
    if ref_date is not None:
        bps = [b for b in bps if getattr(b, "date_effet", None) and b.date_effet <= ref_date]
    if not bps:
        return None

    def _scope_priority(b: Any) -> int:
        b_gid = getattr(b, "grille_salaire_id", None)
        b_conv = str(getattr(b, "convention", None) or "").strip().lower()
        b_soc = getattr(b, "societe_id", None)
        # Les barèmes de primes étant partagés au niveau de la convention collective,
        # un barème plus récent de la même convention prime sur un ancien barème d'une grille secondaire.
        if (gid is not None and b_gid == gid) or (conv_norm and b_conv and b_conv == conv_norm):
            return 3
        if b_gid is None and societe_id is not None and b_soc == societe_id:
            return 2
        if b_gid is None and b_soc is None:
            return 1
        return 0

    candidates = [b for b in bps if _scope_priority(b) > 0]
    if not candidates:
        return None

    candidates.sort(
        key=lambda b: (
            _scope_priority(b),
            getattr(b, "date_effet", date.min),
            int(getattr(b, "id", 0) or 0),
        ),
        reverse=True,
    )
    return candidates[0]


def get_active_regimes_primes(
    session: Any,
    societe_id: Optional[int] = None,
    ref_date: Optional[date] = None,
    grille_salaire_id: Optional[int] = None,
) -> Dict[str, Dict[str, bool]]:
    """Charge les régimes CNSS/Imposable du barème des primes actif à `ref_date` (selon la convention/grille)."""
    if session is None:
        return default_regimes_primes()
    try:
        chosen = _resolve_active_bareme_primes(
            session, societe_id=societe_id, ref_date=ref_date, grille_salaire_id=grille_salaire_id
        )
        if chosen is None:
            return default_regimes_primes()
        return get_regimes_primes(chosen)
    except Exception:
        return default_regimes_primes()


def resoudre_remuneration_a_date(
    session: Any,
    tiers_obj: Any,
    annee: int,
    mois: int,
    societe_id: Optional[int] = None,
    societe_grille_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Résout le salaire de base et les primes applicables à un salarié pour la paie `(annee, mois)`
    selon la date d'effet des versions de grille de salaires et des barèmes datés de primes.

    - Une revalorisation de grille ou un barème de primes daté du `01/07/2026` s'applique
      automatiquement à partir de la paie de juillet 2026 (et n'affecte pas juin 2026).
    - Si aucune version datée n'est trouvée pour la grille/catégorie/échelon du salarié,
      les montants de sa fiche `Tiers` sont utilisés en repli.
    """
    last_day = calendar.monthrange(annee, mois)[1]
    ref_date = date(annee, mois, last_day)

    sal_base = float(getattr(tiers_obj, "salaire_base", 0.0) or 0.0)
    source_base = "Fiche Tiers"

    soc_id_eff = (
        societe_id
        or getattr(tiers_obj, "salarie_societe_id", None)
        or getattr(tiers_obj, "societe_id", None)
    )
    g_resolved = resoudre_grille_pour_salarie(
        session,
        tiers_obj,
        societe_id=int(soc_id_eff) if soc_id_eff is not None else None,
        societe_grille_id=societe_grille_id,
    )
    gid = int(g_resolved.id) if g_resolved is not None else (getattr(tiers_obj, "grille_salaire_id", None) or societe_grille_id)  # type: ignore[arg-type]

    cat = str(getattr(tiers_obj, "categorie_salarie", "") or "").strip()
    ech = str(getattr(tiers_obj, "echelon_salarie", "") or "").strip()
    if session is not None and gid and cat and ech:
        try:
            ver = (
                session.query(GrilleSalaireVersion)
                .filter(
                    GrilleSalaireVersion.grille_id == int(gid),
                    GrilleSalaireVersion.date_effet <= ref_date,
                )
                .order_by(GrilleSalaireVersion.date_effet.desc(), GrilleSalaireVersion.id.desc())
                .first()
            )
            if ver is not None:
                vals = json.loads(str(getattr(ver, "valeurs_json", "[]") or "[]"))
                if isinstance(vals, list):
                    ck, ek = cat.lower(), ech.lower()
                    g_mode = str(getattr(g_resolved, "mode_remuneration", None) or "MENSUEL") if g_resolved is not None else "MENSUEL"
                    g_reg = str(getattr(g_resolved, "regime_horaire", None) or "48h") if g_resolved is not None else "48h"
                    sal_mode = str(getattr(tiers_obj, "mode_remuneration", None) or "MENSUEL")
                    for item in vals:
                        if not isinstance(item, dict):
                            continue
                        if (
                            str(item.get("categorie", "") or "").strip().lower() == ck
                            and str(item.get("echelon", "") or "").strip().lower() == ek
                        ):
                            v_sb = round(max(0.0, float(item.get("salaire_base", 0.0) or 0.0)), 3)
                            if v_sb > 0.0:
                                sb_conv = convertir_salaire_grille_pour_salarie(
                                    v_sb,
                                    mode_grille=g_mode,
                                    mode_salarie=sal_mode,
                                    regime_horaire=g_reg,
                                )
                                d_e = getattr(ver, "date_effet", None)
                                if sal_base <= 0.0 or sb_conv >= sal_base:
                                    sal_base = sb_conv
                                    source_base = f"Grille ({d_e.strftime('%d/%m/%Y')})" if d_e else "Grille"
                                else:
                                    # Préserver le sursalaire individuel négocié supérieur au minimum conventionnel
                                    source_base = f"Sursalaire > Grille ({d_e.strftime('%d/%m/%Y')})" if d_e else "Sursalaire > Grille"
                            break
        except Exception as e:
            logger.debug(f"resoudre_remuneration_a_date(grille): {e}")

    # Primes datées (barème lié à la convention collective / grille, indépendant des augmentations de la grille)
    primes_out: Dict[str, float] = {
        k: round(float(getattr(tiers_obj, k, 0.0) or 0.0), 3)
        for k, _ in PRIME_FIELDS
    }
    regimes_out = default_regimes_primes()
    source_primes = "Fiche Tiers"
    if session is not None:
        try:
            bp = _resolve_active_bareme_primes(
                session,
                societe_id=int(soc_id_eff) if soc_id_eff is not None else None,
                ref_date=ref_date,
                grille_salaire_id=int(gid) if gid is not None else None,
            )
            if bp is not None:
                applied_any = False
                for k, _ in PRIME_FIELDS:
                    bp_val = round(float(getattr(bp, k, 0.0) or 0.0), 3)
                    if bp_val > 0.0:
                        primes_out[k] = bp_val
                        applied_any = True
                regimes_out = get_regimes_primes(bp)
                if applied_any:
                    d_bp = getattr(bp, "date_effet", None)
                    conv_lbl = str(getattr(bp, "convention", None) or "").strip()
                    tag_conv = f" · {conv_lbl}" if conv_lbl else ""
                    source_primes = (
                        f"Barème primes{tag_conv} ({d_bp.strftime('%d/%m/%Y')})"
                        if d_bp
                        else f"Barème primes{tag_conv}"
                    )
        except Exception as e:
            logger.debug(f"resoudre_remuneration_a_date(primes): {e}")

    tot_p = round(sum(primes_out.values()), 3)
    return {
        "salaire_base": round(sal_base, 3),
        "prime_transport": primes_out["prime_transport"],
        "prime_presence": primes_out["prime_presence"],
        "prime_rendement": primes_out["prime_rendement"],
        "prime_anciennete": primes_out["prime_anciennete"],
        "autres_primes": primes_out["autres_primes"],
        "primes_total": tot_p,
        "regimes_primes": regimes_out,
        "source_base": source_base,
        "source_primes": source_primes,
    }


def creer_bareme_primes(
    session: Any,
    societe_id: Optional[int],
    date_effet: date,
    mode_augmentation: str,
    valeur: float = 0.0,
    primes_manuelles: Optional[Dict[str, float]] = None,
    motif: str = "",
    regimes: Optional[Dict[str, Dict[str, bool]]] = None,
    grille_salaire_id: Optional[int] = None,
    convention: Optional[str] = None,
) -> BaremePrimes:
    """Crée un nouveau barème daté des primes (lié à une convention collective / grille, ou général)."""
    conv_val = (convention or "").strip() or None
    if grille_salaire_id is not None and not conv_val:
        g_obj = session.query(GrilleSalaire).filter_by(id=grille_salaire_id).first()
        if g_obj is not None:
            conv_val = str(getattr(g_obj, "convention", None) or getattr(g_obj, "nom", None) or "").strip() or None

    if grille_salaire_id is not None:
        prev = (
            session.query(BaremePrimes)
            .filter(BaremePrimes.grille_salaire_id == grille_salaire_id)
            .order_by(BaremePrimes.date_effet.desc(), BaremePrimes.id.desc())
            .first()
        )
    else:
        prev = (
            session.query(BaremePrimes)
            .filter(
                BaremePrimes.grille_salaire_id.is_(None),
                (BaremePrimes.societe_id == societe_id) | (BaremePrimes.societe_id.is_(None)),
            )
            .order_by(BaremePrimes.date_effet.desc(), BaremePrimes.id.desc())
            .first()
        )
    vals: Dict[str, float] = {}
    if mode_augmentation in ("POURCENTAGE", "MONTANT_FIXE") and prev is not None:
        for k, _ in PRIME_FIELDS:
            anc = float(getattr(prev, k, 0.0) or 0.0)
            if mode_augmentation == "POURCENTAGE":
                vals[k] = calculer_nouvelle_valeur(anc, "POURCENTAGE", valeur) if anc > 0 else 0.0
            else:
                vals[k] = calculer_nouvelle_valeur(anc, "MONTANT_FIXE", valeur) if anc > 0 else 0.0
    else:
        src = primes_manuelles or {}
        for k, _ in PRIME_FIELDS:
            vals[k] = round(max(0.0, float(src.get(k, 0.0) or 0.0)), 3)

    if regimes is not None:
        reg_clean = get_regimes_primes(regimes)
    elif prev is not None:
        reg_clean = get_regimes_primes(prev)
    else:
        reg_clean = default_regimes_primes()

    bp = BaremePrimes(
        societe_id=None if grille_salaire_id is not None else societe_id,
        grille_salaire_id=grille_salaire_id,
        convention=conv_val,
        date_effet=date_effet,
        mode_augmentation=mode_augmentation,
        taux_pourcentage=float(valeur) if mode_augmentation == "POURCENTAGE" else 0.0,
        prime_transport=vals["prime_transport"],
        prime_presence=vals["prime_presence"],
        prime_rendement=vals["prime_rendement"],
        prime_anciennete=vals["prime_anciennete"],
        autres_primes=vals["autres_primes"],
        regimes_json=json.dumps(reg_clean, ensure_ascii=False),
        motif=(motif or "").strip() or None,
    )
    session.add(bp)
    session.flush()
    return bp


def appliquer_bareme_primes_salaries(
    session: Any,
    bareme: Any,
    salaries: List[Any],
    societe_id: Optional[int] = None,
) -> int:
    """Applique le barème commun des primes à tous les salariés fournis et historise chaque changement."""
    updated = 0
    d_eff = getattr(bareme, "date_effet", None) or date.today()
    motif_b = getattr(bareme, "motif", None) or f"Barème primes du {d_eff.strftime('%d/%m/%Y')}"
    for sal in salaries:
        anc_primes = sal.total_primes
        anc_brut = sal.salaire_brut_mensuel
        for k, _ in PRIME_FIELDS:
            setattr(sal, k, round(float(getattr(bareme, k, 0.0) or 0.0), 3))
        new_primes = sal.total_primes
        new_brut = sal.salaire_brut_mensuel
        if abs(new_brut - anc_brut) >= 0.001:
            ec = round(new_brut - anc_brut, 3)
            tx = round((ec / anc_primes) * 100.0, 2) if anc_primes > 0 else 0.0
            session.add(AugmentationSalariale(
                societe_id=societe_id or getattr(sal, "salarie_societe_id", None) or getattr(sal, "societe_id", None),
                tiers_id=sal.id,
                salarie_nom=sal.nom or "",
                date_effet=d_eff,
                type_augmentation="PRIMES",
                mode_calcul=str(getattr(bareme, "mode_augmentation", "MANUEL") or "MANUEL"),
                taux_pourcentage=tx,
                montant_ecart=ec,
                ancienne_categorie=sal.categorie_salarie,
                nouvelle_categorie=sal.categorie_salarie,
                ancien_echelon=sal.echelon_salarie,
                nouvel_echelon=sal.echelon_salarie,
                ancien_salaire_base=round(float(sal.salaire_base or 0.0), 3),
                nouveau_salaire_base=round(float(sal.salaire_base or 0.0), 3),
                prime_cible="TOUTES",
                ancienne_prime_val=anc_primes,
                nouvelle_prime_val=new_primes,
                ancien_brut=anc_brut,
                nouveau_brut=new_brut,
                motif=motif_b,
            ))
            updated += 1
    return updated


def exporter_historique_augmentations_pdf(
    filepath: str,
    soc_nom: str,
    rows: List[Any],
    titre_filtre: str = "",
) -> str:
    """Génère un PDF A4 Paysage vectoriel (ReportLab + support arabe) de l'historique des augmentations."""
    import html as _h
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    try:
        from documents_salaries_pdf import _ar, _ensure_arabic_fonts
        font_reg, font_bold = _ensure_arabic_fonts()
    except Exception:
        font_reg, font_bold = "Helvetica", "Helvetica-Bold"
        def _ar(text: Any) -> str:
            return str(text or "")

    if font_reg != "Helvetica":
        for fname, fpath in (
            ("ArialAR-Italic", r"C:\Windows\Fonts\ariali.ttf"),
            ("ArialAR-BoldItalic", r"C:\Windows\Fonts\arialbi.ttf"),
        ):
            if os.path.exists(fpath) and fname not in pdfmetrics.getRegisteredFontNames():
                try:
                    pdfmetrics.registerFont(TTFont(fname, fpath))
                except Exception:
                    pass
        try:
            pdfmetrics.registerFontFamily(font_reg, normal=font_reg, bold=font_bold)
        except Exception:
            pass

    def _p(val: Any) -> str:
        return _h.escape(_ar(str(val or "")))

    NAVY = rl_colors.HexColor("#1E3A8A")
    BORDER = rl_colors.HexColor("#CBD5E1")
    SLATE_LIGHT = rl_colors.HexColor("#F8FAFC")
    SLATE_DARK = rl_colors.HexColor("#0F172A")
    SLATE_MED = rl_colors.HexColor("#475569")

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("AugT", parent=styles["Normal"], fontName=font_bold, fontSize=13, leading=16, textColor=NAVY)
    st_meta = ParagraphStyle("AugM", parent=styles["Normal"], fontName=font_reg, fontSize=8.5, leading=11, textColor=SLATE_MED)
    st_th = ParagraphStyle("AugH", parent=styles["Normal"], fontName=font_bold, fontSize=7.8, leading=10, textColor=rl_colors.white, alignment=TA_CENTER)
    st_c = ParagraphStyle("AugC", parent=styles["Normal"], fontName=font_reg, fontSize=7.8, leading=10, textColor=SLATE_DARK, alignment=TA_LEFT)
    st_cc = ParagraphStyle("AugCC", parent=st_c, alignment=TA_CENTER)
    st_cr = ParagraphStyle("AugCR", parent=st_c, alignment=TA_RIGHT)
    st_crb = ParagraphStyle("AugCRB", parent=st_cr, fontName=font_bold)

    doc = SimpleDocTemplate(
        filepath,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title="Historique des Augmentations Salariales et Primes",
    )

    story: List[Any] = [
        Paragraph(f"Historique des Augmentations Salariales & Primes{(' — ' + _p(titre_filtre)) if titre_filtre else ''}", st_title),
        Paragraph(f"<b>{_p(soc_nom)}</b>  |  Édité le {date.today().strftime('%d/%m/%Y')}  |  {len(rows)} mouvement(s)", st_meta),
        HRFlowable(width="100%", thickness=1.3, color=NAVY, spaceBefore=3, spaceAfter=6),
    ]

    headers = [
        "Date d'effet", "Salarié", "Type", "Cat. / Éch.",
        "Ancien Brut", "Nouveau Brut", "Écart", "Taux", "Motif",
    ]
    col_w = [22 * mm, 50 * mm, 32 * mm, 28 * mm, 24 * mm, 24 * mm, 22 * mm, 16 * mm, 55 * mm]  # = 273 mm
    data: List[List[Any]] = [[Paragraph(h, st_th) for h in headers]]
    tot_ecart = 0.0
    for r in rows:
        dt_s = r.date_effet.strftime("%d/%m/%Y") if getattr(r, "date_effet", None) else "—"
        typ_lbl = TYPE_AUG_LABELS.get(str(r.type_augmentation or ""), str(r.type_augmentation or ""))
        if r.prime_cible and r.prime_cible in PRIME_LABELS:
            typ_lbl = f"{typ_lbl} ({PRIME_LABELS[r.prime_cible]})"
        cat_ech = f"{r.nouvelle_categorie or '—'} / {r.nouvel_echelon or '—'}"
        if r.ancien_echelon and r.nouvel_echelon and r.ancien_echelon != r.nouvel_echelon:
            cat_ech = f"{r.nouvelle_categorie or ''} {r.ancien_echelon} → {r.nouvel_echelon}".strip()
        ec = float(r.montant_ecart or 0.0)
        tot_ecart += ec
        ec_hex = "#0F766E" if ec >= 0 else "#DC2626"
        data.append([
            Paragraph(dt_s, st_cc),
            Paragraph(_p(r.salarie_nom), st_c),
            Paragraph(_p(typ_lbl), st_c),
            Paragraph(_p(cat_ech), st_cc),
            Paragraph(_fmt_dt(r.ancien_brut), st_cr),
            Paragraph(_fmt_dt(r.nouveau_brut), st_crb),
            Paragraph(f"<font color='{ec_hex}'><b>{ec:+,.3f}</b></font>".replace(",", " "), st_cr),
            Paragraph(f"{float(r.taux_pourcentage or 0.0):+.2f} %", st_cc),
            Paragraph(_p(r.motif or "—"), st_c),
        ])

    tbl = Table(data, colWidths=col_w, repeatRows=1)
    tstyle = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.45, BORDER),
        ("BOX", (0, 0), (-1, -1), 0.75, NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(1, len(data)):
        if i % 2 == 0:
            tstyle.append(("BACKGROUND", (0, i), (-1, i), SLATE_LIGHT))
    tbl.setStyle(TableStyle(tstyle))
    story.append(tbl)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"<b>Impact cumulé sur la masse salariale mensuelle brute :</b> {_fmt_dt(tot_ecart)} DT",
        st_meta,
    ))
    doc.build(story)
    return filepath


# =============================================================================
#  DIALOGUE PRINCIPAL PYQT6 / PYSIDE6
# =============================================================================

class GrillesSalairesDialogQt(QDialog):
    """Gestion complète des grilles de salaires, catégories, échelons et augmentations salariales/primes."""

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe_id: Optional[int] = None,
        read_only: bool = False,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.read_only = read_only
        self.salaries_modified = False
        self._societe_nom = ""
        self._societe_grille_id: Optional[int] = None
        self._societe_convention: Optional[str] = None
        self._updating_grille_table = False

        self.setWindowTitle("📜 Conventions Collectives, Grilles & Augmentations")
        self.resize(1180, 740)
        self.setMinimumSize(980, 620)

        self._load_societe_info()
        self._build_ui()
        self._reload_all()

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _load_societe_info(self) -> None:
        if not self.societe_id:
            return
        try:
            with self._db_session() as s:
                soc = s.query(Societe).filter_by(id=self.societe_id).first()
                if soc:
                    self._societe_nom = str(soc.raison_sociale or "")
                    gid_s = getattr(soc, "grille_salaire_id", None)
                    self._societe_grille_id = int(gid_s) if gid_s else None
                    self._societe_convention = get_convention_for_societe(
                        s, societe_id=self.societe_id, societe_grille_id=self._societe_grille_id
                    )
        except Exception as e:
            logger.debug(f"_load_societe_info: {e}")

    def _btn(self, text: str, color: str, slot: Callable) -> QPushButton:
        b = QPushButton(text)
        b.setStyleSheet(
            f"QPushButton{{background:{color};color:white;border:none;"
            f"border-radius:6px;padding:6px 12px;font-weight:600;}}"
            f"QPushButton:hover{{background:{color}DD;}}"
            f"QPushButton:disabled{{background:#CBD5E1;color:#64748B;}}"
        )
        b.clicked.connect(slot)
        return b

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        # En-tête
        hdr = QHBoxLayout()
        title_txt = "📜 Conventions Collectives, Grilles & Augmentations"
        if self._societe_nom:
            title_txt += f"  —  {self._societe_nom}"
        lbl_t = QLabel(title_txt)
        lbl_t.setStyleSheet(f"font-size:13pt; font-weight:700; color:{COLORS['primary']};")
        hdr.addWidget(lbl_t)
        hdr.addStretch()
        vl.addLayout(hdr)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_conventions(), "📜  Conventions Collectives (Grilles & Primes)")
        self._tabs.addTab(self._build_tab_affectation(), "👥  Catégories & Échelons Salariés")
        self._tabs.addTab(self._build_tab_augmentations(), "📈  Augmentations Ponctuelles")
        self._tabs.addTab(self._build_tab_historique(), "📜  Historique des Augmentations")
        vl.addWidget(self._tabs, stretch=1)

        # Pied de fenêtre
        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            "background:#E2E8F0;color:#1E293B;border:none;border-radius:6px;padding:6px 18px;font-weight:600;"
        )
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    # -------------------------------------------------------------------------
    #  ONGLET 1 : CONVENTIONS COLLECTIVES (GRILLES + PRIMES & INDEMNITÉS)
    # -------------------------------------------------------------------------
    def _build_tab_conventions(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        # Bandeau principal : gestion de la Convention Collective
        conv_box = QGroupBox("📜 Convention Collective (contient 1 à 3 grilles : Mensuel / Journalier / Horaire + Primes & Indemnités)")
        cbl = QVBoxLayout(conv_box)
        cbl.setContentsMargins(10, 8, 10, 8)
        cbl.setSpacing(6)

        row_c = QHBoxLayout()
        row_c.addWidget(QLabel("<b>Convention active :</b>"))
        self._combo_conv = QComboBox()
        self._combo_conv.setMinimumWidth(300)
        self._combo_conv.currentIndexChanged.connect(self._on_conv_selected)
        row_c.addWidget(self._combo_conv, stretch=1)

        self._btn_new_conv = self._btn("➕ Nouvelle convention…", COLORS["primary"], self._on_new_convention)
        self._btn_ren_conv = self._btn("✏️ Renommer", COLORS["info"], self._on_rename_convention)
        self._btn_del_conv = self._btn("🗑 Supprimer convention", COLORS["error"], self._on_delete_convention)
        for b in (self._btn_new_conv, self._btn_ren_conv, self._btn_del_conv):
            b.setEnabled(not self.read_only)
            row_c.addWidget(b)
        cbl.addLayout(row_c)

        self._lbl_conv_summary = QLabel("Sélectionnez ou créez une convention collective.")
        self._lbl_conv_summary.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.8pt; font-weight:600;")
        cbl.addWidget(self._lbl_conv_summary)
        vl.addWidget(conv_box)

        # Sous-onglets à l'intérieur de la convention active : Grilles (1-3) + Primes & Indemnités
        self._conv_subtabs = QTabWidget()
        self._conv_subtabs.addTab(self._build_tab_grilles(), "🗂️  Grilles de Salaires (Mensuel / Journalier / Horaire)")
        self._conv_subtabs.addTab(self._build_tab_primes(), "🎁  Primes & Indemnités de la Convention (Datées)")
        vl.addWidget(self._conv_subtabs, stretch=1)
        return w

    # -------------------------------------------------------------------------
    #  SOUS-ONGLET 1A : GRILLES DE SALAIRES DE LA CONVENTION (1 À 3)
    # -------------------------------------------------------------------------
    def _build_tab_grilles(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        # Barre sélection / gestion grille dans la convention
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Grille de la convention :</b>"))
        self._combo_grille = QComboBox()
        self._combo_grille.setMinimumWidth(260)
        self._combo_grille.currentIndexChanged.connect(self._on_grille_selected)
        top.addWidget(self._combo_grille, stretch=1)

        self._btn_new_grille = self._btn("➕ Ajouter grille (M / J / H)…", COLORS["primary"], self._on_new_grille)
        self._btn_preset_grille = self._btn("⚡ Générer matrice (Cat. × Éch.)…", "#0F766E", self._on_generate_matrix_for_current)
        self._btn_dup_grille = self._btn("📋 Dupliquer", COLORS["info"], self._on_duplicate_grille)
        self._btn_del_grille = self._btn("🗑 Supprimer grille", COLORS["error"], self._on_delete_grille)
        for b in (self._btn_new_grille, self._btn_preset_grille, self._btn_dup_grille, self._btn_del_grille):
            b.setEnabled(not self.read_only)
            top.addWidget(b)
        vl.addLayout(top)

        # Barre versions datées / revalorisations de la grille
        ver_bar = QHBoxLayout()
        ver_bar.addWidget(QLabel("<b>Date d'effet / Revalorisation :</b>"))
        self._combo_grille_ver = QComboBox()
        self._combo_grille_ver.setMinimumWidth(340)
        self._combo_grille_ver.currentIndexChanged.connect(self._on_grille_version_selected)
        ver_bar.addWidget(self._combo_grille_ver, stretch=1)

        ver_bar.addWidget(QLabel("Durée échelon défaut :"))
        self._g_duree_def = QSpinBox()
        self._g_duree_def.setRange(1, 120)
        self._g_duree_def.setValue(24)
        self._g_duree_def.setSuffix(" mois")
        self._g_duree_def.setToolTip("Ancienneté par défaut (en mois) dans un échelon avant passage à l'échelon suivant")
        self._g_duree_def.setEnabled(not self.read_only)
        self._g_duree_def.valueChanged.connect(self._on_grille_duree_def_changed)
        ver_bar.addWidget(self._g_duree_def)

        self._btn_reval_grille = self._btn("📈 Nouvelle revalorisation datée…", "#0F766E", self._on_revaloriser_grille)
        self._btn_del_ver = self._btn("🗑 Supprimer version", COLORS["warning"], self._on_delete_grille_version)
        for b in (self._btn_reval_grille, self._btn_del_ver):
            b.setEnabled(not self.read_only)
            ver_bar.addWidget(b)
        vl.addLayout(ver_bar)

        # Barre structure de la matrice (Catégories en lignes × Échelons en colonnes)
        mat_bar = QHBoxLayout()
        mat_bar.setSpacing(6)
        self._btn_add_cat = self._btn("➕ Ajouter catégorie (ligne)", COLORS["primary"], self._on_add_matrix_cat)
        self._btn_add_ech = self._btn("➕ Ajouter échelon (colonne)", COLORS["info"], self._on_add_matrix_ech)
        self._btn_del_cat = self._btn("🗑 Supprimer catégorie", COLORS["error"], self._on_del_matrix_cat)
        self._btn_del_ech = self._btn("🗑 Supprimer échelon", COLORS["warning"], self._on_del_matrix_ech)
        for b in (self._btn_add_cat, self._btn_add_ech, self._btn_del_cat, self._btn_del_ech):
            b.setEnabled(not self.read_only)
            mat_bar.addWidget(b)
        mat_bar.addStretch()
        lbl_hint = QLabel("💡 Double-cliquez sur une cellule pour modifier directement le salaire (ligne 1 = durée en mois par échelon).")
        lbl_hint.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.5pt; font-style:italic;")
        mat_bar.addWidget(lbl_hint)
        vl.addLayout(mat_bar)

        # Matrice des salaires de base : Lignes = Catégories, Colonnes = Échelons
        self._matrix_echelons: List[str] = []
        self._tbl_grille = QTableWidget(0, 1)
        self._tbl_grille.setHorizontalHeaderLabels(["Catégorie \\ Échelon"])
        self._tbl_grille.setAlternatingRowColors(True)
        self._tbl_grille.verticalHeader().setVisible(False)
        self._tbl_grille.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        if self.read_only:
            self._tbl_grille.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_grille.setColumnWidth(0, 145)
        self._tbl_grille.itemChanged.connect(self._on_grille_cell_changed)
        vl.addWidget(self._tbl_grille, stretch=1)

        # Actions grille : synchroniser cette version datée vers les salariés
        act = QHBoxLayout()
        self._btn_sync_grille = self._btn("🔄 Appliquer cette version aux salariés rattachés", COLORS["success"], self._on_sync_grille_to_salaries)
        self._btn_sync_grille.setEnabled(not self.read_only)
        act.addWidget(self._btn_sync_grille)
        act.addStretch()
        self._lbl_grille_info = QLabel("")
        self._lbl_grille_info.setStyleSheet(f"color:{COLORS['text_secondary']}; font-weight:600;")
        act.addWidget(self._lbl_grille_info)
        vl.addLayout(act)
        return w

    # -------------------------------------------------------------------------
    #  ONGLET 2 : BARÈME DES PRIMES COMMUN À TOUTES LES CATÉGORIES (DATÉ)
    # -------------------------------------------------------------------------
    def _build_tab_primes(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        info = QLabel(
            "ℹ️  Les primes et indemnités sont définies au sein de la convention collective sélectionnée ci-dessus "
            "(partagées entre ses grilles Mensuelle, Journalière et Horaire, et entre tous les dossiers liés à cette convention). "
            "Leurs revalorisations sont indépendantes des augmentations de la grille des salaires."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        # Rappel de la convention collective active
        conv_bar = QHBoxLayout()
        self._lbl_bp_conv_active = QLabel("<b>Convention active :</b> —")
        self._lbl_bp_conv_active.setStyleSheet(f"color:{COLORS['primary']}; font-size:9.5pt;")
        conv_bar.addWidget(self._lbl_bp_conv_active, stretch=1)
        self._lbl_bp_conv_hint = QLabel("")
        self._lbl_bp_conv_hint.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.8pt;")
        conv_bar.addWidget(self._lbl_bp_conv_hint)
        vl.addLayout(conv_bar)

        # Formulaire de saisie / augmentation datée des primes
        box = QGroupBox("Enregistrer ou modifier un barème daté des primes (indépendant des augmentations de la grille)")
        bl = QVBoxLayout(box)
        bl.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Date d'effet :"))
        self._bp_date = QDateEdit(QDate.currentDate())
        self._bp_date.setCalendarPopup(True)
        self._bp_date.setDisplayFormat("dd/MM/yyyy")
        self._bp_date.setMinimumWidth(115)
        row1.addWidget(self._bp_date)

        row1.addWidget(QLabel("Mode :"))
        self._bp_mode = QComboBox()
        self._bp_mode.addItem("✏️ Saisie manuelle des primes", "MANUEL")
        self._bp_mode.addItem("📈 + Pourcentage (%) depuis le dernier barème", "POURCENTAGE")
        self._bp_mode.addItem("➕ + Montant fixe (DT) sur chaque prime active", "MONTANT_FIXE")
        self._bp_mode.currentIndexChanged.connect(self._on_bp_mode_changed)
        row1.addWidget(self._bp_mode)

        self._bp_val_lbl = QLabel("Taux / Montant :")
        row1.addWidget(self._bp_val_lbl)
        self._bp_val = QDoubleSpinBox()
        self._bp_val.setRange(-100.0, 999999.0)
        self._bp_val.setDecimals(2)
        self._bp_val.setValue(5.0)
        self._bp_val.setSuffix(" %")
        self._bp_val.setMinimumWidth(105)
        self._bp_val.valueChanged.connect(self._on_bp_calc_preview)
        row1.addWidget(self._bp_val)

        row1.addWidget(QLabel("Motif :"))
        self._bp_motif = QLineEdit()
        self._bp_motif.setPlaceholderText("Ex: Augmentation primes 2026, Prime transport...")
        row1.addWidget(self._bp_motif, stretch=1)
        bl.addLayout(row1)

        # Grille des 5 primes avec montant + régime CNSS & Imposable IRPP
        grid_p = QGridLayout()
        grid_p.setHorizontalSpacing(14)
        grid_p.setVerticalSpacing(4)
        self._bp_spins: Dict[str, QDoubleSpinBox] = {}
        self._bp_chk_cnss: Dict[str, QCheckBox] = {}
        self._bp_chk_imp: Dict[str, QCheckBox] = {}
        for col_i, (k, lbl) in enumerate(PRIME_FIELDS):
            short_lbl = lbl.replace("Prime de ", "").replace("Prime d'", "")
            lbl_w = QLabel(f"<b>{short_lbl}</b>")
            lbl_w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid_p.addWidget(lbl_w, 0, col_i)

            sp = self._money_spin(115)
            sp.valueChanged.connect(self._update_bp_resume)
            self._bp_spins[k] = sp
            grid_p.addWidget(sp, 1, col_i)

            chk_c = QCheckBox("Assuj. CNSS")
            chk_c.setChecked(True)
            chk_c.setEnabled(not self.read_only)
            chk_c.setToolTip(f"Cocher si « {lbl} » est soumise aux cotisations CNSS (salariale et patronale)")
            chk_c.toggled.connect(self._update_bp_resume)
            self._bp_chk_cnss[k] = chk_c
            grid_p.addWidget(chk_c, 2, col_i)

            chk_i = QCheckBox("Imposable IRPP")
            chk_i.setChecked(True)
            chk_i.setEnabled(not self.read_only)
            chk_i.setToolTip(f"Cocher si « {lbl} » est intégrée dans le salaire imposable (IRPP & CSS)")
            chk_i.toggled.connect(self._update_bp_resume)
            self._bp_chk_imp[k] = chk_i
            grid_p.addWidget(chk_i, 3, col_i)
        bl.addLayout(grid_p)

        self._lbl_bp_resume = QLabel("Total primes : 0.000 DT  ·  Soumis CNSS : 0.000 DT  ·  Imposable IRPP : 0.000 DT")
        self._lbl_bp_resume.setStyleSheet(f"color:{COLORS['primary']}; font-weight:600; font-size:9pt;")
        bl.addWidget(self._lbl_bp_resume)

        row3 = QHBoxLayout()
        self._btn_bp_add = self._btn("➕ Enregistrer nouvelle version datée", COLORS["primary"], self._on_save_new_bareme_primes)
        self._btn_bp_update = self._btn("💾 Modifier la version sélectionnée", COLORS["info"], self._on_update_selected_bareme_primes)
        self._btn_bp_del = self._btn("🗑 Supprimer version", COLORS["error"], self._on_delete_bareme_primes)
        self._btn_bp_apply = self._btn("🔄 Appliquer ce barème à tous les salariés actifs", COLORS["success"], self._on_apply_bareme_primes_to_all)
        for b in (self._btn_bp_add, self._btn_bp_update, self._btn_bp_del, self._btn_bp_apply):
            b.setEnabled(not self.read_only)
            row3.addWidget(b)
        row3.addStretch()
        bl.addLayout(row3)
        vl.addWidget(box)

        # Tableau historique des barèmes datés des primes
        self._tbl_bp = QTableWidget(0, 12)
        self._tbl_bp.setHorizontalHeaderLabels([
            "Date d'effet", "Convention / Grille", "Mode", "Transport", "Présence",
            "Rendement", "Ancienneté", "Autres Primes",
            "Total Primes", "Base CNSS", "Base Imposable", "Motif",
        ])
        self._tbl_bp.setAlternatingRowColors(True)
        self._tbl_bp.verticalHeader().setVisible(False)
        self._tbl_bp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_bp.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_bp.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_bp.itemSelectionChanged.connect(self._on_bp_row_selected)
        hdr_bp = self._tbl_bp.horizontalHeader()
        hdr_bp.setSectionResizeMode(11, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((0, 88), (1, 165), (2, 92), (3, 82), (4, 82), (5, 82), (6, 82), (7, 88), (8, 92), (9, 90), (10, 96)):
            self._tbl_bp.setColumnWidth(c, w_col)
        vl.addWidget(self._tbl_bp, stretch=1)

        self._on_bp_mode_changed()
        self._update_bp_resume()
        return w

    # -------------------------------------------------------------------------
    #  ONGLET 2 : AFFECTATION CATÉGORIES & ÉCHELONS DES SALARIÉS
    # -------------------------------------------------------------------------
    def _build_tab_affectation(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        filt = QHBoxLayout()
        filt.addWidget(QLabel("Recherche :"))
        self._aff_search = QLineEdit()
        self._aff_search.setPlaceholderText("Nom salarié, poste, catégorie...")
        self._aff_search.textChanged.connect(self._load_affectation_table)
        filt.addWidget(self._aff_search, stretch=1)

        self._aff_chk_anciens = QCheckBox("Inclure anciens salariés")
        self._aff_chk_anciens.toggled.connect(self._load_affectation_table)
        filt.addWidget(self._aff_chk_anciens)
        vl.addLayout(filt)

        # Barre d'affectation rapide sur la sélection
        bar = QGroupBox("Affecter Catégorie & Échelon aux salariés sélectionnés")
        bl = QHBoxLayout(bar)
        bl.setSpacing(6)
        bl.addWidget(QLabel("Grille :"))
        self._aff_grille = QComboBox()
        self._aff_grille.setMinimumWidth(180)
        self._aff_grille.currentIndexChanged.connect(self._on_aff_grille_changed)
        bl.addWidget(self._aff_grille)

        bl.addWidget(QLabel("Catégorie :"))
        self._aff_cat = QComboBox()
        self._aff_cat.setEditable(True)
        self._aff_cat.setMinimumWidth(95)
        self._aff_cat.currentTextChanged.connect(self._on_aff_cat_changed)
        bl.addWidget(self._aff_cat)

        bl.addWidget(QLabel("Échelon :"))
        self._aff_ech = QComboBox()
        self._aff_ech.setEditable(True)
        self._aff_ech.setMinimumWidth(80)
        bl.addWidget(self._aff_ech)

        bl.addWidget(QLabel("Date échelon :"))
        self._aff_date_ech = QDateEdit(QDate.currentDate())
        self._aff_date_ech.setCalendarPopup(True)
        self._aff_date_ech.setDisplayFormat("dd/MM/yyyy")
        self._aff_date_ech.setToolTip("Date d'entrée dans cet échelon (sert au calcul de l'ancienneté pour le passage à l'échelon suivant)")
        bl.addWidget(self._aff_date_ech)

        self._aff_apply_sal = QCheckBox("Appliquer salaire grille")
        self._aff_apply_sal.setChecked(True)
        bl.addWidget(self._aff_apply_sal)

        self._btn_aff_apply = self._btn("✅ Affecter", COLORS["primary"], self._on_apply_affectation)
        self._btn_aff_avancer = self._btn("⬆️ Avancer sélection (+1)", "#0F766E", self._on_avancer_echelon)
        self._btn_aff_avancer_elig = self._btn("⚡ Avancer tous les éligibles", COLORS["success"], self._on_avancer_tous_eligibles)
        for b in (self._btn_aff_apply, self._btn_aff_avancer, self._btn_aff_avancer_elig):
            b.setEnabled(not self.read_only)
            bl.addWidget(b)
        vl.addWidget(bar)

        self._tbl_aff = QTableWidget(0, 10)
        self._tbl_aff.setHorizontalHeaderLabels([
            "Salarié", "Grille", "Catégorie", "Échelon", "Date échelon",
            "Ancienneté échelon", "Prochain avancement", "Salaire Base", "Primes", "Brut Mensuel",
        ])
        self._tbl_aff.setAlternatingRowColors(True)
        self._tbl_aff.verticalHeader().setVisible(False)
        self._tbl_aff.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_aff.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_aff.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = self._tbl_aff.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((1, 130), (2, 75), (3, 72), (4, 88), (5, 118), (6, 138), (7, 92), (8, 82), (9, 98)):
            self._tbl_aff.setColumnWidth(c, w_col)
        vl.addWidget(self._tbl_aff, stretch=1)
        return w

    # -------------------------------------------------------------------------
    #  ONGLET 3 : AUGMENTATIONS SALARIALES & PRIMES (SIMULATION + APPLICATION)
    # -------------------------------------------------------------------------
    def _build_tab_augmentations(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        cfg = QGroupBox("Paramètres de l'augmentation (Salaires ou Primes)")
        fl = QHBoxLayout(cfg)
        fl.setSpacing(14)

        left_f = QFormLayout()
        left_f.setSpacing(6)
        self._aug_scope = QComboBox()
        self._aug_scope.addItem("Tous les salariés actifs", "ALL")
        self._aug_scope.addItem("Filtrer par catégorie…", "CATEGORIE")
        self._aug_scope.addItem("Filtrer par grille…", "GRILLE")
        self._aug_scope.addItem("Salarié individuel…", "INDIVIDUEL")
        self._aug_scope.currentIndexChanged.connect(self._on_aug_scope_changed)
        left_f.addRow("Périmètre :", self._aug_scope)

        self._aug_scope_val = QComboBox()
        self._aug_scope_val.currentIndexChanged.connect(self._refresh_aug_preview)
        left_f.addRow("Sélection :", self._aug_scope_val)

        self._aug_cible = QComboBox()
        for code, lbl in CIBLE_OPTIONS:
            self._aug_cible.addItem(lbl, code)
        self._aug_cible.currentIndexChanged.connect(self._refresh_aug_preview)
        left_f.addRow("Élément ciblé :", self._aug_cible)
        fl.addLayout(left_f, stretch=1)

        right_f = QFormLayout()
        right_f.setSpacing(6)
        mode_row = QHBoxLayout()
        self._aug_mode = QComboBox()
        for code, lbl in MODE_OPTIONS:
            self._aug_mode.addItem(lbl, code)
        self._aug_mode.currentIndexChanged.connect(self._on_aug_mode_changed)
        mode_row.addWidget(self._aug_mode, stretch=1)

        self._aug_val = QDoubleSpinBox()
        self._aug_val.setRange(-100.0, 999999.0)
        self._aug_val.setDecimals(2)
        self._aug_val.setValue(5.0)
        self._aug_val.setSuffix(" %")
        self._aug_val.setMinimumWidth(120)
        self._aug_val.valueChanged.connect(self._refresh_aug_preview)
        mode_row.addWidget(self._aug_val)
        right_f.addRow("Calcul :", mode_row)

        self._aug_date = QDateEdit(QDate.currentDate())
        self._aug_date.setCalendarPopup(True)
        self._aug_date.setDisplayFormat("dd/MM/yyyy")
        right_f.addRow("Date d'effet :", self._aug_date)

        self._aug_motif = QLineEdit()
        self._aug_motif.setPlaceholderText("Ex: Augmentation conventionnelle 2026, Revalorisation SMIG, Prime transport...")
        right_f.addRow("Motif :", self._aug_motif)
        fl.addLayout(right_f, stretch=1)

        vl.addWidget(cfg)

        # Prévisualisation en temps réel
        self._tbl_aug_prev = QTableWidget(0, 8)
        self._tbl_aug_prev.setHorizontalHeaderLabels([
            "Inclure", "Salarié", "Cat. / Éch.", "Ancien (Cible)", "Nouveau (Cible)",
            "Ancien Brut", "Nouveau Brut", "Écart Mensuel",
        ])
        self._tbl_aug_prev.setAlternatingRowColors(True)
        self._tbl_aug_prev.verticalHeader().setVisible(False)
        self._tbl_aug_prev.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self._tbl_aug_prev.horizontalHeader()
        self._tbl_aug_prev.setColumnWidth(0, 62)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((2, 115), (3, 110), (4, 110), (5, 110), (6, 110), (7, 115)):
            self._tbl_aug_prev.setColumnWidth(c, w_col)
        self._tbl_aug_prev.itemChanged.connect(self._update_aug_summary)
        vl.addWidget(self._tbl_aug_prev, stretch=1)

        # Résumé + Bouton Appliquer
        bot = QHBoxLayout()
        self._lbl_aug_summary = QLabel("0 salarié(s) sélectionné(s)")
        self._lbl_aug_summary.setStyleSheet(f"font-weight:700; color:{COLORS['primary']}; font-size:10pt;")
        bot.addWidget(self._lbl_aug_summary)
        bot.addStretch()
        self._btn_aug_apply = self._btn("✅ Appliquer l'augmentation et enregistrer l'historique", COLORS["success"], self._on_apply_augmentation)
        self._btn_aug_apply.setEnabled(not self.read_only)
        bot.addWidget(self._btn_aug_apply)
        vl.addLayout(bot)
        return w

    # -------------------------------------------------------------------------
    #  ONGLET 4 : HISTORIQUE DES AUGMENTATIONS
    # -------------------------------------------------------------------------
    def _build_tab_historique(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Salarié :"))
        self._hist_sal = QComboBox()
        self._hist_sal.setMinimumWidth(200)
        self._hist_sal.currentIndexChanged.connect(self._load_historique_table)
        bar.addWidget(self._hist_sal)

        bar.addWidget(QLabel("Type :"))
        self._hist_type = QComboBox()
        self._hist_type.addItem("Tous les types", "")
        for k, lbl in TYPE_AUG_LABELS.items():
            self._hist_type.addItem(lbl, k)
        self._hist_type.currentIndexChanged.connect(self._load_historique_table)
        bar.addWidget(self._hist_type)

        bar.addWidget(QLabel("Année :"))
        self._hist_annee = QSpinBox()
        self._hist_annee.setRange(0, 2100)
        self._hist_annee.setSpecialValueText("Toutes")
        self._hist_annee.setValue(0)
        self._hist_annee.valueChanged.connect(self._load_historique_table)
        bar.addWidget(self._hist_annee)

        bar.addStretch()
        bar.addWidget(self._btn("🖨️ Imprimer / PDF", "#334155", self._on_print_historique))
        vl.addLayout(bar)

        self._tbl_hist = QTableWidget(0, 9)
        self._tbl_hist.setHorizontalHeaderLabels([
            "Date d'effet", "Salarié", "Type", "Cat. / Éch.",
            "Ancien Brut", "Nouveau Brut", "Écart (DT)", "Taux", "Motif",
        ])
        self._tbl_hist.setAlternatingRowColors(True)
        self._tbl_hist.verticalHeader().setVisible(False)
        self._tbl_hist.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_hist.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self._tbl_hist.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((0, 90), (2, 130), (3, 110), (4, 95), (5, 95), (6, 95), (7, 75)):
            self._tbl_hist.setColumnWidth(c, w_col)
        vl.addWidget(self._tbl_hist, stretch=1)

        self._lbl_hist_summary = QLabel("")
        self._lbl_hist_summary.setStyleSheet(f"font-weight:600; color:{COLORS['text_secondary']};")
        vl.addWidget(self._lbl_hist_summary)
        return w

    @staticmethod
    def _money_spin(min_w: int = 105) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0.0, 999999.0)
        s.setDecimals(3)
        s.setMinimumWidth(min_w)
        return s

    # =========================================================================
    #  CHARGEMENT & SYNCHRONISATION DES DONNÉES
    # =========================================================================

    def _query_salaries(self, session: Any, include_anciens: bool = False) -> List[Any]:
        q = session.query(Tiers).filter(tiers_role_filter(TypeTiers.SALARIE))
        if self.societe_id:
            q = q.filter(
                (Tiers.salarie_societe_id == self.societe_id)
                | ((Tiers.salarie_societe_id.is_(None)) & (Tiers.societe_id == self.societe_id))
            )
        if not include_anciens:
            q = q.filter((Tiers.salarie_actif.is_(True)) | (Tiers.salarie_actif.is_(None)))
        return q.order_by(Tiers.nom.asc()).all()

    def _reload_all(self) -> None:
        self._load_grilles_combo()
        self._load_baremes_primes_table()
        self._load_affectation_table()
        self._on_aug_scope_changed()
        self._load_hist_sal_combo()
        self._load_historique_table()

    def _selected_conv_name(self) -> Optional[str]:
        if not hasattr(self, "_combo_conv"):
            return None
        val = self._combo_conv.currentData()
        return str(val).strip() if val else None

    def _conv_grilles(self, conv_name: Optional[str]) -> List[Tuple[int, str, str, str, str]]:
        cache: List[Tuple[int, str, str, str, str]] = getattr(self, "_all_grilles_cache", [])
        if not conv_name:
            return []
        c_low = conv_name.strip().lower()
        return [t for t in cache if (t[3] or t[1]).strip().lower() == c_low]

    def _load_grilles_combo(self, select_id: Optional[int] = None, select_conv: Optional[str] = None) -> None:
        cur_conv = select_conv or self._selected_conv_name() or self._societe_convention
        cur_id = select_id if select_id is not None else (self._combo_grille.currentData() or self._societe_grille_id)
        _mode_ord = {"MENSUEL": 0, "JOURNALIER": 1, "HORAIRE": 2}
        _mode_lbl = {"MENSUEL": "Mensuel", "JOURNALIER": "Journalier", "HORAIRE": "Horaire"}
        with self._db_session() as s:
            grilles = s.query(GrilleSalaire).order_by(GrilleSalaire.nom.asc()).all()
            g_list: List[Tuple[int, str, str, str, str]] = [
                (
                    int(g.id),  # type: ignore[arg-type]
                    str(g.nom or ""),
                    str(g.regime_horaire or "48h"),
                    str(g.convention or "").strip(),
                    str(getattr(g, "mode_remuneration", None) or "MENSUEL").upper(),
                )
                for g in grilles
            ]
        g_list.sort(key=lambda t: ((t[3] or t[1]).lower(), _mode_ord.get(t[4], 9), t[1].lower()))
        self._all_grilles_cache = g_list

        # Si select_id est fourni sans select_conv, retrouver sa convention
        if select_id is not None and not select_conv:
            for gid, gnom, _reg, conv, _m_rem in g_list:
                if gid == select_id:
                    cur_conv = (conv or gnom).strip()
                    break

        # Regrouper par convention collective effective (convention ou nom de grille hérité)
        conv_groups: Dict[str, List[Tuple[int, str, str, str, str]]] = {}
        conv_display: Dict[str, str] = {}
        for item in g_list:
            eff_c = (item[3] or item[1]).strip()
            ck = eff_c.lower()
            conv_groups.setdefault(ck, []).append(item)
            if ck not in conv_display:
                conv_display[ck] = eff_c

        soc_conv_low = (self._societe_convention or "").strip().lower()

        if hasattr(self, "_combo_conv"):
            self._combo_conv.blockSignals(True)
            self._combo_conv.clear()
            for ck in sorted(conv_groups.keys()):
                c_disp = conv_display[ck]
                grp = conv_groups[ck]
                modes_s = " · ".join(_mode_lbl.get(x[4], "Mensuel") for x in grp)
                is_soc = bool(
                    (soc_conv_low and ck == soc_conv_low)
                    or (self._societe_grille_id and any(x[0] == self._societe_grille_id for x in grp))
                )
                star = " ⭐ (Dossier)" if is_soc else ""
                self._combo_conv.addItem(f"📜 {c_disp}  ({modes_s}){star}", c_disp)
            if cur_conv:
                for i in range(self._combo_conv.count()):
                    if str(self._combo_conv.itemData(i) or "").strip().lower() == cur_conv.strip().lower():
                        self._combo_conv.setCurrentIndex(i)
                        break
            self._combo_conv.blockSignals(False)

        _unit_short = {"MENSUEL": "DT/mois", "JOURNALIER": "DT/j", "HORAIRE": "DT/h"}
        self._aff_grille.blockSignals(True)
        self._aff_grille.clear()
        self._aff_grille.addItem("— Auto (Convention du dossier) —", None)
        for gid, gnom, _reg, conv, m_rem in g_list:
            u_lbl = _unit_short.get(m_rem, "DT/mois")
            prefix = f"[{conv}] " if (conv and conv.lower() not in gnom.lower()) else ""
            self._aff_grille.addItem(f"{prefix}{gnom} ({u_lbl})", gid)
        if self._societe_grille_id is not None:
            idx_a = self._aff_grille.findData(self._societe_grille_id)
            if idx_a >= 0:
                self._aff_grille.setCurrentIndex(idx_a)
        self._aff_grille.blockSignals(False)

        self._on_conv_selected(select_id=cur_id)
        self._on_aff_grille_changed()

    @Slot()
    def _on_conv_selected(self, select_id: Optional[int] = None) -> None:
        conv_name = self._selected_conv_name()
        grp = self._conv_grilles(conv_name)
        cur_gid = select_id if select_id is not None else self._combo_grille.currentData()

        _mode_ico = {"MENSUEL": "📅 Mensuel", "JOURNALIER": "📆 Journalier", "HORAIRE": "⏱️ Horaire"}
        _unit_short = {"MENSUEL": "DT/mois", "JOURNALIER": "DT/j", "HORAIRE": "DT/h"}

        self._combo_grille.blockSignals(True)
        self._combo_grille.clear()
        for gid, gnom, reg, _conv, m_rem in grp:
            m_lbl = _mode_ico.get(m_rem, "📅 Mensuel")
            u_lbl = _unit_short.get(m_rem, "DT/mois")
            self._combo_grille.addItem(f"{m_lbl} — {gnom} ({reg} · {u_lbl})", gid)
        if cur_gid is not None:
            idx = self._combo_grille.findData(cur_gid)
            if idx >= 0:
                self._combo_grille.setCurrentIndex(idx)
        self._combo_grille.blockSignals(False)

        # Résumé convention (nb grilles + nb versions primes)
        if hasattr(self, "_lbl_conv_summary"):
            if not conv_name:
                self._lbl_conv_summary.setText("Aucune convention collective — cliquez sur « ➕ Nouvelle convention… » pour commencer.")
            else:
                modes_txt = "  ·  ".join(_mode_ico.get(x[4], "📅 Mensuel") for x in grp) if grp else "Aucune grille"
                manquants = [m for m in ("MENSUEL", "JOURNALIER", "HORAIRE") if not any(x[4] == m for x in grp)]
                hint_add = f"  (disponible à ajouter : {', '.join(manquants).lower()})" if manquants else "  (complet : 3/3 grilles)"
                self._lbl_conv_summary.setText(f"Grilles dans « {conv_name} » : {modes_txt}{hint_add}")
        if hasattr(self, "_lbl_bp_conv_active"):
            if conv_name:
                self._lbl_bp_conv_active.setText(f"<b>Convention active :</b> 📜 {conv_name}")
            else:
                self._lbl_bp_conv_active.setText("<b>Convention active :</b> 🌐 Barème général (hors convention)")

        self._on_grille_selected()
        self._load_baremes_primes_table()
        self._on_bp_calc_preview()

    @Slot()
    def _on_grille_selected(self, select_ver_id: Optional[int] = None) -> None:
        gid = self._combo_grille.currentData()
        self._combo_grille_ver.blockSignals(True)
        self._combo_grille_ver.clear()
        if not gid:
            self._combo_grille_ver.blockSignals(False)
            self._tbl_grille.setRowCount(0)
            self._lbl_grille_info.setText("Aucune grille sélectionnée — cliquez sur « Nouvelle grille » ou « Modèle standard ».")
            return
        with self._db_session() as s:
            g_obj = s.query(GrilleSalaire).filter_by(id=int(gid)).first()
            dur_def = int(getattr(g_obj, "duree_avancement_mois", 24) or 24) if g_obj else 24
            ensure_initial_grille_version(s, int(gid))
            vers = (
                s.query(GrilleSalaireVersion)
                .filter_by(grille_id=int(gid))
                .order_by(GrilleSalaireVersion.date_effet.desc(), GrilleSalaireVersion.id.desc())
                .all()
            )
            ver_items = []
            for v in vers:
                dt_s = v.date_effet.strftime("%d/%m/%Y") if v.date_effet else "—"
                if v.mode_creation == "POURCENTAGE":
                    m_txt = f"+{float(v.taux_pourcentage or 0.0):.2f} %"
                elif v.mode_creation == "MONTANT_FIXE":
                    m_txt = f"+{float(v.montant_ecart or 0.0):.3f} DT"
                elif v.mode_creation == "MANUEL":
                    m_txt = "Saisie manuelle"
                else:
                    m_txt = "Grille initiale"
                motif_s = f" — {v.motif}" if v.motif else ""
                ver_items.append((int(v.id), f"{dt_s}  ({m_txt}){motif_s}"))  # type: ignore[arg-type]

        if hasattr(self, "_g_duree_def"):
            self._g_duree_def.blockSignals(True)
            self._g_duree_def.setValue(dur_def)
            self._g_duree_def.blockSignals(False)

        for vid, lbl in ver_items:
            self._combo_grille_ver.addItem(lbl, vid)
        if select_ver_id is not None:
            idx = self._combo_grille_ver.findData(select_ver_id)
            if idx >= 0:
                self._combo_grille_ver.setCurrentIndex(idx)
        self._combo_grille_ver.blockSignals(False)
        self._on_grille_version_selected()

    @Slot()
    def _on_grille_version_selected(self) -> None:
        vid = self._combo_grille_ver.currentData()
        self._updating_grille_table = True
        try:
            self._tbl_grille.setRowCount(0)
            self._matrix_echelons = []
            if not vid:
                self._tbl_grille.setColumnCount(1)
                self._tbl_grille.setHorizontalHeaderLabels(["Catégorie \\ Échelon"])
                self._lbl_grille_info.setText("Aucune version datée.")
                return
            with self._db_session() as s:
                ver = s.query(GrilleSalaireVersion).filter_by(id=int(vid)).first()
                if not ver:
                    return
                try:
                    vals = json.loads(ver.valeurs_json or "[]")
                except Exception:
                    vals = []

            cats = sorted({str(x.get("categorie", "")).strip() for x in vals if str(x.get("categorie", "")).strip()}, key=_natural_sort_key)
            echs = sorted({str(x.get("echelon", "")).strip() for x in vals if str(x.get("echelon", "")).strip()}, key=_natural_sort_key)
            if not echs:
                echs = ["Éch. 1", "Éch. 2", "Éch. 3", "Éch. 4", "Éch. 5"]
            self._matrix_echelons = echs

            val_map: Dict[Tuple[str, str], float] = {}
            dur_by_ech: Dict[str, Optional[int]] = {}
            for x in vals:
                c_k = str(x.get("categorie", "") or "").strip()
                e_k = str(x.get("echelon", "") or "").strip()
                if c_k and e_k:
                    val_map[(c_k, e_k)] = float(x.get("salaire_base", 0.0) or 0.0)
                    dv = x.get("duree_mois_echelon")
                    if dv not in (None, "", 0, "0") and e_k not in dur_by_ech:
                        dur_by_ech[e_k] = int(dv)

            self._tbl_grille.setColumnCount(1 + len(echs))
            self._tbl_grille.setHorizontalHeaderLabels(["Catégorie \\ Échelon"] + echs)
            self._tbl_grille.setColumnWidth(0, 145)
            for ci in range(1, 1 + len(echs)):
                self._tbl_grille.setColumnWidth(ci, 108)

            R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            C = Qt.AlignmentFlag.AlignCenter
            L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

            # Ligne 0 : Durée requise (mois) par échelon
            self._tbl_grille.insertRow(0)
            it_dur_lbl = QTableWidgetItem("⏱️ Durée (mois)")
            it_dur_lbl.setFlags(it_dur_lbl.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_dur_lbl.setTextAlignment(L)
            it_dur_lbl.setBackground(QBrush(QColor("#EFF6FF")))
            it_dur_lbl.setForeground(QBrush(QColor("#1E3A8A")))
            f_d = it_dur_lbl.font()
            f_d.setBold(True)
            it_dur_lbl.setFont(f_d)
            self._tbl_grille.setItem(0, 0, it_dur_lbl)
            for ci, e_name in enumerate(echs, start=1):
                dv = dur_by_ech.get(e_name)
                it_dv = QTableWidgetItem(str(dv) if dv else "")
                it_dv.setTextAlignment(C)
                it_dv.setBackground(QBrush(QColor("#EFF6FF")))
                it_dv.setForeground(QBrush(QColor("#1E3A8A")))
                it_dv.setToolTip("Ancienneté requise (mois) dans cet échelon — vide = durée par défaut de la grille")
                self._tbl_grille.setItem(0, ci, it_dv)

            # Lignes 1..N : Catégories × Échelons
            for c_name in cats:
                r = self._tbl_grille.rowCount()
                self._tbl_grille.insertRow(r)
                it_cat = QTableWidgetItem(c_name)
                it_cat.setTextAlignment(L)
                it_cat.setBackground(QBrush(QColor(COLORS['surface_alt'])))
                it_cat.setForeground(QBrush(QColor(COLORS['text_primary'])))
                f_c = it_cat.font()
                f_c.setBold(True)
                it_cat.setFont(f_c)
                self._tbl_grille.setItem(r, 0, it_cat)
                for ci, e_name in enumerate(echs, start=1):
                    v = val_map.get((c_name, e_name), 0.0)
                    it_v = QTableWidgetItem(f"{v:.3f}")
                    it_v.setTextAlignment(R)
                    self._tbl_grille.setItem(r, ci, it_v)

            self._lbl_grille_info.setText(
                f"{len(cats)} catégorie(s) × {len(echs)} échelon(s)  ·  "
                f"{self._combo_grille_ver.count()} version(s) datée(s)"
            )
        finally:
            self._updating_grille_table = False

    @Slot(int)
    def _on_grille_duree_def_changed(self, val: int) -> None:
        gid = self._combo_grille.currentData()
        if not gid:
            return
        with self._db_session() as s:
            g_obj = s.query(GrilleSalaire).filter_by(id=int(gid)).first()
            if g_obj:
                setattr(g_obj, "duree_avancement_mois", val)
        self._load_affectation_table()

    def _collect_grille_table_values(self) -> List[Dict[str, Any]]:
        vals: List[Dict[str, Any]] = []
        if self._tbl_grille.rowCount() < 2 or not self._matrix_echelons:
            return vals
        # Lire les durées par échelon sur la ligne 0
        dur_by_col: Dict[int, Optional[int]] = {}
        for ci in range(1, 1 + len(self._matrix_echelons)):
            it_d = self._tbl_grille.item(0, ci)
            raw_d = (it_d.text() if it_d else "").strip()
            try:
                dur_by_col[ci] = int(raw_d) if raw_d and int(raw_d) > 0 else None
            except ValueError:
                dur_by_col[ci] = None
        for r in range(1, self._tbl_grille.rowCount()):
            it_c = self._tbl_grille.item(r, 0)
            cat = (it_c.text() if it_c else "").strip()
            if not cat:
                continue
            for ci, ech in enumerate(self._matrix_echelons, start=1):
                it_v = self._tbl_grille.item(r, ci)
                try:
                    sal_b = round(max(0.0, float((it_v.text() if it_v else "0").replace(" ", "").replace(",", "."))), 3)
                except ValueError:
                    sal_b = 0.0
                vals.append({
                    "categorie": cat,
                    "echelon": ech,
                    "salaire_base": sal_b,
                    "duree_mois_echelon": dur_by_col.get(ci),
                })
        return vals

    # -------------------------------------------------------------------------
    #  ACTIONS ONGLET 1 : CONVENTIONS COLLECTIVES & GRILLES
    # -------------------------------------------------------------------------
    @Slot()
    def _on_new_convention(self) -> None:
        """Crée une nouvelle Convention Collective avec 1, 2 ou 3 grilles (Mensuel / Journalier / Horaire)."""
        dlg = QDialog(self)
        dlg.setWindowTitle("📜 Nouvelle Convention Collective (1 à 3 grilles)")
        dlg.setMinimumWidth(480)
        fl = QFormLayout(dlg)
        fl.setSpacing(8)

        ed_conv = QLineEdit()
        ed_conv.setPlaceholderText("Ex : Bois & Ameublement, Bâtiment, Commerce, Restauration…")

        dt_eff = QDateEdit(QDate.currentDate())
        dt_eff.setCalendarPopup(True)
        dt_eff.setDisplayFormat("dd/MM/yyyy")

        cb_reg = QComboBox()
        cb_reg.addItems(["48h", "40h"])

        # Choix des 1, 2 ou 3 grilles à créer dans cette convention
        modes_box = QWidget()
        m_lay = QVBoxLayout(modes_box)
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(4)
        chk_m = QCheckBox("📅 Grille Mensuelle (DT / mois)")
        chk_m.setChecked(True)
        chk_j = QCheckBox("📆 Grille Journalière (DT / jour)")
        chk_h = QCheckBox("⏱️ Grille Horaire (DT / heure)")
        m_lay.addWidget(chk_m)
        m_lay.addWidget(chk_j)
        m_lay.addWidget(chk_h)

        sp_cats = QSpinBox()
        sp_cats.setRange(1, 30)
        sp_cats.setValue(8)
        sp_cats.setSuffix(" catégorie(s)")

        sp_echs = QSpinBox()
        sp_echs.setRange(1, 20)
        sp_echs.setValue(10)
        sp_echs.setSuffix(" échelon(s)")

        sp_dur = QSpinBox()
        sp_dur.setRange(1, 120)
        sp_dur.setValue(24)
        sp_dur.setSuffix(" mois")

        cb_fill = QComboBox()
        cb_fill.addItem("✏️ Matrices vierges (0.000 DT — saisie manuelle)", "VIDE")
        cb_fill.addItem("⚡ Pré-remplissage progressif (à partir du SMIG)", "PROGRESSIF")

        chk_link_soc = QCheckBox(f"Associer cette convention au dossier actif ({self._societe_nom})")
        chk_link_soc.setChecked(bool(self.societe_id))
        chk_link_soc.setVisible(bool(self.societe_id))

        fl.addRow("Nom de la convention :", ed_conv)
        fl.addRow("Grilles à créer (1 à 3) :", modes_box)
        fl.addRow("Date d'effet initiale :", dt_eff)
        fl.addRow("Régime horaire :", cb_reg)
        fl.addRow("Catégories (lignes) :", sp_cats)
        fl.addRow("Échelons (colonnes) :", sp_echs)
        fl.addRow("Ancienneté par échelon :", sp_dur)
        fl.addRow("Initialisation des salaires :", cb_fill)
        if self.societe_id:
            fl.addRow("", chk_link_soc)

        bb = QHBoxLayout()
        btn_ok = self._btn("✅ Créer la convention & ses grilles", COLORS["success"], dlg.accept)
        btn_ko = QPushButton("Annuler")
        btn_ko.clicked.connect(dlg.reject)
        bb.addWidget(btn_ok)
        bb.addWidget(btn_ko)
        fl.addRow(bb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        conv_nom = ed_conv.text().strip()
        if not conv_nom:
            styled_warning(self, "Nom requis", "Veuillez saisir le nom de la convention collective.")
            return
        modes_chosen: List[Tuple[str, str]] = []
        if chk_m.isChecked():
            modes_chosen.append(("MENSUEL", "Mensuel"))
        if chk_j.isChecked():
            modes_chosen.append(("JOURNALIER", "Journalier"))
        if chk_h.isChecked():
            modes_chosen.append(("HORAIRE", "Horaire"))
        if not modes_chosen:
            styled_warning(self, "Grille requise", "Veuillez cocher au moins une grille (Mensuelle, Journalière ou Horaire).")
            return

        qd = dt_eff.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        nb_c, nb_e, dur_def = sp_cats.value(), sp_echs.value(), sp_dur.value()
        reg_g = cb_reg.currentText()
        fill_mode = str(cb_fill.currentData() or "VIDE")

        first_gid: Optional[int] = None
        with self._db_session() as s:
            exists = any(
                (str(g0.convention or g0.nom or "").strip().lower() == conv_nom.lower())
                for g0 in s.query(GrilleSalaire).all()
            )
            if exists:
                styled_warning(
                    self, "Convention déjà existante",
                    f"La convention « {conv_nom} » existe déjà.\nSélectionnez-la dans la liste pour y ajouter des grilles ou des primes.",
                )
                return
            for m_code, m_lbl in modes_chosen:
                g_nom = f"{conv_nom} — {m_lbl}" if len(modes_chosen) > 1 else conv_nom
                g = GrilleSalaire(
                    societe_id=None,
                    nom=g_nom,
                    convention=conv_nom,
                    regime_horaire=reg_g,
                    mode_remuneration=m_code,
                    duree_avancement_mois=dur_def,
                    date_effet=d_eff,
                )
                s.add(g)
                s.flush()
                gid = int(g.id)  # type: ignore[arg-type]
                if first_gid is None:
                    first_gid = gid
                for c_idx in range(1, nb_c + 1):
                    base_cat = 530.0 + (c_idx - 1) * 110.0
                    for e_idx in range(1, nb_e + 1):
                        sal_m = round(base_cat + (e_idx - 1) * (20.0 + c_idx * 4.0), 3) if fill_mode == "PROGRESSIF" else 0.0
                        sal_b = convertir_salaire_grille_pour_salarie(sal_m, "MENSUEL", m_code, reg_g) if sal_m > 0.0 else 0.0
                        s.add(GrilleSalaireLigne(
                            grille_id=gid,
                            categorie=f"Cat. {c_idx}",
                            echelon=f"Éch. {e_idx}",
                            salaire_base=sal_b,
                        ))
                s.flush()
                ensure_initial_grille_version(s, gid)
            if self.societe_id and chk_link_soc.isChecked() and first_gid is not None:
                soc = s.query(Societe).filter_by(id=self.societe_id).first()
                if soc is not None:
                    setattr(soc, "convention_collective", conv_nom)
                    setattr(soc, "grille_salaire_id", first_gid)
                    self._societe_convention = conv_nom
                    self._societe_grille_id = first_gid

        self._load_grilles_combo(select_id=first_gid, select_conv=conv_nom)
        styled_info(
            self, "Convention collective créée ✅",
            f"Convention « {conv_nom} » créée avec {len(modes_chosen)} grille(s) "
            f"({', '.join(lbl for _, lbl in modes_chosen)}).\n\n"
            "Vous pouvez maintenant compléter les salaires dans l'onglet Grilles et les primes/indemnités dans l'onglet Primes & Indemnités.",
        )

    @Slot()
    def _on_rename_convention(self) -> None:
        old_conv = self._selected_conv_name()
        if not old_conv:
            return
        new_conv, ok = QInputDialog.getText(
            self, "Renommer la convention collective",
            "Nouveau nom de la convention collective :", text=old_conv,
        )
        if not ok or not new_conv.strip() or new_conv.strip() == old_conv:
            return
        new_conv = new_conv.strip()
        old_low = old_conv.lower()
        with self._db_session() as s:
            for g in s.query(GrilleSalaire).all():
                if (str(g.convention or g.nom or "").strip().lower()) == old_low:
                    g.convention = new_conv
                    if (g.nom or "").strip().lower() == old_low:
                        g.nom = new_conv
            for bp in s.query(BaremePrimes).all():
                if str(bp.convention or "").strip().lower() == old_low:
                    bp.convention = new_conv
            for soc in s.query(Societe).all():
                if str(getattr(soc, "convention_collective", None) or "").strip().lower() == old_low:
                    setattr(soc, "convention_collective", new_conv)
        if self._societe_convention and self._societe_convention.lower() == old_low:
            self._societe_convention = new_conv
        self._load_grilles_combo(select_conv=new_conv)

    @Slot()
    def _on_delete_convention(self) -> None:
        conv_name = self._selected_conv_name()
        if not conv_name:
            return
        grp = self._conv_grilles(conv_name)
        gids = [x[0] for x in grp]
        if QMessageBox.question(
            self, "Supprimer la convention collective",
            f"Supprimer définitivement la convention « {conv_name} »,\n"
            f"ses {len(gids)} grille(s) de salaires et ses barèmes de primes associés ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        c_low = conv_name.lower()
        with self._db_session() as s:
            if gids:
                s.query(Tiers).filter(Tiers.grille_salaire_id.in_(gids)).update({Tiers.grille_salaire_id: None}, synchronize_session=False)
                for bp in s.query(BaremePrimes).all():
                    if (bp.grille_salaire_id in gids) or (str(bp.convention or "").strip().lower() == c_low):
                        s.delete(bp)
                for g in s.query(GrilleSalaire).filter(GrilleSalaire.id.in_(gids)).all():
                    s.delete(g)
            for soc in s.query(Societe).all():
                if str(getattr(soc, "convention_collective", None) or "").strip().lower() == c_low:
                    setattr(soc, "convention_collective", None)
                if getattr(soc, "grille_salaire_id", None) in gids:
                    setattr(soc, "grille_salaire_id", None)
        if self._societe_convention and self._societe_convention.lower() == c_low:
            self._societe_convention = None
            self._societe_grille_id = None
        self._load_grilles_combo()
        self._load_affectation_table()

    @Slot()
    def _on_new_grille(self) -> None:
        """Ajoute une grille (Mensuelle, Journalière ou Horaire) dans la convention collective active."""
        conv_active = self._selected_conv_name()
        if not conv_active:
            self._on_new_convention()
            return
        grp = self._conv_grilles(conv_active)
        existing_modes = {x[4] for x in grp}
        available_modes = [
            (m_code, m_lbl)
            for m_code, m_lbl in (
                ("MENSUEL", "📅 Mensuel (DT / mois)"),
                ("JOURNALIER", "📆 Journalier (DT / jour)"),
                ("HORAIRE", "⏱️ Horaire (DT / heure)"),
            )
            if m_code not in existing_modes
        ]
        if not available_modes:
            styled_info(
                self, "Convention complète (3/3 grilles)",
                f"La convention « {conv_active} » dispose déjà des 3 grilles possibles "
                "(Mensuelle, Journalière et Horaire).\n\n"
                "Pour créer une autre convention, cliquez sur « ➕ Nouvelle convention… ».",
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"➕ Ajouter une grille à « {conv_active} »")
        dlg.setMinimumWidth(450)
        fl = QFormLayout(dlg)
        fl.setSpacing(8)

        lbl_conv = QLabel(f"<b>📜 {conv_active}</b>")
        lbl_conv.setStyleSheet(f"color:{COLORS['primary']};")

        cb_mode_g = QComboBox()
        for m_code, m_lbl in available_modes:
            cb_mode_g.addItem(m_lbl, m_code)

        _short_m = {"MENSUEL": "Mensuel", "JOURNALIER": "Journalier", "HORAIRE": "Horaire"}
        ed_nom = QLineEdit(f"{conv_active} — {_short_m.get(available_modes[0][0], 'Grille')}")
        cb_mode_g.currentIndexChanged.connect(
            lambda _i: ed_nom.setText(f"{conv_active} — {_short_m.get(str(cb_mode_g.currentData() or 'MENSUEL'), 'Grille')}")
        )

        dt_eff = QDateEdit(QDate.currentDate())
        dt_eff.setCalendarPopup(True)
        dt_eff.setDisplayFormat("dd/MM/yyyy")

        cb_reg = QComboBox()
        cb_reg.addItems(["48h", "40h"])
        if grp and grp[0][2] in ("48h", "40h"):
            cb_reg.setCurrentText(grp[0][2])

        sp_cats = QSpinBox()
        sp_cats.setRange(1, 30)
        sp_cats.setValue(max(1, self._tbl_grille.rowCount() - 1) if self._tbl_grille.rowCount() > 1 else 8)
        sp_cats.setSuffix(" catégorie(s)")

        sp_echs = QSpinBox()
        sp_echs.setRange(1, 20)
        sp_echs.setValue(len(self._matrix_echelons) if self._matrix_echelons else 10)
        sp_echs.setSuffix(" échelon(s)")

        sp_dur = QSpinBox()
        sp_dur.setRange(1, 120)
        sp_dur.setValue(24)
        sp_dur.setSuffix(" mois")

        cb_fill = QComboBox()
        cb_fill.addItem("✏️ Matrice vierge (0.000 DT — saisie manuelle)", "VIDE")
        cb_fill.addItem("⚡ Pré-remplissage progressif (à partir du SMIG)", "PROGRESSIF")

        fl.addRow("Convention collective :", lbl_conv)
        fl.addRow("Type / Unité de la grille :", cb_mode_g)
        fl.addRow("Nom de la grille :", ed_nom)
        fl.addRow("Date d'effet initiale :", dt_eff)
        fl.addRow("Régime horaire :", cb_reg)
        fl.addRow("Catégories (lignes) :", sp_cats)
        fl.addRow("Échelons (colonnes) :", sp_echs)
        fl.addRow("Ancienneté par échelon :", sp_dur)
        fl.addRow("Initialisation des salaires :", cb_fill)

        bb = QHBoxLayout()
        btn_ok = self._btn("✅ Ajouter cette grille", COLORS["success"], dlg.accept)
        btn_ko = QPushButton("Annuler")
        btn_ko.clicked.connect(dlg.reject)
        bb.addWidget(btn_ok)
        bb.addWidget(btn_ko)
        fl.addRow(bb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        nom = ed_nom.text().strip()
        if not nom:
            styled_warning(self, "Nom requis", "Veuillez saisir un nom pour la grille.")
            return

        qd = dt_eff.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        nb_c, nb_e, dur_def = sp_cats.value(), sp_echs.value(), sp_dur.value()
        fill_mode = str(cb_fill.currentData() or "VIDE")
        mode_g = str(cb_mode_g.currentData() or "MENSUEL")
        reg_g = cb_reg.currentText()

        with self._db_session() as s:
            # S'assurer que les grilles existantes de cette convention portent bien le champ `convention`
            for g0 in s.query(GrilleSalaire).all():
                if not (g0.convention or "").strip() and (g0.nom or "").strip().lower() == conv_active.lower():
                    g0.convention = conv_active
            g = GrilleSalaire(
                societe_id=None,
                nom=nom,
                convention=conv_active,
                regime_horaire=reg_g,
                mode_remuneration=mode_g,
                duree_avancement_mois=dur_def,
                date_effet=d_eff,
            )
            s.add(g)
            s.flush()
            gid = int(g.id)  # type: ignore[arg-type]
            for c_idx in range(1, nb_c + 1):
                base_cat = 530.0 + (c_idx - 1) * 110.0
                for e_idx in range(1, nb_e + 1):
                    sal_m = round(base_cat + (e_idx - 1) * (20.0 + c_idx * 4.0), 3) if fill_mode == "PROGRESSIF" else 0.0
                    sal_b = convertir_salaire_grille_pour_salarie(sal_m, "MENSUEL", mode_g, reg_g) if sal_m > 0.0 else 0.0
                    s.add(GrilleSalaireLigne(
                        grille_id=gid,
                        categorie=f"Cat. {c_idx}",
                        echelon=f"Éch. {e_idx}",
                        salaire_base=sal_b,
                    ))
            s.flush()
            ensure_initial_grille_version(s, gid)
        self._load_grilles_combo(select_id=gid, select_conv=conv_active)
        styled_info(
            self, "Grille ajoutée ✅",
            f"Grille « {nom} » ajoutée à la convention « {conv_active} » ({nb_c} catégorie(s) × {nb_e} échelon(s)).",
        )

    @Slot()
    def _on_generate_matrix_for_current(self) -> None:
        """Génère ou redimensionne la matrice (Nb Catégories × Nb Échelons) de la version active."""
        vid = self._combo_grille_ver.currentData()
        if not vid:
            self._on_new_grille()
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("⚡ Générer / Redimensionner la matrice (Catégories × Échelons)")
        dlg.setMinimumWidth(410)
        fl = QFormLayout(dlg)
        fl.setSpacing(8)

        cur_cats = max(1, self._tbl_grille.rowCount() - 1) if self._tbl_grille.rowCount() > 1 else 10
        cur_echs = len(self._matrix_echelons) if self._matrix_echelons else 10

        sp_cats = QSpinBox()
        sp_cats.setRange(1, 30)
        sp_cats.setValue(cur_cats)
        sp_cats.setSuffix(" catégorie(s)")

        sp_echs = QSpinBox()
        sp_echs.setRange(1, 20)
        sp_echs.setValue(cur_echs)
        sp_echs.setSuffix(" échelon(s)")

        chk_keep = QCheckBox("Conserver les salaires déjà saisis dans les cases existantes")
        chk_keep.setChecked(True)

        fl.addRow("Nombre de catégories (lignes) :", sp_cats)
        fl.addRow("Nombre d'échelons (colonnes) :", sp_echs)
        fl.addRow(chk_keep)

        bb = QHBoxLayout()
        btn_ok = self._btn("✅ Générer la matrice", COLORS["success"], dlg.accept)
        btn_ko = QPushButton("Annuler")
        btn_ko.clicked.connect(dlg.reject)
        bb.addWidget(btn_ok)
        bb.addWidget(btn_ko)
        fl.addRow(bb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        nb_c = sp_cats.value()
        nb_e = sp_echs.value()
        keep = chk_keep.isChecked()
        old_vals = self._collect_grille_table_values() if keep else []
        old_map = {
            (v["categorie"].lower(), v["echelon"].lower()): (v["salaire_base"], v.get("duree_mois_echelon"))
            for v in old_vals
        }
        new_vals: List[Dict[str, Any]] = []
        for c_idx in range(1, nb_c + 1):
            cat_n = f"Cat. {c_idx}"
            for e_idx in range(1, nb_e + 1):
                ech_n = f"Éch. {e_idx}"
                sal_b, dur_m = old_map.get((cat_n.lower(), ech_n.lower()), (0.0, None))
                new_vals.append({
                    "categorie": cat_n,
                    "echelon": ech_n,
                    "salaire_base": sal_b,
                    "duree_mois_echelon": dur_m,
                })
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), new_vals)
        self._on_grille_version_selected()
        styled_info(
            self, "Matrice générée ✅",
            f"Matrice mise à jour : {nb_c} catégorie(s) × {nb_e} échelon(s) ({nb_c * nb_e} cases).",
        )

    @Slot()
    def _on_duplicate_grille(self) -> None:
        gid = self._combo_grille.currentData()
        if not gid:
            return
        nom, ok = QInputDialog.getText(
            self, "Dupliquer en nouvelle convention",
            "Nom de la nouvelle convention / grille copiée :",
            text=f"{self._selected_conv_name() or 'Grille'} — Copie",
        )
        if not ok or not nom.strip():
            return
        with self._db_session() as s:
            src = s.query(GrilleSalaire).filter_by(id=gid).first()
            if not src:
                return
            dst = GrilleSalaire(
                societe_id=None,
                nom=nom.strip(),
                convention=nom.strip(),
                regime_horaire=src.regime_horaire,
                mode_remuneration=getattr(src, "mode_remuneration", None) or "MENSUEL",
                duree_avancement_mois=getattr(src, "duree_avancement_mois", 24) or 24,
                date_effet=date.today(),
            )
            s.add(dst)
            s.flush()
            new_id = int(dst.id)  # type: ignore[arg-type]
            for lg in src.lignes:
                s.add(GrilleSalaireLigne(
                    grille_id=new_id,
                    categorie=lg.categorie,
                    echelon=lg.echelon,
                    salaire_base=lg.salaire_base,
                    prime_transport=lg.prime_transport,
                    prime_presence=lg.prime_presence,
                    prime_rendement=lg.prime_rendement,
                    prime_anciennete=lg.prime_anciennete,
                    autres_primes=lg.autres_primes,
                ))
        self._load_grilles_combo(select_id=new_id)

    @Slot()
    def _on_delete_grille(self) -> None:
        gid = self._combo_grille.currentData()
        if not gid:
            return
        if QMessageBox.question(
            self, "Supprimer la grille",
            "Supprimer définitivement cette grille de salaires et tous ses paliers ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        with self._db_session() as s:
            s.query(Tiers).filter(Tiers.grille_salaire_id == gid).update({Tiers.grille_salaire_id: None}, synchronize_session=False)
            g = s.query(GrilleSalaire).filter_by(id=gid).first()
            if g:
                s.delete(g)
        self._load_grilles_combo()
        self._load_affectation_table()

    @Slot()
    def _on_add_matrix_cat(self) -> None:
        vid = self._combo_grille_ver.currentData()
        if not vid:
            styled_warning(self, "Grille requise", "Veuillez d'abord créer ou sélectionner une grille.")
            return
        next_num = max(1, self._tbl_grille.rowCount())
        cat, ok = QInputDialog.getText(self, "Ajouter une catégorie", "Nom de la catégorie :", text=f"Cat. {next_num}")
        if not ok or not cat.strip():
            return
        cat = cat.strip()
        vals = self._collect_grille_table_values()
        echs = list(self._matrix_echelons) or ["Éch. 1", "Éch. 2", "Éch. 3", "Éch. 4", "Éch. 5"]
        existing_cats = {v["categorie"].lower() for v in vals}
        if cat.lower() in existing_cats:
            styled_warning(self, "Doublon", f"La catégorie « {cat} » existe déjà dans cette grille.")
            return
        for e in echs:
            vals.append({"categorie": cat, "echelon": e, "salaire_base": 0.0, "duree_mois_echelon": None})
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), vals)
        self._on_grille_version_selected()

    @Slot()
    def _on_add_matrix_ech(self) -> None:
        vid = self._combo_grille_ver.currentData()
        if not vid:
            styled_warning(self, "Grille requise", "Veuillez d'abord créer ou sélectionner une grille.")
            return
        next_num = len(self._matrix_echelons) + 1
        ech, ok = QInputDialog.getText(self, "Ajouter un échelon", "Nom de l'échelon :", text=f"Éch. {next_num}")
        if not ok or not ech.strip():
            return
        ech = ech.strip()
        if any(e.lower() == ech.lower() for e in self._matrix_echelons):
            styled_warning(self, "Doublon", f"L'échelon « {ech} » existe déjà dans cette grille.")
            return
        vals = self._collect_grille_table_values()
        cats = sorted({v["categorie"] for v in vals}, key=_natural_sort_key) or ["Cat. 1"]
        for c in cats:
            vals.append({"categorie": c, "echelon": ech, "salaire_base": 0.0, "duree_mois_echelon": None})
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), vals)
        self._on_grille_version_selected()

    @Slot()
    def _on_del_matrix_cat(self) -> None:
        vid = self._combo_grille_ver.currentData()
        r = self._tbl_grille.currentRow()
        if not vid or r < 1:
            styled_warning(self, "Sélection requise", "Veuillez sélectionner une ligne de catégorie dans la matrice.")
            return
        it_c = self._tbl_grille.item(r, 0)
        cat_name = (it_c.text() if it_c else "").strip()
        if not cat_name:
            return
        vals = [v for v in self._collect_grille_table_values() if v["categorie"].lower() != cat_name.lower()]
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), vals)
        self._on_grille_version_selected()

    @Slot()
    def _on_del_matrix_ech(self) -> None:
        vid = self._combo_grille_ver.currentData()
        col = self._tbl_grille.currentColumn()
        if not vid or col < 1 or col > len(self._matrix_echelons):
            styled_warning(self, "Sélection requise", "Veuillez cliquer dans la colonne de l'échelon à supprimer.")
            return
        if len(self._matrix_echelons) <= 1:
            styled_warning(self, "Action impossible", "La grille doit conserver au moins un échelon.")
            return
        ech_name = self._matrix_echelons[col - 1]
        vals = [v for v in self._collect_grille_table_values() if v["echelon"].lower() != ech_name.lower()]
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), vals)
        self._on_grille_version_selected()

    @Slot(QTableWidgetItem)
    def _on_grille_cell_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_grille_table:
            return
        vid = self._combo_grille_ver.currentData()
        if not vid:
            return
        r, c = item.row(), item.column()
        if r == 0 and c >= 1:
            raw_d = item.text().strip()
            try:
                dv = int(raw_d) if raw_d and int(raw_d) > 0 else 0
            except ValueError:
                dv = 0
            self._updating_grille_table = True
            try:
                item.setText(str(dv) if dv > 0 else "")
            finally:
                self._updating_grille_table = False
        elif r >= 1 and c >= 1:
            try:
                val = round(max(0.0, float(item.text().replace(" ", "").replace(",", "."))), 3)
            except ValueError:
                val = 0.0
            self._updating_grille_table = True
            try:
                item.setText(f"{val:.3f}")
            finally:
                self._updating_grille_table = False
        vals = self._collect_grille_table_values()
        with self._db_session() as s:
            enregistrer_valeurs_version_grille(s, int(vid), vals)
        if r == 0:
            self._load_affectation_table()

    @Slot()
    def _on_delete_grille_version(self) -> None:
        vid = self._combo_grille_ver.currentData()
        gid = self._combo_grille.currentData()
        if not vid or not gid:
            return
        if self._combo_grille_ver.count() <= 1:
            styled_warning(self, "Action impossible", "Impossible de supprimer l'unique version de la grille.")
            return
        if QMessageBox.question(
            self, "Supprimer cette version datée",
            f"Supprimer définitivement la version « {self._combo_grille_ver.currentText()} » ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        with self._db_session() as s:
            v = s.query(GrilleSalaireVersion).filter_by(id=int(vid)).first()
            if v:
                s.delete(v)
                s.flush()
            _sync_latest_version_to_lignes(s, int(gid))
        self._on_grille_selected()

    @Slot()
    def _on_revaloriser_grille(self) -> None:
        gid = self._combo_grille.currentData()
        src_vid = self._combo_grille_ver.currentData()
        if not gid:
            styled_warning(self, "Grille requise", "Veuillez d'abord créer ou sélectionner une grille.")
            return
        conv_name = self._selected_conv_name()
        conv_grp = self._conv_grilles(conv_name)
        all_cache: List[Tuple[int, str, str, str, str]] = getattr(self, "_all_grilles_cache", [])

        dlg = QDialog(self)
        dlg.setWindowTitle("📈 Nouvelle revalorisation datée")
        dlg.setMinimumWidth(500)
        fl = QFormLayout(dlg)
        fl.setSpacing(8)

        cb_scope = QComboBox()
        if conv_name and len(conv_grp) > 1:
            cb_scope.addItem(f"📜 Toutes les grilles de la convention « {conv_name} » ({len(conv_grp)} grilles)", "CONVENTION")
        cb_scope.addItem(f"🗂️ Uniquement cette grille ({self._combo_grille.currentText()})", "GRILLE")
        if len(all_cache) > 1:
            cb_scope.addItem(f"🌐 Toutes les grilles de toutes les conventions ({len(all_cache)} grilles)", "ALL")

        dt_eff = QDateEdit(QDate.currentDate())
        dt_eff.setCalendarPopup(True)
        dt_eff.setDisplayFormat("dd/MM/yyyy")

        cb_mode = QComboBox()
        cb_mode.addItem("📈 Augmentation en pourcentage (+ %)", "POURCENTAGE")
        cb_mode.addItem("➕ Augmentation en montant fixe (+ DT)", "MONTANT_FIXE")
        cb_mode.addItem("✏️ Ressaisir toutes les valeurs manuellement", "MANUEL")

        sp_val = QDoubleSpinBox()
        sp_val.setRange(-100.0, 999999.0)
        sp_val.setDecimals(2)
        sp_val.setValue(5.0)
        sp_val.setSuffix(" %")

        def _toggle_mode():
            m = str(cb_mode.currentData() or "POURCENTAGE")
            sp_val.setEnabled(m != "MANUEL")
            if m == "POURCENTAGE":
                sp_val.setDecimals(2)
                sp_val.setSuffix(" %")
            elif m == "MONTANT_FIXE":
                sp_val.setDecimals(3)
                sp_val.setSuffix(" DT")
        cb_mode.currentIndexChanged.connect(_toggle_mode)

        ed_motif = QLineEdit()
        ed_motif.setPlaceholderText("Ex: Avenant convention collective 2027, Augmentation légale...")

        fl.addRow("Portée :", cb_scope)
        fl.addRow("Date d'effet :", dt_eff)
        fl.addRow("Méthode :", cb_mode)
        fl.addRow("Valeur :", sp_val)
        fl.addRow("Motif :", ed_motif)
        bb = QHBoxLayout()
        btn_ok = self._btn("✅ Créer la revalorisation datée", COLORS["success"], dlg.accept)
        btn_ko = QPushButton("Annuler")
        btn_ko.clicked.connect(dlg.reject)
        bb.addWidget(btn_ok)
        bb.addWidget(btn_ko)
        fl.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        qd = dt_eff.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        scope = str(cb_scope.currentData() or "GRILLE")
        mode = str(cb_mode.currentData() or "POURCENTAGE")
        val = sp_val.value() if mode != "MANUEL" else 0.0
        motif = ed_motif.text().strip()

        if scope == "CONVENTION" and conv_grp:
            target_gids = [x[0] for x in conv_grp]
        elif scope == "ALL" and all_cache:
            target_gids = [x[0] for x in all_cache]
        else:
            target_gids = [int(gid)]

        new_vid: Optional[int] = None
        with self._db_session() as s:
            g_cur_obj = s.query(GrilleSalaire).filter_by(id=int(gid)).first()
            src_mode_rem = str(getattr(g_cur_obj, "mode_remuneration", None) or "MENSUEL") if g_cur_obj is not None else "MENSUEL"
            for t_gid in target_gids:
                val_eff = val
                if mode == "MONTANT_FIXE" and t_gid != int(gid):
                    g_t = s.query(GrilleSalaire).filter_by(id=t_gid).first()
                    if g_t is not None:
                        dst_mode_rem = str(getattr(g_t, "mode_remuneration", None) or "MENSUEL")
                        dst_reg = str(getattr(g_t, "regime_horaire", None) or "48h")
                        _sgn = -1.0 if val < 0 else 1.0
                        val_eff = _sgn * convertir_salaire_grille_pour_salarie(abs(val), src_mode_rem, dst_mode_rem, dst_reg)
                ver = creer_version_grille(
                    s, t_gid, d_eff, mode, valeur=val_eff, motif=motif,
                    source_version_id=(int(src_vid) if (t_gid == int(gid) and src_vid) else None),
                )
                if t_gid == int(gid):
                    new_vid = int(ver.id)  # type: ignore[arg-type]
        self._on_grille_selected(select_ver_id=new_vid)
        nb_g = len(target_gids)
        if mode == "MANUEL":
            styled_info(
                self, "Version manuelle créée ✅",
                f"Version du {d_eff.strftime('%d/%m/%Y')} créée sur {nb_g} grille(s). "
                "Vous pouvez maintenant ressaisir directement les salaires de base dans le tableau.",
            )
        else:
            styled_info(
                self, "Revalorisation enregistrée ✅",
                f"Nouvelle revalorisation datée du {d_eff.strftime('%d/%m/%Y')} enregistrée sur {nb_g} grille(s) "
                "(les anciennes versions restent conservées).",
            )

    @Slot()
    def _on_sync_grille_to_salaries(self) -> None:
        gid = self._combo_grille.currentData()
        vid = self._combo_grille_ver.currentData()
        if not gid or not vid:
            return
        with self._db_session() as s:
            ver = s.query(GrilleSalaireVersion).filter_by(id=int(vid)).first()
            if not ver:
                return
            try:
                vals = json.loads(ver.valeurs_json or "[]")
            except Exception:
                vals = []
            by_key = {
                (str(x.get("categorie", "")).strip().lower(), str(x.get("echelon", "")).strip().lower()): float(x.get("salaire_base", 0.0) or 0.0)
                for x in vals if isinstance(x, dict)
            }
            d_eff = ver.date_effet or date.today()
            sals = []
            for x in self._query_salaries(s, include_anciens=False):
                g_res = resoudre_grille_pour_salarie(
                    s, x, societe_id=self.societe_id,
                    societe_grille_id=self._societe_grille_id,
                    convention_collective=self._societe_convention,
                )
                if g_res is not None and int(g_res.id) == int(gid):  # type: ignore[arg-type]
                    sals.append(x)
            g_ver = s.query(GrilleSalaire).filter_by(id=gid).first()
            g_ver_mode = str(getattr(g_ver, "mode_remuneration", None) or "MENSUEL") if g_ver is not None else "MENSUEL"
            g_ver_reg = str(getattr(g_ver, "regime_horaire", None) or "48h") if g_ver is not None else "48h"
            updated = 0
            for sal in sals:
                key = ((sal.categorie_salarie or "").strip().lower(), (sal.echelon_salarie or "").strip().lower())
                if key not in by_key:
                    continue
                anc_base = round(float(sal.salaire_base or 0.0), 3)
                anc_brut = sal.salaire_brut_mensuel
                sal.salaire_base = convertir_salaire_grille_pour_salarie(
                    by_key[key],
                    mode_grille=g_ver_mode,
                    mode_salarie=str(getattr(sal, "mode_remuneration", None) or "MENSUEL"),
                    regime_horaire=g_ver_reg,
                )
                new_brut = sal.salaire_brut_mensuel
                if abs(new_brut - anc_brut) >= 0.001:
                    ec = round(new_brut - anc_brut, 3)
                    tx = round((ec / anc_base) * 100.0, 2) if anc_base > 0 else 0.0
                    s.add(AugmentationSalariale(
                        societe_id=self.societe_id,
                        tiers_id=sal.id,
                        salarie_nom=sal.nom or "",
                        date_effet=d_eff,
                        type_augmentation="GRILLE",
                        mode_calcul=str(ver.mode_creation or "GRILLE"),
                        taux_pourcentage=tx,
                        montant_ecart=ec,
                        ancienne_categorie=sal.categorie_salarie,
                        nouvelle_categorie=sal.categorie_salarie,
                        ancien_echelon=sal.echelon_salarie,
                        nouvel_echelon=sal.echelon_salarie,
                        ancien_salaire_base=anc_base,
                        nouveau_salaire_base=sal.salaire_base,
                        ancien_brut=anc_brut,
                        nouveau_brut=new_brut,
                        motif=ver.motif or f"Grille « {self._combo_grille.currentText()} » du {d_eff.strftime('%d/%m/%Y')}",
                    ))
                    updated += 1
        self.salaries_modified = True
        self._load_affectation_table()
        self._load_historique_table()
        styled_info(self, "Synchronisation terminée ✅", f"{updated} salarié(s) mis à jour avec la grille du {d_eff.strftime('%d/%m/%Y')}.")

    # -------------------------------------------------------------------------
    #  ACTIONS ONGLET 2 : BARÈME DES PRIMES COMMUN & DATÉ
    # -------------------------------------------------------------------------
    @Slot()
    def _on_bp_mode_changed(self) -> None:
        m = str(self._bp_mode.currentData() or "MANUEL")
        is_man = (m == "MANUEL")
        self._bp_val_lbl.setVisible(not is_man)
        self._bp_val.setVisible(not is_man)
        if m == "POURCENTAGE":
            self._bp_val.setDecimals(2)
            self._bp_val.setSuffix(" %")
            self._on_bp_calc_preview()
        elif m == "MONTANT_FIXE":
            self._bp_val.setDecimals(3)
            self._bp_val.setSuffix(" DT")
            self._on_bp_calc_preview()

    def _selected_bp_grille_id(self) -> Optional[int]:
        grp = self._conv_grilles(self._selected_conv_name())
        if grp:
            return grp[0][0]
        val = self._combo_grille.currentData() if hasattr(self, "_combo_grille") else None
        return int(val) if val is not None else None

    @Slot()
    def _on_bp_calc_preview(self) -> None:
        m = str(self._bp_mode.currentData() or "MANUEL")
        if m == "MANUEL":
            return
        val = float(self._bp_val.value())
        conv_name = self._selected_conv_name()
        grp_ids = {x[0] for x in self._conv_grilles(conv_name)}
        with self._db_session() as s:
            all_bps = s.query(BaremePrimes).order_by(BaremePrimes.date_effet.desc(), BaremePrimes.id.desc()).all()
            if conv_name:
                c_low = conv_name.lower()
                prev = next(
                    (
                        b for b in all_bps
                        if (str(b.convention or "").strip().lower() == c_low)
                        or (b.grille_salaire_id in grp_ids)
                    ),
                    None,
                )
            else:
                prev = next(
                    (
                        b for b in all_bps
                        if b.grille_salaire_id is None and (b.societe_id in (self.societe_id, None))
                    ),
                    None,
                )
            if not prev:
                return
            for k, _ in PRIME_FIELDS:
                anc = float(getattr(prev, k, 0.0) or 0.0)
                nouv = calculer_nouvelle_valeur(anc, m, val) if anc > 0 else 0.0
                self._bp_spins[k].setValue(nouv)

    def _collect_bp_regimes(self) -> Dict[str, Dict[str, bool]]:
        return {
            k: {
                "soumis_cnss": self._bp_chk_cnss[k].isChecked() if k in self._bp_chk_cnss else True,
                "imposable": self._bp_chk_imp[k].isChecked() if k in self._bp_chk_imp else True,
            }
            for k, _ in PRIME_FIELDS
        }

    @Slot()
    def _update_bp_resume(self) -> None:
        if not hasattr(self, "_lbl_bp_resume"):
            return
        primes_v = {k: round(sp.value(), 3) for k, sp in self._bp_spins.items()}
        bases = calculer_bases_primes(primes_v, self._collect_bp_regimes())
        self._lbl_bp_resume.setText(
            f"Total primes : {_fmt_dt(bases['total_primes'])} DT  ·  "
            f"Soumis CNSS : {_fmt_dt(bases['primes_cnss'])} DT  ·  "
            f"Imposable IRPP : {_fmt_dt(bases['primes_imposables'])} DT"
        )

    def _load_baremes_primes_table(self) -> None:
        if not hasattr(self, "_tbl_bp"):
            return
        conv_name = self._selected_conv_name()
        grp_ids = {x[0] for x in self._conv_grilles(conv_name)}
        with self._db_session() as s:
            g_names = {
                int(g.id): str(g.convention or g.nom or "")  # type: ignore[arg-type]
                for g in s.query(GrilleSalaire).all()
            }
            all_bps = s.query(BaremePrimes).order_by(BaremePrimes.date_effet.desc(), BaremePrimes.id.desc()).all()
            if conv_name:
                c_low = conv_name.lower()
                bps = [
                    b for b in all_bps
                    if (str(b.convention or "").strip().lower() == c_low)
                    or (b.grille_salaire_id in grp_ids)
                ]
            else:
                bps = [
                    b for b in all_bps
                    if b.grille_salaire_id is None and (b.societe_id in (self.societe_id, None))
                ]
            rows_data = []
            for bp in bps:
                reg = get_regimes_primes(bp)
                p_vals = {k: float(getattr(bp, k, 0.0) or 0.0) for k, _ in PRIME_FIELDS}
                bases = calculer_bases_primes(p_vals, reg)
                b_gid = getattr(bp, "grille_salaire_id", None)
                conv_lbl = str(getattr(bp, "convention", None) or "").strip()
                if not conv_lbl and b_gid is not None:
                    conv_lbl = g_names.get(int(b_gid), f"Grille #{b_gid}")
                if not conv_lbl:
                    conv_lbl = "Général"
                rows_data.append((
                    int(bp.id),  # type: ignore[arg-type]
                    bp.date_effet,
                    conv_lbl,
                    str(bp.mode_augmentation or "MANUEL"),
                    float(bp.taux_pourcentage or 0.0),
                    p_vals,
                    reg,
                    bases,
                    str(bp.motif or ""),
                ))

        if hasattr(self, "_lbl_bp_conv_hint"):
            if conv_name:
                self._lbl_bp_conv_hint.setText(f"{len(rows_data)} version(s) datée(s) · partagée entre les grilles de « {conv_name} »")
            else:
                self._lbl_bp_conv_hint.setText(f"{len(rows_data)} version(s) générale(s)")

        self._tbl_bp.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for bid, dt_e, conv_lbl, mod, tx, p_vals, reg, bases, motif in rows_data:
            r = self._tbl_bp.rowCount()
            self._tbl_bp.insertRow(r)
            dt_s = dt_e.strftime("%d/%m/%Y") if dt_e else "—"
            mod_lbl = f"+{tx:.2f} %" if mod == "POURCENTAGE" else ("Montant fixe" if mod == "MONTANT_FIXE" else "Manuel")
            it0 = QTableWidgetItem(dt_s)
            it0.setData(Qt.ItemDataRole.UserRole, bid)
            it0.setTextAlignment(C)
            self._tbl_bp.setItem(r, 0, it0)

            it_conv = QTableWidgetItem(conv_lbl)
            it_conv.setTextAlignment(L)
            self._tbl_bp.setItem(r, 1, it_conv)

            it_mod = QTableWidgetItem(mod_lbl)
            it_mod.setTextAlignment(C)
            self._tbl_bp.setItem(r, 2, it_mod)

            for p_idx, (k, lbl_p) in enumerate(PRIME_FIELDS):
                v = p_vals[k]
                rk = reg[k]
                tags = []
                if not rk["soumis_cnss"]:
                    tags.append("Hors CNSS")
                if not rk["imposable"]:
                    tags.append("Non imp.")
                it_p = QTableWidgetItem(_fmt_dt(v) + (" *" if tags and v > 0 else ""))
                it_p.setTextAlignment(R)
                tip_cnss = "Assujettie CNSS" if rk["soumis_cnss"] else "Exonérée CNSS"
                tip_imp = "Imposable IRPP" if rk["imposable"] else "Non imposable IRPP"
                it_p.setToolTip(f"{lbl_p} : {_fmt_dt(v)} DT\n• {tip_cnss}\n• {tip_imp}")
                if tags and v > 0:
                    it_p.setForeground(QBrush(QColor("#0F766E")))
                self._tbl_bp.setItem(r, 3 + p_idx, it_p)

            for col, (txt, al, bold) in (
                (8, (_fmt_dt(bases["total_primes"]), R, True)),
                (9, (_fmt_dt(bases["primes_cnss"]), R, False)),
                (10, (_fmt_dt(bases["primes_imposables"]), R, False)),
                (11, (motif or "—", L, False)),
            ):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(al)
                if bold:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self._tbl_bp.setItem(r, col, it)
        if self._tbl_bp.rowCount() > 0:
            self._tbl_bp.selectRow(0)

    def _selected_bp_id(self) -> Optional[int]:
        r = self._tbl_bp.currentRow()
        if r < 0:
            return None
        it0 = self._tbl_bp.item(r, 0)
        if not it0 or not it0.data(Qt.ItemDataRole.UserRole):
            return None
        return int(it0.data(Qt.ItemDataRole.UserRole))

    @Slot()
    def _on_bp_row_selected(self) -> None:
        bid = self._selected_bp_id()
        if not bid:
            return
        with self._db_session() as s:
            bp = s.query(BaremePrimes).filter_by(id=bid).first()
            if not bp:
                return
            if bp.date_effet:
                self._bp_date.setDate(QDate(bp.date_effet.year, bp.date_effet.month, bp.date_effet.day))
            self._bp_motif.setText(str(bp.motif or ""))
            reg = get_regimes_primes(bp)
            for k, _ in PRIME_FIELDS:
                self._bp_spins[k].setValue(float(getattr(bp, k, 0.0) or 0.0))
                if k in self._bp_chk_cnss:
                    self._bp_chk_cnss[k].setChecked(reg[k]["soumis_cnss"])
                if k in self._bp_chk_imp:
                    self._bp_chk_imp[k].setChecked(reg[k]["imposable"])
        self._update_bp_resume()

    @Slot()
    def _on_save_new_bareme_primes(self) -> None:
        qd = self._bp_date.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        mode = str(self._bp_mode.currentData() or "MANUEL")
        primes_man = {k: round(sp.value(), 3) for k, sp in self._bp_spins.items()}
        reg_json = json.dumps(self._collect_bp_regimes(), ensure_ascii=False)
        motif = self._bp_motif.text().strip()
        gid = self._selected_bp_grille_id()
        conv_active = self._selected_conv_name()
        with self._db_session() as s:
            conv_lbl = conv_active
            if not conv_lbl and gid is not None:
                g_obj = s.query(GrilleSalaire).filter_by(id=gid).first()
                if g_obj is not None:
                    conv_lbl = str(getattr(g_obj, "convention", None) or getattr(g_obj, "nom", None) or "").strip() or None
            # Toujours utiliser les valeurs affichées (l'utilisateur a pu les ajuster manuellement)
            bp = BaremePrimes(
                societe_id=None if (gid is not None or conv_lbl) else self.societe_id,
                grille_salaire_id=gid,
                convention=conv_lbl,
                date_effet=d_eff,
                mode_augmentation=mode,
                taux_pourcentage=float(self._bp_val.value()) if mode == "POURCENTAGE" else 0.0,
                prime_transport=primes_man["prime_transport"],
                prime_presence=primes_man["prime_presence"],
                prime_rendement=primes_man["prime_rendement"],
                prime_anciennete=primes_man["prime_anciennete"],
                autres_primes=primes_man["autres_primes"],
                regimes_json=reg_json,
                motif=motif or None,
            )
            s.add(bp)
        self._load_baremes_primes_table()
        styled_info(self, "Barème primes enregistré ✅", f"Barème des primes daté du {d_eff.strftime('%d/%m/%Y')} enregistré.")

    @Slot()
    def _on_update_selected_bareme_primes(self) -> None:
        bid = self._selected_bp_id()
        if not bid:
            styled_warning(self, "Sélection requise", "Veuillez sélectionner une version de barème dans le tableau.")
            return
        qd = self._bp_date.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        reg_json = json.dumps(self._collect_bp_regimes(), ensure_ascii=False)
        with self._db_session() as s:
            bp = s.query(BaremePrimes).filter_by(id=bid).first()
            if not bp:
                return
            bp.date_effet = d_eff
            bp.motif = self._bp_motif.text().strip() or None
            bp.regimes_json = reg_json
            for k, sp in self._bp_spins.items():
                setattr(bp, k, round(sp.value(), 3))
        self._load_baremes_primes_table()
        styled_info(self, "Barème modifié ✅", f"Le barème du {d_eff.strftime('%d/%m/%Y')} a été mis à jour.")

    @Slot()
    def _on_delete_bareme_primes(self) -> None:
        bid = self._selected_bp_id()
        if not bid:
            return
        if QMessageBox.question(
            self, "Supprimer le barème",
            "Supprimer définitivement cette version datée du barème des primes ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        with self._db_session() as s:
            bp = s.query(BaremePrimes).filter_by(id=bid).first()
            if bp:
                s.delete(bp)
        self._load_baremes_primes_table()

    @Slot()
    def _on_apply_bareme_primes_to_all(self) -> None:
        bid = self._selected_bp_id()
        if not bid:
            styled_warning(self, "Sélection requise", "Veuillez sélectionner un barème des primes dans le tableau.")
            return
        gid = self._selected_bp_grille_id()
        cible_txt = (
            "aux salariés actifs rattachés à cette convention / grille"
            if gid is not None
            else "à TOUS les salariés actifs de la société"
        )
        if QMessageBox.question(
            self, "Appliquer le barème des primes",
            f"Appliquer ce barème des primes {cible_txt}\n"
            "(toutes catégories confondues) et enregistrer dans l'historique ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        with self._db_session() as s:
            bp = s.query(BaremePrimes).filter_by(id=bid).first()
            if not bp:
                return
            sals = self._query_salaries(s, include_anciens=False)
            bp_gid = getattr(bp, "grille_salaire_id", None)
            bp_conv = str(getattr(bp, "convention", None) or "").strip().lower()
            if bp_gid is not None or bp_conv:
                _sals_f = []
                for x in sals:
                    g_res = resoudre_grille_pour_salarie(
                        s, x, societe_id=self.societe_id,
                        societe_grille_id=self._societe_grille_id,
                        convention_collective=self._societe_convention,
                    )
                    if g_res is None:
                        continue
                    g_conv = str(getattr(g_res, "convention", None) or "").strip().lower()
                    if (bp_conv and g_conv == bp_conv) or (bp_gid is not None and int(g_res.id) == int(bp_gid)):  # type: ignore[arg-type]
                        _sals_f.append(x)
                sals = _sals_f
            n = appliquer_bareme_primes_salaries(s, bp, sals, societe_id=self.societe_id)
        self.salaries_modified = True
        self._load_affectation_table()
        self._refresh_aug_preview()
        self._load_historique_table()
        styled_info(self, "Primes appliquées ✅", f"{n} salarié(s) mis à jour avec le barème des primes.")

    # -------------------------------------------------------------------------
    #  ACTIONS ONGLET 2 : AFFECTATION CATÉGORIES & ÉCHELONS
    # -------------------------------------------------------------------------
    @Slot()
    def _on_aff_grille_changed(self) -> None:
        gid = self._aff_grille.currentData()
        cats = list(CATEGORIES_DEFAUT)
        if gid:
            with self._db_session() as s:
                lignes = s.query(GrilleSalaireLigne).filter_by(grille_id=gid).all()
                g_cats = sorted({l.categorie for l in lignes if l.categorie}, key=_natural_sort_key)
                if g_cats:
                    cats = g_cats
        self._aff_cat.blockSignals(True)
        self._aff_cat.clear()
        self._aff_cat.addItems(cats)
        self._aff_cat.blockSignals(False)
        self._on_aff_cat_changed()

    @Slot()
    def _on_aff_cat_changed(self) -> None:
        gid = self._aff_grille.currentData()
        cat = self._aff_cat.currentText().strip()
        echs = list(ECHELONS_DEFAUT)
        if gid and cat:
            with self._db_session() as s:
                lignes = s.query(GrilleSalaireLigne).filter_by(grille_id=gid, categorie=cat).all()
                g_echs = sorted({l.echelon for l in lignes if l.echelon}, key=_natural_sort_key)
                if g_echs:
                    echs = g_echs
        self._aff_ech.blockSignals(True)
        self._aff_ech.clear()
        self._aff_ech.addItems(echs)
        self._aff_ech.blockSignals(False)

    @Slot()
    def _load_affectation_table(self) -> None:
        q_txt = self._aff_search.text().strip().lower() if hasattr(self, "_aff_search") else ""
        inc_old = self._aff_chk_anciens.isChecked() if hasattr(self, "_aff_chk_anciens") else False
        with self._db_session() as s:
            grilles_all = s.query(GrilleSalaire).all()
            grilles_by_id: Dict[int, Any] = {int(g.id): g for g in grilles_all}  # type: ignore[arg-type]
            lignes_by_gid: Dict[int, List[Any]] = {}
            for lg in s.query(GrilleSalaireLigne).all():
                lignes_by_gid.setdefault(int(lg.grille_id), []).append(lg)  # type: ignore[arg-type]
            sals = self._query_salaries(s, include_anciens=inc_old)
            rows_data = []
            for sal in sals:
                g_obj = resoudre_grille_pour_salarie(
                    s, sal, societe_id=self.societe_id,
                    societe_grille_id=self._societe_grille_id,
                    convention_collective=self._societe_convention,
                )
                gid = int(g_obj.id) if g_obj is not None else None  # type: ignore[arg-type]
                g_nom = str(getattr(g_obj, "nom", "") or "—") if g_obj else "—"
                hay = f"{sal.nom or ''} {sal.poste_salarie or ''} {sal.categorie_salarie or ''} {sal.echelon_salarie or ''} {g_nom}".lower()
                if q_txt and q_txt not in hay:
                    continue
                anc_info = calculer_anciennete_echelon(sal, g_obj, lignes_by_gid.get(gid, []) if gid else [])
                d_deb = anc_info["date_debut_echelon"]
                d_deb_s = d_deb.strftime("%d/%m/%Y") if d_deb else "—"
                anc_s = f"{anc_info['anciennete_mois']} / {anc_info['duree_requise_mois']} mois" if d_deb else "—"
                if anc_info["est_eligible"]:
                    elig_s = f"✅ Éligible (→ {anc_info['prochain_echelon']})"
                elif anc_info["date_prochain"]:
                    elig_s = f"⏳ {anc_info['date_prochain'].strftime('%d/%m/%Y')} ({anc_info['prochain_echelon']})"
                elif anc_info["prochain_echelon"] is None and sal.echelon_salarie:
                    elig_s = "Échelon max"
                else:
                    elig_s = "—"
                rows_data.append((
                    sal.id, sal.nom or "", g_nom,
                    sal.categorie_salarie or "—", sal.echelon_salarie or "—",
                    d_deb_s, anc_s, elig_s, anc_info["est_eligible"],
                    float(sal.salaire_base or 0.0),
                    str(getattr(sal, "mode_remuneration", None) or "MENSUEL").upper(),
                    sal.total_primes, sal.salaire_brut_mensuel,
                ))

        self._tbl_aff.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        _u_sfx = {"HORAIRE": " D/h", "JOURNALIER": " D/j", "MENSUEL": " D"}
        for tid, nom, g_nom, cat, ech, d_deb_s, anc_s, elig_s, is_elig, base, m_rem, prm, brut in rows_data:
            r = self._tbl_aff.rowCount()
            self._tbl_aff.insertRow(r)
            it0 = QTableWidgetItem(nom)
            it0.setData(Qt.ItemDataRole.UserRole, tid)
            it0.setTextAlignment(L)
            self._tbl_aff.setItem(r, 0, it0)
            for col, (val, al) in enumerate([
                (g_nom, L), (cat, C), (ech, C), (d_deb_s, C), (anc_s, C),
                (elig_s, C), (_fmt_dt(base) + _u_sfx.get(m_rem, " D"), R), (_fmt_dt(prm), R), (_fmt_dt(brut), R),
            ], start=1):
                it = QTableWidgetItem(val)
                it.setTextAlignment(al)
                if col == 6 and is_elig:
                    it.setBackground(QBrush(QColor("#D1FAE5")))
                    it.setForeground(QBrush(QColor("#065F46")))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                elif col == 9:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self._tbl_aff.setItem(r, col, it)

    def _selected_aff_tiers_ids(self) -> List[int]:
        rows = sorted({idx.row() for idx in self._tbl_aff.selectedIndexes()})
        ids = []
        for r in rows:
            it0 = self._tbl_aff.item(r, 0)
            if it0 and it0.data(Qt.ItemDataRole.UserRole):
                ids.append(int(it0.data(Qt.ItemDataRole.UserRole)))
        return ids

    @Slot()
    def _on_apply_affectation(self) -> None:
        tids = self._selected_aff_tiers_ids()
        if not tids:
            styled_warning(self, "Sélection requise", "Veuillez sélectionner un ou plusieurs salariés dans le tableau.")
            return
        gid = self._aff_grille.currentData()
        cat = self._aff_cat.currentText().strip()
        ech = self._aff_ech.currentText().strip()
        apply_sal = self._aff_apply_sal.isChecked()

        with self._db_session() as s:
            g_sel = s.query(GrilleSalaire).filter_by(id=gid).first() if gid else None
            conv_sel = str(getattr(g_sel, "convention", None) or "").strip() if g_sel is not None else (self._societe_convention or "")
            sals = s.query(Tiers).filter(Tiers.id.in_(tids)).all()
            for sal in sals:
                anc_cat, anc_ech = sal.categorie_salarie, sal.echelon_salarie
                anc_base, anc_brut = round(float(sal.salaire_base or 0.0), 3), sal.salaire_brut_mensuel
                # Résoudre la grille adaptée au mode du salarié dans la convention (Mensuel / Journalier / Horaire)
                g_eff = resoudre_grille_pour_salarie(
                    s, sal, societe_id=self.societe_id,
                    societe_grille_id=gid or self._societe_grille_id,
                    convention_collective=conv_sel or None,
                )
                gid_eff = int(g_eff.id) if g_eff is not None else gid  # type: ignore[arg-type]
                sal.grille_salaire_id = gid_eff
                sal.categorie_salarie = cat or None
                sal.echelon_salarie = ech or None
                if hasattr(self, "_aff_date_ech"):
                    qd_e = self._aff_date_ech.date()
                    sal.date_dernier_echelon = date(qd_e.year(), qd_e.month(), qd_e.day())
                lg = (
                    s.query(GrilleSalaireLigne).filter_by(grille_id=gid_eff, categorie=cat, echelon=ech).first()
                    if (gid_eff and cat and ech) else None
                )
                if apply_sal and lg is not None:
                    sb_aff = _resolve_version_salaire_base(
                        s,
                        int(gid_eff),
                        cat,
                        ech,
                        date.today(),
                        fallback=float(getattr(lg, "salaire_base", 0.0) or 0.0),
                    ) if gid_eff else float(getattr(lg, "salaire_base", 0.0) or 0.0)
                    if sb_aff > 0:
                        sal.salaire_base = convertir_salaire_grille_pour_salarie(
                            sb_aff,
                            mode_grille=str(getattr(g_eff, "mode_remuneration", None) or "MENSUEL") if g_eff is not None else "MENSUEL",
                            mode_salarie=str(getattr(sal, "mode_remuneration", None) or "MENSUEL"),
                            regime_horaire=str(getattr(g_eff, "regime_horaire", None) or "48h") if g_eff is not None else "48h",
                        )
                    new_brut = sal.salaire_brut_mensuel
                    if abs(new_brut - anc_brut) >= 0.001 or anc_cat != sal.categorie_salarie or anc_ech != sal.echelon_salarie:
                        ec = round(new_brut - anc_brut, 3)
                        tx = round((ec / anc_brut) * 100.0, 2) if anc_brut > 0 else 0.0
                        s.add(AugmentationSalariale(
                            societe_id=self.societe_id,
                            tiers_id=sal.id,
                            salarie_nom=sal.nom or "",
                            date_effet=date.today(),
                            type_augmentation="GRILLE",
                            mode_calcul="GRILLE",
                            taux_pourcentage=tx,
                            montant_ecart=ec,
                            ancienne_categorie=anc_cat,
                            nouvelle_categorie=sal.categorie_salarie,
                            ancien_echelon=anc_ech,
                            nouvel_echelon=sal.echelon_salarie,
                            ancien_salaire_base=anc_base,
                            nouveau_salaire_base=sal.salaire_base,
                            ancien_brut=anc_brut,
                            nouveau_brut=new_brut,
                            motif=f"Affectation {cat} / {ech}",
                        ))
        self.salaries_modified = True
        self._load_affectation_table()
        self._refresh_aug_preview()
        self._load_historique_table()
        styled_info(self, "Affectation enregistrée ✅", f"{len(tids)} salarié(s) mis à jour ({cat} / {ech}).")

    @Slot()
    def _on_avancer_echelon(self) -> None:
        tids = self._selected_aff_tiers_ids()
        if not tids:
            styled_warning(self, "Sélection requise", "Veuillez sélectionner un ou plusieurs salariés rattachés à une grille.")
            return
        advanced = 0
        with self._db_session() as s:
            sals = s.query(Tiers).filter(Tiers.id.in_(tids)).all()
            lignes_cache: Dict[int, List[Any]] = {}
            for sal in sals:
                g_res = resoudre_grille_pour_salarie(
                    s, sal, societe_id=self.societe_id,
                    societe_grille_id=self._societe_grille_id,
                    convention_collective=self._societe_convention,
                )
                if g_res is None:
                    continue
                gid_i = int(g_res.id)  # type: ignore[arg-type]
                if gid_i not in lignes_cache:
                    lignes_cache[gid_i] = s.query(GrilleSalaireLigne).filter_by(grille_id=gid_i).all()
                h = avancer_echelon_salarie(
                    s, sal, lignes_cache[gid_i], date.today(),
                    motif="Avancement d'échelon automatique", societe_id=self.societe_id,
                )
                if h is not None:
                    advanced += 1
        if advanced == 0:
            styled_warning(
                self, "Aucun avancement possible",
                "Vérifiez que les salariés sélectionnés sont rattachés à une grille et qu'un échelon supérieur existe dans leur catégorie.",
            )
            return
        self.salaries_modified = True
        self._load_affectation_table()
        self._refresh_aug_preview()
        self._load_historique_table()
        styled_info(self, "Avancement effectué ✅", f"{advanced} salarié(s) promu(s) à l'échelon supérieur.")

    @Slot()
    def _on_avancer_tous_eligibles(self) -> None:
        """Fait passer automatiquement à l'échelon suivant tous les salariés ayant atteint l'ancienneté requise."""
        advanced = 0
        with self._db_session() as s:
            grilles_by_id: Dict[int, Any] = {int(g.id): g for g in s.query(GrilleSalaire).all()}  # type: ignore[arg-type]
            lignes_by_gid: Dict[int, List[Any]] = {}
            for lg in s.query(GrilleSalaireLigne).all():
                lignes_by_gid.setdefault(int(lg.grille_id), []).append(lg)  # type: ignore[arg-type]
            sals = self._query_salaries(s, include_anciens=False)
            for sal in sals:
                g_obj = resoudre_grille_pour_salarie(
                    s, sal, societe_id=self.societe_id,
                    societe_grille_id=self._societe_grille_id,
                    convention_collective=self._societe_convention,
                )
                if g_obj is None:
                    continue
                gid_e = int(g_obj.id)  # type: ignore[arg-type]
                lgs = lignes_by_gid.get(gid_e, [])
                anc = calculer_anciennete_echelon(sal, g_obj, lgs)
                if anc["est_eligible"]:
                    d_eff = anc["date_prochain"] or date.today()
                    h = avancer_echelon_salarie(
                        s, sal, lgs, d_eff,
                        motif=f"Avancement à l'ancienneté ({anc['duree_requise_mois']} mois dans {sal.echelon_salarie})",
                        societe_id=self.societe_id,
                    )
                    if h is not None:
                        advanced += 1
        if advanced == 0:
            styled_info(
                self, "Aucun salarié éligible",
                "Aucun salarié actif n'a atteint l'ancienneté requise dans son échelon actuel pour passer au suivant.",
            )
            return
        self.salaries_modified = True
        self._load_affectation_table()
        self._refresh_aug_preview()
        self._load_historique_table()
        styled_info(self, "Avancements appliqués ✅", f"{advanced} salarié(s) éligible(s) promu(s) à l'échelon supérieur selon leur ancienneté.")

    # -------------------------------------------------------------------------
    #  ACTIONS ONGLET 3 : AUGMENTATIONS SALARIALES & PRIMES
    # -------------------------------------------------------------------------
    @Slot()
    def _on_aug_mode_changed(self) -> None:
        mode = str(self._aug_mode.currentData() or "POURCENTAGE")
        if mode == "POURCENTAGE":
            self._aug_val.setDecimals(2)
            self._aug_val.setSuffix(" %")
        else:
            self._aug_val.setDecimals(3)
            self._aug_val.setSuffix(" DT")
        self._refresh_aug_preview()

    @Slot()
    def _on_aug_scope_changed(self) -> None:
        scope = str(self._aug_scope.currentData() or "ALL")
        self._aug_scope_val.blockSignals(True)
        self._aug_scope_val.clear()
        self._aug_scope_val.setEnabled(scope != "ALL")
        with self._db_session() as s:
            if scope == "CATEGORIE":
                sals = self._query_salaries(s, include_anciens=False)
                cats = sorted({x.categorie_salarie for x in sals if x.categorie_salarie}, key=_natural_sort_key)
                for c in cats:
                    self._aug_scope_val.addItem(c, c)
            elif scope == "GRILLE":
                grilles = s.query(GrilleSalaire).order_by(GrilleSalaire.nom.asc()).all()
                for g in grilles:
                    self._aug_scope_val.addItem(g.nom, g.id)
            elif scope == "INDIVIDUEL":
                sals = self._query_salaries(s, include_anciens=False)
                for sal in sals:
                    self._aug_scope_val.addItem(sal.nom or f"Salarié #{sal.id}", sal.id)
            else:
                self._aug_scope_val.addItem("Tous les salariés actifs", None)
        self._aug_scope_val.blockSignals(False)
        self._refresh_aug_preview()

    @Slot()
    def _refresh_aug_preview(self) -> None:
        scope = str(self._aug_scope.currentData() or "ALL")
        scope_val = self._aug_scope_val.currentData()
        cible = str(self._aug_cible.currentData() or "SALAIRE_BASE")
        mode = str(self._aug_mode.currentData() or "POURCENTAGE")
        val = float(self._aug_val.value())

        with self._db_session() as s:
            sals = self._query_salaries(s, include_anciens=False)
            if scope == "CATEGORIE" and scope_val:
                sals = [x for x in sals if (x.categorie_salarie or "") == str(scope_val)]
            elif scope == "GRILLE" and scope_val:
                sals = [x for x in sals if x.grille_salaire_id == scope_val]
            elif scope == "INDIVIDUEL" and scope_val:
                sals = [x for x in sals if x.id == scope_val]
            from models import Societe as _SocAug
            _soc_aug = s.get(_SocAug, self.societe_id) if self.societe_id else None
            _reg_h = str(getattr(_soc_aug, "paie_regime_horaire", "48h") or "48h")
            sims = [simuler_augmentation_salarie(sal, cible, mode, val, regime_horaire=_reg_h) for sal in sals]

        self._tbl_aug_prev.blockSignals(True)
        self._tbl_aug_prev.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for sim in sims:
            r = self._tbl_aug_prev.rowCount()
            self._tbl_aug_prev.insertRow(r)
            it_chk = QTableWidgetItem("")
            it_chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            it_chk.setCheckState(Qt.CheckState.Checked)
            it_chk.setData(Qt.ItemDataRole.UserRole, sim)
            self._tbl_aug_prev.setItem(r, 0, it_chk)

            it1 = QTableWidgetItem(sim["salarie_nom"])
            it1.setTextAlignment(L)
            self._tbl_aug_prev.setItem(r, 1, it1)

            cat_ech = f"{sim['categorie'] or '—'} / {sim['echelon'] or '—'}"
            it2 = QTableWidgetItem(cat_ech)
            it2.setTextAlignment(C)
            self._tbl_aug_prev.setItem(r, 2, it2)

            for col, txt in (
                (3, _fmt_dt(sim["ancien_cible"])),
                (4, _fmt_dt(sim["nouveau_cible"])),
                (5, _fmt_dt(sim["ancien_brut"])),
                (6, _fmt_dt(sim["nouveau_brut"])),
            ):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(R)
                self._tbl_aug_prev.setItem(r, col, it)

            ec = sim["ecart_brut"]
            it_ec = QTableWidgetItem(f"{ec:+,.3f} DT".replace(",", " "))
            it_ec.setTextAlignment(R)
            it_ec.setForeground(QBrush(QColor("#0F766E" if ec >= 0 else "#DC2626")))
            f = it_ec.font()
            f.setBold(True)
            it_ec.setFont(f)
            self._tbl_aug_prev.setItem(r, 7, it_ec)

        self._tbl_aug_prev.blockSignals(False)
        self._update_aug_summary()

    @Slot()
    def _update_aug_summary(self) -> None:
        cnt = 0
        tot_ecart = 0.0
        for r in range(self._tbl_aug_prev.rowCount()):
            it0 = self._tbl_aug_prev.item(r, 0)
            if it0 and it0.checkState() == Qt.CheckState.Checked:
                sim = it0.data(Qt.ItemDataRole.UserRole) or {}
                cnt += 1
                tot_ecart += float(sim.get("ecart_brut", 0.0) or 0.0)
        self._lbl_aug_summary.setText(
            f"{cnt} salarié(s) sélectionné(s)  ·  Impact masse salariale brute mensuelle : "
            f"{tot_ecart:+,.3f} DT".replace(",", " ")
        )

    @Slot()
    def _on_apply_augmentation(self) -> None:
        tids = []
        for r in range(self._tbl_aug_prev.rowCount()):
            it0 = self._tbl_aug_prev.item(r, 0)
            if it0 and it0.checkState() == Qt.CheckState.Checked:
                sim = it0.data(Qt.ItemDataRole.UserRole) or {}
                if sim.get("tiers_id"):
                    tids.append(int(sim["tiers_id"]))
        if not tids:
            styled_warning(self, "Aucun salarié", "Veuillez cocher au moins un salarié.")
            return

        cible = str(self._aug_cible.currentData() or "SALAIRE_BASE")
        mode = str(self._aug_mode.currentData() or "POURCENTAGE")
        val = float(self._aug_val.value())
        qd = self._aug_date.date()
        d_eff = date(qd.year(), qd.month(), qd.day())
        motif = self._aug_motif.text().strip() or f"Augmentation {self._aug_cible.currentText()}"

        if QMessageBox.question(
            self, "Confirmer l'augmentation",
            f"Appliquer l'augmentation sur {len(tids)} salarié(s) à compter du {d_eff.strftime('%d/%m/%Y')} ?\n"
            f"({self._lbl_aug_summary.text()})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        applied = 0
        with self._db_session() as s:
            sals = s.query(Tiers).filter(Tiers.id.in_(tids)).all()
            for sal in sals:
                h = appliquer_augmentation_salarie(
                    s, sal, cible, mode, val, d_eff, motif=motif, societe_id=self.societe_id,
                )
                if h is not None:
                    applied += 1

        self.salaries_modified = True
        self._load_affectation_table()
        self._refresh_aug_preview()
        self._load_hist_sal_combo()
        self._load_historique_table()
        styled_info(self, "Augmentation appliquée ✅", f"{applied} salarié(s) augmenté(s) et historisé(s).")

    # -------------------------------------------------------------------------
    #  ACTIONS ONGLET 4 : HISTORIQUE
    # -------------------------------------------------------------------------
    def _load_hist_sal_combo(self) -> None:
        cur = self._hist_sal.currentData()
        with self._db_session() as s:
            sals = self._query_salaries(s, include_anciens=True)
            items = [(x.id, x.nom or f"Salarié #{x.id}") for x in sals]
        self._hist_sal.blockSignals(True)
        self._hist_sal.clear()
        self._hist_sal.addItem("Tous les salariés", None)
        for tid, nom in items:
            self._hist_sal.addItem(nom, tid)
        if cur is not None:
            idx = self._hist_sal.findData(cur)
            if idx >= 0:
                self._hist_sal.setCurrentIndex(idx)
        self._hist_sal.blockSignals(False)

    def _fetch_historique_rows(self, session: Any) -> List[Any]:
        q = session.query(AugmentationSalariale)
        if self.societe_id:
            q = q.filter(AugmentationSalariale.societe_id == self.societe_id)
        tid = self._hist_sal.currentData()
        if tid:
            q = q.filter(AugmentationSalariale.tiers_id == tid)
        typ = str(self._hist_type.currentData() or "")
        if typ:
            q = q.filter(AugmentationSalariale.type_augmentation == typ)
        an = self._hist_annee.value()
        if an > 0:
            q = q.filter(
                AugmentationSalariale.date_effet >= date(an, 1, 1),
                AugmentationSalariale.date_effet <= date(an, 12, 31),
            )
        return q.order_by(AugmentationSalariale.date_effet.desc(), AugmentationSalariale.id.desc()).all()

    @Slot()
    def _load_historique_table(self) -> None:
        with self._db_session() as s:
            rows = self._fetch_historique_rows(s)
            display = []
            tot_ec = 0.0
            for r in rows:
                dt_s = r.date_effet.strftime("%d/%m/%Y") if r.date_effet else "—"
                typ_lbl = TYPE_AUG_LABELS.get(str(r.type_augmentation or ""), str(r.type_augmentation or ""))
                if r.prime_cible and r.prime_cible in PRIME_LABELS:
                    typ_lbl = f"{typ_lbl} ({PRIME_LABELS[r.prime_cible]})"
                cat_ech = f"{r.nouvelle_categorie or '—'} / {r.nouvel_echelon or '—'}"
                if r.ancien_echelon and r.nouvel_echelon and r.ancien_echelon != r.nouvel_echelon:
                    cat_ech = f"{r.nouvelle_categorie or ''} {r.ancien_echelon} → {r.nouvel_echelon}".strip()
                ec = float(r.montant_ecart or 0.0)
                tot_ec += ec
                display.append((
                    dt_s, r.salarie_nom or "", typ_lbl, cat_ech,
                    _fmt_dt(r.ancien_brut), _fmt_dt(r.nouveau_brut),
                    ec, f"{float(r.taux_pourcentage or 0.0):+.2f} %", r.motif or "—",
                ))

        self._tbl_hist.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for dt_s, nom, typ_lbl, cat_ech, ab, nb, ec, tx, motif in display:
            r = self._tbl_hist.rowCount()
            self._tbl_hist.insertRow(r)
            vals = [
                (dt_s, C), (nom, L), (typ_lbl, L), (cat_ech, C),
                (ab, R), (nb, R), (f"{ec:+,.3f}".replace(",", " "), R), (tx, C), (motif, L),
            ]
            for col, (txt, al) in enumerate(vals):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(al)
                if col == 6:
                    it.setForeground(QBrush(QColor("#0F766E" if ec >= 0 else "#DC2626")))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self._tbl_hist.setItem(r, col, it)

        self._lbl_hist_summary.setText(
            f"{len(display)} mouvement(s) enregistré(s)  ·  Impact cumulé : {tot_ec:+,.3f} DT/mois".replace(",", " ")
        )

    @Slot()
    def _on_print_historique(self) -> None:
        try:
            with self._db_session() as s:
                rows = self._fetch_historique_rows(s)
                if not rows:
                    styled_warning(self, "Historique vide", "Aucun mouvement d'augmentation à imprimer.")
                    return
                tmp_path = os.path.join(
                    tempfile.gettempdir(),
                    f"historique_augmentations_{self.societe_id or 0}.pdf",
                )
                exporter_historique_augmentations_pdf(
                    tmp_path, self._societe_nom or "Société", rows,
                    titre_filtre=self._hist_sal.currentText() if self._hist_sal.currentData() else "",
                )
            from paie_pdf_qt import afficher_apercu_pdf
            afficher_apercu_pdf(
                self,
                tmp_path,
                f"historique_augmentations_{date.today().strftime('%Y%m%d')}.pdf",
                title="Aperçu — Historique des Augmentations Salariales",
                landscape_mode=True,
            )
        except Exception as e:
            logger.error(f"_on_print_historique: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", str(e))
