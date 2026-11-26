# -*- coding: utf-8 -*-
"""
Tests unitaires pour les fonctionnalités de factures liées aux tiers (Remarque 10 & 11) :
- TiersFacturesWidget & TiersFacturesDialogQt
- FacturesSansTiersDialogQt
"""

import os
import tempfile
import pytest
from datetime import datetime

from PySide6.QtWidgets import QApplication

from database_pg import DatabaseManager
from models import Societe, DeclarationMensuelle, FactureAchat, FactureVente, Tiers, TypeTiers, StatutDeclaration
from tiers_factures_widget_qt import TiersFacturesWidget
from factures_sans_tiers_dialog_qt import FacturesSansTiersDialogQt
import tiers_dialogs_qt
from tiers_dialogs_qt import TiersCreateDialogQt


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def tiers_test_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = DatabaseManager(db_path=path, db_type="sqlite")

    session = db.get_session()
    assert session is not None
    with session:
        soc = Societe(
            raison_sociale="STE TEST TIERS SARL",
            identifiant_fiscal="1111111A",
            adresse="Tunis",
            ville="Tunis"
        )
        session.add(soc)
        session.flush()

        decl = DeclarationMensuelle(
            societe_id=soc.id,
            mois=3,
            annee=2026,
            statut=StatutDeclaration.BROUILLON
        )
        session.add(decl)
        session.flush()

        t1 = Tiers(
            societe_id=soc.id,
            type_tiers=TypeTiers.FOURNISSEUR,
            nom="FOURNISSEUR OFFICIEL",
            identifiant_fiscal="2222222B"
        )
        session.add(t1)
        session.flush()

        # Facture achat liée à t1
        f_achat_linked = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=t1.id,
            fournisseur=t1.nom,
            facture_numero="FAC-ACH-001",
            date_facture=datetime(2026, 3, 5),
            total_ht=1000.0,
            total_tva=190.0,
            total_ttc=1190.0,
            ordre=1
        )
        session.add(f_achat_linked)

        # Facture achat orpheline (sans tiers)
        f_achat_orpheline = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=None,
            fournisseur="FOURNISSEUR NON ENREGISTRE",
            facture_numero="FAC-ACH-ORPH",
            date_facture=datetime(2026, 3, 10),
            total_ht=500.0,
            total_tva=95.0,
            total_ttc=595.0,
            ordre=2
        )
        session.add(f_achat_orpheline)

        # Facture vente orpheline (sans tiers)
        f_vente_orpheline = FactureVente(
            declaration_id=decl.id,
            societe_id=soc.id,
            client_tiers_id=None,
            client="CLIENT NON ENREGISTRE",
            facture_numero="FAC-VTE-ORPH",
            date_facture=datetime(2026, 3, 12),
            total_ht=2000.0,
            total_tva=380.0,
            total_ttc=2380.0,
            ordre=1
        )
        session.add(f_vente_orpheline)
        session.commit()

        yield {
            "db": db,
            "path": path,
            "soc_id": getattr(soc, "id"),
            "decl_id": getattr(decl, "id"),
            "tier_id": getattr(t1, "id"),
            "achat_orph_id": getattr(f_achat_orpheline, "id"),
            "vente_orph_id": getattr(f_vente_orpheline, "id"),
        }

    try:
        os.remove(path)
    except OSError:
        pass


def test_tiers_factures_widget(qapp, tiers_test_db):
    """Vérifie que TiersFacturesWidget affiche bien les factures d'un tiers spécifique."""
    db = tiers_test_db["db"]
    tier_id = tiers_test_db["tier_id"]

    widget = TiersFacturesWidget(None, db, tiers_id=tier_id, tiers_nom="FOURNISSEUR OFFICIEL")
    assert len(widget._all_invoices) == 1
    assert widget._all_invoices[0]["numero"] == "FAC-ACH-001"
    assert widget._all_invoices[0]["ht"] == 1000.0
    assert widget._table.rowCount() == 1

    # Filtrer par ventes (doit être vide)
    widget._combo_sens.setCurrentIndex(2) # Ventes
    assert widget._table.rowCount() == 0

    # Remettre sur toutes les factures
    widget._combo_sens.setCurrentIndex(0)
    assert widget._table.rowCount() == 1


def test_factures_sans_tiers_dialog(qapp, tiers_test_db, monkeypatch):
    """Vérifie que FacturesSansTiersDialogQt liste les factures orphelines et permet la liaison."""
    from unittest.mock import MagicMock
    import factures_sans_tiers_dialog_qt
    monkeypatch.setattr(factures_sans_tiers_dialog_qt, "styled_info", MagicMock())
    monkeypatch.setattr(factures_sans_tiers_dialog_qt, "styled_warning", MagicMock())
    monkeypatch.setattr(factures_sans_tiers_dialog_qt, "styled_critical", MagicMock())

    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]
    tier_id = tiers_test_db["tier_id"]
    achat_orph_id = tiers_test_db["achat_orph_id"]

    dlg = FacturesSansTiersDialogQt(None, db, societe_id=soc_id)
    assert len(dlg._items_cache) == 2  # 1 achat orphelin + 1 vente orpheline
    assert dlg._table.rowCount() == 2

    # Lier l'achat orphelin au tiers existant
    dlg._apply_tiers_link(achat_orph_id, "Achat", tier_id)

    # Vérifier que la facture est mise à jour en base et disparaît de la liste
    session = db.get_session()
    assert session is not None
    with session:
        fa = session.query(FactureAchat).filter_by(id=achat_orph_id).first()
        assert fa is not None
        assert fa.fournisseur_tiers_id == tier_id

    # La liste ne doit plus contenir que la facture de vente orpheline
    assert len(dlg._items_cache) == 1
    assert dlg._items_cache[0]["sens"] == "Vente"
    assert dlg._table.rowCount() == 1
    dlg.close()


def test_navigation_fournisseurs_fleches(qapp, tiers_test_db, monkeypatch):
    """Vérifie la navigation par flèches entre fournisseurs dans la fiche tiers."""
    from unittest.mock import MagicMock
    import tiers_dialogs_qt
    monkeypatch.setattr(tiers_dialogs_qt, "styled_info", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_warning", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_critical", MagicMock())

    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]

    # Création de 3 fournisseurs
    session = db.get_session()
    assert session is not None
    with session:
        t_a = Tiers(societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR, nom="FOURNISSEUR ALPHA", identifiant_fiscal="1111111A")
        t_b = Tiers(societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR, nom="FOURNISSEUR BETA", identifiant_fiscal="2222222B")
        t_c = Tiers(societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR, nom="FOURNISSEUR GAMMA", identifiant_fiscal="3333333C")
        session.add_all([t_a, t_b, t_c])
        session.commit()
        id_a, id_b, id_c = getattr(t_a, "id"), getattr(t_b, "id"), getattr(t_c, "id")

    all_ids = [id_a, id_b, id_c]

    # Ouvrir la fiche tiers en modification sur le premier fournisseur
    dlg = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR,
        tiers_id=id_a, societe_id=soc_id,
        all_tiers_ids=all_ids, current_index=0
    )

    # Vérifications initiales
    assert not dlg._nav_bar_widget.isHidden()
    assert dlg._nav_index == 0
    assert dlg.tiers_id == id_a
    assert dlg._fields["nom"].text() == "FOURNISSEUR ALPHA"
    assert dlg._btn_nav_prev.isEnabled() is False
    assert dlg._btn_nav_next.isEnabled() is True
    assert "1 / 3" in dlg._lbl_nav_info.text()

    # Naviguer vers le suivant (Flèche Droite / Suivant ▶)
    dlg._navigate_tiers(1)
    assert dlg._nav_index == 1
    assert dlg.tiers_id == id_b
    assert dlg._fields["nom"].text() == "FOURNISSEUR BETA"
    assert dlg._btn_nav_prev.isEnabled() is True
    assert dlg._btn_nav_next.isEnabled() is True
    assert "2 / 3" in dlg._lbl_nav_info.text()

    # Naviguer vers le suivant (Flèche Droite -> dernier)
    dlg._navigate_tiers(1)
    assert dlg._nav_index == 2
    assert dlg.tiers_id == id_c
    assert dlg._fields["nom"].text() == "FOURNISSEUR GAMMA"
    assert dlg._btn_nav_prev.isEnabled() is True
    assert dlg._btn_nav_next.isEnabled() is False
    assert "3 / 3" in dlg._lbl_nav_info.text()

    # Naviguer vers le précédent (Flèche Gauche / ◀ Précédent)
    dlg._navigate_tiers(-1)
    assert dlg._nav_index == 1
    assert dlg.tiers_id == id_b
    assert dlg._fields["nom"].text() == "FOURNISSEUR BETA"

    # Aller au premier (⏮ Premier)
    dlg._navigate_tiers_index(0)
    assert dlg._nav_index == 0
    assert dlg.tiers_id == id_a
    assert dlg._fields["nom"].text() == "FOURNISSEUR ALPHA"

    dlg.close()


def test_navigation_fournisseurs_factures_dialog(qapp, tiers_test_db, monkeypatch):
    """Vérifie la navigation par flèches entre fournisseurs dans la consultation des factures."""
    from tiers_factures_widget_qt import TiersFacturesDialogQt
    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]
    tier_id = tiers_test_db["tier_id"]

    # Création d'un second fournisseur
    session = db.get_session()
    assert session is not None
    with session:
        t2 = Tiers(societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR, nom="FOURNISSEUR SECONDAIRE")
        session.add(t2)
        session.commit()
        id2 = getattr(t2, "id")

    all_ids = [tier_id, id2]

    dlg = TiersFacturesDialogQt(
        None, db, tiers_id=tier_id, tiers_nom="FOURNISSEUR OFFICIEL",
        all_tiers_ids=all_ids, current_index=0
    )

    assert hasattr(dlg, "_btn_prev")
    assert dlg._btn_prev.isEnabled() is False
    assert dlg._btn_next.isEnabled() is True
    assert "1 / 2" in dlg._lbl_nav.text()

    # Naviguer vers le fournisseur suivant
    dlg._navigate(1)
    assert dlg.tiers_id == id2
    assert dlg.tiers_nom == "FOURNISSEUR SECONDAIRE"
    assert dlg._btn_prev.isEnabled() is True
    assert dlg._btn_next.isEnabled() is False
    assert "2 / 2" in dlg._lbl_nav.text()

    # Revenir au précédent
    dlg._navigate(-1)
    assert dlg.tiers_id == tier_id
    assert dlg.tiers_nom == "FOURNISSEUR OFFICIEL"
    assert dlg._btn_prev.isEnabled() is False

    dlg.close()


def test_fiche_bailleur_rubrique_rs_loyer(qapp, tiers_test_db, monkeypatch):
    """Vérifie la présence et le comportement de la rubrique Retenue sur Loyer dans la fiche Tiers/Bailleur."""
    from unittest.mock import MagicMock
    monkeypatch.setattr(tiers_dialogs_qt, "styled_info", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_warning", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_critical", MagicMock())

    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]

    # 1. Mode Création : cocher la case Bailleur
    dlg = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc_id
    )
    assert hasattr(dlg, "_chk_bailleur")
    assert hasattr(dlg, "_chk_bailleur_identite")
    assert hasattr(dlg, "_lbl_bailleur_rs_badge")
    assert dlg._chk_bailleur.isChecked() is False
    assert dlg._chk_bailleur_identite.isChecked() is False

    # Cocher la case Bailleur sur Identité -> active RS, synchronise Fiscalité et sélectionne Code 5 (PM par défaut)
    dlg._chk_bailleur_identite.setChecked(True)
    assert dlg._chk_bailleur.isChecked() is True
    assert dlg._chk_rs_applicable.isChecked() is True
    assert not dlg._lbl_bailleur_rs_badge.isHidden()
    assert "Code 5" in dlg._lbl_bailleur_rs_badge.text()
    data_pm = dlg._rs_taux_combo.currentData()
    assert isinstance(data_pm, dict)
    assert data_pm["code"] == 5
    assert abs(data_pm["taux"] - 0.15) < 0.001

    # Basculer vers Personne Physique (PP) -> doit basculer automatiquement sur Code 4 (PP)
    dlg._rb_pp.setChecked(True)
    dlg._on_type_personne_changed(1, True)
    data_pp = dlg._rs_taux_combo.currentData()
    assert isinstance(data_pp, dict)
    assert data_pp["code"] == 4
    assert abs(data_pp["taux"] - 0.15) < 0.001
    assert "Code 4" in dlg._lbl_bailleur_rs_badge.text()

    # Sauvegarder ce bailleur PP
    dlg._fields["nom"].setText("PROPRIETAIRE BEN SALAH")
    dlg._fields["cin"].setText("08765432")
    assert dlg._save_data() is True
    assert isinstance(dlg.created_tiers, Tiers)
    bailleur_id = getattr(dlg.created_tiers, "id")
    dlg.close()

    # 2. Recharger le bailleur : la case Bailleur doit être cochée automatiquement sur les deux onglets
    dlg_edit = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, tiers_id=bailleur_id, societe_id=soc_id
    )
    assert dlg_edit._chk_bailleur.isChecked() is True
    assert dlg_edit._chk_bailleur_identite.isChecked() is True
    assert dlg_edit._chk_rs_applicable.isChecked() is True
    assert not dlg_edit._lbl_bailleur_rs_badge.isHidden()
    cur_data = dlg_edit._rs_taux_combo.currentData()
    assert cur_data["code"] == 4
    assert abs(cur_data["taux"] - 0.15) < 0.001
    dlg_edit.close()


def test_contrat_rubrique_rs_loyer_sync(qapp, tiers_test_db):
    """Vérifie l'affichage et la synchronisation de la retenue à la source sur loyer dans le contrat."""
    from contrats_location_dialog_qt import ContratEditDialogQt
    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]

    dlg = ContratEditDialogQt(None, db, societe_id=soc_id)
    assert hasattr(dlg, "_lbl_rs_bailleur_info")
    # Valeur initiale par défaut (Code 4 PP 15.0%)
    assert "Code 4" in dlg._lbl_rs_bailleur_info.text()
    assert "15.0%" in dlg._lbl_rs_bailleur_info.text()

    # Saisie d'un matricule fiscal (PM) sans CIN -> doit basculer automatiquement sur Code 5
    dlg._txt_mf_bailleur.setText("1234567A/A/M/000")
    assert dlg._combo_code_dgi.currentData() == 5
    assert "Code 5" in dlg._lbl_rs_bailleur_info.text()

    # Changement du taux personnalisé
    idx_cust = dlg._combo_taux_rs.findData(-1)
    dlg._combo_taux_rs.setCurrentIndex(idx_cust)
    dlg._spin_taux_custom.setValue(10.0)
    assert "10.0%" in dlg._lbl_rs_bailleur_info.text()

    dlg.close()


def test_tiers_deletion_rules(tiers_test_db):
    """Vérifie la règle de suppression d'un tiers (bloquée si facture ou contrat de location, autorisée si aucun)."""
    from models import Tiers, TypeTiers, ContratLocation
    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]
    tier_id = tiers_test_db["tier_id"]  # ce tiers a déjà une facture d'achat liée

    # 1. Tiers avec facture -> suppression bloquée
    can_del, reason, counts = db.check_tiers_deletable(tier_id)
    assert can_del is False
    assert counts["factures_achat"] >= 1
    assert "facture(s) fournisseur" in reason
    try:
        db.delete_tiers(tier_id)
        assert False, "Aurait dû lever ValueError"
    except ValueError as e:
        assert "Impossible de supprimer" in str(e)

    # 2. Tiers bailleur avec contrat de location -> suppression bloquée
    session = db.get_session()
    assert session is not None
    with session:
        t_bailleur = Tiers(
            societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR,
            nom="BAILLEUR IMMO TEST", cin="01234567"
        )
        session.add(t_bailleur)
        session.flush()
        bailleur_id = getattr(t_bailleur, "id")

        contrat = ContratLocation(
            societe_id=soc_id,
            bailleur_tiers_id=bailleur_id,
            bailleur_nom="BAILLEUR IMMO TEST",
            designation_local="Bureaux Lac 2",
            date_debut="2026-01-01"
        )
        session.add(contrat)
        session.commit()

    can_del_b, reason_b, counts_b = db.check_tiers_deletable(bailleur_id)
    assert can_del_b is False
    assert counts_b["contrats_location"] == 1
    assert "contrat(s) de location" in reason_b

    # 3. Tiers libre (ni facture ni contrat) -> suppression autorisée
    session2 = db.get_session()
    assert session2 is not None
    with session2:
        t_libre = Tiers(
            societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR,
            nom="FOURNISSEUR ISOLÉ SANS FACTURE", identifiant_fiscal="8888888Z"
        )
        session2.add(t_libre)
        session2.commit()
        libre_id = getattr(t_libre, "id")

    can_del_free, reason_free, counts_free = db.check_tiers_deletable(libre_id)
    assert can_del_free is True
    assert reason_free == ""
    assert all(v == 0 for v in counts_free.values())

    # Exécution de la suppression
    assert db.delete_tiers(libre_id) is True

    # Vérification que le tiers n'existe plus en base
    session3 = db.get_session()
    assert session3 is not None
    with session3:
        assert session3.query(Tiers).filter_by(id=libre_id).first() is None

    # 4. Tiers CLIENT avec facture de vente -> suppression bloquée
    from models import FactureVente
    decl_id = tiers_test_db["decl_id"]
    session_cl = db.get_session()
    assert session_cl is not None
    with session_cl:
        t_client = Tiers(
            societe_id=soc_id, type_tiers=TypeTiers.CLIENT,
            nom="CLIENT TEST FACTURE VENTE", identifiant_fiscal="3333333C"
        )
        session_cl.add(t_client)
        session_cl.flush()
        client_id = getattr(t_client, "id")

        fv = FactureVente(
            declaration_id=decl_id,
            societe_id=soc_id,
            client_tiers_id=client_id,
            client="CLIENT TEST FACTURE VENTE",
            facture_numero="V-2026-001",
            total_ht=1000.0,
            total_tva=190.0,
            total_ttc=1190.0
        )
        session_cl.add(fv)
        session_cl.commit()

    can_del_cl, reason_cl, counts_cl = db.check_tiers_deletable(client_id)
    assert can_del_cl is False
    assert counts_cl["factures_vente"] >= 1
    assert "facture(s) client" in reason_cl
    try:
        db.delete_tiers(client_id)
        assert False, "Aurait dû lever ValueError"
    except ValueError as e:
        assert "Impossible de supprimer" in str(e)


def test_tiers_deletion_dialogs(qapp, monkeypatch, tiers_test_db):
    """Vérifie le bouton de suppression dans TiersSearchDialogQt et TiersCreateDialogQt."""
    from models import Tiers, TypeTiers
    from PySide6.QtWidgets import QMessageBox
    import tiers_dialogs_qt
    db = tiers_test_db["db"]
    soc_id = tiers_test_db["soc_id"]
    tier_id = tiers_test_db["tier_id"]

    # Création d'un tiers sans facture ni contrat
    session = db.get_session()
    assert session is not None
    with session:
        t_temp = Tiers(societe_id=soc_id, type_tiers=TypeTiers.FOURNISSEUR, nom="TIERS A EFFACER")
        session.add(t_temp)
        session.commit()
        temp_id = getattr(t_temp, "id")

    # 1. Dans TiersCreateDialogQt pour le tiers lié (suppression refusée)
    warnings = []
    monkeypatch.setattr(tiers_dialogs_qt, "styled_warning", lambda parent, title, msg: warnings.append(msg))
    monkeypatch.setattr(tiers_dialogs_qt, "styled_info", lambda parent, title, msg: None)

    dlg_linked = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, tiers_id=tier_id, societe_id=soc_id
    )
    assert hasattr(dlg_linked, "_btn_delete")
    assert not dlg_linked._btn_delete.isHidden()
    dlg_linked._delete_current_tiers()
    assert len(warnings) > 0
    assert "ne peut pas être supprimé" in warnings[-1]
    dlg_linked.close()
    dlg_linked.deleteLater()

    # 2. Dans TiersCreateDialogQt pour le tiers libre (suppression acceptée)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    dlg_free = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, tiers_id=temp_id, societe_id=soc_id
    )
    assert not dlg_free._btn_delete.isHidden()
    dlg_free._delete_current_tiers()
    assert getattr(dlg_free, "deleted_tiers_id") == temp_id
    dlg_free.close()
    dlg_free.deleteLater()

    # Vérifier disparition en base
    with db.get_session() as s:
        assert s.query(Tiers).filter_by(id=temp_id).first() is None

    # 3. Dans TiersSearchDialogQt : présence du bouton et interaction
    dlg_search = tiers_dialogs_qt.TiersSearchDialogQt(None, db, type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc_id)
    assert hasattr(dlg_search, "_btn_delete")
    assert dlg_search._btn_delete.text() == "🗑️ Supprimer"
    dlg_search.close()
    dlg_search.deleteLater()

    # 4. Dans TiersCreateDialogQt pour un client avec facture vente (suppression refusée)
    from models import FactureVente
    decl_id = tiers_test_db["decl_id"]
    with db.get_session() as s:
        t_cli = Tiers(societe_id=soc_id, type_tiers=TypeTiers.CLIENT, nom="CLIENT DIALOG TEST")
        s.add(t_cli)
        s.flush()
        cli_id = getattr(t_cli, "id")
        fv = FactureVente(
            declaration_id=decl_id, societe_id=soc_id,
            client_tiers_id=cli_id, client="CLIENT DIALOG TEST", facture_numero="V-2026-999"
        )
        s.add(fv)
        s.commit()

    dlg_cli = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.CLIENT, tiers_id=cli_id, societe_id=soc_id
    )
    assert not dlg_cli._btn_delete.isHidden()
    dlg_cli._delete_current_tiers()
    assert len(warnings) > 0
    assert "facture(s) client" in warnings[-1]
    dlg_cli.close()
    dlg_cli.deleteLater()

    qapp.processEvents()


