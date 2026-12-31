# -*- coding: utf-8 -*-
"""Moteur Comptabilité SCE Avancée (Phase 2 Sage 100 Comptabilité — Tunisie).

Fonctionnalités :
1. Rapprochement Bancaire (comptes 532xxx) : import CSV, pointage auto/manuel, état de rapprochement.
2. Comptabilité Analytique : Axes, Sections, Ventilations % / montants, Balance & Budget Analytique.
3. Modèles d'Écritures & Abonnements Comptables récurrents.
4. Balance Âgée Comptable (411 Clients / 401 Fournisseurs — lignes non lettrées).
5. Tableau des Flux de Trésorerie (Norme Comptable Tunisienne NCT 01).
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta
from typing import Any, Optional


def _parse_iso(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    s = val.strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    import calendar
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def _advance_echeance(cur_iso: str, periodicite: str) -> str:
    d = _parse_iso(cur_iso) or date.today()
    p = (periodicite or "MENSUEL").strip().upper()
    months = {"MENSUEL": 1, "TRIMESTRIEL": 3, "SEMESTRIEL": 6, "ANNUEL": 12}.get(p, 1)
    return _add_months(d, months).isoformat()


def _parse_amount(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return round(float(raw), 3)
    s = str(raw).strip().replace("\u00a0", "").replace(" ", "").replace("DT", "").replace("TND", "")
    if not s:
        return 0.0
    # Format européen 1.234,567 ou 1234,567
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return round(float(s), 3)
    except ValueError:
        return 0.0


# ══════════════════════════════════════════════════════════════════════════════
# 1. RAPPROCHEMENT BANCAIRE (COMPTES 532xxx)
# ══════════════════════════════════════════════════════════════════════════════

def creer_releve_bancaire(
    session: Any,
    societe_id: int,
    compte_banque: str,
    banque_nom: str,
    reference: str,
    date_debut: str,
    date_fin: str,
    solde_initial: float = 0.0,
    solde_final: float = 0.0,
    lignes: Optional[list[dict[str, Any]]] = None,
    notes: str = "",
) -> Any:
    """Crée un relevé bancaire avec ses lignes éventuelles."""
    from models import LigneReleveBancaire, ReleveBancaire

    rel: Any = ReleveBancaire(
        societe_id=societe_id,
        compte_banque=(compte_banque or "532000").strip(),
        banque_nom=(banque_nom or "").strip(),
        reference=(reference or "").strip(),
        date_debut=date_debut,
        date_fin=date_fin,
        solde_initial=round(float(solde_initial or 0.0), 3),
        solde_final=round(float(solde_final or 0.0), 3),
        statut="OUVERT",
        notes=(notes or "").strip() or None,
    )
    session.add(rel)
    session.flush()

    if lignes:
        for lg in lignes:
            d_op = _parse_iso(lg.get("date_operation"))
            d_val = _parse_iso(lg.get("date_valeur"))
            session.add(LigneReleveBancaire(
                releve_id=rel.id,
                societe_id=societe_id,
                date_operation=d_op.isoformat() if d_op else date_debut,
                date_valeur=d_val.isoformat() if d_val else None,
                reference=str(lg.get("reference") or "").strip() or None,
                libelle=str(lg.get("libelle") or "").strip(),
                debit=round(float(lg.get("debit") or 0.0), 3),
                credit=round(float(lg.get("credit") or 0.0), 3),
                rapproche=False,
            ))
        session.flush()
    return rel


def importer_lignes_releve_csv(
    session: Any,
    societe_id: int,
    releve_id: int,
    csv_text: str,
) -> int:
    """Importe les lignes d'un relevé bancaire depuis un contenu CSV (séparateur `;` ou `,`).

    Colonnes reconnues (insensible à la casse) :
    - Date / Date opération
    - Date valeur (optionnel)
    - Référence / Ref (optionnel)
    - Libellé / Description
    - Débit / Sortie  &  Crédit / Entrée  (OU colonne unique Montant signé)
    """
    from models import LigneReleveBancaire, ReleveBancaire

    rel: Any = session.query(ReleveBancaire).filter_by(id=releve_id, societe_id=societe_id).first()
    if rel is None:
        raise ValueError("Relevé bancaire introuvable.")

    text_clean = (csv_text or "").strip()
    if not text_clean:
        return 0
    delim = ";" if text_clean.splitlines()[0].count(";") >= text_clean.splitlines()[0].count(",") else ","
    reader = csv.DictReader(io.StringIO(text_clean), delimiter=delim)
    count = 0
    for row in reader:
        norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        d_raw = norm.get("date_operation") or norm.get("date opération") or norm.get("date") or ""
        d_op = _parse_iso(d_raw)
        if d_op is None:
            continue
        d_val = _parse_iso(norm.get("date_valeur") or norm.get("date valeur") or "")
        ref = norm.get("reference") or norm.get("référence") or norm.get("ref") or ""
        lib = norm.get("libelle") or norm.get("libellé") or norm.get("description") or norm.get("operation") or ""
        deb = _parse_amount(norm.get("debit") or norm.get("débit") or norm.get("sortie") or 0)
        crd = _parse_amount(norm.get("credit") or norm.get("crédit") or norm.get("entree") or norm.get("entrée") or 0)
        if deb == 0.0 and crd == 0.0 and ("montant" in norm or "amount" in norm):
            m = _parse_amount(norm.get("montant") or norm.get("amount") or 0)
            if m < 0:
                deb = abs(m)
            else:
                crd = m
        if deb == 0.0 and crd == 0.0:
            continue
        session.add(LigneReleveBancaire(
            releve_id=rel.id,
            societe_id=societe_id,
            date_operation=d_op.isoformat(),
            date_valeur=d_val.isoformat() if d_val else None,
            reference=ref or None,
            libelle=lib,
            debit=deb,
            credit=crd,
            rapproche=False,
        ))
        count += 1
    session.flush()
    return count


def pointer_ligne_rapprochement(
    session: Any,
    societe_id: int,
    ligne_releve_id: int,
    ligne_ecriture_id: int,
) -> dict[str, Any]:
    """Pointe manuellement une ligne de relevé bancaire avec une ligne d'écriture comptable 532xxx."""
    from models import LigneEcritureComptable, LigneReleveBancaire

    lr: Any = session.query(LigneReleveBancaire).filter_by(id=ligne_releve_id, societe_id=societe_id).first()
    le: Any = session.query(LigneEcritureComptable).filter_by(id=ligne_ecriture_id, societe_id=societe_id).first()
    if lr is None or le is None:
        raise ValueError("Ligne de relevé ou ligne comptable introuvable.")

    today_iso = date.today().isoformat()
    lr.ligne_ecriture_id = le.id
    lr.rapproche = True
    lr.date_rapprochement = today_iso
    le.rapproche_banque = True
    le.date_rapprochement = today_iso
    session.flush()
    return {"ligne_releve_id": lr.id, "ligne_ecriture_id": le.id, "date_rapprochement": today_iso}


def depointer_ligne_rapprochement(session: Any, societe_id: int, ligne_releve_id: int) -> None:
    """Annule le pointage d'une ligne de relevé bancaire."""
    from models import LigneEcritureComptable, LigneReleveBancaire

    lr: Any = session.query(LigneReleveBancaire).filter_by(id=ligne_releve_id, societe_id=societe_id).first()
    if lr is None:
        return
    if lr.ligne_ecriture_id:
        le: Any = session.query(LigneEcritureComptable).filter_by(id=lr.ligne_ecriture_id, societe_id=societe_id).first()
        if le is not None:
            le.rapproche_banque = False
            le.date_rapprochement = None
    lr.ligne_ecriture_id = None
    lr.rapproche = False
    lr.date_rapprochement = None
    session.flush()


def auto_rapprocher_releve(
    session: Any,
    societe_id: int,
    releve_id: int,
    tolerance_jours: int = 5,
) -> int:
    """Pointage automatique par montant exact (sens inversé banque ↔ compta) et proximité de date."""
    from models import EcritureComptable, LigneEcritureComptable, LigneReleveBancaire, ReleveBancaire

    rel: Any = session.query(ReleveBancaire).filter_by(id=releve_id, societe_id=societe_id).first()
    if rel is None:
        raise ValueError("Relevé bancaire introuvable.")

    compte = str(rel.compte_banque or "532000").strip()
    lignes_rel: list[Any] = (
        session.query(LigneReleveBancaire)
        .filter_by(releve_id=rel.id, societe_id=societe_id, rapproche=False)
        .all()
    )
    lignes_cpt: list[Any] = (
        session.query(LigneEcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            LigneEcritureComptable.compte_numero.like(f"{compte}%"),
            LigneEcritureComptable.rapproche_banque.is_(False),
            EcritureComptable.statut != "ANNULE",
        )
        .all()
    )

    used_le: set[int] = set()
    matched = 0
    today_iso = date.today().isoformat()

    for lr in lignes_rel:
        d_lr = _parse_iso(lr.date_operation)
        lr_deb = round(float(lr.debit or 0.0), 3)   # sortie banque -> crédit 532
        lr_crd = round(float(lr.credit or 0.0), 3)  # entrée banque -> débit 532
        best: Any = None
        best_delta = tolerance_jours + 1
        for le in lignes_cpt:
            if le.id in used_le:
                continue
            le_deb = round(float(le.debit or 0.0), 3)
            le_crd = round(float(le.credit or 0.0), 3)
            # En banque : crédit relevé == débit 532 ; débit relevé == crédit 532
            amt_ok = (lr_crd > 0.001 and abs(lr_crd - le_deb) <= 0.005) or (
                lr_deb > 0.001 and abs(lr_deb - le_crd) <= 0.005
            )
            if not amt_ok:
                continue
            d_le = _parse_iso(getattr(le.ecriture, "date_ecriture", None))
            delta = abs((d_lr - d_le).days) if (d_lr and d_le) else 0
            if delta <= tolerance_jours and delta < best_delta:
                best = le
                best_delta = delta
        if best is not None:
            lr.ligne_ecriture_id = best.id
            lr.rapproche = True
            lr.date_rapprochement = today_iso
            best.rapproche_banque = True
            best.date_rapprochement = today_iso
            used_le.add(best.id)
            matched += 1

    session.flush()
    return matched


def calculer_etat_rapprochement(
    session: Any,
    societe_id: int,
    releve_id: int,
) -> dict[str, Any]:
    """Calcule l'État de Rapprochement Bancaire complet (Solde Comptable ↔ Solde Bancaire ↔ Écart)."""
    from models import EcritureComptable, LigneEcritureComptable, LigneReleveBancaire, ReleveBancaire

    rel: Any = session.query(ReleveBancaire).filter_by(id=releve_id, societe_id=societe_id).first()
    if rel is None:
        raise ValueError("Relevé bancaire introuvable.")

    compte = str(rel.compte_banque or "532000").strip()
    date_fin = str(rel.date_fin or "9999-12-31")

    lignes_cpt: list[Any] = (
        session.query(LigneEcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            LigneEcritureComptable.compte_numero.like(f"{compte}%"),
            EcritureComptable.date_ecriture <= date_fin,
            EcritureComptable.statut != "ANNULE",
        )
        .all()
    )
    solde_comptable = round(sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in lignes_cpt), 3)

    ops_compta_np: list[dict[str, Any]] = []
    for l in lignes_cpt:
        if not bool(l.rapproche_banque):
            ops_compta_np.append({
                "id": int(l.id),
                "date": str(l.ecriture.date_ecriture or ""),
                "piece": str(l.ecriture.numero_piece or ""),
                "libelle": str(l.libelle or l.ecriture.libelle or ""),
                "debit": round(float(l.debit or 0.0), 3),
                "credit": round(float(l.credit or 0.0), 3),
            })

    lignes_rel: list[Any] = (
        session.query(LigneReleveBancaire)
        .filter_by(releve_id=rel.id, societe_id=societe_id)
        .order_by(LigneReleveBancaire.date_operation)
        .all()
    )
    ops_banque_np: list[dict[str, Any]] = []
    nb_pointees = 0
    for lr in lignes_rel:
        if bool(lr.rapproche):
            nb_pointees += 1
        else:
            ops_banque_np.append({
                "id": int(lr.id),
                "date": str(lr.date_operation or ""),
                "reference": str(lr.reference or ""),
                "libelle": str(lr.libelle or ""),
                "debit": round(float(lr.debit or 0.0), 3),
                "credit": round(float(lr.credit or 0.0), 3),
            })

    solde_bancaire = round(float(rel.solde_final or 0.0), 3)
    # Rapprochement côté comptabilité : solde_comptable + opérations banque non enregistrées en compta (+crédit banque -débit banque)
    delta_banque_np = round(sum(o["credit"] - o["debit"] for o in ops_banque_np), 3)
    solde_rapproche_compta = round(solde_comptable + delta_banque_np, 3)

    # Rapprochement côté banque : solde_bancaire + opérations compta non encore passées en banque (+débit 532 -crédit 532)
    delta_compta_np = round(sum(o["debit"] - o["credit"] for o in ops_compta_np), 3)
    solde_rapproche_banque = round(solde_bancaire + delta_compta_np, 3)

    ecart = round(solde_rapproche_compta - solde_rapproche_banque, 3)
    return {
        "releve_id": int(rel.id),
        "compte_banque": compte,
        "banque_nom": str(rel.banque_nom or ""),
        "reference": str(rel.reference or ""),
        "date_debut": str(rel.date_debut or ""),
        "date_fin": date_fin,
        "solde_initial": round(float(rel.solde_initial or 0.0), 3),
        "solde_bancaire": solde_bancaire,
        "solde_comptable": solde_comptable,
        "nb_lignes_releve": len(lignes_rel),
        "nb_pointees": nb_pointees,
        "ops_compta_non_pointees": ops_compta_np,
        "ops_banque_non_pointees": ops_banque_np,
        "solde_rapproche_compta": solde_rapproche_compta,
        "solde_rapproche_banque": solde_rapproche_banque,
        "ecart": ecart,
        "equilibre": abs(ecart) <= 0.005,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 2. COMPTABILITÉ ANALYTIQUE (AXES, SECTIONS, VENTILATIONS, BALANCE)
# ══════════════════════════════════════════════════════════════════════════════

def creer_axe_analytique(session: Any, societe_id: int, code: str, libelle: str) -> Any:
    from models import AxeAnalytique

    c = (code or "").strip().upper()
    if not c or not (libelle or "").strip():
        raise ValueError("Code et libellé de l'axe analytique obligatoires.")
    axe: Any = AxeAnalytique(societe_id=societe_id, code=c, libelle=libelle.strip(), actif=True)
    session.add(axe)
    session.flush()
    return axe


def creer_section_analytique(
    session: Any,
    societe_id: int,
    axe_id: int,
    code: str,
    libelle: str,
    responsable: str = "",
    budget_annuel: float = 0.0,
) -> Any:
    from models import SectionAnalytique

    c = (code or "").strip().upper()
    if not c or not (libelle or "").strip():
        raise ValueError("Code et libellé de la section analytique obligatoires.")
    sec: Any = SectionAnalytique(
        societe_id=societe_id,
        axe_id=axe_id,
        code=c,
        libelle=libelle.strip(),
        responsable=(responsable or "").strip() or None,
        budget_annuel=round(float(budget_annuel or 0.0), 3),
        actif=True,
    )
    session.add(sec)
    session.flush()
    return sec


def ventiler_ligne_analytique(
    session: Any,
    societe_id: int,
    ligne_ecriture_id: int,
    repartitions: list[dict[str, Any]],
) -> list[Any]:
    """Ventile une ligne d'écriture comptable sur une ou plusieurs sections analytiques.

    `repartitions` : liste de `{"section_id": int, "pourcentage": float}` (somme = 100%)
    ou `{"section_id": int, "montant": float}` (somme = montant de la ligne).
    """
    from models import LigneEcritureComptable, VentilationAnalytique

    le: Any = session.query(LigneEcritureComptable).filter_by(id=ligne_ecriture_id, societe_id=societe_id).first()
    if le is None:
        raise ValueError("Ligne d'écriture comptable introuvable.")
    if not repartitions:
        raise ValueError("Au moins une section analytique est requise.")

    base_montant = round(abs(float(le.debit or 0.0) - float(le.credit or 0.0)), 3)
    if base_montant <= 0.0005:
        raise ValueError("La ligne d'écriture a un montant nul.")

    # Supprime l'ancienne ventilation sur cette ligne
    session.query(VentilationAnalytique).filter_by(
        societe_id=societe_id, ligne_ecriture_id=ligne_ecriture_id
    ).delete()

    created: list[Any] = []
    use_pct = any("pourcentage" in r and r["pourcentage"] is not None for r in repartitions)
    if use_pct:
        tot_pct = round(sum(float(r.get("pourcentage") or 0.0) for r in repartitions), 2)
        if abs(tot_pct - 100.0) > 0.05:
            raise ValueError(f"La somme des pourcentages analytiques doit être égale à 100 % (actuel : {tot_pct:.2f} %).")
        cum = 0.0
        for idx, r in enumerate(repartitions):
            pct = round(float(r.get("pourcentage") or 0.0), 4)
            if idx == len(repartitions) - 1:
                mnt = round(base_montant - cum, 3)
            else:
                mnt = round(base_montant * pct / 100.0, 3)
                cum = round(cum + mnt, 3)
            v: Any = VentilationAnalytique(
                societe_id=societe_id,
                ligne_ecriture_id=ligne_ecriture_id,
                section_id=int(r["section_id"]),
                pourcentage=pct,
                montant=mnt,
                notes=str(r.get("notes") or "").strip() or None,
            )
            session.add(v)
            created.append(v)
    else:
        tot_mnt = round(sum(float(r.get("montant") or 0.0) for r in repartitions), 3)
        if abs(tot_mnt - base_montant) > 0.01:
            raise ValueError(
                f"La somme des montants ventilés ({tot_mnt:.3f} DT) doit égaler le montant de la ligne ({base_montant:.3f} DT)."
            )
        for r in repartitions:
            mnt = round(float(r.get("montant") or 0.0), 3)
            pct = round((mnt / base_montant) * 100.0, 4) if base_montant > 0 else 0.0
            v = VentilationAnalytique(
                societe_id=societe_id,
                ligne_ecriture_id=ligne_ecriture_id,
                section_id=int(r["section_id"]),
                pourcentage=pct,
                montant=mnt,
                notes=str(r.get("notes") or "").strip() or None,
            )
            session.add(v)
            created.append(v)

    session.flush()
    return created


def calculer_balance_analytique(
    session: Any,
    societe_id: int,
    exercice: int,
    axe_id: Optional[int] = None,
) -> dict[str, Any]:
    """Calcule la Balance Analytique par section (Charges 6xx, Produits 7xx, Résultat, Budget & Écart)."""
    from models import (
        AxeAnalytique,
        EcritureComptable,
        LigneEcritureComptable,
        SectionAnalytique,
        VentilationAnalytique,
    )

    q_sec = session.query(SectionAnalytique).filter_by(societe_id=societe_id, actif=True)
    if axe_id is not None:
        q_sec = q_sec.filter_by(axe_id=axe_id)
    sections: list[Any] = q_sec.order_by(SectionAnalytique.code).all()
    axes_map = {int(a.id): a for a in session.query(AxeAnalytique).filter_by(societe_id=societe_id).all()}

    sec_stats: dict[int, dict[str, Any]] = {}
    for sec in sections:
        ax = axes_map.get(int(sec.axe_id))
        sec_stats[int(sec.id)] = {
            "section_id": int(sec.id),
            "axe_code": str(ax.code) if ax else "",
            "axe_libelle": str(ax.libelle) if ax else "",
            "code": str(sec.code),
            "libelle": str(sec.libelle),
            "responsable": str(sec.responsable or ""),
            "budget_annuel": round(float(sec.budget_annuel or 0.0), 3),
            "charges": 0.0,
            "produits": 0.0,
            "autres_debit": 0.0,
            "autres_credit": 0.0,
            "nb_ventilations": 0,
        }

    vents: list[Any] = (
        session.query(VentilationAnalytique, LigneEcritureComptable, EcritureComptable)
        .join(LigneEcritureComptable, VentilationAnalytique.ligne_ecriture_id == LigneEcritureComptable.id)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            VentilationAnalytique.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            EcritureComptable.statut != "ANNULE",
        )
        .all()
    )

    for v, le, _ec in vents:
        sid = int(v.section_id)
        if sid not in sec_stats:
            continue
        row = sec_stats[sid]
        c_num = str(le.compte_numero or "").strip()
        mnt = round(float(v.montant or 0.0), 3)
        is_deb = float(le.debit or 0.0) >= float(le.credit or 0.0)
        if c_num.startswith("6"):
            row["charges"] = round(row["charges"] + (mnt if is_deb else -mnt), 3)
        elif c_num.startswith("7"):
            row["produits"] = round(row["produits"] + (mnt if not is_deb else -mnt), 3)
        else:
            if is_deb:
                row["autres_debit"] = round(row["autres_debit"] + mnt, 3)
            else:
                row["autres_credit"] = round(row["autres_credit"] + mnt, 3)
        row["nb_ventilations"] += 1

    lignes_out: list[dict[str, Any]] = []
    tot_ch = tot_pr = tot_bud = 0.0
    for row in sec_stats.values():
        res = round(row["produits"] - row["charges"], 3)
        ecart_bud = round(row["budget_annuel"] - row["charges"], 3) if row["budget_annuel"] > 0 else 0.0
        row["resultat"] = res
        row["ecart_budget"] = ecart_bud
        lignes_out.append(row)
        tot_ch = round(tot_ch + row["charges"], 3)
        tot_pr = round(tot_pr + row["produits"], 3)
        tot_bud = round(tot_bud + row["budget_annuel"], 3)

    return {
        "exercice": exercice,
        "lignes": lignes_out,
        "total_charges": tot_ch,
        "total_produits": tot_pr,
        "resultat_global": round(tot_pr - tot_ch, 3),
        "total_budget": tot_bud,
    }


def definir_budget_analytique(
    session: Any,
    societe_id: int,
    section_id: int,
    exercice: int,
    budget_charges: float = 0.0,
    budget_produits: float = 0.0,
    notes: str = "",
) -> Any:
    """Crée ou met à jour le budget annuel d'une section analytique pour un exercice donné."""
    from models import BudgetAnalytique

    row: Any = (
        session.query(BudgetAnalytique)
        .filter_by(societe_id=societe_id, section_id=section_id, exercice=exercice)
        .first()
    )
    if row is None:
        row = BudgetAnalytique(
            societe_id=societe_id,
            section_id=section_id,
            exercice=exercice,
        )
        session.add(row)
    row.budget_charges = round(max(0.0, float(budget_charges or 0.0)), 3)
    row.budget_produits = round(max(0.0, float(budget_produits or 0.0)), 3)
    row.notes = (notes or "").strip()[:250] or None
    session.flush()
    return row


def calculer_suivi_budgetaire_analytique(
    session: Any,
    societe_id: int,
    exercice: int,
) -> dict[str, Any]:
    """Compare le budget annuel prévu (Charges 6xx / Produits 7xx) au réalisé analytique de l'exercice."""
    from models import BudgetAnalytique

    bal = calculer_balance_analytique(session, societe_id, exercice)
    b_map = {
        int(b.section_id): b
        for b in session.query(BudgetAnalytique).filter_by(societe_id=societe_id, exercice=exercice).all()
    }
    lignes_out: list[dict[str, Any]] = []
    tot_bc = tot_bp = tot_rc = tot_rp = 0.0
    for row in bal["lignes"]:
        sid = int(row["section_id"])
        b_obj: Any = b_map.get(sid)
        prev_ch = float(b_obj.budget_charges or 0.0) if b_obj is not None else float(row["budget_annuel"] or 0.0)
        prev_pr = float(b_obj.budget_produits or 0.0) if b_obj is not None else 0.0
        real_ch = float(row["charges"])
        real_pr = float(row["produits"])
        ecart_ch = round(prev_ch - real_ch, 3)  # positif = économie, négatif = dépassement
        ecart_pr = round(real_pr - prev_pr, 3)  # positif = objectif dépassé
        pct_ch = round((real_ch / prev_ch) * 100.0, 1) if prev_ch > 0.005 else 0.0
        pct_pr = round((real_pr / prev_pr) * 100.0, 1) if prev_pr > 0.005 else 0.0
        lignes_out.append({
            **row,
            "budget_charges": round(prev_ch, 3),
            "budget_produits": round(prev_pr, 3),
            "ecart_charges": ecart_ch,
            "ecart_produits": ecart_pr,
            "taux_conso_charges_pct": pct_ch,
            "taux_real_produits_pct": pct_pr,
            "depassement": bool(prev_ch > 0.005 and real_ch > prev_ch),
        })
        tot_bc = round(tot_bc + prev_ch, 3)
        tot_bp = round(tot_bp + prev_pr, 3)
        tot_rc = round(tot_rc + real_ch, 3)
        tot_rp = round(tot_rp + real_pr, 3)

    return {
        "exercice": exercice,
        "lignes": lignes_out,
        "total_budget_charges": tot_bc,
        "total_budget_produits": tot_bp,
        "total_realise_charges": tot_rc,
        "total_realise_produits": tot_rp,
        "ecart_charges_global": round(tot_bc - tot_rc, 3),
        "ecart_produits_global": round(tot_rp - tot_bp, 3),
    }


def definir_regle_ventilation_analytique(
    session: Any,
    societe_id: int,
    prefixe_compte: str,
    repartition: list[dict[str, Any]],
    notes: str = "",
) -> Any:
    """Crée ou met à jour une règle d'éclatement analytique par préfixe de compte (6xx / 7xx)."""
    from models import RegleVentilationAnalytique

    pref = (prefixe_compte or "").strip()
    if not pref or pref[0] not in ("6", "7"):
        raise ValueError("Le préfixe de compte doit commencer par 6 (charges) ou 7 (produits).")
    if not repartition:
        raise ValueError("La répartition analytique ne peut pas être vide.")
    tot_pct = sum(float(r.get("pourcentage") or 0.0) for r in repartition)
    if abs(tot_pct - 100.0) > 0.05:
        raise ValueError(f"La somme des pourcentages doit être égale à 100 % (actuel : {tot_pct:.2f} %).")

    clean = [
        {"section_id": int(r["section_id"]), "pourcentage": round(float(r["pourcentage"]), 4)}
        for r in repartition
        if float(r.get("pourcentage") or 0.0) > 0.0
    ]
    rule: Any = (
        session.query(RegleVentilationAnalytique)
        .filter_by(societe_id=societe_id, prefixe_compte=pref[:20])
        .first()
    )
    if rule is None:
        rule = RegleVentilationAnalytique(societe_id=societe_id, prefixe_compte=pref[:20])
        session.add(rule)
    rule.repartition_json = json.dumps(clean, ensure_ascii=False)
    rule.actif = True
    rule.notes = (notes or "").strip()[:250] or None
    session.flush()
    return rule


def appliquer_regles_ventilation_auto(
    session: Any,
    societe_id: int,
    exercice: int,
) -> dict[str, int]:
    """Applique les règles d'éclatement par défaut aux lignes 6xx/7xx validées non encore ventilées."""
    from models import EcritureComptable, LigneEcritureComptable, RegleVentilationAnalytique, VentilationAnalytique

    rules: list[Any] = (
        session.query(RegleVentilationAnalytique)
        .filter_by(societe_id=societe_id, actif=True)
        .all()
    )
    if not rules:
        return {"lignes_ventilees": 0, "lignes_ignorees": 0}
    # Préfixe le plus long prioritaire (ex: 607100 avant 607 avant 6)
    rules_sorted = sorted(rules, key=lambda r: len(str(r.prefixe_compte or "")), reverse=True)

    already_ids = {
        int(row[0])
        for row in session.query(VentilationAnalytique.ligne_ecriture_id).filter_by(societe_id=societe_id).all()
    }
    lgs: list[Any] = (
        session.query(LigneEcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            EcritureComptable.statut == "VALIDE",
        )
        .all()
    )
    nb_vent = nb_skip = 0
    for lg in lgs:
        cpt = str(lg.compte_numero or "")
        if not cpt or cpt[0] not in ("6", "7") or int(lg.id) in already_ids:
            continue
        match_rule = next((r for r in rules_sorted if cpt.startswith(str(r.prefixe_compte))), None)
        if match_rule is None:
            nb_skip += 1
            continue
        rep = json.loads(str(match_rule.repartition_json or "[]"))
        if not rep:
            nb_skip += 1
            continue
        ventiler_ligne_analytique(session, societe_id, int(lg.id), rep)
        nb_vent += 1
    session.flush()
    return {"lignes_ventilees": nb_vent, "lignes_ignorees": nb_skip}


# ══════════════════════════════════════════════════════════════════════════════
# 3. MODÈLES D'ÉCRITURES & ABONNEMENTS COMPTABLES
# ══════════════════════════════════════════════════════════════════════════════

def creer_modele_ecriture(
    session: Any,
    societe_id: int,
    code: str,
    libelle: str,
    lignes: list[dict[str, Any]],
    journal_code: str = "OD",
    periodicite: str = "MENSUEL",
    prochaine_echeance: Optional[str] = None,
    date_fin: Optional[str] = None,
    auto_valider: bool = False,
    notes: str = "",
) -> Any:
    """Crée un modèle d'écriture comptable équilibré (Débit == Crédit)."""
    from models import ModeleEcritureComptable

    if not lignes or len(lignes) < 2:
        raise ValueError("Un modèle d'écriture doit comporter au moins 2 lignes (Débit / Crédit).")
    tot_d = round(sum(float(l.get("debit") or 0.0) for l in lignes), 3)
    tot_c = round(sum(float(l.get("credit") or 0.0) for l in lignes), 3)
    if abs(tot_d - tot_c) > 0.005 or tot_d <= 0.0:
        raise ValueError(f"Le modèle d'écriture n'est pas équilibré (Débit={tot_d:.3f} DT, Crédit={tot_c:.3f} DT).")

    mod: Any = ModeleEcritureComptable(
        societe_id=societe_id,
        code=(code or "").strip().upper() or f"MOD-{datetime.now().strftime('%H%M%S')}",
        libelle=(libelle or "").strip(),
        journal_code=(journal_code or "OD").strip().upper(),
        periodicite=(periodicite or "MENSUEL").strip().upper(),
        prochaine_echeance=prochaine_echeance,
        date_fin=date_fin,
        lignes_json=json.dumps(lignes, ensure_ascii=False),
        auto_valider=auto_valider,
        actif=True,
        notes=(notes or "").strip() or None,
    )
    session.add(mod)
    session.flush()
    return mod


def generer_ecriture_depuis_modele(
    session: Any,
    societe_id: int,
    modele_id: int,
    date_ecriture: Optional[str] = None,
    libelle_override: Optional[str] = None,
) -> Any:
    """Génère une écriture comptable SCE depuis un modèle enregistré."""
    from models import EcritureComptable, LigneEcritureComptable, ModeleEcritureComptable

    mod: Any = session.query(ModeleEcritureComptable).filter_by(id=modele_id, societe_id=societe_id).first()
    if mod is None:
        raise ValueError("Modèle d'écriture introuvable.")

    d_iso = date_ecriture or mod.prochaine_echeance or date.today().isoformat()
    d_obj = _parse_iso(d_iso) or date.today()
    lignes_cfg: list[dict[str, Any]] = json.loads(mod.lignes_json or "[]")
    if not lignes_cfg:
        raise ValueError("Le modèle d'écriture ne contient aucune ligne.")

    nb_ex = (
        session.query(EcritureComptable)
        .filter_by(societe_id=societe_id, exercice=d_obj.year, journal_code=mod.journal_code)
        .count()
    )
    num_piece = f"{mod.journal_code}-{d_obj.year}-{nb_ex + 1:05d}"

    ec: Any = EcritureComptable(
        societe_id=societe_id,
        exercice=d_obj.year,
        journal_code=mod.journal_code,
        numero_piece=num_piece,
        date_ecriture=d_obj.isoformat(),
        libelle=(libelle_override or f"{mod.libelle} ({d_obj.strftime('%m/%Y')})").strip(),
        source_type="MODELE_ABONNEMENT",
        source_id=mod.id,
        statut="VALIDE" if bool(mod.auto_valider) else "BROUILLARD",
    )
    session.add(ec)
    session.flush()

    for lg in lignes_cfg:
        session.add(LigneEcritureComptable(
            ecriture_id=ec.id,
            societe_id=societe_id,
            compte_numero=str(lg.get("compte_numero") or "").strip(),
            compte_libelle=str(lg.get("compte_libelle") or "").strip() or None,
            tiers_nom=str(lg.get("tiers_nom") or "").strip() or None,
            libelle=str(lg.get("libelle") or ec.libelle).strip(),
            debit=round(float(lg.get("debit") or 0.0), 3),
            credit=round(float(lg.get("credit") or 0.0), 3),
        ))

    mod.nb_generations = int(mod.nb_generations or 0) + 1
    mod.derniere_ecriture_id = ec.id
    session.flush()
    return ec


def generer_abonnements_comptables_echus(
    session: Any,
    societe_id: int,
    date_ref: Optional[str] = None,
) -> list[Any]:
    """Génère automatiquement toutes les écritures des abonnements comptables arrivés à échéance."""
    from models import ModeleEcritureComptable

    d_ref = _parse_iso(date_ref) or date.today()
    d_ref_iso = d_ref.isoformat()
    mods: list[Any] = (
        session.query(ModeleEcritureComptable)
        .filter(
            ModeleEcritureComptable.societe_id == societe_id,
            ModeleEcritureComptable.actif.is_(True),
            ModeleEcritureComptable.periodicite != "PONCTUEL",
            ModeleEcritureComptable.prochaine_echeance.isnot(None),
            ModeleEcritureComptable.prochaine_echeance <= d_ref_iso,
        )
        .all()
    )
    generees: list[Any] = []
    for mod in mods:
        if mod.date_fin and str(mod.prochaine_echeance) > str(mod.date_fin):
            continue
        ec = generer_ecriture_depuis_modele(session, societe_id, int(mod.id), date_ecriture=str(mod.prochaine_echeance))
        mod.prochaine_echeance = _advance_echeance(str(mod.prochaine_echeance), str(mod.periodicite))
        generees.append(ec)
    session.flush()
    return generees


# ══════════════════════════════════════════════════════════════════════════════
# 4. BALANCE ÂGÉE COMPTABLE (411 CLIENTS / 401 FOURNISSEURS)
# ══════════════════════════════════════════════════════════════════════════════

def calculer_balance_agee_comptable(
    session: Any,
    societe_id: int,
    prefixe_compte: str = "411",
    date_ref: Optional[str] = None,
) -> dict[str, Any]:
    """Calcule la Balance Âgée Comptable des écritures non lettrées (411 Clients ou 401 Fournisseurs)."""
    from models import EcritureComptable, LigneEcritureComptable

    pref = (prefixe_compte or "411").strip()
    d_ref = _parse_iso(date_ref) or date.today()
    est_client = pref.startswith("41")

    lignes: list[Any] = (
        session.query(LigneEcritureComptable, EcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            LigneEcritureComptable.compte_numero.like(f"{pref}%"),
            EcritureComptable.statut != "ANNULE",
            EcritureComptable.date_ecriture <= d_ref.isoformat(),
        )
        .all()
    )

    groupes: dict[tuple[str, str], dict[str, Any]] = {}
    for le, ec in lignes:
        if str(le.lettrage or "").strip():
            continue
        solde = round(
            (float(le.debit or 0.0) - float(le.credit or 0.0))
            if est_client
            else (float(le.credit or 0.0) - float(le.debit or 0.0)),
            3,
        )
        if abs(solde) <= 0.005:
            continue
        key = (str(le.compte_numero or ""), str(le.tiers_nom or le.compte_libelle or "Tiers divers"))
        if key not in groupes:
            groupes[key] = {
                "compte_numero": key[0],
                "tiers_nom": key[1],
                "non_echu": 0.0,
                "j_0_30": 0.0,
                "j_31_60": 0.0,
                "j_61_90": 0.0,
                "j_plus_90": 0.0,
                "total": 0.0,
                "nb_lignes": 0,
            }
        d_ec = _parse_iso(ec.date_ecriture) or d_ref
        age = (d_ref - d_ec).days
        g = groupes[key]
        if age <= 0:
            g["non_echu"] = round(g["non_echu"] + solde, 3)
        elif age <= 30:
            g["j_0_30"] = round(g["j_0_30"] + solde, 3)
        elif age <= 60:
            g["j_31_60"] = round(g["j_31_60"] + solde, 3)
        elif age <= 90:
            g["j_61_90"] = round(g["j_61_90"] + solde, 3)
        else:
            g["j_plus_90"] = round(g["j_plus_90"] + solde, 3)
        g["total"] = round(g["total"] + solde, 3)
        g["nb_lignes"] += 1

    rows = sorted(
        [r for r in groupes.values() if abs(r["total"]) > 0.005],
        key=lambda x: x["total"],
        reverse=True,
    )
    totaux = {
        "non_echu": round(sum(r["non_echu"] for r in rows), 3),
        "j_0_30": round(sum(r["j_0_30"] for r in rows), 3),
        "j_31_60": round(sum(r["j_31_60"] for r in rows), 3),
        "j_61_90": round(sum(r["j_61_90"] for r in rows), 3),
        "j_plus_90": round(sum(r["j_plus_90"] for r in rows), 3),
        "total": round(sum(r["total"] for r in rows), 3),
    }
    return {
        "prefixe_compte": pref,
        "type_tiers": "CLIENTS" if est_client else "FOURNISSEURS",
        "date_ref": d_ref.isoformat(),
        "lignes": rows,
        "totaux": totaux,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 5. TABLEAU DES FLUX DE TRÉSORERIE (NCT 01 — MODÈLE TUNISIEN)
# ══════════════════════════════════════════════════════════════════════════════

def _solde_comptes(session: Any, societe_id: int, exercice: int, prefixes: tuple[str, ...]) -> float:
    """Retourne le solde cumulé (Débit - Crédit) des comptes commençant par `prefixes` sur l'exercice."""
    from models import EcritureComptable, LigneEcritureComptable

    lignes: list[Any] = (
        session.query(LigneEcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            EcritureComptable.statut != "ANNULE",
        )
        .all()
    )
    tot = 0.0
    for l in lignes:
        num = str(l.compte_numero or "").strip()
        if any(num.startswith(p) for p in prefixes):
            tot += float(l.debit or 0.0) - float(l.credit or 0.0)
    return round(tot, 3)


def calculer_flux_tresorerie_nct01(
    session: Any,
    societe_id: int,
    exercice: int,
) -> dict[str, Any]:
    """Calcule le Tableau des Flux de Trésorerie (méthode indirecte — NCT 01 Tunisie).

    - A. Flux de trésorerie liés à l'exploitation
    - B. Flux de trésorerie liés aux activités d'investissement
    - C. Flux de trésorerie liés aux activités de financement
    - Variation de trésorerie, Trésorerie début & fin d'exercice.
    """
    ex_n = exercice
    ex_p = ex_n - 1

    # Résultat net N = Produits (7xx crédit - débit) - Charges (6xx débit - crédit)
    produits_n = -_solde_comptes(session, societe_id, ex_n, ("7",))
    charges_n = _solde_comptes(session, societe_id, ex_n, ("6",))
    resultat_net = round(produits_n - charges_n, 3)

    # Ajustements sans incidence sur la trésorerie
    dotations_n = _solde_comptes(session, societe_id, ex_n, ("68",))
    reprises_n = -_solde_comptes(session, societe_id, ex_n, ("78",))

    # Variations du BFR (Actif circulant : hausse = emploi négatif ; Passif circulant : hausse = ressource positive)
    stocks_n = _solde_comptes(session, societe_id, ex_n, ("3",))
    stocks_p = _solde_comptes(session, societe_id, ex_p, ("3",))
    var_stocks = round(-(stocks_n - stocks_p), 3)

    clients_n = _solde_comptes(session, societe_id, ex_n, ("41",))
    clients_p = _solde_comptes(session, societe_id, ex_p, ("41",))
    var_clients = round(-(clients_n - clients_p), 3)

    autres_creances_n = _solde_comptes(session, societe_id, ex_n, ("4366", "4367", "45"))
    autres_creances_p = _solde_comptes(session, societe_id, ex_p, ("4366", "4367", "45"))
    var_autres_creances = round(-(autres_creances_n - autres_creances_p), 3)

    # Dettes fournisseurs & fiscales/sociales (soldes créditeurs -> signe inversé)
    fourn_n = -_solde_comptes(session, societe_id, ex_n, ("40",))
    fourn_p = -_solde_comptes(session, societe_id, ex_p, ("40",))
    var_fournisseurs = round(fourn_n - fourn_p, 3)

    dettes_fs_n = -_solde_comptes(session, societe_id, ex_n, ("42", "432", "433", "434", "4365", "437"))
    dettes_fs_p = -_solde_comptes(session, societe_id, ex_p, ("42", "432", "433", "434", "4365", "437"))
    var_dettes_fs = round(dettes_fs_n - dettes_fs_p, 3)

    flux_exploitation = round(
        resultat_net + dotations_n - reprises_n + var_stocks + var_clients + var_autres_creances + var_fournisseurs + var_dettes_fs,
        3,
    )

    # B. Investissement : variation brute des immobilisations (21x..26x, hors amortissements 28x)
    immos_n = _solde_comptes(session, societe_id, ex_n, ("21", "22", "23", "24", "25", "26"))
    immos_p = _solde_comptes(session, societe_id, ex_p, ("21", "22", "23", "24", "25", "26"))
    flux_investissement = round(-(immos_n - immos_p), 3)

    # C. Financement : variation capital / réserves (10x, 11x) + emprunts (16x)
    cap_n = -_solde_comptes(session, societe_id, ex_n, ("10", "11"))
    cap_p = -_solde_comptes(session, societe_id, ex_p, ("10", "11"))
    var_capital = round(cap_n - cap_p, 3)

    emp_n = -_solde_comptes(session, societe_id, ex_n, ("16",))
    emp_p = -_solde_comptes(session, societe_id, ex_p, ("16",))
    var_emprunts = round(emp_n - emp_p, 3)

    flux_financement = round(var_capital + var_emprunts, 3)

    variation_tresorerie = round(flux_exploitation + flux_investissement + flux_financement, 3)
    treso_debut = _solde_comptes(session, societe_id, ex_p, ("53", "54"))
    treso_fin = _solde_comptes(session, societe_id, ex_n, ("53", "54"))
    variation_reelle = round(treso_fin - treso_debut, 3)

    return {
        "exercice": ex_n,
        "exploitation": {
            "resultat_net": resultat_net,
            "dotations": dotations_n,
            "reprises": reprises_n,
            "var_stocks": var_stocks,
            "var_clients": var_clients,
            "var_autres_creances": var_autres_creances,
            "var_fournisseurs": var_fournisseurs,
            "var_dettes_fiscales_sociales": var_dettes_fs,
            "total": flux_exploitation,
        },
        "investissement": {
            "var_immobilisations": flux_investissement,
            "total": flux_investissement,
        },
        "financement": {
            "var_capital_reserves": var_capital,
            "var_emprunts": var_emprunts,
            "total": flux_financement,
        },
        "variation_tresorerie": variation_tresorerie,
        "tresorerie_debut": treso_debut,
        "tresorerie_fin": treso_fin,
        "variation_reelle": variation_reelle,
        "ecart_controle": round(variation_reelle - variation_tresorerie, 3),
    }


# ══════════════════════════════════════════════════════════════════════════════
# 6. EXPORTS PDF A4 — RAPPROCHEMENT, BALANCE ÂGÉE & FLUX DE TRÉSORERIE NCT 01
# ══════════════════════════════════════════════════════════════════════════════

def _build_compta_pdf_table(output_path: str, soc_nom: str, title: str, subtitle: str, headers: list[str], rows: list[list[str]], col_widths_mm: list[float]) -> str:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    navy = colors.HexColor("#1E3A8A")
    st = getSampleStyleSheet()
    st_t = ParagraphStyle("ct", parent=st["Normal"], fontSize=13, leading=16, textColor=navy, spaceAfter=4)
    st_s = ParagraphStyle("cs", parent=st["Normal"], fontSize=9, leading=12, textColor=colors.HexColor("#475569"), spaceAfter=6)
    st_c = ParagraphStyle("cc", parent=st["Normal"], fontSize=8, leading=10)
    st_h = ParagraphStyle("ch", parent=st["Normal"], fontSize=8, leading=10, textColor=colors.white)

    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    story: list[Any] = [
        Paragraph(f"<b>{soc_nom}</b>", st_s),
        Paragraph(f"<b>{title}</b>", st_t),
        Paragraph(subtitle, st_s),
        HRFlowable(width="100%", thickness=1.0, color=navy),
        Spacer(1, 4 * mm),
    ]
    data = [[Paragraph(f"<b>{h}</b>", st_h) for h in headers]]
    for r in rows:
        data.append([Paragraph(cell, st_c) for cell in r])
    t = Table(data, colWidths=[w * mm for w in col_widths_mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"GestionERP Tunisie — Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}", st_s))
    doc.build(story)
    return output_path


def generer_rapprochement_bancaire_pdf(session: Any, societe_id: int, releve_id: int, output_path: str) -> str:
    """Génère le PDF A4 officiel de l'État de Rapprochement Bancaire (532xxx)."""
    from models import Societe
    soc: Any = session.get(Societe, societe_id)
    etat = calculer_etat_rapprochement(session, societe_id, releve_id)
    rows: list[list[str]] = [
        ["Solde Comptable (compte " + etat["compte_banque"] + ")", f"{etat['solde_comptable']:,.3f} DT"],
        ["Solde Relevé Bancaire (" + etat["banque_nom"] + ")", f"{etat['solde_bancaire']:,.3f} DT"],
        ["Opérations comptables non pointées (" + str(len(etat["ops_compta_non_pointees"])) + ")", f"{sum(o['debit'] - o['credit'] for o in etat['ops_compta_non_pointees']):,.3f} DT"],
        ["Opérations bancaires non pointées (" + str(len(etat["ops_banque_non_pointees"])) + ")", f"{sum(o['credit'] - o['debit'] for o in etat['ops_banque_non_pointees']):,.3f} DT"],
        ["Solde Rapproché Comptabilité", f"{etat['solde_rapproche_compta']:,.3f} DT"],
        ["Solde Rapproché Banque", f"{etat['solde_rapproche_banque']:,.3f} DT"],
        ["ÉCART DE RAPPROCHEMENT", f"{etat['ecart']:,.3f} DT ({'ÉQUILIBRÉ' if etat['equilibre'] else 'ÉCART'})"],
    ]
    return _build_compta_pdf_table(
        output_path,
        str(getattr(soc, "raison_sociale", None) or "Société"),
        f"ÉTAT DE RAPPROCHEMENT BANCAIRE — {etat['compte_banque']}",
        f"Relevé {etat['reference']} ({etat['date_debut']} → {etat['date_fin']}) · {etat['nb_pointees']}/{etat['nb_lignes_releve']} ligne(s) pointée(s)",
        ["Rubrique", "Montant (DT)"],
        rows,
        [136.0, 50.0],
    )


def generer_balance_agee_compta_pdf(session: Any, societe_id: int, prefixe_compte: str, date_ref: Optional[str], output_path: str) -> str:
    """Génère le PDF A4 de la Balance Âgée Comptable (411 Clients / 401 Fournisseurs)."""
    from models import Societe
    soc: Any = session.get(Societe, societe_id)
    ba = calculer_balance_agee_comptable(session, societe_id, prefixe_compte, date_ref)
    rows: list[list[str]] = []
    for r in ba["lignes"]:
        rows.append([
            r["compte_numero"], r["tiers_nom"],
            f"{r['non_echu']:,.3f}", f"{r['j_0_30']:,.3f}",
            f"{r['j_31_60']:,.3f}", f"{r['j_61_90']:,.3f}",
            f"{r['j_plus_90']:,.3f}", f"{r['total']:,.3f}",
        ])
    t = ba["totaux"]
    rows.append([
        "TOTAL", ba["type_tiers"],
        f"{t['non_echu']:,.3f}", f"{t['j_0_30']:,.3f}",
        f"{t['j_31_60']:,.3f}", f"{t['j_61_90']:,.3f}",
        f"{t['j_plus_90']:,.3f}", f"{t['total']:,.3f}",
    ])
    return _build_compta_pdf_table(
        output_path,
        str(getattr(soc, "raison_sociale", None) or "Société"),
        f"BALANCE ÂGÉE COMPTABLE — {ba['type_tiers']} ({ba['prefixe_compte']}xxx)",
        f"Date de référence : {ba['date_ref']} · Écritures non lettrées uniquement",
        ["Compte", "Tiers", "Non échu", "0-30j", "31-60j", "61-90j", ">90j", "Total DT"],
        rows,
        [20.0, 48.0, 19.0, 19.0, 19.0, 19.0, 19.0, 23.0],
    )


def generer_flux_tresorerie_nct01_pdf(session: Any, societe_id: int, exercice: int, output_path: str) -> str:
    """Génère le PDF A4 du Tableau des Flux de Trésorerie conforme NCT 01 Tunisie."""
    from models import Societe
    soc: Any = session.get(Societe, societe_id)
    ft = calculer_flux_tresorerie_nct01(session, societe_id, exercice)
    ex, inv, fin = ft["exploitation"], ft["investissement"], ft["financement"]
    rows = [
        ["A. FLUX LIÉS À L'EXPLOITATION", ""],
        ["  Résultat net de l'exercice", f"{ex['resultat_net']:,.3f}"],
        ["  + Dotations amortissements & provisions (68x)", f"{ex['dotations']:,.3f}"],
        ["  - Reprises sur provisions (78x)", f"{-ex['reprises']:,.3f}"],
        ["  Variation des stocks (3x)", f"{ex['var_stocks']:,.3f}"],
        ["  Variation des clients (41x)", f"{ex['var_clients']:,.3f}"],
        ["  Variation des fournisseurs (40x)", f"{ex['var_fournisseurs']:,.3f}"],
        ["  Variation des dettes fiscales & sociales", f"{ex['var_dettes_fiscales_sociales']:,.3f}"],
        ["  = Flux nets d'exploitation (A)", f"{ex['total']:,.3f}"],
        ["B. FLUX LIÉS AUX INVESTISSEMENTS (21x-26x)", f"{inv['total']:,.3f}"],
        ["C. FLUX LIÉS AU FINANCEMENT (10x, 11x, 16x)", f"{fin['total']:,.3f}"],
        ["VARIATION DE TRÉSORERIE (A + B + C)", f"{ft['variation_tresorerie']:,.3f}"],
        ["Trésorerie début d'exercice (N-1)", f"{ft['tresorerie_debut']:,.3f}"],
        ["Trésorerie clôture d'exercice (N)", f"{ft['tresorerie_fin']:,.3f}"],
    ]
    return _build_compta_pdf_table(
        output_path,
        str(getattr(soc, "raison_sociale", None) or "Société"),
        f"TABLEAU DES FLUX DE TRÉSORERIE (NCT 01) — EXERCICE {exercice}",
        "Système Comptable des Entreprises (Tunisie) — Méthode indirecte",
        ["Rubrique", "Montant (DT)"],
        rows,
        [140.0, 46.0],
    )
