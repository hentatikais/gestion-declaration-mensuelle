# -*- coding: utf-8 -*-
"""Tests unitaires — Lot 3.4 Sage 100 : Gammes/Variantes d'articles & Contremarque commerciale."""
from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from commercial_engine import creer_document_commercial
from commercial_gammes_engine import (
    ajuster_stock_variante,
    creer_contremarque_bc_fournisseur,
    generer_matrice_gammes,
    lister_variantes_article,
)
from models import Article, Base, Societe, Tiers


def test_gammes_matrice_et_stock():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="MODE TN", identifiant_fiscal="5551112/G/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        art: Any = Article(
            societe_id=sid, reference="POLO-1", designation="Polo Coton",
            prix_achat_ht=18.0, prix_vente_ht=35.0, taux_tva=19.0,
        )
        s.add(art)
        s.flush()

        vars_c = generer_matrice_gammes(
            s, sid, int(art.id), ["S", "M", "L"], ["Noir", "Blanc"], stock_initial_par_variante=5.0,
        )
        assert len(vars_c) == 6

        # Deuxième appel idempotent : 0 doublon créé
        vars_c2 = generer_matrice_gammes(
            s, sid, int(art.id), ["S", "M", "L"], ["Noir", "Blanc"], stock_initial_par_variante=5.0,
        )
        assert len(vars_c2) == 0

        liste = lister_variantes_article(s, sid, int(art.id))
        assert len(liste) == 6
        assert liste[0]["stock_actuel"] == 5.0

        # Ajustement de stock et blocage stock négatif
        ajuster_stock_variante(s, sid, liste[0]["id"], -2.0)
        assert lister_variantes_article(s, sid, int(art.id))[0]["stock_actuel"] == 3.0
        with pytest.raises(ValueError):
            ajuster_stock_variante(s, sid, liste[0]["id"], -10.0)
    finally:
        s.close()


def test_contremarque_bc_client_vers_bc_fournisseur():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="NEGOCE TN", identifiant_fiscal="6662223/N/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        cli: Any = Tiers(societe_id=sid, type_tiers="CLIENT", is_client=True, nom="Client Final")
        frn: Any = Tiers(societe_id=sid, type_tiers="FOURNISSEUR", is_fournisseur=True, nom="Fournisseur Import")
        s.add_all([cli, frn])
        s.flush()

        art: Any = Article(
            societe_id=sid, reference="MAT-9", designation="Machine Industrielle",
            prix_achat_ht=400.0, prix_vente_ht=650.0, taux_tva=19.0,
            fournisseur_defaut_tiers_id=int(frn.id),
        )
        s.add(art)
        s.flush()

        bc_cli = creer_document_commercial(
            session=s, societe_id=sid, sens="VENTE", type_doc="BC",
            date_doc="2026-03-10", tiers_id=int(cli.id), tiers_nom="Client Final",
            lignes=[{
                "article_id": int(art.id), "reference": "MAT-9", "designation": "Machine Industrielle",
                "quantite": 3.0, "prix_unitaire_ht": 650.0, "taux_tva": 19.0,
            }],
        )
        s.flush()

        bc_frn = creer_contremarque_bc_fournisseur(s, sid, int(bc_cli.id))
        assert bc_frn.sens == "ACHAT"
        assert bc_frn.type_doc == "BC"
        assert bc_frn.source_doc_id == bc_cli.id
        assert bc_frn.tiers_id == frn.id
        assert bc_frn.tiers_nom == "Fournisseur Import"
        assert bc_frn.lignes[0].prix_unitaire_ht == 400.0  # utilise prix_achat_ht !
        assert bc_frn.lignes[0].quantite == 3.0
        assert "CONTREMARQUE" in str(bc_frn.notes)

        # Blocage anti-doublon par défaut
        with pytest.raises(ValueError):
            creer_contremarque_bc_fournisseur(s, sid, int(bc_cli.id))
    finally:
        s.close()
