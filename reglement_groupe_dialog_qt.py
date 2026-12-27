# -*- coding: utf-8 -*-
"""
reglement_groupe_dialog_qt.py
=============================
Dialogue de règlement groupé (paiement de plusieurs factures en même temps)
avec saisie d'une référence commune (N° de chèque, référence virement, traite…)
et répartition automatique (FIFO) ou manuelle.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import Qt, QDate, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_calendar_style, apply_table_theme
from utils_math import flt

logger = logging.getLogger(__name__)

MODES_PAIEMENT = ("Espèces", "Chèque", "Virement", "Traite", "Carte")


# ─────────────────────────────────────────────────────────────────────────────
# Fonctions métier pures (testables indépendamment de l'UI)
# ─────────────────────────────────────────────────────────────────────────────

def calculer_reste_a_payer_factures(
    session,
    sens: str,
    facture_ids: list[int],
) -> list[dict]:
    """Charge les factures sélectionnées et calcule leur reste à payer.

    Pour les achats, la retenue à la source déduite du net à payer suit la
    même règle que le règlement unitaire (`AchatFactureDialogQt._compute_rs_and_net`) :
    1. Certificat `RetenueDetail` lié (`retenue_detail_id`), réparti au prorata
       de `(TTC - timbre)` si le certificat couvre plusieurs factures.
    2. À défaut, estimation depuis la fiche fournisseur (`rs_applicable` et
       `rs_defaut_taux` sur `TTC - timbre` si `TTC >= 1000 D` ou taux >= 5 %).
    """
    from models import FactureAchat, FactureVente, RetenueDetail, Tiers

    if not facture_ids:
        return []

    is_achat = (sens or "").strip().lower().startswith("achat")
    model = FactureAchat if is_achat else FactureVente
    rows = (
        session.query(model)
        .filter(model.id.in_(facture_ids))
        .order_by(model.date_facture.asc(), model.id.asc())
        .all()
    )

    # Pré-calcul RS pour les achats (Priorité 1 : certificat lié, Priorité 2 : fiche fournisseur)
    rs_par_facture: dict[int, float] = {}
    rs_source_par_facture: dict[int, str] = {}
    rs_deja_emise_map: dict[int, float] = {}
    tiers_map: dict[int, Any] = {}
    if is_achat:
        rd_ids = {
            getattr(f, "retenue_detail_id", None)
            for f in rows
            if getattr(f, "retenue_detail_id", None)
        }
        rd_map: dict[int, Any] = {}
        if rd_ids:
            for rd in session.query(RetenueDetail).filter(RetenueDetail.id.in_(rd_ids)).all():
                rd_map[rd.id] = rd

        by_rd: dict[int, list] = {}
        for f in rows:
            rd_id = getattr(f, "retenue_detail_id", None)
            if rd_id and rd_id in rd_map:
                by_rd.setdefault(rd_id, []).append(f)

        for rd_id, group_facs in by_rd.items():
            rd_obj = rd_map[rd_id]
            rs_total = float(rd_obj.montant_retenue or 0.0)
            taux_raw = float(getattr(rd_obj, "taux_retenue", 0.0) or 0.0)
            code_rd = getattr(rd_obj, "code_retenue", None)
            taux_pct = taux_raw if (taux_raw > 1.0 if code_rd == 34 else taux_raw >= 0.5) else taux_raw * 100.0
            all_linked = (
                session.query(FactureAchat)
                .filter(FactureAchat.retenue_detail_id == rd_id)
                .all()
            )
            if len(all_linked) <= 1:
                rs_par_facture[group_facs[0].id] = flt(rs_total)
                rs_source_par_facture[group_facs[0].id] = (
                    f"Certificat RS lié ({taux_pct:.2f}%)" if taux_pct > 0 else "Certificat RS lié"
                )
            else:
                def _signed_base(x):
                    is_av_x = (getattr(x, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
                    b_x = max(0.0, abs(float(x.total_ttc or 0.0)) - abs(float(x.timbre or 0.0)))
                    return -b_x if is_av_x else b_x

                tot_base = sum(_signed_base(x) for x in all_linked)
                for f in group_facs:
                    if abs(tot_base) > 0.001:
                        b = _signed_base(f)
                        rs_par_facture[f.id] = flt(rs_total * (b / tot_base))
                    else:
                        rs_par_facture[f.id] = flt(rs_total / max(1, len(all_linked)))
                    rs_source_par_facture[f.id] = f"Certificat RS groupé ({len(all_linked)} fact.)"

        # Suivi cumulé des RS partielles déjà émises (y compris après liaison finale de retenue_detail_id,
        # en excluant uniquement le certificat principal déjà compté dans rs_par_facture)
        all_fa_ids = [f.id for f in rows]
        fa_main_rd_id = {f.id: getattr(f, "retenue_detail_id", None) for f in rows}
        rs_deja_emise_map: dict[int, float] = {}
        if all_fa_ids:
            partial_rds = (
                session.query(RetenueDetail)
                .filter(RetenueDetail.facture_achat_id.in_(all_fa_ids))
                .all()
            )
            for prd in partial_rds:
                if (getattr(prd, "statut_tej", "Actif") or "Actif") == "Annulé":
                    continue
                fa_ref = getattr(prd, "facture_achat_id", None)
                if fa_ref is not None:
                    fa_ref_int = int(fa_ref)
                    if fa_main_rd_id.get(fa_ref_int) == getattr(prd, "id", None):
                        continue
                    rs_deja_emise_map[fa_ref_int] = flt(
                        rs_deja_emise_map.get(fa_ref_int, 0.0)
                        + float(getattr(prd, "montant_retenue", 0.0) or 0.0)
                    )

        # Charger les fiches fournisseurs pour fallback RS sur les factures sans certificat lié
        t_ids = {
            getattr(f, "fournisseur_tiers_id", None)
            for f in rows
            if getattr(f, "fournisseur_tiers_id", None)
        }
        if t_ids:
            for t_obj in session.query(Tiers).filter(Tiers.id.in_(t_ids)).all():
                tiers_map[t_obj.id] = t_obj

        # Cumul TTC par fournisseur pour évaluer le seuil légal de 1 000 DT sur le paiement global
        sum_ttc_by_tiers: dict[Any, float] = {}
        for f in rows:
            if (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
                continue
            tk_f = getattr(f, "fournisseur_tiers_id", None) or (getattr(f, "fournisseur", "") or "").strip().upper()
            sum_ttc_by_tiers[tk_f] = flt(
                sum_ttc_by_tiers.get(tk_f, 0.0) + abs(float(f.total_ttc or 0.0))
            )
    else:
        sum_ttc_by_tiers = {}

    result: list[dict] = []
    for f in rows:
        is_avoir = (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        ttc_abs = flt(abs(float(f.total_ttc or 0.0)))
        timbre = flt(abs(float(getattr(f, "timbre", 0.0) or 0.0)))
        d_fac = getattr(f, "date_facture", None)
        tiers_nom = (getattr(f, "fournisseur", None) if is_achat else getattr(f, "client", None)) or "—"
        tiers_id = getattr(f, "fournisseur_tiers_id", None) if is_achat else getattr(f, "client_tiers_id", None)
        tiers_key = f"id:{tiers_id}" if tiers_id else f"nom:{tiers_nom.strip().upper()}"
        raw_num = getattr(f, "facture_numero", None) or f"#{f.id}"

        if is_avoir:
            taux_defaut_dec_av = 0.0
            rs_av = 0.0
            rs_src_av = "Avoir (déduit du règlement)"
            if is_achat:
                tid_av = getattr(f, "fournisseur_tiers_id", None)
                t_obj_av = tiers_map.get(tid_av) if tid_av else None
                if t_obj_av is not None and getattr(t_obj_av, "rs_applicable", False):
                    taux_raw_av = float(getattr(t_obj_av, "rs_defaut_taux", 0.0) or 0.0)
                    code_av = getattr(t_obj_av, "rs_defaut_code", None)
                    taux_defaut_dec_av = (taux_raw_av / 100.0) if (taux_raw_av > 1.0 if code_av == 34 else taux_raw_av >= 0.5) else taux_raw_av
                    base_rs_av = flt(max(0.0, ttc_abs - timbre))
                    if taux_defaut_dec_av > 0.0 and base_rs_av > 0.0:
                        rs_av = -flt(base_rs_av * taux_defaut_dec_av)
                        rs_src_av = f"RS déduite sur avoir ({taux_defaut_dec_av * 100:.2f}% hors timbre)"
            net_du_abs = flt(max(0.0, ttc_abs - abs(rs_av)))
            deja_paye_abs = flt(abs(float(getattr(f, "montant_paye", 0.0) or 0.0)))
            reste_abs = flt(max(0.0, net_du_abs - deja_paye_abs))
            result.append({
                "id": f.id,
                "societe_id": getattr(f, "societe_id", None),
                "is_avoir": True,
                "has_rs_liee": False,
                "numero": f"[AVOIR] {raw_num}",
                "date": d_fac.strftime("%d/%m/%Y") if d_fac else "—",
                "tiers": tiers_nom,
                "tiers_key": tiers_key,
                "ttc": -ttc_abs,
                "timbre": timbre,
                "rs_tej": rs_av,
                "rs_source": rs_src_av,
                "taux_rs_defaut": taux_defaut_dec_av,
                "net_du": -net_du_abs,
                "deja_paye": -deja_paye_abs if deja_paye_abs > 0.0 else 0.0,
                "reste": -reste_abs if reste_abs > 0.0 else 0.0,
                "mode_existant": getattr(f, "mode_paiement", None) or "",
                "ref_existante": getattr(f, "reference_paiement", None) or "",
            })
            continue

        ttc = ttc_abs
        rs_val = rs_par_facture.get(f.id, 0.0) if is_achat else 0.0
        rs_src = rs_source_par_facture.get(f.id, "") if is_achat else ""
        taux_defaut_dec = 0.0

        rs_deja_emise = rs_deja_emise_map.get(f.id, 0.0) if is_achat else 0.0
        if is_achat:
            tid = getattr(f, "fournisseur_tiers_id", None)
            t_obj = tiers_map.get(tid) if tid else None
            if t_obj is not None and getattr(t_obj, "rs_applicable", False):
                taux_raw = float(getattr(t_obj, "rs_defaut_taux", 0.0) or 0.0)
                code_t = getattr(t_obj, "rs_defaut_code", None)
                taux_defaut_dec = (taux_raw / 100.0) if (taux_raw > 1.0 if code_t == 34 else taux_raw >= 0.5) else taux_raw
                if rs_val <= 0.0:
                    base_rs = flt(max(0.0, ttc - timbre))
                    tk_cur = tid or (getattr(f, "fournisseur", "") or "").strip().upper()
                    ttc_seuil = max(ttc, sum_ttc_by_tiers.get(tk_cur, ttc))
                    if taux_defaut_dec > 0.0 and base_rs > 0.0 and (ttc_seuil >= 1000.0 or taux_defaut_dec >= 0.05):
                        rs_tot_est = flt(base_rs * taux_defaut_dec)
                        if rs_deja_emise > 0.0005:
                            rs_val = flt(max(0.0, rs_tot_est - rs_deja_emise))
                            rs_src = (
                                f"RS résiduelle ({taux_defaut_dec * 100:.2f}% — "
                                f"déjà émise : {rs_deja_emise:.3f} D)"
                            )
                        else:
                            rs_val = rs_tot_est
                            rs_src = f"Estimée fiche fournisseur ({taux_defaut_dec * 100:.2f}% hors timbre)"

        net_du = flt(max(0.0, ttc - rs_val - rs_deja_emise))
        deja_paye = flt(float(getattr(f, "montant_paye", 0.0) or 0.0))
        reste = flt(max(0.0, net_du - deja_paye))
        result.append({
            "id": f.id,
            "societe_id": getattr(f, "societe_id", None),
            "is_avoir": False,
            "has_rs_liee": bool(getattr(f, "retenue_detail_id", None)) if is_achat else False,
            "numero": raw_num,
            "date": d_fac.strftime("%d/%m/%Y") if d_fac else "—",
            "tiers": tiers_nom,
            "tiers_key": tiers_key,
            "ttc": ttc,
            "timbre": timbre,
            "rs_tej": rs_val,
            "rs_source": rs_src,
            "taux_rs_defaut": taux_defaut_dec,
            "net_du": net_du,
            "deja_paye": deja_paye,
            "reste": reste,
            "mode_existant": getattr(f, "mode_paiement", None) or "",
            "ref_existante": getattr(f, "reference_paiement", None) or "",
        })
    return result


def repartir_montant_fifo(
    rows: list[dict],
    montant_global: float,
) -> dict[int, float]:
    """Répartit `montant_global` sur les factures dans l'ordre (FIFO), en imputant d'abord les avoirs
    sans jamais sur-imputer au-delà du total des factures positives."""
    restant = flt(max(0.0, float(montant_global or 0.0)))
    alloc: dict[int, float] = {}
    cap_avoirs = flt(sum(
        max(0.0, float(r.get("reste", 0.0)))
        for r in rows
        if not (r.get("is_avoir") or float(r.get("reste", 0.0)) < -0.0005)
    ))
    # 1. Imputer les avoirs (montant négatif) plafonnés au total des factures positives
    for row in rows:
        if row.get("is_avoir") or float(row.get("reste", 0.0)) < -0.0005:
            av_abs = flt(abs(float(row.get("reste", 0.0))))
            imp_abs = flt(min(av_abs, cap_avoirs))
            alloc[row["id"]] = -imp_abs if imp_abs > 0.0005 else 0.0
            cap_avoirs = flt(max(0.0, cap_avoirs - imp_abs))
            restant = flt(restant + imp_abs)
    # 2. Répartir sur les factures normales (positives) en FIFO
    for row in rows:
        fid = row["id"]
        if fid in alloc:
            continue
        du = flt(max(0.0, float(row.get("reste", 0.0))))
        if restant <= 0.0005 or du <= 0.0005:
            alloc[fid] = 0.0
            continue
        part = flt(min(du, restant))
        alloc[fid] = part
        restant = flt(max(0.0, restant - part))
    return alloc


def appliquer_reglement_groupe(
    session,
    sens: str,
    allocations: list[tuple[int, float]],
    mode_paiement: Optional[str],
    date_paiement: Optional[date],
    reference_paiement: Optional[str],
) -> tuple[int, float]:
    """Applique un règlement groupé (ou unitaire) en une transaction.

    Met à jour `montant_paye`, `mode_paiement`, `date_paiement` et
    `reference_paiement` sur chaque facture (ou avoir) sélectionnée.
    Retourne `(nb_factures_maj, total_regle_net)`.
    """
    from models import FactureAchat, FactureVente

    is_achat = (sens or "").strip().lower().startswith("achat")
    model = FactureAchat if is_achat else FactureVente
    ref_clean = (reference_paiement or "").strip()

    nb_maj = 0
    total_regle = 0.0
    for fid, montant in allocations:
        m_val = flt(float(montant or 0.0))
        if abs(m_val) <= 0.0005:
            continue
        f = session.query(model).filter_by(id=fid).first()
        if f is None:
            continue
        is_avoir = (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        ancien = flt(abs(float(getattr(f, "montant_paye", 0.0) or 0.0)))
        if is_avoir:
            # Les avoirs stockent montant_paye en valeur absolue (imputée) mais réduisent le total net réglé
            f.montant_paye = flt(ancien + abs(m_val))
            total_regle = flt(total_regle - abs(m_val))
        else:
            f.montant_paye = flt(ancien + m_val)
            total_regle = flt(total_regle + m_val)
        if mode_paiement:
            f.mode_paiement = mode_paiement
        if date_paiement is not None:
            f.date_paiement = date_paiement
        if ref_clean and hasattr(f, "reference_paiement"):
            old_ref = (getattr(f, "reference_paiement", None) or "").strip()
            if not old_ref or old_ref == ref_clean:
                f.reference_paiement = ref_clean[:100]
            elif ref_clean not in old_ref:
                combined = f"{old_ref} / {ref_clean}"
                f.reference_paiement = combined[:100]
        nb_maj += 1

    return nb_maj, total_regle


def verifier_etat_tej_mois(
    session,
    societe_id: Optional[int],
    annee: int,
    mois: int,
) -> tuple[bool, str, Optional[int]]:
    """Vérifie si l'état du fichier TEJ du mois `(annee, mois)` est encore valable (ouvert).

    Retourne `(est_valable, message_statut, declaration_id)`.
    - `est_valable = True` si aucune soumission TEJ n'a encore été déposée/confirmée
      pour cette déclaration (ou si aucune déclaration n'existe encore).
    - `est_valable = False` si un `TejSubmissionLog` du mois est déjà en statut
      `Déposé sur TEJ` ou `Confirmé`.
    """
    from models import DeclarationMensuelle, StatutDeclaration, TejSubmissionLog
    from utils_fiscal import active_declarations_for_year

    if not societe_id:
        return False, "Société introuvable", None

    act_map = active_declarations_for_year(session, societe_id, annee, max_mois=mois)
    act_id = next((did for did, m_v in act_map.items() if m_v == mois), None)
    decl = (
        session.query(DeclarationMensuelle).filter_by(id=act_id).first()
        if act_id is not None
        else session.query(DeclarationMensuelle).filter_by(societe_id=societe_id, annee=annee, mois=mois).first()
    )
    if decl is None:
        return True, f"Fichier TEJ {mois:02d}/{annee} valable (déclaration à créer)", None

    if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
        return False, f"Déclaration {mois:02d}/{annee} déjà {decl.statut.value} (verrouillée)", decl.id

    logs = (
        session.query(TejSubmissionLog)
        .filter_by(declaration_id=decl.id)
        .order_by(TejSubmissionLog.id.desc())
        .all()
    )
    for log in logs:
        st = (getattr(log, "statut", "") or "").strip()
        cn = (getattr(log, "confirmation_num", "") or "").strip()
        if st in ("Déposé sur TEJ", "Confirmé") or cn:
            ref_info = f" (N° {cn})" if cn else ""
            return (
                False,
                f"Fichier TEJ {mois:02d}/{annee} déjà déposé/confirmé{ref_info} — création RS globale désactivée",
                decl.id,
            )

    last_st = (getattr(logs[0], "statut", "") or "").strip() if logs else ""
    detail = f"statut : {last_st}" if last_st else "non encore déposé"
    return True, f"Fichier TEJ {mois:02d}/{annee} valable ({detail})", decl.id


def calculer_detail_tva_factures(
    session,
    facture_ids: list[int],
) -> list[dict]:
    """Agrège les montants HT / TVA / TTC (hors timbre) par taux de TVA (0%, 7%, 13%, 19%)
    pour une liste de `FactureAchat`."""
    from models import FactureAchat

    if not facture_ids:
        return []

    facs = session.query(FactureAchat).filter(FactureAchat.id.in_(facture_ids)).all()
    buckets: dict[int, dict[str, float]] = {
        0: {"ht": 0.0, "tva": 0.0},
        7: {"ht": 0.0, "tva": 0.0},
        13: {"ht": 0.0, "tva": 0.0},
        19: {"ht": 0.0, "tva": 0.0},
    }

    for fa in facs:
        is_avoir = (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        sign = -1.0 if is_avoir else 1.0
        b0 = abs(float(getattr(fa, "base_0", 0.0) or 0.0))
        b7 = abs(float(getattr(fa, "base_7", 0.0) or 0.0))
        t7 = abs(float(getattr(fa, "tva_7", 0.0) or 0.0))
        b13 = abs(float(getattr(fa, "base_13", 0.0) or 0.0))
        t13 = abs(float(getattr(fa, "tva_13", 0.0) or 0.0))
        b19 = abs(float(getattr(fa, "base_19", 0.0) or 0.0))
        t19 = abs(float(getattr(fa, "tva_19", 0.0) or 0.0))

        if (b0 + b7 + b13 + b19) > 0.001 or (t7 + t13 + t19) > 0.001:
            if b0 > 0.0005:
                buckets[0]["ht"] += sign * b0
            if b7 > 0.0005 or t7 > 0.0005:
                buckets[7]["ht"] += sign * b7
                buckets[7]["tva"] += sign * t7
            if b13 > 0.0005 or t13 > 0.0005:
                buckets[13]["ht"] += sign * b13
                buckets[13]["tva"] += sign * t13
            if b19 > 0.0005 or t19 > 0.0005:
                buckets[19]["ht"] += sign * b19
                buckets[19]["tva"] += sign * t19
        else:
            # Fallback si les colonnes par taux ne sont pas ventilées
            ht = abs(float(getattr(fa, "total_ht", 0.0) or 0.0))
            tva = abs(float(getattr(fa, "total_tva", 0.0) or 0.0))
            if ht > 0.0005:
                taux_est = round((tva / ht) * 100) if tva > 0.0005 else 0
                if taux_est in buckets:
                    buckets[taux_est]["ht"] += sign * ht
                    buckets[taux_est]["tva"] += sign * tva
                else:
                    buckets[19]["ht"] += sign * ht
                    buckets[19]["tva"] += sign * tva

    tranches: list[dict] = []
    for taux in (19, 13, 7, 0):
        ht = flt(max(0.0, buckets[taux]["ht"]))
        tva = flt(max(0.0, buckets[taux]["tva"]))
        ttc = flt(ht + tva)
        if ttc > 0.0005:
            tranches.append({"taux": float(taux), "ht": ht, "tva": tva, "ttc": ttc})
    return tranches


def creer_rs_globale_reglement_groupe(
    session,
    facture_ids: list[int],
    date_paiement: date,
    reference_paiement: Optional[str] = None,
    montant_rs_manuel: Optional[float] = None,
    forcer_sous_seuil: bool = False,
    taux_rs_manuel: Optional[float] = None,
    allocations_map: Optional[dict[int, float]] = None,
) -> Optional[dict]:
    """Crée une retenue à la source globale (un seul `RetenueDetail`) pour les
    `FactureAchat` réglées qui n'ont pas encore de RS liée, dans la déclaration
    du mois de `date_paiement`, uniquement si le fichier TEJ de ce mois est encore
    valable (non déposé/confirmé).

    Inclut le détail par taux de TVA dans le résumé retourné et dans `intitule_retenue`,
    et lie toutes les factures éligibles via `retenue_detail_id` pour que l'export TEJ
    émette une opération par taux de TVA.
    """
    from models import (
        DeclarationMensuelle,
        FactureAchat,
        RetenueDetail,
        RetenueSource,
        Tiers,
    )
    from constants import CODES_RETENUES

    if not facture_ids:
        return None

    facs = (
        session.query(FactureAchat)
        .filter(FactureAchat.id.in_(facture_ids))
        .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
        .all()
    )
    # Ne retenir que les factures sans retenue déjà faite (et hors avoirs)
    eligibles = [
        f for f in facs
        if not getattr(f, "retenue_detail_id", None)
        and not (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
    ]
    if not eligibles:
        return None

    societe_id = eligibles[0].societe_id
    est_valable, msg_tej, decl_id = verifier_etat_tej_mois(
        session, societe_id, date_paiement.year, date_paiement.month
    )
    if not est_valable:
        logger.info(f"creer_rs_globale_reglement_groupe ignorée : {msg_tej}")
        return None

    # Déterminer le fournisseur et son taux RS
    tiers_obj = None
    for f in eligibles:
        if getattr(f, "fournisseur_tiers_id", None):
            tiers_obj = session.query(Tiers).filter_by(id=f.fournisseur_tiers_id).first()
            if tiers_obj:
                break

    taux_dec = 0.0
    code_rs = 32
    has_explicit_code = False
    if tiers_obj is not None and getattr(tiers_obj, "rs_applicable", False):
        if getattr(tiers_obj, "rs_defaut_code", None):
            code_rs = int(getattr(tiers_obj, "rs_defaut_code"))
            has_explicit_code = True
        taux_raw = float(getattr(tiers_obj, "rs_defaut_taux", 0.0) or 0.0)
        taux_dec = (taux_raw / 100.0) if (taux_raw > 1.0 if code_rs == 34 else taux_raw >= 0.5) else taux_raw
    elif tiers_obj is not None and getattr(tiers_obj, "rs_defaut_code", None):
        code_rs = int(getattr(tiers_obj, "rs_defaut_code"))
        has_explicit_code = True

    has_manual_rs = montant_rs_manuel is not None and float(montant_rs_manuel) > 0.0005
    if taux_rs_manuel is not None and float(taux_rs_manuel) > 0.0:
        t_man = float(taux_rs_manuel)
        taux_dec = (t_man / 100.0) if (t_man > 1.0 if code_rs == 34 else t_man >= 0.5) else t_man
        has_explicit_code = False

    if taux_dec > 0.0 and not has_explicit_code:
        try:
            from export_tej import _infer_purchase_code_for_taux
            code_rs = _infer_purchase_code_for_taux(taux_dec, code_rs, allow_loyer=False)
        except Exception:
            pass

    # Inclure uniquement les avoirs non encore rattachés à une RS
    avoirs_eligibles = [
        f for f in facs
        if not getattr(f, "retenue_detail_id", None)
        and (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
    ]
    avoir_ids_sel = [f.id for f in avoirs_eligibles]
    tranches = calculer_detail_tva_factures(session, [f.id for f in eligibles] + avoir_ids_sel)
    if not tranches:
        return None

    # Base globale hors timbre = somme des tranches (HT + TVA, nette d'avoirs)
    base_globale = flt(sum(tr["ttc"] for tr in tranches))
    ttc_total = flt(max(0.0, sum(
        (-1.0 if (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir") else 1.0)
        * abs(float(f.total_ttc or 0.0))
        for f in facs
        if not getattr(f, "retenue_detail_id", None)
    )))

    # Prorata en cas de règlement partiel (si allocations_map fourni)
    ratio_partiel = 1.0
    if allocations_map is not None and ttc_total > 0.0005:
        total_paye_elig = flt(max(
            0.0,
            sum(max(0.0, float(allocations_map.get(f.id, 0.0) or 0.0)) for f in eligibles)
            - sum(abs(float(allocations_map.get(f.id, 0.0) or 0.0)) for f in avoirs_eligibles),
        ))
        expected_rs_full = (
            flt(base_globale * taux_dec)
            if taux_dec > 0.0
            else (flt(float(montant_rs_manuel)) if has_manual_rs else 0.0)
        )
        expected_net = flt(max(0.0, ttc_total - expected_rs_full))
        if expected_net > 0.0005 and 0.0005 < total_paye_elig < expected_net - 0.05:
            ratio_partiel = min(1.0, total_paye_elig / expected_net)
            for tr in tranches:
                tr["ht"] = flt(tr["ht"] * ratio_partiel)
                tr["tva"] = flt(tr["tva"] * ratio_partiel)
                tr["ttc"] = flt(tr["ht"] + tr["tva"])
            base_globale = flt(sum(tr["ttc"] for tr in tranches))
            ttc_total = flt(ttc_total * ratio_partiel)

    if has_manual_rs and base_globale > 0.0:
        if taux_dec <= 0.0:
            taux_dec = round(float(montant_rs_manuel) / base_globale, 6)

    if taux_dec <= 0.0 and not has_manual_rs:
        return None

    # Seuil légal 1000 D sur le paiement global (sauf taux >= 5% ou RS saisie manuellement)
    if not forcer_sous_seuil and not has_manual_rs and ttc_total < 1000.0 and taux_dec < 0.05:
        return None

    # Calcul de la RS par tranche TVA puis total global
    rs_globale = 0.0
    parts_lbl: list[str] = []
    if has_manual_rs:
        rs_globale = flt(float(montant_rs_manuel))
        for tr in tranches:
            ratio_tr = (tr["ttc"] / base_globale) if base_globale > 0 else 0.0
            tr["rs"] = flt(rs_globale * ratio_tr)
            parts_lbl.append(f"TVA {tr['taux']:.0f}%: {tr['ttc']:.3f}D")
    else:
        for tr in tranches:
            tr["rs"] = flt(tr["ttc"] * taux_dec)
            rs_globale = flt(rs_globale + tr["rs"])
            parts_lbl.append(f"TVA {tr['taux']:.0f}%: {tr['ttc']:.3f}D")

    if rs_globale <= 0.0005:
        return None

    # Récupérer ou créer la déclaration du mois en cours (mois de paiement)
    if decl_id is None:
        decl = DeclarationMensuelle(
            societe_id=societe_id,
            annee=date_paiement.year,
            mois=date_paiement.month,
        )
        session.add(decl)
        session.flush()
        decl_id = decl.id
    else:
        decl = session.query(DeclarationMensuelle).filter_by(id=decl_id).first()

    rs_row = (
        session.query(RetenueSource)
        .filter_by(declaration_id=decl_id, code=code_rs)
        .first()
    )
    if rs_row is None:
        rs_row = RetenueSource(
            declaration_id=decl_id,
            code=code_rs,
            intitule=CODES_RETENUES.get(code_rs, f"Retenue à la source (Code {code_rs})"),
            assiette=0.0,
            taux=taux_dec,
            montant=0.0,
        )
        session.add(rs_row)
        session.flush()

    nom_ben = (
        getattr(tiers_obj, "nom", None)
        or getattr(eligibles[0], "fournisseur", None)
        or "Fournisseur"
    )
    if_ben = getattr(tiers_obj, "identifiant_fiscal", None) if tiers_obj else None
    cin_ben = getattr(tiers_obj, "cin", None) if tiers_obj else None
    ref_clean = (reference_paiement or "").strip()
    nums = [getattr(f, "facture_numero", None) or f"#{f.id}" for f in eligibles]
    num_cert = (ref_clean or ", ".join(nums))[:50]
    dt_str = date_paiement.strftime("%d/%m/%Y")
    partiel_note = f" — Partiel {ratio_partiel * 100:.1f}%" if ratio_partiel < 0.9999 else ""
    intitule_det = (
        f"{CODES_RETENUES.get(code_rs, f'RS Code {code_rs}')} — "
        f"Groupée ({len(eligibles)} fact.{partiel_note} | {' ; '.join(parts_lbl)})"
    )[:500]

    det = RetenueDetail(
        retenue_id=rs_row.id,
        declaration_id=decl_id,
        tiers_id=getattr(tiers_obj, "id", None) if tiers_obj else getattr(eligibles[0], "fournisseur_tiers_id", None),
        facture_achat_id=eligibles[0].id,
        nom_beneficiaire=nom_ben,
        identifiant_fiscal_beneficiaire=if_ben,
        cin_beneficiaire=cin_ben,
        num_cert=num_cert,
        date_creation=dt_str,
        date_paiement=dt_str,
        code_retenue=code_rs,
        intitule_retenue=intitule_det,
        mois=date_paiement.month,
        base_retenue=base_globale,
        taux_retenue=taux_dec,
        montant_retenue=rs_globale,
        statut_tej="Actif",
    )
    session.add(det)
    session.flush()

    for f in eligibles + avoirs_eligibles:
        # Ne verrouiller retenue_detail_id sur la facture que si le règlement est complet
        # (afin de permettre la création de la RS complémentaire lors du paiement du solde)
        is_settled = ratio_partiel >= 0.9999
        if not is_settled:
            paid_cum = abs(float(getattr(f, "montant_paye", 0.0) or 0.0))
            ttc_f = abs(float(getattr(f, "total_ttc", 0.0) or 0.0))
            est_rs_f = flt(ttc_f * taux_dec) if taux_dec > 0.0 else 0.0
            is_settled = ttc_f > 0.0 and (paid_cum + est_rs_f >= ttc_f - 0.05)
        if is_settled:
            f.retenue_detail_id = det.id
            if hasattr(f, "is_rapproche_tej"):
                f.is_rapproche_tej = True
            if hasattr(f, "rapprochement_decl_id"):
                f.rapprochement_decl_id = decl_id

    all_dets = [
        d for d in session.query(RetenueDetail).filter_by(retenue_id=rs_row.id).all()
        if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"
    ]
    rs_row.assiette = flt(sum(float(d.base_retenue or 0.0) for d in all_dets))
    rs_row.montant = flt(sum(float(d.montant_retenue or 0.0) for d in all_dets))
    if decl is not None and hasattr(decl, "calculate_total"):
        decl.calculate_total()

    return {
        "retenue_detail_id": det.id,
        "declaration_id": decl_id,
        "code_rs": code_rs,
        "taux_rs": taux_dec,
        "base_globale": base_globale,
        "rs_globale": rs_globale,
        "nb_factures": len(eligibles),
        "tranches_tva": tranches,
        "ratio_partiel": ratio_partiel,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue Qt
# ─────────────────────────────────────────────────────────────────────────────

def _regl_btn_style(bg: str, fg: str = "#FFFFFF", border: str = "") -> str:
    bdr = f"border: 1px solid {border};" if border else "border: none;"
    hover_bg = QColor(bg).darker(115).name()
    pressed_bg = QColor(bg).darker(128).name()
    return (
        f"QPushButton {{ background-color: {bg}; color: {fg}; {bdr} "
        f"border-radius: 6px; padding: 6px 14px; font-weight: 600; min-height: 28px; outline: none; }} "
        f"QPushButton:hover {{ background-color: {hover_bg}; }} "
        f"QPushButton:pressed {{ background-color: {pressed_bg}; }} "
        f"QPushButton:disabled {{ background-color: #CBD5E1; color: #64748B; border: 1px solid #CBD5E1; }}"
    )


class ReglementGroupeDialogQt(BaseDialogQt):
    """Dialogue permettant de régler plusieurs factures d'un même tiers en une seule opération."""

    reglement_saved = Signal(int, float)  # (nb_factures, total_regle)

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        sens: str,
        facture_ids: list[int],
        tiers_nom: str = "",
    ):
        self._sens = "Achat" if (sens or "").strip().lower().startswith("achat") else "Vente"
        self._facture_ids = list(dict.fromkeys(facture_ids))
        self._tiers_nom = tiers_nom
        self._all_rows: list[dict] = []
        self._rows: list[dict] = []
        self._row_checks: list[QCheckBox] = []
        self._row_spins: list[QDoubleSpinBox] = []
        self._row_rs_spins: list[Optional[QDoubleSpinBox]] = []
        self._updating_ui = False

        titre = (
            f"Règlement groupé ({self._sens}s"
            + (f" — {tiers_nom}" if tiers_nom else "")
            + ")"
        )
        super().__init__(parent, db_manager, titre, modal=True)
        self.resize(1020, 640)
        self._build_ui()
        self._load_factures()

    def _build_ui(self) -> None:
        root = self._root_layout
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ── En-tête + sélecteur de tiers unique ──────────────────────────────
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(12)
        self._lbl_hdr = QLabel(
            f"<b>💳 Règlement groupé — {self._sens}s</b>"
            + (f" &nbsp;|&nbsp; Tiers : <b>{self._tiers_nom}</b>" if self._tiers_nom else "")
        )
        self._lbl_hdr.setStyleSheet(f"font-size: 11.5pt; color: {COLORS['text_primary']};")
        hdr_row.addWidget(self._lbl_hdr)
        hdr_row.addStretch()

        self._lbl_tiers_sel = QLabel("Fournisseur :" if self._sens == "Achat" else "Client :")
        self._lbl_tiers_sel.setStyleSheet(f"font-weight: 600; color: {COLORS['text_primary']};")
        self._tiers_combo = QComboBox()
        self._tiers_combo.setMinimumWidth(260)
        self._tiers_combo.wheelEvent = lambda e: e.ignore()
        self._tiers_combo.currentIndexChanged.connect(self._on_tiers_filter_changed)
        hdr_row.addWidget(self._lbl_tiers_sel)
        hdr_row.addWidget(self._tiers_combo)
        root.addLayout(hdr_row)

        # ── Paramètres communs du règlement ──────────────────────────────────
        grp = QGroupBox("Informations communes du paiement")
        form = QFormLayout(grp)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(12)

        self._mode_combo = QComboBox()
        self._mode_combo.wheelEvent = lambda e: e.ignore()
        for mp in MODES_PAIEMENT:
            self._mode_combo.addItem(mp, userData=mp)
        self._mode_combo.currentTextChanged.connect(lambda _t: self._update_print_payment_button())
        row1.addWidget(self._mode_combo, stretch=1)

        row1.addWidget(QLabel("Date :"))
        self._date_edit = QDateEdit()
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_edit.setDate(QDate.currentDate())
        apply_calendar_style(self._date_edit)
        self._date_edit.dateChanged.connect(self._refresh_rs_globale_panel)
        row1.addWidget(self._date_edit)

        row1.addWidget(QLabel("Réf. / N° chèque ou virement :"))
        self._ref_edit = QLineEdit()
        self._ref_edit.setPlaceholderText("Ex : CHQ-123456, VIR-2026-04...")
        self._ref_edit.setMaxLength(100)
        row1.addWidget(self._ref_edit, stretch=2)
        form.addRow("Mode de paiement :", row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self._spin_global = QDoubleSpinBox()
        self._spin_global.setDecimals(3)
        self._spin_global.setRange(0.0, 999_999_999.0)
        self._spin_global.setSuffix(" D")
        self._spin_global.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._spin_global.wheelEvent = lambda e: e.ignore()
        row2.addWidget(self._spin_global)

        self._btn_fifo = QPushButton("🔄 Répartir (FIFO)")
        self._btn_fifo.setStyleSheet(_regl_btn_style("#2563EB", "#FFFFFF"))
        self._btn_fifo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_fifo.setToolTip(
            "Ventile le montant global saisi sur les factures cochées par ordre chronologique"
        )
        self._btn_fifo.clicked.connect(self._on_repartir_fifo)
        row2.addWidget(self._btn_fifo)

        self._btn_solder = QPushButton("⚡ Tout solder")
        self._btn_solder.setStyleSheet(_regl_btn_style("#D97706", "#FFFFFF"))
        self._btn_solder.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_solder.setToolTip("Met « À régler » égal au reste dû pour toutes les factures cochées")
        self._btn_solder.clicked.connect(self._on_tout_solder)
        row2.addWidget(self._btn_solder)

        self._chk_include_prev = QCheckBox("⏮️ Inclure factures impayées des mois précédents")
        self._chk_include_prev.setStyleSheet("font-weight: 600; color: #0284C7;")
        self._chk_include_prev.setToolTip(
            "Charge aussi les factures et avoirs encore ouverts des mois précédents pour ce tiers "
            "(non cochés par défaut : cochez ceux à inclure dans ce règlement)."
        )
        self._chk_include_prev.toggled.connect(self._populate_rows_for_current_tiers)
        row2.addWidget(self._chk_include_prev)

        row2.addStretch()
        form.addRow("Montant global (D) :", row2)

        root.addWidget(grp)

        # ── Tableau des factures ─────────────────────────────────────────────
        is_achat = self._sens == "Achat"
        cols = (
            ["✓", "N° Facture", "Date", "Fournisseur", "TTC (D)", "RS (D)", "Déjà payé (D)", "Reste dû (D)", "À régler (D)", "Réf. existante"]
            if is_achat else
            ["✓", "N° Facture", "Date", "Client", "TTC (D)", "Déjà payé (D)", "Reste dû (D)", "À régler (D)", "Réf. existante"]
        )
        self._is_achat = is_achat
        self._table = QTableWidget(0, len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(38)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for c in range(4, len(cols)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self._table, stretch=1)

        # ── Encadré Retenue à la source globale (Achats uniquement) ──────────
        if is_achat:
            self._rs_box = QGroupBox("📋 Retenue à la source globale (mois de paiement — détail par taux TVA)")
            rs_vl = QVBoxLayout(self._rs_box)
            rs_vl.setContentsMargins(12, 8, 12, 8)
            rs_vl.setSpacing(4)

            rs_top = QHBoxLayout()
            self._chk_create_rs = QCheckBox(
                "Créer automatiquement une RS globale pour les factures réglées sans retenue déjà faite"
            )
            self._chk_create_rs.setChecked(True)
            rs_top.addWidget(self._chk_create_rs, stretch=1)

            self._lbl_tej_status = QLabel("")
            self._lbl_tej_status.setStyleSheet("font-weight: 600;")
            rs_top.addWidget(self._lbl_tej_status)
            rs_vl.addLayout(rs_top)

            rs_man_row = QHBoxLayout()
            rs_man_row.setSpacing(8)
            lbl_man = QLabel("Taux RS manuel (%) :")
            lbl_man.setStyleSheet(f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 9pt;")
            rs_man_row.addWidget(lbl_man)
            self._spin_rs_taux_manuel = QDoubleSpinBox()
            self._spin_rs_taux_manuel.setDecimals(2)
            self._spin_rs_taux_manuel.setRange(0.0, 100.0)
            self._spin_rs_taux_manuel.setValue(1.0)
            self._spin_rs_taux_manuel.setSuffix(" %")
            self._spin_rs_taux_manuel.setFixedWidth(90)
            self._spin_rs_taux_manuel.wheelEvent = lambda e: e.ignore()
            rs_man_row.addWidget(self._spin_rs_taux_manuel)
            self._btn_apply_rs_manual = QPushButton("⚡ Appliquer RS (même < 1 000 D)")
            self._btn_apply_rs_manual.setStyleSheet(_regl_btn_style("#D97706", "#FFFFFF"))
            self._btn_apply_rs_manual.setCursor(Qt.CursorShape.PointingHandCursor)
            self._btn_apply_rs_manual.setToolTip(
                "Calcule et applique la retenue à la source au taux ci-dessus sur toutes les factures cochées\n"
                "sans retenue liée (y compris celles inférieures à 1 000,000 DT). Vous pouvez aussi éditer la colonne RS directement."
            )
            self._btn_apply_rs_manual.clicked.connect(self._on_apply_manual_rs)
            rs_man_row.addWidget(self._btn_apply_rs_manual)
            rs_man_row.addStretch()
            rs_vl.addLayout(rs_man_row)

            self._lbl_rs_tva_detail = QLabel("")
            self._lbl_rs_tva_detail.setWordWrap(True)
            self._lbl_rs_tva_detail.setStyleSheet(
                f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 9pt;"
            )
            rs_vl.addWidget(self._lbl_rs_tva_detail)
            root.addWidget(self._rs_box)

        # ── Résumé & boutons ─────────────────────────────────────────────────
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self._lbl_summary = QLabel("0 facture(s) sélectionnée(s) | Total à régler : 0.000 D")
        self._lbl_summary.setStyleSheet(f"font-weight: 700; color: {COLORS['text_primary']};")
        foot.addWidget(self._lbl_summary, stretch=1)

        self._btn_print_pay = QPushButton("🖨️ Imprimer Chèque…")
        self._btn_print_pay.setStyleSheet(_regl_btn_style("#2563EB", "#FFFFFF"))
        self._btn_print_pay.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_print_pay.clicked.connect(self._open_print_payment)
        foot.addWidget(self._btn_print_pay)
        self._update_print_payment_button()

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(_regl_btn_style("#64748B", "#FFFFFF"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)

        self._btn_save = QPushButton("💾 Enregistrer le règlement groupé")
        self._btn_save.setStyleSheet(_regl_btn_style("#059669", "#FFFFFF"))
        self._btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_save.clicked.connect(self._on_save)
        foot.addWidget(self._btn_save)
        root.addLayout(foot)

    @staticmethod
    def _fmt(v: float) -> str:
        return f"{v:,.3f}".replace(",", "\u202f")

    def _load_factures(self) -> None:
        with self._get_session() as session:
            self._all_rows = calculer_reste_a_payer_factures(
                session, self._sens, self._facture_ids
            )

        # Construire la liste des tiers uniques (un règlement groupé = 1 seul tiers à la fois)
        tiers_seen: dict[str, str] = {}
        for r in self._all_rows:
            k = r["tiers_key"]
            if k not in tiers_seen:
                tiers_seen[k] = r["tiers"]

        self._tiers_combo.blockSignals(True)
        self._tiers_combo.clear()
        for k, nom in sorted(tiers_seen.items(), key=lambda kv: kv[1].lower()):
            cnt = sum(1 for r in self._all_rows if r["tiers_key"] == k)
            self._tiers_combo.addItem(f"{nom} ({cnt} fact.)", userData=k)
        self._tiers_combo.blockSignals(False)

        multi_tiers = len(tiers_seen) > 1
        self._lbl_tiers_sel.setVisible(multi_tiers)
        self._tiers_combo.setVisible(multi_tiers)
        if len(tiers_seen) == 1:
            sole_nom = next(iter(tiers_seen.values()))
            self._tiers_nom = sole_nom
            self._lbl_hdr.setText(
                f"<b>💳 Règlement groupé — {self._sens}s</b> &nbsp;|&nbsp; Tiers : <b>{sole_nom}</b>"
            )

        self._populate_rows_for_current_tiers()

    def _on_tiers_filter_changed(self) -> None:
        self._populate_rows_for_current_tiers()

    def _load_prev_months_open_rows(self, base_rows: list[dict]) -> list[dict]:
        """Charge les factures/avoirs encore impayés des autres mois pour le même dossier et le même tiers."""
        if not base_rows:
            return []
        from models import FactureAchat, FactureVente
        soc_id = base_rows[0].get("societe_id")
        tiers_key = str(base_rows[0].get("tiers_key") or "")
        tiers_nom = str(base_rows[0].get("tiers") or "").strip()
        existing_ids = {int(r["id"]) for r in base_rows}

        model = FactureAchat if self._is_achat else FactureVente
        tid_col = FactureAchat.fournisseur_tiers_id if self._is_achat else FactureVente.client_tiers_id
        nom_col = FactureAchat.fournisseur if self._is_achat else FactureVente.client

        tiers_id: Optional[int] = None
        if tiers_key.startswith("id:"):
            try:
                tiers_id = int(tiers_key[3:])
            except ValueError:
                tiers_id = None

        try:
            with self._get_session() as session:
                q = session.query(model.id)
                if soc_id is not None:
                    q = q.filter(model.societe_id == soc_id)
                if tiers_id is not None and tiers_nom:
                    q = q.filter((tid_col == tiers_id) | nom_col.ilike(tiers_nom))
                elif tiers_id is not None:
                    q = q.filter(tid_col == tiers_id)
                elif tiers_nom:
                    q = q.filter(nom_col.ilike(tiers_nom))
                else:
                    return []
                cand_ids = [int(fid) for (fid,) in q.all() if int(fid) not in existing_ids]
                if not cand_ids:
                    return []
                extra_rows = calculer_reste_a_payer_factures(session, self._sens, cand_ids)
                out = []
                for r in extra_rows:
                    if abs(float(r.get("reste", 0.0) or 0.0)) > 0.005:
                        r_copy = dict(r)
                        r_copy["from_prev_months"] = True
                        out.append(r_copy)
                return out
        except Exception as e:
            logger.debug(f"_load_prev_months_open_rows: {e}")
            return []

    def _populate_rows_for_current_tiers(self) -> None:
        sel_key = self._tiers_combo.currentData()
        if sel_key:
            base_rows = [dict(r) for r in self._all_rows if r["tiers_key"] == sel_key]
        else:
            base_rows = [dict(r) for r in self._all_rows]

        if hasattr(self, "_chk_include_prev") and self._chk_include_prev.isChecked():
            prev_rows = self._load_prev_months_open_rows(base_rows)
            self._rows = base_rows + prev_rows
        else:
            self._rows = base_rows

        self._table.setRowCount(0)
        self._row_checks.clear()
        self._row_spins.clear()
        self._row_rs_spins.clear()

        # Pré-remplir le taux RS manuel avec le taux par défaut du fournisseur si disponible
        self._manual_rs_rate_applied = False
        if self._is_achat and hasattr(self, "_spin_rs_taux_manuel"):
            for r in self._rows:
                td = float(r.get("taux_rs_defaut", 0.0) or 0.0)
                if td > 0.0:
                    self._spin_rs_taux_manuel.setValue(round(td * 100.0, 2))
                    break

        self._updating_ui = True
        try:
            for idx, r in enumerate(self._rows):
                self._table.insertRow(idx)
                is_av = bool(r.get("is_avoir", False))

                chk_w = QWidget()
                chk_l = QHBoxLayout(chk_w)
                chk_l.setContentsMargins(0, 0, 0, 0)
                chk_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chk = QCheckBox()
                is_prev_row = bool(r.get("from_prev_months", False))
                init_checked = (not is_prev_row) and (abs(r["reste"]) > 0.005)
                chk.setChecked(init_checked)
                chk.toggled.connect(lambda checked, i=idx: self._on_row_toggled(i, checked))
                chk_l.addWidget(chk)
                self._table.setCellWidget(idx, 0, chk_w)
                self._row_checks.append(chk)

                col = 1
                it_num = QTableWidgetItem(r["numero"])
                if is_av:
                    it_num.setForeground(QColor("#B91C1C"))
                    f_av = QFont()
                    f_av.setBold(True)
                    it_num.setFont(f_av)
                self._table.setItem(idx, col, it_num); col += 1
                self._table.setItem(idx, col, QTableWidgetItem(r["date"])); col += 1
                self._table.setItem(idx, col, QTableWidgetItem(r["tiers"])); col += 1

                it_ttc = QTableWidgetItem(self._fmt(r["ttc"]))
                it_ttc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_av:
                    it_ttc.setForeground(QColor("#B91C1C"))
                self._table.setItem(idx, col, it_ttc); col += 1

                if self._is_achat:
                    if not r.get("has_rs_liee"):
                        sp_rs = QDoubleSpinBox()
                        sp_rs.setDecimals(3)
                        max_rs = max(0.0, flt(abs(r["ttc"]) - float(r.get("timbre", 0.0) or 0.0)))
                        if is_av:
                            sp_rs.setRange(-max(999_999_999.0, max_rs), 0.0)
                        else:
                            sp_rs.setRange(0.0, max(999_999_999.0, max_rs))
                        sp_rs.setValue(float(r.get("rs_tej", 0.0) or 0.0))
                        sp_rs.setAlignment(Qt.AlignmentFlag.AlignRight)
                        sp_rs.setMinimumWidth(95)
                        sp_rs.setStyleSheet(
                            "QDoubleSpinBox { padding: 2px 4px; min-height: 24px; color: #B91C1C; }"
                            if is_av
                            else "QDoubleSpinBox { padding: 2px 4px; min-height: 24px; }"
                        )
                        sp_rs.setToolTip(
                            (r.get("rs_source") or (
                                "RS déduite sur avoir (modifiable manuellement)"
                                if is_av
                                else "RS modifiable manuellement (y compris pour factures < 1 000 DT)"
                            ))
                        )
                        sp_rs.wheelEvent = lambda e: e.ignore()
                        sp_rs.valueChanged.connect(lambda _v, i=idx: self._on_rs_spin_changed(i))
                        self._table.setCellWidget(idx, col, sp_rs)
                        self._row_rs_spins.append(sp_rs)
                    else:
                        it_rs = QTableWidgetItem(self._fmt(r["rs_tej"]) if abs(r["rs_tej"]) > 0.001 else "—")
                        it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        if r.get("rs_source"):
                            it_rs.setToolTip(r["rs_source"])
                            it_rs.setForeground(QColor("#B45309"))
                        self._table.setItem(idx, col, it_rs)
                        self._row_rs_spins.append(None)
                    col += 1

                it_paye = QTableWidgetItem(self._fmt(r["deja_paye"]))
                it_paye.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(idx, col, it_paye); col += 1

                it_reste = QTableWidgetItem(self._fmt(r["reste"]))
                it_reste.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                f_bold = QFont()
                f_bold.setBold(True)
                it_reste.setFont(f_bold)
                if is_av:
                    it_reste.setForeground(QColor("#B91C1C"))
                elif r["reste"] <= 0.005:
                    it_reste.setForeground(QColor("#059669"))
                self._table.setItem(idx, col, it_reste); col += 1

                spin = QDoubleSpinBox()
                spin.setDecimals(3)
                if is_av:
                    spin.setRange(-max(999_999_999.0, abs(r["ttc"])), 0.0)
                    spin.setValue(r["reste"] if init_checked else 0.0)
                else:
                    spin.setRange(0.0, max(999_999_999.0, r["ttc"]))
                    spin.setValue(r["reste"] if init_checked else 0.0)
                spin.setAlignment(Qt.AlignmentFlag.AlignRight)
                spin.setMinimumWidth(120)
                spin.setStyleSheet("QDoubleSpinBox { padding: 2px 6px; min-height: 24px; }")
                spin.wheelEvent = lambda e: e.ignore()
                spin.valueChanged.connect(lambda _v, i=idx: self._on_spin_changed(i))
                self._table.setCellWidget(idx, col, spin)
                self._row_spins.append(spin)
                col += 1

                self._table.setItem(idx, col, QTableWidgetItem(r["ref_existante"] or "—"))

            tot_initial = flt(max(0.0, sum(sp.value() for sp in self._row_spins)))
            self._spin_global.setValue(tot_initial)
        finally:
            self._updating_ui = False

        self._update_summary()

    def _on_rs_spin_changed(self, idx: int) -> None:
        if self._updating_ui or idx >= len(self._rows):
            return
        sp_rs = self._row_rs_spins[idx] if idx < len(self._row_rs_spins) else None
        if sp_rs is None:
            return
        r = self._rows[idx]
        new_rs = flt(sp_rs.value())
        r["rs_tej"] = new_rs
        r["_rs_edited_manually"] = True
        if r.get("is_avoir"):
            r["rs_source"] = "RS sur avoir saisie manuellement" if abs(new_rs) > 0.0005 else "Avoir (déduit du règlement)"
            net_abs = flt(max(0.0, abs(r["ttc"]) - abs(new_rs)))
            r["net_du"] = -net_abs
            r["reste"] = -flt(max(0.0, net_abs - abs(r["deja_paye"])))
        else:
            r["rs_source"] = "RS saisie manuellement" if new_rs > 0.0005 else ""
            r["net_du"] = flt(max(0.0, r["ttc"] - new_rs))
            r["reste"] = flt(max(0.0, r["net_du"] - r["deja_paye"]))
        self._updating_ui = True
        try:
            col_reste = 7 if self._is_achat else 6
            it_reste = self._table.item(idx, col_reste)
            if it_reste is not None:
                it_reste.setText(self._fmt(r["reste"]))
            if self._row_checks[idx].isChecked():
                self._row_spins[idx].setValue(r["reste"])
            self._spin_global.setValue(flt(max(0.0, sum(sp.value() for sp in self._row_spins))))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_apply_manual_rs(self) -> None:
        """Applique le taux RS manuel sur toutes les factures et avoirs cochés sans RS liée (y compris < 1 000 DT)."""
        if not self._is_achat or not hasattr(self, "_spin_rs_taux_manuel"):
            return
        taux_dec = self._spin_rs_taux_manuel.value() / 100.0
        if taux_dec <= 0.0:
            self.show_warning("Saisissez un taux RS supérieur à 0 %.")
            return
        self._manual_rs_rate_applied = True
        self._updating_ui = True
        try:
            col_reste = 7
            for idx, r in enumerate(self._rows):
                if r.get("has_rs_liee"):
                    continue
                if not self._row_checks[idx].isChecked():
                    continue
                base_rs = flt(max(0.0, abs(r["ttc"]) - float(r.get("timbre", 0.0) or 0.0)))
                r["_rs_edited_manually"] = False
                if r.get("is_avoir"):
                    rs_val = -flt(base_rs * taux_dec)
                    r["rs_tej"] = rs_val
                    r["rs_source"] = f"RS déduite sur avoir ({taux_dec * 100:.2f}%)"
                    net_abs = flt(max(0.0, abs(r["ttc"]) - abs(rs_val)))
                    r["net_du"] = -net_abs
                    r["reste"] = -flt(max(0.0, net_abs - abs(r["deja_paye"])))
                else:
                    rs_val = flt(base_rs * taux_dec)
                    r["rs_tej"] = rs_val
                    r["rs_source"] = f"RS manuelle ({taux_dec * 100:.2f}%)"
                    r["net_du"] = flt(max(0.0, r["ttc"] - rs_val))
                    r["reste"] = flt(max(0.0, r["net_du"] - r["deja_paye"]))
                sp_rs = self._row_rs_spins[idx] if idx < len(self._row_rs_spins) else None
                if sp_rs is not None:
                    sp_rs.setValue(rs_val)
                it_reste = self._table.item(idx, col_reste)
                if it_reste is not None:
                    it_reste.setText(self._fmt(r["reste"]))
                self._row_spins[idx].setValue(r["reste"])
            self._spin_global.setValue(flt(max(0.0, sum(sp.value() for sp in self._row_spins))))
        finally:
            self._updating_ui = False
        if hasattr(self, "_chk_create_rs"):
            self._chk_create_rs.setChecked(True)
        self._update_summary()

    def _on_row_toggled(self, idx: int, checked: bool) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            self._row_spins[idx].setValue(self._rows[idx]["reste"] if checked else 0.0)
            self._spin_global.setValue(flt(max(0.0, sum(sp.value() for sp in self._row_spins))))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_spin_changed(self, idx: int) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            val = self._row_spins[idx].value()
            self._row_checks[idx].setChecked(abs(val) > 0.0005)
            self._spin_global.setValue(flt(max(0.0, sum(sp.value() for sp in self._row_spins))))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_repartir_fifo(self) -> None:
        checked_rows = [
            self._rows[i]
            for i, chk in enumerate(self._row_checks)
            if chk.isChecked()
        ]
        if not checked_rows:
            self.show_warning("Cochez au moins une facture à régler.")
            return
        alloc = repartir_montant_fifo(checked_rows, self._spin_global.value())
        self._updating_ui = True
        try:
            for i, r in enumerate(self._rows):
                if self._row_checks[i].isChecked():
                    self._row_spins[i].setValue(alloc.get(r["id"], 0.0))
                else:
                    self._row_spins[i].setValue(0.0)
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_tout_solder(self) -> None:
        self._updating_ui = True
        try:
            for i, r in enumerate(self._rows):
                if self._row_checks[i].isChecked():
                    self._row_spins[i].setValue(r["reste"])
                else:
                    self._row_spins[i].setValue(0.0)
            self._spin_global.setValue(flt(max(0.0, sum(sp.value() for sp in self._row_spins))))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _update_summary(self) -> None:
        nb = sum(1 for sp in self._row_spins if abs(sp.value()) > 0.0005)
        nb_av = sum(
            1 for i, sp in enumerate(self._row_spins)
            if abs(sp.value()) > 0.0005 and self._rows[i].get("is_avoir")
        )
        tot_regl = flt(sum(sp.value() for sp in self._row_spins))
        tot_reste_avant = flt(
            sum(self._rows[i]["reste"] for i, chk in enumerate(self._row_checks) if chk.isChecked())
        )
        tot_reste_apres = flt(max(0.0, tot_reste_avant - tot_regl))
        av_txt = f" (dont {nb_av} avoir(s))" if nb_av else ""
        self._lbl_summary.setText(
            f"{nb} pièce(s) sélectionnée(s){av_txt}  |  Total net versé : {self._fmt(tot_regl)} D  "
            f"|  Reste après règlement : {self._fmt(tot_reste_apres)} D"
        )
        self._btn_save.setEnabled(nb > 0)
        self._refresh_rs_globale_panel()

    def _effective_row_rs(self, idx: int) -> float:
        """Retourne la RS de la ligne `idx`, proratisée si le paiement est partiel
        et que l'utilisateur n'a pas saisi manuellement une RS spécifique."""
        r = self._rows[idx]
        rs_val = float(r.get("rs_tej", 0.0) or 0.0)
        if abs(rs_val) <= 0.0005 or r.get("_rs_edited_manually"):
            return rs_val
        paid = abs(float(self._row_spins[idx].value() or 0.0))
        reste = abs(float(r.get("reste", 0.0) or 0.0))
        if reste > 0.005 and 0.0005 < paid < reste - 0.05:
            return flt(rs_val * min(1.0, paid / reste))
        return rs_val

    def _refresh_rs_globale_panel(self) -> None:
        """Met à jour l'état du fichier TEJ du mois en cours et le détail par taux TVA."""
        if not getattr(self, "_is_achat", False) or not hasattr(self, "_chk_create_rs"):
            return

        selected_no_rs = [
            self._rows[i]
            for i, sp in enumerate(self._row_spins)
            if sp.value() > 0.0005 and not self._rows[i].get("has_rs_liee") and not self._rows[i].get("is_avoir")
        ]
        selected_avoirs = [
            self._rows[i]
            for i, sp in enumerate(self._row_spins)
            if sp.value() < -0.0005 and self._rows[i].get("is_avoir")
        ]
        if not selected_no_rs:
            self._chk_create_rs.setEnabled(False)
            self._chk_create_rs.setChecked(False)
            self._lbl_tej_status.setText("ℹ️ Aucune facture sans RS sélectionnée")
            self._lbl_tej_status.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
            self._lbl_rs_tva_detail.setText("Toutes les factures sélectionnées ont déjà une RS liée (ou aucun montant à régler).")
            return

        qd = self._date_edit.date()
        soc_id = selected_no_rs[0].get("societe_id")
        try:
            with self._get_session() as session:
                est_valable, msg_tej, _decl_id = verifier_etat_tej_mois(
                    session, soc_id, qd.year(), qd.month()
                )
                tranches = calculer_detail_tva_factures(
                    session, [r["id"] for r in selected_no_rs] + [r["id"] for r in selected_avoirs]
                )
        except Exception as e:
            logger.debug(f"_refresh_rs_globale_panel: {e}")
            return

        rs_tot_net = flt(max(
            0.0,
            sum(
                self._effective_row_rs(i)
                for i, sp in enumerate(self._row_spins)
                if abs(sp.value()) > 0.0005 and not self._rows[i].get("has_rs_liee")
            ),
        ))
        is_any_partial = any(
            abs(self._rows[i].get("reste", 0.0)) > 0.005
            and 0.0005 < abs(sp.value()) < abs(self._rows[i].get("reste", 0.0)) - 0.05
            for i, sp in enumerate(self._row_spins)
            if abs(sp.value()) > 0.0005 and not self._rows[i].get("has_rs_liee")
        )
        if not est_valable:
            self._chk_create_rs.setEnabled(False)
            self._chk_create_rs.setChecked(False)
            self._lbl_tej_status.setText(f"🔒 {msg_tej}")
            self._lbl_tej_status.setStyleSheet("color: #DC2626; font-weight: 600;")
        else:
            has_rs_amt = rs_tot_net > 0.0005
            self._chk_create_rs.setEnabled(has_rs_amt)
            if not has_rs_amt:
                self._chk_create_rs.setChecked(False)
            self._lbl_tej_status.setText(f"✅ {msg_tej}")
            self._lbl_tej_status.setStyleSheet("color: #059669; font-weight: 600;")

        if tranches:
            parts = [
                f"TVA {tr['taux']:.0f}% : HT {self._fmt(tr['ht'])} + TVA {self._fmt(tr['tva'])} = {self._fmt(tr['ttc'])} D"
                for tr in tranches
            ]
            av_note = f" (net de {len(selected_avoirs)} avoir(s))" if selected_avoirs else ""
            self._lbl_rs_tva_detail.setText(
                f"Détail par taux TVA ({len(selected_no_rs)} fact. sans RS{av_note}) : "
                + "  |  ".join(parts)
                + (
                    f"  →  RS nette à créer : {self._fmt(rs_tot_net)} D"
                    + (" (prorata partiel)" if is_any_partial else "")
                    if rs_tot_net > 0.0005
                    else "  (RS à 0 D — saisissez la RS dans la colonne ou cliquez « Appliquer RS »)"
                )
            )
        else:
            self._lbl_rs_tva_detail.setText("")

    def _on_save(self) -> None:
        allocations = [
            (self._rows[i]["id"], flt(sp.value()))
            for i, sp in enumerate(self._row_spins)
            if abs(sp.value()) > 0.0005
        ]
        if not allocations:
            self.show_warning("Aucune facture ou avoir sélectionné.")
            return

        mode = self._mode_combo.currentData()
        qd = self._date_edit.date()
        dt_pay = date(qd.year(), qd.month(), qd.day())
        ref = self._ref_edit.text().strip()

        rs_manuel_total = flt(max(0.0, sum(
            self._effective_row_rs(i)
            for i, sp in enumerate(self._row_spins)
            if abs(sp.value()) > 0.0005 and not self._rows[i].get("has_rs_liee")
        ))) if self._is_achat else 0.0
        taux_man = (
            self._spin_rs_taux_manuel.value()
            if (self._is_achat and hasattr(self, "_spin_rs_taux_manuel") and getattr(self, "_manual_rs_rate_applied", False))
            else None
        )

        rs_created = None
        try:
            with self._get_session() as session:
                nb_maj, total_regle = appliquer_reglement_groupe(
                    session,
                    self._sens,
                    allocations,
                    mode_paiement=mode,
                    date_paiement=dt_pay,
                    reference_paiement=ref,
                )
                if (
                    self._is_achat
                    and hasattr(self, "_chk_create_rs")
                    and self._chk_create_rs.isEnabled()
                    and self._chk_create_rs.isChecked()
                ):
                    paid_ids = [fid for fid, _m in allocations]
                    rs_created = creer_rs_globale_reglement_groupe(
                        session,
                        paid_ids,
                        date_paiement=dt_pay,
                        reference_paiement=ref,
                        montant_rs_manuel=rs_manuel_total if rs_manuel_total > 0.0005 else None,
                        forcer_sous_seuil=rs_manuel_total > 0.0005,
                        taux_rs_manuel=taux_man,
                        allocations_map={fid: amt for fid, amt in allocations},
                    )

            self.reglement_saved.emit(nb_maj, total_regle)
            msg = (
                f"Règlement groupé enregistré sur {nb_maj} facture(s) "
                f"pour un total de {self._fmt(total_regle)} D"
                + (f" (Réf. : {ref})." if ref else ".")
            )
            if rs_created:
                tr_txt = " | ".join(
                    f"TVA {t['taux']:.0f}%: {self._fmt(t['ttc'])} D (RS {self._fmt(t['rs'])} D)"
                    for t in rs_created["tranches_tva"]
                )
                msg += (
                    f"\n\n📋 Retenue à la source globale créée ({dt_pay.month:02d}/{dt_pay.year}, "
                    f"Code {rs_created['code_rs']}) :\n"
                    f"• {rs_created['nb_factures']} facture(s) | Base : {self._fmt(rs_created['base_globale'])} D "
                    f"| RS : {self._fmt(rs_created['rs_globale'])} D\n"
                    f"• Détail TVA : {tr_txt}"
                )
            self.show_info(msg)
            self.accept()
        except Exception as e:
            logger.error(f"ReglementGroupeDialogQt._on_save: {e}", exc_info=True)
            self.show_error(f"Erreur lors de l'enregistrement du règlement groupé :\n{e}")

    def _update_print_payment_button(self) -> None:
        """Adapte/filtre le bouton d'impression selon le mode de paiement sélectionné."""
        if not hasattr(self, "_btn_print_pay"):
            return
        from modules.cheque_printer.ui.cheque_printer_dialog import print_button_label_for_mode
        mode_txt = self._mode_combo.currentText() if hasattr(self, "_mode_combo") else ""
        enabled, label = print_button_label_for_mode(mode_txt)
        self._btn_print_pay.setText(label)
        self._btn_print_pay.setEnabled(enabled)

    def _open_print_payment(self) -> None:
        """Ouvre le module d'impression filtré selon le mode de paiement et pré-rempli depuis le règlement groupé."""
        from compat_bridge import QtSignalBridge, require_feature
        if not require_feature("impression_paiement", self):
            return
        from permissions_manager import can_write_feature
        from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog, map_mode_to_print_type
        from models import Societe, Tiers

        mode_txt = self._mode_combo.currentText() if hasattr(self, "_mode_combo") else ""
        ptype = map_mode_to_print_type(mode_txt)
        if not ptype:
            self.show_warning("L'impression de paiement est disponible pour Chèque, Traite ou Virement.")
            return

        sel_rows = [
            (self._rows[i], flt(sp.value()))
            for i, sp in enumerate(self._row_spins)
            if abs(sp.value()) > 0.0005
        ]
        total_amt = flt(max(0.0, sum(m for _r, m in sel_rows))) if sel_rows else flt(self._spin_global.value())
        nums = [str(r.get("numero") or "").strip() for r, _m in sel_rows if r.get("numero")]
        motif = ("Règlement factures " + ", ".join(nums[:6]) + ("…" if len(nums) > 6 else "")) if nums else "Règlement groupé"

        # Déterminer société & tiers éventuel (userData est une clé "id:<N>" ou "nom:<str>")
        soc = None
        tiers_id = None
        sel_tiers_name = ""
        sel_key = self._tiers_combo.currentData() if hasattr(self, "_tiers_combo") else None
        if isinstance(sel_key, str) and sel_key.startswith("id:"):
            try:
                tiers_id = int(sel_key[3:])
            except ValueError:
                tiers_id = None
        elif isinstance(sel_key, str) and sel_key.startswith("nom:"):
            sel_tiers_name = sel_key[4:].strip()
        elif isinstance(sel_key, str) and sel_key.strip():
            sel_tiers_name = sel_key.strip()

        if not sel_tiers_name and sel_rows:
            names = {str(r.get("tiers") or "").strip() for r, _m in sel_rows if r.get("tiers")}
            if len(names) == 1:
                sel_tiers_name = next(iter(names))
        soc_id = next((r.get("societe_id") for r, _m in sel_rows if r.get("societe_id")), None)
        if soc_id is None and self._rows:
            soc_id = self._rows[0].get("societe_id")

        try:
            with self._get_session() as s:
                if soc_id:
                    soc = s.query(Societe).filter_by(id=soc_id).first()
                    if soc is not None:
                        s.expunge(soc)
                if tiers_id is not None:
                    t_obj = s.query(Tiers).filter_by(id=tiers_id).first()
                    if t_obj is not None and not sel_tiers_name:
                        sel_tiers_name = (t_obj.nom or "").strip()
                elif sel_tiers_name:
                    t_obj = s.query(Tiers).filter(Tiers.nom == sel_tiers_name).first()
                    if t_obj is not None:
                        tiers_id = t_obj.id
        except Exception:
            pass

        prefill = {
            "type": ptype,
            "deja_affecte": True,
            "tiers_id": tiers_id,
            "tiers_nom": str(sel_tiers_name or "").strip(),
            "montant": total_amt,
            "numero": self._ref_edit.text().strip(),
            "motif": motif,
            "date_emission": self._date_edit.date().toString("yyyy-MM-dd"),
        }
        can_w = can_write_feature(QtSignalBridge.current_user, "impression_paiement")
        dlg = ChequePrinterDialog(
            self, self.db_manager, societe=soc,
            initial_tab=ptype, prefill=prefill, read_only=not can_w,
            payment_type_filter=ptype,
        )
        dlg.exec()
