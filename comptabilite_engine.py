#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
comptabilite_engine.py — Moteur de Comptabilité Générale conforme au Système Comptable
des Entreprises (SCE Tunisie — Loi n° 96-112).

Fonctionnalités :
  • Plan Comptable SCE Tunisien pré-rempli (Classes 1 à 7)
  • Saisie d'écritures équilibrées (Débit == Crédit) sur journaux ACH, VTE, BQ, CA, PAIE, OD, AN
  • Synchronisation automatique idempotente depuis Factures Vente, Factures Achat, Paie & Immobilisations
  • Grand Livre chronologique + Lettrage équilibré
  • Balance Générale 6 colonnes (Mouvements D/C + Soldes D/C)
  • Bilan SCE Tunisien (Actifs non courants/courants vs Capitaux propres + Résultat net + Passifs)
"""

import calendar
from datetime import date, datetime
from typing import Any, Optional

JOURNAUX_SCE: dict[str, str] = {
    "VTE": "Journal des Ventes",
    "ACH": "Journal des Achats",
    "BQ": "Journal de Banque",
    "CA": "Journal de Caisse",
    "PAIE": "Journal de Paie",
    "OD": "Opérations Diverses (OD)",
    "AN": "À-Nouveaux (Ouverture)",
}

# Modèles d'écritures standards SCE Tunisie par journal :
# {journal_code: [{"nom": ..., "libelle_defaut": ..., "lignes": [(compte, sens 'D'|'C', libelle_ligne), ...]}]}
MODELES_ECRITURES_PAR_JOURNAL: dict[str, list[dict[str, Any]]] = {
    "VTE": [
        {
            "nom": "Facture de vente (TVA 19 % + Timbre)",
            "libelle_defaut": "Facture vente client",
            "lignes": [
                ("411100", "D", "Client — Total TTC"),
                ("707000", "C", "Ventes HT"),
                ("4367119", "C", "TVA collectée 19 %"),
                ("436782", "C", "Timbre fiscal collecté"),
            ],
        },
        {
            "nom": "Avoir de vente client",
            "libelle_defaut": "Avoir sur vente client",
            "lignes": [
                ("707000", "D", "Avoir ventes HT"),
                ("4367119", "D", "TVA collectée 19 %"),
                ("411100", "C", "Client — Avoir TTC"),
            ],
        },
    ],
    "ACH": [
        {
            "nom": "Facture d'achat (TVA 19 % + Timbre)",
            "libelle_defaut": "Facture achat fournisseur",
            "lignes": [
                ("607000", "D", "Achats HT"),
                ("4366619", "D", "TVA déductible 19 %"),
                ("665400", "D", "Droit de timbre fiscal"),
                ("401100", "C", "Fournisseur — Total TTC"),
            ],
        },
        {
            "nom": "Facture prestations / honoraires (TVA 19 %)",
            "libelle_defaut": "Honoraires / Prestations",
            "lignes": [
                ("622000", "D", "Honoraires HT"),
                ("4366619", "D", "TVA déductible 19 %"),
                ("401100", "C", "Fournisseur — Total TTC"),
            ],
        },
    ],
    "BQ": [
        {
            "nom": "Encaissement client (Banque)",
            "libelle_defaut": "Encaissement virement/chèque client",
            "lignes": [
                ("532000", "D", "Banque — Encaissement"),
                ("411100", "C", "Règlement client"),
            ],
        },
        {
            "nom": "Règlement fournisseur (Banque + RS)",
            "libelle_defaut": "Règlement fournisseur par banque",
            "lignes": [
                ("401100", "D", "Solde facture fournisseur"),
                ("532000", "C", "Banque — Net payé"),
                ("432000", "C", "Retenue à la source"),
            ],
        },
        {
            "nom": "Frais bancaires & commissions",
            "libelle_defaut": "Frais bancaires mensuels",
            "lignes": [
                ("627000", "D", "Services bancaires HT"),
                ("4366619", "D", "TVA déductible 19 %"),
                ("532000", "C", "Prélèvement bancaire TTC"),
            ],
        },
    ],
    "CA": [
        {
            "nom": "Encaissement espèces client",
            "libelle_defaut": "Encaissement espèces",
            "lignes": [
                ("540000", "D", "Caisse — Encaissement"),
                ("411100", "C", "Règlement client espèces"),
            ],
        },
        {
            "nom": "Règlement espèces fournisseur / frais",
            "libelle_defaut": "Décaissement espèces",
            "lignes": [
                ("401100", "D", "Règlement fournisseur"),
                ("540000", "C", "Caisse — Sortie espèces"),
            ],
        },
    ],
    "PAIE": [
        {
            "nom": "Centralisation Paie mensuelle (CNSS + IRPP)",
            "libelle_defaut": "Paie mensuelle",
            "lignes": [
                ("640000", "D", "Salaires bruts"),
                ("647000", "D", "CNSS patronale"),
                ("425000", "C", "Personnel — Net à payer"),
                ("453110", "C", "CNSS (Salariale + Patronale)"),
                ("432000", "C", "État — IRPP & CSS retenus"),
            ],
        },
    ],
    "OD": [
        {
            "nom": "OD standard (2 lignes)",
            "libelle_defaut": "Opération diverse",
            "lignes": [
                ("606000", "D", "Charge / Débit"),
                ("401100", "C", "Contrepartie / Crédit"),
            ],
        },
        {
            "nom": "Dotation aux amortissements",
            "libelle_defaut": "Dotation aux amortissements de l'exercice",
            "lignes": [
                ("681100", "D", "Dotations aux amortissements"),
                ("281000", "C", "Amortissements des immobilisations"),
            ],
        },
        {
            "nom": "Liquidation TVA mensuelle",
            "libelle_defaut": "Liquidation déclaration TVA mensuelle",
            "lignes": [
                ("436710", "D", "Solde TVA collectée"),
                ("436660", "C", "Solde TVA déductible"),
                ("436510", "C", "TVA nette à payer"),
            ],
        },
    ],
    "AN": [
        {
            "nom": "Ouverture / Apport capital",
            "libelle_defaut": "À-nouveaux ouverture exercice",
            "lignes": [
                ("532000", "D", "Solde banque ouverture"),
                ("101000", "C", "Capital social"),
            ],
        },
    ],
}

# Plan Comptable SCE Tunisie de référence (Classes 1 à 7)
PLAN_COMPTABLE_SCE_DEFAUT: list[tuple[str, str, int, str]] = [
    # Classe 1 : Capitaux propres et passifs non courants
    ("101000", "Capital social", 1, "CAPITAUX"),
    ("111000", "Réserve légale", 1, "CAPITAUX"),
    ("118000", "Autres réserves", 1, "CAPITAUX"),
    ("121000", "Résultats reportés", 1, "CAPITAUX"),
    ("131000", "Résultat bénéficiaire de l'exercice", 1, "CAPITAUX"),
    ("135000", "Résultat déficitaire de l'exercice", 1, "CAPITAUX"),
    ("162000", "Emprunts auprès des établissements financiers", 1, "PASSIF"),
    ("165000", "Dépôts et cautionnements reçus", 1, "PASSIF"),
    # Classe 2 : Actifs non courants (Immobilisations)
    ("213000", "Logiciels", 2, "ACTIF"),
    ("221000", "Terrains", 2, "ACTIF"),
    ("222000", "Constructions", 2, "ACTIF"),
    ("223000", "Installations techniques, matériel et outillage", 2, "ACTIF"),
    ("224000", "Matériel de transport", 2, "ACTIF"),
    ("228000", "Autres immobilisations corporelles (Informatique, Mobilier)", 2, "ACTIF"),
    ("261000", "Titres de participation", 2, "ACTIF"),
    ("265000", "Dépôts et cautionnements versés", 2, "ACTIF"),
    ("281000", "Amortissements des immobilisations incorporelles", 2, "ACTIF"),
    ("282000", "Amortissements des immobilisations corporelles", 2, "ACTIF"),
    # Classe 3 : Stocks
    ("310000", "Matières premières et fournitures", 3, "ACTIF"),
    ("355000", "Stocks de produits finis", 3, "ACTIF"),
    ("370000", "Stocks de marchandises", 3, "ACTIF"),
    ("390000", "Provisions pour dépréciation des stocks", 3, "ACTIF"),
    # Classe 4 : Comptes de tiers
    ("401100", "Fournisseurs d'exploitation", 4, "PASSIF"),
    ("404000", "Fournisseurs d'immobilisations", 4, "PASSIF"),
    ("409000", "Fournisseurs débiteurs (Avances & acomptes)", 4, "ACTIF"),
    ("411100", "Clients — Ventes de biens et services", 4, "ACTIF"),
    ("416000", "Clients douteux ou litigieux", 4, "ACTIF"),
    ("419000", "Clients créditeurs (Avances reçues)", 4, "PASSIF"),
    ("425000", "Personnel — Rémunérations dues", 4, "PASSIF"),
    ("432000", "État — Impôts et taxes retenus à la source (IRPP / RS)", 4, "PASSIF"),
    ("434000", "État — Impôt sur les bénéfices (IS / Acomptes)", 4, "PASSIF"),
    ("436510", "TVA à payer", 4, "PASSIF"),
    ("436660", "TVA déductible sur achats et charges", 4, "ACTIF"),
    ("4366607", "TVA déductible 7 %", 4, "ACTIF"),
    ("4366613", "TVA déductible 13 %", 4, "ACTIF"),
    ("4366619", "TVA déductible 19 %", 4, "ACTIF"),
    ("436670", "Crédit de TVA à reporter", 4, "ACTIF"),
    ("436710", "TVA collectée sur ventes", 4, "PASSIF"),
    ("4367107", "TVA collectée 7 %", 4, "PASSIF"),
    ("4367113", "TVA collectée 13 %", 4, "PASSIF"),
    ("4367115", "TVA collectée 15 %", 4, "PASSIF"),
    ("4367119", "TVA collectée 19 %", 4, "PASSIF"),
    ("4367122", "TVA collectée 22,5 %", 4, "PASSIF"),
    ("4367175", "TVA collectée 7,5 %", 4, "PASSIF"),
    ("436781", "FODEC collecté (1 %)", 4, "PASSIF"),
    ("436782", "Droit de timbre fiscal collecté", 4, "PASSIF"),
    ("437000", "Autres impôts, taxes et versements assimilés (TFP, FOPROLOS, TCL)", 4, "PASSIF"),
    ("442000", "Associés — Comptes courants", 4, "PASSIF"),
    ("453110", "CNSS — Cotisations sociales dues", 4, "PASSIF"),
    ("457000", "Autres comptes débiteurs ou créditeurs", 4, "PASSIF"),
    ("491000", "Provisions pour dépréciation des comptes clients", 4, "ACTIF"),
    # Classe 5 : Comptes financiers
    ("531000", "Valeurs à l'encaissement (Chèques & Effets)", 5, "ACTIF"),
    ("532000", "Banques", 5, "ACTIF"),
    ("540000", "Caisse", 5, "ACTIF"),
    # Classe 6 : Comptes de charges
    ("601000", "Achats stockés — Matières premières", 6, "CHARGE"),
    ("603100", "Variation des stocks de matières premières", 6, "CHARGE"),
    ("603700", "Variation des stocks de marchandises", 6, "CHARGE"),
    ("606000", "Achats non stockés (Eau, Électricité, Carburant, Fournitures)", 6, "CHARGE"),
    ("607000", "Achats de marchandises", 6, "CHARGE"),
    ("613000", "Locations et charges locatives", 6, "CHARGE"),
    ("615000", "Entretien et réparations", 6, "CHARGE"),
    ("616000", "Primes d'assurance", 6, "CHARGE"),
    ("622000", "Rémunérations d'intermédiaires et honoraires", 6, "CHARGE"),
    ("626000", "Frais postaux et frais de télécommunications", 6, "CHARGE"),
    ("627000", "Services bancaires et assimilés", 6, "CHARGE"),
    ("640000", "Salaires et compléments de salaires", 6, "CHARGE"),
    ("647000", "Charges sociales légales (CNSS patronale)", 6, "CHARGE"),
    ("651000", "Charges d'intérêts", 6, "CHARGE"),
    ("661000", "Impôts, taxes et versements assimilés sur rémunérations (TFP / FOPROLOS)", 6, "CHARGE"),
    ("661100", "Taxe de Formation Professionnelle (TFP)", 6, "CHARGE"),
    ("661200", "Contribution FOPROLOS", 6, "CHARGE"),
    ("665000", "Autres impôts et taxes (TCL, Droits d'enregistrement)", 6, "CHARGE"),
    ("665400", "Droits de timbre fiscal", 6, "CHARGE"),
    ("681100", "Dotations aux amortissements des immobilisations", 6, "CHARGE"),
    # Classe 7 : Comptes de produits
    ("701000", "Ventes de produits finis", 7, "PRODUIT"),
    ("706000", "Prestations de services", 7, "PRODUIT"),
    ("707000", "Ventes de marchandises (Locales)", 7, "PRODUIT"),
    ("707100", "Ventes à l'exportation", 7, "PRODUIT"),
    ("707200", "Ventes en suspension de TVA", 7, "PRODUIT"),
    ("713500", "Variation des stocks de produits finis", 7, "PRODUIT"),
    ("732000", "Revenus des immeubles non affectés (Loyers produits)", 7, "PRODUIT"),
    ("750000", "Produits financiers", 7, "PRODUIT"),
]


def _default_label_for_compte(numero: str) -> str:
    for num, lbl, _cl, _nat in PLAN_COMPTABLE_SCE_DEFAUT:
        if num == numero:
            return lbl
    return f"Compte {numero}"


def init_plan_comptable_societe(session: Any, societe_id: int) -> int:
    """Initialise le Plan Comptable SCE Tunisien pour une société (sans doublon). Retourne le nombre de comptes créés."""
    from models import CompteComptable
    existants: set[str] = {
        str(r[0]) for r in session.query(CompteComptable.numero).filter_by(societe_id=societe_id).all()
    }
    created = 0
    for numero, libelle, classe, nature in PLAN_COMPTABLE_SCE_DEFAUT:
        if numero not in existants:
            session.add(CompteComptable(
                societe_id=societe_id,
                numero=numero,
                libelle=libelle,
                classe=classe,
                nature=nature,
                actif=True,
            ))
            created += 1
    session.flush()
    return created


def est_exercice_cloture(session: Any, societe_id: int, exercice: int) -> bool:
    """Retourne True si l'exercice comptable est clôturé pour cette société."""
    from models import ClotureComptable
    return (
        session.query(ClotureComptable.id)
        .filter_by(societe_id=societe_id, exercice=exercice)
        .first()
        is not None
    )


def _assert_exercice_ouvert(session: Any, societe_id: int, exercice: int) -> None:
    if est_exercice_cloture(session, societe_id, exercice):
        raise ValueError(
            f"L'exercice {exercice} est clôturé — toute création, modification ou suppression est interdite."
        )


def creer_ecriture_equilibree(
    session: Any,
    societe_id: int,
    exercice: int,
    journal_code: str,
    date_ecriture: str,
    libelle: str,
    lignes: list[dict[str, Any]],
    numero_piece: str = "",
    source_type: str = "MANUEL",
    source_id: Optional[int] = None,
    statut: str = "VALIDE",
) -> Any:
    """Crée une écriture comptable en vérifiant strictement l'équilibre Débit == Crédit (tolérance 0.005 DT)."""
    from models import EcritureComptable, LigneEcritureComptable

    _assert_exercice_ouvert(session, societe_id, exercice)

    clean_lignes: list[dict[str, Any]] = []
    tot_d = 0.0
    tot_c = 0.0
    for lg in (lignes or []):
        cpt = str(lg.get("compte_numero") or "").strip()
        d = round(max(0.0, float(lg.get("debit") or 0.0)), 3)
        c = round(max(0.0, float(lg.get("credit") or 0.0)), 3)
        if not cpt or (d <= 0.0005 and c <= 0.0005):
            continue
        tot_d = round(tot_d + d, 3)
        tot_c = round(tot_c + c, 3)
        clean_lignes.append({
            "compte_numero": cpt,
            "compte_libelle": str(lg.get("compte_libelle") or _default_label_for_compte(cpt)),
            "tiers_nom": str(lg.get("tiers_nom") or "").strip() or None,
            "libelle": str(lg.get("libelle") or libelle).strip(),
            "debit": d,
            "credit": c,
        })

    if len(clean_lignes) < 2:
        raise ValueError("Une écriture comptable doit contenir au moins 2 lignes non nulles.")
    if abs(tot_d - tot_c) > 0.005:
        raise ValueError(f"Écriture déséquilibrée : Total Débit ({tot_d:.3f} DT) ≠ Total Crédit ({tot_c:.3f} DT).")

    ecr = EcritureComptable(
        societe_id=societe_id,
        exercice=exercice,
        journal_code=(journal_code or "OD").strip().upper()[:12],
        numero_piece=(numero_piece or "").strip() or None,
        date_ecriture=str(date_ecriture or f"{exercice}-01-01")[:10],
        libelle=(libelle or "Écriture comptable").strip()[:300],
        source_type=(source_type or "MANUEL").strip().upper(),
        source_id=source_id,
        statut=(statut or "VALIDE").strip().upper(),
    )
    session.add(ecr)
    session.flush()
    for lg in clean_lignes:
        session.add(LigneEcritureComptable(
            ecriture_id=ecr.id,
            societe_id=societe_id,
            **lg,
        ))
    session.flush()
    return ecr


def modifier_ecriture_brouillon(
    session: Any,
    societe_id: int,
    ecriture_id: int,
    journal_code: str,
    date_ecriture: str,
    libelle: str,
    lignes: list[dict[str, Any]],
    numero_piece: str = "",
) -> Any:
    """Modifie une écriture en statut BROUILLON (refuse si VALIDE ou exercice clôturé)."""
    from models import EcritureComptable, LigneEcritureComptable

    ecr: Any = (
        session.query(EcritureComptable)
        .filter_by(id=ecriture_id, societe_id=societe_id)
        .first()
    )
    if ecr is None:
        raise ValueError("Écriture comptable introuvable.")
    _assert_exercice_ouvert(session, societe_id, int(ecr.exercice))
    if str(ecr.statut or "").upper() != "BROUILLON":
        raise ValueError(
            "Seule une écriture en statut BROUILLON peut être modifiée. "
            "Pour une écriture validée, utilisez l'extourne (contre-passation)."
        )

    clean_lignes: list[dict[str, Any]] = []
    tot_d = 0.0
    tot_c = 0.0
    for lg in (lignes or []):
        cpt = str(lg.get("compte_numero") or "").strip()
        d = round(max(0.0, float(lg.get("debit") or 0.0)), 3)
        c = round(max(0.0, float(lg.get("credit") or 0.0)), 3)
        if not cpt or (d <= 0.0005 and c <= 0.0005):
            continue
        tot_d = round(tot_d + d, 3)
        tot_c = round(tot_c + c, 3)
        clean_lignes.append({
            "compte_numero": cpt,
            "compte_libelle": str(lg.get("compte_libelle") or _default_label_for_compte(cpt)),
            "tiers_nom": str(lg.get("tiers_nom") or "").strip() or None,
            "libelle": str(lg.get("libelle") or libelle).strip(),
            "debit": d,
            "credit": c,
        })
    if len(clean_lignes) < 2:
        raise ValueError("Une écriture comptable doit contenir au moins 2 lignes non nulles.")
    if abs(tot_d - tot_c) > 0.005:
        raise ValueError(f"Écriture déséquilibrée : Total Débit ({tot_d:.3f} DT) ≠ Total Crédit ({tot_c:.3f} DT).")

    ecr.journal_code = (journal_code or "OD").strip().upper()[:12]
    ecr.numero_piece = (numero_piece or "").strip() or None
    ecr.date_ecriture = (date_ecriture or f"{int(ecr.exercice)}-01-01")[:10]
    ecr.libelle = (libelle or "Écriture comptable").strip()[:300]

    session.query(LigneEcritureComptable).filter_by(ecriture_id=ecr.id).delete()
    session.flush()
    for lg in clean_lignes:
        session.add(LigneEcritureComptable(ecriture_id=ecr.id, societe_id=societe_id, **lg))
    session.flush()
    return ecr


def valider_ecriture(session: Any, societe_id: int, ecriture_id: int) -> Any:
    """Passe une écriture de BROUILLON à VALIDE (irréversible hors extourne)."""
    from models import EcritureComptable

    ecr: Any = (
        session.query(EcritureComptable)
        .filter_by(id=ecriture_id, societe_id=societe_id)
        .first()
    )
    if ecr is None:
        raise ValueError("Écriture comptable introuvable.")
    _assert_exercice_ouvert(session, societe_id, int(ecr.exercice))
    ecr.statut = "VALIDE"
    session.flush()
    return ecr


def extourner_ecriture(
    session: Any,
    societe_id: int,
    ecriture_id: int,
    date_extourne: Optional[str] = None,
) -> Any:
    """Crée une écriture de contre-passation (extourne) inversant Débit ↔ Crédit sans supprimer l'originale."""
    from models import EcritureComptable

    ecr: Any = (
        session.query(EcritureComptable)
        .filter_by(id=ecriture_id, societe_id=societe_id)
        .first()
    )
    if ecr is None:
        raise ValueError("Écriture comptable introuvable.")
    ex_orig = int(ecr.exercice)
    dt_ext = (date_extourne or str(ecr.date_ecriture or f"{ex_orig}-12-31"))[:10]
    try:
        ex_ext = int(dt_ext[:4])
    except (ValueError, TypeError):
        ex_ext = ex_orig
    _assert_exercice_ouvert(session, societe_id, ex_ext)

    lignes_inv: list[dict[str, Any]] = []
    for lg in (ecr.lignes or []):
        lignes_inv.append({
            "compte_numero": str(lg.compte_numero),
            "compte_libelle": str(lg.compte_libelle or ""),
            "tiers_nom": str(lg.tiers_nom or "") or None,
            "libelle": f"Extourne — {lg.libelle or ecr.libelle}",
            "debit": round(float(lg.credit or 0.0), 3),
            "credit": round(float(lg.debit or 0.0), 3),
        })
    piece = f"EXT-{ecr.numero_piece or ecr.id}"
    return creer_ecriture_equilibree(
        session=session,
        societe_id=societe_id,
        exercice=ex_ext,
        journal_code="OD",
        date_ecriture=dt_ext,
        libelle=f"Extourne ({ecr.journal_code}) : {ecr.libelle}",
        lignes=lignes_inv,
        numero_piece=piece,
        source_type="EXTOURNE",
        source_id=int(ecr.id),
        statut="VALIDE",
    )


def _parse_iso_date_safe(val: Any) -> Optional[date]:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _calculer_dotation_immo_exercice(immo: Any, exercice: int) -> float:
    """Dotation linéaire prorata temporis au jour près (identique à immobilisations_dialog_qt, sans dépendance Qt)."""
    if not bool(getattr(immo, "is_actif", True)):
        return 0.0
    vo = max(0.0, float(getattr(immo, "valeur_origine", 0.0) or 0.0))
    taux = max(0.0, float(getattr(immo, "taux_amortissement", 0.0) or 0.0))
    d_acq = _parse_iso_date_safe(getattr(immo, "date_acquisition", None))
    d_ces = _parse_iso_date_safe(getattr(immo, "date_cession", None))
    if vo <= 0.005 or taux <= 0.0 or d_acq is None:
        return 0.0
    deb_ex = date(exercice, 1, 1)
    fin_ex = date(exercice, 12, 31)
    if d_acq > fin_ex or (d_ces is not None and d_ces < deb_ex):
        return 0.0

    annuite_pleine = vo * (taux / 100.0)
    amort_ant = 0.0
    if d_acq < deb_ex:
        fin_ant = min(d_ces, date(exercice - 1, 12, 31)) if d_ces else date(exercice - 1, 12, 31)
        if fin_ant >= d_acq:
            for y in range(d_acq.year, fin_ant.year + 1):
                y_deb = max(d_acq, date(y, 1, 1))
                y_fin = min(fin_ant, date(y, 12, 31))
                if y_fin >= y_deb:
                    j_y = (date(y, 12, 31) - date(y, 1, 1)).days + 1
                    amort_ant += annuite_pleine * (((y_fin - y_deb).days + 1) / j_y)
    amort_ant = min(vo, round(amort_ant, 3))

    ex_start = max(d_acq, deb_ex)
    ex_end = min(d_ces, fin_ex) if d_ces else fin_ex
    if ex_end < ex_start:
        return 0.0
    jours_an = (fin_ex - deb_ex).days + 1
    dot_brute = round(annuite_pleine * (((ex_end - ex_start).days + 1) / jours_an), 3)
    reste = max(0.0, round(vo - amort_ant, 3))
    return min(dot_brute, reste)


def _compte_tresorerie_pour_mode(mode_paiement: Any) -> str:
    m = str(mode_paiement or "").strip().lower()
    if "esp" in m or "caisse" in m:
        return "540000"
    return "532000"


def _compte_pour_charge_diverse(type_flux: str, categorie: str) -> str:
    tf = (type_flux or "").strip().upper()
    cat = (categorie or "").strip().lower()
    if tf == "PRODUIT":
        return "750000"
    if tf == "CHARGE_FINANCIERE" or "intérêt" in cat or "interet" in cat or "agios" in cat:
        return "651000"
    if "assur" in cat:
        return "616000"
    if "entret" in cat or "répar" in cat or "repar" in cat:
        return "615000"
    if "honor" in cat or "avocat" in cat or "expert" in cat or "huissier" in cat:
        return "622000"
    if "télécom" in cat or "telecom" in cat or "post" in cat or "internet" in cat:
        return "626000"
    if "banq" in cat or "commission" in cat:
        return "627000"
    if "loyer" in cat or "locat" in cat:
        return "613000"
    if "impôt" in cat or "impot" in cat or "taxe" in cat or "amende" in cat:
        return "665000"
    return "606000"


def synchroniser_ecritures_exercice(
    session: Any,
    societe_id: int,
    exercice: int,
    force_rebuild: bool = False,
) -> dict[str, int]:
    """Génère automatiquement (idempotent, détaillé) les écritures comptables SCE d'un exercice depuis :
      • Factures de Vente (`VTE`) : TVA ventilée par taux (19/13/7/7.5/15/22.5 %), Export/Suspension, FODEC, Timbre
      • Factures d'Achat (`ACH`) : TVA déductible ventilée par taux (19/13/7 %), TVA non déductible en coût, Timbre
      • Règlements Ventes & Achats (`BQ`/`CA`) : respect strict du cut-off `date_paiement` + RS via `RetenueDetail` (`432000`)
      • Paie mensuelle (`PAIE`) : détail nominatif par salarié (`425000`) + CNSS (`453110`) + IRPP/CSS (`432000`)
      • Déclarations Mensuelles DGI (`OD`) : liquidation TVA (`436710`/`436660`/`436510`/`436670`), TFP (`661100`), FOPROLOS (`661200`), TCL (`665000`)
      • Loyers Charges & Produits (`EcheanceLoyer`) sans double comptage avec FactureVente
      • Charges & Produits Divers (`ChargeDiverse`)
      • Immobilisations : acquisitions (`21`/`22` vs `404000`) + dotations prorata temporis (`681100` vs `281000`/`282000`)
    Si `force_rebuild=True`, reconstruit toutes les écritures automatiques de l'exercice en préservant `MANUEL`, `EXTOURNE` et `A_NOUVEAUX`.
    """
    from models import (
        ChargeDiverse,
        DeclarationMensuelle,
        EcheanceLoyer,
        EcritureComptable,
        FactureAchat,
        FactureVente,
        Immobilisation,
        PaieMensuelle,
        RetenueDetail,
    )

    _assert_exercice_ouvert(session, societe_id, exercice)
    init_plan_comptable_societe(session, societe_id)

    if force_rebuild:
        auto_ecrs: list[Any] = (
            session.query(EcritureComptable)
            .filter(
                EcritureComptable.societe_id == societe_id,
                EcritureComptable.exercice == exercice,
                ~EcritureComptable.source_type.in_(("MANUEL", "EXTOURNE", "A_NOUVEAUX")),
            )
            .all()
        )
        for ae in auto_ecrs:
            session.delete(ae)
        session.flush()

    already: set[tuple[str, int]] = {
        (str(r[0]), int(r[1]))
        for r in session.query(EcritureComptable.source_type, EcritureComptable.source_id)
        .filter(
            EcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            EcritureComptable.source_id.isnot(None),
        )
        .all()
    }

    nb_vte = nb_ach = nb_reg = nb_paie = nb_dgi = nb_loy = nb_chg = nb_acq = nb_amort = 0
    dt_start = datetime(exercice, 1, 1, 0, 0, 0)
    dt_next = datetime(exercice + 1, 1, 1, 0, 0, 0)

    # 1. Factures de vente (TVA ventilée par taux + Export/Suspension + FODEC + Timbre)
    fvs: list[Any] = (
        session.query(FactureVente)
        .filter(
            FactureVente.societe_id == societe_id,
            FactureVente.date_facture >= dt_start,
            FactureVente.date_facture < dt_next,
        )
        .all()
    )
    for fv in fvs:
        is_avoir = str(getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        cli = str(getattr(fv, "client", None) or "Client")
        num = str(getattr(fv, "facture_numero", None) or f"FV-{fv.id}")
        dt_s = fv.date_facture.strftime("%Y-%m-%d") if fv.date_facture else f"{exercice}-01-01"

        if ("FACTURE_VENTE", int(fv.id)) not in already:
            ht_tot = round(abs(float(getattr(fv, "total_ht", 0.0) or 0.0)), 3)
            tv_mode = str(getattr(fv, "type_vente", "normal") or "normal").strip().lower()
            base_sp = round(abs(float(getattr(fv, "base_vente_sp", 0.0) or 0.0)), 3)
            ht_exp = round(abs(float(getattr(fv, "ventes_export", 0.0) or 0.0)), 3)
            ht_susp = round(abs(float(getattr(fv, "ventes_suspens", 0.0) or 0.0)), 3)
            if tv_mode in ("export", "quai"):
                ht_exp = max(ht_exp, base_sp if base_sp > 0.005 else ht_tot)
            elif tv_mode == "suspension":
                ht_susp = max(ht_susp, base_sp if base_sp > 0.005 else ht_tot)
            ht_loc = round(max(0.0, ht_tot - ht_exp - ht_susp), 3)

            tva_map = [
                ("4367119", round(abs(float(getattr(fv, "tva_19", 0.0) or 0.0)), 3)),
                ("4367113", round(abs(float(getattr(fv, "tva_13", 0.0) or 0.0)), 3)),
                ("4367107", round(abs(float(getattr(fv, "tva_7", 0.0) or 0.0)), 3)),
                ("4367175", round(abs(float(getattr(fv, "tva_7_5", 0.0) or 0.0)), 3)),
                ("4367115", round(abs(float(getattr(fv, "tva_15", 0.0) or 0.0)), 3)),
                ("4367122", round(abs(float(getattr(fv, "tva_22_5", 0.0) or 0.0)), 3)),
            ]
            sum_tva_det = round(sum(v for _, v in tva_map), 3)
            tva_tot = round(abs(float(getattr(fv, "total_tva", 0.0) or 0.0)), 3)
            if sum_tva_det <= 0.005 and tva_tot > 0.005:
                tva_map = [("436710", tva_tot)]
                sum_tva_det = tva_tot
            elif abs(tva_tot - sum_tva_det) > 0.005 and tva_tot > sum_tva_det:
                tva_map.append(("436710", round(tva_tot - sum_tva_det, 3)))
                sum_tva_det = tva_tot

            fodec = round(abs(float(getattr(fv, "fodec", 0.0) or 0.0)), 3)
            timbre = round(abs(float(getattr(fv, "timbre", 0.0) or 0.0)), 3)
            ttc = round(ht_loc + ht_exp + ht_susp + sum_tva_det + fodec + timbre, 3)

            if ttc > 0.005:
                lib = f"{'Avoir' if is_avoir else 'Facture'} vente {num} — {cli}"
                lignes: list[dict[str, Any]] = []
                if not is_avoir:
                    lignes.append({"compte_numero": "411100", "tiers_nom": cli, "debit": ttc, "credit": 0.0})
                    if ht_loc > 0.005:
                        lignes.append({"compte_numero": "707000", "debit": 0.0, "credit": ht_loc})
                    if ht_exp > 0.005:
                        lignes.append({"compte_numero": "707100", "debit": 0.0, "credit": ht_exp})
                    if ht_susp > 0.005:
                        lignes.append({"compte_numero": "707200", "debit": 0.0, "credit": ht_susp})
                    for cpt_t, m_t in tva_map:
                        if m_t > 0.005:
                            lignes.append({"compte_numero": cpt_t, "debit": 0.0, "credit": m_t})
                    if fodec > 0.005:
                        lignes.append({"compte_numero": "436781", "debit": 0.0, "credit": fodec})
                    if timbre > 0.005:
                        lignes.append({"compte_numero": "436782", "debit": 0.0, "credit": timbre})
                else:
                    lignes.append({"compte_numero": "411100", "tiers_nom": cli, "debit": 0.0, "credit": ttc})
                    if ht_loc > 0.005:
                        lignes.append({"compte_numero": "707000", "debit": ht_loc, "credit": 0.0})
                    if ht_exp > 0.005:
                        lignes.append({"compte_numero": "707100", "debit": ht_exp, "credit": 0.0})
                    if ht_susp > 0.005:
                        lignes.append({"compte_numero": "707200", "debit": ht_susp, "credit": 0.0})
                    for cpt_t, m_t in tva_map:
                        if m_t > 0.005:
                            lignes.append({"compte_numero": cpt_t, "debit": m_t, "credit": 0.0})
                    if fodec > 0.005:
                        lignes.append({"compte_numero": "436781", "debit": fodec, "credit": 0.0})
                    if timbre > 0.005:
                        lignes.append({"compte_numero": "436782", "debit": timbre, "credit": 0.0})
                creer_ecriture_equilibree(
                    session, societe_id, exercice, "VTE", dt_s, lib, lignes,
                    numero_piece=num, source_type="FACTURE_VENTE", source_id=int(fv.id),
                )
                already.add(("FACTURE_VENTE", int(fv.id)))
                nb_vte += 1

    # 1b. Règlements encaissés sur factures de vente (cut-off strict sur date_paiement de l'exercice)
    fvs_paid: list[Any] = (
        session.query(FactureVente)
        .filter(
            FactureVente.societe_id == societe_id,
            FactureVente.montant_paye > 0.005,
        )
        .all()
    )
    for fv in fvs_paid:
        is_avoir = str(getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        if is_avoir or ("REGLEMENT_VENTE", int(fv.id)) in already:
            continue
        d_pay_obj = _parse_iso_date_safe(getattr(fv, "date_paiement", None))
        d_fac_obj = _parse_iso_date_safe(getattr(fv, "date_facture", None))
        d_eff = d_pay_obj or d_fac_obj
        if d_eff is None or d_eff.year != exercice:
            continue
        paye_fv = round(abs(float(getattr(fv, "montant_paye", 0.0) or 0.0)), 3)
        if paye_fv <= 0.005:
            continue
        cli = str(getattr(fv, "client", None) or "Client")
        num = str(getattr(fv, "facture_numero", None) or f"FV-{fv.id}")
        cpt_tr = _compte_tresorerie_pour_mode(getattr(fv, "mode_paiement", None))
        jnl_tr = "CA" if cpt_tr == "540000" else "BQ"
        creer_ecriture_equilibree(
            session, societe_id, exercice, jnl_tr, d_eff.isoformat(),
            f"Encaissement client {cli} — Facture {num}",
            [
                {"compte_numero": cpt_tr, "debit": paye_fv, "credit": 0.0},
                {"compte_numero": "411100", "tiers_nom": cli, "debit": 0.0, "credit": paye_fv},
            ],
            numero_piece=f"REG-{num}", source_type="REGLEMENT_VENTE", source_id=int(fv.id),
        )
        already.add(("REGLEMENT_VENTE", int(fv.id)))
        nb_reg += 1

    # 2. Factures d'achat (TVA ventilée par taux + TVA non déductible en coût + Timbre)
    fas: list[Any] = (
        session.query(FactureAchat)
        .filter(
            FactureAchat.societe_id == societe_id,
            FactureAchat.date_facture >= dt_start,
            FactureAchat.date_facture < dt_next,
        )
        .all()
    )
    for fa in fas:
        is_avoir = str(getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        frn = str(getattr(fa, "fournisseur", None) or "Fournisseur")
        num = str(getattr(fa, "facture_numero", None) or f"FA-{fa.id}")
        dt_s = fa.date_facture.strftime("%Y-%m-%d") if fa.date_facture else f"{exercice}-01-01"

        if ("FACTURE_ACHAT", int(fa.id)) not in already:
            ht = round(abs(float(getattr(fa, "total_ht", 0.0) or 0.0)), 3)
            t19 = round(abs(float(getattr(fa, "tva_19", 0.0) or 0.0)), 3)
            t13 = round(abs(float(getattr(fa, "tva_13", 0.0) or 0.0)), 3)
            t7 = round(abs(float(getattr(fa, "tva_7", 0.0) or 0.0)), 3)
            tva_non_ded = 0.0
            tva_ded_map: list[tuple[str, float]] = []
            for cpt_t, m_t, nd_attr in (
                ("4366619", t19, "tva_19_non_ded"),
                ("4366613", t13, "tva_13_non_ded"),
                ("4366607", t7, "tva_7_non_ded"),
            ):
                if m_t > 0.005:
                    if bool(getattr(fa, nd_attr, False)):
                        tva_non_ded = round(tva_non_ded + m_t, 3)
                    else:
                        tva_ded_map.append((cpt_t, m_t))
            sum_tva_det = round(sum(v for _, v in tva_ded_map) + tva_non_ded, 3)
            tva_tot = round(abs(float(getattr(fa, "total_tva", 0.0) or 0.0)), 3)
            if sum_tva_det <= 0.005 and tva_tot > 0.005:
                tva_ded_map = [("436660", tva_tot)]
                sum_tva_det = tva_tot
            elif tva_tot > sum_tva_det + 0.005:
                tva_ded_map.append(("436660", round(tva_tot - sum_tva_det, 3)))
                sum_tva_det = tva_tot

            ht_charge = round(ht + tva_non_ded, 3)
            timbre = round(abs(float(getattr(fa, "timbre", 0.0) or 0.0)), 3)
            ttc = round(ht_charge + sum(v for _, v in tva_ded_map) + timbre, 3)

            if ttc > 0.005:
                lib = f"{'Avoir' if is_avoir else 'Facture'} achat {num} — {frn}"
                lignes_a: list[dict[str, Any]] = []
                if not is_avoir:
                    if ht_charge > 0.005:
                        lignes_a.append({"compte_numero": "607000", "debit": ht_charge, "credit": 0.0})
                    for cpt_t, m_t in tva_ded_map:
                        if m_t > 0.005:
                            lignes_a.append({"compte_numero": cpt_t, "debit": m_t, "credit": 0.0})
                    if timbre > 0.005:
                        lignes_a.append({"compte_numero": "665400", "debit": timbre, "credit": 0.0})
                    lignes_a.append({"compte_numero": "401100", "tiers_nom": frn, "debit": 0.0, "credit": ttc})
                else:
                    if ht_charge > 0.005:
                        lignes_a.append({"compte_numero": "607000", "debit": 0.0, "credit": ht_charge})
                    for cpt_t, m_t in tva_ded_map:
                        if m_t > 0.005:
                            lignes_a.append({"compte_numero": cpt_t, "debit": 0.0, "credit": m_t})
                    if timbre > 0.005:
                        lignes_a.append({"compte_numero": "665400", "debit": 0.0, "credit": timbre})
                    lignes_a.append({"compte_numero": "401100", "tiers_nom": frn, "debit": ttc, "credit": 0.0})
                creer_ecriture_equilibree(
                    session, societe_id, exercice, "ACH", dt_s, lib, lignes_a,
                    numero_piece=num, source_type="FACTURE_ACHAT", source_id=int(fa.id),
                )
                already.add(("FACTURE_ACHAT", int(fa.id)))
                nb_ach += 1

    # 2b. Règlements fournisseurs (cut-off strict sur date_paiement + RS réelle via RetenueDetail)
    fas_paid: list[Any] = (
        session.query(FactureAchat)
        .filter(
            FactureAchat.societe_id == societe_id,
            FactureAchat.montant_paye > 0.005,
        )
        .all()
    )
    rs_by_fa: dict[int, float] = {}
    rs_by_id: dict[int, float] = {}
    if fas_paid:
        fa_ids = [int(x.id) for x in fas_paid]
        rd_ids = [int(x.retenue_detail_id) for x in fas_paid if getattr(x, "retenue_detail_id", None)]
        for rd in session.query(RetenueDetail).filter(RetenueDetail.facture_achat_id.in_(fa_ids)).all():
            if rd.facture_achat_id is not None:
                rs_by_fa[int(rd.facture_achat_id)] = round(
                    rs_by_fa.get(int(rd.facture_achat_id), 0.0) + abs(float(rd.montant_retenue or 0.0)), 3
                )
        if rd_ids:
            for rd in session.query(RetenueDetail).filter(RetenueDetail.id.in_(rd_ids)).all():
                rs_by_id[int(rd.id)] = round(abs(float(rd.montant_retenue or 0.0)), 3)

    for fa in fas_paid:
        is_avoir = str(getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        if is_avoir or ("REGLEMENT_ACHAT", int(fa.id)) in already:
            continue
        d_pay_obj = _parse_iso_date_safe(getattr(fa, "date_paiement", None))
        d_fac_obj = _parse_iso_date_safe(getattr(fa, "date_facture", None))
        d_eff = d_pay_obj or d_fac_obj
        if d_eff is None or d_eff.year != exercice:
            continue
        paye_fa = round(abs(float(getattr(fa, "montant_paye", 0.0) or 0.0)), 3)
        if paye_fa <= 0.005:
            continue
        frn = str(getattr(fa, "fournisseur", None) or "Fournisseur")
        num = str(getattr(fa, "facture_numero", None) or f"FA-{fa.id}")
        cpt_tr = _compte_tresorerie_pour_mode(getattr(fa, "mode_paiement", None))
        jnl_tr = "CA" if cpt_tr == "540000" else "BQ"
        rs_fa = rs_by_fa.get(int(fa.id), 0.0)
        if rs_fa <= 0.005 and getattr(fa, "retenue_detail_id", None):
            rs_fa = rs_by_id.get(int(fa.retenue_detail_id), 0.0)
        if rs_fa <= 0.005:
            rs_fa = round(abs(float(getattr(fa, "montant_rs", 0.0) or 0.0)), 3)
        rs_eff = min(rs_fa, paye_fa) if rs_fa > 0.005 else 0.0
        net_tr = round(paye_fa - rs_eff, 3)
        l_reg: list[dict[str, Any]] = [{"compte_numero": "401100", "tiers_nom": frn, "debit": paye_fa, "credit": 0.0}]
        if net_tr > 0.005:
            l_reg.append({"compte_numero": cpt_tr, "debit": 0.0, "credit": net_tr})
        if rs_eff > 0.005:
            l_reg.append({"compte_numero": "432000", "tiers_nom": frn, "debit": 0.0, "credit": rs_eff})
        creer_ecriture_equilibree(
            session, societe_id, exercice, jnl_tr, d_eff.isoformat(),
            f"Règlement fournisseur {frn} — Facture {num}",
            l_reg, numero_piece=f"REG-{num}", source_type="REGLEMENT_ACHAT", source_id=int(fa.id),
        )
        already.add(("REGLEMENT_ACHAT", int(fa.id)))
        nb_reg += 1

    # 3. Paie mensuelle détaillée + 3b. Déclarations Mensuelles DGI (TVA, TFP, FOPROLOS, TCL)
    decls: list[Any] = (
        session.query(DeclarationMensuelle)
        .filter_by(societe_id=societe_id, annee=exercice)
        .all()
    )
    for decl in decls:
        mois_d = max(1, min(12, int(decl.mois or 1)))
        last_day = calendar.monthrange(exercice, mois_d)[1]
        dt_fin_mois = f"{exercice:04d}-{mois_d:02d}-{last_day:02d}"

        # 3a. Paie mensuelle
        if ("PAIE", int(decl.id)) not in already:
            lps: list[Any] = session.query(PaieMensuelle).filter_by(declaration_id=decl.id).all()
            if lps:
                brut = round(sum(float(getattr(lp, "salaire_brut", 0.0) or 0.0) for lp in lps), 3)
                cnss_sal = round(sum(float(getattr(lp, "retenue_cnss", 0.0) or 0.0) for lp in lps), 3)
                cnss_pat = round(sum(float(getattr(lp, "cnss_patronale", 0.0) or 0.0) for lp in lps), 3)
                irpp = round(sum(float(getattr(lp, "rs_irpp", 0.0) or 0.0) + float(getattr(lp, "css_salarie", 0.0) or 0.0) for lp in lps), 3)
                if brut > 0.005:
                    lignes_p: list[dict[str, Any]] = [{"compte_numero": "640000", "debit": brut, "credit": 0.0}]
                    if cnss_pat > 0.005:
                        lignes_p.append({"compte_numero": "647000", "debit": cnss_pat, "credit": 0.0})
                    tot_net_sal = 0.0
                    for lp in lps:
                        b_i = round(float(getattr(lp, "salaire_brut", 0.0) or 0.0), 3)
                        c_i = round(float(getattr(lp, "retenue_cnss", 0.0) or 0.0), 3)
                        r_i = round(float(getattr(lp, "rs_irpp", 0.0) or 0.0) + float(getattr(lp, "css_salarie", 0.0) or 0.0), 3)
                        net_i = round(max(0.0, b_i - c_i - r_i), 3)
                        if net_i > 0.005:
                            nom_s = str(getattr(lp, "salarie_nom", None) or "Salarié")
                            lignes_p.append({
                                "compte_numero": "425000", "tiers_nom": nom_s,
                                "libelle": f"Salaire net {mois_d:02d}/{exercice} — {nom_s}",
                                "debit": 0.0, "credit": net_i,
                            })
                            tot_net_sal = round(tot_net_sal + net_i, 3)
                    cnss_tot = round(cnss_sal + cnss_pat, 3)
                    if cnss_tot > 0.005:
                        lignes_p.append({"compte_numero": "453110", "debit": 0.0, "credit": cnss_tot})
                    if irpp > 0.005:
                        lignes_p.append({"compte_numero": "432000", "debit": 0.0, "credit": irpp})
                    ecart_p = round((brut + cnss_pat) - (tot_net_sal + cnss_tot + irpp), 3)
                    if abs(ecart_p) > 0.0005 and abs(ecart_p) <= 0.05:
                        if ecart_p > 0:
                            lignes_p.append({"compte_numero": "425000", "debit": 0.0, "credit": ecart_p})
                        else:
                            lignes_p.append({"compte_numero": "640000", "debit": abs(ecart_p), "credit": 0.0})
                    creer_ecriture_equilibree(
                        session, societe_id, exercice, "PAIE", dt_fin_mois,
                        f"Paie détaillée {mois_d:02d}/{exercice} ({len(lps)} salarié(s))",
                        lignes_p, numero_piece=f"PAIE-{exercice}-{mois_d:02d}",
                        source_type="PAIE", source_id=int(decl.id),
                    )
                    already.add(("PAIE", int(decl.id)))
                    nb_paie += 1

        # 3b. Déclaration Mensuelle DGI (hors annulées/rejetées)
        st_raw = getattr(decl, "statut", None)
        st_decl = str(getattr(st_raw, "value", st_raw) or "").strip().lower()
        if "annul" in st_decl or "rejet" in st_decl:
            continue

        # OD Liquidation TVA mensuelle
        tva_obj = getattr(decl, "tva", None)
        if tva_obj is not None and ("DECL_TVA", int(decl.id)) not in already:
            t_coll = round(max(0.0, float(getattr(tva_obj, "total_tva_collectee", 0.0) or 0.0)), 3)
            t_ded = round(max(0.0, float(getattr(tva_obj, "total_tva_deductible", 0.0) or 0.0)), 3)
            t_rep = round(max(0.0, float(getattr(tva_obj, "report_mois_precedent", 0.0) or 0.0)), 3)
            if t_coll > 0.005 or t_ded > 0.005:
                solde_tva = round(t_coll - t_ded - t_rep, 3)
                l_tva: list[dict[str, Any]] = []
                if t_coll > 0.005:
                    l_tva.append({"compte_numero": "436710", "libelle": f"TVA collectée {mois_d:02d}/{exercice}", "debit": t_coll, "credit": 0.0})
                if t_ded > 0.005:
                    l_tva.append({"compte_numero": "436660", "libelle": f"TVA déductible {mois_d:02d}/{exercice}", "debit": 0.0, "credit": t_ded})
                if t_rep > 0.005:
                    l_tva.append({"compte_numero": "436670", "libelle": f"Imputation report crédit TVA M-1", "debit": 0.0, "credit": t_rep})
                if solde_tva > 0.005:
                    l_tva.append({"compte_numero": "436510", "libelle": f"TVA nette à payer {mois_d:02d}/{exercice}", "debit": 0.0, "credit": solde_tva})
                elif solde_tva < -0.005:
                    l_tva.append({"compte_numero": "436670", "libelle": f"Crédit TVA à reporter {mois_d:02d}/{exercice}", "debit": abs(solde_tva), "credit": 0.0})
                if len(l_tva) >= 2:
                    creer_ecriture_equilibree(
                        session, societe_id, exercice, "OD", dt_fin_mois,
                        f"Liquidation TVA mensuelle {mois_d:02d}/{exercice}",
                        l_tva, numero_piece=f"TVA-{exercice}-{mois_d:02d}",
                        source_type="DECL_TVA", source_id=int(decl.id),
                    )
                    already.add(("DECL_TVA", int(decl.id)))
                    nb_dgi += 1

        # OD Taxes sur salaires & locales (TFP, FOPROLOS, TCL)
        if ("DECL_TAXES", int(decl.id)) not in already:
            tfp_obj = getattr(decl, "tfp", None)
            fop_obj = getattr(decl, "foprolos", None)
            tm_obj = getattr(decl, "taxes_municipales", None)
            m_tfp = 0.0
            if tfp_obj is not None and not bool(getattr(tfp_obj, "societe_exoneree", False)):
                m_tfp = round(max(0.0, float(getattr(tfp_obj, "reste_a_payer", None) or getattr(tfp_obj, "taxe_due", 0.0) or 0.0)), 3)
            m_fop = round(max(0.0, float(getattr(fop_obj, "contribution_due", 0.0) or 0.0)), 3) if fop_obj is not None else 0.0
            m_tcl = 0.0
            if tm_obj is not None:
                m_tcl = round(max(0.0, float(getattr(tm_obj, "total_municipal", None) or getattr(tm_obj, "tcl_taxe_due", 0.0) or 0.0)), 3)
            tot_taxes = round(m_tfp + m_fop + m_tcl, 3)
            if tot_taxes > 0.005:
                l_tx: list[dict[str, Any]] = []
                if m_tfp > 0.005:
                    l_tx.append({"compte_numero": "661100", "libelle": f"TFP {mois_d:02d}/{exercice}", "debit": m_tfp, "credit": 0.0})
                if m_fop > 0.005:
                    l_tx.append({"compte_numero": "661200", "libelle": f"FOPROLOS {mois_d:02d}/{exercice}", "debit": m_fop, "credit": 0.0})
                if m_tcl > 0.005:
                    l_tx.append({"compte_numero": "665000", "libelle": f"TCL / Taxes municipales {mois_d:02d}/{exercice}", "debit": m_tcl, "credit": 0.0})
                l_tx.append({"compte_numero": "437000", "libelle": f"État — Taxes mensuelles à payer {mois_d:02d}/{exercice}", "debit": 0.0, "credit": tot_taxes})
                creer_ecriture_equilibree(
                    session, societe_id, exercice, "OD", dt_fin_mois,
                    f"Déclaration mensuelle DGI (TFP/FOPROLOS/TCL) {mois_d:02d}/{exercice}",
                    l_tx, numero_piece=f"DGI-{exercice}-{mois_d:02d}",
                    source_type="DECL_TAXES", source_id=int(decl.id),
                )
                already.add(("DECL_TAXES", int(decl.id)))
                nb_dgi += 1

    # 4. Loyers Charges & Produits (EcheanceLoyer — hors loyers produits déjà facturés en FactureVente)
    echs: list[Any] = session.query(EcheanceLoyer).filter_by(societe_id=societe_id, annee=exercice).all()
    for ech in echs:
        sens = str(getattr(ech, "sens_contrat", "CHARGE") or "CHARGE").upper()
        if sens == "PRODUIT" and getattr(ech, "facture_vente_id", None) is not None:
            continue
        st_key = "LOYER_PRODUIT" if sens == "PRODUIT" else "LOYER_CHARGE"
        if (st_key, int(ech.id)) in already:
            continue
        ht_l = round(abs(float(getattr(ech, "montant_ht", 0.0) or 0.0)), 3)
        tva_l = round(abs(float(getattr(ech, "montant_tva", 0.0) or 0.0)), 3)
        rs_l = round(abs(float(getattr(ech, "montant_rs", 0.0) or 0.0)), 3)
        ttc_l = round(ht_l + tva_l, 3)
        if ttc_l <= 0.005:
            continue
        bailleur = str(getattr(getattr(ech, "contrat", None), "bailleur_nom", None) or "Bailleur / Locataire")
        m_loy = max(1, min(12, int(ech.mois or 1)))
        ld_loy = calendar.monthrange(exercice, m_loy)[1]
        dt_l = str(getattr(ech, "date_reglement", None) or f"{exercice:04d}-{m_loy:02d}-{ld_loy:02d}")[:10]
        is_paid = str(getattr(ech, "statut", "") or "").lower() in ("payé", "paye", "encaissé", "encaisse")
        cpt_reg = _compte_tresorerie_pour_mode(getattr(ech, "mode_reglement", None)) if is_paid else ("411100" if sens == "PRODUIT" else "401100")
        if sens == "CHARGE":
            net_c = round(max(0.0, ttc_l - rs_l), 3)
            l_loy: list[dict[str, Any]] = [{"compte_numero": "613000", "debit": ht_l, "credit": 0.0}]
            if tva_l > 0.005:
                l_loy.append({"compte_numero": "436660", "debit": tva_l, "credit": 0.0})
            if rs_l > 0.005:
                l_loy.append({"compte_numero": "432000", "tiers_nom": bailleur, "debit": 0.0, "credit": rs_l})
            if net_c > 0.005:
                l_loy.append({"compte_numero": cpt_reg, "tiers_nom": bailleur, "debit": 0.0, "credit": net_c})
        else:
            l_loy = [{"compte_numero": cpt_reg, "tiers_nom": bailleur, "debit": ttc_l, "credit": 0.0}]
            if ht_l > 0.005:
                l_loy.append({"compte_numero": "732000", "debit": 0.0, "credit": ht_l})
            if tva_l > 0.005:
                l_loy.append({"compte_numero": "436710", "debit": 0.0, "credit": tva_l})
        creer_ecriture_equilibree(
            session, societe_id, exercice, "OD", dt_l,
            f"Loyer {sens.lower()} {m_loy:02d}/{exercice} — {bailleur}",
            l_loy, numero_piece=f"LOY-{exercice}-{m_loy:02d}-{ech.id}",
            source_type=st_key, source_id=int(ech.id),
        )
        already.add((st_key, int(ech.id)))
        nb_loy += 1

    # 5. Charges & Produits Divers (ChargeDiverse)
    chgs: list[Any] = session.query(ChargeDiverse).filter_by(societe_id=societe_id, annee=exercice).all()
    for cd in chgs:
        if ("CHARGE_DIVERSE", int(cd.id)) in already:
            continue
        mnt_cd = round(abs(float(getattr(cd, "montant", 0.0) or 0.0)), 3)
        if mnt_cd <= 0.005:
            continue
        tf = str(getattr(cd, "type_flux", "CHARGE_EXPLOITATION") or "CHARGE_EXPLOITATION").upper()
        cat = str(getattr(cd, "categorie", "") or "")
        cpt_cd = _compte_pour_charge_diverse(tf, cat)
        dt_cd = str(getattr(cd, "date_operation", None) or f"{exercice:04d}-{int(cd.mois):02d}-15")[:10]
        if tf == "PRODUIT":
            l_cd = [{"compte_numero": "532000", "debit": mnt_cd, "credit": 0.0}, {"compte_numero": cpt_cd, "debit": 0.0, "credit": mnt_cd}]
        else:
            l_cd = [{"compte_numero": cpt_cd, "debit": mnt_cd, "credit": 0.0}, {"compte_numero": "532000", "debit": 0.0, "credit": mnt_cd}]
        creer_ecriture_equilibree(
            session, societe_id, exercice, "OD", dt_cd,
            f"{cat} — {cd.libelle}",
            l_cd, numero_piece=str(cd.reference or f"CD-{cd.id}"),
            source_type="CHARGE_DIVERSE", source_id=int(cd.id),
        )
        already.add(("CHARGE_DIVERSE", int(cd.id)))
        nb_chg += 1

    # 6. Immobilisations : acquisitions (hors facture d'achat liée) + dotations prorata temporis
    immos: list[Any] = session.query(Immobilisation).filter_by(societe_id=societe_id).all()
    for im in immos:
        if not bool(getattr(im, "is_actif", True)):
            continue
        val_orig = round(float(getattr(im, "valeur_origine", 0.0) or 0.0), 3)
        d_acq = _parse_iso_date_safe(getattr(im, "date_acquisition", None))
        desig = str(getattr(im, "designation", None) or f"Immo #{im.id}")
        cpt_immo = str(getattr(im, "compte_sce", None) or "").strip()
        if not cpt_immo or not cpt_immo[0].isdigit():
            cat_im = str(getattr(im, "categorie", "") or "").lower()
            if "logiciel" in cat_im or "incorp" in cat_im:
                cpt_immo = "213000"
            elif "terrain" in cat_im:
                cpt_immo = "221000"
            elif "constr" in cat_im or "bâtim" in cat_im or "batim" in cat_im:
                cpt_immo = "222000"
            elif "transp" in cat_im or "véhic" in cat_im or "vehic" in cat_im or "voitur" in cat_im:
                cpt_immo = "224000"
            elif "outil" in cat_im or "indus" in cat_im or "machin" in cat_im:
                cpt_immo = "223000"
            else:
                cpt_immo = "228000"
        cpt_amort = "281000" if cpt_immo.startswith("21") else "282000"

        # 6a. Acquisition directe (sans FactureAchat associée pour éviter double comptage)
        if (
            val_orig > 0.005
            and getattr(im, "facture_achat_id", None) is None
            and d_acq is not None
            and d_acq.year == exercice
            and ("ACQUISITION_IMMO", int(im.id)) not in already
        ):
            creer_ecriture_equilibree(
                session, societe_id, exercice, "OD", d_acq.isoformat(),
                f"Acquisition immobilisation — {desig}",
                [
                    {"compte_numero": cpt_immo, "debit": val_orig, "credit": 0.0},
                    {"compte_numero": "404000", "debit": 0.0, "credit": val_orig},
                ],
                numero_piece=f"IMMO-{exercice}-{im.id}",
                source_type="ACQUISITION_IMMO", source_id=int(im.id),
            )
            already.add(("ACQUISITION_IMMO", int(im.id)))
            nb_acq += 1

        # 6b. Dotation aux amortissements prorata temporis au jour près
        if ("AMORTISSEMENT", int(im.id)) not in already:
            dotation = _calculer_dotation_immo_exercice(im, exercice)
            if dotation > 0.005:
                creer_ecriture_equilibree(
                    session, societe_id, exercice, "OD", f"{exercice:04d}-12-31",
                    f"Dotation amortissement {exercice} — {desig}",
                    [
                        {"compte_numero": "681100", "debit": dotation, "credit": 0.0},
                        {"compte_numero": cpt_amort, "debit": 0.0, "credit": dotation},
                    ],
                    numero_piece=f"AMORT-{exercice}-{im.id}",
                    source_type="AMORTISSEMENT", source_id=int(im.id),
                )
                already.add(("AMORTISSEMENT", int(im.id)))
                nb_amort += 1

    return {
        "ventes": nb_vte,
        "achats": nb_ach,
        "reglements": nb_reg,
        "paie": nb_paie,
        "declarations_dgi": nb_dgi,
        "loyers": nb_loy,
        "charges_diverses": nb_chg,
        "acquisitions_immo": nb_acq,
        "amortissements": nb_amort,
    }


def calculer_grand_livre(
    session: Any,
    societe_id: int,
    exercice: int,
    compte_prefix: str = "",
    non_lettres_only: bool = False,
) -> dict[str, Any]:
    """Retourne les mouvements du Grand Livre groupés par compte avec solde progressif."""
    from models import EcritureComptable, LigneEcritureComptable

    q = (
        session.query(LigneEcritureComptable, EcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            EcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
        )
    )
    pref = (compte_prefix or "").strip()
    if pref:
        q = q.filter(LigneEcritureComptable.compte_numero.like(f"{pref}%"))
    if non_lettres_only:
        q = q.filter((LigneEcritureComptable.lettrage.is_(None)) | (LigneEcritureComptable.lettrage == ""))

    rows = q.order_by(LigneEcritureComptable.compte_numero, EcritureComptable.date_ecriture, LigneEcritureComptable.id).all()
    comptes: dict[str, dict[str, Any]] = {}
    tot_d = tot_c = 0.0

    for lg, ecr in rows:
        cpt = str(lg.compte_numero)
        if cpt not in comptes:
            comptes[cpt] = {
                "compte_numero": cpt,
                "compte_libelle": str(lg.compte_libelle or _default_label_for_compte(cpt)),
                "mouvements": [],
                "total_debit": 0.0,
                "total_credit": 0.0,
                "solde": 0.0,
            }
        d = round(float(lg.debit or 0.0), 3)
        c = round(float(lg.credit or 0.0), 3)
        comptes[cpt]["total_debit"] = round(comptes[cpt]["total_debit"] + d, 3)
        comptes[cpt]["total_credit"] = round(comptes[cpt]["total_credit"] + c, 3)
        comptes[cpt]["solde"] = round(comptes[cpt]["total_debit"] - comptes[cpt]["total_credit"], 3)
        comptes[cpt]["mouvements"].append({
            "ligne_id": int(lg.id),
            "ecriture_id": int(ecr.id),
            "date": str(ecr.date_ecriture or ""),
            "journal": str(ecr.journal_code or ""),
            "piece": str(ecr.numero_piece or ""),
            "libelle": str(lg.libelle or ecr.libelle or ""),
            "tiers": str(lg.tiers_nom or ""),
            "debit": d,
            "credit": c,
            "solde_progressif": comptes[cpt]["solde"],
            "lettrage": str(lg.lettrage or ""),
        })
        tot_d = round(tot_d + d, 3)
        tot_c = round(tot_c + c, 3)

    return {
        "exercice": exercice,
        "comptes": list(comptes.values()),
        "total_debit": tot_d,
        "total_credit": tot_c,
    }


def _index_to_lettrage_code(idx: int) -> str:
    """Convertit un index entier >= 0 en code bijectif AA..ZZ, AAA..ZZZ sans collision."""
    if idx < 26 * 26:
        return chr(65 + idx // 26) + chr(65 + idx % 26)
    rem = idx - 26 * 26
    c1 = (rem // (26 * 26)) % 26
    c2 = (rem // 26) % 26
    c3 = rem % 26
    return chr(65 + c1) + chr(65 + c2) + chr(65 + c3)


def _next_lettrage_code(session: Any, societe_id: int) -> str:
    from models import LigneEcritureComptable
    existing: set[str] = {
        str(r[0]).strip().upper()
        for r in session.query(LigneEcritureComptable.lettrage)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            LigneEcritureComptable.lettrage.isnot(None),
            LigneEcritureComptable.lettrage != "",
        )
        .distinct()
        .all()
    }
    idx = len(existing)
    while True:
        cand = _index_to_lettrage_code(idx)
        if cand not in existing:
            return cand
        idx += 1


def lettrer_lignes(session: Any, societe_id: int, ligne_ids: list[int], code_lettrage: str = "") -> str:
    """Lettre un ensemble de lignes d'un même compte après vérification stricte Débit == Crédit."""
    from models import EcritureComptable, LigneEcritureComptable

    if len(ligne_ids) < 2:
        raise ValueError("Sélectionnez au moins 2 lignes à lettrer.")
    rows: list[Any] = (
        session.query(LigneEcritureComptable, EcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(LigneEcritureComptable.societe_id == societe_id, LigneEcritureComptable.id.in_(ligne_ids))
        .all()
    )
    if len(rows) < 2:
        raise ValueError("Lignes introuvables pour le lettrage.")
    exercices = {int(ecr.exercice) for _lg, ecr in rows}
    if len(exercices) != 1:
        raise ValueError("Toutes les lignes à lettrer doivent appartenir au même exercice.")
    _assert_exercice_ouvert(session, societe_id, next(iter(exercices)))

    lignes = [lg for lg, _ecr in rows]
    deja = [str(x.lettrage) for x in lignes if str(x.lettrage or "").strip()]
    if deja:
        raise ValueError(f"Au moins une ligne est déjà lettrée ({', '.join(sorted(set(deja)))}). Délettrez-la d'abord.")

    comptes = {str(x.compte_numero) for x in lignes}
    if len(comptes) != 1:
        raise ValueError("Toutes les lignes à lettrer doivent appartenir au même compte.")
    sd = round(sum(float(x.debit or 0.0) for x in lignes), 3)
    sc = round(sum(float(x.credit or 0.0) for x in lignes), 3)
    if abs(sd - sc) > 0.005:
        raise ValueError(f"Lettrage impossible : Débit ({sd:.3f}) ≠ Crédit ({sc:.3f}).")

    code = (code_lettrage or "").strip().upper() or _next_lettrage_code(session, societe_id)
    for lg in lignes:
        lg.lettrage = code
    session.flush()
    return code


def delettrer_lignes(
    session: Any,
    societe_id: int,
    ligne_ids: Optional[list[int]] = None,
    code_lettrage: str = "",
) -> int:
    """Supprime le lettrage de tout groupe concerné (garantit l'absence de lettrage partiel déséquilibré)."""
    from models import EcritureComptable, LigneEcritureComptable

    codes_to_clear: set[tuple[str, str]] = set()  # (compte_numero, code)
    code_clean = (code_lettrage or "").strip().upper()
    if code_clean:
        rows_c: list[Any] = (
            session.query(LigneEcritureComptable, EcritureComptable)
            .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
            .filter(
                LigneEcritureComptable.societe_id == societe_id,
                LigneEcritureComptable.lettrage == code_clean,
            )
            .all()
        )
        for lg, ecr in rows_c:
            _assert_exercice_ouvert(session, societe_id, int(ecr.exercice))
            codes_to_clear.add((str(lg.compte_numero), code_clean))
    elif ligne_ids:
        rows_id: list[Any] = (
            session.query(LigneEcritureComptable, EcritureComptable)
            .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
            .filter(
                LigneEcritureComptable.societe_id == societe_id,
                LigneEcritureComptable.id.in_(ligne_ids),
            )
            .all()
        )
        for lg, ecr in rows_id:
            _assert_exercice_ouvert(session, societe_id, int(ecr.exercice))
            c_lg = str(lg.lettrage or "").strip().upper()
            if c_lg:
                codes_to_clear.add((str(lg.compte_numero), c_lg))

    if not codes_to_clear:
        return 0

    cleared = 0
    for cpt_num, code_val in codes_to_clear:
        group_rows: list[Any] = (
            session.query(LigneEcritureComptable, EcritureComptable)
            .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
            .filter(
                LigneEcritureComptable.societe_id == societe_id,
                LigneEcritureComptable.compte_numero == cpt_num,
                LigneEcritureComptable.lettrage == code_val,
            )
            .all()
        )
        for lg, ecr in group_rows:
            _assert_exercice_ouvert(session, societe_id, int(ecr.exercice))
            lg.lettrage = None
            cleared += 1
    session.flush()
    return cleared


def lettrage_automatique_compte(
    session: Any,
    societe_id: int,
    exercice: int,
    compte_numero: str,
) -> list[str]:
    """Lettre automatiquement les lignes non lettrées d'un compte (paires exactes D==C par tiers, puis solde nul par tiers)."""
    from models import EcritureComptable, LigneEcritureComptable

    _assert_exercice_ouvert(session, societe_id, exercice)
    cpt = (compte_numero or "").strip()
    if not cpt:
        raise ValueError("Indiquez un numéro de compte précis pour le lettrage automatique (ex : 411100).")

    rows: list[Any] = (
        session.query(LigneEcritureComptable)
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            EcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            LigneEcritureComptable.compte_numero == cpt,
            (LigneEcritureComptable.lettrage.is_(None)) | (LigneEcritureComptable.lettrage == ""),
        )
        .order_by(EcritureComptable.date_ecriture, LigneEcritureComptable.id)
        .all()
    )
    if len(rows) < 2:
        return []

    by_tiers: dict[str, list[Any]] = {}
    for lg in rows:
        key = str(lg.tiers_nom or "").strip().lower()
        by_tiers.setdefault(key, []).append(lg)

    codes_crees: list[str] = []
    for _tiers, grp in by_tiers.items():
        debits = [x for x in grp if float(x.debit or 0.0) > 0.005 and float(x.credit or 0.0) <= 0.005]
        credits = [x for x in grp if float(x.credit or 0.0) > 0.005 and float(x.debit or 0.0) <= 0.005]
        used_c: set[int] = set()
        used_d: set[int] = set()

        # Passe 1 : rapprochement exact 1-à-1
        for ld in debits:
            md = round(float(ld.debit or 0.0), 3)
            for lc in credits:
                if int(lc.id) in used_c:
                    continue
                mc = round(float(lc.credit or 0.0), 3)
                if abs(md - mc) <= 0.005:
                    code = lettrer_lignes(session, societe_id, [int(ld.id), int(lc.id)])
                    codes_crees.append(code)
                    used_d.add(int(ld.id))
                    used_c.add(int(lc.id))
                    break

        # Passe 2 : si le résiduel du tiers s'équilibre globalement (ex: 1 facture + 2 acomptes)
        restants = [x for x in grp if int(x.id) not in used_d and int(x.id) not in used_c]
        if len(restants) >= 2:
            sd = round(sum(float(x.debit or 0.0) for x in restants), 3)
            sc = round(sum(float(x.credit or 0.0) for x in restants), 3)
            if sd > 0.005 and abs(sd - sc) <= 0.005:
                code = lettrer_lignes(session, societe_id, [int(x.id) for x in restants])
                codes_crees.append(code)

    return codes_crees


def calculer_balance_generale(session: Any, societe_id: int, exercice: int) -> dict[str, Any]:
    """Calcule la Balance Générale 6 colonnes (Mouvements D/C + Soldes D/C) et contrôle l'équilibre."""
    gl = calculer_grand_livre(session, societe_id, exercice)
    lignes: list[dict[str, Any]] = []
    tot_md = tot_mc = tot_sd = tot_sc = 0.0

    for c in gl["comptes"]:
        md = round(float(c["total_debit"]), 3)
        mc = round(float(c["total_credit"]), 3)
        diff = round(md - mc, 3)
        sd = diff if diff > 0.0 else 0.0
        sc = abs(diff) if diff < 0.0 else 0.0
        classe = int(c["compte_numero"][0]) if c["compte_numero"] and c["compte_numero"][0].isdigit() else 0
        lignes.append({
            "compte_numero": c["compte_numero"],
            "compte_libelle": c["compte_libelle"],
            "classe": classe,
            "mvt_debit": md,
            "mvt_credit": mc,
            "solde_debiteur": sd,
            "solde_crediteur": sc,
        })
        tot_md = round(tot_md + md, 3)
        tot_mc = round(tot_mc + mc, 3)
        tot_sd = round(tot_sd + sd, 3)
        tot_sc = round(tot_sc + sc, 3)

    return {
        "exercice": exercice,
        "lignes": lignes,
        "total_mvt_debit": tot_md,
        "total_mvt_credit": tot_mc,
        "total_solde_debiteur": tot_sd,
        "total_solde_crediteur": tot_sc,
        "equilibree": abs(tot_md - tot_mc) <= 0.005 and abs(tot_sd - tot_sc) <= 0.005,
    }


def calculer_bilan_sce(session: Any, societe_id: int, exercice: int) -> dict[str, Any]:
    """Construit le Bilan SCE Tunisien (NCT 01 : Actifs NC/C vs Capitaux Propres, Passifs NC & Passifs C)."""
    bal = calculer_balance_generale(session, societe_id, exercice)
    actifs_nc: list[dict[str, Any]] = []
    actifs_c: list[dict[str, Any]] = []
    capitaux: list[dict[str, Any]] = []
    passifs_nc: list[dict[str, Any]] = []
    passifs_c: list[dict[str, Any]] = []

    tot_produits = 0.0
    tot_charges = 0.0
    has_13x_booked = False

    for lg in bal["lignes"]:
        cl = int(lg["classe"])
        sd = round(float(lg["solde_debiteur"]), 3)
        sc = round(float(lg["solde_crediteur"]), 3)
        num = str(lg["compte_numero"])
        lbl = str(lg["compte_libelle"])

        if cl == 7:
            tot_produits = round(tot_produits + sc - sd, 3)
        elif cl == 6:
            tot_charges = round(tot_charges + sd - sc, 3)
        elif cl == 2:
            # Les amortissements (28xxx) et provisions (29xxx) viennent en déduction de l'Actif non courant
            val = round(sd - sc, 3)
            if abs(val) > 0.0:
                actifs_nc.append({"compte": num, "libelle": lbl, "montant": val})
        elif cl in (3, 4, 5):
            # Provisions sur stocks (39), clients (49) ou titres (59) viennent en déduction de l'Actif courant
            if num.startswith(("39", "49", "59")):
                val = round(sd - sc, 3)
                if abs(val) > 0.0:
                    actifs_c.append({"compte": num, "libelle": lbl, "montant": val})
            else:
                if sd > 0.0:
                    actifs_c.append({"compte": num, "libelle": lbl, "montant": sd})
                if sc > 0.0:
                    passifs_c.append({"compte": num, "libelle": lbl, "montant": sc})
        elif cl == 1:
            val = round(sc - sd, 3)
            if abs(val) > 0.0:
                if num.startswith(("15", "16")):
                    passifs_nc.append({"compte": num, "libelle": lbl, "montant": val})
                else:
                    if num.startswith(("131", "135")):
                        has_13x_booked = True
                    capitaux.append({"compte": num, "libelle": lbl, "montant": val})

    resultat_net = round(tot_produits - tot_charges, 3)
    if not (has_13x_booked and abs(resultat_net) <= 0.0005):
        capitaux.append({
            "compte": "131000" if resultat_net >= 0 else "135000",
            "libelle": "Résultat net de l'exercice (Produits − Charges)",
            "montant": resultat_net,
        })

    tot_actifs_nc = round(sum(x["montant"] for x in actifs_nc), 3)
    tot_actifs_c = round(sum(x["montant"] for x in actifs_c), 3)
    total_actif = round(tot_actifs_nc + tot_actifs_c, 3)

    tot_capitaux = round(sum(x["montant"] for x in capitaux), 3)
    tot_passifs_nc = round(sum(x["montant"] for x in passifs_nc), 3)
    tot_passifs_c = round(sum(x["montant"] for x in passifs_c), 3)
    passifs = passifs_nc + passifs_c
    tot_passifs = round(tot_passifs_nc + tot_passifs_c, 3)
    total_passif_cp = round(tot_capitaux + tot_passifs, 3)

    return {
        "exercice": exercice,
        "actifs_non_courants": actifs_nc,
        "actifs_courants": actifs_c,
        "capitaux_propres": capitaux,
        "passifs_non_courants": passifs_nc,
        "passifs_courants": passifs_c,
        "passifs": passifs,
        "total_actifs_non_courants": tot_actifs_nc,
        "total_actifs_courants": tot_actifs_c,
        "total_actif": total_actif,
        "total_capitaux_propres": tot_capitaux,
        "total_passifs_non_courants": tot_passifs_nc,
        "total_passifs_courants": tot_passifs_c,
        "total_passifs": tot_passifs,
        "total_passif_cp": total_passif_cp,
        "total_produits": round(tot_produits, 3),
        "total_charges": round(tot_charges, 3),
        "resultat_net": resultat_net,
        "equilibre": abs(total_actif - total_passif_cp) <= 0.005,
    }


def cloturer_exercice_et_generer_an(
    session: Any,
    societe_id: int,
    exercice: int,
    utilisateur: str = "",
) -> dict[str, Any]:
    """Clôture définitivement `exercice` et génère l'écriture d'À-Nouveaux (`AN`) au 01/01/(exercice+1)."""
    from models import ClotureComptable, EcritureComptable

    _assert_exercice_ouvert(session, societe_id, exercice)
    ex_suiv = exercice + 1
    _assert_exercice_ouvert(session, societe_id, ex_suiv)

    nb_brouillons = (
        session.query(EcritureComptable.id)
        .filter(
            EcritureComptable.societe_id == societe_id,
            EcritureComptable.exercice == exercice,
            EcritureComptable.statut == "BROUILLON",
        )
        .count()
    )
    if nb_brouillons > 0:
        raise ValueError(
            f"Impossible de clôturer l'exercice {exercice} : {nb_brouillons} écriture(s) sont encore en BROUILLON. "
            "Validez-les ou supprimez-les avant la clôture."
        )

    bal = calculer_balance_generale(session, societe_id, exercice)
    if not bal["lignes"]:
        raise ValueError(f"Aucune écriture comptable sur l'exercice {exercice} — clôture inutile.")
    if not bal["equilibree"]:
        raise ValueError(f"La Balance Générale {exercice} n'est pas équilibrée — clôture refusée.")

    bilan = calculer_bilan_sce(session, societe_id, exercice)
    resultat_net = round(float(bilan["resultat_net"]), 3)

    lignes_an: list[dict[str, Any]] = []
    for lg in bal["lignes"]:
        cl = int(lg["classe"])
        if cl not in (1, 2, 3, 4, 5):
            continue
        sd = round(float(lg["solde_debiteur"]), 3)
        sc = round(float(lg["solde_crediteur"]), 3)
        if sd > 0.0:
            lignes_an.append({
                "compte_numero": str(lg["compte_numero"]),
                "compte_libelle": str(lg["compte_libelle"]),
                "libelle": f"À-nouveau {exercice} → {ex_suiv}",
                "debit": sd,
                "credit": 0.0,
            })
        elif sc > 0.0:
            lignes_an.append({
                "compte_numero": str(lg["compte_numero"]),
                "compte_libelle": str(lg["compte_libelle"]),
                "libelle": f"À-nouveau {exercice} → {ex_suiv}",
                "debit": 0.0,
                "credit": sc,
            })

    if resultat_net > 0.0:
        lignes_an.append({
            "compte_numero": "131000",
            "compte_libelle": _default_label_for_compte("131000"),
            "libelle": f"Résultat bénéficiaire exercice {exercice}",
            "debit": 0.0,
            "credit": resultat_net,
        })
    elif resultat_net < 0.0:
        lignes_an.append({
            "compte_numero": "135000",
            "compte_libelle": _default_label_for_compte("135000"),
            "libelle": f"Résultat déficitaire exercice {exercice}",
            "debit": abs(resultat_net),
            "credit": 0.0,
        })

    # Supprimer une éventuelle écriture AN antérieure pour ex_suiv
    old_an: list[Any] = (
        session.query(EcritureComptable)
        .filter_by(societe_id=societe_id, exercice=ex_suiv, source_type="A_NOUVEAUX", source_id=exercice)
        .all()
    )
    for oa in old_an:
        session.delete(oa)
    session.flush()

    ecr_an_id: Optional[int] = None
    if len(lignes_an) >= 2:
        ecr_an = creer_ecriture_equilibree(
            session=session,
            societe_id=societe_id,
            exercice=ex_suiv,
            journal_code="AN",
            date_ecriture=f"{ex_suiv:04d}-01-01",
            libelle=f"À-Nouveaux d'ouverture {ex_suiv} (clôture {exercice})",
            lignes=lignes_an,
            numero_piece=f"AN-{ex_suiv}",
            source_type="A_NOUVEAUX",
            source_id=exercice,
            statut="VALIDE",
        )
        ecr_an_id = int(ecr_an.id)

    clot = ClotureComptable(
        societe_id=societe_id,
        exercice=exercice,
        date_cloture=date.today().isoformat(),
        resultat_net=resultat_net,
        cloture_par=(utilisateur or "").strip() or None,
    )
    session.add(clot)
    session.flush()
    return {
        "exercice": exercice,
        "exercice_suivant": ex_suiv,
        "resultat_net": resultat_net,
        "ecriture_an_id": ecr_an_id,
        "nb_lignes_an": len(lignes_an),
    }
