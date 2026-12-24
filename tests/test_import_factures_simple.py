# -*- coding: utf-8 -*-
"""Tests unitaires pour l'import Excel simple des factures (Achats & Ventes) + fichier exemple."""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from import_factures_simple_qt import (
    generer_modele_excel_factures,
    importer_factures_simple_en_base,
    parser_excel_factures_simple,
)
from models import Base, DeclarationMensuelle, FactureAchat, FactureVente, Societe


def test_generer_et_parser_modele_achats_et_ventes(tmp_path):
    p_a = str(tmp_path / "modele_achats.xlsx")
    p_v = str(tmp_path / "modele_ventes.xlsx")
    generer_modele_excel_factures(p_a, mode="achat")
    generer_modele_excel_factures(p_v, mode="vente")

    rows_a, warns_a = parser_excel_factures_simple(p_a, mode="achat")
    assert not warns_a
    assert len(rows_a) == 3
    # Ligne 1 : 1000 HT 19% + 190 TVA + 1 timbre = 1191.000
    assert rows_a[0]["facture_numero"] == "FA-2026-001"
    assert rows_a[0]["total_ht"] == 1000.0
    assert rows_a[0]["total_tva"] == 190.0
    assert rows_a[0]["total_ttc"] == 1191.0
    # Ligne 3 : Avoir 150 HT 19% -> montants négatifs
    assert rows_a[2]["type_facture"] == "Avoir"
    assert rows_a[2]["total_ht"] == -150.0
    assert rows_a[2]["total_tva"] == -28.5
    assert rows_a[2]["total_ttc"] == -178.5

    rows_v, warns_v = parser_excel_factures_simple(p_v, mode="vente")
    assert not warns_v
    assert len(rows_v) == 3
    # Ligne 1 : 1500 HT 19% + 15 FODEC -> base TVA 19% = 1515 -> TVA = 287.850 -> TTC = 1803.850
    assert rows_v[0]["total_tva"] == 287.85
    assert rows_v[0]["total_ttc"] == 1803.85
    assert rows_v[2]["type_facture"] == "Avoir"
    assert rows_v[2]["total_ht"] == -200.0


def test_import_factures_simple_en_base_antidoublon(tmp_path):
    p_a = str(tmp_path / "modele_achats.xlsx")
    p_v = str(tmp_path / "modele_ventes.xlsx")
    generer_modele_excel_factures(p_a, mode="achat")
    generer_modele_excel_factures(p_v, mode="vente")
    rows_a, _ = parser_excel_factures_simple(p_a, mode="achat")
    rows_v, _ = parser_excel_factures_simple(p_v, mode="vente")

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        soc = Societe(raison_sociale="STE TEST", identifiant_fiscal="1234567A", activite="Commerce")
        s.add(soc)
        s.flush()
        decl = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2026)
        s.add(decl)
        s.flush()

        r1 = importer_factures_simple_en_base(s, int(decl.id), int(soc.id), rows_a, mode="achat")  # type: ignore[arg-type]
        assert r1["imported"] == 3
        assert r1["skipped_dup"] == 0
        assert r1["created_tiers"] == 2  # 2 fournisseurs distincts

        # 2ème import identique -> 3 doublons ignorés
        r2 = importer_factures_simple_en_base(s, int(decl.id), int(soc.id), rows_a, mode="achat")  # type: ignore[arg-type]
        assert r2["imported"] == 0
        assert r2["skipped_dup"] == 3

        rv = importer_factures_simple_en_base(s, int(decl.id), int(soc.id), rows_v, mode="vente")  # type: ignore[arg-type]
        assert rv["imported"] == 3
        s.commit()

        assert s.query(FactureAchat).filter_by(declaration_id=decl.id).count() == 3
        assert s.query(FactureVente).filter_by(declaration_id=decl.id).count() == 3

        # Vérifier la synchronisation automatique TVA / Timbre / FODEC
        from models import AutresTaxesCA, TVA, TimbreFiscal
        tva_db = s.query(TVA).filter_by(declaration_id=decl.id).first()
        timb_db = s.query(TimbreFiscal).filter_by(declaration_id=decl.id).first()
        fod_db = s.query(AutresTaxesCA).filter_by(declaration_id=decl.id, code=1).first()
        assert tva_db is not None
        assert tva_db.total_tva_deductible > 0.0
        assert tva_db.total_tva_collectee > 0.0
        assert timb_db is not None and timb_db.taxe_due == 2.0  # 1 + 1 + 0
        assert fod_db is not None and fod_db.montant == 13.0   # 15 - 2 (avoir)


def test_import_ecarts_et_fodec_auto(tmp_path):
    import openpyxl

    p = str(tmp_path / "ecarts_fodec.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Date", "N° Facture", "Client", "Matricule Fiscal", "Type", "HT 19%", "HT 13%", "HT 7%", "HT 0%", "FODEC", "Timbre", "TVA", "TTC"])
    # Ligne 1 : écart d'arrondi 0.002 D sur TVA (190.002 vs 190.000) -> accepté sans alerte
    ws.append(["24/12/2026", "FV-1", "CL1", "", "Normal", 1000.0, 0.0, 0.0, 0.0, 0.0, 1.0, 190.002, 1191.002])
    # Ligne 2 : vrai écart +5.000 D sur TVA (195.000 vs 190.000) -> signalé
    ws.append(["24/12/2026", "FV-2", "CL2", "", "Normal", 1000.0, 0.0, 0.0, 0.0, 0.0, 1.0, 195.000, 1196.000])
    # Ligne 3 : facture 7% sans FODEC saisi, pour tester auto_fodec_1pct=True
    ws.append(["24/12/2026", "FV-3", "CL3", "", "Normal", 0.0, 0.0, 1000.0, 0.0, 0.0, 1.0, "", ""])
    wb.save(p)

    # 1. prefer_excel_amounts=True
    rows_ex, _ = parser_excel_factures_simple(p, mode="vente", auto_fodec_1pct=False, prefer_excel_amounts=True)
    assert rows_ex[0]["has_ecart"] is False
    assert rows_ex[0]["total_tva"] == 190.002
    assert rows_ex[1]["has_ecart"] is True
    assert rows_ex[1]["total_tva"] == 195.0
    assert rows_ex[1]["total_ttc"] == 1196.0

    # 2. prefer_excel_amounts=False -> recalcule 190.000 / 1191.000 tout en signalant l'écart
    rows_auto, _ = parser_excel_factures_simple(p, mode="vente", auto_fodec_1pct=False, prefer_excel_amounts=False)
    assert rows_auto[1]["has_ecart"] is True
    assert rows_auto[1]["total_tva"] == 190.0
    assert rows_auto[1]["total_ttc"] == 1191.0

    # 3. auto_fodec_1pct=True sur ligne 3 (1000 HT 7% -> FODEC 10.000 -> base TVA 7% = 1010 -> TVA = 70.700 -> TTC = 1081.700)
    rows_fod, _ = parser_excel_factures_simple(p, mode="vente", auto_fodec_1pct=True, prefer_excel_amounts=True)
    assert rows_fod[2]["fodec"] == 10.0
    assert rows_fod[2]["total_tva"] == 70.7
    assert rows_fod[2]["total_ttc"] == 1081.7

