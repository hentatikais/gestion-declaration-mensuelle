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
    """Vérifie que les codes de retenue loyer (4, 5) pointent bien vers RS1_000002 (et code 1 = salaires)."""
    assert DGI_TO_TEJ_OPERATION.get(1) is None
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


def test_contrat_inactif_date_fin_calcul_loyer(session, qapp_session):
    """Un contrat passé à inactif conserve le calcul du loyer jusqu'à sa date_fin, puis 0 après."""
    from contrats_location_dialog_qt import ContratEditDialogQt

    soc = Societe(raison_sociale="SARL Fin Contrat", identifiant_fiscal="4234567/E/M/000")
    session.add(soc)
    session.commit()

    # Contrat résilié le 2026-06-30
    c_fin = ContratLocation(
        societe_id=soc.id,
        designation_local="Dépôt Résilié",
        bailleur_nom="Bailleur Test",
        bailleur_cin="09876543",
        date_debut="2026-01-01",
        date_fin="2026-06-30",
        loyer_initial_ht=1500.0,
        loyer_mensuel_ht=1500.0,
        taux_retenue=0.10,
        code_retenue=4,
        is_actif=False,
    )
    # Contrat inactif hérité sans date_fin -> toujours 0
    c_sans_fin = ContratLocation(
        societe_id=soc.id,
        designation_local="Ancien Local",
        bailleur_nom="Bailleur Ancien",
        date_debut="2025-01-01",
        date_fin=None,
        loyer_initial_ht=900.0,
        loyer_mensuel_ht=900.0,
        is_actif=False,
    )
    session.add_all([c_fin, c_sans_fin])
    session.commit()

    # Calcul mensuel : actif de Janvier à Juin 2026 inclus, 0 à partir de Juillet 2026
    assert c_fin.get_loyer_mois(2025, 12) == 0.0
    assert c_fin.get_loyer_mois(2026, 1) == 1500.0
    assert c_fin.get_loyer_mois(2026, 6) == 1500.0
    assert c_fin.get_loyer_mois(2026, 7) == 0.0
    assert c_sans_fin.get_loyer_mois(2026, 3) == 0.0

    # Synchronisation des retenues sur loyers : inclut c_fin en 06/2026, l'exclut en 07/2026
    d_juin = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=6)
    d_juil = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=7)
    session.add_all([d_juin, d_juil])
    session.commit()

    res_juin = synchroniser_retenues_loyers(session, cast(int, d_juin.id))
    assert res_juin["count"] == 1
    assert res_juin["total_loyers"] == 1500.0
    assert res_juin["total_rs"] == 150.0

    res_juil = synchroniser_retenues_loyers(session, cast(int, d_juil.id))
    assert res_juil["count"] == 0
    assert res_juil["total_loyers"] == 0.0

    # UI : décocher Actif désactive 'Durée indéterminée' et active 'Date de fin'
    dlg = ContratEditDialogQt(None, session, cast(int, soc.id))
    assert dlg._chk_actif.isChecked() is True
    assert dlg._chk_duree_indeterminee.isChecked() is True
    assert dlg._date_fin.isEnabled() is False

    dlg._chk_actif.setChecked(False)
    assert dlg._chk_duree_indeterminee.isChecked() is False
    assert dlg._chk_duree_indeterminee.isEnabled() is False
    assert dlg._date_fin.isEnabled() is True
    assert dlg._lbl_inactif_info.isHidden() is False

    dlg._chk_actif.setChecked(True)
    assert dlg._chk_duree_indeterminee.isEnabled() is True
    assert dlg._lbl_inactif_info.isHidden() is True
    dlg.close()
    dlg.deleteLater()


def test_contrat_charge_vs_produit_rs_etat_resultat_et_ui(session, qapp_session):
    """Vérifie la séparation CHARGE (613, RS sortante) vs PRODUIT (732, hors RS sortante, inclus en produit)."""
    from contrats_location_dialog_qt import ContratEditDialogQt
    from etat_resultat_dialog_qt import calculer_etat_resultat_annuel

    soc = Societe(raison_sociale="SARL Charge Produit", identifiant_fiscal="6234567/F/M/000")
    session.add(soc)
    session.commit()

    c_ch = ContratLocation(
        societe_id=soc.id,
        designation_local="Entrepôt Loué",
        bailleur_nom="Propriétaire Charge",
        bailleur_cin="01234567",
        date_debut="2026-01-01",
        loyer_initial_ht=1000.0,
        loyer_mensuel_ht=1000.0,
        taux_retenue=0.10,
        code_retenue=4,
        sens_contrat="CHARGE",
        is_actif=True,
    )
    c_pr = ContratLocation(
        societe_id=soc.id,
        designation_local="Bureau Sous-Loué",
        bailleur_nom="Locataire Client",
        bailleur_identifiant_fiscal="7777777/A/M/000",
        date_debut="2026-01-01",
        loyer_initial_ht=2500.0,
        loyer_mensuel_ht=2500.0,
        taux_retenue=0.10,
        code_retenue=5,
        sens_contrat="PRODUIT",
        soumis_tva=True,
        taux_tva=19.0,
        is_actif=True,
    )
    session.add_all([c_ch, c_pr])
    decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=3)
    session.add(decl)
    session.commit()

    assert c_ch.is_charge is True and c_ch.is_produit is False
    assert c_pr.is_produit is True and c_pr.is_charge is False

    # 1. RS sortante : seul le contrat CHARGE est pris en compte
    res_rs = synchroniser_retenues_loyers(session, cast(int, decl.id))
    assert res_rs["count"] == 1
    assert res_rs["total_loyers"] == 1000.0
    assert res_rs["total_rs"] == 100.0

    # 2. État de résultat annuel : CHARGE en loyers_annuels (12k), PRODUIT en loyers_produits_annuels (30k)
    er = calculer_etat_resultat_annuel(session, cast(int, soc.id), 2026)
    assert er["loyers_annuels"] == 12_000.0
    assert er["loyers_produits_annuels"] == 30_000.0
    assert er["resultat_exploitation"] == 18_000.0  # +30 000 - 12 000

    # 3. UI ContratEditDialogQt : bascule CHARGE -> PRODUIT adapte les libellés et la TVA
    dlg = ContratEditDialogQt(None, session, cast(int, soc.id))
    idx_prod = dlg._combo_sens.findData("PRODUIT")
    dlg._combo_sens.setCurrentIndex(idx_prod)
    assert "Locataire" in dlg._gb_bailleur.title()
    dlg._chk_soumis_tva.setChecked(True)
    assert dlg._spin_taux_tva.isEnabled() is True
    dlg.close()
    dlg.deleteLater()


def test_phase2_echeances_facturation_produits_et_alertes(session, qapp_session):
    """Teste l'échéancier mensuel, la facturation auto des loyers PRODUIT (idempotente) et les alertes."""
    from datetime import date
    from models import FactureVente, EcheanceLoyer
    from contrats_location_dialog_qt import (
        generer_echeances_loyers_mois,
        generer_factures_vente_loyers,
        get_alertes_contrats,
        EcheancierLoyersDialogQt,
    )

    soc = Societe(raison_sociale="SARL Phase 2", identifiant_fiscal="8234567/G/M/000")
    session.add(soc)
    session.commit()

    c_ch = ContratLocation(
        societe_id=soc.id,
        designation_local="Dépôt Nord",
        bailleur_nom="Bailleur Nord",
        date_debut="2025-01-01",
        date_fin="2026-04-15",
        date_prochaine_augmentation="2026-03-01",
        taux_augmentation=5.0,
        loyer_initial_ht=1000.0,
        loyer_mensuel_ht=1000.0,
        taux_retenue=0.10,
        sens_contrat="CHARGE",
        is_actif=True,
    )
    c_pr = ContratLocation(
        societe_id=soc.id,
        designation_local="Showroom Loué",
        bailleur_nom="Client Locataire SA",
        date_debut="2026-01-01",
        loyer_initial_ht=2000.0,
        loyer_mensuel_ht=2000.0,
        taux_retenue=0.10,
        sens_contrat="PRODUIT",
        soumis_tva=True,
        taux_tva=19.0,
        is_actif=True,
    )
    session.add_all([c_ch, c_pr])
    decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=3)
    session.add(decl)
    session.commit()

    # 1. Génération des échéances du mois 03/2026
    echs = generer_echeances_loyers_mois(session, cast(int, soc.id), 2026, 3)
    assert len(echs) == 2
    e_ch = next(e for e in echs if e.sens_contrat == "CHARGE")
    e_pr = next(e for e in echs if e.sens_contrat == "PRODUIT")
    assert e_ch.montant_ht == 1000.0 and e_ch.montant_rs == 100.0 and e_ch.net_a_regler == 900.0
    assert e_pr.montant_ht == 2000.0 and e_pr.montant_tva == 380.0 and e_pr.montant_ttc == 2380.0
    assert e_pr.montant_rs == 238.0 and e_pr.net_a_regler == 2142.0

    # 2. Génération factures de vente pour contrats PRODUIT (idempotente)
    res1 = generer_factures_vente_loyers(session, cast(int, decl.id))
    assert res1["created"] == 1 and res1["skipped"] == 0
    assert res1["total_ht"] == 2000.0
    assert res1["total_ttc"] == 2381.0  # 2000 + 380 TVA + 1 DT timbre

    fvs = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
    assert len(fvs) == 1
    assert fvs[0].base_19 == 2000.0 and fvs[0].tva_19 == 380.0 and fvs[0].timbre == 1.0

    res2 = generer_factures_vente_loyers(session, cast(int, decl.id))
    assert res2["created"] == 0 and res2["skipped"] == 1

    # 3. Alertes automatiques au 2026-03-20 (augmentation échue + fin proche <= 30j)
    alertes = get_alertes_contrats(session, cast(int, soc.id), date_ref=date(2026, 3, 20))
    assert any("Augmentation échue" in a for a in alertes)
    assert any("Fin de contrat proche" in a for a in alertes)

    # 4. Ouverture UI EcheancierLoyersDialogQt
    from contextlib import contextmanager
    @contextmanager
    def _sess_ctx():
        yield session

    dlg = EcheancierLoyersDialogQt(None, _sess_ctx, cast(int, soc.id), annee=2026, mois=3)
    assert dlg._table.rowCount() == 2
    dlg.close()
    dlg.deleteLater()


def test_export_pdf_contrats_avec_et_sans_historique(session, qapp_session, tmp_path):
    """Vérifie la génération HTML & PDF des contrats avec ou sans historique des augmentations."""
    from contrats_location_dialog_qt import build_contrats_location_html, exporter_contrats_pdf

    soc = Societe(raison_sociale="SARL PDF Loyers", identifiant_fiscal="9234567/H/M/000")
    session.add(soc)
    session.commit()

    c = ContratLocation(
        societe_id=soc.id,
        designation_local="Siège Tunis",
        bailleur_nom="Bailleur PDF",
        date_debut="2024-01-01",
        loyer_initial_ht=1000.0,
        loyer_mensuel_ht=1050.0,
        taux_retenue=0.10,
        sens_contrat="CHARGE",
        is_actif=True,
    )
    session.add(c)
    session.flush()
    session.add(AugmentationLoyer(
        contrat_id=c.id,
        date_effet="2025-01-01",
        ancien_loyer=1000.0,
        nouveau_loyer=1050.0,
        taux_pourcentage=5.0,
        motif="Indexation annuelle 2025",
    ))
    session.commit()

    html_avec = build_contrats_location_html(soc, [c], inclure_historique=True)
    assert "Indexation annuelle 2025" in html_avec
    assert "Historique des augmentations" in html_avec

    html_sans = build_contrats_location_html(soc, [c], inclure_historique=False)
    assert "Indexation annuelle 2025" not in html_sans
    assert "Synthèse (sans historique)" in html_sans

    pdf_avec = tmp_path / "contrats_avec_hist.pdf"
    exporter_contrats_pdf(str(pdf_avec), soc, [c], inclure_historique=True)
    assert pdf_avec.exists() and pdf_avec.stat().st_size > 1000
    assert pdf_avec.read_bytes().startswith(b"%PDF-")

    pdf_sans = tmp_path / "contrats_sans_hist.pdf"
    exporter_contrats_pdf(str(pdf_sans), soc, [c], inclure_historique=False)
    assert pdf_sans.exists() and pdf_sans.stat().st_size > 1000
    assert pdf_sans.read_bytes().startswith(b"%PDF-")






