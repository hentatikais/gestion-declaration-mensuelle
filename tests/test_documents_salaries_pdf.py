# -*- coding: utf-8 -*-
"""Tests unitaires pour les formulaires officiels salariés (IRPP, CNSS N45 FR/AR, AT 18, P 02)."""
from __future__ import annotations

import os
import sys
from datetime import date

import fitz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from documents_salaries_pdf import (
    _split_cnss_affiliation,
    _split_mf_tunisie,
    generer_attestation_salaires_cnss_pdf,
    generer_certificat_retenue_irpp_pdf,
    generer_declaration_recrutement_pdf,
    generer_demande_immatriculation_cnss_pdf,
    generer_lot_certificats_irpp_pdf,
)


def _inspect_pdf(pdf_path: str) -> tuple[int, float, float, str]:
    doc = fitz.open(pdf_path)
    try:
        pages = len(doc)
        rect = doc[0].rect
        text = "\n".join(page.get_text() for page in doc)
        return pages, rect.width, rect.height, text
    finally:
        doc.close()


def test_split_helpers():
    assert _split_mf_tunisie("1917557M/A/M/000") == ("1917557", "M", "A", "M", "000")
    assert _split_cnss_affiliation("123456-78", main_len=6) == ("123456", "78")
    assert _split_cnss_affiliation("00123456-78", main_len=8) == ("00123456", "78")


def test_certificat_retenue_irpp_pdf(tmp_path):
    pdf = str(tmp_path / "certificat_irpp.pdf")
    data = {
        "annee": 2026,
        "num_certificat": "IRPP-2026-001",
        "employeur_nom": "MEUBLES CINQ ETOILES SARL",
        "employeur_mf": "1917557M/A/M/000",
        "employeur_cnss": "123456-78",
        "salarie_nom": "BEN SALAH Ahmed",
        "salarie_cin": "08123456",
        "salarie_date_naissance": date(1990, 5, 14),
        "salaire_brut": 24000.0,
        "retenue_cnss": 2323.2,
        "salaire_imposable": 21676.8,
        "rs_irpp": 2450.5,
        "css_salarie": 108.384,
        "net_a_payer": 19117.916,
        "nb_mois": 12,
    }
    generer_certificat_retenue_irpp_pdf(pdf, data)
    pages, w, h, txt = _inspect_pdf(pdf)
    assert pages == 1 and h > w
    assert "CERTIFICAT DE RETENUE" in txt
    assert "Article 55" in txt
    assert "BEN SALAH Ahmed" in txt


def test_lot_certificats_irpp_pdf(tmp_path):
    pdf = str(tmp_path / "lot_irpp.pdf")
    items = [
        {"annee": 2026, "employeur_nom": "STE TEST", "salarie_nom": "SALARIE 1", "salaire_brut": 12000.0, "rs_irpp": 500.0},
        {"annee": 2026, "employeur_nom": "STE TEST", "salarie_nom": "SALARIE 2", "salaire_brut": 18000.0, "rs_irpp": 1200.0},
    ]
    generer_lot_certificats_irpp_pdf(pdf, items)
    pages, _, _, txt = _inspect_pdf(pdf)
    assert pages == 2
    assert "SALARIE 1" in txt and "SALARIE 2" in txt


def test_cnss_n45_fr_and_ar(tmp_path):
    data = {
        "regime_cnss": "non_agricole",
        "employeur_nom": "MEUBLES CINQ ETOILES SARL",
        "employeur_cnss": "123456-78",
        "employeur_adresse": "Avenue Habib Bourguiba, Sfax",
        "employeur_tel": "74123456",
        "representant_legal": "M. HENTATI",
        "qualite_representant": "Gérant",
        "nom": "TRABELSI",
        "prenom": "Mohamed",
        "nom_pere": "Ali",
        "prenom_grand_pere": "Salah",
        "nom_mere": "BEN AMOR",
        "prenom_mere": "Fatma",
        "sexe": "Masculin",
        "nationalite": "Tunisienne",
        "date_naissance": "15/03/1995",
        "lieu_naissance": "Sfax",
        "etat_civil": "Marié(e)",
        "cin": "11223344",
        "cin_delivrance": "10/06/2018",
        "adresse": "Route Gremda, Sfax",
        "code_postal": "3000",
        "telephone": "22112233",
        "date_entree": "01/11/2026",
        "poste": "Menuisier",
    }
    pdf_fr = str(tmp_path / "cnss_n45_fr.pdf")
    generer_demande_immatriculation_cnss_pdf(pdf_fr, data, langue="fr")
    pages, w, h, txt = _inspect_pdf(pdf_fr)
    assert pages == 1 and h > w
    assert "DEMANDE D'IMMATRICULATION" in txt
    assert "N45" in txt
    assert "Salarié dans le secteur non agricole" in txt
    assert "TRABELSI" in txt
    assert "Pièces à fournir" in txt

    pdf_ar = str(tmp_path / "cnss_n45_ar.pdf")
    generer_demande_immatriculation_cnss_pdf(pdf_ar, data, langue="ar")
    pages_ar, _, _, txt_ar = _inspect_pdf(pdf_ar)
    assert pages_ar == 1
    assert "N45" in txt_ar
    assert "TRABELSI" in txt_ar


def test_cnss_at18_landscape(tmp_path):
    pdf = str(tmp_path / "cnss_at18.pdf")
    data = {
        "employeur_nom": "MEUBLES CINQ ETOILES SARL",
        "employeur_cnss": "00123456-78",
        "employeur_adresse": "Avenue Habib Bourguiba, Sfax",
        "employeur_cp": "3000",
        "employeur_tel": "74123456",
        "representant_legal": "M. HENTATI",
        "qualite_representant": "Gérant",
        "employes": [
            {
                "identite": "TRABELSI Mohamed",
                "sexe": "M",
                "date_naissance": "15/03/1995",
                "cin": "11223344",
                "matricule_cnss": "",
                "adresse": "Sfax",
                "date_recrutement": "01/11/2026",
                "statut_prof": "Permanent",
                "salaire_montant": 1200.0,
                "salaire_par": "Mois",
            },
            {
                "identite": "BEN ALI Sarra",
                "sexe": "F",
                "date_naissance": "20/07/1998",
                "cin": "09876543",
                "matricule_cnss": "87654321-09",
                "adresse": "Sfax",
                "date_recrutement": "02/11/2026",
                "statut_prof": "Contractuel",
                "salaire_montant": 1450.0,
                "salaire_par": "Mois",
            },
        ],
    }
    generer_declaration_recrutement_pdf(pdf, data)
    pages, w, h, txt = _inspect_pdf(pdf)
    assert pages == 1
    assert w > h  # A4 Paysage
    assert "DECLARATION DE RECRUTEMENT DE NOUVEAUX EMPLOYES" in txt
    assert "94-28" in txt
    assert "48 heures" in txt
    assert "AT 18" in txt
    assert "TRABELSI Mohamed" in txt
    assert "BEN ALI Sarra" in txt

    # Vérifier la pagination multi-pages AT 18 au-delà de 5 employés (7 employés → 2 pages)
    pdf_multi = str(tmp_path / "cnss_at18_multi.pdf")
    data_multi = dict(data)
    data_multi["employes"] = [
        {
            "identite": f"EMPLOYE NUM {i}",
            "sexe": "M",
            "date_naissance": "01/01/1995",
            "cin": f"0800000{i}",
            "date_recrutement": "01/11/2026",
            "statut_prof": "Permanent",
            "salaire_montant": 1000.0 + i * 50,
            "salaire_par": "Mois",
        }
        for i in range(1, 8)
    ]
    generer_declaration_recrutement_pdf(pdf_multi, data_multi)
    p_m, w_m, h_m, txt_m = _inspect_pdf(pdf_multi)
    assert p_m == 2 and w_m > h_m
    assert "EMPLOYE NUM 1" in txt_m and "EMPLOYE NUM 7" in txt_m


def test_cnss_p02_attestation_salaires(tmp_path):
    pdf = str(tmp_path / "cnss_p02.pdf")
    data = {
        "employeur_nom": "MEUBLES CINQ ETOILES SARL",
        "employeur_cnss": "123456-78",
        "salarie_nom": "BEN SALAH Ahmed",
        "salarie_cnss": "12345678-90",
        "date_debut": "01/01/2026",
        "date_fin": "31/12/2026",
        "trimestres": [
            {"trimestre_label": "T1 / 2026", "page": "1", "ligne": "3", "identite": "BEN SALAH Ahmed", "salaire_brut": 6000.0},
            {"trimestre_label": "T2 / 2026", "page": "1", "ligne": "3", "identite": "BEN SALAH Ahmed", "salaire_brut": 6000.0},
        ],
    }
    generer_attestation_salaires_cnss_pdf(pdf, data)
    pages, w, h, txt = _inspect_pdf(pdf)
    assert pages == 1 and h > w
    assert "P 02" in txt
    assert "T1 / 2026" in txt
    assert "6 000.000 DT" in txt
