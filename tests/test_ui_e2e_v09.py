# -*- coding: utf-8 -*-
"""
Tests d'interface utilisateur (GUI-in-the-Loop) et bout-en-bout (E2E) — GestionDéclarations v0.9.

Couvre les parcours complets réels dans PySide6 :
  1. Société (PM Télédécl. 20 / PM Papier 28 / PP 15) -> Calendrier des Échéances
  2. Paie Mensuelle (CNSS sal. + patronale) -> Auto-création Tiers Salarié + Sync RS/TFP/FOPROLOS
  3. Immobilisations + Frais Généraux -> État de Résultat Comptable & Fiscal -> IRPP / IS & 3 Acomptes
  4. Règlement Facture Achat : RS forcée < 1000 DT + Quote-part proportionnelle multi-factures
  5. Fenêtre À propos (3 onglets + diagnostic), Logs rotatifs, i18n FR/AR(RTL)/EN
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, cast
import pytest

from database_pg import DatabaseManager
from models import (
    Societe, DeclarationMensuelle, FactureVente, FactureAchat,
    PaieMensuelle, RetenueSource, RetenueDetail, TFP, FOPROLOS,
    Immobilisation, ChargeDiverse, Tiers, TypeTiers, StatutDeclaration,
)


def _new_db(tmp_path, name: str) -> DatabaseManager:
    db = DatabaseManager(db_path=str(tmp_path / name), db_type="sqlite")
    db.create_tables()
    return db


def test_e2e_societe_nature_teledeclaration_and_echeances_ui(qapp_session, tmp_path):
    """E2E 1 : Nature dossier (PM/PP) + Télédéclaration -> délai auto 20 / 28 / 15 dans l'UI."""
    from echeances_fiscales_dialog_qt import EcheancesFiscalesDialogQt
    from tabs_qt.societes_tab_qt import SocietesTabQt

    db = _new_db(tmp_path, "e2e_echeances.db")
    sess = db.get_session()
    assert sess is not None
    s_pm_td = Societe(raison_sociale="PM TELEDECL", identifiant_fiscal="1111111A/A/M/000", nature_dossier="PM", teledeclaration=True)
    s_pm_pap = Societe(raison_sociale="PM PAPIER", identifiant_fiscal="2222222B/A/M/000", nature_dossier="PM", teledeclaration=False)
    s_pp = Societe(raison_sociale="PP LIBERAL", identifiant_fiscal="3333333C/A/P/000", nature_dossier="PP", teledeclaration=False)
    sess.add_all([s_pm_td, s_pm_pap, s_pp])
    sess.commit()
    id_td = cast(int, s_pm_td.id)
    id_pap = cast(int, s_pm_pap.id)
    id_pp = cast(int, s_pp.id)
    sess.close()

    # Vérifier l'onglet Sociétés (affichage colonne Nature)
    tab = SocietesTabQt(db)
    assert tab._soc_table.rowCount() == 3
    natures = [
        it.text() for r in range(tab._soc_table.rowCount())
        if (it := tab._soc_table.item(r, 2)) is not None
    ]
    assert "🏢 PM" in natures and "👤 PP" in natures
    tab.close()

    # Vérifier présélection automatique 20 / 28 / 15 dans EcheancesFiscalesDialogQt
    d_td = EcheancesFiscalesDialogQt(None, db, societe_id=id_td, annee=2026)
    assert d_td._combo_regime.currentData() == 20
    d_td.close()

    d_pap = EcheancesFiscalesDialogQt(None, db, societe_id=id_pap, annee=2026)
    assert d_pap._combo_regime.currentData() == 28
    d_pap.close()

    d_pp = EcheancesFiscalesDialogQt(None, db, societe_id=id_pp, annee=2026)
    assert d_pp._combo_regime.currentData() == 15
    d_pp.close()


def test_e2e_paie_ui_tiers_and_sync_rs_tfp_foprolos(qapp_session, tmp_path):
    """E2E 2 : Paie Mensuelle -> auto-création Tiers Salarié + synchro RS Code 1, TFP & FOPROLOS."""
    from paie_dialog_qt import PaieDialogQt, calculer_ligne_paie, synchroniser_paie_vers_declaration

    db = _new_db(tmp_path, "e2e_paie.db")
    sess = db.get_session()
    assert sess is not None
    soc = Societe(raison_sociale="STE PAIE SARL", identifiant_fiscal="4444444D/A/M/000", type_activite="Services")
    sess.add(soc)
    sess.flush()
    decl = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026, statut=StatutDeclaration.BROUILLON)
    sess.add(decl)
    sess.commit()
    decl_id = cast(int, decl.id)
    soc_id = cast(int, soc.id)
    sess.close()

    dlg = PaieDialogQt(None, db, declaration_id=decl_id)
    lp = calculer_ligne_paie(2000.0, taux_cnss_pct=9.18, taux_cnss_patronale_pct=16.57, chef_famille=True, nb_enfants=1)

    sess = db.get_session()
    assert sess is not None
    payload: dict[str, Any] = {
        "tiers_id": None,
        "salarie_nom": "Mohamed Ben Ali",
        "cin": "1234567",
        "salaire_brut": 2000.0,
        "taux_cnss": 9.18,
        "retenue_cnss": lp["retenue_cnss"],
        "taux_cnss_patronale": 16.57,
        "cnss_patronale": lp["cnss_patronale"],
        "salaire_imposable": lp["salaire_imposable"],
        "rs_irpp": lp["rs_irpp"],
        "css_salarie": lp["css_salarie"],
        "net_a_payer": lp["net_a_payer"],
        "soumis_tfp": True,
        "soumis_foprolos": True,
    }
    tid = dlg._ensure_salarie_tiers(sess, payload)
    assert tid is not None
    payload["tiers_id"] = tid
    sess.add(PaieMensuelle(declaration_id=decl_id, societe_id=soc_id, mois=3, annee=2026, **payload))
    sess.flush()

    sync_res = synchroniser_paie_vers_declaration(sess, decl_id)
    sess.commit()

    # Vérifier auto-création Tiers Salarié avec CIN zfill(8)
    t_sal = sess.get(Tiers, tid)
    assert t_sal is not None
    assert t_sal.type_tiers == TypeTiers.SALARIE
    assert t_sal.cin == "01234567"

    # Vérifier RS Code 1, TFP (2%) et FOPROLOS (1%)
    rs1 = sess.query(RetenueSource).filter_by(declaration_id=decl_id, code=1).first()
    tfp = sess.query(TFP).filter_by(declaration_id=decl_id).first()
    fop = sess.query(FOPROLOS).filter_by(declaration_id=decl_id).first()
    assert rs1 is not None and rs1.assiette == pytest.approx(lp["salaire_imposable"])
    assert tfp is not None and tfp.reste_a_payer == pytest.approx(40.0)
    assert fop is not None and fop.contribution_due == pytest.approx(20.0)
    assert sync_res["nb_salaries"] == 1
    sess.close()

    # Recharger l'UI et vérifier l'affichage des totaux
    dlg._load_data()
    assert dlg._table.rowCount() == 1
    assert "Coût Emp." in dlg._lbl_totals.text()
    dlg.close()


def test_e2e_chaine_comptable_etat_resultat_et_irpp_is_ui(qapp_session, tmp_path):
    """E2E 3 : Immobilisations + Frais Généraux -> État de Résultat -> IRPP / IS & 3 Acomptes."""
    from immobilisations_dialog_qt import ImmobilisationsDialogQt
    from charges_diverses_dialog_qt import ChargesDiversesDialogQt
    from etat_resultat_dialog_qt import EtatResultatDialogQt
    from irpp_is_acomptes_dialog_qt import IrppIsAcomptesDialogQt

    db = _new_db(tmp_path, "e2e_resultat.db")
    sess = db.get_session()
    assert sess is not None
    soc = Societe(raison_sociale="STE COMPTA SARL", identifiant_fiscal="5555555E/A/M/000", nature_dossier="PM")
    sess.add(soc)
    sess.flush()
    decl = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026)
    sess.add(decl)
    sess.flush()
    sess.add(FactureVente(
        declaration_id=decl.id, societe_id=soc.id, client="CLI", facture_numero="FV-1",
        date_facture=datetime(2026, 1, 10), total_ht=120000.0, total_tva=22800.0, total_ttc=142800.0,
    ))
    sess.add(FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, fournisseur="FRN", facture_numero="FA-1",
        type_achat="Autres achats locaux", date_facture=datetime(2026, 1, 12),
        total_ht=50000.0, total_tva=9500.0, total_ttc=59500.0,
    ))
    sess.add(Immobilisation(
        societe_id=soc.id, designation="Camionnette", date_acquisition="2026-01-01",
        valeur_origine=40000.0, taux_amortissement=20.0, est_voiture_sup_9cv=False,
    ))
    sess.add(Immobilisation(
        societe_id=soc.id, designation="Berline 11CV", date_acquisition="2026-01-01",
        valeur_origine=50000.0, taux_amortissement=20.0, est_voiture_sup_9cv=True,
    ))
    sess.add(ChargeDiverse(
        societe_id=soc.id, annee=2026, mois=2, date_operation="2026-02-05",
        type_flux="CHARGE_EXPLOITATION", categorie="Amendes", libelle="Amende",
        montant=1000.0, non_deductible_fiscal=True,
    ))
    sess.commit()
    soc_id = cast(int, soc.id)
    sess.close()

    # 1. Ouvrir Immobilisations & vérifier 2 lignes
    d_immo = ImmobilisationsDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert d_immo._table.rowCount() == 2
    d_immo.close()

    # 2. Ouvrir Frais Généraux & vérifier 1 ligne
    d_ch = ChargesDiversesDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert d_ch._table.rowCount() == 1
    d_ch.close()

    # 3. Ouvrir État de Résultat & vérifier RC / RF
    d_er = EtatResultatDialogQt(None, db, societe_id=soc_id, annee=2026)
    # Ventes 120000 - Achats 50000 - Amort (8000+10000) - Amende 1000 = 51000 RC
    # RF = 51000 + Reint (10000 >9CV + 1000 amende) = 62000
    assert d_er._last_res["resultat_comptable"] == pytest.approx(51000.0)
    assert d_er._last_res["resultat_fiscal"] == pytest.approx(62000.0)
    d_er._save_data(silent=True)
    d_er.close()

    # 4. Ouvrir IRPP / IS & Acomptes, saisir impôt N-1 et calculer 3 × 30%
    d_is = IrppIsAcomptesDialogQt(None, db, societe_id=soc_id, annee=2026)
    d_is._sp_ben_is.setValue(62000.0)
    d_is._sp_impot_n1.setValue(10000.0)
    d_is._fill_acomptes_30pct()
    assert d_is._ac_widgets[0][0].value() == pytest.approx(3000.0)
    assert d_is._ac_widgets[1][0].value() == pytest.approx(3000.0)
    assert d_is._ac_widgets[2][0].value() == pytest.approx(3000.0)
    d_is.close()


def test_e2e_reglement_rs_grouped_and_under_1000_ui(qapp_session, tmp_path):
    """E2E 4 : Règlement Facture Achat — quote-part RS multi-factures & RS forcée < 1 000 DT."""
    from achat_facture_dialog_qt import AchatFactureDialogQt

    db = _new_db(tmp_path, "e2e_regl_rs.db")
    sess = db.get_session()
    assert sess is not None
    soc = Societe(raison_sociale="STE RS", identifiant_fiscal="6666666F/A/M/000")
    sess.add(soc)
    sess.flush()
    decl = DeclarationMensuelle(societe_id=soc.id, mois=4, annee=2026)
    sess.add(decl)
    sess.flush()
    rs = RetenueSource(declaration_id=decl.id, code=9, intitule="Marchés 1%", assiette=1200.0, taux=0.01, montant=12.0)
    sess.add(rs)
    sess.flush()
    rd = RetenueDetail(
        retenue_id=rs.id, declaration_id=decl.id, nom_beneficiaire="FRN GROUPE",
        base_retenue=1200.0, taux_retenue=0.01, montant_retenue=12.0,
    )
    sess.add(rd)
    sess.flush()
    fa1 = FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, fournisseur="FRN GROUPE",
        facture_numero="F-G1", total_ht=336.134, total_tva=63.866, total_ttc=400.0,
        retenue_detail_id=rd.id,
    )
    fa2 = FactureAchat(
        declaration_id=decl.id, societe_id=soc.id, fournisseur="FRN GROUPE",
        facture_numero="F-G2", total_ht=672.269, total_tva=127.731, total_ttc=800.0,
        retenue_detail_id=rd.id,
    )
    sess.add_all([fa1, fa2])
    sess.commit()
    fa1_id = cast(int, fa1.id)
    decl_id = cast(int, decl.id)
    sess.close()

    # Ouvrir la facture 1 (400 / 1200 -> quote-part RS = 4.000 D, Net = 396.000 D)
    sess = db.get_session()
    assert sess is not None
    f_obj = sess.get(FactureAchat, fa1_id)
    assert f_obj is not None
    sess.expunge(f_obj)
    sess.close()

    dlg = AchatFactureDialogQt(None, db, decl_id, facture=f_obj)
    rs_m, net_m, info = dlg._compute_rs_and_net(400.0)
    assert rs_m == pytest.approx(4.0)
    assert net_m == pytest.approx(396.0)
    assert "groupé (2 fact." in info
    assert dlg._btn_declarer_rs.isEnabled() is False
    dlg.close()


def test_e2e_about_logs_and_i18n_rtl_ui(qapp_session):
    """E2E 5 : Fenêtre À propos (3 onglets), LogsViewerDialog et bascule i18n FR/AR(RTL)/EN."""
    from PySide6.QtCore import Qt
    from logs_about_qt import AboutDialog, LogsViewerDialog
    import i18n

    try:
        i18n.set_language("ar", persist=False)
        about_ar = AboutDialog()
        assert about_ar.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert len(about_ar._sys_info_text.splitlines()) >= 7
        about_ar.close()

        i18n.set_language("en", persist=False)
        about_en = AboutDialog()
        assert about_en.layoutDirection() == Qt.LayoutDirection.LeftToRight
        about_en.close()

        logs_dlg = LogsViewerDialog(None, mode="recent")
        assert logs_dlg._text is not None
        logs_dlg.close()
    finally:
        i18n.set_language("fr", persist=False)
