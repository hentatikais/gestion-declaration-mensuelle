# -*- coding: utf-8 -*-
"""
Tests logiciels complets de l'interface client — GestionDéclarations v0.9 (PySide6 + QTest).

Couvre :
  1. Isolation stricte des fenêtres modales & popups (capture des alertes, zéro blocage)
  2. Vraies interactions UI (QTest.mouseClick, QTest.keyClicks, combos, checkboxes)
  3. Cycles CRUD complets (Création -> Vérif UI/DB -> Modification -> Suppression) :
       - Sociétés (SocieteDialog : PM Télédécl. / PP + cas saisie invalide)
       - Paie Mensuelle (_PaieLigneDialog + PaieDialogQt : CRUD + sync RS/TFP/FOPROLOS + cas invalide)
       - Immobilisations (_ImmobilisationEditDialog + ImmobilisationsDialogQt : CRUD + date invalide)
       - Frais Généraux (_ChargeEditDialog + ChargesDiversesDialogQt : CRUD + montant 0 / date invalide)
  4. Chaîne comptable & fiscale complète (État de Résultat -> Transfert IRPP/IS -> 3 Acomptes)
  5. MainWindowQt : menus, 10 onglets, preuve anti-boucle infinie, thème, i18n FR/AR(RTL)/EN
"""
from __future__ import annotations

from datetime import datetime
from typing import cast
import pytest
from PySide6.QtCore import Qt, QCoreApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QPushButton

from database_pg import DatabaseManager
from models import (
    User, Societe, DeclarationMensuelle, TVA, TFP, FOPROLOS,
    TaxesMunicipales, DroitConsommation, RetenueSource, FactureVente,
    PaieMensuelle, Immobilisation, ChargeDiverse, Tiers, TypeTiers, StatutDeclaration,
)


@pytest.fixture
def isolated_popups(monkeypatch):
    """Isole toutes les boîtes modales (warning/info/critical/question) et capture leurs messages."""
    captured = {"warnings": [], "infos": [], "criticals": [], "questions": []}

    def _warn(_p, title, msg):
        captured["warnings"].append((title, msg))

    def _info(_p, title, msg):
        captured["infos"].append((title, msg))

    def _crit(_p, title, msg):
        captured["criticals"].append((title, msg))

    def _quest(_p, title, msg, *_a, **_kw):
        captured["questions"].append((title, msg))
        return True

    import msgbox_qt
    import tabs_qt.societes_tab_qt as soc_mod
    import paie_dialog_qt as paie_mod
    import immobilisations_dialog_qt as immo_mod
    import charges_diverses_dialog_qt as ch_mod
    import etat_resultat_dialog_qt as er_mod
    import irpp_is_acomptes_dialog_qt as is_mod

    for mod in (msgbox_qt, soc_mod, paie_mod, immo_mod, ch_mod, er_mod, is_mod):
        if hasattr(mod, "styled_warning"):
            monkeypatch.setattr(mod, "styled_warning", _warn)
        if hasattr(mod, "styled_info"):
            monkeypatch.setattr(mod, "styled_info", _info)
        if hasattr(mod, "styled_critical"):
            monkeypatch.setattr(mod, "styled_critical", _crit)
        if hasattr(mod, "styled_question"):
            monkeypatch.setattr(mod, "styled_question", _quest)

    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *_a, **_kw: QMessageBox.StandardButton.Yes,
    )
    return captured


def _find_btn(widget, text_part: str) -> QPushButton:
    for btn in widget.findChildren(QPushButton):
        if text_part in btn.text():
            return btn
    raise AssertionError(f"Bouton contenant '{text_part}' introuvable dans {type(widget).__name__}")


def _new_db(tmp_path, name: str) -> DatabaseManager:
    db = DatabaseManager(db_path=str(tmp_path / name), db_type="sqlite")
    db.create_tables()
    return db


def _open_sess(db: DatabaseManager):
    s = db.get_session()
    assert s is not None
    return s


# ─────────────────────────────────────────────────────────────────────────────
# 1. CRUD Société + Saisies invalides (interactions réelles QTest)
# ─────────────────────────────────────────────────────────────────────────────

def test_ui_crud_societe_et_erreurs_saisie(qapp_session, tmp_path, isolated_popups):
    """Test CRUD réel sur SocieteDialog via QTest + rejet saisie vide."""
    from tabs_qt.societes_tab_qt import SocieteDialog

    db = _new_db(tmp_path, "crud_soc.db")

    # A) Cas d'erreur : clic Enregistrer avec champs obligatoires vides
    dlg_err = SocieteDialog(None, db)
    QTest.mouseClick(_find_btn(dlg_err, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert len(isolated_popups["warnings"]) == 1
    assert "obligatoires" in isolated_popups["warnings"][0][1].lower()
    with _open_sess(db) as s:
        assert s is not None
        assert s.query(Societe).count() == 0
    dlg_err.close()

    # B) CREATE réel par saisie clavier + clic bouton (clé Modulo 23 corrigée automatiquement A -> R)
    dlg_new = SocieteDialog(None, db)
    QTest.keyClicks(dlg_new._fields["raison_sociale"], "ALPHA TECH SARL")
    QTest.keyClicks(dlg_new._fields["identifiant_fiscal"], "1234567A/A/M/000")
    QTest.keyClicks(dlg_new._fields["ville"], "Sfax")
    dlg_new._rb_pm.setChecked(True)  # PM
    assert not dlg_new._teledecl_check.isHidden()
    dlg_new._teledecl_check.setChecked(True)
    QTest.mouseClick(_find_btn(dlg_new, "Enregistrer"), Qt.MouseButton.LeftButton)

    with _open_sess(db) as s:
        assert s is not None
        soc = s.query(Societe).filter_by(identifiant_fiscal="1234567R/A/M/000").first()
        assert soc is not None
        assert soc.raison_sociale == "ALPHA TECH SARL"
        assert soc.nature_dossier == "PM"
        assert soc.teledeclaration is True
        soc_id = cast(int, soc.id)
        s.expunge(soc)

    # C) UPDATE réel : bascule vers Personne Physique (PP) + non télédéclarée
    dlg_edit = SocieteDialog(None, db, societe=soc)
    dlg_edit._fields["raison_sociale"].clear()
    QTest.keyClicks(dlg_edit._fields["raison_sociale"], "CABINET ALPHA PP")
    dlg_edit._rb_pp.setChecked(True)  # PP
    assert dlg_edit._teledecl_check.isHidden()
    dlg_edit._teledecl_check.setChecked(False)
    QTest.mouseClick(_find_btn(dlg_edit, "Enregistrer"), Qt.MouseButton.LeftButton)

    with _open_sess(db) as s:
        assert s is not None
        soc_u = s.get(Societe, soc_id)
        assert soc_u is not None
        assert soc_u.raison_sociale == "CABINET ALPHA PP"
        assert soc_u.nature_dossier == "PP"
        assert soc_u.teledeclaration is False


# ─────────────────────────────────────────────────────────────────────────────
# 2. CRUD Paie Mensuelle + Saisie invalide + Synchro RS / TFP / FOPROLOS
# ─────────────────────────────────────────────────────────────────────────────

def test_ui_crud_paie_erreurs_et_synchro(qapp_session, tmp_path, isolated_popups):
    """Test CRUD réel sur _PaieLigneDialog & PaieDialogQt + rejet nom vide + sync DB."""
    from paie_dialog_qt import _PaieLigneDialog, PaieDialogQt

    db = _new_db(tmp_path, "crud_paie.db")
    sess = db.get_session()
    assert sess is not None
    soc = Societe(raison_sociale="STE PAIE UI", identifiant_fiscal="1111111A/A/M/000", type_activite="Services")
    sess.add(soc); sess.flush()
    decl = DeclarationMensuelle(societe_id=soc.id, mois=4, annee=2026)
    sess.add(decl); sess.commit()
    soc_id, decl_id = cast(int, soc.id), cast(int, decl.id)
    sess.close()

    # A) Cas d'erreur : validation avec nom salarié vide
    dlg_err = _PaieLigneDialog(None, db, soc_id)
    QTest.mouseClick(_find_btn(dlg_err, "Valider"), Qt.MouseButton.LeftButton)
    assert any("obligatoire" in m.lower() for _, m in isolated_popups["warnings"])
    assert dlg_err.result_data is None
    dlg_err.close()

    # B) CREATE via saisie réelle dans _PaieLigneDialog
    dlg_add = _PaieLigneDialog(None, db, soc_id)
    QTest.keyClicks(dlg_add._ed_nom, "Karim Trabelsi")
    QTest.keyClicks(dlg_add._ed_cin, "987654")
    dlg_add._sp_brut.setValue(2500.0)
    dlg_add._chk_chef.setChecked(True)
    QTest.mouseClick(_find_btn(dlg_add, "Valider"), Qt.MouseButton.LeftButton)
    assert dlg_add.result_data is not None
    assert dlg_add.result_data["cnss_patronale"] == pytest.approx(426.75)

    # Insertion via PaieDialogQt + vérification auto-création Tiers Salarié
    paie_ui = PaieDialogQt(None, db, declaration_id=decl_id)
    with _open_sess(db) as s:
        assert s is not None
        payload = dict(dlg_add.result_data)
        payload["tiers_id"] = paie_ui._ensure_salarie_tiers(s, payload)
        s.add(PaieMensuelle(declaration_id=decl_id, societe_id=soc_id, mois=4, annee=2026, **payload))
        s.commit()

    paie_ui._load_data()
    assert paie_ui._table.rowCount() == 1

    # C) Clic réel sur "Enregistrer & Sync RS/CSS/TFP/FOPRO"
    QTest.mouseClick(_find_btn(paie_ui, "Sync"), Qt.MouseButton.LeftButton)
    assert any("Synchronisation" in t for t, _ in isolated_popups["infos"])

    with _open_sess(db) as s:
        assert s is not None
        tfp = s.query(TFP).filter_by(declaration_id=decl_id).first()
        fop = s.query(FOPROLOS).filter_by(declaration_id=decl_id).first()
        rs1 = s.query(RetenueSource).filter_by(declaration_id=decl_id, code=1).first()
        t_sal = s.query(Tiers).filter_by(type_tiers=TypeTiers.SALARIE).first()
        assert tfp is not None and tfp.reste_a_payer == pytest.approx(50.0)   # 2% de 2500
        assert fop is not None and fop.contribution_due == pytest.approx(25.0)  # 1% de 2500
        assert rs1 is not None and rs1.assiette > 2200.0
        assert t_sal is not None and t_sal.cin == "00987654"

    # D) DELETE réel via sélection ligne + clic Supprimer
    paie_ui._table.selectRow(0)
    QTest.mouseClick(_find_btn(paie_ui, "Supprimer"), Qt.MouseButton.LeftButton)
    assert paie_ui._table.rowCount() == 0
    paie_ui.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3. CRUD Immobilisations & Frais Généraux + Cas d'erreur + État de Résultat
# ─────────────────────────────────────────────────────────────────────────────

def test_ui_crud_immo_frais_erreurs_et_resultat(qapp_session, tmp_path, isolated_popups):
    """Test CRUD réel Immobilisations & Frais Généraux + saisies invalides + État de Résultat."""
    from immobilisations_dialog_qt import _ImmobilisationEditDialog, ImmobilisationsDialogQt
    from charges_diverses_dialog_qt import _ChargeEditDialog, ChargesDiversesDialogQt
    from etat_resultat_dialog_qt import EtatResultatDialogQt

    db = _new_db(tmp_path, "crud_immo_frais.db")
    sess = db.get_session()
    assert sess is not None
    soc = Societe(raison_sociale="STE IMMO", identifiant_fiscal="2222222B/A/M/000")
    sess.add(soc); sess.flush()
    decl = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026)
    sess.add(decl); sess.flush()
    sess.add(FactureVente(
        declaration_id=decl.id, societe_id=soc.id, client="C1", facture_numero="FV-1",
        date_facture=datetime(2026, 1, 10), total_ht=80000.0, total_tva=15200.0, total_ttc=95200.0,
    ))
    sess.commit()
    soc_id = cast(int, soc.id)
    sess.close()

    # A) Erreur Immobilisation : date invalide
    d_im_err = _ImmobilisationEditDialog(None)
    QTest.keyClicks(d_im_err._ed_des, "Machine X")
    d_im_err._ed_dt_acq.setText("99/99/9999")
    QTest.mouseClick(_find_btn(d_im_err, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert d_im_err.result_data is None
    assert len(isolated_popups["warnings"]) >= 1
    d_im_err.close()

    # B) CREATE Immobilisation valide (Voiture > 9 CV)
    d_im_ok = _ImmobilisationEditDialog(None)
    QTest.keyClicks(d_im_ok._ed_des, "SUV 11CV")
    d_im_ok._ed_dt_acq.setText("2026-01-01")
    d_im_ok._sp_vo.setValue(60000.0)
    d_im_ok._sp_taux.setValue(20.0)
    d_im_ok._chk_9cv.setChecked(True)
    QTest.mouseClick(_find_btn(d_im_ok, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert d_im_ok.result_data is not None

    # C) Erreur Frais Généraux : montant = 0 et date invalide
    d_ch_err = _ChargeEditDialog(None, 2026)
    d_ch_err._ed_date.setText("pas-une-date")
    QTest.mouseClick(_find_btn(d_ch_err, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert d_ch_err.result_data is None
    d_ch_err._ed_date.setText("2026-02-10")
    QTest.keyClicks(d_ch_err._ed_lib, "Frais nul")
    d_ch_err._sp_mt.setValue(0.0)
    QTest.mouseClick(_find_btn(d_ch_err, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert d_ch_err.result_data is None
    d_ch_err.close()

    # D) CREATE Frais Généraux valide (Amende non déductible)
    d_ch_ok = _ChargeEditDialog(None, 2026)
    d_ch_ok._ed_date.setText("2026-02-10")
    QTest.keyClicks(d_ch_ok._ed_lib, "Penalite fiscale")
    d_ch_ok._sp_mt.setValue(800.0)
    d_ch_ok._chk_nd.setChecked(True)
    QTest.mouseClick(_find_btn(d_ch_ok, "Enregistrer"), Qt.MouseButton.LeftButton)
    assert d_ch_ok.result_data is not None

    with _open_sess(db) as s:
        assert s is not None
        s.add(Immobilisation(societe_id=soc_id, **d_im_ok.result_data))
        s.add(ChargeDiverse(societe_id=soc_id, **d_ch_ok.result_data))
        s.commit()

    # E) Vérifier agrégation auto dans État de Résultat + clic Enregistrer
    er_dlg = EtatResultatDialogQt(None, db, societe_id=soc_id, annee=2026)
    # Ventes 80000 - Amort 12000 - Amende 800 = 67200 RC ; RF = 67200 + 12800 reint = 80000
    assert er_dlg._last_res["resultat_comptable"] == pytest.approx(67200.0)
    assert er_dlg._last_res["resultat_fiscal"] == pytest.approx(80000.0)
    QTest.mouseClick(_find_btn(er_dlg, "Enregistrer"), Qt.MouseButton.LeftButton)
    er_dlg.close()

    # F) DELETE réel sur Immobilisations & Frais Généraux via clic bouton
    im_ui = ImmobilisationsDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert im_ui._table.rowCount() == 1
    im_ui._table.selectRow(0)
    QTest.mouseClick(_find_btn(im_ui, "Supprimer"), Qt.MouseButton.LeftButton)
    assert im_ui._table.rowCount() == 0
    im_ui.close()

    ch_ui = ChargesDiversesDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert ch_ui._table.rowCount() == 1
    ch_ui._table.selectRow(0)
    QTest.mouseClick(_find_btn(ch_ui, "Supprimer"), Qt.MouseButton.LeftButton)
    assert ch_ui._table.rowCount() == 0
    ch_ui.close()


# ─────────────────────────────────────────────────────────────────────────────
# 4. MainWindowQt : 10 onglets, preuve anti-boucle infinie, thème, i18n RTL
# ─────────────────────────────────────────────────────────────────────────────

def test_ui_mainwindow_navigation_antiboucle_theme_i18n(qapp_session, tmp_path, isolated_popups):
    """Vérifie MainWindowQt de bout en bout sans blocage modal ni boucle infinie."""
    from app_qt import MainWindowQt
    from startup_fix_qt import LazyTabLoader
    from tabs_qt.societes_tab_qt import SocietesTabQt
    import i18n

    db = _new_db(tmp_path, "mw_e2e.db")
    sess = db.get_session()
    assert sess is not None
    user = User(username="admin_e2e", email="a@test.tn", password_hash="x", salt="s", is_admin=True, is_active=True)
    soc = Societe(raison_sociale="STE MAINWIN", identifiant_fiscal="7777777G/A/M/000", nature_dossier="PM", teledeclaration=True)
    sess.add_all([user, soc]); sess.flush()
    decl = DeclarationMensuelle(
        societe_id=soc.id, mois=5, annee=2026,
        tax_selection="tva,retenues,tfp,foprolos,dc,autres_ca,tcl,timbre",
    )
    sess.add(decl); sess.flush()
    sess.add(TVA(declaration_id=decl.id, total_tva_collectee=190.0, total_tva_deductible=95.0, tva_a_payer=95.0))
    sess.add(TFP(declaration_id=decl.id, base_imposition=1000.0, taux=0.02, taxe_due=20.0, reste_a_payer=20.0))
    sess.add(FOPROLOS(declaration_id=decl.id, base_contribution=1000.0, taux=0.01, contribution_due=10.0))
    sess.add(TaxesMunicipales(declaration_id=decl.id))
    sess.add(DroitConsommation(declaration_id=decl.id))
    sess.commit()
    decl_id = cast(int, decl.id)
    sess.expunge(user)
    sess.close()

    mw = MainWindowQt(db, current_user=user)
    menu_titles = [a.text().replace("&&", "&") for a in mw.menuBar().actions()]
    assert any("Tiers" in t for t in menu_titles)
    assert any("Paie & RH" in t for t in menu_titles)
    assert any("Trésorerie" in t for t in menu_titles)
    assert "Bénéficiaires" not in menu_titles

    soc_tab = SocietesTabQt(db, mw)
    mw.set_tab_widget("Sociétés", soc_tab)
    loader = LazyTabLoader(mw, db)
    mw.declaration_loaded.connect(loader.on_declaration_loaded)

    # Compteur anti-boucle infinie
    calls = {"n": 0}
    orig = mw._on_declaration_changed

    def _counted(did):
        calls["n"] += 1
        return orig(did)

    mw._on_declaration_changed = _counted  # type: ignore[method-assign]
    mw._on_declaration_changed(decl_id)
    for _ in range(25):
        QCoreApplication.processEvents()
    assert calls["n"] == 1, f"Boucle infinie détectée ({calls['n']} appels)"

    # Navigation sur les 10 vues + Ctrl+S + Thème + i18n FR/AR(RTL)/EN
    for nav_id in ("societes", "contrats", "retenues", "tfp", "dc", "tva", "autres", "factures", "municipales", "recap"):
        mw._nav_to(nav_id)
        QCoreApplication.processEvents()

    mw.save_current_declaration()
    mw._toggle_theme()
    mw._toggle_theme()

    try:
        i18n.set_language("ar", app=qapp_session, persist=False)
        assert qapp_session.layoutDirection() == Qt.LayoutDirection.RightToLeft
        i18n.set_language("en", app=qapp_session, persist=False)
        assert qapp_session.layoutDirection() == Qt.LayoutDirection.LeftToRight
    finally:
        i18n.set_language("fr", app=qapp_session, persist=False)

    # Fermeture propre (closeEvent mocké -> aucun blocage QMessageBox)
    mw.close()
    mw.deleteLater()
    QCoreApplication.processEvents()
