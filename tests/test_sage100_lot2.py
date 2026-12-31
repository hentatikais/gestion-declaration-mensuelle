# -*- coding: utf-8 -*-
"""Tests unitaires — Lot 2 Sage 100 :
- Relevé de compte Tiers (Client / Fournisseur) + PDF A4
- Budgets analytiques par exercice (Prévu / Réalisé / Écart / Dépassement)
- Import Pointeuse biométrique (CSV & ZKTeco) & Rappel de salaire rétroactif
"""
from __future__ import annotations

import json
import os
from typing import Any

from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from compta_avance_engine import (
    calculer_suivi_budgetaire_analytique,
    creer_axe_analytique,
    creer_section_analytique,
    definir_budget_analytique,
    ventiler_ligne_analytique,
)
from models import (
    Base,
    BudgetAnalytique,
    DocumentCommercial,
    EcritureComptable,
    LigneEcritureComptable,
    ReglementCommercial,
    Societe,
    Tiers,
)
from paie_pointeuse_engine import calculer_rappel_salaire, importer_pointage_pointeuse
from releve_compte_tiers import calculer_releve_compte_tiers, generer_releve_compte_tiers_pdf
from societe_backup_manager import export_societe_complete, restore_societe_complete


def test_releve_compte_tiers_et_pdf(tmp_path):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="STE RELEVE TN", identifiant_fiscal="2222333/R/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        cli: Any = Tiers(societe_id=sid, type_tiers="CLIENT", is_client=True, nom="Client Delta", identifiant_fiscal="7778889/A/M/000")
        s.add(cli)
        s.flush()
        tid = int(cli.id)

        # Facture antérieure (solde initial = 1 000 DT)
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2025, sens="VENTE", type_doc="FACTURE", numero="FAC-2025-01",
            date_doc="2025-12-20", tiers_id=tid, tiers_nom="Client Delta", statut="VALIDE",
            total_ttc=1000.0, net_a_payer=1000.0,
        ))
        # Facture période (+2 500 DT)
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2026, sens="VENTE", type_doc="FACTURE", numero="FAC-2026-01",
            date_doc="2026-01-10", date_echeance="2026-02-10", tiers_id=tid, tiers_nom="Client Delta",
            statut="VALIDE", total_ttc=2500.0, net_a_payer=2500.0,
        ))
        # Avoir (-500 DT)
        s.add(DocumentCommercial(
            societe_id=sid, exercice=2026, sens="VENTE", type_doc="AVOIR", numero="AV-2026-01",
            date_doc="2026-01-20", tiers_id=tid, tiers_nom="Client Delta", statut="VALIDE",
            total_ttc=500.0, net_a_payer=500.0,
        ))
        # Règlement (-1 200 DT)
        s.add(ReglementCommercial(
            societe_id=sid, sens="CLIENT", tiers_id=tid, tiers_nom="Client Delta",
            date_reglement="2026-01-25", mode_paiement="Virement", reference="VIR-01",
            montant_brut=1200.0, montant_net=1200.0,
        ))
        s.commit()

        data = calculer_releve_compte_tiers(s, sid, tid, sens="CLIENT", date_debut="2026-01-01", date_fin="2026-12-31")
        assert data["solde_initial"] == 1000.0
        assert data["total_debit"] == 2500.0
        assert data["total_credit"] == 1700.0  # 500 avoir + 1200 règlement
        assert data["solde_final"] == 1800.0   # 1000 + 2500 - 1700
        assert len(data["lignes"]) == 3

        pdf_p = str(tmp_path / "releve_delta.pdf")
        generer_releve_compte_tiers_pdf(pdf_p, "STE RELEVE TN", "2222333/R/M/000", data)
        assert os.path.exists(pdf_p)
        txt = PdfReader(pdf_p).pages[0].extract_text() or ""
        assert "Client Delta" in txt
        assert "FAC-2026-01" in txt
    finally:
        s.close()


def test_budgets_analytiques_et_backup(tmp_path):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="STE BUDGET TN", identifiant_fiscal="3333444/B/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        axe = creer_axe_analytique(s, sid, "PROJ", "Projets")
        sec = creer_section_analytique(s, sid, int(axe.id), "P1", "Projet Nord")
        definir_budget_analytique(s, sid, int(sec.id), 2026, budget_charges=1000.0, budget_produits=5000.0)

        ecr: Any = EcritureComptable(
            societe_id=sid, exercice=2026, journal_code="ACH", date_ecriture="2026-02-10",
            libelle="Achats Projet Nord", statut="VALIDE",
        )
        s.add(ecr)
        s.flush()
        lg_ch: Any = LigneEcritureComptable(
            ecriture_id=int(ecr.id), societe_id=sid, compte_numero="607000", debit=1250.0, credit=0.0,
        )
        s.add(lg_ch)
        s.flush()
        ventiler_ligne_analytique(s, sid, int(lg_ch.id), [{"section_id": int(sec.id), "pourcentage": 100.0}])
        s.commit()

        suivi = calculer_suivi_budgetaire_analytique(s, sid, 2026)
        row = suivi["lignes"][0]
        assert row["budget_charges"] == 1000.0
        assert row["charges"] == 1250.0
        assert row["ecart_charges"] == -250.0
        assert row["taux_conso_charges_pct"] == 125.0
        assert row["depassement"] is True

        # Round-trip sauvegarde / restauration avec remapping section_id
        class _DM:
            db_type = "sqlite"

            def get_session(self):
                return Session()

        bk_path = str(tmp_path / "budget_bk.json")
        export_societe_complete(_DM(), sid, bk_path)
        with open(bk_path, encoding="utf-8") as fh:
            bk_data = json.load(fh)
        res = restore_societe_complete(_DM(), bk_data, mode="copy", copy_mf="3333445/B/M/000", copy_nom="STE BUDGET COPY")
        nsid = int(res["societe_id"])
        ba_copy: Any = s.query(BudgetAnalytique).filter_by(societe_id=nsid, exercice=2026).first()
        assert ba_copy is not None
        assert ba_copy.budget_charges == 1000.0
        assert ba_copy.budget_produits == 5000.0
        assert int(ba_copy.section_id) != int(sec.id)
    finally:
        s.close()


def test_pointeuse_csv_zk_et_rappel_salaire(tmp_path):
    csv_p = tmp_path / "pointeuse.csv"
    csv_p.write_text(
        "matricule;date;entree;sortie\n"
        "M01;2026-03-01;08:15;17:15\n"
        "M01;2026-03-02;08:00;16:00\n",
        encoding="utf-8",
    )
    res_csv = importer_pointage_pointeuse(str(csv_p), heures_jour_normales=8.0, heure_debut_ref="08:00")
    assert len(res_csv) == 1
    assert res_csv[0]["jours_travailles"] == 2
    assert res_csv[0]["heures_total"] == 17.0
    assert res_csv[0]["heures_sup"] == 1.0
    assert res_csv[0]["retards_min"] == 15

    zk_p = tmp_path / "attlog.dat"
    zk_p.write_text(
        "101\t2026-03-01 08:00:00\t0\t1\n"
        "101\t2026-03-01 18:00:00\t1\t1\n",
        encoding="utf-8",
    )
    res_zk = importer_pointage_pointeuse(str(zk_p), heures_jour_normales=8.0, heure_debut_ref="08:00")
    assert len(res_zk) == 1
    assert res_zk[0]["heures_total"] == 10.0
    assert res_zk[0]["heures_sup"] == 2.0

    rap = calculer_rappel_salaire(1500.0, 1700.0, nb_mois=3)
    assert rap["ecart_brut_mensuel"] == 200.0
    assert rap["rappel_brut_total"] == 600.0
    assert rap["net_a_payer"] > 0.0
    assert rap["cout_total_employeur"] > 600.0


def test_regles_ventilation_analytique_auto():
    from compta_avance_engine import (
        appliquer_regles_ventilation_auto,
        definir_regle_ventilation_analytique,
    )

    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        soc: Any = Societe(raison_sociale="STE VENT AUTO", identifiant_fiscal="4444555/V/M/000")
        s.add(soc)
        s.flush()
        sid = int(soc.id)

        axe = creer_axe_analytique(s, sid, "MAG", "Magasins")
        s1 = creer_section_analytique(s, sid, int(axe.id), "M1", "Tunis")
        s2 = creer_section_analytique(s, sid, int(axe.id), "M2", "Sfax")

        definir_regle_ventilation_analytique(
            s, sid, "607",
            [{"section_id": int(s1.id), "pourcentage": 60.0}, {"section_id": int(s2.id), "pourcentage": 40.0}],
        )

        ecr: Any = EcritureComptable(
            societe_id=sid, exercice=2026, journal_code="ACH", date_ecriture="2026-03-01",
            libelle="Achats marchandises", statut="VALIDE",
        )
        s.add(ecr)
        s.flush()
        s.add(LigneEcritureComptable(
            ecriture_id=int(ecr.id), societe_id=sid, compte_numero="607100", debit=1000.0, credit=0.0,
        ))
        s.commit()

        res = appliquer_regles_ventilation_auto(s, sid, 2026)
        assert res["lignes_ventilees"] == 1
        # Deuxième appel idempotent : déjà ventilée -> 0 nouvelle ventilation
        res2 = appliquer_regles_ventilation_auto(s, sid, 2026)
        assert res2["lignes_ventilees"] == 0

        suivi = calculer_suivi_budgetaire_analytique(s, sid, 2026)
        by_code = {r["code"]: r for r in suivi["lignes"]}
        assert by_code["M1"]["charges"] == 600.0
        assert by_code["M2"]["charges"] == 400.0
    finally:
        s.close()
