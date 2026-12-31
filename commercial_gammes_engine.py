# -*- coding: utf-8 -*-
"""Moteur Sage 100 Lot 3.4 — Gammes / Variantes d'articles & Contremarque commerciale (BC Client -> BC Fournisseur).

- Gammes / Variantes : génération matricielle (ex: Taille × Couleur) avec codes uniques,
  prix optionnel par déclinaison, suivi de stock individuel et code-barres.
- Contremarque : création directe d'un Bon de Commande Fournisseur (`ACHAT / BC`) lié
  à un Bon de Commande Client (`VENTE / BC`) via `source_doc_id` et détection des doublons.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional


def creer_variante_article(
    session: Any,
    societe_id: int,
    article_id: int,
    attribut_1_val: str,
    attribut_1_nom: str = "Taille",
    attribut_2_val: str = "",
    attribut_2_nom: str = "Couleur",
    code_variante: str = "",
    code_barres: str = "",
    prix_vente_ht_override: Optional[float] = None,
    stock_initial: float = 0.0,
) -> Any:
    """Crée une variante unique rattachée à un article parent."""
    from models import Article, GammeVarianteArticle

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        raise ValueError("Article parent introuvable.")
    v1 = (attribut_1_val or "").strip()
    v2 = (attribut_2_val or "").strip()
    if not v1:
        raise ValueError("La valeur de l'attribut 1 est obligatoire.")

    if not code_variante.strip():
        parts = [str(art.reference or f"ART{art.id}").strip().upper(), v1.upper()]
        if v2:
            parts.append(v2.upper())
        code_variante = "-".join("".join(ch if ch.isalnum() else "" for ch in p) for p in parts if p)
    code_u = code_variante.strip().upper()[:80]

    existing: Any = (
        session.query(GammeVarianteArticle)
        .filter_by(societe_id=societe_id, code_variante=code_u)
        .first()
    )
    if existing is not None:
        raise ValueError(f"La variante « {code_u} » existe déjà.")

    var: Any = GammeVarianteArticle(
        societe_id=societe_id,
        article_id=article_id,
        code_variante=code_u,
        attribut_1_nom=(attribut_1_nom or "Taille").strip()[:40],
        attribut_1_val=v1[:60],
        attribut_2_nom=(attribut_2_nom or "").strip()[:40] if v2 else None,
        attribut_2_val=v2[:60] if v2 else None,
        code_barres=(code_barres or "").strip()[:80] or None,
        prix_vente_ht_override=round(float(prix_vente_ht_override), 3) if prix_vente_ht_override is not None else None,
        stock_actuel=round(max(0.0, float(stock_initial or 0.0)), 3),
        actif=True,
    )
    session.add(var)
    session.flush()
    return var


def generer_matrice_gammes(
    session: Any,
    societe_id: int,
    article_id: int,
    valeurs_axe_1: list[str],
    valeurs_axe_2: Optional[list[str]] = None,
    nom_axe_1: str = "Taille",
    nom_axe_2: str = "Couleur",
    stock_initial_par_variante: float = 0.0,
) -> list[Any]:
    """Génère automatiquement toutes les déclinaisons (Axe 1 × Axe 2) en ignorant les doublons."""
    from models import Article, GammeVarianteArticle

    art: Any = session.query(Article).filter_by(id=article_id, societe_id=societe_id).first()
    if art is None:
        raise ValueError("Article parent introuvable.")
    ax1 = [v.strip() for v in (valeurs_axe_1 or []) if v and v.strip()]
    ax2 = [v.strip() for v in (valeurs_axe_2 or []) if v and v.strip()] or [""]
    if not ax1:
        raise ValueError("Fournissez au moins une valeur pour l'axe 1.")

    created: list[Any] = []
    base_ref = "".join(ch if ch.isalnum() else "" for ch in str(art.reference or f"ART{art.id}").upper())
    for v1 in ax1:
        s1 = "".join(ch if ch.isalnum() else "" for ch in v1.upper())
        for v2 in ax2:
            s2 = "".join(ch if ch.isalnum() else "" for ch in v2.upper())
            code_v = f"{base_ref}-{s1}" + (f"-{s2}" if s2 else "")
            if session.query(GammeVarianteArticle).filter_by(societe_id=societe_id, code_variante=code_v).first():
                continue
            var = creer_variante_article(
                session, societe_id, article_id,
                attribut_1_val=v1, attribut_1_nom=nom_axe_1,
                attribut_2_val=v2, attribut_2_nom=nom_axe_2,
                code_variante=code_v,
                stock_initial=stock_initial_par_variante,
            )
            created.append(var)
    return created


def ajuster_stock_variante(session: Any, societe_id: int, variante_id: int, delta_qty: float) -> Any:
    """Ajuste le stock d'une variante (interdit le passage négatif)."""
    from models import GammeVarianteArticle

    var: Any = session.query(GammeVarianteArticle).filter_by(id=variante_id, societe_id=societe_id).first()
    if var is None:
        raise ValueError("Variante introuvable.")
    new_q = round(float(var.stock_actuel or 0.0) + float(delta_qty), 3)
    if new_q < -0.0001:
        raise ValueError(f"Stock insuffisant pour la variante « {var.code_variante} » (actuel : {var.stock_actuel}).")
    var.stock_actuel = max(0.0, new_q)
    session.flush()
    return var


def lister_variantes_article(session: Any, societe_id: int, article_id: int) -> list[dict[str, Any]]:
    from models import Article, GammeVarianteArticle

    art: Any = session.get(Article, article_id)
    base_prix = float(art.prix_vente_ht or 0.0) if art is not None else 0.0
    rows: list[Any] = (
        session.query(GammeVarianteArticle)
        .filter_by(societe_id=societe_id, article_id=article_id, actif=True)
        .order_by(GammeVarianteArticle.id)
        .all()
    )
    out: list[dict[str, Any]] = []
    for v in rows:
        out.append({
            "id": int(v.id),
            "code_variante": str(v.code_variante),
            "attribut_1": f"{v.attribut_1_nom}: {v.attribut_1_val}",
            "attribut_2": f"{v.attribut_2_nom}: {v.attribut_2_val}" if v.attribut_2_val else "",
            "code_barres": str(v.code_barres or ""),
            "prix_vente_ht": float(v.prix_vente_ht_override if v.prix_vente_ht_override is not None else base_prix),
            "stock_actuel": float(v.stock_actuel or 0.0),
        })
    return out


def creer_contremarque_bc_fournisseur(
    session: Any,
    societe_id: int,
    bc_client_id: int,
    fournisseur_id: Optional[int] = None,
    date_doc: Optional[str] = None,
    autoriser_doublon: bool = False,
) -> Any:
    """Crée un Bon de Commande Fournisseur (`ACHAT / BC`) en contremarque d'un BC Client (`VENTE / BC`).

    - Copie les lignes (quantités, références, désignations, TVA, FODEC) avec le `prix_achat_ht` de chaque article.
    - Lie le BC fournisseur au BC client via `source_doc_id` et `[CONTREMARQUE <numéro BC client>]`.
    """
    from commercial_engine import creer_document_commercial
    from models import Article, DocumentCommercial, Tiers

    bc_cli: Any = (
        session.query(DocumentCommercial)
        .filter_by(id=bc_client_id, societe_id=societe_id, sens="VENTE", type_doc="BC")
        .first()
    )
    if bc_cli is None:
        raise ValueError("Bon de Commande Client introuvable.")
    if not bc_cli.lignes:
        raise ValueError("Le Bon de Commande Client ne contient aucune ligne.")

    marker = f"[CONTREMARQUE {bc_cli.numero}]"
    if not autoriser_doublon:
        ex: Any = (
            session.query(DocumentCommercial)
            .filter(
                DocumentCommercial.societe_id == societe_id,
                DocumentCommercial.sens == "ACHAT",
                DocumentCommercial.type_doc == "BC",
                DocumentCommercial.source_doc_id == bc_client_id,
            )
            .first()
        )
        if ex is not None:
            raise ValueError(f"Une contremarque existe déjà pour {bc_cli.numero} : {ex.numero}.")

    f_nom = "Fournisseur à préciser"
    f_id = fournisseur_id
    if f_id is not None:
        f_obj: Any = session.get(Tiers, f_id)
        if f_obj is not None:
            f_nom = str(f_obj.nom or f_nom)
    else:
        # Utiliser le fournisseur par défaut du 1er article si renseigné
        for lg in bc_cli.lignes:
            if lg.article_id:
                a0: Any = session.get(Article, lg.article_id)
                if a0 is not None and a0.fournisseur_defaut_tiers_id:
                    f_id = int(a0.fournisseur_defaut_tiers_id)
                    f_obj2: Any = session.get(Tiers, f_id)
                    if f_obj2 is not None:
                        f_nom = str(f_obj2.nom or f_nom)
                    break

    lignes_ach: list[dict[str, Any]] = []
    for lg in bc_cli.lignes:
        pu_ach = float(lg.prix_unitaire_ht or 0.0)
        if lg.article_id:
            a_obj: Any = session.get(Article, lg.article_id)
            if a_obj is not None and float(a_obj.prix_achat_ht or 0.0) > 0.0:
                pu_ach = float(a_obj.prix_achat_ht)
        lignes_ach.append({
            "article_id": lg.article_id,
            "reference": str(lg.reference or ""),
            "designation": str(lg.designation or ""),
            "unite": str(lg.unite or "PCE"),
            "quantite": float(lg.quantite or 1.0),
            "prix_unitaire_ht": round(pu_ach, 3),
            "taux_tva": float(lg.taux_tva or 19.0),
            "taux_fodec": float(lg.taux_fodec or 0.0),
        })

    bc_fourn = creer_document_commercial(
        session=session,
        societe_id=societe_id,
        sens="ACHAT",
        type_doc="BC",
        date_doc=(date_doc or date.today().isoformat())[:10],
        tiers_id=f_id,
        tiers_nom=f_nom,
        lignes=lignes_ach,
        depot_id=bc_cli.depot_id,
        source_doc_id=int(bc_cli.id),
        notes=f"{marker} Généré depuis BC Client {bc_cli.numero} ({bc_cli.tiers_nom or 'Client'})",
    )
    session.flush()
    return bc_fourn
