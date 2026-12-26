"""
Tests unitaires pour societe_backup_manager.py
Vérifie la sauvegarde complète et la restauration avec prise en compte du moteur DB (SQLite/PostgreSQL)
et vérification d'existence préalable.
"""
import pytest
import os
import sys
import tempfile
import json
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parent.parent))

from database_pg import DatabaseManager
from models import (
    Base, Societe, DeclarationMensuelle, Tiers, TVA, TFP, FOPROLOS,
    FactureVente, FactureAchat, TaxesMunicipales, RetenueSource, RetenueDetail,
    StatutDeclaration
)
from societe_backup_manager import (
    export_societe_complete,
    inspect_societe_backup,
    check_societe_exists,
    restore_societe_complete
)

@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = DatabaseManager(db_path=path, db_type="sqlite")
    # Création d'une société de test avec données riches
    sess = db.get_session()
    assert sess is not None
    with sess as session:
        soc = Societe(
            raison_sociale="STE TEST SAUVEGARDE",
            identifiant_fiscal="1234567A",
            identifiant_tva="1234567/A/M/000",
            adresse="Tunis",
            ville="Tunis",
            code_postal="1000",
            activite="Services Informatiques"
        )
        session.add(soc)
        session.flush()

        t1 = Tiers(
            societe_id=soc.id,
            type_tiers="Client",
            nom="CLIENT ABC",
            identifiant_fiscal="9876543B"
        )
        t2 = Tiers(
            societe_id=soc.id,
            type_tiers="Fournisseur",
            nom="FOURNISSEUR XYZ",
            identifiant_fiscal="5554443C"
        )
        session.add_all([t1, t2])
        session.flush()

        decl = DeclarationMensuelle(
            societe_id=soc.id,
            annee=2026,
            mois=1,
            statut=StatutDeclaration.BROUILLON,
            tax_selection="tva,tfp,foprolos,tcl"
        )
        session.add(decl)
        session.flush()

        tva = TVA(declaration_id=decl.id, total_tva_collectee=190.0, total_tva_deductible=50.0, tva_a_payer=140.0)
        tfp = TFP(declaration_id=decl.id, base_imposition=1000.0, taxe_due=20.0, reste_a_payer=20.0)
        fop = FOPROLOS(declaration_id=decl.id, base_contribution=1000.0, contribution_due=10.0)
        mun = TaxesMunicipales(declaration_id=decl.id, tcl_base=10000.0, tcl_taux=0.002, tcl_restant_du=20.0)
        session.add_all([tva, tfp, fop, mun])

        fv = FactureVente(
            societe_id=soc.id,
            declaration_id=decl.id,
            client="CLIENT ABC",
            client_tiers_id=t1.id,
            facture_numero="V2026-001",
            total_ht=1000.0,
            total_tva=190.0,
            timbre=1.0,
            total_ttc=1191.0
        )
        fa = FactureAchat(
            societe_id=soc.id,
            declaration_id=decl.id,
            fournisseur="FOURNISSEUR XYZ",
            fournisseur_tiers_id=t2.id,
            facture_numero="F2026-099",
            total_ht=500.0,
            total_tva=50.0,
            timbre=1.0,
            total_ttc=551.0
        )
        session.add_all([fv, fa])
        session.commit()
        soc_id = soc.id

    yield db, soc_id, path

    try:
        os.remove(path)
    except Exception:
        pass


def test_export_and_inspect_backup(temp_db):
    db, soc_id, _ = temp_db
    fd, backup_file = tempfile.mkstemp(suffix=".gdbackup")
    os.close(fd)
    try:
        res = export_societe_complete(db, soc_id, backup_file)
        assert res["success"] is True
        assert res["identifiant_fiscal"] == "1234567A"
        assert res["stats"]["declarations"] == 1
        assert res["stats"]["factures_vente"] == 1
        assert res["stats"]["factures_achat"] == 1
        assert res["stats"]["tiers"] == 2

        # Inspect
        from societe_backup_manager import BACKUP_SCHEMA_VERSION
        info = inspect_societe_backup(backup_file)
        assert info["schema_version"] == BACKUP_SCHEMA_VERSION
        assert info["identifiant_fiscal"] == "1234567A"
        assert info["stats"]["declarations"] == 1
        assert info["stats"]["tiers"] == 2
    finally:
        if os.path.exists(backup_file):
            os.remove(backup_file)


def test_check_societe_exists(temp_db):
    db, _, _ = temp_db
    exists = check_societe_exists(db, "1234567A")
    assert exists is not None
    assert exists["raison_sociale"] == "STE TEST SAUVEGARDE"

    not_exists = check_societe_exists(db, "INCONNU999")
    assert not_exists is None


def test_restore_replace(temp_db):
    db, soc_id, _ = temp_db
    fd, backup_file = tempfile.mkstemp(suffix=".gdbackup")
    os.close(fd)
    try:
        export_societe_complete(db, soc_id, backup_file)
        info = inspect_societe_backup(backup_file)

        # Modifier la raison sociale dans le fichier de sauvegarde pour tester le remplacement
        raw = info["raw_data"]
        raw["societe"]["raison_sociale"] = "STE TEST REMPLACEE"

        res = restore_societe_complete(db, raw, mode="replace")
        assert res["success"] is True
        assert res["mode"] == "replace"

        with db.get_session() as session:
            s = session.query(Societe).filter_by(identifiant_fiscal="1234567A").first()
            assert s is not None
            assert s.raison_sociale == "STE TEST REMPLACEE"
            decls = session.query(DeclarationMensuelle).filter_by(societe_id=s.id).all()
            assert len(decls) == 1
            fvs = session.query(FactureVente).filter_by(societe_id=s.id).all()
            assert len(fvs) == 1
            assert fvs[0].facture_numero == "V2026-001"
    finally:
        if os.path.exists(backup_file):
            os.remove(backup_file)


def test_restore_copy(temp_db):
    db, soc_id, _ = temp_db
    fd, backup_file = tempfile.mkstemp(suffix=".gdbackup")
    os.close(fd)
    try:
        export_societe_complete(db, soc_id, backup_file)
        info = inspect_societe_backup(backup_file)

        # Restaurer comme copie
        res = restore_societe_complete(
            db,
            info["raw_data"],
            mode="copy",
            copy_mf="1234567A_COPIE",
            copy_nom="STE TEST (COPIE)"
        )
        assert res["success"] is True
        assert res["identifiant_fiscal"] == "1234567A_COPIE"

        with db.get_session() as session:
            # L'original existe toujours
            s_orig = session.query(Societe).filter_by(identifiant_fiscal="1234567A").first()
            assert s_orig is not None
            # La copie existe avec ses propres déclarations et factures
            s_copie = session.query(Societe).filter_by(identifiant_fiscal="1234567A_COPIE").first()
            assert s_copie is not None
            assert s_copie.raison_sociale == "STE TEST (COPIE)"
            assert s_copie.id != s_orig.id

            decls = session.query(DeclarationMensuelle).filter_by(societe_id=s_copie.id).all()
            assert len(decls) == 1
            fvs = session.query(FactureVente).filter_by(societe_id=s_copie.id).all()
            assert len(fvs) == 1
            # Les tiers sont bien reliés à la nouvelle société (directement ou via societes_associees)
            tiers = session.query(Tiers).filter(
                (Tiers.societe_id == s_copie.id) | (Tiers.societes_associees.any(id=s_copie.id))
            ).all()
            assert len(tiers) == 2
            assert fvs[0].client_tiers_id in [t.id for t in tiers]
    finally:
        if os.path.exists(backup_file):
            os.remove(backup_file)
