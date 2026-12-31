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


def test_remise_serveur_et_encaissement_caisse_pos(tmp_path):
    """Vérifie le flux bidirectionnel POS <-> Restauration :
    1) Encaissement par un serveur -> table libérée, statut ENCAISSE_SERVEUR, aucun ticket/BL créé avant passage en caisse.
    2) Listage des tables ouvertes & remises serveurs depuis la caisse tactile POS.
    3) Validation de la remise serveur sur une caisse POS -> création du ticket POS (BL validé), statut PAYEE, caisse_id renseigné.
    """
    from models import CaissePoste, DepotStock
    from restauration_engine import (
        lister_tables_en_attente_caisse,
        marquer_encaisse_par_serveur,
        valider_encaissement_serveur_en_caisse,
    )

    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()

    try:
        soc: Any = Societe(raison_sociale="BISTROT POS", identifiant_fiscal="8888888/R/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        depot: Any = DepotStock(societe_id=sid, code="MAG-1", nom="Restaurant Principal")
        s.add(depot)
        s.flush()

        caisse: Any = CaissePoste(
            societe_id=sid, depot_id=int(depot.id),
            code="CAISSE-POS-1", nom="Caisse Principale Salle",
        )
        s.add(caisse)
        s.flush()

        ensure_default_salle_et_tables(s, sid)
        tbls: list[Any] = s.query(TableRestaurant).filter_by(societe_id=sid).order_by(TableRestaurant.id).all()
        srv = creer_serveur_restaurant(s, sid, "SRV2", "Sami", pin_code="1111")

        art: Any = Article(
            societe_id=sid, reference="PLT-1", designation="Couscous Agneau",
            categorie="Plats", prix_vente_ht=22.0, taux_tva=19.0,
        )
        s.add(art)
        s.flush()

        # Table 1 ouverte (restera ouverte pour vérifier tables_ouvertes)
        cmd_open = ouvrir_table(s, sid, tbls[0].id, serveur_id=srv.id, nb_couverts=2)
        ajouter_article_commande_table(s, sid, cmd_open.id, art.id, 1.0)

        # Table 2 ouverte puis encaissée par le serveur
        cmd_srv = ouvrir_table(s, sid, tbls[1].id, serveur_id=srv.id, nb_couverts=3)
        ajouter_article_commande_table(s, sid, cmd_srv.id, art.id, 2.0)

        marquer_encaisse_par_serveur(s, sid, cmd_srv.id, mode_paiement="Espèces")
        s.commit()

        # Table 2 libérée immédiatement, mais commande en attente de remise caisse (0 BL créé)
        s.refresh(tbls[1])
        s.refresh(cmd_srv)
        assert tbls[1].statut == "LIBRE"
        assert cmd_srv.statut == "ENCAISSE_SERVEUR"
        assert cmd_srv.mode_paiement_serveur == "Espèces"
        assert s.query(DocumentCommercial).filter_by(societe_id=sid, type_doc="BL").count() == 0

        # Vue Caisse Tactile : 1 table ouverte + 1 remise serveur en attente
        attente = lister_tables_en_attente_caisse(s, sid)
        assert len(attente["tables_ouvertes"]) == 1
        assert attente["tables_ouvertes"][0]["commande_id"] == cmd_open.id
        assert len(attente["remises_serveurs"]) == 1
        assert attente["remises_serveurs"][0]["commande_id"] == cmd_srv.id
        assert attente["remises_serveurs"][0]["serveur_nom"] == "Sami"

        class _DM:
            def get_session(self):
                return Session()

        # Validation de la remise serveur sur la caisse POS
        res = valider_encaissement_serveur_en_caisse(
            _DM(), s, sid, cmd_srv.id,
            caisse_id=int(caisse.id),
            caisse_code=str(caisse.code),
            caissier_nom="Caissier POS",
            local_db_path=str(tmp_path / "pos_remise.db"),
        )
        s.commit()

        assert res["statut"] == "PAYEE"
        assert res["commande_id"] == cmd_srv.id
        assert res["ticket"]["total_ttc"] > 0.0
        s.refresh(cmd_srv)
        assert cmd_srv.statut == "PAYEE"
        assert cmd_srv.caisse_id == caisse.id

        # Ticket officiel (BL validé) créé sur le serveur et file des remises vidée
        s2 = Session()
        try:
            assert s2.query(DocumentCommercial).filter_by(societe_id=sid, type_doc="BL", statut="VALIDE").count() == 1
            attente_apres = lister_tables_en_attente_caisse(s2, sid)
            assert len(attente_apres["remises_serveurs"]) == 0
            assert len(attente_apres["tables_ouvertes"]) == 1
        finally:
            s2.close()

        # 4) Suivi par serveur + Remise partielle X-Y (2 tables sur 3) puis solde
        from restauration_engine import (
            lister_suivi_remises_serveurs,
            valider_remise_groupee_serveur_en_caisse,
        )

        cmd_g1 = ouvrir_table(s, sid, tbls[2].id, serveur_id=srv.id, nb_couverts=2)
        ajouter_article_commande_table(s, sid, cmd_g1.id, art.id, 1.0)
        marquer_encaisse_par_serveur(s, sid, cmd_g1.id, mode_paiement="Espèces")

        cmd_g2 = ouvrir_table(s, sid, tbls[3].id, serveur_id=srv.id, nb_couverts=1)
        ajouter_article_commande_table(s, sid, cmd_g2.id, art.id, 2.0)
        marquer_encaisse_par_serveur(s, sid, cmd_g2.id, mode_paiement="Carte bancaire")

        cmd_g3 = ouvrir_table(s, sid, tbls[4].id, serveur_id=srv.id, nb_couverts=1)
        ajouter_article_commande_table(s, sid, cmd_g3.id, art.id, 1.0)
        marquer_encaisse_par_serveur(s, sid, cmd_g3.id, mode_paiement="Espèces")
        s.commit()

        stats_srv = calculer_statistiques_serveurs(s, sid)
        assert len(stats_srv) == 1
        assert stats_srv[0]["nb_tables_en_attente"] == 3
        assert stats_srv[0]["montant_a_remettre"] > 0.0

        suivi_att = lister_suivi_remises_serveurs(s, sid, serveur_id=int(srv.id), statut_filtre="ENCAISSE_SERVEUR")
        assert len(suivi_att) == 3

        # Le serveur présente seulement 2 tables sur 3 (X - Y)
        res_xy = valider_remise_groupee_serveur_en_caisse(
            _DM(), s, sid,
            commande_ids=[int(cmd_g1.id), int(cmd_g2.id)],
            caisse_id=int(caisse.id),
            caisse_code=str(caisse.code),
            caissier_nom="Caissier POS",
            local_db_path=str(tmp_path / "pos_remise_grp.db"),
        )
        assert res_xy["nb_commandes"] == 2
        assert res_xy["total_ttc"] > 0.0

        # La 3e table reste bien en attente chez le serveur
        s3 = Session()
        try:
            assert s3.query(DocumentCommercial).filter_by(societe_id=sid, type_doc="BL", statut="VALIDE").count() == 3
            restantes = lister_suivi_remises_serveurs(s3, sid, serveur_id=int(srv.id), statut_filtre="ENCAISSE_SERVEUR")
            assert len(restantes) == 1
            assert restantes[0]["commande_id"] == int(cmd_g3.id)
        finally:
            s3.close()

        # Fin de service : encaissement du solde restant du serveur
        res_solde = valider_remise_groupee_serveur_en_caisse(
            _DM(), s, sid,
            serveur_id=int(srv.id),
            caisse_id=int(caisse.id),
            caisse_code=str(caisse.code),
            caissier_nom="Caissier POS",
            local_db_path=str(tmp_path / "pos_remise_grp.db"),
        )
        assert res_solde["nb_commandes"] == 1

        s4 = Session()
        try:
            assert s4.query(DocumentCommercial).filter_by(societe_id=sid, type_doc="BL", statut="VALIDE").count() == 4
            assert len(lister_suivi_remises_serveurs(s4, sid, serveur_id=int(srv.id), statut_filtre="ENCAISSE_SERVEUR")) == 0
            suivi_payees = lister_suivi_remises_serveurs(s4, sid, serveur_id=int(srv.id), statut_filtre="PAYEE")
            assert len(suivi_payees) == 4
            assert all(r["caisse_code"] == "CAISSE-POS-1" for r in suivi_payees)
        finally:
            s4.close()
    finally:
        s.close()


def test_backup_et_mobile_encaisse_serveur(tmp_path):
    """Vérifie la sauvegarde/restauration dossier (6 tables Restauration) et l'endpoint mobile /api/table/encaisse-serveur."""
    import http.client
    import json
    from models import CaissePoste, CommandeTable, DepotStock, LigneCommandeTable, PostePreparation, ServeurRestaurant, ZoneSalle
    from restauration_engine import creer_poste_preparation
    from restauration_mobile_server import RestaurationMobileServer
    from societe_backup_manager import export_societe_complete, restore_societe_complete

    db_path = tmp_path / "resto_mob_bk.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="RESTO MOBILE BK", identifiant_fiscal="6666666/R/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        dep: Any = DepotStock(societe_id=sid, code="MAG-R", nom="Salle Principale")
        s.add(dep)
        s.flush()
        cai: Any = CaissePoste(societe_id=sid, depot_id=int(dep.id), code="POS-R1", nom="Caisse Resto")
        s.add(cai)
        s.flush()
        orig_cai_id = int(cai.id)

        zones = ensure_default_salle_et_tables(s, sid)
        srv = creer_serveur_restaurant(s, sid, "SRVM", "Nabil", pin_code="4321")
        creer_poste_preparation(s, sid, "BAR_MOB", "Bar Mobile", "BAR", zone_id=int(zones[0].id))
        art: Any = Article(societe_id=sid, reference="BRK-1", designation="Brik Thon", prix_vente_ht=4.0, taux_tva=19.0)
        s.add(art)
        s.flush()

        tbl: Any = s.query(TableRestaurant).filter_by(societe_id=sid).first()
        tid = int(tbl.id)
        cmd = ouvrir_table(s, sid, tid, serveur_id=int(srv.id), nb_couverts=2)
        cid = int(cmd.id)
        ajouter_article_commande_table(s, sid, cid, int(art.id), 3.0)
        cmd.caisse_id = orig_cai_id
        s.commit()
        s.close()

        class _DM:
            db_type = "sqlite"

            def get_session(self):
                return Session()

        # 1) Endpoint mobile /api/table/encaisse-serveur
        mob = RestaurationMobileServer(_DM(), sid, host="127.0.0.1", port=0)
        mob.start()
        try:
            assert mob._httpd is not None
            port = mob._httpd.server_address[1]
            # Sans jeton -> 401 obligatoire
            conn0 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn0.request(
                "POST",
                "/api/table/encaisse-serveur",
                body=json.dumps({"commande_id": cid, "mode_paiement": "Carte bancaire"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            resp0 = conn0.getresponse()
            resp0.read()
            conn0.close()
            assert resp0.status == 401

            # Connexion PIN -> jeton requis
            conn_l = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn_l.request(
                "POST",
                "/api/login",
                body=json.dumps({"pin": "4321"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            resp_l = conn_l.getresponse()
            login_data = json.loads(resp_l.read().decode("utf-8"))
            conn_l.close()
            assert resp_l.status == 200 and login_data["ok"] is True
            tok = str(login_data["token"])

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/table/encaisse-serveur",
                body=json.dumps({"commande_id": cid, "mode_paiement": "Carte bancaire"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Serveur-Token": tok},
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            conn.close()
            assert resp.status == 200, f"HTTP {resp.status}: {raw}"
            payload = json.loads(raw)
        finally:
            mob.stop()

        assert payload["ok"] is True
        assert payload["statut"] == "ENCAISSE_SERVEUR"
        assert payload["total_ttc"] > 0.0

        s_chk = Session()
        try:
            tbl_chk = s_chk.get(TableRestaurant, tid)
            cmd_chk = s_chk.get(CommandeTable, cid)
            assert tbl_chk is not None and tbl_chk.statut == "LIBRE"
            assert cmd_chk is not None and cmd_chk.mode_paiement_serveur == "Carte bancaire"
        finally:
            s_chk.close()

        # 2) Export + Restore copy (remapping complet des FK)
        bk_file = str(tmp_path / "resto_backup.json")
        export_societe_complete(_DM(), sid, bk_file)
        with open(bk_file, encoding="utf-8") as fh:
            bk_data = json.load(fh)
        res = restore_societe_complete(_DM(), bk_data, mode="copy", copy_mf="6666667/R/M/000", copy_nom="RESTO COPY")
        nsid = int(res["societe_id"])

        s_bk = Session()
        try:
            assert s_bk.query(ZoneSalle).filter_by(societe_id=nsid).count() == 2
            assert s_bk.query(ServeurRestaurant).filter_by(societe_id=nsid).count() == 1
            assert s_bk.query(TableRestaurant).filter_by(societe_id=nsid).count() == 12
            assert s_bk.query(PostePreparation).filter_by(societe_id=nsid).count() == 1
            cmd_copy: Any = s_bk.query(CommandeTable).filter_by(societe_id=nsid).first()
            assert cmd_copy is not None
            assert cmd_copy.statut == "ENCAISSE_SERVEUR"
            assert cmd_copy.mode_paiement_serveur == "Carte bancaire"
            assert cmd_copy.caisse_id is not None and int(cmd_copy.caisse_id) != orig_cai_id
            lg_copy: Any = s_bk.query(LigneCommandeTable).filter_by(societe_id=nsid).first()
            assert lg_copy is not None and lg_copy.article_id is not None
        finally:
            s_bk.close()
    finally:
        eng.dispose()


def test_regressions_logique_restauration_pos(tmp_path):
    """Tests de régression des erreurs de logique détectées lors de l'audit :
    - Paiement partiel puis Encaissé Serveur : montant_a_remettre = reste dû uniquement
    - Interdiction d'annuler une ligne déjà payée
    - Interdiction de fusionner/demander l'addition sur une commande clôturée ou ENCAISSE_SERVEUR
    - Cumul de montant_paye lors d'une fusion valide
    - Forçage manuel du poste CUISINE respecté pour un article boisson
    - Filtrage caisse_id sur get_rapport_z_jour
    """
    import pytest
    from pos_offline_manager import enregistrer_ticket_caisse, get_rapport_z_jour
    from restauration_engine import (
        lister_suivi_remises_serveurs,
        marquer_encaisse_par_serveur,
    )

    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="AUDIT RESTO", identifiant_fiscal="4444444/R/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        ensure_default_salle_et_tables(s, sid)
        tbls: list[Any] = s.query(TableRestaurant).filter_by(societe_id=sid).order_by(TableRestaurant.id).all()
        srv = creer_serveur_restaurant(s, sid, "SRVA", "Hedi", pin_code="7777")
        plat: Any = Article(societe_id=sid, reference="P-1", designation="Plat Royal", categorie="Plats", prix_vente_ht=10.0, taux_tva=19.0)
        cafe: Any = Article(societe_id=sid, reference="C-1", designation="Café Crème", categorie="Boissons", prix_vente_ht=5.0, taux_tva=19.0)
        s.add_all([plat, cafe])
        s.flush()

        # 1) Forçage manuel vers CUISINE respecté même pour un café
        cmd = ouvrir_table(s, sid, int(tbls[0].id), serveur_id=int(srv.id), nb_couverts=2)
        lg_p = ajouter_article_commande_table(s, sid, int(cmd.id), int(plat.id), 1.0)
        lg_c_forced = ajouter_article_commande_table(s, sid, int(cmd.id), int(cafe.id), 1.0, poste_preparation="CUISINE")
        assert lg_c_forced.poste_preparation == "CUISINE"
        s.commit()

        class _DM:
            def get_session(self):
                return Session()

        local_db = str(tmp_path / "audit_pos.db")
        # 2) Paiement partiel de la ligne plat (11.900 DT)
        res_part = encaisser_commande_table(
            _DM(), s, sid, int(cmd.id), mode_paiement="Espèces",
            ligne_ids_partiel=[int(lg_p.id)], local_db_path=local_db, caisse_id=10,
        )
        s.commit()
        assert res_part["table_liberee"] is False
        assert round(float(res_part["ticket"]["total_ttc"]), 3) == 11.9

        # Interdiction d'annuler la ligne déjà payée
        with pytest.raises(ValueError):
            changer_statut_preparation_ligne(s, sid, int(lg_p.id), "ANNULE")

        # 3) Encaissé Serveur sur le solde restant (5.950 DT, PAS 17.850 DT !)
        marquer_encaisse_par_serveur(s, sid, int(cmd.id), mode_paiement="Espèces")
        s.commit()

        stats = calculer_statistiques_serveurs(s, sid)
        assert stats[0]["montant_a_remettre"] == 5.95
        suivi = lister_suivi_remises_serveurs(s, sid, serveur_id=int(srv.id), statut_filtre="ENCAISSE_SERVEUR")
        assert suivi[0]["total_ttc"] == 5.95

        # Interdiction de demander l'addition ou de fusionner sur ENCAISSE_SERVEUR
        with pytest.raises(ValueError):
            demander_addition_table(s, sid, int(cmd.id))
        cmd2 = ouvrir_table(s, sid, int(tbls[1].id), serveur_id=int(srv.id))
        ajouter_article_commande_table(s, sid, int(cmd2.id), int(plat.id), 1.0)
        with pytest.raises(ValueError):
            fusionner_tables(s, sid, int(cmd.id), int(cmd2.id))

        # 4) Rapport Z strictement filtré par caisse_id
        enregistrer_ticket_caisse(
            _DM(), sid,
            [{"article_id": int(plat.id), "reference": "P-1", "designation": "Plat", "quantite": 1.0, "prix_vente_ht": 20.0, "taux_tva": 19.0}],
            mode_paiement="Espèces", local_db_path=local_db, caisse_id=20,
        )
        z10 = get_rapport_z_jour(sid, local_db_path=local_db, caisse_id=10)
        z20 = get_rapport_z_jour(sid, local_db_path=local_db, caisse_id=20)
        assert z10["total_ttc"] == 11.9
        assert z20["total_ttc"] == 23.8
    finally:
        s.close()
