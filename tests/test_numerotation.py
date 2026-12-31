#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""Tests complets des Souches & Préfixes de numérotation par Magasin, Caisse POS et Nature de document."""

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Article, Base, CaissePoste, DepotStock, Societe


@pytest.fixture()
def num_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SM = sessionmaker(bind=eng)
    s = SM()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_souches_prefixes_par_magasin_caisse_et_nature(num_session):
    from commercial_engine import creer_document_commercial, valider_document_commercial
    from numerotation_engine import (
        apercu_numero_souche,
        creer_souche_numerotation,
        generer_prochain_numero,
        resoudre_souche_numerotation,
    )
    from stock_production_engine import TYPE_ARTICLE_ACHAT, creer_bon_transfert, enregistrer_mouvement_stock

    s = num_session
    soc: Any = Societe(raison_sociale="PREFIXES SARL", identifiant_fiscal="2020202/B/M/000")
    s.add(soc)
    s.flush()

    dep_tun: Any = DepotStock(societe_id=soc.id, code="TUN", nom="Magasin Tunis", actif=True)
    dep_sfx: Any = DepotStock(societe_id=soc.id, code="SFX", nom="Magasin Sfax", actif=True)
    s.add_all([dep_tun, dep_sfx])
    s.flush()

    c1: Any = CaissePoste(societe_id=soc.id, depot_id=dep_sfx.id, code="SFX-C1", nom="Caisse 1 Sfax", actif=True)
    c2: Any = CaissePoste(societe_id=soc.id, depot_id=dep_sfx.id, code="SFX-C2", nom="Caisse 2 Sfax", actif=True)
    s.add_all([c1, c2])
    s.flush()

    # 1. Souches par Magasin pour Factures de Vente
    creer_souche_numerotation(s, soc.id, "FACTURE_V", "FV-TUN", depot_id=dep_tun.id, longueur_seq=4, compteur_depart=1)
    creer_souche_numerotation(s, soc.id, "FACTURE_V", "FV-SFX", depot_id=dep_sfx.id, separateur="/", inclure_mois=True, longueur_seq=4, compteur_depart=100)

    # 2. Souches hiérarchiques pour Tickets POS : Magasin Sfax vs Caisse 2 Sfax
    creer_souche_numerotation(s, soc.id, "TICKET_POS", "TK-SFX", depot_id=dep_sfx.id, longueur_seq=5)
    creer_souche_numerotation(s, soc.id, "TICKET_POS", "TK-SFX-C2", depot_id=dep_sfx.id, caisse_id=c2.id, longueur_seq=4, compteur_depart=50)

    # Vérification priorité : Caisse 2 > Magasin Sfax > Défaut Tunis
    cfg_c2 = resoudre_souche_numerotation(s, soc.id, "TICKET_POS", depot_id=dep_sfx.id, caisse_id=c2.id)
    cfg_c1 = resoudre_souche_numerotation(s, soc.id, "TICKET_POS", depot_id=dep_sfx.id, caisse_id=c1.id)
    cfg_tun = resoudre_souche_numerotation(s, soc.id, "TICKET_POS", depot_id=dep_tun.id)
    assert cfg_c2["prefixe"] == "TK-SFX-C2" and apercu_numero_souche(cfg_c2, 2026) == "TK-SFX-C2-2026-0050"
    assert cfg_c1["prefixe"] == "TK-SFX"
    assert cfg_tun["prefixe"] == "TK" and cfg_tun["source"] == "DEFAULT"

    # Séquence Ticket Caisse 2
    t1 = generer_prochain_numero(s, soc.id, "TICKET_POS", [], 2026, depot_id=dep_sfx.id, caisse_id=c2.id)
    t2 = generer_prochain_numero(s, soc.id, "TICKET_POS", [t1], 2026, depot_id=dep_sfx.id, caisse_id=c2.id)
    assert t1 == "TK-SFX-C2-2026-0050" and t2 == "TK-SFX-C2-2026-0051"

    # 3. Factures validées sur Tunis vs Sfax -> numéros distincts selon la souche du magasin !
    art: Any = Article(societe_id=soc.id, reference="A1", designation="Article 1", type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=100.0)
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep_tun.id, "ENTREE_ACHAT", 20.0, cout_unitaire=50.0)
    enregistrer_mouvement_stock(s, soc.id, art.id, dep_sfx.id, "ENTREE_ACHAT", 20.0, cout_unitaire=50.0)

    fv_tun = creer_document_commercial(s, soc.id, "VENTE", "FACTURE", "2026-05-10", None, "Clt Tunis", [{"article_id": art.id, "quantite": 1.0}], depot_id=dep_tun.id)
    valider_document_commercial(s, soc.id, fv_tun.id)
    assert fv_tun.numero == "FV-TUN-2026-0001"

    fv_sfx = creer_document_commercial(s, soc.id, "VENTE", "FACTURE", "2026-05-10", None, "Clt Sfax", [{"article_id": art.id, "quantite": 1.0}], depot_id=dep_sfx.id)
    valider_document_commercial(s, soc.id, fv_sfx.id)
    assert fv_sfx.numero == "FV-SFX/2026/05/0100"

    # 4. Bon de Transfert avec souche dédiée au dépôt source
    creer_souche_numerotation(s, soc.id, "BON_TRANSFERT", "BT-TUN", depot_id=dep_tun.id, longueur_seq=4)
    bt = creer_bon_transfert(s, soc.id, dep_tun.id, dep_sfx.id, [{"article_id": art.id, "quantite": 2.0}], date_transfert="2026-05-12")
    assert bt.numero == "BT-TUN-2026-0001"
