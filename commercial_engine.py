#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
commercial_engine.py — Moteur métier pur Python (sans Qt) du Pack Gestion Commerciale (PME Tunisie).

Fonctionnalités :
  • Calculs fiscaux stricts en `Decimal` (3 décimales DT) : Remise, FODEC 1 %, TVA sur (HT + FODEC), Timbre, Export/Suspension
  • Numérotation séquentielle sans trou pour Factures et Avoirs validés
  • Immuabilité légale : toute facture validée ou rattachée à une déclaration VALIDEE/PAYEE (ou exercice clôturé) ne peut être ni modifiée ni supprimée (Avoir obligatoire)
  • Transformations en chaîne (`Devis → BC → BL/BR → Facture → Avoir`) + Facturation groupée `Multi-BL/BR → 1 Facture`
  • Anti-double-déstockage (`stock_mouvemente`) + Avoir retour stock vs Avoir financier
  • Pont natif vers `DeclarationMensuelle`, `FactureVente`, `FactureAchat`, `MoyenPaiement`, `RetenueDetail` (TEJ) et `Recouvrement`
  • Génération automatique des BC Fournisseurs et Ordres de Fabrication (OF) depuis les besoins
"""

import json
import os
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from stock_production_engine import (
    analyser_besoins_approvisionnement,
    creer_ordre_fabrication,
    enregistrer_mouvement_stock,
    ensure_default_depot,
    get_stock_article_global,
    reserver_stock,
)

DOC_PREFIXES: dict[tuple[str, str], str] = {
    ("VENTE", "DEVIS"): "DV",
    ("VENTE", "BC"): "BCV",
    ("VENTE", "BL"): "BL",
    ("VENTE", "RETOUR"): "BRV",
    ("VENTE", "FACTURE"): "FV",
    ("VENTE", "AVOIR"): "AVV",
    ("ACHAT", "DEVIS"): "DA",
    ("ACHAT", "BC"): "BCA",
    ("ACHAT", "BR"): "BR",
    ("ACHAT", "FACTURE"): "FA",
    ("ACHAT", "AVOIR"): "AVA",
}


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _r4(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def _parse_iso_date(val: Any) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return date.today()


def _next_doc_numero(
    session: Any,
    societe_id: int,
    sens: str,
    type_doc: str,
    exercice: int,
    is_brouillon: bool = False,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
    mois: Optional[int] = None,
) -> str:
    from models import DocumentCommercial
    from numerotation_engine import (
        construire_prefixe_complet,
        generer_prochain_numero,
        nature_depuis_sens_type,
        resoudre_souche_numerotation,
    )

    nat = nature_depuis_sens_type(sens, type_doc)
    br_flag = is_brouillon and type_doc.upper() in ("FACTURE", "AVOIR")
    cfg = resoudre_souche_numerotation(session, societe_id, nat, depot_id=depot_id, caisse_id=caisse_id)
    if cfg.get("source") == "CUSTOM":
        pref_full = construire_prefixe_complet(cfg, exercice, mois=mois, is_brouillon=br_flag)
        existing_nums = [
            str(r[0])
            for r in session.query(DocumentCommercial.numero)
            .filter(DocumentCommercial.societe_id == societe_id, DocumentCommercial.numero.like(f"{pref_full}%"))
            .all()
        ]
        return generer_prochain_numero(
            session, societe_id, nat, existing_nums, exercice,
            mois=mois, depot_id=depot_id, caisse_id=caisse_id, is_brouillon=br_flag,
        )

    # Comportement standard par défaut rétrocompatible (4 chiffres)
    base_pref = DOC_PREFIXES.get((sens.upper(), type_doc.upper()), "DOC")
    pref = f"BR-{base_pref}-{exercice:04d}-" if br_flag else f"{base_pref}-{exercice:04d}-"
    existing_set: set[str] = {
        str(r[0])
        for r in session.query(DocumentCommercial.numero)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.numero.like(f"{pref}%"),
        )
        .all()
    }
    seq = len(existing_set) + 1
    while True:
        cand = f"{pref}{seq:04d}"
        if cand not in existing_set:
            return cand
        seq += 1


def _assert_document_modifiable(session: Any, doc: Any) -> None:
    """Garantit qu'un document validé ou déclaré ne peut jamais être modifié ni supprimé."""
    from models import DeclarationMensuelle, StatutDeclaration

    st = str(doc.statut or "").upper()
    if st != "BROUILLON":
        raise ValueError(
            f"Le document « {doc.numero} » est au statut {st} : toute modification ou suppression est interdite. "
            + ("Créez une Facture d'Avoir pour corriger." if str(doc.type_doc).upper() == "FACTURE" else "")
        )
    if doc.facture_vente_id is not None or doc.facture_achat_id is not None:
        raise ValueError(f"Le document « {doc.numero} » est déjà lié à une facture déclarée : modification interdite.")
    if doc.declaration_id is not None:
        dm: Any = session.get(DeclarationMensuelle, int(doc.declaration_id))
        if dm is not None and dm.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            raise ValueError(f"La déclaration mensuelle associée est {dm.statut.value} : modification interdite.")


def parser_pieces_jointes_ligne(raw: Any) -> list[dict[str, str]]:
    """Normalise les pièces jointes d'une ligne article en liste `[{'nom': ..., 'chemin': ...}]`."""
    if not raw:
        return []
    items: Any = raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        try:
            items = json.loads(s)
        except Exception:
            items = [s]
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, (list, tuple)):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in items:
        if isinstance(it, str):
            ch = it.strip()
            nm = os.path.basename(ch) if ch else ""
        elif isinstance(it, dict):
            ch = str(it.get("chemin") or it.get("path") or "").strip()
            nm = str(it.get("nom") or it.get("name") or (os.path.basename(ch) if ch else "")).strip()
        else:
            continue
        if not ch or ch in seen:
            continue
        seen.add(ch)
        out.append({"nom": nm or os.path.basename(ch), "chemin": ch})
    return out


def _normaliser_pieces_jointes_ligne(lg: dict[str, Any]) -> Optional[str]:
    raw = lg.get("pieces_jointes")
    if raw is None:
        raw = lg.get("pieces_jointes_json")
    if raw is None and lg.get("piece_jointe_path"):
        raw = [str(lg.get("piece_jointe_path"))]
    lst = parser_pieces_jointes_ligne(raw)
    return json.dumps(lst, ensure_ascii=False) if lst else None


def creer_suspension_tiers(
    session: Any,
    societe_id: int,
    tiers_id: int,
    numero_autorisation: str,
    date_delivrance: str,
    date_debut: str,
    date_expiration: str,
    type_exoneration: str = "GENERALE",
    suspend_tva: bool = True,
    suspend_fodec: bool = True,
    plafond_ht: Optional[float] = None,
    bureau_controle: str = "",
    document_path: str = "",
    notes: str = "",
) -> Any:
    """Enregistre une attestation / autorisation de suspension de TVA et/ou FODEC pour un Tiers."""
    from models import SuspensionTiers

    num = (numero_autorisation or "").strip()
    if not num:
        raise ValueError("Le numéro d'autorisation / attestation de suspension est obligatoire.")
    if not suspend_tva and not suspend_fodec:
        raise ValueError("Cochez au moins une exonération (TVA et/ou FODEC).")
    dt_del = _parse_iso_date(date_delivrance).isoformat()
    dt_deb = _parse_iso_date(date_debut).isoformat()
    dt_exp = _parse_iso_date(date_expiration).isoformat()
    if dt_exp < dt_deb:
        raise ValueError("La date d'expiration doit être postérieure ou égale à la date de début de validité.")

    doc_p = (document_path or "").strip() or None
    doc_n = os.path.basename(doc_p) if doc_p else None
    susp: Any = SuspensionTiers(
        societe_id=societe_id,
        tiers_id=tiers_id,
        numero_autorisation=num,
        type_exoneration=(type_exoneration or "GENERALE").strip().upper(),
        date_delivrance=dt_del,
        date_debut=dt_deb,
        date_expiration=dt_exp,
        suspend_tva=bool(suspend_tva),
        suspend_fodec=bool(suspend_fodec),
        plafond_ht=float(plafond_ht) if plafond_ht is not None and float(plafond_ht) > 0 else None,
        bureau_controle=(bureau_controle or "").strip() or None,
        document_path=doc_p,
        document_nom=doc_n,
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(susp)
    session.flush()
    return susp


def statut_validite_suspension(susp: Any, date_ref: Optional[str] = None) -> dict[str, Any]:
    """Calcule le statut de validité d'une attestation de suspension à `date_ref` (défaut : aujourd'hui)."""
    ref_d = _parse_iso_date(date_ref) if date_ref else date.today()
    if not getattr(susp, "actif", True):
        return {"statut": "INACTIVE", "jours_restants": 0, "est_valide": False}
    deb_d = _parse_iso_date(getattr(susp, "date_debut", None))
    exp_d = _parse_iso_date(getattr(susp, "date_expiration", None))
    jours = (exp_d - ref_d).days
    if ref_d < deb_d:
        return {"statut": "FUTURE", "jours_restants": jours, "est_valide": False}
    if ref_d > exp_d:
        return {"statut": "EXPIREE", "jours_restants": jours, "est_valide": False}
    if jours <= 30:
        return {"statut": "EXPIRE_BIENTOT", "jours_restants": jours, "est_valide": True}
    return {"statut": "VALIDE", "jours_restants": jours, "est_valide": True}


def get_suspension_valide_tiers(
    session: Any,
    societe_id: int,
    tiers_id: int,
    date_doc: Optional[str] = None,
) -> Optional[Any]:
    """Retourne l'attestation de suspension active et valide à `date_doc` pour ce Tiers (sinon `None`)."""
    from models import SuspensionTiers

    dt_s = _parse_iso_date(date_doc).isoformat()
    rows: list[Any] = (
        session.query(SuspensionTiers)
        .filter(
            SuspensionTiers.societe_id == societe_id,
            SuspensionTiers.tiers_id == tiers_id,
            SuspensionTiers.actif == True,  # noqa: E712
            SuspensionTiers.date_debut <= dt_s,
            SuspensionTiers.date_expiration >= dt_s,
        )
        .order_by(SuspensionTiers.date_expiration.desc(), SuspensionTiers.id.desc())
        .all()
    )
    return rows[0] if rows else None


def lister_suspensions_tiers(
    session: Any,
    societe_id: int,
    tiers_id: int,
    date_ref: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Liste toutes les attestations de suspension d'un Tiers avec leur statut de validité."""
    from models import SuspensionTiers

    rows: list[Any] = (
        session.query(SuspensionTiers)
        .filter_by(societe_id=societe_id, tiers_id=tiers_id)
        .order_by(SuspensionTiers.date_expiration.desc(), SuspensionTiers.id.desc())
        .all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        st = statut_validite_suspension(r, date_ref=date_ref)
        out.append({
            "id": int(r.id),
            "numero_autorisation": str(r.numero_autorisation or ""),
            "type_exoneration": str(r.type_exoneration or "GENERALE"),
            "date_delivrance": str(r.date_delivrance or ""),
            "date_debut": str(r.date_debut or ""),
            "date_expiration": str(r.date_expiration or ""),
            "suspend_tva": bool(r.suspend_tva),
            "suspend_fodec": bool(r.suspend_fodec),
            "plafond_ht": float(r.plafond_ht) if r.plafond_ht is not None else None,
            "bureau_controle": str(r.bureau_controle or ""),
            "document_path": str(r.document_path or ""),
            "document_nom": str(r.document_nom or ""),
            "actif": bool(r.actif),
            "notes": str(r.notes or ""),
            **st,
        })
    return out


def _calculer_lignes_et_totaux(
    session: Any,
    societe_id: int,
    lignes_in: list[dict[str, Any]],
    regime_tva: str = "LOCAL",
    timbre: float = 0.0,
    suspend_tva: Optional[bool] = None,
    suspend_fodec: Optional[bool] = None,
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Calcule les montants exacts en `Decimal` (3 décimales DT) : Remise, FODEC, TVA sur (HT+FODEC), Timbre, Marge."""
    from models import Article

    reg = (regime_tva or "LOCAL").strip().upper()
    exo_tva = (reg == "EXPORT") or (reg == "SUSPENSION" and (True if suspend_tva is None else suspend_tva))
    exo_fodec = (reg == "EXPORT") or (reg == "SUSPENSION" and (True if suspend_fodec is None else suspend_fodec))
    exonere = reg in ("EXPORT", "SUSPENSION")

    clean_lignes: list[dict[str, Any]] = []
    tot_brut = Decimal("0")
    tot_rem = Decimal("0")
    tot_ht = Decimal("0")
    tot_fodec = Decimal("0")
    tot_tva = Decimal("0")
    tot_marge = Decimal("0")

    for idx, lg in enumerate(lignes_in or [], start=1):
        qte = _d(lg.get("quantite") or 0)
        if qte <= 0:
            continue
        aid = lg.get("article_id")
        art: Any = (
            session.query(Article).filter_by(id=int(aid), societe_id=societe_id).first()
            if aid is not None
            else None
        )
        pu = _d(lg.get("prix_unitaire_ht") if lg.get("prix_unitaire_ht") is not None else (art.prix_vente_ht if art else 0))
        rem_pct = max(Decimal("0"), min(Decimal("100"), _d(lg.get("remise_pct") or 0)))
        t_tva = Decimal("0") if exo_tva else _d(lg.get("taux_tva") if lg.get("taux_tva") is not None else (art.taux_tva if art else 19))
        t_fod = Decimal("0") if exo_fodec else _d(lg.get("taux_fodec") if lg.get("taux_fodec") is not None else ((art.taux_fodec if art and art.soumis_fodec else 0)))

        brut = qte * pu
        rem = brut * rem_pct / Decimal("100")
        net_ht = brut - rem
        fodec = net_ht * t_fod / Decimal("100")
        base_tva = net_ht + fodec
        tva = base_tva * t_tva / Decimal("100")
        ttc = base_tva + tva

        cump_u = Decimal("0")
        if art is not None:
            stk = get_stock_article_global(session, societe_id, int(art.id))
            cump_u = _d(stk["cump"] or art.cump or art.prix_achat_ht or 0)
        marge_lg = net_ht - (qte * cump_u)

        tot_brut += brut
        tot_rem += rem
        tot_ht += net_ht
        tot_fodec += fodec
        tot_tva += tva
        tot_marge += marge_lg

        clean_lignes.append({
            "ordre": idx,
            "article_id": int(art.id) if art is not None else None,
            "reference": str(lg.get("reference") or (art.reference if art else "") or "").strip() or None,
            "designation": str(lg.get("designation") or (art.designation if art else "Article")).strip(),
            "unite": str(lg.get("unite") or (art.unite if art else "PCE")).strip(),
            "quantite": _r4(qte),
            "prix_unitaire_ht": _r3(pu),
            "remise_pct": float(rem_pct),
            "taux_tva": float(t_tva),
            "taux_fodec": float(t_fod),
            "tva_non_deductible": bool(lg.get("tva_non_deductible", False)),
            "cout_cump_unitaire": _r3(cump_u),
            "total_ht": _r3(net_ht),
            "total_fodec": _r3(fodec),
            "total_tva": _r3(tva),
            "total_ttc": _r3(ttc),
            "numero_lot": str(lg.get("numero_lot") or "").strip() or None,
            "pieces_jointes_json": _normaliser_pieces_jointes_ligne(lg),
        })

    if not clean_lignes:
        raise ValueError("Le document commercial doit contenir au moins une ligne avec une quantité > 0.")

    timb_d = Decimal("0") if exonere else max(Decimal("0"), _d(timbre))
    tot_ttc = tot_ht + tot_fodec + tot_tva + timb_d
    totaux = {
        "total_brut_ht": _r3(tot_brut),
        "total_remise": _r3(tot_rem),
        "total_ht": _r3(tot_ht),
        "total_fodec": _r3(tot_fodec),
        "total_tva": _r3(tot_tva),
        "timbre": _r3(timb_d),
        "total_ttc": _r3(tot_ttc),
        "net_a_payer": _r3(tot_ttc),
        "marge_estimee_ht": _r3(tot_marge),
    }
    return clean_lignes, totaux


def creer_document_commercial(
    session: Any,
    societe_id: int,
    sens: str,
    type_doc: str,
    date_doc: Optional[str],
    tiers_id: Optional[int],
    tiers_nom: str,
    lignes: list[dict[str, Any]],
    depot_id: Optional[int] = None,
    commercial_id: Optional[int] = None,
    regime_tva: str = "LOCAL",
    timbre: Optional[float] = None,
    date_validite: Optional[str] = None,
    date_echeance: Optional[str] = None,
    date_livraison_souhaitee: Optional[str] = None,
    date_livraison_planifiee: Optional[str] = None,
    date_livraison_effective: Optional[str] = None,
    chauffeur_nom: str = "",
    camion_immatriculation: str = "",
    adresse_livraison: str = "",
    tiers_mf: str = "",
    num_autorisation_suspension: str = "",
    date_autorisation_suspension: str = "",
    date_expiration_suspension: str = "",
    suspension_tiers_id: Optional[int] = None,
    suspend_tva: Optional[bool] = None,
    suspend_fodec: Optional[bool] = None,
    type_avoir: Optional[str] = None,
    source_doc_id: Optional[int] = None,
    source_doc_ids: Optional[list[int]] = None,
    stock_mouvemente: bool = False,
    notes: str = "",
) -> Any:
    """Crée un document commercial (Devis, BC, BL/BR, Facture, Avoir) en statut `BROUILLON`."""
    from models import DocumentCommercial, LigneDocumentCommercial, SuspensionTiers, Tiers

    s_norm = (sens or "VENTE").strip().upper()
    t_norm = (type_doc or "DEVIS").strip().upper()
    dt_obj = _parse_iso_date(date_doc)
    ex = dt_obj.year
    dep_id = depot_id or int(ensure_default_depot(session, societe_id).id)

    reg_norm = (regime_tva or "LOCAL").strip().upper()
    num_susp_eff = (num_autorisation_suspension or "").strip()
    dt_susp_eff = (date_autorisation_suspension or "").strip()[:10]
    dt_exp_eff = (date_expiration_suspension or "").strip()[:10]
    susp_id_eff = suspension_tiers_id
    susp_tva_eff = suspend_tva
    susp_fod_eff = suspend_fodec

    # Contrôle et auto-résolution de l'attestation de suspension TVA / FODEC
    if susp_id_eff is not None:
        susp_obj: Any = session.query(SuspensionTiers).filter_by(id=susp_id_eff, societe_id=societe_id).first()
        if susp_obj is None:
            raise ValueError("Attestation de suspension TVA/FODEC introuvable.")
        st_v = statut_validite_suspension(susp_obj, date_ref=dt_obj.isoformat())
        if not st_v["est_valide"]:
            raise ValueError(
                f"Attestation de suspension « {susp_obj.numero_autorisation} » non valide au {dt_obj.isoformat()} "
                f"(Statut : {st_v['statut']}, valable du {susp_obj.date_debut} au {susp_obj.date_expiration})."
            )
        reg_norm = "SUSPENSION"
        num_susp_eff = str(susp_obj.numero_autorisation or "")
        dt_susp_eff = str(susp_obj.date_delivrance or "")
        dt_exp_eff = str(susp_obj.date_expiration or "")
        susp_tva_eff = bool(susp_obj.suspend_tva)
        susp_fod_eff = bool(susp_obj.suspend_fodec)
    elif reg_norm == "SUSPENSION" and dt_exp_eff and dt_exp_eff < dt_obj.isoformat():
        raise ValueError(
            f"L'attestation de suspension « {num_susp_eff} » a expiré le {dt_exp_eff} (date document : {dt_obj.isoformat()})."
        )

    mf_eff = (tiers_mf or "").strip()
    nom_eff = (tiers_nom or "").strip()
    adr_liv_eff = (adresse_livraison or "").strip()
    comm_id_eff = commercial_id
    if tiers_id is not None:
        t_obj: Any = session.get(Tiers, tiers_id)
        if t_obj is not None:
            if not nom_eff:
                nom_eff = str(getattr(t_obj, "nom", None) or getattr(t_obj, "raison_sociale", None) or "")
            if not mf_eff:
                mf_eff = str(getattr(t_obj, "identifiant_fiscal", None) or getattr(t_obj, "matricule_fiscal", None) or "")
            if not adr_liv_eff:
                adr_liv_eff = str(getattr(t_obj, "adresse", None) or "").strip()
            if comm_id_eff is None and s_norm == "VENTE" and getattr(t_obj, "commercial_id", None) is not None:
                comm_id_eff = int(t_obj.commercial_id)

    # Timbre 1.000 DT par défaut sur facture locale uniquement
    if timbre is None:
        timbre_eff = 1.0 if (t_norm == "FACTURE" and reg_norm == "LOCAL") else 0.0
    else:
        timbre_eff = float(timbre)

    clean_lignes, totaux = _calculer_lignes_et_totaux(
        session, societe_id, lignes, regime_tva=reg_norm, timbre=timbre_eff,
        suspend_tva=susp_tva_eff, suspend_fodec=susp_fod_eff,
    )
    num = _next_doc_numero(
        session, societe_id, s_norm, t_norm, ex,
        is_brouillon=True, depot_id=dep_id, mois=dt_obj.month,
    )

    doc = DocumentCommercial(
        societe_id=societe_id,
        sens=s_norm,
        type_doc=t_norm,
        numero=num,
        date_doc=dt_obj.isoformat(),
        date_validite=(date_validite or "").strip()[:10] or None,
        date_echeance=(date_echeance or "").strip()[:10] or None,
        date_livraison_souhaitee=(date_livraison_souhaitee or "").strip()[:10] or None,
        date_livraison_planifiee=(date_livraison_planifiee or "").strip()[:10] or None,
        date_livraison_effective=(date_livraison_effective or "").strip()[:10] or None,
        chauffeur_nom=(chauffeur_nom or "").strip() or None,
        camion_immatriculation=(camion_immatriculation or "").strip() or None,
        adresse_livraison=adr_liv_eff or None,
        exercice=ex,
        depot_id=dep_id,
        commercial_id=comm_id_eff,
        tiers_id=tiers_id,
        tiers_nom=nom_eff or ("Client" if s_norm == "VENTE" else "Fournisseur"),
        tiers_mf=mf_eff or None,
        statut="BROUILLON",
        source_doc_id=source_doc_id,
        source_doc_ids_json=json.dumps(source_doc_ids) if source_doc_ids else None,
        stock_mouvemente=bool(stock_mouvemente),
        type_avoir=(type_avoir or ("RETOUR_STOCK" if t_norm == "AVOIR" else None)),
        regime_tva=reg_norm,
        num_autorisation_suspension=num_susp_eff or None,
        date_autorisation_suspension=dt_susp_eff or None,
        date_expiration_suspension=dt_exp_eff or None,
        suspension_tiers_id=susp_id_eff,
        suspend_tva=bool(susp_tva_eff) if susp_tva_eff is not None else (reg_norm == "SUSPENSION"),
        suspend_fodec=bool(susp_fod_eff) if susp_fod_eff is not None else (reg_norm == "SUSPENSION"),
        notes=(notes or "").strip() or None,
        **totaux,
    )
    session.add(doc)
    session.flush()

    for lg in clean_lignes:
        session.add(LigneDocumentCommercial(document_id=doc.id, societe_id=societe_id, **lg))
    session.flush()
    return doc


def modifier_document_brouillon(
    session: Any,
    societe_id: int,
    doc_id: int,
    lignes: list[dict[str, Any]],
    date_doc: Optional[str] = None,
    tiers_id: Optional[int] = None,
    tiers_nom: Optional[str] = None,
    regime_tva: Optional[str] = None,
    timbre: Optional[float] = None,
    depot_id: Optional[int] = None,
    commercial_id: Optional[int] = None,
    date_livraison_souhaitee: Optional[str] = None,
    date_livraison_planifiee: Optional[str] = None,
    date_livraison_effective: Optional[str] = None,
    chauffeur_nom: Optional[str] = None,
    camion_immatriculation: Optional[str] = None,
    adresse_livraison: Optional[str] = None,
    notes: Optional[str] = None,
) -> Any:
    """Modifie un document commercial en statut `BROUILLON` (refuse tout document validé/déclaré)."""
    from models import DocumentCommercial, LigneDocumentCommercial

    doc: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")
    _assert_document_modifiable(session, doc)

    # Si ce BC possède déjà des OF actifs, une autorisation du Responsable Production est obligatoire !
    demande_autorisee: Any = None
    if str(doc.type_doc or "").upper() == "BC":
        ofs_lies = verifier_bc_a_des_of_actifs(session, societe_id, doc_id)
        if ofs_lies:
            from models import DemandeModificationBC
            demande_autorisee = (
                session.query(DemandeModificationBC)
                .filter_by(societe_id=societe_id, bc_document_id=doc_id, statut="AUTORISEE")
                .order_by(DemandeModificationBC.id.desc())
                .first()
            )
            if demande_autorisee is None:
                nums_of = ", ".join(str(o.numero) for o in ofs_lies)
                raise ValueError(
                    f"Modification bloquée : le BC « {doc.numero} » est déjà rattaché aux OF ({nums_of}). "
                    "Une autorisation écrite du Responsable Production est obligatoire."
                )

    if date_doc is not None:
        dt_o = _parse_iso_date(date_doc)
        doc.date_doc = dt_o.isoformat()
        doc.exercice = dt_o.year
    if tiers_id is not None:
        doc.tiers_id = tiers_id
    if tiers_nom is not None:
        doc.tiers_nom = tiers_nom.strip()
    if regime_tva is not None:
        doc.regime_tva = regime_tva.strip().upper()
    if depot_id is not None:
        doc.depot_id = depot_id
    if commercial_id is not None:
        doc.commercial_id = commercial_id
    if date_livraison_souhaitee is not None:
        doc.date_livraison_souhaitee = date_livraison_souhaitee.strip()[:10] or None
    if date_livraison_planifiee is not None:
        doc.date_livraison_planifiee = date_livraison_planifiee.strip()[:10] or None
    if date_livraison_effective is not None:
        doc.date_livraison_effective = date_livraison_effective.strip()[:10] or None
    if chauffeur_nom is not None:
        doc.chauffeur_nom = chauffeur_nom.strip() or None
    if camion_immatriculation is not None:
        doc.camion_immatriculation = camion_immatriculation.strip() or None
    if adresse_livraison is not None:
        doc.adresse_livraison = adresse_livraison.strip() or None
    if notes is not None:
        doc.notes = notes.strip() or None

    timb_eff = float(timbre) if timbre is not None else float(doc.timbre or 0.0)
    clean_lignes, totaux = _calculer_lignes_et_totaux(
        session, societe_id, lignes, regime_tva=str(doc.regime_tva or "LOCAL"), timbre=timb_eff
    )

    # Protection du reliquat non livré : si le BC a déjà des quantités livrées,
    # interdire de supprimer un article déjà livré ou de descendre sous `quantite_livree`,
    # et préserver `quantite_livree` sur les nouvelles lignes.
    old_lignes: list[Any] = (
        session.query(LigneDocumentCommercial)
        .filter_by(document_id=doc.id, societe_id=societe_id)
        .all()
    )
    livree_par_key: dict[tuple[Optional[int], str], float] = {}
    label_par_key: dict[tuple[Optional[int], str], str] = {}
    for olg in old_lignes:
        ql = round(float(olg.quantite_livree or 0.0), 4)
        if ql <= 0.0001:
            continue
        k_lg = (int(olg.article_id), "") if olg.article_id is not None else (None, str(olg.designation or "").strip().lower())
        livree_par_key[k_lg] = round(livree_par_key.get(k_lg, 0.0) + ql, 4)
        label_par_key[k_lg] = str(olg.designation or f"Article #{olg.article_id}")

    if livree_par_key:
        new_q_par_key: dict[tuple[Optional[int], str], float] = {}
        for nlg in clean_lignes:
            aid_n = nlg.get("article_id")
            k_n = (int(aid_n), "") if aid_n is not None else (None, str(nlg.get("designation") or "").strip().lower())
            new_q_par_key[k_n] = round(new_q_par_key.get(k_n, 0.0) + float(nlg.get("quantite") or 0.0), 4)
        for k_liv, q_liv in livree_par_key.items():
            q_new = new_q_par_key.get(k_liv, 0.0)
            if q_new + 0.0001 < q_liv:
                lbl = label_par_key.get(k_liv, "Article")
                raise ValueError(
                    f"Modification refusée : « {lbl} » a déjà {q_liv:g} unité(s) livrée(s). "
                    f"Seul le reliquat non livré est modifiable (nouvelle quantité demandée : {q_new:g})."
                )

    for k, v in totaux.items():
        setattr(doc, k, v)

    session.query(LigneDocumentCommercial).filter_by(document_id=doc.id).delete()
    session.flush()
    reste_liv_a_affecter = dict(livree_par_key)
    for lg in clean_lignes:
        aid_n = lg.get("article_id")
        k_n = (int(aid_n), "") if aid_n is not None else (None, str(lg.get("designation") or "").strip().lower())
        q_lg = float(lg.get("quantite") or 0.0)
        q_liv_affect = 0.0
        if reste_liv_a_affecter.get(k_n, 0.0) > 0.0001:
            q_liv_affect = round(min(q_lg, reste_liv_a_affecter[k_n]), 4)
            reste_liv_a_affecter[k_n] = round(reste_liv_a_affecter[k_n] - q_liv_affect, 4)
        session.add(LigneDocumentCommercial(
            document_id=doc.id, societe_id=societe_id, quantite_livree=q_liv_affect, **lg
        ))
    if demande_autorisee is not None:
        demande_autorisee.statut = "APPLIQUEE"
    session.flush()
    return doc


def supprimer_document_brouillon(session: Any, societe_id: int, doc_id: int) -> None:
    """Supprime un document commercial uniquement s'il est en `BROUILLON` et non lié à une déclaration."""
    from models import DocumentCommercial, LigneDocumentCommercial

    doc: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")
    _assert_document_modifiable(session, doc)
    has_livree = any(
        float(lg.quantite_livree or 0.0) > 0.0001
        for lg in session.query(LigneDocumentCommercial).filter_by(document_id=doc.id, societe_id=societe_id).all()
    )
    if has_livree:
        raise ValueError(
            f"Suppression interdite : le document « {doc.numero} » a déjà fait l'objet d'une livraison partielle ou totale."
        )

    # Si ce BC possède déjà des OF actifs, une autorisation du Responsable Production est obligatoire !
    demande_autorisee: Any = None
    if str(doc.type_doc or "").upper() == "BC":
        ofs_lies = verifier_bc_a_des_of_actifs(session, societe_id, doc_id)
        if ofs_lies:
            from models import DemandeModificationBC
            demande_autorisee = (
                session.query(DemandeModificationBC)
                .filter_by(societe_id=societe_id, bc_document_id=doc_id, statut="AUTORISEE")
                .order_by(DemandeModificationBC.id.desc())
                .first()
            )
            if demande_autorisee is None:
                nums_of = ", ".join(str(o.numero) for o in ofs_lies)
                raise ValueError(
                    f"Modification bloquée : le BC « {doc.numero} » est déjà rattaché aux OF ({nums_of}). "
                    "Une autorisation écrite du Responsable Production est obligatoire."
                )
    session.delete(doc)
    session.flush()


def verifier_encours_et_recouvrement_client(
    session: Any,
    societe_id: int,
    tiers_id: Optional[int],
    tiers_nom: str = "",
) -> dict[str, Any]:
    """Calcule l'encours client impayé et détecte la présence de dossiers ouverts dans Recouvrement & Contentieux."""
    from models import DossierRecouvrement, FactureVente

    encours = Decimal("0")
    nb_imp = 0
    q_fv = session.query(FactureVente).filter_by(societe_id=societe_id)
    if tiers_id is not None:
        q_fv = q_fv.filter(FactureVente.client_tiers_id == tiers_id)
    elif tiers_nom:
        q_fv = q_fv.filter(FactureVente.client == tiers_nom)
    else:
        return {"encours_impaye": 0.0, "nb_factures_impayees": 0, "nb_dossiers_recouvrement": 0, "alerte": False}

    for fv in q_fv.all():
        reste = _d(fv.total_ttc) - _d(fv.montant_paye)
        if reste > Decimal("0.005"):
            encours += reste
            nb_imp += 1

    nb_rec = 0
    if tiers_id is not None:
        nb_rec = (
            session.query(DossierRecouvrement.id)
            .filter(
                DossierRecouvrement.societe_id == societe_id,
                DossierRecouvrement.debiteur_tiers_id == tiers_id,
                DossierRecouvrement.statut.notin_(("RECOUVRE", "CLOTURE", "IRRECOUVRABLE")),
            )
            .count()
        )
    return {
        "encours_impaye": _r3(encours),
        "nb_factures_impayees": nb_imp,
        "nb_dossiers_recouvrement": nb_rec,
        "alerte": nb_rec > 0 or encours > Decimal("0"),
    }


def _get_or_create_open_declaration(session: Any, societe_id: int, dt_obj: date) -> Any:
    """Retourne la `DeclarationMensuelle` ouverte du mois (crée en BROUILLON si absente, lève si verrouillée)."""
    from comptabilite_engine import est_exercice_cloture
    from models import DeclarationMensuelle, StatutDeclaration

    if est_exercice_cloture(session, societe_id, dt_obj.year):
        raise ValueError(
            f"L'exercice comptable {dt_obj.year} est clôturé : impossible de valider une facture sur cette période."
        )
    decl: Any = (
        session.query(DeclarationMensuelle)
        .filter_by(societe_id=societe_id, annee=dt_obj.year, mois=dt_obj.month)
        .order_by(DeclarationMensuelle.id.asc())
        .first()
    )
    if decl is not None:
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            raise ValueError(
                f"La déclaration mensuelle {dt_obj.month:02d}/{dt_obj.year} est déjà {decl.statut.value} : "
                "impossible d'y valider une facture. Saisissez la facture sur une période ouverte ou créez une rectificative."
            )
        return decl

    decl = DeclarationMensuelle(
        societe_id=societe_id,
        mois=dt_obj.month,
        annee=dt_obj.year,
        statut=StatutDeclaration.BROUILLON,
    )
    session.add(decl)
    session.flush()
    return decl


def _ventilations_tva(doc: Any) -> dict[str, float]:
    """Ventile les bases & TVA par taux (19 %, 13 %, 7 %) + flags TVA non déductible."""
    b19 = t19 = b13 = t13 = b7 = t7 = Decimal("0")
    nd19 = nd13 = nd7 = False
    for lg in (doc.lignes or []):
        tx = round(float(lg.taux_tva or 0.0), 2)
        base = _d(lg.total_ht) + _d(lg.total_fodec)
        tva = _d(lg.total_tva)
        is_nd = bool(lg.tva_non_deductible)
        if abs(tx - 19.0) < 0.2:
            b19 += base
            t19 += tva
            nd19 = nd19 or is_nd
        elif abs(tx - 13.0) < 0.2:
            b13 += base
            t13 += tva
            nd13 = nd13 or is_nd
        elif abs(tx - 7.0) < 0.2:
            b7 += base
            t7 += tva
            nd7 = nd7 or is_nd
    return {
        "b19": _r3(b19), "t19": _r3(t19), "nd19": nd19,
        "b13": _r3(b13), "t13": _r3(t13), "nd13": nd13,
        "b7": _r3(b7), "t7": _r3(t7), "nd7": nd7,
    }


def _creer_facture_dgi_depuis_document(session: Any, doc: Any) -> None:
    """Pont natif : crée la `FactureVente` ou `FactureAchat` dans la `DeclarationMensuelle` du mois."""
    from models import FactureAchat, FactureVente

    dt_obj = _parse_iso_date(doc.date_doc)
    decl = _get_or_create_open_declaration(session, int(doc.societe_id), dt_obj)
    vent = _ventilations_tva(doc)
    is_avoir = str(doc.type_doc).upper() == "AVOIR"
    reg = str(doc.regime_tva or "LOCAL").upper()

    if str(doc.sens).upper() == "VENTE":
        tv_mode = "export" if reg == "EXPORT" else ("suspension" if reg == "SUSPENSION" else "normal")
        fv = FactureVente(
            declaration_id=decl.id,
            societe_id=doc.societe_id,
            facture_numero=doc.numero,
            date_facture=datetime(dt_obj.year, dt_obj.month, dt_obj.day),
            client=doc.tiers_nom,
            client_tiers_id=doc.tiers_id,
            type_facture="Avoir" if is_avoir else "Normal",
            type_vente=tv_mode,
            base_vente_sp=float(doc.total_ht) if tv_mode != "normal" else 0.0,
            base_19=vent["b19"],
            tva_19=vent["t19"],
            base_13=vent["b13"],
            tva_13=vent["t13"],
            base_7=vent["b7"],
            tva_7=vent["t7"],
            total_ht=float(doc.total_ht),
            fodec=float(doc.total_fodec),
            total_tva=float(doc.total_tva),
            timbre=float(doc.timbre),
            total_ttc=float(doc.total_ttc),
            montant_paye=float(doc.montant_paye or 0.0),
            date_echeance=_parse_iso_date(doc.date_echeance) if doc.date_echeance else None,
        )
        session.add(fv)
        session.flush()
        doc.facture_vente_id = fv.id
        doc.declaration_id = decl.id
    else:
        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=doc.societe_id,
            facture_numero=doc.numero,
            date_facture=datetime(dt_obj.year, dt_obj.month, dt_obj.day),
            fournisseur=doc.tiers_nom,
            fournisseur_tiers_id=doc.tiers_id,
            type_facture="Avoir" if is_avoir else "Normal",
            base_19=vent["b19"],
            tva_19=vent["t19"],
            tva_19_non_ded=bool(vent["nd19"]),
            base_13=vent["b13"],
            tva_13=vent["t13"],
            tva_13_non_ded=bool(vent["nd13"]),
            base_7=vent["b7"],
            tva_7=vent["t7"],
            tva_7_non_ded=bool(vent["nd7"]),
            total_ht=float(doc.total_ht),
            total_tva=float(doc.total_tva),
            timbre=float(doc.timbre),
            total_ttc=float(doc.total_ttc),
            montant_paye=float(doc.montant_paye or 0.0),
            date_echeance=_parse_iso_date(doc.date_echeance) if doc.date_echeance else None,
        )
        session.add(fa)
        session.flush()
        doc.facture_achat_id = fa.id
        doc.declaration_id = decl.id


def valider_document_commercial(
    session: Any,
    societe_id: int,
    doc_id: int,
    allow_negative_stock: bool = False,
    verifier_paiement_livraison: Optional[bool] = None,
) -> Any:
    """Valide un document commercial :
      • BC Vente -> réserve le stock
      • BL Vente -> sort le stock (anti-double-déstockage) et libère la réservation BC
      • BR Achat -> entre le stock (recalcul CUMP)
      • FACTURE / AVOIR -> verrouille définitivement, numérotation sans trou, mouvemente stock si pas déjà fait, crée `FactureVente`/`FactureAchat` dans la Déclaration DGI
    """
    from models import DocumentCommercial

    doc: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")
    if str(doc.statut or "").upper() != "BROUILLON":
        raise ValueError(f"Le document « {doc.numero} » est déjà au statut {doc.statut}.")

    # Vérification stricte de la validité de l'exonération / suspension TVA-FODEC avant validation
    if str(doc.regime_tva or "").upper() == "SUSPENSION":
        from models import SuspensionTiers
        if getattr(doc, "suspension_tiers_id", None) is not None:
            s_obj: Any = session.query(SuspensionTiers).filter_by(id=doc.suspension_tiers_id, societe_id=societe_id).first()
            if s_obj is not None:
                sv = statut_validite_suspension(s_obj, date_ref=str(doc.date_doc or ""))
                if not sv["est_valide"]:
                    raise ValueError(
                        f"Validation refusée : l'attestation de suspension « {s_obj.numero_autorisation} » "
                        f"n'est pas valide à la date du document ({doc.date_doc}, statut={sv['statut']})."
                    )
        elif getattr(doc, "date_expiration_suspension", None) and str(doc.date_expiration_suspension) < str(doc.date_doc or ""):
            raise ValueError(
                f"Validation refusée : l'attestation de suspension « {doc.num_autorisation_suspension} » a expiré le {doc.date_expiration_suspension}."
            )

    sens = str(doc.sens or "VENTE").upper()
    tdoc = str(doc.type_doc or "DEVIS").upper()
    dep_id = int(doc.depot_id or ensure_default_depot(session, societe_id).id)

    # 1. Numéro définitif sans trou pour Facture / Avoir
    if tdoc in ("FACTURE", "AVOIR"):
        dt_val_o = _parse_iso_date(doc.date_doc)
        doc.numero = _next_doc_numero(
            session, societe_id, sens, tdoc, int(doc.exercice),
            is_brouillon=False, depot_id=dep_id, mois=dt_val_o.month,
        )
        # Vérifie la période DGI/Comptabilité AVANT de bouger le stock !
        _get_or_create_open_declaration(session, societe_id, dt_val_o)

    # 2. Mouvements de stock selon le type de document
    if sens == "VENTE" and tdoc == "BC":
        from commercial_avance_engine import verifier_plafond_credit_client
        chk_cr = verifier_plafond_credit_client(session, societe_id, doc)
        if not chk_cr["autorise"]:
            raise ValueError(str(chk_cr["raison"]))
        for lg in (doc.lignes or []):
            if lg.article_id is not None:
                reserver_stock(session, societe_id, int(lg.article_id), dep_id, float(lg.quantite))
        # Synchronisation automatique des OF rattachés si ce BC a déjà des OF actifs
        doc._sync_of_result = synchroniser_of_depuis_bc_modifie(session, societe_id, int(doc.id))

    elif sens == "VENTE" and tdoc == "BL" and not doc.stock_mouvemente:
        from commercial_avance_engine import verifier_plafond_credit_client
        chk_cr_bl = verifier_plafond_credit_client(session, societe_id, doc)
        if not chk_cr_bl["autorise"]:
            raise ValueError(str(chk_cr_bl["raison"]))
        elig_liv = verifier_eligibilite_livraison(
            session, societe_id, int(doc.id), exiger_paiement_integral=verifier_paiement_livraison
        )
        if not elig_liv["autorise"]:
            raise ValueError(str(elig_liv["raison"]))
        for lg in (doc.lignes or []):
            if lg.article_id is not None:
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="SORTIE_VENTE", quantite=-float(lg.quantite),
                    date_mvt=doc.date_doc, document_id=int(doc.id),
                    numero_lot=lg.numero_lot, commentaire=f"Livraison {doc.numero}",
                    allow_negative=allow_negative_stock,
                )
                if doc.source_doc_id is not None:
                    reserver_stock(session, societe_id, int(lg.article_id), dep_id, -float(lg.quantite))
        doc.stock_mouvemente = True
        dt_eff = str(doc.date_livraison_effective or doc.date_doc or "")[:10]
        doc.date_livraison_effective = dt_eff or None
        if doc.source_doc_id is not None:
            bc_parent: Any = session.get(DocumentCommercial, int(doc.source_doc_id))
            if bc_parent is not None and dt_eff:
                bc_parent.date_livraison_effective = dt_eff

    elif sens == "ACHAT" and tdoc == "BR" and not doc.stock_mouvemente:
        for lg in (doc.lignes or []):
            if lg.article_id is not None:
                q_u = float(lg.quantite or 1.0)
                cu_net = round(float(lg.total_ht or 0.0) / q_u, 3) if q_u > 0 else float(lg.prix_unitaire_ht or 0.0)
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="ENTREE_ACHAT", quantite=float(lg.quantite),
                    cout_unitaire=cu_net, date_mvt=doc.date_doc, document_id=int(doc.id),
                    numero_lot=lg.numero_lot, commentaire=f"Réception {doc.numero}",
                )
        doc.stock_mouvemente = True
        dt_eff_br = str(doc.date_livraison_effective or doc.date_doc or "")[:10]
        doc.date_livraison_effective = dt_eff_br or None
        if doc.source_doc_id is not None:
            bca_parent: Any = session.get(DocumentCommercial, int(doc.source_doc_id))
            if bca_parent is not None and dt_eff_br:
                bca_parent.date_livraison_effective = dt_eff_br

    elif tdoc == "FACTURE" and not doc.stock_mouvemente:
        # Facturation directe sans BL/BR préalable -> mouvement de stock ici
        for lg in (doc.lignes or []):
            if lg.article_id is None:
                continue
            if sens == "VENTE":
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="SORTIE_VENTE", quantite=-float(lg.quantite),
                    date_mvt=doc.date_doc, document_id=int(doc.id),
                    numero_lot=lg.numero_lot, commentaire=f"Facture directe {doc.numero}",
                    allow_negative=allow_negative_stock,
                )
            else:
                q_u = float(lg.quantite or 1.0)
                cu_net = round(float(lg.total_ht or 0.0) / q_u, 3) if q_u > 0 else float(lg.prix_unitaire_ht or 0.0)
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="ENTREE_ACHAT", quantite=float(lg.quantite),
                    cout_unitaire=cu_net, date_mvt=doc.date_doc, document_id=int(doc.id),
                    numero_lot=lg.numero_lot, commentaire=f"Facture achat directe {doc.numero}",
                )
        doc.stock_mouvemente = True

    elif sens == "VENTE" and tdoc == "RETOUR" and not doc.stock_mouvemente:
        from models import LigneDocumentCommercial

        # 1. Réintégration en stock des quantités retournées par le client
        for lg in (doc.lignes or []):
            if lg.article_id is not None:
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="RETOUR_CLIENT", quantite=float(lg.quantite),
                    cout_unitaire=float(lg.cout_cump_unitaire or 0.0) or None,
                    date_mvt=doc.date_doc, document_id=int(doc.id),
                    numero_lot=lg.numero_lot, commentaire=f"Bon de retour client {doc.numero}",
                )
        doc.stock_mouvemente = True

        # 2. Mise à jour du BL source (empêche de facturer les quantités retournées) + libération reliquat sur le BC parent
        if doc.source_doc_id is not None:
            bl_src: Any = session.get(DocumentCommercial, int(doc.source_doc_id))
            if bl_src is not None and str(bl_src.type_doc or "").upper() == "BL":
                bl_lgs: list[Any] = (
                    session.query(LigneDocumentCommercial)
                    .filter_by(document_id=int(bl_src.id), societe_id=societe_id)
                    .all()
                )
                bc_lgs: list[Any] = []
                bc_src: Any = None
                if bl_src.source_doc_id is not None:
                    bc_src = session.get(DocumentCommercial, int(bl_src.source_doc_id))
                    if bc_src is not None:
                        bc_lgs = (
                            session.query(LigneDocumentCommercial)
                            .filter_by(document_id=int(bc_src.id), societe_id=societe_id)
                            .all()
                        )
                for rlg in (doc.lignes or []):
                    q_ret = round(float(rlg.quantite or 0.0), 4)
                    if q_ret <= 0.0001:
                        continue
                    rem_bl = q_ret
                    for blg in bl_lgs:
                        if rem_bl <= 0.0001:
                            break
                        same_art = (
                            (rlg.article_id is not None and blg.article_id is not None and int(rlg.article_id) == int(blg.article_id))
                            or (rlg.article_id is None and str(rlg.designation or "").strip().lower() == str(blg.designation or "").strip().lower())
                        )
                        if not same_art:
                            continue
                        dispo_bl = max(0.0, round(float(blg.quantite or 0.0) - float(blg.quantite_facturee or 0.0), 4))
                        take_bl = min(rem_bl, dispo_bl)
                        if take_bl > 0.0001:
                            blg.quantite_facturee = round(float(blg.quantite_facturee or 0.0) + take_bl, 4)
                            rem_bl = round(rem_bl - take_bl, 4)
                    rem_bc = q_ret
                    for bclg in bc_lgs:
                        if rem_bc <= 0.0001:
                            break
                        same_art = (
                            (rlg.article_id is not None and bclg.article_id is not None and int(rlg.article_id) == int(bclg.article_id))
                            or (rlg.article_id is None and str(rlg.designation or "").strip().lower() == str(bclg.designation or "").strip().lower())
                        )
                        if not same_art:
                            continue
                        ql_bc = float(bclg.quantite_livree or 0.0)
                        dec_bc = min(rem_bc, ql_bc)
                        if dec_bc > 0.0001:
                            bclg.quantite_livree = max(0.0, round(ql_bc - dec_bc, 4))
                            rem_bc = round(rem_bc - dec_bc, 4)

                if bl_lgs and all(float(b.quantite_facturee or 0.0) + 0.0001 >= float(b.quantite or 0.0) for b in bl_lgs):
                    bl_src.statut = "RETOURNE"
                else:
                    bl_src.statut = "PARTIEL"
                if bc_src is not None and bc_lgs:
                    if all(float(b.quantite_livree or 0.0) <= 0.0001 for b in bc_lgs):
                        bc_src.statut = "VALIDE"
                    elif any(float(b.quantite_livree or 0.0) + 0.0001 < float(b.quantite or 0.0) for b in bc_lgs):
                        bc_src.statut = "PARTIEL"

    elif tdoc == "AVOIR" and str(doc.type_avoir or "RETOUR_STOCK").upper() == "RETOUR_STOCK" and not doc.stock_mouvemente:
        for lg in (doc.lignes or []):
            if lg.article_id is None:
                continue
            if sens == "VENTE":
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="AVOIR_CLIENT", quantite=float(lg.quantite),
                    cout_unitaire=float(lg.cout_cump_unitaire or 0.0) or None,
                    date_mvt=doc.date_doc, document_id=int(doc.id),
                    commentaire=f"Retour avoir client {doc.numero}",
                )
            else:
                enregistrer_mouvement_stock(
                    session, societe_id, int(lg.article_id), dep_id,
                    type_mvt="AVOIR_FOURNISSEUR", quantite=-float(lg.quantite),
                    date_mvt=doc.date_doc, document_id=int(doc.id),
                    commentaire=f"Retour avoir fournisseur {doc.numero}",
                    allow_negative=allow_negative_stock,
                )
        doc.stock_mouvemente = True

    # 3. Pont Déclaration DGI (FactureVente / FactureAchat)
    if tdoc in ("FACTURE", "AVOIR"):
        _creer_facture_dgi_depuis_document(session, doc)

    # Préserver l'état PARTIEL / TRANSFORME si le BC re-validé a déjà des quantités livrées
    if tdoc == "BC":
        from models import LigneDocumentCommercial
        lgs_bc: list[Any] = (
            session.query(LigneDocumentCommercial)
            .filter_by(document_id=int(doc.id), societe_id=societe_id)
            .all()
        )
        if lgs_bc and any(float(lg.quantite_livree or 0.0) > 0.0001 for lg in lgs_bc):
            if all(float(lg.quantite_livree or 0.0) + 0.0001 >= float(lg.quantite or 0.0) for lg in lgs_bc):
                doc.statut = "TRANSFORME"
            else:
                doc.statut = "PARTIEL"
        else:
            doc.statut = "VALIDE"
    else:
        doc.statut = "VALIDE"
    session.flush()
    return doc


def transformer_document(
    session: Any,
    societe_id: int,
    source_doc_id: int,
    target_type_doc: str,
    quantites_partielles: Optional[dict[int, float]] = None,
    type_avoir: str = "RETOUR_STOCK",
    date_doc: Optional[str] = None,
) -> Any:
    """Transforme un document validé vers l'étape suivante (`DEVIS→BC`, `BC→BL/BR`, `BL/BR→FACTURE`, `FACTURE→AVOIR`)."""
    from models import DocumentCommercial

    src: Any = session.query(DocumentCommercial).filter_by(id=source_doc_id, societe_id=societe_id).first()
    if src is None:
        raise ValueError("Document source introuvable.")
    if str(src.statut or "").upper() not in ("VALIDE", "PARTIEL"):
        raise ValueError(f"Le document source « {src.numero} » doit être validé avant transformation.")

    src_type = str(src.type_doc).upper()
    tgt_type = target_type_doc.strip().upper()
    sens = str(src.sens).upper()

    allowed = {
        ("VENTE", "DEVIS"): ("BC", "BL", "FACTURE"),
        ("VENTE", "BC"): ("BL", "FACTURE"),
        ("VENTE", "BL"): ("FACTURE", "RETOUR"),
        ("VENTE", "FACTURE"): ("AVOIR",),
        ("ACHAT", "DEVIS"): ("BC", "BR", "FACTURE"),
        ("ACHAT", "BC"): ("BR", "FACTURE"),
        ("ACHAT", "BR"): ("FACTURE",),
        ("ACHAT", "FACTURE"): ("AVOIR",),
    }
    if tgt_type not in allowed.get((sens, src_type), ()):
        raise ValueError(f"Transformation {sens} {src_type} → {tgt_type} non autorisée.")

    new_lignes: list[dict[str, Any]] = []
    all_done = True
    for lg in (src.lignes or []):
        if tgt_type in ("BL", "BR"):
            deja = float(lg.quantite_livree or 0.0)
        elif tgt_type in ("FACTURE", "RETOUR"):
            deja = float(lg.quantite_facturee or 0.0)
        else:
            deja = 0.0
        reste = max(0.0, round(float(lg.quantite or 0.0) - deja, 4))
        if quantites_partielles is not None:
            q_take = min(reste, max(0.0, float(quantites_partielles.get(int(lg.id), 0.0))))
        else:
            q_take = reste
        if q_take <= 0.0001:
            if reste > 0.0001:
                all_done = False
            continue
        if q_take + 0.0001 < reste:
            all_done = False

        if tgt_type in ("BL", "BR"):
            lg.quantite_livree = round(deja + q_take, 4)
        elif tgt_type == "FACTURE":
            lg.quantite_facturee = round(deja + q_take, 4)

        new_lignes.append({
            "article_id": lg.article_id,
            "reference": lg.reference,
            "designation": lg.designation,
            "unite": lg.unite,
            "quantite": q_take,
            "prix_unitaire_ht": lg.prix_unitaire_ht,
            "remise_pct": lg.remise_pct,
            "taux_tva": lg.taux_tva,
            "taux_fodec": lg.taux_fodec,
            "tva_non_deductible": lg.tva_non_deductible,
            "numero_lot": lg.numero_lot,
            "pieces_jointes_json": getattr(lg, "pieces_jointes_json", None),
        })

    if not new_lignes:
        raise ValueError("Aucune quantité restante à transformer sur ce document.")

    already_moved_stock = bool(src.stock_mouvemente) and tgt_type == "FACTURE"
    new_doc = creer_document_commercial(
        session=session,
        societe_id=societe_id,
        sens=sens,
        type_doc=tgt_type,
        date_doc=date_doc or date.today().isoformat(),
        tiers_id=src.tiers_id,
        tiers_nom=str(src.tiers_nom or ""),
        tiers_mf=str(src.tiers_mf or ""),
        lignes=new_lignes,
        depot_id=src.depot_id,
        commercial_id=getattr(src, "commercial_id", None),
        date_livraison_souhaitee=getattr(src, "date_livraison_souhaitee", None),
        date_livraison_planifiee=getattr(src, "date_livraison_planifiee", None),
        date_livraison_effective=(date_doc or date.today().isoformat())[:10] if tgt_type in ("BL", "BR") else getattr(src, "date_livraison_effective", None),
        chauffeur_nom=str(getattr(src, "chauffeur_nom", None) or ""),
        camion_immatriculation=str(getattr(src, "camion_immatriculation", None) or ""),
        adresse_livraison=str(getattr(src, "adresse_livraison", None) or ""),
        regime_tva=str(src.regime_tva or "LOCAL"),
        timbre=0.0 if tgt_type == "AVOIR" else None,
        num_autorisation_suspension=str(src.num_autorisation_suspension or ""),
        date_autorisation_suspension=str(src.date_autorisation_suspension or ""),
        type_avoir=type_avoir if tgt_type == "AVOIR" else None,
        source_doc_id=int(src.id),
        stock_mouvemente=already_moved_stock,
        notes=f"Issu de {src.numero}",
    )

    if tgt_type not in ("AVOIR", "RETOUR"):
        src.statut = "TRANSFORME" if all_done else "PARTIEL"
        # Reporter automatiquement les règlements / acomptes déjà saisis sur le document source (BC -> BL/BR -> Facture)
        dispo_paye = _credit_paye_disponible_sur_source(session, societe_id, src, tgt_type, exclude_doc_id=int(new_doc.id))
        if dispo_paye > 0:
            new_doc.montant_paye = _r3(min(dispo_paye, _d(new_doc.total_ttc)))
    session.flush()
    return new_doc


def _lister_enfants_directs(session: Any, societe_id: int, parent_doc_id: int) -> list[Any]:
    """Retourne les documents commerciaux directement issus de `parent_doc_id` (hors Avoirs et Annulés)."""
    from models import DocumentCommercial

    all_docs: list[Any] = (
        session.query(DocumentCommercial)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.type_doc != "AVOIR",
            DocumentCommercial.statut != "ANNULE",
        )
        .order_by(DocumentCommercial.date_doc.asc(), DocumentCommercial.id.asc())
        .all()
    )
    enfants: list[Any] = []
    for d in all_docs:
        if d.source_doc_id is not None and int(d.source_doc_id) == parent_doc_id:
            enfants.append(d)
            continue
        if d.source_doc_ids_json:
            try:
                ids = json.loads(d.source_doc_ids_json)
                if isinstance(ids, list) and parent_doc_id in [int(x) for x in ids]:
                    enfants.append(d)
            except Exception:
                pass
    return enfants


def _credit_paye_disponible_sur_source(
    session: Any,
    societe_id: int,
    src_doc: Any,
    tgt_type: str,
    exclude_doc_id: Optional[int] = None,
) -> Decimal:
    """Calcule la part de `src_doc.montant_paye` pas encore reportée sur d'autres documents enfants de type `tgt_type`."""
    paye_src = _d(src_doc.montant_paye)
    if paye_src <= 0:
        return Decimal("0")
    enfants = _lister_enfants_directs(session, societe_id, int(src_doc.id))
    deja = Decimal("0")
    for ch in enfants:
        if exclude_doc_id is not None and int(ch.id) == exclude_doc_id:
            continue
        if str(ch.type_doc or "").upper() == tgt_type.upper():
            deja += _d(ch.montant_paye)
    return max(Decimal("0"), paye_src - deja)


def _propager_reglement_vers_descendants(
    session: Any,
    societe_id: int,
    parent_doc: Any,
    montant_ajoute: Decimal,
    dt_obj: date,
    mode_paiement: str,
    reference: str,
    rd_id: Optional[int] = None,
    visited_edges: Optional[set[tuple[int, int]]] = None,
) -> None:
    """Propage en cascade un règlement saisi sur un BC ou BL/BR vers ses BL/BR et Factures déjà créés (et leurs factures DGI)."""
    from models import FactureAchat, FactureVente

    if montant_ajoute <= 0:
        return
    if visited_edges is None:
        visited_edges = set()

    enfants = _lister_enfants_directs(session, societe_id, int(parent_doc.id))
    if not enfants:
        return

    by_type: dict[str, list[Any]] = {}
    for ch in enfants:
        by_type.setdefault(str(ch.type_doc or "").upper(), []).append(ch)

    for _t_code, grp in by_type.items():
        reste = montant_ajoute
        for ch in grp:
            if reste <= 0:
                break
            edge = (int(parent_doc.id), int(ch.id))
            if edge in visited_edges:
                continue
            visited_edges.add(edge)

            cap = max(Decimal("0"), _d(ch.total_ttc) - _d(ch.montant_paye))
            alloc = min(reste, cap)
            if alloc <= 0:
                continue

            ch.montant_paye = _r3(_d(ch.montant_paye) + alloc)
            if ch.facture_vente_id is not None:
                fv: Any = session.get(FactureVente, int(ch.facture_vente_id))
                if fv is not None:
                    fv.montant_paye = _r3(_d(fv.montant_paye) + alloc)
                    fv.date_paiement = dt_obj
                    fv.mode_paiement = mode_paiement
                    fv.reference_paiement = reference or fv.reference_paiement
            if ch.facture_achat_id is not None:
                fa: Any = session.get(FactureAchat, int(ch.facture_achat_id))
                if fa is not None:
                    fa.montant_paye = _r3(_d(fa.montant_paye) + alloc)
                    fa.date_paiement = dt_obj
                    fa.mode_paiement = mode_paiement
                    fa.reference_paiement = reference or fa.reference_paiement
                    if rd_id is not None and getattr(fa, "retenue_detail_id", None) is None:
                        fa.retenue_detail_id = rd_id

            _propager_reglement_vers_descendants(
                session, societe_id, ch, alloc, dt_obj, mode_paiement, reference, rd_id=rd_id, visited_edges=visited_edges
            )
            reste -= alloc


def _propager_reglement_vers_ascendants(
    session: Any,
    societe_id: int,
    child_doc: Any,
    montant_ajoute: Decimal,
    visited_edges: Optional[set[tuple[int, int]]] = None,
) -> None:
    """Remonte un règlement saisi sur une Facture ou un BL/BR vers ses documents sources (BL/BR -> BC) sans double comptage."""
    from models import DocumentCommercial

    if montant_ajoute <= 0 or str(child_doc.type_doc or "").upper() == "AVOIR":
        return
    if visited_edges is None:
        visited_edges = set()

    parent_ids: list[int] = []
    if child_doc.source_doc_id is not None:
        parent_ids.append(int(child_doc.source_doc_id))
    elif child_doc.source_doc_ids_json:
        try:
            raw_ids = json.loads(child_doc.source_doc_ids_json)
            if isinstance(raw_ids, list):
                parent_ids.extend(int(x) for x in raw_ids)
        except Exception:
            pass
    if not parent_ids:
        return

    parents: list[Any] = (
        session.query(DocumentCommercial)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.id.in_(parent_ids),
            DocumentCommercial.statut != "ANNULE",
        )
        .order_by(DocumentCommercial.date_doc.asc(), DocumentCommercial.id.asc())
        .all()
    )
    reste = montant_ajoute
    for p in parents:
        if reste <= 0:
            break
        edge = (int(child_doc.id), int(p.id))
        if edge in visited_edges:
            continue
        visited_edges.add(edge)

        cap = max(Decimal("0"), _d(p.total_ttc) - _d(p.montant_paye))
        alloc = min(reste, cap)
        if alloc <= 0:
            continue
        p.montant_paye = _r3(_d(p.montant_paye) + alloc)
        _propager_reglement_vers_ascendants(session, societe_id, p, alloc, visited_edges=visited_edges)
        reste -= alloc


def facturer_multi_bons(
    session: Any,
    societe_id: int,
    bon_ids: list[int],
    date_doc: Optional[str] = None,
) -> Any:
    """Regroupe plusieurs BL validés d'un même client (ou BR d'un même fournisseur) en 1 Facture récapitulative (sans double déstockage)."""
    from models import DocumentCommercial

    if len(bon_ids) < 2:
        raise ValueError("Sélectionnez au moins 2 bons (BL ou BR) à regrouper en facture.")
    bons: list[Any] = (
        session.query(DocumentCommercial)
        .filter(DocumentCommercial.societe_id == societe_id, DocumentCommercial.id.in_(bon_ids))
        .order_by(DocumentCommercial.date_doc.asc(), DocumentCommercial.id.asc())
        .all()
    )
    if len(bons) != len(set(bon_ids)):
        raise ValueError("Un ou plusieurs bons sélectionnés sont introuvables.")

    sens_set = {str(b.sens).upper() for b in bons}
    type_set = {str(b.type_doc).upper() for b in bons}
    tiers_set = {(b.tiers_id, str(b.tiers_nom or "").strip().lower()) for b in bons}
    if len(sens_set) != 1 or type_set not in ({"BL"}, {"BR"}):
        raise ValueError("Tous les bons à regrouper doivent être de même type (tous BL ou tous BR).")
    if len(tiers_set) != 1:
        raise ValueError("Tous les bons à regrouper doivent concerner le même client / fournisseur.")

    lignes_all: list[dict[str, Any]] = []
    for b in bons:
        if str(b.statut or "").upper() not in ("VALIDE", "PARTIEL"):
            raise ValueError(f"Le bon « {b.numero} » n'est pas facturable (statut={b.statut}).")
        for lg in (b.lignes or []):
            reste = max(0.0, round(float(lg.quantite or 0.0) - float(lg.quantite_facturee or 0.0), 4))
            if reste <= 0.0001:
                continue
            lg.quantite_facturee = float(lg.quantite or 0.0)
            lignes_all.append({
                "article_id": lg.article_id,
                "reference": lg.reference,
                "designation": f"[{b.numero}] {lg.designation}",
                "unite": lg.unite,
                "quantite": reste,
                "prix_unitaire_ht": lg.prix_unitaire_ht,
                "remise_pct": lg.remise_pct,
                "taux_tva": lg.taux_tva,
                "taux_fodec": lg.taux_fodec,
                "tva_non_deductible": lg.tva_non_deductible,
                "numero_lot": lg.numero_lot,
                "pieces_jointes_json": getattr(lg, "pieces_jointes_json", None),
            })
        b.statut = "TRANSFORME"

    ref0 = bons[0]
    fac = creer_document_commercial(
        session=session,
        societe_id=societe_id,
        sens=str(ref0.sens),
        type_doc="FACTURE",
        date_doc=date_doc or date.today().isoformat(),
        tiers_id=ref0.tiers_id,
        tiers_nom=str(ref0.tiers_nom or ""),
        tiers_mf=str(ref0.tiers_mf or ""),
        lignes=lignes_all,
        depot_id=ref0.depot_id,
        commercial_id=getattr(ref0, "commercial_id", None),
        adresse_livraison=str(getattr(ref0, "adresse_livraison", None) or ""),
        regime_tva=str(ref0.regime_tva or "LOCAL"),
        source_doc_ids=[int(b.id) for b in bons],
        stock_mouvemente=True,  # Déjà mouvementé sur les BL / BR
        notes="Facture groupée : " + ", ".join(str(b.numero) for b in bons),
    )
    # Reporter automatiquement le total des règlements / acomptes déjà saisis sur les BL/BR regroupés
    tot_dispo_bons = sum(
        (_credit_paye_disponible_sur_source(session, societe_id, b, "FACTURE", exclude_doc_id=int(fac.id)) for b in bons),
        Decimal("0"),
    )
    if tot_dispo_bons > 0:
        fac.montant_paye = _r3(min(tot_dispo_bons, _d(fac.total_ttc)))
    session.flush()
    return fac


def generer_approvisionnements_depuis_besoins(
    session: Any,
    societe_id: int,
    lignes_demande: Optional[list[dict[str, Any]]] = None,
    document_vente_source_id: Optional[int] = None,
    date_doc: Optional[str] = None,
) -> dict[str, Any]:
    """Lance automatiquement le workflow adapté à chaque produit :
      • `PRODUCTION` → crée les Ordres de Fabrication (`OF`)
      • `ACHAT` (et MP manquantes des OF) → crée les BC Fournisseurs en brouillon regroupés par fournisseur
    """
    from models import Tiers

    besoins = analyser_besoins_approvisionnement(session, societe_id, lignes_demande=lignes_demande)
    dt_s = (date_doc or date.today().isoformat())[:10]

    ofs_crees: list[Any] = []
    for prod in besoins["a_produire"]:
        of = creer_ordre_fabrication(
            session, societe_id,
            article_pf_id=int(prod["article_id"]),
            quantite_prevue=float(prod["quantite_a_produire"]),
            date_lancement=dt_s,
            document_vente_source_id=document_vente_source_id,
            notes="Généré automatiquement par analyse des besoins",
        )
        ofs_crees.append(of)

    # Regroupement des besoins d'achat par fournisseur par défaut
    par_fourn: dict[Optional[int], list[dict[str, Any]]] = {}
    for ach in besoins["a_acheter"]:
        fid = ach.get("fournisseur_defaut_tiers_id")
        par_fourn.setdefault(int(fid) if fid is not None else None, []).append(ach)

    bcs_crees: list[Any] = []
    for fid, items in par_fourn.items():
        f_nom = "Fournisseur à préciser"
        if fid is not None:
            t_obj: Any = session.get(Tiers, fid)
            if t_obj is not None:
                f_nom = str(getattr(t_obj, "nom", None) or getattr(t_obj, "raison_sociale", None) or f_nom)
        lignes_bc = [
            {
                "article_id": int(it["article_id"]),
                "reference": it["reference"],
                "designation": it["designation"],
                "unite": it["unite"],
                "quantite": float(it["quantite_a_commander"]),
                "prix_unitaire_ht": float(it["prix_achat_ht"]),
            }
            for it in items
        ]
        bc = creer_document_commercial(
            session, societe_id,
            sens="ACHAT", type_doc="BC", date_doc=dt_s,
            tiers_id=fid, tiers_nom=f_nom, lignes=lignes_bc,
            notes="BC généré automatiquement (réapprovisionnement / MP production)",
        )
        bcs_crees.append(bc)

    return {
        "ordres_fabrication": ofs_crees,
        "bcs_fournisseurs": bcs_crees,
        "besoins": besoins,
    }


def verifier_bc_a_des_of_actifs(session: Any, societe_id: int, bc_id: int) -> list[Any]:
    """Retourne les Ordres de Fabrication non annulés déjà créés pour ce Bon de Commande."""
    from models import OrdreFabrication

    return (
        session.query(OrdreFabrication)
        .filter(
            OrdreFabrication.societe_id == societe_id,
            OrdreFabrication.document_vente_source_id == bc_id,
            OrdreFabrication.statut != "ANNULE",
        )
        .order_by(OrdreFabrication.id.asc())
        .all()
    )


def verifier_eligibilite_lancement_production(
    session: Any,
    societe_id: int,
    bc_id: int,
    pct_acompte_min: Optional[float] = None,
) -> dict[str, Any]:
    """Vérifie si la production (OF) peut être lancée pour un BC client :
      • Autorisé si % payé >= seuil requis (par défaut `Societe.pct_acompte_min_production`, ex. 30 %)
      • OU s'il existe une `DemandeDerogationProduction` au statut `APPROUVEE` (Accord Commercial + Accord Financier).
    """
    from models import DemandeDerogationProduction, DocumentCommercial, Societe

    bc: Any = session.query(DocumentCommercial).filter_by(id=bc_id, societe_id=societe_id).first()
    if bc is None:
        raise ValueError("Bon de commande introuvable.")
    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    seuil = (
        float(pct_acompte_min)
        if pct_acompte_min is not None
        else float(getattr(soc, "pct_acompte_min_production", 30.0) if soc is not None else 30.0)
    )
    seuil = max(0.0, min(100.0, round(seuil, 2)))
    tot_ttc = round(float(bc.total_ttc or 0.0), 3)
    mnt_paye = round(float(bc.montant_paye or 0.0), 3)
    pct_paye = round((mnt_paye / tot_ttc) * 100.0, 2) if tot_ttc > 0.005 else 100.0

    derog_ok: Any = (
        session.query(DemandeDerogationProduction)
        .filter_by(
            societe_id=societe_id,
            bc_document_id=int(bc.id),
            type_derogation="LANCEMENT_PRODUCTION",
            statut_global="APPROUVEE",
        )
        .order_by(DemandeDerogationProduction.id.desc())
        .first()
    )
    if seuil <= 0.001 or pct_paye + 0.01 >= seuil:
        return {
            "autorise": True,
            "raison": f"Acompte suffisant ({pct_paye:.1f} % payé >= {seuil:.1f} % requis).",
            "pct_paye": pct_paye,
            "pct_requis": seuil,
            "montant_ttc": tot_ttc,
            "montant_paye": mnt_paye,
            "derogation_id": int(derog_ok.id) if derog_ok is not None else None,
        }
    if derog_ok is not None:
        return {
            "autorise": True,
            "raison": (
                f"Dérogation #{derog_ok.id} APPROUVÉE "
                f"(Commercial : {derog_ok.accord_commercial_par}, Financier : {derog_ok.accord_financier_par})."
            ),
            "pct_paye": pct_paye,
            "pct_requis": seuil,
            "montant_ttc": tot_ttc,
            "montant_paye": mnt_paye,
            "derogation_id": int(derog_ok.id),
        }
    return {
        "autorise": False,
        "raison": (
            f"Lancement production bloqué : acompte insuffisant sur le BC « {bc.numero} » "
            f"({pct_paye:.1f} % payé soit {mnt_paye:.3f} / {tot_ttc:.3f} DT — minimum requis : {seuil:.1f} %). "
            f"Encaissez l'acompte requis ou obtenez le DOUBLE ACCORD (Commercial + Direction Financière)."
        ),
        "pct_paye": pct_paye,
        "pct_requis": seuil,
        "montant_ttc": tot_ttc,
        "montant_paye": mnt_paye,
        "derogation_id": None,
    }


def verifier_eligibilite_livraison(
    session: Any,
    societe_id: int,
    bl_id: int,
    exiger_paiement_integral: Optional[bool] = None,
) -> dict[str, Any]:
    """Vérifie si un Bon de Livraison Client (BL) peut être validé / livré :
      • Autorisé si `exiger_paiement_integral_livraison` est désactivé sur la société
      • OU si le BL (ou son BC source) est payé à 100 %
      • OU s'il existe une `DemandeDerogationProduction` (`type_derogation='LIVRAISON_AVANT_PAIEMENT'`)
        au statut `APPROUVEE` (Double Visa Commercial + Direction Financière) sur le BL ou son BC source.
    """
    from models import DemandeDerogationProduction, DocumentCommercial, Societe

    bl: Any = session.query(DocumentCommercial).filter_by(id=bl_id, societe_id=societe_id).first()
    if bl is None:
        raise ValueError("Bon de livraison introuvable.")
    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    exiger = (
        exiger_paiement_integral
        if exiger_paiement_integral is not None
        else bool(getattr(soc, "exiger_paiement_integral_livraison", True) if soc is not None else True)
    )
    tot_ttc = round(float(bl.total_ttc or 0.0), 3)
    mnt_paye = round(float(bl.montant_paye or 0.0), 3)
    pct_paye = round((mnt_paye / tot_ttc) * 100.0, 2) if tot_ttc > 0.005 else 100.0

    # Si le BL provient d'un BC déjà soldé à 100 %, la livraison est couverte
    bc_solde = False
    if bl.source_doc_id is not None:
        bc_src: Any = session.get(DocumentCommercial, int(bl.source_doc_id))
        if bc_src is not None and float(bc_src.total_ttc or 0.0) > 0.005:
            if float(bc_src.montant_paye or 0.0) + 0.005 >= float(bc_src.total_ttc or 0.0):
                bc_solde = True

    doc_ids_check = [int(bl.id)]
    if bl.source_doc_id is not None:
        doc_ids_check.append(int(bl.source_doc_id))

    derog_ok: Any = (
        session.query(DemandeDerogationProduction)
        .filter(
            DemandeDerogationProduction.societe_id == societe_id,
            DemandeDerogationProduction.bc_document_id.in_(doc_ids_check),
            DemandeDerogationProduction.type_derogation == "LIVRAISON_AVANT_PAIEMENT",
            DemandeDerogationProduction.statut_global == "APPROUVEE",
        )
        .order_by(DemandeDerogationProduction.id.desc())
        .first()
    )

    if (not exiger) or (mnt_paye + 0.005 >= tot_ttc) or bc_solde:
        return {
            "autorise": True,
            "raison": "Paiement intégral vérifié (ou contrôle désactivé).",
            "pct_paye": pct_paye,
            "pct_requis": 100.0,
            "montant_ttc": tot_ttc,
            "montant_paye": mnt_paye,
            "derogation_id": int(derog_ok.id) if derog_ok is not None else None,
        }
    if derog_ok is not None:
        return {
            "autorise": True,
            "raison": (
                f"Dérogation livraison #{derog_ok.id} APPROUVÉE "
                f"(Commercial : {derog_ok.accord_commercial_par}, Financier : {derog_ok.accord_financier_par})."
            ),
            "pct_paye": pct_paye,
            "pct_requis": 100.0,
            "montant_ttc": tot_ttc,
            "montant_paye": mnt_paye,
            "derogation_id": int(derog_ok.id),
        }
    return {
        "autorise": False,
        "raison": (
            f"Livraison bloquée : paiement intégral requis avant validation du BL « {bl.numero} » "
            f"({pct_paye:.1f} % payé soit {mnt_paye:.3f} / {tot_ttc:.3f} DT — 100.0 % requis). "
            f"Encaissez le solde ou obtenez le DOUBLE ACCORD (Commercial + Direction Financière)."
        ),
        "pct_paye": pct_paye,
        "pct_requis": 100.0,
        "montant_ttc": tot_ttc,
        "montant_paye": mnt_paye,
        "derogation_id": None,
    }


def demander_derogation_lancement_production(
    session: Any,
    societe_id: int,
    bc_id: int,
    demandeur_nom: str,
    motif: str,
    pct_requis: Optional[float] = None,
    type_derogation: str = "LANCEMENT_PRODUCTION",
) -> Any:
    """Crée une demande de dérogation pour lancer la production (`LANCEMENT_PRODUCTION`)
    ou livrer avant paiement intégral (`LIVRAISON_AVANT_PAIEMENT`).
    Elle nécessite le double visa : Commercial + Direction Financière."""
    from models import DemandeDerogationProduction, DocumentCommercial

    td = (type_derogation or "LANCEMENT_PRODUCTION").strip().upper()
    if td not in ("LANCEMENT_PRODUCTION", "LIVRAISON_AVANT_PAIEMENT", "DEPASSEMENT_ENCOURS"):
        raise ValueError("type_derogation doit être 'LANCEMENT_PRODUCTION', 'LIVRAISON_AVANT_PAIEMENT' ou 'DEPASSEMENT_ENCOURS'.")

    doc: Any = session.query(DocumentCommercial).filter_by(id=bc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")
    if str(doc.sens or "").upper() != "VENTE":
        raise ValueError("Cette dérogation concerne uniquement un document de Vente (BC ou BL).")
    if td == "LANCEMENT_PRODUCTION" and str(doc.type_doc or "").upper() != "BC":
        raise ValueError("La dérogation de lancement production concerne uniquement un Bon de Commande Client (BC).")
    if td in ("LIVRAISON_AVANT_PAIEMENT", "DEPASSEMENT_ENCOURS") and str(doc.type_doc or "").upper() not in ("BC", "BL"):
        raise ValueError("Cette dérogation concerne uniquement un BC ou un BL Client.")
    m_clean = (motif or "").strip()
    if not m_clean:
        raise ValueError("Le motif de dérogation est obligatoire.")

    if td in ("LIVRAISON_AVANT_PAIEMENT", "DEPASSEMENT_ENCOURS"):
        tot_ttc = round(float(doc.total_ttc or 0.0), 3)
        mnt_paye = round(float(doc.montant_paye or 0.0), 3)
        pct_p = round((mnt_paye / tot_ttc) * 100.0, 2) if tot_ttc > 0.005 else 100.0
        elig = {
            "pct_requis": 100.0,
            "pct_paye": pct_p,
            "montant_ttc": tot_ttc,
            "montant_paye": mnt_paye,
        }
    else:
        elig = verifier_eligibilite_lancement_production(session, societe_id, bc_id, pct_acompte_min=pct_requis)

    derog: Any = DemandeDerogationProduction(
        societe_id=societe_id,
        bc_document_id=int(doc.id),
        type_derogation=td,
        pct_requis=float(elig["pct_requis"]),
        pct_paye=float(elig["pct_paye"]),
        montant_ttc=float(elig["montant_ttc"]),
        montant_paye=float(elig["montant_paye"]),
        demandeur_nom=(demandeur_nom or "Commercial").strip(),
        date_demande=datetime.now().isoformat(timespec="seconds"),
        motif=m_clean,
        accord_commercial_statut="EN_ATTENTE",
        accord_financier_statut="EN_ATTENTE",
        statut_global="EN_ATTENTE",
    )
    session.add(derog)
    session.flush()
    return derog


def statuer_derogation_lancement_production(
    session: Any,
    societe_id: int,
    derogation_id: int,
    role_signataire: str,
    approuver: bool,
    signataire_nom: str,
    commentaire: str = "",
) -> Any:
    """Enregistre le visa Commercial ou Financier sur une demande de dérogation de lancement production.
    La dérogation passe à `APPROUVEE` uniquement lorsque LES DEUX visas (`COMMERCIAL` et `FINANCIER`) sont `ACCORDE`."""
    from models import DemandeDerogationProduction

    role = (role_signataire or "").strip().upper()
    if role not in ("COMMERCIAL", "FINANCIER"):
        raise ValueError("role_signataire doit être 'COMMERCIAL' ou 'FINANCIER'.")

    derog: Any = session.query(DemandeDerogationProduction).filter_by(id=derogation_id, societe_id=societe_id).first()
    if derog is None:
        raise ValueError("Demande de dérogation introuvable.")
    if str(derog.statut_global or "").upper() == "REFUSEE":
        raise ValueError("Cette demande de dérogation a déjà été refusée.")

    now_s = datetime.now().isoformat(timespec="seconds")
    dec = "ACCORDE" if approuver else "REFUSE"
    if role == "COMMERCIAL":
        derog.accord_commercial_statut = dec
        derog.accord_commercial_par = (signataire_nom or "Commercial").strip()
        derog.accord_commercial_date = now_s
        derog.accord_commercial_note = (commentaire or "").strip() or None
    else:
        derog.accord_financier_statut = dec
        derog.accord_financier_par = (signataire_nom or "Direction Financière").strip()
        derog.accord_financier_date = now_s
        derog.accord_financier_note = (commentaire or "").strip() or None

    st_c = str(derog.accord_commercial_statut or "EN_ATTENTE").upper()
    st_f = str(derog.accord_financier_statut or "EN_ATTENTE").upper()
    if st_c == "REFUSE" or st_f == "REFUSE":
        derog.statut_global = "REFUSEE"
    elif st_c == "ACCORDE" and st_f == "ACCORDE":
        derog.statut_global = "APPROUVEE"
    else:
        derog.statut_global = "EN_ATTENTE"

    session.flush()
    return derog


def lancer_of_depuis_bon_commande(
    session: Any,
    societe_id: int,
    bc_id: int,
    tenir_compte_stock: bool = False,
    generer_bc_mp: bool = True,
    pct_acompte_min: Optional[float] = None,
) -> dict[str, Any]:
    """Crée directement les Ordres de Fabrication (OF) pour les articles `PRODUCTION` d'un Bon de Commande Client.
    Vérifie d'abord la règle métier : % payé >= seuil requis OU double dérogation approuvée (Commercial + Financier)."""
    from models import Article, DocumentCommercial
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION

    bc: Any = session.query(DocumentCommercial).filter_by(id=bc_id, societe_id=societe_id).first()
    if bc is None:
        raise ValueError("Bon de commande introuvable.")
    if str(bc.sens or "").upper() != "VENTE" or str(bc.type_doc or "").upper() != "BC":
        raise ValueError("Sélectionnez un Bon de Commande Client (BC Vente).")
    if str(bc.statut or "").upper() not in ("VALIDE", "PARTIEL"):
        raise ValueError(f"Le BC « {bc.numero} » doit être validé avant de lancer la fabrication (statut={bc.statut}).")

    elig = verifier_eligibilite_lancement_production(session, societe_id, bc_id, pct_acompte_min=pct_acompte_min)
    if not elig["autorise"]:
        raise ValueError(str(elig["raison"]))

    dt_prev = getattr(bc, "date_livraison_planifiee", None) or getattr(bc, "date_livraison_souhaitee", None)
    dep_id = int(bc.depot_id or ensure_default_depot(session, societe_id).id)

    ofs_crees: list[Any] = []
    lignes_demande_mp: list[dict[str, Any]] = []

    for lg in (bc.lignes or []):
        if lg.article_id is None:
            continue
        art: Any = session.query(Article).filter_by(id=int(lg.article_id), societe_id=societe_id).first()
        if art is None or str(art.type_article or "").upper() != TYPE_ARTICLE_PRODUCTION:
            continue
        reste_cmd = max(0.0, round(float(lg.quantite or 0.0) - float(lg.quantite_livree or 0.0), 4))
        if reste_cmd <= 0.0001:
            continue
        q_fab = reste_cmd
        if tenir_compte_stock:
            st = get_stock_article_global(session, societe_id, int(art.id), depot_id=dep_id)
            q_fab = max(0.0, round(reste_cmd - max(0.0, float(st["stock_reel"])), 4))
        if q_fab <= 0.0001:
            continue

        notes_of = f"Lancé depuis BC {bc.numero} ({bc.tiers_nom})"
        if dt_prev:
            notes_of += f" — Livraison prévue : {dt_prev}"
        of = creer_ordre_fabrication(
            session=session,
            societe_id=societe_id,
            article_pf_id=int(art.id),
            quantite_prevue=q_fab,
            depot_mp_id=dep_id,
            depot_pf_id=dep_id,
            date_lancement=date.today().isoformat(),
            document_vente_source_id=int(bc.id),
            notes=notes_of,
        )
        ofs_crees.append(of)
        lignes_demande_mp.append({"article_id": int(art.id), "quantite": q_fab})

    if not ofs_crees:
        raise ValueError("Aucun article de type PRODUCTION à fabriquer sur ce Bon de Commande.")

    bcs_mp: list[Any] = []
    if generer_bc_mp and lignes_demande_mp:
        res_mp = generer_approvisionnements_depuis_besoins(
            session, societe_id, lignes_demande=lignes_demande_mp, document_vente_source_id=None
        )
        bcs_mp = list(res_mp.get("bcs_fournisseurs") or [])
        for extra_of in (res_mp.get("ordres_fabrication") or []):
            session.delete(extra_of)
    session.flush()
    return {
        "bc_numero": str(bc.numero),
        "ofs_crees": ofs_crees,
        "bcs_fournisseurs_crees": bcs_mp,
        "nb_of": len(ofs_crees),
        "nb_bc_mp": len(bcs_mp),
    }


def demander_autorisation_modif_bc(
    session: Any,
    societe_id: int,
    bc_id: int,
    demandeur_nom: str,
    motif_modification: str,
    detail_modification: str = "",
) -> Any:
    """Soumet une demande d'autorisation du Commercial au Responsable Production pour modifier un BC ayant déjà des OF."""
    from models import DemandeModificationBC, DocumentCommercial

    bc: Any = session.query(DocumentCommercial).filter_by(id=bc_id, societe_id=societe_id).first()
    if bc is None:
        raise ValueError("Bon de commande introuvable.")
    if str(bc.type_doc or "").upper() != "BC":
        raise ValueError("Cette demande concerne uniquement un Bon de Commande (BC).")
    if str(bc.statut or "").upper() in ("TRANSFORME", "FACTURE", "ANNULE"):
        raise ValueError(
            f"Le BC « {bc.numero} » est déjà au statut {bc.statut} (entièrement livré/facturé ou annulé) : "
            "aucune modification n'est possible."
        )
    motif = (motif_modification or "").strip()
    if not motif:
        raise ValueError("Le motif de modification est obligatoire.")
    ofs = verifier_bc_a_des_of_actifs(session, societe_id, bc_id)
    if not ofs:
        raise ValueError("Aucun Ordre de Fabrication actif n'est encore rattaché à ce BC.")

    dem: Any = DemandeModificationBC(
        societe_id=societe_id,
        bc_document_id=int(bc.id),
        of_ids_json=json.dumps([int(o.id) for o in ofs]),
        demandeur_nom=(demandeur_nom or "Commercial").strip(),
        date_demande=datetime.now().isoformat(timespec="seconds"),
        motif_modification=motif,
        detail_modification=(detail_modification or "").strip() or None,
        statut="EN_ATTENTE_PRODUCTION",
    )
    session.add(dem)
    session.flush()
    return dem


def statuer_demande_modif_bc(
    session: Any,
    societe_id: int,
    demande_id: int,
    approuver: bool,
    responsable_production: str,
    commentaire: str = "",
) -> Any:
    """Décision du Responsable Production sur une demande de modification d'un BC ayant des OF lancés.
    Si approuvée, déverrouille le BC en `BROUILLON` pour permettre la modification contrôlée."""
    from models import DemandeModificationBC, DocumentCommercial

    dem: Any = session.query(DemandeModificationBC).filter_by(id=demande_id, societe_id=societe_id).first()
    if dem is None:
        raise ValueError("Demande d'autorisation introuvable.")
    if str(dem.statut or "").upper() != "EN_ATTENTE_PRODUCTION":
        raise ValueError(f"Cette demande a déjà été traitée (statut={dem.statut}).")

    dem.valide_par_production = (responsable_production or "Responsable Production").strip()
    dem.date_decision = datetime.now().isoformat(timespec="seconds")
    dem.commentaire_production = (commentaire or "").strip() or None

    if approuver:
        dem.statut = "AUTORISEE"
        bc: Any = session.get(DocumentCommercial, int(dem.bc_document_id))
        if bc is not None and str(bc.statut or "").upper() in ("VALIDE", "PARTIEL"):
            bc.statut = "BROUILLON"
    else:
        dem.statut = "REFUSEE"
    session.flush()
    return dem


def synchroniser_of_depuis_bc_modifie(
    session: Any,
    societe_id: int,
    bc_id: int,
) -> dict[str, Any]:
    """Synchronise automatiquement les Ordres de Fabrication (OF) rattachés à un BC client après modification/re-validation :
      • OF PLANIFIE / EN_ATTENTE_MP : met à jour `quantite_prevue`, recalcule les lignes MP (BOM) et le statut ;
        annule l'OF si l'article a été retiré du BC.
      • OF EN_COURS : si hausse de quantité → crée un OF complémentaire pour la différence ;
        si baisse → ajuste `quantite_prevue` (min `quantite_produite`) avec alerte si surplus.
      • Nouvel article PRODUCTION ajouté au BC (alors que des OF existent déjà sur le BC) → crée son OF automatiquement.
    """
    from models import Article, DocumentCommercial, LigneDocumentCommercial, LigneOrdreFabrication, OrdreFabrication
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION, creer_ordre_fabrication, exploser_nomenclature

    res: dict[str, Any] = {
        "ofs_mis_a_jour": [],
        "ofs_annules": [],
        "ofs_crees": [],
        "alertes": [],
    }
    bc: Any = session.query(DocumentCommercial).filter_by(id=bc_id, societe_id=societe_id).first()
    if bc is None or str(bc.type_doc or "").upper() != "BC" or str(bc.sens or "").upper() != "VENTE":
        return res

    ofs_actifs = verifier_bc_a_des_of_actifs(session, societe_id, bc_id)
    if not ofs_actifs:
        return res

    dep_id = int(bc.depot_id or ensure_default_depot(session, societe_id).id)
    dt_now = datetime.now().strftime("%d/%m/%Y %H:%M")

    # Quantités cibles par article PRODUCTION sur le BC actuel (requête directe pour éviter le cache relationnel SQLAlchemy)
    lignes_bc: list[Any] = (
        session.query(LigneDocumentCommercial)
        .filter_by(document_id=int(bc.id), societe_id=societe_id)
        .all()
    )
    cibles_par_art: dict[int, float] = {}
    for lg in lignes_bc:
        if lg.article_id is None:
            continue
        aid = int(lg.article_id)
        art: Any = session.query(Article).filter_by(id=aid, societe_id=societe_id).first()
        if art is None or str(art.type_article or "").upper() != TYPE_ARTICLE_PRODUCTION:
            continue
        reste_cmd = max(0.0, round(float(lg.quantite or 0.0) - float(lg.quantite_livree or 0.0), 4))
        cibles_par_art[aid] = round(cibles_par_art.get(aid, 0.0) + reste_cmd, 4)

    # Grouper les OF actifs par article PF
    ofs_par_art: dict[int, list[Any]] = {}
    for o in ofs_actifs:
        ofs_par_art.setdefault(int(o.article_pf_id), []).append(o)

    for aid, of_list in ofs_par_art.items():
        q_cible = cibles_par_art.get(aid, 0.0)
        q_tot_prev = round(sum(float(o.quantite_prevue or 0.0) for o in of_list), 4)

        # Cas 1 : Article retiré du BC
        if q_cible <= 0.0001:
            for o in of_list:
                st = str(o.statut or "").upper()
                if st in ("PLANIFIE", "EN_ATTENTE_MP"):
                    o.statut = "ANNULE"
                    o.notes = f"{o.notes or ''}\n[{dt_now}] Annulé automatiquement suite modification BC {bc.numero}.".strip()
                    res["ofs_annules"].append(str(o.numero))
                else:
                    msg = f"OF {o.numero} déjà {st} : article retiré du BC {bc.numero} — clôture/annulation manuelle requise."
                    o.notes = f"{o.notes or ''}\n[{dt_now}] {msg}".strip()
                    res["alertes"].append(msg)
            continue

        if abs(q_cible - q_tot_prev) <= 0.0001:
            continue

        # Chercher un OF encore modifiable (PLANIFIE / EN_ATTENTE_MP) en priorité
        of_plan = next((o for o in of_list if str(o.statut or "").upper() in ("PLANIFIE", "EN_ATTENTE_MP")), None)
        if of_plan is not None:
            autres_q = round(sum(float(o.quantite_prevue or 0.0) for o in of_list if int(o.id) != int(of_plan.id)), 4)
            new_q_plan = max(0.0, round(q_cible - autres_q, 4))
            if new_q_plan <= 0.0001:
                of_plan.statut = "ANNULE"
                of_plan.notes = f"{of_plan.notes or ''}\n[{dt_now}] Annulé (quantité couverte par OF en cours) suite modif BC {bc.numero}.".strip()
                res["ofs_annules"].append(str(of_plan.numero))
            else:
                old_q = float(of_plan.quantite_prevue or 0.0)
                of_plan.quantite_prevue = new_q_plan
                besoins = exploser_nomenclature(
                    session, societe_id, aid, quantite=new_q_plan, recursif=True, depot_id=int(of_plan.depot_mp_id)
                )
                session.query(LigneOrdreFabrication).filter_by(ordre_fabrication_id=int(of_plan.id)).delete(synchronize_session=False)
                cout_mp = Decimal("0")
                for b in besoins:
                    session.add(LigneOrdreFabrication(
                        ordre_fabrication_id=int(of_plan.id),
                        article_mp_id=int(b["composant_id"]),
                        quantite_theorique=float(b["quantite_requise"]),
                        quantite_consommee=0.0,
                        cout_unitaire_cump=float(b["cump"]),
                        ecart_quantite=0.0,
                    ))
                    cout_mp += _d(b["cout_estime"])
                of_plan.cout_matieres = _r3(cout_mp)
                of_plan.cout_total = _r3(cout_mp + _d(of_plan.frais_atelier or 0.0))
                of_plan.cout_unitaire_revient = _r3(_d(of_plan.cout_total) / _d(new_q_plan))
                manque_mp = any(b["manque"] > 0.0001 for b in besoins)
                of_plan.statut = "EN_ATTENTE_MP" if manque_mp else "PLANIFIE"
                of_plan.notes = (
                    f"{of_plan.notes or ''}\n[{dt_now}] Quantité ajustée {old_q:g} → {new_q_plan:g} suite modif BC {bc.numero}."
                ).strip()
                res["ofs_mis_a_jour"].append(str(of_plan.numero))
        else:
            # Tous les OF de cet article sont déjà EN_COURS
            of_ref = of_list[0]
            if q_cible > q_tot_prev + 0.0001:
                delta = round(q_cible - q_tot_prev, 4)
                of_comp = creer_ordre_fabrication(
                    session=session,
                    societe_id=societe_id,
                    article_pf_id=aid,
                    quantite_prevue=delta,
                    depot_mp_id=int(of_ref.depot_mp_id),
                    depot_pf_id=int(of_ref.depot_pf_id),
                    date_lancement=date.today().isoformat(),
                    document_vente_source_id=int(bc.id),
                    notes=f"OF complémentaire (+{delta:g}) suite modification BC {bc.numero} (OF initial {of_ref.numero} déjà en cours)",
                )
                res["ofs_crees"].append(str(of_comp.numero))
            else:
                q_prod = float(of_ref.quantite_produite or 0.0)
                new_prev = max(q_cible, q_prod)
                of_ref.quantite_prevue = new_prev
                if q_prod > q_cible + 0.0001:
                    msg = (
                        f"OF {of_ref.numero} (EN_COURS) : déjà {q_prod:g} produit(s) > nouvelle qté BC {q_cible:g} "
                        f"(surplus de {round(q_prod - q_cible, 4):g} conservé en stock libre)."
                    )
                    res["alertes"].append(msg)
                    of_ref.notes = f"{of_ref.notes or ''}\n[{dt_now}] {msg}".strip()
                else:
                    of_ref.notes = (
                        f"{of_ref.notes or ''}\n[{dt_now}] Qté prévue ajustée à {new_prev:g} suite modif BC {bc.numero}."
                    ).strip()
                res["ofs_mis_a_jour"].append(str(of_ref.numero))

    # Cas 3 : Nouvel article PRODUCTION ajouté au BC
    for aid, q_cible in cibles_par_art.items():
        if aid in ofs_par_art or q_cible <= 0.0001:
            continue
        of_new = creer_ordre_fabrication(
            session=session,
            societe_id=societe_id,
            article_pf_id=aid,
            quantite_prevue=q_cible,
            depot_mp_id=dep_id,
            depot_pf_id=dep_id,
            date_lancement=date.today().isoformat(),
            document_vente_source_id=int(bc.id),
            notes=f"Créé automatiquement suite ajout article au BC modifié {bc.numero}",
        )
        res["ofs_crees"].append(str(of_new.numero))

    session.flush()
    return res


def lister_historique_document(
    session: Any,
    societe_id: int,
    doc_id: int,
) -> dict[str, Any]:
    """Reconstitue la chronologie complète des opérations effectuées sur un document commercial :
    création, demandes de modification BC & décisions Production, dérogations & visas Commercial/Financier,
    OF lancés/clôturés, transformations aval (BL/BR/Retour/Facture/Avoir), mouvements de stock,
    règlements/acomptes et entrées AuditTransaction."""
    from models import (
        Article,
        AuditTransaction,
        DemandeDerogationProduction,
        DemandeModificationBC,
        DocumentCommercial,
        MouvementStock,
        OrdreFabrication,
        ReglementCommercial,
    )

    doc: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")

    events: list[dict[str, str]] = []

    def _add(dt: Any, cat: str, acteur: str, detail: str, statut: str = "") -> None:
        dt_s = ""
        if dt is not None:
            dt_s = dt.isoformat(sep=" ", timespec="seconds")[:19] if hasattr(dt, "isoformat") else str(dt).replace("T", " ")[:19]
        events.append({
            "date": dt_s or str(doc.date_doc or ""),
            "categorie": cat,
            "acteur": acteur or "Système",
            "detail": detail,
            "statut": statut,
        })

    # 1. Création du document
    _add(
        getattr(doc, "created_at", None) or doc.date_doc,
        "📄 Création document",
        "Utilisateur",
        f"Création {doc.type_doc} {doc.numero} ({doc.tiers_nom}) — TTC : {float(doc.total_ttc or 0.0):.3f} DT",
        str(doc.statut or ""),
    )

    # 2. Demandes de modification BC & décisions Production
    dmbcs: list[Any] = (
        session.query(DemandeModificationBC)
        .filter_by(societe_id=societe_id, bc_document_id=int(doc.id))
        .order_by(DemandeModificationBC.id.asc())
        .all()
    )
    for dm in dmbcs:
        _add(
            dm.date_demande,
            "📝 Demande Modif BC",
            str(dm.demandeur_nom or "Commercial"),
            f"DMBC-{int(dm.id):04d} — Motif : {dm.motif_modification}",
            "EN_ATTENTE_PRODUCTION",
        )
        if dm.date_decision:
            _add(
                dm.date_decision,
                "🏭 Décision Production",
                str(dm.valide_par_production or "Responsable Production"),
                f"DMBC-{int(dm.id):04d} — {dm.commentaire_production or 'Sans commentaire'}",
                str(dm.statut or ""),
            )

    # 3. Dérogations Production / Livraison & Visas Commercial / Financier
    derogs: list[Any] = (
        session.query(DemandeDerogationProduction)
        .filter_by(societe_id=societe_id, bc_document_id=int(doc.id))
        .order_by(DemandeDerogationProduction.id.asc())
        .all()
    )
    for dd in derogs:
        td_lbl = "Livraison" if str(getattr(dd, "type_derogation", "") or "").upper() == "LIVRAISON_AVANT_PAIEMENT" else "Production"
        _add(
            dd.date_demande,
            f"🔓 Demande Dérogation ({td_lbl})",
            str(dd.demandeur_nom or "Commercial"),
            f"DEROG-{int(dd.id):04d} ({float(dd.pct_paye or 0.0):.1f}% / {float(dd.pct_requis or 0.0):.1f}%) — {dd.motif}",
            str(dd.statut_global or ""),
        )
        if dd.accord_commercial_date:
            _add(
                dd.accord_commercial_date,
                "✅ Visa Commercial" if dd.accord_commercial_statut == "ACCORDE" else "❌ Refus Commercial",
                str(dd.accord_commercial_par or "Commercial"),
                f"DEROG-{int(dd.id):04d} — {dd.accord_commercial_note or ''}".strip(" —"),
                str(dd.accord_commercial_statut or ""),
            )
        if dd.accord_financier_date:
            _add(
                dd.accord_financier_date,
                "✅ Visa Financier" if dd.accord_financier_statut == "ACCORDE" else "❌ Refus Financier",
                str(dd.accord_financier_par or "Direction Financière"),
                f"DEROG-{int(dd.id):04d} — {dd.accord_financier_note or ''}".strip(" —"),
                str(dd.accord_financier_statut or ""),
            )

    # 4. Ordres de Fabrication (OF) rattachés
    ofs: list[Any] = (
        session.query(OrdreFabrication)
        .filter_by(societe_id=societe_id, document_vente_source_id=int(doc.id))
        .order_by(OrdreFabrication.id.asc())
        .all()
    )
    for o in ofs:
        _add(
            o.date_lancement,
            "🏭 Lancement OF",
            "Production",
            f"{o.numero} — Qté prévue : {float(o.quantite_prevue or 0.0):g}" + (f" · {o.notes}" if o.notes else ""),
            str(o.statut or ""),
        )
        if o.date_cloture:
            _add(
                o.date_cloture,
                "🏁 Clôture OF",
                "Production",
                f"{o.numero} — Produit : {float(o.quantite_produite or 0.0):g} · Coût total : {float(o.cout_total or 0.0):.3f} DT",
                "TERMINE",
            )

    # 5. Transformations aval (BL, BR, Retour, Facture, Avoir)
    all_soc_docs: list[Any] = (
        session.query(DocumentCommercial)
        .filter_by(societe_id=societe_id)
        .order_by(DocumentCommercial.id.asc())
        .all()
    )
    for ch in all_soc_docs:
        if int(ch.id) == int(doc.id):
            continue
        is_child = (ch.source_doc_id is not None and int(ch.source_doc_id) == int(doc.id))
        if not is_child and ch.source_doc_ids_json:
            try:
                is_child = int(doc.id) in [int(x) for x in json.loads(str(ch.source_doc_ids_json))]
            except Exception:
                is_child = False
        if is_child:
            _add(
                getattr(ch, "created_at", None) or ch.date_doc,
                f"➡️ Transformation → {ch.type_doc}",
                "Commercial",
                f"Génération {ch.type_doc} {ch.numero} (TTC : {float(ch.total_ttc or 0.0):.3f} DT)",
                str(ch.statut or ""),
            )

    # 6. Mouvements de stock directement liés au document
    mvts: list[Any] = (
        session.query(MouvementStock)
        .filter_by(societe_id=societe_id, document_id=int(doc.id))
        .order_by(MouvementStock.id.asc())
        .all()
    )
    if mvts:
        art_ids = {int(m.article_id) for m in mvts}
        art_map = {
            int(a.id): str(a.reference)
            for a in session.query(Article).filter(Article.id.in_(art_ids)).all()
        }
        for m in mvts:
            _add(
                m.date_mvt,
                f"📦 Stock ({m.type_mvt})",
                "Magasin",
                f"Article {art_map.get(int(m.article_id), f'#{m.article_id}')} : {float(m.quantite or 0.0):+g} (stock après : {float(m.stock_apres or 0.0):g})",
                f"{float(m.valeur_totale or 0.0):.3f} DT",
            )

    # 7. Règlements / Acomptes imputés sur ce document
    regs: list[Any] = (
        session.query(ReglementCommercial)
        .filter_by(societe_id=societe_id)
        .order_by(ReglementCommercial.date_reglement.asc(), ReglementCommercial.id.asc())
        .all()
    )
    for rg in regs:
        if not rg.imputations_json:
            continue
        try:
            imps = json.loads(str(rg.imputations_json))
        except Exception:
            continue
        mnt_m = round(
            sum(
                float(im.get("montant") or 0.0)
                for im in (imps or [])
                if isinstance(im, dict) and im.get("document_id") is not None and int(im["document_id"]) == int(doc.id)
            ),
            3,
        )
        if mnt_m > 0.005:
            lbl_r = "Acompte" if rg.est_acompte else "Règlement"
            _add(
                rg.date_reglement,
                f"💳 {lbl_r} ({rg.mode_paiement})",
                "Trésorerie",
                f"{mnt_m:.3f} DT" + (f" · Réf. {rg.reference}" if rg.reference else "") + (f" · {rg.banque}" if rg.banque else ""),
                "ENCAISSÉ" if str(doc.sens or "").upper() == "VENTE" else "PAYÉ",
            )

    # 8. Entrées AuditTransaction mentionnant ce numéro
    try:
        auds: list[Any] = (
            session.query(AuditTransaction)
            .filter(
                AuditTransaction.societe_id == societe_id,
                AuditTransaction.summary.contains(str(doc.numero)),
            )
            .order_by(AuditTransaction.id.asc())
            .limit(50)
            .all()
        )
        for au in auds:
            _add(
                au.created_at,
                f"🛡️ Audit ({au.action})",
                str(au.username or "Système"),
                str(au.summary or ""),
                str(au.entity_type or ""),
            )
    except Exception:
        pass

    events.sort(key=lambda e: e["date"])
    return {
        "document": {
            "id": int(doc.id),
            "type_doc": str(doc.type_doc or ""),
            "numero": str(doc.numero or ""),
            "tiers_nom": str(doc.tiers_nom or ""),
            "statut": str(doc.statut or ""),
        },
        "evenements": events,
    }


def lister_documents_lies(
    session: Any,
    societe_id: int,
    doc_id: int,
) -> dict[str, Any]:
    """Retourne toute la chaîne des documents liés (amont + aval) et des Ordres de Fabrication (OF)
    rattachés à un document commercial (`Devis ↔ BC ↔ OF ↔ BL/BR ↔ Retour ↔ Facture ↔ Avoir`)."""
    from models import DocumentCommercial, OrdreFabrication

    doc0: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc0 is None:
        raise ValueError("Document commercial introuvable.")

    def _parents_of(d_obj: Any) -> list[int]:
        pids: list[int] = []
        if d_obj.source_doc_id is not None:
            pids.append(int(d_obj.source_doc_id))
        if d_obj.source_doc_ids_json:
            try:
                for x in json.loads(str(d_obj.source_doc_ids_json)):
                    xi = int(x)
                    if xi not in pids:
                        pids.append(xi)
            except Exception:
                pass
        return pids

    all_docs: list[Any] = (
        session.query(DocumentCommercial)
        .filter_by(societe_id=societe_id)
        .all()
    )
    by_id: dict[int, Any] = {int(d.id): d for d in all_docs}
    children_map: dict[int, list[int]] = {}
    for d in all_docs:
        did = int(d.id)
        for pid in _parents_of(d):
            children_map.setdefault(pid, []).append(did)

    amont_ids: set[int] = set()
    q_up: list[int] = list(_parents_of(doc0))
    while q_up:
        pid = q_up.pop(0)
        if pid in amont_ids or pid == int(doc0.id) or pid not in by_id:
            continue
        amont_ids.add(pid)
        for gp in _parents_of(by_id[pid]):
            if gp not in amont_ids:
                q_up.append(gp)

    aval_ids: set[int] = set()
    q_dn: list[int] = list(children_map.get(int(doc0.id), []))
    while q_dn:
        cid = q_dn.pop(0)
        if cid in aval_ids or cid == int(doc0.id) or cid not in by_id:
            continue
        aval_ids.add(cid)
        for ch in children_map.get(cid, []):
            if ch not in aval_ids:
                q_dn.append(ch)

    chain_ids = amont_ids | {int(doc0.id)} | aval_ids
    ordre_type = {"DEVIS": 1, "BC": 2, "BL": 3, "BR": 3, "RETOUR": 4, "FACTURE": 5, "AVOIR": 6}
    docs_out: list[dict[str, Any]] = []
    for cid in sorted(
        chain_ids,
        key=lambda i: (ordre_type.get(str(by_id[i].type_doc or "").upper(), 9), str(by_id[i].date_doc or ""), i),
    ):
        d_c = by_id[cid]
        rel = "COURANT" if cid == int(doc0.id) else ("AMONT" if cid in amont_ids else "AVAL")
        docs_out.append({
            "id": cid,
            "relation": rel,
            "sens": str(d_c.sens or ""),
            "type_doc": str(d_c.type_doc or ""),
            "numero": str(d_c.numero or ""),
            "date_doc": str(d_c.date_doc or ""),
            "statut": str(d_c.statut or ""),
            "total_ttc": round(float(d_c.total_ttc or 0.0), 3),
            "montant_paye": round(float(d_c.montant_paye or 0.0), 3),
        })

    ofs_q: list[Any] = (
        session.query(OrdreFabrication)
        .filter(
            OrdreFabrication.societe_id == societe_id,
            OrdreFabrication.document_vente_source_id.in_(list(chain_ids)),
        )
        .order_by(OrdreFabrication.id.asc())
        .all()
    )
    ofs_out = [
        {
            "id": int(o.id),
            "relation": "OF",
            "type_doc": "OF",
            "numero": str(o.numero or ""),
            "date_doc": str(o.date_lancement or ""),
            "statut": str(o.statut or ""),
            "quantite_prevue": float(o.quantite_prevue or 0.0),
            "quantite_produite": float(o.quantite_produite or 0.0),
            "cout_total": round(float(o.cout_total or 0.0), 3),
        }
        for o in ofs_q
    ]

    return {
        "document": {
            "id": int(doc0.id),
            "type_doc": str(doc0.type_doc or ""),
            "numero": str(doc0.numero or ""),
            "tiers_nom": str(doc0.tiers_nom or ""),
            "statut": str(doc0.statut or ""),
        },
        "documents": docs_out,
        "ordres_fabrication": ofs_out,
    }


def lister_reglements_document(
    session: Any,
    societe_id: int,
    doc_id: int,
) -> dict[str, Any]:
    """Retourne le récapitulatif financier d'un document commercial et la liste chronologique
    de tous les règlements/acomptes imputés sur ce document et sa chaîne liée (`BC ↔ BL/BR ↔ Facture`)."""
    from models import DocumentCommercial, ReglementCommercial

    doc: Any = session.query(DocumentCommercial).filter_by(id=doc_id, societe_id=societe_id).first()
    if doc is None:
        raise ValueError("Document commercial introuvable.")

    # Collecte de la chaîne documentaire (amont + aval) pour retrouver tous les acomptes/règlements liés
    chain_ids: set[int] = {int(doc.id)}
    queue: list[int] = [int(doc.id)]
    visited: set[int] = set()
    while queue:
        cid = queue.pop(0)
        if cid in visited:
            continue
        visited.add(cid)
        cur_d: Any = session.query(DocumentCommercial).filter_by(id=cid, societe_id=societe_id).first()
        if cur_d is None:
            continue
        if cur_d.source_doc_id is not None and int(cur_d.source_doc_id) not in chain_ids:
            chain_ids.add(int(cur_d.source_doc_id))
            queue.append(int(cur_d.source_doc_id))
        if cur_d.source_doc_ids_json:
            try:
                for xid in json.loads(str(cur_d.source_doc_ids_json)):
                    xi = int(xid)
                    if xi not in chain_ids:
                        chain_ids.add(xi)
                        queue.append(xi)
            except Exception:
                pass
        children: list[Any] = (
            session.query(DocumentCommercial.id)
            .filter_by(societe_id=societe_id, source_doc_id=cid)
            .all()
        )
        for ch_row in children:
            chi = int(ch_row[0])
            if chi not in chain_ids:
                chain_ids.add(chi)
                queue.append(chi)

    regs_out: list[dict[str, Any]] = []
    regs_q: list[Any] = (
        session.query(ReglementCommercial)
        .filter_by(societe_id=societe_id)
        .order_by(ReglementCommercial.date_reglement.asc(), ReglementCommercial.id.asc())
        .all()
    )
    for rg in regs_q:
        if not rg.imputations_json:
            continue
        try:
            imps = json.loads(str(rg.imputations_json))
        except Exception:
            continue
        mnt_imp = round(
            sum(
                float(im.get("montant") or 0.0)
                for im in (imps or [])
                if isinstance(im, dict) and im.get("document_id") is not None and int(im["document_id"]) in chain_ids
            ),
            3,
        )
        if mnt_imp <= 0.005:
            continue
        regs_out.append({
            "id": int(rg.id),
            "date_reglement": str(rg.date_reglement or "")[:10],
            "mode_paiement": str(rg.mode_paiement or ""),
            "reference": str(rg.reference or ""),
            "banque": str(rg.banque or ""),
            "date_echeance": str(rg.date_echeance or "")[:10],
            "montant_impute": mnt_imp,
            "montant_brut": round(float(rg.montant_brut or 0.0), 3),
            "montant_rs": round(float(rg.montant_rs or 0.0), 3),
            "montant_net": round(float(rg.montant_net or 0.0), 3),
            "est_acompte": bool(rg.est_acompte),
            "notes": str(rg.notes or ""),
        })

    tot_ttc = round(float(doc.total_ttc or 0.0), 3)
    mnt_rs = round(float(doc.montant_rs or 0.0), 3)
    net_du = round(float(doc.net_a_payer or 0.0), 3) if mnt_rs > 0.005 else tot_ttc
    mnt_paye = round(float(doc.montant_paye or 0.0), 3)
    reste = round(max(0.0, net_du - mnt_paye), 3)

    return {
        "document": {
            "id": int(doc.id),
            "numero": str(doc.numero),
            "type_doc": str(doc.type_doc),
            "sens": str(doc.sens),
            "date_doc": str(doc.date_doc or ""),
            "tiers_nom": str(doc.tiers_nom or ""),
            "statut": str(doc.statut or ""),
            "total_ttc": tot_ttc,
            "montant_rs": mnt_rs,
            "net_a_payer": net_du,
            "montant_paye": mnt_paye,
            "reste_a_payer": reste,
        },
        "reglements": regs_out,
    }


def enregistrer_reglement_commercial(
    session: Any,
    societe_id: int,
    sens: str,
    tiers_id: Optional[int],
    tiers_nom: str,
    date_reglement: str,
    mode_paiement: str,
    imputations: list[dict[str, Any]],
    taux_rs: float = 0.0,
    code_rs: str = "RS_MARCHE",
    intitule_rs: str = "Retenue à la source fournisseur",
    reference: str = "",
    banque: str = "",
    date_echeance: Optional[str] = None,
    est_acompte: bool = False,
    notes: str = "",
) -> Any:
    """Enregistre un règlement commercial (partiel, multi-moyens ou groupé) aligné avec :
      • `DocumentCommercial.montant_paye`
      • `FactureVente` / `FactureAchat` (`montant_paye`, `date_paiement`, `mode_paiement`)
      • `MoyenPaiement` (Trésorerie)
      • `RetenueSource` / `RetenueDetail` (TEJ) si `sens == 'FOURNISSEUR'` et `taux_rs > 0`
    """
    from models import (
        DocumentCommercial,
        FactureAchat,
        FactureVente,
        ReglementCommercial,
        RetenueDetail,
        RetenueSource,
    )

    s_norm = (sens or "CLIENT").strip().upper()
    dt_obj = _parse_iso_date(date_reglement)
    tot_brut = sum((_d(imp.get("montant") or 0) for imp in (imputations or [])), Decimal("0"))
    if tot_brut <= Decimal("0.005"):
        raise ValueError("Le montant du règlement doit être strictement positif.")

    tx_rs_d = max(Decimal("0"), _d(taux_rs)) if s_norm == "FOURNISSEUR" else Decimal("0")
    m_rs = (tot_brut * tx_rs_d / Decimal("100")) if tx_rs_d > 0 else Decimal("0")
    m_net = tot_brut - m_rs

    # 1. Si RS fournisseur -> créer RetenueDetail dans la déclaration du mois de paiement (TEJ)
    rd_id: Optional[int] = None
    first_fa_id: Optional[int] = None
    if s_norm == "FOURNISSEUR" and m_rs > Decimal("0.005"):
        decl = _get_or_create_open_declaration(session, societe_id, dt_obj)
        rs_row: Any = (
            session.query(RetenueSource)
            .filter_by(declaration_id=decl.id, code=code_rs)
            .first()
        )
        if rs_row is None:
            rs_row = RetenueSource(
                declaration_id=decl.id,
                code=code_rs,
                intitule=intitule_rs,
                assiette=0.0,
                taux=float(tx_rs_d),
                montant=0.0,
            )
            session.add(rs_row)
            session.flush()

        for imp in (imputations or []):
            doc_i: Any = session.query(DocumentCommercial).filter_by(id=int(imp["document_id"]), societe_id=societe_id).first()
            if doc_i is not None and doc_i.facture_achat_id is not None:
                first_fa_id = int(doc_i.facture_achat_id)
                break

        rd: Any = RetenueDetail(
            retenue_id=rs_row.id,
            declaration_id=decl.id,
            tiers_id=tiers_id,
            nom_beneficiaire=tiers_nom,
            facture_achat_id=first_fa_id,
            code_retenue=code_rs,
            intitule_retenue=intitule_rs,
            mois=dt_obj.month,
            base_retenue=_r3(tot_brut),
            taux_retenue=float(tx_rs_d),
            montant_retenue=_r3(m_rs),
            date_paiement=dt_obj.strftime("%d/%m/%Y"),
        )
        session.add(rd)
        session.flush()
        rd_id = int(rd.id)
        rs_row.assiette = _r3(_d(rs_row.assiette) + tot_brut)
        rs_row.montant = _r3(_d(rs_row.montant) + m_rs)

    # 2. Imputer sur chaque document + synchroniser FactureVente / FactureAchat
    for imp in (imputations or []):
        doc_id = imp.get("document_id")
        mnt_i = _d(imp.get("montant") or 0)
        if not doc_id or mnt_i <= 0:
            continue
        doc: Any = session.query(DocumentCommercial).filter_by(id=int(doc_id), societe_id=societe_id).first()
        if doc is None:
            continue
        doc.montant_paye = _r3(_d(doc.montant_paye) + mnt_i)
        if s_norm == "FOURNISSEUR" and m_rs > 0:
            doc.montant_rs = _r3(_d(doc.montant_rs) + (mnt_i * tx_rs_d / Decimal("100")))
            doc.net_a_payer = _r3(_d(doc.total_ttc) - _d(doc.montant_rs))
        if doc.facture_vente_id is not None:
            fv: Any = session.get(FactureVente, int(doc.facture_vente_id))
            if fv is not None:
                fv.montant_paye = _r3(_d(fv.montant_paye) + mnt_i)
                fv.date_paiement = dt_obj
                fv.mode_paiement = mode_paiement
                fv.reference_paiement = reference or fv.reference_paiement
        if doc.facture_achat_id is not None:
            fa: Any = session.get(FactureAchat, int(doc.facture_achat_id))
            if fa is not None:
                fa.montant_paye = _r3(_d(fa.montant_paye) + mnt_i)
                fa.date_paiement = dt_obj
                fa.mode_paiement = mode_paiement
                fa.reference_paiement = reference or fa.reference_paiement
                if rd_id is not None and getattr(fa, "retenue_detail_id", None) is None:
                    fa.retenue_detail_id = rd_id
        # Propager automatiquement le règlement aux BL/BR et Factures déjà créés depuis ce BC / BL / BR
        if str(doc.type_doc or "").upper() in ("DEVIS", "BC", "BL", "BR"):
            _propager_reglement_vers_descendants(
                session, societe_id, doc, mnt_i, dt_obj, mode_paiement, reference, rd_id=rd_id
            )
        # Remonter automatiquement le règlement vers les documents sources (Facture -> BL/BR -> BC)
        if str(doc.type_doc or "").upper() in ("BL", "BR", "FACTURE"):
            _propager_reglement_vers_ascendants(session, societe_id, doc, mnt_i)

    reg = ReglementCommercial(
        societe_id=societe_id,
        sens=s_norm,
        tiers_id=tiers_id,
        tiers_nom=tiers_nom,
        date_reglement=dt_obj.isoformat(),
        mode_paiement=mode_paiement,
        reference=(reference or "").strip() or None,
        banque=(banque or "").strip() or None,
        date_echeance=(date_echeance or "").strip()[:10] or None,
        montant_brut=_r3(tot_brut),
        montant_rs=_r3(m_rs),
        montant_net=_r3(m_net),
        est_acompte=bool(est_acompte),
        imputations_json=json.dumps(imputations),
        moyen_paiement_id=None,
        retenue_detail_id=rd_id,
        notes=(notes or "").strip() or None,
    )
    session.add(reg)
    session.flush()
    return reg
