# -*- coding: utf-8 -*-
# compat_bridge.py
"""
Pont de compatibilité entre la couche base de données existante
et les nouveaux composants PySide6.

Fournit :
  - QtDBManager     : wrapper léger autour du DatabaseManager existant
  - QtSignalBridge  : émet des signaux Qt depuis le code legacy
  - safe_qt_call    : exécute du code Qt depuis n'importe quel thread
"""

from __future__ import annotations
import logging
from typing import Callable, Any, Optional

from PySide6.QtCore import QObject, Signal, QTimer

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# QtSignalBridge
# ─────────────────────────────────────────────────────────────────────────────
class QtSignalBridge(QObject):
    """
    Singleton émettant des signaux Qt pour notifier l'UI
    depuis n'importe quel endroit du code legacy.

    Usage :
        bridge = QtSignalBridge.instance()
        bridge.declaration_changed.emit(declaration_id)
        bridge.data_refreshed.emit()
    """
    declaration_changed = Signal(int)   # ID de la déclaration
    societe_changed     = Signal(int)   # ID de la société
    data_refreshed      = Signal()
    status_message      = Signal(str)   # texte pour la barre de statut
    error_occurred      = Signal(str)   # message d'erreur

    _instance: Optional["QtSignalBridge"] = None
    current_user = None  # 🔒 référence globale à l'utilisateur connecté (mode invité ?)

    def __init__(self):
        super().__init__()

    @classmethod
    def instance(cls) -> "QtSignalBridge":
        """Retourne l'instance singleton du bridge."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance


# ─────────────────────────────────────────────────────────────────────────────
# QtDBManager
# ─────────────────────────────────────────────────────────────────────────────
class QtDBManager:
    """
    Wrapper autour du DatabaseManager existant.
    Ajoute une couche de sécurité thread-safe pour Qt.
    """

    def __init__(self, legacy_db_manager):
        self._db = legacy_db_manager

    # ── Délégation directe ──────────────────────────────────────────────────
    def get_session(self):
        """Retourne une session de base de données."""
        return self._db.get_session()

    def __getattr__(self, name: str):
        """Délègue tout attribut inconnu au manager legacy."""
        return getattr(self._db, name)

    # ── Helpers Qt-friendly ─────────────────────────────────────────────────
    def fetch_one(self, model_class, **filters):
        """Charge un objet unique, ferme la session automatiquement."""
        session = self.get_session()
        if session is None:
            return None
        try:
            return session.query(model_class).filter_by(**filters).first()
        except Exception as e:
            logger.error(f"fetch_one({model_class.__name__}): {e}")
            return None
        finally:
            session.close()

    def fetch_all(self, model_class, order_by=None, **filters):
        """Charge une liste, ferme la session automatiquement."""
        session = self.get_session()
        if session is None:
            return []
        try:
            q = session.query(model_class).filter_by(**filters)
            if order_by is not None:
                q = q.order_by(order_by)
            return q.all()
        except Exception as e:
            logger.error(f"fetch_all({model_class.__name__}): {e}")
            return []
        finally:
            session.close()


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
def safe_qt_call(fn: Callable, *args, delay_ms: int = 0, **kwargs):
    """
    Exécute fn(*args, **kwargs) dans le thread principal Qt.
    Utilise QTimer.singleShot pour éviter les accès cross-thread.
    """
    if delay_ms == 0:
        QTimer.singleShot(0, lambda: fn(*args, **kwargs))
    else:
        QTimer.singleShot(delay_ms, lambda: fn(*args, **kwargs))


def fmt_amount(value: Any, decimals: int = 3) -> str:
    """Formate un montant numérique en chaîne (ex: '1 234.567 D')."""
    try:
        return f"{float(value or 0):,.{decimals}f} D"
    except (TypeError, ValueError):
        return f"0.{'0' * decimals} D"


# ── 🔒 Vérification globale du mode invité (lecture seule) ──────────────────
# Les widgets d'onglets (factures, sociétés, retenues, etc.) ne sont pas des
# sous-classes de MainWindowQt et n'ont donc pas accès direct à
# self.current_user / self.is_guest. On expose ici l'équivalent via le
# singleton QtSignalBridge (current_user y est placé par MainWindowQt à
# l'ouverture de session), afin que TOUT module puisse bloquer une action
# d'écriture pour un utilisateur en mode invité, même s'il n'a pas de
# référence vers la fenêtre principale.
def get_current_user():
    """Retourne l'utilisateur connecté, en gérant attribut de classe et d'instance."""
    user = QtSignalBridge.current_user
    if user is None and QtSignalBridge._instance is not None:
        user = QtSignalBridge._instance.__dict__.get("current_user")
    return user


def set_current_user(user) -> None:
    """Définit l'utilisateur connecté globalement sur QtSignalBridge et son singleton."""
    QtSignalBridge.current_user = user
    inst = QtSignalBridge._instance
    if inst is not None:
        inst.__dict__["current_user"] = user


def is_guest_user() -> bool:
    """Retourne True si l'utilisateur connecté (globalement) est un invité."""
    user = get_current_user()
    if user is None:
        return False  # pas encore défini (ex: avant login) -> ne bloque pas par défaut
    return getattr(user, 'role', None) == 'guest'


def require_write(parent_widget=None) -> bool:
    """À appeler en tête de toute action d'écriture (Ajouter/Modifier/
    Supprimer/Sauvegarder) dans un onglet. Affiche un avertissement et
    retourne False si l'utilisateur est en mode invité ou en lecture seule."""
    user = get_current_user()
    if is_guest_user():
        try:
            from msgbox_qt import styled_warning
            styled_warning(
                parent_widget, "Accès refusé — Mode lecture seule",
                "Vous êtes connecté en mode invité.\n"
                "Cette action nécessite un compte utilisateur.\n\n"
                "Contactez votre administrateur."
            )
        except Exception:
            logger.warning("require_write: action bloquée (mode invité)")
        return False

    from permissions_manager import can_write as _can_write
    if not _can_write(user):
        try:
            from msgbox_qt import styled_warning
            styled_warning(
                parent_widget, "Accès refusé — Lecture seule",
                "Votre compte est configuré en mode lecture seule.\n"
                "Vous n'êtes pas autorisé à modifier ou supprimer des données.\n\n"
                "Contactez votre administrateur."
            )
        except Exception:
            logger.warning("require_write: action bloquée (lecture seule)")
        return False
    return True


def require_feature(feature_id: str, parent_widget=None) -> bool:
    """Vérifie que l'utilisateur connecté a accès au module `feature_id`."""
    from permissions_manager import can_access_feature
    if not can_access_feature(get_current_user(), feature_id):
        try:
            from msgbox_qt import styled_warning
            styled_warning(
                parent_widget, "Accès refusé",
                "Vous n'avez pas les droits d'accès à ce module.\n"
                "Contactez votre administrateur."
            )
        except Exception:
            logger.warning(f"require_feature: accès refusé ({feature_id})")
        return False
    return True
