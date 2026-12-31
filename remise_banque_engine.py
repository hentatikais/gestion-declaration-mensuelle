#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
remise_banque_engine.py — Moteur pur Python (sans Qt) des Bordereaux de Remise en Banque (Tunisie / SCE).

Workflow complet :
  1. Sélection des Chèques / Traites clients en portefeuille (`ReglementCommercial` ou saisie libre)
  2. Création du Bordereau numéroté (`RB-AAAA-NNNNN`) :
     - `ENCAISSEMENT_CHEQUES`  (D 531200 / C 531100)
     - `ENCAISSEMENT_TRAITES`  (D 531300 / C 413000)
     - `ESCOMPTE_TRAITES`      (D 531400 / C 413000)
  3. Dépôt en banque (`BROUILLON` -> `DEPOSEE`) + OD comptable SCE
  4. Confirmation d'encaissement / Avis de crédit (`DEPOSEE` -> `ENCAISSEE`) avec frais bancaires (627000),
     agios d'escompte (651000) et TVA déductible sur frais (436660) -> D 532000 Banque (Net)
  5. Gestion des impayés individuels (`IMPAYE`) avec frais de rejet et OD de contre-passation (416000 / 627000)
"""

import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

TYPE_ENCAISSEMENT_CHEQUES = "ENCAISSEMENT_CHEQUES"
TYPE_ENCAISSEMENT_TRAITES = "ENCAISSEMENT_TRAITES"
TYPE_ESCOMPTE_TRAITES = "ESCOMPTE_TRAITES"

_COMPTE_TRANSIT_PAR_TYPE: dict[str, tuple[str, str, str, str]] = {
    # type_remise -> (compte_transit_debit, lib_transit, compte_portefeuille_credit, lib_portefeuille)
    TYPE_ENCAISSEMENT_CHEQUES: ("531200", "Chèques à encaisser", "531100", "Chèques en portefeuille"),
    TYPE_ENCAISSEMENT_TRAITES: ("531300", "Effets à l'encaissement", "413000", "Clients - Effets à recevoir"),
    TYPE_ESCOMPTE_TRAITES: ("531400", "Effets à l'escompte", "413000", "Clients - Effets à recevoir"),
}


def _d(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _next_remise_numero(session: Any, societe_id: int, exercice: int, mois: Optional[int] = None) -> str:
    from models import RemiseBanque
    from numerotation_engine import construire_prefixe_complet, generer_prochain_numero, resoudre_souche_numerotation

    cfg = resoudre_souche_numerotation(session, societe_id, "REMISE_BANQUE")
    pref_full = construire_prefixe_complet(cfg, exercice, mois=mois, is_brouillon=False)
    rows = (
        session.query(RemiseBanque.numero)
        .filter(RemiseBanque.societe_id == societe_id, RemiseBanque.numero.like(f"{pref_full}%"))
        .all()
    )
    return generer_prochain_numero(
        session, societe_id, "REMISE_BANQUE", [str(r[0]) for r in rows], exercice, mois=mois,
    )


def lister_effets_eligibles_remise(
    session: Any,
    societe_id: int,
    type_effet: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Liste les règlements clients par Chèque ou Traite non encore déposés/encaissés en banque."""
    from models import LigneRemiseBanque, ReglementCommercial

    deja_ids = {
        int(r[0])
        for r in session.query(LigneRemiseBanque.reglement_commercial_id)
        .filter(
            LigneRemiseBanque.societe_id == societe_id,
            LigneRemiseBanque.reglement_commercial_id.isnot(None),
            LigneRemiseBanque.statut_ligne.in_(("EN_PORTEFEUILLE", "DEPOSE", "ENCAISSE")),
        )
        .all()
        if r[0] is not None
    }

    regs: list[Any] = (
        session.query(ReglementCommercial)
        .filter_by(societe_id=societe_id, sens="CLIENT")
        .order_by(ReglementCommercial.date_reglement.desc(), ReglementCommercial.id.desc())
        .all()
    )
    out: list[dict[str, Any]] = []
    want = (type_effet or "").strip().upper()
    for rg in regs:
        if int(rg.id) in deja_ids:
            continue
        mp = str(rg.mode_paiement or "").strip().lower()
        if "ch" in mp:
            te = "CHEQUE"
        elif "traite" in mp or "effet" in mp or "lettre" in mp:
            te = "TRAITE"
        else:
            continue
        if want and te != want:
            continue
        out.append({
            "reglement_commercial_id": int(rg.id),
            "type_effet": te,
            "numero_effet": str(rg.reference or f"EFF-{rg.id}"),
            "banque_tiree": str(rg.banque or ""),
            "tireur_nom": str(rg.tiers_nom or ""),
            "date_echeance": str(rg.date_echeance or rg.date_reglement or ""),
            "montant": _r3(_d(rg.montant_net or rg.montant_brut)),
        })
    return out


def creer_remise_banque(
    session: Any,
    societe_id: int,
    type_remise: str,
    banque_nom: str,
    lignes: list[dict[str, Any]],
    date_remise: Optional[str] = None,
    rib_compte: str = "",
    compte_banque_sce: str = "532000",
    notes: str = "",
) -> Any:
    """Crée un Bordereau de Remise en Banque groupé en statut `BROUILLON`."""
    from models import LigneRemiseBanque, RemiseBanque

    tr_norm = (type_remise or TYPE_ENCAISSEMENT_CHEQUES).strip().upper()
    if tr_norm not in _COMPTE_TRANSIT_PAR_TYPE:
        raise ValueError(f"Type de remise invalide : {type_remise}")
    bq = (banque_nom or "").strip()
    if not bq:
        raise ValueError("Le nom de la banque de remise est obligatoire.")
    if not lignes:
        raise ValueError("Ajoutez au moins un chèque ou une traite au bordereau.")

    dt_s = (date_remise or date.today().isoformat())[:10]
    ex = int(dt_s[:4])
    num = _next_remise_numero(session, societe_id, ex)

    rem: Any = RemiseBanque(
        societe_id=societe_id,
        numero=num,
        exercice=ex,
        date_remise=dt_s,
        type_remise=tr_norm,
        banque_nom=bq,
        rib_compte=(rib_compte or "").strip() or None,
        compte_banque_sce=(compte_banque_sce or "532000").strip(),
        statut="BROUILLON",
        montant_brut=0.0,
        frais_bancaires=0.0,
        agios_escompte=0.0,
        tva_frais=0.0,
        montant_net=0.0,
        notes=(notes or "").strip() or None,
    )
    session.add(rem)
    session.flush()

    default_te = "CHEQUE" if tr_norm == TYPE_ENCAISSEMENT_CHEQUES else "TRAITE"
    tot_brut = Decimal("0")
    ordre = 0
    for item in lignes:
        mnt = _d(item.get("montant") or 0)
        if mnt <= 0:
            continue
        ordre += 1
        tot_brut += mnt
        session.add(LigneRemiseBanque(
            remise_id=int(rem.id),
            societe_id=societe_id,
            ordre=ordre,
            reglement_commercial_id=item.get("reglement_commercial_id"),
            type_effet=str(item.get("type_effet") or default_te).upper(),
            numero_effet=str(item.get("numero_effet") or f"EFF-{ordre}").strip(),
            banque_tiree=str(item.get("banque_tiree") or "").strip() or None,
            tireur_nom=str(item.get("tireur_nom") or "").strip() or None,
            date_echeance=str(item.get("date_echeance") or dt_s)[:10],
            montant=_r3(mnt),
            statut_ligne="EN_PORTEFEUILLE",
        ))
    if ordre == 0:
        raise ValueError("Aucun effet avec montant > 0 dans le bordereau.")

    rem.montant_brut = _r3(tot_brut)
    rem.montant_net = _r3(tot_brut)
    session.flush()
    return rem


def _generer_od_sce_safe(
    session: Any,
    societe_id: int,
    exercice: int,
    date_ecriture: str,
    libelle: str,
    piece_ref: str,
    lignes_od: list[dict[str, Any]],
) -> Optional[int]:
    try:
        from comptabilite_engine import creer_ecriture_equilibree, init_plan_comptable_societe

        init_plan_comptable_societe(session, societe_id)
        clean_od = [
            {
                "compte_numero": lg.get("compte_numero") or lg.get("compte"),
                "libelle": lg.get("libelle") or libelle,
                "debit": lg.get("debit", 0.0),
                "credit": lg.get("credit", 0.0),
            }
            for lg in lignes_od
        ]
        ec: Any = creer_ecriture_equilibree(
            session,
            societe_id=societe_id,
            exercice=exercice,
            journal_code="BQ",
            date_ecriture=date_ecriture,
            libelle=libelle,
            lignes=clean_od,
            numero_piece=piece_ref,
            source_type="REMISE_BANQUE",
            statut="VALIDE",
        )
        return int(ec.id) if ec is not None else None
    except Exception:
        return None


def deposer_remise_banque(
    session: Any,
    societe_id: int,
    remise_id: int,
    generer_od: bool = True,
) -> Any:
    """Valide le dépôt physique du bordereau en banque (`BROUILLON` -> `DEPOSEE`) et génère l'OD SCE de remise."""
    from models import RemiseBanque

    rem: Any = session.query(RemiseBanque).filter_by(id=remise_id, societe_id=societe_id).first()
    if rem is None:
        raise ValueError("Bordereau de remise en banque introuvable.")
    if str(rem.statut or "").upper() != "BROUILLON":
        raise ValueError(f"Le bordereau « {rem.numero} » est déjà au statut {rem.statut}.")

    for lg in (rem.lignes or []):
        lg.statut_ligne = "DEPOSE"
    rem.statut = "DEPOSEE"

    if generer_od and float(rem.montant_brut or 0.0) > 0:
        cpt_tr, lib_tr, cpt_pf, lib_pf = _COMPTE_TRANSIT_PAR_TYPE.get(
            str(rem.type_remise), _COMPTE_TRANSIT_PAR_TYPE[TYPE_ENCAISSEMENT_CHEQUES]
        )
        mnt = float(rem.montant_brut)
        rem.ecriture_depot_id = _generer_od_sce_safe(
            session, societe_id, int(rem.exercice), str(rem.date_remise),
            libelle=f"Remise en banque {rem.numero} ({rem.banque_nom})",
            piece_ref=str(rem.numero),
            lignes_od=[
                {"compte": cpt_tr, "libelle": f"{lib_tr} — {rem.numero}", "debit": mnt, "credit": 0.0},
                {"compte": cpt_pf, "libelle": f"{lib_pf} — {rem.numero}", "debit": 0.0, "credit": mnt},
            ],
        )
    session.flush()
    return rem


def encaisser_remise_banque(
    session: Any,
    societe_id: int,
    remise_id: int,
    date_valeur: Optional[str] = None,
    frais_bancaires: float = 0.0,
    agios_escompte: float = 0.0,
    tva_frais: float = 0.0,
    generer_od: bool = True,
) -> Any:
    """Confirme l'avis de crédit bancaire (`DEPOSEE` -> `ENCAISSEE`) avec frais, agios d'escompte et OD SCE."""
    from models import RemiseBanque

    rem: Any = session.query(RemiseBanque).filter_by(id=remise_id, societe_id=societe_id).first()
    if rem is None:
        raise ValueError("Bordereau de remise en banque introuvable.")
    if str(rem.statut or "").upper() != "DEPOSEE":
        raise ValueError(f"Le bordereau « {rem.numero} » doit être au statut DEPOSEE pour être encaissé (actuel : {rem.statut}).")

    dt_val = (date_valeur or date.today().isoformat())[:10]
    brut = _d(rem.montant_brut)
    frais = max(Decimal("0"), _d(frais_bancaires))
    agios = max(Decimal("0"), _d(agios_escompte))
    tva_f = max(Decimal("0"), _d(tva_frais))
    net = brut - frais - agios - tva_f
    if net < 0:
        raise ValueError("Le total des frais/agios ne peut pas dépasser le montant brut de la remise.")

    for lg in (rem.lignes or []):
        if str(lg.statut_ligne) == "DEPOSE":
            lg.statut_ligne = "ENCAISSE"

    rem.date_valeur = dt_val
    rem.frais_bancaires = _r3(frais)
    rem.agios_escompte = _r3(agios)
    rem.tva_frais = _r3(tva_f)
    rem.montant_net = _r3(net)
    rem.statut = "ENCAISSEE"

    if generer_od and brut > 0:
        cpt_tr, lib_tr, _, _ = _COMPTE_TRANSIT_PAR_TYPE.get(
            str(rem.type_remise), _COMPTE_TRANSIT_PAR_TYPE[TYPE_ENCAISSEMENT_CHEQUES]
        )
        cpt_bq = str(rem.compte_banque_sce or "532000")
        lignes_od: list[dict[str, Any]] = [
            {"compte": cpt_bq, "libelle": f"Avis de crédit {rem.numero} ({rem.banque_nom})", "debit": _r3(net), "credit": 0.0},
        ]
        if frais > 0:
            lignes_od.append({"compte": "627000", "libelle": f"Commissions bancaires {rem.numero}", "debit": _r3(frais), "credit": 0.0})
        if agios > 0:
            lignes_od.append({"compte": "651000", "libelle": f"Agios d'escompte {rem.numero}", "debit": _r3(agios), "credit": 0.0})
        if tva_f > 0:
            lignes_od.append({"compte": "436660", "libelle": f"TVA déductible sur frais bancaires {rem.numero}", "debit": _r3(tva_f), "credit": 0.0})
        lignes_od.append({"compte": cpt_tr, "libelle": f"Solde {lib_tr} — {rem.numero}", "debit": 0.0, "credit": _r3(brut)})
        rem.ecriture_encaissement_id = _generer_od_sce_safe(
            session, societe_id, int(rem.exercice), dt_val,
            libelle=f"Encaissement remise {rem.numero} ({rem.banque_nom})",
            piece_ref=str(rem.numero),
            lignes_od=lignes_od,
        )
    session.flush()
    return rem


def _transmettre_impaye_au_recouvrement(
    session: Any,
    societe_id: int,
    rem: Any,
    lg: Any,
    dt_rejet: str,
    motif: str,
    frais_impaye: float,
) -> Optional[Any]:
    """Crée ou enrichit automatiquement un `DossierRecouvrement` pour un chèque ou une traite impayé(e)."""
    from models import DossierRecouvrement, ReglementCommercial, Tiers
    from recouvrement_juridique import classify_motif_rejet

    deb_tiers_id: Optional[int] = None
    deb_nom = str(lg.tireur_nom or "").strip()
    deb_mf = ""
    deb_adr = ""
    deb_tel = ""
    deb_email = ""

    if lg.reglement_commercial_id is not None:
        rg: Any = session.get(ReglementCommercial, int(lg.reglement_commercial_id))
        if rg is not None:
            if rg.tiers_id is not None:
                deb_tiers_id = int(rg.tiers_id)
            if not deb_nom and rg.tiers_nom:
                deb_nom = str(rg.tiers_nom).strip()

    if deb_tiers_id is not None:
        t_obj: Any = session.get(Tiers, deb_tiers_id)
        if t_obj is not None:
            if not deb_nom:
                deb_nom = str(getattr(t_obj, "nom", None) or "")
            deb_mf = str(getattr(t_obj, "identifiant_fiscal", None) or "")
            deb_adr = str(getattr(t_obj, "adresse", None) or "")
            deb_tel = str(getattr(t_obj, "telephone", None) or "")
            deb_email = str(getattr(t_obj, "email", None) or "")

    deb_nom = deb_nom or "Débiteur (Effet impayé)"

    # Chercher un dossier ouvert existant pour le même débiteur
    open_q = session.query(DossierRecouvrement).filter(
        DossierRecouvrement.societe_id == societe_id,
        ~DossierRecouvrement.statut.in_(("RECOUVRE", "IRRECOUVRABLE")),
    )
    dos: Any = None
    if deb_tiers_id is not None:
        dos = open_q.filter(DossierRecouvrement.debiteur_tiers_id == deb_tiers_id).order_by(DossierRecouvrement.id.desc()).first()
    if dos is None:
        for cand in open_q.order_by(DossierRecouvrement.id.desc()).all():
            if str(cand.debiteur_nom or "").strip().lower() == deb_nom.lower():
                dos = cand
                break

    if dos is None:
        ex = int(dt_rejet[:4])
        prefix = f"REC-{ex}-"
        cnt = session.query(DossierRecouvrement).filter(
            DossierRecouvrement.societe_id == societe_id,
            DossierRecouvrement.reference.like(f"{prefix}%"),
        ).count()
        dos = DossierRecouvrement(
            societe_id=societe_id,
            reference=f"{prefix}{cnt + 1:05d}",
            date_ouverture=dt_rejet,
            debiteur_tiers_id=deb_tiers_id,
            debiteur_nom=deb_nom,
            debiteur_mf=deb_mf or None,
            debiteur_adresse=deb_adr or None,
            debiteur_telephone=deb_tel or None,
            debiteur_email=deb_email or None,
            type_intervenant="INTERNE",
            montant_principal=0.0,
            frais_recouvrement=0.0,
            statut="AMIABLE",
            date_derniere_action=dt_rejet,
            notes=f"Ouvert automatiquement suite à impayé sur remise en banque {rem.numero}.",
        )
        session.add(dos)
        session.flush()

    mnt = round(float(lg.montant or 0.0), 3)
    bq = str(lg.banque_tiree or rem.banque_nom or "")
    num = str(lg.numero_effet or "")
    is_traite = str(lg.type_effet or "").upper() == "TRAITE"

    if is_traite:
        try:
            tr_l = json.loads(dos.traites_impayees_json) if dos.traites_impayees_json else []
        except Exception:
            tr_l = []
        tr_l.append({
            "numero": num,
            "banque": bq,
            "date_echeance": str(lg.date_echeance or dt_rejet),
            "montant": mnt,
            "motif_rejet": motif,
            "source_remise_banque": str(rem.numero),
        })
        dos.traites_impayees_json = json.dumps(tr_l, ensure_ascii=False)
    else:
        try:
            ch_l = json.loads(dos.cheques_impayes_json) if dos.cheques_impayes_json else []
        except Exception:
            ch_l = []
        cls = classify_motif_rejet(motif)
        ch_l.append({
            "numero": num,
            "banque": bq,
            "date_emission": str(lg.date_echeance or dt_rejet),
            "date_presentation": dt_rejet,
            "montant": mnt,
            "motif_rejet": motif,
            "categorie_rejet": cls["categorie"],
            "statut_cheque": "IMPAYE",
            "cnp_obtenu": False,
            "source_remise_banque": str(rem.numero),
        })
        dos.cheques_impayes_json = json.dumps(ch_l, ensure_ascii=False)

    dos.montant_principal = round(float(dos.montant_principal or 0.0) + mnt, 3)
    dos.frais_recouvrement = round(float(dos.frais_recouvrement or 0.0) + float(frais_impaye or 0.0), 3)
    dos.date_derniere_action = dt_rejet
    lg.dossier_recouvrement_id = int(dos.id)
    session.flush()
    return dos


def declarer_effet_impaye(
    session: Any,
    societe_id: int,
    ligne_id: int,
    motif_rejet: str = "Provision insuffisante",
    frais_impaye: float = 0.0,
    date_rejet: Optional[str] = None,
    generer_od: bool = True,
    creer_dossier_recouvrement: bool = True,
) -> Any:
    """Marque un chèque ou une traite d'un bordereau comme `IMPAYE`, génère l'OD SCE de retour impayé
    et transmet automatiquement l'effet impayé au module Recouvrement & Contentieux."""
    from models import LigneRemiseBanque, RemiseBanque

    lg: Any = session.query(LigneRemiseBanque).filter_by(id=ligne_id, societe_id=societe_id).first()
    if lg is None:
        raise ValueError("Ligne d'effet introuvable.")
    rem: Any = session.query(RemiseBanque).filter_by(id=lg.remise_id, societe_id=societe_id).first()
    if rem is None:
        raise ValueError("Bordereau parent introuvable.")
    if str(lg.statut_ligne) == "IMPAYE":
        raise ValueError("Cet effet est déjà déclaré impayé.")

    dt_r = (date_rejet or date.today().isoformat())[:10]
    was_encaisse = str(lg.statut_ligne) == "ENCAISSE"
    lg.statut_ligne = "IMPAYE"
    lg.motif_rejet = (motif_rejet or "Impayé").strip()
    frais_d = max(Decimal("0"), _d(frais_impaye))
    lg.frais_impaye = _r3(frais_d)
    rem.statut = "REJETEE_PARTIELLE"

    if generer_od and _d(lg.montant) > 0:
        mnt = _d(lg.montant)
        cpt_tr, _, _, _ = _COMPTE_TRANSIT_PAR_TYPE.get(
            str(rem.type_remise), _COMPTE_TRANSIT_PAR_TYPE[TYPE_ENCAISSEMENT_CHEQUES]
        )
        cpt_bq = str(rem.compte_banque_sce or "532000")
        cpt_credit = cpt_bq if was_encaisse else cpt_tr
        lignes_od: list[dict[str, Any]] = [
            {"compte": "416000", "libelle": f"Effet impayé {lg.numero_effet} ({lg.tireur_nom or ''})", "debit": _r3(mnt), "credit": 0.0},
            {"compte": cpt_credit, "libelle": f"Retour impayé {lg.numero_effet}", "debit": 0.0, "credit": _r3(mnt)},
        ]
        if frais_d > 0:
            lignes_od.append({"compte": "627000", "libelle": f"Frais rejet impayé {lg.numero_effet}", "debit": _r3(frais_d), "credit": 0.0})
            lignes_od.append({"compte": cpt_bq, "libelle": f"Prélèvement frais impayé {lg.numero_effet}", "debit": 0.0, "credit": _r3(frais_d)})
        _generer_od_sce_safe(
            session, societe_id, int(rem.exercice), dt_r,
            libelle=f"Impayé {lg.type_effet} {lg.numero_effet} — {rem.numero}",
            piece_ref=str(lg.numero_effet),
            lignes_od=lignes_od,
        )

    if creer_dossier_recouvrement:
        _transmettre_impaye_au_recouvrement(session, societe_id, rem, lg, dt_r, lg.motif_rejet, _r3(frais_d))

    session.flush()
    return lg


def synchroniser_regularisation_recouvrement(
    session: Any,
    societe_id: int,
    dossier_recouvrement_id: int,
) -> int:
    """Quand un dossier de recouvrement est soldé (`RECOUVRE` ou reste = 0), marque les effets liés `REGULARISE`."""
    from models import DossierRecouvrement, LigneRemiseBanque

    dos: Any = session.query(DossierRecouvrement).filter_by(id=dossier_recouvrement_id, societe_id=societe_id).first()
    if dos is None:
        return 0
    if str(dos.statut or "").upper() != "RECOUVRE" and float(dos.reste_a_recouvrer or 0.0) > 0.005:
        return 0
    lignes: list[Any] = (
        session.query(LigneRemiseBanque)
        .filter_by(societe_id=societe_id, dossier_recouvrement_id=dossier_recouvrement_id, statut_ligne="IMPAYE")
        .all()
    )
    for lg in lignes:
        lg.statut_ligne = "REGULARISE"
    session.flush()
    return len(lignes)
