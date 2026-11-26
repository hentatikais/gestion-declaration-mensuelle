# -*- coding: utf-8 -*-
"""
Tests unitaires pour les fonctionnalités des remarques 12, 13, 14 et 15 :
- Remarque 12 : Retenues à la source / TEJ avec date de naissance pour CIN
- Remarque 13 : Validation de la clé de contrôle du matricule fiscal (Modulo 23)
- Remarque 14 : Structure fiche Tiers (PP vs PM, CIN + date de naissance, MF + TVA + Catégorie)
- Remarque 15 : Synchronisation fiche bailleur / contrat de location
"""

import os
import tempfile
import pytest
from datetime import datetime, date

from PySide6.QtWidgets import QApplication

from database_pg import DatabaseManager
from models import Societe, DeclarationMensuelle, ContratLocation, Tiers, TypeTiers, StatutDeclaration
from utils_fiscal import (
    calculer_cle_matricule_fiscal, valider_matricule_fiscal,
    parser_matricule_fiscal_complet, formater_matricule_fiscal
)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def fiscal_test_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = DatabaseManager(db_path=path, db_type="sqlite")

    session = db.get_session()
    assert session is not None
    with session:
        soc = Societe(
            raison_sociale="STE TEST FISCAL SARL",
            identifiant_fiscal="1234567A",
            adresse="Tunis",
            ville="Tunis"
        )
        session.add(soc)
        session.flush()

        decl = DeclarationMensuelle(
            societe_id=soc.id,
            mois=5,
            annee=2026,
            statut=StatutDeclaration.BROUILLON
        )
        session.add(decl)
        session.flush()
        session.commit()

        yield {
            "db": db,
            "path": path,
            "soc_id": soc.id,
            "decl_id": decl.id,
        }

    try:
        os.remove(path)
    except OSError:
        pass


def test_remarque_13_validation_cle_mf():
    """Vérifie l'algorithme Modulo 23 officiel de calcul et de validation de la clé de contrôle."""
    # Test avec le cas réel TEJ 1883273 -> somme = 130, 130 % 23 = 15 -> 'R'
    cle_calc_reel = calculer_cle_matricule_fiscal("1883273")
    assert cle_calc_reel == "R"
    valide_reel, cle_att_reel, _ = valider_matricule_fiscal("1883273R")
    assert valide_reel is True
    assert cle_att_reel == "R"

    # Test avec 1234567 -> somme = 84, 84 % 23 = 15 -> 'R'
    cle_calc = calculer_cle_matricule_fiscal("1234567")
    assert cle_calc == "R"

    # Validation
    valide, cle_att, msg = valider_matricule_fiscal("1234567R")
    assert valide is True
    assert cle_att == "R"

    # Clé erronée
    valide_err, cle_att_err, msg_err = valider_matricule_fiscal("1234567A")
    assert valide_err is False
    assert cle_att_err == "R"

    # Format complet
    valide_c, _, _ = valider_matricule_fiscal("1234567R/A/M/000")
    assert valide_c is True


def test_remarque_14_parsing_et_formatage_mf():
    """Vérifie le parsing et le formatage complet du matricule fiscal."""
    parsed = parser_matricule_fiscal_complet("1234567R/B/P/001")
    assert parsed["num"] == "1234567"
    assert parsed["cle"] == "R"
    assert parsed["tva"] == "B"
    assert parsed["cat"] == "P"
    assert parsed["etab"] == "001"
    assert parsed["valide"] is True

    # Reconstitution
    formatted = formater_matricule_fiscal("1234567", "R", "B", "P", "001")
    assert formatted == "1234567R/B/P/001"


def test_remarque_14_fiche_tiers_pp_vs_pm(qapp, fiscal_test_db, monkeypatch):
    """Vérifie la création d'un tiers PP avec CIN + date de naissance et d'un tiers PM avec MF."""
    from unittest.mock import MagicMock
    import tiers_dialogs_qt
    monkeypatch.setattr(tiers_dialogs_qt, "styled_info", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_warning", MagicMock())
    monkeypatch.setattr(tiers_dialogs_qt, "styled_critical", MagicMock())

    db = fiscal_test_db["db"]
    soc_id = fiscal_test_db["soc_id"]

    # 1. Création Personne Physique (PP) avec CIN et Date de naissance
    dlg_pp = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc_id
    )
    dlg_pp._rb_pp.setChecked(True)
    dlg_pp._fields["nom"].setText("DR AHMED BEN SALEM")
    dlg_pp._fields["cin"].setText("09876543")
    dlg_pp._chk_has_dn.setChecked(True)
    from PySide6.QtCore import QDate
    dlg_pp._date_naissance_edit.setDate(QDate(1982, 6, 15))
    dlg_pp._save()

    assert dlg_pp.created_tiers is not None
    assert dlg_pp.created_tiers.type_personne == "PP"
    assert dlg_pp.created_tiers.cin == "09876543"
    assert dlg_pp.created_tiers.date_naissance == date(1982, 6, 15)

    # 2. Création Personne Morale (PM) avec Matricule Fiscal
    dlg_pm = tiers_dialogs_qt.TiersCreateDialogQt(
        None, db, type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc_id
    )
    dlg_pm._rb_pm.setChecked(True)
    dlg_pm._fields["nom"].setText("STE INDUSTRIE PLUS SARL")
    dlg_pm._mf_num.setText("1883273")
    dlg_pm._auto_calc_mf_cle()
    assert dlg_pm._mf_cle.text() == "R"
    dlg_pm._save()

    assert dlg_pm.created_tiers is not None
    assert dlg_pm.created_tiers.type_personne == "PM"
    assert "1883273R" in dlg_pm.created_tiers.identifiant_fiscal


def test_remarque_15_mise_a_jour_bailleur_tiers(qapp, fiscal_test_db, monkeypatch):
    """Vérifie que la sauvegarde d'un contrat de location synchronise ou crée automatiquement la fiche Tiers du bailleur."""
    from unittest.mock import MagicMock
    import contrats_location_dialog_qt
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_info", MagicMock())
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_warning", MagicMock())
    monkeypatch.setattr(contrats_location_dialog_qt, "styled_critical", MagicMock())

    db = fiscal_test_db["db"]
    soc_id = fiscal_test_db["soc_id"]

    dlg = contrats_location_dialog_qt.ContratEditDialogQt(None, db, societe_id=soc_id)
    dlg._txt_designation.setText("Bureau 102 Immeuble Étoile")
    dlg._txt_nom_bailleur.setText("MONSIEUR BAILLEUR TEST")
    dlg._txt_cin_bailleur.setText("11223344")
    dlg._txt_tel_bailleur.setText("98123456")
    dlg._spin_loyer_init.setValue(1200.0)
    dlg._spin_loyer_actuel.setValue(1200.0)
    dlg._save_contrat()

    session = db.get_session()
    assert session is not None
    with session:
        contrat = session.query(ContratLocation).filter_by(designation_local="Bureau 102 Immeuble Étoile").first()
        assert contrat is not None
        assert contrat.bailleur_tiers_id is not None

        # Vérifier que le Tiers correspondant a été créé et lié
        tier = session.query(Tiers).filter_by(id=contrat.bailleur_tiers_id).first()
        assert tier is not None
        assert tier.nom == "MONSIEUR BAILLEUR TEST"
        assert tier.cin == "11223344"
        assert tier.telephone == "98123456"
        assert tier.type_personne == "PP"
