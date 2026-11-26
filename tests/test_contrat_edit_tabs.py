# -*- coding: utf-8 -*-
"""
Tests unitaires pour l'organisation en onglets de ContratEditDialogQt.
"""
from typing import Any
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, Societe, ContratLocation
from contrats_location_dialog_qt import ContratEditDialogQt


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    sess = Session()
    yield sess
    sess.close()


def test_contrat_edit_dialog_tabs_structure(qapp_session, session):
    """Vérifie que la fenêtre d'édition de contrat comporte bien 2 onglets fusionnés."""
    soc = Societe(raison_sociale="SARL Onglets", identifiant_fiscal="1234567A")
    session.add(soc)
    session.commit()

    class DummyDB:
        def __call__(self):
            return session

    soc_any: Any = soc
    dlg = ContratEditDialogQt(None, DummyDB(), soc_any.id)

    # Vérification de la présence du QTabWidget et de ses 2 onglets
    assert hasattr(dlg, "_tabs")
    assert dlg._tabs.count() == 2

    tab_titles = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
    assert "Local" in tab_titles[0] and "Propriétaire" in tab_titles[0]
    assert "Conditions" in tab_titles[1] and "Augmentations" in tab_titles[1]


def test_contrat_edit_dialog_validation_tab_switch(qapp_session, session, monkeypatch):
    """Vérifie que l'échec de validation bascule automatiquement sur l'onglet concerné."""
    import contrats_location_dialog_qt
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_warning", lambda *args, **kwargs: None)

    soc = Societe(raison_sociale="SARL Onglets 2", identifiant_fiscal="1234567B")
    session.add(soc)
    session.commit()

    class DummyDB:
        def __call__(self):
            return session

    soc_any: Any = soc
    dlg = ContratEditDialogQt(None, DummyDB(), soc_any.id)

    # 1. Designation vide -> Doit basculer sur l'onglet 0
    dlg._txt_designation.setText("")
    dlg._save_contrat()
    assert dlg._tabs.currentIndex() == 0

    # 2. Designation renseignée, Bailleur vide -> Doit aussi rester/basculer sur l'onglet 0
    dlg._txt_designation.setText("Bureau Test")
    dlg._txt_nom_bailleur.setText("")
    dlg._tabs.setCurrentIndex(1)
    dlg._save_contrat()
    assert dlg._tabs.currentIndex() == 0

    # 3. Bailleur renseigné, Loyer <= 0 -> Doit basculer sur l'onglet 1
    dlg._txt_nom_bailleur.setText("Ali Bailleur")
    dlg._spin_loyer_init.setValue(0.0)
    dlg._tabs.setCurrentIndex(0)
    dlg._save_contrat()
    assert dlg._tabs.currentIndex() == 1


def test_contrat_periodicite_and_debut_augmentation(qapp_session, session, monkeypatch):
    """Vérifie la saisie et le calcul automatique de la périodicité et début des augmentations."""
    from PySide6.QtCore import QDate
    import contrats_location_dialog_qt
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_warning", lambda *args, **kwargs: None)

    soc = Societe(raison_sociale="SARL Periodicite", identifiant_fiscal="9876543A")
    session.add(soc)
    session.commit()

    class DummyDB:
        def __call__(self):
            return session

    soc_any: Any = soc
    dlg = ContratEditDialogQt(None, DummyDB(), soc_any.id)

    # Remplissage des champs obligatoires
    dlg._txt_designation.setText("Magasin Centre Ville")
    dlg._txt_nom_bailleur.setText("Société Immobilière")
    dlg._spin_loyer_init.setValue(1500.0)
    dlg._spin_loyer_actuel.setValue(1500.0)

    # Configuration clause augmentation : début 01/03/2026, triennale (tous les 3 ans)
    dlg._date_debut_aug.setDate(QDate(2026, 3, 1))
    idx_triennale = dlg._combo_periodicite_aug.findText("Tous les 3 ans (Triennale)")
    assert idx_triennale >= 0
    dlg._combo_periodicite_aug.setCurrentIndex(idx_triennale)

    # Vérification du recalcul automatique de la prochaine échéance (+3 ans -> 01/03/2029)
    assert dlg._date_prochaine_aug.date().toString("yyyy-MM-dd") == "2029-03-01"

    # Sauvegarde
    dlg._save_contrat()

    # Relecture en base
    saved = session.query(ContratLocation).filter_by(designation_local="Magasin Centre Ville").first()
    assert saved is not None
    assert saved.periodicite_augmentation == "Tous les 3 ans (Triennale)"
    assert saved.date_debut_augmentation == "2026-03-01"
    assert saved.date_prochaine_augmentation == "2029-03-01"

