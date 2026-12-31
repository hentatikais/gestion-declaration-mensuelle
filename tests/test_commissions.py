#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""Tests complets des Commerciaux & Commissions (Pourcentage / Fixe par famille, Avoirs, Encaissement & PDF)."""

import os
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Article, Base, FamilleArticle, Societe


@pytest.fixture()
def comm_rep_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SM = sessionmaker(bind=eng)
    s = SM()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_commissions_pourcentage_fixe_famille_avoir_encaissement_et_pdf(comm_rep_session, tmp_path):
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        transformer_document,
        valider_document_commercial,
    )
    from commercial_pdf_qt import generer_releve_commissions_pdf
    from commissions_engine import (
        BASE_CA_HT,
        DECL_FACTURE_ENCAISSEE,
        DECL_FACTURE_VALIDEE,
        TYPE_COMM_FIXE_UNITE,
        TYPE_COMM_POURCENTAGE,
        calculer_commissions_periode,
        creer_commercial,
        creer_regle_commission,
    )
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, ensure_default_depot

    s = comm_rep_session
    soc: Any = Societe(raison_sociale="COMMISSIONS SARL", identifiant_fiscal="3030303/C/M/000")
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)

    fam_info: Any = FamilleArticle(societe_id=soc.id, code="INFO", nom="Informatique")
    fam_acc: Any = FamilleArticle(societe_id=soc.id, code="ACC", nom="Accessoires")
    s.add_all([fam_info, fam_acc])
    s.flush()

    a_pc: Any = Article(societe_id=soc.id, reference="PC1", designation="PC", famille_id=fam_info.id, type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=1000.0, taux_tva=0.0)
    a_souris: Any = Article(societe_id=soc.id, reference="SR1", designation="Souris", famille_id=fam_acc.id, type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=50.0, taux_tva=0.0)
    s.add_all([a_pc, a_souris])
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, a_pc.id, dep.id, "ENTREE_ACHAT", 20.0, cout_unitaire=700.0)
    enregistrer_mouvement_stock(s, soc.id, a_souris.id, dep.id, "ENTREE_ACHAT", 100.0, cout_unitaire=20.0)

    # Commercial 1 : Facture validée ; Informatique = 4% HT, Accessoires = 5 DT fixe / unité
    cm1 = creer_commercial(s, soc.id, "COM01", "Amine Ben Salah", taux_commission_defaut=2.0, base_calcul=BASE_CA_HT, declenchement=DECL_FACTURE_VALIDEE, objectif_mensuel_ht=5000.0)
    creer_regle_commission(s, soc.id, TYPE_COMM_POURCENTAGE, 4.0, commercial_id=cm1.id, famille_id=fam_info.id)
    creer_regle_commission(s, soc.id, TYPE_COMM_FIXE_UNITE, 5.0, commercial_id=cm1.id, famille_id=fam_acc.id)

    # Commercial 2 : Facture encaissée uniquement (5% par défaut)
    cm2 = creer_commercial(s, soc.id, "COM02", "Nour Trabelsi", taux_commission_defaut=5.0, base_calcul=BASE_CA_HT, declenchement=DECL_FACTURE_ENCAISSEE)

    # Facture 1 (Amine) : 2 PC (2000 DT * 4% = 80 DT) + 10 Souris (10 * 5 DT = 50 DT) -> 130 DT
    f1 = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE", "2026-06-10", None, "Client 1",
        [
            {"article_id": a_pc.id, "quantite": 2.0, "prix_unitaire_ht": 1000.0},
            {"article_id": a_souris.id, "quantite": 10.0, "prix_unitaire_ht": 50.0},
        ],
        depot_id=dep.id, commercial_id=cm1.id, regime_tva="EXPORT",
    )
    valider_document_commercial(s, soc.id, f1.id)

    # Avoir partiel sur 2 Souris (-10 DT de commission) -> total Amine = 120 DT
    av1 = transformer_document(s, soc.id, f1.id, "AVOIR", date_doc="2026-06-12", quantites_partielles={int(f1.lignes[1].id): 2.0})
    assert av1.commercial_id == cm1.id
    valider_document_commercial(s, soc.id, av1.id)

    # Facture 2 (Nour) : 1 PC = 1000 DT, payée à 50% (500 DT) -> commission = 500 * 5% = 25 DT
    f2 = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE", "2026-06-15", None, "Client 2",
        [{"article_id": a_pc.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0}],
        depot_id=dep.id, commercial_id=cm2.id, regime_tva="EXPORT",
    )
    valider_document_commercial(s, soc.id, f2.id)
    enregistrer_reglement_commercial(s, soc.id, "CLIENT", None, "Client 2", "2026-06-16", "Virement", [{"document_id": f2.id, "montant": 500.0}])

    res = calculer_commissions_periode(s, soc.id, "2026-06-01", "2026-06-30")
    by_code = {c["code"]: c for c in res["commerciaux"]}
    assert by_code["COM01"]["commission_totale"] == 120.0
    assert by_code["COM01"]["ca_ht"] == 2400.0
    assert by_code["COM01"]["atteinte_pct"] == 48.0
    assert by_code["COM02"]["commission_totale"] == 25.0
    assert res["total_commissions"] == 145.0

    # Relevé PDF A4
    pdf_out = str(tmp_path / "releve_commissions.pdf")
    generer_releve_commissions_pdf(s, soc.id, "2026-06-01", "2026-06-30", pdf_out)
    assert os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 1000

    # 3. Liaison Commercial <-> Magasin et Commercial <-> Client (héritage auto sur vente)
    from models import Tiers, TypeTiers
    cm_mag = creer_commercial(s, soc.id, "COM03", "Youssef Magasin", taux_commission_defaut=3.0, depot_id=dep.id)
    assert cm_mag.depot_id == dep.id
    clt_lie: Any = Tiers(nom="Client Attitré SARL", type_tiers=TypeTiers.CLIENT, societe_id=soc.id, commercial_id=cm_mag.id)
    s.add(clt_lie)
    s.flush()
    f_auto = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE", "2026-06-20", clt_lie.id, clt_lie.nom,
        [{"article_id": a_pc.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0}],
        depot_id=dep.id, regime_tva="EXPORT",
    )
    assert f_auto.commercial_id == cm_mag.id
