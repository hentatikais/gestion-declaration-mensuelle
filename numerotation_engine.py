#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
numerotation_engine.py — Moteur pur Python (sans Qt) des Souches & Préfixes de Numérotation
selon la Société, le Magasin/Dépôt, la Caisse POS et la Nature de document.
"""

from datetime import date
from typing import Any, Iterable, Optional

NATURES_DOCUMENTS: list[tuple[str, str, str]] = [
    # (code_nature, libelle, prefixe_defaut)
    ("DEVIS_V", "Devis Client", "DV"),
    ("BC_V", "Bon de Commande Client", "BCV"),
    ("BL", "Bon de Livraison (Vente)", "BL"),
    ("FACTURE_V", "Facture de Vente", "FV"),
    ("AVOIR_V", "Avoir Client", "AV"),
    ("DEVIS_A", "Demande de Devis Fournisseur", "DA"),
    ("BC_A", "Bon de Commande Fournisseur", "BCA"),
    ("BR", "Bon de Réception (Achat)", "BR"),
    ("FACTURE_A", "Facture d'Achat", "FA"),
    ("AVOIR_A", "Avoir Fournisseur", "AA"),
    ("TICKET_POS", "Ticket de Caisse (POS)", "TK"),
    ("BON_TRANSFERT", "Bon de Transfert Inter-Magasins", "BT"),
    ("OF", "Ordre de Fabrication (OF)", "OF"),
    ("REMISE_BANQUE", "Bordereau de Remise en Banque", "RB"),
]

_DEFAULT_PREFIX_BY_NATURE: dict[str, str] = {c: p for c, _l, p in NATURES_DOCUMENTS}

_SENS_TYPE_TO_NATURE: dict[tuple[str, str], str] = {
    ("VENTE", "DEVIS"): "DEVIS_V",
    ("VENTE", "BC"): "BC_V",
    ("VENTE", "BL"): "BL",
    ("VENTE", "FACTURE"): "FACTURE_V",
    ("VENTE", "AVOIR"): "AVOIR_V",
    ("ACHAT", "DEVIS"): "DEVIS_A",
    ("ACHAT", "BC"): "BC_A",
    ("ACHAT", "BR"): "BR",
    ("ACHAT", "FACTURE"): "FACTURE_A",
    ("ACHAT", "AVOIR"): "AVOIR_A",
}


def nature_depuis_sens_type(sens: str, type_doc: str) -> str:
    return _SENS_TYPE_TO_NATURE.get(((sens or "VENTE").strip().upper(), (type_doc or "DEVIS").strip().upper()), "DOC")


def creer_souche_numerotation(
    session: Any,
    societe_id: int,
    nature_document: str,
    prefixe: str,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
    separateur: str = "-",
    inclure_exercice: bool = True,
    inclure_mois: bool = False,
    longueur_seq: int = 5,
    compteur_depart: int = 1,
    notes: str = "",
) -> Any:
    """Crée (ou met à jour si même portée exacte) une souche de numérotation."""
    from models import SoucheNumerotation

    nat = (nature_document or "").strip().upper()
    pref = (prefixe or "").strip().upper()
    if not nat or not pref:
        raise ValueError("Nature de document et préfixe sont obligatoires.")
    sep = (separateur if separateur is not None else "-")[:5]
    l_seq = max(2, min(10, longueur_seq or 5))
    c_dep = max(1, compteur_depart or 1)

    existing: Any = (
        session.query(SoucheNumerotation)
        .filter(
            SoucheNumerotation.societe_id == societe_id,
            SoucheNumerotation.nature_document == nat,
            SoucheNumerotation.depot_id == depot_id,
            SoucheNumerotation.caisse_id == caisse_id,
        )
        .first()
    )
    if existing is not None:
        existing.prefixe = pref
        existing.separateur = sep
        existing.inclure_exercice = inclure_exercice
        existing.inclure_mois = inclure_mois
        existing.longueur_seq = l_seq
        existing.compteur_depart = c_dep
        existing.actif = True
        existing.notes = (notes or "").strip() or existing.notes
        session.flush()
        return existing

    sn: Any = SoucheNumerotation(
        societe_id=societe_id,
        nature_document=nat,
        depot_id=depot_id,
        caisse_id=caisse_id,
        prefixe=pref,
        separateur=sep,
        inclure_exercice=bool(inclure_exercice),
        inclure_mois=bool(inclure_mois),
        longueur_seq=l_seq,
        compteur_depart=c_dep,
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(sn)
    session.flush()
    return sn


def resoudre_souche_numerotation(
    session: Any,
    societe_id: int,
    nature_document: str,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
) -> dict[str, Any]:
    """Résout la souche la plus spécifique :
      1. Caisse + Magasin + Nature
      2. Caisse + Nature
      3. Magasin + Nature
      4. Société + Nature
      5. Préfixe standard par défaut
    """
    from models import SoucheNumerotation

    nat = (nature_document or "").strip().upper()
    rows: list[Any] = (
        session.query(SoucheNumerotation)
        .filter_by(societe_id=societe_id, nature_document=nat, actif=True)
        .all()
    )
    best: Any = None
    best_score = -1
    for r in rows:
        r_dep = int(r.depot_id) if r.depot_id is not None else None
        r_cai = int(r.caisse_id) if r.caisse_id is not None else None
        if r_cai is not None and (caisse_id is None or r_cai != caisse_id):
            continue
        if r_dep is not None and (depot_id is None or r_dep != depot_id):
            continue
        score = (4 if r_cai is not None else 0) + (2 if r_dep is not None else 0) + 1
        if score > best_score:
            best_score = score
            best = r

    if best is not None:
        return {
            "id": int(best.id),
            "nature_document": nat,
            "prefixe": str(best.prefixe),
            "separateur": str(best.separateur if best.separateur is not None else "-"),
            "inclure_exercice": bool(best.inclure_exercice),
            "inclure_mois": bool(best.inclure_mois),
            "longueur_seq": int(best.longueur_seq or 5),
            "compteur_depart": int(best.compteur_depart or 1),
            "source": "CUSTOM",
        }

    return {
        "id": None,
        "nature_document": nat,
        "prefixe": _DEFAULT_PREFIX_BY_NATURE.get(nat, "DOC"),
        "separateur": "-",
        "inclure_exercice": True,
        "inclure_mois": False,
        "longueur_seq": 5,
        "compteur_depart": 1,
        "source": "DEFAULT",
    }


def construire_prefixe_complet(
    souche_cfg: dict[str, Any],
    exercice: int,
    mois: Optional[int] = None,
    is_brouillon: bool = False,
) -> str:
    sep = str(souche_cfg.get("separateur", "-"))
    parts: list[str] = []
    if is_brouillon:
        parts.append("BR")
    parts.append(str(souche_cfg.get("prefixe", "DOC")))
    if souche_cfg.get("inclure_exercice", True):
        parts.append(str(exercice))
    if souche_cfg.get("inclure_mois", False):
        m_val = mois if mois is not None else date.today().month
        parts.append(f"{m_val:02d}")
    return sep.join(parts) + sep


def generer_prochain_numero(
    session: Any,
    societe_id: int,
    nature_document: str,
    existing_numeros: Iterable[str],
    exercice: int,
    mois: Optional[int] = None,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
    is_brouillon: bool = False,
) -> str:
    """Calcule le prochain numéro séquentiel sans trou selon la souche résolue."""
    cfg = resoudre_souche_numerotation(session, societe_id, nature_document, depot_id=depot_id, caisse_id=caisse_id)
    pref_full = construire_prefixe_complet(cfg, exercice, mois=mois, is_brouillon=is_brouillon)
    l_seq = int(cfg.get("longueur_seq", 5))
    c_dep = int(cfg.get("compteur_depart", 1))

    max_seq = c_dep - 1
    for num in existing_numeros:
        s_num = num or ""
        if not s_num.startswith(pref_full):
            continue
        tail = s_num[len(pref_full):]
        if tail.isdigit():
            val = int(tail)
            if val > max_seq:
                max_seq = val
    return f"{pref_full}{max_seq + 1:0{l_seq}d}"


def apercu_numero_souche(souche_cfg: dict[str, Any], exercice: Optional[int] = None, mois: Optional[int] = None) -> str:
    ex = exercice or date.today().year
    pref_full = construire_prefixe_complet(souche_cfg, ex, mois=mois, is_brouillon=False)
    l_seq = int(souche_cfg.get("longueur_seq", 5))
    c_dep = int(souche_cfg.get("compteur_depart", 1))
    return f"{pref_full}{c_dep:0{l_seq}d}"
