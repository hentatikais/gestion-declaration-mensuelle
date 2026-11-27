# -*- coding: utf-8 -*-
"""
Tests automatisés validant la résolution des 5 remarques :
1- Double click sur une facture l'ouvre
2- Persistance de la disponibilité d'un fournisseur pour un dossier
3- Option de génération du fichier export TEJ selon cahier des charges
4- Limitation / filtrage par dossier dans le menu tiers
5- Configuration de la disponibilité par dossier dans la fiche tiers
"""

import xml.etree.ElementTree as ET
from typing import Any
import pytest


def _xml_text(parent: ET.Element, tag: str) -> str:
    el = parent.find(tag)
    assert el is not None, f"Balise <{tag}> introuvable"
    return el.text or ""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from export_tej import TejXmlExporter, parse_matricule_fiscal, sanitize_tej_text, to_millimes
from models import Base, DeclarationMensuelle, FactureAchat, FactureVente, RetenueDetail, RetenueSource, Societe, Tiers, TypeTiers


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance()
    if not instance:
        instance = QApplication([])
    return instance


@pytest.fixture
def db():
    """Base de données SQLite en mémoire avec wrapper compatible db_manager."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    class _TestDB:
        def get_session(self):
            return Session()

    return _TestDB()


def test_point1_double_click_wiring(app, db):
    """Vérifie que les handlers de double-clic achat et vente existent et appellent _edit_achat / _edit_vente exactement une fois avec facture_id."""
    from tabs_qt.factures_tab_qt import FacturesTabQt
    from PySide6.QtWidgets import QTableWidgetItem
    from PySide6.QtCore import Qt

    tab = FacturesTabQt(db, lambda: None, lambda: None)
    assert hasattr(tab, "_on_achat_double_clicked")
    assert hasattr(tab, "_on_vente_double_clicked")

    tab._achat_table.setRowCount(2)
    tab._achat_table.setColumnCount(5)
    tab._vente_table.setRowCount(2)
    tab._vente_table.setColumnCount(5)

    it_achat = QTableWidgetItem("1")
    it_achat.setData(Qt.ItemDataRole.UserRole, 101)
    tab._achat_table.setItem(1, 0, it_achat)

    it_vente = QTableWidgetItem("1")
    it_vente.setData(Qt.ItemDataRole.UserRole, 202)
    tab._vente_table.setItem(0, 0, it_vente)

    achat_calls = []
    vente_calls = []
    tab._edit_achat = lambda *args, **kwargs: achat_calls.append((args, kwargs))
    tab._edit_vente = lambda *args, **kwargs: vente_calls.append((args, kwargs))

    # Émission de cellDoubleClicked
    tab._achat_table.cellDoubleClicked.emit(1, 0)
    assert len(achat_calls) == 1
    assert achat_calls[0][1].get("facture_id") == 101
    assert tab._achat_table.currentRow() == 1

    tab._vente_table.cellDoubleClicked.emit(0, 0)
    assert len(vente_calls) == 1
    assert vente_calls[0][1].get("facture_id") == 202
    assert tab._vente_table.currentRow() == 0


def test_point2_and_5_tiers_dossier_availability(app, db):
    """Vérifie que la configuration de disponibilité par dossier persiste et ne redevient pas non-disponible."""
    from tiers_dialogs_qt import TiersCreateDialogQt

    with db.get_session() as session:
        soc1 = Societe(raison_sociale="Alpha SARL", identifiant_fiscal="1111111A")
        soc2 = Societe(raison_sociale="Beta SARL", identifiant_fiscal="2222222B")
        session.add_all([soc1, soc2])
        session.commit()
        s1_id = soc1.id
        s2_id = soc2.id

    # 1. Créer un fournisseur disponible uniquement pour Alpha SARL
    dlg = TiersCreateDialogQt(None, db, type_tiers=TypeTiers.FOURNISSEUR, societe_id=s1_id)
    dlg._fields["nom"].setText("Fournisseur Alpha Exclusive")

    # Sélectionner le mode 'par dossier' et cocher soc1
    dlg._rb_dispo_dossiers.setChecked(True)
    dlg._deselect_all_dossiers()
    for i in range(dlg._dossiers_list_widget.count()):
        it = dlg._dossiers_list_widget.item(i)
        if it is not None and it.data(Qt.ItemDataRole.UserRole) == s1_id:
            it.setCheckState(Qt.CheckState.Checked)

    dlg._save()
    assert dlg.created_tiers is not None
    created_id = dlg.created_tiers.id

    # 2. Recharger le fournisseur dans une session fraîche et vérifier la persistance
    with db.get_session() as session:
        t = session.query(Tiers).filter_by(id=created_id).first()
        assert t is not None
        assert t.societe_id == s1_id
        assoc_ids = [s.id for s in t.societes_associees]
        assert s1_id in assoc_ids
        assert s2_id not in assoc_ids

    # 3. Réouvrir la boîte de dialogue en mode modification
    dlg_edit = TiersCreateDialogQt(None, db, tiers_id=created_id, societe_id=None)
    assert dlg_edit._rb_dispo_dossiers.isChecked() is True
    assert dlg_edit._rb_dispo_global.isChecked() is False

    # Vérifier que le dossier soc1 est bien resté coché
    checked_in_ui = []
    for i in range(dlg_edit._dossiers_list_widget.count()):
        it = dlg_edit._dossiers_list_widget.item(i)
        if it is not None and it.checkState() == Qt.CheckState.Checked:
            checked_in_ui.append(it.data(Qt.ItemDataRole.UserRole))
    assert s1_id in checked_in_ui
    assert s2_id not in checked_in_ui

    # 4. Ajouter également soc2
    for i in range(dlg_edit._dossiers_list_widget.count()):
        it = dlg_edit._dossiers_list_widget.item(i)
        if it is not None and it.data(Qt.ItemDataRole.UserRole) == s2_id:
            it.setCheckState(Qt.CheckState.Checked)
    dlg_edit._save()

    # Vérifier que maintenant les deux dossiers sont associés
    with db.get_session() as session:
        t2 = session.query(Tiers).filter_by(id=created_id).first()
        assoc2 = [s.id for s in t2.societes_associees]
        assert s1_id in assoc2
        assert s2_id in assoc2


def test_point4_menu_tiers_dossier_filtering(app, db):
    """Vérifie que la boîte de recherche tiers supporte le filtrage par dossier et inclut les globaux."""
    from tiers_dialogs_qt import TiersSearchDialogQt

    with db.get_session() as session:
        soc1 = Societe(raison_sociale="Dossier 1", identifiant_fiscal="3333333C")
        soc2 = Societe(raison_sociale="Dossier 2", identifiant_fiscal="4444444D")
        session.add_all([soc1, soc2])
        session.commit()

        # Tiers 1 : lié à Dossier 1
        t1 = Tiers(nom="Fournisseur D1", type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc1.id)
        # Tiers 2 : lié à Dossier 2
        t2 = Tiers(nom="Fournisseur D2", type_tiers=TypeTiers.FOURNISSEUR, societe_id=soc2.id)
        # Tiers 3 : Global (societe_id = None)
        t3 = Tiers(nom="Fournisseur Global", type_tiers=TypeTiers.FOURNISSEUR, societe_id=None)

        session.add_all([t1, t2, t3])
        session.commit()
        s1_raw: Any = soc1.id
        s1_id: int = int(s1_raw)

    # Ouvrir le dialogue pour Dossier 1
    dlg = TiersSearchDialogQt(None, db, societe_id=s1_id, mode="manage")
    assert hasattr(dlg, "_dossier_combo")

    # Par défaut pour Dossier 1 avec 'inclure globaux' coché : t1 et t3 doivent apparaître, pas t2
    noms_affiches = []
    for r in range(dlg._table.rowCount()):
        it_tbl = dlg._table.item(r, 1)
        if it_tbl is not None:
            noms_affiches.append(it_tbl.text())

    assert "Fournisseur D1" in noms_affiches
    assert "Fournisseur Global" in noms_affiches
    assert "Fournisseur D2" not in noms_affiches

    # Si on décoche 'inclure globaux' : uniquement t1
    dlg._chk_inclure_globaux.setChecked(False)
    noms_sans_globaux = []
    for r in range(dlg._table.rowCount()):
        it_tbl2 = dlg._table.item(r, 1)
        if it_tbl2 is not None:
            noms_sans_globaux.append(it_tbl2.text())
    assert "Fournisseur D1" in noms_sans_globaux
    assert "Fournisseur Global" not in noms_sans_globaux
    assert "Fournisseur D2" not in noms_sans_globaux


def test_point3_export_tej_xml(db):
    """Vérifie la génération du fichier XML officiel TEJ selon le cahier des charges."""
    with db.get_session() as session:
        soc = Societe(raison_sociale="Ma Société SA", identifiant_fiscal="1234567A", type_activite="morale")
        session.add(soc)
        session.commit()

        decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=9)
        session.add(decl)
        session.commit()

        # Retenue source code 29 (Achats 1%)
        rs = RetenueSource(declaration_id=decl.id, code=29, intitule="Achats >= 1000 DT (1%)", assiette=5000.0, taux=0.01, montant=50.0)
        session.add(rs)
        session.commit()

        det = RetenueDetail(
            declaration_id=decl.id,
            retenue_id=rs.id,
            nom_beneficiaire="Fournisseur Tunisien SARL",
            identifiant_fiscal_beneficiaire="7654321B",
            code_retenue=29,
            base_retenue=5000.0,
            taux_retenue=0.01,
            montant_retenue=50.0,
            num_cert="CERT-2026-09-001",
            date_paiement="15/09/2026"
        )
        session.add(det)
        session.commit()
        decl_raw: Any = decl.id
        decl_id: int = int(decl_raw)

    exporter = TejXmlExporter(db)
    xml_content, warnings = exporter.generate_xml(decl_id, acte_depot=0)

    # 1. Vérification que le XML est bien formé
    root = ET.fromstring(xml_content)
    assert root.tag == "DeclarationsRS"
    assert root.attrib.get("VersionSchema") == "1.0"

    # 2. Vérification Déclarant
    declarant = root.find("Declarant")
    assert declarant is not None
    el_t = declarant.find("TypeIdentifiant")
    assert el_t is not None and el_t.text == "1"
    el_id = declarant.find("Identifiant")
    assert el_id is not None and el_id.text == "1234567A"
    el_c = declarant.find("CategorieContribuable")
    assert el_c is not None and el_c.text == "PM"

    # 3. Vérification ReferenceDeclaration
    ref_decl = root.find("ReferenceDeclaration")
    assert ref_decl is not None
    el_act = ref_decl.find("ActeDepot")
    assert el_act is not None and el_act.text == "0"
    el_an = ref_decl.find("AnneeDepot")
    assert el_an is not None and el_an.text == "2026"
    el_m = ref_decl.find("MoisDepot")
    assert el_m is not None and el_m.text == "09"

    # 4. Vérification Certificat
    ajouter = root.find("AjouterCertificats")
    assert ajouter is not None
    cert = ajouter.find("Certificat")
    assert cert is not None

    ben = cert.find("Beneficiaire")
    assert ben is not None
    el_ben_nom = ben.find("NometprenonOuRaisonsociale")
    assert el_ben_nom is not None and el_ben_nom.text == "Fournisseur Tunisien SARL"
    mf = ben.find("IdTaxpayer/MatriculeFiscal")
    assert mf is not None
    el_mf_id = mf.find("Identifiant")
    assert el_mf_id is not None and el_mf_id.text == "7654321B"

    # 5. Opération & conversion en millimes
    op = cert.find("ListeOperations/Operation")
    assert op is not None
    assert op.attrib.get("IdTypeOperation") == "RS7_000002"  # Mappage officiel DGI code 29 -> RS7_000002
    el_op_rs = op.find("MontantRS")
    assert el_op_rs is not None and el_op_rs.text == "50000"  # 50.000 DT = 50000 millimes
    el_op_taux = op.find("TauxRS")
    assert el_op_taux is not None and el_op_taux.text == "1"

    # 6. Totaux
    tot = cert.find("TotalPayement")
    assert tot is not None
    el_tot_rs = tot.find("TotalMontantRS")
    assert el_tot_rs is not None and el_tot_rs.text == "50000"


def test_tej_load_invoices_threshold_and_rates(db):
    """Vérifie le chargement des factures d'achat du mois pour l'export TEJ avec seuil 1000 DT et taux par défaut."""
    import datetime

    with db.get_session() as session:
        soc = Societe(raison_sociale="STE COMMERCE", identifiant_fiscal="1111111A/A/M/000")
        session.add(soc)
        session.flush()

        # Fournisseur 1 avec taux RS spécifique 1% (IS 15%)
        fourn1 = Tiers(
            nom="FOURNISSEUR MAJEUR SARL",
            identifiant_fiscal="2222222B/B/M/000",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True,
            rs_defaut_taux=0.01,
            rs_defaut_code=29,
        )
        # Fournisseur 2 assujetti sans taux spécifique personnalisé (doit utiliser 1.5% - Case 32 par défaut)
        fourn2 = Tiers(
            nom="FOURNISSEUR MINEUR SUARL",
            identifiant_fiscal="3333333C/C/M/000",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True,
        )
        # Fournisseur 3 NON assujetti à la retenue à la source (Point 1 de remarques.txt)
        fourn3 = Tiers(
            nom="FOURNISSEUR NON ASSUJETTI",
            identifiant_fiscal="4444444D/D/M/000",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=False,
        )
        session.add_all([fourn1, fourn2, fourn3])
        session.flush()

        decl = DeclarationMensuelle(
            societe_id=soc.id,
            mois=10,
            annee=2026,
        )
        session.add(decl)
        session.flush()

        # Facture 1 : 1 500 DT TTC (>= 1000 DT) fournisseur assujetti
        fa1 = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=fourn1.id,
            fournisseur=fourn1.nom,
            facture_numero="FAC-2026-001",
            date_facture=datetime.date(2026, 10, 5),
            total_ttc=1500.0,
        )
        # Facture 2 : 450 DT TTC (< 1000 DT) fournisseur assujetti
        fa2 = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=fourn2.id,
            fournisseur=fourn2.nom,
            facture_numero="FAC-2026-002",
            date_facture=datetime.date(2026, 10, 12),
            total_ttc=450.0,
        )
        # Facture 3 : 2 000 DT TTC (>= 1000 DT) mais fournisseur NON assujetti
        fa3 = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=fourn3.id,
            fournisseur=fourn3.nom,
            facture_numero="FAC-2026-003",
            date_facture=datetime.date(2026, 10, 15),
            total_ttc=2000.0,
        )
        session.add_all([fa1, fa2, fa3])
        session.commit()
        decl_raw: Any = decl.id
        decl_id: int = int(decl_raw)

    exporter = TejXmlExporter(db)

    # Test Point 2 : Sans l'extension (< 1000), seules les factures assujetties sont affichées (ici FAC-2026-001 uniquement)
    items_default = exporter.load_invoices_for_tej(decl_id, seuil_ttc=1000.0, include_under_threshold=False)
    assert len(items_default) == 1
    assert items_default[0]["facture_numero"] == "FAC-2026-001"

    # Avec l'extension : toutes les factures sont chargées
    items = exporter.load_invoices_for_tej(decl_id, seuil_ttc=1000.0, include_under_threshold=True)

    assert len(items) == 3
    item1 = next(it for it in items if it["facture_numero"] == "FAC-2026-001")
    item2 = next(it for it in items if it["facture_numero"] == "FAC-2026-002")
    item3 = next(it for it in items if it["facture_numero"] == "FAC-2026-003")

    # Vérification Facture 1 (>= 1000 DT, assujetti) : sélectionnée par défaut, taux 1%
    assert item1["is_ge_1000"] is True
    assert item1["selected"] is True
    assert item1["taux_rs"] == 0.01
    assert item1["base_rs"] == 1500.0
    assert item1["montant_rs"] == 15.0  # 1500 * 0.01

    # Vérification Facture 2 (< 1000 DT, assujetti) : non cochée par défaut, taux légal fallback 1.5%
    assert item2["is_ge_1000"] is False
    assert item2["selected"] is False
    assert item2["taux_rs"] == 0.015
    assert item2["base_rs"] == 450.0
    assert item2["montant_rs"] == 6.75  # 450 * 0.015

    # Vérification Facture 3 (>= 1000 DT mais NON assujetti - Point 1) : taux 0%, montant 0, non cochée
    assert item3["is_supplier_rs"] is False
    assert item3["taux_rs"] == 0.0
    assert item3["montant_rs"] == 0.0
    assert item3["is_assujettie_rs"] is False

    # Test de synchronisation vers la table des retenues
    item2["selected"] = True  # L'utilisateur coche la facture < 1000 DT
    count = exporter.sync_invoices_to_retenue_details(decl_id, items)
    assert count == 2

    # Vérifier que les retenues sont bien enregistrées en base
    with db.get_session() as session:
        rs_count = session.query(RetenueDetail).filter_by(declaration_id=decl_id).count()
        assert rs_count == 2

    # Test génération XML avec custom_items sélectionnés
    xml_content, warnings = exporter.generate_xml(decl_id, custom_items=items)
    root = ET.fromstring(xml_content)
    certificats = root.findall("AjouterCertificats/Certificat")
    assert len(certificats) == 2


def test_tiers_dialog_dossier_toggle(app, db):
    """Vérifie le fonctionnement du double-clic et du basculement d'état dans la disponibilité par dossier."""
    from PySide6.QtWidgets import QListWidgetItem
    from tiers_dialogs_qt import TiersCreateDialogQt

    with db.get_session() as session:
        s1 = Societe(raison_sociale="DOSSIER TEST ALPHA", identifiant_fiscal="1000001A")
        session.add(s1)
        session.commit()

    dlg = TiersCreateDialogQt(None, db, TypeTiers.FOURNISSEUR)
    assert dlg._dossiers_list_widget.count() >= 1

    item = dlg._dossiers_list_widget.item(0)
    assert item is not None
    assert item.checkState() == Qt.CheckState.Unchecked

    # Double clic -> Doit cocher l'élément et passer le radio sur 'Limiter aux dossiers'
    dlg._toggle_dossier_item(item)
    assert item.checkState() == Qt.CheckState.Checked
    assert dlg._rb_dispo_dossiers.isChecked() is True

    # Deuxième double-clic -> Doit décocher l'élément
    dlg._toggle_dossier_item(item)
    assert item.checkState() == Qt.CheckState.Unchecked

    # Tout cocher
    dlg._select_all_dossiers()
    assert item.checkState() == Qt.CheckState.Checked

    # Tout décocher
    dlg._deselect_all_dossiers()
    assert item.checkState() == Qt.CheckState.Unchecked

    dlg.close()


def test_point4_multi_tva_operations_xml(db):
    """Point 4 : En cas de plusieurs taux de TVA sur une facture, chaque taux génère une opération distincte (comme 1917557M-2026-10-0.xml)."""
    import datetime

    with db.get_session() as session:
        soc = Societe(raison_sociale="STE EXEMPLE", identifiant_fiscal="1917557M", type_activite="morale")
        session.add(soc)
        session.flush()

        fourn = Tiers(
            nom="STE GLE DES INDUSTR ALIMENTAIRES",
            identifiant_fiscal="1185848Y",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True,
            rs_defaut_taux=0.01,
            rs_defaut_code=29,
            adresse="027 T M'HIRI IM YASMINA 3EM ET ARIANA 2080",
            notes="INDUSTRIE DES EAUX MINERALES",
            telephone="58521131",
            email="mohamed.addala@hotmail.com"
        )
        session.add(fourn)
        session.flush()

        decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=10)
        session.add(decl)
        session.flush()

        # Facture reproduisant exactement l'exemple officiel 1917557M-2026-10-0.xml :
        # Base 7% : HT 181.200 DT, TVA 12.684 DT, TTC 193.884 DT
        # Base 19% : HT 1563.600 DT, TVA 297.084 DT, TTC 1860.684 DT
        # Total HT = 1744.800 DT, Total TVA = 309.768 DT, Total TTC = 2054.568 DT
        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=fourn.id,
            fournisseur=fourn.nom,
            facture_numero="FVDU26003713",
            date_facture=datetime.date(2026, 9, 30),
            base_7=181.200,
            tva_7=12.684,
            base_19=1563.600,
            tva_19=297.084,
            total_ht=1744.800,
            total_tva=309.768,
            total_ttc=2054.568,
        )
        session.add(fa)
        session.commit()
        decl_raw: Any = decl.id
        decl_id: int = int(decl_raw)

    exporter = TejXmlExporter(db)
    items = exporter.load_invoices_for_tej(decl_id, include_under_threshold=False)
    assert len(items) == 1
    assert len(items[0]["bases_tva"]) == 2  # Tranche 7% et tranche 19%

    xml_content, warnings = exporter.generate_xml(decl_id, custom_items=items)
    root = ET.fromstring(xml_content)

    cert = root.find("AjouterCertificats/Certificat")
    assert cert is not None

    # Vérification des deux opérations distinctes
    ops = cert.findall("ListeOperations/Operation")
    assert len(ops) == 2

    # Opération 1 : 7%
    op1 = ops[0]
    assert _xml_text(op1, "TauxTVA") == "7"
    assert _xml_text(op1, "MontantHT") == "181200"
    assert _xml_text(op1, "MontantTVA") == "12684"
    assert _xml_text(op1, "MontantTTC") == "193884"
    assert _xml_text(op1, "MontantRS") == "1938"
    assert _xml_text(op1, "MontantNetServi") == "191946"

    # Opération 2 : 19%
    op2 = ops[1]
    assert _xml_text(op2, "TauxTVA") == "19"
    assert _xml_text(op2, "MontantHT") == "1563600"
    assert _xml_text(op2, "MontantTVA") == "297084"
    assert _xml_text(op2, "MontantTTC") == "1860684"
    assert _xml_text(op2, "MontantRS") == "18606"
    assert _xml_text(op2, "MontantNetServi") == "1842078"

    # Vérification des totaux dont TotalMontantTTC
    tot = cert.find("TotalPayement")
    assert tot is not None
    assert _xml_text(tot, "TotalMontantHT") == "1744800"
    assert _xml_text(tot, "TotalMontantTVA") == "309768"
    assert _xml_text(tot, "TotalMontantTTC") == "2054568"
    assert _xml_text(tot, "TotalMontantRS") == "20544"
    assert _xml_text(tot, "TotalMontantNetServi") == "2034024"


def test_point3_supplier_data_import_cleaning(db):
    """Point 3 : Les données fournisseur sont importées correctement et nettoyées de tout suffixe (IF/CIN)."""
    import datetime

    with db.get_session() as session:
        soc = Societe(raison_sociale="STE TEST", identifiant_fiscal="8888888X")
        session.add(soc)
        session.flush()

        # Fournisseur avec nom propre et coordonnées
        fourn = Tiers(
            nom="AOUISSA TAREK",
            identifiant_fiscal="1841351H",
            cin="08123456",
            telephone="52271887",
            email="tarekaouissa@gmail.com",
            adresse="AV IBN KHOULDOUN ARIANA",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True,
        )
        session.add(fourn)
        session.flush()

        decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=10)
        session.add(decl)
        session.flush()

        # Facture enregistrée avec un texte fournisseur contenant "(IF: 1841351H)"
        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=fourn.id,
            fournisseur="AOUISSA TAREK (IF: 1841351H)",
            facture_numero="FAC-AOU-001",
            date_facture=datetime.date(2026, 10, 2),
            total_ttc=1200.0,
        )
        session.add(fa)
        session.commit()
        decl_raw: Any = decl.id
        decl_id: int = int(decl_raw)

    exporter = TejXmlExporter(db)
    items = exporter.load_invoices_for_tej(decl_id, include_under_threshold=False)
    assert len(items) == 1
    it = items[0]

    # Données du fournisseur correctement importées et nom nettoyé
    assert it["fournisseur_nom"] == "AOUISSA TAREK"
    assert it["fournisseur_mf"] == "1841351H"
    assert it["fournisseur_cin"] == "08123456"
    assert it["fournisseur_tel"] == "52271887"
    assert it["fournisseur_email"] == "tarekaouissa@gmail.com"
    assert it["fournisseur_adresse"] == "AV IBN KHOULDOUN ARIANA"


def test_point6_tiers_tabs_structure(app, db):
    """Point 6 : La fiche tiers est organisée en onglets (QTabWidget) pour une meilleure ergonomie."""
    from PySide6.QtWidgets import QTabWidget
    from tiers_dialogs_qt import TiersCreateDialogQt

    dlg = TiersCreateDialogQt(None, db, TypeTiers.FOURNISSEUR)
    assert hasattr(dlg, "_tabs")
    assert isinstance(dlg._tabs, QTabWidget)
    assert dlg._tabs.count() == 4

    tab_titles = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
    assert any("Identité" in t for t in tab_titles)
    assert any("Coordonnées" in t for t in tab_titles)
    assert any("Fiscalité" in t for t in tab_titles)
    assert any("Disponibilité" in t for t in tab_titles)

    # Vérification que tous les champs essentiels sont bien initialisés
    assert "nom" in dlg._fields
    assert "identifiant_fiscal" in dlg._fields
    assert "telephone" in dlg._fields
    assert hasattr(dlg, "_chk_rs_applicable")
    assert hasattr(dlg, "_dossiers_list_widget")

    dlg.close()


