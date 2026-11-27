# -*- coding: utf-8 -*-
"""Tests unitaires Sprint 3 : Comparaison N vs N-1 dans DetailMargeDialogQt + Dashboard Annuel."""
from datetime import datetime, date
from typing import Any
import pytest

from database_pg import DatabaseManager
from models import Societe, DeclarationMensuelle, FactureAchat, FactureVente, StatutDeclaration
from dashboard_annuel_dialog_qt import compute_annual_dashboard_data, DashboardAnnuelDialogQt
from marge_detail_dialog_qt import DetailMargeDialogQt


def test_dashboard_annuel_and_comp_n_vs_n1(qapp_session, tmp_path):
    db_file = str(tmp_path / "test_sprint3.db")
    db = DatabaseManager(db_path=db_file, db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE SPRINT3", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()

    # Exercice N-1 (2025)
    d_n1 = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2025, statut=StatutDeclaration.PAYEE)
    session.add(d_n1)
    session.flush()
    session.add(FactureVente(
        declaration_id=d_n1.id, societe_id=soc.id, client="CLI 1",
        facture_numero="FV-25-01", date_facture=datetime(2025, 1, 15),
        total_ht=10000.0, total_tva=1900.0, total_ttc=11901.0,
    ))
    session.add(FactureAchat(
        declaration_id=d_n1.id, societe_id=soc.id, fournisseur="FRN 1",
        facture_numero="FA-25-01", date_facture=datetime(2025, 1, 16),
        total_ht=6000.0, total_tva=1140.0, total_ttc=7141.0,
    ))

    # Exercice N (2026)
    d_n = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026, statut=StatutDeclaration.BROUILLON)
    session.add(d_n)
    session.flush()
    session.add(FactureVente(
        declaration_id=d_n.id, societe_id=soc.id, client="CLI 1",
        facture_numero="FV-26-01", date_facture=datetime(2026, 1, 15),
        total_ht=15000.0, total_tva=2850.0, total_ttc=17851.0,
    ))
    session.add(FactureAchat(
        declaration_id=d_n.id, societe_id=soc.id, fournisseur="FRN 1",
        facture_numero="FA-26-01", date_facture=datetime(2026, 1, 16),
        total_ht=8000.0, total_tva=1520.0, total_ttc=9521.0,
        date_echeance=date(2025, 12, 31), montant_paye=0.0,
    ))
    session.commit()
    soc_id_raw: Any = soc.id
    d_n_id_raw: Any = d_n.id
    soc_id: int = int(soc_id_raw)
    d_n_id: int = int(d_n_id_raw)
    session.close()

    # 1. Vérifier les calculs du Tableau de bord annuel
    data = compute_annual_dashboard_data(db, soc_id, 2026)
    assert data["ca_total"] == pytest.approx(15000.0)
    assert data["achats_total"] == pytest.approx(8000.0)
    assert data["marge_total"] == pytest.approx(7000.0)
    assert data["ca_n1_total"] == pytest.approx(10000.0)
    assert any("sans tiers" in a for a in data["alerts"])
    assert any("échéance" in a for a in data["alerts"])

    # 2. Vérifier l'UI du Tableau de bord annuel
    dash = DashboardAnnuelDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert "+50.0%" in dash._s_ca.text()
    dash.close()

    # 3. Vérifier l'onglet Comparaison N vs N-1 dans DetailMargeDialogQt
    marge_dlg = DetailMargeDialogQt(None, db, d_n_id)
    assert marge_dlg._tabs.count() == 4
    assert marge_dlg._table_comp.rowCount() == 13  # 12 mois + TOTAL
    it_ca = marge_dlg._table_comp.item(0, 3)
    it_mg = marge_dlg._table_comp.item(0, 7)
    assert it_ca is not None and "+50.0%" in it_ca.text()  # CA +50%
    assert it_mg is not None and "+75.0%" in it_mg.text()  # Marge 7000 vs 4000 -> +75%
    marge_dlg.close()
