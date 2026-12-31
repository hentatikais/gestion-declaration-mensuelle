#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
tarifs_promotions_engine.py — Moteur pur Python (sans Qt) des Listes de Prix (Grilles tarifaires)
et Promotions Commerciales (Soldes / Remises temporaires / Tarifs dégressifs par quantité).
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

TYPE_PROMO_REMISE_PCT = "REMISE_PCT"
TYPE_PROMO_REMISE_MONTANT = "REMISE_MONTANT"
TYPE_PROMO_PRIX_FIXE = "PRIX_FIXE"


def _d(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def creer_liste_prix(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    type_tarif: str = "DETAIL",
    tiers_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    priorite: int = 10,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    remise_globale_pct: float = 0.0,
    notes: str = "",
) -> Any:
    """Crée une nouvelle grille tarifaire (Liste de Prix)."""
    from models import ListePrix

    c_norm = (code or "").strip().upper()
    n_norm = (nom or "").strip()
    if not c_norm or not n_norm:
        raise ValueError("Code et nom de la liste de prix sont obligatoires.")
    if date_debut and date_fin and date_fin < date_debut:
        raise ValueError("La date de fin de la liste de prix doit être postérieure à la date de début.")

    lp: Any = ListePrix(
        societe_id=societe_id,
        code=c_norm,
        nom=n_norm,
        type_tarif=(type_tarif or "DETAIL").strip().upper(),
        tiers_id=tiers_id,
        depot_id=depot_id,
        priorite=int(priorite),
        date_debut=(date_debut or "").strip()[:10] or None,
        date_fin=(date_fin or "").strip()[:10] or None,
        remise_globale_pct=max(0.0, min(100.0, float(remise_globale_pct or 0.0))),
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(lp)
    session.flush()
    return lp


def ajouter_ligne_liste_prix(
    session: Any,
    societe_id: int,
    liste_prix_id: int,
    article_id: Optional[int] = None,
    famille_id: Optional[int] = None,
    quantite_min: float = 1.0,
    prix_unitaire_ht: Optional[float] = None,
    remise_pct: float = 0.0,
) -> Any:
    """Ajoute un tarif ou palier de quantité à une Liste de Prix (par Article ou par Famille)."""
    from models import LigneListePrix

    if article_id is None and famille_id is None:
        raise ValueError("Spécifiez un article ou une famille pour la ligne de liste de prix.")
    if prix_unitaire_ht is None and float(remise_pct or 0.0) <= 0:
        raise ValueError("Indiquez un prix unitaire HT fixe ou une remise % > 0.")

    lg: Any = LigneListePrix(
        liste_prix_id=liste_prix_id,
        societe_id=societe_id,
        article_id=article_id,
        famille_id=famille_id,
        quantite_min=max(0.01, float(quantite_min or 1.0)),
        prix_unitaire_ht=round(float(prix_unitaire_ht), 3) if prix_unitaire_ht is not None else None,
        remise_pct=max(0.0, min(100.0, float(remise_pct or 0.0))),
    )
    session.add(lg)
    session.flush()
    return lg


def creer_promotion(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    date_debut: str,
    date_fin: str,
    type_promo: str = TYPE_PROMO_REMISE_PCT,
    valeur: float = 0.0,
    article_id: Optional[int] = None,
    famille_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    tiers_id: Optional[int] = None,
    quantite_min: float = 1.0,
    cumulable: bool = False,
    priorite: int = 10,
    notes: str = "",
) -> Any:
    """Crée une promotion / solde temporaire."""
    from models import PromotionCommerciale

    c_norm = (code or "").strip().upper()
    n_norm = (nom or "").strip()
    if not c_norm or not n_norm:
        raise ValueError("Code et nom de la promotion sont obligatoires.")
    d_deb = (date_debut or "").strip()[:10]
    d_fin = (date_fin or "").strip()[:10]
    if not d_deb or not d_fin or d_fin < d_deb:
        raise ValueError("Période de promotion invalide (date_fin >= date_debut requise).")
    tp = (type_promo or TYPE_PROMO_REMISE_PCT).strip().upper()
    if tp not in (TYPE_PROMO_REMISE_PCT, TYPE_PROMO_REMISE_MONTANT, TYPE_PROMO_PRIX_FIXE):
        raise ValueError(f"Type de promotion invalide : {type_promo}")
    val_f = float(valeur or 0.0)
    if val_f <= 0:
        raise ValueError("La valeur de la promotion doit être strictement positive.")
    if tp == TYPE_PROMO_REMISE_PCT and val_f > 100.0:
        raise ValueError("Une remise en pourcentage ne peut pas dépasser 100 %.")

    pr: Any = PromotionCommerciale(
        societe_id=societe_id,
        code=c_norm,
        nom=n_norm,
        date_debut=d_deb,
        date_fin=d_fin,
        depot_id=depot_id,
        tiers_id=tiers_id,
        article_id=article_id,
        famille_id=famille_id,
        quantite_min=max(0.01, float(quantite_min or 1.0)),
        type_promo=tp,
        valeur=round(val_f, 3),
        cumulable=bool(cumulable),
        priorite=int(priorite),
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(pr)
    session.flush()
    return pr


def _date_in_range(dt_s: str, d_deb: Optional[str], d_fin: Optional[str]) -> bool:
    if d_deb and dt_s < d_deb[:10]:
        return False
    if d_fin and dt_s > d_fin[:10]:
        return False
    return True


def _apply_promo_price(pu_in: Decimal, promo: Any) -> Decimal:
    tp = str(promo.type_promo or TYPE_PROMO_REMISE_PCT).upper()
    val = _d(promo.valeur)
    if tp == TYPE_PROMO_PRIX_FIXE:
        return min(pu_in, val)
    if tp == TYPE_PROMO_REMISE_MONTANT:
        return max(Decimal("0"), pu_in - val)
    # REMISE_PCT
    return max(Decimal("0"), pu_in * (Decimal("100") - val) / Decimal("100"))


def resoudre_tarif_article(
    session: Any,
    societe_id: int,
    article_id: int,
    quantite: float = 1.0,
    tiers_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    date_doc: Optional[str] = None,
    liste_prix_id: Optional[int] = None,
) -> dict[str, Any]:
    """Résout le tarif exact (Liste de Prix + Paliers Qté + Promotions actives) pour un article donné.

    Priorité Listes de Prix :
      1. `liste_prix_id` explicite
      2. Liste dédiée au Client (`tiers_id`)
      3. Liste dédiée au Magasin (`depot_id`)
      4. Liste générale (triée par `priorite DESC`)
    Puis application des promotions actives à `date_doc` (la plus avantageuse, ou cumul si `cumulable=True`).
    """
    from models import Article, ListePrix, PromotionCommerciale

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        raise ValueError("Article introuvable.")

    dt_s = (date_doc or date.today().isoformat())[:10]
    qte = max(0.0, float(quantite or 1.0))
    fam_ids = {
        int(x)
        for x in (getattr(art, "famille_id", None), getattr(art, "sous_famille_id", None))
        if x is not None
    }

    prix_base = _d(art.prix_vente_ht or 0)
    pu_apres_liste = prix_base
    remise_liste = Decimal("0")
    liste_nom = ""

    # 1. Résolution Liste de Prix
    q_lp = session.query(ListePrix).filter_by(societe_id=societe_id, actif=True)
    if liste_prix_id is not None:
        q_lp = q_lp.filter_by(id=liste_prix_id)
    listes: list[Any] = q_lp.all()

    scored_listes: list[tuple[int, int, int, Any]] = []
    for lp in listes:
        if not _date_in_range(dt_s, lp.date_debut, lp.date_fin):
            continue
        if lp.tiers_id is not None and (tiers_id is None or int(lp.tiers_id) != tiers_id):
            continue
        if lp.depot_id is not None and (depot_id is None or int(lp.depot_id) != depot_id):
            continue
        spec_score = (2 if lp.tiers_id is not None else 0) + (1 if lp.depot_id is not None else 0)
        scored_listes.append((spec_score, int(lp.priorite or 0), int(lp.id), lp))

    scored_listes.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    for _sc, _pr, _id, lp in scored_listes:
        # Chercher la meilleure règle (Article > Sous-Famille/Famille, puis quantite_min la plus élevée <= qte)
        best_lg: Any = None
        best_key: tuple[int, float] = (-1, -1.0)
        for lg in (lp.lignes or []):
            if float(lg.quantite_min or 0.0) > qte + 1e-6:
                continue
            if lg.article_id is not None and int(lg.article_id) == article_id:
                k = (2, float(lg.quantite_min or 0.0))
            elif lg.famille_id is not None and int(lg.famille_id) in fam_ids:
                k = (1, float(lg.quantite_min or 0.0))
            else:
                continue
            if k > best_key:
                best_key = k
                best_lg = lg

        if best_lg is not None:
            liste_nom = str(lp.nom)
            if best_lg.prix_unitaire_ht is not None:
                pu_apres_liste = _d(best_lg.prix_unitaire_ht)
                remise_liste = Decimal("0")
            else:
                remise_liste = _d(best_lg.remise_pct or 0)
                pu_apres_liste = prix_base * (Decimal("100") - remise_liste) / Decimal("100")
            break
        elif float(lp.remise_globale_pct or 0.0) > 0:
            liste_nom = str(lp.nom)
            remise_liste = _d(lp.remise_globale_pct)
            pu_apres_liste = prix_base * (Decimal("100") - remise_liste) / Decimal("100")
            break

    # 2. Résolution Promotions Commerciales actives à `date_doc`
    promos: list[Any] = (
        session.query(PromotionCommerciale)
        .filter(
            PromotionCommerciale.societe_id == societe_id,
            PromotionCommerciale.actif == True,  # noqa: E712
            PromotionCommerciale.date_debut <= dt_s,
            PromotionCommerciale.date_fin >= dt_s,
        )
        .order_by(PromotionCommerciale.priorite.desc(), PromotionCommerciale.id.desc())
        .all()
    )

    matching_promos: list[Any] = []
    for pr in promos:
        if float(pr.quantite_min or 0.0) > qte + 1e-6:
            continue
        if pr.depot_id is not None and (depot_id is None or int(pr.depot_id) != depot_id):
            continue
        if pr.tiers_id is not None and (tiers_id is None or int(pr.tiers_id) != tiers_id):
            continue
        if pr.article_id is not None:
            if int(pr.article_id) != article_id:
                continue
        elif pr.famille_id is not None:
            if int(pr.famille_id) not in fam_ids:
                continue
        matching_promos.append(pr)

    pu_final = pu_apres_liste
    promos_appliquees: list[str] = []
    if matching_promos:
        # Séparer les cumulables et non-cumulables : on choisit la meilleure non-cumulable OU la chaîne cumulable
        non_cum = [p for p in matching_promos if not p.cumulable]
        cum = [p for p in matching_promos if p.cumulable]

        best_non_cum_pu = pu_apres_liste
        best_non_cum_nom = ""
        for p in non_cum:
            cand = _apply_promo_price(pu_apres_liste, p)
            if cand < best_non_cum_pu:
                best_non_cum_pu = cand
                best_non_cum_nom = str(p.nom)

        cum_pu = pu_apres_liste
        cum_noms: list[str] = []
        for p in cum:
            new_p = _apply_promo_price(cum_pu, p)
            if new_p < cum_pu:
                cum_pu = new_p
                cum_noms.append(str(p.nom))

        if cum_noms and cum_pu <= best_non_cum_pu:
            pu_final = cum_pu
            promos_appliquees = cum_noms
        elif best_non_cum_nom:
            pu_final = best_non_cum_pu
            promos_appliquees = [best_non_cum_nom]

    # Calcul du % de remise équivalent par rapport au prix de base si prix_base > 0 et pu_final <= prix_base
    rem_eff = Decimal("0")
    pu_affiche = pu_final
    if prix_base > 0 and pu_final < prix_base:
        rem_eff = ((prix_base - pu_final) * Decimal("100") / prix_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        pu_affiche = prix_base

    details: list[str] = []
    if liste_nom:
        details.append(f"Liste : {liste_nom}")
    if promos_appliquees:
        details.append(f"Promo : {', '.join(promos_appliquees)}")

    return {
        "prix_base_ht": _r3(prix_base),
        "prix_unitaire_ht": _r3(pu_affiche),
        "remise_pct": float(rem_eff),
        "prix_net_ht": _r3(pu_final),
        "liste_prix_nom": liste_nom,
        "promo_nom": ", ".join(promos_appliquees),
        "detail_tarif": " · ".join(details),
    }
