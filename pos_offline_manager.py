#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
pos_offline_manager.py — Moteur Caisse Tactile (POS) avec résilience Hors-Ligne (PC distant).

Principe Offline-First :
  1. Un cache SQLite local (`pos_local_cache.db` dans le dossier utilisateur) conserve le catalogue
     des articles & prix pour permettre la vente même si le serveur central (PostgreSQL) est coupé.
  2. Chaque ticket encaissé est TOUJOURS écrit d'abord dans la file SQLite locale (`pos_tickets_queue`)
     avec un `ticket_uuid` unique (garantie zéro perte de vente).
  3. Le moteur tente immédiatement de pousser le ticket vers le serveur (`DocumentCommercial` +
     `FactureVente` DGI + `ReglementCommercial` + sortie stock). Si le serveur est indisponible,
     le ticket reste en statut `PENDING` et sera resynchronisé automatiquement (sans doublon) dès le retour réseau.
"""

import json
import os
import sqlite3
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import text


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def get_default_pos_db_path() -> str:
    """Retourne le chemin par défaut de la base SQLite locale de caisse (vérifie l'écriture avec fallback)."""
    import tempfile

    candidates = [
        Path.home() / ".gestion_declarations_pos",
        Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "GestionDeclarationsPOS",
        Path(tempfile.gettempdir()) / "GestionDeclarationsPOS",
    ]
    for base in candidates:
        try:
            base.mkdir(parents=True, exist_ok=True)
            db_path = base / "pos_local_cache.db"
            conn = sqlite3.connect(str(db_path))
            conn.close()
            return str(db_path)
        except (OSError, sqlite3.Error):
            continue
    return str(Path(tempfile.gettempdir()) / "pos_local_cache.db")


def _open_local_db(local_db_path: Optional[str] = None) -> sqlite3.Connection:
    path = local_db_path or get_default_pos_db_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS pos_articles_cache (
            societe_id INTEGER NOT NULL,
            article_id INTEGER NOT NULL,
            reference TEXT NOT NULL,
            code_barres TEXT,
            designation TEXT NOT NULL,
            categorie TEXT,
            unite TEXT,
            type_article TEXT,
            prix_vente_ht REAL NOT NULL DEFAULT 0,
            taux_tva REAL NOT NULL DEFAULT 19,
            soumis_fodec INTEGER NOT NULL DEFAULT 0,
            stock_disponible REAL NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (societe_id, article_id)
        );
        CREATE TABLE IF NOT EXISTS pos_tickets_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_uuid TEXT NOT NULL UNIQUE,
            societe_id INTEGER NOT NULL,
            numero_ticket TEXT NOT NULL,
            date_ticket TEXT NOT NULL,
            heure_ticket TEXT NOT NULL,
            caissier TEXT,
            client_nom TEXT,
            mode_paiement TEXT NOT NULL,
            total_ht REAL NOT NULL,
            total_fodec REAL NOT NULL DEFAULT 0,
            total_tva REAL NOT NULL,
            total_ttc REAL NOT NULL,
            montant_recu REAL NOT NULL,
            monnaie_rendue REAL NOT NULL,
            lignes_json TEXT NOT NULL,
            depot_id INTEGER,
            caisse_id INTEGER,
            caisse_code TEXT,
            statut_sync TEXT NOT NULL DEFAULT 'PENDING',
            server_doc_id INTEGER,
            last_error TEXT,
            created_at TEXT NOT NULL,
            synced_at TEXT
        );
        CREATE TABLE IF NOT EXISTS pos_config_locale (
            societe_id INTEGER PRIMARY KEY,
            depot_id INTEGER,
            depot_nom TEXT,
            caisse_id INTEGER,
            caisse_code TEXT,
            caisse_nom TEXT
        );
        CREATE TABLE IF NOT EXISTS pos_sessions_locales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            societe_id INTEGER NOT NULL,
            caissier TEXT,
            date_ouverture TEXT NOT NULL,
            date_cloture TEXT,
            fond_caisse REAL NOT NULL DEFAULT 0,
            total_especes REAL NOT NULL DEFAULT 0,
            total_carte REAL NOT NULL DEFAULT 0,
            total_cheque REAL NOT NULL DEFAULT 0,
            statut TEXT NOT NULL DEFAULT 'OUVERTE'
        );
        CREATE TABLE IF NOT EXISTS pos_packs_multi_cache (
            societe_id INTEGER NOT NULL,
            pack_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            code_barres TEXT,
            designation TEXT NOT NULL,
            categorie TEXT,
            couleur_pos TEXT,
            prix_ht REAL NOT NULL DEFAULT 0,
            prix_ttc REAL NOT NULL DEFAULT 0,
            composants_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (societe_id, pack_id)
        );
        """
    )
    # Migration douce des colonnes sur une base POS locale existante
    cols_q = {str(r[1]) for r in conn.execute("PRAGMA table_info(pos_tickets_queue)").fetchall()}
    for cname, ctype in (("depot_id", "INTEGER"), ("caisse_id", "INTEGER"), ("caisse_code", "TEXT"), ("tiers_id", "INTEGER")):
        if cname not in cols_q:
            conn.execute(f"ALTER TABLE pos_tickets_queue ADD COLUMN {cname} {ctype}")
    cols_a = {str(r[1]) for r in conn.execute("PRAGMA table_info(pos_articles_cache)").fetchall()}
    for cname, ctype in (("image_path", "TEXT"), ("couleur_pos", "TEXT")):
        if cname not in cols_a:
            conn.execute(f"ALTER TABLE pos_articles_cache ADD COLUMN {cname} {ctype}")
    return conn


def save_pos_binding(
    societe_id: int,
    depot_id: Optional[int],
    depot_nom: str,
    caisse_id: Optional[int],
    caisse_code: str,
    caisse_nom: str,
    local_db_path: Optional[str] = None,
) -> None:
    """Mémorise localement sur ce PC distant le magasin (dépôt) et la caisse qui lui sont affectés."""
    conn = _open_local_db(local_db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO pos_config_locale (societe_id, depot_id, depot_nom, caisse_id, caisse_code, caisse_nom)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(societe_id) DO UPDATE SET
                    depot_id=excluded.depot_id, depot_nom=excluded.depot_nom,
                    caisse_id=excluded.caisse_id, caisse_code=excluded.caisse_code, caisse_nom=excluded.caisse_nom
                """,
                (societe_id, depot_id, depot_nom, caisse_id, caisse_code, caisse_nom),
            )
    finally:
        conn.close()


def get_pos_binding(societe_id: int, local_db_path: Optional[str] = None) -> dict[str, Any]:
    conn = _open_local_db(local_db_path)
    try:
        row = conn.execute("SELECT * FROM pos_config_locale WHERE societe_id = ?", (societe_id,)).fetchone()
        if row is None:
            return {"depot_id": None, "depot_nom": "Dépôt Principal", "caisse_id": None, "caisse_code": "POS-1", "caisse_nom": "Caisse 1"}
        return dict(row)
    finally:
        conn.close()


def is_server_reachable(db_manager: Any) -> bool:
    """Teste rapidement si la base serveur principale répond."""
    if db_manager is None:
        return False
    session = None
    try:
        session = db_manager.get_session()
        if session is None:
            return False
        session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def refresh_local_catalog(
    db_manager: Any,
    societe_id: int,
    local_db_path: Optional[str] = None,
    depot_id: Optional[int] = None,
) -> int:
    """Télécharge le catalogue articles + stocks disponibles du dépôt affecté vers le cache SQLite local."""
    if not is_server_reachable(db_manager):
        return 0
    session = db_manager.get_session()
    if session is None:
        return 0
    now_s = datetime.now().isoformat(timespec="seconds")
    rows_to_cache: list[tuple[Any, ...]] = []
    try:
        from models import Article, FamilleArticle
        from stock_production_engine import get_stock_article_global

        fams_map = {
            int(f.id): (str(f.nom), str(f.couleur_pos or "#0284C7"))
            for f in session.query(FamilleArticle).filter_by(societe_id=societe_id).all()
        }
        arts: list[Any] = (
            session.query(Article)
            .filter_by(societe_id=societe_id, actif=True)
            .order_by(Article.categorie, Article.designation)
            .all()
        )
        for a in arts:
            stk = get_stock_article_global(session, societe_id, int(a.id), depot_id=depot_id)
            fam_info = fams_map.get(int(a.famille_id)) if a.famille_id is not None else None
            cat_nom = fam_info[0] if fam_info else str(a.categorie or "Général")
            col_pos = fam_info[1] if fam_info else ""
            rows_to_cache.append((
                societe_id,
                int(a.id),
                str(a.reference or ""),
                str(a.code_barres or ""),
                str(a.designation or ""),
                cat_nom,
                str(a.unite or "PCE"),
                str(a.type_article or "ACHAT"),
                float(a.prix_vente_ht or 0.0),
                float(a.taux_tva or 19.0),
                1 if bool(a.soumis_fodec) else 0,
                float(stk["stock_disponible"]),
                str(getattr(a, "image_path", None) or ""),
                col_pos,
                now_s,
            ))

        # Cache des Articles Intermédiaires / Packs Multi-Sociétés actifs
        packs_to_cache: list[tuple[Any, ...]] = []
        try:
            from models import PackMultiSocietes, Societe
            soc_map = {
                int(sc.id): (str(sc.raison_sociale or f"Société #{sc.id}"), str(sc.identifiant_fiscal or "—"))
                for sc in session.query(Societe).all()
            }
            packs: list[Any] = (
                session.query(PackMultiSocietes)
                .filter_by(societe_id=societe_id, actif=True)
                .order_by(PackMultiSocietes.designation)
                .all()
            )
            for pk in packs:
                comps_out: list[dict[str, Any]] = []
                p_ht_tot = Decimal("0")
                p_ttc_tot = Decimal("0")
                for cp in (pk.composants or []):
                    art_cp: Any = session.get(Article, cp.article_id)
                    if art_cp is None:
                        continue
                    q_c = _d(cp.quantite or 1)
                    pu_c = _d(cp.prix_unitaire_ht if cp.prix_unitaire_ht is not None else art_cp.prix_vente_ht or 0)
                    tva_c = _d(cp.taux_tva if cp.taux_tva is not None else art_cp.taux_tva or 19)
                    fod_c = Decimal("1") if bool(cp.soumis_fodec) else Decimal("0")
                    ht_c = q_c * pu_c
                    fod_m = ht_c * fod_c / Decimal("100")
                    ttc_c = (ht_c + fod_m) * (Decimal("1") + tva_c / Decimal("100"))
                    p_ht_tot += ht_c
                    p_ttc_tot += ttc_c
                    tsid = int(cp.target_societe_id)
                    s_nom, s_mf = soc_map.get(tsid, (f"Société #{tsid}", "—"))
                    comps_out.append({
                        "article_id": int(art_cp.id),
                        "reference": str(art_cp.reference or ""),
                        "designation": str(art_cp.designation or ""),
                        "unite": str(art_cp.unite or "PCE"),
                        "quantite": float(q_c),
                        "prix_unitaire_ht": _r3(pu_c),
                        "taux_tva": float(tva_c),
                        "soumis_fodec": bool(cp.soumis_fodec),
                        "target_societe_id": tsid,
                        "target_societe_nom": s_nom,
                        "target_societe_mf": s_mf,
                        "target_depot_id": int(cp.target_depot_id) if cp.target_depot_id is not None else None,
                    })
                if len(comps_out) >= 2:
                    packs_to_cache.append((
                        societe_id,
                        int(pk.id),
                        str(pk.code or ""),
                        str(pk.code_barres or ""),
                        str(pk.designation or ""),
                        str(pk.categorie or "Packs Multi-Sociétés"),
                        str(pk.couleur_pos or "#7C3AED"),
                        _r3(p_ht_tot),
                        _r3(p_ttc_tot),
                        json.dumps(comps_out, ensure_ascii=False),
                        now_s,
                    ))
        except Exception:
            packs_to_cache = []
    finally:
        session.close()

    conn = _open_local_db(local_db_path)
    try:
        with conn:
            conn.execute("DELETE FROM pos_articles_cache WHERE societe_id = ?", (societe_id,))
            conn.executemany(
                """
                INSERT INTO pos_articles_cache (
                    societe_id, article_id, reference, code_barres, designation, categorie,
                    unite, type_article, prix_vente_ht, taux_tva, soumis_fodec, stock_disponible,
                    image_path, couleur_pos, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_cache,
            )
            conn.execute("DELETE FROM pos_packs_multi_cache WHERE societe_id = ?", (societe_id,))
            if packs_to_cache:
                conn.executemany(
                    """
                    INSERT INTO pos_packs_multi_cache (
                        societe_id, pack_id, code, code_barres, designation, categorie,
                        couleur_pos, prix_ht, prix_ttc, composants_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    packs_to_cache,
                )
    finally:
        conn.close()
    return len(rows_to_cache) + len(packs_to_cache)


def load_local_catalog(
    societe_id: int,
    local_db_path: Optional[str] = None,
    categorie: str = "",
    query: str = "",
) -> list[dict[str, Any]]:
    """Lit le catalogue depuis le cache local SQLite (fonctionne 100 % hors-ligne)."""
    conn = _open_local_db(local_db_path)
    try:
        sql = "SELECT * FROM pos_articles_cache WHERE societe_id = ?"
        params: list[Any] = [societe_id]
        if categorie and categorie != "Toutes":
            sql += " AND categorie = ?"
            params.append(categorie)
        if query:
            q = f"%{query.strip().lower()}%"
            sql += " AND (LOWER(reference) LIKE ? OR LOWER(designation) LIKE ? OR LOWER(COALESCE(code_barres,'')) LIKE ?)"
            params.extend([q, q, q])
        sql += " ORDER BY categorie, designation"
        cur = conn.execute(sql, params)
        out: list[dict[str, Any]] = []
        for r in cur.fetchall():
            pu_ht = _d(r["prix_vente_ht"])
            tva_p = _d(r["taux_tva"])
            fod_p = Decimal("1") if int(r["soumis_fodec"] or 0) else Decimal("0")
            fod = pu_ht * fod_p / Decimal("100")
            pu_ttc = _r3((pu_ht + fod) * (Decimal("1") + tva_p / Decimal("100")))
            out.append({
                "article_id": int(r["article_id"]),
                "reference": str(r["reference"]),
                "code_barres": str(r["code_barres"] or ""),
                "designation": str(r["designation"]),
                "categorie": str(r["categorie"] or "Général"),
                "unite": str(r["unite"] or "PCE"),
                "type_article": str(r["type_article"] or "ACHAT"),
                "prix_vente_ht": float(r["prix_vente_ht"]),
                "taux_tva": float(r["taux_tva"]),
                "soumis_fodec": bool(r["soumis_fodec"]),
                "prix_vente_ttc": pu_ttc,
                "stock_disponible": float(r["stock_disponible"]),
                "image_path": str(r["image_path"] or "") if "image_path" in r.keys() else "",
                "couleur_pos": str(r["couleur_pos"] or "") if "couleur_pos" in r.keys() else "",
            })

        # Ajouter les Articles Intermédiaires / Packs Multi-Sociétés
        sql_p = "SELECT * FROM pos_packs_multi_cache WHERE societe_id = ?"
        params_p: list[Any] = [societe_id]
        if categorie and categorie != "Toutes":
            sql_p += " AND categorie = ?"
            params_p.append(categorie)
        if query:
            qp = f"%{query.strip().lower()}%"
            sql_p += " AND (LOWER(code) LIKE ? OR LOWER(designation) LIKE ? OR LOWER(COALESCE(code_barres,'')) LIKE ?)"
            params_p.extend([qp, qp, qp])
        sql_p += " ORDER BY designation"
        for pr in conn.execute(sql_p, params_p).fetchall():
            comps = json.loads(str(pr["composants_json"] or "[]"))
            socs_noms = sorted({str(c.get("target_societe_nom") or "") for c in comps if c.get("target_societe_nom")})
            out.append({
                "article_id": -int(pr["pack_id"]),
                "pack_id": int(pr["pack_id"]),
                "est_pack_multi": True,
                "reference": str(pr["code"]),
                "code_barres": str(pr["code_barres"] or ""),
                "designation": f"🔀 {pr['designation']}",
                "categorie": str(pr["categorie"] or "Packs Multi-Sociétés"),
                "unite": "PACK",
                "type_article": "PACK_MULTI",
                "prix_vente_ht": float(pr["prix_ht"]),
                "taux_tva": 0.0,
                "soumis_fodec": False,
                "prix_vente_ttc": float(pr["prix_ttc"]),
                "stock_disponible": 999.0,
                "image_path": "",
                "couleur_pos": str(pr["couleur_pos"] or "#7C3AED"),
                "composants_multi": comps,
                "societes_resume": " + ".join(socs_noms),
            })
        return out
    finally:
        conn.close()


def get_local_categories(societe_id: int, local_db_path: Optional[str] = None) -> list[str]:
    conn = _open_local_db(local_db_path)
    try:
        cur = conn.execute(
            """
            SELECT DISTINCT categorie FROM pos_articles_cache WHERE societe_id = ?
            UNION
            SELECT DISTINCT categorie FROM pos_packs_multi_cache WHERE societe_id = ?
            ORDER BY categorie
            """,
            (societe_id, societe_id),
        )
        return [str(r[0]) for r in cur.fetchall() if r[0]]
    finally:
        conn.close()


def count_pending_tickets(societe_id: int, local_db_path: Optional[str] = None) -> int:
    conn = _open_local_db(local_db_path)
    try:
        cur = conn.execute(
            "SELECT COUNT(*) FROM pos_tickets_queue WHERE societe_id = ? AND statut_sync != 'SYNCED'",
            (societe_id,),
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def get_rapport_z_jour(
    societe_id: int,
    date_iso: Optional[str] = None,
    local_db_path: Optional[str] = None,
    caisse_id: Optional[int] = None,
) -> dict[str, Any]:
    """Calcule le récapitulatif de caisse (Rapport Z) du jour depuis la base locale (filtrable par caisse)."""
    dt_s = (date_iso or date.today().isoformat())[:10]
    conn = _open_local_db(local_db_path)
    try:
        sql = """
            SELECT mode_paiement, statut_sync, total_ht, total_tva, total_ttc
            FROM pos_tickets_queue
            WHERE societe_id = ? AND date_ticket = ?
        """
        params: list[Any] = [societe_id, dt_s]
        if caisse_id is not None:
            sql += " AND caisse_id = ?"
            params.append(caisse_id)
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
        par_mode: dict[str, float] = {}
        tot_ht = tot_tva = tot_ttc = Decimal("0")
        nb_pending = 0
        for r in rows:
            m = str(r["mode_paiement"] or "Espèces")
            ttc = _d(r["total_ttc"])
            par_mode[m] = _r3(_d(par_mode.get(m, 0.0)) + ttc)
            tot_ht += _d(r["total_ht"])
            tot_tva += _d(r["total_tva"])
            tot_ttc += ttc
            if str(r["statut_sync"]) != "SYNCED":
                nb_pending += 1
        return {
            "date": dt_s,
            "nb_tickets": len(rows),
            "nb_pending": nb_pending,
            "total_ht": _r3(tot_ht),
            "total_tva": _r3(tot_tva),
            "total_ttc": _r3(tot_ttc),
            "par_mode": par_mode,
        }
    finally:
        conn.close()


def _calculer_totaux_panier(lignes_panier: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float, float, float, float]:
    clean: list[dict[str, Any]] = []
    tot_ht = tot_fod = tot_tva = Decimal("0")

    # Dépliage préalable des Articles Intermédiaires / Packs Multi-Sociétés
    expanded: list[dict[str, Any]] = []
    for item in (lignes_panier or []):
        q_item = _d(item.get("quantite") or 0)
        if q_item <= 0:
            continue
        comps_multi = item.get("composants_multi")
        if isinstance(comps_multi, list) and comps_multi:
            for cp in comps_multi:
                q_cp = q_item * _d(cp.get("quantite") or 1)
                if q_cp <= 0:
                    continue
                expanded.append({
                    **cp,
                    "quantite": float(q_cp),
                    "pack_source_code": str(item.get("reference") or ""),
                    "pack_source_nom": str(item.get("designation") or ""),
                })
        else:
            expanded.append(item)

    for item in expanded:
        q = _d(item.get("quantite") or 0)
        if q <= 0:
            continue
        pu = _d(item.get("prix_vente_ht") if item.get("prix_vente_ht") is not None else item.get("prix_unitaire_ht") or 0)
        tva_p = _d(item.get("taux_tva") if item.get("taux_tva") is not None else 19)
        fod_p = Decimal("1") if bool(item.get("soumis_fodec")) or _d(item.get("taux_fodec") or 0) > 0 else Decimal("0")
        ht = q * pu
        fod = ht * fod_p / Decimal("100")
        tva = (ht + fod) * tva_p / Decimal("100")
        ttc = ht + fod + tva
        tot_ht += ht
        tot_fod += fod
        tot_tva += tva
        entry: dict[str, Any] = {
            "article_id": item.get("article_id"),
            "reference": str(item.get("reference") or ""),
            "designation": str(item.get("designation") or "Article"),
            "unite": str(item.get("unite") or "PCE"),
            "quantite": float(q),
            "prix_unitaire_ht": _r3(pu),
            "taux_tva": float(tva_p),
            "taux_fodec": float(fod_p),
            "total_ht": _r3(ht),
            "total_tva": _r3(tva),
            "total_ttc": _r3(ttc),
        }
        if item.get("target_societe_id") is not None:
            entry["target_societe_id"] = int(item["target_societe_id"])
            entry["target_societe_nom"] = str(item.get("target_societe_nom") or "")
            entry["target_societe_mf"] = str(item.get("target_societe_mf") or "")
        if item.get("target_depot_id") is not None:
            entry["target_depot_id"] = int(item["target_depot_id"])
        if item.get("pack_source_code"):
            entry["pack_source_code"] = str(item["pack_source_code"])
            entry["pack_source_nom"] = str(item.get("pack_source_nom") or "")
        clean.append(entry)
    if not clean:
        raise ValueError("Le panier de caisse est vide.")
    tot_ttc = tot_ht + tot_fod + tot_tva
    return clean, _r3(tot_ht), _r3(tot_fod), _r3(tot_tva), _r3(tot_ttc)


def _push_single_ticket_to_server(db_manager: Any, ticket_row: dict[str, Any]) -> int:
    """Pousse un ticket local vers le serveur (idempotent via `ticket_uuid`).

    Si le ticket contient des lignes issues d'un Article Intermédiaire Multi-Sociétés,
    crée automatiquement 1 Facture validée + sortie stock + 1 Règlement dans CHAQUE société concernée.
    """
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        valider_document_commercial,
    )
    from models import DocumentCommercial

    session = db_manager.get_session()
    if session is None:
        raise ConnectionError("Serveur base de données indisponible.")
    try:
        default_soc_id = int(ticket_row["societe_id"])
        t_uuid = str(ticket_row["ticket_uuid"])
        marker = f"POS_UUID:{t_uuid}"

        lignes_all: list[dict[str, Any]] = json.loads(str(ticket_row["lignes_json"]))
        dep_default = ticket_row.get("depot_id")

        # Regrouper les lignes par société cible (mono-société = 1 groupe ; multi-sociétés = N groupes)
        by_soc: dict[int, list[dict[str, Any]]] = {}
        for lg in lignes_all:
            tsid = int(lg["target_societe_id"]) if lg.get("target_societe_id") is not None else default_soc_id
            by_soc.setdefault(tsid, []).append(lg)

        first_doc_id: Optional[int] = None
        nb_socs = len(by_soc)
        for idx_s, (target_soc_id, soc_lignes) in enumerate(by_soc.items(), start=1):
            existing: Any = (
                session.query(DocumentCommercial)
                .filter(
                    DocumentCommercial.societe_id == target_soc_id,
                    DocumentCommercial.notes.like(f"%{marker}%"),
                )
                .first()
            )
            if existing is not None:
                if first_doc_id is None:
                    first_doc_id = int(existing.id)
                continue

            # Dépôt cible : dépôt spécifique du composant si défini, sinon dépôt POS si même société
            comp_dep = next((lg.get("target_depot_id") for lg in soc_lignes if lg.get("target_depot_id") is not None), None)
            use_depot_id = int(comp_dep) if comp_dep is not None else (
                int(dep_default) if (dep_default is not None and target_soc_id == default_soc_id) else None
            )
            use_tiers_id = (
                int(ticket_row["tiers_id"])
                if (ticket_row.get("tiers_id") is not None and target_soc_id == default_soc_id)
                else None
            )
            part_tag = f" [Multi-Soc {idx_s}/{nb_socs}]" if nb_socs > 1 else ""
            doc = creer_document_commercial(
                session=session,
                societe_id=target_soc_id,
                sens="VENTE",
                type_doc="BL",
                date_doc=str(ticket_row["date_ticket"]),
                tiers_id=use_tiers_id,
                tiers_nom=str(ticket_row.get("client_nom") or "Client Comptoir"),
                lignes=soc_lignes,
                depot_id=use_depot_id,
                regime_tva="LOCAL",
                timbre=0.0,
                notes=(
                    f"Ticket Caisse {ticket_row['numero_ticket']}{part_tag} "
                    f"({ticket_row.get('caisse_code') or 'POS'}) | "
                    f"Caissier: {ticket_row.get('caissier') or 'POS'} | {marker}"
                ),
            )
            valider_document_commercial(
                session, target_soc_id, int(doc.id),
                allow_negative_stock=True, verifier_paiement_livraison=False,
            )
            enregistrer_reglement_commercial(
                session=session,
                societe_id=target_soc_id,
                sens="CLIENT",
                tiers_id=use_tiers_id,
                tiers_nom=str(ticket_row.get("client_nom") or "Client Comptoir"),
                date_reglement=str(ticket_row["date_ticket"]),
                mode_paiement=str(ticket_row["mode_paiement"]),
                imputations=[{"document_id": int(doc.id), "montant": float(doc.total_ttc)}],
                reference=str(ticket_row["numero_ticket"]),
            )
            if first_doc_id is None:
                first_doc_id = int(doc.id)

        session.commit()
        return first_doc_id or 0
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def sync_pending_tickets(
    db_manager: Any,
    societe_id: int,
    local_db_path: Optional[str] = None,
) -> dict[str, int]:
    """Synchronise tous les tickets `PENDING` / `ERROR` vers le serveur (sans doublon)."""
    if not is_server_reachable(db_manager):
        return {"synced": 0, "failed": 0, "pending": count_pending_tickets(societe_id, local_db_path)}

    conn = _open_local_db(local_db_path)
    synced = failed = 0
    try:
        cur = conn.execute(
            """
            SELECT * FROM pos_tickets_queue
            WHERE societe_id = ? AND statut_sync != 'SYNCED'
            ORDER BY id ASC
            """,
            (societe_id,),
        )
        pending_rows = [dict(r) for r in cur.fetchall()]
        for row in pending_rows:
            try:
                srv_id = _push_single_ticket_to_server(db_manager, row)
                with conn:
                    conn.execute(
                        """
                        UPDATE pos_tickets_queue
                        SET statut_sync = 'SYNCED', server_doc_id = ?, last_error = NULL, synced_at = ?
                        WHERE id = ?
                        """,
                        (srv_id, datetime.now().isoformat(timespec="seconds"), int(row["id"])),
                    )
                synced += 1
            except Exception as exc:
                with conn:
                    conn.execute(
                        "UPDATE pos_tickets_queue SET statut_sync = 'ERROR', last_error = ? WHERE id = ?",
                        (str(exc)[:300], int(row["id"])),
                    )
                failed += 1
    finally:
        conn.close()
    return {
        "synced": synced,
        "failed": failed,
        "pending": count_pending_tickets(societe_id, local_db_path),
    }


def enregistrer_ticket_caisse(
    db_manager: Any,
    societe_id: int,
    lignes_panier: list[dict[str, Any]],
    mode_paiement: str = "Espèces",
    montant_recu: Optional[float] = None,
    caissier: str = "",
    client_nom: str = "Client Comptoir",
    local_db_path: Optional[str] = None,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
    caisse_code: str = "",
    tiers_id: Optional[int] = None,
) -> dict[str, Any]:
    """Enregistre un ticket de caisse en local (garantie zéro perte), puis synchronise immédiatement si serveur joignable."""
    clean_lignes, tot_ht, tot_fod, tot_tva, tot_ttc = _calculer_totaux_panier(lignes_panier)
    recu_d = _d(montant_recu) if montant_recu is not None else _d(tot_ttc)
    monnaie = _r3(max(Decimal("0"), recu_d - _d(tot_ttc)))

    now = datetime.now()
    dt_s = now.strftime("%Y-%m-%d")
    hr_s = now.strftime("%H:%M:%S")
    t_uuid = uuid.uuid4().hex
    num_t = f"TCK-{now.strftime('%Y%m%d-%H%M%S')}-{t_uuid[:4].upper()}"
    if db_manager is not None and is_server_reachable(db_manager):
        s_num = db_manager.get_session()
        if s_num is not None:
            try:
                from numerotation_engine import construire_prefixe_complet, resoudre_souche_numerotation
                cfg_tk = resoudre_souche_numerotation(
                    s_num, societe_id, "TICKET_POS", depot_id=depot_id, caisse_id=caisse_id
                )
                if cfg_tk.get("source") == "CUSTOM":
                    pref_tk = construire_prefixe_complet(cfg_tk, now.year, mois=now.month, is_brouillon=False)
                    conn_c = _open_local_db(local_db_path)
                    try:
                        cur_c = conn_c.execute(
                            "SELECT numero_ticket FROM pos_tickets_queue WHERE societe_id = ? AND numero_ticket LIKE ?",
                            (societe_id, f"{pref_tk}%"),
                        )
                        existing_tks = [str(r[0]) for r in cur_c.fetchall()]
                    finally:
                        conn_c.close()
                    from numerotation_engine import generer_prochain_numero
                    num_t = generer_prochain_numero(
                        s_num, societe_id, "TICKET_POS", existing_tks, now.year,
                        mois=now.month, depot_id=depot_id, caisse_id=caisse_id,
                    )
            except Exception:
                pass
            finally:
                s_num.close()

    conn = _open_local_db(local_db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO pos_tickets_queue (
                    ticket_uuid, societe_id, numero_ticket, date_ticket, heure_ticket,
                    caissier, client_nom, tiers_id, mode_paiement, total_ht, total_fodec, total_tva, total_ttc,
                    montant_recu, monnaie_rendue, lignes_json, depot_id, caisse_id, caisse_code, statut_sync, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    t_uuid, societe_id, num_t, dt_s, hr_s,
                    caissier or "Caissier", client_nom or "Client Comptoir", tiers_id, mode_paiement,
                    tot_ht, tot_fod, tot_tva, tot_ttc, _r3(recu_d), monnaie,
                    json.dumps(clean_lignes, ensure_ascii=False), depot_id, caisse_id, caisse_code or "POS",
                    now.isoformat(timespec="seconds"),
                ),
            )
            # Décrémenter le stock dans le cache local immédiatement pour affichage cohérent hors-ligne
            for lg in clean_lignes:
                if lg.get("article_id") is not None:
                    conn.execute(
                        "UPDATE pos_articles_cache SET stock_disponible = stock_disponible - ? WHERE societe_id = ? AND article_id = ?",
                        (float(lg["quantite"]), societe_id, int(lg["article_id"])),
                    )
    finally:
        conn.close()

    # Tentative de synchronisation immédiate si serveur joignable
    sync_res = sync_pending_tickets(db_manager, societe_id, local_db_path=local_db_path)
    synced_now = sync_res["pending"] == 0 and sync_res["failed"] == 0
    return {
        "ticket_uuid": t_uuid,
        "numero_ticket": num_t,
        "date_ticket": dt_s,
        "heure_ticket": hr_s,
        "caissier": caissier or "Caissier",
        "client_nom": client_nom or "Client Comptoir",
        "tiers_id": tiers_id,
        "mode_paiement": mode_paiement,
        "total_ht": tot_ht,
        "total_fodec": tot_fod,
        "total_tva": tot_tva,
        "total_ttc": tot_ttc,
        "montant_recu": _r3(recu_d),
        "monnaie_rendue": monnaie,
        "lignes": clean_lignes,
        "synced_now": synced_now,
        "pending_count": sync_res["pending"],
    }


def creer_pack_multi_societes(
    session: Any,
    societe_id: int,
    code: str,
    designation: str,
    composants: list[dict[str, Any]],
    categorie: str = "Packs Multi-Sociétés",
    code_barres: str = "",
    couleur_pos: str = "#7C3AED",
    notes: str = "",
) -> Any:
    """Crée un Article Intermédiaire / Pack Multi-Sociétés (2+ articles sur 2+ sociétés distinctes)."""
    from models import LignePackMultiSocietes, PackMultiSocietes

    c_clean = (code or "").strip().upper()
    if not c_clean or not (designation or "").strip():
        raise ValueError("Code et désignation de l'article intermédiaire obligatoires.")
    if not composants or len(composants) < 2:
        raise ValueError("Un article intermédiaire multi-sociétés doit contenir au moins 2 articles.")
    socs_distinctes = {int(c["target_societe_id"]) for c in composants if c.get("target_societe_id") is not None}
    if len(socs_distinctes) < 2:
        raise ValueError("Un article intermédiaire multi-sociétés doit répartir ses articles sur au moins 2 sociétés distinctes.")

    pk: Any = PackMultiSocietes(
        societe_id=societe_id,
        code=c_clean[:40],
        code_barres=(code_barres or "").strip()[:80] or None,
        designation=designation.strip()[:200],
        categorie=(categorie or "Packs Multi-Sociétés").strip()[:80],
        couleur_pos=(couleur_pos or "#7C3AED").strip()[:20],
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(pk)
    session.flush()
    for cp in composants:
        session.add(LignePackMultiSocietes(
            pack_id=pk.id,
            target_societe_id=int(cp["target_societe_id"]),
            target_depot_id=int(cp["target_depot_id"]) if cp.get("target_depot_id") is not None else None,
            article_id=int(cp["article_id"]),
            quantite=max(0.0001, float(cp.get("quantite") or 1.0)),
            prix_unitaire_ht=round(float(cp.get("prix_unitaire_ht") or 0.0), 3),
            taux_tva=float(cp.get("taux_tva") if cp.get("taux_tva") is not None else 19.0),
            soumis_fodec=bool(cp.get("soumis_fodec", False)),
        ))
    session.flush()
    return pk


def facturer_ticket_pos_serveur(
    db_manager: Any,
    societe_id: int,
    ticket_uuid: str,
    tiers_id: Optional[int] = None,
    tiers_nom: str = "",
    tiers_mf: str = "",
    local_db_path: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Facture officiellement un ticket POS (= transforme son/ses BL serveur en FACTURE validée).

    EXIGE une connexion active au serveur central (refuse strictement en mode hors-ligne
    pour préserver l'intégrité de la numérotation fiscale légale, du timbre et de la DGI).
    """
    if not is_server_reachable(db_manager):
        raise ConnectionError(
            "La facturation officielle nécessite une connexion active au serveur central "
            "(impossible en mode hors-ligne). Le ticket reste enregistré en Bon de Livraison "
            "et pourra être facturé dès le retour réseau ou depuis le Back-Office."
        )

    # S'assurer que le ticket local est synchronisé en BL côté serveur
    sync_pending_tickets(db_manager, societe_id, local_db_path=local_db_path)

    from commercial_engine import transformer_document, valider_document_commercial
    from models import DocumentCommercial, Tiers

    session = db_manager.get_session()
    if session is None:
        raise ConnectionError("Serveur base de données indisponible.")
    try:
        marker = f"POS_UUID:{ticket_uuid}"
        bls: list[Any] = (
            session.query(DocumentCommercial)
            .filter(
                DocumentCommercial.type_doc == "BL",
                DocumentCommercial.notes.like(f"%{marker}%"),
            )
            .order_by(DocumentCommercial.id.asc())
            .all()
        )
        if not bls:
            raise ValueError("Aucun Bon de Livraison trouvé sur le serveur pour ce ticket POS.")

        nom_cli = (tiers_nom or "").strip()
        mf_cli = (tiers_mf or "").strip()
        if tiers_id is not None and not nom_cli:
            t_obj: Any = session.get(Tiers, tiers_id)
            if t_obj is not None:
                nom_cli = str(t_obj.nom or "")
                mf_cli = str(t_obj.identifiant_fiscal or "")

        factures_out: list[dict[str, Any]] = []
        for bl in bls:
            tsid = int(bl.societe_id)
            existing_fac: Any = (
                session.query(DocumentCommercial)
                .filter_by(societe_id=tsid, source_doc_id=int(bl.id), type_doc="FACTURE")
                .first()
            )
            if existing_fac is not None:
                factures_out.append({
                    "societe_id": tsid,
                    "doc_id": int(existing_fac.id),
                    "numero": str(existing_fac.numero),
                    "total_ttc": float(existing_fac.total_ttc or 0.0),
                    "tiers_nom": str(existing_fac.tiers_nom or ""),
                })
                continue

            if tiers_id is not None:
                bl.tiers_id = tiers_id
            if nom_cli:
                bl.tiers_nom = nom_cli
            if mf_cli:
                bl.tiers_mf = mf_cli
            session.flush()

            fac: Any = transformer_document(session, tsid, int(bl.id), "FACTURE")
            valider_document_commercial(session, tsid, int(fac.id), allow_negative_stock=True)
            factures_out.append({
                "societe_id": tsid,
                "doc_id": int(fac.id),
                "numero": str(fac.numero),
                "total_ttc": float(fac.total_ttc or 0.0),
                "tiers_nom": str(fac.tiers_nom or ""),
            })
        session.commit()
        return factures_out
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def generer_ticket_thermique_pdf(
    output_path: str,
    societe_nom: str,
    societe_mf: str,
    ticket_data: dict[str, Any],
) -> str:
    """Génère un ticket de caisse format 80 mm (imprimante thermique POS).

    Si le ticket couvre 2+ sociétés distinctes (Article Intermédiaire Multi-Sociétés),
    génère automatiquement :
      - 1 page ticket séparée par société (en-tête officiel, MF, articles & totaux de la société)
      - + 1 page finale « TICKET RÉCAPITULATIF GLOBAL » (ventilation par société, total TTC, reçu, monnaie).
    """
    import html as _html
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table

    lignes = ticket_data.get("lignes") or []

    # Regroupement par société cible pour détecter une vente multi-sociétés
    groupes_soc: dict[str, dict[str, Any]] = {}
    for lg in lignes:
        tsid = lg.get("target_societe_id")
        key = str(tsid) if tsid is not None else "DEFAULT"
        if key not in groupes_soc:
            groupes_soc[key] = {
                "nom": str(lg.get("target_societe_nom") or societe_nom or "Société"),
                "mf": str(lg.get("target_societe_mf") or societe_mf or "—"),
                "lignes": [],
                "ht": Decimal("0"),
                "tva": Decimal("0"),
                "ttc": Decimal("0"),
            }
        g = groupes_soc[key]
        g["lignes"].append(lg)
        g["ht"] += _d(lg.get("total_ht") or 0)
        g["tva"] += _d(lg.get("total_tva") or 0)
        g["ttc"] += _d(lg.get("total_ttc") or 0)

    is_multi = len(groupes_soc) >= 2
    max_lines = max((len(g["lignes"]) for g in groupes_soc.values()), default=len(lignes))
    h_mm = max(115, 84 + max(max_lines, len(groupes_soc) + 2) * 8)
    doc = SimpleDocTemplate(
        output_path,
        pagesize=(80 * mm, h_mm * mm),
        leftMargin=4 * mm, rightMargin=4 * mm, topMargin=4 * mm, bottomMargin=4 * mm,
    )
    base = getSampleStyleSheet()
    st_c = ParagraphStyle("PC", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.5, leading=11, alignment=TA_CENTER)
    st_s = ParagraphStyle("PS", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, alignment=TA_CENTER)
    st_l = ParagraphStyle("PL", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, alignment=TA_LEFT)
    st_r = ParagraphStyle("PR", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, alignment=TA_RIGHT)
    st_b = ParagraphStyle("PB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9, leading=11, alignment=TA_RIGHT)
    mode_lbl = "Synchronisé serveur ✅" if ticket_data.get("synced_now") else "Enregistré localement (synchro auto) 🟠"
    cli_nom_t = str(ticket_data.get("client_nom") or "").strip()
    cli_mf_t = str(ticket_data.get("client_mf") or "").strip()
    cli_line = ""
    if cli_nom_t and cli_nom_t.lower() != "client comptoir":
        cli_line = f"Client : <b>{_html.escape(cli_nom_t)}</b>" + (f" · MF : {_html.escape(cli_mf_t)}" if cli_mf_t else "")

    story: list[Any] = []
    if not is_multi:
        story.extend([
            Paragraph(_html.escape(societe_nom or "Société"), st_c),
            Paragraph(f"MF : {_html.escape(societe_mf or '—')}", st_s),
            Paragraph(f"Ticket N° {_html.escape(str(ticket_data.get('numero_ticket', '')))}", st_s),
            Paragraph(f"{ticket_data.get('date_ticket', '')} {ticket_data.get('heure_ticket', '')} · {_html.escape(str(ticket_data.get('caissier', '')))}", st_s),
        ])
        if cli_line:
            story.append(Paragraph(cli_line, st_s))
        story.extend([
            Spacer(1, 2 * mm),
            HRFlowable(width="100%", thickness=0.6),
            Spacer(1, 1.5 * mm),
        ])
        rows: list[list[Any]] = [
            [
                Paragraph(f"{float(lg['quantite']):g}x {_html.escape(str(lg['designation']))}", st_l),
                Paragraph(f"{float(lg['total_ttc']):.3f}", st_r),
            ]
            for lg in lignes
        ]
        story.append(Table(rows, colWidths=[52 * mm, 20 * mm]))
        story.append(Spacer(1, 1.5 * mm))
        story.append(HRFlowable(width="100%", thickness=0.6))
        story.append(Table([
            [Paragraph("Total HT", st_l), Paragraph(f"{float(ticket_data.get('total_ht', 0)):.3f} DT", st_r)],
            [Paragraph("Total TVA", st_l), Paragraph(f"{float(ticket_data.get('total_tva', 0)):.3f} DT", st_r)],
            [Paragraph("<b>TOTAL TTC</b>", st_l), Paragraph(f"<b>{float(ticket_data.get('total_ttc', 0)):.3f} DT</b>", st_b)],
            [Paragraph(f"Reçu ({_html.escape(str(ticket_data.get('mode_paiement', 'Espèces')))})", st_l), Paragraph(f"{float(ticket_data.get('montant_recu', 0)):.3f} DT", st_r)],
            [Paragraph("Monnaie rendue", st_l), Paragraph(f"{float(ticket_data.get('monnaie_rendue', 0)):.3f} DT", st_r)],
        ], colWidths=[42 * mm, 30 * mm]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(f"Merci de votre visite !<br/>{mode_lbl}", st_s))
    else:
        # 1) N tickets séparés (1 par société distincte)
        nb_parts = len(groupes_soc)
        for idx_p, g in enumerate(groupes_soc.values(), start=1):
            story.extend([
                Paragraph(_html.escape(g["nom"]), st_c),
                Paragraph(f"MF : {_html.escape(g['mf'])}", st_s),
                Paragraph(f"Ticket N° {_html.escape(str(ticket_data.get('numero_ticket', '')))} — Partie {idx_p}/{nb_parts}", st_s),
                Paragraph(f"{ticket_data.get('date_ticket', '')} {ticket_data.get('heure_ticket', '')} · {_html.escape(str(ticket_data.get('caissier', '')))}", st_s),
                Spacer(1, 2 * mm),
                HRFlowable(width="100%", thickness=0.6),
                Spacer(1, 1.5 * mm),
            ])
            rows_p = [
                [
                    Paragraph(f"{float(lg['quantite']):g}x {_html.escape(str(lg['designation']))}", st_l),
                    Paragraph(f"{float(lg['total_ttc']):.3f}", st_r),
                ]
                for lg in g["lignes"]
            ]
            story.append(Table(rows_p, colWidths=[52 * mm, 20 * mm]))
            story.append(Spacer(1, 1.5 * mm))
            story.append(HRFlowable(width="100%", thickness=0.6))
            story.append(Table([
                [Paragraph("Total HT", st_l), Paragraph(f"{_r3(g['ht']):.3f} DT", st_r)],
                [Paragraph("Total TVA", st_l), Paragraph(f"{_r3(g['tva']):.3f} DT", st_r)],
                [Paragraph("<b>SOUS-TOTAL TTC</b>", st_l), Paragraph(f"<b>{_r3(g['ttc']):.3f} DT</b>", st_b)],
            ], colWidths=[42 * mm, 30 * mm]))
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph(f"Mode : {_html.escape(str(ticket_data.get('mode_paiement', 'Espèces')))}", st_s))
            story.append(PageBreak())

        # 2) Ticket Récapitulatif Global (ventilation par société + encaissement total)
        story.extend([
            Paragraph("RÉCAPITULATIF MULTI-SOCIÉTÉS", st_c),
            Paragraph(f"Ticket N° {_html.escape(str(ticket_data.get('numero_ticket', '')))} ({nb_parts} sociétés)", st_s),
            Paragraph(f"{ticket_data.get('date_ticket', '')} {ticket_data.get('heure_ticket', '')} · {_html.escape(str(ticket_data.get('caissier', '')))}", st_s),
        ])
        if cli_line:
            story.append(Paragraph(cli_line, st_s))
        story.extend([
            Spacer(1, 2 * mm),
            HRFlowable(width="100%", thickness=0.6),
            Spacer(1, 1.5 * mm),
        ])
        recap_rows = [
            [
                Paragraph(f"<b>{_html.escape(g['nom'])}</b><br/>MF: {_html.escape(g['mf'])}", st_l),
                Paragraph(f"<b>{_r3(g['ttc']):.3f} DT</b>", st_r),
            ]
            for g in groupes_soc.values()
        ]
        story.append(Table(recap_rows, colWidths=[50 * mm, 22 * mm]))
        story.append(Spacer(1, 1.5 * mm))
        story.append(HRFlowable(width="100%", thickness=0.6))
        story.append(Table([
            [Paragraph("<b>TOTAL GÉNÉRAL TTC</b>", st_l), Paragraph(f"<b>{float(ticket_data.get('total_ttc', 0)):.3f} DT</b>", st_b)],
            [Paragraph(f"Reçu ({_html.escape(str(ticket_data.get('mode_paiement', 'Espèces')))})", st_l), Paragraph(f"{float(ticket_data.get('montant_recu', 0)):.3f} DT", st_r)],
            [Paragraph("Monnaie rendue", st_l), Paragraph(f"{float(ticket_data.get('monnaie_rendue', 0)):.3f} DT", st_r)],
        ], colWidths=[42 * mm, 30 * mm]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(f"Merci de votre visite !<br/>{mode_lbl}", st_s))

    doc.build(story)
    return output_path
