# -*- coding: utf-8 -*-
"""Tests unitaires pour la synchronisation/MAJ des tiers depuis un fichier bénéficiaires TEJ."""
import os
from datetime import date
from typing import Any
import pytest

from database_pg import DatabaseManager
from models import Societe, Tiers, TypeTiers
from tiers_dialogs_qt import sync_tiers_from_tej_csv_file


SAMPLE_TEJ_CSV = '''Identifiant,Type identifiant,Activité,Nom / Raison Social,Pays,Numéro de téléphone,Resident,Email,Adresse,Date de naissance,Date création
0504974Z,Matricule fiscal,JARDINAGE&AMENAGEMENT ESPACES,STE FLORALIES ,Tunisie,0,Oui,neant@neant.tn,008 GUINEE BELVEDERE 1002,--,19-11-2026
1709529Y,Matricule fiscal,VTE GROS PDTS DIVERS,STE TUNISIENNE DE CO  MMERCE ET INNOVATIO,Tunisie,28804464,Oui,sayedzeiri1978@gmail.com,0 000 TAIEB MHIRI Sahline 5012,--,19-11-2026
00028675,Carte d'identité nationale,,مبروك سلامه,Tunisie,98221208,Oui,neant@neant.tn, ROUTE DE SEBIBA ROHIA 0,29-04-1946,24-02-2026
0148158L,Matricule fiscal,CCE PDUITS DE QUINCAILLERIE,"CHAABANE MOHSEN EQPT CHAABENE MOHSEN""ECM""",Tunisie,52516019,Oui,contact@ecm.com.tn,"000 RTE TENIOUR K1,5  S3 SFAX 3002",--,18-06-2026
'''


def test_sync_tiers_from_tej_csv_update_and_create(tmp_path):
    db_file = str(tmp_path / "test_tej_tiers.db")
    csv_file = str(tmp_path / "beneficiaires_tej.csv")
    with open(csv_file, "w", encoding="utf-8-sig", newline="") as f:
        f.write(SAMPLE_TEJ_CSV)

    db = DatabaseManager(db_path=db_file, db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE TEST", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()

    # Tiers existant avec MF complet (ne doit pas être raccourci) mais sans téléphone/email/adresse
    t_existing_mf = Tiers(
        societe_id=soc.id,
        type_tiers=TypeTiers.FOURNISSEUR,
        nom="STE TUNISIENNE DE COMMERCE",
        identifiant_fiscal="1709529Y/A/M/000",
    )
    # Tiers existant par CIN sans zéro initial et sans date de naissance
    t_existing_cin = Tiers(
        societe_id=soc.id,
        type_tiers=TypeTiers.FOURNISSEUR,
        nom="MABROUK SALAMA",
        cin="28675",
    )
    # Tiers existant par nom seul (sans MF)
    t_existing_name = Tiers(
        societe_id=soc.id,
        type_tiers=TypeTiers.FOURNISSEUR,
        nom="FLORALIES",
    )
    session.add_all([t_existing_mf, t_existing_cin, t_existing_name])
    session.commit()
    soc_id_raw: Any = soc.id
    soc_id: int = int(soc_id_raw)
    t_mf_id, t_cin_id, t_name_id = t_existing_mf.id, t_existing_cin.id, t_existing_name.id
    session.close()

    # Passe 1 : mise à jour uniquement des existants (create_missing=False)
    res1 = sync_tiers_from_tej_csv_file(
        db, csv_file, societe_id=soc_id, create_missing=False, overwrite_existing=False
    )
    assert res1["total_rows"] == 4
    assert res1["updated"] == 2  # t_existing_mf (match MF) + t_existing_name (match nom STE FLORALIES -> FLORALIES)
    assert res1["created"] == 0

    session = db.get_session()
    assert session is not None
    t_mf = session.get(Tiers, t_mf_id)
    assert t_mf is not None
    assert t_mf.identifiant_fiscal == "1709529Y/A/M/000"  # MF complet préservé !
    assert t_mf.telephone == "28804464"
    assert t_mf.email == "sayedzeiri1978@gmail.com"
    assert "Sahline 5012" in (t_mf.adresse or "")
    assert "VTE GROS PDTS DIVERS" in (t_mf.notes or "")

    t_fl = session.get(Tiers, t_name_id)
    assert t_fl is not None
    assert t_fl.identifiant_fiscal == "0504974Z"
    assert t_fl.telephone is None  # "0" ignoré !
    assert t_fl.email is None      # "neant@neant.tn" ignoré !
    assert "BELVEDERE 1002" in (t_fl.adresse or "")
    session.close()

    # Passe 2 : avec create_missing=True (doit créer les 2 manquants dont le CIN 00028675 et 0148158L sans dupliquer les 2 déjà à jour)
    res2 = sync_tiers_from_tej_csv_file(
        db, csv_file, societe_id=soc_id, create_missing=True, overwrite_existing=False
    )
    assert res2["created"] == 2
    assert res2["updated"] == 0
    assert res2["unchanged"] == 2

    session = db.get_session()
    assert session is not None
    t_pp = session.query(Tiers).filter_by(cin="00028675").first()
    assert t_pp is not None
    assert t_pp.type_personne == "PP"
    assert t_pp.date_naissance == date(1946, 4, 29)
    assert t_pp.telephone == "98221208"
    assert t_pp.email is None  # neant@neant.tn ignoré
    session.close()
