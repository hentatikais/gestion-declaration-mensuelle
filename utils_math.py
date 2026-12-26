# -*- coding: utf-8 -*-
"""
utils_math.py
=============
Utilitaires d'arrondi décimal pour les montants fiscaux (DT/millimes).

Problème : Python float (IEEE 754 double 64-bit) ne représente pas exactement
toutes les décimales. Exemple : round(2.675, 2) → 2.67 au lieu de 2.68.
Solution : passer par Decimal pour l'arrondi, puis revenir en float.

Usage :
    from utils_math import flt, near_zero

    t7 = flt(base7 * 0.07)        # arrondi correct à 3 millimes
    if near_zero(montant_tva):     # test "nul à ½ millime"
        ...
"""
from __future__ import annotations
from decimal import Decimal, ROUND_HALF_UP

# Quantums pré-calculés pour éviter de les recréer à chaque appel
_QUANTUMS = {
    0: Decimal('1'),
    1: Decimal('0.1'),
    2: Decimal('0.01'),
    3: Decimal('0.001'),
    4: Decimal('0.0001'),
    5: Decimal('0.00001'),
    6: Decimal('0.000001'),
}

# Tolérance standard : ½ millime (unité monétaire minimale DT)
_TOL_MILLIME = 0.0005


def flt(x, decimals: int = 3) -> float:
    """
    Arrondi décimal correct d'un float → float.

    Utilise Decimal (arrondi HALF_UP) pour éviter le biais IEEE 754 de
    la fonction built-in round() qui utilise ROUND_HALF_EVEN (banker's
    rounding) et peut donner 2.67 pour round(2.675, 2).

    Args:
        x: valeur numérique (float, int, Decimal, None)
        decimals: nombre de décimales (défaut 3 = millimes DT)

    Returns:
        float arrondi, ou 0.0 si x est None / non numérique

    Examples:
        >>> flt(2.675, 2)      # round() Python donne 2.67
        2.68
        >>> flt(0.1 + 0.2)    # 0.30000000000000004 → 0.3
        0.3
        >>> flt(None)
        0.0
        >>> flt(1052.63 * 0.19)
        200.0
    """
    if x is None:
        return 0.0
    try:
        quant = _QUANTUMS.get(decimals, Decimal(10) ** -decimals)
        return float(Decimal(str(float(x))).quantize(quant, rounding=ROUND_HALF_UP))
    except Exception:
        return 0.0


def near_zero(x, tol: float = _TOL_MILLIME) -> bool:
    """
    Teste si un montant est nul à la tolérance près.

    Remplace les comparaisons fragiles `montant == 0` ou `montant == 0.0`
    sur des valeurs float potentiellement issues de calculs IEEE 754.

    Args:
        x: valeur à tester (float, int, None)
        tol: tolérance absolue (défaut 0.0005 = ½ millime)

    Returns:
        True si abs(x) < tol

    Examples:
        >>> near_zero(0.0)
        True
        >>> near_zero(0.0004999)   # moins d'un demi-millime
        True
        >>> near_zero(0.001)       # 1 millime → non nul
        False
        >>> near_zero(None)
        True
        >>> near_zero(1e-10)       # artefact Excel/float → considéré nul
        True
    """
    if x is None:
        return True
    try:
        return abs(float(x)) < tol
    except (TypeError, ValueError):
        return True


def flt2(x) -> float:
    """Arrondi à 2 décimales (pour taux en %)."""
    return flt(x, 2)


def flt3(x) -> float:
    """Arrondi à 3 décimales (millimes DT) — alias explicite."""
    return flt(x, 3)


def sum_flt(iterable, decimals: int = 3) -> float:
    """
    Somme d'une séquence avec arrondi final correct.

    Préférer cette fonction à sum() suivi de round() pour les totaux
    de déclarations (cumul de nombreuses factures).

    Examples:
        >>> sum_flt([0.1] * 10)   # sum([0.1]*10) = 1.0000000000000002
        1.0
    """
    total = sum(float(v) if v is not None else 0.0 for v in iterable)
    return flt(total, decimals)


def ratio_exercice_n(facture, force_n1: bool = False) -> float:
    """Retourne la fraction (0.0 à 1.0) du montant HT d'une facture imputable à l'exercice N.

    - Si la facture n'est pas rattachée à N-1 (`is_facture_n1=False` et `force_n1=False`) → `1.0`.
    - Si rattachée à N-1 avec `pourcentage_n1` (ex. 40.0 %) → `0.6` (60 % restent sur N).
    - Si `pourcentage_n1` est absent/None ou >= 100 → `0.0` (100 % sur N-1, rétrocompatible).
    """
    is_n1_flag = bool(getattr(facture, "is_facture_n1", False))
    if not is_n1_flag and not force_n1:
        return 1.0
    raw_pct = getattr(facture, "pourcentage_n1", None)
    if raw_pct is None or (not is_n1_flag and force_n1):
        pct_n1 = 100.0
    else:
        try:
            pct_n1 = float(raw_pct)
        except (TypeError, ValueError):
            pct_n1 = 100.0
        if pct_n1 <= 0.0:
            pct_n1 = 100.0
    pct_n1 = min(100.0, max(0.0, pct_n1))
    return round(1.0 - pct_n1 / 100.0, 6)


def is_achat_immobilisation(type_achat) -> bool:
    """Retourne True si `type_achat` correspond à une immobilisation ou un équipement.

    Ces achats relèvent de l'investissement (classe 2) et ne doivent pas être
    soustraits du chiffre d'affaires dans le calcul des marges brute et nette
    ni dans le cumul « Achats HT » d'exploitation.
    """
    t = (type_achat or "").strip().lower()
    return ("immob" in t) or ("equip" in t) or ("équip" in t)


def is_achat_frais_generaux(type_achat) -> bool:
    """Retourne True si `type_achat` correspond à des frais généraux (électricité, eau, télécom, services…).

    Ces factures ouvrent droit à la TVA déductible (autres achats locaux), sont exclues
    de la Marge Brute (achats de marchandises) et déduites en Frais Généraux (Classe 61/62)
    dans la Marge Nette et l'État de Résultat.
    """
    t = (type_achat or "").strip().lower()
    return ("frais" in t) or ("general" in t) or ("général" in t) or ("généraux" in t)


def is_achat_hors_marge_brute(type_achat) -> bool:
    """Retourne True si `type_achat` doit être exclu des achats de la Marge Brute
    (immobilisations/équipements ou frais généraux)."""
    return is_achat_immobilisation(type_achat) or is_achat_frais_generaux(type_achat)


def format_affiliation_cnss(value: str | None) -> str:
    """Met en forme un N° d'affiliation CNSS tunisien au format `000000-00`
    (ou `00000000-00` pour 9–10 chiffres : tiret avant les 2 derniers chiffres)."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())[:10]
    if len(digits) <= 6:
        return digits
    if len(digits) <= 8:
        return f"{digits[:6]}-{digits[6:]}"
    return f"{digits[:-2]}-{digits[-2:]}"


def format_matricule_cnss(value: str | None) -> str:
    """Met en forme un N° CNSS salarié / assuré social tunisien au format `00000000-00`
    (8 chiffres + tiret + 2 chiffres de clé)."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())[:10]
    if len(digits) <= 8:
        return digits
    return f"{digits[:8]}-{digits[8:]}"


def salaire_base_mensuel_equivalent(
    salaire_base: float,
    mode_remuneration: str | None = "MENSUEL",
    regime_horaire: str | None = "48h",
) -> float:
    """Convertit un salaire de base (mensuel, journalier ou horaire) en équivalent mensuel.

    - Régime 48 h (défaut Tunisie) : 208 h / mois, 26 j / mois.
    - Régime 40 h                  : 173,333… h / mois, 22 j / mois.
    """
    base = float(salaire_base or 0.0)
    mode = (mode_remuneration or "MENSUEL").strip().upper()
    is_40h = (regime_horaire or "48h").strip().lower() == "40h"
    if mode == "HORAIRE":
        coeff = (173.0 + 1.0 / 3.0) if is_40h else 208.0
        return round(base * coeff, 3)
    if mode == "JOURNALIER":
        coeff = 22.0 if is_40h else 26.0
        return round(base * coeff, 3)
    return round(base, 3)
