# -*- coding: utf-8 -*-
"""Tests de non-régression métier & sécurité (rectificatives, TVA/FODEC, Backup v2.1,
Grilles/Primes, Congés, CNSS exonérés, Loyers, Fusion tiers, DB/Auth)."""
from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    AugmentationLoyer,
    AugmentationSalariale,
    AutresTaxesCA,
    BaremePrimes,
    Base,
    ChargeDiverse,
    CongeAbsence,
    ContratLocation,
    CpBanque,
    CpCompte,
    CpDocument,
    CpEchelonnement,
    DeclarationIrppIs,
    DeclarationMensuelle,
    EcheanceLoyer,
    EtatResultatAnnuel,
    FactureAchat,
    FactureVente,
    GrilleSalaire,
    GrilleSalaireLigne,
    GrilleSalaireVersion,
    Immobilisation,
    PaieMensuelle,
    RetenueDetail,
    RetenueSource,
    Societe,
    StatutDeclaration,
    TejSubmissionLog,
    Tiers,
    TypeTiers,
    User,
)


class _MiniDB:
    def __init__(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db_type = "sqlite"

    def get_session(self):
        return self.Session()


@pytest.fixture
def mini_db():
    db = _MiniDB()
    yield db
    db.engine.dispose()


def test_rectificative_clones_all_columns_and_remaps_fk(mini_db):
    s = mini_db.get_session()
    try:
        soc = Societe(raison_sociale="STE RECT", identifiant_fiscal="1111111A/A/M/000", type_activite="Activité industrielle")
        s.add(soc)
        s.flush()
        fourn = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="Fourn A")
        s.add(fourn)
        s.flush()
        dm = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026, statut=StatutDeclaration.PAYEE)
        s.add(dm)
        s.flush()
        rs = RetenueSource(declaration_id=dm.id, code=32, intitule="RS 1%", assiette=1190.0, taux=0.01, montant=11.9)
        s.add(rs)
        s.flush()
        rd = RetenueDetail(
            retenue_id=rs.id, declaration_id=dm.id, tiers_id=fourn.id,
            nom_beneficiaire="Fourn A", code_retenue=32, mois=3,
            base_retenue=1190.0, taux_retenue=1.0, montant_retenue=11.9,
            ref_tej="TEJ-CONF-001", num_cert="FA-001", statut_tej="Actif",
        )
        s.add(rd)
        s.flush()
        fa = FactureAchat(
            declaration_id=dm.id, societe_id=soc.id, fournisseur_tiers_id=fourn.id,
            fournisseur="Fourn A", facture_numero="FA-001", date_facture=datetime(2026, 3, 10),
            type_achat="Normal", is_exonere=True, is_facture_n1=True, pourcentage_n1=40.0,
            montant_paye=500.0, mode_paiement="Virement", is_rapproche_tej=True,
            retenue_detail_id=rd.id, base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_tva=190.0, total_ttc=1190.0,
        )
        atx = AutresTaxesCA(declaration_id=dm.id, code=1, intitule="FODEC", base=1000.0, taux=0.01, montant=10.0, charge_entreprise=True)
        s.add_all([fa, atx])
        s.commit()

        rectif = dm.creer_rectificative(s, "Correction test")
        s.commit()

        fa_r = s.query(FactureAchat).filter_by(declaration_id=rectif.id).first()
        rd_r = s.query(RetenueDetail).filter_by(declaration_id=rectif.id).first()
        atx_r = s.query(AutresTaxesCA).filter_by(declaration_id=rectif.id).first()
        assert fa_r is not None and fa_r.is_exonere is True and fa_r.is_facture_n1 is True
        assert fa_r.pourcentage_n1 == 40.0 and fa_r.montant_paye == 500.0 and fa_r.mode_paiement == "Virement"
        assert rd_r is not None and rd_r.ref_tej == "TEJ-CONF-001" and fa_r.retenue_detail_id == rd_r.id
        assert atx_r is not None and atx_r.charge_entreprise is True
    finally:
        s.close()


def test_active_declarations_excludes_annulee(mini_db):
    from utils_fiscal import active_declarations_for_year

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="STE ACT", identifiant_fiscal="2222222A/A/M/000")
        s.add(soc)
        s.flush()
        dm = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026, statut=StatutDeclaration.PAYEE)
        s.add(dm)
        s.flush()
        rectif: Any = dm.creer_rectificative(s, "Rectif")
        s.commit()

        act1 = active_declarations_for_year(s, soc.id, 2026)
        assert rectif.id in act1 and dm.id not in act1

        rectif.statut = StatutDeclaration.ANNULEE
        s.commit()
        act2 = active_declarations_for_year(s, soc.id, 2026)
        assert dm.id in act2 and rectif.id not in act2
    finally:
        s.close()


def test_tva_recalc_industrie_fodec_normal_and_initial_total(mini_db):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from tabs_qt.tva_tab_qt import TVATabQt

    QApplication.instance() or QApplication([])
    s = mini_db.get_session()
    try:
        soc = Societe(raison_sociale="STE INDUS", identifiant_fiscal="3333333A/A/M/000", type_activite="Activité industrielle")
        s.add(soc)
        s.flush()
        dm = DeclarationMensuelle(societe_id=soc.id, mois=4, annee=2026, statut=StatutDeclaration.BROUILLON)
        s.add(dm)
        s.flush()
        s.add_all([
            FactureAchat(
                declaration_id=dm.id, societe_id=soc.id, fournisseur="F1", facture_numero="FA-2",
                date_facture=datetime(2026, 4, 5), type_achat="Normal",
                base_19=100.0, tva_19=19.0, total_ht=100.0, total_tva=19.0, total_ttc=119.0,
            ),
            FactureVente(
                declaration_id=dm.id, societe_id=soc.id, client="C1", facture_numero="FV-2",
                date_facture=datetime(2026, 4, 6), base_19=1000.0, tva_19=191.9,
                base_fodec=1000.0, fodec=10.0, total_ht=1000.0, total_tva=191.9, total_ttc=1201.9,
            ),
        ])
        s.commit()

        tva_tab = TVATabQt(mini_db, lambda: dm, lambda: None)
        tva_tab._recalc_from_factures(silent=True)
        s.expire_all()
        dm_f = s.get(DeclarationMensuelle, dm.id)
        assert dm_f is not None and dm_f.tva is not None
        assert abs(dm_f.tva.achats_autres_locaux_tva - 19.0) < 1e-3
        assert abs(dm_f.tva.achats_autres_locaux_base - 100.0) < 1e-3
        fodec_row = s.query(AutresTaxesCA).filter_by(declaration_id=dm.id, code=1).first()
        assert fodec_row is not None and abs(fodec_row.montant - 10.0) < 1e-3
        expected_tot = 191.9 - 19.0 + 10.0 + round(1201.9 * 0.002, 3)
        assert abs(dm_f.montant_total - expected_tot) < 1e-2
    finally:
        s.close()


def test_backup_restore_v21_all_tables_new_and_replace(mini_db, tmp_path: Path):
    from societe_backup_manager import export_societe_complete, inspect_societe_backup, restore_societe_complete

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="STE FULL BK", identifiant_fiscal="9999999A/A/M/000")
        s.add(soc)
        s.flush()
        t = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, type_tiers=TypeTiers.SALARIE, nom="Ali")
        s.add(t)
        s.flush()
        dm = DeclarationMensuelle(societe_id=soc.id, mois=5, annee=2026, statut=StatutDeclaration.BROUILLON)
        s.add(dm)
        s.flush()
        ct = ContratLocation(
            societe_id=soc.id, bailleur_tiers_id=t.id, designation_local="Dépôt",
            bailleur_nom="Ali", loyer_mensuel_ht=1000.0, date_debut="2026-01-01", is_actif=True,
        )
        s.add(ct)
        s.flush()
        s.add(AugmentationLoyer(contrat_id=ct.id, date_effet="2026-06-01", ancien_loyer=1000.0, nouveau_loyer=1050.0, taux_pourcentage=5.0))
        fv = FactureVente(declaration_id=dm.id, societe_id=soc.id, client_tiers_id=t.id, client="Ali", facture_numero="FV1", date_facture=datetime(2026, 5, 1), total_ht=1000.0, total_ttc=1190.0)
        fa = FactureAchat(declaration_id=dm.id, societe_id=soc.id, fournisseur_tiers_id=t.id, fournisseur="Ali", facture_numero="FA1", date_facture=datetime(2026, 5, 1), total_ht=2000.0, total_ttc=2380.0, rapprochement_decl_id=dm.id)
        s.add_all([fv, fa])
        s.flush()
        s.add(EcheanceLoyer(contrat_id=ct.id, societe_id=soc.id, annee=2026, mois=5, montant_ht=1000.0, facture_vente_id=fv.id))
        rs = RetenueSource(declaration_id=dm.id, code=4, intitule="Loyer", assiette=1000.0, taux=0.10, montant=100.0)
        s.add(rs)
        s.flush()
        s.add(RetenueDetail(retenue_id=rs.id, declaration_id=dm.id, tiers_id=t.id, contrat_location_id=ct.id, nom_beneficiaire="Ali", code_retenue=4, mois=5, base_retenue=1000.0, taux_retenue=10.0, montant_retenue=100.0))
        s.add(TejSubmissionLog(societe_id=soc.id, declaration_id=dm.id, statut="Déposé sur TEJ"))
        s.add(DeclarationIrppIs(societe_id=soc.id, annee=2026, regime="IS", benefice_fiscal=50000.0))
        s.add(EtatResultatAnnuel(societe_id=soc.id, annee=2026))
        s.add(Immobilisation(societe_id=soc.id, designation="PC", date_acquisition=date(2026, 5, 1), valeur_origine=2000.0, taux_amortissement=33.33, facture_achat_id=fa.id))
        s.add(ChargeDiverse(societe_id=soc.id, annee=2026, mois=5, date_operation=date(2026, 5, 1), libelle="STEG", montant=120.0))
        gr = GrilleSalaire(societe_id=soc.id, nom="G1", actif=True)
        s.add(gr)
        s.flush()
        s.add(GrilleSalaireLigne(grille_id=gr.id, categorie="C1", echelon="E1", salaire_base=900.0))
        s.add(GrilleSalaireVersion(grille_id=gr.id, date_effet=date(2026, 1, 1)))
        s.add(BaremePrimes(societe_id=soc.id, grille_salaire_id=gr.id, date_effet=date(2026, 1, 1), prime_transport=80.0))
        s.add(AugmentationSalariale(societe_id=soc.id, tiers_id=t.id, salarie_nom="Ali", date_effet=date(2026, 5, 1), type_augmentation="SALAIRE_BASE", mode_calcul="POURCENTAGE"))
        s.add(CongeAbsence(societe_id=soc.id, tiers_id=t.id, salarie_nom="Ali", type_absence="CONGE_ANNUEL", date_debut=date(2026, 5, 2), date_fin=date(2026, 5, 3), nb_jours=2.0, annee_paie=2026, mois_paie=5))
        bq = CpBanque(nom="BIAT")
        s.add(bq)
        s.flush()
        cp = CpCompte(societe_id=soc.id, banque_id=bq.id, numero="001", titulaire="STE FULL BK", rib="08000000000000000001")
        s.add(cp)
        s.flush()
        ec = CpEchelonnement(societe_id=soc.id, type="traite", compte_id=cp.id, tiers_id=t.id, montant_total=1000.0, nombre_echeances=2)
        s.add(ec)
        s.flush()
        s.add(CpDocument(societe_id=soc.id, type="traite", compte_id=cp.id, tiers_id=t.id, echelonnement_id=ec.id, montant=500.0))
        s.commit()

        bk = str(tmp_path / "full.gdbackup")
        export_societe_complete(mini_db, soc.id, bk)
        info = inspect_societe_backup(bk)
        assert info["backup_version"] == "2.1"

        db2 = _MiniDB()
        try:
            restore_societe_complete(db2, info["raw_data"], mode="new")
            restore_societe_complete(db2, info["raw_data"], mode="replace")
            s2 = db2.get_session()
            try:
                for mdl in (
                    ContratLocation, AugmentationLoyer, EcheanceLoyer,
                    DeclarationIrppIs, EtatResultatAnnuel, Immobilisation, ChargeDiverse,
                    GrilleSalaire, GrilleSalaireLigne, GrilleSalaireVersion, BaremePrimes,
                    AugmentationSalariale, CongeAbsence, CpCompte, CpEchelonnement, CpDocument,
                    RetenueDetail, TejSubmissionLog,
                ):
                    assert s2.query(mdl).count() == 1, f"Expected 1 {mdl.__name__}"
                fa2 = s2.query(FactureAchat).first()
                rd2 = s2.query(RetenueDetail).first()
                im2 = s2.query(Immobilisation).first()
                el2 = s2.query(EcheanceLoyer).first()
                fv2 = s2.query(FactureVente).first()
                assert fa2 is not None and fa2.rapprochement_decl_id is not None
                assert rd2 is not None and rd2.contrat_location_id is not None
                assert im2 is not None and im2.facture_achat_id == fa2.id
                assert el2 is not None and fv2 is not None and el2.facture_vente_id == fv2.id
            finally:
                s2.close()
        finally:
            db2.engine.dispose()
    finally:
        s.close()


def test_grilles_primes_horaire_sursalaire_and_conges(mini_db):
    from conges_absences_dialog_qt import calculer_solde_conges_salarie
    from grilles_salaires_dialog_qt import (
        avancer_echelon_salarie,
        resoudre_remuneration_a_date,
        simuler_augmentation_salarie,
    )

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="STE RH", identifiant_fiscal="4444444A/A/M/000")
        s.add(soc)
        s.flush()
        g: Any = GrilleSalaire(societe_id=soc.id, nom="Grille H", mode_remuneration="HORAIRE", regime_horaire="48h", actif=True)
        s.add(g)
        s.flush()
        l1 = GrilleSalaireLigne(grille_id=g.id, categorie="Cat 1", echelon="Ech 1", salaire_base=5.0)
        l2 = GrilleSalaireLigne(grille_id=g.id, categorie="Cat 1", echelon="Ech 2", salaire_base=5.2)
        bp = BaremePrimes(societe_id=soc.id, grille_salaire_id=g.id, date_effet=date(2026, 1, 1), prime_transport=100.0, prime_rendement=0.0)
        sal = Tiers(
            societe_id=soc.id, salarie_societe_id=soc.id, type_tiers=TypeTiers.SALARIE, is_salarie=True,
            nom="Salarie Horaire", mode_remuneration="HORAIRE", salaire_base=6.0,
            categorie_salarie="Cat 1", echelon_salarie="Ech 1",
            prime_transport=40.0, prime_rendement=75.0,
            solde_conge_initial=10.0, date_solde_conge_initial=date(2026, 4, 1),
        )
        s.add_all([l1, l2, bp, sal])
        s.commit()

        rem = resoudre_remuneration_a_date(s, sal, 2026, 4, societe_id=soc.id, societe_grille_id=g.id)
        assert rem["prime_transport"] == 100.0 and rem["prime_rendement"] == 75.0

        sim = simuler_augmentation_salarie(sal, "SALAIRE_BASE", "POURCENTAGE", 10.0)
        assert sim["ecart_brut"] > 0 and abs(sim["ecart_brut"] - round(0.6 * 208.0, 3)) < 1e-2

        avancer_echelon_salarie(s, sal, [l1, l2], date_effet=date(2026, 4, 1), societe_id=soc.id)
        assert sal.salaire_base == 6.0

        s.add(CongeAbsence(
            societe_id=soc.id, tiers_id=sal.id, salarie_nom=sal.nom,
            type_absence="CONGE_ANNUEL", date_debut=date(2026, 4, 10), date_fin=date(2026, 4, 11),
            nb_jours=2.0, annee_paie=2026, mois_paie=4, est_payee=True, deduit_solde_conge=True, statut="VALIDE",
        ))
        s.commit()
        solde = calculer_solde_conges_salarie(s, sal, 2026, 4)
        assert solde["pris_mois"] == 2.0 and solde["solde_restant"] == 8.0
    finally:
        s.close()


def test_cnss_excludes_exempted_and_loyers_no_double_count(mini_db):
    from cnss_trimestrielle_dialog_qt import charger_lignes_cnss_depuis_paie
    from contrats_location_dialog_qt import synchroniser_retenues_loyers

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="STE CNSS", identifiant_fiscal="5555555A/A/M/000")
        s.add(soc)
        s.flush()
        dm = DeclarationMensuelle(societe_id=soc.id, mois=4, annee=2026, statut=StatutDeclaration.BROUILLON)
        s.add(dm)
        s.flush()
        s.add_all([
            PaieMensuelle(societe_id=soc.id, declaration_id=dm.id, salarie_nom="Stagiaire CIVP", mois=4, annee=2026, salaire_brut=800.0, taux_cnss=0.0, retenue_cnss=0.0),
            PaieMensuelle(societe_id=soc.id, declaration_id=dm.id, salarie_nom="Salarie Normal", mois=4, annee=2026, salaire_brut=1000.0, taux_cnss=9.68, retenue_cnss=96.8),
        ])
        s.commit()

        rows_cnss, stats_cnss = charger_lignes_cnss_depuis_paie(s, soc.id, 2026, 2)
        assert len(rows_cnss) == 1 and rows_cnss[0]["nom"] == "Salarie Normal"
        assert stats_cnss[4]["nb"] == 1

        c_exo = ContratLocation(
            societe_id=soc.id, designation_local="Local Exo", bailleur_nom="B1",
            loyer_mensuel_ht=1000.0, taux_retenue=0.0, code_retenue=4,
            date_debut="2026-01-01", is_actif=True,
        )
        assert c_exo.calculer_retenue_mois(2026, 4) == (1000.0, 0.0, 0.0)

        c_loy: Any = ContratLocation(
            societe_id=soc.id, designation_local="Bureau", bailleur_nom="Bailleur",
            loyer_mensuel_ht=1000.0, taux_retenue=0.10, code_retenue=4,
            date_debut="2026-01-01", is_actif=True,
        )
        s.add(c_loy)
        s.commit()
        synchroniser_retenues_loyers(s, dm.id)
        s.commit()
        c_loy.code_retenue = 15
        s.commit()
        synchroniser_retenues_loyers(s, dm.id)
        s.commit()

        rs4 = s.query(RetenueSource).filter_by(declaration_id=dm.id, code=4).first()
        rs15 = s.query(RetenueSource).filter_by(declaration_id=dm.id, code=15).first()
        assert (rs4 is None or rs4.montant == 0.0) and rs15 is not None and abs(rs15.montant - 100.0) < 1e-3
    finally:
        s.close()


def test_security_last_admin_otp_lockout_and_tiers_deletable(mini_db):
    from database_pg import DatabaseManager

    s = mini_db.get_session()
    try:
        soc = Societe(raison_sociale="STE SEC", identifiant_fiscal="6666666A/A/M/000")
        s.add(soc)
        s.flush()
        sal: Any = Tiers(societe_id=soc.id, type_tiers=TypeTiers.SALARIE, nom="Sal Sec")
        dm = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026, statut=StatutDeclaration.BROUILLON)
        s.add_all([sal, dm])
        s.flush()
        s.add(PaieMensuelle(societe_id=soc.id, declaration_id=dm.id, tiers_id=sal.id, salarie_nom="Sal Sec", mois=1, annee=2026, salaire_brut=1000.0))

        u_adm: Any = User(username="admin_only", email="adm@test.tn", is_admin=True, is_active=True)
        u_adm.set_password("StrongPass123!")
        u_adm.reset_code = "123456"
        u_adm.reset_code_expires = datetime(2099, 1, 1)
        s.add(u_adm)
        s.commit()

        dm_mgr = DatabaseManager.__new__(DatabaseManager)
        dm_mgr.engine = mini_db.engine
        dm_mgr.Session = mini_db.Session
        dm_mgr.db_type = "sqlite"
        dm_mgr._tables_created = True

        can_del, _reason, counts = dm_mgr.check_tiers_deletable(sal.id, session=s)
        assert not can_del and counts["paies"] == 1

        ok_t, msg_t = dm_mgr.toggle_user_active(u_adm.id)
        assert not ok_t and "dernier administrateur" in msg_t.lower()
        ok_u, msg_u = dm_mgr.update_user(u_adm.id, is_admin=False)
        assert not ok_u and "dernier administrateur" in msg_u.lower()

        msg_r = ""
        for _ in range(5):
            ok_r, msg_r = dm_mgr.confirm_password_reset("adm@test.tn", "000000", "NewPass123!")
            assert not ok_r
        assert "annulé" in msg_r.lower()
        ok_after, _ = dm_mgr.confirm_password_reset("adm@test.tn", "123456", "NewPass123!")
        assert not ok_after
    finally:
        s.close()


def test_cheque_printer_update_document_propagates_to_facture_achat(mini_db):
    import json
    from modules.cheque_printer import database as cp_db

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="STE CP", identifiant_fiscal="7777777A/A/M/000")
        s.add(soc)
        s.flush()
        fourn: Any = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="Fourn CP")
        dm: Any = DeclarationMensuelle(societe_id=soc.id, mois=5, annee=2026, statut=StatutDeclaration.BROUILLON)
        bq: Any = CpBanque(nom="STB")
        s.add_all([fourn, dm, bq])
        s.flush()
        cp: Any = CpCompte(societe_id=soc.id, banque_id=bq.id, numero="002", titulaire="STE CP", rib="10000000000000000001")
        fa: Any = FactureAchat(
            declaration_id=dm.id, societe_id=soc.id, fournisseur_tiers_id=fourn.id,
            fournisseur="Fourn CP", facture_numero="FA-CP-1", date_facture=datetime(2026, 5, 1),
            total_ht=1000.0, total_ttc=1190.0, montant_paye=500.0,
            mode_paiement="Chèque", date_paiement=date(2026, 5, 2), reference_paiement="CHQ-001",
        )
        s.add_all([cp, fa])
        s.flush()
        doc: Any = CpDocument(
            societe_id=soc.id, type="cheque", compte_id=cp.id, tiers_id=fourn.id,
            numero="CHQ-001", montant=500.0, date_emission="2026-05-02",
            donnees_json=json.dumps({"_allocations": [[fa.id, 500.0]]}),
        )
        s.add(doc)
        s.commit()

        cp_db.set_db_manager(mini_db)
        cp_db.update_document(
            doc.id, cp.id, fourn.id, "CHQ-999", 750.0, "Sept cent cinquante",
            "2026-05-15", None, "Tunis", "Correction", donnees_extra={"motif": "Correction"},
        )
        s.expire_all()
        fa_after: Any = s.get(FactureAchat, fa.id)
        assert abs(float(fa_after.montant_paye or 0.0) - 750.0) < 1e-3
        assert fa_after.date_paiement == date(2026, 5, 15)
        assert fa_after.reference_paiement == "CHQ-999"

        # Suppression ultérieure doit annuler les 750 DT mis à jour → retour à 0.0
        cp_db.delete_document(doc.id, annuler_reglement_factures=True)
        s.expire_all()
        fa_rev: Any = s.get(FactureAchat, fa.id)
        assert abs(float(fa_rev.montant_paye or 0.0)) < 1e-3
    finally:
        s.close()


def test_salaire_base_mensuel_equivalent_48h_and_40h():
    from utils_math import salaire_base_mensuel_equivalent

    assert salaire_base_mensuel_equivalent(1000.0, "MENSUEL", "48h") == 1000.0
    assert salaire_base_mensuel_equivalent(5.0, "HORAIRE", "48h") == 1040.0
    assert abs(salaire_base_mensuel_equivalent(6.0, "HORAIRE", "40h") - 1040.0) < 1e-2
    assert salaire_base_mensuel_equivalent(40.0, "JOURNALIER", "48h") == 1040.0
    assert salaire_base_mensuel_equivalent(40.0, "JOURNALIER", "40h") == 880.0


def test_reglement_groupe_rs_prorata_partiel_et_complet(mini_db):
    """Un règlement groupé partiel proratise la base et la RS ; un règlement complet reste à 100 %."""
    from reglement_groupe_dialog_qt import creer_rs_globale_reglement_groupe

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc RS Prorata", identifiant_fiscal="1234567A")
        s.add(soc)
        s.flush()
        fourn: Any = Tiers(
            nom="Fourn RS",
            type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True,
            rs_defaut_taux=1.0,
            rs_defaut_code=9,
        )
        s.add(fourn)
        s.flush()
        d1: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=6)
        s.add(d1)
        s.flush()

        # Facture 1 : 2000 DT TTC (1000 HT + 190 TVA? utilisons 2000 base_0 pour calcul exact)
        fa1: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=d1.id,
            fournisseur_tiers_id=fourn.id,
            fournisseur="Fourn RS",
            facture_numero="FA-PR-1",
            date_facture=date(2026, 6, 5),
            base_0=2000.0,
            total_ht=2000.0,
            total_tva=0.0,
            total_ttc=2000.0,
        )
        fa2: Any = FactureAchat(
            societe_id=soc.id,
            declaration_id=d1.id,
            fournisseur_tiers_id=fourn.id,
            fournisseur="Fourn RS",
            facture_numero="FA-PR-2",
            date_facture=date(2026, 6, 6),
            base_0=2000.0,
            total_ht=2000.0,
            total_tva=0.0,
            total_ttc=2000.0,
        )
        s.add_all([fa1, fa2])
        s.flush()

        # Cas 1 : paiement partiel à 50 % (net attendu = 2000 - 20 = 1980 DT -> on paie 990 DT)
        res_part = creer_rs_globale_reglement_groupe(
            s,
            [fa1.id],
            date_paiement=date(2026, 6, 10),
            reference_paiement="PART-50",
            allocations_map={fa1.id: 990.0},
        )
        assert res_part is not None
        assert abs(res_part["ratio_partiel"] - 0.5) < 1e-4
        assert abs(res_part["base_globale"] - 1000.0) < 1e-2
        assert abs(res_part["rs_globale"] - 10.0) < 1e-2

        # Cas 2 : paiement complet (net = 1980 DT) -> ratio 1.0, base 2000 DT, RS 20 DT
        res_full = creer_rs_globale_reglement_groupe(
            s,
            [fa2.id],
            date_paiement=date(2026, 6, 12),
            reference_paiement="FULL-100",
            allocations_map={fa2.id: 1980.0},
        )
        assert res_full is not None
        assert abs(res_full["ratio_partiel"] - 1.0) < 1e-4
        assert abs(res_full["base_globale"] - 2000.0) < 1e-2
        assert abs(res_full["rs_globale"] - 20.0) < 1e-2
        # Sur paiement partiel, fa1 ne doit PAS être verrouillée par retenue_detail_id (solde encore à payer)
        assert fa1.retenue_detail_id is None
        # Sur paiement complet, fa2 doit être liée au RetenueDetail
        assert fa2.retenue_detail_id == res_full["retenue_detail_id"]
    finally:
        s.close()


def test_sync_import_factures_avoirs_et_sans_double_comptage(mini_db):
    """C1 : synchroniser_declaration_apres_import_factures déduit les avoirs et ne double-compte pas la TVA."""
    from import_factures_simple_qt import synchroniser_declaration_apres_import_factures
    from models import TVA

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc Sync", identifiant_fiscal="2222222B")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=4)
        s.add(decl)
        s.flush()
        # Simuler une TVA pré-existante sur equipements_locaux
        tva_init: Any = TVA(declaration_id=decl.id, achats_equipements_locaux_tva=50.0)
        s.add(tva_init)
        s.flush()

        fa_norm: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="F1",
            facture_numero="FA-1", date_facture=date(2026, 4, 5),
            type_facture="Normal", type_achat="autres_locaux",
            base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_tva=190.0, total_ttc=1190.0,
        )
        fa_avoir: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur="F1",
            facture_numero="AV-1", date_facture=date(2026, 4, 6),
            type_facture="Avoir", type_achat="autres_locaux",
            base_19=200.0, tva_19=38.0, total_ht=200.0, total_tva=38.0, total_ttc=238.0,
        )
        s.add_all([fa_norm, fa_avoir])
        s.flush()

        synchroniser_declaration_apres_import_factures(s, decl.id, "achat")
        tva_after: Any = s.query(TVA).filter_by(declaration_id=decl.id).first()
        # 190 - 38 = 152 (et equipements_locaux remis à 0, pas de double comptage +50)
        assert abs(float(tva_after.achats_autres_locaux_tva or 0.0) - 152.0) < 1e-3
        assert abs(float(tva_after.achats_equipements_locaux_tva or 0.0)) < 1e-3
        assert abs(float(tva_after.total_tva_deductible or 0.0) - 152.0) < 1e-3
    finally:
        s.close()


def test_rectificative_en_chaine_sans_collision(mini_db):
    """C2 : rectifier depuis une 1re rectificative payée attribue numero_rectification = 2 sans IntegrityError."""
    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc Rect Chain", identifiant_fiscal="3333333C")
        s.add(soc)
        s.flush()
        d0: Any = DeclarationMensuelle(
            societe_id=soc.id, annee=2026, mois=5, statut=StatutDeclaration.PAYEE,
        )
        s.add(d0)
        s.flush()

        r1: Any = d0.creer_rectificative(s, "Rectif 1")
        assert r1.numero_rectification == 1
        r1.statut = StatutDeclaration.PAYEE
        s.flush()

        r2: Any = r1.creer_rectificative(s, "Rectif 2")
        s.flush()
        assert r2.numero_rectification == 2
    finally:
        s.close()


def test_ameliorations_immo_auto_cloture_loyers_et_autobackup(mini_db, tmp_path):
    """Couvre #1 (immo auto), #3 (check-list clôture), #4 (loyers timbre + anti-doublon) et #6 (auto-backup rotation)."""
    from achat_facture_dialog_qt import creer_immobilisation_depuis_facture_achat
    from cloture_annuelle_dialog_qt import calculer_bilan_cloture_annuelle
    from contrats_location_dialog_qt import (
        generer_echeances_loyers_mois,
        generer_historique_augmentations_auto,
    )
    from societe_backup_manager import run_auto_backup_all_societes

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc Ameliorations", identifiant_fiscal="4444444D")
        s.add(soc)
        s.flush()
        d1: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=1, statut=StatutDeclaration.PAYEE)
        s.add(d1)
        s.flush()

        # #1 : Facture d'immobilisation -> création auto Immobilisation (HT + TVA ND)
        fa_im: Any = FactureAchat(
            societe_id=soc.id, declaration_id=d1.id, fournisseur="Equip TN",
            facture_numero="IM-01", date_facture=date(2026, 1, 10),
            type_achat="immobilisations", base_19=5000.0, tva_19=950.0,
            tva_19_non_ded=True, total_ht=5000.0, total_tva=950.0, total_ttc=5950.0,
        )
        s.add(fa_im)
        s.flush()
        im: Any = creer_immobilisation_depuis_facture_achat(s, fa_im)
        assert im.facture_achat_id == fa_im.id
        assert abs(float(im.valeur_origine or 0.0) - 5950.0) < 1e-3

        # #3 : Check-list clôture annuelle
        bilan = calculer_bilan_cloture_annuelle(s, soc.id, 2026)
        assert bilan["fa_immo_non_inscrites"] == 0
        assert bilan["nb_total"] == 6

        # #4 : Loyer PRODUIT inclut timbre 1.000 DT dans TTC (RS calculée hors timbre)
        ct: Any = ContratLocation(
            societe_id=soc.id, designation_local="Local A", bailleur_nom="Locataire",
            loyer_initial_ht=1000.0, loyer_mensuel_ht=1000.0,
            date_debut="2025-01-01", is_actif=True, sens_contrat="PRODUIT",
            soumis_tva=True, taux_tva=19.0, taux_retenue=0.10,
            taux_augmentation=5.0, periodicite_augmentation="Annuelle (1 an)",
        )
        s.add(ct)
        s.flush()
        echs = generer_echeances_loyers_mois(s, soc.id, 2026, 1)
        assert len(echs) == 1
        ech0: Any = echs[0]
        assert abs(float(ech0.montant_ttc or 0.0) - 1191.0) < 1e-3
        assert abs(float(ech0.montant_rs or 0.0) - 119.0) < 1e-3

        # Augmentation manuelle au 2026-01-05 (±15 j de 2026-01-01) -> aucun doublon créé
        s.add(AugmentationLoyer(
            contrat_id=ct.id, date_effet="2026-01-05",
            ancien_loyer=1000.0, nouveau_loyer=1060.0, taux_pourcentage=6.0, motif="Manuelle",
        ))
        s.flush()
        created_augs = generer_historique_augmentations_auto(s, ct, date(2026, 2, 1))
        assert len(created_augs) == 0
        assert abs(float(ct.loyer_mensuel_ht or 0.0) - 1060.0) < 1e-3
        s.commit()

        # #6 : Auto-backup + rotation keep_last=2
        bk_dir = tmp_path / "auto_bk"
        r_bk = run_auto_backup_all_societes(mini_db, str(bk_dir), keep_last=2)
        assert r_bk["exported"] == 1
        assert not r_bk["errors"]
        assert len(list(bk_dir.glob("*.gdbackup"))) == 1
    finally:
        s.close()


def test_lot_a_taux_0_5_pdf_et_code33_xml(tmp_path):
    """M5/M9 : taux 0.5 % (Code 30) ne doit jamais être multiplié par 100 ; M6/M7 : import XML Code 33 RSTVA25."""
    from retenues_etat_pdf import RetenuesEtatPDF
    from import_tej_qt import read_tej_xml_string
    from export_tej import DGI_TO_TEJ_OPERATION

    gen = RetenuesEtatPDF(None, output_dir=str(tmp_path))
    # 0.5 % stocké en % (0.5) ou en décimal (0.005) -> toujours "0.5 %"
    assert gen._taux_str(30, 0.5) == "0.5 %"
    assert gen._taux_str(30, 0.005) == "0.5 %"
    # 1.5 % stocké en % (1.5) ou en décimal (0.015) -> toujours "1.5 %"
    assert gen._taux_str(32, 1.5) == "1.5 %"
    assert gen._taux_str(32, 0.015) == "1.5 %"
    # Code 34 (RS TVA 100 %) -> 1.0 reste 100.0 %
    assert gen._taux_str(34, 1.0) == "100.0 %"

    # M7 : alignement DGI_TO_TEJ_OPERATION avec constants.py
    assert DGI_TO_TEJ_OPERATION[18] == "RS5_000001"  # Dividendes PP
    assert DGI_TO_TEJ_OPERATION[20] == "RS8_000001"  # Jetons de présence
    assert DGI_TO_TEJ_OPERATION[26] == "RS6_000002"  # Cession immeubles
    assert DGI_TO_TEJ_OPERATION[48] == "RS11_000001" # Jeux & loteries

    # M6 : import XML TEJ Code 33 avec TaxeAdditionnelle RSTVA25
    xml_c33 = """<?xml version="1.0" encoding="utf-8"?>
    <DeclarationsRS VersionSchema="1.0">
      <Declarant><Identifiant>1234567A</Identifiant></Declarant>
      <ReferenceDeclaration><AnneeDepot>2026</AnneeDepot><MoisDepot>03</MoisDepot></ReferenceDeclaration>
      <AjouterCertificats>
        <Certificat>
          <Beneficiaire>
            <IdTaxpayer><MatriculeFiscal><Identifiant>7654321B</Identifiant><CategorieContribuable>PM</CategorieContribuable></MatriculeFiscal></IdTaxpayer>
            <NometprenonOuRaisonsociale>Fourn Public</NometprenonOuRaisonsociale>
          </Beneficiaire>
          <DatePayement>15/03/2026</DatePayement>
          <Ref_certif_chez_declarant>C33-001</Ref_certif_chez_declarant>
          <ListeOperations>
            <Operation IdTypeOperation="RS7_000001">
              <MontantHT>1000000</MontantHT><TauxTVA>19</TauxTVA><MontantTVA>190000</MontantTVA>
              <MontantTTC>1190000</MontantTTC><MontantRS>47500</MontantRS>
              <TaxeAdditionnelle Code="RSTVA25" Taux="25">47500</TaxeAdditionnelle>
              <MontantNetServi>1142500</MontantNetServi>
            </Operation>
          </ListeOperations>
          <TotalPayement>
            <TotalMontantHT>1000000</TotalMontantHT><TotalMontantTVA>190000</TotalMontantTVA>
            <TotalMontantTTC>1190000</TotalMontantTTC><TotalMontantRS>47500</TotalMontantRS>
          </TotalPayement>
        </Certificat>
      </AjouterCertificats>
    </DeclarationsRS>"""
    certs = read_tej_xml_string(xml_c33)
    assert len(certs) == 1
    assert certs[0]["code_attribue"] == 33
    assert abs(certs[0]["taux_attribue"] - 0.25) < 1e-4


def test_lot_a_reglement_partiel_solde_final_sans_fantome(mini_db):
    """M8 : après 2 règlements partiels (50 % + 50 %) avec 2 RetenueDetail, le solde résiduel est 0.000 D."""
    from reglement_groupe_dialog_qt import creer_rs_globale_reglement_groupe, calculer_reste_a_payer_factures

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc M8", identifiant_fiscal="8888888M")
        s.add(soc)
        s.flush()
        fourn: Any = Tiers(
            nom="Fourn M8", type_tiers=TypeTiers.FOURNISSEUR,
            rs_applicable=True, rs_defaut_taux=0.5, rs_defaut_code=30,
        )
        s.add(fourn)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=5)
        s.add(decl)
        s.flush()
        # Facture 2000 DT TTC, taux 0.5 % (Code 30) -> RS totale = 10.000 DT, Net dû = 1990.000 DT
        fa: Any = FactureAchat(
            societe_id=soc.id, declaration_id=decl.id, fournisseur_tiers_id=fourn.id,
            fournisseur="Fourn M8", facture_numero="FA-M8", date_facture=date(2026, 5, 2),
            base_0=2000.0, total_ht=2000.0, total_tva=0.0, total_ttc=2000.0,
        )
        s.add(fa)
        s.flush()

        # 1er règlement partiel : 995 DT (50 % du net) -> RS partielle = 5.000 DT
        r1 = creer_rs_globale_reglement_groupe(
            s, [fa.id], date_paiement=date(2026, 5, 10),
            reference_paiement="M8-P1", allocations_map={fa.id: 995.0},
        )
        assert r1 is not None
        assert abs(r1["rs_globale"] - 5.0) < 1e-2
        fa.montant_paye = 995.0
        s.flush()

        # 2e règlement final : 995 DT -> RS résiduelle = 5.000 DT et liaison retenue_detail_id
        r2 = creer_rs_globale_reglement_groupe(
            s, [fa.id], date_paiement=date(2026, 5, 20),
            reference_paiement="M8-P2", allocations_map={fa.id: 995.0},
        )
        assert r2 is not None
        fa.montant_paye = 1990.0
        fa.retenue_detail_id = r2["retenue_detail_id"]
        s.flush()

        rows = calculer_reste_a_payer_factures(s, "achat", [fa.id])
        row_fa = next(x for x in rows if x["id"] == fa.id)
        # Les 2 RS (5 + 5 = 10 DT) sont bien déduites -> net_du = 1990, reste = 0.000 DT (aucun solde fantôme)
        assert abs(row_fa["net_du"] - 1990.0) < 1e-2
        assert abs(row_fa["reste"]) < 1e-2
    finally:
        s.close()


def test_lot_a_loyer_produit_facture_sans_double_comptage(mini_db):
    """M15 : un loyer PRODUIT dont l'échéance est déjà facturée en FactureVente n'est pas double-compté."""
    from models import ContratLocation, EcheanceLoyer, FactureVente
    from etat_resultat_dialog_qt import calculer_etat_resultat_annuel

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc M15", identifiant_fiscal="9999999L")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=1)
        s.add(decl)
        s.flush()
        ct: Any = ContratLocation(
            societe_id=soc.id, designation_local="Local Loué", bailleur_nom="Client Loc",
            loyer_initial_ht=1000.0, loyer_mensuel_ht=1000.0,
            date_debut="2026-01-01", date_fin="2026-02-28",
            is_actif=True, sens_contrat="PRODUIT",
        )
        s.add(ct)
        s.flush()
        fv: Any = FactureVente(
            societe_id=soc.id, declaration_id=decl.id, client="Client Loc",
            facture_numero="FV-LOY-1", date_facture=date(2026, 1, 5),
            base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_tva=190.0, total_ttc=1190.0,
        )
        s.add(fv)
        s.flush()
        # Janvier est facturé en FactureVente ; Février ne l'est pas
        ech1: Any = EcheanceLoyer(
            contrat_id=ct.id, societe_id=soc.id, annee=2026, mois=1,
            sens_contrat="PRODUIT", montant_ht=1000.0, facture_vente_id=fv.id,
        )
        s.add(ech1)
        s.flush()

        res = calculer_etat_resultat_annuel(s, soc.id, 2026)
        # Ventes HT = 1000 (Janvier) ; Loyers produits non facturés = 1000 (Février seulement, pas 2000 !)
        assert abs(res["ventes_ht"] - 1000.0) < 1e-2
        assert abs(res["loyers_produits_annuels"] - 1000.0) < 1e-2
    finally:
        s.close()


def test_lot_b_tcl_export_fodec_negatif_hsup_journalier_et_conges(mini_db):
    """Lot B : TCL Export 0.1 % + FODEC négatif borné, H.Sup journalier invariant, continuité solde congés."""
    from models import AutresTaxesCA, CongeAbsence, FactureVente
    from paie_engine import calculer_brut_depuis_pointage
    from conges_absences_dialog_qt import calculer_solde_conges_salarie

    # 1. Paie JOURNALIER : taux horaire H.Sup (Art. 90) indépendant du nombre de jours ouvrables du mois (24 vs 27)
    r24 = calculer_brut_depuis_pointage(
        salaire_base_ref=80.0, primes_ref=0.0, jours_travailles=24.0,
        heures_sup=10.0, base_jours=24.0, regime_horaire="48h", mode_remuneration="JOURNALIER",
    )
    r27 = calculer_brut_depuis_pointage(
        salaire_base_ref=80.0, primes_ref=0.0, jours_travailles=27.0,
        heures_sup=10.0, base_jours=27.0, regime_horaire="48h", mode_remuneration="JOURNALIER",
    )
    assert abs(r24["montant_heures_sup"] - r27["montant_heures_sup"]) < 1e-3

    s = mini_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc LotB", identifiant_fiscal="5555555B")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=2)
        s.add(decl)
        s.flush()

        # 2. TCL Export = 0.1 % (et non 0.2 %) + FODEC négatif ne réduit pas montant_total
        fv_exp: Any = FactureVente(
            societe_id=soc.id, declaration_id=decl.id, client="Client Export",
            facture_numero="EX-1", date_facture=date(2026, 2, 5),
            type_facture="Normal", type_vente="export",
            ventes_export=10000.0, total_ht=10000.0, total_tva=0.0, total_ttc=10000.0,
        )
        fodec_neg: Any = AutresTaxesCA(
            declaration_id=decl.id, code=1, intitule="FODEC", base=-500.0, taux=0.01, montant=-5.0,
        )
        s.add_all([fv_exp, fodec_neg])
        s.flush()
        decl.calculate_total()
        # 10 000 DT Export × 0.1 % = 10.000 DT (et FODEC -5.0 ignoré)
        assert abs(float(decl.montant_total or 0.0) - 10.0) < 1e-3

        # 3. Continuité solde de congés après le mois de date_solde_conge_initial
        sal: Any = Tiers(
            societe_id=soc.id, salarie_societe_id=soc.id, nom="Salarie Conge",
            type_tiers=TypeTiers.SALARIE, is_salarie=True,
            solde_conge_initial=10.0, date_solde_conge_initial=date(2026, 1, 1),
        )
        s.add(sal)
        s.flush()
        # 2 jours pris en janvier (mois du solde initial)
        s.add(CongeAbsence(
            societe_id=soc.id, tiers_id=sal.id, salarie_nom="Salarie Conge", annee_paie=2026, mois_paie=1,
            type_absence="CONGE_ANNUEL", date_debut=date(2026, 1, 10), date_fin=date(2026, 1, 11),
            nb_jours=2.0, est_payee=True, deduit_solde_conge=True, statut="VALIDE",
        ))
        s.flush()
        jan = calculer_solde_conges_salarie(s, sal, 2026, 1)
        fev = calculer_solde_conges_salarie(s, sal, 2026, 2)
        assert abs(jan["solde_restant"] - 8.0) < 1e-2
        # En février, solde_anterieur doit rester 8.0 (les 2j de janvier ne disparaissent plus !)
        assert abs(fev["solde_anterieur"] - 8.0) < 1e-2
    finally:
        s.close()
