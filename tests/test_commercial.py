# -*- coding: utf-8 -*-
"""Tests complets du Pack Gestion Commerciale, Stock & Production (`stock_production_engine`, `commercial_engine`, `commercial_pdf_qt`)."""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models import (
    Article,
    Base,
    DeclarationMensuelle,
    DepotStock,
    DocumentCommercial,
    FactureAchat,
    FactureVente,
    MouvementStock,
    NomenclatureLigne,
    OrdreFabrication,
    RetenueDetail,
    Societe,
    StatutDeclaration,
    StockDepot,
    Tiers,
)


@pytest.fixture
def comm_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_stock_cump_multi_depots_transfert_bom_et_of(comm_session):
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        TYPE_ARTICLE_PRODUCTION,
        TYPE_ARTICLE_SERVICE,
        ajouter_ligne_nomenclature,
        cloturer_ordre_fabrication,
        creer_ordre_fabrication,
        enregistrer_inventaire_depot,
        enregistrer_mouvement_stock,
        ensure_default_depot,
        get_stock_article_global,
        transferer_stock_depots,
    )
    from commercial_engine import generer_approvisionnements_depuis_besoins

    s = comm_session
    soc: Any = Societe(raison_sociale="ATELIER TUNIS SARL", identifiant_fiscal="1234567/A/M/000")
    s.add(soc)
    s.flush()

    dep1 = ensure_default_depot(s, soc.id)
    dep2: Any = DepotStock(societe_id=soc.id, code="ATELIER", nom="Atelier Production", type_depot="ATELIER")
    s.add(dep2)
    s.flush()

    mp_bois: Any = Article(
        societe_id=soc.id, reference="MP-BOIS", designation="Planche Bois",
        type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=20.0, stock_min=5.0, stock_max=30.0,
        compte_stock_sce="310000",
    )
    pf_table: Any = Article(
        societe_id=soc.id, reference="PF-TABLE", designation="Table Chêne",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=250.0, stock_min=2.0, stock_max=5.0,
        compte_stock_sce="355000",
    )
    srv: Any = Article(
        societe_id=soc.id, reference="SRV-LIV", designation="Livraison",
        type_article=TYPE_ARTICLE_SERVICE, prix_vente_ht=30.0,
    )
    s.add_all([mp_bois, pf_table, srv])
    s.flush()

    # 1. Entrées stock MP + recalcul CUMP exact : (10 * 20 + 10 * 30) / 20 = 25.000 DT
    enregistrer_mouvement_stock(s, soc.id, mp_bois.id, dep1.id, "ENTREE_ACHAT", 10.0, cout_unitaire=20.0)
    enregistrer_mouvement_stock(s, soc.id, mp_bois.id, dep1.id, "ENTREE_ACHAT", 10.0, cout_unitaire=30.0)
    stk_mp = get_stock_article_global(s, soc.id, mp_bois.id, depot_id=dep1.id)
    assert stk_mp["stock_physique"] == 20.0 and abs(stk_mp["cump"] - 25.0) <= 0.005

    # Service ignoré proprement
    assert enregistrer_mouvement_stock(s, soc.id, srv.id, dep1.id, "SORTIE_VENTE", -1.0) is None

    # 2. Transfert inter-dépôts vers Atelier
    transferer_stock_depots(s, soc.id, mp_bois.id, dep1.id, dep2.id, 12.0)
    assert get_stock_article_global(s, soc.id, mp_bois.id, depot_id=dep1.id)["stock_physique"] == 8.0
    assert get_stock_article_global(s, soc.id, mp_bois.id, depot_id=dep2.id)["stock_physique"] == 12.0

    # 3. BOM anti-cycle : 1 Table = 4 Planches Bois
    ajouter_ligne_nomenclature(s, soc.id, pf_table.id, mp_bois.id, quantite_requise=4.0)
    with pytest.raises(ValueError, match="Cycle"):
        ajouter_ligne_nomenclature(s, soc.id, pf_table.id, pf_table.id, 1.0)

    # 4. Création & Clôture OF (2 tables = 8 planches @ 25 DT = 200 DT MP + 40 DT MO + 20 DT frais = 260 DT -> 130 DT/table)
    of = creer_ordre_fabrication(s, soc.id, pf_table.id, quantite_prevue=2.0, depot_mp_id=dep2.id, depot_pf_id=dep1.id)
    assert of.statut == "PLANIFIE"
    cloturer_ordre_fabrication(s, soc.id, of.id, quantite_produite=2.0, heures_mo=2.0, taux_horaire_mo=20.0, frais_atelier=20.0)
    assert of.statut == "TERMINE"
    assert abs(of.cout_unitaire_revient - 130.0) <= 0.01
    assert get_stock_article_global(s, soc.id, mp_bois.id, depot_id=dep2.id)["stock_physique"] == 4.0
    stk_pf = get_stock_article_global(s, soc.id, pf_table.id, depot_id=dep1.id)
    assert stk_pf["stock_physique"] == 2.0 and abs(stk_pf["cump"] - 130.0) <= 0.01

    # 5. MRP hybride : demande 10 Tables (dispo 2 -> besoin 8 tables -> 32 MP requises, dispo 12 -> manque 20 MP -> OF + BC Fournisseur!)
    res_mrp = generer_approvisionnements_depuis_besoins(
        s, soc.id, lignes_demande=[{"article_id": pf_table.id, "quantite": 10.0}]
    )
    assert len(res_mrp["ordres_fabrication"]) == 1
    assert res_mrp["ordres_fabrication"][0].statut == "EN_ATTENTE_MP"
    assert len(res_mrp["bcs_fournisseurs"]) == 1

    # 6. Inventaire physique + OD comptable SCE équilibrée
    inv = enregistrer_inventaire_depot(
        s, soc.id, dep1.id, [{"article_id": pf_table.id, "quantite_comptee": 3.0}],
        date_mvt="2026-06-30", generer_od_comptable=True, exercice=2026,
    )
    assert inv["nb_ecarts"] == 1 and inv["ecriture_od_id"] is not None
    assert abs(inv["valeur_ecart_net"] - 130.0) <= 0.01


def test_cycle_achat_vente_immuabilite_multi_bl_reglement_tej_et_compta(comm_session):
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        facturer_multi_bons,
        modifier_document_brouillon,
        supprimer_document_brouillon,
        transformer_document,
        valider_document_commercial,
    )
    from comptabilite_engine import calculer_balance_generale, calculer_bilan_sce, synchroniser_ecritures_exercice
    from stock_production_engine import TYPE_ARTICLE_ACHAT, get_stock_article_global

    s = comm_session
    soc: Any = Societe(raison_sociale="DISTRIB PRO SARL", identifiant_fiscal="2345678/B/M/000", exiger_paiement_integral_livraison=False)
    s.add(soc)
    s.flush()
    cli: Any = Tiers(nom="CLIENT MED", type_tiers="Client", identifiant_fiscal="3333333/A/M/000")
    frn: Any = Tiers(nom="FOURNISSEUR NORD", type_tiers="Fournisseur", identifiant_fiscal="4444444/B/M/000")
    art: Any = Article(
        societe_id=soc.id, reference="PC-PRO", designation="PC Portable Pro",
        type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=1000.0, prix_vente_ht=1500.0, taux_tva=19.0,
    )
    s.add_all([cli, frn, art])
    s.flush()

    # 1. Cycle Achat : Devis -> BC -> BR (entrée stock 10 @ 1000 DT) -> Facture Achat (sans double entrée stock)
    da = creer_document_commercial(
        s, soc.id, "ACHAT", "DEVIS", "2026-03-01", frn.id, frn.nom,
        [{"article_id": art.id, "quantite": 10.0, "prix_unitaire_ht": 1000.0, "taux_tva": 19.0}],
    )
    valider_document_commercial(s, soc.id, da.id)
    bca = transformer_document(s, soc.id, da.id, "BC", date_doc="2026-03-02")
    valider_document_commercial(s, soc.id, bca.id)
    bra = transformer_document(s, soc.id, bca.id, "BR", date_doc="2026-03-05")
    valider_document_commercial(s, soc.id, bra.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 10.0

    fa_doc = transformer_document(s, soc.id, bra.id, "FACTURE", date_doc="2026-03-06")
    valider_document_commercial(s, soc.id, fa_doc.id)
    # Anti-double-stock : toujours 10 en stock !
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 10.0
    assert fa_doc.facture_achat_id is not None

    # Règlement Achat avec RS 1 % (TEJ)
    reg_a = enregistrer_reglement_commercial(
        s, soc.id, "FOURNISSEUR", frn.id, frn.nom, "2026-03-10", "Virement",
        imputations=[{"document_id": fa_doc.id, "montant": fa_doc.total_ttc}],
        taux_rs=1.0, reference="VIR-FA-01",
    )
    assert reg_a.retenue_detail_id is not None
    assert s.query(RetenueDetail).filter_by(id=reg_a.retenue_detail_id).count() == 1
    fa_dgi: Any = s.get(FactureAchat, fa_doc.facture_achat_id)
    assert abs(float(fa_dgi.montant_paye) - float(fa_doc.total_ttc)) <= 0.01

    # 2. Cycle Vente : BC (réserve 4) -> 2 BL partiels (2 + 2) -> Facture groupée Multi-BL (anti-double-déstockage)
    bcv = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-03-12", cli.id, cli.nom,
        [{"article_id": art.id, "quantite": 4.0, "prix_unitaire_ht": 1500.0, "taux_tva": 19.0}],
    )
    valider_document_commercial(s, soc.id, bcv.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_reserve"] == 4.0

    lg_id = int(bcv.lignes[0].id)
    bl1 = transformer_document(s, soc.id, bcv.id, "BL", quantites_partielles={lg_id: 2.0}, date_doc="2026-03-14")
    valider_document_commercial(s, soc.id, bl1.id)
    bl2 = transformer_document(s, soc.id, bcv.id, "BL", quantites_partielles={lg_id: 2.0}, date_doc="2026-03-16")
    valider_document_commercial(s, soc.id, bl2.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 6.0
    assert get_stock_article_global(s, soc.id, art.id)["stock_reserve"] == 0.0

    fv_doc = facturer_multi_bons(s, soc.id, [bl1.id, bl2.id], date_doc="2026-03-20")
    valider_document_commercial(s, soc.id, fv_doc.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 6.0  # Pas de double déstockage !
    assert fv_doc.facture_vente_id is not None
    assert s.get(FactureVente, fv_doc.facture_vente_id) is not None

    # 3. IMMUABILITÉ LÉGALE : impossible de modifier ou supprimer une facture validée
    with pytest.raises(ValueError, match="interdite"):
        modifier_document_brouillon(s, soc.id, fv_doc.id, [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1500.0}])
    with pytest.raises(ValueError, match="interdite"):
        supprimer_document_brouillon(s, soc.id, fv_doc.id)

    # Correction légale par Avoir retour stock (1 unité) -> réintègre le stock (6 -> 7)
    av_doc = transformer_document(
        s, soc.id, fv_doc.id, "AVOIR",
        quantites_partielles={int(fv_doc.lignes[0].id): 1.0},
        type_avoir="RETOUR_STOCK", date_doc="2026-03-25",
    )
    valider_document_commercial(s, soc.id, av_doc.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 7.0
    assert av_doc.facture_vente_id is not None

    # 4. Déclaration validée -> refuse toute nouvelle facture sur ce mois
    decl_mars: Any = s.get(DeclarationMensuelle, fv_doc.declaration_id)
    decl_mars.statut = StatutDeclaration.VALIDEE
    s.flush()
    fv_interdite = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE", "2026-03-28", cli.id, cli.nom,
        [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1500.0}],
    )
    with pytest.raises(ValueError, match="déjà"):
        valider_document_commercial(s, soc.id, fv_interdite.id)

    # 5. Synchronisation Comptabilité Générale SCE -> Balance & Bilan 100 % équilibrés
    res_sync = synchroniser_ecritures_exercice(s, soc.id, 2026)
    assert res_sync["ventes"] >= 2 and res_sync["achats"] >= 1 and res_sync["reglements"] >= 1
    bal = calculer_balance_generale(s, soc.id, 2026)
    bil = calculer_bilan_sce(s, soc.id, 2026)
    assert bal["equilibree"] is True and bil["equilibre"] is True


def test_exports_pdf_arrete_en_lettres_excel_et_gdbackup(tmp_path):
    import fitz
    from openpyxl import load_workbook
    from commercial_engine import creer_document_commercial, valider_document_commercial
    from commercial_pdf_qt import (
        exporter_commercial_excel,
        generer_document_commercial_pdf,
        generer_etat_stock_pdf,
        montant_en_lettres_tnd,
    )
    from societe_backup_manager import export_societe_complete, restore_societe_complete
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, ensure_default_depot, get_stock_article_global

    assert "Mille Cent Quatre-Vingt-Onze Dinars et Deux Cent Cinquante Millimes" == montant_en_lettres_tnd(1191.250)

    db_file = str(tmp_path / "comm_test.db")
    eng = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)

    class _MemDB:
        def get_session(self):
            return Session()

    dbm = _MemDB()
    s = dbm.get_session()
    try:
        soc: Any = Societe(raison_sociale="COMM PDF SARL", identifiant_fiscal="5555555/D/M/000")
        s.add(soc)
        s.flush()
        soc_id = int(soc.id)
        dep = ensure_default_depot(s, soc_id)
        art: Any = Article(societe_id=soc_id, reference="A-01", designation="Imprimante Laser", type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=400.0, prix_vente_ht=600.0)
        s.add(art)
        s.flush()
        enregistrer_mouvement_stock(s, soc_id, art.id, dep.id, "ENTREE_ACHAT", 5.0, cout_unitaire=400.0)
        fv = creer_document_commercial(s, soc_id, "VENTE", "FACTURE", "2026-04-05", None, "CLIENT TEST", [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 600.0}])
        valider_document_commercial(s, soc_id, fv.id)
        s.commit()

        p_pdf = str(tmp_path / "facture.pdf")
        p_stk = str(tmp_path / "stock.pdf")
        p_xls = str(tmp_path / "commercial.xlsx")
        generer_document_commercial_pdf(p_pdf, soc, fv, chiffre=True)
        stk_rows = [{"reference": art.reference, "designation": art.designation, "type_article": art.type_article, **get_stock_article_global(s, soc_id, art.id)}]
        generer_etat_stock_pdf(p_stk, soc, stk_rows)
        exporter_commercial_excel(p_xls, soc.raison_sociale, [fv], stk_rows, [])

        txt_f = "\n".join(p.get_text() for p in fitz.open(p_pdf))
        assert "FACTURE DE VENTE" in txt_f and "Dinars" in txt_f
        assert "ÉTAT DES STOCKS" in "\n".join(p.get_text() for p in fitz.open(p_stk))
        wb = load_workbook(p_xls)
        assert wb.sheetnames == ["Documents Commerciaux", "État des Stocks CUMP", "Ordres de Fabrication"]
    finally:
        s.close()

    # Aller-retour .gdbackup
    out_bk = str(tmp_path / "comm.gdbackup")
    export_societe_complete(dbm, soc_id, out_bk)
    with open(out_bk, "r", encoding="utf-8") as fh:
        bk_data = json.load(fh)
    res_r = restore_societe_complete(dbm, bk_data, mode="copy", copy_mf="5555556/D/M/000", copy_nom="COMM RESTAUREE")
    new_id = int(res_r["societe_id"])

    s2 = dbm.get_session()
    try:
        assert s2.query(DepotStock).filter_by(societe_id=new_id).count() == 1
        assert s2.query(Article).filter_by(societe_id=new_id).count() == 1
        assert s2.query(StockDepot).filter_by(societe_id=new_id).count() == 1
        assert s2.query(DocumentCommercial).filter_by(societe_id=new_id).count() == 1
        assert s2.query(MouvementStock).filter_by(societe_id=new_id).count() == 2
    finally:
        s2.close()
        eng.dispose()


def test_familles_sous_familles_heritage_tva_et_fiche_enrichie(comm_session):
    from models import FamilleArticle
    from stock_production_engine import creer_article_avec_heritage, creer_famille_article

    s = comm_session
    soc: Any = Societe(raison_sociale="CATALOGUE PRO SARL", identifiant_fiscal="7418529/H/M/000")
    s.add(soc)
    s.flush()

    # 1. Famille racine avec TVA 7 % + FODEC
    f_alim = creer_famille_article(
        s, soc.id, "ALIM", "Alimentaire", taux_tva_defaut=7.0, soumis_fodec_defaut=True, couleur_pos="#059669"
    )
    # 2. Sous-famille sans passer taux_tva_defaut -> hérite automatiquement 7 % + FODEC + couleur de ALIM !
    sf_bois = creer_famille_article(s, soc.id, "BOIS", "Boissons", parent_id=f_alim.id)
    assert float(sf_bois.taux_tva_defaut) == 7.0
    assert bool(sf_bois.soumis_fodec_defaut) is True
    assert str(sf_bois.couleur_pos) == "#059669"

    # 3. Article créé avec héritage depuis la sous-famille + champs enrichis
    art = creer_article_avec_heritage(
        s, soc.id, "JUS-01", "Jus d'Orange Bio 1L",
        famille_id=f_alim.id, sous_famille_id=sf_bois.id,
        description_detaillee="Pur jus pressé sans sucre ajouté, bouteille verre 1L.",
        image_path="images/jus_orange.png",
        marque="Cap Bon Bio",
        emplacement_depot="Allée B · Rayon 2",
        poids_kg=1.25,
        conditionnement_colis=12.0,
        garantie_mois=0,
        prix_achat_ht=2.5,
        prix_vente_ht=4.0,
    )
    assert float(art.taux_tva) == 7.0
    assert bool(art.soumis_fodec) is True
    assert art.famille_id == f_alim.id and art.sous_famille_id == sf_bois.id
    assert art.marque == "Cap Bon Bio" and art.image_path == "images/jus_orange.png"
    assert s.query(FamilleArticle).filter_by(societe_id=soc.id).count() == 2


def test_stock_par_magasin_et_global_reel_vs_virtuel(comm_session):
    from commercial_engine import creer_document_commercial, valider_document_commercial
    from stock_production_engine import (
        TYPE_ARTICLE_PRODUCTION,
        calculer_stock_par_magasin_article,
        creer_ordre_fabrication,
        enregistrer_mouvement_stock,
        get_stock_article_global,
    )

    s = comm_session
    soc: Any = Societe(raison_sociale="MULTI DEPOTS SARL", identifiant_fiscal="6543210/J/M/000")
    s.add(soc)
    s.flush()

    dep1: Any = DepotStock(societe_id=soc.id, code="CENTRE", nom="Magasin Centre", est_defaut=True)
    dep2: Any = DepotStock(societe_id=soc.id, code="LAC", nom="Magasin Lac")
    s.add_all([dep1, dep2])
    s.flush()

    art: Any = Article(
        societe_id=soc.id, reference="P-01", designation="Produit Multi-Magasins",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_achat_ht=50.0, prix_vente_ht=100.0,
    )
    s.add(art)
    s.flush()

    # Stock réel : DEP1 = 10, DEP2 = 5 -> Global Réel = 15
    enregistrer_mouvement_stock(s, soc.id, art.id, dep1.id, "ENTREE_ACHAT", 10.0, cout_unitaire=50.0)
    enregistrer_mouvement_stock(s, soc.id, art.id, dep2.id, "ENTREE_ACHAT", 5.0, cout_unitaire=50.0)

    # BC Client validé sur DEP1 (4 unités réservées)
    bcv = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-05-01", None, "Client A",
        [{"article_id": art.id, "quantite": 4.0, "prix_unitaire_ht": 100.0}],
        depot_id=dep1.id,
    )
    valider_document_commercial(s, soc.id, bcv.id)

    # BC Fournisseur validé sur DEP2 (8 unités attendues)
    bca = creer_document_commercial(
        s, soc.id, "ACHAT", "BC", "2026-05-02", None, "Fournisseur B",
        [{"article_id": art.id, "quantite": 8.0, "prix_unitaire_ht": 50.0}],
        depot_id=dep2.id,
    )
    valider_document_commercial(s, soc.id, bca.id)

    # OF planifié sur DEP1 (3 unités attendues)
    creer_ordre_fabrication(s, soc.id, art.id, quantite_prevue=3.0, depot_mp_id=dep1.id, depot_pf_id=dep1.id)

    st1 = get_stock_article_global(s, soc.id, art.id, depot_id=dep1.id)
    st2 = get_stock_article_global(s, soc.id, art.id, depot_id=dep2.id)
    stg = get_stock_article_global(s, soc.id, art.id, depot_id=None)

    assert st1["stock_reel"] == 10.0 and st1["stock_reserve"] == 4.0 and st1["stock_en_commande"] == 3.0 and st1["stock_virtuel"] == 9.0
    assert st2["stock_reel"] == 5.0 and st2["stock_reserve"] == 0.0 and st2["stock_en_commande"] == 8.0 and st2["stock_virtuel"] == 13.0
    assert stg["stock_reel"] == 15.0 and stg["stock_reserve"] == 4.0 and stg["stock_en_commande"] == 11.0 and stg["stock_virtuel"] == 22.0

    mat = calculer_stock_par_magasin_article(s, soc.id, art.id)
    assert len(mat["par_magasin"]) == 2 and mat["global"]["stock_virtuel"] == 22.0


def test_valorisation_cmup_fifo_et_lifo(comm_session):
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        VALO_CMUP,
        VALO_FIFO,
        VALO_LIFO,
        enregistrer_mouvement_stock,
        ensure_default_depot,
        get_stock_article_global,
    )

    s = comm_session
    soc: Any = Societe(raison_sociale="VALO STOCK SARL", identifiant_fiscal="1122334/K/M/000")
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)

    for meth, exp_out_val, exp_rem_val in (
        (VALO_CMUP, 1800.0, 1200.0),  # 12 * 150 = 1800 ; reste 8 * 150 = 1200
        (VALO_FIFO, 1400.0, 1600.0),  # 10*100 + 2*200 = 1400 ; reste 8 * 200 = 1600
        (VALO_LIFO, 2200.0, 800.0),   # 10*200 + 2*100 = 2200 ; reste 8 * 100 = 800
    ):
        art: Any = Article(
            societe_id=soc.id, reference=f"ART-{meth}", designation=f"Article {meth}",
            type_article=TYPE_ARTICLE_ACHAT, methode_valorisation=meth,
        )
        s.add(art)
        s.flush()
        enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 10.0, cout_unitaire=100.0, date_mvt="2026-01-10")
        enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 10.0, cout_unitaire=200.0, date_mvt="2026-01-20")
        m_out = enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "SORTIE_VENTE", -12.0, date_mvt="2026-01-25")
        assert m_out is not None and abs(float(m_out.valeur_totale) - exp_out_val) <= 0.01
        st = get_stock_article_global(s, soc.id, art.id, depot_id=dep.id)
        assert st["stock_reel"] == 8.0
        assert abs(st["valeur_stock"] - exp_rem_val) <= 0.01
        assert st["methode_valorisation"] == meth


def test_historique_mouvements_article_kardex_et_pdf(comm_session, tmp_path):
    from commercial_pdf_qt import generer_fiche_stock_article_pdf
    from models import DepotStock
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        VALO_FIFO,
        enregistrer_mouvement_stock,
        ensure_default_depot,
        get_historique_mouvements_article,
    )

    s = comm_session
    soc: Any = Societe(raison_sociale="KARDEX SARL", identifiant_fiscal="2233445/L/M/000")
    s.add(soc)
    s.flush()
    dep1 = ensure_default_depot(s, soc.id)
    dep2: Any = DepotStock(societe_id=soc.id, code="MAG2", nom="Magasin Sousse", type_depot="MAGASIN", actif=True)
    s.add(dep2)
    s.flush()

    art: Any = Article(
        societe_id=soc.id, reference="KDX-01", designation="Produit Kardex",
        type_article=TYPE_ARTICLE_ACHAT, methode_valorisation=VALO_FIFO,
    )
    s.add(art)
    s.flush()

    enregistrer_mouvement_stock(s, soc.id, art.id, dep1.id, "ENTREE_ACHAT", 10.0, cout_unitaire=50.0, date_mvt="2026-02-01", commentaire="Réception lot 1")
    enregistrer_mouvement_stock(s, soc.id, art.id, dep2.id, "ENTREE_ACHAT", 6.0, cout_unitaire=60.0, date_mvt="2026-02-05", commentaire="Réception Sousse")
    enregistrer_mouvement_stock(s, soc.id, art.id, dep1.id, "SORTIE_VENTE", -4.0, date_mvt="2026-02-10", commentaire="Vente comptoir")

    h_all = get_historique_mouvements_article(s, soc.id, art.id)
    assert h_all["totaux"]["nb_mouvements"] == 3
    assert h_all["totaux"]["total_entrees"] == 16.0
    assert h_all["totaux"]["total_sorties"] == 4.0
    assert h_all["article"]["stock_reel"] == 12.0
    assert len(h_all["couches_ouvertes"]) == 2

    h_dep1 = get_historique_mouvements_article(s, soc.id, art.id, depot_id=dep1.id, type_mvt="SORTIE_VENTE")
    assert h_dep1["totaux"]["nb_mouvements"] == 1
    assert h_dep1["mouvements"][0]["sens"] == "SORTIE"

    pdf_out = str(tmp_path / "fiche_stock_kdx.pdf")
    generer_fiche_stock_article_pdf(s, soc.id, art.id, pdf_out)
    assert os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 1000


def test_pieces_jointes_lignes_document_et_propagation(comm_session, tmp_path):
    from commercial_engine import (
        creer_document_commercial,
        parser_pieces_jointes_ligne,
        transformer_document,
        valider_document_commercial,
    )
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, ensure_default_depot

    s = comm_session
    soc: Any = Societe(raison_sociale="PJ DOC SARL", identifiant_fiscal="3344556/M/M/000")
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)
    art: Any = Article(
        societe_id=soc.id, reference="PJ-01", designation="Équipement sur mesure",
        type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=500.0,
    )
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 10.0, cout_unitaire=300.0)

    f1 = tmp_path / "plan_technique.pdf"
    f2 = tmp_path / "photo_prototype.png"
    f1.write_bytes(b"%PDF-1.4 test")
    f2.write_bytes(b"\x89PNG\r\n")

    dv = creer_document_commercial(
        s, soc.id, "VENTE", "DEVIS", "2026-03-01", None, "Client PJ",
        [{
            "article_id": art.id,
            "designation": art.designation,
            "quantite": 2.0,
            "prix_unitaire_ht": 500.0,
            "pieces_jointes": [
                {"nom": "plan_technique.pdf", "chemin": str(f1)},
                {"nom": "photo_prototype.png", "chemin": str(f2)},
            ],
        }],
        depot_id=dep.id,
    )
    pjs_dv = parser_pieces_jointes_ligne(dv.lignes[0].pieces_jointes_json)
    assert len(pjs_dv) == 2 and pjs_dv[0]["nom"] == "plan_technique.pdf"

    valider_document_commercial(s, soc.id, dv.id)
    bc = transformer_document(s, soc.id, dv.id, "BC")
    pjs_bc = parser_pieces_jointes_ligne(bc.lignes[0].pieces_jointes_json)
    assert len(pjs_bc) == 2 and pjs_bc[1]["nom"] == "photo_prototype.png"

    valider_document_commercial(s, soc.id, bc.id)
    fac = transformer_document(s, soc.id, bc.id, "FACTURE")
    pjs_fac = parser_pieces_jointes_ligne(fac.lignes[0].pieces_jointes_json)
    assert len(pjs_fac) == 2 and pjs_fac[0]["chemin"] == str(f1)


def test_bon_transfert_inter_magasins_workflow_stock_virtuel_et_pdf(comm_session, tmp_path):
    from commercial_pdf_qt import generer_bon_transfert_pdf
    from models import DepotStock
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        VALO_FIFO,
        creer_bon_transfert,
        enregistrer_mouvement_stock,
        ensure_default_depot,
        expedier_bon_transfert,
        get_stock_article_global,
        receptionner_bon_transfert,
    )

    s = comm_session
    soc: Any = Societe(raison_sociale="TRANSFERT SARL", identifiant_fiscal="4455667/N/M/000")
    s.add(soc)
    s.flush()
    dep1 = ensure_default_depot(s, soc.id)
    dep2: Any = DepotStock(societe_id=soc.id, code="SFAX", nom="Magasin Sfax", type_depot="MAGASIN", actif=True)
    s.add(dep2)
    s.flush()

    art1: Any = Article(societe_id=soc.id, reference="TR-01", designation="Article FIFO", type_article=TYPE_ARTICLE_ACHAT, methode_valorisation=VALO_FIFO)
    art2: Any = Article(societe_id=soc.id, reference="TR-02", designation="Article CMUP", type_article=TYPE_ARTICLE_ACHAT)
    s.add_all([art1, art2])
    s.flush()

    enregistrer_mouvement_stock(s, soc.id, art1.id, dep1.id, "ENTREE_ACHAT", 5.0, cout_unitaire=100.0, date_mvt="2026-04-01")
    enregistrer_mouvement_stock(s, soc.id, art1.id, dep1.id, "ENTREE_ACHAT", 5.0, cout_unitaire=200.0, date_mvt="2026-04-02")
    enregistrer_mouvement_stock(s, soc.id, art2.id, dep1.id, "ENTREE_ACHAT", 10.0, cout_unitaire=50.0, date_mvt="2026-04-01")

    bt = creer_bon_transfert(
        s, soc.id, dep1.id, dep2.id,
        [
            {"article_id": art1.id, "quantite": 6.0, "numero_lot": "LOT-A"},
            {"article_id": art2.id, "quantite": 4.0},
        ],
        date_transfert="2026-04-10",
        transporteur="Karim Ben Ali",
        immatriculation="215 TU 4512",
        motif="Réapprovisionnement Sfax",
    )
    assert bt.numero.startswith("BT-2026-") and bt.statut == "BROUILLON"

    # 1. Expédition : déstockage source (FIFO : 5*100 + 1*200 = 700 -> CU=116.667) + en transit sur virtuel Sfax
    expedier_bon_transfert(s, soc.id, bt.id, date_expedition="2026-04-10")
    assert bt.statut == "EXPEDIE"
    st1_src = get_stock_article_global(s, soc.id, art1.id, depot_id=dep1.id)
    st1_dst = get_stock_article_global(s, soc.id, art1.id, depot_id=dep2.id)
    assert st1_src["stock_reel"] == 4.0
    assert st1_dst["stock_reel"] == 0.0 and st1_dst["stock_en_commande"] == 6.0 and st1_dst["stock_virtuel"] == 6.0

    # 2. Réception à Sfax : entrée en stock réel + fin du transit
    receptionner_bon_transfert(s, soc.id, bt.id, date_reception="2026-04-11", receptionnaire="Sami Magasinier")
    assert bt.statut == "RECEPTIONNE"
    st1_dst2 = get_stock_article_global(s, soc.id, art1.id, depot_id=dep2.id)
    st2_dst2 = get_stock_article_global(s, soc.id, art2.id, depot_id=dep2.id)
    assert st1_dst2["stock_reel"] == 6.0 and st1_dst2["stock_en_commande"] == 0.0
    assert st2_dst2["stock_reel"] == 4.0 and st2_dst2["valeur_stock"] == 200.0

    # 3. PDF Bon de Transfert (valorisé & non valorisé)
    p1 = str(tmp_path / "bt_val.pdf")
    p2 = str(tmp_path / "bt_nonval.pdf")
    generer_bon_transfert_pdf(s, soc.id, bt.id, p1, valorise=True)
    generer_bon_transfert_pdf(s, soc.id, bt.id, p2, valorise=False)
    assert os.path.isfile(p1) and os.path.getsize(p1) > 1000
    assert os.path.isfile(p2) and os.path.getsize(p2) > 1000


def test_suspensions_tva_fodec_validite_expiration_et_pdf(comm_session, tmp_path):
    from commercial_engine import (
        creer_document_commercial,
        creer_suspension_tiers,
        get_suspension_valide_tiers,
        statut_validite_suspension,
    )
    from commercial_pdf_qt import generer_document_commercial_pdf
    from models import Tiers, TypeTiers
    from stock_production_engine import TYPE_ARTICLE_ACHAT, ensure_default_depot

    s = comm_session
    soc: Any = Societe(raison_sociale="SUSPENSION SARL", identifiant_fiscal="5566778/P/M/000")
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)
    clt: Any = Tiers(nom="Client Exportateur SA", type_tiers=TypeTiers.CLIENT, societe_id=soc.id, identifiant_fiscal="9988776/A/M/000")
    s.add(clt)
    s.flush()
    art: Any = Article(
        societe_id=soc.id, reference="FOD-01", designation="Produit soumis FODEC",
        type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=1000.0, taux_tva=19.0, soumis_fodec=True, taux_fodec=1.0,
    )
    s.add(art)
    s.flush()

    scan_pdf = tmp_path / "attestation_2026.pdf"
    scan_pdf.write_bytes(b"%PDF-1.4 attestation")

    # 1. Attestation valide du 01/01/2026 au 31/12/2026 (TVA suspendue, FODEC maintenu)
    susp_tva_only = creer_suspension_tiers(
        s, soc.id, clt.id,
        numero_autorisation="ATT-TVA-2026/001",
        date_delivrance="2026-01-02",
        date_debut="2026-01-01",
        date_expiration="2026-12-31",
        suspend_tva=True,
        suspend_fodec=False,
        bureau_controle="Bureau Contrôle Tunis 1",
        document_path=str(scan_pdf),
    )
    assert statut_validite_suspension(susp_tva_only, "2026-06-01")["statut"] == "VALIDE"
    assert statut_validite_suspension(susp_tva_only, "2026-12-15")["statut"] == "EXPIRE_BIENTOT"
    assert statut_validite_suspension(susp_tva_only, "2027-01-05")["statut"] == "EXPIREE"
    assert get_suspension_valide_tiers(s, soc.id, clt.id, "2026-06-01") is not None
    assert get_suspension_valide_tiers(s, soc.id, clt.id, "2027-01-05") is None

    # Facture avec suspension TVA uniquement -> TVA = 0, FODEC = 1% (10 DT)
    doc_ok = creer_document_commercial(
        s, soc.id, "VENTE", "FACTURE", "2026-06-01", clt.id, clt.nom,
        [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0}],
        depot_id=dep.id,
        regime_tva="SUSPENSION",
        suspension_tiers_id=int(susp_tva_only.id),
    )
    assert doc_ok.total_tva == 0.0 and doc_ok.total_fodec == 10.0 and doc_ok.total_ttc == 1010.0
    assert doc_ok.num_autorisation_suspension == "ATT-TVA-2026/001"

    # PDF avec mention légale DGI
    pdf_out = str(tmp_path / "facture_suspension.pdf")
    generer_document_commercial_pdf(pdf_out, soc, doc_ok)
    assert os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 1000

    # 2. Tentative de création après expiration -> bloquée !
    with pytest.raises(ValueError, match="non valide"):
        creer_document_commercial(
            s, soc.id, "VENTE", "FACTURE", "2027-01-10", clt.id, clt.nom,
            [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0}],
            depot_id=dep.id,
            regime_tva="SUSPENSION",
            suspension_tiers_id=int(susp_tva_only.id),
        )


def test_propagation_reglements_bc_vers_bl_et_facture_avant_et_apres_creation(comm_session):
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        transformer_document,
        valider_document_commercial,
    )
    from models import FactureVente
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, ensure_default_depot

    s = comm_session
    soc: Any = Societe(raison_sociale="PROPAG REG SARL", identifiant_fiscal="8899001/S/M/000", exiger_paiement_integral_livraison=False)
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)
    art: Any = Article(societe_id=soc.id, reference="PR-01", designation="Produit Test", type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=100.0, taux_tva=0.0)
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 50.0, cout_unitaire=50.0)

    # BC de 10 unités = 1000 DT (Export 0% pour calcul simple)
    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-06-01", None, "Client Cascade",
        [{"article_id": art.id, "quantite": 10.0, "prix_unitaire_ht": 100.0}],
        depot_id=dep.id, regime_tva="EXPORT",
    )
    valider_document_commercial(s, soc.id, bc.id)

    # 1. Acompte de 400 DT sur BC AVANT création du BL et de la Facture
    enregistrer_reglement_commercial(
        s, soc.id, "CLIENT", None, "Client Cascade", "2026-06-02", "Virement",
        [{"document_id": bc.id, "montant": 400.0}], est_acompte=True, reference="ACP-1",
    )
    assert bc.montant_paye == 400.0

    # Transformation BC -> BL -> Facture : l'acompte de 400 DT se reporte automatiquement !
    bl = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-06-05")
    assert bl.montant_paye == 400.0
    valider_document_commercial(s, soc.id, bl.id)

    fac = transformer_document(s, soc.id, bl.id, "FACTURE", date_doc="2026-06-06")
    assert fac.montant_paye == 400.0
    valider_document_commercial(s, soc.id, fac.id)
    fv: Any = s.get(FactureVente, fac.facture_vente_id)
    assert fv is not None and fv.montant_paye == 400.0

    # 2. Règlement du solde (600 DT) saisi sur le BC APRÈS création & validation du BL et de la Facture !
    enregistrer_reglement_commercial(
        s, soc.id, "CLIENT", None, "Client Cascade", "2026-06-10", "Chèque",
        [{"document_id": bc.id, "montant": 600.0}], reference="CHQ-SOLDE",
    )
    s.refresh(bl)
    s.refresh(fac)
    s.refresh(fv)
    assert bc.montant_paye == 1000.0
    assert bl.montant_paye == 1000.0
    assert fac.montant_paye == 1000.0
    assert fv.montant_paye == 1000.0


def test_bc_livraisons_partielles_multi_bl_et_remontee_reglements(comm_session):
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        facturer_multi_bons,
        transformer_document,
        valider_document_commercial,
    )
    from models import FactureVente
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, ensure_default_depot

    s = comm_session
    soc: Any = Societe(raison_sociale="MULTI BL REG SARL", identifiant_fiscal="9900112/T/M/000", exiger_paiement_integral_livraison=False)
    s.add(soc)
    s.flush()
    dep = ensure_default_depot(s, soc.id)
    art: Any = Article(societe_id=soc.id, reference="MB-01", designation="Produit Multi-BL", type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=100.0, taux_tva=0.0)
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 50.0, cout_unitaire=50.0)

    # BC 1000 DT livré en 2 BL : BL1 (400 DT) + BL2 (600 DT) -> Facture groupée (1000 DT)
    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-07-01", None, "Client Multi-BL",
        [{"article_id": art.id, "quantite": 10.0, "prix_unitaire_ht": 100.0}],
        depot_id=dep.id, regime_tva="EXPORT",
    )
    valider_document_commercial(s, soc.id, bc.id)
    lg_bc_id = int(bc.lignes[0].id)

    bl1 = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-07-02", quantites_partielles={lg_bc_id: 4.0})
    valider_document_commercial(s, soc.id, bl1.id)
    assert bc.statut == "PARTIEL"

    bl2 = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-07-05", quantites_partielles={lg_bc_id: 6.0})
    valider_document_commercial(s, soc.id, bl2.id)
    assert bc.statut == "TRANSFORME"

    fac = facturer_multi_bons(s, soc.id, [bl1.id, bl2.id], date_doc="2026-07-06")
    valider_document_commercial(s, soc.id, fac.id)
    fv: Any = s.get(FactureVente, fac.facture_vente_id)

    # 1. Paiement de 400 DT saisi sur BL1 -> descend à Facture + DGI ET remonte au BC !
    enregistrer_reglement_commercial(
        s, soc.id, "CLIENT", None, "Client Multi-BL", "2026-07-08", "Virement",
        [{"document_id": bl1.id, "montant": 400.0}], reference="VIR-BL1",
    )
    s.refresh(bc); s.refresh(bl1); s.refresh(bl2); s.refresh(fac); s.refresh(fv)
    assert bl1.montant_paye == 400.0 and fac.montant_paye == 400.0 and fv.montant_paye == 400.0 and bc.montant_paye == 400.0
    assert bl2.montant_paye == 0.0

    # 2. Solde de 600 DT saisi sur la Facture groupée -> remonte sur BL2 (BL1 déjà soldé) ET solde le BC !
    enregistrer_reglement_commercial(
        s, soc.id, "CLIENT", None, "Client Multi-BL", "2026-07-12", "Chèque",
        [{"document_id": fac.id, "montant": 600.0}], reference="CHQ-FAC",
    )
    s.refresh(bc); s.refresh(bl1); s.refresh(bl2); s.refresh(fac); s.refresh(fv)
    assert fac.montant_paye == 1000.0 and fv.montant_paye == 1000.0
    assert bl1.montant_paye == 400.0 and bl2.montant_paye == 600.0
    assert bc.montant_paye == 1000.0


def test_magasin_dates_livraison_bc_et_chauffeur_camion_bl_pdf(comm_session, tmp_path):
    from commercial_engine import (
        creer_document_commercial,
        modifier_document_brouillon,
        transformer_document,
        valider_document_commercial,
    )
    from commercial_pdf_qt import generer_document_commercial_pdf
    from models import DepotStock
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock

    s = comm_session
    soc: Any = Societe(raison_sociale="LOGISTIQUE SARL", identifiant_fiscal="4040404/D/M/000", exiger_paiement_integral_livraison=False)
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="MAG-NORD", nom="Magasin Ariana", actif=True)
    s.add(dep)
    s.flush()
    art: Any = Article(societe_id=soc.id, reference="LOG-01", designation="Palette Matériaux", type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=500.0)
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 20.0, cout_unitaire=300.0)

    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-08-01", None, "Client Chantier",
        [{"article_id": art.id, "quantite": 5.0, "prix_unitaire_ht": 500.0}],
        depot_id=dep.id,
        date_livraison_souhaitee="2026-08-10",
        date_livraison_planifiee="2026-08-11",
        adresse_livraison="Zone Industrielle Charguia 2 — Chantier Lot 14",
    )
    valider_document_commercial(s, soc.id, bc.id)
    assert bc.depot_id == dep.id and bc.date_livraison_souhaitee == "2026-08-10" and bc.date_livraison_planifiee == "2026-08-11"
    assert bc.adresse_livraison == "Zone Industrielle Charguia 2 — Chantier Lot 14"
    assert bc.date_livraison_effective is None

    bl = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-08-12")
    assert bl.adresse_livraison == "Zone Industrielle Charguia 2 — Chantier Lot 14"
    modifier_document_brouillon(
        s, soc.id, bl.id,
        [{"article_id": art.id, "quantite": 5.0, "prix_unitaire_ht": 500.0}],
        chauffeur_nom="Hassen Mansouri",
        camion_immatriculation="220 TU 8899",
    )
    valider_document_commercial(s, soc.id, bl.id)
    s.refresh(bc)
    assert bl.date_livraison_effective == "2026-08-12"
    assert bc.date_livraison_effective == "2026-08-12"
    assert bl.chauffeur_nom == "Hassen Mansouri" and bl.camion_immatriculation == "220 TU 8899"

    pdf_out = str(tmp_path / "bl_chauffeur_camion.pdf")
    generer_document_commercial_pdf(pdf_out, soc, bl, chiffre=False)
    assert os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 1000


def test_lancer_of_depuis_bc_et_autorisation_modif_production_pdf(comm_session, tmp_path):
    """Lancement OF direct depuis BC client + impression PDF OF + workflow autorisation
    modification BC (Commercial -> Responsable Production) + PDF Demande."""
    from commercial_engine import (
        creer_document_commercial,
        demander_autorisation_modif_bc,
        lancer_of_depuis_bon_commande,
        modifier_document_brouillon,
        statuer_demande_modif_bc,
        supprimer_document_brouillon,
        valider_document_commercial,
    )
    from commercial_pdf_qt import (
        generer_demande_modif_bc_pdf,
        generer_ordre_fabrication_pdf,
    )
    from models import DepotStock
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        TYPE_ARTICLE_PRODUCTION,
        ajouter_ligne_nomenclature,
        enregistrer_mouvement_stock,
    )

    s = comm_session
    soc: Any = Societe(raison_sociale="ATELIER INDUSTRIE SARL", identifiant_fiscal="5050505/E/M/000")
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="USINE-01", nom="Usine Principale", actif=True)
    s.add(dep)
    s.flush()

    mp: Any = Article(
        societe_id=soc.id, reference="MP-BOIS", designation="Panneau MDF",
        type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=40.0, prix_vente_ht=60.0,
    )
    pf: Any = Article(
        societe_id=soc.id, reference="PF-BUR", designation="Bureau Direction",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=850.0,
    )
    s.add_all([mp, pf])
    s.flush()
    ajouter_ligne_nomenclature(s, soc.id, pf.id, mp.id, quantite_requise=2.0)
    enregistrer_mouvement_stock(s, soc.id, mp.id, dep.id, "ENTREE_ACHAT", 50.0, cout_unitaire=40.0)

    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-09-01", None, "Client Entreprise",
        [{"article_id": pf.id, "quantite": 3.0, "prix_unitaire_ht": 850.0}],
        depot_id=dep.id,
        date_livraison_souhaitee="2026-09-15",
    )
    valider_document_commercial(s, soc.id, bc.id)

    # 1. Lancement direct OF depuis le BC + impression Fiche Atelier PDF
    res_of = lancer_of_depuis_bon_commande(s, soc.id, bc.id, pct_acompte_min=0.0)
    ofs = res_of["ofs_crees"]
    assert len(ofs) == 1
    of = ofs[0]
    assert int(of.document_vente_source_id) == int(bc.id)
    assert float(of.quantite_prevue) == 3.0

    pdf_of = str(tmp_path / "of_depuis_bc.pdf")
    mp_info = [
        {
            "reference": str(mp.reference),
            "designation": str(mp.designation),
            "quantite_theorique": 6.0,
            "quantite_consommee": 0.0,
            "cout_unitaire_cump": 40.0,
        }
    ]
    generer_ordre_fabrication_pdf(pdf_of, soc, of, pf, mp_info)
    assert os.path.isfile(pdf_of) and os.path.getsize(pdf_of) > 1000

    # 2. Modification / suppression directe bloquée tant que Production n'a pas autorisé
    with pytest.raises(ValueError, match="VALIDE|Production|interdite"):
        modifier_document_brouillon(
            s, soc.id, bc.id,
            [{"article_id": pf.id, "quantite": 4.0, "prix_unitaire_ht": 850.0}],
        )
    with pytest.raises(ValueError, match="VALIDE|Production|interdite"):
        supprimer_document_brouillon(s, soc.id, bc.id)

    # 3. Commercial soumet une demande d'autorisation au Responsable Production + PDF
    dm = demander_autorisation_modif_bc(
        s, soc.id, bc.id,
        demandeur_nom="Sami Commercial",
        motif_modification="Le client souhaite passer de 3 à 4 bureaux avant mise en coupe.",
    )
    assert dm.statut == "EN_ATTENTE_PRODUCTION"
    pdf_dm_attente = str(tmp_path / "demande_modif_bc_attente.pdf")
    generer_demande_modif_bc_pdf(s, soc.id, int(dm.id), pdf_dm_attente)
    assert os.path.isfile(pdf_dm_attente) and os.path.getsize(pdf_dm_attente) > 1000

    # 4. Responsable Production approuve -> déverrouille le BC en BROUILLON
    statuer_demande_modif_bc(
        s, soc.id, int(dm.id),
        approuver=True,
        responsable_production="Karim Resp. Production",
        commentaire="OK, coupe pas encore démarrée — OF à ajuster après modif.",
    )
    s.refresh(dm)
    s.refresh(bc)
    assert dm.statut == "AUTORISEE"
    assert bc.statut == "BROUILLON"

    # 5. Le commercial modifie le BC -> la demande passe à APPLIQUEE
    modifier_document_brouillon(
        s, soc.id, bc.id,
        [{"article_id": pf.id, "quantite": 4.0, "prix_unitaire_ht": 850.0}],
    )
    s.refresh(dm)
    s.refresh(bc)
    assert dm.statut == "APPLIQUEE"
    assert float(bc.total_ht) == 3400.0

    pdf_dm_signe = str(tmp_path / "demande_modif_bc_signe.pdf")
    generer_demande_modif_bc_pdf(s, soc.id, int(dm.id), pdf_dm_signe)
    assert os.path.isfile(pdf_dm_signe) and os.path.getsize(pdf_dm_signe) > 1000


def test_sync_auto_of_apres_modif_bc_et_rbac_production(comm_session):
    """Vérifie :
    1) RBAC opt-in `production_autoriser_modif_bc` (Admin & Responsable Production OK, Commercial/Invité refusé)
    2) Synchronisation automatique BC -> OF lors de la re-validation du BC modifié :
       - OF PLANIFIE ajusté (qté + lignes MP BOM recalculées)
       - Nouvel article PRODUCTION ajouté au BC -> nouvel OF auto-créé
       - Article retiré du BC -> OF PLANIFIE automatiquement ANNULE
       - OF EN_COURS en hausse -> OF complémentaire auto-créé pour l'écart
    """
    from types import SimpleNamespace
    from commercial_engine import (
        creer_document_commercial,
        demander_autorisation_modif_bc,
        lancer_of_depuis_bon_commande,
        modifier_document_brouillon,
        statuer_demande_modif_bc,
        valider_document_commercial,
    )
    from models import DepotStock, LigneOrdreFabrication, OrdreFabrication
    from permissions_manager import (
        PERMISSION_PROFILES,
        can_authorize_modif_bc_production,
        can_validate_caisse_direction_financiere,
        can_write_feature,
        serialize_permissions,
    )
    from stock_production_engine import (
        TYPE_ARTICLE_ACHAT,
        TYPE_ARTICLE_PRODUCTION,
        ajouter_ligne_nomenclature,
        enregistrer_mouvement_stock,
    )

    # 1. Vérification RBAC des 4 rôles métier : Commercial, Responsable Production, Financier, Comptable (+ Admin / Invité)
    u_admin = SimpleNamespace(is_admin=True, role="admin", permissions_json=None)
    u_prod = SimpleNamespace(
        is_admin=False,
        role="user",
        permissions_json=serialize_permissions(PERMISSION_PROFILES["Responsable Production"]),
    )
    u_comm = SimpleNamespace(
        is_admin=False,
        role="user",
        permissions_json=serialize_permissions(PERMISSION_PROFILES["Commercial"]),
    )
    u_fin = SimpleNamespace(
        is_admin=False,
        role="user",
        permissions_json=serialize_permissions(PERMISSION_PROFILES["Direction Financière / Financier"]),
    )
    u_cpt = SimpleNamespace(
        is_admin=False,
        role="user",
        permissions_json=serialize_permissions(PERMISSION_PROFILES["Comptable / Saisie"]),
    )
    u_guest = SimpleNamespace(is_admin=False, role="guest", permissions_json=None)

    # Séparation des tâches : Production (modif BC avec OF) vs Financier (validation caisse) vs Comptable (compta) vs Commercial (ventes)
    assert can_authorize_modif_bc_production(u_admin) is True
    assert can_authorize_modif_bc_production(u_prod) is True
    assert can_authorize_modif_bc_production(u_comm) is False
    assert can_authorize_modif_bc_production(u_fin) is False
    assert can_authorize_modif_bc_production(u_cpt) is False
    assert can_authorize_modif_bc_production(u_guest) is False

    assert can_validate_caisse_direction_financiere(u_admin) is True
    assert can_validate_caisse_direction_financiere(u_fin) is True
    assert can_validate_caisse_direction_financiere(u_comm) is False
    assert can_validate_caisse_direction_financiere(u_prod) is False
    assert can_validate_caisse_direction_financiere(u_cpt) is False
    assert can_validate_caisse_direction_financiere(u_guest) is False

    assert can_write_feature(u_comm, "commercial") is True
    assert can_write_feature(u_comm, "comptabilite") is False
    assert can_write_feature(u_cpt, "comptabilite") is True
    assert can_write_feature(u_fin, "recouvrement") is True
    assert can_write_feature(u_prod, "commercial") is True

    # 2. Setup BC + 2 produits finis + BOM
    s = comm_session
    soc: Any = Societe(raison_sociale="USINE SYNC SARL", identifiant_fiscal="6060606/F/M/000")
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="USINE-S", nom="Usine Sync", actif=True)
    s.add(dep)
    s.flush()

    mp: Any = Article(
        societe_id=soc.id, reference="MP-ALU", designation="Profilé Alu",
        type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=25.0, prix_vente_ht=40.0,
    )
    pf1: Any = Article(
        societe_id=soc.id, reference="PF-FEN", designation="Fenêtre Alu",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=400.0,
    )
    pf2: Any = Article(
        societe_id=soc.id, reference="PF-POR", designation="Porte Alu",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=700.0,
    )
    s.add_all([mp, pf1, pf2])
    s.flush()
    ajouter_ligne_nomenclature(s, soc.id, pf1.id, mp.id, quantite_requise=2.0)
    ajouter_ligne_nomenclature(s, soc.id, pf2.id, mp.id, quantite_requise=3.0)
    enregistrer_mouvement_stock(s, soc.id, mp.id, dep.id, "ENTREE_ACHAT", 100.0, cout_unitaire=25.0)

    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-10-01", None, "Promoteur Immo",
        [{"article_id": pf1.id, "quantite": 3.0, "prix_unitaire_ht": 400.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc.id)
    of1 = lancer_of_depuis_bon_commande(s, soc.id, bc.id, pct_acompte_min=0.0)["ofs_crees"][0]
    assert float(of1.quantite_prevue) == 3.0

    # Étape A : Autorisation Production -> hausse pf1 (3 -> 5) + ajout pf2 (2) -> re-validation BC
    dm1 = demander_autorisation_modif_bc(s, soc.id, bc.id, "Sami", "Ajout portes + hausse fenêtres")
    statuer_demande_modif_bc(s, soc.id, int(dm1.id), True, "Karim Prod", "OK avant lancement coupe")
    modifier_document_brouillon(
        s, soc.id, bc.id,
        [
            {"article_id": pf1.id, "quantite": 5.0, "prix_unitaire_ht": 400.0},
            {"article_id": pf2.id, "quantite": 2.0, "prix_unitaire_ht": 700.0},
        ],
    )
    bc_v = valider_document_commercial(s, soc.id, bc.id)
    sync1 = getattr(bc_v, "_sync_of_result", {})
    assert str(of1.numero) in sync1.get("ofs_mis_a_jour", [])
    assert len(sync1.get("ofs_crees", [])) == 1

    s.refresh(of1)
    assert float(of1.quantite_prevue) == 5.0
    lignes_of1 = s.query(LigneOrdreFabrication).filter_by(ordre_fabrication_id=int(of1.id)).all()
    assert len(lignes_of1) == 1 and float(lignes_of1[0].quantite_theorique) == 10.0

    of2 = (
        s.query(OrdreFabrication)
        .filter_by(societe_id=soc.id, document_vente_source_id=int(bc.id), article_pf_id=int(pf2.id))
        .first()
    )
    assert of2 is not None and float(of2.quantite_prevue) == 2.0

    # Étape B : of1 passe EN_COURS ; on augmente pf1 (5 -> 8) et on retire pf2 -> OF complémentaire (+3) + of2 ANNULE
    of1.statut = "EN_COURS"
    s.flush()
    dm2 = demander_autorisation_modif_bc(s, soc.id, bc.id, "Sami", "Annulation portes + 3 fenêtres supp.")
    statuer_demande_modif_bc(s, soc.id, int(dm2.id), True, "Karim Prod", "OK OF complémentaire")
    modifier_document_brouillon(
        s, soc.id, bc.id,
        [{"article_id": pf1.id, "quantite": 8.0, "prix_unitaire_ht": 400.0}],
    )
    bc_v2 = valider_document_commercial(s, soc.id, bc.id)
    sync2 = getattr(bc_v2, "_sync_of_result", {})
    assert str(of2.numero) in sync2.get("ofs_annules", [])
    assert len(sync2.get("ofs_crees", [])) == 1

    s.refresh(of2)
    assert str(of2.statut) == "ANNULE"
    ofs_pf1 = (
        s.query(OrdreFabrication)
        .filter_by(societe_id=soc.id, document_vente_source_id=int(bc.id), article_pf_id=int(pf1.id))
        .order_by(OrdreFabrication.id.asc())
        .all()
    )
    assert len(ofs_pf1) == 2
    assert float(ofs_pf1[0].quantite_prevue) == 5.0
    assert float(ofs_pf1[1].quantite_prevue) == 3.0


def test_blocage_production_seuil_acompte_et_double_accord_commercial_financier(comm_session, tmp_path):
    """Vérifie que le lancement de la production (OF) est bloqué tant que le % d'acompte requis
    n'est pas payé, sauf DOUBLE ACCORD (Visa Commercial + Visa Direction Financière)."""
    from types import SimpleNamespace
    from commercial_engine import (
        creer_document_commercial,
        demander_derogation_lancement_production,
        enregistrer_reglement_commercial,
        lancer_of_depuis_bon_commande,
        statuer_derogation_lancement_production,
        valider_document_commercial,
        verifier_eligibilite_lancement_production,
    )
    from commercial_pdf_qt import generer_derogation_production_pdf
    from models import DepotStock
    from permissions_manager import (
        PERMISSION_PROFILES,
        can_approve_derogation_prod_commercial,
        can_approve_derogation_prod_financier,
        serialize_permissions,
    )
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION

    # 1. RBAC séparation des visas Commercial vs Financier
    u_comm = SimpleNamespace(is_admin=False, role="user", permissions_json=serialize_permissions(PERMISSION_PROFILES["Commercial"]))
    u_fin = SimpleNamespace(is_admin=False, role="user", permissions_json=serialize_permissions(PERMISSION_PROFILES["Direction Financière / Financier"]))
    u_prod = SimpleNamespace(is_admin=False, role="user", permissions_json=serialize_permissions(PERMISSION_PROFILES["Responsable Production"]))
    assert can_approve_derogation_prod_commercial(u_comm) is True
    assert can_approve_derogation_prod_commercial(u_fin) is False
    assert can_approve_derogation_prod_commercial(u_prod) is False
    assert can_approve_derogation_prod_financier(u_fin) is True
    assert can_approve_derogation_prod_financier(u_comm) is False
    assert can_approve_derogation_prod_financier(u_prod) is False

    # 2. Société avec seuil 30 % par défaut
    s = comm_session
    soc: Any = Societe(raison_sociale="INDUS ACOMPTE SARL", identifiant_fiscal="7070707/G/M/000", pct_acompte_min_production=30.0)
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="US-AC", nom="Usine Acompte", actif=True)
    s.add(dep)
    s.flush()
    pf: Any = Article(
        societe_id=soc.id, reference="PF-MACH", designation="Machine Sur Mesure",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=1000.0, taux_tva=0.0,
    )
    s.add(pf)
    s.flush()

    bc1 = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-11-01", None, "Client VIP",
        [{"article_id": pf.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc1.id)

    # 0 % payé -> bloqué
    with pytest.raises(ValueError, match="acompte insuffisant"):
        lancer_of_depuis_bon_commande(s, soc.id, bc1.id)

    # 10 % payé (100 / 1000 DT) -> toujours bloqué (< 30 %)
    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client VIP",
        date_reglement="2026-11-02", mode_paiement="Virement",
        imputations=[{"document_id": int(bc1.id), "montant": 100.0}],
        est_acompte=True, reference="AC-10PCT",
    )
    assert verifier_eligibilite_lancement_production(s, soc.id, bc1.id)["autorise"] is False
    with pytest.raises(ValueError, match="acompte insuffisant"):
        lancer_of_depuis_bon_commande(s, soc.id, bc1.id)

    # Demande dérogation : Visa Commercial SEUL -> toujours bloqué
    dg = demander_derogation_lancement_production(s, soc.id, bc1.id, "Sami Commercial", "Client grand compte historique, virement 40% en cours.")
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "COMMERCIAL", True, "Sami Commercial", "OK commercial")
    assert dg.statut_global == "EN_ATTENTE"
    with pytest.raises(ValueError, match="acompte insuffisant"):
        lancer_of_depuis_bon_commande(s, soc.id, bc1.id)

    # Visa Direction Financière -> APPROUVEE -> lancement OF débloqué + PDF
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "FINANCIER", True, "Amira DAF", "Accord exceptionnel validé")
    assert dg.statut_global == "APPROUVEE"
    res1 = lancer_of_depuis_bon_commande(s, soc.id, bc1.id)
    assert res1["nb_of"] == 1

    pdf_dg = str(tmp_path / "derogation_prod.pdf")
    generer_derogation_production_pdf(s, soc.id, int(dg.id), pdf_dg)
    assert os.path.isfile(pdf_dg) and os.path.getsize(pdf_dg) > 1000

    # 3. Second BC avec >= 30 % payé (350 / 1000 DT) -> lancement OF autorisé directement sans dérogation
    bc2 = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-11-05", None, "Client Standard",
        [{"article_id": pf.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc2.id)
    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Standard",
        date_reglement="2026-11-05", mode_paiement="Chèque",
        imputations=[{"document_id": int(bc2.id), "montant": 350.0}],
        est_acompte=True, reference="AC-35PCT",
    )
    res2 = lancer_of_depuis_bon_commande(s, soc.id, bc2.id)
    assert res2["nb_of"] == 1


def test_blocage_livraison_avant_paiement_integral_et_double_accord_commercial_financier(comm_session, tmp_path):
    """Vérifie que la livraison (validation BL Vente) est bloquée tant que le paiement n'est pas intégral (100 %),
    sauf DOUBLE ACCORD (Visa Commercial + Visa Direction Financière) sur le BL ou son BC source."""
    from commercial_engine import (
        creer_document_commercial,
        demander_derogation_lancement_production,
        enregistrer_reglement_commercial,
        statuer_derogation_lancement_production,
        transformer_document,
        valider_document_commercial,
        verifier_eligibilite_livraison,
    )
    from commercial_pdf_qt import generer_derogation_production_pdf
    from models import DepotStock
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock

    s = comm_session
    soc: Any = Societe(raison_sociale="LIVRAISON STRICT SARL", identifiant_fiscal="8080808/H/M/000")
    s.add(soc)
    s.flush()
    assert bool(soc.exiger_paiement_integral_livraison) is True

    dep: Any = DepotStock(societe_id=soc.id, code="MAG-LIV", nom="Magasin Livraison", actif=True)
    s.add(dep)
    s.flush()
    art: Any = Article(
        societe_id=soc.id, reference="ART-LIV", designation="Équipement Pro",
        type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=1000.0, taux_tva=0.0,
    )
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 10.0, cout_unitaire=600.0)

    # 1. BC + BL avec 0 % puis 50 % payé -> validation BL bloquée
    bc1 = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-01", None, "Client Crédit",
        [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc1.id)
    bl1 = transformer_document(s, soc.id, bc1.id, "BL", date_doc="2026-12-02")

    with pytest.raises(ValueError, match="paiement intégral requis"):
        valider_document_commercial(s, soc.id, bl1.id)

    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Crédit",
        date_reglement="2026-12-02", mode_paiement="Virement",
        imputations=[{"document_id": int(bc1.id), "montant": 500.0}],
        est_acompte=True, reference="AC-50PCT",
    )
    assert verifier_eligibilite_livraison(s, soc.id, bl1.id)["autorise"] is False
    with pytest.raises(ValueError, match="paiement intégral requis"):
        valider_document_commercial(s, soc.id, bl1.id)

    # 2. Demande de dérogation LIVRAISON_AVANT_PAIEMENT : Visa Commercial seul -> toujours bloqué
    dg = demander_derogation_lancement_production(
        s, soc.id, bl1.id, "Sami Commercial", "Client paie le solde à 30 jours par traite avalisée.",
        type_derogation="LIVRAISON_AVANT_PAIEMENT",
    )
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "COMMERCIAL", True, "Sami Commercial", "OK commercial")
    assert dg.statut_global == "EN_ATTENTE"
    with pytest.raises(ValueError, match="paiement intégral requis"):
        valider_document_commercial(s, soc.id, bl1.id)

    # 3. Visa Financier -> APPROUVEE -> BL validé + PDF généré
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "FINANCIER", True, "Amira DAF", "Traite reçue, OK livraison")
    assert dg.statut_global == "APPROUVEE"
    valider_document_commercial(s, soc.id, bl1.id)
    assert bl1.statut == "VALIDE"

    pdf_dg = str(tmp_path / "derogation_livraison.pdf")
    generer_derogation_production_pdf(s, soc.id, int(dg.id), pdf_dg)
    assert os.path.isfile(pdf_dg) and os.path.getsize(pdf_dg) > 1000

    # 4. Second BC/BL payé à 100 % -> validation BL autorisée directement sans dérogation
    bc2 = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-03", None, "Client Comptant",
        [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc2.id)
    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Comptant",
        date_reglement="2026-12-03", mode_paiement="Virement",
        imputations=[{"document_id": int(bc2.id), "montant": 1000.0}],
        est_acompte=True, reference="SOLDE-100PCT",
    )
    bl2 = transformer_document(s, soc.id, bc2.id, "BL", date_doc="2026-12-03")
    valider_document_commercial(s, soc.id, bl2.id)
    assert bl2.statut == "VALIDE"


def test_modification_bc_partiellement_livre_reliquat_uniquement(comm_session):
    """Vérifie la règle sur un BC partiellement livré (statut PARTIEL) :
      • Modification interdite si on tente de supprimer un article déjà livré ou de descendre sous `quantite_livree`
      • Suppression du BC interdite dès qu'une livraison existe
      • Modification autorisée sur le reliquat non livré (préserve `quantite_livree` et restaure `PARTIEL` ou `TRANSFORME`)
      • BC totalement livré (`TRANSFORME`) : demande de modification refusée.
    """
    from commercial_engine import (
        creer_document_commercial,
        demander_autorisation_modif_bc,
        lancer_of_depuis_bon_commande,
        modifier_document_brouillon,
        statuer_demande_modif_bc,
        supprimer_document_brouillon,
        transformer_document,
        valider_document_commercial,
    )
    from models import DepotStock, LigneDocumentCommercial
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION, enregistrer_mouvement_stock

    s = comm_session
    soc: Any = Societe(
        raison_sociale="RELIQUAT SARL",
        identifiant_fiscal="9090909/J/M/000",
        pct_acompte_min_production=0.0,
        exiger_paiement_integral_livraison=False,
    )
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="DEP-REL", nom="Dépôt Reliquat", actif=True)
    s.add(dep)
    s.flush()
    pf: Any = Article(
        societe_id=soc.id, reference="PF-REL", designation="Produit Reliquat",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=200.0, taux_tva=0.0,
    )
    s.add(pf)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, pf.id, dep.id, "ENTREE_PRODUCTION", 20.0, cout_unitaire=100.0)

    # BC pour 10 unités -> lancement OF -> livraison partielle de 4 unités (BC passe PARTIEL)
    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-10", None, "Client Partiel",
        [{"article_id": pf.id, "quantite": 10.0, "prix_unitaire_ht": 200.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc.id)
    lancer_of_depuis_bon_commande(s, soc.id, bc.id)

    lg_bc0 = s.query(LigneDocumentCommercial).filter_by(document_id=int(bc.id)).first()
    assert lg_bc0 is not None
    bl1 = transformer_document(s, soc.id, bc.id, "BL", quantites_partielles={int(lg_bc0.id): 4.0}, date_doc="2026-12-11")
    valider_document_commercial(s, soc.id, bl1.id)
    s.refresh(bc)
    assert bc.statut == "PARTIEL"

    # Autorisation Production -> déverrouille BC en BROUILLON
    dm = demander_autorisation_modif_bc(s, soc.id, bc.id, "Sami", "Ajustement du reliquat non livré")
    statuer_demande_modif_bc(s, soc.id, int(dm.id), True, "Karim Prod", "OK reliquat")

    # Interdit de supprimer le BC déjà partiellement livré
    with pytest.raises(ValueError, match="Suppression interdite"):
        supprimer_document_brouillon(s, soc.id, bc.id)

    # Interdit de descendre sous les 4 unités déjà livrées (ex. 3)
    with pytest.raises(ValueError, match="reliquat non livré"):
        modifier_document_brouillon(
            s, soc.id, bc.id,
            [{"article_id": pf.id, "quantite": 3.0, "prix_unitaire_ht": 200.0, "taux_tva": 0.0}],
        )

    # Autorisé de réduire le reliquat de 10 à 7 (>= 4 livrées) -> quantite_livree=4 préservée et statut redevient PARTIEL
    modifier_document_brouillon(
        s, soc.id, bc.id,
        [{"article_id": pf.id, "quantite": 7.0, "prix_unitaire_ht": 200.0, "taux_tva": 0.0}],
    )
    valider_document_commercial(s, soc.id, bc.id)
    s.refresh(bc)
    assert bc.statut == "PARTIEL"
    lg_bc1 = s.query(LigneDocumentCommercial).filter_by(document_id=int(bc.id)).first()
    assert lg_bc1 is not None and float(lg_bc1.quantite) == 7.0 and float(lg_bc1.quantite_livree) == 4.0

    # Si on livre les 3 unités restantes -> BC devient TRANSFORME -> toute demande de modif est refusée
    bl2 = transformer_document(s, soc.id, bc.id, "BL", quantites_partielles={int(lg_bc1.id): 3.0}, date_doc="2026-12-12")
    valider_document_commercial(s, soc.id, bl2.id)
    s.refresh(bc)
    assert bc.statut == "TRANSFORME"
    with pytest.raises(ValueError, match="entièrement livré"):
        demander_autorisation_modif_bc(s, soc.id, bc.id, "Sami", "Tentative sur BC soldé")


def test_bon_retour_client_sur_bl_valide_reintegration_stock_et_bc(comm_session, tmp_path):
    """Vérifie qu'un BL validé ne peut être supprimé, mais qu'un Bon de Retour Client (`RETOUR`)
    sur ce BL réintègre automatiquement le stock, libère le reliquat sur le BC parent,
    empêche la facturation des quantités retournées et génère son PDF A4."""
    from commercial_engine import (
        creer_document_commercial,
        supprimer_document_brouillon,
        transformer_document,
        valider_document_commercial,
    )
    from commercial_pdf_qt import generer_document_commercial_pdf
    from models import DepotStock, LigneDocumentCommercial
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock, get_stock_article_global

    s = comm_session
    soc: Any = Societe(
        raison_sociale="RETOUR CLIENT SARL",
        identifiant_fiscal="1112223/K/M/000",
        exiger_paiement_integral_livraison=False,
    )
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="MAG-RET", nom="Magasin Retour", actif=True)
    s.add(dep)
    s.flush()
    art: Any = Article(
        societe_id=soc.id, reference="ART-RET", designation="Article Retournable",
        type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=100.0, taux_tva=0.0,
    )
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 20.0, cout_unitaire=60.0)

    # 1. BC 10 -> BL 10 validé (stock 20 -> 10, BC TRANSFORME)
    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-15", None, "Client Retour",
        [{"article_id": art.id, "quantite": 10.0, "prix_unitaire_ht": 100.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc.id)
    bl = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-12-16")
    valider_document_commercial(s, soc.id, bl.id)
    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 10.0
    s.refresh(bc)
    assert bc.statut == "TRANSFORME"

    # Suppression du BL validé strictement interdite
    with pytest.raises(ValueError, match="interdite"):
        supprimer_document_brouillon(s, soc.id, bl.id)

    # 2. Bon de Retour Client partiel de 4 unités sur le BL validé -> stock 10 -> 14, BC redevient PARTIEL (livré=6)
    lg_bl = s.query(LigneDocumentCommercial).filter_by(document_id=int(bl.id)).first()
    assert lg_bl is not None
    brv = transformer_document(s, soc.id, bl.id, "RETOUR", quantites_partielles={int(lg_bl.id): 4.0}, date_doc="2026-12-17")
    assert brv.numero.startswith("BRV-")
    valider_document_commercial(s, soc.id, brv.id)

    assert get_stock_article_global(s, soc.id, art.id)["stock_physique"] == 14.0
    s.refresh(bc)
    s.refresh(bl)
    assert bc.statut == "PARTIEL"
    lg_bc = s.query(LigneDocumentCommercial).filter_by(document_id=int(bc.id)).first()
    assert lg_bc is not None and float(lg_bc.quantite_livree) == 6.0

    # 3. La facturation du BL ne facture que les 6 unités nettes (non retournées) !
    fac = transformer_document(s, soc.id, bl.id, "FACTURE", date_doc="2026-12-18")
    assert float(fac.total_ht) == 600.0

    # 4. Impression PDF du Bon de Retour Client
    pdf_ret = str(tmp_path / "bon_retour_client.pdf")
    generer_document_commercial_pdf(pdf_ret, soc, brv, chiffre=False)
    assert os.path.isfile(pdf_ret) and os.path.getsize(pdf_ret) > 1000


def test_modele_facture_personnalise_tva_par_taux_filigrane_et_styles(comm_session, tmp_path):
    """Vérifie le modèle de facture personnalisable : 3 styles (MODERNE, CLASSIQUE, COMPACT),
    logo, couleur, RIB, conditions, pied de page, récapitulatif TVA par taux, filigrane et aperçu PDF."""
    import json
    from PySide6.QtGui import QColor, QImage
    from commercial_pdf_qt import (
        generer_apercu_modele_facture_pdf,
        parse_facture_template,
    )

    s = comm_session
    logo_file = str(tmp_path / "logo_test.png")
    im = QImage(160, 80, QImage.Format.Format_RGB32)
    im.fill(QColor("#0D9488"))
    im.save(logo_file)

    cfg = {
        "style": "MODERNE",
        "couleur_principale": "#0D9488",
        "logo_path": logo_file,
        "logo_position": "GAUCHE",
        "telephone": "+216 71 123 456",
        "email": "facturation@exemple.tn",
        "site_web": "www.exemple.tn",
        "banque": "BIAT Lac",
        "rib": "08 001 0000001234567 89",
        "conditions_paiement": "Paiement à 30 jours fin de mois",
        "pied_page": "SARL au capital de 50 000 DT — Merci de votre confiance",
        "afficher_recap_tva": True,
        "afficher_filigrane": True,
        "afficher_signatures": True,
    }
    soc: Any = Societe(
        raison_sociale="MODELE FACTURE SARL",
        identifiant_fiscal="2223334/L/M/000",
        facture_template_json=json.dumps(cfg),
    )
    s.add(soc)
    s.flush()

    parsed = parse_facture_template(soc.facture_template_json)
    assert parsed["style"] == "MODERNE" and parsed["rib"] == "08 001 0000001234567 89"

    for style_name in ("MODERNE", "CLASSIQUE", "COMPACT"):
        c_st = dict(cfg, style=style_name)
        out_pdf = str(tmp_path / f"apercu_{style_name.lower()}.pdf")
        generer_apercu_modele_facture_pdf(out_pdf, soc, c_st)
        assert os.path.isfile(out_pdf) and os.path.getsize(out_pdf) > 1500


def test_lister_reglements_document_chaine_bc_bl_facture(comm_session):
    """Vérifie que `lister_reglements_document` remonte tous les acomptes et règlements
    de la chaîne liée (`BC -> BL -> Facture`) ainsi que le reste à payer exact."""
    from commercial_engine import (
        creer_document_commercial,
        enregistrer_reglement_commercial,
        lister_reglements_document,
        transformer_document,
        valider_document_commercial,
    )
    from models import DepotStock
    from stock_production_engine import TYPE_ARTICLE_ACHAT, enregistrer_mouvement_stock

    s = comm_session
    soc: Any = Societe(
        raison_sociale="DETAIL REG SARL",
        identifiant_fiscal="3334445/M/M/000",
        exiger_paiement_integral_livraison=False,
    )
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="MAG-DR", nom="Magasin Detail Reg", actif=True)
    s.add(dep)
    s.flush()
    art: Any = Article(
        societe_id=soc.id, reference="ART-DR", designation="Article Pay",
        type_article=TYPE_ARTICLE_ACHAT, prix_vente_ht=1000.0, taux_tva=0.0,
    )
    s.add(art)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, art.id, dep.id, "ENTREE_ACHAT", 5.0, cout_unitaire=500.0)

    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-01", None, "Client Reg",
        [{"article_id": art.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc.id)
    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Reg",
        date_reglement="2026-12-01", mode_paiement="Virement",
        imputations=[{"document_id": int(bc.id), "montant": 300.0}],
        est_acompte=True, reference="VIR-AC-300", banque="BIAT",
    )

    bl = transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-12-02")
    valider_document_commercial(s, soc.id, bl.id)
    fac = transformer_document(s, soc.id, bl.id, "FACTURE", date_doc="2026-12-03")
    valider_document_commercial(s, soc.id, fac.id)

    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Reg",
        date_reglement="2026-12-05", mode_paiement="Chèque",
        imputations=[{"document_id": int(fac.id), "montant": 400.0}],
        reference="CHQ-400", banque="ATB",
    )

    det = lister_reglements_document(s, soc.id, int(fac.id))
    assert det["document"]["montant_paye"] == 700.0
    assert det["document"]["reste_a_payer"] == round(float(fac.total_ttc) - 700.0, 3)
    assert len(det["reglements"]) == 2
    assert det["reglements"][0]["reference"] == "VIR-AC-300" and det["reglements"][0]["est_acompte"] is True
    assert det["reglements"][1]["reference"] == "CHQ-400" and det["reglements"][1]["montant_impute"] == 400.0


def test_lister_documents_lies_chaine_complete_et_pdf(comm_session, tmp_path):
    """Vérifie la remontée complète de la chaîne des documents liés
    (Devis -> BC + OF -> BL1 + BL2 -> Facture Multi-BL) et leur affichage sur le PDF A4."""
    from commercial_engine import (
        creer_document_commercial,
        facturer_multi_bons,
        lancer_of_depuis_bon_commande,
        lister_documents_lies,
        transformer_document,
        valider_document_commercial,
    )
    from commercial_pdf_qt import generer_document_commercial_pdf
    from models import DepotStock, LigneDocumentCommercial
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION, enregistrer_mouvement_stock

    s = comm_session
    soc: Any = Societe(
        raison_sociale="CHAINE DOCS SARL",
        identifiant_fiscal="4445556/N/M/000",
        pct_acompte_min_production=0.0,
        exiger_paiement_integral_livraison=False,
    )
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="MAG-CH", nom="Magasin Chaîne", actif=True)
    s.add(dep)
    s.flush()
    pf: Any = Article(
        societe_id=soc.id, reference="PF-CH", designation="Produit Chaîne",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=150.0, taux_tva=0.0,
    )
    s.add(pf)
    s.flush()
    enregistrer_mouvement_stock(s, soc.id, pf.id, dep.id, "ENTREE_PRODUCTION", 20.0, cout_unitaire=80.0)

    dv = creer_document_commercial(
        s, soc.id, "VENTE", "DEVIS", "2026-12-01", None, "Client Chaîne",
        [{"article_id": pf.id, "quantite": 6.0, "prix_unitaire_ht": 150.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, dv.id)
    bc = transformer_document(s, soc.id, dv.id, "BC", date_doc="2026-12-02")
    valider_document_commercial(s, soc.id, bc.id)
    lancer_of_depuis_bon_commande(s, soc.id, bc.id)

    lg_bc = s.query(LigneDocumentCommercial).filter_by(document_id=int(bc.id)).first()
    assert lg_bc is not None
    bl1 = transformer_document(s, soc.id, bc.id, "BL", quantites_partielles={int(lg_bc.id): 2.0}, date_doc="2026-12-03")
    valider_document_commercial(s, soc.id, bl1.id)
    bl2 = transformer_document(s, soc.id, bc.id, "BL", quantites_partielles={int(lg_bc.id): 4.0}, date_doc="2026-12-04")
    valider_document_commercial(s, soc.id, bl2.id)
    fac = facturer_multi_bons(s, soc.id, [int(bl1.id), int(bl2.id)], date_doc="2026-12-05")
    valider_document_commercial(s, soc.id, fac.id)

    res = lister_documents_lies(s, soc.id, int(fac.id))
    types_trouves = {d["type_doc"] for d in res["documents"]}
    assert types_trouves == {"DEVIS", "BC", "BL", "FACTURE"}
    assert len(res["documents"]) == 5  # DV + BC + BL1 + BL2 + FAC
    assert len(res["ordres_fabrication"]) == 1

    pdf_out = str(tmp_path / "facture_multi_bl_docs_lies.pdf")
    generer_document_commercial_pdf(pdf_out, soc, fac, chiffre=True)
    assert os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 1500


def test_historique_operations_document_commercial(comm_session):
    """Vérifie que `lister_historique_document` reconstitue la chronologie complète :
    création, dérogation + double visa, OF lancé, demande modif BC + décision Production, règlement et transformation BL."""
    from commercial_engine import (
        creer_document_commercial,
        demander_autorisation_modif_bc,
        demander_derogation_lancement_production,
        enregistrer_reglement_commercial,
        lancer_of_depuis_bon_commande,
        lister_historique_document,
        statuer_demande_modif_bc,
        statuer_derogation_lancement_production,
        transformer_document,
        valider_document_commercial,
    )
    from models import DepotStock
    from stock_production_engine import TYPE_ARTICLE_PRODUCTION

    s = comm_session
    soc: Any = Societe(
        raison_sociale="HISTO DOC SARL",
        identifiant_fiscal="5556667/P/M/000",
        pct_acompte_min_production=30.0,
        exiger_paiement_integral_livraison=False,
    )
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="MAG-H", nom="Magasin Histo", actif=True)
    s.add(dep)
    s.flush()
    pf: Any = Article(
        societe_id=soc.id, reference="PF-H", designation="Produit Histo",
        type_article=TYPE_ARTICLE_PRODUCTION, prix_vente_ht=500.0, taux_tva=0.0,
    )
    s.add(pf)
    s.flush()

    bc = creer_document_commercial(
        s, soc.id, "VENTE", "BC", "2026-12-01", None, "Client Histo",
        [{"article_id": pf.id, "quantite": 2.0, "prix_unitaire_ht": 500.0, "taux_tva": 0.0}],
        depot_id=dep.id,
    )
    valider_document_commercial(s, soc.id, bc.id)
    dg = demander_derogation_lancement_production(s, soc.id, bc.id, "Sami", "Urgence client")
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "COMMERCIAL", True, "Sami", "OK")
    statuer_derogation_lancement_production(s, soc.id, int(dg.id), "FINANCIER", True, "Amira", "OK")
    lancer_of_depuis_bon_commande(s, soc.id, bc.id)
    dm = demander_autorisation_modif_bc(s, soc.id, bc.id, "Sami", "Changement date")
    statuer_demande_modif_bc(s, soc.id, int(dm.id), False, "Karim", "Déjà en atelier")
    enregistrer_reglement_commercial(
        s, soc.id, sens="CLIENT", tiers_id=None, tiers_nom="Client Histo",
        date_reglement="2026-12-02", mode_paiement="Virement",
        imputations=[{"document_id": int(bc.id), "montant": 300.0}],
        est_acompte=True, reference="VIR-H",
    )
    transformer_document(s, soc.id, bc.id, "BL", date_doc="2026-12-03")

    hist = lister_historique_document(s, soc.id, int(bc.id))
    cats = " | ".join(e["categorie"] for e in hist["evenements"])
    assert "Création document" in cats
    assert "Demande Dérogation" in cats
    assert "Visa Commercial" in cats
    assert "Visa Financier" in cats
    assert "Lancement OF" in cats
    assert "Demande Modif BC" in cats
    assert "Décision Production" in cats
    assert "Acompte" in cats
    assert "Transformation → BL" in cats
