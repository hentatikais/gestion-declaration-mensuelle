# -*- coding: utf-8 -*-
"""
Tests unitaires pour la grille KPI et les marges brute et nette dans RecapTabQt.
"""
import pytest
from PySide6.QtWidgets import QApplication
from unittest.mock import MagicMock

from tabs_qt.recap_tab_qt import KPICard, RecapTabQt
from models import DeclarationMensuelle, Societe, FactureVente, FactureAchat, ContratLocation


@pytest.fixture
def dummy_recap(qapp_session):
    """Instancie un RecapTabQt avec mock db."""
    mock_db = MagicMock()
    tab = RecapTabQt(mock_db, lambda: None, parent=None)
    return tab


def test_kpicard_subtext_and_percentages(qapp_session):
    """Vérifie le fonctionnement de KPICard et l'affichage des pourcentages."""
    card = KPICard("Marge Nette (Mois)", "1 500.000 D", "#10B981", "💵")
    assert card._title_lbl.text() == "MARGE NETTE (MOIS)"
    assert card._value_lbl.text() == "1 500.000 D"
    assert card._sub_lbl.text() == ""

    # Mise à jour avec pourcentage
    card.set_value("2 500.000 D", subtext="+25.0% du CA", sub_color="#10B981")
    assert card._value_lbl.text() == "2 500.000 D"
    assert card._sub_lbl.text() == "+25.0% du CA"
    assert not card._sub_lbl.isHidden()


def test_recap_tab_kpi_cards_count(dummy_recap):
    """Vérifie que les 12 cartes KPI sont bien enregistrées."""
    expected_keys = {
        "ret", "tfp", "fopro", "dc", "tva", "autres", "timbre", "mun",
        "marge_mois", "marge_annee", "marge_nette_mois", "marge_nette_annee"
    }
    assert set(dummy_recap._kpis.keys()) == expected_keys
    assert len(dummy_recap._kpis) == 12


def test_recap_populate_marges_et_pourcentages(dummy_recap):
    """Vérifie les calculs de Marge Brute, Marge Nette et des pourcentages de taxes."""
    # Création d'une fausse déclaration
    decl = DeclarationMensuelle(id=1, societe_id=10, annee=2026, mois=5)
    decl.factures_vente = [
        FactureVente(declaration_id=1, total_ht=10000.0, total_ttc=11900.0, timbre=1.0, type_facture="Normal")
    ]
    decl.factures_achat = [
        FactureAchat(declaration_id=1, total_ht=6000.0, total_ttc=7140.0, type_facture="Normal")
    ]
    decl.retenue_source = []
    decl.autres_taxes_ca = []

    # Appel de _populate avec loyer_mois = 1000 D
    dummy_recap._populate(
        decl,
        marge_annee=15000.0,
        loyer_mois=1000.0,
        loyers_annee=3000.0,
        ventes_annee=30000.0
    )

    # 1. Marge brute mois : 10000 - 6000 = 4000 D -> 40.0% du CA
    card_mb_mois = dummy_recap._kpis["marge_mois"]
    assert "4\u202f000.000 D" in card_mb_mois._value_lbl.text() or "4 000.000 D" in card_mb_mois._value_lbl.text()
    assert "+40.0% du CA" in card_mb_mois._sub_lbl.text()

    # 2. Marge nette mois : 4000 - 1000 = 3000 D -> 30.0% du CA
    card_mn_mois = dummy_recap._kpis["marge_nette_mois"]
    assert "3\u202f000.000 D" in card_mn_mois._value_lbl.text() or "3 000.000 D" in card_mn_mois._value_lbl.text()
    assert "+30.0% du CA" in card_mn_mois._sub_lbl.text()

    # 3. Marge brute année : 15000 D sur 30000 D de CA -> 50.0% du CA
    card_mb_annee = dummy_recap._kpis["marge_annee"]
    assert "+50.0% du CA" in card_mb_annee._sub_lbl.text()

    # 4. Marge nette année : 15000 - 3000 = 12000 D -> 40.0% du CA
    card_mn_annee = dummy_recap._kpis["marge_nette_annee"]
    assert "+40.0% du CA" in card_mn_annee._sub_lbl.text()
