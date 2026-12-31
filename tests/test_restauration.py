# -*- coding: utf-8 -*-
"""Tests unitaires — Pack Restauration :
- Zones, Tables & Serveurs (PIN rapide)
- Prise de commande, routage Cuisine/Bar, statuts KDS
- Transfert & Fusion de tables
- Paiement partagé (Split Bill) + Paiement final -> Ticket POS (= BL validé + Règlement) & libération table
- Statistiques CA & Commissions serveurs
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Article, Base, DocumentCommercial, Societe, TableRestaurant
from restauration_engine import (
    ajouter_article_commande_table,
    authentifier_serveur_pin,
    calculer_statistiques_serveurs,
    changer_statut_preparation_ligne,
    creer_serveur_restaurant,
    demander_addition_table,
    encaisser_commande_table,
    ensure_default_salle_et_tables,
    envoyer_en_preparation,
    fusionner_tables,
    ouvrir_table,
    transferer_table,
)


def test_pack_restauration_workflow_complet(tmp_path):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()

    soc: Any = Societe(raison_sociale="RESTO LE TUNISOIS", identifiant_fiscal="5555555/R/M/000")
    s.add(soc)
    s.flush()
    sid = int(soc.id)

    zones = ensure_default_salle_et_tables(s, sid)
    assert len(zones) == 2
    tbls: list[Any] = s.query(TableRestaurant).filter_by(societe_id=sid).order_by(TableRestaurant.id).all()
    assert len(tbls) == 12

    srv = creer_serveur_restaurant(s, sid, "SRV1", "Youssef", pin_code="2580", taux_commission_pct=5.0)
    assert authentifier_serveur_pin(s, sid, "2580").id == srv.id
    assert authentifier_serveur_pin(s, sid, "9999") is None

    plat: Any = Article(societe_id=sid, reference="PIZ-1", designation="Pizza Neptune", categorie="Pizzas", prix_vente_ht=15.0, taux_tva=19.0)
    boiss: Any = Article(societe_id=sid, reference="CAF-1", designation="Café Express", categorie="Boissons", prix_vente_ht=3.0, taux_tva=19.0)
    s.add_all([plat, boiss])
    s.flush()

    # 1. Ouverture Table 1 + saisie plat (Cuisine) & boisson (auto-routée Bar)
    cmd1 = ouvrir_table(s, sid, tbls[0].id, serveur_id=srv.id, nb_couverts=3)
    assert tbls[0].statut == "OCCUPEE"
    lg_p = ajouter_article_commande_table(s, sid, cmd1.id, plat.id, 2.0, note_cuisson="Bien cuite")
    lg_b = ajouter_article_commande_table(s, sid, cmd1.id, boiss.id, 2.0)
    assert lg_p.poste_preparation == "CUISINE"
    assert lg_b.poste_preparation == "BAR"

    # 2. Envoi en préparation + progression KDS
    bons = envoyer_en_preparation(s, sid, cmd1.id)
    assert "CUISINE" in bons and "BAR" in bons
    changer_statut_preparation_ligne(s, sid, lg_p.id, "PRET")
    assert lg_p.statut_preparation == "PRET"

    # 3. Transfert Table 1 -> Table 2
    transferer_table(s, sid, cmd1.id, tbls[1].id)
    assert tbls[0].statut == "LIBRE" and tbls[1].statut == "OCCUPEE"

    # 4. Ouverture Table 3 + Fusion dans Table 2
    cmd3 = ouvrir_table(s, sid, tbls[2].id, serveur_id=srv.id, nb_couverts=1)
    lg_extra = ajouter_article_commande_table(s, sid, cmd3.id, boiss.id, 1.0)
    fusionner_tables(s, sid, cmd3.id, cmd1.id)
    assert tbls[2].statut == "LIBRE"
    assert cmd1.nb_couverts == 4

    # 5. Demande d'addition
    demander_addition_table(s, sid, cmd1.id)
    assert tbls[1].statut == "ADDITION"
    s.commit()

    class _DM:
        def get_session(self):
            return Session()

    local_db = str(tmp_path / "resto_pos.db")
    # 6. Paiement partiel (Split Bill : 1 ligne) -> table reste occupée
    res_part = encaisser_commande_table(
        _DM(), s, sid, cmd1.id, mode_paiement="Espèces",
        ligne_ids_partiel=[lg_extra.id], local_db_path=local_db,
    )
    s.commit()
    assert res_part["table_liberee"] is False
    assert res_part["lignes_restantes"] == 2

    # 7. Paiement final du solde -> table libérée + 2 BL validés créés côté serveur
    res_fin = encaisser_commande_table(
        _DM(), s, sid, cmd1.id, mode_paiement="Carte bancaire",
        local_db_path=local_db,
    )
    s.commit()
    assert res_fin["table_liberee"] is True
    s.refresh(tbls[1])
    assert tbls[1].statut == "LIBRE"

    s2 = Session()
    try:
        assert s2.query(DocumentCommercial).filter_by(societe_id=sid, type_doc="BL", statut="VALIDE").count() == 2
        stats = calculer_statistiques_serveurs(s2, sid)
        assert len(stats) == 1
        assert stats[0]["serveur_nom"] == "Youssef"
        assert stats[0]["nb_tables"] == 1 and stats[0]["nb_couverts"] == 4
        assert stats[0]["commission"] > 0.0
    finally:
        s2.close()
        s.close()


def test_multi_cuisines_multi_bars_et_bons_80mm_separes(tmp_path):
    import os
    from pypdf import PdfReader
    from restauration_engine import creer_poste_preparation, imprimer_bons_preparation_par_poste

    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="COMPLEXE RESTO", identifiant_fiscal="7777777/R/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        zones = ensure_default_salle_et_tables(s, sid)
        z_salle, z_terrasse = zones[0], zones[1]
        tbl_terrasse: Any = s.query(TableRestaurant).filter_by(societe_id=sid, zone_id=z_terrasse.id).first()

        # Configurer 2 cuisines + 2 bars avec imprimantes dédiées
        creer_poste_preparation(s, sid, "CUISINE_CHAUDE", "Cuisine Chaude", "CUISINE", imprimante_nom="192.168.1.51:9100", est_defaut=True)
        creer_poste_preparation(s, sid, "PIZZERIA", "Four Pizzeria", "PIZZERIA", imprimante_nom="192.168.1.52:9100", categories_mots_cles="pizza,calzone")
        creer_poste_preparation(s, sid, "BAR_SALLE", "Bar Intérieur", "BAR", imprimante_nom="Epson_Bar_Salle", zone_id=z_salle.id, categories_mots_cles="boisson,café,jus")
        creer_poste_preparation(s, sid, "BAR_TERRASSE", "Bar Terrasse", "BAR", imprimante_nom="Epson_Bar_Terrasse", zone_id=z_terrasse.id, categories_mots_cles="boisson,café,jus")

        a_grill: Any = Article(societe_id=sid, reference="GRL-1", designation="Grillade Mixte", categorie="Plats Chauds", prix_vente_ht=25.0)
        a_pizza: Any = Article(societe_id=sid, reference="PIZ-1", designation="Pizza 4 Fromages", categorie="Pizzas", prix_vente_ht=18.0)
        a_jus: Any = Article(societe_id=sid, reference="JUS-1", designation="Jus Frais Orange", categorie="Boissons", prix_vente_ht=6.0)
        s.add_all([a_grill, a_pizza, a_jus])
        s.flush()

        # Commande prise sur une table de la TERRASSE avec 1 Grillade + 1 Pizza + 1 Jus
        cmd = ouvrir_table(s, sid, tbl_terrasse.id, nb_couverts=2)
        lg1 = ajouter_article_commande_table(s, sid, cmd.id, a_grill.id, 1.0, note_cuisson="À point")
        lg2 = ajouter_article_commande_table(s, sid, cmd.id, a_pizza.id, 1.0)
        lg3 = ajouter_article_commande_table(s, sid, cmd.id, a_jus.id, 2.0)

        assert lg1.poste_preparation == "CUISINE_CHAUDE"
        assert lg2.poste_preparation == "PIZZERIA"
        assert lg3.poste_preparation == "BAR_TERRASSE"  # routé vers Bar Terrasse grâce à zone_id !

        # Envoi en préparation -> 3 bons PDF 80 mm distincts (1 par poste avec son imprimante dédiée)
        bons = imprimer_bons_preparation_par_poste(s, sid, cmd.id, output_dir=str(tmp_path), auto_send_printer=False)
        assert len(bons) == 3
        by_code = {b["poste_code"]: b for b in bons}
        assert by_code["CUISINE_CHAUDE"]["imprimante_nom"] == "192.168.1.51:9100"
        assert by_code["PIZZERIA"]["imprimante_nom"] == "192.168.1.52:9100"
        assert by_code["BAR_TERRASSE"]["imprimante_nom"] == "Epson_Bar_Terrasse"
        for b in bons:
            assert os.path.exists(b["pdf_path"])
            txt = PdfReader(b["pdf_path"]).pages[0].extract_text() or ""
            assert b["poste_nom"].upper() in txt
    finally:
        s.close()
