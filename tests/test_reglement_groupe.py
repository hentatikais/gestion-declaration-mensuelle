# -*- coding: utf-8 -*-
"""Tests du dialogue et des helpers de règlement groupé (avoirs & RS manuelle < 1000 DT)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Base,
    DeclarationMensuelle,
    FactureAchat,
    RetenueDetail,
    Societe,
    Tiers,
    TypeTiers,
)
from reglement_groupe_dialog_qt import (
    ReglementGroupeDialogQt,
    appliquer_reglement_groupe,
    calculer_detail_tva_factures,
    calculer_reste_a_payer_factures,
    creer_rs_globale_reglement_groupe,
    repartir_montant_fifo,
)


def _setup_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _FakeDB:
        def get_session(self):
            return Session()

    return _FakeDB()


def test_reglement_groupe_affiche_et_impute_les_avoirs():
    """Les avoirs doivent apparaître avec un montant négatif, être déduits du net à régler
    et de l'assiette TVA/RS lors du règlement groupé."""
    db = _setup_db()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="STE RG", identifiant_fiscal="1234567A", activite="Commerce")
        s.add(soc)
        s.flush()
        frn: Any = Tiers(
            societe_id=soc.id,
            nom="FRN AVOIR",
            type_tiers=TypeTiers.FOURNISSEUR,
            identifiant_fiscal="7654321B",
            rs_applicable=True,
            rs_defaut_taux=1.0,
        )
        s.add(frn)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2026)
        s.add(decl)
        s.flush()

        fa: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="FA-10",
            date_facture=datetime(2026, 12, 2),
            type_facture="Normal",
            base_19=1000.0,
            tva_19=190.0,
            total_ht=1000.0,
            total_tva=190.0,
            timbre=1.0,
            total_ttc=1191.0,
        )
        av: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="AV-10",
            date_facture=datetime(2026, 12, 5),
            type_facture="Avoir",
            base_19=200.0,
            tva_19=38.0,
            total_ht=200.0,
            total_tva=38.0,
            timbre=0.0,
            total_ttc=238.0,
        )
        s.add_all([fa, av])
        s.commit()
        fids = [int(fa.id), int(av.id)]

    with db.get_session() as s:
        rows = calculer_reste_a_payer_factures(s, "Achat", fids)
        assert len(rows) == 2
        row_av = next(r for r in rows if r["is_avoir"])
        row_fa = next(r for r in rows if not r["is_avoir"])
        assert row_av["ttc"] == -238.0
        # RS déduite sur l'avoir : -238 * 1% = -2.380 -> net_du = -235.620
        assert row_av["rs_tej"] == -2.380
        assert row_av["reste"] == -235.620
        assert "[AVOIR]" in row_av["numero"]
        assert row_fa["ttc"] == 1191.0
        assert row_fa["rs_tej"] == 11.900
        # RS nette = 11.900 - 2.380 = 9.520 (= (1190 - 238) * 1%)
        assert round(row_fa["rs_tej"] + row_av["rs_tej"], 3) == 9.520

        # Répartition FIFO avec avoir : 943.480 D versés + 235.620 D avoir = 1179.100 D couverts
        alloc = repartir_montant_fifo(rows, 943.480)
        assert alloc[row_av["id"]] == -235.620
        assert alloc[row_fa["id"]] == row_fa["reste"]

        # Détail TVA net d'avoir : 1000 - 200 = 800 HT, 190 - 38 = 152 TVA
        tranches = calculer_detail_tva_factures(s, fids)
        assert len(tranches) == 1
        assert tranches[0]["ht"] == 800.0
        assert tranches[0]["tva"] == 152.0
        assert tranches[0]["ttc"] == 952.0

        # Application du règlement groupé : montant_paye imputé sur l'avoir et total_regle net
        nb, tot_net = appliquer_reglement_groupe(
            s,
            "Achat",
            [(row_fa["id"], row_fa["reste"]), (row_av["id"], row_av["reste"])],
            mode_paiement="Chèque",
            date_paiement=date(2026, 12, 20),
            reference_paiement="CHQ-99",
        )
        s.commit()
        assert nb == 2
        assert round(tot_net, 3) == 943.480

        av_db: Any = s.query(FactureAchat).filter_by(id=row_av["id"]).first()
        assert av_db.montant_paye == 235.620
        # Une fois imputé, l'avoir n'a plus de reste négatif
        rows_after = calculer_reste_a_payer_factures(s, "Achat", fids)
        row_av_after = next(r for r in rows_after if r["is_avoir"])
        assert row_av_after["reste"] == 0.0


def test_reglement_groupe_rs_manuelle_facture_moins_1000():
    """Une facture < 1000 DT doit permettre la saisie manuelle d'une RS dans le dialogue
    et la création effective de la RetenueDetail globale."""
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])

    db = _setup_db()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="STE MINI", identifiant_fiscal="1234567A", activite="Services")
        s.add(soc)
        s.flush()
        frn: Any = Tiers(
            societe_id=soc.id,
            nom="FRN PETITE FAC",
            type_tiers=TypeTiers.FOURNISSEUR,
            identifiant_fiscal="9876543C",
            rs_applicable=True,
            rs_defaut_taux=1.0,
        )
        s.add(frn)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2026)
        s.add(decl)
        s.flush()
        fa: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="FA-500",
            date_facture=datetime(2026, 12, 10),
            type_facture="Normal",
            base_19=500.0,
            tva_19=95.0,
            total_ht=500.0,
            total_tva=95.0,
            timbre=1.0,
            total_ttc=596.0,
        )
        s.add(fa)
        s.commit()
        fid = int(fa.id)

    dlg = ReglementGroupeDialogQt(None, db, sens="Achat", facture_ids=[fid])
    assert len(dlg._rows) == 1
    # Initialement < 1000 DT -> RS auto = 0.0, mais le spinbox RS est éditable
    sp_rs = dlg._row_rs_spins[0]
    assert sp_rs is not None
    assert sp_rs.value() == 0.0

    # Saisie manuelle de 5.950 DT (1% de 595 DT hors timbre)
    sp_rs.setValue(5.950)
    assert dlg._rows[0]["rs_tej"] == 5.950
    assert dlg._rows[0]["reste"] == round(596.0 - 5.950, 3)
    assert dlg._chk_create_rs.isEnabled() is True

    # Création effective de la RetenueDetail malgré TTC < 1000 DT
    with db.get_session() as s:
        res = creer_rs_globale_reglement_groupe(
            s,
            [fid],
            date_paiement=date(2026, 12, 22),
            reference_paiement="VIR-500",
            montant_rs_manuel=5.950,
            forcer_sous_seuil=True,
            taux_rs_manuel=1.0,
        )
        s.commit()
        assert res is not None
        assert res["rs_globale"] == 5.950
        det: Any = s.query(RetenueDetail).filter_by(id=res["retenue_detail_id"]).first()
        assert det is not None
        assert det.montant_retenue == 5.950


def test_historique_paiements_affiche_reglement_groupe_especes_existant():
    """Les règlements en espèces déjà enregistrés sur FactureAchat (groupés ou unitaires)
    doivent apparaître dans list_documents() / HistoriqueView (net d'avoirs)."""
    from modules.cheque_printer import database as cp_db
    from modules.cheque_printer import societe_context

    db = _setup_db()
    with db.get_session() as s:
        soc: Any = Societe(raison_sociale="STE TEST", identifiant_fiscal="1234567A", activite="Commerce")
        s.add(soc)
        s.flush()
        frn: Any = Tiers(
            societe_id=soc.id,
            nom="STE LAMASSET",
            type_tiers=TypeTiers.FOURNISSEUR,
            identifiant_fiscal="1637409R",
        )
        s.add(frn)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2026)
        s.add(decl)
        s.flush()
        fa1: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="SF-1",
            date_facture=datetime(2026, 12, 1),
            type_facture="Normal",
            total_ttc=1000.0,
            montant_paye=1000.0,
            mode_paiement="Espèces",
            date_paiement=date(2026, 12, 15),
            reference_paiement="ESP-01",
        )
        av1: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="AV-1",
            date_facture=datetime(2026, 12, 5),
            type_facture="Avoir",
            total_ttc=200.0,
            montant_paye=200.0,
            mode_paiement="Espèces",
            date_paiement=date(2026, 12, 15),
            reference_paiement="ESP-01",
        )
        fa2: Any = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=frn.id,
            fournisseur=frn.nom,
            facture_numero="SF-2",
            date_facture=datetime(2026, 12, 10),
            type_facture="Normal",
            total_ttc=2500.0,
            montant_paye=2500.0,
            mode_paiement="Virement",
            date_paiement=date(2026, 12, 18),
            reference_paiement="VIR-02",
        )
        s.add_all([fa1, av1, fa2])
        s.commit()
        soc_id = int(soc.id)
        frn_id = int(frn.id)

    cp_db.set_db_manager(db)
    societe_context.definir(soc_id, "STE TEST")
    docs_esp = cp_db.list_documents(type_filter="especes", tiers_id=frn_id, societe_id=soc_id)
    assert len(docs_esp) == 1
    assert docs_esp[0]["tiers_nom"] == "STE LAMASSET"
    assert docs_esp[0]["montant"] == 800.0
    assert docs_esp[0]["numero"] == "ESP-01"
    assert "SF-1" in docs_esp[0]["motif"]

    docs_vir = cp_db.list_documents(type_filter="virement", tiers_id=frn_id, societe_id=soc_id)
    assert len(docs_vir) == 1
    assert docs_vir[0]["montant"] == 2500.0
    assert docs_vir[0]["numero"] == "VIR-02"
    assert "SF-2" in docs_vir[0]["motif"]

