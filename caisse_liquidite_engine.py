#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
caisse_liquidite_engine.py — Moteur pur Python (sans Qt) de gestion de la liquidité
multi-magasins & multi-caisses avec validation obligatoire par la Direction Financière (DF).

Règles métier :
  1. Chaque magasin (`DepotStock`) possède 1 **Caisse Principale du Dépôt** (`est_caisse_principale=True`)
     et N **Caisses de vente (POS)** (`est_caisse_principale=False`).
  2. À la clôture caissier, la recette est versée soit vers la **Caisse Principale du Dépôt**
     (`CAISSE_PRINCIPALE_DEPOT`), soit directement en **Banque** (`BANQUE_DIRECTE`).
  3. Dans TOUS les cas, la session passe en `EN_ATTENTE_VALIDATION_DF` : la recette n'est
     définitivement clôturée (`CLOTUREE_VALIDEE`) et imputée sur la Caisse Principale / Banque
     qu'après validation explicite par la **Direction Financière**.
  4. La Caisse Principale d'un dépôt peut ensuite effectuer des versements consolidés en Banque
     (génération automatique d'écriture comptable SCE `532000` Débit / `540000` Crédit).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

DEST_CAISSE_PRINCIPALE = "CAISSE_PRINCIPALE_DEPOT"
DEST_BANQUE_DIRECTE = "BANQUE_DIRECTE"

STATUT_OUVERTE = "OUVERTE"
STATUT_ATTENTE_DF = "EN_ATTENTE_VALIDATION_DF"
STATUT_VALIDEE = "CLOTUREE_VALIDEE"
STATUT_REJETEE = "REJETEE_DF"


def _d(val: Any) -> Decimal:
    try:
        return Decimal(str(val if val is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def ensure_caisse_principale_depot(session: Any, societe_id: int, depot_id: int) -> Any:
    """Garantit l'existence de la Caisse Principale d'un magasin/dépôt."""
    from models import CaissePoste, DepotStock

    cp: Any = (
        session.query(CaissePoste)
        .filter_by(societe_id=societe_id, depot_id=depot_id, est_caisse_principale=True)
        .first()
    )
    if cp is not None:
        return cp
    dep: Any = session.query(DepotStock).filter_by(id=depot_id, societe_id=societe_id).first()
    dep_code = str(dep.code) if dep is not None else f"DEP{depot_id}"
    dep_nom = str(dep.nom) if dep is not None else f"Dépôt #{depot_id}"
    cp = CaissePoste(
        societe_id=societe_id,
        depot_id=depot_id,
        code=f"CP-{dep_code}".upper()[:40],
        nom=f"Caisse Principale — {dep_nom}"[:150],
        est_caisse_principale=True,
        solde_especes=0.0,
        actif=True,
    )
    session.add(cp)
    session.flush()
    return cp


def creer_caisse_poste(
    session: Any,
    societe_id: int,
    depot_id: int,
    code: str,
    nom: str,
    caissier_user_id: Optional[int] = None,
    caissier_nom: str = "",
    telephone: str = "",
    emplacement: str = "",
    imprimante_ticket: str = "",
    plafond_especes: float = 0.0,
    compte_caisse_sce: str = "540000",
    notes: str = "",
    est_caisse_principale: bool = False,
) -> Any:
    """Crée une caisse de vente (POS) ou principale rattachée à un magasin/dépôt avec détails & caissier assigné."""
    from models import CaissePoste, User

    if not est_caisse_principale:
        ensure_caisse_principale_depot(session, societe_id, depot_id)
    c_clean = (code or "").strip().upper()
    if not c_clean:
        raise ValueError("Le code caisse est obligatoire.")
    dup = session.query(CaissePoste.id).filter_by(societe_id=societe_id, code=c_clean).first()
    if dup is not None:
        raise ValueError(f"Une caisse portant le code « {c_clean} » existe déjà.")

    c_nom = (caissier_nom or "").strip()
    if caissier_user_id is not None and not c_nom:
        u: Any = session.get(User, caissier_user_id)
        if u is not None:
            full = f"{getattr(u, 'prenom', '') or ''} {getattr(u, 'nom', '') or ''}".strip()
            c_nom = full or str(getattr(u, "username", "") or "")

    caisse: Any = CaissePoste(
        societe_id=societe_id,
        depot_id=depot_id,
        code=c_clean[:40],
        nom=(nom or c_clean).strip()[:150],
        est_caisse_principale=est_caisse_principale,
        solde_especes=0.0,
        caissier_user_id=caissier_user_id,
        caissier_nom=c_nom[:120] or None,
        telephone=(telephone or "").strip()[:40] or None,
        emplacement=(emplacement or "").strip()[:120] or None,
        imprimante_ticket=(imprimante_ticket or "").strip()[:150] or None,
        plafond_especes=round(max(0.0, float(plafond_especes or 0.0)), 3),
        compte_caisse_sce=(compte_caisse_sce or "540000").strip()[:20] or "540000",
        notes=(notes or "").strip() or None,
        actif=True,
    )
    session.add(caisse)
    session.flush()
    return caisse


def ensure_default_caisse_pos(session: Any, societe_id: int, depot_id: int) -> Any:
    """Retourne la première caisse POS active d'un dépôt, ou crée `CAISSE-1-<DEPOT>` si aucune n'existe."""
    from models import CaissePoste, DepotStock

    ensure_caisse_principale_depot(session, societe_id, depot_id)
    pos: Any = (
        session.query(CaissePoste)
        .filter_by(societe_id=societe_id, depot_id=depot_id, est_caisse_principale=False, actif=True)
        .order_by(CaissePoste.id.asc())
        .first()
    )
    if pos is not None:
        return pos
    dep: Any = session.query(DepotStock).filter_by(id=depot_id, societe_id=societe_id).first()
    dcode = str(dep.code) if dep is not None else f"D{depot_id}"
    return creer_caisse_poste(session, societe_id, depot_id, f"POS1-{dcode}", f"Caisse 1 — {dep.nom if dep else dcode}")


def ouvrir_session_caisse(
    session: Any,
    societe_id: int,
    caisse_id: int,
    fond_caisse_initial: float = 0.0,
    caissier: str = "",
    session_uuid: Optional[str] = None,
) -> Any:
    """Ouvre une nouvelle session sur une caisse POS (refuse si une session est déjà ouverte)."""
    from models import CaissePoste, MouvementCaisse, SessionCaisse

    caisse: Any = session.query(CaissePoste).filter_by(id=caisse_id, societe_id=societe_id).first()
    if caisse is None:
        raise ValueError("Caisse introuvable.")
    if bool(caisse.est_caisse_principale):
        raise ValueError("On n'ouvre pas de session de vente sur la Caisse Principale du dépôt.")

    open_sc = (
        session.query(SessionCaisse.id)
        .filter_by(societe_id=societe_id, caisse_id=caisse_id, statut=STATUT_OUVERTE)
        .first()
    )
    if open_sc is not None:
        raise ValueError(f"La caisse « {caisse.nom} » a déjà une session ouverte. Clôturez-la d'abord.")

    fond = _r3(max(Decimal("0"), _d(fond_caisse_initial)))
    now_s = datetime.now().isoformat(timespec="seconds")
    sc: Any = SessionCaisse(
        societe_id=societe_id,
        depot_id=int(caisse.depot_id),
        caisse_id=int(caisse.id),
        session_uuid=session_uuid or uuid.uuid4().hex,
        caissier=(caissier or "Caissier").strip(),
        date_ouverture=now_s,
        fond_caisse_initial=fond,
        solde_theorique_especes=fond,
        statut=STATUT_OUVERTE,
    )
    session.add(sc)
    session.flush()

    caisse.solde_especes = fond
    if fond > 0.005:
        session.add(MouvementCaisse(
            societe_id=societe_id,
            depot_id=int(caisse.depot_id),
            caisse_id=int(caisse.id),
            session_caisse_id=int(sc.id),
            date_mvt=now_s,
            type_mvt="FOND_OUVERTURE",
            montant=fond,
            libelle=f"Fonds de caisse ouverture ({caisse.code})",
            utilisateur=caissier or "Caissier",
        ))
    session.flush()
    return sc


def enregistrer_mouvement_caisse(
    session: Any,
    societe_id: int,
    session_caisse_id: int,
    type_mvt: str,
    montant: float,
    libelle: str,
    reference: str = "",
    utilisateur: str = "",
) -> Any:
    """Enregistre une vente espèces, entrée ou sortie/dépense sur une session ouverte et met à jour le solde théorique."""
    from models import CaissePoste, MouvementCaisse, SessionCaisse

    sc: Any = session.query(SessionCaisse).filter_by(id=session_caisse_id, societe_id=societe_id).first()
    if sc is None:
        raise ValueError("Session de caisse introuvable.")
    if str(sc.statut) != STATUT_OUVERTE:
        raise ValueError(f"Impossible d'enregistrer un mouvement : la session est {sc.statut}.")

    t_m = (type_mvt or "ENTREE").strip().upper()
    mnt_abs = abs(_d(montant))
    if mnt_abs <= Decimal("0.001"):
        raise ValueError("Le montant doit être strictement positif.")

    if t_m == "VENTE_ESPECES":
        sc.total_ventes_especes = _r3(_d(sc.total_ventes_especes) + mnt_abs)
        signed = _r3(mnt_abs)
    elif t_m == "ENTREE":
        sc.total_entrees = _r3(_d(sc.total_entrees) + mnt_abs)
        signed = _r3(mnt_abs)
    elif t_m == "SORTIE_DEPENSE":
        sc.total_sorties = _r3(_d(sc.total_sorties) + mnt_abs)
        signed = -_r3(mnt_abs)
    else:
        raise ValueError(f"Type de mouvement non supporté sur session ouverte : {t_m}")

    sc.solde_theorique_especes = _r3(
        _d(sc.fond_caisse_initial) + _d(sc.total_ventes_especes) + _d(sc.total_entrees) - _d(sc.total_sorties)
    )
    caisse: Any = session.get(CaissePoste, int(sc.caisse_id))
    if caisse is not None:
        caisse.solde_especes = sc.solde_theorique_especes

    mvt = MouvementCaisse(
        societe_id=societe_id,
        depot_id=int(sc.depot_id),
        caisse_id=int(sc.caisse_id),
        session_caisse_id=int(sc.id),
        date_mvt=datetime.now().isoformat(timespec="seconds"),
        type_mvt=t_m,
        montant=signed,
        libelle=(libelle or t_m).strip()[:250],
        reference=(reference or "").strip() or None,
        utilisateur=(utilisateur or sc.caissier or "").strip() or None,
    )
    session.add(mvt)
    session.flush()
    return mvt


def cloturer_session_caissier(
    session: Any,
    societe_id: int,
    session_caisse_id: int,
    montant_compte_especes: float,
    destination_versement: str = DEST_CAISSE_PRINCIPALE,
    montant_verse: Optional[float] = None,
    banque_nom: str = "",
    reference_bordereau: str = "",
    total_ventes_carte: Optional[float] = None,
    total_ventes_cheque: Optional[float] = None,
) -> Any:
    """Clôture côté caissier : calcule l'écart et passe la session en `EN_ATTENTE_VALIDATION_DF`.
    La recette ne sera définitivement clôturée qu'après validation par la Direction Financière.
    """
    from models import SessionCaisse

    sc: Any = session.query(SessionCaisse).filter_by(id=session_caisse_id, societe_id=societe_id).first()
    if sc is None:
        raise ValueError("Session de caisse introuvable.")
    if str(sc.statut) not in (STATUT_OUVERTE, STATUT_REJETEE):
        raise ValueError(f"Cette session ne peut plus être clôturée par le caissier (statut={sc.statut}).")

    dest = (destination_versement or DEST_CAISSE_PRINCIPALE).strip().upper()
    if dest not in (DEST_CAISSE_PRINCIPALE, DEST_BANQUE_DIRECTE):
        raise ValueError(f"Destination de versement invalide : {dest}")
    if dest == DEST_BANQUE_DIRECTE and not (banque_nom or "").strip() and not (reference_bordereau or "").strip():
        raise ValueError("Pour un versement direct en banque, indiquez le nom de la banque ou le N° de bordereau.")

    if total_ventes_carte is not None:
        sc.total_ventes_carte = _r3(max(Decimal("0"), _d(total_ventes_carte)))
    if total_ventes_cheque is not None:
        sc.total_ventes_cheque = _r3(max(Decimal("0"), _d(total_ventes_cheque)))

    compte = _r3(max(Decimal("0"), _d(montant_compte_especes)))
    theo = _r3(
        _d(sc.fond_caisse_initial) + _d(sc.total_ventes_especes) + _d(sc.total_entrees) - _d(sc.total_sorties)
    )
    verse = _r3(max(Decimal("0"), _d(montant_verse))) if montant_verse is not None else compte

    sc.solde_theorique_especes = theo
    sc.montant_compte_especes = compte
    sc.ecart_caisse = _r3(_d(compte) - _d(theo))
    sc.destination_versement = dest
    sc.montant_verse = verse
    sc.banque_nom = (banque_nom or "").strip() or None
    sc.reference_bordereau = (reference_bordereau or "").strip() or None
    sc.date_cloture_caissier = datetime.now().isoformat(timespec="seconds")
    sc.statut = STATUT_ATTENTE_DF
    session.flush()
    return sc


def _creer_od_versement_banque_si_ouvert(
    session: Any,
    societe_id: int,
    montant: float,
    date_iso: str,
    libelle: str,
    reference: str,
) -> Optional[int]:
    """Génère l'écriture SCE `532000` Banque Débit / `540000` Caisse Crédit si l'exercice comptable est ouvert."""
    if montant <= 0.005:
        return None
    try:
        from comptabilite_engine import creer_ecriture_equilibree, est_exercice_cloture, init_plan_comptable_societe

        ex = int(date_iso[:4])
        if est_exercice_cloture(session, societe_id, ex):
            return None
        init_plan_comptable_societe(session, societe_id)
        ecr = creer_ecriture_equilibree(
            session=session,
            societe_id=societe_id,
            exercice=ex,
            journal_code="BQ",
            date_ecriture=date_iso[:10],
            libelle=libelle,
            lignes=[
                {"compte_numero": "532000", "libelle": libelle, "debit": montant, "credit": 0.0},
                {"compte_numero": "540000", "libelle": libelle, "debit": 0.0, "credit": montant},
            ],
            numero_piece=reference or f"VERS-{date_iso[:10]}",
            source_type="VERSEMENT_CAISSE",
        )
        return int(ecr.id)
    except Exception:
        return None


def valider_cloture_direction_financiere(
    session: Any,
    societe_id: int,
    session_caisse_id: int,
    valide_par_df: str,
    motif: str = "",
    generer_ecriture_banque: bool = True,
) -> Any:
    """Validation obligatoire par la Direction Financière : clôture définitivement la recette et impute
    la liquidité vers la **Caisse Principale du Dépôt** OU directement en **Banque** (+ OD SCE).
    """
    from models import CaissePoste, MouvementCaisse, SessionCaisse

    sc: Any = session.query(SessionCaisse).filter_by(id=session_caisse_id, societe_id=societe_id).first()
    if sc is None:
        raise ValueError("Session de caisse introuvable.")
    if str(sc.statut) != STATUT_ATTENTE_DF:
        raise ValueError(f"Seule une session en statut {STATUT_ATTENTE_DF} peut être validée par la Direction Financière.")
    if not (valide_par_df or "").strip():
        raise ValueError("Le nom du valideur Direction Financière est obligatoire.")

    caisse_pos: Any = session.get(CaissePoste, int(sc.caisse_id))
    now_s = datetime.now().isoformat(timespec="seconds")
    dt_iso = now_s[:10]
    m_verse = _r3(max(Decimal("0"), _d(sc.montant_verse)))
    dest = str(sc.destination_versement or DEST_CAISSE_PRINCIPALE).upper()

    if m_verse > 0.005:
        if dest == DEST_CAISSE_PRINCIPALE:
            cp = ensure_caisse_principale_depot(session, societe_id, int(sc.depot_id))
            # Sortie de la caisse POS
            session.add(MouvementCaisse(
                societe_id=societe_id,
                depot_id=int(sc.depot_id),
                caisse_id=int(sc.caisse_id),
                session_caisse_id=int(sc.id),
                date_mvt=now_s,
                type_mvt="VERSEMENT_VERS_CP",
                montant=-m_verse,
                libelle=f"Versement clôture vers {cp.nom} (validé DF : {valide_par_df})",
                reference=sc.reference_bordereau,
                utilisateur=valide_par_df,
            ))
            # Entrée dans la Caisse Principale du Dépôt
            cp.solde_especes = _r3(_d(cp.solde_especes) + _d(m_verse))
            session.add(MouvementCaisse(
                societe_id=societe_id,
                depot_id=int(sc.depot_id),
                caisse_id=int(cp.id),
                session_caisse_id=int(sc.id),
                date_mvt=now_s,
                type_mvt="RECEPTION_DEPUIS_POS",
                montant=m_verse,
                libelle=f"Recette caisse {caisse_pos.code if caisse_pos else sc.caisse_id} (validée DF : {valide_par_df})",
                reference=sc.reference_bordereau,
                utilisateur=valide_par_df,
            ))
        else:
            # Versement direct en Banque (validé par la Direction Financière)
            lbl_bq = f"Versement direct banque ({sc.banque_nom or 'Banque'}) — Caisse {caisse_pos.code if caisse_pos else sc.caisse_id}"
            session.add(MouvementCaisse(
                societe_id=societe_id,
                depot_id=int(sc.depot_id),
                caisse_id=int(sc.caisse_id),
                session_caisse_id=int(sc.id),
                date_mvt=now_s,
                type_mvt="VERSEMENT_BANQUE",
                montant=-m_verse,
                libelle=f"{lbl_bq} (validé DF : {valide_par_df})",
                reference=sc.reference_bordereau,
                utilisateur=valide_par_df,
            ))
            if generer_ecriture_banque:
                ecr_id = _creer_od_versement_banque_si_ouvert(
                    session, societe_id, m_verse, dt_iso, lbl_bq, str(sc.reference_bordereau or "")
                )
                sc.ecriture_comptable_id = ecr_id

    if caisse_pos is not None:
        reste_tiroir = _r3(max(Decimal("0"), _d(sc.montant_compte_especes) - _d(m_verse)))
        caisse_pos.solde_especes = reste_tiroir

    sc.valide_par_df = valide_par_df.strip()
    sc.date_validation_df = now_s
    sc.motif_validation_df = (motif or "Validé Direction Financière").strip()[:300]
    sc.statut = STATUT_VALIDEE
    session.flush()
    return sc


def rejeter_cloture_direction_financiere(
    session: Any,
    societe_id: int,
    session_caisse_id: int,
    valide_par_df: str,
    motif: str,
) -> Any:
    """Rejette une clôture caissier (demande de recomptage / justificatif)."""
    from models import SessionCaisse

    sc: Any = session.query(SessionCaisse).filter_by(id=session_caisse_id, societe_id=societe_id).first()
    if sc is None:
        raise ValueError("Session de caisse introuvable.")
    if str(sc.statut) != STATUT_ATTENTE_DF:
        raise ValueError(f"Seule une session en statut {STATUT_ATTENTE_DF} peut être rejetée.")
    if not (motif or "").strip():
        raise ValueError("Indiquez un motif de rejet (ex. écart non justifié, bordereau manquant).")

    sc.valide_par_df = (valide_par_df or "Direction Financière").strip()
    sc.date_validation_df = datetime.now().isoformat(timespec="seconds")
    sc.motif_validation_df = motif.strip()[:300]
    sc.statut = STATUT_REJETEE
    session.flush()
    return sc


def verser_caisse_principale_vers_banque(
    session: Any,
    societe_id: int,
    depot_id: int,
    montant: float,
    banque_nom: str,
    reference_bordereau: str,
    valide_par_df: str,
    date_versement: Optional[str] = None,
) -> dict[str, Any]:
    """Verse des espèces depuis la Caisse Principale d'un magasin vers la Banque (+ écriture SCE 532000/540000)."""
    from models import MouvementCaisse

    cp = ensure_caisse_principale_depot(session, societe_id, depot_id)
    mnt = _r3(_d(montant))
    if mnt <= 0.005:
        raise ValueError("Le montant du versement banque doit être strictement positif.")
    if _d(cp.solde_especes) + Decimal("0.005") < _d(mnt):
        raise ValueError(
            f"Solde insuffisant dans {cp.nom} : disponible={float(cp.solde_especes):.3f} DT, demandé={mnt:.3f} DT."
        )

    dt_iso = (date_versement or date.today().isoformat())[:10]
    now_s = datetime.now().isoformat(timespec="seconds")
    cp.solde_especes = _r3(max(Decimal("0"), _d(cp.solde_especes) - _d(mnt)))
    lbl = f"Versement banque ({banque_nom or 'Banque'}) depuis {cp.nom}"
    mvt = MouvementCaisse(
        societe_id=societe_id,
        depot_id=depot_id,
        caisse_id=int(cp.id),
        date_mvt=now_s,
        type_mvt="VERSEMENT_BANQUE",
        montant=-mnt,
        libelle=f"{lbl} (validé DF : {valide_par_df})",
        reference=(reference_bordereau or "").strip() or None,
        utilisateur=valide_par_df,
    )
    session.add(mvt)
    ecr_id = _creer_od_versement_banque_si_ouvert(session, societe_id, mnt, dt_iso, lbl, reference_bordereau)
    session.flush()
    return {
        "caisse_principale_id": int(cp.id),
        "nouveau_solde_cp": float(cp.solde_especes),
        "montant_verse": mnt,
        "ecriture_comptable_id": ecr_id,
    }


def calculer_tableau_liquidite(session: Any, societe_id: int) -> dict[str, Any]:
    """Consolide la liquidité en temps réel par magasin (dépôt) et par caisse."""
    from models import CaissePoste, DepotStock, SessionCaisse

    depots: list[Any] = session.query(DepotStock).filter_by(societe_id=societe_id, actif=True).order_by(DepotStock.id).all()
    par_magasin: list[dict[str, Any]] = []
    tot_cp = tot_pos = tot_attente = Decimal("0")

    for dep in depots:
        cp = ensure_caisse_principale_depot(session, societe_id, int(dep.id))
        caisses_pos: list[Any] = (
            session.query(CaissePoste)
            .filter_by(societe_id=societe_id, depot_id=int(dep.id), est_caisse_principale=False, actif=True)
            .order_by(CaissePoste.id)
            .all()
        )
        sessions_att: list[Any] = (
            session.query(SessionCaisse)
            .filter_by(societe_id=societe_id, depot_id=int(dep.id), statut=STATUT_ATTENTE_DF)
            .all()
        )
        s_cp = _d(cp.solde_especes)
        s_pos = sum((_d(c.solde_especes) for c in caisses_pos), Decimal("0"))
        s_att = sum((_d(s.montant_verse) for s in sessions_att), Decimal("0"))
        tot_cp += s_cp
        tot_pos += s_pos
        tot_attente += s_att
        par_magasin.append({
            "depot_id": int(dep.id),
            "depot_code": str(dep.code),
            "depot_nom": str(dep.nom),
            "caisse_principale_id": int(cp.id),
            "solde_caisse_principale": _r3(s_cp),
            "nb_caisses_pos": len(caisses_pos),
            "solde_caisses_pos": _r3(s_pos),
            "nb_sessions_attente_df": len(sessions_att),
            "montant_attente_df": _r3(s_att),
            "liquidite_totale_magasin": _r3(s_cp + s_pos),
        })

    return {
        "par_magasin": par_magasin,
        "total_caisses_principales": _r3(tot_cp),
        "total_caisses_pos": _r3(tot_pos),
        "total_attente_df": _r3(tot_attente),
        "liquidite_totale_societe": _r3(tot_cp + tot_pos),
    }
