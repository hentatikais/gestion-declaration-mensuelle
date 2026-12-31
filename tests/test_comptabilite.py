# -*- coding: utf-8 -*-
"""Tests unitaires du Pack Comptabilité Générale SCE (`comptabilite_engine.py`, `comptabilite_pdf_qt.py`)."""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models import (
    Base,
    ClotureComptable,
    CompteComptable,
    DeclarationMensuelle,
    EcritureComptable,
    FactureAchat,
    FactureVente,
    FOPROLOS,
    Immobilisation,
    LigneEcritureComptable,
    PaieMensuelle,
    RetenueDetail,
    RetenueSource,
    Societe,
    TFP,
    TVA,
    TaxesMunicipales,
)


@pytest.fixture
def compta_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_comptabilite_sce_sync_od_lettrage_balance_bilan_et_exports(compta_session, tmp_path):
    import fitz
    from openpyxl import load_workbook
    from comptabilite_engine import (
        calculer_balance_generale,
        calculer_bilan_sce,
        calculer_grand_livre,
        creer_ecriture_equilibree,
        init_plan_comptable_societe,
        lettrer_lignes,
        synchroniser_ecritures_exercice,
    )
    from comptabilite_pdf_qt import (
        exporter_comptabilite_excel,
        generer_balance_pdf,
        generer_bilan_sce_pdf,
        generer_grand_livre_pdf,
        generer_journal_general_pdf,
    )

    s = compta_session
    soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
    s.add(soc)
    s.flush()

    # 1. Plan Comptable SCE idempotent
    n1 = init_plan_comptable_societe(s, soc.id)
    n2 = init_plan_comptable_societe(s, soc.id)
    assert n1 >= 50 and n2 == 0

    # 2. Rejet écriture déséquilibrée + acceptation écriture équilibrée (Capital + Banque)
    with pytest.raises(ValueError):
        creer_ecriture_equilibree(
            s, soc.id, 2026, "AN", "2026-01-01", "Écriture fausse",
            [{"compte_numero": "532000", "debit": 1000.0}, {"compte_numero": "101000", "credit": 900.0}],
        )
    creer_ecriture_equilibree(
        s, soc.id, 2026, "AN", "2026-01-01", "Apport capital social",
        [{"compte_numero": "532000", "debit": 50000.0}, {"compte_numero": "101000", "credit": 50000.0}],
        numero_piece="AN-2026",
    )

    # 3. Données métier (Vente, Achat, Paie, Immobilisation) + Sync auto idempotente
    decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026)
    s.add(decl)
    s.flush()
    s.add(FactureVente(
        declaration_id=decl.id, societe_id=soc.id, facture_numero="FV-2026-01",
        date_facture=date(2026, 1, 10), client="CLIENT ALPHA",
        total_ht=10000.0, total_tva=1900.0, fodec=0.0, timbre=1.0, total_ttc=11901.0,
    ))
    s.add(FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, facture_numero="FA-2026-01",
        date_facture=date(2026, 1, 12), fournisseur="FOURNISSEUR BETA",
        total_ht=4000.0, total_tva=760.0, timbre=1.0, total_ttc=4761.0,
    ))
    s.add(PaieMensuelle(
        declaration_id=decl.id, societe_id=soc.id, mois=1, annee=2026, salarie_nom="ALI BEN SALAH",
        salaire_brut=2000.0, retenue_cnss=193.6, cnss_patronale=341.4, rs_irpp=180.0, css_salarie=10.0, net_a_payer=1616.4,
    ))
    s.add(Immobilisation(
        societe_id=soc.id, designation="Serveur Dell", date_acquisition="2026-01-01",
        valeur_origine=6000.0, taux_amortissement=20.0,
    ))
    s.flush()

    res_s1 = synchroniser_ecritures_exercice(s, soc.id, 2026)
    assert (
        res_s1["ventes"] == 1
        and res_s1["achats"] == 1
        and res_s1["paie"] == 1
        and res_s1["acquisitions_immo"] == 1
        and res_s1["amortissements"] == 1
    )
    res_s2 = synchroniser_ecritures_exercice(s, soc.id, 2026)
    assert sum(res_s2.values()) == 0

    # 4. Encaissement client + Lettrage sur 411100
    creer_ecriture_equilibree(
        s, soc.id, 2026, "BQ", "2026-01-25", "Règlement CLIENT ALPHA FV-2026-01",
        [
            {"compte_numero": "532000", "debit": 11901.0},
            {"compte_numero": "411100", "tiers_nom": "CLIENT ALPHA", "credit": 11901.0},
        ],
        numero_piece="VIR-01",
    )
    s.commit()

    gl_cli = calculer_grand_livre(s, soc.id, 2026, compte_prefix="411100")
    assert len(gl_cli["comptes"]) == 1
    lids = [m["ligne_id"] for m in gl_cli["comptes"][0]["mouvements"]]
    code_let = lettrer_lignes(s, soc.id, lids)
    s.commit()
    assert code_let == "AA"
    assert len(calculer_grand_livre(s, soc.id, 2026, compte_prefix="411100", non_lettres_only=True)["comptes"]) == 0

    # 5. Balance 6 colonnes & Bilan SCE équilibrés
    bal = calculer_balance_generale(s, soc.id, 2026)
    assert bal["equilibree"] is True
    assert abs(bal["total_mvt_debit"] - bal["total_mvt_credit"]) <= 0.005

    bil = calculer_bilan_sce(s, soc.id, 2026)
    assert bil["equilibre"] is True
    assert abs(bil["total_actif"] - bil["total_passif_cp"]) <= 0.005
    # Produits = 10000 ; Charges = 4000 (achat) + 1 (timbre) + 2000 (brut) + 341.4 (CNSS pat) + 1200 (amort) = 7542.4 -> Résultat = 2457.6
    assert abs(bil["resultat_net"] - 2457.6) <= 0.01

    # 6. Exports PDF (Balance, Bilan, Grand Livre, Journal Général) & Excel 4 feuilles
    gl_all = calculer_grand_livre(s, soc.id, 2026)
    ecrs_all = (
        s.query(EcritureComptable)
        .filter_by(societe_id=soc.id, exercice=2026)
        .order_by(EcritureComptable.date_ecriture.asc(), EcritureComptable.id.asc())
        .all()
    )
    p_bal = str(tmp_path / "balance.pdf")
    p_bil = str(tmp_path / "bilan.pdf")
    p_gl = str(tmp_path / "grand_livre.pdf")
    p_jg = str(tmp_path / "journal_general.pdf")
    p_xls = str(tmp_path / "compta.xlsx")

    generer_balance_pdf(p_bal, soc, bal, 2026)
    generer_bilan_sce_pdf(p_bil, soc, bil, 2026)
    generer_grand_livre_pdf(p_gl, soc, gl_all, 2026)
    generer_journal_general_pdf(p_jg, soc, ecrs_all, 2026)
    exporter_comptabilite_excel(p_xls, soc.raison_sociale, 2026, bal, bil, gl_all, ecritures=ecrs_all)

    assert "BALANCE GÉNÉRALE" in "\n".join(p.get_text() for p in fitz.open(p_bal))
    assert "BILAN COMPTABLE SCE" in "\n".join(p.get_text() for p in fitz.open(p_bil))
    assert "GRAND LIVRE" in "\n".join(p.get_text() for p in fitz.open(p_gl))
    assert "JOURNAL GÉNÉRAL" in "\n".join(p.get_text() for p in fitz.open(p_jg))
    wb = load_workbook(p_xls)
    assert wb.sheetnames == ["Balance 6 colonnes", "Bilan SCE", "Grand Livre", "Journal Général"]


def test_synchro_dgi_rs_export_cutoff_et_prorata(compta_session):
    from comptabilite_engine import calculer_balance_generale, synchroniser_ecritures_exercice

    s = compta_session
    soc: Any = Societe(raison_sociale="ATLAS EXPORT SA", identifiant_fiscal="9999999/A/M/000")
    s.add(soc)
    s.flush()

    decl25: Any = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2025)
    decl26: Any = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026, statut="VALIDEE")
    s.add_all([decl25, decl26])
    s.flush()

    # Facture 31/12/2026 à 18h30 en export (type_vente='export', base_vente_sp)
    s.add(FactureVente(
        declaration_id=decl26.id, societe_id=soc.id, facture_numero="EXP-3112",
        date_facture=datetime(2026, 12, 31, 18, 30, 0), client="CLIENT UE",
        type_vente="export", base_vente_sp=5000.0,
        total_ht=5000.0, total_tva=0.0, total_ttc=5000.0,
    ))
    # Facture 2025 payée en 2026 -> cut-off strict : règlement en 2026 uniquement
    s.add(FactureVente(
        declaration_id=decl25.id, societe_id=soc.id, facture_numero="FV-2025-99",
        date_facture=datetime(2025, 12, 20, 10, 0, 0), client="CLIENT ANCIEN",
        total_ht=1000.0, total_tva=190.0, total_ttc=1190.0,
        montant_paye=1190.0, date_paiement=date(2026, 2, 10), mode_paiement="Virement",
    ))
    # Facture achat payée avec RS via RetenueDetail
    fa: Any = FactureAchat(
        declaration_id=decl26.id, societe_id=soc.id, facture_numero="FA-HON-01",
        date_facture=datetime(2026, 3, 15, 9, 0, 0), fournisseur="CABINET AUDIT",
        total_ht=2000.0, tva_19=380.0, total_tva=380.0, total_ttc=2380.0,
        montant_paye=2380.0, date_paiement=date(2026, 3, 20), mode_paiement="Virement",
    )
    s.add(fa)
    s.flush()
    rs_parent: Any = RetenueSource(declaration_id=decl26.id, code="RS_HON", intitule="Honoraires")
    s.add(rs_parent)
    s.flush()
    s.add(RetenueDetail(
        retenue_id=rs_parent.id, declaration_id=decl26.id, facture_achat_id=fa.id,
        nom_beneficiaire="CABINET AUDIT", code_retenue="RS_HON",
        base_retenue=2380.0, taux_retenue=3.0, montant_retenue=71.4,
    ))
    # Déclaration Mensuelle DGI : TVA + TFP + FOPROLOS + TCL
    s.add(TVA(declaration_id=decl26.id, total_tva_collectee=1900.0, total_tva_deductible=380.0, tva_a_payer=1520.0))
    s.add(TFP(declaration_id=decl26.id, base_imposition=10000.0, taux=2.0, taxe_due=200.0, reste_a_payer=200.0))
    s.add(FOPROLOS(declaration_id=decl26.id, base_contribution=10000.0, taux=1.0, contribution_due=100.0))
    s.add(TaxesMunicipales(declaration_id=decl26.id, tcl_base=10000.0, tcl_taxe_due=20.0, total_municipal=20.0))
    # Immobilisation acquise en juillet 2026 (prorata temporis ~50 % et crédit 282000 corporelle)
    s.add(Immobilisation(
        societe_id=soc.id, designation="Camionnette", categorie="Matériel de transport",
        compte_sce="224000", date_acquisition="2026-07-01",
        valeur_origine=36500.0, taux_amortissement=20.0,
    ))
    s.flush()

    res25 = synchroniser_ecritures_exercice(s, soc.id, 2025)
    assert res25["ventes"] == 1 and res25["reglements"] == 0

    res26 = synchroniser_ecritures_exercice(s, soc.id, 2026)
    assert res26["ventes"] == 1  # EXP-3112 inclus malgré l'heure 18:30
    assert res26["reglements"] == 2  # FV-2025-99 + FA-HON-01
    assert res26["declarations_dgi"] == 2  # DECL_TVA + DECL_TAXES
    assert res26["amortissements"] == 1

    bal26 = calculer_balance_generale(s, soc.id, 2026)
    assert bal26["equilibree"] is True
    by_cpt = {lg["compte_numero"]: lg for lg in bal26["lignes"]}
    assert abs(by_cpt["707100"]["mvt_credit"] - 5000.0) <= 0.01  # Ventes export
    assert abs(by_cpt["432000"]["mvt_credit"] - 71.4) <= 0.01    # RS fournisseur
    assert abs(by_cpt["436510"]["mvt_credit"] - 1520.0) <= 0.01  # TVA nette à payer
    assert abs(by_cpt["661100"]["mvt_debit"] - 200.0) <= 0.01    # TFP
    assert abs(by_cpt["661200"]["mvt_debit"] - 100.0) <= 0.01    # FOPROLOS
    assert abs(by_cpt["665000"]["mvt_debit"] - 20.0) <= 0.01     # TCL
    # Prorata 01/07 -> 31/12 = 184 / 365 * 7300 = 3680.000 DT sur 282000
    assert abs(by_cpt["282000"]["mvt_credit"] - 3680.0) <= 0.01


def test_brouillard_extourne_delettrage_lettrage_auto_et_cloture_an(compta_session):
    from comptabilite_engine import (
        calculer_balance_generale,
        calculer_bilan_sce,
        cloturer_exercice_et_generer_an,
        creer_ecriture_equilibree,
        delettrer_lignes,
        est_exercice_cloture,
        extourner_ecriture,
        lettrage_automatique_compte,
        modifier_ecriture_brouillon,
        valider_ecriture,
    )

    s = compta_session
    soc: Any = Societe(raison_sociale="MAGHREB SERVICES", identifiant_fiscal="8888888/B/M/000")
    s.add(soc)
    s.flush()

    # Capital + Emprunt (Passif non courant 162000) + Vente + Encaissement
    creer_ecriture_equilibree(
        s, soc.id, 2026, "AN", "2026-01-01", "Capital & Emprunt",
        [
            {"compte_numero": "532000", "debit": 30000.0},
            {"compte_numero": "101000", "credit": 20000.0},
            {"compte_numero": "162000", "credit": 10000.0},
        ],
    )
    creer_ecriture_equilibree(
        s, soc.id, 2026, "VTE", "2026-04-10", "Facture Client X",
        [
            {"compte_numero": "411100", "tiers_nom": "Client X", "debit": 1190.0},
            {"compte_numero": "707000", "credit": 1000.0},
            {"compte_numero": "4367119", "credit": 190.0},
        ],
    )
    creer_ecriture_equilibree(
        s, soc.id, 2026, "BQ", "2026-04-20", "Règlement Client X",
        [
            {"compte_numero": "532000", "debit": 1190.0},
            {"compte_numero": "411100", "tiers_nom": "Client X", "credit": 1190.0},
        ],
    )
    # Écriture BROUILLON -> modification -> refus clôture -> validation -> refus modification -> extourne
    ecr_b = creer_ecriture_equilibree(
        s, soc.id, 2026, "OD", "2026-05-01", "Frais provisoires",
        [{"compte_numero": "606000", "debit": 100.0}, {"compte_numero": "532000", "credit": 100.0}],
        statut="BROUILLON",
    )
    modifier_ecriture_brouillon(
        s, soc.id, ecr_b.id, "OD", "2026-05-02", "Frais ajustés",
        [{"compte_numero": "606000", "debit": 250.0}, {"compte_numero": "532000", "credit": 250.0}],
    )
    with pytest.raises(ValueError, match="BROUILLON"):
        cloturer_exercice_et_generer_an(s, soc.id, 2026)

    valider_ecriture(s, soc.id, ecr_b.id)
    with pytest.raises(ValueError, match="BROUILLON"):
        modifier_ecriture_brouillon(
            s, soc.id, ecr_b.id, "OD", "2026-05-03", "Interdit",
            [{"compte_numero": "606000", "debit": 300.0}, {"compte_numero": "532000", "credit": 300.0}],
        )

    ext = extourner_ecriture(s, soc.id, ecr_b.id)
    assert ext.journal_code == "OD" and ext.source_type == "EXTOURNE"

    # Lettrage auto + délettrage + re-lettrage auto
    codes = lettrage_automatique_compte(s, soc.id, 2026, "411100")
    assert codes == ["AA"]
    n_del = delettrer_lignes(s, soc.id, code_lettrage="AA")
    assert n_del == 2
    codes2 = lettrage_automatique_compte(s, soc.id, 2026, "411100")
    assert len(codes2) == 1

    # Bilan NCT 01 : Passifs Non Courants (162000 = 10000) séparés des Passifs Courants (4367119 = 190)
    bil = calculer_bilan_sce(s, soc.id, 2026)
    assert bil["equilibre"] is True
    assert abs(bil["total_passifs_non_courants"] - 10000.0) <= 0.01
    assert abs(bil["total_passifs_courants"] - 190.0) <= 0.01
    assert abs(bil["resultat_net"] - 1000.0) <= 0.01  # 250 annulés par l'extourne !

    # Clôture & À-Nouveaux N+1
    res_cl = cloturer_exercice_et_generer_an(s, soc.id, 2026, utilisateur="admin")
    assert res_cl["exercice_suivant"] == 2027
    assert abs(res_cl["resultat_net"] - 1000.0) <= 0.01
    assert est_exercice_cloture(s, soc.id, 2026) is True

    # Exercice 2026 verrouillé
    with pytest.raises(ValueError, match="clôturé"):
        creer_ecriture_equilibree(
            s, soc.id, 2026, "OD", "2026-12-31", "Interdit après clôture",
            [{"compte_numero": "606000", "debit": 10.0}, {"compte_numero": "532000", "credit": 10.0}],
        )

    # Balance 2027 équilibrée avec report du résultat 131000
    bal27 = calculer_balance_generale(s, soc.id, 2027)
    assert bal27["equilibree"] is True
    by27 = {lg["compte_numero"]: lg for lg in bal27["lignes"]}
    assert abs(by27["131000"]["solde_crediteur"] - 1000.0) <= 0.01
    assert abs(by27["162000"]["solde_crediteur"] - 10000.0) <= 0.01


def test_backup_gdbackup_inclut_comptabilite(tmp_path):
    from comptabilite_engine import cloturer_exercice_et_generer_an, creer_ecriture_equilibree, init_plan_comptable_societe
    from societe_backup_manager import export_societe_complete, inspect_societe_backup, restore_societe_complete

    db_file = str(tmp_path / "compta_backup_test.db")
    eng = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)

    class _MemDB:
        def get_session(self):
            return Session()

    dbm = _MemDB()
    s = dbm.get_session()
    try:
        soc: Any = Societe(raison_sociale="BACKUP COMPTA SARL", identifiant_fiscal="7777777/C/M/000")
        s.add(soc)
        s.flush()
        soc_id = int(soc.id)
        init_plan_comptable_societe(s, soc_id)
        creer_ecriture_equilibree(
            s, soc_id, 2026, "AN", "2026-01-01", "Ouverture capital",
            [{"compte_numero": "532000", "debit": 15000.0}, {"compte_numero": "101000", "credit": 15000.0}],
        )
        cloturer_exercice_et_generer_an(s, soc_id, 2026, utilisateur="tester")
        s.commit()
    finally:
        s.close()

    out_zip = str(tmp_path / "compta_backup.gdbackup")
    export_societe_complete(dbm, soc_id, out_zip)
    import json
    with open(out_zip, "r", encoding="utf-8") as fh:
        backup_data = json.load(fh)
    assert len(backup_data.get("comptes_comptables", [])) >= 50
    assert len(backup_data.get("ecritures_comptables", [])) == 2
    assert len(backup_data.get("clotures_comptables", [])) == 1
    res_r = restore_societe_complete(
        dbm, backup_data, mode="copy",
        copy_mf="7777778/C/M/000", copy_nom="BACKUP COMPTA RESTAUREE",
    )
    new_id = int(res_r["societe_id"])

    s2 = dbm.get_session()
    try:
        assert s2.query(CompteComptable).filter_by(societe_id=new_id).count() >= 50
        assert s2.query(EcritureComptable).filter_by(societe_id=new_id).count() == 2  # AN 2026 + AN 2027
        assert s2.query(LigneEcritureComptable).filter_by(societe_id=new_id).count() == 4
        assert s2.query(ClotureComptable).filter_by(societe_id=new_id, exercice=2026).count() == 1
    finally:
        s2.close()
        eng.dispose()
