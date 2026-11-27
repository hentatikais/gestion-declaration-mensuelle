# -*- coding: utf-8 -*-
"""Tests unitaires Sprint 4 : Préparer mois suivant, Recherche globale Ctrl+F et Renumérotation IDs tiers."""
from datetime import datetime
from typing import Any
import pytest

from database_pg import DatabaseManager
from models import (
    Societe, DeclarationMensuelle, TVA, Tiers, TypeTiers,
    FactureAchat, FactureVente, ContratLocation, StatutDeclaration,
)
from recherche_globale_dialog_qt import search_all_factures, RechercheGlobaleFacturesDialogQt


def test_prepare_next_month_declaration_reports_tva_and_loyers(tmp_path):
    db = DatabaseManager(db_path=str(tmp_path / "test_next_m.db"), db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE SPRINT4", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()

    decl_dec = DeclarationMensuelle(
        societe_id=soc.id, mois=12, annee=2025,
        tax_selection="tva,retenue_source", statut=StatutDeclaration.VALIDEE,
    )
    session.add(decl_dec)
    session.flush()

    # Crédit de TVA : déductible (1500) + report (200) - collectée (1000) = 700.0 D
    session.add(TVA(
        declaration_id=decl_dec.id,
        total_tva_collectee=1000.0,
        total_tva_deductible=1500.0,
        report_mois_precedent=200.0,
    ))
    session.commit()
    decl_dec_id_raw: Any = decl_dec.id
    decl_dec_id: int = int(decl_dec_id_raw)
    session.close()

    res = db.prepare_next_month_declaration(decl_dec_id)
    assert res["already_exists"] is False
    assert res["mois"] == 1
    assert res["annee"] == 2026
    assert res["tva_report"] == pytest.approx(700.0)

    # Vérifier le report TVA en base
    session = db.get_session()
    assert session is not None
    new_decl = session.get(DeclarationMensuelle, res["declaration_id"])
    assert new_decl is not None
    assert new_decl.tax_selection == "tva,retenue_source"
    new_tva = session.query(TVA).filter_by(declaration_id=new_decl.id).first()
    assert new_tva is not None
    assert new_tva.report_mois_precedent == pytest.approx(700.0)
    session.close()

    # Second appel : doit détecter que 01/2026 existe déjà
    res2 = db.prepare_next_month_declaration(decl_dec_id)
    assert res2["already_exists"] is True
    assert res2["declaration_id"] == res["declaration_id"]


def test_reindex_tiers_ids_preserves_all_foreign_keys(tmp_path):
    db = DatabaseManager(db_path=str(tmp_path / "test_reindex.db"), db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE REINDEX", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()

    decl = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026, statut=StatutDeclaration.BROUILLON)
    session.add(decl)
    session.flush()

    # Créer 4 tiers puis supprimer le #2 et le #3 pour créer des creux (IDs restants : 1, 4)
    t1 = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="TIERS UN")
    t2 = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="TIERS DEUX")
    t3 = Tiers(societe_id=soc.id, type_tiers=TypeTiers.CLIENT, nom="TIERS TROIS")
    t4 = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="TIERS QUATRE")
    session.add_all([t1, t2, t3, t4])
    session.flush()
    t4.societes_associees.append(soc)

    fa = FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, fournisseur_tiers_id=t4.id,
        fournisseur="TIERS QUATRE", facture_numero="FA-44",
        date_facture=datetime(2026, 3, 5), total_ht=1000.0, total_tva=190.0, total_ttc=1191.0,
    )
    cl = ContratLocation(
        societe_id=soc.id, bailleur_tiers_id=t4.id, bailleur_nom="TIERS QUATRE",
        designation_local="Bureau principal", date_debut="2026-01-01", loyer_mensuel_ht=1200.0,
    )
    session.add_all([fa, cl])
    session.delete(t2)
    session.delete(t3)
    session.commit()
    fa_id, cl_id = fa.id, cl.id
    session.close()

    res = db.reindex_tiers_ids()
    assert res["total_tiers"] == 2
    assert res["reindexed"] == 1  # ID 4 -> ID 2
    assert res["next_id"] == 3

    session = db.get_session()
    assert session is not None
    ids = [t.id for t in session.query(Tiers).order_by(Tiers.id).all()]
    assert ids == [1, 2]
    fa_after = session.get(FactureAchat, fa_id)
    cl_after = session.get(ContratLocation, cl_id)
    t_new_2 = session.get(Tiers, 2)
    assert fa_after is not None and fa_after.fournisseur_tiers_id == 2
    assert cl_after is not None and cl_after.bailleur_tiers_id == 2
    assert t_new_2 is not None and len(t_new_2.societes_associees) == 1
    session.close()


def test_global_search_factures(qapp_session, tmp_path):
    db = DatabaseManager(db_path=str(tmp_path / "test_search.db"), db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE SEARCH", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()
    d1 = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026)
    d2 = DeclarationMensuelle(societe_id=soc.id, mois=2, annee=2026)
    session.add_all([d1, d2])
    session.flush()
    session.add(FactureAchat(
        declaration_id=d1.id, societe_id=soc.id, fournisseur="STEG TUNIS",
        facture_numero="FAC-9988", date_facture=datetime(2026, 1, 10),
        total_ht=500.0, total_tva=95.0, total_ttc=596.0,
    ))
    session.add(FactureVente(
        declaration_id=d2.id, societe_id=soc.id, client="CLIENT ALPHA",
        facture_numero="VTE-777", date_facture=datetime(2026, 2, 12),
        total_ht=2000.0, total_tva=380.0, total_ttc=2381.0,
    ))
    session.commit()
    soc_id_raw: Any = soc.id
    soc_id: int = int(soc_id_raw)
    session.close()

    res_all = search_all_factures(db, "", societe_id=soc_id)
    assert len(res_all) == 2
    res_steg = search_all_factures(db, "9988", societe_id=soc_id)
    assert len(res_steg) == 1
    assert res_steg[0]["sens"] == "Achat"

    dlg = RechercheGlobaleFacturesDialogQt(None, db, societe_id=soc_id)
    assert dlg._table.rowCount() == 2
    dlg._txt_query.setText("ALPHA")
    assert dlg._table.rowCount() == 1
    dlg.close()
