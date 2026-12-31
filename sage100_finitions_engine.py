# -*- coding: utf-8 -*-
"""Moteur Finitions Sage 100 (Phase 4) :
1. Multi-Devises (BCT → TND) & Calcul du Prix de Revient Import (Frais d'approche : fret, assurance, douane).
2. Kits / Packs Commerciaux (éclatement BOM, calcul stock disponible & coût de revient pack).
3. Envoi direct de documents PDF par E-mail (SMTP TLS / SSL).
"""
from __future__ import annotations

import os
import smtplib
from datetime import date
from email.message import EmailMessage
from typing import Any, Optional


# ══════════════════════════════════════════════════════════════════════════════
# 1. MULTI-DEVISES & FRAIS D'APPROCHE IMPORT
# ══════════════════════════════════════════════════════════════════════════════

def enregistrer_taux_change(
    session: Any,
    societe_id: int,
    devise: str,
    taux_vers_tnd: float,
    date_cours: Optional[str] = None,
    source: str = "BCT",
) -> Any:
    """Enregistre ou met à jour un taux de change vers TND."""
    from models import TauxChangeDevise

    dev = (devise or "").strip().upper()
    if not dev or len(dev) > 8:
        raise ValueError("Code devise invalide (ex: EUR, USD, GBP).")
    tx = round(float(taux_vers_tnd or 0.0), 6)
    if tx <= 0.0:
        raise ValueError("Le taux de change doit être strictement positif.")
    d_iso = (date_cours or date.today().isoformat()).strip()[:10]

    existing: Any = (
        session.query(TauxChangeDevise)
        .filter_by(societe_id=societe_id, devise=dev, date_cours=d_iso)
        .first()
    )
    if existing is not None:
        existing.taux_vers_tnd = tx
        existing.source = source
        session.flush()
        return existing

    rec: Any = TauxChangeDevise(
        societe_id=societe_id,
        devise=dev,
        date_cours=d_iso,
        taux_vers_tnd=tx,
        source=(source or "BCT").strip(),
    )
    session.add(rec)
    session.flush()
    return rec


def obtenir_taux_change(
    session: Any,
    societe_id: int,
    devise: str,
    date_ref: Optional[str] = None,
) -> float:
    """Retourne le dernier taux de change <= date_ref vers TND (1.0 si TND/DT)."""
    from models import TauxChangeDevise

    dev = (devise or "TND").strip().upper()
    if dev in ("TND", "DT", ""):
        return 1.0
    d_iso = (date_ref or date.today().isoformat()).strip()[:10]
    rec: Any = (
        session.query(TauxChangeDevise)
        .filter(
            TauxChangeDevise.societe_id == societe_id,
            TauxChangeDevise.devise == dev,
            TauxChangeDevise.date_cours <= d_iso,
        )
        .order_by(TauxChangeDevise.date_cours.desc())
        .first()
    )
    if rec is None:
        raise ValueError(f"Aucun taux de change enregistré pour {dev} à la date {d_iso}.")
    return float(rec.taux_vers_tnd)


def calculer_prix_revient_import(
    lignes: list[dict[str, Any]],
    taux_change_tnd: float,
    frais_fret_tnd: float = 0.0,
    frais_assurance_tnd: float = 0.0,
    droits_douane_tnd: float = 0.0,
    autres_frais_tnd: float = 0.0,
) -> dict[str, Any]:
    """Ventile les frais d'approche d'un dossier d'importation au prorata de la valeur FOB TND.

    Chaque ligne d'entrée : `{"reference": str, "designation": str, "quantite": float, "prix_unitaire_devise": float}`.
    Retourne le coût de revient unitaire TND (pour mise à jour du CUMP).
    """
    if not lignes:
        raise ValueError("Aucune ligne d'article fournie.")
    tx = float(taux_change_tnd or 1.0)
    if tx <= 0.0:
        raise ValueError("Taux de change invalide.")

    tot_frais = round(
        float(frais_fret_tnd or 0.0)
        + float(frais_assurance_tnd or 0.0)
        + float(droits_douane_tnd or 0.0)
        + float(autres_frais_tnd or 0.0),
        3,
    )
    lignes_calc: list[dict[str, Any]] = []
    tot_fob_tnd = 0.0
    for lg in lignes:
        q = max(0.0001, float(lg.get("quantite") or 1.0))
        pu_dev = float(lg.get("prix_unitaire_devise") or 0.0)
        val_tnd = round(q * pu_dev * tx, 3)
        tot_fob_tnd = round(tot_fob_tnd + val_tnd, 3)
        lignes_calc.append({
            "reference": str(lg.get("reference") or ""),
            "designation": str(lg.get("designation") or ""),
            "quantite": q,
            "prix_unitaire_devise": pu_dev,
            "valeur_fob_tnd": val_tnd,
        })

    cum_frais = 0.0
    for idx, lc in enumerate(lignes_calc):
        if idx == len(lignes_calc) - 1:
            part_frais = round(tot_frais - cum_frais, 3)
        else:
            ratio = (lc["valeur_fob_tnd"] / tot_fob_tnd) if tot_fob_tnd > 0 else (1.0 / len(lignes_calc))
            part_frais = round(tot_frais * ratio, 3)
            cum_frais = round(cum_frais + part_frais, 3)
        cout_tot = round(lc["valeur_fob_tnd"] + part_frais, 3)
        lc["frais_approche_tnd"] = part_frais
        lc["cout_revient_total_tnd"] = cout_tot
        lc["cout_revient_unitaire_tnd"] = round(cout_tot / lc["quantite"], 3)

    coef = round((tot_fob_tnd + tot_frais) / tot_fob_tnd, 4) if tot_fob_tnd > 0 else 1.0
    return {
        "taux_change_tnd": tx,
        "total_fob_tnd": tot_fob_tnd,
        "total_frais_approche_tnd": tot_frais,
        "total_revient_tnd": round(tot_fob_tnd + tot_frais, 3),
        "coefficient_approche": coef,
        "lignes": lignes_calc,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 2. KITS / PACKS COMMERCIAUX (BASÉS SUR NOMENCLATURE BOM)
# ══════════════════════════════════════════════════════════════════════════════

def calculer_composition_kit_commercial(
    session: Any,
    societe_id: int,
    article_kit_id: int,
    quantite_kits: float = 1.0,
    depot_id: Optional[int] = None,
) -> dict[str, Any]:
    """Éclate un article Kit/Pack via sa NomenclatureBOM et calcule coût de revient & stock assemblable."""
    from models import Article, NomenclatureLigne, StockDepot

    kit: Any = session.query(Article).filter_by(id=article_kit_id, societe_id=societe_id).first()
    if kit is None:
        raise ValueError("Article Kit/Pack introuvable.")

    boms: list[Any] = (
        session.query(NomenclatureLigne)
        .filter_by(societe_id=societe_id, produit_fini_id=article_kit_id)
        .all()
    )
    if not boms:
        return {
            "kit_id": int(kit.id),
            "reference": str(kit.reference),
            "designation": str(kit.designation),
            "est_kit": False,
            "composants": [],
            "cout_revient_unitaire": float(kit.cump or kit.prix_achat_ht or 0.0),
            "stock_kits_assemblables": 0.0,
        }

    q_kits = max(0.0001, float(quantite_kits or 1.0))
    composants: list[dict[str, Any]] = []
    cout_unit = 0.0
    max_assemblable: Optional[float] = None

    for b in boms:
        comp: Any = session.get(Article, b.composant_id)
        if comp is None:
            continue
        q_par_kit = float(b.quantite_requise or 0.0) * (1.0 + float(getattr(b, "taux_perte_pct", 0.0) or 0.0) / 100.0)
        q_tot = round(q_par_kit * q_kits, 4)
        cu = float(comp.cump or comp.prix_achat_ht or 0.0)
        cout_unit = round(cout_unit + q_par_kit * cu, 3)

        q_stk = session.query(StockDepot).filter_by(societe_id=societe_id, article_id=comp.id)
        if depot_id is not None:
            q_stk = q_stk.filter_by(depot_id=depot_id)
        stk_dispo = round(sum(float(sd.stock_physique or 0.0) for sd in q_stk.all()), 4)
        nb_possible = (stk_dispo / q_par_kit) if q_par_kit > 0 else 0.0
        max_assemblable = nb_possible if max_assemblable is None else min(max_assemblable, nb_possible)

        composants.append({
            "composant_id": int(comp.id),
            "reference": str(comp.reference),
            "designation": str(comp.designation),
            "quantite_par_kit": round(q_par_kit, 4),
            "quantite_totale": q_tot,
            "cout_unitaire": cu,
            "stock_disponible": stk_dispo,
        })

    return {
        "kit_id": int(kit.id),
        "reference": str(kit.reference),
        "designation": str(kit.designation),
        "est_kit": True,
        "composants": composants,
        "cout_revient_unitaire": cout_unit,
        "cout_revient_total": round(cout_unit * q_kits, 3),
        "stock_kits_assemblables": round(max(0.0, float(max_assemblable or 0.0)), 2),
    }


# ══════════════════════════════════════════════════════════════════════════════
# 3. ENVOI DIRECT DE DOCUMENT PDF PAR E-MAIL (SMTP)
# ══════════════════════════════════════════════════════════════════════════════

def envoyer_document_pdf_email(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    sender_email: str,
    recipient_email: str,
    subject: str,
    body: str,
    pdf_path: str,
    use_tls: bool = True,
) -> bool:
    """Envoie un document PDF en pièce jointe via SMTP (STARTTLS ou SSL)."""
    if not recipient_email or "@" not in recipient_email:
        raise ValueError("Adresse e-mail destinataire invalide.")
    if not pdf_path or not os.path.isfile(pdf_path):
        raise ValueError(f"Fichier PDF introuvable : {pdf_path}")

    msg = EmailMessage()
    msg["From"] = sender_email or smtp_user
    msg["To"] = recipient_email.strip()
    msg["Subject"] = subject.strip() or "Document GestionERP Tunisie"
    msg.set_content(body or "Veuillez trouver ci-joint votre document au format PDF.")

    with open(pdf_path, "rb") as f:
        data = f.read()
    msg.add_attachment(data, maintype="application", subtype="pdf", filename=os.path.basename(pdf_path))

    port = smtp_port or (587 if use_tls else 465)
    if use_tls:
        with smtplib.SMTP(smtp_host, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP_SSL(smtp_host, port, timeout=15) as server:
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    return True
