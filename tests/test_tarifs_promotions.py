#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""Tests complets des Listes de Prix (paliers quantité, client VIP, famille) et Promotions Commerciales."""

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Article, Base, DepotStock, FamilleArticle, Societe, Tiers, TypeTiers


@pytest.fixture()
def tp_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SM = sessionmaker(bind=eng)
    s = SM()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_listes_prix_paliers_client_vip_et_promotions(tp_session):
    from tarifs_promotions_engine import (
        TYPE_PROMO_PRIX_FIXE,
        TYPE_PROMO_REMISE_PCT,
        ajouter_ligne_liste_prix,
        creer_liste_prix,
        creer_promotion,
        resoudre_tarif_article,
    )

    s = tp_session
    soc: Any = Societe(raison_sociale="TARIFS SARL", identifiant_fiscal="1010101/A/M/000")
    s.add(soc)
    s.flush()

    dep1: Any = DepotStock(societe_id=soc.id, code="TUNIS", nom="Magasin Tunis", actif=True)
    dep2: Any = DepotStock(societe_id=soc.id, code="SFAX", nom="Magasin Sfax", actif=True)
    s.add_all([dep1, dep2])
    s.flush()

    fam: Any = FamilleArticle(societe_id=soc.id, code="INFO", nom="Informatique")
    s.add(fam)
    s.flush()

    clt_vip: Any = Tiers(nom="Client VIP SA", type_tiers=TypeTiers.CLIENT, societe_id=soc.id)
    clt_std: Any = Tiers(nom="Client Standard", type_tiers=TypeTiers.CLIENT, societe_id=soc.id)
    s.add_all([clt_vip, clt_std])
    s.flush()

    art: Any = Article(
        societe_id=soc.id, reference="PC-01", designation="PC Portable",
        famille_id=fam.id, prix_vente_ht=1000.0,
    )
    s.add(art)
    s.flush()

    # 1. Liste générale avec palier dégressif (>= 10 pcs -> 850 DT)
    lp_gen = creer_liste_prix(s, soc.id, "GEN", "Tarif Général", priorite=10)
    ajouter_ligne_liste_prix(s, soc.id, lp_gen.id, article_id=art.id, quantite_min=10.0, prix_unitaire_ht=850.0)

    r1 = resoudre_tarif_article(s, soc.id, art.id, quantite=2.0, tiers_id=clt_std.id, date_doc="2026-06-01")
    assert r1["prix_net_ht"] == 1000.0

    r10 = resoudre_tarif_article(s, soc.id, art.id, quantite=10.0, tiers_id=clt_std.id, date_doc="2026-06-01")
    assert r10["prix_net_ht"] == 850.0 and r10["remise_pct"] == 15.0 and r10["liste_prix_nom"] == "Tarif Général"

    # 2. Liste spécifique Client VIP (prioritaire sur la liste générale : -20% sur famille Informatique)
    lp_vip = creer_liste_prix(s, soc.id, "VIP", "Tarif VIP", type_tarif="VIP", tiers_id=clt_vip.id, priorite=50)
    ajouter_ligne_liste_prix(s, soc.id, lp_vip.id, famille_id=fam.id, quantite_min=1.0, remise_pct=20.0)

    rvip = resoudre_tarif_article(s, soc.id, art.id, quantite=1.0, tiers_id=clt_vip.id, date_doc="2026-06-01")
    assert rvip["prix_net_ht"] == 800.0 and rvip["liste_prix_nom"] == "Tarif VIP"

    # 3. Promotion estivale (-10 % sur Magasin Tunis uniquement du 01/07 au 31/07)
    creer_promotion(
        s, soc.id, "ETE2026", "Soldes Été Tunis",
        date_debut="2026-07-01", date_fin="2026-07-31",
        type_promo=TYPE_PROMO_REMISE_PCT, valeur=10.0,
        depot_id=dep1.id, famille_id=fam.id,
    )
    # Hors période (juin) -> pas appliquée
    r_juin = resoudre_tarif_article(s, soc.id, art.id, quantite=1.0, tiers_id=clt_std.id, depot_id=dep1.id, date_doc="2026-06-15")
    assert r_juin["prix_net_ht"] == 1000.0
    # En juillet sur Tunis -> 900 DT
    r_juil_tunis = resoudre_tarif_article(s, soc.id, art.id, quantite=1.0, tiers_id=clt_std.id, depot_id=dep1.id, date_doc="2026-07-15")
    assert r_juil_tunis["prix_net_ht"] == 900.0 and "Soldes Été Tunis" in r_juil_tunis["promo_nom"]
    # En juillet sur Sfax -> pas appliquée (magasin différent)
    r_juil_sfax = resoudre_tarif_article(s, soc.id, art.id, quantite=1.0, tiers_id=clt_std.id, depot_id=dep2.id, date_doc="2026-07-15")
    assert r_juil_sfax["prix_net_ht"] == 1000.0

    # 4. Promotion Prix Fixe (750 DT) plus avantageuse que -10% (non cumulable -> la meilleure gagne)
    creer_promotion(
        s, soc.id, "FLASH750", "Offre Flash 750 DT",
        date_debut="2026-07-10", date_fin="2026-07-20",
        type_promo=TYPE_PROMO_PRIX_FIXE, valeur=750.0,
        article_id=art.id,
    )
    r_flash = resoudre_tarif_article(s, soc.id, art.id, quantite=1.0, tiers_id=clt_std.id, depot_id=dep1.id, date_doc="2026-07-15")
    assert r_flash["prix_net_ht"] == 750.0 and r_flash["remise_pct"] == 25.0
