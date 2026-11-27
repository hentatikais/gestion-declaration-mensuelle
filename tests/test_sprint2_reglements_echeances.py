# -*- coding: utf-8 -*-
"""Tests unitaires Sprint 2 : suivi règlements factures + calendrier échéances fiscales."""
from datetime import date, datetime
from typing import Any
import pytest

from database_pg import DatabaseManager
from models import Societe, DeclarationMensuelle, FactureAchat, FactureVente, Tiers, TypeTiers, StatutDeclaration
from echeances_fiscales_dialog_qt import (
    compute_deadline,
    evaluate_echeance_status,
    EcheancesFiscalesDialogQt,
)


def test_compute_deadline_pm_and_pp():
    assert compute_deadline(2026, 1, 28) == date(2026, 2, 28)
    assert compute_deadline(2026, 12, 28) == date(2027, 1, 28)
    assert compute_deadline(2026, 5, 15) == date(2026, 6, 15)


def test_evaluate_echeance_status():
    today = date(2026, 5, 25)
    assert evaluate_echeance_status("PAYEE", date(2026, 4, 28), today)[0] == "ok"
    assert evaluate_echeance_status("VALIDEE", date(2026, 4, 28), today)[0] == "ok"
    assert evaluate_echeance_status("BROUILLON", date(2026, 4, 28), today)[0] == "retard"
    assert evaluate_echeance_status(None, date(2026, 5, 28), today)[0] == "proche"
    assert evaluate_echeance_status(None, date(2026, 6, 28), today)[0] == "avenir"


def test_reglements_factures_et_echeances_dialog(qapp_session, tmp_path):
    db_file = str(tmp_path / "test_sprint2.db")
    db = DatabaseManager(db_path=db_file, db_type="sqlite")
    db.create_tables()

    session = db.get_session()
    assert session is not None
    soc = Societe(raison_sociale="STE SPRINT2", identifiant_fiscal="1234567A/M/000")
    session.add(soc)
    session.flush()

    t = Tiers(societe_id=soc.id, type_tiers=TypeTiers.FOURNISSEUR, nom="FOURN SPRINT2")
    session.add(t)
    session.flush()

    d1 = DeclarationMensuelle(
        societe_id=soc.id, mois=1, annee=2026,
        statut=StatutDeclaration.PAYEE, montant_total=1250.5,
        notes="Déposée dans les délais",
    )
    d2 = DeclarationMensuelle(
        societe_id=soc.id, mois=2, annee=2026,
        statut=StatutDeclaration.BROUILLON, montant_total=800.0,
    )
    session.add_all([d1, d2])
    session.flush()

    fa = FactureAchat(
        declaration_id=d1.id, societe_id=soc.id, fournisseur_tiers_id=t.id,
        fournisseur="FOURN SPRINT2", facture_numero="FA-01",
        date_facture=datetime(2026, 1, 10), total_ht=1000.0, total_tva=190.0, total_ttc=1191.0,
        montant_paye=500.0, mode_paiement="Virement",
        date_echeance=date(2026, 2, 10), date_paiement=date(2026, 1, 20),
    )
    fv = FactureVente(
        declaration_id=d1.id, societe_id=soc.id, client_tiers_id=t.id,
        client="FOURN SPRINT2", facture_numero="FV-01",
        date_facture=datetime(2026, 1, 12), total_ht=2000.0, total_tva=380.0, total_ttc=2381.0,
        montant_paye=2381.0, mode_paiement="Chèque",
        date_paiement=date(2026, 1, 15),
    )
    session.add_all([fa, fv])
    session.commit()
    soc_id_raw: Any = soc.id
    soc_id: int = int(soc_id_raw)
    fa_id, fv_id = fa.id, fv.id
    session.close()

    # Vérifier la persistance des règlements
    session = db.get_session()
    assert session is not None
    fa_db = session.get(FactureAchat, fa_id)
    fv_db = session.get(FactureVente, fv_id)
    assert fa_db is not None and fv_db is not None
    assert fa_db.montant_paye == 500.0
    assert fa_db.mode_paiement == "Virement"
    assert fa_db.date_echeance == date(2026, 2, 10)
    assert fv_db.montant_paye == 2381.0
    assert fv_db.mode_paiement == "Chèque"
    session.close()

    # Vérifier l'ouverture du dialogue Calendrier des Échéances
    dlg = EcheancesFiscalesDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert dlg._table.rowCount() == 12
    it_note = dlg._table.item(0, 6)
    assert it_note is not None and "Déposée dans les délais" in it_note.text()
    dlg.close()
