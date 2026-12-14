# -*- coding: utf-8 -*-
"""Tests unitaires pour la Déclaration Employeur Annuelle (dec_employeur_pdf.py)."""
from __future__ import annotations

import os
import sys
from typing import cast

import fitz
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import Base, DeclarationMensuelle, PaieMensuelle, RetenueDetail, RetenueSource, Societe
from dec_employeur_pdf import (
    DecEmployeurPDF,
    TEMPLATE_PATH,
    charger_declaration_employeur_annuelle,
    exporter_support_magnetique_dgi,
    generer_rapport_declaration_employeur_pdf,
)


class _FakeDB:
    def __init__(self, Session):
        self._Session = Session

    def get_session(self):
        return self._Session()


def _make_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    soc = Societe(
        raison_sociale="STE TEST EMPLOYEUR",
        identifiant_fiscal="1917557M/A/M/000",
        affiliation_cnss="123456-78",
        adresse="Avenue Habib Bourguiba, Sfax",
        code_postal="3000",
        ville="Sfax",
    )
    session.add(soc)
    session.flush()
    soc_id = cast(int, soc.id)

    for m in (1, 2):
        decl = DeclarationMensuelle(societe_id=soc_id, annee=2026, mois=m)
        session.add(decl)
        session.flush()
        d_id = cast(int, decl.id)

        # Paie mensuelle (1 salarié sur 2 mois)
        session.add(PaieMensuelle(
            declaration_id=d_id, societe_id=soc_id, annee=2026, mois=m,
            salarie_nom="BEN SALAH Ahmed", cin="08123456", matricule_cnss="12345678-90",
            salaire_brut=2000.0, retenue_cnss=193.6, salaire_imposable=1806.4,
            rs_irpp=200.0, css_salarie=9.0, net_a_payer=1597.4,
        ))

        # RS Code 1 (IRPP) & Code 3 (CSS)
        session.add(RetenueSource(declaration_id=d_id, code=1, intitule="IRPP Salaires", assiette=1806.4, taux=0.0, montant=200.0))
        session.add(RetenueSource(declaration_id=d_id, code=3, intitule="CSS Salaires", assiette=1806.4, taux=0.005, montant=9.0))

        # RS Code 29 (Achats >= 1000 DT) — même fournisseur sur les 2 mois + 1 ligne annulée
        rs29 = RetenueSource(declaration_id=d_id, code=29, intitule="Achats >= 1000 DT", assiette=5000.0, taux=0.01, montant=50.0)
        session.add(rs29)
        session.flush()
        session.add(RetenueDetail(
            retenue_id=cast(int, rs29.id), declaration_id=d_id,
            nom_beneficiaire="FOURNISSEUR ALPHA", identifiant_fiscal_beneficiaire="1234567A/A/M/000",
            base_retenue=5000.0, taux_retenue=1.0, montant_retenue=50.0, statut_tej="Actif",
        ))
        if m == 1:
            session.add(RetenueDetail(
                retenue_id=cast(int, rs29.id), declaration_id=d_id,
                nom_beneficiaire="FOURNISSEUR ANNULE", identifiant_fiscal_beneficiaire="9999999Z/A/M/000",
                base_retenue=9000.0, taux_retenue=1.0, montant_retenue=90.0, statut_tej="Annulé",
            ))

    session.commit()
    session.close()
    return _FakeDB(Session), soc_id


def test_agregation_annuelle_et_exports(tmp_path):
    db, soc_id = _make_db()
    session = db.get_session()
    try:
        data = charger_declaration_employeur_annuelle(session, soc_id, 2026)
    finally:
        session.close()

    assert data["nb_mois_declares"] == 2
    assert data["has_paie_annexe1"] is True
    # Annexe I : 1 salarié cumulé sur 2 mois (IRPP=400, CSS=18, Total=418)
    assert len(data["annexes"][1]) == 1
    assert data["annexes"][1][0]["nb_mois"] == 2
    assert data["annexes"][1][0]["irpp"] == 400.0
    assert data["annexes"][1][0]["css"] == 18.0

    # Annexe V : 1 fournisseur cumulé sur 2 mois (10 000 DT / 100 DT) et l'annulé exclu !
    assert len(data["annexes"][5]) == 1
    assert data["annexes"][5][0]["nom"] == "FOURNISSEUR ALPHA"
    assert data["annexes"][5][0]["base"] == 10000.0
    assert data["annexes"][5][0]["montant"] == 100.0
    assert data["ecarts"] == []

    # 1) Rapport PDF Complet
    pdf_full = str(tmp_path / "dec_emp_complet.pdf")
    generer_rapport_declaration_employeur_pdf(pdf_full, data)
    doc = fitz.open(pdf_full)
    txt = "\n".join(p.get_text() for p in doc)
    doc.close()
    assert "DÉCLARATION EMPLOYEUR ANNUELLE" in txt
    assert "FOURNISSEUR ALPHA" in txt
    assert "FOURNISSEUR ANNULE" not in txt
    assert "BEN SALAH Ahmed" in txt

    # 2) Export Support Magnétique DGI
    dgi_dir = str(tmp_path / "dgi")
    files = exporter_support_magnetique_dgi(data, dgi_dir)
    names = {os.path.basename(p) for p in files}
    assert "ANXEMP_1_2026.txt" in names
    assert "ANXEMP_5_2026.txt" in names
    assert "RECAP_DEC_EMP_2026.txt" in names
    assert "CONTROLE_DEC_EMP_2026.csv" in names

    # 3) Overlay template officiel DEC_EMPL_2022.pdf (si présent)
    if os.path.exists(TEMPLATE_PATH):
        pdf_tpl = str(tmp_path / "dec_emp_tpl.pdf")
        DecEmployeurPDF(db).generate_annuelle(soc_id, 2026, output_path=pdf_tpl)
        assert os.path.exists(pdf_tpl)
        d2 = fitz.open(pdf_tpl)
        assert len(d2) >= 26
        d2.close()
