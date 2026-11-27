# -*- coding: utf-8 -*-
import pytest
from typing import Any, cast
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base, Societe, DeclarationMensuelle, ContratLocation, AugmentationLoyer, RetenueSource, RetenueDetail
from contrats_location_dialog_qt import synchroniser_retenues_loyers
from export_tej import DGI_TO_TEJ_OPERATION, TejXmlExporter

@pytest.fixture
def session():
    from sqlalchemy.pool import StaticPool
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    sess = Session()
    yield sess
    sess.close()

def test_contrat_creation_and_loyer_calculation(session):
    """Teste la création d'un contrat de location et le calcul du loyer."""
    soc = Societe(raison_sociale="SARL Test", identifiant_fiscal="1234567/A/M/000")
    session.add(soc)
    session.commit()

    contrat = ContratLocation(
        societe_id=soc.id,
        designation_local="Bureau Tunis Belvédère",
        bailleur_nom="Mohamed Ben Salah",
        bailleur_cin="08123456",
        date_debut="2025-01-01",
        date_fin=None,
        loyer_initial_ht=1000.0,
        loyer_mensuel_ht=1000.0,
        taux_retenue=0.15,
        code_retenue=4,
        is_actif=True
    )
    session.add(contrat)
    session.commit()

    # En 2025-01, le loyer doit être 1000.0 DT
    assert contrat.get_loyer_mois(2025, 1) == 1000.0
    base, taux, mt_rs = contrat.calculer_retenue_mois(2025, 1)
    assert base == 1000.0
    assert taux == 0.15
    assert mt_rs == 150.0  # 15% de 1000

    # Avant la date de début (ex: 2024-12), le loyer doit être 0
    assert contrat.get_loyer_mois(2024, 12) == 0.0

def test_contrat_augmentations_successives(session):
    """Teste l'application d'augmentations de loyer et le calcul temporel."""
    soc = Societe(raison_sociale="SARL Test 2", identifiant_fiscal="2234567/B/M/000")
    session.add(soc)
    session.commit()

    contrat = ContratLocation(
        societe_id=soc.id,
        designation_local="Dépôt Sousse",
        bailleur_nom="Société Immobilière du Centre",
        bailleur_identifiant_fiscal="9876543/C/M/000",
        date_debut="2024-01-01",
        loyer_initial_ht=2000.0,
        loyer_mensuel_ht=2000.0,
        taux_retenue=0.15,
        code_retenue=5,
        is_actif=True
    )
    session.add(contrat)
    session.commit()

    # 1ère augmentation : au 2025-01-01 (+5% -> 2100 DT)
    aug1 = AugmentationLoyer(
        contrat_id=contrat.id,
        date_effet="2025-01-01",
        ancien_loyer=2000.0,
        nouveau_loyer=2100.0,
        taux_pourcentage=5.0,
        motif="Augmentation annuelle 2025"
    )
    # 2ème augmentation : au 2026-01-01 (+5% -> 2205 DT)
    aug2 = AugmentationLoyer(
        contrat_id=contrat.id,
        date_effet="2026-01-01",
        ancien_loyer=2100.0,
        nouveau_loyer=2205.0,
        taux_pourcentage=5.0,
        motif="Augmentation annuelle 2026"
    )
    session.add_all([aug1, aug2])
    c_any: Any = contrat
    c_any.loyer_mensuel_ht = 2205.0
    session.commit()

    # Vérification temporelle
    assert contrat.get_loyer_mois(2024, 6) == 2000.0
    assert contrat.get_loyer_mois(2025, 6) == 2100.0
    assert contrat.get_loyer_mois(2026, 3) == 2205.0

    base, taux, rs = contrat.calculer_retenue_mois(2026, 3)
    assert base == 2205.0
    assert taux == 0.15
    assert rs == round(2205.0 * 0.15, 3)

def test_synchroniser_retenues_loyers_dans_declaration(session):
    """Teste la synchronisation automatique des loyers dans une déclaration mensuelle."""
    soc = Societe(raison_sociale="SARL Décl", identifiant_fiscal="3234567/D/M/000")
    session.add(soc)
    session.commit()

    decl = DeclarationMensuelle(
        societe_id=soc.id,
        annee=2026,
        mois=3
    )
    session.add(decl)
    session.commit()

    # Deux contrats actifs pour cette société
    c1 = ContratLocation(
        societe_id=soc.id,
        designation_local="Local A",
        bailleur_nom="Propriétaire 1",
        bailleur_cin="11111111",
        date_debut="2025-01-01",
        loyer_initial_ht=1200.0,
        loyer_mensuel_ht=1200.0,
        taux_retenue=0.15,
        code_retenue=4,
        is_actif=True
    )
    c2 = ContratLocation(
        societe_id=soc.id,
        designation_local="Local B",
        bailleur_nom="Propriétaire 2",
        bailleur_identifiant_fiscal="2222222/B/M/000",
        date_debut="2025-06-01",
        loyer_initial_ht=800.0,
        loyer_mensuel_ht=800.0,
        taux_retenue=0.15,
        code_retenue=4,
        is_actif=True
    )
    # Un contrat inactif (ne doit pas être pris)
    c3 = ContratLocation(
        societe_id=soc.id,
        designation_local="Local Inactif",
        bailleur_nom="Propriétaire 3",
        date_debut="2025-01-01",
        loyer_initial_ht=500.0,
        loyer_mensuel_ht=500.0,
        is_actif=False
    )
    session.add_all([c1, c2, c3])
    session.commit()

    # Synchroniser
    decl_any: Any = decl
    res = synchroniser_retenues_loyers(session, decl_any.id)

    assert res["count"] == 2
    assert res["total_loyers"] == 2000.0  # 1200 + 800
    assert res["total_rs"] == 300.0       # 180 + 120

    # Vérifier en DB
    rs_list = session.query(RetenueSource).filter_by(declaration_id=decl.id, code=4).all()
    assert len(rs_list) == 1
    rs_obj = rs_list[0]
    assert rs_obj.assiette == 2000.0
    assert rs_obj.montant == 300.0

    details = session.query(RetenueDetail).filter_by(declaration_id=decl.id).all()
    assert len(details) == 2
    noms = {d.nom_beneficiaire for d in details}
    assert "Propriétaire 1" in noms
    assert "Propriétaire 2" in noms

    # Vérifier que le total de la déclaration a été recalculé
    assert decl.montant_total >= 300.0

def test_export_tej_loyer_operation_mapping():
    """Vérifie que les codes de retenue loyer (1, 4, 5) pointent bien vers RS1_000002."""
    assert DGI_TO_TEJ_OPERATION.get(1) == "RS1_000002"
    assert DGI_TO_TEJ_OPERATION.get(4) == "RS1_000002"
    assert DGI_TO_TEJ_OPERATION.get(5) == "RS1_000002"
    assert DGI_TO_TEJ_OPERATION.get(11) == "RS1_000001"


def test_augmentation_edit_and_history_dialog(qapp_session, monkeypatch):
    """Teste la correction d'une augmentation de loyer et l'historique (Remarque 6)."""
    from sqlalchemy.pool import StaticPool
    from PySide6.QtWidgets import QMessageBox
    import contrats_location_dialog_qt
    from contrats_location_dialog_qt import AugmentationEditDialogQt, HistoriqueAugmentationsDialogQt

    monkeypatch.setattr(contrats_location_dialog_qt, "styled_info", lambda *args, **kwargs: None)
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_critical", lambda *args, **kwargs: None)
    monkeypatch.setattr(contrats_location_dialog_qt.QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)

    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    with Session() as session:
        soc = Societe(raison_sociale="SARL Test Aug", identifiant_fiscal="9999999/A/M/000")
        session.add(soc)
        session.commit()

        c = ContratLocation(
            societe_id=soc.id,
            designation_local="Bureaux A1",
            bailleur_nom="Bailleur Test",
            date_debut="2024-01-01",
            loyer_initial_ht=1000.0,
            loyer_mensuel_ht=1100.0,
            taux_augmentation=10.0
        )
        session.add(c)
        session.commit()

        aug = AugmentationLoyer(
            contrat_id=c.id,
            date_effet="2025-01-01",
            ancien_loyer=1000.0,
            nouveau_loyer=1100.0,
            taux_pourcentage=10.0,
            motif="Augmentation annuelle initiale"
        )
        session.add(aug)
        session.commit()
        aug_id: int = cast(int, getattr(aug, "id"))
        c_id: int = cast(int, getattr(c, "id"))

    # 1. Tester la modification / correction via AugmentationEditDialogQt
    dlg_edit = AugmentationEditDialogQt(None, Session, aug_id)
    assert dlg_edit._spin_nouveau.value() == 1100.0
    assert dlg_edit._txt_motif.text() == "Augmentation annuelle initiale"

    # Corriger à 1150.0 DT et motif "Avenant n°1 corrigé"
    dlg_edit._spin_nouveau.setValue(1150.0)
    dlg_edit._txt_motif.setText("Avenant n°1 corrigé")
    dlg_edit._save_data()
    dlg_edit.close()
    dlg_edit.deleteLater()

    # Vérification en base de données
    with Session() as s:
        aug_db = s.query(AugmentationLoyer).filter_by(id=aug_id).first()
        assert aug_db is not None
        assert aug_db.nouveau_loyer == 1150.0
        assert aug_db.motif == "Avenant n°1 corrigé"

        # Vérifier que le loyer_mensuel_ht du contrat a été mis à jour à 1150.0
        c_db = s.query(ContratLocation).filter_by(id=c_id).first()
        assert c_db is not None
        assert c_db.loyer_mensuel_ht == 1150.0

    # 2. Tester le dialogue Historique (présence des boutons Modifier, Supprimer, Imprimer)
    dlg_hist = HistoriqueAugmentationsDialogQt(None, Session, c_id)
    assert dlg_hist._table.rowCount() == 1
    it_loy = dlg_hist._table.item(0, 2)
    assert it_loy is not None and "1150.000 DT" in it_loy.text()

    # Supprimer l'augmentation via le dialogue
    import contrats_location_dialog_qt
    monkeypatch.setattr(contrats_location_dialog_qt.QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    dlg_hist._table.selectRow(0)
    dlg_hist._del_augmentation()
    dlg_hist.close()
    dlg_hist.deleteLater()

    # Vérifier que le loyer du contrat est revenu à son loyer initial (1000.0)
    with Session() as s:
        assert s.query(AugmentationLoyer).filter_by(id=aug_id).first() is None
        c_after_del = s.query(ContratLocation).filter_by(id=c_id).first()
        assert c_after_del is not None
        assert c_after_del.loyer_mensuel_ht == 1000.0


def test_generer_historique_augmentations_auto(monkeypatch, qapp_session):
    """Vérifie la génération automatique d'historique pour un ancien contrat."""
    from datetime import date
    from PySide6.QtWidgets import QMessageBox
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import create_engine
    from models import Base, Societe, ContratLocation, AugmentationLoyer
    from contrats_location_dialog_qt import generer_historique_augmentations_auto, HistoriqueAugmentationsDialogQt
    import contrats_location_dialog_qt

    monkeypatch.setattr(contrats_location_dialog_qt, "styled_info", lambda *args, **kwargs: None)
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(contrats_location_dialog_qt.QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)

    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    with Session() as session:
        soc = Societe(raison_sociale="SARL Auto Hist", identifiant_fiscal="8888888/A/M/000")
        session.add(soc)
        session.commit()

        # Contrat ancien démarré en 2021 à 1000 DT, hausse annuelle de 5%
        c = ContratLocation(
            societe_id=soc.id,
            designation_local="Bureaux 2021",
            bailleur_nom="Propriétaire Ancien",
            date_debut="2021-01-01",
            loyer_initial_ht=1000.0,
            loyer_mensuel_ht=1000.0,
            taux_augmentation=5.0,
            periodicite_augmentation="Annuelle (1 an)"
        )
        session.add(c)
        session.commit()
        c_id = getattr(c, "id")

        # 1. Génération automatique jusqu'au 01/06/2025
        created = generer_historique_augmentations_auto(session, c, date_cible=date(2025, 6, 1))
        session.commit()

        # 4 augmentations attendues : 2022-01-01, 2023-01-01, 2024-01-01, 2025-01-01
        assert len(created) == 4
        assert [a.date_effet for a in created] == ["2022-01-01", "2023-01-01", "2024-01-01", "2025-01-01"]
        assert created[0].ancien_loyer == 1000.0
        assert created[0].nouveau_loyer == 1050.0
        assert created[1].nouveau_loyer == 1102.500
        assert created[2].nouveau_loyer == 1157.625
        assert created[3].nouveau_loyer == 1215.506

        # Vérifier mise à jour du contrat
        assert c.loyer_mensuel_ht == 1215.506
        assert c.date_prochaine_augmentation == "2026-01-01"

        # Vérifier que get_loyer_mois reflète exactement chaque tranche temporelle
        assert c.get_loyer_mois(2021, 6) == 1000.0
        assert c.get_loyer_mois(2022, 6) == 1050.0
        assert c.get_loyer_mois(2023, 6) == 1102.500
        assert c.get_loyer_mois(2024, 6) == 1157.625
        assert c.get_loyer_mois(2025, 6) == 1215.506

        # 2. Re-générer à la même date cible : ne doit rien dupliquer
        created_again = generer_historique_augmentations_auto(session, c, date_cible=date(2025, 6, 1))
        assert len(created_again) == 0

    # 3. Tester le bouton auto dans HistoriqueAugmentationsDialogQt
    dlg_hist = HistoriqueAugmentationsDialogQt(None, Session, cast(int, c_id))
    assert dlg_hist._table.rowCount() == 4
    dlg_hist._auto_fill_history()
    dlg_hist.close()
    dlg_hist.deleteLater()


