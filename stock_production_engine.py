#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
stock_production_engine.py — Moteur pur Python (sans Qt) de Gestion des Stocks multi-dépôts (CUMP),
Nomenclatures (BOM multi-niveaux anti-cycle), Ordres de Fabrication (OF) et Analyse des Besoins (Achat vs Production).
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

TYPE_ARTICLE_ACHAT = "ACHAT"
TYPE_ARTICLE_PRODUCTION = "PRODUCTION"
TYPE_ARTICLE_SERVICE = "SERVICE"

VALO_CMUP = "CMUP"
VALO_FIFO = "FIFO"
VALO_LIFO = "LIFO"
VALID_VALO_METHODS: tuple[str, ...] = (VALO_CMUP, VALO_FIFO, VALO_LIFO)

VALID_TYPES_ARTICLE: tuple[str, ...] = (
    TYPE_ARTICLE_ACHAT,
    TYPE_ARTICLE_PRODUCTION,
    TYPE_ARTICLE_SERVICE,
)


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _r4(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


# =============================================================================
# FAMILLES & SOUS-FAMILLES D'ARTICLES (HÉRITAGE TVA / FODEC / COMPTES SCE)
# =============================================================================

def creer_famille_article(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    parent_id: Optional[int] = None,
    taux_tva_defaut: Optional[float] = None,
    soumis_fodec_defaut: Optional[bool] = None,
    taux_fodec_defaut: Optional[float] = None,
    compte_achat_sce_defaut: Optional[str] = None,
    compte_vente_sce_defaut: Optional[str] = None,
    compte_stock_sce_defaut: Optional[str] = None,
    methode_valorisation_defaut: Optional[str] = None,
    couleur_pos: Optional[str] = None,
    description: str = "",
) -> Any:
    """Crée une Famille (`parent_id=None`) ou Sous-Famille (`parent_id=famille.id`).
    Si `parent_id` est renseigné, tout paramètre fiscal/comptable laissé à `None` hérite automatiquement de la Famille parente.
    """
    from models import FamilleArticle

    c_clean = (code or "").strip().upper()
    n_clean = (nom or "").strip()
    if not c_clean or not n_clean:
        raise ValueError("Code et nom de la famille sont obligatoires.")

    dup = session.query(FamilleArticle.id).filter_by(societe_id=societe_id, code=c_clean).first()
    if dup is not None:
        raise ValueError(f"Une famille portant le code « {c_clean} » existe déjà.")

    parent: Any = None
    if parent_id is not None:
        parent = session.query(FamilleArticle).filter_by(id=parent_id, societe_id=societe_id).first()
        if parent is None:
            raise ValueError("Famille parente introuvable.")
        if parent.parent_id is not None:
            raise ValueError("Une sous-famille doit être rattachée à une famille racine (2 niveaux max).")

    tva_eff = float(taux_tva_defaut) if taux_tva_defaut is not None else (float(parent.taux_tva_defaut) if parent is not None else 19.0)
    fod_eff = soumis_fodec_defaut if soumis_fodec_defaut is not None else (bool(parent.soumis_fodec_defaut) if parent is not None else False)
    tfod_eff = float(taux_fodec_defaut) if taux_fodec_defaut is not None else (float(parent.taux_fodec_defaut) if parent is not None else 1.0)
    c_ach = (compte_achat_sce_defaut or (str(parent.compte_achat_sce_defaut) if parent is not None else "607000")).strip()
    c_vte = (compte_vente_sce_defaut or (str(parent.compte_vente_sce_defaut) if parent is not None else "707000")).strip()
    c_stk = (compte_stock_sce_defaut or (str(parent.compte_stock_sce_defaut) if parent is not None else "370000")).strip()
    m_val = (methode_valorisation_defaut or (str(parent.methode_valorisation_defaut) if parent is not None else VALO_CMUP)).strip().upper()
    if m_val not in VALID_VALO_METHODS:
        m_val = VALO_CMUP
    col_eff = (couleur_pos or (str(parent.couleur_pos) if parent is not None and parent.couleur_pos else "#0284C7")).strip()

    fam: Any = FamilleArticle(
        societe_id=societe_id,
        parent_id=parent_id,
        code=c_clean[:40],
        nom=n_clean[:150],
        description=(description or "").strip() or None,
        taux_tva_defaut=tva_eff,
        soumis_fodec_defaut=fod_eff,
        taux_fodec_defaut=tfod_eff,
        compte_achat_sce_defaut=c_ach,
        compte_vente_sce_defaut=c_vte,
        compte_stock_sce_defaut=c_stk,
        methode_valorisation_defaut=m_val,
        couleur_pos=col_eff,
        actif=True,
    )
    session.add(fam)
    session.flush()
    return fam


def get_defaults_fiscaux_article(
    session: Any,
    societe_id: int,
    famille_id: Optional[int] = None,
    sous_famille_id: Optional[int] = None,
) -> dict[str, Any]:
    """Résout la configuration TVA / FODEC / Comptes SCE héritée (Sous-Famille > Famille > défaut 19 %)."""
    from models import FamilleArticle

    src: Any = None
    if sous_famille_id is not None:
        src = session.query(FamilleArticle).filter_by(id=sous_famille_id, societe_id=societe_id).first()
    if src is None and famille_id is not None:
        src = session.query(FamilleArticle).filter_by(id=famille_id, societe_id=societe_id).first()

    if src is None:
        return {
            "taux_tva": 19.0,
            "soumis_fodec": False,
            "taux_fodec": 1.0,
            "compte_achat_sce": "607000",
            "compte_vente_sce": "707000",
            "compte_stock_sce": "370000",
            "methode_valorisation": VALO_CMUP,
            "categorie": "Général",
            "couleur_pos": "#0284C7",
        }
    return {
        "taux_tva": float(src.taux_tva_defaut or 19.0),
        "soumis_fodec": bool(src.soumis_fodec_defaut),
        "taux_fodec": float(src.taux_fodec_defaut or 1.0),
        "compte_achat_sce": str(src.compte_achat_sce_defaut or "607000"),
        "compte_vente_sce": str(src.compte_vente_sce_defaut or "707000"),
        "compte_stock_sce": str(src.compte_stock_sce_defaut or "370000"),
        "methode_valorisation": str(src.methode_valorisation_defaut or VALO_CMUP),
        "categorie": str(src.nom or "Général"),
        "couleur_pos": str(src.couleur_pos or "#0284C7"),
    }


def creer_article_avec_heritage(
    session: Any,
    societe_id: int,
    reference: str,
    designation: str,
    famille_id: Optional[int] = None,
    sous_famille_id: Optional[int] = None,
    **kwargs: Any,
) -> Any:
    """Crée un `Article` en héritant automatiquement TVA, FODEC, méthode de valorisation et comptes SCE."""
    from models import Article

    defs = get_defaults_fiscaux_article(session, societe_id, famille_id=famille_id, sous_famille_id=sous_famille_id)
    art_kw: dict[str, Any] = {
        "societe_id": societe_id,
        "famille_id": famille_id,
        "sous_famille_id": sous_famille_id,
        "reference": reference.strip(),
        "designation": designation.strip(),
        "categorie": kwargs.pop("categorie", defs["categorie"]),
        "taux_tva": kwargs.pop("taux_tva", defs["taux_tva"]),
        "soumis_fodec": kwargs.pop("soumis_fodec", defs["soumis_fodec"]),
        "taux_fodec": kwargs.pop("taux_fodec", defs["taux_fodec"]),
        "compte_achat_sce": kwargs.pop("compte_achat_sce", defs["compte_achat_sce"]),
        "compte_vente_sce": kwargs.pop("compte_vente_sce", defs["compte_vente_sce"]),
        "compte_stock_sce": kwargs.pop("compte_stock_sce", defs["compte_stock_sce"]),
        "methode_valorisation": kwargs.pop("methode_valorisation", defs["methode_valorisation"]),
    }
    art_kw.update(kwargs)
    art: Any = Article(**art_kw)
    session.add(art)
    session.flush()
    return art


def ensure_default_depot(session: Any, societe_id: int) -> Any:
    """Retourne le dépôt par défaut de la société, ou crée `PRINCIPAL` s'il n'existe pas encore."""
    from models import DepotStock

    dep: Any = (
        session.query(DepotStock)
        .filter_by(societe_id=societe_id, est_defaut=True, actif=True)
        .first()
    )
    if dep is not None:
        return dep
    dep = (
        session.query(DepotStock)
        .filter_by(societe_id=societe_id, actif=True)
        .order_by(DepotStock.id.asc())
        .first()
    )
    if dep is not None:
        dep.est_defaut = True
        session.flush()
        return dep
    dep = DepotStock(
        societe_id=societe_id,
        code="PRINCIPAL",
        nom="Dépôt Principal",
        type_depot="MAGASIN",
        est_defaut=True,
        actif=True,
    )
    session.add(dep)
    session.flush()
    return dep


def get_or_create_stock_depot(session: Any, societe_id: int, article_id: int, depot_id: int) -> Any:
    from models import StockDepot

    sd: Any = (
        session.query(StockDepot)
        .filter_by(societe_id=societe_id, article_id=article_id, depot_id=depot_id)
        .first()
    )
    if sd is None:
        sd = StockDepot(
            societe_id=societe_id,
            article_id=article_id,
            depot_id=depot_id,
            stock_physique=0.0,
            stock_reserve=0.0,
            cump_depot=0.0,
        )
        session.add(sd)
        session.flush()
    return sd


def _stock_en_commande_article(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: Optional[int] = None,
) -> Decimal:
    """Calcule la quantité attendue (en commande) = BC Fournisseurs validés/partiels + OF actifs."""
    from models import DocumentCommercial, LigneDocumentCommercial, OrdreFabrication

    q_bc = (
        session.query(LigneDocumentCommercial)
        .join(DocumentCommercial, LigneDocumentCommercial.document_id == DocumentCommercial.id)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.sens == "ACHAT",
            DocumentCommercial.type_doc == "BC",
            DocumentCommercial.statut.in_(("VALIDE", "PARTIEL")),
            LigneDocumentCommercial.article_id == article_id,
        )
    )
    if depot_id is not None:
        q_bc = q_bc.filter(DocumentCommercial.depot_id == depot_id)
    en_bc = Decimal("0")
    for lg in q_bc.all():
        reste = _d(lg.quantite) - _d(lg.quantite_livree)
        if reste > 0:
            en_bc += reste

    q_of = session.query(OrdreFabrication).filter(
        OrdreFabrication.societe_id == societe_id,
        OrdreFabrication.article_pf_id == article_id,
        OrdreFabrication.statut.in_(("PLANIFIE", "EN_ATTENTE_MP", "EN_COURS")),
    )
    if depot_id is not None:
        q_of = q_of.filter(OrdreFabrication.depot_pf_id == depot_id)
    en_of = Decimal("0")
    for of in q_of.all():
        reste_of = _d(of.quantite_prevue) - _d(of.quantite_produite)
        if reste_of > 0:
            en_of += reste_of

    # Quantités en transit via Bons de Transfert EXPEDIE vers ce magasin (ou tous magasins)
    from models import BonTransfert, LigneBonTransfert
    q_bt = (
        session.query(LigneBonTransfert)
        .join(BonTransfert, LigneBonTransfert.bon_transfert_id == BonTransfert.id)
        .filter(
            BonTransfert.societe_id == societe_id,
            BonTransfert.statut == "EXPEDIE",
            LigneBonTransfert.article_id == article_id,
        )
    )
    if depot_id is not None:
        q_bt = q_bt.filter(BonTransfert.depot_dest_id == depot_id)
    en_transit = Decimal("0")
    for lbt in q_bt.all():
        reste_bt = _d(lbt.quantite_expediee) - _d(lbt.quantite_recue)
        if reste_bt > 0:
            en_transit += reste_bt

    return en_bc + en_of + en_transit


def get_stock_article_global(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: Optional[int] = None,
) -> dict[str, Any]:
    """Retourne le stock Réel (physique), Réservé, Disponible, Attendu (BC/OF), Virtuel, CUMP et valeur
    (au niveau Global multi-magasins si `depot_id is None`, ou pour un magasin précis)."""
    from models import Article, StockDepot

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        return {
            "stock_physique": 0.0, "stock_reel": 0.0, "stock_reserve": 0.0,
            "stock_disponible": 0.0, "stock_en_commande": 0.0, "stock_virtuel": 0.0,
            "cump": 0.0, "valeur_stock": 0.0, "valeur_stock_virtuel": 0.0,
            "methode_valorisation": VALO_CMUP,
        }

    q = session.query(StockDepot).filter_by(societe_id=societe_id, article_id=article_id)
    if depot_id is not None:
        q = q.filter_by(depot_id=depot_id)
    rows: list[Any] = q.all()

    phys = sum((_d(r.stock_physique) for r in rows), Decimal("0"))
    res = sum((_d(r.stock_reserve) for r in rows), Decimal("0"))
    meth = str(getattr(art, "methode_valorisation", VALO_CMUP) or VALO_CMUP).upper()
    if meth in (VALO_FIFO, VALO_LIFO) and phys > 0:
        from models import CoucheStock
        q_cs = session.query(CoucheStock).filter(
            CoucheStock.societe_id == societe_id,
            CoucheStock.article_id == article_id,
            CoucheStock.quantite_restante > 0.00001,
        )
        if depot_id is not None:
            q_cs = q_cs.filter(CoucheStock.depot_id == depot_id)
        couches: list[Any] = q_cs.all()
        if couches:
            val = sum((_d(c.quantite_restante) * _d(c.cout_unitaire) for c in couches), Decimal("0"))
        else:
            val = sum((_d(r.stock_physique) * _d(r.cump_depot) for r in rows if _d(r.stock_physique) > 0), Decimal("0"))
    else:
        val = sum((_d(r.stock_physique) * _d(r.cump_depot) for r in rows if _d(r.stock_physique) > 0), Decimal("0"))
    cump = (val / phys) if phys > 0 else _d(art.cump or art.prix_achat_ht or 0)
    disp = phys - res
    en_cmd = _stock_en_commande_article(session, societe_id, article_id, depot_id=depot_id)
    virt = phys - res + en_cmd
    val_virt = max(Decimal("0"), virt) * cump
    return {
        "stock_physique": _r4(phys),
        "stock_reel": _r4(phys),
        "stock_reserve": _r4(res),
        "stock_disponible": _r4(disp),
        "stock_en_commande": _r4(en_cmd),
        "stock_virtuel": _r4(virt),
        "cump": _r3(cump),
        "valeur_stock": _r3(val),
        "valeur_stock_virtuel": _r3(val_virt),
        "methode_valorisation": meth,
    }


def calculer_stock_par_magasin_article(session: Any, societe_id: int, article_id: int) -> dict[str, Any]:
    """Retourne la répartition détaillée (Réel, Réservé, Attendu, Virtuel) d'un article magasin par magasin + Global."""
    from models import DepotStock

    depots: list[Any] = session.query(DepotStock).filter_by(societe_id=societe_id, actif=True).order_by(DepotStock.id).all()
    par_mag: list[dict[str, Any]] = []
    for dep in depots:
        st = get_stock_article_global(session, societe_id, article_id, depot_id=int(dep.id))
        par_mag.append({
            "depot_id": int(dep.id),
            "depot_code": str(dep.code),
            "depot_nom": str(dep.nom),
            **st,
        })
    glob = get_stock_article_global(session, societe_id, article_id, depot_id=None)
    return {"par_magasin": par_mag, "global": glob}


def get_historique_mouvements_article(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: Optional[int] = None,
    type_mvt: Optional[str] = None,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
) -> dict[str, Any]:
    """Retourne la fiche de stock (Kardex) complète d'un article :
    - synthèse stock (réel, réservé, attendu, virtuel, méthode CMUP/FIFO/LIFO, valeur)
    - liste chronologique des mouvements filtrés (avec dépôt, document/OF lié, lot, commentaire)
    - totaux entrées/sorties sur la sélection
    - couches de stock ouvertes (lots FIFO/LIFO restants).
    """
    from models import Article, CoucheStock, DepotStock, DocumentCommercial, MouvementStock, OrdreFabrication

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        raise ValueError("Article introuvable.")

    st = get_stock_article_global(session, societe_id, article_id, depot_id=depot_id)
    depots_map: dict[int, str] = {
        int(d.id): f"{d.code} — {d.nom}"
        for d in session.query(DepotStock).filter_by(societe_id=societe_id).all()
    }

    q = session.query(MouvementStock).filter_by(societe_id=societe_id, article_id=article_id)
    if depot_id is not None:
        q = q.filter(MouvementStock.depot_id == depot_id)
    if type_mvt:
        q = q.filter(MouvementStock.type_mvt == type_mvt.strip().upper())
    if date_debut:
        q = q.filter(MouvementStock.date_mvt >= date_debut.strip())
    if date_fin:
        q = q.filter(MouvementStock.date_mvt <= date_fin.strip())

    mvts: list[Any] = q.order_by(MouvementStock.date_mvt.asc(), MouvementStock.id.asc()).all()

    doc_ids = {int(m.document_id) for m in mvts if m.document_id is not None}
    of_ids = {int(m.ordre_fabrication_id) for m in mvts if m.ordre_fabrication_id is not None}
    docs_map: dict[int, str] = {}
    if doc_ids:
        for dc in session.query(DocumentCommercial).filter(DocumentCommercial.id.in_(doc_ids)).all():
            docs_map[int(dc.id)] = f"{dc.type_doc} {dc.numero}"
    ofs_map: dict[int, str] = {}
    if of_ids:
        for of in session.query(OrdreFabrication).filter(OrdreFabrication.id.in_(of_ids)).all():
            ofs_map[int(of.id)] = f"OF {of.numero}"

    rows_out: list[dict[str, Any]] = []
    tot_ent_q = Decimal("0")
    tot_sor_q = Decimal("0")
    tot_ent_v = Decimal("0")
    tot_sor_v = Decimal("0")

    for m in mvts:
        q_val = _d(m.quantite)
        cu_val = _d(m.cout_unitaire)
        v_val = _d(m.valeur_totale)
        is_entree = q_val >= 0
        q_ent = q_val if is_entree else Decimal("0")
        q_sor = abs(q_val) if not is_entree else Decimal("0")
        if is_entree:
            tot_ent_q += q_ent
            tot_ent_v += abs(v_val)
        else:
            tot_sor_q += q_sor
            tot_sor_v += abs(v_val)

        ref_parts: list[str] = []
        if m.document_id is not None and int(m.document_id) in docs_map:
            ref_parts.append(docs_map[int(m.document_id)])
        if m.ordre_fabrication_id is not None and int(m.ordre_fabrication_id) in ofs_map:
            ref_parts.append(ofs_map[int(m.ordre_fabrication_id)])
        if m.numero_lot:
            ref_parts.append(f"Lot {m.numero_lot}")
        if m.commentaire:
            ref_parts.append(str(m.commentaire))

        rows_out.append({
            "id": int(m.id),
            "date_mvt": str(m.date_mvt or ""),
            "depot_id": int(m.depot_id),
            "depot_nom": depots_map.get(int(m.depot_id), f"Dépôt #{m.depot_id}"),
            "type_mvt": str(m.type_mvt or ""),
            "sens": "ENTREE" if is_entree else "SORTIE",
            "quantite_signee": _r4(q_val),
            "quantite_entree": _r4(q_ent),
            "quantite_sortie": _r4(q_sor),
            "cout_unitaire": _r3(cu_val),
            "valeur_totale": _r3(abs(v_val)),
            "stock_apres": _r4(_d(m.stock_apres)),
            "cump_apres": _r3(_d(m.cump_apres)),
            "numero_lot": str(m.numero_lot or ""),
            "date_peremption": str(m.date_peremption or ""),
            "reference_motif": " · ".join(ref_parts),
            "commentaire": str(m.commentaire or ""),
        })

    # Couches ouvertes (FIFO / LIFO)
    q_c = session.query(CoucheStock).filter(
        CoucheStock.societe_id == societe_id,
        CoucheStock.article_id == article_id,
        CoucheStock.quantite_restante > 0.00001,
    )
    if depot_id is not None:
        q_c = q_c.filter(CoucheStock.depot_id == depot_id)
    couches_out: list[dict[str, Any]] = []
    for c in q_c.order_by(CoucheStock.date_entree.asc(), CoucheStock.id.asc()).all():
        qr = _d(c.quantite_restante)
        cu = _d(c.cout_unitaire)
        couches_out.append({
            "id": int(c.id),
            "date_entree": str(c.date_entree or ""),
            "depot_id": int(c.depot_id),
            "depot_nom": depots_map.get(int(c.depot_id), f"Dépôt #{c.depot_id}"),
            "quantite_initiale": _r4(_d(c.quantite_initiale)),
            "quantite_restante": _r4(qr),
            "cout_unitaire": _r3(cu),
            "valeur_restante": _r3(qr * cu),
            "numero_lot": str(c.numero_lot or ""),
            "date_peremption": str(c.date_peremption or ""),
        })

    return {
        "article": {
            "id": int(art.id),
            "reference": str(art.reference or ""),
            "designation": str(art.designation or ""),
            "unite": str(art.unite or "PCE"),
            "type_article": str(art.type_article or TYPE_ARTICLE_ACHAT),
            "methode_valorisation": str(getattr(art, "methode_valorisation", VALO_CMUP) or VALO_CMUP).upper(),
            **st,
        },
        "mouvements": rows_out,
        "totaux": {
            "nb_mouvements": len(rows_out),
            "total_entrees": _r4(tot_ent_q),
            "total_sorties": _r4(tot_sor_q),
            "valeur_entrees": _r3(tot_ent_v),
            "valeur_sorties": _r3(tot_sor_v),
        },
        "couches_ouvertes": couches_out,
    }


def _recompute_article_global_cump(session: Any, societe_id: int, article: Any) -> float:
    from models import StockDepot

    rows: list[Any] = session.query(StockDepot).filter_by(societe_id=societe_id, article_id=article.id).all()
    tot_q = sum((_d(r.stock_physique) for r in rows if _d(r.stock_physique) > 0), Decimal("0"))
    tot_v = sum((_d(r.stock_physique) * _d(r.cump_depot) for r in rows if _d(r.stock_physique) > 0), Decimal("0"))
    if tot_q > 0:
        cump = _r3(tot_v / tot_q)
        article.cump = cump
        return cump
    return float(article.cump or 0.0)


def reserver_stock(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: Optional[int],
    delta_qty: float,
) -> float:
    """Incrémente (>0) ou libère (<0) le stock réservé sur un dépôt (ignore les services)."""
    from models import Article

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None or str(art.type_article or "").upper() == TYPE_ARTICLE_SERVICE:
        return 0.0
    dep_id = depot_id or int(ensure_default_depot(session, societe_id).id)
    sd = get_or_create_stock_depot(session, societe_id, article_id, dep_id)
    new_res = max(Decimal("0"), _d(sd.stock_reserve) + _d(delta_qty))
    sd.stock_reserve = _r4(new_res)
    session.flush()
    return float(sd.stock_reserve)


def enregistrer_mouvement_stock(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: Optional[int],
    type_mvt: str,
    quantite: float,
    cout_unitaire: Optional[float] = None,
    date_mvt: Optional[str] = None,
    document_id: Optional[int] = None,
    ordre_fabrication_id: Optional[int] = None,
    numero_lot: Optional[str] = None,
    date_peremption: Optional[str] = None,
    commentaire: str = "",
    allow_negative: bool = False,
) -> Optional[Any]:
    """Enregistre un mouvement de stock valorisé (CMUP, FIFO ou LIFO selon `Article.methode_valorisation`)
    et met à jour `CoucheStock`, `StockDepot` et `Article.cump`.
    `quantite > 0` = entrée, `quantite < 0` = sortie. Retourne `None` pour un article de type `SERVICE`.
    """
    from models import Article, CoucheStock, MouvementStock

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        raise ValueError(f"Article #{article_id} introuvable.")
    if str(art.type_article or "").upper() == TYPE_ARTICLE_SERVICE:
        return None

    qte_d = _d(quantite)
    if abs(qte_d) <= Decimal("0.00001"):
        return None

    dep_id = depot_id or int(ensure_default_depot(session, societe_id).id)
    sd = get_or_create_stock_depot(session, societe_id, article_id, dep_id)
    meth = str(getattr(art, "methode_valorisation", VALO_CMUP) or VALO_CMUP).upper()
    dt_s = (date_mvt or date.today().isoformat())[:10]

    old_q = _d(sd.stock_physique)
    old_cump = _d(sd.cump_depot) if _d(sd.cump_depot) > 0 else _d(art.cump or art.prix_achat_ht or 0)
    new_q = old_q + qte_d

    if qte_d < 0 and new_q < Decimal("-0.00005") and not allow_negative:
        raise ValueError(
            f"Stock insuffisant pour « {art.reference} — {art.designation} » : "
            f"physique={_r4(old_q)}, sortie demandée={_r4(abs(qte_d))}."
        )

    if qte_d > 0:
        cu_d = _d(cout_unitaire) if (cout_unitaire is not None and _d(cout_unitaire) >= 0) else old_cump
        if old_q > 0 and new_q > 0:
            new_cump = ((old_q * old_cump) + (qte_d * cu_d)) / new_q
        else:
            new_cump = cu_d if cu_d > 0 else old_cump
        val_tot_d = qte_d * cu_d
    else:
        q_out = abs(qte_d)
        if meth in (VALO_FIFO, VALO_LIFO):
            order_cols = (
                (CoucheStock.date_entree.asc(), CoucheStock.id.asc())
                if meth == VALO_FIFO
                else (CoucheStock.date_entree.desc(), CoucheStock.id.desc())
            )
            couches: list[Any] = (
                session.query(CoucheStock)
                .filter(
                    CoucheStock.societe_id == societe_id,
                    CoucheStock.depot_id == dep_id,
                    CoucheStock.article_id == article_id,
                    CoucheStock.quantite_restante > 0.00001,
                )
                .order_by(*order_cols)
                .all()
            )
            reste_out = q_out
            cout_out_tot = Decimal("0")
            for c_obj in couches:
                if reste_out <= Decimal("0.00001"):
                    break
                dispo_c = _d(c_obj.quantite_restante)
                take = min(dispo_c, reste_out)
                cout_out_tot += take * _d(c_obj.cout_unitaire)
                c_obj.quantite_restante = _r4(dispo_c - take)
                reste_out -= take
            if reste_out > Decimal("0.00001"):
                cout_out_tot += reste_out * old_cump
            val_tot_d = cout_out_tot
            cu_d = (cout_out_tot / q_out) if q_out > 0 else old_cump
            # Recalcul du coût moyen des couches restantes pour sd.cump_depot
            rem_couches: list[Any] = (
                session.query(CoucheStock)
                .filter(
                    CoucheStock.societe_id == societe_id,
                    CoucheStock.depot_id == dep_id,
                    CoucheStock.article_id == article_id,
                    CoucheStock.quantite_restante > 0.00001,
                )
                .all()
            )
            rem_q = sum((_d(c.quantite_restante) for c in rem_couches), Decimal("0"))
            rem_v = sum((_d(c.quantite_restante) * _d(c.cout_unitaire) for c in rem_couches), Decimal("0"))
            new_cump = (rem_v / rem_q) if rem_q > 0 else old_cump
        else:
            cu_d = old_cump
            new_cump = old_cump
            val_tot_d = q_out * cu_d
            # Consommer aussi les couches en FIFO pour cohérence en cas de changement ultérieur de méthode
            couches_cmup: list[Any] = (
                session.query(CoucheStock)
                .filter(
                    CoucheStock.societe_id == societe_id,
                    CoucheStock.depot_id == dep_id,
                    CoucheStock.article_id == article_id,
                    CoucheStock.quantite_restante > 0.00001,
                )
                .order_by(CoucheStock.date_entree.asc(), CoucheStock.id.asc())
                .all()
            )
            reste_c = q_out
            for c_obj in couches_cmup:
                if reste_c <= Decimal("0.00001"):
                    break
                dispo_c = _d(c_obj.quantite_restante)
                take = min(dispo_c, reste_c)
                c_obj.quantite_restante = _r4(dispo_c - take)
                reste_c -= take

    sd.stock_physique = _r4(new_q)
    sd.cump_depot = _r3(new_cump)
    session.flush()
    _recompute_article_global_cump(session, societe_id, art)

    val_tot = _r3(val_tot_d)
    mvt: Any = MouvementStock(
        societe_id=societe_id,
        depot_id=dep_id,
        article_id=article_id,
        date_mvt=dt_s,
        type_mvt=(type_mvt or "INVENTAIRE").strip().upper(),
        quantite=_r4(qte_d),
        cout_unitaire=_r3(cu_d),
        valeur_totale=val_tot,
        stock_apres=_r4(new_q),
        cump_apres=_r3(new_cump),
        numero_lot=(numero_lot or "").strip() or None,
        date_peremption=(date_peremption or "").strip()[:10] or None,
        document_id=document_id,
        ordre_fabrication_id=ordre_fabrication_id,
        commentaire=(commentaire or "").strip()[:300] or None,
    )
    session.add(mvt)
    session.flush()

    if qte_d > 0:
        session.add(CoucheStock(
            societe_id=societe_id,
            depot_id=dep_id,
            article_id=article_id,
            date_entree=dt_s,
            quantite_initiale=_r4(qte_d),
            quantite_restante=_r4(qte_d),
            cout_unitaire=_r3(cu_d),
            numero_lot=(numero_lot or "").strip() or None,
            date_peremption=(date_peremption or "").strip()[:10] or None,
            mouvement_entree_id=int(mvt.id),
        ))
        session.flush()
    return mvt


def transferer_stock_depots(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_source_id: int,
    depot_dest_id: int,
    quantite: float,
    date_mvt: Optional[str] = None,
    commentaire: str = "",
) -> tuple[Any, Any]:
    """Transfère une quantité d'un dépôt à un autre au CUMP du dépôt source."""
    if depot_source_id == depot_dest_id:
        raise ValueError("Les dépôts source et destination doivent être différents.")
    qte = abs(float(quantite))
    if qte <= 0.0001:
        raise ValueError("La quantité à transférer doit être strictement positive.")

    sd_src = get_or_create_stock_depot(session, societe_id, article_id, depot_source_id)
    cump_src = float(sd_src.cump_depot or 0.0)
    m_out = enregistrer_mouvement_stock(
        session, societe_id, article_id, depot_source_id,
        type_mvt="TRANSFERT_SORTIE", quantite=-qte, cout_unitaire=cump_src,
        date_mvt=date_mvt, commentaire=commentaire or f"Transfert vers dépôt #{depot_dest_id}",
        allow_negative=False,
    )
    m_in = enregistrer_mouvement_stock(
        session, societe_id, article_id, depot_dest_id,
        type_mvt="TRANSFERT_ENTREE", quantite=qte, cout_unitaire=float(m_out.cout_unitaire) if m_out else cump_src,
        date_mvt=date_mvt, commentaire=commentaire or f"Transfert depuis dépôt #{depot_source_id}",
    )
    return m_out, m_in


def _next_bon_transfert_numero(
    session: Any,
    societe_id: int,
    exercice: int,
    depot_id: Optional[int] = None,
    mois: Optional[int] = None,
) -> str:
    from models import BonTransfert
    from numerotation_engine import construire_prefixe_complet, generer_prochain_numero, resoudre_souche_numerotation

    cfg = resoudre_souche_numerotation(session, societe_id, "BON_TRANSFERT", depot_id=depot_id)
    pref_full = construire_prefixe_complet(cfg, exercice, mois=mois, is_brouillon=False)
    rows = (
        session.query(BonTransfert.numero)
        .filter(BonTransfert.societe_id == societe_id, BonTransfert.numero.like(f"{pref_full}%"))
        .all()
    )
    return generer_prochain_numero(
        session, societe_id, "BON_TRANSFERT", [str(r[0]) for r in rows],
        exercice, mois=mois, depot_id=depot_id,
    )


def creer_bon_transfert(
    session: Any,
    societe_id: int,
    depot_source_id: int,
    depot_dest_id: int,
    lignes: list[dict[str, Any]],
    date_transfert: Optional[str] = None,
    transporteur: str = "",
    immatriculation: str = "",
    expediteur: str = "",
    motif: str = "",
    notes: str = "",
) -> Any:
    """Crée un Bon de Transfert Inter-Magasins multi-articles en statut `BROUILLON` (numéroté `BT-AAAA-NNNNN`)."""
    from models import Article, BonTransfert, LigneBonTransfert

    if depot_source_id == depot_dest_id:
        raise ValueError("Le magasin source et le magasin destination doivent être différents.")
    if not lignes:
        raise ValueError("Un bon de transfert doit contenir au moins un article.")

    dt_s = (date_transfert or date.today().isoformat())[:10]
    ex = int(dt_s[:4])
    mois_bt = int(dt_s[5:7]) if len(dt_s) >= 7 and dt_s[5:7].isdigit() else None
    num = _next_bon_transfert_numero(session, societe_id, ex, depot_id=depot_source_id, mois=mois_bt)

    bon: Any = BonTransfert(
        societe_id=societe_id,
        numero=num,
        exercice=ex,
        date_transfert=dt_s,
        depot_source_id=depot_source_id,
        depot_dest_id=depot_dest_id,
        statut="BROUILLON",
        transporteur=(transporteur or "").strip() or None,
        immatriculation=(immatriculation or "").strip() or None,
        expediteur=(expediteur or "").strip() or None,
        motif=(motif or "").strip() or None,
        notes=(notes or "").strip() or None,
        valeur_totale=0.0,
    )
    session.add(bon)
    session.flush()

    tot_val = Decimal("0")
    ordre = 0
    for item in lignes:
        aid = int(item["article_id"])
        qte = _d(item.get("quantite") or item.get("quantite_demandee") or 0)
        if qte <= 0:
            continue
        art: Any = session.query(Article).filter_by(id=aid, societe_id=societe_id).first()
        if art is None:
            raise ValueError(f"Article #{aid} introuvable.")
        if str(art.type_article or "").upper() == TYPE_ARTICLE_SERVICE:
            raise ValueError(f"L'article de service « {art.reference} » ne peut pas être transféré.")
        ordre += 1
        sd_src = get_or_create_stock_depot(session, societe_id, aid, depot_source_id)
        cu_est = _d(sd_src.cump_depot or art.cump or art.prix_achat_ht or 0)
        val_est = qte * cu_est
        tot_val += val_est
        session.add(LigneBonTransfert(
            bon_transfert_id=int(bon.id),
            societe_id=societe_id,
            ordre=ordre,
            article_id=aid,
            reference=str(art.reference or ""),
            designation=str(item.get("designation") or art.designation or ""),
            unite=str(art.unite or "PCE"),
            quantite_demandee=_r4(qte),
            quantite_expediee=0.0,
            quantite_recue=0.0,
            cout_unitaire=_r3(cu_est),
            valeur_totale=_r3(val_est),
            numero_lot=str(item.get("numero_lot") or "").strip() or None,
            commentaire=str(item.get("commentaire") or "").strip() or None,
        ))
    if ordre == 0:
        raise ValueError("Aucune quantité strictement positive dans les lignes du bon de transfert.")

    bon.valeur_totale = _r3(tot_val)
    session.flush()
    return bon


def expedier_bon_transfert(
    session: Any,
    societe_id: int,
    bon_id: int,
    date_expedition: Optional[str] = None,
    allow_negative: bool = False,
) -> Any:
    """Expédie un Bon de Transfert (`BROUILLON` -> `EXPEDIE`) :
    déstocke le magasin source (`TRANSFERT_SORTIE` au coût exact CMUP/FIFO/LIFO) et met les articles en transit."""
    from models import BonTransfert, DepotStock

    bon: Any = session.query(BonTransfert).filter_by(id=bon_id, societe_id=societe_id).first()
    if bon is None:
        raise ValueError("Bon de transfert introuvable.")
    if str(bon.statut or "").upper() != "BROUILLON":
        raise ValueError(f"Le bon « {bon.numero} » est déjà au statut {bon.statut} (expédition impossible).")

    dt_exp = (date_expedition or date.today().isoformat())[:10]
    dep_dst: Any = session.query(DepotStock).filter_by(id=bon.depot_dest_id).first()
    dst_lbl = str(dep_dst.code) if dep_dst else f"#{bon.depot_dest_id}"

    tot_val = Decimal("0")
    for lg in (bon.lignes or []):
        qte = float(lg.quantite_demandee or 0.0)
        if qte <= 0.0001:
            continue
        m_out = enregistrer_mouvement_stock(
            session, societe_id, int(lg.article_id), int(bon.depot_source_id),
            type_mvt="TRANSFERT_SORTIE", quantite=-qte,
            date_mvt=dt_exp, numero_lot=lg.numero_lot,
            commentaire=f"Bon transfert {bon.numero} → {dst_lbl}",
            allow_negative=allow_negative,
        )
        cu_eff = _d(m_out.cout_unitaire if m_out else lg.cout_unitaire)
        val_eff = _d(m_out.valeur_totale if m_out else (_d(qte) * cu_eff))
        lg.quantite_expediee = round(qte, 4)
        lg.cout_unitaire = _r3(cu_eff)
        lg.valeur_totale = _r3(abs(val_eff))
        tot_val += abs(val_eff)

    bon.statut = "EXPEDIE"
    bon.date_expedition = dt_exp
    bon.valeur_totale = _r3(tot_val)
    session.flush()
    return bon


def receptionner_bon_transfert(
    session: Any,
    societe_id: int,
    bon_id: int,
    date_reception: Optional[str] = None,
    receptionnaire: str = "",
    quantites_recues: Optional[dict[int, float]] = None,
) -> Any:
    """Réceptionne un Bon de Transfert (`EXPEDIE` -> `RECEPTIONNE`) :
    crée les entrées en stock (`TRANSFERT_ENTREE`) dans le magasin destination au coût exact figé à l'expédition."""
    from models import BonTransfert, DepotStock

    bon: Any = session.query(BonTransfert).filter_by(id=bon_id, societe_id=societe_id).first()
    if bon is None:
        raise ValueError("Bon de transfert introuvable.")
    if str(bon.statut or "").upper() != "EXPEDIE":
        raise ValueError(f"Le bon « {bon.numero} » doit être au statut EXPEDIE pour être réceptionné (actuel : {bon.statut}).")

    dt_rec = (date_reception or date.today().isoformat())[:10]
    dep_src: Any = session.query(DepotStock).filter_by(id=bon.depot_source_id).first()
    src_lbl = str(dep_src.code) if dep_src else f"#{bon.depot_source_id}"

    for lg in (bon.lignes or []):
        q_exp = float(lg.quantite_expediee or lg.quantite_demandee or 0.0)
        q_rec = float(quantites_recues.get(int(lg.id), q_exp)) if quantites_recues is not None else q_exp
        q_rec = max(0.0, round(q_rec, 4))
        lg.quantite_recue = q_rec
        if q_rec <= 0.0001:
            continue
        enregistrer_mouvement_stock(
            session, societe_id, int(lg.article_id), int(bon.depot_dest_id),
            type_mvt="TRANSFERT_ENTREE", quantite=q_rec,
            cout_unitaire=float(lg.cout_unitaire or 0.0),
            date_mvt=dt_rec, numero_lot=lg.numero_lot,
            commentaire=f"Réception {bon.numero} ← {src_lbl}",
        )

    bon.statut = "RECEPTIONNE"
    bon.date_reception = dt_rec
    if receptionnaire and receptionnaire.strip():
        bon.receptionnaire = receptionnaire.strip()
    session.flush()
    return bon


def transferer_bon_direct(
    session: Any,
    societe_id: int,
    bon_id: int,
    date_mvt: Optional[str] = None,
    receptionnaire: str = "",
    allow_negative: bool = False,
) -> Any:
    """Expédie puis réceptionne immédiatement un Bon de Transfert en 1 étape."""
    expedier_bon_transfert(session, societe_id, bon_id, date_expedition=date_mvt, allow_negative=allow_negative)
    return receptionner_bon_transfert(session, societe_id, bon_id, date_reception=date_mvt, receptionnaire=receptionnaire)


def annuler_bon_transfert(session: Any, societe_id: int, bon_id: int) -> Any:
    """Annule un Bon de Transfert encore au statut `BROUILLON`."""
    from models import BonTransfert

    bon: Any = session.query(BonTransfert).filter_by(id=bon_id, societe_id=societe_id).first()
    if bon is None:
        raise ValueError("Bon de transfert introuvable.")
    if str(bon.statut or "").upper() != "BROUILLON":
        raise ValueError(f"Impossible d'annuler le bon « {bon.numero} » au statut {bon.statut}. Créez un transfert retour.")
    bon.statut = "ANNULE"
    session.flush()
    return bon


def enregistrer_inventaire_depot(
    session: Any,
    societe_id: int,
    depot_id: int,
    lignes_comptees: list[dict[str, Any]],
    date_mvt: Optional[str] = None,
    generer_od_comptable: bool = False,
    exercice: Optional[int] = None,
) -> dict[str, Any]:
    """Enregistre les écarts d'inventaire physique pour un dépôt et génère optionnellement l'OD SCE de variation de stock."""
    from models import Article

    dt_s = (date_mvt or date.today().isoformat())[:10]
    ex = exercice or int(dt_s[:4])
    ecarts: list[dict[str, Any]] = []
    tot_val_ecart = Decimal("0")
    od_lignes_par_cpt: dict[str, Decimal] = {}

    for item in (lignes_comptees or []):
        aid = int(item["article_id"])
        qte_comptee = _d(item["quantite_comptee"])
        art: Any = session.query(Article).filter_by(id=aid, societe_id=societe_id).first()
        if art is None or str(art.type_article or "").upper() == TYPE_ARTICLE_SERVICE:
            continue
        sd = get_or_create_stock_depot(session, societe_id, aid, depot_id)
        qte_theo = _d(sd.stock_physique)
        delta = qte_comptee - qte_theo
        if abs(delta) <= Decimal("0.0001"):
            continue
        cump = _d(sd.cump_depot or art.cump or art.prix_achat_ht or 0)
        mvt = enregistrer_mouvement_stock(
            session, societe_id, aid, depot_id,
            type_mvt="INVENTAIRE", quantite=_r4(delta), cout_unitaire=_r3(cump),
            date_mvt=dt_s, commentaire=f"Inventaire physique (théo={_r4(qte_theo)}, compté={_r4(qte_comptee)})",
            allow_negative=True,
        )
        val_ecart = delta * cump
        tot_val_ecart += val_ecart
        cpt_stk = str(art.compte_stock_sce or "370000")
        od_lignes_par_cpt[cpt_stk] = od_lignes_par_cpt.get(cpt_stk, Decimal("0")) + val_ecart
        ecarts.append({
            "article_id": aid,
            "reference": str(art.reference),
            "ecart_quantite": _r4(delta),
            "valeur_ecart": _r3(val_ecart),
            "mouvement_id": int(mvt.id) if mvt else None,
        })

    ecriture_od_id: Optional[int] = None
    if generer_od_comptable and od_lignes_par_cpt:
        from comptabilite_engine import creer_ecriture_equilibree, init_plan_comptable_societe

        init_plan_comptable_societe(session, societe_id)
        lignes_od: list[dict[str, Any]] = []
        for cpt_stk, val_d in od_lignes_par_cpt.items():
            mnt = _r3(abs(val_d))
            if mnt <= 0.005:
                continue
            # Contrepartie variation de stock SCE : 603100 (MP 31), 713500 (PF 355), 603700 (Marchandises 37)
            if cpt_stk.startswith("31"):
                cpt_var = "603100"
            elif cpt_stk.startswith("35"):
                cpt_var = "713500"
            else:
                cpt_var = "603700"
            if val_d > 0:
                lignes_od.append({"compte_numero": cpt_stk, "libelle": "Régularisation inventaire (+)", "debit": mnt, "credit": 0.0})
                lignes_od.append({"compte_numero": cpt_var, "libelle": "Variation de stock inventaire", "debit": 0.0, "credit": mnt})
            else:
                lignes_od.append({"compte_numero": cpt_var, "libelle": "Variation de stock inventaire", "debit": mnt, "credit": 0.0})
                lignes_od.append({"compte_numero": cpt_stk, "libelle": "Régularisation inventaire (−)", "debit": 0.0, "credit": mnt})
        if len(lignes_od) >= 2:
            ecr = creer_ecriture_equilibree(
                session, societe_id, ex, "OD", dt_s,
                f"Régularisation inventaire physique dépôt #{depot_id}",
                lignes_od, numero_piece=f"INV-{dt_s}", source_type="INVENTAIRE_STOCK",
            )
            ecriture_od_id = int(ecr.id)

    return {
        "nb_ecarts": len(ecarts),
        "valeur_ecart_net": _r3(tot_val_ecart),
        "ecarts": ecarts,
        "ecriture_od_id": ecriture_od_id,
    }


# =============================================================================
# NOMENCLATURES (BOM MULTI-NIVEAUX ANTI-CYCLE)
# =============================================================================

def _creates_bom_cycle(session: Any, societe_id: int, pf_id: int, comp_id: int) -> bool:
    """Retourne True si l'ajout de `pf_id -> comp_id` crée un cycle direct ou indirect."""
    from models import NomenclatureLigne

    if pf_id == comp_id:
        return True
    visited: set[int] = set()
    stack: list[int] = [comp_id]
    while stack:
        cur = stack.pop()
        if cur == pf_id:
            return True
        if cur in visited:
            continue
        visited.add(cur)
        children = (
            session.query(NomenclatureLigne.composant_id)
            .filter_by(societe_id=societe_id, produit_fini_id=cur)
            .all()
        )
        for (cid,) in children:
            stack.append(int(cid))
    return False


def ajouter_ligne_nomenclature(
    session: Any,
    societe_id: int,
    produit_fini_id: int,
    composant_id: int,
    quantite_requise: float,
    taux_perte_pct: float = 0.0,
    ordre: int = 1,
) -> Any:
    """Ajoute ou met à jour un composant dans la recette (BOM) d'un produit fabriqué."""
    from models import Article, NomenclatureLigne

    pf: Any = session.query(Article).filter_by(id=produit_fini_id, societe_id=societe_id).first()
    comp: Any = session.query(Article).filter_by(id=composant_id, societe_id=societe_id).first()
    if pf is None or comp is None:
        raise ValueError("Produit fini ou composant introuvable.")
    if str(pf.type_article or "").upper() != TYPE_ARTICLE_PRODUCTION:
        raise ValueError(f"L'article « {pf.reference} » doit être de type PRODUCTION pour posséder une nomenclature.")
    if float(quantite_requise) <= 0.0:
        raise ValueError("La quantité requise doit être strictement positive.")
    if _creates_bom_cycle(session, societe_id, produit_fini_id, composant_id):
        raise ValueError("Cycle détecté dans la nomenclature : un produit ne peut pas se contenir lui-même.")

    existing: Any = (
        session.query(NomenclatureLigne)
        .filter_by(societe_id=societe_id, produit_fini_id=produit_fini_id, composant_id=composant_id)
        .first()
    )
    if existing is not None:
        existing.quantite_requise = float(quantite_requise)
        existing.taux_perte_pct = max(0.0, float(taux_perte_pct))
        existing.ordre = ordre
        session.flush()
        return existing

    nl = NomenclatureLigne(
        societe_id=societe_id,
        produit_fini_id=produit_fini_id,
        composant_id=composant_id,
        quantite_requise=float(quantite_requise),
        taux_perte_pct=max(0.0, float(taux_perte_pct)),
        ordre=ordre,
    )
    session.add(nl)
    session.flush()
    return nl


def exploser_nomenclature(
    session: Any,
    societe_id: int,
    produit_fini_id: int,
    quantite: float = 1.0,
    recursif: bool = True,
    depot_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Explose la BOM d'un produit fabriqué et retourne les besoins en composants + disponibilité stock."""
    from models import Article, NomenclatureLigne

    besoins_map: dict[int, Decimal] = {}

    def _walk(pf_id: int, mult: Decimal, depth: int = 0) -> None:
        if depth > 12:
            return
        lignes: list[Any] = (
            session.query(NomenclatureLigne)
            .filter_by(societe_id=societe_id, produit_fini_id=pf_id)
            .order_by(NomenclatureLigne.ordre, NomenclatureLigne.id)
            .all()
        )
        for lg in lignes:
            q_eff = mult * _d(lg.quantite_requise) * (Decimal("1") + _d(lg.taux_perte_pct) / Decimal("100"))
            cid = int(lg.composant_id)
            sub_bom = (
                session.query(NomenclatureLigne.id)
                .filter_by(societe_id=societe_id, produit_fini_id=cid)
                .first()
                if recursif
                else None
            )
            if sub_bom is not None:
                _walk(cid, q_eff, depth + 1)
            else:
                besoins_map[cid] = besoins_map.get(cid, Decimal("0")) + q_eff

    _walk(produit_fini_id, _d(quantite))

    res: list[dict[str, Any]] = []
    for cid, q_req in besoins_map.items():
        art: Any = session.query(Article).filter_by(id=cid, societe_id=societe_id).first()
        if art is None:
            continue
        stk = get_stock_article_global(session, societe_id, cid, depot_id=depot_id)
        q_req_f = _r4(q_req)
        dispo = stk["stock_disponible"]
        manque = _r4(max(Decimal("0"), q_req - _d(dispo)))
        cump = stk["cump"] or float(art.prix_achat_ht or 0.0)
        res.append({
            "composant_id": cid,
            "reference": str(art.reference),
            "designation": str(art.designation),
            "type_article": str(art.type_article),
            "unite": str(art.unite),
            "quantite_requise": q_req_f,
            "stock_disponible": dispo,
            "manque": manque,
            "cump": cump,
            "cout_estime": _r3(q_req * _d(cump)),
            "fournisseur_defaut_tiers_id": art.fournisseur_defaut_tiers_id,
        })
    return res


def calculer_cout_theorique_bom(session: Any, societe_id: int, produit_fini_id: int) -> float:
    """Calcule le coût matière théorique unitaire d'un produit fabriqué à partir de sa BOM."""
    comp = exploser_nomenclature(session, societe_id, produit_fini_id, quantite=1.0, recursif=True)
    return _r3(sum((_d(c["cout_estime"]) for c in comp), Decimal("0")))


# =============================================================================
# ORDRES DE FABRICATION (OF) & COÛT DE REVIENT
# =============================================================================

def _next_of_numero(session: Any, societe_id: int, annee: int) -> str:
    from models import OrdreFabrication

    prefix = f"OF-{annee:04d}-"
    cnt = (
        session.query(OrdreFabrication.id)
        .filter(OrdreFabrication.societe_id == societe_id, OrdreFabrication.numero.like(f"{prefix}%"))
        .count()
    )
    seq = cnt + 1
    while True:
        cand = f"{prefix}{seq:04d}"
        if session.query(OrdreFabrication.id).filter_by(societe_id=societe_id, numero=cand).first() is None:
            return cand
        seq += 1


def creer_ordre_fabrication(
    session: Any,
    societe_id: int,
    article_pf_id: int,
    quantite_prevue: float,
    depot_mp_id: Optional[int] = None,
    depot_pf_id: Optional[int] = None,
    date_lancement: Optional[str] = None,
    document_vente_source_id: Optional[int] = None,
    notes: str = "",
) -> Any:
    """Crée un Ordre de Fabrication (OF), explose la BOM et fixe le statut `PLANIFIE` ou `EN_ATTENTE_MP`."""
    from models import Article, LigneOrdreFabrication, OrdreFabrication

    pf: Any = session.query(Article).filter_by(id=article_pf_id, societe_id=societe_id).first()
    if pf is None:
        raise ValueError("Produit fini introuvable.")
    if str(pf.type_article or "").upper() != TYPE_ARTICLE_PRODUCTION:
        raise ValueError(f"L'article « {pf.reference} » n'est pas de type PRODUCTION.")
    if float(quantite_prevue) <= 0.0:
        raise ValueError("La quantité prévue doit être strictement positive.")

    dep_def = int(ensure_default_depot(session, societe_id).id)
    d_mp = depot_mp_id or dep_def
    d_pf = depot_pf_id or dep_def
    dt_l = (date_lancement or date.today().isoformat())[:10]
    annee = int(dt_l[:4])

    besoins = exploser_nomenclature(session, societe_id, article_pf_id, quantite=quantite_prevue, recursif=True, depot_id=d_mp)
    manque_mp = any(b["manque"] > 0.0001 for b in besoins)
    statut = "EN_ATTENTE_MP" if manque_mp else "PLANIFIE"

    of: Any = OrdreFabrication(
        societe_id=societe_id,
        numero=_next_of_numero(session, societe_id, annee),
        article_pf_id=article_pf_id,
        depot_mp_id=d_mp,
        depot_pf_id=d_pf,
        quantite_prevue=float(quantite_prevue),
        quantite_produite=0.0,
        quantite_rebut=0.0,
        date_lancement=dt_l,
        statut=statut,
        document_vente_source_id=document_vente_source_id,
        notes=(notes or "").strip() or None,
    )
    session.add(of)
    session.flush()

    cout_mp = Decimal("0")
    for b in besoins:
        lgo = LigneOrdreFabrication(
            ordre_fabrication_id=of.id,
            article_mp_id=int(b["composant_id"]),
            quantite_theorique=float(b["quantite_requise"]),
            quantite_consommee=0.0,
            cout_unitaire_cump=float(b["cump"]),
            ecart_quantite=0.0,
        )
        session.add(lgo)
        cout_mp += _d(b["quantite_requise"]) * _d(b["cump"])

    of.cout_matieres = _r3(cout_mp)
    of.cout_total = _r3(cout_mp)
    of.cout_unitaire_revient = _r3(cout_mp / _d(quantite_prevue)) if float(quantite_prevue) > 0 else 0.0
    session.flush()
    return of


def cloturer_ordre_fabrication(
    session: Any,
    societe_id: int,
    of_id: int,
    quantite_produite: Optional[float] = None,
    quantite_rebut: float = 0.0,
    heures_mo: float = 0.0,
    taux_horaire_mo: float = 0.0,
    frais_atelier: float = 0.0,
    date_cloture: Optional[str] = None,
    consommations_reelles: Optional[dict[int, float]] = None,
    allow_negative_mp: bool = False,
) -> Any:
    """Clôture un OF : sort les MP consommées au CUMP, calcule le coût de revient complet et entre les PF en stock."""
    from models import OrdreFabrication

    of: Any = session.query(OrdreFabrication).filter_by(id=of_id, societe_id=societe_id).first()
    if of is None:
        raise ValueError("Ordre de Fabrication introuvable.")
    if str(of.statut or "").upper() in ("TERMINE", "ANNULE"):
        raise ValueError(f"Cet OF est déjà au statut {of.statut}.")

    q_prod = float(quantite_produite if quantite_produite is not None else of.quantite_prevue)
    if q_prod <= 0.0:
        raise ValueError("La quantité produite doit être strictement positive.")

    dt_c = (date_cloture or date.today().isoformat())[:10]
    dep_def = int(ensure_default_depot(session, societe_id).id)
    d_mp = int(of.depot_mp_id or dep_def)
    d_pf = int(of.depot_pf_id or dep_def)

    cout_mp_reel = Decimal("0")
    for lgo in (of.lignes or []):
        mp_id = int(lgo.article_mp_id)
        q_cons = float(
            consommations_reelles[mp_id]
            if (consommations_reelles and mp_id in consommations_reelles)
            else lgo.quantite_theorique
        )
        if q_cons > 0.0001:
            m_out = enregistrer_mouvement_stock(
                session, societe_id, mp_id, d_mp,
                type_mvt="SORTIE_PROD_MP", quantite=-q_cons,
                date_mvt=dt_c, ordre_fabrication_id=int(of.id),
                commentaire=f"Consommation {of.numero}",
                allow_negative=allow_negative_mp,
            )
            cump_u = float(m_out.cout_unitaire) if m_out else float(lgo.cout_unitaire_cump or 0.0)
            lgo.quantite_consommee = q_cons
            lgo.cout_unitaire_cump = cump_u
            lgo.ecart_quantite = _r4(_d(q_cons) - _d(lgo.quantite_theorique))
            cout_mp_reel += _d(q_cons) * _d(cump_u)

    cout_mo = _d(heures_mo) * _d(taux_horaire_mo)
    cout_tot = cout_mp_reel + cout_mo + _d(frais_atelier)
    cout_unit = cout_tot / _d(q_prod)

    enregistrer_mouvement_stock(
        session, societe_id, int(of.article_pf_id), d_pf,
        type_mvt="ENTREE_PROD_PF", quantite=q_prod, cout_unitaire=_r3(cout_unit),
        date_mvt=dt_c, ordre_fabrication_id=int(of.id),
        commentaire=f"Entrée production {of.numero} (rebut={quantite_rebut})",
    )

    of.quantite_produite = q_prod
    of.quantite_rebut = max(0.0, float(quantite_rebut))
    of.date_cloture = dt_c
    of.heures_mo = float(heures_mo)
    of.taux_horaire_mo = float(taux_horaire_mo)
    of.frais_atelier = float(frais_atelier)
    of.cout_matieres = _r3(cout_mp_reel)
    of.cout_total = _r3(cout_tot)
    of.cout_unitaire_revient = _r3(cout_unit)
    of.statut = "TERMINE"
    session.flush()
    return of


# =============================================================================
# MOTEUR DE BESOINS (AIGUILLAGE AUTOMATIQUE ACHAT vs PRODUCTION)
# =============================================================================

def analyser_besoins_approvisionnement(
    session: Any,
    societe_id: int,
    lignes_demande: Optional[list[dict[str, Any]]] = None,
    depot_id: Optional[int] = None,
) -> dict[str, Any]:
    """Analyse les besoins (sur une demande client ou sur l'ensemble du catalogue sous `stock_min`)
    et aiguille automatiquement vers :
      • `a_acheter` : articles `ACHAT` + MP manquantes pour les articles `PRODUCTION`
      • `a_produire` : articles `PRODUCTION` nécessitant un Ordre de Fabrication (OF)
    """
    from models import Article

    demandes: list[tuple[Any, Decimal]] = []
    if lignes_demande is not None:
        for item in lignes_demande:
            aid = item.get("article_id")
            if not aid:
                continue
            art: Any = session.query(Article).filter_by(id=int(aid), societe_id=societe_id).first()
            if art is None or str(art.type_article or "").upper() == TYPE_ARTICLE_SERVICE:
                continue
            q_dem = _d(item.get("quantite") or 0)
            stk = get_stock_article_global(session, societe_id, int(art.id), depot_id=depot_id)
            manque = q_dem - _d(stk["stock_disponible"])
            if manque > Decimal("0.0001"):
                demandes.append((art, manque))
    else:
        arts: list[Any] = (
            session.query(Article)
            .filter_by(societe_id=societe_id, actif=True)
            .filter(Article.type_article != TYPE_ARTICLE_SERVICE)
            .all()
        )
        for art in arts:
            stk = get_stock_article_global(session, societe_id, int(art.id), depot_id=depot_id)
            s_min = _d(art.stock_min or 0)
            s_max = _d(art.stock_max or 0)
            disp = _d(stk["stock_disponible"])
            if disp < s_min:
                cible = s_max if s_max > s_min else s_min
                manque = cible - disp
                if manque > Decimal("0.0001"):
                    demandes.append((art, manque))

    a_acheter_map: dict[int, dict[str, Any]] = {}
    a_produire: list[dict[str, Any]] = []

    def _add_achat(art_obj: Any, qty: Decimal, origine: str) -> None:
        aid = int(art_obj.id)
        if aid not in a_acheter_map:
            a_acheter_map[aid] = {
                "article_id": aid,
                "reference": str(art_obj.reference),
                "designation": str(art_obj.designation),
                "unite": str(art_obj.unite),
                "quantite_a_commander": 0.0,
                "prix_achat_ht": float(art_obj.prix_achat_ht or 0.0),
                "fournisseur_defaut_tiers_id": art_obj.fournisseur_defaut_tiers_id,
                "origines": [],
            }
        a_acheter_map[aid]["quantite_a_commander"] = _r4(_d(a_acheter_map[aid]["quantite_a_commander"]) + qty)
        if origine not in a_acheter_map[aid]["origines"]:
            a_acheter_map[aid]["origines"].append(origine)

    for art, manque in demandes:
        t_art = str(art.type_article or TYPE_ARTICLE_ACHAT).upper()
        if t_art == TYPE_ARTICLE_PRODUCTION:
            comp = exploser_nomenclature(session, societe_id, int(art.id), quantite=_r4(manque), recursif=True, depot_id=depot_id)
            mp_manquantes = [c for c in comp if c["manque"] > 0.0001]
            a_produire.append({
                "article_id": int(art.id),
                "reference": str(art.reference),
                "designation": str(art.designation),
                "unite": str(art.unite),
                "quantite_a_produire": _r4(manque),
                "composants": comp,
                "mp_manquantes": mp_manquantes,
            })
            for mp in mp_manquantes:
                mp_art: Any = session.query(Article).filter_by(id=int(mp["composant_id"]), societe_id=societe_id).first()
                if mp_art is not None:
                    _add_achat(mp_art, _d(mp["manque"]), f"MP pour OF {art.reference}")
        else:
            _add_achat(art, manque, "Réapprovisionnement / Besoin client")

    return {
        "a_acheter": list(a_acheter_map.values()),
        "a_produire": a_produire,
    }
