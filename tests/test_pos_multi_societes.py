# -*- coding: utf-8 -*-
"""Tests unitaires — Vente POS d'un Article Intermédiaire Multi-Sociétés :
- 2 sociétés distinctes (Société A + Société B)
- Cache local SQLite hors-ligne (`pos_packs_multi_cache`)
- Éclatement automatique à la synchronisation : 1 Facture validée + 1 Règlement par société
- PDF 80 mm : 2 tickets séparés (1 par société) + 1 ticket Récapitulatif global = 3 pages
"""
from __future__ import annotations

import os
from typing import Any

from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Article,
    Base,
    DepotStock,
    DocumentCommercial,
    ReglementCommercial,
    Societe,
)
from pos_offline_manager import (
    creer_pack_multi_societes,
    enregistrer_ticket_caisse,
    facturer_ticket_pos_serveur,
    generer_ticket_thermique_pdf,
    load_local_catalog,
    refresh_local_catalog,
    sync_pending_tickets,
)


def test_pos_article_intermediaire_multi_societes_et_3_pages_pdf(tmp_path):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()

    soc_a: Any = Societe(raison_sociale="SOCIETE A MATERIEL", identifiant_fiscal="1111111A/A/M/000")
    soc_b: Any = Societe(raison_sociale="SOCIETE B SERVICES", identifiant_fiscal="2222222B/A/M/000")
    s.add_all([soc_a, soc_b])
    s.flush()

    dep_a: Any = DepotStock(societe_id=soc_a.id, code="DEP-A", nom="Magasin A", est_defaut=True)
    dep_b: Any = DepotStock(societe_id=soc_b.id, code="DEP-B", nom="Atelier B", est_defaut=True)
    s.add_all([dep_a, dep_b])
    s.flush()

    art_a: Any = Article(
        societe_id=soc_a.id, reference="CLIM-12", designation="Climatiseur 12000 BTU",
        type_article="MARCHANDISE", prix_vente_ht=1000.0, taux_tva=19.0, actif=True,
    )
    art_b: Any = Article(
        societe_id=soc_b.id, reference="INST-CLIM", designation="Pose & Mise en service",
        type_article="SERVICE", prix_vente_ht=200.0, taux_tva=19.0, actif=True,
    )
    s.add_all([art_a, art_b])
    s.flush()

    creer_pack_multi_societes(
        s, soc_a.id,
        code="PACK-CLIM-POSE",
        designation="Pack Climatiseur + Pose",
        composants=[
            {"target_societe_id": soc_a.id, "target_depot_id": dep_a.id, "article_id": art_a.id, "quantite": 1.0, "prix_unitaire_ht": 1000.0, "taux_tva": 19.0},
            {"target_societe_id": soc_b.id, "target_depot_id": dep_b.id, "article_id": art_b.id, "quantite": 1.0, "prix_unitaire_ht": 200.0, "taux_tva": 19.0},
        ],
    )
    s.commit()
    sid_a, sid_b, did_a = int(soc_a.id), int(soc_b.id), int(dep_a.id)
    s.close()

    class _DM:
        def get_session(self):
            return Session()

    dm = _DM()
    local_db = str(tmp_path / "pos_multi.db")
    nb = refresh_local_catalog(dm, sid_a, local_db_path=local_db, depot_id=did_a)
    assert nb >= 2

    cat = load_local_catalog(sid_a, local_db_path=local_db)
    packs = [c for c in cat if c.get("est_pack_multi")]
    assert len(packs) == 1
    pack_item = {**packs[0], "quantite": 1.0}
    assert abs(pack_item["prix_vente_ttc"] - 1428.0) < 0.01  # (1000 + 200) * 1.19

    # Encaissement du Pack Multi-Sociétés
    tck = enregistrer_ticket_caisse(
        dm, sid_a, [pack_item],
        mode_paiement="Espèces", montant_recu=1500.0, caissier="Nadia",
        local_db_path=local_db, depot_id=did_a,
    )
    assert tck["synced_now"] is True
    assert abs(tck["total_ttc"] - 1428.0) < 0.01
    assert abs(tck["monnaie_rendue"] - 72.0) < 0.01

    # Vérification éclatement en base centrale : 1 BL validé + 1 Règlement dans CHAQUE société
    s2 = Session()
    try:
        docs_a: list[Any] = s2.query(DocumentCommercial).filter_by(societe_id=sid_a, type_doc="BL").all()
        docs_b: list[Any] = s2.query(DocumentCommercial).filter_by(societe_id=sid_b, type_doc="BL").all()
        assert len(docs_a) == 1 and abs(float(docs_a[0].total_ttc) - 1190.0) < 0.01
        assert len(docs_b) == 1 and abs(float(docs_b[0].total_ttc) - 238.0) < 0.01
        assert docs_a[0].statut == "VALIDE" and docs_b[0].statut == "VALIDE"

        regs_a: list[Any] = s2.query(ReglementCommercial).filter_by(societe_id=sid_a).all()
        regs_b: list[Any] = s2.query(ReglementCommercial).filter_by(societe_id=sid_b).all()
        assert len(regs_a) == 1 and abs(float(regs_a[0].montant_net) - 1190.0) < 0.01
        assert len(regs_b) == 1 and abs(float(regs_b[0].montant_net) - 238.0) < 0.01
    finally:
        s2.close()

    # Facturation côté serveur des 2 BL -> génère 1 Facture validée dans chaque société
    facs = facturer_ticket_pos_serveur(
        dm, sid_a, tck["ticket_uuid"], tiers_nom="Client Pack Multi", local_db_path=local_db
    )
    assert len(facs) == 2
    s3 = Session()
    try:
        assert s3.query(DocumentCommercial).filter_by(societe_id=sid_a, type_doc="FACTURE", statut="VALIDE").count() == 1
        assert s3.query(DocumentCommercial).filter_by(societe_id=sid_b, type_doc="FACTURE", statut="VALIDE").count() == 1
    finally:
        s3.close()

    # Re-synchro idempotente : 0 doublon
    res_sync = sync_pending_tickets(dm, sid_a, local_db_path=local_db)
    assert res_sync["synced"] == 0 and res_sync["pending"] == 0

    # Génération du PDF 80 mm : 2 tickets séparés (Société A + Société B) + 1 Récap = 3 pages !
    out_pdf = str(tmp_path / "ticket_multi_societes.pdf")
    generer_ticket_thermique_pdf(out_pdf, "SOCIETE A MATERIEL", "1111111A/A/M/000", tck)
    assert os.path.exists(out_pdf)
    reader = PdfReader(out_pdf)
    assert len(reader.pages) == 3
    p1 = reader.pages[0].extract_text() or ""
    p2 = reader.pages[1].extract_text() or ""
    p3 = reader.pages[2].extract_text() or ""
    assert "SOCIETE A MATERIEL" in p1 and "Partie 1/2" in p1
    assert "SOCIETE B SERVICES" in p2 and "Partie 2/2" in p2
    assert "MULTI-SOCI" in p3 and "1428.000" in p3
