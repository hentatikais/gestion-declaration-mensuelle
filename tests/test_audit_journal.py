# -*- coding: utf-8 -*-
import json
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from audit_journal import install_audit_listeners, log_user_transaction
from compat_bridge import set_current_user
from models import AuditTransaction, Base, Societe, Tiers, TypeTiers


class _MiniDb:
    def __init__(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        install_audit_listeners(self.Session)

    def get_session(self):
        return self.Session()


def test_audit_auto_crud_and_explicit_log():
    db = _MiniDb()
    set_current_user({"id": 7, "username": "kais", "full_name": "Kais Hentati", "role": "admin"})

    # 1. Explicit CONNEXION
    log_user_transaction(db, "CONNEXION", "Session", "Ouverture de session (kais)")

    # 2. CREATION + MODIFICATION + SUPPRESSION automatiques
    s = db.get_session()
    try:
        soc = Societe(raison_sociale="STE AUDIT TEST", identifiant_fiscal="1234567A/A/M/000")
        s.add(soc)
        s.commit()

        sal = Tiers(
            societe_id=soc.id,
            salarie_societe_id=soc.id,
            type_tiers=TypeTiers.SALARIE,
            is_salarie=True,
            nom="BEN ALI Sami",
            cin="01234567",
        )
        s.add(sal)
        s.commit()

        # Modification
        sal.nom = "BEN ALI Sami Mohamed"  # type: ignore[assignment]
        s.commit()

        # Suppression
        s.delete(sal)
        s.commit()

        logs = s.query(AuditTransaction).order_by(AuditTransaction.id.asc()).all()
        actions = [(l.action, l.module) for l in logs]
        assert ("CONNEXION", "Session") in actions
        assert ("CREATION", "Société / Dossier") in actions
        assert ("CREATION", "Tiers / Salarié") in actions
        assert ("MODIFICATION", "Tiers / Salarié") in actions
        assert ("SUPPRESSION", "Tiers / Salarié") in actions

        mod_log = [l for l in logs if l.action == "MODIFICATION" and l.module == "Tiers / Salarié"][0]
        assert mod_log.username == "kais"
        assert mod_log.societe_nom == "STE AUDIT TEST"
        diff = json.loads(str(mod_log.details_json))
        assert diff["nom"]["avant"] == "BEN ALI Sami"
        assert diff["nom"]["apres"] == "BEN ALI Sami Mohamed"
    finally:
        s.close()
        set_current_user(None)


def test_audit_journal_dialog_headless():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from audit_journal_dialog_qt import AuditJournalDialogQt

    app = QApplication.instance() or QApplication([])
    db = _MiniDb()
    set_current_user({"id": 1, "username": "admin", "full_name": "Administrateur", "role": "admin"})
    try:
        log_user_transaction(db, "CONNEXION", "Session", "Connexion test")
        s = db.get_session()
        soc = Societe(raison_sociale="STE DIALOG", identifiant_fiscal="7654321B/A/M/000")
        s.add(soc)
        s.commit()
        s.close()

        dlg = AuditJournalDialogQt(None, db, is_admin=True)
        assert dlg._table.rowCount() >= 2
        assert int(dlg._kpi_labels["total"].text()) >= 2
        dlg._table.selectRow(0)
        dlg._on_row_selected()
        dlg.close()
    finally:
        set_current_user(None)


def test_audit_journal_personal_vs_granted_permission():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from audit_journal_dialog_qt import AuditJournalDialogQt
    from permissions_manager import (
        ACCESS_RO,
        can_view_all_audit_transactions,
        default_permissions,
        serialize_permissions,
    )

    app = QApplication.instance() or QApplication([])
    db = _MiniDb()

    # Créer des transactions pour 2 utilisateurs distincts
    set_current_user({"id": 10, "username": "alice", "full_name": "Alice", "role": "user"})
    log_user_transaction(db, "CONNEXION", "Session", "Connexion Alice")
    set_current_user({"id": 11, "username": "bob", "full_name": "Bob", "role": "user"})
    log_user_transaction(db, "CONNEXION", "Session", "Connexion Bob")
    set_current_user(None)

    # 1. Utilisateur standard sans droit accordé -> uniquement ses transactions
    u_alice = SimpleNamespace(username="alice", is_admin=False, role="user", permissions_json=None)
    assert can_view_all_audit_transactions(u_alice) is False
    dlg_perso = AuditJournalDialogQt(None, db, is_admin=False, current_username="alice", can_view_all=False)
    assert dlg_perso._table.rowCount() == 1
    assert not dlg_perso._cb_user.isEnabled()
    dlg_perso.close()

    # 2. Utilisateur avec droit 'audit_journal' accordé -> voit tous les utilisateurs
    perms = default_permissions()
    perms["feature_levels"]["audit_journal"] = ACCESS_RO
    u_alice_granted = SimpleNamespace(
        username="alice", is_admin=False, role="user", permissions_json=serialize_permissions(perms)
    )
    assert can_view_all_audit_transactions(u_alice_granted) is True
    dlg_all = AuditJournalDialogQt(None, db, is_admin=False, current_username="alice", can_view_all=True)
    assert dlg_all._table.rowCount() == 2
    assert dlg_all._cb_user.isEnabled()
    dlg_all.close()

    # 3. Administrateur -> toujours accès global
    u_admin = SimpleNamespace(username="admin", is_admin=True, role="admin", permissions_json=None)
    assert can_view_all_audit_transactions(u_admin) is True
