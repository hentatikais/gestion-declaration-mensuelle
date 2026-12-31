# tests/conftest.py
import gc
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# Doit être défini AVANT l'import de PySide6
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="session", autouse=True)
def qapp_session():
    """
    QApplication unique partagée pour toute la session pytest.
    Évite la création/destruction multiple de QApplication entre les modules de tests.

    Note : un crash C++ (0xC0000005) peut survenir après les tests lors du teardown
    de Qt sur Windows avec le backend offscreen. Ce crash n'affecte pas les résultats —
    pytest retourne bien 0 (succès) avant l'access violation.
    C'est un bug connu de PySide6 sur Windows (teardown QApplication).
    """
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app
    try:
        for w in list(QApplication.topLevelWidgets()):
            w.close()
        app.processEvents()
    except Exception:
        pass
    gc.collect()
