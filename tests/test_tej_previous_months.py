"""
Tests unitaires pour l'export TEJ avec prise en compte des factures des mois précédents
sans retenue à la source et le filtrage multicritère (nom, matricule, CIN, etc.).
"""
import pytest
import os
import sys
import tempfile
from pathlib import Path
from datetime import datetime

PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

from database_pg import DatabaseManager
from models import (
    Base, Societe, DeclarationMensuelle, Tiers, FactureAchat, RetenueSource, RetenueDetail,
    StatutDeclaration
)
from export_tej import TejXmlExporter


@pytest.fixture
def tej_test_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = DatabaseManager(db_path=path, db_type="sqlite")

    session = db.get_session()
    assert session is not None
    with session:
        soc = Societe(
            raison_sociale="STE EXPORT TEJ SARL",
            identifiant_fiscal="1234567A",
            adresse="Tunis",
            ville="Tunis"
        )
        session.add(soc)
        session.flush()

        t1 = Tiers(
            societe_id=soc.id,
            type_tiers="Fournisseur",
            nom="FOURNISSEUR MATERIEL TECH",
            identifiant_fiscal="7654321B",
            rs_applicable=True,
            rs_defaut_taux=1.5,
            rs_defaut_code=32
        )
        t2 = Tiers(
            societe_id=soc.id,
            type_tiers="Fournisseur",
            nom="STE FOURNITURES EXPRESS",
            identifiant_fiscal="1122334C",
            rs_applicable=True,
            rs_defaut_taux=1.5,
            rs_defaut_code=32
        )
        session.add_all([t1, t2])
        session.flush()

        # Déclaration Mois 1 (Janvier 2026)
        decl_m1 = DeclarationMensuelle(
            societe_id=soc.id,
            annee=2026,
            mois=1,
            statut=StatutDeclaration.BROUILLON
        )
        # Déclaration Mois 2 (Février 2026)
        decl_m2 = DeclarationMensuelle(
            societe_id=soc.id,
            annee=2026,
            mois=2,
            statut=StatutDeclaration.BROUILLON
        )
        # Déclaration Mois 3 (Mars 2026) - Courante
        decl_m3 = DeclarationMensuelle(
            societe_id=soc.id,
            annee=2026,
            mois=3,
            statut=StatutDeclaration.BROUILLON
        )
        session.add_all([decl_m1, decl_m2, decl_m3])
        session.flush()

        # Facture Janvier 2026 : RS FAITE (liée à un RetenueDetail)
        fa_jan_rs = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl_m1.id,
            fournisseur="FOURNISSEUR MATERIEL TECH",
            fournisseur_tiers_id=t1.id,
            facture_numero="FAC-JAN-01",
            date_facture=datetime(2026, 1, 15),
            total_ht=2000.0,
            total_tva=380.0,
            timbre=1.0,
            total_ttc=2381.0
        )
        session.add(fa_jan_rs)
        session.flush()

        rs_h = RetenueSource(declaration_id=decl_m1.id, code=32, intitule="Achats >= 1000 DT")
        session.add(rs_h)
        session.flush()
        rd_jan = RetenueDetail(
            retenue_id=rs_h.id,
            declaration_id=decl_m1.id,
            tiers_id=t1.id,
            facture_achat_id=fa_jan_rs.id,
            num_cert="FAC-JAN-01",
            nom_beneficiaire=t1.nom,
            identifiant_fiscal_beneficiaire=t1.identifiant_fiscal,
            base_retenue=2381.0,
            taux_retenue=0.015,
            montant_retenue=35.715
        )
        session.add(rd_jan)
        session.flush()
        fa_jan_rs.retenue_detail_id = rd_jan.id

        # Facture Février 2026 : RS NON FAITE (aucune retenue liée)
        fa_fev_sans_rs = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl_m2.id,
            fournisseur="STE FOURNITURES EXPRESS",
            fournisseur_tiers_id=t2.id,
            facture_numero="FAC-FEV-99",
            date_facture=datetime(2026, 2, 20),
            total_ht=3000.0,
            total_tva=570.0,
            timbre=1.0,
            total_ttc=3571.0
        )
        session.add(fa_fev_sans_rs)

        # Facture Mars 2026 (Mois courant) :
        fa_mar_courant = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl_m3.id,
            fournisseur="FOURNISSEUR MATERIEL TECH",
            fournisseur_tiers_id=t1.id,
            facture_numero="FAC-MAR-10",
            date_facture=datetime(2026, 3, 10),
            total_ht=1000.0,
            total_tva=190.0,
            timbre=1.0,
            total_ttc=1191.0
        )
        session.add(fa_mar_courant)
        session.commit()

        decl_m3_id = decl_m3.id
        fa_fev_id = fa_fev_sans_rs.id

    yield db, decl_m3_id, fa_fev_id, path

    try:
        os.remove(path)
    except Exception:
        pass


def test_load_invoices_without_previous_months(tej_test_db):
    db, decl_m3_id, _, _ = tej_test_db
    exporter = TejXmlExporter(db)

    # Par défaut, sans les mois précédents : seule la facture de Mars doit être chargée
    invoices = exporter.load_invoices_for_tej(decl_m3_id, include_previous_months=False)
    assert len(invoices) == 1
    assert invoices[0]["facture_numero"] == "FAC-MAR-10"
    assert invoices[0]["is_previous_month"] is False


def test_load_invoices_with_previous_months_unretained_only(tej_test_db):
    db, decl_m3_id, fa_fev_id, _ = tej_test_db
    exporter = TejXmlExporter(db)

    # Avec include_previous_months=True :
    # Doit inclure :
    # 1. Facture Mars (FAC-MAR-10)
    # 2. Facture Février SANS retenue (FAC-FEV-99)
    # Ne DOIT PAS inclure :
    # Facture Janvier (FAC-JAN-01) car déjà retenue/certifiée
    invoices = exporter.load_invoices_for_tej(decl_m3_id, include_previous_months=True)
    assert len(invoices) == 2

    nums = [inv["facture_numero"] for inv in invoices]
    assert "FAC-MAR-10" in nums
    assert "FAC-FEV-99" in nums
    assert "FAC-JAN-01" not in nums

    fev_inv = next(inv for inv in invoices if inv["facture_numero"] == "FAC-FEV-99")
    assert fev_inv["is_previous_month"] is True
    assert fev_inv["periode_origine"] == "02/2026"
    assert fev_inv["total_ttc"] == 3571.0


def test_sync_previous_month_invoice_to_current_declaration(tej_test_db):
    db, decl_m3_id, fa_fev_id, _ = tej_test_db
    exporter = TejXmlExporter(db)

    invoices = exporter.load_invoices_for_tej(decl_m3_id, include_previous_months=True)
    assert len(invoices) == 2

    # Synchroniser les deux factures dans la déclaration courante (Mars)
    synced = exporter.sync_invoices_to_retenue_details(decl_m3_id, invoices)
    assert synced == 2

    # Vérifier que la facture de Février a maintenant son retenue_detail_id renseigné
    session = db.get_session()
    assert session is not None
    with session:
        fa_fev = session.query(FactureAchat).filter_by(id=fa_fev_id).first()
        assert fa_fev.retenue_detail_id is not None

        # Vérifier que le RetenueDetail appartient à la déclaration de Mars
        rd = session.query(RetenueDetail).filter_by(id=fa_fev.retenue_detail_id).first()
        assert rd is not None
        assert rd.declaration_id == decl_m3_id
        assert rd.facture_achat_id == fa_fev_id
        assert rd.num_cert == "FAC-FEV-99"

    # Maintenant, si on crée le mois suivant (Avril) et qu'on charge avec include_previous_months=True,
    # la facture de Février (déjà retenue en Mars) ne doit plus apparaître comme mois précédent non traité !
    session2 = db.get_session()
    assert session2 is not None
    with session2:
        from typing import Any as _Any
        decl_m3: _Any = session2.query(DeclarationMensuelle).filter_by(id=decl_m3_id).first()
        decl_m4: _Any = DeclarationMensuelle(societe_id=decl_m3.societe_id, mois=4, annee=2026)
        session2.add(decl_m4)
        session2.commit()
        decl_m4_id: int = int(decl_m4.id)

    invoices_m4 = exporter.load_invoices_for_tej(decl_m4_id, include_previous_months=True)
    nums_m4 = [inv["facture_numero"] for inv in invoices_m4]
    assert "FAC-FEV-99" not in nums_m4
    assert "FAC-MAR-10" not in nums_m4


def test_dialog_filtering_logic(tej_test_db):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from export_tej import TejExportDialog

    app = QApplication.instance()
    if not app:
        app = QApplication([])

    db, decl_m3_id, _, _ = tej_test_db
    dlg = TejExportDialog(None, db, declaration_id=decl_m3_id)

    # Cocher l'inclusion des mois précédents
    dlg._chk_include_prev_months.setChecked(True)
    assert dlg._table.rowCount() == 2

    def cell_text(r: int, c: int) -> str:
        it = dlg._table.item(r, c)
        assert it is not None
        return it.text()

    # Test 1 : Filtre par nom du fournisseur
    dlg._search_input.setText("EXPRESS")
    dlg._apply_table_filters()
    # Seule la ligne de Février ("STE FOURNITURES EXPRESS") doit être visible
    visible_rows = [r for r in range(dlg._table.rowCount()) if not dlg._table.isRowHidden(r)]
    assert len(visible_rows) == 1
    assert cell_text(visible_rows[0], 1) == "FAC-FEV-99"

    # Test 2 : Filtre par Matricule Fiscal
    dlg._search_input.setText("7654321B")
    dlg._apply_table_filters()
    visible_rows = [r for r in range(dlg._table.rowCount()) if not dlg._table.isRowHidden(r)]
    assert len(visible_rows) == 1
    assert cell_text(visible_rows[0], 1) == "FAC-MAR-10"

    # Test 3 : Filtre par N° de Facture
    dlg._search_input.setText("FEV-99")
    dlg._apply_table_filters()
    visible_rows = [r for r in range(dlg._table.rowCount()) if not dlg._table.isRowHidden(r)]
    assert len(visible_rows) == 1
    assert cell_text(visible_rows[0], 1) == "FAC-FEV-99"

    # Test 4 : Filtre combobox "Mois courant uniquement"
    dlg._search_input.clear()
    dlg._combo_filter_period.setCurrentIndex(1) # Mois courant
    dlg._apply_table_filters()
    visible_rows = [r for r in range(dlg._table.rowCount()) if not dlg._table.isRowHidden(r)]
    assert len(visible_rows) == 1
    assert cell_text(visible_rows[0], 1) == "FAC-MAR-10"

    # Test 5 : Filtre combobox "Mois précédents uniquement"
    dlg._combo_filter_period.setCurrentIndex(2) # Mois précédents
    dlg._apply_table_filters()
    visible_rows = [r for r in range(dlg._table.rowCount()) if not dlg._table.isRowHidden(r)]
    assert len(visible_rows) == 1
    assert cell_text(visible_rows[0], 1) == "FAC-FEV-99"

    dlg.close()
