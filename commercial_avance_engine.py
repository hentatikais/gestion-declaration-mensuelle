# -*- coding: utf-8 -*-
"""
commercial_avance_engine.py
===========================
Extensions Sage 100 Commercial (Phase 1) :
  1. Plafond d'encours client bloquant (+ dérogation DEPASSEMENT_ENCOURS)
  2. Traçabilité Lots, Numéros de série & sortie FEFO + alertes péremption
  3. Statistiques Commerciales & Palmarès (Top Clients, Top Articles, Familles, Magasins, N vs N-1)
  4. Facturation récurrente / Abonnements commerciaux
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
import json
from typing import Any, Optional


def _parse_date_iso(raw: Optional[str]) -> date:
    s = (raw or "").strip()[:10]
    if len(s) == 10:
        try:
            return date(int(s[:4]), int(s[5:7]), int(s[8:10]))
        except Exception:
            pass
    return date.today()


def _add_months(dt: date, months: int) -> date:
    m_tot = (dt.year * 12 + (dt.month - 1)) + months
    y = m_tot // 12
    m = (m_tot % 12) + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(dt.day, last_day))


# =============================================================================
# 1. PLAFOND D'ENCOURS CLIENT BLOQUANT (SAGE 100)
# =============================================================================

def calculer_encours_client(
    session: Any,
    societe_id: int,
    tiers_id: int,
    exclude_doc_id: Optional[int] = None,
) -> dict[str, Any]:
    """Calcule l'encours client ouvert (Factures impayées + BL non facturés + BC non livrés)
    et le compare au `Tiers.plafond_credit` (0 = illimité)."""
    from models import DocumentCommercial, Tiers

    t: Any = session.query(Tiers).filter_by(id=tiers_id).first()
    plafond = round(float(getattr(t, "plafond_credit", 0.0) or 0.0), 3) if t is not None else 0.0

    q = session.query(DocumentCommercial).filter(
        DocumentCommercial.societe_id == societe_id,
        DocumentCommercial.sens == "VENTE",
        DocumentCommercial.tiers_id == tiers_id,
        DocumentCommercial.type_doc.in_(("FACTURE", "BL", "BC")),
        DocumentCommercial.statut.in_(("VALIDE", "PARTIEL")),
    )
    if exclude_doc_id is not None:
        q = q.filter(DocumentCommercial.id != exclude_doc_id)

    encours = 0.0
    nb_docs = 0
    for d in q.all():
        reste = max(0.0, round(float(d.total_ttc or 0.0) - float(d.montant_paye or 0.0), 3))
        if reste > 0.005:
            encours = round(encours + reste, 3)
            nb_docs += 1

    dispo = round(max(0.0, plafond - encours), 3) if plafond > 0.005 else None
    return {
        "tiers_id": tiers_id,
        "tiers_nom": str(t.nom) if t is not None else f"Client #{tiers_id}",
        "plafond_credit": plafond,
        "encours_actuel": encours,
        "nb_docs_ouverts": nb_docs,
        "disponible": dispo,
        "depassement": bool(plafond > 0.005 and encours > plafond + 0.005),
    }


def verifier_plafond_credit_client(
    session: Any,
    societe_id: int,
    doc: Any,
) -> dict[str, Any]:
    """Vérifie si la validation d'un BC ou BL Vente respecte le plafond d'encours client.
    Autorise si `plafond_credit <= 0`, si `encours + reste_doc <= plafond_credit`,
    ou si une dérogation `DEPASSEMENT_ENCOURS` est `APPROUVEE` (Commercial + Financier)."""
    from models import DemandeDerogationProduction

    if getattr(doc, "tiers_id", None) is None:
        return {"autorise": True, "raison": "Client libre sans plafond configuré."}

    info = calculer_encours_client(session, societe_id, int(doc.tiers_id), exclude_doc_id=int(doc.id))
    plafond = float(info["plafond_credit"])
    if plafond <= 0.005:
        return {"autorise": True, "raison": "Plafond de crédit illimité.", **info}

    reste_doc = max(0.0, round(float(doc.total_ttc or 0.0) - float(doc.montant_paye or 0.0), 3))
    # Si le BL provient d'un BC déjà compté dans l'encours, ne pas le compter deux fois
    enc_base = float(info["encours_actuel"])
    if str(doc.type_doc or "").upper() == "BL" and getattr(doc, "source_doc_id", None) is not None:
        info_no_bc = calculer_encours_client(session, societe_id, int(doc.tiers_id), exclude_doc_id=int(doc.source_doc_id))
        enc_base = min(enc_base, float(info_no_bc["encours_actuel"]))

    enc_projete = round(enc_base + reste_doc, 3)
    if enc_projete <= plafond + 0.005:
        return {
            "autorise": True,
            "raison": f"Encours projeté ({enc_projete:.3f} DT) <= plafond ({plafond:.3f} DT).",
            "encours_projete": enc_projete,
            **info,
        }

    doc_ids_chk = [int(doc.id)]
    if getattr(doc, "source_doc_id", None) is not None:
        doc_ids_chk.append(int(doc.source_doc_id))
    derog: Any = (
        session.query(DemandeDerogationProduction)
        .filter(
            DemandeDerogationProduction.societe_id == societe_id,
            DemandeDerogationProduction.bc_document_id.in_(doc_ids_chk),
            DemandeDerogationProduction.type_derogation == "DEPASSEMENT_ENCOURS",
            DemandeDerogationProduction.statut_global == "APPROUVEE",
        )
        .order_by(DemandeDerogationProduction.id.desc())
        .first()
    )
    if derog is not None:
        return {
            "autorise": True,
            "raison": f"Dérogation encours #{derog.id} APPROUVÉE (Commercial + Financier).",
            "encours_projete": enc_projete,
            **info,
        }

    return {
        "autorise": False,
        "raison": (
            f"Plafond d'encours client dépassé pour « {info['tiers_nom']} » : "
            f"encours projeté {enc_projete:.3f} DT > plafond autorisé {plafond:.3f} DT "
            f"(encours actuel : {enc_base:.3f} DT + document : {reste_doc:.3f} DT). "
            "Encaissez un règlement ou obtenez une dérogation Double Visa (Commercial + Financier)."
        ),
        "encours_projete": enc_projete,
        **info,
    }


# =============================================================================
# 2. TRAÇABILITÉ LOTS, NUMÉROS DE SÉRIE & FEFO (FIRST EXPIRED, FIRST OUT)
# =============================================================================

def enregistrer_lot_serie(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: int,
    numero_lot: str,
    quantite: float,
    type_suivi: str = "LOT",
    numero_serie: Optional[str] = None,
    date_entree: Optional[str] = None,
    date_fabrication: Optional[str] = None,
    date_peremption: Optional[str] = None,
    cout_unitaire: float = 0.0,
    document_entree_id: Optional[int] = None,
    notes: str = "",
) -> Any:
    """Enregistre un Lot ou un Numéro de Série unique en stock."""
    from models import LotSerieStock

    ts = (type_suivi or "LOT").strip().upper()
    if ts not in ("LOT", "SERIE"):
        raise ValueError("type_suivi doit être 'LOT' ou 'SERIE'.")
    num_l = (numero_lot or "").strip()
    num_s = (numero_serie or "").strip() or None
    if ts == "SERIE":
        if not num_s:
            raise ValueError("Le numéro de série est obligatoire pour un suivi par série.")
        existing_s = (
            session.query(LotSerieStock)
            .filter_by(societe_id=societe_id, article_id=article_id, numero_serie=num_s, actif=True)
            .first()
        )
        if existing_s is not None and float(existing_s.quantite_restante or 0.0) > 0.0001:
            raise ValueError(f"Le numéro de série « {num_s} » existe déjà en stock actif.")
        quantite = 1.0
        if not num_l:
            num_l = num_s
    elif not num_l:
        raise ValueError("Le numéro de lot est obligatoire.")

    if float(quantite) <= 0.0:
        raise ValueError("La quantité du lot doit être strictement positive.")

    lot: Any = LotSerieStock(
        societe_id=societe_id,
        article_id=article_id,
        depot_id=depot_id,
        type_suivi=ts,
        numero_lot=num_l,
        numero_serie=num_s,
        date_entree=(date_entree or date.today().isoformat())[:10],
        date_fabrication=(date_fabrication or "").strip()[:10] or None,
        date_peremption=(date_peremption or "").strip()[:10] or None,
        quantite_initiale=round(float(quantite), 4),
        quantite_restante=round(float(quantite), 4),
        cout_unitaire=round(float(cout_unitaire or 0.0), 3),
        document_entree_id=document_entree_id,
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(lot)
    session.flush()
    return lot


def consommer_stock_fefo(
    session: Any,
    societe_id: int,
    article_id: int,
    depot_id: int,
    quantite: float,
    numero_serie: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Prélève une quantité sur les lots ouverts selon la règle **FEFO**
    (*First Expired, First Out* : péremption la plus proche d'abord), ou sur un `numero_serie` exact."""
    from models import LotSerieStock

    q_need = round(float(quantite or 0.0), 4)
    if q_need <= 0.0:
        raise ValueError("La quantité à prélever doit être strictement positive.")

    q = session.query(LotSerieStock).filter(
        LotSerieStock.societe_id == societe_id,
        LotSerieStock.article_id == article_id,
        LotSerieStock.depot_id == depot_id,
        LotSerieStock.actif.is_(True),
        LotSerieStock.quantite_restante > 0.0001,
    )
    if numero_serie:
        q = q.filter(LotSerieStock.numero_serie == numero_serie.strip())

    lots: list[Any] = q.all()
    # Tri FEFO : date_peremption la plus proche en premier (None en dernier), puis date_entree, puis id
    lots.sort(key=lambda l: (
        0 if l.date_peremption else 1,
        str(l.date_peremption or "9999-12-31"),
        str(l.date_entree or ""),
        int(l.id),
    ))

    dispo_tot = round(sum(float(l.quantite_restante or 0.0) for l in lots), 4)
    if dispo_tot + 0.0001 < q_need:
        raise ValueError(
            f"Stock lots/séries insuffisant pour cet article (disponible={dispo_tot:g}, demandé={q_need:g})."
        )

    reste = q_need
    picks: list[dict[str, Any]] = []
    for lot in lots:
        if reste <= 0.0001:
            break
        dispo = round(float(lot.quantite_restante or 0.0), 4)
        take = round(min(dispo, reste), 4)
        lot.quantite_restante = max(0.0, round(dispo - take, 4))
        reste = round(reste - take, 4)
        picks.append({
            "lot_id": int(lot.id),
            "numero_lot": str(lot.numero_lot),
            "numero_serie": str(lot.numero_serie or ""),
            "date_peremption": str(lot.date_peremption or ""),
            "quantite_prelevee": take,
            "cout_unitaire": float(lot.cout_unitaire or 0.0),
        })
    session.flush()
    return picks


def lister_lots_peremption_proche(
    session: Any,
    societe_id: int,
    jours_alerte: int = 30,
    depot_id: Optional[int] = None,
    date_ref: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Retourne les lots actifs déjà périmés ou expirant dans <= `jours_alerte` jours."""
    from models import Article, DepotStock, LotSerieStock

    ref = _parse_date_iso(date_ref)
    q = session.query(LotSerieStock).filter(
        LotSerieStock.societe_id == societe_id,
        LotSerieStock.actif.is_(True),
        LotSerieStock.quantite_restante > 0.0001,
        LotSerieStock.date_peremption.isnot(None),
    )
    if depot_id is not None:
        q = q.filter(LotSerieStock.depot_id == depot_id)

    lots: list[Any] = q.all()
    if not lots:
        return []
    art_map = {
        int(a.id): (str(a.reference), str(a.designation))
        for a in session.query(Article).filter_by(societe_id=societe_id).all()
    }
    dep_map = {
        int(d.id): str(d.nom)
        for d in session.query(DepotStock).filter_by(societe_id=societe_id).all()
    }

    alertes: list[dict[str, Any]] = []
    for lot in lots:
        d_exp = _parse_date_iso(str(lot.date_peremption))
        j_rest = (d_exp - ref).days
        if j_rest <= jours_alerte:
            aref, ades = art_map.get(int(lot.article_id), (f"#{lot.article_id}", ""))
            alertes.append({
                "lot_id": int(lot.id),
                "article_ref": aref,
                "article_designation": ades,
                "depot_nom": dep_map.get(int(lot.depot_id), f"Dépôt #{lot.depot_id}"),
                "numero_lot": str(lot.numero_lot),
                "numero_serie": str(lot.numero_serie or ""),
                "date_peremption": str(lot.date_peremption),
                "jours_restants": j_rest,
                "quantite_restante": float(lot.quantite_restante or 0.0),
                "statut_alerte": "PÉRIMÉ" if j_rest < 0 else "BIENTÔT PÉRIMÉ",
            })
    alertes.sort(key=lambda x: (x["jours_restants"], x["article_ref"]))
    return alertes


# =============================================================================
# 3. STATISTIQUES COMMERCIALES & PALMARÈS (SAGE 100 ÉTAT)
# =============================================================================

def calculer_statistiques_commerciales(
    session: Any,
    societe_id: int,
    exercice: int,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    top_n: int = 10,
) -> dict[str, Any]:
    """Calcule les statistiques commerciales complètes (Top Clients, Top Articles,
    CA & Marge par Famille, par Magasin, par Mois + comparaison N vs N-1)."""
    from models import Article, DepotStock, DocumentCommercial, FamilleArticle, LigneDocumentCommercial

    def _query_docs(ex: int) -> list[Any]:
        q = session.query(DocumentCommercial).filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.sens == "VENTE",
            DocumentCommercial.exercice == ex,
            DocumentCommercial.type_doc.in_(("FACTURE", "AVOIR")),
            DocumentCommercial.statut == "VALIDE",
        )
        if ex == exercice:
            if date_debut:
                q = q.filter(DocumentCommercial.date_doc >= date_debut[:10])
            if date_fin:
                q = q.filter(DocumentCommercial.date_doc <= date_fin[:10])
        return q.all()

    docs_n = _query_docs(exercice)
    docs_n1 = _query_docs(exercice - 1)

    ca_ht_n1 = round(
        sum(
            (-1.0 if str(d.type_doc).upper() == "AVOIR" else 1.0) * float(d.total_ht or 0.0)
            for d in docs_n1
        ),
        3,
    )

    art_map: dict[int, Any] = {
        int(a.id): a for a in session.query(Article).filter_by(societe_id=societe_id).all()
    }
    fam_map: dict[int, str] = {
        int(f.id): str(f.nom) for f in session.query(FamilleArticle).filter_by(societe_id=societe_id).all()
    }
    dep_map: dict[int, tuple[str, str]] = {
        int(dp.id): (str(dp.code), str(dp.nom))
        for dp in session.query(DepotStock).filter_by(societe_id=societe_id).all()
    }

    ca_ht_tot = ca_ttc_tot = cout_tot = 0.0
    nb_fact = 0
    cli_agg: dict[str, dict[str, Any]] = {}
    art_agg: dict[str, dict[str, Any]] = {}
    fam_agg: dict[str, dict[str, float]] = {}
    mag_agg: dict[int, dict[str, Any]] = {}
    mois_agg: dict[int, dict[str, float]] = {m: {"ca_ht": 0.0, "ca_ttc": 0.0, "marge_ht": 0.0} for m in range(1, 13)}

    doc_ids = [int(d.id) for d in docs_n]
    lignes_by_doc: dict[int, list[Any]] = {}
    if doc_ids:
        for lg in session.query(LigneDocumentCommercial).filter(
            LigneDocumentCommercial.document_id.in_(doc_ids)
        ).all():
            lignes_by_doc.setdefault(int(lg.document_id), []).append(lg)

    for d in docs_n:
        sign = -1.0 if str(d.type_doc).upper() == "AVOIR" else 1.0
        if sign > 0:
            nb_fact += 1
        d_ht = round(sign * float(d.total_ht or 0.0), 3)
        d_ttc = round(sign * float(d.total_ttc or 0.0), 3)
        ca_ht_tot = round(ca_ht_tot + d_ht, 3)
        ca_ttc_tot = round(ca_ttc_tot + d_ttc, 3)

        # Client
        ck = f"{d.tiers_id or 0}:{str(d.tiers_nom or 'Client').strip()}"
        if ck not in cli_agg:
            cli_agg[ck] = {"tiers_id": d.tiers_id, "tiers_nom": str(d.tiers_nom or "Client"), "nb_docs": 0, "ca_ht": 0.0, "ca_ttc": 0.0}
        cli_agg[ck]["nb_docs"] += 1
        cli_agg[ck]["ca_ht"] = round(cli_agg[ck]["ca_ht"] + d_ht, 3)
        cli_agg[ck]["ca_ttc"] = round(cli_agg[ck]["ca_ttc"] + d_ttc, 3)

        # Magasin
        dep_k = int(d.depot_id) if d.depot_id is not None else 0
        if dep_k not in mag_agg:
            dc, dn = dep_map.get(dep_k, ("—", "Non affecté"))
            mag_agg[dep_k] = {"depot_code": dc, "depot_nom": dn, "nb_docs": 0, "ca_ht": 0.0, "ca_ttc": 0.0}
        mag_agg[dep_k]["nb_docs"] += 1
        mag_agg[dep_k]["ca_ht"] = round(mag_agg[dep_k]["ca_ht"] + d_ht, 3)
        mag_agg[dep_k]["ca_ttc"] = round(mag_agg[dep_k]["ca_ttc"] + d_ttc, 3)

        # Mois
        dt_d = _parse_date_iso(str(d.date_doc or ""))
        mois_agg[dt_d.month]["ca_ht"] = round(mois_agg[dt_d.month]["ca_ht"] + d_ht, 3)
        mois_agg[dt_d.month]["ca_ttc"] = round(mois_agg[dt_d.month]["ca_ttc"] + d_ttc, 3)

        # Lignes (Articles & Familles & Marges)
        for lg in lignes_by_doc.get(int(d.id), []):
            q_s = round(sign * float(lg.quantite or 0.0), 4)
            l_ht = round(sign * float(lg.total_ht or 0.0), 3)
            art_o = art_map.get(int(lg.article_id)) if lg.article_id is not None else None
            cu = float(lg.cout_cump_unitaire or 0.0)
            if cu <= 0.0001 and art_o is not None:
                cu = float(art_o.cump or art_o.prix_achat_ht or 0.0)
            l_cout = round(q_s * cu, 3)
            l_marge = round(l_ht - l_cout, 3)
            cout_tot = round(cout_tot + l_cout, 3)
            mois_agg[dt_d.month]["marge_ht"] = round(mois_agg[dt_d.month]["marge_ht"] + l_marge, 3)

            ak = f"{lg.article_id or 0}:{str(lg.reference or lg.designation)}"
            if ak not in art_agg:
                art_agg[ak] = {
                    "article_id": lg.article_id,
                    "reference": str(lg.reference or "—"),
                    "designation": str(lg.designation or ""),
                    "quantite": 0.0,
                    "ca_ht": 0.0,
                    "marge_ht": 0.0,
                }
            art_agg[ak]["quantite"] = round(art_agg[ak]["quantite"] + q_s, 4)
            art_agg[ak]["ca_ht"] = round(art_agg[ak]["ca_ht"] + l_ht, 3)
            art_agg[ak]["marge_ht"] = round(art_agg[ak]["marge_ht"] + l_marge, 3)

            fam_nom = "Sans famille"
            if art_o is not None and art_o.famille_id is not None:
                fam_nom = fam_map.get(int(art_o.famille_id), "Sans famille")
            if fam_nom not in fam_agg:
                fam_agg[fam_nom] = {"ca_ht": 0.0, "marge_ht": 0.0}
            fam_agg[fam_nom]["ca_ht"] = round(fam_agg[fam_nom]["ca_ht"] + l_ht, 3)
            fam_agg[fam_nom]["marge_ht"] = round(fam_agg[fam_nom]["marge_ht"] + l_marge, 3)

    marge_tot = round(ca_ht_tot - cout_tot, 3)
    taux_marge = round((marge_tot / ca_ht_tot) * 100.0, 2) if ca_ht_tot > 0.005 else 0.0
    evol_pct = round(((ca_ht_tot - ca_ht_n1) / ca_ht_n1) * 100.0, 2) if abs(ca_ht_n1) > 0.005 else None

    top_clients = sorted(cli_agg.values(), key=lambda x: x["ca_ht"], reverse=True)[:top_n]
    for c in top_clients:
        c["part_pct"] = round((c["ca_ht"] / ca_ht_tot) * 100.0, 2) if ca_ht_tot > 0.005 else 0.0

    top_articles = sorted(art_agg.values(), key=lambda x: x["ca_ht"], reverse=True)[:top_n]
    for a in top_articles:
        a["taux_marge_pct"] = round((a["marge_ht"] / a["ca_ht"]) * 100.0, 2) if a["ca_ht"] > 0.005 else 0.0

    par_famille = [
        {
            "famille": fn,
            "ca_ht": fv["ca_ht"],
            "marge_ht": fv["marge_ht"],
            "part_pct": round((fv["ca_ht"] / ca_ht_tot) * 100.0, 2) if ca_ht_tot > 0.005 else 0.0,
        }
        for fn, fv in sorted(fam_agg.items(), key=lambda kv: kv[1]["ca_ht"], reverse=True)
    ]

    return {
        "exercice": exercice,
        "synthese": {
            "ca_ht": ca_ht_tot,
            "ca_ttc": ca_ttc_tot,
            "cout_achat_ht": cout_tot,
            "marge_ht": marge_tot,
            "taux_marge_pct": taux_marge,
            "nb_factures": nb_fact,
            "panier_moyen_ht": round(ca_ht_tot / nb_fact, 3) if nb_fact > 0 else 0.0,
            "ca_ht_n1": ca_ht_n1,
            "evolution_pct": evol_pct,
        },
        "top_clients": top_clients,
        "top_articles": top_articles,
        "par_famille": par_famille,
        "par_magasin": sorted(mag_agg.values(), key=lambda x: x["ca_ht"], reverse=True),
        "par_mois": [{"mois": m, **mois_agg[m]} for m in range(1, 13)],
    }


# =============================================================================
# 4. FACTURATION RÉCURRENTE / ABONNEMENTS COMMERCIAUX
# =============================================================================

_PERIOD_MONTHS: dict[str, int] = {
    "MENSUEL": 1,
    "TRIMESTRIEL": 3,
    "SEMESTRIEL": 6,
    "ANNUEL": 12,
}


def creer_abonnement_commercial(
    session: Any,
    societe_id: int,
    code: str,
    libelle: str,
    tiers_id: Optional[int],
    tiers_nom: str,
    periodicite: str,
    date_debut: str,
    lignes: list[dict[str, Any]],
    date_fin: Optional[str] = None,
    depot_id: Optional[int] = None,
    commercial_id: Optional[int] = None,
    regime_tva: str = "LOCAL",
    timbre: float = 1.0,
    auto_valider: bool = False,
    notes: str = "",
) -> Any:
    """Crée un contrat d'abonnement / facturation récurrente."""
    from models import AbonnementCommercial

    per = (periodicite or "MENSUEL").strip().upper()
    if per not in _PERIOD_MONTHS:
        raise ValueError(f"Périodicité invalide : {periodicite} (attendu : MENSUEL, TRIMESTRIEL, SEMESTRIEL, ANNUEL).")
    if not lignes:
        raise ValueError("Un abonnement doit contenir au moins une ligne de facturation.")
    dt_deb = _parse_date_iso(date_debut).isoformat()
    ab: Any = AbonnementCommercial(
        societe_id=societe_id,
        code=(code or "").strip().upper() or f"ABO-{datetime.now().strftime('%H%M%S')}",
        libelle=(libelle or "").strip() or "Abonnement",
        tiers_id=tiers_id,
        tiers_nom=(tiers_nom or "").strip() or "Client",
        depot_id=depot_id,
        commercial_id=commercial_id,
        periodicite=per,
        date_debut=dt_deb,
        date_fin=(date_fin or "").strip()[:10] or None,
        prochaine_facturation=dt_deb,
        regime_tva=(regime_tva or "LOCAL").strip().upper(),
        timbre=round(float(timbre or 0.0), 3),
        lignes_json=json.dumps(lignes, ensure_ascii=False),
        auto_valider=auto_valider,
        nb_factures_generees=0,
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(ab)
    session.flush()
    return ab


def generer_factures_abonnements_echus(
    session: Any,
    societe_id: int,
    date_ref: Optional[str] = None,
) -> list[Any]:
    """Génère automatiquement les factures de vente pour tous les abonnements actifs échus
    (`prochaine_facturation <= date_ref`) et avance leur prochaine échéance."""
    from commercial_engine import creer_document_commercial, valider_document_commercial
    from models import AbonnementCommercial

    ref_s = _parse_date_iso(date_ref).isoformat()
    abos: list[Any] = (
        session.query(AbonnementCommercial)
        .filter(
            AbonnementCommercial.societe_id == societe_id,
            AbonnementCommercial.actif.is_(True),
            AbonnementCommercial.prochaine_facturation <= ref_s,
        )
        .order_by(AbonnementCommercial.prochaine_facturation.asc(), AbonnementCommercial.id.asc())
        .all()
    )
    generees: list[Any] = []
    for ab in abos:
        dt_fac_s = str(ab.prochaine_facturation)[:10]
        if ab.date_fin and dt_fac_s > str(ab.date_fin)[:10]:
            ab.actif = False
            continue
        try:
            lignes = json.loads(str(ab.lignes_json or "[]"))
        except Exception:
            lignes = []
        if not lignes:
            continue

        fac = creer_document_commercial(
            session=session,
            societe_id=societe_id,
            sens="VENTE",
            type_doc="FACTURE",
            date_doc=dt_fac_s,
            tiers_id=ab.tiers_id,
            tiers_nom=str(ab.tiers_nom or "Client"),
            lignes=lignes,
            depot_id=ab.depot_id,
            commercial_id=ab.commercial_id,
            regime_tva=str(ab.regime_tva or "LOCAL"),
            timbre=float(ab.timbre or 0.0),
            notes=f"Facturation récurrente — Abonnement {ab.code} ({ab.libelle})",
        )
        if ab.auto_valider:
            valider_document_commercial(session, societe_id, int(fac.id), allow_negative_stock=True)

        ab.nb_factures_generees = int(ab.nb_factures_generees or 0) + 1
        ab.derniere_facture_id = int(fac.id)
        nb_m = _PERIOD_MONTHS.get(str(ab.periodicite or "MENSUEL").upper(), 1)
        next_dt = _add_months(_parse_date_iso(dt_fac_s), nb_m).isoformat()
        ab.prochaine_facturation = next_dt
        if ab.date_fin and next_dt > str(ab.date_fin)[:10]:
            ab.actif = False
        generees.append(fac)

    session.flush()
    return generees
