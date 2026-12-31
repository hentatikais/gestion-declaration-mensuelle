# -*- coding: utf-8 -*-
"""Tests unitaires — Phase 2 Sage 100 Comptabilité SCE Avancée :
1. Rapprochement Bancaire (import CSV, pointage auto/manuel, état équilibré)
2. Comptabilité Analytique (Axes, Sections, Ventilations %, Balance & Budget)
3. Modèles d'Écritures & Abonnements comptables récurrents
4. Balance Âgée Comptable (411 Clients / 401 Fournisseurs)
5. Tableau des Flux de Trésorerie (NCT 01)
"""
from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, EcritureComptable, LigneEcritureComptable, Societe
from compta_avance_engine import (
    auto_rapprocher_releve,
    calculer_balance_agee_comptable,
    calculer_balance_analytique,
    calculer_etat_rapprochement,
    calculer_flux_tresorerie_nct01,
    creer_axe_analytique,
    creer_modele_ecriture,
    creer_releve_bancaire,
    creer_section_analytique,
    depointer_ligne_rapprochement,
    generer_abonnements_comptables_echus,
    importer_lignes_releve_csv,
    ventiler_ligne_analytique,
)


@pytest.fixture()
def db_ctx():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    soc: Any = Societe(raison_sociale="SARL COMPTA TEST", identifiant_fiscal="1111111A/A/M/000")
    s.add(soc)
    s.commit()
    yield {"session": s, "soc": soc}
    s.close()


def _add_ec(s: Any, soc_id: int, ex: int, jrn: str, piece: str, d_iso: str, lib: str, lignes: list[tuple[str, float, float, str]]):
    ec: Any = EcritureComptable(
        societe_id=soc_id, exercice=ex, journal_code=jrn, numero_piece=piece,
        date_ecriture=d_iso, libelle=lib, statut="VALIDE",
    )
    s.add(ec)
    s.flush()
    out = []
    for cpt, deb, crd, tiers in lignes:
        le: Any = LigneEcritureComptable(
            ecriture_id=ec.id, societe_id=soc_id, compte_numero=cpt,
            tiers_nom=tiers or None, libelle=lib, debit=deb, credit=crd,
        )
        s.add(le)
        out.append(le)
    s.flush()
    return ec, out


def test_rapprochement_bancaire_csv_et_auto(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    # Écriture compta : encaissement client 1200 DT en 532000 + règlement fourn 400 DT
    _add_ec(s, soc.id, 2026, "BQ", "BQ-001", "2026-03-05", "Virement Client A", [("532000", 1200.0, 0.0, ""), ("411001", 0.0, 1200.0, "Client A")])
    _add_ec(s, soc.id, 2026, "BQ", "BQ-002", "2026-03-10", "Chèque Fournisseur B", [("401001", 400.0, 0.0, "Fourn B"), ("532000", 0.0, 400.0, "")])
    s.commit()

    rel = creer_releve_bancaire(
        s, soc.id, "532000", "BIAT", "REL-2026-03", "2026-03-01", "2026-03-31",
        solde_initial=0.0, solde_final=800.0,
    )
    csv_data = (
        "Date;Reference;Libelle;Debit;Credit\n"
        "06/03/2026;VIR1;VIR CLIENT A;0;1200,000\n"
        "12/03/2026;CHQ2;CHQ FOURN B;400,000;0\n"
    )
    nb_imp = importer_lignes_releve_csv(s, soc.id, rel.id, csv_data)
    assert nb_imp == 2

    nb_match = auto_rapprocher_releve(s, soc.id, rel.id, tolerance_jours=5)
    s.commit()
    assert nb_match == 2

    etat = calculer_etat_rapprochement(s, soc.id, rel.id)
    assert etat["solde_comptable"] == 800.0
    assert etat["solde_bancaire"] == 800.0
    assert etat["equilibre"] is True
    assert etat["ecart"] == 0.0

    # Dépointage d'une ligne
    depointer_ligne_rapprochement(s, soc.id, rel.lignes[0].id)
    s.commit()
    etat2 = calculer_etat_rapprochement(s, soc.id, rel.id)
    assert etat2["nb_pointees"] == 1


def test_comptabilite_analytique_et_budget(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    axe = creer_axe_analytique(s, soc.id, "MAG", "Magasins")
    sec_tunis = creer_section_analytique(s, soc.id, axe.id, "TUN", "Magasin Tunis", responsable="Ali", budget_annuel=5000.0)
    sec_sfax = creer_section_analytique(s, soc.id, axe.id, "SFX", "Magasin Sfax", responsable="Sami", budget_annuel=3000.0)

    _ec1, lgs1 = _add_ec(s, soc.id, 2026, "ACH", "ACH-01", "2026-02-10", "Loyer global", [("613000", 2000.0, 0.0, ""), ("401000", 0.0, 2000.0, "")])
    _ec2, lgs2 = _add_ec(s, soc.id, 2026, "VTE", "VTE-01", "2026-02-15", "Ventes Tunis", [("411000", 4500.0, 0.0, ""), ("701000", 0.0, 4500.0, "")])

    # Ventilation 60% Tunis / 40% Sfax sur la charge 613000
    ventiler_ligne_analytique(s, soc.id, lgs1[0].id, [
        {"section_id": sec_tunis.id, "pourcentage": 60.0},
        {"section_id": sec_sfax.id, "pourcentage": 40.0},
    ])
    # Ventilation 100% Tunis sur le produit 701000
    ventiler_ligne_analytique(s, soc.id, lgs2[1].id, [{"section_id": sec_tunis.id, "pourcentage": 100.0}])
    s.commit()

    bal = calculer_balance_analytique(s, soc.id, 2026, axe_id=axe.id)
    assert bal["total_charges"] == 2000.0
    assert bal["total_produits"] == 4500.0
    assert bal["resultat_global"] == 2500.0
    by_code = {r["code"]: r for r in bal["lignes"]}
    assert by_code["TUN"]["charges"] == 1200.0
    assert by_code["TUN"]["produits"] == 4500.0
    assert by_code["TUN"]["resultat"] == 3300.0
    assert by_code["TUN"]["ecart_budget"] == 3800.0
    assert by_code["SFX"]["charges"] == 800.0


def test_modeles_ecritures_et_abonnements(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    mod = creer_modele_ecriture(
        s, soc.id, "ABON-ASSUR", "Assurance Mensuelle",
        lignes=[
            {"compte_numero": "616000", "libelle": "Prime assurance", "debit": 350.0, "credit": 0.0},
            {"compte_numero": "401000", "libelle": "Assureur", "debit": 0.0, "credit": 350.0},
        ],
        journal_code="OD", periodicite="MENSUEL", prochaine_echeance="2026-03-01", auto_valider=True,
    )
    s.commit()

    gen = generer_abonnements_comptables_echus(s, soc.id, date_ref="2026-03-10")
    s.commit()
    assert len(gen) == 1
    assert gen[0].statut == "VALIDE"
    assert gen[0].journal_code == "OD"
    s.refresh(mod)
    assert mod.prochaine_echeance == "2026-04-01"
    assert mod.nb_generations == 1


def test_balance_agee_comptable_411(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    _add_ec(s, soc.id, 2026, "VTE", "V-1", "2026-01-01", "Facture ancienne", [("411001", 1000.0, 0.0, "Client X"), ("701000", 0.0, 1000.0, "")])
    _add_ec(s, soc.id, 2026, "VTE", "V-2", "2026-04-05", "Facture récente", [("411001", 500.0, 0.0, "Client X"), ("701000", 0.0, 500.0, "")])
    s.commit()

    ba = calculer_balance_agee_comptable(s, soc.id, prefixe_compte="411", date_ref="2026-04-20")
    assert ba["totaux"]["j_plus_90"] == 1000.0
    assert ba["totaux"]["j_0_30"] == 500.0
    assert ba["totaux"]["total"] == 1500.0


def test_flux_tresorerie_nct01(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    # Vente encaissée 5000 DT + Dotation amortissement 1000 DT
    _add_ec(s, soc.id, 2026, "VTE", "V-10", "2026-06-01", "Vente cash", [("532000", 5000.0, 0.0, ""), ("701000", 0.0, 5000.0, "")])
    _add_ec(s, soc.id, 2026, "OD", "OD-10", "2026-12-31", "Dotation amort.", [("681000", 1000.0, 0.0, ""), ("282000", 0.0, 1000.0, "")])
    s.commit()

    ft = calculer_flux_tresorerie_nct01(s, soc.id, 2026)
    assert ft["exploitation"]["resultat_net"] == 4000.0
    assert ft["exploitation"]["dotations"] == 1000.0
    assert ft["exploitation"]["total"] == 5000.0
    assert ft["tresorerie_fin"] == 5000.0
    assert ft["ecart_controle"] == 0.0
