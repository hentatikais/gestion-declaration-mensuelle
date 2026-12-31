# -*- coding: utf-8 -*-
"""Tests unitaires — Phase 1 Sage 100 Commercial Avancé :
1. Plafond d'encours client bloquant + dérogation DEPASSEMENT_ENCOURS
2. Traçabilité Lots & Numéros de série + sortie FEFO & alertes péremption
3. Statistiques Commerciales & Palmarès (N vs N-1) + PDF A4
4. Facturation récurrente / Abonnements commerciaux
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Article,
    Base,
    DepotStock,
    DocumentCommercial,
    FamilleArticle,
    LotSerieStock,
    Societe,
    Tiers,
)
from commercial_engine import (
    creer_document_commercial,
    demander_derogation_lancement_production,
    statuer_derogation_lancement_production,
    valider_document_commercial,
)
from commercial_avance_engine import (
    calculer_encours_client,
    calculer_statistiques_commerciales,
    consommer_stock_fefo,
    creer_abonnement_commercial,
    enregistrer_lot_serie,
    generer_factures_abonnements_echus,
    lister_lots_peremption_proche,
    verifier_plafond_credit_client,
)
from commercial_pdf_qt import generer_statistiques_commerciales_pdf


@pytest.fixture()
def db_ctx():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    soc: Any = Societe(raison_sociale="SARL SAGE TEST", identifiant_fiscal="1234567A/A/M/000")
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="DEP1", nom="Magasin Principal", est_defaut=True)
    s.add(dep)
    fam: Any = FamilleArticle(societe_id=soc.id, code="FAM1", nom="Informatique")
    s.add(fam)
    s.flush()
    art: Any = Article(
        societe_id=soc.id,
        reference="ART-001",
        designation="PC Portable Pro",
        famille_id=fam.id,
        type_article="PRODUIT_FINI",
        prix_achat_ht=1000.0,
        prix_vente_ht=1500.0,
        taux_tva=19.0,
        cump=1000.0,
        est_gere_par_lot=True,
    )
    cli: Any = Tiers(
        societe_id=soc.id,
        type_tiers="CLIENT",
        nom="Client Alpha",
        identifiant_fiscal="7654321B/A/M/000",
        is_client=True,
        plafond_credit=2000.0,
    )
    s.add_all([art, cli])
    s.commit()
    yield {"session": s, "engine": eng, "soc": soc, "dep": dep, "art": art, "cli": cli}
    s.close()


def test_plafond_encours_bloquant_et_derogation(db_ctx):
    s = db_ctx["session"]
    soc, dep, art, cli = db_ctx["soc"], db_ctx["dep"], db_ctx["art"], db_ctx["cli"]

    # BC 1 : 2 x 1500 HT = 3000 HT -> 3570 TTC > plafond 2000 DT
    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC",
        date_doc="2026-03-10", tiers_id=cli.id, tiers_nom=cli.nom, depot_id=dep.id,
        lignes=[{"article_id": art.id, "designation": art.designation, "quantite": 2, "prix_unitaire_ht": 1500.0, "taux_tva": 19.0}],
    )
    s.commit()

    chk = verifier_plafond_credit_client(s, soc.id, bc)
    assert chk["autorise"] is False
    assert chk["plafond_credit"] == 2000.0
    assert chk["encours_projete"] >= 3570.0

    # Validation bloquée tant qu'aucune dérogation DEPASSEMENT_ENCOURS n'est approuvée
    with pytest.raises(ValueError, match="Plafond d'encours client dépassé"):
        valider_document_commercial(s, soc.id, bc.id, allow_negative_stock=True)

    # Demande de dérogation DEPASSEMENT_ENCOURS + Double Visa Commercial & Financier
    der = demander_derogation_lancement_production(
        s, soc.id, bc.id,
        demandeur_nom="commercial1",
        motif="Client historique fiable",
        type_derogation="DEPASSEMENT_ENCOURS",
    )
    statuer_derogation_lancement_production(s, soc.id, der.id, "COMMERCIAL", True, "resp_comm", "Accord commercial")
    statuer_derogation_lancement_production(s, soc.id, der.id, "FINANCIER", True, "daf", "Accord DAF")
    s.commit()

    chk2 = verifier_plafond_credit_client(s, soc.id, bc)
    assert chk2["autorise"] is True
    assert "APPROUVÉE" in chk2["raison"]

    # Maintenant la validation passe !
    valider_document_commercial(s, soc.id, bc.id, allow_negative_stock=True)
    s.commit()
    assert bc.statut == "VALIDE"

    enc = calculer_encours_client(s, soc.id, cli.id)
    assert enc["encours_actuel"] >= 3570.0


def test_lots_series_fefo_et_peremption(db_ctx):
    s = db_ctx["session"]
    soc, dep, art = db_ctx["soc"], db_ctx["dep"], db_ctx["art"]

    today = date.today()
    d_bientot = (today + timedelta(days=10)).isoformat()
    d_loin = (today + timedelta(days=180)).isoformat()

    lot_loin = enregistrer_lot_serie(
        s, soc.id, art.id, dep.id, numero_lot="LOT-2026-B", quantite=10.0, date_peremption=d_loin
    )
    lot_proche = enregistrer_lot_serie(
        s, soc.id, art.id, dep.id, numero_lot="LOT-2026-A", quantite=5.0, date_peremption=d_bientot
    )
    # Numéro de série unique
    enregistrer_lot_serie(s, soc.id, art.id, dep.id, numero_lot="LOT-SN", quantite=1.0, type_suivi="SERIE", numero_serie="SN-999001")
    s.commit()

    # Doublon de numéro de série refusé
    with pytest.raises(ValueError, match="existe déjà en stock actif"):
        enregistrer_lot_serie(s, soc.id, art.id, dep.id, numero_lot="LOT-SN", quantite=1.0, type_suivi="SERIE", numero_serie="SN-999001")

    # Alertes péremption <= 30 jours
    alertes = lister_lots_peremption_proche(s, soc.id, jours_alerte=30)
    assert len(alertes) == 1
    assert alertes[0]["numero_lot"] == "LOT-2026-A"

    # Consommation FEFO de 7 unités -> doit vider LOT-2026-A (5) puis prendre 2 dans LOT-2026-B
    conso = consommer_stock_fefo(s, soc.id, art.id, dep.id, 7.0)
    s.commit()
    assert len(conso) == 2
    assert conso[0]["numero_lot"] == "LOT-2026-A" and conso[0]["quantite_prelevee"] == 5.0
    assert conso[1]["numero_lot"] == "LOT-2026-B" and conso[1]["quantite_prelevee"] == 2.0

    s.refresh(lot_proche)
    s.refresh(lot_loin)
    assert lot_proche.quantite_restante == 0.0
    assert lot_loin.quantite_restante == 8.0


def test_statistiques_commerciales_et_pdf(db_ctx, tmp_path):
    s = db_ctx["session"]
    soc, dep, art, cli = db_ctx["soc"], db_ctx["dep"], db_ctx["art"], db_ctx["cli"]
    cli.plafond_credit = 0.0  # illimité pour le test stats
    s.commit()

    # Facture N-1 (2025)
    f_prev = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE",
        date_doc="2025-05-15", tiers_id=cli.id, tiers_nom=cli.nom, depot_id=dep.id,
        lignes=[{"article_id": art.id, "designation": art.designation, "quantite": 1, "prix_unitaire_ht": 1000.0, "taux_tva": 19.0}],
    )
    valider_document_commercial(s, soc.id, f_prev.id, allow_negative_stock=True)

    # Facture N (2026)
    f_cur = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE",
        date_doc="2026-04-12", tiers_id=cli.id, tiers_nom=cli.nom, depot_id=dep.id,
        lignes=[{"article_id": art.id, "designation": art.designation, "quantite": 2, "prix_unitaire_ht": 1500.0, "taux_tva": 19.0}],
    )
    valider_document_commercial(s, soc.id, f_cur.id, allow_negative_stock=True)
    s.commit()

    stats = calculer_statistiques_commerciales(s, soc.id, 2026)
    syn = stats["synthese"]
    assert syn["ca_ht"] == 3000.0
    assert syn["ca_ht_n1"] == 1000.0
    assert syn["evolution_pct"] == 200.0
    assert syn["nb_factures"] == 1
    assert len(stats["top_clients"]) == 1
    assert stats["top_clients"][0]["tiers_nom"] == "Client Alpha"
    assert len(stats["top_articles"]) == 1
    assert stats["top_articles"][0]["reference"] == "ART-001"
    assert len(stats["par_famille"]) == 1
    assert len(stats["par_magasin"]) == 1

    out_pdf = str(tmp_path / "stats_comm_2026.pdf")
    generer_statistiques_commerciales_pdf(s, soc.id, 2026, out_pdf)
    assert os.path.exists(out_pdf) and os.path.getsize(out_pdf) > 1000


def test_abonnements_commerciaux_generation_factures(db_ctx):
    s = db_ctx["session"]
    soc, dep, art, cli = db_ctx["soc"], db_ctx["dep"], db_ctx["art"], db_ctx["cli"]
    cli.plafond_credit = 0.0
    s.commit()

    ab = creer_abonnement_commercial(
        s, soc.id,
        code="ABO-001",
        libelle="Maintenance Mensuelle Serveur",
        tiers_id=cli.id,
        tiers_nom=cli.nom,
        periodicite="MENSUEL",
        date_debut="2026-03-01",
        lignes=[{"article_id": art.id, "designation": "Forfait Maintenance", "quantite": 1, "prix_unitaire_ht": 450.0, "taux_tva": 19.0}],
        depot_id=dep.id,
        auto_valider=True,
    )
    s.commit()

    gen = generer_factures_abonnements_echus(s, soc.id, date_ref="2026-03-15")
    s.commit()
    assert len(gen) == 1
    fac: Any = gen[0]
    assert fac is not None
    assert fac.type_doc == "FACTURE"
    assert fac.statut == "VALIDE"
    assert abs(float(fac.total_ht) - 450.0) < 0.01

    s.refresh(ab)
    assert ab.prochaine_facturation == "2026-04-01"
    assert ab.nb_factures_generees == 1
    assert ab.derniere_facture_id == fac.id
