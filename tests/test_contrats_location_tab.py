# -*- coding: utf-8 -*-
"""
Tests unitaires pour l'onglet ContratsLocationTabQt.
"""
from datetime import date
import pytest
from unittest.mock import MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, DeclarationMensuelle, Societe, ContratLocation
from tabs_qt.contrats_location_tab_qt import ContratsLocationTabQt


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    sess = Session()
    yield sess
    sess.close()


@pytest.fixture
def dummy_tab(qapp_session, session):
    soc = Societe(raison_sociale="SARL Test Locaux", identifiant_fiscal="1234567/A/M/000")
    decl = DeclarationMensuelle(annee=2026, mois=5, societe=soc)
    session.add_all([soc, decl])
    session.commit()

    # Création de deux contrats
    c1 = ContratLocation(
        societe_id=soc.id,
        designation_local="Bureaux Lac 2",
        adresse_local="Les Berges du Lac 2, Tunis",
        bailleur_nom="Mohamed Ben Salah",
        bailleur_cin="08123456",
        date_debut="2025-01-01",
        loyer_initial_ht=2000.0,
        loyer_mensuel_ht=2000.0,
        taux_retenue=0.15,
        code_retenue="4",
        taux_augmentation=5.0,
        date_prochaine_augmentation="2026-01-01",
        is_actif=True
    )
    c2 = ContratLocation(
        societe_id=soc.id,
        designation_local="Dépôt Charguia",
        adresse_local="Zone Industrielle La Charguia",
        bailleur_nom="Immobilière du Nord",
        bailleur_identifiant_fiscal="1234567A",
        date_debut="2024-06-01",
        date_fin="2025-06-01",
        loyer_initial_ht=1500.0,
        loyer_mensuel_ht=1500.0,
        taux_retenue=0.15,
        code_retenue="4",
        is_actif=False
    )
    session.add_all([c1, c2])
    session.commit()

    class DummyDB:
        def get_session(self):
            return session

    tab = ContratsLocationTabQt(
        db_manager=DummyDB(),
        current_declaration_callback=lambda: decl,
        refresh_callback=lambda: None
    )
    return tab, session, decl, soc


def test_contrats_location_tab_load(dummy_tab):
    """Vérifie que l'onglet charge correctement les contrats et remplit le tableau."""
    tab, session, decl, soc = dummy_tab

    tab.load_data(decl)

    # 2 contrats dans la base
    assert tab._table.rowCount() == 2

    # Vérification du local et bailleur
    locaux = [tab._table.item(r, 0).text() for r in range(tab._table.rowCount())]
    assert "Bureaux Lac 2" in locaux
    assert "Dépôt Charguia" in locaux

    # KPI header
    assert "2 contrat(s)" in tab._lbl_kpi.text()
    assert "1 actif(s)" in tab._lbl_kpi.text()
    assert "2\u202f000.000 DT" in tab._lbl_kpi.text() or "2 000.000 DT" in tab._lbl_kpi.text()


def test_contrats_location_tab_filter(dummy_tab):
    """Vérifie le filtrage dynamique par recherche texte et statut."""
    tab, session, decl, soc = dummy_tab
    tab.load_data(decl)

    # Recherche texte "charguia"
    tab._search_input.setText("charguia")
    assert not tab._table.isRowHidden(1)
    assert tab._table.isRowHidden(0)

    # Réinitialisation texte
    tab._search_input.setText("")
    assert not tab._table.isRowHidden(0)
    assert not tab._table.isRowHidden(1)

    # Filtre statut : Actifs uniquement (index 1)
    tab._filter_statut.setCurrentIndex(1)
    # Ligne 0 est Actif -> visible ; Ligne 1 est Inactif -> caché
    assert not tab._table.isRowHidden(0)
    assert tab._table.isRowHidden(1)
