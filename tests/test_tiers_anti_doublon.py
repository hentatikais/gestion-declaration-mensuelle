"""Vérifie qu'aucun doublon de Tiers n'est créé lorsqu'un tiers existe déjà dans un AUTRE dossier."""
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Base,
    DeclarationMensuelle,
    Societe,
    Tiers,
    associate_tiers_to_societe,
    find_existing_tiers,
)


def _make_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_find_existing_tiers_cross_dossier_by_mf_cin_nom():
    s = _make_session()
    soc_a: Any = Societe(raison_sociale="DOSSIER A", identifiant_fiscal="1111111A/A/M/000")
    soc_b: Any = Societe(raison_sociale="DOSSIER B", identifiant_fiscal="2222222B/A/M/000")
    s.add_all([soc_a, soc_b])
    s.flush()
    t: Any = Tiers(
        societe_id=soc_a.id,
        nom="Wissem Bouhlel",
        identifiant_fiscal="0716676T",
        cin="05300418",
        type_tiers="Fournisseur",
    )
    s.add(t)
    s.commit()

    assert find_existing_tiers(s, mf="0716676T/A/P/000").id == t.id
    assert find_existing_tiers(s, cin="5300418").id == t.id
    assert find_existing_tiers(s, nom="WISSEM  BOUHLEL").id == t.id
    # Homonyme portant un autre CIN : ne doit pas être fusionné
    assert find_existing_tiers(s, nom="Wissem Bouhlel", cin="09999999") is None

    associate_tiers_to_societe(s, t, soc_b.id)
    s.commit()
    assoc_ids = {so.id for so in t.societes_associees}
    assert {soc_a.id, soc_b.id} <= assoc_ids
    s.close()


def test_import_tej_does_not_duplicate_tiers_from_other_dossier():
    from import_tej_qt import apply_tej_import_to_db

    s = _make_session()
    soc_a: Any = Societe(raison_sociale="DOSSIER A", identifiant_fiscal="1111111A/A/M/000")
    soc_b: Any = Societe(raison_sociale="DOSSIER B", identifiant_fiscal="2222222B/A/M/000")
    s.add_all([soc_a, soc_b])
    s.flush()
    t: Any = Tiers(
        societe_id=soc_a.id,
        nom="STE VICTORIA",
        identifiant_fiscal="1064983H/B/M/000",
        type_tiers="Fournisseur",
        rs_applicable=True,
        rs_defaut_taux=1.0,
        rs_defaut_code=29,
    )
    s.add(t)
    decl_b: Any = DeclarationMensuelle(societe_id=soc_b.id, mois=11, annee=2026)
    s.add(decl_b)
    s.commit()
    nb_before = s.query(Tiers).count()

    cert = {
        "num_cert": "20261291",
        "ref_cert": "20261291",
        "statut_tej": "Actif",
        "benef_nom": "STE VICTORIA",
        "benef_id": "1064983H",
        "type_id": "PM",
        "base_ttc": 4961.0,
        "montant_rs": 49.61,
        "taux_calcule": 0.01,
        "code_attribue": 29,
        "mois": 11,
        "annee": 2026,
        "date_str": "29/11/2026",
        "date_creation_str": "29/11/2026",
        "date_paiement_str": "29/11/2026",
    }
    apply_tej_import_to_db(s, int(decl_b.id), int(soc_b.id), [cert], replace_existing=False)
    s.commit()

    assert s.query(Tiers).count() == nb_before
    s.refresh(t)
    assert soc_b.id in {so.id for so in t.societes_associees}
    s.close()


def test_import_tej_leading_zero_mf_cin_and_legal_prefix_and_homonym_guard():
    """Vérifie :
    1) MF sans zéro initial (716676T) retrouve 0716676T/A/P/000 sans doublon ;
    2) CIN sans zéro initial (5300418) retrouve 05300418 sans doublon ;
    3) Variante juridique (SOCIETE FRIKHA GROS SARL vs STE FRIKHA GROS) sans doublon ;
    4) Deux homonymes avec MF différents ne sont PAS fusionnés à tort.
    """
    from import_tej_qt import apply_tej_import_to_db

    s = _make_session()
    soc_a: Any = Societe(raison_sociale="DOSSIER A", identifiant_fiscal="1111111A/A/M/000")
    soc_b: Any = Societe(raison_sociale="DOSSIER B", identifiant_fiscal="2222222B/A/M/000")
    s.add_all([soc_a, soc_b])
    s.flush()

    t_zero_mf: Any = Tiers(
        societe_id=soc_a.id,
        nom="FOURN ZERO MF",
        identifiant_fiscal="0716676T/A/P/000",
        type_tiers="Fournisseur",
    )
    t_zero_cin: Any = Tiers(
        societe_id=soc_a.id,
        nom="BAILLEUR ZERO CIN",
        cin="05300418",
        type_tiers="Fournisseur",
    )
    t_ste: Any = Tiers(
        societe_id=soc_a.id,
        nom="STE FRIKHA GROS",
        identifiant_fiscal=None,
        type_tiers="Fournisseur",
    )
    t_homo: Any = Tiers(
        societe_id=soc_b.id,
        nom="STE SANCO",
        identifiant_fiscal="0032124P/A/M/000",
        type_tiers="Fournisseur",
    )
    s.add_all([t_zero_mf, t_zero_cin, t_ste, t_homo])
    decl_b: Any = DeclarationMensuelle(societe_id=soc_b.id, mois=11, annee=2026)
    s.add(decl_b)
    s.commit()

    def _cert(num, nom, ident, type_id):
        return {
            "num_cert": num,
            "ref_cert": num,
            "statut_tej": "Actif",
            "benef_nom": nom,
            "benef_id": ident,
            "type_id": type_id,
            "base_ttc": 2000.0,
            "montant_rs": 20.0,
            "taux_calcule": 0.01,
            "code_attribue": 29,
            "mois": 11,
            "annee": 2026,
            "date_str": "20/11/2026",
            "date_creation_str": "20/11/2026",
            "date_paiement_str": "20/11/2026",
        }

    certs = [
        _cert("C-01", "FOURN ZERO MF", "716676T", "PM"),
        _cert("C-02", "BAILLEUR ZERO CIN", "5300418", "CIN"),
        _cert("C-03", "SOCIETE FRIKHA GROS SARL", "1564560V", "PM"),
        _cert("C-04", "SOCIETE SANCO", "0032134P", "PM"),  # MF différent -> doit créer un tiers distinct
    ]
    apply_tej_import_to_db(s, int(decl_b.id), int(soc_b.id), certs, replace_existing=False)
    s.commit()

    # Seul C-04 (MF différent) doit créer un nouveau Tiers (4 -> 5)
    assert s.query(Tiers).count() == 5
    s.refresh(t_zero_mf)
    s.refresh(t_zero_cin)
    s.refresh(t_ste)
    assert soc_b.id in {so.id for so in t_zero_mf.societes_associees}
    assert soc_b.id in {so.id for so in t_zero_cin.societes_associees}
    assert soc_b.id in {so.id for so in t_ste.societes_associees}
    assert t_ste.identifiant_fiscal == "1564560V"
    s.close()

