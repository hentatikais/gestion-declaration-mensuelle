# -*- coding: utf-8 -*-
"""Tests unitaires — Prévisionnel de Trésorerie (Cash-Flow 30 / 60 / 90 j)."""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Base,
    CaissePoste,
    ContratLocation,
    DeclarationMensuelle,
    DepotStock,
    DocumentCommercial,
    EcheanceLoyer,
    EcritureComptable,
    LigneEcritureComptable,
    PaieMensuelle,
    Societe,
)
from tresorerie_previsionnelle_engine import (
    calculer_previsionnel_tresorerie,
    generer_previsionnel_tresorerie_pdf,
)


def test_previsionnel_tresorerie_complet_et_pdf(tmp_path):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="STE CASHFLOW TN", identifiant_fiscal="9999888/C/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        # Solde initial caisse : 2 000 DT
        dep: Any = DepotStock(societe_id=sid, code="DEP1", nom="Principal")
        s.add(dep)
        s.flush()
        caisse: Any = CaissePoste(
            societe_id=sid, depot_id=int(dep.id), code="C1", nom="Caisse 1", solde_especes=2000.0,
        )
        s.add(caisse)

        # Solde initial banque SCE 532100 : 10 000 DT (Débit 12 000 - Crédit 2 000)
        ecr: Any = EcritureComptable(
            societe_id=sid, exercice=2026, journal_code="BQ",
            date_ecriture="2026-01-05", libelle="Solde banque", statut="VALIDE",
        )
        s.add(ecr)
        s.flush()
        s.add_all([
            LigneEcritureComptable(
                ecriture_id=int(ecr.id), societe_id=sid, compte_numero="532100", debit=12000.0, credit=0.0,
            ),
            LigneEcritureComptable(
                ecriture_id=int(ecr.id), societe_id=sid, compte_numero="532100", debit=0.0, credit=2000.0,
            ),
        ])

        ref = date(2026, 3, 2)  # +90 j = 31/05/2026 (inclut exactement fins de mois mars, avril, mai)

        # Vente client impayée à J+15 (reste 3 500 DT)
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2026, sens="VENTE", type_doc="FACTURE", numero="FAC-V-01",
            date_doc=(ref - timedelta(days=15)).isoformat(),
            date_echeance=(ref + timedelta(days=15)).isoformat(),
            tiers_nom="Client Alpha", statut="VALIDE",
            total_ttc=5000.0, net_a_payer=5000.0, montant_paye=1500.0,
        ))
        # Achat fournisseur en retard à J-5 (reste 1 200 DT)
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2026, sens="ACHAT", type_doc="FACTURE", numero="FAC-A-01",
            date_doc=(ref - timedelta(days=35)).isoformat(),
            date_echeance=(ref - timedelta(days=5)).isoformat(),
            tiers_nom="Fournisseur Beta", statut="VALIDE",
            total_ttc=1200.0, net_a_payer=1200.0, montant_paye=0.0,
        ))
        # Vente lointaine à J+75 (reste 4 000 DT) -> incluse à 90j, exclue à 30j
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2026, sens="VENTE", type_doc="BL", numero="BL-V-02",
            date_doc=ref.isoformat(),
            date_echeance=(ref + timedelta(days=75)).isoformat(),
            tiers_nom="Client Gamma", statut="VALIDE",
            total_ttc=4000.0, net_a_payer=4000.0, montant_paye=0.0,
        ))

        # Loyer charge impayé pour mars 2026 (échéance 05/03/2026 = J+4) : 1 000 DT
        ctr: Any = ContratLocation(
            societe_id=sid, bailleur_nom="Bailleur Immo",
            designation_local="Siège Social", date_debut=date(2026, 1, 1),
            loyer_initial_ht=1000.0, loyer_mensuel_ht=1000.0, sens_contrat="CHARGE",
        )
        s.add(ctr)
        s.flush()
        s.add(EcheanceLoyer(
            contrat_id=int(ctr.id), societe_id=sid, annee=2026, mois=3,
            sens_contrat="CHARGE", net_a_regler=1000.0, statut="En attente",
        ))

        # Dernier mois de paie nette : 6 000 DT (projeté en fin de mois mars, avril, mai)
        decl: Any = DeclarationMensuelle(societe_id=sid, mois=2, annee=2026)
        s.add(decl)
        s.flush()
        s.add(PaieMensuelle(
            declaration_id=int(decl.id), societe_id=sid, mois=2, annee=2026,
            salarie_nom="Salarié 1", salaire_brut=7500.0, net_a_payer=6000.0,
        ))
        s.commit()

        # Horizon 90 j
        d90 = calculer_previsionnel_tresorerie(s, sid, horizon_jours=90, date_ref=ref, inclure_paie_estimee=True)
        assert d90["solde_caisses"] == 2000.0
        assert d90["solde_banques"] == 10000.0
        assert d90["solde_initial"] == 12000.0
        assert d90["total_encaissements"] == 7500.0  # 3500 + 4000
        # 1200 (achat) + 1000 (loyer mars) + 3 * 6000 (paies mars/avril/mai)
        assert d90["total_decaissements"] == 20200.0
        assert d90["solde_projete"] == -700.0
        assert d90["alerte_negative"] is True
        assert [t["code"] for t in d90["tranches"]] == ["ECHU", "J0_30", "J31_60", "J61_90"]

        # Horizon 30 j : exclut Client Gamma (J+75) et les paies d'avril/mai
        d30 = calculer_previsionnel_tresorerie(s, sid, horizon_jours=30, date_ref=ref, inclure_paie_estimee=True)
        assert d30["total_encaissements"] == 3500.0
        assert d30["total_decaissements"] == 8200.0  # 1200 + 1000 + 6000
        assert d30["solde_projete"] == 7300.0
        assert d30["alerte_negative"] is False
        assert [t["code"] for t in d30["tranches"]] == ["ECHU", "J0_30"]

        # Export PDF A4 lisible
        pdf_path = str(tmp_path / "cashflow_90j.pdf")
        generer_previsionnel_tresorerie_pdf(pdf_path, "STE CASHFLOW TN", d90)
        assert os.path.exists(pdf_path)
        txt = PdfReader(pdf_path).pages[0].extract_text() or ""
        assert "STE CASHFLOW TN" in txt
        assert "Client Alpha" in txt
    finally:
        s.close()


def test_dgi_et_cnss_dans_previsionnel_tresorerie():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="STE DGI CNSS", identifiant_fiscal="8888777/D/M/000", nature_dossier="PM")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        # Déclaration 02/2026 validée non payée (montant_total = 3 000, paye = 500 -> reste 2 500 au 28/03/2026)
        decl: Any = DeclarationMensuelle(
            societe_id=sid, mois=2, annee=2026,
            montant_total=3000.0, montant_paye=500.0,
        )
        s.add(decl)
        s.flush()
        # Paie 02/2026 -> CNSS mensuelle = 200 + 400 = 600 -> trimestrielle estimée = 1 800 au 15/04/2026
        s.add(PaieMensuelle(
            declaration_id=int(decl.id), societe_id=sid, mois=2, annee=2026,
            salarie_nom="S1", salaire_brut=2000.0, retenue_cnss=200.0, cnss_patronale=400.0, net_a_payer=1500.0,
        ))
        s.commit()

        ref = date(2026, 3, 1)
        d = calculer_previsionnel_tresorerie(
            s, sid, horizon_jours=60, date_ref=ref, inclure_paie_estimee=False, inclure_dgi_cnss=True,
        )
        cats = {fx["categorie"]: fx for fx in d["flux"]}
        assert "Échéance DGI" in cats
        assert cats["Échéance DGI"]["date"] == "2026-03-28"
        assert cats["Échéance DGI"]["montant"] == 2500.0
        assert "CNSS estimée" in cats
        assert cats["CNSS estimée"]["date"] == "2026-04-15"
        assert cats["CNSS estimée"]["montant"] == 1800.0
        assert d["cnss_trimestrielle_estimee"] == 1800.0
        assert d["total_decaissements"] == 4300.0

        d_off = calculer_previsionnel_tresorerie(
            s, sid, horizon_jours=60, date_ref=ref, inclure_paie_estimee=False, inclure_dgi_cnss=False,
        )
        assert d_off["total_decaissements"] == 0.0
    finally:
        s.close()
