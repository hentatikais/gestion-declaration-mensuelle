# -*- coding: utf-8 -*-
"""Tests unitaires du système de Packs activables (`packs_manager.py`, `compat_bridge.py`)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def test_packs_defaults_and_toggle(monkeypatch, tmp_path):
    import config_manager
    import packs_manager as pm

    fake_cfg = tmp_path / "app_state.json"
    monkeypatch.setattr(config_manager, "CONFIG_FILE", fake_cfg)

    # 1. Par défaut : tous les packs sont activés (rétrocompatibilité)
    assert set(pm.get_enabled_packs()) == set(pm.ALL_PACK_IDS)
    assert pm.is_pack_enabled(pm.PACK_RECOUVREMENT) is True
    assert pm.is_tab_enabled_by_packs("tva") is True
    assert pm.is_feature_enabled_by_packs("paie") is True

    # 2. Activation Pack Paie & RH seule (Socle toujours inclus automatiquement)
    res = pm.set_enabled_packs([pm.PACK_PAIE_RH])
    assert res == [pm.PACK_SOCLE, pm.PACK_PAIE_RH]
    assert pm.is_pack_enabled(pm.PACK_SOCLE) is True
    assert pm.is_pack_enabled(pm.PACK_PAIE_RH) is True
    assert pm.is_pack_enabled(pm.PACK_FISCALITE) is False
    assert pm.is_pack_enabled(pm.PACK_RECOUVREMENT) is False

    # Mapping onglets & features
    assert pm.is_tab_enabled_by_packs("societes") is True
    assert pm.is_tab_enabled_by_packs("tva") is False
    assert pm.is_tab_enabled_by_packs("factures") is False
    assert pm.is_feature_enabled_by_packs("paie") is True
    assert pm.is_feature_enabled_by_packs("recouvrement") is False
    assert pm.is_feature_enabled_by_packs("export_tej") is False


def test_pack_activation_keys_hmac():
    import packs_manager as pm

    k = pm.generate_pack_activation_key([pm.PACK_FISCALITE, pm.PACK_PAIE_RH])
    assert k.startswith("GD-FISC-PAIE-")
    decoded = pm.decode_pack_activation_key(k)
    assert decoded == [pm.PACK_SOCLE, pm.PACK_FISCALITE, pm.PACK_PAIE_RH]

    # Clé altérée -> rejetée
    tampered = k[:-1] + ("0" if k[-1] != "0" else "1")
    assert pm.decode_pack_activation_key(tampered) is None
    assert pm.decode_pack_activation_key("INVALID-KEY") is None


def test_require_feature_blocks_disabled_pack(monkeypatch, tmp_path):
    import compat_bridge
    import config_manager
    import packs_manager as pm

    fake_cfg = tmp_path / "app_state.json"
    monkeypatch.setattr(config_manager, "CONFIG_FILE", fake_cfg)

    pm.set_enabled_packs([pm.PACK_FISCALITE])
    # Même pour un admin (current_user=None), un pack désactivé doit être bloqué
    assert compat_bridge.require_feature("export_tej", parent_widget=None) is True
    assert compat_bridge.require_feature("recouvrement", parent_widget=None) is False
    assert compat_bridge.require_feature("paie", parent_widget=None) is False


def test_login_module_access_control(tmp_path, monkeypatch):
    import json
    import config_manager
    import packs_manager as pm
    from module_launchers_qt import can_user_access_module, get_accessible_modules_for_user

    fake_cfg = tmp_path / "app_state.json"
    monkeypatch.setattr(config_manager, "CONFIG_FILE", fake_cfg)
    pm.set_enabled_packs([pm.PACK_FISCALITE, pm.PACK_COMMERCIAL, pm.PACK_COMPTABILITE, pm.PACK_PAIE_RH, pm.PACK_RECOUVREMENT, pm.PACK_TRESORERIE])

    class _FakeUser:
        def __init__(self, is_admin: bool, feat_levels: dict):
            self.username = "u1"
            self.role = "admin" if is_admin else "user"
            self.is_admin = is_admin
            self.permissions_json = json.dumps({"feature_levels": feat_levels})
            self.is_active = True

    admin = _FakeUser(True, {})
    caissier = _FakeUser(False, {"commercial": "rw", "comptabilite": "none", "paie": "none", "recouvrement": "none"})

    assert can_user_access_module(admin, "commercial")[0] is True
    assert can_user_access_module(admin, "comptabilite")[0] is True

    # Caissier / Commercial : autorisé sur Commercial & POS, bloqué sur Compta, Paie et Recouvrement
    assert can_user_access_module(caissier, "commercial")[0] is True
    assert can_user_access_module(caissier, "pos")[0] is True
    ok_c, msg_c = can_user_access_module(caissier, "comptabilite")
    assert ok_c is False and "droits d'accès" in msg_c
    assert can_user_access_module(caissier, "paie")[0] is False
    assert can_user_access_module(caissier, "recouvrement")[0] is False

    acc_ids = {m["id"] for m in get_accessible_modules_for_user(caissier)}
    assert "commercial" in acc_ids and "pos" in acc_ids and "comptabilite" not in acc_ids

    # Pack désactivé -> bloqué même pour admin
    pm.set_enabled_packs([pm.PACK_FISCALITE])
    ok_p, msg_p = can_user_access_module(admin, "commercial")
    assert ok_p is False and "pack" in msg_p.lower()
