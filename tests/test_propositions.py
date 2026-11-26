# -*- coding: utf-8 -*-
"""
Tests unitaires pour les propositions :
1. Après enregistrement d'une facture d'achat et clic sur 'Nouvelle facture',
   l'onglet actif doit être l'onglet 'Général' (index 0).
2. Après import d'un fichier TEJ, les fournisseurs existants sont reconnus
   (par MF, CIN ou nom) et aucun doublon n'est créé.
"""
import os
import sys
import pytest
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt

from models import DeclarationMensuelle, FactureAchat, Tiers, TypeTiers, Base
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    return app

@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    from models import Societe, StatutDeclaration
    soc = Societe(raison_sociale="SARL TEST", identifiant_fiscal="1234567A", identifiant_tva="M", code_categorie="M")
    session.add(soc)
    session.commit()

    decl = DeclarationMensuelle(societe_id=soc.id, mois=10, annee=2026, statut=StatutDeclaration.BROUILLON)
    session.add(decl)
    session.commit()

    yield session, decl, soc
    session.close()


def test_proposition_1_achat_dialog_tab_general_apres_nouvelle_facture(qapp, db_session, monkeypatch):
    """
    Proposition 1 :
    Après enregistrement d'une facture d'achat et choix 'Nouvelle facture',
    l'onglet affiché doit être 'Général' (index 0).
    """
    session, decl, soc = db_session
    from achat_facture_dialog_qt import AchatFactureDialogQt

    class DummyDB:
        def get_session(self):
            return session
        def get_readonly_session(self):
            return session

    # Créer le fournisseur dans la base pour éviter le prompt de création
    fourn = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="Fournisseur Test")
    session.add(fourn)
    session.flush()
    fourn_id = fourn.id
    session.commit()

    dlg = AchatFactureDialogQt(None, DummyDB(), decl.id)

    # Remplir les données minimales valides
    dlg._fournisseur_tiers_id = fourn_id
    dlg._fourn_display.setText("Fournisseur Test")
    dlg._facture_no.setText("FA-2026-001")
    from PySide6.QtCore import QDate
    dlg._date_edit.setDate(QDate(2026, 10, 15))
    dlg._base_19_spin.setValue(1000.0)
    dlg._recalc()

    # L'utilisateur change d'onglet, par exemple vers l'onglet Taux (index 1)
    dlg._tabs.setCurrentIndex(1)
    assert dlg._tabs.currentIndex() == 1

    # Simuler le clic sur "➕ Nouvelle facture" dans la QMessageBox
    def mock_exec(box_self):
        # Chercher le bouton "Nouvelle facture"
        for btn in box_self.buttons():
            if "Nouvelle" in btn.text():
                box_self._clicked = btn
                return
        box_self._clicked = box_self.buttons()[0]

    monkeypatch.setattr(QMessageBox, "exec", mock_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: getattr(self, '_clicked', None))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)

    dlg._on_save()

    # Vérification : l'onglet doit être revenu sur "Général" (index 0)
    assert dlg._tabs.currentIndex() == 0
    # Les champs doivent être réinitialisés
    assert dlg._facture_no.text() == ""
    assert dlg._fourn_display.text() == ""
    assert dlg.facture is None


def test_proposition_2_import_tej_anti_doublon_fournisseurs(db_session):
    """
    Proposition 2 :
    L'importation de certificats TEJ ne doit pas créer de fournisseurs en doublon
    et doit reconnaître les tiers existants par MF (même formaté différemment),
    par CIN, ou par Nom.
    """
    session, decl, soc = db_session
    from import_tej_qt import apply_tej_import_to_db

    # 1. Créer au préalable un fournisseur existant avec un MF formaté avec des barres
    t_existant = Tiers(
        societe_id=soc.id,
        type_tiers=TypeTiers.FOURNISSEUR,
        nom="STE TUNISIE TELECOM",
        identifiant_fiscal="0012345/A/M/000"
    )
    # Et un autre sans MF, juste le nom
    t_sans_mf = Tiers(
        societe_id=soc.id,
        type_tiers=TypeTiers.FOURNISSEUR,
        nom="SOCIETE NATIONALE DE DISTRIBUTION"
    )
    session.add_all([t_existant, t_sans_mf])
    session.commit()

    # 2. Préparer une liste de certificats TEJ :
    #    - Cert 1 : concerne "STE TUNISIE TELECOM" mais avec MF sans barres ("0012345A")
    #    - Cert 2 : concerne le même "STE TUNISIE TELECOM" avec MF avec espaces ("0012345 A M 000")
    #    - Cert 3 : concerne "SOCIETE NATIONALE DE DISTRIBUTION" avec son nouveau MF fourni par TEJ
    #    - Cert 4 : concerne un nouveau fournisseur "STE NOUVELLE ALFA", cert 4a
    #    - Cert 5 : concerne le même nouveau fournisseur "STE NOUVELLE ALFA", cert 4b
    certs = [
        {
            'code_attribue': 29,
            'benef_nom': 'ste tunisie telecom',
            'benef_id': '0012345A',
            'type_id': 'matricule fiscal',
            'base_ttc': 1500.0,
            'montant_rs': 15.0,
            'taux_calcule': 0.01,
            'ref_cert': 'TEJ-001',
            'num_cert': 'C01',
            'statut_tej': 'Actif',
            'mois': 10
        },
        {
            'code_attribue': 29,
            'benef_nom': 'STE TUNISIE TELECOM',
            'benef_id': '0012345 A M 000',
            'type_id': 'matricule',
            'base_ttc': 2000.0,
            'montant_rs': 20.0,
            'taux_calcule': 0.01,
            'ref_cert': 'TEJ-002',
            'num_cert': 'C02',
            'statut_tej': 'Actif',
            'mois': 10
        },
        {
            'code_attribue': 32,
            'benef_nom': 'Societe Nationale De Distribution',
            'benef_id': '9998887B',
            'type_id': 'matricule',
            'base_ttc': 3000.0,
            'montant_rs': 45.0,
            'taux_calcule': 0.015,
            'ref_cert': 'TEJ-003',
            'num_cert': 'C03',
            'statut_tej': 'Actif',
            'mois': 10
        },
        {
            'code_attribue': 32,
            'benef_nom': 'STE NOUVELLE ALFA',
            'benef_id': '5554443C',
            'type_id': 'matricule',
            'base_ttc': 1000.0,
            'montant_rs': 15.0,
            'taux_calcule': 0.015,
            'ref_cert': 'TEJ-004',
            'num_cert': 'C04',
            'statut_tej': 'Actif',
            'mois': 10
        },
        {
            'code_attribue': 32,
            'benef_nom': 'STE NOUVELLE ALFA',
            'benef_id': '5554443C',
            'type_id': 'matricule',
            'base_ttc': 1200.0,
            'montant_rs': 18.0,
            'taux_calcule': 0.015,
            'ref_cert': 'TEJ-005',
            'num_cert': 'C05',
            'statut_tej': 'Actif',
            'mois': 10
        },
    ]

    summary = apply_tej_import_to_db(session, decl.id, soc.id, certs, replace_existing=True)

    # 3. Vérifications :
    all_tiers = session.query(Tiers).filter_by(societe_id=soc.id).all()

    # Il doit y avoir au TOTAL exactement 3 tiers (les 2 existants + 1 seul nouveau "STE NOUVELLE ALFA") :
    # Pas de doublon pour Tunisie Telecom ni pour Alfa !
    noms_tiers = [t.nom for t in all_tiers]
    assert len(all_tiers) == 3, f"Attendu 3 tiers uniques, obtenu {len(all_tiers)}: {noms_tiers}"

    # Tunisie Telecom doit être unique
    tt_count = sum(1 for t in all_tiers if "TUNISIE TELECOM" in t.nom.upper())
    assert tt_count == 1, f"Tunisie Telecom présent {tt_count} fois au lieu de 1 !"

    # STE NOUVELLE ALFA doit être unique (même avec 2 certificats)
    alfa_count = sum(1 for t in all_tiers if "ALFA" in t.nom.upper())
    assert alfa_count == 1, f"Alfa présent {alfa_count} fois au lieu de 1 !"

    # Le tiers sans MF au départ doit avoir été enrichi avec son MF
    snd = session.query(Tiers).filter_by(id=t_sans_mf.id).first()
    assert snd.identifiant_fiscal == "9998887B"
