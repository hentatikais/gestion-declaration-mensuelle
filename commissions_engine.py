#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
commissions_engine.py — Moteur pur Python (sans Qt) de gestion des Commerciaux et calcul des Commissions
(pourcentage sur CA HT / CA TTC / Marge HT, ou montant fixe par unité / par ligne selon Famille ou Article).
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

TYPE_COMM_POURCENTAGE = "POURCENTAGE"
TYPE_COMM_FIXE_UNITE = "FIXE_UNITE"
TYPE_COMM_FIXE_LIGNE = "FIXE_LIGNE"

BASE_CA_HT = "CA_HT"
BASE_CA_TTC = "CA_TTC"
BASE_MARGE_HT = "MARGE_HT"

DECL_FACTURE_VALIDEE = "FACTURE_VALIDEE"
DECL_FACTURE_ENCAISSEE = "FACTURE_ENCAISSEE"


def _d(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def creer_commercial(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    taux_commission_defaut: float = 0.0,
    base_calcul: str = BASE_CA_HT,
    declenchement: str = DECL_FACTURE_VALIDEE,
    objectif_mensuel_ht: float = 0.0,
    telephone: str = "",
    email: str = "",
    tiers_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    notes: str = "",
) -> Any:
    """Crée une fiche Commercial / Représentant."""
    from models import CommercialVendeur

    c_norm = (code or "").strip().upper()
    n_norm = (nom or "").strip()
    if not c_norm or not n_norm:
        raise ValueError("Code et nom du commercial sont obligatoires.")
    bc = (base_calcul or BASE_CA_HT).strip().upper()
    if bc not in (BASE_CA_HT, BASE_CA_TTC, BASE_MARGE_HT):
        raise ValueError(f"Base de calcul invalide : {base_calcul}")
    decl = (declenchement or DECL_FACTURE_VALIDEE).strip().upper()
    if decl not in (DECL_FACTURE_VALIDEE, DECL_FACTURE_ENCAISSEE):
        raise ValueError(f"Déclenchement invalide : {declenchement}")

    cm: Any = CommercialVendeur(
        societe_id=societe_id,
        code=c_norm,
        nom=n_norm,
        telephone=(telephone or "").strip() or None,
        email=(email or "").strip() or None,
        tiers_id=tiers_id,
        depot_id=depot_id,
        taux_commission_defaut=max(0.0, min(100.0, float(taux_commission_defaut or 0.0))),
        base_calcul=bc,
        declenchement=decl,
        objectif_mensuel_ht=max(0.0, round(float(objectif_mensuel_ht or 0.0), 3)),
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(cm)
    session.flush()
    return cm


def creer_regle_commission(
    session: Any,
    societe_id: int,
    type_commission: str = TYPE_COMM_POURCENTAGE,
    valeur: float = 0.0,
    commercial_id: Optional[int] = None,
    famille_id: Optional[int] = None,
    article_id: Optional[int] = None,
    notes: str = "",
) -> Any:
    """Crée une règle de commission (Pourcentage, Fixe par unité ou Fixe par ligne) par Commercial / Famille / Article."""
    from models import RegleCommission

    tc = (type_commission or TYPE_COMM_POURCENTAGE).strip().upper()
    if tc not in (TYPE_COMM_POURCENTAGE, TYPE_COMM_FIXE_UNITE, TYPE_COMM_FIXE_LIGNE):
        raise ValueError(f"Type de commission invalide : {type_commission}")
    val_f = float(valeur or 0.0)
    if val_f < 0:
        raise ValueError("La valeur de commission ne peut pas être négative.")
    if tc == TYPE_COMM_POURCENTAGE and val_f > 100.0:
        raise ValueError("Un taux de commission en pourcentage ne peut pas dépasser 100 %.")
    if famille_id is None and article_id is None and commercial_id is None:
        raise ValueError("Ciblez au moins un commercial, une famille ou un article.")

    rc: Any = RegleCommission(
        societe_id=societe_id,
        commercial_id=commercial_id,
        famille_id=famille_id,
        article_id=article_id,
        type_commission=tc,
        valeur=round(val_f, 3),
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(rc)
    session.flush()
    return rc


def resoudre_regle_commission(
    regles: list[Any],
    commercial: Any,
    article_id: Optional[int] = None,
    famille_id: Optional[int] = None,
    sous_famille_id: Optional[int] = None,
) -> dict[str, Any]:
    """Résout la règle de commission applicable par priorité :
      1. Commercial + Article
      2. Commercial + Sous-Famille
      3. Commercial + Famille
      4. Global + Article
      5. Global + Sous-Famille
      6. Global + Famille
      7. Taux par défaut du Commercial
    """
    cid = int(commercial.id)
    best: Any = None
    best_score = -1

    for r in regles:
        if not getattr(r, "actif", True):
            continue
        r_cid = int(r.commercial_id) if r.commercial_id is not None else None
        r_aid = int(r.article_id) if r.article_id is not None else None
        r_fid = int(r.famille_id) if r.famille_id is not None else None

        if r_cid is not None and r_cid != cid:
            continue
        if r_aid is not None and (article_id is None or r_aid != article_id):
            continue
        if r_fid is not None and r_fid not in {x for x in (famille_id, sous_famille_id) if x is not None}:
            continue
        if r_aid is None and r_fid is None:
            # Règle générique pour le commercial (sans famille/article)
            scope_score = 0
        elif r_aid is not None:
            scope_score = 3
        elif sous_famille_id is not None and r_fid == sous_famille_id:
            scope_score = 2
        else:
            scope_score = 1

        score = (10 if r_cid is not None else 0) + scope_score
        if score > best_score:
            best_score = score
            best = r

    if best is not None:
        return {
            "type_commission": str(best.type_commission or TYPE_COMM_POURCENTAGE).upper(),
            "valeur": float(best.valeur or 0.0),
            "source": "REGLE",
        }
    return {
        "type_commission": TYPE_COMM_POURCENTAGE,
        "valeur": float(commercial.taux_commission_defaut or 0.0),
        "source": "DEFAUT",
    }


def calculer_commissions_periode(
    session: Any,
    societe_id: int,
    date_debut: str,
    date_fin: str,
    commercial_id: Optional[int] = None,
) -> dict[str, Any]:
    """Calcule les commissions de chaque commercial sur les Factures et Avoirs validés de la période."""
    from models import Article, CommercialVendeur, DocumentCommercial, FamilleArticle, RegleCommission

    d_deb = date_debut[:10]
    d_fin = date_fin[:10]

    q_cm = session.query(CommercialVendeur).filter_by(societe_id=societe_id)
    if commercial_id is not None:
        q_cm = q_cm.filter_by(id=commercial_id)
    commerciaux: list[Any] = q_cm.order_by(CommercialVendeur.nom).all()
    if not commerciaux:
        return {"periode": (d_deb, d_fin), "commerciaux": [], "total_ca_ht": 0.0, "total_commissions": 0.0}

    regles: list[Any] = session.query(RegleCommission).filter_by(societe_id=societe_id, actif=True).all()
    arts_map: dict[int, Any] = {
        int(a.id): a for a in session.query(Article).filter_by(societe_id=societe_id).all()
    }
    fams_map: dict[int, str] = {
        int(f.id): str(f.nom) for f in session.query(FamilleArticle).filter_by(societe_id=societe_id).all()
    }

    res_list: list[dict[str, Any]] = []
    grand_ca = Decimal("0")
    grand_comm = Decimal("0")

    for cm in commerciaux:
        cid = int(cm.id)
        docs: list[Any] = (
            session.query(DocumentCommercial)
            .filter(
                DocumentCommercial.societe_id == societe_id,
                DocumentCommercial.sens == "VENTE",
                DocumentCommercial.type_doc.in_(("FACTURE", "AVOIR")),
                DocumentCommercial.statut == "VALIDE",
                DocumentCommercial.commercial_id == cid,
                DocumentCommercial.date_doc >= d_deb,
                DocumentCommercial.date_doc <= d_fin,
            )
            .order_by(DocumentCommercial.date_doc.asc(), DocumentCommercial.id.asc())
            .all()
        )

        ca_ht = Decimal("0")
        ca_ttc = Decimal("0")
        marge_ht = Decimal("0")
        comm_tot = Decimal("0")
        par_famille: dict[str, Decimal] = {}
        details: list[dict[str, Any]] = []

        for doc in docs:
            is_avoir = str(doc.type_doc).upper() == "AVOIR"
            sign = Decimal("-1") if is_avoir else Decimal("1")

            # Prorata d'encaissement si déclenchement = FACTURE_ENCAISSEE
            ratio = Decimal("1")
            if not is_avoir and str(cm.declenchement or DECL_FACTURE_VALIDEE).upper() == DECL_FACTURE_ENCAISSEE:
                ttc_d = _d(doc.total_ttc)
                paye_d = _d(doc.montant_paye)
                ratio = min(Decimal("1"), paye_d / ttc_d) if ttc_d > 0 else Decimal("0")
                if ratio <= 0:
                    continue

            for lg in (doc.lignes or []):
                aid = int(lg.article_id) if lg.article_id is not None else None
                art = arts_map.get(aid) if aid is not None else None
                fid = int(art.famille_id) if (art is not None and art.famille_id is not None) else None
                sfid = int(art.sous_famille_id) if (art is not None and art.sous_famille_id is not None) else None
                fam_lbl = fams_map.get(sfid or fid or -1, "Général")

                qte = _d(lg.quantite)
                lg_ht = _d(lg.total_ht)
                lg_ttc = _d(lg.total_ttc)
                lg_marge = lg_ht - (qte * _d(lg.cout_cump_unitaire))

                rule = resoudre_regle_commission(regles, cm, article_id=aid, famille_id=fid, sous_famille_id=sfid)
                tc = rule["type_commission"]
                val = _d(rule["valeur"])

                if tc == TYPE_COMM_FIXE_UNITE:
                    comm_lg = qte * val * ratio * sign
                elif tc == TYPE_COMM_FIXE_LIGNE:
                    comm_lg = val * ratio * sign
                else:
                    bc = str(cm.base_calcul or BASE_CA_HT).upper()
                    assiette = lg_ttc if bc == BASE_CA_TTC else (lg_marge if bc == BASE_MARGE_HT else lg_ht)
                    comm_lg = assiette * val / Decimal("100") * ratio * sign

                ca_ht += lg_ht * sign * ratio
                ca_ttc += lg_ttc * sign * ratio
                marge_ht += lg_marge * sign * ratio
                comm_tot += comm_lg
                par_famille[fam_lbl] = par_famille.get(fam_lbl, Decimal("0")) + comm_lg

                details.append({
                    "date_doc": str(doc.date_doc),
                    "numero": str(doc.numero),
                    "type_doc": str(doc.type_doc),
                    "client": str(doc.tiers_nom or ""),
                    "designation": str(lg.designation or ""),
                    "famille": fam_lbl,
                    "quantite": float(qte * sign),
                    "ca_ht": _r3(lg_ht * sign * ratio),
                    "regle": f"{float(val):g} %" if tc == TYPE_COMM_POURCENTAGE else f"{_r3(val)} DT/{'u' if tc == TYPE_COMM_FIXE_UNITE else 'lg'}",
                    "commission": _r3(comm_lg),
                })

        obj_ht = _d(cm.objectif_mensuel_ht)
        att_pct = float((ca_ht * Decimal("100") / obj_ht).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if obj_ht > 0 else 0.0
        grand_ca += ca_ht
        grand_comm += comm_tot

        res_list.append({
            "commercial_id": cid,
            "code": str(cm.code),
            "nom": str(cm.nom),
            "base_calcul": str(cm.base_calcul),
            "declenchement": str(cm.declenchement),
            "nb_docs": len(docs),
            "ca_ht": _r3(ca_ht),
            "ca_ttc": _r3(ca_ttc),
            "marge_ht": _r3(marge_ht),
            "objectif_ht": _r3(obj_ht),
            "atteinte_pct": att_pct,
            "commission_totale": _r3(comm_tot),
            "par_famille": {k: _r3(v) for k, v in par_famille.items()},
            "details": details,
        })

    return {
        "periode": (d_deb, d_fin),
        "commerciaux": res_list,
        "total_ca_ht": _r3(grand_ca),
        "total_commissions": _r3(grand_comm),
    }
