# -*- coding: utf-8 -*-
"""
Tests de vérification des sommes des factures dans les états lorsqu'une facture d'avoir est présente.
Vérifie :
  1. Tableau et totaux des factures d'achat (UI, export Excel, PDF)
  2. Tableau et totaux des factures de vente (UI, export Excel, PDF)
  3. Recalcul TVA depuis les factures avec avoirs
  4. Récapitulatif mensuel et TCL
"""
import os
import sys
import pytest
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem
from PySide6.QtCore import Qt

from models import (
    DeclarationMensuelle, FactureAchat, FactureVente, TVA,
    Societe, StatutDeclaration, Base
)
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

    soc = Societe(raison_sociale="SARL TEST", identifiant_fiscal="1234567A", identifiant_tva="M", code_categorie="M", type_activite="Commerce")
    session.add(soc)
    session.commit()

    decl = DeclarationMensuelle(societe_id=soc.id, mois=10, annee=2026, statut=StatutDeclaration.BROUILLON)
    session.add(decl)
    session.commit()

    yield session, decl, soc
    session.close()


def test_factures_achat_sommes_avec_avoir(qapp, db_session):
    """Vérifie que les avoirs d'achat sont bien soustraits des totaux (sauf le timbre qui s'additionne)."""
    session, decl, soc = db_session

    # Facture achat normale
    f1 = FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, ordre=1,
        fournisseur="Fournisseur A", facture_numero="FA-001",
        base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_tva=190.0,
        timbre=1.0, total_ttc=1191.0, type_achat="autres_locaux",
        type_facture="Normal"
    )
    # Facture d'avoir achat
    f2 = FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, ordre=2,
        fournisseur="Fournisseur A", facture_numero="AV-001",
        base_19=200.0, tva_19=38.0, total_ht=200.0, total_tva=38.0,
        timbre=1.0, total_ttc=239.0, type_achat="autres_locaux",
        type_facture="Avoir"
    )
    session.add_all([f1, f2])
    session.commit()

    # Création d'une instance mockée / légère de FacturesTabQt
    from tabs_qt.factures_tab_qt import FacturesTabQt
    class DummyDB:
        def get_session(self):
            return session

    tab = FacturesTabQt(DummyDB(), lambda: decl, lambda: None)
    tab._achat_table.setSortingEnabled(False)
    tab._load_achat([f1, f2])
    tab._achat_table.setSortingEnabled(False)

    # Trouver les lignes de f1 (Normal) et f2 (Avoir) par leur facture_id dans UserRole
    row_f1 = -1
    row_f2 = -1
    for r in range(tab._achat_table.rowCount()):
        it = tab._achat_table.item(r, 0)
        if it is not None:
            if it.data(Qt.ItemDataRole.UserRole) == f1.id:
                row_f1 = r
            elif it.data(Qt.ItemDataRole.UserRole) == f2.id:
                row_f2 = r

    # Vérification UserRole + 2 (flag is_avoir)
    it1 = tab._achat_table.item(row_f1, 0)
    it2 = tab._achat_table.item(row_f2, 0)
    assert it1 is not None and it1.data(Qt.ItemDataRole.UserRole + 2) is False
    assert it2 is not None and it2.data(Qt.ItemDataRole.UserRole + 2) is True

    def _get_tot_achat(col: int) -> float:
        it = tab._achat_total_table.item(0, col)
        assert it is not None
        return float(it.text())

    # Vérification des totaux affichés dans la barre de totaux
    # Col 9 = Base 19% (1000 - 200 = 800)
    assert _get_tot_achat(9) == 800.0
    # Col 10 = TVA 19% (190 - 38 = 152)
    assert _get_tot_achat(10) == 152.0
    # Col 11 = Total HT (1000 - 200 = 800)
    assert _get_tot_achat(11) == 800.0
    # Col 12 = Total TVA (190 - 38 = 152)
    assert _get_tot_achat(12) == 152.0
    # Col 13 = Timbre (1.0 + 1.0 = 2.0 -> le timbre s'additionne)
    assert _get_tot_achat(13) == 2.0
    # Col 14 = Total TTC (1191 - 239 = 952)
    assert _get_tot_achat(14) == 952.0


def test_factures_vente_sommes_avec_avoir(qapp, db_session):
    """Vérifie que les avoirs de vente sont bien soustraits des totaux (sauf timbre qui s'additionne)."""
    session, decl, soc = db_session

    f1 = FactureVente(
        declaration_id=decl.id, societe_id=soc.id, ordre=1,
        client="Client X", facture_numero="FV-001",
        base_19=2000.0, tva_19=380.0, total_ht=2000.0, total_tva=380.0,
        timbre=1.0, total_ttc=2381.0, type_facture="Normal"
    )
    f2 = FactureVente(
        declaration_id=decl.id, societe_id=soc.id, ordre=2,
        client="Client X", facture_numero="AV-VTE-001",
        base_19=500.0, tva_19=95.0, total_ht=500.0, total_tva=95.0,
        timbre=1.0, total_ttc=596.0, type_facture="Avoir"
    )
    session.add_all([f1, f2])
    session.commit()

    from tabs_qt.factures_tab_qt import FacturesTabQt
    class DummyDB:
        def get_session(self):
            return session

    tab = FacturesTabQt(DummyDB(), lambda: decl, lambda: None)
    tab._vente_table.setSortingEnabled(False)
    tab._load_vente([f1, f2])
    tab._vente_table.setSortingEnabled(False)

    row_f1 = -1
    row_f2 = -1
    for r in range(tab._vente_table.rowCount()):
        it = tab._vente_table.item(r, 0)
        if it is not None:
            if it.data(Qt.ItemDataRole.UserRole) == f1.id:
                row_f1 = r
            elif it.data(Qt.ItemDataRole.UserRole) == f2.id:
                row_f2 = r

    it1 = tab._vente_table.item(row_f1, 0)
    it2 = tab._vente_table.item(row_f2, 0)
    assert it1 is not None and it1.data(Qt.ItemDataRole.UserRole + 2) is False
    assert it2 is not None and it2.data(Qt.ItemDataRole.UserRole + 2) is True

    def _get_tot_vente(col: int) -> float:
        it = tab._vente_total_table.item(0, col)
        assert it is not None
        return float(it.text())

    # Vente : col 3 = Timbre (1 + 1 = 2)
    assert _get_tot_vente(3) == 2.0
    # Col 8 = Base 19% (2000 - 500 = 1500)
    assert _get_tot_vente(8) == 1500.0
    # Col 9 = TVA 19% (380 - 95 = 285)
    assert _get_tot_vente(9) == 285.0
    # Col 18 = Total HT (2000 - 500 = 1500)
    assert _get_tot_vente(18) == 1500.0
    # Col 19 = Total TTC (2381 - 596 = 1785)
    assert _get_tot_vente(19) == 1785.0


def test_generate_table_html_recap_avec_avoir(qapp, db_session):
    """Vérifie que le récapitulatif généré pour le PDF déduit les avoirs."""
    session, decl, soc = db_session

    from tabs_qt.factures_tab_qt import FacturesTabQt
    class DummyDB:
        def get_session(self):
            return session

    tab = FacturesTabQt(DummyDB(), lambda: decl, lambda: None)

    # Vente
    fv1 = FactureVente(declaration_id=decl.id, ordre=1, client="C1", facture_numero="FV1",
                       base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_ttc=1191.0, timbre=1.0, type_facture="Normal")
    fv2 = FactureVente(declaration_id=decl.id, ordre=2, client="C1", facture_numero="AV1",
                       base_19=200.0, tva_19=38.0, total_ht=200.0, total_ttc=239.0, timbre=1.0, type_facture="Avoir")
    tab._load_vente([fv1, fv2])
    html_vente = tab._generate_table_html(tab._vente_table, "Liste des Factures de Vente")

    # Dans le récapitulatif HTML Vente : Base 19% doit être 800.000, TVA 19% doit être 152.000
    assert "800.000" in html_vente
    assert "152.000" in html_vente

    # Achat
    fa1 = FactureAchat(declaration_id=decl.id, ordre=1, fournisseur="F1", facture_numero="FA1",
                       base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_ttc=1190.0, type_achat="autres_locaux", type_facture="Normal")
    fa2 = FactureAchat(declaration_id=decl.id, ordre=2, fournisseur="F1", facture_numero="AV1",
                       base_19=300.0, tva_19=57.0, total_ht=300.0, total_ttc=357.0, type_achat="autres_locaux", type_facture="Avoir")
    tab._load_achat([fa1, fa2])
    html_achat = tab._generate_table_html(tab._achat_table, "Liste des Factures d'Achat")

    # Dans le récapitulatif HTML Achat : Base 19% doit être 700.000, TVA 19% doit être 133.000
    assert "700.000" in html_achat
    assert "133.000" in html_achat


def test_tva_recalc_avec_avoir(qapp, db_session):
    """Vérifie le calcul automatique TVA avec prise en compte des avoirs."""
    session, decl, soc = db_session
    decl_id = decl.id

    # Invoices
    fv1 = FactureVente(declaration_id=decl_id, societe_id=soc.id, ordre=1, client="C1", facture_numero="FV1",
                       base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_ttc=1191.0, timbre=1.0, type_facture="Normal")
    fv2 = FactureVente(declaration_id=decl_id, societe_id=soc.id, ordre=2, client="C1", facture_numero="AV1",
                       base_19=200.0, tva_19=38.0, total_ht=200.0, total_ttc=239.0, timbre=1.0, type_facture="Avoir")
    fa1 = FactureAchat(declaration_id=decl_id, societe_id=soc.id, ordre=1, fournisseur="F1", facture_numero="FA1",
                       base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_ttc=1190.0, type_achat="autres_locaux", type_facture="Normal")
    fa2 = FactureAchat(declaration_id=decl_id, societe_id=soc.id, ordre=2, fournisseur="F1", facture_numero="AV1",
                       base_19=300.0, tva_19=57.0, total_ht=300.0, total_ttc=357.0, type_achat="autres_locaux", type_facture="Avoir")
    session.add_all([fv1, fv2, fa1, fa2])
    session.commit()

    bind = session.get_bind()
    session.close()

    SessionMaker = sessionmaker(bind=bind)

    class DummyDB:
        def get_session(self):
            return SessionMaker()

    # Charger la déclaration avec un nouveau getter
    def get_decl():
        s = SessionMaker()
        from sqlalchemy.orm import joinedload
        d = s.query(DeclarationMensuelle).options(joinedload(DeclarationMensuelle.societe)).filter_by(id=decl_id).first()
        s.close()
        return d

    from tabs_qt.tva_tab_qt import TVATabQt
    tva_tab = TVATabQt(DummyDB(), get_decl, lambda: None)
    tva_tab._recalc_from_factures(silent=True)

    s = SessionMaker()
    tva_obj = s.query(TVA).filter_by(declaration_id=decl_id).first()
    assert tva_obj is not None
    # Vente : 1000 - 200 = 800 HT, 190 - 38 = 152 TVA collectée
    assert tva_obj.ca_taux_19_base == 800.0
    assert tva_obj.ca_taux_19_tva == 152.0
    assert tva_obj.total_tva_collectee == 152.0
    # Achat : 1000 - 300 = 700 HT, 190 - 57 = 133 TVA déductible
    assert tva_obj.achats_autres_locaux_tva == 133.0
    assert tva_obj.total_tva_deductible == 133.0
    # TVA à payer = 152 - 133 = 19
    assert tva_obj.tva_a_payer == 19.0
    s.close()


def test_export_csv_comptable_avec_avoir(qapp, db_session, tmp_path, monkeypatch):
    """Vérifie que l'export CSV comptable inverse correctement Débit/Crédit pour les avoirs."""
    session, decl, soc = db_session
    decl_id = decl.id

    # Vente normale et avoir
    fv1 = FactureVente(declaration_id=decl_id, societe_id=soc.id, ordre=1, client="Client Norm", facture_numero="FV100",
                       total_ht=1000.0, base_19=1000.0, tva_19=190.0, total_ttc=1191.0, timbre=1.0, type_facture="Normal")
    fv2 = FactureVente(declaration_id=decl_id, societe_id=soc.id, ordre=2, client="Client Av", facture_numero="AV100",
                       total_ht=200.0, base_19=200.0, tva_19=38.0, total_ttc=239.0, timbre=1.0, type_facture="Avoir")
    # Achat normal et avoir
    fa1 = FactureAchat(declaration_id=decl_id, societe_id=soc.id, ordre=1, fournisseur="Fourn Norm", facture_numero="FA100",
                       total_ht=500.0, base_19=500.0, tva_19=95.0, total_ttc=596.0, timbre=1.0, type_facture="Normal")
    fa2 = FactureAchat(declaration_id=decl_id, societe_id=soc.id, ordre=2, fournisseur="Fourn Av", facture_numero="AV200",
                       total_ht=100.0, base_19=100.0, tva_19=19.0, total_ttc=119.0, timbre=0.0, type_facture="Avoir")
    session.add_all([fv1, fv2, fa1, fa2])
    session.commit()

    bind = session.get_bind()
    session.close()

    SessionMaker = sessionmaker(bind=bind)
    class DummyDB:
        def get_session(self):
            return SessionMaker()

    def get_decl():
        s = SessionMaker()
        from sqlalchemy.orm import joinedload
        d = s.query(DeclarationMensuelle).options(joinedload(DeclarationMensuelle.societe)).filter_by(id=decl_id).first()
        s.close()
        return d

    from export_reports_qt import ExportReportsWidget
    from PySide6.QtWidgets import QFileDialog

    csv_path = str(tmp_path / "test_export.csv")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (csv_path, "CSV (*.csv)"))
    monkeypatch.setattr("export_reports_qt.styled_info", lambda *a, **kw: None)
    monkeypatch.setattr("export_reports_qt.styled_warning", lambda *a, **kw: None)
    monkeypatch.setattr("export_reports_qt.styled_critical", lambda *a, **kw: None)

    widget = ExportReportsWidget(DummyDB(), get_decl)
    widget._export_csv()

    assert os.path.exists(csv_path)
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        lines = [line.strip().split(";") for line in f if line.strip()]

    # Parsing : Type;N°;Date;Libellé;Compte;CodTiers;Débit;Crédit
    tot_debit = 0.0
    tot_credit = 0.0
    fv1_entries = [l for l in lines if l[1] == "FV100"]
    fv2_entries = [l for l in lines if l[1] == "AV100"]
    fa1_entries = [l for l in lines if l[1] == "FA100"]
    fa2_entries = [l for l in lines if l[1] == "AV200"]

    # Vente normale : Client (411100) Débit = 1191, Vente (701103) Crédit = 1000
    c_norm = [l for l in fv1_entries if l[4] == "411100"][0]
    assert float(c_norm[6]) == 1191.0 and float(c_norm[7]) == 0.0
    assert "Facture" in c_norm[3]

    # Vente avoir : Client (411100) Crédit = 239, Vente (701103) Débit = 200
    c_av = [l for l in fv2_entries if l[4] == "411100"][0]
    assert float(c_av[6]) == 0.0 and float(c_av[7]) == 239.0
    assert "Avoir" in c_av[3]

    # Achat normal : Fournisseur (401100) Crédit = 596, Achat (601100) Débit = 500
    f_norm = [l for l in fa1_entries if l[4] == "401100"][0]
    assert float(f_norm[6]) == 0.0 and float(f_norm[7]) == 596.0
    assert "Facture" in f_norm[3]

    # Achat avoir : Fournisseur (401100) Débit = 119, Achat (601100) Crédit = 100
    f_av = [l for l in fa2_entries if l[4] == "401100"][0]
    assert float(f_av[6]) == 119.0 and float(f_av[7]) == 0.0
    assert "Avoir" in f_av[3]

    # Vérification de l'équilibre Débit = Crédit sur tout le fichier
    for l in lines:
        tot_debit += float(l[6])
        tot_credit += float(l[7])
    assert round(tot_debit, 2) == round(tot_credit, 2)

