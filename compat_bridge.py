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


_TAB_CLASS_HINTS: tuple[tuple[str, str], ...] = (
    ("societestab", "societes"),
    ("retenuestab", "retenues"),
    ("tfptab", "tfp"),
    ("droitconsommationtab", "dc"),
    ("dctab", "dc"),
    ("tvatab", "tva"),
    ("autrestaxestab", "autres"),
    ("facturestab", "factures"),
    ("achatfacturedialog", "factures"),
    ("ventefacturedialog", "factures"),
    ("importexceldialog", "factures"),
    ("taxesmunic", "municipales"),
    ("recaptab", "recap"),
)

_FEATURE_CLASS_HINTS: tuple[tuple[str, str], ...] = (
    ("recouvrement", "recouvrement"),
    ("comptabilite", "comptabilite"),
    ("saisieod", "comptabilite"),
    ("commercial", "commercial"),
    ("ordre_fabrication", "commercial"),
    ("ordrefabrication", "commercial"),
    ("reglement", "reglements"),
    ("contratlocation", "reglements"),
    ("echeancierloyer", "reglements"),
    ("chequeprinter", "impression_paiement"),
    ("tiers", "tiers"),
    ("beneficiaire", "tiers"),
    ("paie", "paie"),
    ("tej", "export_tej"),
    ("etatresultat", "etat_resultat"),
    ("immobilisation", "etat_resultat"),
    ("chargesdiverses", "etat_resultat"),
    ("irppis", "irpp_is"),
    ("dashboard", "dashboard"),
    ("restoresociete", "backup"),
    ("settingsdialog", "parametres"),
)


def _infer_permission_scope(widget) -> tuple[Optional[str], Optional[str]]:
    """Déduit `(tab_id, feature_id)` à partir de la hiérarchie du widget Qt."""
    cur = widget
    for _ in range(6):
        if cur is None:
            break
        cname = type(cur).__name__.lower()
        for hint, fid in _FEATURE_CLASS_HINTS:
            if hint in cname:
                return None, fid
        for hint, tid in _TAB_CLASS_HINTS:
            if hint in cname:
                return tid, None
        parent_fn = getattr(cur, "parent", None)
        cur = parent_fn() if callable(parent_fn) else None
    return None, None


def require_write(
    parent_widget=None,
    tab_id: Optional[str] = None,
    feature_id: Optional[str] = None,
) -> bool:
    """À appeler en tête de toute action d'écriture (Ajouter/Modifier/
    Supprimer/Sauvegarder) dans un onglet ou un dialogue. Affiche un avertissement
    et retourne False si l'utilisateur est invité ou en lecture seule sur ce périmètre."""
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

    if tab_id is None and feature_id is None and parent_widget is not None:
        tab_id, feature_id = _infer_permission_scope(parent_widget)

    from permissions_manager import can_write as _can_write
    if not _can_write(user, tab_id=tab_id, feature_id=feature_id):
        try:
            from msgbox_qt import styled_warning
            styled_warning(
                parent_widget, "Accès refusé — Lecture seule",
                "Votre compte est configuré en mode lecture seule pour cette section.\n"
                "Vous n'êtes pas autorisé à modifier ou supprimer des données.\n\n"
                "Contactez votre administrateur."
            )
        except Exception:
            logger.warning(f"require_write: action bloquée (lecture seule, tab={tab_id}, feat={feature_id})")
        return False
    return True


def require_feature(feature_id: str, parent_widget=None, write: bool = False) -> bool:
    """Vérifie que le pack contenant `feature_id` est activé et que l'utilisateur connecté a accès au module."""
    from packs_manager import get_pack_for_feature, get_pack_label, is_feature_enabled_by_packs
    if not is_feature_enabled_by_packs(feature_id):
        pack_lbl = get_pack_label(get_pack_for_feature(feature_id))
        if parent_widget is not None:
            try:
                from msgbox_qt import styled_warning
                styled_warning(
                    parent_widget, "Module non activé",
                    f"Ce module appartient au « {pack_lbl} » qui n'est pas activé.\n\n"
                    "Activez-le depuis Administration → 📦 Packs & Modules activés…"
                )
            except Exception:
                logger.warning(f"require_feature: pack désactivé ({feature_id})")
        else:
            logger.warning(f"require_feature: pack désactivé ({feature_id})")
        return False
    from permissions_manager import ACCESS_NONE, ACCESS_RW, get_feature_access
    level = get_feature_access(get_current_user(), feature_id)
    if level == ACCESS_NONE:
        if parent_widget is not None:
            try:
                from msgbox_qt import styled_warning
                styled_warning(
                    parent_widget, "Accès refusé",
                    "Vous n'avez pas les droits d'accès à ce module.\n"
                    "Contactez votre administrateur."
                )
            except Exception:
                logger.warning(f"require_feature: accès refusé ({feature_id})")
        else:
            logger.warning(f"require_feature: accès refusé ({feature_id})")
        return False
    if write and level != ACCESS_RW:
        if parent_widget is not None:
            try:
                from msgbox_qt import styled_warning
                styled_warning(
                    parent_widget, "Accès refusé — Lecture seule",
                    "Vous disposez uniquement d'un accès en lecture seule sur ce module.\n"
                    "Contactez votre administrateur."
                )
            except Exception:
                logger.warning(f"require_feature: écriture refusée ({feature_id})")
        else:
            logger.warning(f"require_feature: écriture refusée ({feature_id})")
        return False
    return True
