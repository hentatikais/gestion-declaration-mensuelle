# -*- coding: utf-8 -*-
"""Tests des interfaces dédiées par module (`module_launchers_qt.py`)."""
from __future__ import annotations

import os
import sys
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models import Base, Societe
from module_launchers_qt import (
    MODULE_INTERFACES,
    VALID_MODULE_IDS,
    ModuleHubDialogQt,
    ModuleShellWindowQt,
    parse_cli_module_arg,
)


def test_parse_cli_module_arg_et_registre():
    assert len(MODULE_INTERFACES) == 9
    for expected in ("complet", "fiscalite", "commercial", "pos", "restauration", "comptabilite", "paie", "recouvrement", "tresorerie"):
        assert expected in VALID_MODULE_IDS

    assert parse_cli_module_arg([]) == (False, None)
    assert parse_cli_module_arg(["--hub"]) == (True, None)
    assert parse_cli_module_arg(["--pos"]) == (False, "pos")
    assert parse_cli_module_arg(["--module=commercial"]) == (False, "commercial")
    assert parse_cli_module_arg(["--module", "comptabilite"]) == (False, "comptabilite")
    assert parse_cli_module_arg(["--module=inexistant"]) == (False, None)


def test_module_hub_et_shells_qt_offscreen(qapp_session):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    soc: Any = Societe(raison_sociale="MULTI MODULES SARL", identifiant_fiscal="8888888/F/M/000")
    s.add(soc)
    s.commit()
    sid = int(soc.id)
    s.close()

    class _DB:
        def get_session(self):
            return Session()

    dbm = _DB()

    hub = ModuleHubDialogQt(None)
    assert hub.selected_module_id is None
    hub.close()

    for mid in ("commercial", "pos", "comptabilite", "recouvrement", "paie", "tresorerie"):
        win = ModuleShellWindowQt(module_id=mid, db_manager=dbm, societe_id=sid)
        assert win._embedded_widget is not None
        win._clear_host()
        win.close()

    eng.dispose()
