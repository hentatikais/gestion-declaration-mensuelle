# -*- coding: utf-8 -*-
"""Tests du module Caisse Tactile (POS) & résilience Hors-Ligne (`pos_offline_manager.py`, `pos_caisse_dialog_qt.py`)."""
from __future__ import annotations

import os
import sys
from typing import Any

import fitz
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models import Article, Base, DocumentCommercial, FactureVente, ReglementCommercial, Societe
from pos_offline_manager import (
    count_pending_tickets,
    enregistrer_ticket_caisse,
    facturer_ticket_pos_serveur,
    generer_ticket_thermique_pdf,
    get_rapport_z_jour,
    is_server_reachable,
    load_local_catalog,
    refresh_local_catalog,
    sync_pending_tickets,
)
from stock_production_engine import (
    TYPE_ARTICLE_ACHAT,
    enregistrer_mouvement_stock,
    ensure_default_depot,
    get_stock_article_global,
)


def test_pos_offline_enregistrement_local_et_synchro_idempotente(tmp_path):
    db_file = str(tmp_path / "server.db")
    local_pos_db = str(tmp_path / "pos_local.db")
    eng = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)

    class _OnlineDB:
        def get_session(self):
            return Session()

    class _OfflineDB:
        def get_session(self):
            raise ConnectionError("Serveur PostgreSQL distant injoignable")

    online_db = _OnlineDB()
    offline_db = _OfflineDB()

    # 1. Préparation catalogue serveur (2 articles + stock initial 10)
    s = online_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="SUPERETTE TUNIS", identifiant_fiscal="6666666/E/M/000")
        s.add(soc)
        s.flush()
        soc_id = int(soc.id)
        dep = ensure_default_depot(s, soc_id)
        a1: Any = Article(
            societe_id=soc_id, reference="CAF-01", code_barres="619000111222",
            designation="Café Espresso", categorie="Boissons",
            type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=1.0, prix_vente_ht=2.0, taux_tva=19.0,
        )
        a2: Any = Article(
            societe_id=soc_id, reference="EAU-01", code_barres="619000333444",
            designation="Eau Minérale 1.5L", categorie="Boissons",
            type_article=TYPE_ARTICLE_ACHAT, prix_achat_ht=0.5, prix_vente_ht=1.0, taux_tva=7.0,
        )
        s.add_all([a1, a2])
        s.flush()
        enregistrer_mouvement_stock(s, soc_id, a1.id, dep.id, "ENTREE_ACHAT", 10.0, cout_unitaire=1.0)
        enregistrer_mouvement_stock(s, soc_id, a2.id, dep.id, "ENTREE_ACHAT", 20.0, cout_unitaire=0.5)
        s.commit()
    finally:
        s.close()

    # 2. Téléchargement du catalogue vers le cache local SQLite
    assert is_server_reachable(online_db) is True
    assert is_server_reachable(offline_db) is False
    n_cached = refresh_local_catalog(online_db, soc_id, local_db_path=local_pos_db)
    assert n_cached == 2

    # 3. COUPURE SERVEUR : le PC distant vend depuis son cache local
    cat_local = load_local_catalog(soc_id, local_db_path=local_pos_db, query="619000111222")
    assert len(cat_local) == 1 and cat_local[0]["reference"] == "CAF-01"

    tck = enregistrer_ticket_caisse(
        offline_db, soc_id,
        lignes_panier=[{**cat_local[0], "quantite": 3.0}],  # 3 * 2.000 HT * 1.19 = 7.140 DT
        mode_paiement="Espèces", montant_recu=10.0, caissier="Amine",
        local_db_path=local_pos_db,
    )
    assert tck["synced_now"] is False
    assert count_pending_tickets(soc_id, local_db_path=local_pos_db) == 1
    assert abs(tck["total_ttc"] - 7.140) <= 0.005
    assert abs(tck["monnaie_rendue"] - 2.860) <= 0.005

    # Rapport Z local inclut déjà la vente hors-ligne
    z = get_rapport_z_jour(soc_id, local_db_path=local_pos_db)
    assert z["nb_tickets"] == 1 and z["nb_pending"] == 1 and abs(z["total_ttc"] - 7.140) <= 0.005

    # PDF ticket thermique 80 mm
    p_pdf = str(tmp_path / "ticket_80mm.pdf")
    generer_ticket_thermique_pdf(p_pdf, "SUPERETTE TUNIS", "6666666/E/M/000", tck)
    txt_t = "\n".join(p.get_text() for p in fitz.open(p_pdf))
    assert "SUPERETTE TUNIS" in txt_t and "7.140" in txt_t

    # 4. RETOUR DU SERVEUR : synchro auto + idempotence (zéro doublon au 2e appel)
    res1 = sync_pending_tickets(online_db, soc_id, local_db_path=local_pos_db)
    assert res1["synced"] == 1 and res1["pending"] == 0
    res2 = sync_pending_tickets(online_db, soc_id, local_db_path=local_pos_db)
    assert res2["synced"] == 0 and res2["pending"] == 0

    # Vérification côté serveur : Ticket POS -> BL validé + ReglementCommercial + Stock décrémenté (10 -> 7)
    # Pas de FACTURE tant qu'elle n'est pas déclenchée sur le serveur (Back-Office ou POS en ligne)
    s2 = online_db.get_session()
    try:
        assert s2.query(DocumentCommercial).filter_by(societe_id=soc_id, type_doc="BL", statut="VALIDE").count() == 1
        assert s2.query(DocumentCommercial).filter_by(societe_id=soc_id, type_doc="FACTURE").count() == 0
        assert s2.query(ReglementCommercial).filter_by(societe_id=soc_id, sens="CLIENT").count() == 1
        a1_srv: Any = s2.query(Article).filter_by(societe_id=soc_id, reference="CAF-01").first()
        assert get_stock_article_global(s2, soc_id, int(a1_srv.id))["stock_physique"] == 7.0
    finally:
        s2.close()

    # 5. Facturation HORS-LIGNE strictement refusée
    import pytest
    with pytest.raises(ConnectionError, match="hors-ligne"):
        facturer_ticket_pos_serveur(offline_db, soc_id, tck["ticket_uuid"], local_db_path=local_pos_db)

    # 6. Facturation EN LIGNE (BL -> FACTURE validée + FactureVente DGI + règlement propagé)
    facs = facturer_ticket_pos_serveur(
        online_db, soc_id, tck["ticket_uuid"],
        tiers_nom="Client Facture POS", tiers_mf="1234567/A/M/000", local_db_path=local_pos_db,
    )
    assert len(facs) == 1
    s3 = online_db.get_session()
    try:
        assert s3.query(DocumentCommercial).filter_by(societe_id=soc_id, type_doc="FACTURE", statut="VALIDE").count() == 1
        assert s3.query(FactureVente).filter_by(societe_id=soc_id).count() == 1
        # Stock ne doit PAS être décrémenté une deuxième fois (reste à 7.0)
        a1_srv2: Any = s3.query(Article).filter_by(societe_id=soc_id, reference="CAF-01").first()
        assert get_stock_article_global(s3, soc_id, int(a1_srv2.id))["stock_physique"] == 7.0
    finally:
        s3.close()
        eng.dispose()


def test_liquidite_multi_magasins_caisses_validation_df_et_banque():
    import pytest
    from caisse_liquidite_engine import (
        DEST_BANQUE_DIRECTE,
        DEST_CAISSE_PRINCIPALE,
        STATUT_ATTENTE_DF,
        STATUT_REJETEE,
        STATUT_VALIDEE,
        calculer_tableau_liquidite,
        cloturer_session_caissier,
        creer_caisse_poste,
        enregistrer_mouvement_caisse,
        ensure_caisse_principale_depot,
        ouvrir_session_caisse,
        rejeter_cloture_direction_financiere,
        valider_cloture_direction_financiere,
        verser_caisse_principale_vers_banque,
    )
    from comptabilite_engine import calculer_balance_generale
    from models import DepotStock, EcritureComptable

    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="GROUPE RETAIL TN", identifiant_fiscal="9876543/G/M/000")
        s.add(soc)
        s.flush()

        dep_c: Any = DepotStock(societe_id=soc.id, code="CENTRE", nom="Magasin Centre-Ville", est_defaut=True)
        dep_l: Any = DepotStock(societe_id=soc.id, code="LAC", nom="Boutique Lac")
        s.add_all([dep_c, dep_l])
        s.flush()

        cp_c = ensure_caisse_principale_depot(s, soc.id, dep_c.id)
        c1 = creer_caisse_poste(s, soc.id, dep_c.id, "C1-CENTRE", "Caisse 1 Centre")
        c2 = creer_caisse_poste(s, soc.id, dep_c.id, "C2-CENTRE", "Caisse 2 Centre")
        creer_caisse_poste(s, soc.id, dep_l.id, "C1-LAC", "Caisse 1 Lac")

        # 1. Caisse 1 : fonds 200 + vente 500 - sortie 50 = 650 théorique ; compté 645 (écart -5) -> Caisse Principale
        sc1 = ouvrir_session_caisse(s, soc.id, c1.id, fond_caisse_initial=200.0, caissier="Sami")
        enregistrer_mouvement_caisse(s, soc.id, sc1.id, "VENTE_ESPECES", 500.0, "Ventes espèces journée")
        enregistrer_mouvement_caisse(s, soc.id, sc1.id, "SORTIE_DEPENSE", 50.0, "Achat fournitures")
        assert abs(sc1.solde_theorique_especes - 650.0) <= 0.005

        cloturer_session_caissier(s, soc.id, sc1.id, montant_compte_especes=645.0, destination_versement=DEST_CAISSE_PRINCIPALE)
        assert sc1.statut == STATUT_ATTENTE_DF
        assert abs(sc1.ecart_caisse - (-5.0)) <= 0.005
        # Avant validation DF : la Caisse Principale n'est PAS encore créditée !
        assert float(cp_c.solde_especes) == 0.0

        # Validation obligatoire par la Direction Financière -> Caisse Principale créditée de 645 DT
        valider_cloture_direction_financiere(s, soc.id, sc1.id, valide_par_df="DAF Nadia")
        assert sc1.statut == STATUT_VALIDEE
        assert abs(float(cp_c.solde_especes) - 645.0) <= 0.005

        # 2. Caisse 2 : versement DIRECT EN BANQUE (refus sans banque/bordereau + validation DF obligatoire)
        sc2 = ouvrir_session_caisse(s, soc.id, c2.id, fond_caisse_initial=0.0, caissier="Ines")
        enregistrer_mouvement_caisse(s, soc.id, sc2.id, "VENTE_ESPECES", 1000.0, "Ventes Caisse 2")
        with pytest.raises(ValueError, match="banque"):
            cloturer_session_caissier(s, soc.id, sc2.id, montant_compte_especes=1000.0, destination_versement=DEST_BANQUE_DIRECTE)

        cloturer_session_caissier(
            s, soc.id, sc2.id, montant_compte_especes=1000.0,
            destination_versement=DEST_BANQUE_DIRECTE, banque_nom="BIAT", reference_bordereau="BORD-2026-01",
        )
        assert sc2.statut == STATUT_ATTENTE_DF
        # Rejet puis re-clôture puis validation DF
        rejeter_cloture_direction_financiere(s, soc.id, sc2.id, valide_par_df="DAF Nadia", motif="Recomptage demandé")
        assert sc2.statut == STATUT_REJETEE
        cloturer_session_caissier(
            s, soc.id, sc2.id, montant_compte_especes=1000.0,
            destination_versement=DEST_BANQUE_DIRECTE, banque_nom="BIAT", reference_bordereau="BORD-2026-01",
        )
        valider_cloture_direction_financiere(s, soc.id, sc2.id, valide_par_df="DAF Nadia")
        assert sc2.statut == STATUT_VALIDEE
        assert sc2.ecriture_comptable_id is not None

        # 3. Versement consolidé Caisse Principale Magasin Centre -> Banque (400 DT)
        res_v = verser_caisse_principale_vers_banque(
            s, soc.id, dep_c.id, montant=400.0, banque_nom="BIAT",
            reference_bordereau="BORD-CP-01", valide_par_df="DAF Nadia",
        )
        assert abs(res_v["nouveau_solde_cp"] - 245.0) <= 0.005
        assert res_v["ecriture_comptable_id"] is not None

        # 4. Tableau consolidé liquidité par magasin & Balance SCE équilibrée
        liq = calculer_tableau_liquidite(s, soc.id)
        assert len(liq["par_magasin"]) == 2
        assert abs(liq["total_caisses_principales"] - 245.0) <= 0.005
        assert s.query(EcritureComptable).filter_by(societe_id=soc.id, source_type="VERSEMENT_CAISSE").count() == 2
        from datetime import date as _dt
        bal = calculer_balance_generale(s, soc.id, _dt.today().year)
        assert bal["equilibree"] is True
    finally:
        s.close()
        eng.dispose()
