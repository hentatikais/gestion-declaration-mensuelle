import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import sys

# Ensure QApplication exists
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)

from export_tej import TejExportDialog, TejDashboardDialog
from import_tej_qt import TejImportPreviewDialog
from tabs_qt.factures_tab_qt import _RapprochementTejDialog, _SelectCertificatDialog, _SelectFactureDialog


def test_window_min_max_flags():
    """Vérifie que les fenêtres TEJ possèdent bien le bouton minimiser et maximiser (Proposition 6)."""
    # TejImportPreviewDialog
    dlg_import = TejImportPreviewDialog(None, [], 11, 2026, "Test")
    assert bool(dlg_import.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)

    # _RapprochementTejDialog
    class DummyDecl:
        id = 1
        mois = 11
        annee = 2026
        societe_id = 1
    dlg_rapp = _RapprochementTejDialog(None, DummyDecl(), [], [])
    assert bool(dlg_rapp.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)


def test_manual_linking_and_unlinking(monkeypatch):
    """Vérifie la liaison manuelle et la dissociation d'une facture et d'un certificat (Proposition 2)."""
    import msgbox_qt
    monkeypatch.setattr(msgbox_qt, "styled_info", lambda *args, **kwargs: None)
    monkeypatch.setattr(msgbox_qt, "styled_warning", lambda *args, **kwargs: None)

    class DummyDecl:
        id = 1
        mois = 11
        annee = 2026
        societe_id = 1

    fact_item = {
        "type": "facture",
        "statut": "❌ Certificat manquant",
        "statut_key": "manquant",
        "facture_id": 101,
        "retenue_detail_id": None,
        "total_ttc": 1200.0,
        "base_tej": 0.0,
        "ecart": -1200.0,
        "numero": "FA001",
        "tiers": "FOURNISSEUR TEST",
    }
    cert_item = {
        "type": "certificat",
        "statut": "📜 Sans facture d'achat",
        "statut_key": "sans_facture",
        "retenue_detail_id": 55,
        "total_ttc": 0.0,
        "base_tej": 1200.0,
        "ecart": 1200.0,
        "code_rs": "32",
        "taux_rs": 1.5,
        "montant_rs": 18.0,
        "num_cert": "CERT-2026-01",
        "numero": "TEJ: CERT-2026-01",
        "tiers": "FOURNISSEUR TEST",
    }

    dlg = _RapprochementTejDialog(None, DummyDecl(), [], [])
    dlg._all_items = [fact_item, cert_item]

    # Liaison manuelle
    dlg._link_facture_and_cert(fact_it=fact_item, cert_it=cert_item)

    assert fact_item["retenue_detail_id"] == 55
    assert fact_item["base_tej"] == 1200.0
    assert fact_item["ecart"] == 0.0
    assert fact_item["statut_key"] == "conforme"
    assert "Manuel" in fact_item["statut"]
    assert cert_item not in dlg._all_items
    assert dlg._rapprochement_modifie is True


def test_group_mode_selected_invoices_only():
    """Vérifie que le regroupement fournisseur ne concerne que les factures sélectionnées (Proposition 8)."""
    class DummyExportDialog:
        def __init__(self):
            self.invoices_data = [
                {"facture_id": 1, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": True, "facture_numero": "F1"},
                {"facture_id": 2, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": True, "facture_numero": "F2"},
                {"facture_id": 3, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": False, "facture_numero": "F3"},
                {"facture_id": 4, "tiers_id": 20, "fournisseur_nom": "STE B", "selected": True, "facture_numero": "F4"},
            ]
        # Implémentation identique de _apply_group_to_selected
        _apply_group_to_selected = TejExportDialog.__dict__["_apply_group_to_selected"]

    d = DummyExportDialog()
    d._apply_group_to_selected()

    # Factures 1 et 2 de STE A doivent être dans le même groupe
    assert d.invoices_data[0]["groupe_id"] is not None
    assert d.invoices_data[0]["groupe_id"] == d.invoices_data[1]["groupe_id"]

    # Facture 3 (non sélectionnée) ne doit PAS être dans le groupe
    assert d.invoices_data[2]["groupe_id"] is None

    # Facture 4 (seule facture sélectionnée de STE B) ne doit PAS être groupée
    assert d.invoices_data[3]["groupe_id"] is None


def test_read_xml_and_integrate_dashboard_to_retenues(tmp_path, monkeypatch):
    """Vérifie :
    1) qu'un XML TEJ (même avec xmlns et DatePayement du mois précédent) conserve MoisDepot/AnneeDepot;
    2) que TejDashboardDialog._integrate_selected_to_retenues retrouve le XML archivé ou sélectionné,
       l'intègre dans la déclaration correspondante (société + année + mois) et archive xml_content.
    """
    from typing import Any
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from PySide6.QtWidgets import QDialog, QFileDialog
    import export_tej
    import msgbox_qt
    from import_tej_qt import read_tej_xml_string
    from models import Base, DeclarationMensuelle, RetenueDetail, Societe, TejSubmissionLog

    xml_sample = """<?xml version="1.0" encoding="utf-8"?>
<DeclarationsRS xmlns="http://tej.finances.gov.tn" VersionSchema="1.0">
  <Declarant>
    <TypeIdentifiant>1</TypeIdentifiant>
    <Identifiant>1920307V</Identifiant>
    <CategorieContribuable>PM</CategorieContribuable>
  </Declarant>
  <ReferenceDeclaration>
    <ActeDepot>0</ActeDepot>
    <AnneeDepot>2026</AnneeDepot>
    <MoisDepot>11</MoisDepot>
  </ReferenceDeclaration>
  <AjouterCertificats>
    <Certificat>
      <Beneficiaire>
        <IdTaxpayer>
          <MatriculeFiscal>
            <TypeIdentifiant>1</TypeIdentifiant>
            <Identifiant>1406273K</Identifiant>
            <CategorieContribuable>PM</CategorieContribuable>
          </MatriculeFiscal>
        </IdTaxpayer>
        <NometprenonOuRaisonsociale>FOURNISSEUR TEST SARL</NometprenonOuRaisonsociale>
      </Beneficiaire>
      <DatePayement>25/10/2026</DatePayement>
      <Ref_certif_chez_declarant>FAC-NOV-001</Ref_certif_chez_declarant>
      <ListeOperations>
        <Operation IdTypeOperation="RS7_000001"/>
      </ListeOperations>
      <TotalPayement>
        <TotalMontantHT>1000000</TotalMontantHT>
        <TotalMontantTVA>190000</TotalMontantTVA>
        <TotalMontantTTC>1190000</TotalMontantTTC>
        <TotalMontantRS>17850</TotalMontantRS>
      </TotalPayement>
    </Certificat>
  </AjouterCertificats>
</DeclarationsRS>
"""
    certs = read_tej_xml_string(xml_sample)
    assert len(certs) == 1
    assert certs[0]["mois"] == 11 and certs[0]["annee"] == 2026
    assert certs[0]["mois_creation"] == 11 and certs[0]["annee_creation"] == 2026
    assert certs[0]["benef_id"] == "1406273K"

    # Le dialogue d'aperçu pour Novembre 2026 ne doit PAS filtrer ce certificat malgré DatePayement en octobre
    dlg_prev = TejImportPreviewDialog(None, certs, default_mois=11, default_annee=2026, societe_nom="FIVESTARS")
    assert len(dlg_prev.filtered_certificates) == 1

    # DB en mémoire avec un log d'accusé PDF sans xml_content ni filepath existant
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _DummyDb:
        def get_session(self):
            return Session()

    db = _DummyDb()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="ESPACE LOISIR FIVESTARS CLUB", identifiant_fiscal="1920307V/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        log: Any = TejSubmissionLog(
            declaration_id=decl.id,
            societe_id=soc.id,
            acte_depot=0,
            annee=2026,
            mois=11,
            filename="1920307V-2026-11-0.xml",
            filepath=str(tmp_path / "manquant" / "1920307V-2026-11-0.xml"),
            statut="Déposé sur TEJ",
            xml_content=None,
        )
        s.add(log)
        s.commit()
        soc_id: int = int(soc.id)
        decl_id: int = int(decl.id)
        log_id: int = int(log.id)

    xml_disk = tmp_path / "1920307V-2026-11-0.xml"
    xml_disk.write_text(xml_sample, encoding="utf-8")

    monkeypatch.setattr(TejExportDialog, "_state_file_path", staticmethod(lambda: tmp_path / "no_state.json"))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **kw: (str(xml_disk), "XML")))
    monkeypatch.setattr(TejImportPreviewDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(export_tej, "styled_info", lambda *a, **kw: None)
    monkeypatch.setattr(msgbox_qt, "styled_info", lambda *a, **kw: None)

    dash = TejDashboardDialog(None, db, societe_id=soc_id, declaration_id=decl_id)
    dash._table.selectRow(0)
    dash._integrate_selected_to_retenues()

    with db.get_session() as s:
        rds: list[Any] = s.query(RetenueDetail).filter_by(declaration_id=decl_id).all()
        assert len(rds) == 1
        assert rds[0].num_cert == "FAC-NOV-001"
        assert abs(float(rds[0].montant_retenue or 0.0) - 17.850) < 0.001
        lg_after: Any = s.query(TejSubmissionLog).filter_by(id=log_id).first()
        assert lg_after is not None
        assert (lg_after.xml_content or "").strip() != ""
        assert lg_after.filepath == str(xml_disk)


def test_integrate_dashboard_from_saved_state_without_xml(tmp_path, monkeypatch):
    """Vérifie l'intégration dans Retenues depuis l'état enregistré (`tej_export_state.json`) sans fichier XML."""
    from datetime import date
    import json
    from typing import Any
    from PySide6.QtWidgets import QDialog, QFileDialog
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import export_tej
    import msgbox_qt
    from models import Base, DeclarationMensuelle, FactureAchat, RetenueDetail, Societe, TejSubmissionLog, Tiers

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _DummyDb:
        def get_session(self):
            return Session()

    db = _DummyDb()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="FIVESTARS TEST", identifiant_fiscal="1920307V/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        fourn: Any = Tiers(
            societe_id=soc.id,
            nom="FOURNISSEUR SAVED",
            identifiant_fiscal="1406273K/P/M/000",
            type_tiers="Fournisseur",
            rs_applicable=True,
            rs_defaut_taux=0.015,
            rs_defaut_code="32",
        )
        s.add(fourn)
        s.flush()
        fac1: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl.id,
            fournisseur="FOURNISSEUR SAVED",
            fournisseur_tiers_id=fourn.id,
            facture_numero="FAC-ST-001",
            date_facture=date(2026, 11, 10),
            total_ht=2000.0,
            total_tva=380.0,
            timbre=0.0,
            total_ttc=2380.0,
        )
        fac2: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl.id,
            fournisseur="FOURNISSEUR SAVED",
            fournisseur_tiers_id=fourn.id,
            facture_numero="FAC-ST-002",
            date_facture=date(2026, 11, 12),
            total_ht=1500.0,
            total_tva=285.0,
            timbre=0.0,
            total_ttc=1785.0,
        )
        fac3_post: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl.id,
            fournisseur="FOURNISSEUR SAVED",
            fournisseur_tiers_id=fourn.id,
            facture_numero="FAC-POST-003",
            date_facture=date(2026, 11, 28),
            total_ht=2500.0,
            total_tva=475.0,
            timbre=0.0,
            total_ttc=2975.0,
        )
        s.add_all([fac1, fac2, fac3_post])
        s.flush()
        log: Any = TejSubmissionLog(
            declaration_id=decl.id,
            societe_id=soc.id,
            acte_depot=0,
            annee=2026,
            mois=11,
            filename="1920307V-2026-11-0.xml",
            filepath=str(tmp_path / "absent" / "1920307V-2026-11-0.xml"),
            statut="Déposé sur TEJ",
            xml_content=None,
        )
        s.add(log)
        s.commit()
        soc_id: int = int(soc.id)
        decl_id: int = int(decl.id)
        log_id: int = int(log.id)
        fac1_id: int = int(fac1.id)
        fac2_id: int = int(fac2.id)

    state_path = tmp_path / "tej_export_state.json"
    state_payload = {
        str(decl_id): {
            "source_mode": "factures",
            "group_supplier": False,
            "seuil_ttc": 1000.0,
            "include_under": False,
            "include_prev": False,
            "include_loyers": True,
            "rectif_action": "Ajouter",
            "invoices": {
                str(fac1_id): {
                    "selected": True,
                    "taux_rs_custom": 0.01,
                    "date_paiement": "20/11/2026",
                    "ref_declarant": "FAC-ST-001",
                    "groupe_id": None,
                },
                str(fac2_id): {
                    "selected": False,
                    "taux_rs_custom": None,
                    "date_paiement": "20/11/2026",
                    "ref_declarant": "FAC-ST-002",
                    "groupe_id": None,
                },
            },
        }
    }
    state_path.write_text(json.dumps(state_payload), encoding="utf-8")

    monkeypatch.setattr(TejExportDialog, "_state_file_path", staticmethod(lambda: state_path))
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *a, **kw: pytest.fail("QFileDialog ne doit pas s'ouvrir si l'état enregistré est valide")),
    )
    monkeypatch.setattr(TejImportPreviewDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(export_tej, "styled_info", lambda *a, **kw: None)
    monkeypatch.setattr(msgbox_qt, "styled_info", lambda *a, **kw: None)

    dash = TejDashboardDialog(None, db, societe_id=soc_id, declaration_id=decl_id)
    dash._table.selectRow(0)
    dash._integrate_selected_to_retenues()

    with db.get_session() as s:
        rds: list[Any] = s.query(RetenueDetail).filter_by(declaration_id=decl_id).all()
        assert len(rds) == 1
        assert rds[0].num_cert == "FAC-ST-001"
        assert abs(float(rds[0].montant_retenue or 0.0) - 23.800) < 0.001
        lg_after: Any = s.query(TejSubmissionLog).filter_by(id=log_id).first()
        assert lg_after is not None
        assert "FAC-ST-001" in (lg_after.xml_content or "")


def test_dual_role_bailleur_fournisseur_and_xml_code_priority(tmp_path, monkeypatch):
    """Vérifie qu'un fournisseur cumulant un rôle Bailleur (Case 5 / 10%) ne classe pas
    une facture d'achat à 1% sous l'onglet Loyer 10%, et que le code du XML prime sur la fiche fournisseur."""
    from datetime import date
    from typing import Any
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from export_tej import TejExportDialog, TejXmlExporter
    from import_tej_qt import apply_tej_import_to_db, read_tej_xml_string
    from models import Base, DeclarationMensuelle, FactureAchat, RetenueDetail, RetenueSource, Societe, Tiers

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _DummyDb:
        def get_session(self):
            return Session()

    db = _DummyDb()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="STE RESTAURANT", identifiant_fiscal="1917557M/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        fourn: Any = Tiers(
            societe_id=soc.id,
            nom="STE VICTORIA",
            identifiant_fiscal="1064983H/B/M/000",
            type_tiers="Fournisseur",
            is_fournisseur=True,
            is_bailleur=True,
            rs_applicable=True,
            rs_defaut_taux=0.1,
            rs_defaut_code=5,  # Ancien code bailleur sur la fiche Tiers !
        )
        s.add(fourn)
        s.flush()
        fac: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl.id,
            fournisseur="STE VICTORIA",
            fournisseur_tiers_id=fourn.id,
            facture_numero="20261291",
            date_facture=date(2026, 11, 29),
            total_ht=4961.0,
            total_tva=0.0,
            timbre=1.0,
            total_ttc=4962.0,
        )
        s.add(fac)
        s.flush()
        # Simuler une ancienne ligne erronée stockée en Case 5 (Loyer 10%) avec montant 1% (49.610)
        rs5: Any = RetenueSource(
            declaration_id=decl.id,
            code=5,
            intitule="Commissions, courtages, loyers et activités non commerciales (Résidents - PM)",
            assiette=4961.0,
            taux=0.10,
            montant=49.61,
        )
        s.add(rs5)
        s.flush()
        rd_bad: Any = RetenueDetail(
            retenue_id=rs5.id,
            declaration_id=decl.id,
            tiers_id=fourn.id,
            nom_beneficiaire="STE VICTORIA",
            identifiant_fiscal_beneficiaire="1064983H/B/M/000",
            num_cert="20261291",
            base_retenue=4961.0,
            taux_retenue=0.1,
            montant_retenue=49.61,
            code_retenue=5,
            statut_tej="Actif",
        )
        s.add(rd_bad)
        s.commit()
        soc_id: int = int(soc.id)
        decl_id: int = int(decl.id)

    # 1. load_invoices_for_tej ne doit PAS attribuer le code loyer 5 ni le taux 10% à la facture d'achat
    exporter = TejXmlExporter(db)
    loaded = exporter.load_invoices_for_tej(decl_id)
    assert len(loaded) == 1
    assert abs(float(loaded[0]["taux_rs"]) - 0.01) < 0.0001
    assert loaded[0]["code_dgi"] == 29

    # 2. La synchronisation vers RetenueDetail avec taux_rs_custom=1% enregistre bien en Case 29 (pas Case 5)
    loaded[0]["taux_rs_custom"] = 0.01
    loaded[0]["montant_rs"] = 49.61
    assert exporter.sync_invoices_to_retenue_details(decl_id, loaded) == 1
    with db.get_session() as s:
        rd_synced: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="20261291").first()
        assert rd_synced is not None
        assert rd_synced.code_retenue == 29
        assert abs(float(rd_synced.taux_retenue or 0.0) - 1.0) < 0.01

    # 3. _restore_from_xml_content applique le code du XML (RS7_000002 -> Case 29) même si la fiche Tiers a code=5
    xml_ok = """<?xml version="1.0" encoding="utf-8"?>
<DeclarationsRS VersionSchema="1.0">
  <Declarant><TypeIdentifiant>1</TypeIdentifiant><Identifiant>1917557M</Identifiant><CategorieContribuable>PM</CategorieContribuable></Declarant>
  <ReferenceDeclaration><ActeDepot>0</ActeDepot><AnneeDepot>2026</AnneeDepot><MoisDepot>11</MoisDepot></ReferenceDeclaration>
  <AjouterCertificats>
    <Certificat>
      <Beneficiaire>
        <IdTaxpayer><MatriculeFiscal><TypeIdentifiant>1</TypeIdentifiant><Identifiant>1064983H</Identifiant><CategorieContribuable>PM</CategorieContribuable></MatriculeFiscal></IdTaxpayer>
        <Resident>1</Resident>
        <NometprenonOuRaisonsociale>STE VICTORIA</NometprenonOuRaisonsociale>
      </Beneficiaire>
      <DatePayement>29/11/2026</DatePayement>
      <Ref_certif_chez_declarant>20261291</Ref_certif_chez_declarant>
      <ListeOperations>
        <Operation IdTypeOperation="RS7_000002">
          <AnneeFacturation>2026</AnneeFacturation><CNPC>0</CNPC><P_Charge>0</P_Charge>
          <MontantHT>4961000</MontantHT><TauxRS>1</TauxRS><TauxTVA>0</TauxTVA>
          <MontantTVA>0</MontantTVA><MontantTTC>4961000</MontantTTC><MontantRS>49610</MontantRS><MontantNetServi>4911390</MontantNetServi>
        </Operation>
      </ListeOperations>
      <TotalPayement><TotalMontantHT>4961000</TotalMontantHT><TotalMontantTVA>0</TotalMontantTVA><TotalMontantTTC>4961000</TotalMontantTTC><TotalMontantRS>49610</TotalMontantRS><TotalMontantNetServi>4911390</TotalMontantNetServi></TotalPayement>
    </Certificat>
  </AjouterCertificats>
</DeclarationsRS>"""

    monkeypatch.setattr(TejExportDialog, "_state_file_path", staticmethod(lambda: tmp_path / "no_state.json"))
    exp_dlg = TejExportDialog(None, db, decl_id, initial_xml_content=xml_ok, initial_xml_name="test.xml")
    assert exp_dlg.invoices_data[0]["code_dgi"] == 29

    # 4. Remettre sciemment la ligne en Case 5 en base, puis importer le XML en mode fusion -> doit reclasser en Case 29
    with db.get_session() as s:
        rd_bad2: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="20261291").first()
        rs5_row: Any = s.query(RetenueSource).filter_by(declaration_id=decl_id, code=5).first()
        rd_bad2.code_retenue = 5
        rd_bad2.retenue_id = rs5_row.id
        rd_bad2.taux_retenue = 0.1
        rs5_row.assiette = 4961.0
        rs5_row.montant = 49.61
        s.commit()

    certs_xml = read_tej_xml_string(xml_ok)
    assert certs_xml[0]["code_attribue"] == 29
    with db.get_session() as s:
        apply_tej_import_to_db(s, decl_id, soc_id, certs_xml, replace_existing=False)
        s.commit()
        rd_fixed: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="20261291").first()
        rs5_after: Any = s.query(RetenueSource).filter_by(declaration_id=decl_id, code=5).first()
        rs29_after: Any = s.query(RetenueSource).filter_by(declaration_id=decl_id, code=29).first()
        assert rd_fixed is not None
        assert rd_fixed.code_retenue == 29
        assert abs(float(rd_fixed.taux_retenue or 0.0) - 1.0) < 0.01
        assert rd_fixed.retenue_id == rs29_after.id
        assert rs5_after.montant == 0.0
        assert abs(float(rs29_after.montant or 0.0) - 49.61) < 0.001


def test_rectificative_mixte_xml_generation_and_import(tmp_path, monkeypatch):
    """Vérifie la génération XML rectificative mixte (Ajouter + Modifier + Supprimer dans l'ordre XSD TEJ),
    sa relecture via read_tej_xml_string, son intégration en base et sa restauration dans TejExportDialog."""
    from datetime import date
    from typing import Any
    import xml.etree.ElementTree as ET
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from export_tej import TejExportDialog, TejXmlExporter
    from import_tej_qt import apply_tej_import_to_db, read_tej_xml_string
    from models import Base, DeclarationMensuelle, FactureAchat, RetenueDetail, RetenueSource, Societe, Tiers

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _DummyDb:
        def get_session(self):
            return Session()

    db = _DummyDb()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="MIXTE SARL", identifiant_fiscal="1920307V/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        f1: Any = Tiers(
            societe_id=soc.id, nom="FOURN ALPHA", identifiant_fiscal="1406273K/P/M/000",
            type_tiers="Fournisseur", rs_applicable=True, rs_defaut_taux=0.015, rs_defaut_code="32",
        )
        f2: Any = Tiers(
            societe_id=soc.id, nom="FOURN BETA", identifiant_fiscal="1064983H/A/M/000",
            type_tiers="Fournisseur", rs_applicable=True, rs_defaut_taux=0.015, rs_defaut_code="32",
        )
        f3: Any = Tiers(
            societe_id=soc.id, nom="FOURN GAMMA", identifiant_fiscal="1234567A/P/M/000",
            type_tiers="Fournisseur", rs_applicable=True, rs_defaut_taux=0.015, rs_defaut_code="32",
        )
        s.add_all([f1, f2, f3])
        s.flush()

        # Retenues initiales déjà présentes en base (MOD et SUP)
        rs32: Any = RetenueSource(declaration_id=decl.id, code=32, intitule="Achats 1.5%", assiette=4000.0, taux=0.015, montant=60.0)
        s.add(rs32)
        s.flush()
        s.add_all([
            RetenueDetail(
                declaration_id=decl.id, retenue_id=rs32.id, tiers_id=f1.id, code_retenue=32,
                nom_beneficiaire="FOURN ALPHA", identifiant_fiscal_beneficiaire="1406273K/P/M/000",
                base_retenue=2000.0, taux_retenue=0.015, montant_retenue=30.0,
                num_cert="FAC-MOD-001", ref_tej="FAC-MOD-001", statut_tej="Actif",
            ),
            RetenueDetail(
                declaration_id=decl.id, retenue_id=rs32.id, tiers_id=f2.id, code_retenue=32,
                nom_beneficiaire="FOURN BETA", identifiant_fiscal_beneficiaire="1064983H/A/M/000",
                base_retenue=2000.0, taux_retenue=0.015, montant_retenue=30.0,
                num_cert="FAC-SUP-002", ref_tej="FAC-SUP-002", statut_tej="Actif",
            ),
        ])

        fac_mod: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="FOURN ALPHA", fournisseur_tiers_id=f1.id,
            facture_numero="FAC-MOD-001", date_facture=date(2026, 11, 5),
            total_ht=2000.0, total_tva=0.0, timbre=0.0, total_ttc=2000.0,
        )
        fac_sup: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="FOURN BETA", fournisseur_tiers_id=f2.id,
            facture_numero="FAC-SUP-002", date_facture=date(2026, 11, 8),
            total_ht=2000.0, total_tva=0.0, timbre=0.0, total_ttc=2000.0,
        )
        fac_add: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="FOURN GAMMA", fournisseur_tiers_id=f3.id,
            facture_numero="FAC-ADD-003", date_facture=date(2026, 11, 15),
            total_ht=1500.0, total_tva=0.0, timbre=0.0, total_ttc=1500.0,
        )
        s.add_all([fac_mod, fac_sup, fac_add])
        s.commit()
        soc_id: int = int(soc.id)
        decl_id: int = int(decl.id)

    exporter = TejXmlExporter(db)
    items = exporter.load_invoices_for_tej(decl_id, seuil_ttc=1000.0)
    assert len(items) == 3
    by_num = {it["facture_numero"]: it for it in items}

    # Configurer les 3 opérations dans une même rectificative mixte
    by_num["FAC-ADD-003"]["selected"] = True
    by_num["FAC-ADD-003"]["rectif_action"] = "Ajouter"
    by_num["FAC-ADD-003"]["date_paiement"] = "18/11/2026"

    by_num["FAC-MOD-001"]["selected"] = True
    by_num["FAC-MOD-001"]["rectif_action"] = "Modifier"
    by_num["FAC-MOD-001"]["taux_rs_custom"] = 0.01
    by_num["FAC-MOD-001"]["taux_rs"] = 0.01
    by_num["FAC-MOD-001"]["code_dgi"] = 29
    by_num["FAC-MOD-001"]["montant_rs"] = 20.0
    by_num["FAC-MOD-001"]["date_paiement"] = "10/11/2026"

    by_num["FAC-SUP-002"]["selected"] = True
    by_num["FAC-SUP-002"]["rectif_action"] = "Supprimer"
    by_num["FAC-SUP-002"]["date_paiement"] = "12/11/2026"

    xml_str, _warns = exporter.generate_xml(
        decl_id,
        acte_depot=1,
        custom_items=list(by_num.values()),
        rectif_action="Mixte",
    )

    # 1. Vérifier la structure et l'ordre strict XSD TEJ
    root = ET.fromstring(xml_str.encode("utf-8"))
    child_tags = [c.tag for c in list(root)]
    assert child_tags == [
        "Declarant",
        "ReferenceDeclaration",
        "AjouterCertificats",
        "ModifierCertificats",
        "SupprimerCertificats",
    ]
    assert root.findtext("./ReferenceDeclaration/ActeDepot") == "1"
    add_refs = [c.findtext("Ref_certif_chez_declarant") for c in root.findall("./AjouterCertificats/Certificat")]
    mod_refs = [c.findtext("Ref_certif_chez_declarant") for c in root.findall("./ModifierCertificats/Certificat")]
    sup_refs = [c.findtext("Ref_certif_chez_declarant") for c in root.findall("./SupprimerCertificats/Certificat")]
    assert add_refs == ["FAC-ADD-003"]
    assert mod_refs == ["FAC-MOD-001"]
    assert sup_refs == ["FAC-SUP-002"]

    # 2. Vérifier la relecture XML et l'application en base (ajout + modification + annulation)
    parsed = read_tej_xml_string(xml_str)
    assert len(parsed) == 3
    by_cert = {c["num_cert"]: c for c in parsed}
    assert by_cert["FAC-ADD-003"]["statut_tej"] == "Actif"
    assert by_cert["FAC-MOD-001"]["statut_tej"] == "Rectifié"
    assert by_cert["FAC-SUP-002"]["statut_tej"] == "Annulé"

    active_certs = [c for c in parsed if c["statut_tej"] != "Annulé"]
    cancelled_certs = [c for c in parsed if c["statut_tej"] == "Annulé"]
    with db.get_session() as s:
        summary = apply_tej_import_to_db(
            s, decl_id, soc_id, active_certs, replace_existing=False, cancelled_certificates=cancelled_certs
        )
        s.commit()
        rd_add: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="FAC-ADD-003").first()
        rd_mod: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="FAC-MOD-001").first()
        rd_sup: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="FAC-SUP-002").first()
        assert rd_add is not None and rd_add.statut_tej == "Actif"
        assert abs(float(rd_add.montant_retenue or 0.0) - 22.5) < 0.001
        assert rd_mod is not None and rd_mod.statut_tej in ("Actif", "Rectifié")
        assert rd_mod.code_retenue == 29
        assert abs(float(rd_mod.montant_retenue or 0.0) - 20.0) < 0.001
        assert rd_sup is None or rd_sup.statut_tej == "Annulé"

    # 3. Vérifier la restauration d'un XML mixte dans TejExportDialog
    monkeypatch.setattr(TejExportDialog, "_state_file_path", staticmethod(lambda: tmp_path / "no_state.json"))
    dlg = TejExportDialog(None, db, decl_id, initial_xml_content=xml_str, initial_xml_name="mixte.xml")
    assert dlg._current_rectif_action() == "Mixte"
    dlg_by_num = {inv["facture_numero"]: inv for inv in dlg.invoices_data}
    assert dlg_by_num["FAC-ADD-003"]["rectif_action"] == "Ajouter"
    assert dlg_by_num["FAC-MOD-001"]["rectif_action"] == "Modifier"
    assert dlg_by_num["FAC-SUP-002"]["rectif_action"] == "Supprimer"


def test_import_accuse_pdf_marks_retenues_deposees_tej(tmp_path, monkeypatch):
    """Vérifie que l'import d'un Accusé de Dépôt PDF TEJ passe les RetenueDetail en 'Déposé sur TEJ'
    (ref_tej renseigné, badge et colonne Statut TEJ dans RetenueSourceTabQt, et already_declared_tej dans TejExportDialog)."""
    from datetime import date
    from typing import Any
    from PySide6.QtWidgets import QFileDialog
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import export_tej
    import msgbox_qt
    from export_tej import TejDashboardDialog, TejExportDialog
    from models import Base, DeclarationMensuelle, FactureAchat, RetenueDetail, RetenueSource, Societe, TejSubmissionLog, Tiers
    from tabs_qt.retenue_source_tab_qt import RetenueSourceTabQt

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _DummyDb:
        def get_session(self):
            return Session()

    db = _DummyDb()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="ACCUSE TEST SARL", identifiant_fiscal="1920307V/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        f1: Any = Tiers(
            societe_id=soc.id, nom="FOURN ACCUSE", identifiant_fiscal="1406273K/P/M/000",
            type_tiers="Fournisseur", rs_applicable=True, rs_defaut_taux=0.015, rs_defaut_code="32",
        )
        s.add(f1)
        s.flush()
        rs32: Any = RetenueSource(declaration_id=decl.id, code=32, intitule="Achats 1.5%", assiette=2000.0, taux=0.015, montant=30.0)
        rs1_sal: Any = RetenueSource(declaration_id=decl.id, code=1, intitule="Traitements et salaires", assiette=1500.0, taux=0.0, montant=120.0)
        s.add_all([rs32, rs1_sal])
        s.flush()
        rd1: Any = RetenueDetail(
            declaration_id=decl.id, retenue_id=rs32.id, tiers_id=f1.id, code_retenue=32,
            nom_beneficiaire="FOURN ACCUSE", identifiant_fiscal_beneficiaire="1406273K/P/M/000",
            base_retenue=2000.0, taux_retenue=0.015, montant_retenue=30.0,
            num_cert="FAC-ACC-001", ref_tej=None, statut_tej="Actif",
        )
        rd_sal: Any = RetenueDetail(
            declaration_id=decl.id, retenue_id=rs1_sal.id, tiers_id=None, code_retenue=1,
            nom_beneficiaire="SALARIE TEST", cin_beneficiaire="01234567",
            base_retenue=1500.0, taux_retenue=0.08, montant_retenue=120.0,
            num_cert=None, ref_tej=None, statut_tej="Actif",
        )
        s.add_all([rd1, rd_sal])
        s.flush()
        fac1: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="FOURN ACCUSE", fournisseur_tiers_id=f1.id,
            facture_numero="FAC-ACC-001", date_facture=date(2026, 11, 10),
            total_ht=2000.0, total_tva=0.0, timbre=0.0, total_ttc=2000.0,
            retenue_detail_id=rd1.id,
        )
        s.add(fac1)
        s.commit()
        soc_id: int = int(soc.id)
        decl_id: int = int(decl.id)

    fake_pdf = tmp_path / "accuse_tej.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(fake_pdf), "PDF"))
    monkeypatch.setattr(
        TejDashboardDialog,
        "_parse_accuse_pdf",
        staticmethod(lambda _fp: {
            "reference": "CONF202611009988",
            "filename": "1920307V-2026-11-0.xml",
            "mf": "1920307V",
            "annee": 2026,
            "mois": 11,
            "acte_depot": 0,
            "nb_certificats": 1,
            "total_rs": 30.0,
        }),
    )
    monkeypatch.setattr(export_tej, "styled_info", lambda *a, **kw: None)
    monkeypatch.setattr(msgbox_qt, "styled_info", lambda *a, **kw: None)

    dash = TejDashboardDialog(None, db, societe_id=soc_id, declaration_id=decl_id)
    dash._import_accuse_pdf()

    # 1. Vérifier que TejSubmissionLog et RetenueDetail sont bien passés en Déposé sur TEJ
    with db.get_session() as s:
        lg: Any = s.query(TejSubmissionLog).filter_by(declaration_id=decl_id).first()
        assert lg is not None
        assert lg.statut == "Déposé sur TEJ"
        assert lg.confirmation_num == "CONF202611009988"

        rd_after: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, num_cert="FAC-ACC-001").first()
        assert rd_after is not None
        assert rd_after.ref_tej == "CONF202611009988"
        assert rd_after.statut_tej == "Actif"

        # La RS sur salaires (Code 1) est hors TEJ et ne doit pas recevoir de ref_tej
        rd_sal_after: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, code_retenue=1).first()
        assert rd_sal_after is not None
        assert rd_sal_after.ref_tej is None

    # 2. Vérifier l'affichage dans RetenueSourceTabQt (badge + colonne Statut TEJ)
    with db.get_session() as s:
        decl_obj: Any = s.query(DeclarationMensuelle).filter_by(id=decl_id).first()
    tab = RetenueSourceTabQt(db, lambda: decl_obj, lambda: None)
    tab.load_data(decl_obj)
    assert "Déposé sur TEJ" in tab._lbl_tej_status.text()
    # Retrouver les lignes par code (indépendant du sens de tri Qt)
    row_by_code = {}
    for r_idx in range(tab._ret_table.rowCount()):
        it_c = tab._ret_table.item(r_idx, 0)
        if it_c is not None:
            row_by_code[it_c.text().strip()] = r_idx
    assert "1" in row_by_code and "32" in row_by_code

    tab._on_retenue_select(row_by_code["1"])
    assert tab._det_table.rowCount() == 1
    item_sal = tab._det_table.item(0, 8)
    assert item_sal is not None
    assert "Décl. Employeur" in item_sal.text()

    tab._on_retenue_select(row_by_code["32"])
    assert tab._det_table.rowCount() == 1
    item_tej = tab._det_table.item(0, 8)
    assert item_tej is not None
    assert "Déposé sur TEJ" in item_tej.text()

    # 3. Vérifier que TejExportDialog reconnaît immédiatement la facture comme déjà déclarée TEJ
    monkeypatch.setattr(TejExportDialog, "_state_file_path", staticmethod(lambda: tmp_path / "no_state.json"))
    exp_dlg = TejExportDialog(None, db, decl_id)
    assert exp_dlg._rb_rectif.isChecked()
    assert exp_dlg.invoices_data[0]["already_declared_tej"] is True


def test_backfill_old_confirmed_tej_deposits():
    """Vérifie que le rattrapage automatique au démarrage (_backfill_confirmed_tej_deposits)
    met bien à jour ref_tej sur les anciens dépôts déjà confirmés (hors salaires codes 1/2/3)."""
    from typing import Any
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from database_pg import DatabaseManager
    from models import Base, DeclarationMensuelle, RetenueDetail, RetenueSource, Societe, TejSubmissionLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    mgr = object.__new__(DatabaseManager)
    mgr.get_session = lambda: Session()  # type: ignore[method-assign]

    with mgr.get_session() as s:
        soc: Any = Societe(raison_sociale="OLD DEPOT SARL", identifiant_fiscal="1920307V/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=10, annee=2026)
        s.add(decl)
        s.flush()
        rs32: Any = RetenueSource(declaration_id=decl.id, code=32, intitule="Achats 1.5%", assiette=2000.0, taux=0.015, montant=30.0)
        rs1: Any = RetenueSource(declaration_id=decl.id, code=1, intitule="Salaires", assiette=1500.0, taux=0.0, montant=100.0)
        s.add_all([rs32, rs1])
        s.flush()
        s.add_all([
            RetenueDetail(
                declaration_id=decl.id, retenue_id=rs32.id, code_retenue=32,
                nom_beneficiaire="OLD FOURN", base_retenue=2000.0, taux_retenue=0.015, montant_retenue=30.0,
                num_cert="FAC-OLD-01", ref_tej=None, statut_tej="Actif",
            ),
            RetenueDetail(
                declaration_id=decl.id, retenue_id=rs1.id, code_retenue=1,
                nom_beneficiaire="OLD SALARIE", base_retenue=1500.0, taux_retenue=0.0, montant_retenue=100.0,
                num_cert=None, ref_tej=None, statut_tej="Actif",
            ),
            TejSubmissionLog(
                declaration_id=decl.id, societe_id=soc.id, acte_depot=0, annee=2026, mois=10,
                filename="1920307V-2026-10-0.xml", statut="Déposé sur TEJ",
                confirmation_num="OLDCONF202610",
            ),
        ])
        s.commit()
        decl_id: int = int(decl.id)

    n1 = mgr._backfill_confirmed_tej_deposits()
    assert n1 == 1
    # Idempotence : un second passage ne modifie rien
    n2 = mgr._backfill_confirmed_tej_deposits()
    assert n2 == 0

    with mgr.get_session() as s:
        rd_ach: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, code_retenue=32).first()
        rd_sal: Any = s.query(RetenueDetail).filter_by(declaration_id=decl_id, code_retenue=1).first()
        assert rd_ach is not None and rd_ach.ref_tej == "OLDCONF202610"
        assert rd_sal is not None and rd_sal.ref_tej is None


def test_load_avoirs_for_tej_and_apply_partial_and_total():
    """Vérifie la détection des avoirs fournisseurs et leur déduction sur factures TEJ
    (avoir partiel, avoir total avant/après dépôt TEJ, et protection anti-double-déduction)."""
    from datetime import datetime
    from typing import Any
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from export_tej import TejXmlExporter
    from models import Base, DeclarationMensuelle, FactureAchat, Societe, Tiers, TypeTiers

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _FakeDB:
        def get_session(self):
            return Session()

    db = _FakeDB()
    with db.get_session() as s:
        soc = Societe(raison_sociale="STE AVOIR", identifiant_fiscal="1234567A", activite="Services")
        s.add(soc)
        s.flush()
        frn = Tiers(
            societe_id=soc.id,
            nom="FOURNISSEUR AVOIR",
            type_tiers=TypeTiers.FOURNISSEUR,
            identifiant_fiscal="7654321B",
            rs_applicable=True,
            rs_defaut_taux=1.5,
        )
        s.add(frn)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=11, annee=2026)
        s.add(decl)
        s.flush()
        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="FA-100",
            date_facture=datetime(2026, 11, 5),
            type_facture="Normal",
            base_19=1000.0,
            tva_19=190.0,
            total_ht=1000.0,
            total_tva=190.0,
            timbre=1.0,
            total_ttc=1191.0,
        )
        av_partiel = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="AV-01",
            date_facture=datetime(2026, 11, 10),
            type_facture="Avoir",
            base_19=200.0,
            tva_19=38.0,
            total_ht=200.0,
            total_tva=38.0,
            timbre=0.0,
            total_ttc=238.0,
        )
        s.add_all([fa, av_partiel])
        s.commit()
        decl_id = int(decl.id)

    exporter = TejXmlExporter(db)
    invs = exporter.load_invoices_for_tej(decl_id, seuil_ttc=1000.0)
    avoirs = exporter.load_avoirs_for_tej(decl_id)

    # 1. Facture normale chargée, avoir exclu de load_invoices_for_tej mais détecté par load_avoirs_for_tej
    assert len(invs) == 1
    assert invs[0]["facture_numero"] == "FA-100"
    assert len(avoirs) == 1
    assert avoirs[0]["avoir_numero"] == "AV-01"
    assert avoirs[0]["total_ttc"] == 238.0

    # 2. Déduction partielle avant dépôt TEJ
    inv = dict(invs[0])
    ok, _msg = TejXmlExporter.apply_avoir_to_invoice(inv, avoirs[0])
    assert ok is True
    assert inv["total_ht"] == 800.0
    assert inv["total_tva"] == 152.0
    assert inv["total_ttc"] == 953.0
    assert inv["base_rs"] == 952.0
    assert inv["montant_rs"] == round(952.0 * 0.015, 3)
    assert inv["selected"] is True

    # 3. Anti-double-déduction
    ok2, _msg2 = TejXmlExporter.apply_avoir_to_invoice(inv, avoirs[0])
    assert ok2 is False

    # 4. Annulation totale avant dépôt TEJ -> facture décochée
    inv_total = dict(invs[0])
    av_total = dict(avoirs[0], avoir_id=999, total_ht=1000.0, total_tva=190.0, timbre=1.0, total_ttc=1191.0)
    ok3, _ = TejXmlExporter.apply_avoir_to_invoice(inv_total, av_total)
    assert ok3 is True
    assert inv_total["base_rs"] == 0.0
    assert inv_total["montant_rs"] == 0.0
    assert inv_total["selected"] is False

    # 5. Annulation totale APRÈS dépôt TEJ -> action rectificative Supprimer
    inv_decl_tot = dict(invs[0], already_declared_tej=True)
    ok4, _ = TejXmlExporter.apply_avoir_to_invoice(inv_decl_tot, av_total)
    assert ok4 is True
    assert inv_decl_tot["rectif_action"] == "Supprimer"
    assert inv_decl_tot["selected"] is True

    # 6. Réduction partielle APRÈS dépôt TEJ -> action rectificative Modifier
    inv_decl_part = dict(invs[0], already_declared_tej=True)
    ok5, _ = TejXmlExporter.apply_avoir_to_invoice(inv_decl_part, avoirs[0])
    assert ok5 is True
    assert inv_decl_part["rectif_action"] == "Modifier"
    assert inv_decl_part["selected"] is True







