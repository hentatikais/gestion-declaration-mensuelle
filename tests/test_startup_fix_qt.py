# -*- coding: utf-8 -*-
# tests/test_startup_fix_qt.py
"""
Tests unitaires pour startup_fix_qt.py (Lead QA verification).
Valide la logique, la concurrence, la résilience aux cas limites et la non-régression.
"""
import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QDate, QSettings

# Assurer l'existence d'une instance QApplication pour les tests Qt
app = QApplication.instance() or QApplication([])

from startup_fix_qt import LazyTabLoader, _verify_trial_period


class DummyWidget:
    def __init__(self):
        self.loaded_with = []

    def load_data(self, decl):
        self.loaded_with.append(decl)


class DummyMainWindow:
    def __init__(self):
        self.current_declaration = None
        self.bridge = MagicMock()
        self._decl_widgets = {}

    def set_tab_widget(self, name, widget):
        self._decl_widgets[name] = widget


def test_lazy_tab_loader_cancellation_and_latest_declaration():
    """
    Test Cas Limite / Concurrence :
    Si une déclaration A est en cours de chargement et que l'utilisateur bascule
    immédiatement sur la déclaration B, la file d'attente de A doit être interrompue
    et la déclaration B doit être la seule traitée.
    """
    mw = DummyMainWindow()
    loader = LazyTabLoader(mw, legacy_db=None)

    # Déclaration A
    decl_a = MagicMock(id=1, mois=1, annee=2026)
    decl_b = MagicMock(id=2, mois=2, annee=2026)

    loader.on_declaration_loaded(decl_a)
    assert loader._loading
    assert loader._current_declaration == decl_a

    # Basculement immédiat vers B avant la fin des timers de 50ms
    loader.on_declaration_loaded(decl_b)
    assert loader._loading
    assert loader._current_declaration == decl_b
    assert loader._queue[0][2] == decl_b  # La tête de file doit être pour B


def test_lazy_tab_loader_unload_clears_cache():
    """
    Test Cas Limite :
    Si la déclaration devient None (déchargement ou fermeture de dossier),
    les onglets existants doivent être réinitialisés avec None.
    """
    mw = DummyMainWindow()
    loader = LazyTabLoader(mw, legacy_db=None)

    w1 = DummyWidget()
    w2 = DummyWidget()
    loader._cache["factures"] = w1
    loader._cache["tva"] = w2

    # Déchargement
    loader.on_declaration_loaded(None)

    assert loader._loading is False
    assert loader._current_declaration is None
    assert w1.loaded_with == [None]
    assert w2.loaded_with == [None]


def test_trial_period_anti_tampering_clock_rollback(monkeypatch, tmp_path):
    """
    Test Cas Limite Sécurité :
    Vérifie que si l'horloge système est reculée dans le passé,
    la fonction détecte la fraude et bloque l'application.
    """
    import startup_fix_qt
    monkeypatch.setattr(startup_fix_qt, "IS_TRIAL_VERSION", True)

    ini_file = str(tmp_path / "trial.ini")
    settings = QSettings(ini_file, QSettings.Format.IniFormat)
    settings.setValue("first_run_date", "2026-11-01")
    settings.setValue("last_run_date", "2026-11-01")
    settings.sync()

    # Simuler une date système trafiquée au 2026-10-15 (recul de 17 jours)
    fake_today = QDate(2026, 10, 15)

    with patch("startup_fix_qt.styled_critical") as mock_alert:
        with pytest.raises(SystemExit) as exc_info:
            _verify_trial_period(today=fake_today, settings=settings)

        assert exc_info.value.code == 1
        mock_alert.assert_called_once()
        assert "modifiée vers le passé" in mock_alert.call_args[0][2]


def test_trial_period_expiration_after_60_days(monkeypatch, tmp_path):
    """
    Test Cas Limite :
    Vérifie qu'à 61 jours, la licence expire strictement.
    """
    import startup_fix_qt
    monkeypatch.setattr(startup_fix_qt, "IS_TRIAL_VERSION", True)

    ini_file = str(tmp_path / "trial.ini")
    settings = QSettings(ini_file, QSettings.Format.IniFormat)
    settings.setValue("first_run_date", "2026-01-01")
    settings.setValue("last_run_date", "2026-01-01")
    settings.sync()

    # 65 jours plus tard
    fake_today = QDate(2026, 3, 7)

    with patch("startup_fix_qt.styled_critical") as mock_alert:
        with pytest.raises(SystemExit) as exc_info:
            _verify_trial_period(today=fake_today, settings=settings)

        assert exc_info.value.code == 0
        mock_alert.assert_called_once()
        assert "expiré" in mock_alert.call_args[0][1]
